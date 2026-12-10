"""Shakti Creation – ONLINE YouTube SEO dashboard (runs on the cloud server).

Log in from any laptop or phone with your user ID and password. The server reads your videos through the
YouTube Data API, Claude writes the Marathi SEO, every rule is checked, and nothing reaches YouTube until
you click Approve. Run:  streamlit run web_app.py
"""
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

import streamlit as st

import dashboard_users as users
import notify
import pipeline
import yt_api
from yt_seo_agent import WORK, yt_suggestions

CHANNEL_URL = "https://www.youtube.com/@ShaktiCreation-Ai"
BRAND_TAGS = ["Shakti Creation", "ShaktiCreation", "SHAKTI enterprises"]
PRICE = {"input": 4.0, "output": 20.0, "cache_read": 0.20}  # USD per 1M tokens, Claude Opus 5.5 (estimate)

st.set_page_config(page_title="Shakti Creation – YouTube SEO", page_icon="📈", layout="wide")
st.markdown("""
<style>
.big-card {border:1px solid #e5e7eb;border-radius:14px;padding:18px 20px;background:#fff}
.big-card .n {font-size:34px;font-weight:700;line-height:1.1}
.big-card .l {color:#6b7280;font-size:15px}
.tip {border-left:4px solid #f59e0b;background:#fffbeb;padding:10px 14px;border-radius:8px;margin:6px 0}
.ok  {border-left:4px solid #10b981;background:#ecfdf5;padding:10px 14px;border-radius:8px;margin:6px 0}
.bad {border-left:4px solid #ef4444;background:#fef2f2;padding:10px 14px;border-radius:8px;margin:6px 0}
</style>""", unsafe_allow_html=True)

# ================================================================ Google redirect back (before login)
qp = st.query_params
if "code" in qp and "state" in qp:
    try:
        yt_api.finish_connect(qp["code"], qp["state"])
        st.session_state["flash"] = ("ok", "YouTube connected. Please log in again.")
    except Exception as e:
        st.session_state["flash"] = ("bad", f"YouTube connection failed: {e}")
    st.query_params.clear()


def box(level, text):
    html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    st.markdown(f"<div class='{level}'>{html}</div>", unsafe_allow_html=True)


# ================================================================ login
def login_page():
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown("## 📈 Shakti Creation")
        st.caption("YouTube SEO dashboard · कृपया लॉगिन करा")
        if "flash" in st.session_state:
            box(*st.session_state.pop("flash"))
        if not users.load():
            st.warning("No login exists yet. On the server run:\n\n"
                       "`docker compose exec app python dashboard_users.py add <your_user_id>`")
            st.stop()
        if time.time() < st.session_state.get("locked_until", 0):
            st.error(f"Too many wrong tries. Wait {int(st.session_state['locked_until'] - time.time())} seconds.")
            st.stop()
        with st.form("login"):
            uid = st.text_input("User ID")
            pw = st.text_input("Password", type="password")
            go = st.form_submit_button("Log in", type="primary", use_container_width=True)
        if go:
            if users.check(uid, pw):
                st.session_state.update(user=uid.strip().lower(), tries=0)
                st.rerun()
            st.session_state["tries"] = st.session_state.get("tries", 0) + 1
            if st.session_state["tries"] >= 5:
                st.session_state.update(locked_until=time.time() + 60, tries=0)
            st.error("Wrong user ID or password.")
    st.stop()


if "user" not in st.session_state:
    login_page()


