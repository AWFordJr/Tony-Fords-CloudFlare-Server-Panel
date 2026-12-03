"""cloudflared: Cloudflare's official tunnel program.

I only download it from Cloudflare's official GitHub releases (github.com/cloudflare/cloudflared),
check its SHA-256 against what GitHub/Cloudflare publish for that release, and on Windows also check that
it's signed by Cloudflare. Then it runs hidden (no console window)."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import net
from .paths import sub_dir

RELEASES_API = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"
OFFICIAL_PREFIX = "https://github.com/cloudflare/cloudflared/releases/download/"
ASSET = "cloudflared-windows-amd64.exe"
METRICS = "127.0.0.1:20241"


class VerifyError(Exception):
    pass


def bin_dir():
    return sub_dir("bin")


def exe_path():
    return os.path.join(bin_dir(), "cloudflared.exe")


def log_path():
    return os.path.join(sub_dir("logs"), "cloudflared.log")


def installed():
    return os.path.isfile(exe_path())


def _hidden():
    kw = {}
    if sys.platform == "win32":
        kw["creationflags"] = 0x08000000                    # CREATE_NO_WINDOW
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kw["startupinfo"] = si
    return kw


def version(path=None):
    path = path or exe_path()
    if not os.path.isfile(path):
        return None
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20, **_hidden()).stdout
    except Exception:
        return None
    m = re.search(r"version\s+(\d+\.\d+\.\d+)", out or "")
    return m.group(1) if m else None


def latest_release():
    r = net.request("GET", RELEASES_API, headers={"Accept": "application/vnd.github+json"}).json()
    tag = (r.get("tag_name") or "").lstrip("v")
    asset = next((a for a in r.get("assets") or [] if a.get("name") == ASSET), None)
    if not asset:
        raise VerifyError("The latest cloudflared release doesn't have a Windows 64-bit download.")
    url = asset.get("browser_download_url") or ""
    if not url.startswith(OFFICIAL_PREFIX):
        raise VerifyError("The download link isn't on Cloudflare's official GitHub. I won't use it.")
    hashes = set()
    d = (asset.get("digest") or "").lower()
    if d.startswith("sha256:"):
        hashes.add(d[7:])
    m = re.search(re.escape(ASSET) + r"\s*[:=]?\s*([0-9a-fA-F]{64})", r.get("body") or "")
    if m:
        hashes.add(m.group(1).lower())
    return {"version": tag, "url": url, "sha256": hashes, "size": asset.get("size"),
            "page": r.get("html_url") or "https://github.com/cloudflare/cloudflared/releases"}


def newer(a, b):
    """True if version a is newer than b."""
    def t(v):
        return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3])
    return t(a) > t(b)


def authenticode_ok(path):
    """Windows only: checks the file is signed and the signer is Cloudflare. (Skipped on other systems.)"""
    if sys.platform != "win32":
        return True, "skipped (not Windows)"
    ps = ("$s=Get-AuthenticodeSignature -LiteralPath $env:CFP_FILE; "
          "Write-Output ($s.Status.ToString() + '|' + $s.SignerCertificate.Subject)")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                             text=True, timeout=60, env=dict(os.environ, CFP_FILE=path), **_hidden()).stdout.strip()
    except Exception as ex:
        return False, f"couldn't check the signature: {ex}"
    status, _, subject = out.partition("|")
    return (status == "Valid" and "cloudflare" in subject.lower()), out


def download(progress=lambda *_: None, release=None):
    rel = release or latest_release()
    if not rel["sha256"]:
        raise VerifyError("Cloudflare/GitHub didn't publish a checksum for this release, so I can't verify it. "
                          "Nothing was installed.")
    tmp = exe_path() + ".part"
    progress(f"Downloading cloudflared {rel['version']} from Cloudflare's GitHub")
    with open(tmp, "wb") as f:
        net.request("GET", rel["url"], stream_to=f, timeout=600)
    h = hashlib.sha256()
    with open(tmp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    if h.hexdigest().lower() not in rel["sha256"]:
        os.remove(tmp)
        raise VerifyError("The download's SHA-256 doesn't match the official checksum. I deleted it and "
                          "installed nothing.")
    ok, detail = authenticode_ok(tmp)
    if not ok:
        os.remove(tmp)
        raise VerifyError(f"The download isn't signed by Cloudflare ({detail}). I deleted it.")
    if os.path.exists(exe_path()):                       # keep the old one instead of overwriting it
        old = version() or time.strftime("%Y%m%d-%H%M%S")
        keep = os.path.join(bin_dir(), f"cloudflared-{old}.exe.old")
        n = 2
        while os.path.exists(keep):
            keep = os.path.join(bin_dir(), f"cloudflared-{old}-{n}.exe.old")
            n += 1
        shutil.move(exe_path(), keep)
    os.replace(tmp, exe_path())
    return {"version": rel["version"], "sha256": h.hexdigest(), "signature": detail}


class Runner:
    """Runs 'cloudflared tunnel run' hidden in the background. The tunnel token goes in through an
    environment variable (TUNNEL_TOKEN), so it isn't visible in the process list."""

    def __init__(self, on_exit=None):
        self.proc = None
        self.on_exit = on_exit
        self.started = None
        self.want = False

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, token):
        if self.running():
            return
        if not installed():
            raise FileNotFoundError("Download cloudflared first (Tunnel page).")
        if not token:
            raise ValueError("Create or pick a tunnel first.")
        env = dict(os.environ, TUNNEL_TOKEN=token)
        logf = open(log_path(), "a", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen([exe_path(), "tunnel", "--no-autoupdate", "--metrics", METRICS, "run"],
                                     stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                     **_hidden())
        self.started = time.time()
        self.want = True
        threading.Thread(target=self._watch, args=(self.proc, logf), daemon=True).start()

    def _watch(self, proc, logf):
        proc.wait()
        try:
            logf.close()
        except Exception:
            pass
        if self.on_exit and self.want:
            self.on_exit(proc.returncode)

    def stop(self):
        self.want = False
        if self.running():
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def ready(self):
        """cloudflared's own local readiness check (only on this PC)."""
        try:
            return net.request("GET", f"http://{METRICS}/ready", timeout=3).status == 200
        except Exception:
            return False


# ---------------------------------------------------------------- Windows service (needs admin, asks Windows)
def _elevated(args):
    """Runs cloudflared with admin rights through Windows' own 'Yes/No' prompt. Hidden window."""
    if sys.platform != "win32":
        raise OSError("Windows service install works on Windows only.")
    import ctypes
    params = subprocess.list2cmdline(args)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe_path(), params, None, 0)
    if rc <= 32:
        raise OSError("Windows didn't allow it (you may have said No to the admin prompt).")


def service_install(token):
    _elevated(["service", "install", token])


def service_uninstall():
    _elevated(["service", "uninstall"])


def service_state():
    if sys.platform != "win32":
        return "not on Windows"
    try:
        out = subprocess.run(["sc", "query", "cloudflared"], capture_output=True, text=True, timeout=15,
                             **_hidden()).stdout
    except Exception:
        return "unknown"
    m = re.search(r"STATE\s*:\s*\d+\s+(\w+)", out)
    return m.group(1).lower() if m else "not installed"


def tail(path, lines=400):
    if not os.path.isfile(path):
        return ""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 256 * 1024))
        data = f.read().decode("utf-8", "replace")
    return "\n".join(data.splitlines()[-lines:])
