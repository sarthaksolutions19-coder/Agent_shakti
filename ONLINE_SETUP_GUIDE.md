# Shakti Creation – Online SEO Dashboard: Setup Guide

When this is done you open **one web address** `https://seo.shakti.solutions` from any
laptop or phone, log in with your user ID and password, and do the whole SEO there. Your PC can be off.

Time needed: about 1–1.5 hours, once. Monthly cost: about **$5–6 server + ~$1–2 AI** (5–10 short videos).

> You create every account and type every password yourself. Never paste a password, API key or the `.env`
> file into any chat.

---

## Part A – Accounts (do these in your own browser)

### A1. Cloud server (~$5/month)
1. Open **AWS Lightsail** (lightsail.aws.amazon.com) → **Create instance**.
2. Platform **Linux**, blueprint **OS Only → Ubuntu 22.04**, plan **$5 (1 GB RAM)**. Create.
3. **Networking** tab → **Create static IP** → attach it to the instance. Write down the IP.
4. Same tab → **IPv4 firewall** → add rule **HTTPS (443)**. (SSH 22 and HTTP 80 are already open.)

### A2. Point seo.shakti.solutions to the server (GoDaddy)
1. Open **godaddy.com** → sign in → **My Products** → next to `shakti.solutions` click **DNS**
   (or **Manage DNS**).
2. Click **Add New Record** and enter:

   | Type | Name | Value | TTL |
   |---|---|---|---|
   | **A** | `seo` | your server's static IP (from A1) | 1 hour (default) |

3. **Save.** Don't change or delete any other records – your website and email on `shakti.solutions`
   keep working.
4. Wait 10–30 minutes. To check, in PowerShell on your PC run `nslookup seo.shakti.solutions` – it should
   show your static IP. Your address is now `seo.shakti.solutions`.
   (HTTPS gets set up automatically in Part B, step 5, once this record works.)

### A3. Claude API (pay per use, ~₹100/month for 5 short videos)
1. Open **console.anthropic.com**, create an account, **Billing → add $5 credit**.
2. **Limits → set a monthly spend limit** (e.g. $10) so it can never go over.
3. **API keys → Create key**. Copy it once (you'll paste it into the server `.env` in Part B).

### A4. Google / YouTube permission (free, ~20 minutes)
1. Open **console.cloud.google.com** with the Google account that owns the channel → **New project**
   `YouTube SEO Agent`.
2. **APIs & Services → Library → YouTube Data API v3 → Enable.**
3. **OAuth consent screen** (Google Auth Platform): app name `Shakti Creation SEO`, audience **External**,
   your email. Then on **Audience** click **Publish app** (status “In production”). If you leave it in
   “Testing”, the permission stops working every 7 days.
4. **Credentials → Create credentials → OAuth client ID → Web application.**
   Under **Authorized redirect URIs** add exactly: `https://seo.shakti.solutions/`
   (with the ending `/`). Create, and copy the **Client ID** and **Client secret**.

### A5. Email notifications (Gmail)
1. Google Account → **Security → 2-Step Verification** (turn on if off) → **App passwords**.
2. Create one named `SEO dashboard`, copy the 16-letter password. (This is NOT your normal password.)

---

## Part B – Put the dashboard on the server

1. In Lightsail, click your instance → **Connect using SSH** (opens a terminal in the browser).
2. Install Docker (official installer):
   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   ```
3. Copy the project folder from your PC to the server. On your **PC** (PowerShell), with the SSH key you
   downloaded from Lightsail (**Account → SSH keys**):
   ```powershell
   scp -i "$HOME\Downloads\LightsailDefaultKey.pem" -r "C:\Users\Shakti\agent shakti" ubuntu@YOUR_STATIC_IP:~/seo
   ```
4. Back in the server terminal:
   ```bash
   cd ~/seo
   cp .env.example .env
   nano .env
   ```
   `DOMAIN` and `PUBLIC_URL` are already set to `seo.shakti.solutions`. Fill in: `ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
   `SMTP_USER` (your Gmail), `SMTP_PASSWORD` (the app password), `NOTIFY_EMAIL_TO`.
   Save with **Ctrl+O, Enter, Ctrl+X**.
5. Start it:
   ```bash
   sudo docker compose up -d --build
   ```
6. Create your login (it asks you to type the password; only a scrambled hash is saved):
   ```bash
   sudo docker compose exec app python dashboard_users.py add shakti
   ```
7. Open `https://seo.shakti.solutions` → log in → **⚙️ Settings → Connect YouTube** → choose the
   Shakti Creation channel. Google shows “Google hasn't verified this app” – it is your own app, so click
   **Advanced → Go to Shakti Creation SEO → Allow**.
8. **Settings → Send a test email** to check notifications.

---

## Part C – Every new video

1. Upload in YouTube Studio as usual. Wait a few hours for Marathi captions.
2. Dashboard → **➕ New SEO** → pick the video → **Start SEO** (1–3 minutes).
3. Email: **Ready for your approval** → open it → check **Old vs new**.
4. **✅ Approve & publish**. Email: **Live on YouTube**.
5. Want changes? **Edit & improve** (ask Claude or edit yourself). Undo? **↩️ Revert to original** or **History**.

---

## Useful server commands

| What | Command (in `~/seo`) |
|---|---|
| Add / change a login | `sudo docker compose exec app python dashboard_users.py add <user_id>` |
| Remove a login | `sudo docker compose exec app python dashboard_users.py remove <user_id>` |
| See errors | `sudo docker compose logs --tail 100 app` |
| Restart | `sudo docker compose restart` |
| Update after code changes | `sudo docker compose up -d --build` |
| Backup all data | `sudo docker run --rm -v seo_seo-data:/d -v $PWD:/b alpine tar czf /b/backup.tgz -C /d .` |

## Safety
- The `.env` file holds your keys: keep it only on the server; never share or paste it anywhere.
- Logins are stored as salted hashes; 5 wrong tries lock the login for a minute.
- HTTPS is automatic (Caddy). The dashboard is reachable only through your address with a login.
- To remove YouTube permission at any time: myaccount.google.com/permissions.
