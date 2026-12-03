"""The built-in local web server.

Kinds of site:
  static  - files from a folder (no folder listings; index.html is the home page)
  php     - same, plus .php files through php-cgi if PHP is installed on this PC
  python  - your own command (for example: python app.py, or waitress-serve --port {port} app:app),
            run hidden with PORT set; I just start/stop/watch it
Sites listen on 127.0.0.1 only. The internet reaches them through the Cloudflare Tunnel, so no router
ports are opened and your home IP stays hidden."""
import glob
import http.server
import os
import shlex
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse

from . import net
from .paths import sub_dir

KINDS = ("static", "php", "python")
BLOCKED_EXT = (".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".env", ".ini", ".log", ".bak", ".py", ".pyc")


def _hidden():
    kw = {}
    if sys.platform == "win32":
        kw["creationflags"] = 0x08000000
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kw["startupinfo"] = si
    return kw


def find_php_cgi():
    p = shutil.which("php-cgi") or shutil.which("php-cgi.exe")
    if p:
        return p
    if sys.platform == "win32":
        pats = [r"C:\php*\php-cgi.exe", r"C:\xampp\php\php-cgi.exe", r"C:\tools\php*\php-cgi.exe",
                r"C:\Program Files\PHP\*\php-cgi.exe", r"C:\Program Files\PHP\php-cgi.exe",
                r"C:\laragon\bin\php\*\php-cgi.exe", r"C:\wamp64\bin\php\*\php-cgi.exe"]
        for pat in pats:
            hits = sorted(glob.glob(pat))
            if hits:
                return hits[-1]
    return None


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if sys.platform != "win32":              # same rule the server itself uses on Linux/macOS (dev boxes)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", int(port)))
            return True
        except OSError:
            return False


def suggest_port(taken=(), start=8080):
    p = start
    while p in taken or not port_free(p):
        p += 1
    return p


def site_log(sid):
    return os.path.join(sub_dir("logs"), f"site-{sid}.log")


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"   # on Windows this flag would let two programs share a port


def _handler(root, php_cgi, logfile):
    class H(http.server.SimpleHTTPRequestHandler):
        server_version = "TonyFordPanel"
        sys_version = ""

        def __init__(self, *a, **kw):
            super().__init__(*a, directory=root, **kw)

        def log_message(self, fmt, *args):
            try:
                with open(logfile, "a", encoding="utf-8") as f:
                    ip = self.headers.get("CF-Connecting-IP") if self.headers else None
                    f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {ip or self.client_address[0]} "
                            f"{fmt % args}\n")
            except Exception:
                pass

        def end_headers(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            super().end_headers()

        def list_directory(self, path):            # never show folder listings
            self.send_error(403, "Folder listing is turned off")
            return None

        def _php_target(self):
            if not php_cgi:
                return None
            path = urllib.parse.urlsplit(self.path).path
            fs = self.translate_path(path)
            if os.path.isdir(fs):
                idx = os.path.join(fs, "index.php")
                if os.path.isfile(idx) and not os.path.isfile(os.path.join(fs, "index.html")):
                    return idx
                return None
            return fs if fs.lower().endswith(".php") and os.path.isfile(fs) else None

        def _run_php(self, script):
            parts = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            env = dict(os.environ)
            env.update({"REDIRECT_STATUS": "200", "GATEWAY_INTERFACE": "CGI/1.1", "SERVER_SOFTWARE": "TonyFordPanel",
                        "REQUEST_METHOD": self.command, "SCRIPT_FILENAME": script, "SCRIPT_NAME": parts.path,
                        "REQUEST_URI": self.path, "QUERY_STRING": parts.query, "DOCUMENT_ROOT": root,
                        "SERVER_NAME": self.headers.get("Host", "localhost").split(":")[0],
                        "SERVER_PORT": str(self.server.server_address[1]), "SERVER_PROTOCOL": "HTTP/1.1",
                        "REMOTE_ADDR": self.headers.get("CF-Connecting-IP") or self.client_address[0],
                        "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(body)),
                        "HTTPS": "on" if self.headers.get("X-Forwarded-Proto") == "https" else ""})
            for k, v in self.headers.items():
                env["HTTP_" + k.upper().replace("-", "_")] = v
            try:
                p = subprocess.run([php_cgi], input=body, capture_output=True, env=env, cwd=os.path.dirname(script),
                                   timeout=120, **_hidden())
            except subprocess.TimeoutExpired:
                self.send_error(504, "PHP took too long")
                return
            out = p.stdout
            sep = out.find(b"\r\n\r\n")
            sep_len = 4
            if sep < 0:
                sep, sep_len = out.find(b"\n\n"), 2
            head, content = (out[:sep], out[sep + sep_len:]) if sep >= 0 else (b"", out)
            status, headers = 200, []
            for line in head.decode("latin-1").splitlines():
                k, _, v = line.partition(":")
                if k.lower() == "status":
                    try:
                        status = int(v.strip().split()[0])
                    except (ValueError, IndexError):
                        pass
                elif k.strip():
                    headers.append((k.strip(), v.strip()))
            self.send_response(status)
            for k, v in headers:
                self.send_header(k, v)
            if not any(k.lower() == "content-length" for k, _ in headers):
                self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

        def _blocked(self):
            """Never serve hidden files (.env, .git...), databases or PHP source code."""
            path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
            segs = [x for x in path.replace("\\", "/").split("/") if x]
            if any(x.startswith(".") for x in segs):
                return True
            low = path.lower()
            if low.endswith(BLOCKED_EXT):
                return True
            return low.endswith((".php", ".phtml", ".inc")) and not php_cgi

        def send_head(self):
            if self._blocked():
                self.send_error(404, "Not found")
                return None
            return super().send_head()

        def do_GET(self):
            if self._blocked():
                self.send_error(404, "Not found")
                return
            s = self._php_target()
            return self._run_php(s) if s else super().do_GET()

        def do_HEAD(self):
            s = self._php_target()
            return self._run_php(s) if s else super().do_HEAD()

        def do_POST(self):
            if self._blocked():
                self.send_error(404, "Not found")
                return
            s = self._php_target()
            if s:
                return self._run_php(s)
            self.send_error(405, "This is a static site")
    return H


class SiteRunner:
    def __init__(self, site):
        self.site = dict(site)
        self.server = None
        self.thread = None
        self.proc = None
        self.started = None
        self.restarts = 0

    @property
    def port(self):
        return int(self.site["port"])

    def running(self):
        if self.site["kind"] == "python":
            return self.proc is not None and self.proc.poll() is None
        return self.server is not None

    def start(self):
        if self.running():
            return
        kind, folder = self.site["kind"], self.site.get("folder") or ""
        if kind in ("static", "php") and not os.path.isdir(folder):
            raise FileNotFoundError(f"I can't find the site folder:\n{folder}")
        if not port_free(self.port):
            raise OSError(f"Port {self.port} is already being used by another program. Pick another port.")
        log = site_log(self.site["id"])
        if kind == "python":
            cmd = (self.site.get("command") or "").replace("{port}", str(self.port))
            if not cmd.strip():
                raise ValueError("Type the command that starts your app, for example: python app.py")
            argv = shlex.split(cmd, posix=(sys.platform != "win32"))
            env = dict(os.environ, PORT=str(self.port), HOST="127.0.0.1")
            logf = open(log, "a", encoding="utf-8", errors="replace")
            self.proc = subprocess.Popen(argv, cwd=folder or None, stdout=logf, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, env=env, **_hidden())
        else:
            php = find_php_cgi() if kind == "php" else None
            if kind == "php" and not php:
                raise FileNotFoundError("I couldn't find php-cgi.exe on this PC. Install PHP for Windows "
                                        "(windows.php.net) or add it to PATH, or use a static site.")
            self.server = _Server(("127.0.0.1", self.port), _handler(os.path.abspath(folder), php, log))
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
        self.started = time.time()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        self.started = None

    def restart(self):
        self.stop()
        for i in range(20):                         # give Windows a moment to let go of the port
            time.sleep(0.25)
            if port_free(self.port):
                break
        self.start()

    def check(self, timeout=5):
        """Returns (up, detail). Up = the site answered with anything below 500."""
        url = f"http://127.0.0.1:{self.port}{self.site.get('health_path') or '/'}"
        t = time.time()
        try:
            r = net.request("GET", url, timeout=timeout, ok=tuple(range(100, 500)))
            return True, f"HTTP {r.status} in {int((time.time() - t) * 1000)} ms"
        except net.HttpError as ex:
            return False, f"HTTP {ex.status}"
        except Exception as ex:
            return False, str(ex)[:200]


class SiteManager:
    def __init__(self):
        self.runners = {}

    def runner(self, site):
        r = self.runners.get(site["id"])
        if r is None:
            r = self.runners[site["id"]] = SiteRunner(site)
        else:
            if not r.running():
                r.site = dict(site)
        return r

    def start(self, site):
        self.runner(site).start()

    def stop(self, site):
        r = self.runners.get(site["id"])
        if r:
            r.stop()

    def restart(self, site):
        r = self.runner(site)
        r.site = dict(site)
        r.restart()

    def running(self, sid):
        r = self.runners.get(sid)
        return bool(r and r.running())

    def stop_all(self):
        for r in list(self.runners.values()):
            try:
                r.stop()
            except Exception:
                pass

    def forget(self, sid):
        r = self.runners.pop(sid, None)
        if r:
            r.stop()
