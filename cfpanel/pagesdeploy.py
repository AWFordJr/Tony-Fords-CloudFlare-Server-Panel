"""Deploy a folder to Cloudflare Pages with the Direct Upload API (free plan: 500 builds a month,
20,000 files a site, 25 MiB a file)."""
import base64
import mimetypes
import os

from . import net
from .blake3py import blake3
from .cfapi import API, CFError

MAX_FILE = 25 * 1024 * 1024
MAX_FILES = 20000
SPECIAL = ("_headers", "_redirects", "_routes.json", "_worker.js")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".wrangler"}


def file_hash(path):
    """Same naming as Wrangler: BLAKE3 of (base64 contents + extension), first 32 hex chars."""
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = os.path.splitext(path)[1][1:]
    return blake3((b64 + ext).encode()).hex()[:32], b64


def scan(folder):
    files, problems = [], []
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for n in names:
            p = os.path.join(root, n)
            rel = "/" + os.path.relpath(p, folder).replace(os.sep, "/")
            if rel.lstrip("/") in SPECIAL:
                continue
            size = os.path.getsize(p)
            if size > MAX_FILE:
                problems.append(f"{rel} is bigger than 25 MiB (Pages' limit), so it was left out.")
                continue
            files.append((rel, p, size))
    if len(files) > MAX_FILES:
        raise CFError(f"That folder has {len(files)} files. Pages allows {MAX_FILES} per site.")
    if not any(r == "/index.html" for r, _, _ in files):
        problems.append("There's no index.html at the top of the folder, so the home page may be empty.")
    return files, problems


def deploy(cf, project, folder, branch="main", progress=lambda *_: None):
    files, problems = scan(folder)
    if not files:
        raise CFError("That folder is empty.")
    jwt = cf.pages_upload_token(project)
    auth = {"Authorization": f"Bearer {jwt}"}
    manifest, blobs = {}, {}
    for i, (rel, p, _) in enumerate(files):
        h, b64 = file_hash(p)
        manifest[rel] = h
        blobs[h] = (b64, mimetypes.guess_type(p)[0] or "application/octet-stream")
        progress(f"Hashing {i + 1}/{len(files)}")
    r = net.request("POST", API + "/pages/assets/check-missing", json_body={"hashes": list(blobs)}, headers=auth)
    missing = r.json().get("result") or []
    batch, size = [], 0
    sent = 0

    def flush():
        nonlocal batch, size
        if batch:
            net.request("POST", API + "/pages/assets/upload", json_body=batch, headers=auth, timeout=300)
        batch, size = [], 0

    for h in missing:
        b64, ctype = blobs[h]
        if size + len(b64) > 40 * 1024 * 1024 or len(batch) >= 1000:
            flush()
        batch.append({"key": h, "value": b64, "metadata": {"contentType": ctype}, "base64": True})
        size += len(b64)
        sent += 1
        progress(f"Uploading {sent}/{len(missing)}")
    flush()
    net.request("POST", API + "/pages/assets/upsert-hashes", json_body={"hashes": list(blobs)}, headers=auth)
    progress("Creating the deployment")
    extra = {}
    for name in SPECIAL:                      # _headers, _redirects... go along as their own form parts
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                extra[name] = (name, f.read(), "application/octet-stream")
    dep = cf.pages_create_deployment(project, manifest, branch=branch, files=extra)
    return {"deployment": dep, "files": len(files), "uploaded": len(missing), "problems": problems}
