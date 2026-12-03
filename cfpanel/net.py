"""Tiny HTTPS helper on the standard library (no extra packages).

Every call goes through `transport`, so the tests can swap in a fake Cloudflare and never touch
a real account."""
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from . import USER_AGENT


class Offline(Exception):
    """Couldn't reach the internet. Nothing is lost; try again later."""


class HttpError(Exception):
    def __init__(self, status, body, headers=None):
        msg = body
        if isinstance(body, (bytes, bytearray)):
            msg = body[:400].decode("utf-8", "replace")
        super().__init__(f"HTTP {status}: {str(msg)[:400]}")
        self.status = status
        self.body = body
        self.headers = headers or {}


class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.body = body or b""

    def json(self):
        return json.loads(self.body) if self.body else {}


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _urllib_transport(method, url, headers, data, timeout, stream_to=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
            if stream_to is not None:
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    stream_to.write(chunk)
                return Response(r.status, dict(r.headers), b"")
            return Response(r.status, dict(r.headers), r.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, dict(e.headers or {}), e.read() or b"")
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise Offline(str(e))


transport = _urllib_transport          # tests replace this with a fake


def request(method, url, params=None, json_body=None, data=None, headers=None, timeout=60, stream_to=None,
            ok=(200, 201, 202, 204, 206)):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    headers = dict(headers or {})
    headers.setdefault("User-Agent", USER_AGENT)
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = transport(method, url, headers, data, timeout, stream_to)
    if r.status not in ok:
        body = r.body
        try:
            body = json.loads(body)
        except (ValueError, TypeError):
            pass
        raise HttpError(r.status, body, r.headers)
    return r
