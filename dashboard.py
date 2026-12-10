"""Shakti Creation – YouTube SEO dashboard.

Login required (users made with: python dashboard_users.py add <user_id>).
The dashboard never changes YouTube by itself: changes become "pending actions" that Claude applies in
YouTube Studio when you say "apply dashboard changes".

Run:  python -m streamlit run dashboard.py
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import streamlit as st

import dashboard_users as users
import notify

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
AGENT = ROOT / "yt_seo_agent.py"
CHANNEL_URL = "https://www.youtube.com/@ShaktiCreation-Ai"
BRAND_TAGS = ["Shakti Creation", "ShaktiCreation", "SHAKTI enterprises"]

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


# ================================================================ login
def login_page():
    st.markdown("<br>", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        st.markdown("## 📈 Shakti Creation")
        st.caption("YouTube SEO dashboard · कृपया लॉगिन करा")
        if not users.load():
            st.warning("No login exists yet. On the main PC run:\n\n"
                       "`python dashboard_users.py add <your_user_id>`")
            st.stop()
        tries = st.session_state.get("tries", 0)
        locked_until = st.session_state.get("locked_until", 0)
        if time.time() < locked_until:
            st.error(f"Too many wrong tries. Wait {int(locked_until - time.time())} seconds.")
            st.stop()
        with st.form("login"):
            uid = st.text_input("User ID")
            pw = st.text_input("Password", type="password")
            go = st.form_submit_button("Log in", type="primary", use_container_width=True)
        if go:
            if users.check(uid, pw):
                st.session_state.update(user=uid.strip().lower(), tries=0)
                st.rerun()
            tries += 1
            st.session_state["tries"] = tries
            if tries >= 5:
                st.session_state.update(locked_until=time.time() + 60, tries=0)
            st.error("Wrong user ID or password.")
    st.stop()


if "user" not in st.session_state:
    login_page()


# ================================================================ helpers
def read_json(p, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def read_text(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def run_agent(*args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, str(AGENT), *args], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", env=env)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def set_pending(d, action, note=""):
    data = {"action": action, "note": note, "by": st.session_state["user"],
            "requested_at": datetime.now().isoformat(timespec="seconds")}
    (d / "pending_action.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    words = {"update": "send new description to YouTube", "restore_original": "revert to original",
             "improve": f"improve: {note}"}
    title = read_json(d / "meta.json", {}).get("title", d.name)
    notify.notify("waiting", "Waiting for Claude", f"{title[:60]}: {words.get(action, action)}. "
                  "Tell Claude: apply dashboard changes", d.name)


STATUS = {
    "waiting": ("🟠", "Waiting for Claude"),
    "attention": ("🔴", "Needs attention"),
    "live": ("🟢", "Live on YouTube"),
    "edited": ("🟣", "Edited, not on YouTube yet"),
    "ready": ("🔵", "Ready, not on YouTube yet"),
    "fetched": ("⚪", "Fetched, SEO not done"),
}


def status_key(d):
    if (d / "pending_action.json").exists():
        return "waiting"
    if read_json(d / "meta.json", {}).get("caption_kind") is None:
        return "attention"
    final, live = read_text(d / "final_description.txt").strip(), read_text(d / "live_description.txt").strip()
    if live and final == live:
        return "live"
    if live and final != live:
        return "edited"
    if final:
        return "ready"
    return "fetched"


def versions(d):
    h = d / "history"
    return sorted((p.name for p in h.iterdir() if p.is_dir()), reverse=True) if h.exists() else []


def all_videos():
    if not WORK.exists():
        return []
    return sorted([p for p in WORK.iterdir() if p.is_dir() and (p / "meta.json").exists()],
                  key=lambda p: p.stat().st_mtime, reverse=True)


def yt_suggest(q):
    url = ("https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=mr&gl=IN&q="
           + urllib.parse.quote(q))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data[1] if len(data) > 1 else []


def show_check_output(out):
    for line in out.splitlines():
        icon = {"PASS": "✅", "FAIL": "❌", "WARN": "⚠️"}.get(line[:4])
        if icon:
            st.markdown(f"{icon} {line[6:]}")
        elif line.startswith("STOP"):
            st.error(line)
        elif line.strip():
            st.caption(line)


def suggestions(d):
    """Plain-language tips: (level, text). level: ok | tip | bad"""
    out = []
    meta = read_json(d / "meta.json", {})
    draft = read_json(d / "draft.json", {}) or {}
    final = read_text(d / "final_description.txt")
    original = read_text(d / "original_description.txt")
    key = status_key(d)
    if meta.get("caption_kind") is None:
        out.append(("bad", "This video has no captions yet, so the agent stopped. Wait a few hours after "
                           "upload, then ask Claude to run it again."))
        return out
    if key == "waiting":
        out.append(("tip", "A change is waiting. Tell Claude: **apply dashboard changes**."))
    if key == "ready":
        out.append(("tip", "The new description is ready but not on YouTube. Click **Send to YouTube** in "
                           "the Edit tab."))
    if key == "edited":
        out.append(("tip", "You have edits that are not on YouTube yet. Click **Send to YouTube** in the "
                           "Edit tab."))
    if key == "live":
        out.append(("ok", "The description on YouTube matches the latest version."))
    if not final:
        out.append(("tip", "SEO not done yet. Tell Claude: **run my agent for YouTube SEO** with this link."))
        return out
    n = len(final)
    if n < 1700:
        out.append(("tip", f"Description is {n} characters (target 1,700–2,000). One or two more summary "
                           "lines that use real search phrases from the video can help."))
    elif n > 2000:
        out.append(("tip", f"Description is {n} characters; the target is up to 2,000 (limit 2,500)."))
    title = meta.get("title", "")
    topics = [t.lower() for t in draft.get("topics", [])]
    words = set(re.findall(r"\w+", title.lower()))
    if topics and not any(set(re.findall(r"\w+", t)) & words for t in topics):
        out.append(("tip", "Your real title shares no words with the searched phrases. The title is the "
                           "strongest search signal – consider using the suggested title in YouTube Studio."))
    if len(title) > 70:
        out.append(("tip", f"Real title is {len(title)} characters; search results usually cut it near 70."))
    if re.search(r"[०-९]{1,2}:[०-९]{2}", original):
        out.append(("ok", "Old description used Marathi digits in timestamps (YouTube chapters ignore them). "
                          "The new one uses 0-9, so chapters work."))
    tags = draft.get("tags")
    if tags is not None:
        left = 500 - len(",".join(tags))
        if left > 60:
            out.append(("tip", f"{left} characters are free in Tags. Use **Keyword ideas** to find more "
                               "matching tags."))
        miss = [b for b in BRAND_TAGS if b.lower() not in [t.lower() for t in tags]]
        if miss:
            out.append(("bad", f"Brand tags missing: {', '.join(miss)}"))
    if meta.get("caption_kind") == "auto" and not (d / "transcript_corrected.txt").exists():
        out.append(("bad", "Transcript is not corrected yet; Claude must correct it before SEO."))
    return out


# ================================================================ sidebar
videos = all_videos()
notes = notify.load()
unread = sum(not n.get("read") for n in notes)
waiting = sum(status_key(p) == "waiting" for p in videos)

st.sidebar.markdown("## 📈 Shakti Creation")
st.sidebar.caption(f"Logged in as **{st.session_state['user']}**")
page = st.sidebar.radio("Menu", ["🏠 Home", "🎬 Videos", "🔍 Keyword ideas", "🔔 Notifications", "❓ Help"],
                        key="page", label_visibility="collapsed",
                        format_func=lambda x: f"{x} ({unread})" if x == "🔔 Notifications" else x)
if waiting:
    st.sidebar.warning(f"{waiting} change(s) waiting.\n\nTell Claude: **apply dashboard changes**")
st.sidebar.divider()
st.sidebar.link_button("Open channel", CHANNEL_URL, use_container_width=True)
if st.sidebar.button("Log out", use_container_width=True):
    st.session_state.clear()
    st.rerun()


def box(level, text):
    html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    st.markdown(f"<div class='{level}'>{html}</div>", unsafe_allow_html=True)


def card(col, n, label):
    col.markdown(f"<div class='big-card'><div class='n'>{n}</div><div class='l'>{label}</div></div>",
                 unsafe_allow_html=True)


def video_label(p):
    icon = STATUS[status_key(p)][0]
    return f"{icon} {read_json(p / 'meta.json', {}).get('title', p.name)[:70]}"


# ================================================================ home
if page == "🏠 Home":
    st.title("नमस्कार 🙏")
    st.caption("Your YouTube SEO at a glance")
    counts = {k: sum(status_key(p) == k for p in videos) for k in STATUS}
    c = st.columns(4)
    card(c[0], len(videos), "Videos worked on")
    card(c[1], counts["live"], "🟢 Live on YouTube")
    card(c[2], counts["waiting"], "🟠 Waiting for Claude")
    card(c[3], counts["attention"] + counts["ready"] + counts["edited"], "🔵 Need your action")
    st.markdown("### What to do next")
    todo = []
    if waiting:
        todo.append(("tip", f"{waiting} change(s) waiting – tell Claude **apply dashboard changes**."))
    for p in videos:
        k = status_key(p)
        t = read_json(p / "meta.json", {}).get("title", p.name)[:60]
        if k in ("ready", "edited"):
            todo.append(("tip", f"**{t}** – {STATUS[k][1]}. Open it in Videos and send it."))
        if k == "attention":
            todo.append(("bad", f"**{t}** – no captions yet. Try again later."))
    if not todo:
        todo.append(("ok", "All done. Upload a new video, then tell Claude **run my agent for YouTube SEO** "
                           "with its link."))
    for lvl, txt in todo:
        box(lvl, txt)

    st.markdown("### All videos")
    if videos:
        st.dataframe([{"Status": " ".join(STATUS[status_key(p)]),
                       "Video": read_json(p / "meta.json", {}).get("title", p.name),
                       "Characters": len(read_text(p / "final_description.txt")) or None,
                       "Versions": len(versions(p)),
                       "Link": f"https://youtu.be/{p.name}"} for p in videos],
                     use_container_width=True, hide_index=True,
                     column_config={"Link": st.column_config.LinkColumn("Link")})
    else:
        st.info("No videos yet. Tell Claude: **run my agent for YouTube SEO** and paste a video link.")

    st.markdown("### Latest notifications")
    for n in notes[:5]:
        st.markdown(f"{'🔵' if not n.get('read') else '▫️'} **{n['title']}** – {n['text']}  "
                    f"<span style='color:#9ca3af'>{n['time'].replace('T', ' ')}</span>", unsafe_allow_html=True)
    if not notes:
        st.caption("No notifications yet.")

# ================================================================ videos
elif page == "🎬 Videos":
    if not videos:
        st.info("No videos yet. Tell Claude: **run my agent for YouTube SEO** and paste a video link.")
        st.stop()
    ids = [p.name for p in videos]
    pick = st.selectbox("Choose a video", ids, key="video",
                        format_func=lambda i: video_label(WORK / i))
    d = WORK / pick
    vid = d.name
    meta = read_json(d / "meta.json", {})
    orig_meta = read_json(d / "original_meta.json", meta)
    pending = read_json(d / "pending_action.json")

    st.title(meta.get("title", vid))
    icon, txt = STATUS[status_key(d)]
    dur = meta.get("duration") or 0
    st.caption(f"{icon} {txt} · {dur // 60}:{dur % 60:02d} min · captions: {meta.get('caption_kind') or 'none'} "
               f"· [Watch on YouTube](https://youtu.be/{vid})")
    if pending:
        st.warning(f"**Waiting for Claude:** {pending['action']}"
                   + (f" – “{pending['note']}”" if pending.get("note") else "")
                   + "\n\nTell Claude: **apply dashboard changes**")
        if st.button("Cancel this request"):
            (d / "pending_action.json").unlink()
            st.rerun()

    with st.expander("💡 Suggestions for this video", expanded=True):
        for lvl, tip in suggestions(d):
            box(lvl, tip)

    t_cmp, t_edit, t_hist, t_tx = st.tabs(["📄 Old vs new", "✏️ Edit", "🕘 History & revert", "📝 Transcript"])

    with t_cmp:
        original = read_text(d / "original_description.txt")
        final = read_text(d / "final_description.txt")
        a, b = st.columns(2)
        a.markdown(f"**Before** · {len(original)} characters")
        a.text_area("before", original, height=460, disabled=True, label_visibility="collapsed")
        b.markdown(f"**After** · {len(final)} characters")
        b.text_area("after", final or "(not built yet)", height=460, disabled=True, label_visibility="collapsed")
        draft = read_json(d / "draft.json", {}) or {}
        if draft.get("tags") is not None:
            old_tags, new_tags = orig_meta.get("tags", []), draft["tags"]
            ol, nl = [t.lower() for t in old_tags], [t.lower() for t in new_tags]
            reasons = draft.get("removed_tag_reasons", {})
            st.markdown(f"**Tags** · {len(','.join(new_tags))}/500 characters")
            x, y, z = st.columns(3)
            x.markdown("✅ **Kept**\n\n" + ("\n".join(f"- {t}" for t in new_tags if t.lower() in ol) or "-"))
            y.markdown("➕ **Added**\n\n" + ("\n".join(f"- {t}" for t in new_tags if t.lower() not in ol) or "-"))
            z.markdown("➖ **Removed**\n\n" + ("\n".join(f"- {t} – _{reasons.get(t, '')}_"
                                                       for t in old_tags if t.lower() not in nl) or "-"))

    with t_edit:
        draft = read_json(d / "draft.json")
        if not draft:
            st.info("No draft yet. Claude writes the first one when the agent runs on this video.")
        else:
            st.caption("Change anything, then **Save & check**. Rules are checked first. Nothing goes to "
                       "YouTube until you click **Send to YouTube**.")
            with st.form("edit"):
                title = st.text_input("Suggested title (first line of description; real title never changes)",
                                      draft.get("suggested_title", ""), max_chars=100)
                summary = st.text_area("Summary", draft.get("summary", ""), height=130)
                l, r = st.columns(2)
                ts_text = l.text_area("Timestamps – one per line, like 1:15 बाजीराव पेशवे",
                                      "\n".join(f"{t['time']} {t['label']}" for t in draft.get("timestamps", [])),
                                      height=220)
                topics = r.text_area("Search phrases – one per line (4 to 10)",
                                     "\n".join(draft.get("topics", [])), height=220)
                hashtags = st.text_input("Hashtags – 3 to 5, with spaces between", " ".join(draft.get("hashtags", [])))
                tags = st.text_area("Tags – one per line", "\n".join(draft.get("tags") or []), height=180) \
                    if draft.get("tags") is not None else None
                saved = st.form_submit_button("💾 Save & check", type="primary")
            if saved:
                new = dict(draft)
                new.update(suggested_title=title.strip(), summary=summary.strip(),
                           topics=[x.strip() for x in topics.splitlines() if x.strip()],
                           hashtags=hashtags.split())
                new["timestamps"] = [{"time": ln.strip().partition(" ")[0], "label": ln.strip().partition(" ")[2].strip()}
                                     for ln in ts_text.splitlines() if ln.strip()]
                if tags is not None:
                    new["tags"] = [x.strip() for x in tags.splitlines() if x.strip()]
                    old_l = [t.lower() for t in new["tags"]]
                    rs = new.setdefault("removed_tag_reasons", {})
                    for t in orig_meta.get("tags", []):
                        if t.lower() not in old_l and t not in rs:
                            rs[t] = f"removed by {st.session_state['user']} in dashboard"
                backup = (d / "draft.json").read_text(encoding="utf-8")
                (d / "draft.json").write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
                ok, out = run_agent("build", vid)
                with st.expander("Rule check results", expanded=not ok):
                    show_check_output(out)
                if ok:
                    st.success("Saved as a new version. Click **Send to YouTube** when you are happy.")
                else:
                    (d / "draft.json").write_text(backup, encoding="utf-8")
                    run_agent("build", vid)
                    st.error("Not saved – fix the ❌ items above. Your previous version is unchanged.")
            st.divider()
            a, b = st.columns(2)
            with a:
                st.markdown("#### 🚀 Send to YouTube")
                st.caption("Claude puts this version on YouTube when you say “apply dashboard changes”.")
                if st.button("Send this version", type="primary",
                             disabled=not (d / "final_description.txt").exists()):
                    set_pending(d, "update")
                    st.rerun()
            with b:
                st.markdown("#### 🤖 Ask Claude to improve it")
                note = st.text_input("What should change?", placeholder="e.g. summary shorter, add fort name")
                if st.button("Send request") and note.strip():
                    set_pending(d, "improve", note.strip())
                    st.rerun()

    with t_hist:
        vers = versions(d)
        live_txt = read_text(d / "live_description.txt").strip()
        st.markdown("#### ↩️ Go back to the original")
        st.caption("Puts back the description and tags exactly as they were before the agent.")
        if st.button("Revert to original"):
            set_pending(d, "restore_original")
            st.rerun()
        st.markdown("#### 🕘 Saved versions")
        if not vers:
            st.info("No versions yet.")
        for v in vers:
            body = read_text(d / "history" / v / "final_description.txt")
            when = datetime.strptime(v, "%Y%m%d-%H%M%S").strftime("%d %b %Y, %I:%M %p")
            with st.expander(f"{when}" + ("  · 🟢 live" if live_txt and body.strip() == live_txt else "")
                             + f"  · {len(body)} characters"):
                st.text_area("v", body, height=260, disabled=True, label_visibility="collapsed", key=f"t{v}")
                if st.button("Use this version", key=f"b{v}"):
                    ok, out = run_agent("use-version", vid, v)
                    if ok:
                        set_pending(d, "update", f"restored version {when}")
                        st.success("Brought back and sent – tell Claude: apply dashboard changes")
                    else:
                        show_check_output(out)

    with t_tx:
        corrected = read_text(d / "transcript_corrected.txt")
        st.caption("Corrected transcript" if corrected else "Raw captions (not corrected yet)")
        st.text_area("tx", corrected or read_text(d / "transcript_raw.txt"), height=460,
                     disabled=True, label_visibility="collapsed")
        corr = read_json(d / "corrections.json", {})
        if corr:
            st.markdown(f"**Corrections made ({len(corr)})**")
            st.dataframe([{"Caption had": k, "Corrected to": v} for k, v in corr.items()],
                         hide_index=True, use_container_width=True)

# ================================================================ keyword ideas
elif page == "🔍 Keyword ideas":
    st.title("🔍 Keyword ideas")
    st.caption("What people really type in YouTube search. Try Marathi, Roman Marathi and English – "
               "e.g. शनिवारवाडा, raigad killa, shivaji maharaj history in marathi.")
    q = st.text_input("Type a topic", placeholder="रायगड किल्ला")
    if q.strip():
        cols = st.columns(3)
        for col, variant in zip(cols, [q.strip(), q.strip() + " in marathi", q.strip() + " इतिहास"]):
            with col:
                st.markdown(f"**{variant}**")
                try:
                    res = yt_suggest(variant)
                    st.markdown("\n".join(f"- {s}" for s in res) or "_no suggestions_")
                except Exception as e:
                    st.error(f"Could not reach YouTube: {e}")
        st.info("Use only phrases that your video really covers – that is the rule that keeps the channel safe.")

# ================================================================ notifications
elif page.startswith("🔔"):
    st.title("🔔 Notifications")
    st.caption("You also get a Windows pop-up on the main PC for each of these.")
    if notes and st.button("Mark all as read"):
        notify.mark_all_read()
        st.rerun()
    icons = {"live": "🟢", "attention": "🔴", "waiting": "🟠", "info": "ℹ️"}
    for n in notes:
        st.markdown(f"{icons.get(n['kind'], 'ℹ️')} {'**' if not n.get('read') else ''}{n['title']}"
                    f"{'**' if not n.get('read') else ''} – {n['text']}  "
                    f"<span style='color:#9ca3af'>{n['time'].replace('T', ' ')}</span>", unsafe_allow_html=True)
    if not notes:
        st.info("No notifications yet.")

# ================================================================ help
else:
    st.title("❓ How it works")
    st.markdown("""
1. **Upload** your video in YouTube Studio as usual (Public, Unlisted or Scheduled).
2. **Wait** a few hours so YouTube makes the Marathi captions.
3. **Tell Claude:** `run my agent for YouTube SEO` and paste the link. Make sure you are signed in to
   YouTube Studio in the Claude app's browser.
4. Claude writes the new description and tags, checks every rule, saves it on YouTube and checks it again.
   You get a 🟢 notification.
5. **Want a change?** Open **Videos → Edit**, change it, **Save & check**, then **Send this version** –
   or type what to improve and click **Send request**.
6. **Want to undo?** Open **Videos → History & revert**: go back to the original or any saved version.
7. Anything you send waits as 🟠. Tell Claude: **apply dashboard changes**.

**Safety:** the real title and thumbnail are never changed, old links are always kept, every version is saved.
""")
