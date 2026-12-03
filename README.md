<p align="center"><img src="assets/brand_banner.png" alt="Tony Ford's CloudFlare Server Panel" width="100%"></p>

# Tony Ford's CloudFlare Server Panel

**By Anthony W. Ford, Jr. (Tony Ford) & AI Team**

I made this free Windows app so you can **host websites, apps and files from your own PC**, either as a dedicated server or as a quiet side service while you use the computer. **Cloudflare is the base of operations:** your PC makes an outgoing tunnel to Cloudflare, so you **never open router ports** and **your home IP stays hidden**. Storage and backups go to **Cloudflare R2**. A built-in **AI helper** (Cloudflare Workers AI, free tier) explains errors, reads logs and sets things up for you, and **every change waits for your one-click OK**.

**No ads, no accounts with me, no tracking, no stats.** The app only talks to Cloudflare (with your own token) to cloudflared's official GitHub releases, and to my GitHub releases page only when you check for updates.

> I'm not connected to or endorsed by Cloudflare. Cloudflare is a trademark of its owner.

<p align="center"><img src="docs/screenshot_dashboard.png" alt="Dashboard" width="90%"></p>

## Download

Get **TonyFords-CloudFlareServerPanel-1.0.0.exe** from the [Releases page](https://github.com/AWFordJr/Tony-Fords-CloudFlare-Server-Panel/releases/latest). It's one file: no installer. The SHA-256 checksum is on the same page so you can check it.

## What it does

- **Setup wizard.** Paste a Cloudflare API token (I show you exactly which permissions to give it), and I check what it can do, then list your accounts and websites. The token is locked with **Windows DPAPI**. It's never saved in plain text.
- **Cloudflare Tunnel.** Downloads the **official cloudflared** from Cloudflare's GitHub and checks its **SHA-256** and **Cloudflare's signature** before using it. Create a named tunnel, map hostnames to local services (`blog.example.com → http://localhost:8081`), see its health, and run it in the app (tray) or as a **Windows service**.
- **Local web server.** Several sites at once, each on its own port: **static** files, **PHP** (through php-cgi) or a **Python** app. Start, stop, restart, auto-start. Sites listen on localhost only, folder listings are off, and private files (`.env`, `.db`, `.git`, `.py` and more) are never served.
- **DNS manager.** Add, edit and delete records, flip the orange-cloud proxy, search. I save a **JSON backup before every change** and ask before every delete.
- **R2 storage (main storage).** Buckets, a file browser with upload, download and delete (confirmed), **one-way folder sync** that **never deletes in R2 unless you tick the box**, dated backups that **never overwrite** older ones, public URL and custom domain info, and **usage meters against the free tier** (10 GB, 1M writes, 10M reads a month). I warn you before an upload that would go past it.
- **Pages & Workers.** Deploy a folder to Cloudflare Pages with Direct Upload, list deployments, roll back. See your Workers.
- **Cache & SSL.** Purge everything or a list of URLs, development mode, view the SSL/TLS mode, Always Use HTTPS.
- **Security.** Firewall templates (block countries, block bad bots, block WordPress probes, challenge `/admin`, rate-limit login) with a preview before anything is added, **Under Attack** mode, **Zero Trust Access quick-protect** (email one-time PIN) for admin pages, and a **Turnstile** helper that gives you the widget and server code.
- **Analytics.** Requests, bandwidth, cache rate, threats and visitors from Cloudflare's GraphQL API, as charts.
- **Monitor & logs.** CPU, memory, disk and network (psutil), health checks with **auto-restart**, up/down history, per-site logs, and **Windows notifications** when something goes down or comes back.
- **Scheduler.** R2 backups and syncs, health checks, tunnel and certificate checks, update checks and DNS backups: hourly, daily or weekly.
- **Email Routing.** See your addresses and rules.
- **Two modes.** *Side service*: low priority, so the PC stays snappy. *Dedicated server*: keeps Windows awake. Close to tray and Start with Windows (off until you turn it on).
- **Activity log** of everything (CSV export), and **export/import of settings without any secrets**.
- **SQLite built in** for settings, chat history, task and audit logs, schedules, backup records, metrics history and the helper's notes, plus an optional **SQLite tool for your hosted sites** (reads are read-only; changes back the file up first).

<p align="center"><img src="docs/screenshot_tunnel.png" alt="Tunnel" width="45%"> <img src="docs/screenshot_r2.png" alt="R2 storage" width="45%"></p>
<p align="center"><img src="docs/screenshot_sites.png" alt="Local sites" width="45%"> <img src="docs/screenshot_dns.png" alt="DNS" width="45%"></p>
<p align="center"><img src="docs/screenshot_security.png" alt="Security" width="45%"> <img src="docs/screenshot_analytics.png" alt="Analytics" width="45%"></p>
<p align="center"><img src="docs/screenshot_monitor.png" alt="Monitor" width="45%"> <img src="docs/screenshot_scheduler.png" alt="Scheduler" width="45%"></p>

## The AI helper (Cloudflare Workers AI, free tier)

<p align="center"><img src="docs/screenshot_helper.png" alt="AI helper" width="90%"></p>

It runs on **your own Cloudflare account** with your token and account ID, so nothing passes through me. It's **on by default** and you can turn it off in Settings.

- **Chat with it.** Ask questions or ask it to do things: set up a scheduled R2 backup, check for updates, run a health check, add a DNS record, protect an admin page, summarize the last 24 hours.
- **It proposes, you approve.** Every action shows up as a clear step with **Approve & run** or **Skip**. Look-only steps are marked in blue, changes in orange, and anything that deletes or could cost money asks a second time. It **never deletes, changes DNS or spends anything without your OK.**
- **Wherever it helps.** "Ask the helper" buttons on errors, logs, the tunnel page and the firewall page.
- **Free tier only.** Workers AI gives 10,000 free neurons a day (resets 00:00 UTC). I show what you've used, stop at your cap (9,000 by default), and check the worst case before each question so it **never runs into paid usage**.
- **What gets sent:** your question, the text or log lines you pick, and (if you leave it on) a short panel summary with no secrets. Tokens, keys, long codes and IP addresses are scrubbed first. The **See what gets sent** button shows the exact message.

## Free tier notes

Everything here works on Cloudflare's free plan. The app **never turns on paid features**, and warns you before anything that could cost money. Some things to know: R2 and Zero Trust may ask you to add a payment method on Cloudflare's side even for the free tier; going past R2's free limits is billed by Cloudflare; the free plan allows 5 custom firewall rules and 1 rate-limit rule. You are responsible for your Cloudflare account and its charges.

## Where your stuff is saved

`%AppData%\Tony Ford's AI Team\CloudFlare Server Panel`

There's `panel.db` (settings, logs, chat, schedules), a `backups` folder (never overwritten), `logs`, and `bin` (cloudflared). Your token and R2 keys are locked with Windows DPAPI. Nothing is sent to me.

## Run from source (Python 3.10+)

```
pip install pillow pystray psutil
python run_app.py
```

Tests: `pip install pytest` then `python -m pytest tests`. They run against a **fake, in-memory Cloudflare** (REST, GraphQL, R2/S3, Pages, Workers AI) with the network blocked, so they never touch a real account.

## Windows may warn you

The app isn't signed with a paid certificate, so Windows SmartScreen may say it doesn't recognize it. If you downloaded it from my official link, choose **More info**, then **Run anyway**. The SHA-256 checksum is on the download page.

## Credits

Built on free software: Python, SQLite, Tcl/Tk, psutil, Pillow, pystray, certifi and PyInstaller. cloudflared is downloaded from Cloudflare's GitHub when you ask. The full list and licenses are in [CREDITS.txt](CREDITS.txt). I'm not connected to or endorsed by Cloudflare. Cloudflare is a trademark of its owner.

## License

Free to use and free to share, exactly as it is, including at a business. **No modifications. No profit. Not for use in paid content.** This is **not open source**. See [LICENSE.txt](LICENSE.txt).

The app comes **as-is, with no promises**, and I'm not responsible for how it's used or misused. What you host, and your Cloudflare account, are your responsibility. Keep your token private.

## Ideas and bugs

Got an idea or found a bug? Please open an **Issue** on this repo. I read them all.
