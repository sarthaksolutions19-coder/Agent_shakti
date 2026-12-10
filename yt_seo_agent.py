"""YouTube SEO agent for the Shakti Creation channel (Marathi and Hindi videos).

Python does the exact, repeatable steps; the harness (Claude) does the judgement.
All rules live in AGENT_RULES.md.

Commands:
  fetch <video_url>                      video details, backup, links, raw captions (Marathi or Hindi)
  suggest <video_id> "<phrase>" ...       real YouTube search suggestions for seed phrases
  correct <video_id>                     apply corrections.json to raw transcript
  check-transcript <video_id>            verify transcript_corrected.txt is a correction, not a rewrite
  build <video_id>                       assemble draft.json into final_description.txt + run all checks
  tags <video_id>                        check proposed tags in draft.json (500 chars, brand tags kept)
  verify <video_id> <saved_file.txt>     compare what YouTube Studio shows after save with final file
  restore <video_id>                     print the backed-up original description
  use-version <video_id> <version>       bring back an earlier version from history and rebuild it
  thumbnail <video_id>                   NEW-video mode: make thumbnail.jpg (1280x720) from draft.json
  status <video_id>                      live title / visibility / description / tags as YouTube shows them now
  trends [extra phrase ...]              trending topics in the channel's niches (this month) + video ideas data
"""
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path


for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
GLOSSARY = ROOT / "glossary.json"
LOGO = ROOT / "assets" / "logo_round.png"
FONT = "C:/Windows/Fonts/Nirmala.ttc"  # index 1 = Nirmala UI Bold
# Video visibility -> agent mode. Unlisted/private = NEW video: title + thumbnail allowed, publish only on approval.
NEW_MODES = ("unlisted", "private")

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
LANG_NAMES = {"mr": "Marathi", "hi": "Hindi", "en": "English"}
TOPICS_LABEL = {"mr": "या व्हिडिओतील विषय:", "hi": "इस वीडियो के विषय:"}


def video_lang(caption_lang, info):
    """mr or hi: from the caption track that was picked, else YouTube's language field. Default Marathi."""
    for code in ((caption_lang or "").split("-")[0], (info.get("language") or "").split("-")[0]):
        if code in ("mr", "hi"):  # video languages (owner: Marathi + Hindi)
            return code
    return "mr"


