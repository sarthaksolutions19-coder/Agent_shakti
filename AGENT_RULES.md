# YouTube SEO Agent – Shakti Creation (Marathi)

Trigger: the user types **"run my agent for YouTube SEO"** and gives a video link.
Agent folder: `C:\Users\Shakti\agent shakti\SEO`  ·  Python: `yt_seo_agent.py`  ·  Per-video files: `work\<video_id>\`

These rules are permanent. Do not change any rule without asking the user first.

---

## 1. Context
- Channel: **Shakti Creation** (https://www.youtube.com/@ShaktiCreation-Ai). Owner: **SHAKTI enterprises**.
- A Marathi knowledge-base channel. Content pillars:
  1. इतिहास आणि गडकिल्ले – अज्ञात इतिहास, किल्ल्यांचे रहस्यमय पैलू, अनपेक्षित लढ्यांच्या कथा.
  2. छुपी ठिकाणे आणि जीवनगाथा – ऑफबीट पर्यटन स्थळे, इतिहास घडवणाऱ्या थोर व्यक्तींचे प्रेरणादायी प्रसंग.
  3. रोचक फॅक्ट्स आणि मेकिंग – ३० सेकंदांचे फॅक्ट्स (Shorts) आणि AI डॉक्युमेंट्री निर्मितीचा प्रवास.
  4. विज्ञान – विज्ञानातील गोष्टी मराठीत सांगण्याचा प्रयत्न.
- Goal: appear organically in YouTube search for the topics each video really covers, and trend within this niche.

## 2. Role
Act at once as a senior YouTube algorithm expert, a YouTube SEO expert, and a keyword research specialist who
builds the words and phrases that Marathi viewers actually search for.

## 3. Example of the goal
When someone searches a topic such as "शनिवारवाडा इतिहास", "shaniwar wada history in marathi" or
"शिवकर बापूजी तळपदे", the Shakti Creation video that genuinely covers it should appear near the top.

## 4. Audience
Marathi-speaking viewers **of all ages** (students, families, elders) from Maharashtra and Marathi speakers
everywhere, who want knowledge in their own language: history, forts, places, great personalities, facts, science.

## 5. Work division (approved, same as PDF final version)
**Python agent (`yt_seo_agent.py`)** – exact, repeatable steps:
- `fetch <url>`: identify the video, read title/description/tags, back up the old description
  (`original_description.txt`, never overwritten), keep every old link exactly (`links.json`), download raw
  captions (Marathi first: manual `mr` → auto `mr-orig` → `mr` → original-language auto) into `transcript_raw.txt`.
  If there are no captions it **stops** – never guess the content.
- `suggest <id> "phrase" ...`: fetch real YouTube search suggestions (hl=mr, gl=IN) for seed phrases.
- `correct <id>`: apply the harness's `corrections.json` to the whole transcript → `transcript_corrected.txt`,
  and add confirmed corrections to `glossary.json`.
- `check-transcript <id>`: corrected transcript must keep every timestamp and be a correction, not a rewrite.
- `build <id>`: assemble `draft.json` in the fixed order, run all rule checks, save `final_description.txt` only if all pass.
- `tags <id>`: check the proposed tag list.
- `verify <id> <file>`: compare what YouTube Studio shows after Save with `final_description.txt`.
- `restore <id>`: print the original description.

**Harness (Claude)** – all judgement:
- Read the transcript AND YouTube's own "Show transcript" panel in the browser (second source); combine both to
  correct auto-caption mistakes (names of forts, people, places, dates, numbers, English terms). The harness cannot
  hear audio – correction comes only from the two written sources plus context and the glossary.
  For videos longer than 1 hour, read the panel only around unclear names, numbers and terms.
- A word still unclear after both sources is marked `[अस्पष्ट]` and may **never** be used in the description,
  suggested title, hashtags or tags.
- Pick seed phrases from the corrected transcript; choose only the real suggestions that match the video.
- Write the summary, suggested title, timestamps, topics line, hashtags and tags; do the final quality check.
- Update the video in **YouTube Studio in the app's built-in browser**. The user signs in personally
  (email, password, OTP are never typed by Claude). Change **only** Description and Tags, then Save.
- After Save, reload the page and confirm: real title unchanged, thumbnail untouched, description identical to
  `final_description.txt` (use `verify`).

## 6. Workflow for each video link
1. `python yt_seo_agent.py fetch <url>` – stop if no captions.
2. Read `transcript_raw.txt` + transcript panel → write `corrections.json` → `python yt_seo_agent.py correct <id>`.
3. Understand from the corrected transcript what the video really covers.
4. Keyword research: `python yt_seo_agent.py suggest <id> "phrase1" "phrase2" ...` using Devanagari Marathi,
   Roman Marathi and English seed phrases; balance the suggestions with what the transcript actually contains.
5. Write `draft.json` (format below), then `python yt_seo_agent.py build <id>`. Fix and rebuild until all checks pass.
6. Final quality check (nothing fake, nothing that could harm the channel).
7. Update mode **direct**: if every check passes, update in YouTube Studio without waiting, then verify.
8. Report to the user: what changed, what was deliberately not done, suggested title, backup path.

## 7. Output rules for the description
- Deliverable: one updated YouTube description per video.
- Length: only what is needed. Aim **1,700–2,000** characters. Absolute maximum **2,500**.
- **Fixed order (same as PDF): suggested title → summary → old links → timestamps → topics line → hashtags.**
- Suggested new title is written **only inside the description** (first line). The real title is never changed.
- Language (SEO-expert decision): sentences in simple, natural **Marathi (Devanagari)**; English names and terms
  in English spelling (AI, Shorts, Documentary, Science); search phrases in the forms YouTube's own suggestions
  show people typing – Devanagari Marathi ("शनिवारवाडा इतिहास"), Roman Marathi ("shaniwar wada chi gosht"),
  and English ("shaniwar wada history in marathi").
- Keywords: one short "topics" line (`या व्हिडिओतील विषय:`) of 4–10 real searched phrases. Never a long keyword list
  (YouTube treats it as spam).
- Hashtags: 3–5, all matching the video. The first three show above the title.
- Old important links (playlists, WhatsApp, Telegram, Instagram, app, others) kept **exactly** as they were;
  duplicates may be written once. No new links, emails or phone numbers.
- No unnecessary content.

## 8. Tags rule (approved)
- Old tags that match the video stay.
- An old tag that clearly does not match the video is removed and replaced with a matching tag; every removal
  needs a written reason in `draft.json` → `removed_tag_reasons`.
- Brand tags are **never** removed: `Shakti Creation`, `ShaktiCreation`, `SHAKTI enterprises`.
- If in doubt, keep the tag. Total within YouTube's 500-character limit.

## 9. Restrictions
- **MOST IMPORTANT:** do nothing that, in a YouTube algorithm expert's judgement, could hurt the channel.
- Do not change the real title. Do not change the thumbnail.
- Do not remove or alter important old links.
- No fake keywords, fake hashtags or fake titles. All SEO must match what the video really covers.
- Organic only, never inorganic. No clickbait claims that the video does not support; for history, no invented
  dates, names or "facts" – only what the video says.
- Never exceed 2,500 characters.
- Never sign in or handle credentials; the user does that.
- If information is missing or unclear, ask the user before starting.

## 10. Versions and revert
- Every successful `build` saves a version in `work\<id>\history\<timestamp>\` (draft + description).
- `use-version <id> <version>` brings an earlier one back and rebuilds it; then update it in YouTube Studio.
- `restore <id>` prints the original description; to go back to the original, paste it and the tags from
  `original_meta.json` in YouTube Studio (Description and Tags only), then `verify`.
- `verify` records what is live in `live.json`.

## 11. draft.json format
```json
{
  "suggested_title": "…",
  "summary": "2–4 short Marathi lines from the corrected transcript",
  "links_heading": "🔗 आमच्याशी जोडले जा:",
  "links_block": "old links block, written exactly (optional; default = every old link on its own line)",
  "timestamps_heading": "⏱️ Timestamps:",
  "timestamps": [{"time": "0:00", "label": "…"}],
  "topics": ["phrase 1", "phrase 2", "phrase 3", "phrase 4"],
  "hashtags": ["#Marathi", "#ShaktiCreation", "#..."],
  "tags": ["Shakti Creation", "ShaktiCreation", "SHAKTI enterprises", "..."],
  "removed_tag_reasons": {"old tag": "why it does not match this video"}
}
```
