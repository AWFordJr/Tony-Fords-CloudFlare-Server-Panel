"""This PC's health: CPU, memory, disk and network (psutil). Read locally only, never sent anywhere."""
import os
import sys
import time

try:
    import psutil
except Exception:                     # the app still runs without it, just with no numbers
    psutil = None


class Monitor:
    def __init__(self):
        self._last = None

    def sample(self):
        if psutil is None:
            return {"cpu": 0.0, "ram": 0.0, "disk": 0.0, "sent_rate": 0.0, "recv_rate": 0.0, "ok": False}
        cpu = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        root = os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"
        try:
            du = psutil.disk_usage(root)
        except Exception:
            du = None
        n = psutil.net_io_counters()
        now = time.time()
        sr = rr = 0.0
        if self._last:
            dt = max(0.001, now - self._last[0])
            sr = max(0.0, (n.bytes_sent - self._last[1]) / dt)
            rr = max(0.0, (n.bytes_recv - self._last[2]) / dt)
        self._last = (now, n.bytes_sent, n.bytes_recv)
        return {"cpu": cpu, "ram": vm.percent, "ram_used": vm.used, "ram_total": vm.total,
                "disk": du.percent if du else 0.0, "disk_free": du.free if du else 0, "disk_total": du.total if du else 0,
                "sent_rate": sr, "recv_rate": rr, "boot": psutil.boot_time(), "ok": True}


def human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_si(n):
    """Decimal units, the way Cloudflare counts the R2 free tier (10 GB = 10,000,000,000 bytes)."""
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1000
    return f"{n:.2f} TB"
