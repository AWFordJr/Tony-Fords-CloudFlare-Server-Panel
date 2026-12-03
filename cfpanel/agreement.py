"""
First-run agreement.

Approved by Tony for release (v1.0).
While AGREEMENT_IS_DRAFT is True the app shows a visible DRAFT banner, and
tools/build_exe.sh refuses to make a release build.
"""
AGREEMENT_IS_DRAFT = False
AGREEMENT_VERSION = "1.0"

AGREEMENT_TITLE = "Before you start: my agreement with you"

AGREEMENT_TEXT = """\
TONY FORD'S CLOUDFLARE SERVER PANEL - USER AGREEMENT
Version 1.0

I made CloudFlare Server Panel for free so you can host websites, apps and files from your own Windows PC, as a dedicated server or as a quiet side service, using your own Cloudflare account. Please read this before you use it. It's short and in plain words.

1. IT'S FREE.
There are no paid parts, no ads, no accounts with me, and no tracking. It will stay that way.

2. IT COMES AS-IS, WITH NO PROMISES.
I give you this app "as is" and "as available". I make no promises that it works, keeps working, is free of bugs, keeps your sites online, keeps your PC or network safe, backs up everything, or fits what you need. I don't promise updates or support. Keep your own backups of anything important. To the fullest extent the law allows, I'm not liable for any loss or damage that comes from using it, including downtime, lost files, lost data, DNS mistakes, security problems or charges from any company.

3. USE IT OR DON'T.
Using the app is completely your choice. If you don't agree, click Decline and the app will close. You can stop using it any time.

4. YOU ARE RESPONSIBLE FOR HOW YOU USE IT.
What you do with the app is your responsibility, not mine. I am not responsible for any use or misuse of this app.

5. YOUR CLOUDFLARE ACCOUNT IS YOURS.
The app works with YOUR Cloudflare account, using the API token and R2 keys YOU make. You're responsible for your Cloudflare account, for following Cloudflare's terms and policies, and for any charges on it. The app is built to use only Cloudflare's free tiers. It warns you before anything that could cost money, and it never turns on a paid plan by itself. But some Cloudflare features (like R2 storage) may ask you to add a payment method, and if you go past a free limit Cloudflare may bill you. Watch your own Cloudflare billing page. I'm not responsible for any charges.

6. WHAT YOU HOST IS YOUR RESPONSIBILITY.
The websites, apps, files and data you host or store with this app are yours, and so is the responsibility for them. That includes keeping them legal, keeping them safe and up to date, having the right to share them, and protecting any visitor information you collect under the privacy laws where you are. Hosting from your home may also be limited by your internet provider's or landlord's rules. Check them.

7. KEEP YOUR TOKEN AND KEYS PRIVATE.
Your Cloudflare API token, R2 keys and tunnel token are like passwords to your account. Don't share them, don't post them, and don't put them in screenshots. The app keeps them on this PC only, encrypted by Windows (DPAPI) for your Windows user, and never includes them in exports. If you think one leaked, roll it or delete it in your Cloudflare dashboard right away.

8. CHANGES ASK FIRST.
The app asks before anything that deletes or changes something important, like DNS records, files in R2 or security settings, and it saves a backup of your DNS before every DNS change. Please read what it asks before you click Yes. Clicking Yes means you chose to do it.

9. THE AI HELPER (CLOUDFLARE WORKERS AI, FREE TIER). IT'S ON UNTIL YOU TURN IT OFF.
The helper uses Cloudflare Workers AI on YOUR Cloudflare account, with your own token, and Cloudflare's free daily allowance (10,000 "neurons" a day). The app counts what it uses and stops before the daily cap you set, so it doesn't run into paid usage. It only sends what you send: your chat messages, the text or log lines you pick, and, if you leave it on, a short panel summary (names, ports and statuses). It hides tokens, keys and IP addresses before sending. It never changes anything by itself. It can only suggest steps, and each step runs only after you click Approve. AI answers can be wrong, so check them before you approve. Cloudflare's own terms and privacy policy apply to what you send to Workers AI. You can turn the helper off any time in Settings.

10. WHAT STAYS ON YOUR COMPUTER.
Your settings, sites, schedules, logs, chat history and the helper's notes live in a database on your own computer, in the app's folder under AppData. I don't collect anything, and the app doesn't send anything to me. There are no stats and no crash reports. The app only talks to Cloudflare (with your own token and keys), to Cloudflare's official GitHub page to download cloudflared, and to my GitHub page only when you check for updates.

11. NOT CONNECTED TO CLOUDFLARE OR ANY OTHER COMPANY.
I'm not connected to, and I'm not endorsed by, Cloudflare, Microsoft, GitHub or any other company. Cloudflare is a trademark of its owner. Other names belong to their owners.

12. OTHER PEOPLE'S SOFTWARE.
This app uses Python, Tcl/Tk, SQLite, psutil, Pillow, pystray and other free software under their own licenses, and it downloads Cloudflare's cloudflared program, which has its own license. They are listed under Credits. They are not mine.

13. HOW YOU MAY USE THE APP.
It is free to use and free to share, exactly as it is, including at a business. Please don't modify the app, sell it, make a profit from the app itself, or put it inside paid content or a paid product. It is not open source.

14. THE LAW.
Nothing here or in the app is legal, tax, financial, security or other professional advice. Check your local laws.

By clicking "I Agree" you're saying you've read this, you understand it, and you accept it.
"""