def pick_caption_track(info):
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    spoken = (info.get("language") or "").split("-")[0]
    for key in [spoken, "mr", "mr-IN", "hi", "hi-IN"]:
        if key and key in subs:
            return "manual", key, subs[key]
    for key in [f"{spoken}-orig", "mr-orig", "hi-orig", "mr", "hi"]:  # -orig = the language actually spoken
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
        "video_lang": video_lang(lang, info),
        "availability": info.get("availability"),
        "mode": "new" if info.get("availability") in NEW_MODES else "published",
        "is_short": bool(info.get("duration") and info["duration"] <= 180
                         and (info.get("height") or 0) > (info.get("width") or 0)),
    }
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    if not (d / "original_meta.json").exists():
        (d / "original_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    links = extract_links(desc)
    (d / "links.json").write_text(json.dumps(links, ensure_ascii=False, indent=2), encoding="utf-8")
    nframes = save_frames(d, vid, info)

    print(f"Video     : {meta['title']}")
    print(f"Channel   : {meta['channel']}")
    print(f"Duration  : {sec_to_ts(meta['duration'] or 0)}")
    print(f"Language  : {LANG_NAMES.get(meta['video_lang'], meta['video_lang'])} "
          f"(write title, description, thumbnail text and tags in this language)")
    print(f"Visibility: {meta['availability']}  ->  MODE: {meta['mode'].upper()}"
          + ("  (title + thumbnail allowed; publish ONLY after owner approval)" if meta["mode"] == "new"
             else "  (description + tags only; title and thumbnail never changed)"))
    if meta["is_short"]:
        print("Short     : yes (no custom thumbnail for Shorts)")
    print(f"Frames    : {nframes}")
    print(f"Tags      : {len(meta['tags'])} ({len(', '.join(meta['tags']))} chars)")
    print(f"Links     : {len(links)} kept safe in links.json")
    print(f"Backup    : {backup}")
    if not lines:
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


def _download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            dest.write_bytes(r.read())
        return True
    except Exception:
        return False


def save_frames(d, vid, info):
    """Pictures from the video so the harness can SEE it: storyboard sheets (whole video, small frames)
    and YouTube's HD frames (1280x720, usable as thumbnail background)."""
    fd = d / "frames"
    fd.mkdir(exist_ok=True)
    index = {"overview": [], "hd": []}
    sb = {f["format_id"]: f for f in info.get("formats", []) if f.get("format_id", "").startswith("sb")}
    f = sb.get("sb1") or sb.get("sb0")
    if f and f.get("fragments"):
        per = (f.get("rows") or 1) * (f.get("columns") or 1)
        t = 0.0
        for i, frag in enumerate(f["fragments"]):
            name = f"overview_{i:02d}.jpg"
            if _download(frag["url"], fd / name):
                index["overview"].append({"file": name, "from": sec_to_ts(t),
                                          "to": sec_to_ts(t + frag.get("duration", 0)),
                                          "grid": f"{f.get('rows')}x{f.get('columns')}",
                                          "seconds_per_frame": round(frag.get("duration", 0) / per, 1)})
            t += frag.get("duration", 0)
    dur = info.get("duration") or 0
    for name, at in [("maxresdefault", None), ("maxres1", .25), ("maxres2", .5), ("maxres3", .75)]:
        dest = fd / f"hd_{name}.jpg"
        if _download(f"https://i.ytimg.com/vi/{vid}/{name}.jpg", dest):
            index["hd"].append({"file": dest.name,
                                "approx_time": sec_to_ts(dur * at) if at else "current thumbnail"})
    (fd / "frames.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"{len(index['overview'])} overview sheets, {len(index['hd'])} HD frames in {fd}"


# ---------------------------------------------------------------- suggest
def yt_suggestions(q, lang="mr"):
    url = (f"https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl={lang}&gl=IN&q="
           + urllib.parse.quote(q))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data[1] if len(data) > 1 else []


def cmd_suggest(vid, phrases):
    d = vdir(vid)
    out_path = d / "suggestions.json"
    out = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    lang = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("video_lang", "mr")
    for p in phrases:
        s = []
        # Top searches happen in English and Hindi (owner, 2026-12-10): ask in the video's language, Hindi, English.
        for hl in dict.fromkeys([lang, "hi", "en"]):
            try:
                s += [x for x in yt_suggestions(p, hl) if x not in s]
            except Exception as e:
                print(f"  ! {p} ({hl}): {e}")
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
def first_line(draft):
    """Description's first line: the suggested title (published mode) or the real new title (new mode)."""
    return (draft.get("suggested_title") or draft.get("title") or "").strip()


def assemble(draft, links, lang="mr"):
    parts = {
        "suggested_title": first_line(draft),
        "summary": draft["summary"].strip(),
        "links": "\n".join(draft.get("links_block", "\n".join(links)).strip().splitlines()),
        "timestamps": "\n".join(f"{t['time']} {t['label']}".strip() for t in draft["timestamps"]),
        "topics": draft.get("topics_label", TOPICS_LABEL.get(lang, TOPICS_LABEL["mr"])) + " " + ", ".join(draft["topics"]),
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
    fl = first_line(draft)
    add(bool(fl) and len(fl) <= 100, f"title line {len(fl)} chars, 1-100")
    add(desc.startswith(fl), "title is the first line")
    add(UNCLEAR not in desc, f"no {UNCLEAR} words used in description")
    risky = [w for w in RISKY_WORDS if w.lower() in desc.lower() and w.lower() not in orig.lower()]
    add(not risky, "no new earning promises / guarantees / clickbait words" + (f" - {risky}" if risky else ""))
    add(desc.count("#") <= 15, "total # count <= 15 (YouTube ignores all hashtags above 15)")
    vl = meta.get("video_lang", "mr")
    if draft.get("language") and draft["language"] != vl:
        res.append((None, f"draft language '{draft['language']}' differs from the video's spoken language '{vl}' "
                          "(allowed only for a mixed-language video - check)"))
    tprobs = transcript_problems(d)
    add(not tprobs, "corrected transcript exists and is valid" + (f" - {tprobs}" if tprobs else ""))
    if meta.get("mode") == "new":
        res += new_video_checks(d, draft, meta)
    else:
        add("title" not in draft and "thumbnail" not in draft,
            "PUBLISHED video: draft does not try to change real title/thumbnail")
    return res


THUMB_MAX_WORDS = 6


def new_video_checks(d, draft, meta):
    """Extra checks for NEW (unlisted) videos, where the agent also writes the real title and thumbnail."""
    res = []
    add = lambda ok, msg: res.append((ok, msg))
    t = (draft.get("title") or "").strip()
    add(bool(t), "NEW video: draft has the real 'title'")
    add(len(t) <= 100, f"title {len(t)} <= 100 chars (YouTube limit)")
    if len(t) > 70:
        res.append((None, f"title {len(t)} chars: above ~70 it gets cut on mobile (warning only)"))
    add(not draft.get("suggested_title") or draft["suggested_title"].strip() == t,
        "suggested_title (if given) equals the title")
    add(UNCLEAR not in t, f"no {UNCLEAR} in title")
    add("<" not in t and ">" not in t, "no < or > in title (YouTube rejects them)")
    risky = [w for w in RISKY_WORDS if w.lower() in t.lower()]
    add(not risky, "no clickbait / promise words in title" + (f" - {risky}" if risky else ""))
    latin = re.sub(r"[^A-Za-z]", "", t)
    add(not (len(latin) > 12 and latin.isupper()), "title not written in ALL CAPS")
    topics = [x.lower() for x in draft.get("topics", [])]
    if topics and not any(any(w in t.lower() for w in x.split() if len(w) > 3) for x in topics):
        res.append((None, "title shares no word with the topics line (searched phrases) - check SEO (warning)"))
    th = draft.get("thumbnail")
    if meta.get("is_short"):
        add(not th, "Short: no custom thumbnail")
        return res
    add(isinstance(th, dict), "NEW video: draft has a 'thumbnail' spec")
    if isinstance(th, dict):
        lines = [x.strip() for x in th.get("lines", []) if x.strip()]
        words = sum(len(x.split()) for x in lines)
        add(1 <= len(lines) <= 3, f"thumbnail text has {len(lines)} line(s), 1-3")
        add(words <= THUMB_MAX_WORDS, f"thumbnail text {words} words <= {THUMB_MAX_WORDS} (readable on a phone)")
        add(not any(UNCLEAR in x for x in lines), f"no {UNCLEAR} in thumbnail text")
        bg = d / "frames" / th.get("background", "")
        add(bool(th.get("background")) and bg.is_file(), f"thumbnail background exists: frames/{th.get('background')}")
        add(th.get("text_side", "left") in ("left", "right"), "text_side is left or right")
    return res


# ---------------------------------------------------------------- thumbnail
def _fit_pt(lines, box_w_px, box_h_px, px_per_pt):
    from PIL import ImageFont
    for pt in range(120, 40, -4):
        f = ImageFont.truetype(FONT, int(pt * px_per_pt), index=1)
        w = max(f.getlength(x) for x in lines)
        h = len(lines) * pt * px_per_pt * 1.25
        if w <= box_w_px * 0.92 and h <= box_h_px:
            return pt
    return 44


def cmd_thumbnail(vid):
    """1280x720 thumbnail: video frame + dark fade on the text side + big Marathi/Hindi text + logo.
    Built as a one-slide PowerPoint and exported by PowerPoint, so Devanagari letters are shaped correctly."""
    from pptx import Presentation
    from pptx.util import Emu, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.oxml.ns import qn
    from lxml import etree
    from PIL import Image
    d = vdir(vid)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    draft = json.loads((d / "draft.json").read_text(encoding="utf-8"))
    if meta.get("mode") != "new":
        die("thumbnail is only for NEW (unlisted) videos; published videos keep their thumbnail")
    th = draft.get("thumbnail") or die("draft.json has no 'thumbnail'")
    lines = [x.strip() for x in th["lines"] if x.strip()]
    hi = th.get("highlight_line", len(lines) - 1)
    side = th.get("text_side", "left")
    bg_src = d / "frames" / th["background"]
    if not bg_src.is_file():
        die(f"background not found: {bg_src}")

    W, H = 1280, 720
    im = Image.open(bg_src).convert("RGB")  # cover-crop to 16:9
    zoom = min(max(float(th.get("zoom", 1.0)), 1.0), 1.8)  # zoom in to move the subject away from the text
    r = max(W / im.width, H / im.height) * zoom
    im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
    fx = {"left": 0, "center": .5, "right": 1}.get(th.get("focus", "center"), .5)
    x0 = round((im.width - W) * fx)
    y0 = round((im.height - H) * {"top": 0, "middle": .5, "bottom": 1}.get(th.get("focus_v", "middle"), .5))
    bg = d / "thumb_bg.jpg"
    im.crop((x0, y0, x0 + W, y0 + H)).save(bg, quality=95)

    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    emu = 12192000 / W
    s = prs.slides.add_slide(prs.slide_layouts[6])
    pic = s.shapes.add_picture(str(bg), 0, 0, prs.slide_width, prs.slide_height)
    pic.name = "पार्श्वभूमी | Background"

    # dark fade on the text side (gradient with transparency, written as XML)
    fade = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
    fade.name = "सावली | Shade"
    fade.line.fill.background()
    spPr = fade._element.spPr
    for el in spPr.findall(qn("a:solidFill")):
        spPr.remove(el)
    ang = 0 if side == "left" else 10800000
    grad = etree.SubElement(spPr, qn("a:gradFill"), rotWithShape="1")
    gs = etree.SubElement(grad, qn("a:gsLst"))
    for pos, alpha in [(0, 88000), (45000, 62000), (75000, 0), (100000, 0)]:
        g = etree.SubElement(gs, qn("a:gs"), pos=str(pos))
        c = etree.SubElement(g, qn("a:srgbClr"), val="140A05")
        etree.SubElement(c, qn("a:alpha"), val=str(alpha))
    etree.SubElement(grad, qn("a:lin"), ang=str(ang), scaled="0")
    spPr.remove(grad); spPr.insert(list(spPr).index(spPr.find(qn("a:prstGeom"))) + 1, grad)

    # brand strip at the bottom (orange -> red)
    bar = s.shapes.add_shape(1, 0, prs.slide_height - Emu(int(14 * emu)), prs.slide_width, Emu(int(14 * emu)))
    bar.name = "पट्टी | Brand bar"
    bar.line.fill.background()
    bar.fill.gradient(); bar.fill.gradient_angle = 0
    bar.fill.gradient_stops[0].color.rgb = RGBColor(0xFF, 0xB3, 0x00)
    bar.fill.gradient_stops[1].color.rgb = RGBColor(0xE5, 0x39, 0x35)

    # text block
    bw, bh = int(W * float(th.get("text_width", 0.55))), int(H * 0.72)
    pt = _fit_pt(lines, bw, bh, px_per_pt=W / 960)  # slide is 960pt wide
    left = int(W * 0.04) if side == "left" else W - bw - int(W * 0.04)
    tb = s.shapes.add_textbox(Emu(int(left * emu)), Emu(int(H * 0.14 * emu)), Emu(int(bw * emu)), Emu(int(bh * emu)))
    tb.name = "मजकूर | Thumbnail text"
    tf = tb.text_frame
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT if side == "left" else PP_ALIGN.RIGHT
        p.line_spacing = 0.95
        run = p.add_run()
        run.text = line
        f = run.font
        f.name = "Nirmala UI"; f.bold = True; f.size = Pt(pt)
        f.color.rgb = RGBColor(0xFF, 0xD2, 0x3F) if i == hi else RGBColor(0xFF, 0xFF, 0xFF)
        rPr = run._r.get_or_add_rPr()
        rPr.set("lang", "hi-IN" if (draft.get("language") or meta.get("video_lang")) == "hi" else "mr-IN")
        # thin dark outline (thick outlines eat into the letters) + soft shadow for contrast on any background
        ln = etree.SubElement(rPr, qn("a:ln"), w=str(int(pt * 12700 * 0.022)))
        etree.SubElement(etree.SubElement(ln, qn("a:solidFill")), qn("a:srgbClr"), val="000000")
        rPr.remove(ln); rPr.insert(0, ln)
        eff = etree.SubElement(rPr, qn("a:effectLst"))
        sh = etree.SubElement(eff, qn("a:outerShdw"), blurRad="76200", dist="38100", dir="2700000", algn="tl")
        c = etree.SubElement(sh, qn("a:srgbClr"), val="000000")
        etree.SubElement(c, qn("a:alpha"), val="85000")
        rPr.remove(eff); rPr.insert(list(rPr).index(rPr.find(qn("a:solidFill"))) + 1, eff)
        etree.SubElement(rPr, qn("a:cs")).set("typeface", "Nirmala UI")  # a:latin is set by font.name

    # logo in the top corner away from the text
    if th.get("logo", True) and LOGO.exists():  # "logo": false when the frame already shows the watermark
        sz = int(H * 0.15)  # bottom corner on the (empty) text side, so it never covers the subject
        lx = int(W * 0.04) if side == "left" else W - sz - int(W * 0.04)
        lg = s.shapes.add_picture(str(LOGO), Emu(int(lx * emu)), Emu(int((H - sz - H * 0.06) * emu)),
                                  Emu(int(sz * emu)), Emu(int(sz * emu)))
        lg.name = "लोगो | Logo"

    pptx_path = d / "thumbnail.pptx"
    prs.save(pptx_path)
    png = d / "thumbnail.png"
    if png.exists():
        png.unlink()
    ps = f"""
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
$pres = $app.Presentations.Open('{pptx_path}', $true, $false, $false)
$pres.Slides(1).Export('{png}', 'PNG', {W}, {H})
$pres.Close()
if ($app.Presentations.Count -eq 0) {{ $app.Quit() }}
"""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    if r.returncode or not png.exists():
        die("PowerPoint export failed:\n" + r.stderr[-800:])
    out = Image.open(png).convert("RGB")
    jpg = d / "thumbnail.jpg"
    out.save(jpg, quality=92)
    out.resize((320, 180), Image.LANCZOS).save(d / "thumbnail_mobile.jpg", quality=90)
    png.unlink(); bg.unlink()
    kb = jpg.stat().st_size // 1024
    ok_size = out.size == (W, H)
    print(f"{'PASS' if ok_size else 'FAIL'}  size {out.size[0]}x{out.size[1]} (YouTube: 1280x720)")
    print(f"{'PASS' if kb < 2048 else 'FAIL'}  file {kb} KB < 2 MB")
    print(f"Text      : {' / '.join(lines)}  ({pt} pt)")
    print(f"Thumbnail : {jpg}")
    print(f"Phone size: {d / 'thumbnail_mobile.jpg'}  <- harness must LOOK at both before using it")
    if not ok_size or kb >= 2048:
        sys.exit(1)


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
    lang = draft.get("language") or meta.get("video_lang", "mr")
    desc = assemble(draft, links, lang)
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
    if meta.get("mode") == "new":
        print(f"NEW title : {draft['title']}")
        if draft.get("thumbnail"):
            print(f"Thumbnail : run 'thumbnail {vid}' next")
    else:
        print(f"Suggested title (only inside description): {first_line(draft)}")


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
    else:
        for i, (a, b) in enumerate(zip(final, saved)):
            if a != b:
                print(f"FAIL  differs at char {i}: final={final[i:i+40]!r} live={saved[i:i+40]!r}")
                break
        else:
            print(f"FAIL  length differs: final {len(final)}, live {len(saved)}")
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


# ---------------------------------------------------------------- status (what YouTube shows now)
def cmd_status(vid):
    import yt_dlp
    d = vdir(vid)
    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "no_warnings": True}) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    draft = json.loads((d / "draft.json").read_text(encoding="utf-8")) if (d / "draft.json").exists() else {}
    fp = d / "final_description.txt"
    print(f"Title      : {info.get('title')}")
    if draft.get("title"):
        print(f"  {'PASS' if info.get('title') == draft['title'] else 'DIFF'}  matches new title in draft.json")
    print(f"Visibility : {info.get('availability')}")
    if fp.exists():
        same = norm(info.get("description") or "") == norm(fp.read_text(encoding="utf-8"))
        print(f"Description: {'PASS  matches final_description.txt' if same else 'DIFF  not (yet) the final one'}")
    if draft.get("tags"):
        same = [t.lower() for t in info.get("tags") or []] == [t.lower() for t in draft["tags"]]
        print(f"Tags       : {'PASS  match draft.json' if same else 'DIFF  differ from draft.json'}")
    print("Note: YouTube's public data can lag a few minutes behind Studio.")


# ---------------------------------------------------------------- trends
# Seed searches per content pillar (Devanagari + Roman/English, as people type them).
TREND_SEEDS = {
    "इतिहास आणि गडकिल्ले": ["किल्ला इतिहास", "marathi itihas", "शिवाजी महाराज इतिहास", "gad killa marathi"],
    "छुपी ठिकाणे आणि जीवनगाथा": ["महाराष्ट्रातील ठिकाणे", "offbeat places maharashtra", "जीवनचरित्र मराठी"],
    "रोचक फॅक्ट्स": ["marathi facts", "रहस्य मराठी", "रोचक माहिती मराठी"],
    "विज्ञान": ["विज्ञान मराठी", "science in marathi", "अवकाश माहिती मराठी"],
}
# Hindi searches for the same pillars (owner approved Marathi + Hindi ideas, 2026-12-10).
TREND_SEEDS_EN = {
    "इतिहास आणि गडकिल्ले": ["fort history india", "maratha history", "shivaji maharaj history"],
    "छुपी ठिकाणे आणि जीवनगाथा": ["hidden places in india", "biography in hindi"],
    "रोचक फॅक्ट्स": ["amazing facts", "unknown facts india"],
    "विज्ञान": ["science facts", "space facts"],
}
TREND_SEEDS_HI = {
    "इतिहास आणि गडकिल्ले": ["किले का इतिहास", "itihas hindi", "मराठा इतिहास"],
    "छुपी ठिकाणे आणि जीवनगाथा": ["रहस्यमय जगह भारत", "जीवनी हिंदी"],
    "रोचक फॅक्ट्स": ["रोचक तथ्य", "facts in hindi"],
    "विज्ञान": ["विज्ञान हिंदी", "science in hindi"],
}
# YouTube search filter: uploaded THIS MONTH, type video, sorted by VIEW COUNT.
THIS_MONTH_BY_VIEWS = "CAMSBAgEEAE%3D"
CHANNEL_VIDEOS = "https://www.youtube.com/@ShaktiCreation-Ai/videos"


def _search(ydl, q, n=10):
    url = ("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
           + "&sp=" + THIS_MONTH_BY_VIEWS)
    try:
        info = ydl.extract_info(url, download=False)
    except Exception as e:
        print(f"  ! search failed for {q}: {e}")
        return []
    out = []
    for e in (info.get("entries") or [])[:n]:
        out.append({"title": e.get("title"), "channel": e.get("channel"), "views": e.get("view_count"),
                    "minutes": round((e.get("duration") or 0) / 60, 1), "url": e.get("url"),
                    "devanagari": bool(re.search(r"[\u0900-\u097F]", e.get("title") or ""))})
    return out


def cmd_trends(extra):
    import yt_dlp
    seeds = {k: [(q, "mr") for q in v] + [(q, "hi") for q in TREND_SEEDS_HI.get(k, [])]
             + [(q, "en") for q in TREND_SEEDS_EN.get(k, [])] for k, v in TREND_SEEDS.items()}
    if extra:
        seeds["तुमचे विषय | extra"] = [(q, "mr") for q in extra]
    flat = {"quiet": True, "extract_flat": True, "skip_download": True, "no_warnings": True, "playlistend": 12}
    report = {"date": datetime.now().strftime("%Y-%m-%d"), "pillars": {}, "own_videos": []}
    with yt_dlp.YoutubeDL(flat) as ydl:
        for pillar, qs in seeds.items():
            print(f"\n=== {pillar}")
            rows = []
            for q, lang in qs:
                try:
                    sug = yt_suggestions(q, lang)
                except Exception:
                    sug = []
                vids = _search(ydl, q)
                rows.append({"seed": q, "language": lang, "suggestions": sug, "top_this_month": vids})
                print(f"\n  [{LANG_NAMES[lang]}: {q}]  searches: {', '.join(sug[:6])}")
                for v in vids[:5]:
                    print(f"    {v['views'] or 0:>9,} views  {v['minutes']:>5} min  {v['channel']} | {(v['title'] or '')[:70]}")
            report["pillars"][pillar] = rows
    with yt_dlp.YoutubeDL(dict(flat, playlistend=200)) as ydl:
        try:
            ch = ydl.extract_info(CHANNEL_VIDEOS, download=False)
            report["own_videos"] = [e.get("title") for e in ch.get("entries") or []]
        except Exception as e:
            print(f"  ! could not read own channel videos: {e}")
    td = WORK / "_trends"
    td.mkdir(parents=True, exist_ok=True)
    path = td / f"trends_{report['date']}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nOwn videos already on the channel: {len(report['own_videos'])} (avoid repeating them)")
    print(f"Saved: {path}")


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
        "thumbnail": lambda: cmd_thumbnail(rest[0]),
        "status": lambda: cmd_status(rest[0]),
        "trends": lambda: cmd_trends(rest),
    }
    if cmd not in table:
        print(__doc__)
        sys.exit(1)
    table[cmd]()


if __name__ == "__main__":
    main()
