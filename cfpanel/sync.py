"""One-way folder sync to R2, and dated backups that never overwrite anything.

Sync only ever UPLOADS. Files in R2 that aren't on the PC are left alone unless the person
turns on 'also delete remote files' for that run, and even then I show the list and ask first."""
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone

SKIP_NAMES = {"Thumbs.db", "desktop.ini", ".DS_Store"}


def safe_name(s):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", s.strip()).strip("-.")
    return s or "backup"


def local_files(folder):
    out = {}
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for n in names:
            if n in SKIP_NAMES or n.endswith(".part"):
                continue
            p = os.path.join(root, n)
            rel = os.path.relpath(p, folder).replace(os.sep, "/")
            st = os.stat(p)
            out[rel] = {"path": p, "size": st.st_size, "mtime": st.st_mtime}
    return out


def _remote_time(s):
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, TypeError):
        return 0


def plan_sync(r2, bucket, folder, prefix="", delete_remote=False):
    prefix = prefix.strip("/")
    prefix = prefix + "/" if prefix else ""
    local = local_files(folder)
    remote = {o["key"][len(prefix):]: o for o in r2.list_all(bucket, prefix)}
    upload, same = [], 0
    for rel, info in sorted(local.items()):
        r = remote.get(rel)
        if r is None or r["size"] != info["size"] or info["mtime"] > _remote_time(r["modified"]) + 2:
            upload.append((rel, info["path"], info["size"]))
        else:
            same += 1
    delete = sorted(k for k in remote if k not in local) if delete_remote else []
    return {"bucket": bucket, "prefix": prefix, "upload": upload, "delete": delete, "same": same,
            "upload_bytes": sum(u[2] for u in upload), "remote_only": sum(1 for k in remote if k not in local)}


def run_sync(r2, plan, progress=lambda *_: None, allow_delete=False):
    done, nbytes, errors = 0, 0, []
    for i, (rel, path, size) in enumerate(plan["upload"]):
        progress(f"Uploading {i + 1}/{len(plan['upload'])}: {rel}")
        try:
            r2.put_file(plan["bucket"], plan["prefix"] + rel, path, mtime=os.path.getmtime(path))
            done += 1
            nbytes += size
        except Exception as ex:
            errors.append(f"{rel}: {ex}")
    deleted = 0
    if allow_delete:                                          # only when the person said yes to the list
        for key in plan["delete"]:
            try:
                r2.delete(plan["bucket"], plan["prefix"] + key)
                deleted += 1
            except Exception as ex:
                errors.append(f"delete {key}: {ex}")
    return {"uploaded": done, "bytes": nbytes, "deleted": deleted, "errors": errors}


def unique_key(r2, bucket, key):
    """Never overwrite: if the key exists, add -2, -3..."""
    if r2.head(bucket, key) is None:
        return key
    base, ext = os.path.splitext(key)
    n = 2
    while r2.head(bucket, f"{base}-{n}{ext}") is not None:
        n += 1
    return f"{base}-{n}{ext}"


def backup_key(name, when=None, ext=".zip"):
    when = when or datetime.now()
    return f"backups/{safe_name(name)}/{when.strftime('%Y-%m-%d_%H%M%S')}{ext}"


def zip_folder(folder, dest=None, progress=lambda *_: None):
    dest = dest or os.path.join(tempfile.gettempdir(), f"cfpanel-{os.getpid()}-{safe_name(os.path.basename(folder))}.zip")
    files = local_files(folder)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for i, (rel, info) in enumerate(sorted(files.items())):
            progress(f"Zipping {i + 1}/{len(files)}")
            try:
                z.write(info["path"], rel)
            except (PermissionError, OSError):
                pass                                # skip files that are locked right now
    return dest, len(files)


def backup_folder(r2, bucket, folder, name, progress=lambda *_: None):
    """Zips the folder and uploads it as ONE object (1 write op, kinder to the free tier) under a dated key
    that never overwrites an older backup."""
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"I can't find the folder:\n{folder}")
    zpath, count = zip_folder(folder, progress=progress)
    try:
        key = unique_key(r2, bucket, backup_key(name))
        progress(f"Uploading {os.path.getsize(zpath) // 1024} KB to {bucket}/{key}")
        size = r2.put_file(bucket, key, zpath)
    finally:
        try:
            os.remove(zpath)
        except OSError:
            pass
    return {"bucket": bucket, "key": key, "files": count, "bytes": size}