# ================================================================ helpers
def rj(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def rt(p):
    p = Path(p)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def videos():
    if not WORK.exists():
        return []
    return sorted([p for p in WORK.iterdir() if p.is_dir() and (p / "job.json").exists()],
                  key=lambda p: (rj(p / "job.json", {}) or {}).get("updated", ""), reverse=True)


STATUS = {
    "running": ("⏳", "Working…"),
    "awaiting_approval": ("🟠", "Waiting for your approval"),
    "live": ("🟢", "Live on YouTube"),
    "reverted": ("↩️", "Original restored on YouTube"),
    "edited": ("🟣", "Edited – approve to publish"),
    "failed": ("🔴", "Needs attention"),
    "no_captions": ("🔴", "No captions yet"),
}


def status_key(d):
    j = rj(d / "job.json", {}) or {}
    s = j.get("state", "failed")
    if s == "running":
        return "running" if pipeline.is_running(d.name) else "failed"  # not running = server restarted mid-job
    if s == "live" and rt(d / "final_description.txt").strip() != rt(d / "live_description.txt").strip():
        return "edited"
    return s


def title_of(d):
    return (rj(d / "meta.json", {}) or {}).get("title", d.name)


def label(d):
    return f"{STATUS.get(status_key(d), ('⚪', ''))[0]} {title_of(d)[:70]}"


def cost(usage):
    return sum(usage.get(k, 0) * PRICE[k] / 1e6 for k in PRICE)


def versions(d):
    h = d / "history"
    return sorted((p.name for p in h.iterdir() if p.is_dir()), reverse=True) if h.exists() else []


def video_id_from(text):
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/|/embed/)([A-Za-z0-9_-]{11})", text)
    if m:
        return m.group(1)
    return text.strip() if re.fullmatch(r"[A-Za-z0-9_-]{11}", text.strip()) else None


def show_checks(out):
    for line in out.splitlines():
        icon = {"PASS": "✅", "FAIL": "❌", "WARN": "⚠️"}.get(line[:4])
        if icon:
            st.markdown(f"{icon} {line[6:]}")
        elif line.startswith("STOP"):
            st.error(line)


def suggestions_for(d):
    out = []
    meta = rj(d / "meta.json", {}) or {}
    draft = rj(d / "draft.json", {}) or {}
    final = rt(d / "final_description.txt")
    original = rt(d / "original_description.txt")
    k = status_key(d)
    j = rj(d / "job.json", {}) or {}
    if k == "awaiting_approval":
        out.append(("tip", "Ready. Check **Old vs new**, then click **Approve & publish**."))
    if k == "edited":
        out.append(("tip", "You changed it after it went live. Click **Approve & publish** to update YouTube."))
    if k == "live":
        out.append(("ok", "YouTube shows the latest approved version."))
    if k == "reverted":
        out.append(("ok", "The original description and tags are back on YouTube. To publish an AI version "
                          "again, pick it in **History** and approve it, or click **Run SEO again**."))
        return out
    if k == "no_captions":
        out.append(("bad", "YouTube has not made captions yet. Click **Run SEO again** in a few hours."))
        return out
    if k == "failed":
        out.append(("bad", f"Stopped: {j.get('error') or 'the server restarted during the job'}. "
                           "Click **Run SEO again**."))
    if j.get("quality"):
        out.append(("ok", f"Claude's quality check: {j['quality']}"))
    if final:
        n = len(final)
        if n < 1700:
            out.append(("tip", f"Description is {n} characters (target 1,700–2,000). Ask Claude to add one or "
                               "two summary lines with real search phrases."))
        title = meta.get("title", "")
        words = set(re.findall(r"\w+", title.lower()))
        if draft.get("topics") and not any(set(re.findall(r"\w+", t.lower())) & words for t in draft["topics"]):
            out.append(("tip", "Your real title shares no words with the searched phrases. The title is the "
                               "strongest signal – consider using the suggested title yourself in YouTube Studio."))
        if len(title) > 70:
            out.append(("tip", f"Real title is {len(title)} characters; search results cut it near 70."))
        if re.search(r"[०-९]{1,2}:[०-९]{2}", original):
            out.append(("ok", "Old timestamps used Marathi digits (YouTube chapters ignore them). New ones use 0-9."))
        if draft.get("tags") is not None:
            left = 500 - len(",".join(draft["tags"]))
            if left > 60:
                out.append(("tip", f"{left} characters free in Tags – see **Keyword ideas** for more."))
    return out


# ================================================================ sidebar
vids = videos()
notes = notify.load()
unread = sum(not n.get("read") for n in notes)
waiting = sum(status_key(p) in ("awaiting_approval", "edited") for p in vids)

st.sidebar.markdown("## 📈 Shakti Creation")
st.sidebar.caption(f"Logged in as **{st.session_state['user']}**")
if "goto" in st.session_state:  # jump to a page requested by a button in the previous run
    st.session_state["page"] = st.session_state.pop("goto")
PAGES = ["🏠 Home", "➕ New SEO", "🎬 Videos", "🔍 Keyword ideas", "🔔 Notifications", "⚙️ Settings", "❓ Help"]
page = st.sidebar.radio("Menu", PAGES, key="page", label_visibility="collapsed",
                        format_func=lambda x: f"{x} ({unread})" if x == "🔔 Notifications" else x)
