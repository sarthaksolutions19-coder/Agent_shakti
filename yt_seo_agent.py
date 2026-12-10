"""YouTube SEO agent for the Shakti Creation channel (Marathi).

Python does the exact, repeatable steps; the harness (Claude) does the judgement.
All rules live in AGENT_RULES.md.

Commands:
  fetch <video_url>                      video details, backup, links, raw Marathi captions
  suggest <video_id> "<phrase>" ...       real YouTube search suggestions for seed phrases
  correct <video_id>                     apply corrections.json to raw transcript
  check-transcript <video_id>            verify transcript_corrected.txt is a correction, not a rewrite
  build <video_id>                       assemble draft.json into final_description.txt + run all checks
  tags <video_id>                        check proposed tags in draft.json (500 chars, brand tags kept)
  verify <video_id> <saved_file.txt>     compare what YouTube Studio shows after save with final file
  restore <video_id>                     print the backed-up original description
  use-version <video_id> <version>       bring back an earlier version from history and rebuild it
"""
import json
import os
import re
import shutil
import sys
from datetime import datetime
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

from notify import notify

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # imported by the web app, where stdout may differ
        pass

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SEO_DATA_DIR", ROOT))  # server keeps data in a volume
WORK = DATA / "work"
GLOSSARY = DATA / "glossary.json"

MAX_CHARS = 2500
TARGET_MIN, TARGET_MAX = 1700, 2000
TAGS_MAX_CHARS = 500
HASHTAG_MIN, HASHTAG_MAX = 3, 5
TOPICS_MIN, TOPICS_MAX = 4, 10
UNCLEAR = "[अस्पष्ट]"
BRAND_TAGS = ["Shakti Creation", "ShaktiCreation", "SHAKTI enterprises"]
# Earning promises / guarantees / clickbait that can hurt the channel.
RISKY_WORDS = ["गॅरंटी", "guarantee", "guaranteed", "100% खरे", "per month", "महिना कमवा",
               "गारंटी", "sub4sub", "free money"]
# Fixed order (decided once, same as PDF): title, summary, links, timestamps, topics, hashtags.
SECTION_ORDER = ["suggested_title", "summary", "links", "timestamps", "topics", "hashtags"]

URL_RE = re.compile(r"(https?://[^\s<>\"]+|www\.[^\s<>\"]+)", re.I)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+", re.ASCII)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)", re.ASCII)
TS_LINE_RE = re.compile(r"^((?:\d{1,2}:)?\d{1,2}:\d{2})\s+[-–]?\s*\S")


def die(msg):
    print(f"STOP: {msg}")
    sys.exit(1)


def vdir(video_id):
    d = WORK / video_id
    if not d.exists():
        die(f"no work folder for {video_id}; run fetch first")
    return d


def video_id_from(url):
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/|/embed/)([A-Za-z0-9_-]{11})", url)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    die(f"cannot find a video id in: {url}")


def ts_to_sec(ts):
    parts = [int(p) for p in ts.split(":")]
    sec = 0
    for p in parts:
        sec = sec * 60 + p
    return sec


def sec_to_ts(sec):
    sec = int(sec)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def extract_links(text):
    links = []
    for u in URL_RE.findall(text or ""):
        u = u.rstrip(".,)]}'\"")
        if u not in links:
            links.append(u)
    return links


# ---------------------------------------------------------------- fetch
def pick_caption_track(info):
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    for key in ["mr", "mr-IN"]:
        if key in subs:
            return "manual", key, subs[key]
    for key in ["mr-orig", "mr"]:
        if key in auto:
            return "auto", key, auto[key]
    for key, val in auto.items():  # original-language auto track, whatever it is
        if key.endswith("-orig"):
            return "auto", key, val
    return None, None, None


def json3_to_lines(data):
    lines = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        text = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if text:
            lines.append((ev.get("tStartMs", 0) / 1000.0, text))
    return lines


