"""Notifications: a Windows pop-up on this PC plus a log the dashboard shows (bell 🔔)."""
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SEO_DATA_DIR", ROOT))
LOG = DATA / "notifications.json"
KEEP = 200


def _escape(s):
    return s.replace("'", "''").replace("\n", " ")[:250]


def popup(title, text):
    """Windows tray balloon; silently skipped if PowerShell is unavailable."""
    if os.name != "nt" or os.environ.get("SEO_NO_POPUP"):
        return
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing;"
        "$n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Information;"
        f"$n.BalloonTipTitle = '{_escape(title)}'; $n.BalloonTipText = '{_escape(text)}';"
        "$n.Visible = $true; $n.ShowBalloonTip(8000); Start-Sleep -Seconds 9; $n.Dispose()"
    )
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def notify(kind, title, text, video_id=None):
    """kind: live | attention | waiting | info"""
    if os.environ.get("SEO_NO_NOTIFY"):  # the online pipeline sends its own, clearer notifications
        return
    try:
        log = json.loads(LOG.read_text(encoding="utf-8"))
    except Exception:
        log = []
    log.insert(0, {"time": datetime.now().isoformat(timespec="seconds"), "kind": kind,
                   "title": title, "text": text, "video_id": video_id, "read": False})
    LOG.write_text(json.dumps(log[:KEEP], ensure_ascii=False, indent=2), encoding="utf-8")
    popup(f"Shakti Creation SEO – {title}", text)
    email(f"Shakti Creation SEO – {title}", text)


def email(subject, body):
    """Send an email if SMTP settings exist (online server). Never raises."""
    host, to = os.environ.get("SMTP_HOST"), os.environ.get("NOTIFY_EMAIL_TO")
    if not host or not to:
        return
    import smtplib
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, os.environ.get("SMTP_FROM") or os.environ["SMTP_USER"], to
    url = os.environ.get("PUBLIC_URL", "")
    msg.set_content(body + (f"\n\nOpen the dashboard: {url}" if url else ""))
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=20) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    except Exception as e:  # a mail problem must never stop the SEO work
        print(f"email failed: {e}")


def load():
    try:
        return json.loads(LOG.read_text(encoding="utf-8"))
    except Exception:
        return []


def mark_all_read():
    log = load()
    for n in log:
        n["read"] = True
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
