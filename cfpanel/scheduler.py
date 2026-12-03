"""When scheduled jobs run next. Times are this PC's local time."""
from datetime import datetime, timedelta

KINDS = {
    "r2_backup": "Back up a folder to R2 (dated .zip, never overwrites)",
    "r2_sync": "Upload new/changed files to R2 (one-way, never deletes)",
    "health_check": "Health check: sites, tunnel and this PC",
    "tunnel_check": "Tunnel and certificate check",
    "update_check": "Check for cloudflared and app updates (just tells you)",
    "dns_backup": "Save a copy of your DNS records (JSON)",
}
EVERY = ("hourly", "daily", "weekly")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
FMT = "%Y-%m-%d %H:%M:%S"


def _hm(s):
    try:
        h, m = (int(x) for x in (s or "03:00").split(":")[:2])
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except ValueError:
        pass
    raise ValueError("Time must look like 03:00 (24-hour).")


def next_run(s, after=None):
    after = after or datetime.now()
    every = s.get("every") or "daily"
    if every == "hourly":
        hours = max(1, int(s.get("hours") or 1))
        return (after + timedelta(hours=hours)).replace(second=0, microsecond=0).strftime(FMT)
    h, m = _hm(s.get("at_time"))
    cand = after.replace(hour=h, minute=m, second=0, microsecond=0)
    if every == "daily":
        if cand <= after:
            cand += timedelta(days=1)
        return cand.strftime(FMT)
    if every == "weekly":
        wd = int(s.get("weekday") or 0) % 7
        cand += timedelta(days=(wd - cand.weekday()) % 7)
        if cand <= after:
            cand += timedelta(days=7)
        return cand.strftime(FMT)
    raise ValueError(f"Unknown repeat: {every}")


def due(schedules, now=None):
    now = now or datetime.now()
    out = []
    for s in schedules:
        if not s.get("enabled"):
            continue
        nr = s.get("next_run")
        if not nr:
            continue
        try:
            if datetime.strptime(nr, FMT) <= now:
                out.append(s)
        except ValueError:
            continue
    return out


def describe(s):
    every = s.get("every")
    if every == "hourly":
        h = int(s.get("hours") or 1)
        return "every hour" if h == 1 else f"every {h} hours"
    if every == "weekly":
        return f"{WEEKDAYS[int(s.get('weekday') or 0) % 7]}s at {s.get('at_time')}"
    return f"daily at {s.get('at_time')}"