def cmd_fetch(url):
    try:
        import yt_dlp
    except ImportError:
        die("yt-dlp is not installed (python -m pip install yt-dlp)")
    vid = video_id_from(url)
    d = WORK / vid
    d.mkdir(parents=True, exist_ok=True)
    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "no_warnings": True}) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
        kind, lang, formats = pick_caption_track(info)
        lines = []
        if formats:
            fmt = next((f for f in formats if f.get("ext") == "json3"), None)
            if fmt:
                data = json.loads(ydl.urlopen(fmt["url"]).read().decode("utf-8"))
                lines = json3_to_lines(data)

    desc = info.get("description") or ""
    backup = d / "original_description.txt"
    if not backup.exists():  # never overwrite the first backup
        backup.write_text(desc, encoding="utf-8")
    meta = {
        "id": vid,
        "title": info.get("title"),
        "duration": info.get("duration"),
        "channel": info.get("channel"),
        "tags": info.get("tags") or [],
        "category": (info.get("categories") or [None])[0],
        "language": info.get("language"),
        "caption_kind": kind,
        "caption_lang": lang,
    }
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    if not (d / "original_meta.json").exists():
        (d / "original_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    links = extract_links(desc)
    (d / "links.json").write_text(json.dumps(links, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Video     : {meta['title']}")
    print(f"Channel   : {meta['channel']}")
    print(f"Duration  : {sec_to_ts(meta['duration'] or 0)}")
    print(f"Tags      : {len(meta['tags'])} ({len(', '.join(meta['tags']))} chars)")
    print(f"Links     : {len(links)} kept safe in links.json")
    print(f"Backup    : {backup}")
    if not lines:
        notify("attention", "No captions yet", f"{meta['title']}: captions not ready, SEO stopped. Try again later.", vid)
        die("this video has no captions; transcript cannot be extracted. Not guessing the content.")
    raw = "\n".join(f"[{sec_to_ts(t)}] {txt}" for t, txt in lines)
    (d / "transcript_raw.txt").write_text(raw, encoding="utf-8")
    words = sum(len(t.split()) for _, t in lines)
    gaps = [b[0] - a[0] for a, b in zip(lines, lines[1:])]
    print(f"Captions  : {kind} '{lang}', {len(lines)} lines, {words} words, "
          f"{sec_to_ts(lines[0][0])} to {sec_to_ts(lines[-1][0])}, largest gap {max(gaps or [0]):.1f}s")
    if kind == "auto":
        print("NOTE      : auto-captions. Harness must read the transcript panel and correct it before drafting.")
    glossary = json.loads(GLOSSARY.read_text(encoding="utf-8")) if GLOSSARY.exists() else {}
    hits = [w for w in glossary if w in raw]
    if hits:
        print(f"Glossary  : known errors present -> {', '.join(hits[:20])}")
    print(f"Work dir  : {d}")


# ---------------------------------------------------------------- suggest
def yt_suggestions(q):
    url = ("https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=mr&gl=IN&q="
           + urllib.parse.quote(q))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data[1] if len(data) > 1 else []


def cmd_suggest(vid, phrases):
    d = vdir(vid)
    out_path = d / "suggestions.json"
    out = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    for p in phrases:
        try:
            s = yt_suggestions(p)
        except Exception as e:
            s = []
            print(f"  ! {p}: {e}")
        out[p] = s
        print(f"\n{p}")
        for x in s:
            print(f"  - {x}")
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- transcript correction
def cmd_correct(vid):
    d = vdir(vid)
    raw = (d / "transcript_raw.txt").read_text(encoding="utf-8")
    cpath = d / "corrections.json"
    if not cpath.exists():
        die("corrections.json missing; harness must write it first ({\"wrong\": \"right\"})")
    corr = json.loads(cpath.read_text(encoding="utf-8"))
    fixed, n = raw, 0
    for wrong, right in corr.items():
        c = fixed.count(wrong)
        fixed = fixed.replace(wrong, right)
        n += c
        if c == 0:
            print(f"  ! not found: {wrong}")
    (d / "transcript_corrected.txt").write_text(fixed, encoding="utf-8")
    glossary = json.loads(GLOSSARY.read_text(encoding="utf-8")) if GLOSSARY.exists() else {}
    for wrong, right in corr.items():
        if UNCLEAR not in right and len(wrong) >= 3:
            glossary[wrong] = right
    GLOSSARY.write_text(json.dumps(glossary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Applied {len(corr)} corrections ({n} replacements). Glossary now {len(glossary)} entries.")
    cmd_check_transcript(vid)


def transcript_problems(d):
    raw_p, cor_p = d / "transcript_raw.txt", d / "transcript_corrected.txt"
    if not cor_p.exists():
        return ["transcript_corrected.txt missing: harness must correct the transcript first"]
    raw = raw_p.read_text(encoding="utf-8").splitlines()
    cor = cor_p.read_text(encoding="utf-8").splitlines()
    probs = []
    ts = lambda ls: [l.split("]")[0] for l in ls if l.startswith("[")]
    if ts(raw) != ts(cor):
        probs.append("timestamps in corrected transcript differ from raw captions")
    ratio = SequenceMatcher(None, "\n".join(raw), "\n".join(cor), autojunk=False).quick_ratio()
    if ratio < 0.80:
        probs.append(f"corrected transcript is a rewrite, not a correction (similarity {ratio:.2f})")
    return probs


def cmd_check_transcript(vid):
    probs = transcript_problems(vdir(vid))
    for p in probs:
        print(f"FAIL  {p}")
    if not probs:
        print("PASS  corrected transcript keeps every timestamp and is a correction, not a rewrite")


# ---------------------------------------------------------------- build + checks
def assemble(draft, links):
    parts = {
        "suggested_title": draft["suggested_title"].strip(),
        "summary": draft["summary"].strip(),
        "links": "\n".join(draft.get("links_block", "\n".join(links)).strip().splitlines()),
        "timestamps": "\n".join(f"{t['time']} {t['label']}".strip() for t in draft["timestamps"]),
        "topics": draft.get("topics_label", "या व्हिडिओतील विषय:") + " " + ", ".join(draft["topics"]),
        "hashtags": " ".join(draft["hashtags"]),
    }
    if draft.get("links_heading") and parts["links"]:
        parts["links"] = draft["links_heading"].strip() + "\n" + parts["links"]
    if draft.get("timestamps_heading"):
        parts["timestamps"] = draft["timestamps_heading"].strip() + "\n" + parts["timestamps"]
    return "\n\n".join(parts[k] for k in SECTION_ORDER if parts[k])


def run_checks(d, draft, desc, meta, links):
    res = []
    add = lambda ok, msg: res.append((ok, msg))
    n = len(desc)
    add(n <= MAX_CHARS, f"length {n} <= {MAX_CHARS}")
    if not TARGET_MIN <= n <= TARGET_MAX:
        res.append((None, f"length {n} outside target {TARGET_MIN}-{TARGET_MAX} (allowed, only a warning)"))
    desc_links = extract_links(desc)
    missing = [l for l in links if l not in desc_links]
    add(not missing, "all old links present exactly" + (f" - missing: {missing}" if missing else ""))
    new = [l for l in desc_links if l not in links]
    add(not new, "no new links added" + (f" - new: {new}" if new else ""))
    orig = (d / "original_description.txt").read_text(encoding="utf-8")
    new_mail = set(EMAIL_RE.findall(desc)) - set(EMAIL_RE.findall(orig))
    new_phone = set(PHONE_RE.findall(desc)) - set(PHONE_RE.findall(orig))
    add(not new_mail and not new_phone, "no new emails or phone numbers")
    old_mail = set(EMAIL_RE.findall(orig)) - set(EMAIL_RE.findall(desc))
    old_phone = set(PHONE_RE.findall(orig)) - set(PHONE_RE.findall(desc))
    add(not old_mail and not old_phone, "old emails/phone numbers kept" +
        (f" - missing: {old_mail | old_phone}" if old_mail or old_phone else ""))

    tss = draft["timestamps"]
    secs = []
    fmt_ok = all(re.fullmatch(r"(?:[0-9]{1,2}:)?[0-9]{1,2}:[0-9]{2}", t["time"]) for t in tss)
    add(fmt_ok, "timestamp format m:ss or h:mm:ss with English digits 0-9 (Marathi digits break YouTube chapters)")
    if fmt_ok:
        secs = [ts_to_sec(t["time"]) for t in tss]
        add(bool(secs) and secs[0] == 0, "first timestamp is 0:00")
        add(len(secs) >= 3, f"at least 3 timestamps ({len(secs)})")
        add(all(b - a >= 10 for a, b in zip(secs, secs[1:])), "timestamps ascending, >= 10s apart")
        dur = meta.get("duration") or 0
        add(not dur or secs[-1] < dur, "last timestamp inside video length")

    tags = draft["hashtags"]
    add(HASHTAG_MIN <= len(tags) <= HASHTAG_MAX, f"hashtag count {len(tags)} in {HASHTAG_MIN}-{HASHTAG_MAX}")
    add(all(re.fullmatch(r"#[^\s#]+", h) for h in tags), "hashtags start with # and have no spaces")
    add(len(set(h.lower() for h in tags)) == len(tags), "no duplicate hashtags")
    tp = draft["topics"]
    add(TOPICS_MIN <= len(tp) <= TOPICS_MAX, f"topics line has {len(tp)} phrases ({TOPICS_MIN}-{TOPICS_MAX})")
    add(len(draft["suggested_title"]) <= 100, f"suggested title {len(draft['suggested_title'])} <= 100 chars")
    add(desc.startswith(draft["suggested_title"].strip()), "suggested title is the first line")
    add(UNCLEAR not in desc, f"no {UNCLEAR} words used in description")
    risky = [w for w in RISKY_WORDS if w.lower() in desc.lower() and w.lower() not in orig.lower()]
    add(not risky, "no new earning promises / guarantees / clickbait words" + (f" - {risky}" if risky else ""))
    add(desc.count("#") <= 15, "total # count <= 15 (YouTube ignores all hashtags above 15)")
    tprobs = transcript_problems(d)
    add(not tprobs, "corrected transcript exists and is valid" + (f" - {tprobs}" if tprobs else ""))
    add("title" not in draft and "thumbnail" not in draft, "draft does not try to change real title/thumbnail")
    return res


def cmd_build(vid):
    d = vdir(vid)
    dp = d / "draft.json"
    if not dp.exists():
        die("draft.json missing; harness must write it first")
    draft = json.loads(dp.read_text(encoding="utf-8"))
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    links = json.loads((d / "links.json").read_text(encoding="utf-8"))
    final_path = d / "final_description.txt"
    if final_path.exists():
        final_path.unlink()  # never leave a stale final file after a failed build
    desc = assemble(draft, links)
    res = run_checks(d, draft, desc, meta, links)
    if draft.get("tags") is not None:
        res += tag_checks(d, draft)
    fails = 0
    for ok, msg in res:
        tag = "PASS" if ok else ("WARN" if ok is None else "FAIL")
        fails += ok is False
        print(f"{tag}  {msg}")
    if fails:
        die(f"{fails} rule check(s) failed; final description NOT saved")
    (d / "final_description.txt").write_text(desc, encoding="utf-8")
    ver = save_version(d, dp, desc)
    print(f"Version   : {ver} saved in history (can be restored later)")
    print(f"\nAll checks passed. {len(desc)} characters -> {d / 'final_description.txt'}")
    print(f"Suggested title (only inside description): {draft['suggested_title']}")


# ---------------------------------------------------------------- tags
def tag_checks(d, draft):
    orig = json.loads((d / "original_meta.json").read_text(encoding="utf-8"))["tags"]
    tags = draft["tags"]
    res = []
    add = lambda ok, msg: res.append((ok, msg))
    total = len(",".join(tags))
    add(total <= TAGS_MAX_CHARS, f"tags {total} <= {TAGS_MAX_CHARS} chars")
    lower = [t.lower() for t in tags]
    add(len(set(lower)) == len(lower), "no duplicate tags")
    missing_brand = [b for b in BRAND_TAGS if b.lower() not in lower]
    add(not missing_brand, "brand tags present" + (f" - missing: {missing_brand}" if missing_brand else ""))
    removed = [t for t in orig if t.lower() not in lower]
    reasons = draft.get("removed_tag_reasons", {})
    no_reason = [t for t in removed if t not in reasons]
    add(not no_reason, "every removed old tag has a written reason" + (f" - {no_reason}" if no_reason else ""))
    add(not any(UNCLEAR in t for t in tags), f"no {UNCLEAR} words in tags")
    return res


def cmd_tags(vid):
    d = vdir(vid)
    draft = json.loads((d / "draft.json").read_text(encoding="utf-8"))
    if draft.get("tags") is None:
        die("draft.json has no 'tags' list")
    orig = json.loads((d / "original_meta.json").read_text(encoding="utf-8"))["tags"]
    fails = 0
    for ok, msg in tag_checks(d, draft):
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {msg}")
    ol = [t.lower() for t in orig]
    nl = [t.lower() for t in draft["tags"]]
    print("Removed:", [t for t in orig if t.lower() not in nl])
    print("Added  :", [t for t in draft["tags"] if t.lower() not in ol])
    if fails:
        die("tag checks failed")


# ---------------------------------------------------------------- verify / restore
def norm(s):
    return re.sub(r"[ \t]+\n", "\n", s.replace("\r\n", "\n")).strip()


def cmd_verify(vid, saved_file):
    d = vdir(vid)
    final = norm((d / "final_description.txt").read_text(encoding="utf-8"))
    saved = norm(Path(saved_file).read_text(encoding="utf-8"))
    if final == saved:
        print(f"PASS  live description matches final_description.txt ({len(final)} chars)")
        live = {"verified_at": datetime.now().isoformat(timespec="seconds"),
                "version": latest_version(d), "chars": len(final)}
        (d / "live.json").write_text(json.dumps(live, ensure_ascii=False, indent=2), encoding="utf-8")
        (d / "live_description.txt").write_text(final, encoding="utf-8")
        title = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("title", vid)
        notify("live", "Live on YouTube", f"{title}: new description is live and verified.", vid)
    else:
        for i, (a, b) in enumerate(zip(final, saved)):
            if a != b:
                print(f"FAIL  differs at char {i}: final={final[i:i+40]!r} live={saved[i:i+40]!r}")
                break
        else:
            print(f"FAIL  length differs: final {len(final)}, live {len(saved)}")
        notify("attention", "Check needed", f"{vid}: live description does not match the saved one.", vid)
        sys.exit(1)


def save_version(d, draft_path, desc):
    """Keep every successful build so any earlier version can be restored."""
    h = d / "history"
    h.mkdir(exist_ok=True)
    last = latest_version(d)
    if last and (h / last / "final_description.txt").read_text(encoding="utf-8") == desc \
            and json.loads((h / last / "draft.json").read_text(encoding="utf-8")) == \
            json.loads(draft_path.read_text(encoding="utf-8")):
        return last  # identical to the last version, nothing new to keep
    ver = datetime.now().strftime("%Y%m%d-%H%M%S")
    (h / ver).mkdir()
    shutil.copy2(draft_path, h / ver / "draft.json")
    (h / ver / "final_description.txt").write_text(desc, encoding="utf-8")
    return ver


def latest_version(d):
    h = d / "history"
    vers = sorted(p.name for p in h.iterdir() if p.is_dir()) if h.exists() else []
    return vers[-1] if vers else None


def cmd_use_version(vid, ver):
    d = vdir(vid)
    src = d / "history" / ver / "draft.json"
    if not src.exists():
        die(f"version {ver} not found")
    shutil.copy2(src, d / "draft.json")
    print(f"draft.json restored from version {ver}; rebuilding")
    cmd_build(vid)


def cmd_restore(vid):
    d = vdir(vid)
    print((d / "original_description.txt").read_text(encoding="utf-8"))


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    cmd, rest = a[0], a[1:]
    table = {
        "fetch": lambda: cmd_fetch(rest[0]),
        "suggest": lambda: cmd_suggest(rest[0], rest[1:]),
        "correct": lambda: cmd_correct(rest[0]),
        "check-transcript": lambda: cmd_check_transcript(rest[0]),
        "build": lambda: cmd_build(rest[0]),
        "tags": lambda: cmd_tags(rest[0]),
        "verify": lambda: cmd_verify(rest[0], rest[1]),
        "restore": lambda: cmd_restore(rest[0]),
        "use-version": lambda: cmd_use_version(rest[0], rest[1]),
    }
    if cmd not in table:
        print(__doc__)
        sys.exit(1)
    table[cmd]()


if __name__ == "__main__":
    main()