if waiting:
    st.sidebar.warning(f"{waiting} video(s) waiting for your approval")
st.sidebar.divider()
st.sidebar.link_button("Open channel", CHANNEL_URL, use_container_width=True)
if st.sidebar.button("Log out", use_container_width=True):
    st.session_state.clear()
    st.rerun()


def card(col, n, text):
    col.markdown(f"<div class='big-card'><div class='n'>{n}</div><div class='l'>{text}</div></div>",
                 unsafe_allow_html=True)


def open_video(vid):
    st.session_state["video"] = vid
    st.session_state["goto"] = "🎬 Videos"


# ================================================================ home
if page == "🏠 Home":
    st.title("नमस्कार 🙏")
    st.caption("Your YouTube SEO at a glance")
    keys = [status_key(p) for p in vids]
    c = st.columns(4)
    card(c[0], len(vids), "Videos worked on")
    card(c[1], keys.count("live"), "🟢 Live on YouTube")
    card(c[2], keys.count("awaiting_approval") + keys.count("edited"), "🟠 Waiting for your approval")
    card(c[3], keys.count("running"), "⏳ Working now")
    st.markdown("### What to do next")
    todo = []
    for p in vids:
        k = status_key(p)
        if k in ("awaiting_approval", "edited"):
            todo.append(("tip", f"**{title_of(p)[:60]}** – {STATUS[k][1]}. Open it in **Videos**."))
        elif k in ("failed", "no_captions"):
            todo.append(("bad", f"**{title_of(p)[:60]}** – {STATUS[k][1]}."))
    if not yt_api.TOKEN.exists():
        todo.insert(0, ("bad", "YouTube is not connected yet. Open **Settings → Connect YouTube**."))
    if not todo:
        todo.append(("ok", "All done. Upload a video, wait for captions, then open **New SEO**."))
    for lvl, t in todo:
        box(lvl, t)
    st.markdown("### All videos")
    if vids:
        st.dataframe([{"Status": " ".join(STATUS.get(status_key(p), ("", ""))), "Video": title_of(p),
                       "Characters": len(rt(p / "final_description.txt")) or None,
                       "AI cost (est.)": f"${cost((rj(p / 'job.json', {}) or {}).get('usage', {})):.2f}",
                       "Link": f"https://youtu.be/{p.name}"} for p in vids],
                     use_container_width=True, hide_index=True,
                     column_config={"Link": st.column_config.LinkColumn("Link")})
    else:
        st.info("No videos yet. Open **➕ New SEO**.")
    st.markdown("### Latest notifications")
    for n in notes[:5]:
        st.markdown(f"{'🔵' if not n.get('read') else '▫️'} **{n['title']}** – {n['text']}  "
                    f"<span style='color:#9ca3af'>{n['time'].replace('T', ' ')}</span>", unsafe_allow_html=True)

# ================================================================ new SEO
elif page == "➕ New SEO":
    st.title("➕ New SEO")
    st.caption("Pick one of your videos (or paste a link). The server reads it, Claude writes the Marathi SEO, "
               "every rule is checked, and you approve before anything changes on YouTube.")
    if not yt_api.TOKEN.exists():
        box("bad", "YouTube is not connected yet. Open **Settings → Connect YouTube** first.")
        st.stop()
    link = st.text_input("Paste a video link", placeholder="https://youtu.be/...")
    if st.button("🚀 Start SEO", type="primary") and link:
        vid = video_id_from(link)
        if not vid:
            st.error("That does not look like a YouTube video link.")
        elif pipeline.start_seo(vid):
            open_video(vid)
            st.rerun()
        else:
            st.warning("This video is already being worked on.")
    st.markdown("#### Or choose from your latest uploads")
    try:
        mine = yt_api.my_videos(25)
    except Exception as e:
        mine = []
        st.error(f"Could not read your channel: {e}")
    done = {p.name: status_key(p) for p in vids}
    for v in mine:
        a, b, c = st.columns([6, 2, 2])
        a.markdown(f"**{v['title']}**  \n<span style='color:#9ca3af'>{v['published']} · {v['privacy']}</span>",
                   unsafe_allow_html=True)
        k = done.get(v["id"])
        b.markdown(" ".join(STATUS[k]) if k in STATUS else "—")
        if k == "running":
            c.button("Working…", key=f"s{v['id']}", disabled=True)
        elif c.button("Start SEO" if not k else "Open", key=f"s{v['id']}"):
            if not k:
                pipeline.start_seo(v["id"])
            open_video(v["id"])
            st.rerun()

