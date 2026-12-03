"""R2 objects through R2's S3-compatible API, signed with AWS Signature V4 on the standard library
(no boto3 needed). Uses R2 keys the person makes in their own dashboard (R2 > Manage API tokens)."""
import datetime as _dt
import hashlib
import hmac
import mimetypes
import os
import urllib.parse
import xml.etree.ElementTree as ET

from . import net

MAX_SINGLE_PUT = 5 * 1000 ** 3 - 1          # R2's limit for one upload
NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
EMPTY_SHA = hashlib.sha256(b"").hexdigest()


def _hmac(key, msg):
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def quote_path(p):
    return urllib.parse.quote(p, safe="/-_.~")


def canonical_query(params):
    items = sorted((urllib.parse.quote(str(k), safe="-_.~"), urllib.parse.quote(str(v), safe="-_.~"))
                   for k, v in (params or {}).items())
    return "&".join(f"{k}={v}" for k, v in items)


def sign(method, host, path, params, headers, payload_hash, access_key, secret_key, region, when):
    """Returns the Authorization header. headers must already contain x-amz-date and x-amz-content-sha256."""
    amz_date = when.strftime("%Y%m%dT%H%M%SZ")
    day = when.strftime("%Y%m%d")
    h = {k.lower(): " ".join(str(v).strip().split()) for k, v in headers.items()}
    h["host"] = host
    names = sorted(h)
    canon = "\n".join([method, quote_path(path), canonical_query(params),
                       "".join(f"{n}:{h[n]}\n" for n in names), ";".join(names), payload_hash])
    scope = f"{day}/{region}/s3/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canon.encode()).hexdigest()])
    k = _hmac(_hmac(_hmac(_hmac(("AWS4" + secret_key).encode(), day), region), "s3"), "aws4_request")
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    return f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={';'.join(names)}, Signature={sig}"


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class R2:
    def __init__(self, account_id, access_key, secret_key, endpoint=None):
        if not (account_id and access_key and secret_key):
            raise ValueError("Add your R2 Access Key ID and Secret Access Key in Setup > R2 keys first.")
        self.host = (endpoint or f"{account_id}.r2.cloudflarestorage.com").replace("https://", "").strip("/")
        self.ak, self.sk = access_key.strip(), secret_key.strip()

    def _req(self, method, path, params=None, data=None, payload_hash=EMPTY_SHA, extra=None, stream_to=None,
             ok=(200, 204, 206)):
        now = _dt.datetime.now(_dt.timezone.utc)
        headers = {"x-amz-date": now.strftime("%Y%m%dT%H%M%SZ"), "x-amz-content-sha256": payload_hash}
        headers.update(extra or {})
        headers["Authorization"] = sign(method, self.host, path, params, {k: v for k, v in headers.items()},
                                        payload_hash, self.ak, self.sk, "auto", now)
        url = f"https://{self.host}{quote_path(path)}"
        q = canonical_query(params)
        if q:
            url += "?" + q
        return net.request(method, url, data=data, headers=headers, stream_to=stream_to, ok=ok, timeout=600)

    # ------------------------------------------------------------ objects
    def list(self, bucket, prefix="", delimiter="/", max_keys=1000):
        """Returns (folders, objects) for one 'folder' level. Follows continuation tokens."""
        folders, objects, token = [], [], None
        while True:
            p = {"list-type": "2", "prefix": prefix, "max-keys": str(max_keys)}
            if delimiter:
                p["delimiter"] = delimiter
            if token:
                p["continuation-token"] = token
            root = ET.fromstring(self._req("GET", f"/{bucket}", p).body)
            for cp in root.findall(f"{NS}CommonPrefixes"):
                folders.append(cp.findtext(f"{NS}Prefix"))
            for c in root.findall(f"{NS}Contents"):
                objects.append({"key": c.findtext(f"{NS}Key"), "size": int(c.findtext(f"{NS}Size") or 0),
                                "modified": c.findtext(f"{NS}LastModified") or "",
                                "etag": (c.findtext(f"{NS}ETag") or "").strip('"')})
            if (root.findtext(f"{NS}IsTruncated") or "").lower() == "true":
                token = root.findtext(f"{NS}NextContinuationToken")
            else:
                return folders, objects

    def list_all(self, bucket, prefix=""):
        return self.list(bucket, prefix, delimiter="")[1]

    def head(self, bucket, key):
        try:
            r = self._req("HEAD", f"/{bucket}/{key}")
        except net.HttpError as ex:
            if ex.status == 404:
                return None
            raise
        return {"size": int(r.headers.get("content-length") or 0), "etag": r.headers.get("etag", "").strip('"'),
                "modified": r.headers.get("last-modified", ""),
                "mtime": r.headers.get("x-amz-meta-mtime", "")}

    def put_file(self, bucket, key, path, mtime=None):
        size = os.path.getsize(path)
        if size > MAX_SINGLE_PUT:
            raise ValueError(f"{os.path.basename(path)} is over 5 GB, R2's limit for a single upload.")
        sha = file_sha256(path)
        extra = {"Content-Type": mimetypes.guess_type(path)[0] or "application/octet-stream",
                 "Content-Length": str(size)}
        if mtime is not None:
            extra["x-amz-meta-mtime"] = str(int(mtime))
        with open(path, "rb") as f:
            self._req("PUT", f"/{bucket}/{key}", data=f if size else b"", payload_hash=sha, extra=extra)
        return size

    def put_bytes(self, bucket, key, data, content_type="application/octet-stream"):
        self._req("PUT", f"/{bucket}/{key}", data=data, payload_hash=hashlib.sha256(data).hexdigest(),
                  extra={"Content-Type": content_type, "Content-Length": str(len(data))})

    def download(self, bucket, key, dest_path):
        tmp = dest_path + ".part"
        with open(tmp, "wb") as f:
            self._req("GET", f"/{bucket}/{key}", stream_to=f)
        os.replace(tmp, dest_path)
        return dest_path

    def get_bytes(self, bucket, key):
        return self._req("GET", f"/{bucket}/{key}").body

    def delete(self, bucket, key):
        self._req("DELETE", f"/{bucket}/{key}", ok=(200, 204))

    def list_buckets(self):
        root = ET.fromstring(self._req("GET", "/").body)
        return [b.findtext(f"{NS}Name") for b in root.iter(f"{NS}Bucket")]
