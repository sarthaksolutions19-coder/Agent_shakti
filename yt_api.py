"""YouTube Data API v3 for the online dashboard (official API, owner permission given once).

Only Description and Tags are ever changed. Every update re-reads the live snippet first and sends back
title, category and languages unchanged; the thumbnail is never touched (no code for it exists).
"""
import json
import os
import re
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

DATA = Path(os.environ.get("SEO_DATA_DIR", Path(__file__).resolve().parent))
TOKEN = DATA / "youtube_token.json"
PENDING = DATA / "oauth_pending.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]


# ---------------------------------------------------------------- permission (one time)
def _client_config():
    cid, secret = os.environ.get("GOOGLE_CLIENT_ID"), os.environ.get("GOOGLE_CLIENT_SECRET")
    if not cid or not secret:
        raise RuntimeError("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set on the server")
    return {"web": {"client_id": cid, "client_secret": secret,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token"}}


def redirect_uri():
    return os.environ.get("PUBLIC_URL", "http://localhost:8501").rstrip("/") + "/"


def start_connect():
    """Return the Google sign-in URL; state + PKCE verifier are kept on disk for the redirect back."""
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, redirect_uri=redirect_uri())
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true")
    PENDING.write_text(json.dumps({"state": state, "verifier": flow.code_verifier}), encoding="utf-8")
    return url


def finish_connect(code, state):
    p = json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else {}
    if not p or p.get("state") != state:
        raise RuntimeError("Google sign-in did not match this dashboard (state mismatch). Try again.")
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, redirect_uri=redirect_uri(), state=state)
    flow.code_verifier = p.get("verifier")
    flow.fetch_token(code=code)
    TOKEN.write_text(flow.credentials.to_json(), encoding="utf-8")
    PENDING.unlink(missing_ok=True)


def disconnect():
    TOKEN.unlink(missing_ok=True)


def _creds():
    if not TOKEN.exists():
        return None
    c = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if c.expired and c.refresh_token:
        c.refresh(Request())
        TOKEN.write_text(c.to_json(), encoding="utf-8")
    return c if c.valid else None


def service():
    c = _creds()
    if not c:
        raise RuntimeError("YouTube is not connected. Open Settings → Connect YouTube.")
    return build("youtube", "v3", credentials=c, cache_discovery=False)


def connected_channel():
    try:
        r = service().channels().list(part="snippet,contentDetails", mine=True).execute()
        items = r.get("items", [])
        return items[0] if items else None
    except Exception:
        return None


# ---------------------------------------------------------------- reading
def iso_duration(s):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def my_videos(limit=50):
    yt = service()
    ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="snippet,status", playlistId=uploads, maxResults=min(limit, 50)).execute()
    return [{"id": i["snippet"]["resourceId"]["videoId"], "title": i["snippet"]["title"],
             "published": i["snippet"].get("publishedAt", "")[:10],
             "privacy": i.get("status", {}).get("privacyStatus", "")} for i in items.get("items", [])]


def get_video(video_id):
    r = service().videos().list(part="snippet,contentDetails,status", id=video_id).execute()
    if not r.get("items"):
        raise RuntimeError("Video not found on your channel (or YouTube not connected to the right channel).")
    return r["items"][0]


def _srt_to_lines(srt):
    lines = []
    for block in re.split(r"\n\s*\n", srt.replace("\r", "").strip()):
        rows = block.split("\n")
        ts = next((r for r in rows if "-->" in r), None)
        if not ts:
            continue
        h, m, s = re.match(r"(\d+):(\d+):(\d+)", ts).groups()
        sec = int(h) * 3600 + int(m) * 60 + int(s)
        text = " ".join(r for r in rows[rows.index(ts) + 1:]).strip()
        if text:
            lines.append((sec, text))
    return lines


def get_captions(video_id):
    """Return (kind, lang, [(sec, text)]) from the owner's caption tracks. Marathi first."""
    yt = service()
    tracks = yt.captions().list(part="snippet", videoId=video_id).execute().get("items", [])
    if not tracks:
        return None, None, []

    def rank(t):
        sn = t["snippet"]
        lang = sn.get("language", "")
        return (0 if lang.startswith("mr") else 1, 0 if sn.get("trackKind") == "standard" else 1)

    best = sorted(tracks, key=rank)[0]
    raw = yt.captions().download(id=best["id"], tfmt="srt").execute()
    srt = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    kind = "manual" if best["snippet"].get("trackKind") == "standard" else "auto"
    return kind, best["snippet"].get("language"), _srt_to_lines(srt)


# ---------------------------------------------------------------- writing (description + tags only)
def update_description_and_tags(video_id, description, tags):
    yt = service()
    live = get_video(video_id)["snippet"]
    snippet = {"title": live["title"], "categoryId": live["categoryId"], "description": description,
               "tags": tags if tags is not None else live.get("tags", [])}
    for keep in ("defaultLanguage", "defaultAudioLanguage"):
        if live.get(keep):
            snippet[keep] = live[keep]
    yt.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()
    after = get_video(video_id)["snippet"]
    problems = []
    if after["title"] != live["title"]:
        problems.append("title changed")
    if after.get("description", "").strip() != description.strip():
        problems.append("description on YouTube differs from the approved one")
    return after, problems