# ================================================================ videos
elif page == "🎬 Videos":
    if not vids:
        st.info("No videos yet. Open **➕ New SEO**.")
        st.stop()
    ids = [p.name for p in vids]
    if st.session_state.get("video") not in ids:
        st.session_state["video"] = ids[0]
    vid = st.selectbox("Choose a video", ids, key="video", format_func=lambda i: label(WORK / i))
    d = WORK / vid
    meta = rj(d / "meta.json", {}) or {}
    orig_meta = rj(d / "original_meta.json", meta) or {}

    st.title(meta.get("title", vid))

    @st.fragment(run_every="3s")
    def live_status():
        k = status_key(d)
        j = rj(d / "job.json", {}) or {}
        if k == "running":
            st.info(f"⏳ {j.get('step') or 'Working…'}  (this page updates by itself)")
            st.session_state["was_running"] = True
        elif st.session_state.pop("was_running", False):
            st.rerun(scope="app")
        else:
            icon, txt = STATUS.get(k, ("⚪", k))
            dur = meta.get("duration") or 0
            st.caption(f"{icon} {txt} · {dur // 60}:{dur % 60:02d} min · captions: {meta.get('caption_kind') or '-'}"
                       f" · AI cost so far ≈ ${cost(j.get('usage', {})):.2f} · [Watch](https://youtu.be/{vid})")

    live_status()
    k = status_key(d)
    if k == "running":
        st.stop()

    with st.expander("💡 Suggestions for this video", expanded=True):
        for lvl, tip in suggestions_for(d):
            box(lvl, tip)

    a, b, c = st.columns(3)
    if a.button("✅ Approve & publish", type="primary", use_container_width=True,
                disabled=k not in ("awaiting_approval", "edited")):
        pipeline.start_approve(vid)
        st.rerun()
    if b.button("🔁 Run SEO again", use_container_width=True):
        pipeline.start_seo(vid)
        st.rerun()
    with c.popover("↩️ Revert to original", use_container_width=True):
        st.write("Puts the description and tags back exactly as they were before the agent.")
        if st.button("Yes, revert on YouTube"):
            pipeline.start_revert(vid)
            st.rerun()

    t_cmp, t_edit, t_hist, t_tx = st.tabs(["📄 Old vs new", "✏️ Edit & improve", "🕘 History", "📝 Transcript"])

    with t_cmp:
        original, final = rt(d / "original_description.txt"), rt(d / "final_description.txt")
        x, y = st.columns(2)
        x.markdown(f"**Before** · {len(original)} characters")
        x.text_area("before", original, height=460, disabled=True, label_visibility="collapsed")
        y.markdown(f"**After** · {len(final)} characters")
        y.text_area("after", final or "(not ready yet)", height=460, disabled=True, label_visibility="collapsed")
        draft = rj(d / "draft.json", {}) or {}
        if k == "reverted":
            st.caption("Tags on YouTube are the original ones: " + ", ".join(orig_meta.get("tags", [])))
        elif draft.get("tags") is not None:
            old_tags, new_tags = orig_meta.get("tags", []), draft["tags"]
            ol, nl = [t.lower() for t in old_tags], [t.lower() for t in new_tags]
            reasons = draft.get("removed_tag_reasons", {})
            st.markdown(f"**Tags** · {len(','.join(new_tags))}/500 characters")
            p1, p2, p3 = st.columns(3)
            p1.markdown("✅ **Kept**\n\n" + ("\n".join(f"- {t}" for t in new_tags if t.lower() in ol) or "-"))
            p2.markdown("➕ **Added**\n\n" + ("\n".join(f"- {t}" for t in new_tags if t.lower() not in ol) or "-"))
            p3.markdown("➖ **Removed**\n\n" + ("\n".join(f"- {t} – _{reasons.get(t, '')}_"
                                                        for t in old_tags if t.lower() not in nl) or "-"))

    with t_edit:
        draft = rj(d / "draft.json")
        if not draft:
            st.info("No draft yet.")
        else:
            st.markdown("#### 🤖 Ask Claude to improve it")
            note = st.text_input("What should change?", placeholder="e.g. summary shorter, add the fort name")
            if st.button("Send to Claude") and note.strip():
                pipeline.start_improve(vid, note.strip())
                st.rerun()
            st.divider()
            st.markdown("#### ✏️ Or edit it yourself")
            with st.form("edit"):
                title = st.text_input("Suggested title (first line; your real title never changes)",
                                      draft.get("suggested_title", ""), max_chars=100)
                summary = st.text_area("Summary", draft.get("summary", ""), height=130)
                l, r = st.columns(2)
                ts_text = l.text_area("Timestamps – one per line, like 1:15 बाजीराव पेशवे",
                                      "\n".join(f"{t['time']} {t['label']}" for t in draft.get("timestamps", [])),
                                      height=220)
                topics = r.text_area("Search phrases – one per line (4 to 10)",
                                     "\n".join(draft.get("topics", [])), height=220)
                hashtags = st.text_input("Hashtags – 3 to 5", " ".join(draft.get("hashtags", [])))
                tags = st.text_area("Tags – one per line", "\n".join(draft.get("tags") or []), height=180)
                saved = st.form_submit_button("💾 Save & check", type="primary")
            if saved:
                new = dict(draft)
                new.update(suggested_title=title.strip(), summary=summary.strip(), hashtags=hashtags.split(),
                           topics=[x.strip() for x in topics.splitlines() if x.strip()],
                           tags=[x.strip() for x in tags.splitlines() if x.strip()])
                new["timestamps"] = [{"time": ln.strip().partition(" ")[0],
                                      "label": ln.strip().partition(" ")[2].strip()}
                                     for ln in ts_text.splitlines() if ln.strip()]
                rs = new.setdefault("removed_tag_reasons", {})
                low = [t.lower() for t in new["tags"]]
                for t in orig_meta.get("tags", []):
                    if t.lower() not in low and t not in rs:
                        rs[t] = f"removed by {st.session_state['user']} in dashboard"
                backup = (d / "draft.json").read_text(encoding="utf-8")
                (d / "draft.json").write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
                ok, out = pipeline.agent("build", vid)
                with st.expander("Rule check results", expanded=not ok):
                    show_checks(out)
                if ok:
                    pipeline.mark_ready(vid)
                    st.success("Saved and checked. Click **Approve & publish** at the top when you are happy.")
                else:
                    (d / "draft.json").write_text(backup, encoding="utf-8")
                    pipeline.agent("build", vid)
                    st.error("Not saved – fix the ❌ items. Your previous version is unchanged.")

    with t_hist:
        live_txt = rt(d / "live_description.txt").strip()
        vers = versions(d)
        if not vers:
            st.info("No versions yet.")
        for v in vers:
            body = rt(d / "history" / v / "final_description.txt")
            when = datetime.strptime(v, "%Y%m%d-%H%M%S").strftime("%d %b %Y, %I:%M %p")
            with st.expander(when + ("  · 🟢 live" if live_txt and body.strip() == live_txt else "")
                             + f"  · {len(body)} characters"):
                st.text_area("v", body, height=260, disabled=True, label_visibility="collapsed", key=f"t{v}")
                if st.button("Use this version", key=f"b{v}"):
                    ok, out = pipeline.agent("use-version", vid, v)
                    if ok:
                        pipeline.mark_ready(vid)
                        st.success("Brought back. Click **Approve & publish** to put it on YouTube.")
                    else:
                        show_checks(out)

    with t_tx:
        corrected = rt(d / "transcript_corrected.txt")
        st.caption("Corrected transcript" if corrected else "Raw captions")
        st.text_area("tx", corrected or rt(d / "transcript_raw.txt"), height=420, disabled=True,
                     label_visibility="collapsed")
        corr = rj(d / "corrections.json", {}) or {}
        if corr:
            st.markdown(f"**Corrections ({len(corr)})**")
            st.dataframe([{"Caption had": a_, "Corrected to": b_} for a_, b_ in corr.items()],
                         hide_index=True, use_container_width=True)
        unclear = (rj(d / "review.json", {}) or {}).get("unclear", [])
        if unclear:
            st.caption("Unclear words (never used anywhere): " + ", ".join(unclear))

