"""Online pipeline: runs the whole SEO workflow in the background on the server.

States (work/<id>/job.json): running → awaiting_approval → live      (or failed / no_captions)
Nothing reaches YouTube until the owner clicks Approve (update mode: show me first).
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import traceback
from datetime import datetime
from pathlib import Path

import ai_writer
import notify
import yt_api
from yt_seo_agent import GLOSSARY, WORK, extract_links, sec_to_ts, yt_suggestions

ROOT = Path(__file__).resolve().parent
AGENT = ROOT / "yt_seo_agent.py"
_LOCK = threading.Lock()
_RUNNING = set()


# ---------------------------------------------------------------- helpers
def now():
    return datetime.now().isoformat(timespec="seconds")


def rj(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def wj(p, data):
    Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def agent(*args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "SEO_NO_POPUP": "1", "SEO_NO_NOTIFY": "1"}
    r = subprocess.run([sys.executable, str(AGENT), *args], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env=env)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def job(vid):
    return rj(WORK / vid / "job.json", {}) or {}


def set_job(vid, **kw):
    d = WORK / vid
    d.mkdir(parents=True, exist_ok=True)
    j = job(vid)
    j.update(kw, updated=now())
    wj(d / "job.json", j)
    return j


def add_cost(vid, usage):
    j = job(vid)
    u = j.get("usage", {"input": 0, "output": 0, "cache_read": 0})
    for k in u:
        u[k] += usage.get(k, 0)
    set_job(vid, usage=u)


def title_of(vid):
    return (rj(WORK / vid / "meta.json", {}) or {}).get("title", vid)[:70]


def is_running(vid):
    return vid in _RUNNING


def _start(vid, fn, *args):
    with _LOCK:
        if vid in _RUNNING:
            return False
        _RUNNING.add(vid)

    def run():
        try:
            fn(vid, *args)
        except Exception as e:
            set_job(vid, state="failed", step="", error=str(e), trace=traceback.format_exc()[-2000:])
            notify.notify("attention", "SEO stopped", f"{title_of(vid)}: {e}", vid)
        finally:
            _RUNNING.discard(vid)

    threading.Thread(target=run, daemon=True).start()
    return True


# ---------------------------------------------------------------- full SEO run
def start_seo(vid):
    return _start(vid, _seo)


def _seo(vid):
    d = WORK / vid
    d.mkdir(parents=True, exist_ok=True)
    set_job(vid, state="running", step="Reading the video from YouTube", error=None, started=now())
    v = yt_api.get_video(vid)
    sn = v["snippet"]
    desc = sn.get("description", "")
    if not (d / "original_description.txt").exists():
        (d / "original_description.txt").write_text(desc, encoding="utf-8")
    meta = {"id": vid, "title": sn["title"], "duration": yt_api.iso_duration(v["contentDetails"]["duration"]),
            "channel": sn.get("channelTitle"), "tags": sn.get("tags", []), "category": sn.get("categoryId"),
            "language": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage"),
            "privacy": v.get("status", {}).get("privacyStatus")}

    set_job(vid, step="Downloading Marathi captions")
    kind, lang, lines = yt_api.get_captions(vid)
    meta.update(caption_kind=kind, caption_lang=lang)
    wj(d / "meta.json", meta)
    if not (d / "original_meta.json").exists():
        wj(d / "original_meta.json", meta)
    original = (d / "original_description.txt").read_text(encoding="utf-8")
    links = extract_links(original)
    wj(d / "links.json", links)
    if not lines:
        set_job(vid, state="no_captions", step="")
        notify.notify("attention", "No captions yet",
                      f"{meta['title'][:70]}: YouTube has not made captions yet. Try again in a few hours.", vid)
        return
    raw = "\n".join(f"[{sec_to_ts(t)}] {txt}" for t, txt in lines)
    (d / "transcript_raw.txt").write_text(raw, encoding="utf-8")

    set_job(vid, step="Claude is reading and correcting the transcript")
    glossary = rj(GLOSSARY, {}) or {}
    review, usage = ai_writer.review_transcript(meta, original, raw, glossary)
    add_cost(vid, usage)
    wj(d / "review.json", review)
    corr = {c["wrong"]: c["right"] for c in review["corrections"]
            if c["wrong"] and c["wrong"] in raw and c["wrong"] != c["right"]}
    for k, val in glossary.items():  # earlier confirmed fixes apply automatically
        if k in raw and k not in corr:
            corr[k] = val
    wj(d / "corrections.json", corr)
    ok, out = agent("correct", vid)
    if not ok or not (d / "transcript_corrected.txt").exists():
        raise RuntimeError("transcript correction failed: " + out[-300:])
    ok, out = agent("check-transcript", vid)
    if not ok or "FAIL" in out:
        raise RuntimeError("corrected transcript failed its check: " + out[-300:])

    set_job(vid, step="Collecting real YouTube search suggestions")
    sugg = {}
    for p in review["seed_phrases"][:10]:
        try:
            sugg[p] = yt_suggestions(p)
        except Exception:
            sugg[p] = []
    wj(d / "suggestions.json", sugg)

    _write_and_check(vid, meta, original, links, sugg, review)


def _write_and_check(vid, meta, original, links, sugg, review, note=None, previous=None):
    d = WORK / vid
    transcript = (d / "transcript_corrected.txt").read_text(encoding="utf-8")
    failed = None
    for attempt in (1, 2):
        set_job(vid, step="Claude is writing the description" if attempt == 1 else "Fixing failed rule checks")
        draft, usage = ai_writer.write_draft(meta, original, links, transcript, sugg, review,
                                             note=note, previous_draft=previous, failed_checks=failed)
        add_cost(vid, usage)
        wj(d / "draft.json", draft)
        set_job(vid, step="Running all rule checks")
        ok, out = agent("build", vid)
        if ok:
            break
        failed = [ln for ln in out.splitlines() if ln.startswith("FAIL")]
        previous = draft
    else:
        set_job(vid, state="failed", step="", error="Rule checks still failing: " + "; ".join(failed or []))
        notify.notify("attention", "Needs your attention", f"{title_of(vid)}: rule checks failed twice.", vid)
        return
    set_job(vid, state="awaiting_approval", step="", error=None, ready=now(), quality=draft.get("quality_check"))
    notify.notify("waiting", "Ready for your approval",
                  f"{title_of(vid)}: new description and tags are ready. Open the dashboard to approve.", vid)


# ---------------------------------------------------------------- improve / approve / revert
def start_improve(vid, note):
    return _start(vid, _improve, note)


def _improve(vid, note):
    d = WORK / vid
    set_job(vid, state="running", error=None)
    meta = rj(d / "meta.json", {})
    _write_and_check(vid, meta, (d / "original_description.txt").read_text(encoding="utf-8"),
                     rj(d / "links.json", []), rj(d / "suggestions.json", {}), rj(d / "review.json", {}),
                     note=note, previous=rj(d / "draft.json"))


def mark_ready(vid):
    """Owner edited the draft by hand and it passed the checks."""
    set_job(vid, state="awaiting_approval", step="", error=None, ready=now())


def start_approve(vid):
    return _start(vid, _approve)


def _approve(vid):
    d = WORK / vid
    final = (d / "final_description.txt").read_text(encoding="utf-8")
    tags = (rj(d / "draft.json", {}) or {}).get("tags")
    set_job(vid, state="running", step="Saving to YouTube (description and tags only)")
    after, problems = yt_api.update_description_and_tags(vid, final, tags)
    _record_live(vid, after, problems, "Live on YouTube", "new description and tags are live and verified")


def start_revert(vid):
    return _start(vid, _revert)


def _revert(vid):
    d = WORK / vid
    original = (d / "original_description.txt").read_text(encoding="utf-8")
    tags = (rj(d / "original_meta.json", {}) or {}).get("tags", [])
    set_job(vid, state="running", step="Putting the original description and tags back")
    after, problems = yt_api.update_description_and_tags(vid, original, tags)
    (d / "final_description.txt").write_text(original, encoding="utf-8")
    _record_live(vid, after, problems, "Reverted", "original description and tags are back on YouTube",
                 state="reverted")


def _record_live(vid, after, problems, title, text, state="live"):
    d = WORK / vid
    if problems:
        set_job(vid, state="failed", step="", error="After saving: " + "; ".join(problems))
        notify.notify("attention", "Check needed", f"{title_of(vid)}: {'; '.join(problems)}", vid)
        return
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(after.get("description", ""))
    ok, out = agent("verify", vid, f.name)  # writes live.json + live_description.txt
    os.unlink(f.name)
    meta = rj(d / "meta.json", {})
    meta["tags"] = after.get("tags", [])
    wj(d / "meta.json", meta)
    set_job(vid, state=state, step="", error=None, live_at=now(), quality=None if state == "reverted" else job(vid).get("quality"))
    notify.notify("live", title, f"{title_of(vid)}: {text}.", vid)
