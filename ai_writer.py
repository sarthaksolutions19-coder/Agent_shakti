"""Claude API calls for the online dashboard (the "harness" work: judgement, writing, quality check).

Two calls per video:
  1. review_transcript – caption corrections, unclear words, seed search phrases
  2. write_draft       – draft.json (suggested title, summary, timestamps, topics, hashtags, tags)
All rules come from AGENT_RULES.md, so the online and local agents follow the same rules.
"""
import json
import os
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent
MODEL = os.environ.get("SEO_MODEL", "claude-opus-5-5")
RULES = (ROOT / "AGENT_RULES.md").read_text(encoding="utf-8")

SYSTEM = [{
    "type": "text",
    "text": (
        "You are the harness step of the Shakti Creation YouTube SEO agent, running inside the ONLINE "
        "dashboard. Follow every rule below exactly. Online mode differences: there is no browser and no "
        "YouTube Studio step; you cannot read the 'Show transcript' panel, so correct captions only from the "
        "caption text, the video title, the old description, the glossary and context. Never invent facts, "
        "dates, names or numbers that the transcript does not support. Mark anything you are not sure of as "
        "unclear instead of guessing. The user approves every change before it reaches YouTube.\n\n"
        "=== AGENT_RULES.md ===\n" + RULES
    ),
    "cache_control": {"type": "ephemeral"},
}]

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "items": {"type": "object",
                      "properties": {"wrong": {"type": "string"}, "right": {"type": "string"},
                                     "reason": {"type": "string"}},
                      "required": ["wrong", "right", "reason"], "additionalProperties": False}},
        "unclear": {"type": "array", "items": {"type": "string"}},
        "what_video_covers": {"type": "string"},
        "seed_phrases": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["corrections", "unclear", "what_video_covers", "seed_phrases"],
    "additionalProperties": False,
}

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "suggested_title": {"type": "string"},
        "summary": {"type": "string"},
        "links_heading": {"type": "string"},
        "links_block": {"type": "string"},
        "timestamps_heading": {"type": "string"},
        "timestamps": {"type": "array", "items": {
            "type": "object", "properties": {"time": {"type": "string"}, "label": {"type": "string"}},
            "required": ["time", "label"], "additionalProperties": False}},
        "topics": {"type": "array", "items": {"type": "string"}},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "removed_tags": {"type": "array", "items": {
            "type": "object", "properties": {"tag": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["tag", "reason"], "additionalProperties": False}},
        "quality_check": {"type": "string"},
    },
    "required": ["suggested_title", "summary", "links_heading", "links_block", "timestamps_heading",
                 "timestamps", "topics", "hashtags", "tags", "removed_tags", "quality_check"],
    "additionalProperties": False,
}


class AIError(RuntimeError):
    pass


def _client():
    return anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the server environment


def _ask(user_text, schema, effort="high"):
    try:
        with _client().beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            thinking={"type": "adaptive"},
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            system=SYSTEM,
            messages=[{"role": "user", "content": user_text}],
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise AIError("Claude API key is missing or wrong on the server (ANTHROPIC_API_KEY).")
    except anthropic.RateLimitError:
        raise AIError("Claude API is busy or your credit limit is reached. Try again later.")
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise AIError("Could not reach the Claude API (network).")
    if msg.stop_reason == "refusal":
        raise AIError("Claude declined this request. Please do this video in the local agent instead.")
    if msg.stop_reason == "max_tokens":
        raise AIError("The answer was too long and got cut off. Please try again.")
    text = next((b.text for b in msg.content if b.type == "text"), "")
    usage = {"input": msg.usage.input_tokens, "output": msg.usage.output_tokens,
             "cache_read": getattr(msg.usage, "cache_read_input_tokens", 0) or 0}
    return json.loads(text), usage


def review_transcript(meta, original_description, transcript_raw, glossary):
    prompt = (
        "TASK 1 – Read the raw Marathi auto-captions and prepare corrections.\n"
        "- corrections: each 'wrong' must be copied EXACTLY from the captions (a word or short phrase, "
        "unique enough not to change other places wrongly); 'right' is the corrected text. Fix names of forts, "
        "people, places, dates, numbers and English terms. Never rewrite sentences for style.\n"
        "- unclear: words still not clear; they will never be used anywhere.\n"
        "- what_video_covers: 3–6 short lines in English describing what the video really covers.\n"
        "- seed_phrases: 6–10 short phrases (Devanagari Marathi, Roman Marathi and English) to look up in "
        "YouTube search suggestions, all about what the video really covers.\n\n"
        f"Real title: {meta.get('title')}\nDuration (s): {meta.get('duration')}\n\n"
        f"Glossary of earlier confirmed corrections (wrong → right):\n{json.dumps(glossary, ensure_ascii=False)}\n\n"
        f"Old description:\n{original_description}\n\nRaw captions ([m:ss] text):\n{transcript_raw}"
    )
    return _ask(prompt, REVIEW_SCHEMA)


def write_draft(meta, original_description, links, transcript, suggestions, review, note=None,
                previous_draft=None, failed_checks=None):
    prompt = (
        "TASK 2 – Write draft.json for this video, following sections 7–9 and 12 of the rules exactly.\n"
        "- Use ONLY phrases from the real YouTube suggestions below that match what the video covers.\n"
        "- timestamps: English digits (0:00 first), real times from the transcript, labels in Marathi.\n"
        "- links_block: write the old links exactly as they appear in the old description (one per line, keep "
        "short labels like 'WhatsApp:'), or an empty string if the old description has no links.\n"
        "- tags: keep matching old tags, replace clearly non-matching ones (list them in removed_tags with a "
        "reason), always keep the brand tags, stay within 500 characters.\n"
        "- quality_check: one short paragraph – confirm nothing fake, nothing that could harm the channel.\n\n"
        f"Real title (never changed): {meta.get('title')}\nOld tags: {json.dumps(meta.get('tags', []), ensure_ascii=False)}\n"
        f"Old links (must all stay exactly): {json.dumps(links, ensure_ascii=False)}\n\n"
        f"What the video covers:\n{review.get('what_video_covers', '')}\n"
        f"Unclear words (never use): {json.dumps(review.get('unclear', []), ensure_ascii=False)}\n\n"
        f"Real YouTube search suggestions:\n{json.dumps(suggestions, ensure_ascii=False, indent=1)}\n\n"
        f"Old description:\n{original_description}\n\nCorrected transcript:\n{transcript}"
    )
    if previous_draft:
        prompt += f"\n\nCurrent draft:\n{json.dumps(previous_draft, ensure_ascii=False, indent=1)}"
    if note:
        prompt += f"\n\nThe channel owner asked for this improvement (follow it within the rules): {note}"
    if failed_checks:
        prompt += "\n\nThe previous draft FAILED these rule checks – fix every one:\n" + "\n".join(failed_checks)
    draft, usage = _ask(prompt, DRAFT_SCHEMA)
    draft["removed_tag_reasons"] = {r["tag"]: r["reason"] for r in draft.pop("removed_tags", [])}
    if not draft.get("links_block", "").strip():
        draft.pop("links_block", None)
    if not links:
        draft.pop("links_heading", None)
    return draft, usage