# ================================================================ keyword ideas
elif page == "🔍 Keyword ideas":
    st.title("🔍 Keyword ideas")
    st.caption("What people really type in YouTube search – try Marathi, Roman Marathi and English.")
    q = st.text_input("Type a topic", placeholder="रायगड किल्ला")
    if q.strip():
        cols = st.columns(3)
        for col, variant in zip(cols, [q.strip(), q.strip() + " in marathi", q.strip() + " इतिहास"]):
            with col:
                st.markdown(f"**{variant}**")
                try:
                    st.markdown("\n".join(f"- {s}" for s in yt_suggestions(variant)) or "_no suggestions_")
                except Exception as e:
                    st.error(f"Could not reach YouTube: {e}")
        st.info("Use only phrases your video really covers – that keeps the channel safe.")

# ================================================================ notifications
elif page == "🔔 Notifications":
    st.title("🔔 Notifications")
    st.caption("You also get each of these by email." if os.environ.get("SMTP_HOST") else
               "Email is not set up on the server yet (see Settings).")
    if notes and st.button("Mark all as read"):
        notify.mark_all_read()
        st.rerun()
    icons = {"live": "🟢", "attention": "🔴", "waiting": "🟠", "info": "ℹ️"}
    for n in notes:
        b = "**" if not n.get("read") else ""
        st.markdown(f"{icons.get(n['kind'], 'ℹ️')} {b}{n['title']}{b} – {n['text']}  "
                    f"<span style='color:#9ca3af'>{n['time'].replace('T', ' ')}</span>", unsafe_allow_html=True)
    if not notes:
        st.info("No notifications yet.")

# ================================================================ settings
elif page == "⚙️ Settings":
    st.title("⚙️ Settings")
    st.markdown("#### YouTube connection")
    ch = yt_api.connected_channel() if yt_api.TOKEN.exists() else None
    if ch:
        box("ok", f"Connected to **{ch['snippet']['title']}**. Only Description and Tags are ever changed, "
                  "and only after you click Approve.")
        if st.button("Disconnect YouTube"):
            yt_api.disconnect()
            st.rerun()
    else:
        box("tip", "Not connected. Click below and sign in with the Google account that owns Shakti Creation "
                   "(you type your Google password on Google's own page – never here).")
        try:
            st.link_button("🔗 Connect YouTube", yt_api.start_connect(), type="primary")
        except Exception as e:
            st.error(str(e))
    st.markdown("#### Email notifications")
    if os.environ.get("SMTP_HOST") and os.environ.get("NOTIFY_EMAIL_TO"):
        st.write(f"Emails go to **{os.environ['NOTIFY_EMAIL_TO']}**.")
        if st.button("Send a test email"):
            notify.notify("info", "Test", "Email notifications are working.")
            st.success("Sent (check your inbox and spam folder).")
    else:
        st.write("Not set up. Add the SMTP settings to the server's `.env` file (see the setup guide).")
    st.markdown("#### AI usage (estimate)")
    total = {"input": 0, "output": 0, "cache_read": 0}
    for p in vids:
        for kk, vv in ((rj(p / "job.json", {}) or {}).get("usage", {}) or {}).items():
            total[kk] = total.get(kk, 0) + vv
    st.write(f"All videos so far: about **${cost(total):.2f}** "
             f"({total['input']:,} input + {total['output']:,} output tokens). "
             "Your real bill is in the Anthropic Console.")
    st.markdown("#### Logins")
    st.write("User IDs: " + ", ".join(f"`{u}`" for u in users.load()))
    st.caption("Add or change a login on the server: `docker compose exec app python dashboard_users.py add <user_id>`")

# ================================================================ help
else:
    st.title("❓ How it works")
    st.markdown("""
1. **Upload** your video in YouTube Studio as usual (any privacy – the server can read your own private videos).
2. **Wait** a few hours so YouTube makes the Marathi captions.
3. Open **➕ New SEO**, pick the video, click **Start SEO**. It takes 1–3 minutes.
4. You get an email: **Ready for your approval**. Open the video, check **Old vs new**.
5. Happy? Click **✅ Approve & publish**. Only the Description and Tags change; the real title and thumbnail never do.
6. Want changes? **Edit & improve** – ask Claude in plain words, or edit it yourself.
7. Want to undo? **↩️ Revert to original**, or pick any saved version in **History**.
""")
