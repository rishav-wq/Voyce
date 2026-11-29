import csv
import io
import re
import zipfile

import pdfplumber
from dotenv import load_dotenv

from llm import generate_json, generate_vision, _extract_json

load_dotenv()


# ── PDF Parser ────────────────────────────────────────────────────────────────

def parse_linkedin_pdf(file_bytes: bytes) -> dict:
    """A LinkedIn profile PDF (their profile -> More -> Save to PDF): headline, About, every role
    with dates, education. It holds no posts, so it is career facts (for ideas and the fact check),
    never a source of voice: analysing it for "writing style" only produced guesses."""
    text = ""
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            text += (page.extract_text() or "") + "\n"
    text = re.sub(r"(?m)^\s*Page \d+ of \d+\s*$", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 80:
        raise ValueError("That PDF has no readable text. Download it again from their LinkedIn profile: More → Save to PDF.")
    # 24,000 (was 8,000, which stored two profiles cut mid-word; the writer reads generator.FACTS_CHARS of it)
    return {"type": "pdf", "profile_text": text[:24000], "posts_found": 0, "cut": len(text) > 24000}


# ── ZIP Archive Parser ────────────────────────────────────────────────────────

def parse_linkedin_zip(file_bytes: bytes) -> dict:
    """
    Parse LinkedIn data export ZIP.
    Key files: Posts.csv, Shares.csv, Profile.csv, Connections.csv
    """
    extracted = {}

    with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
        names = z.namelist()

        # Posts / Shares
        posts = _read_csv_from_zip(z, names, ["Posts.csv", "Shares.csv"])
        if posts:
            post_texts = []
            for row in posts[:30]:  # top 30 posts
                text = row.get("ShareCommentary") or row.get("Share Commentary") or \
                       row.get("Content") or row.get("Message") or ""
                if text.strip():
                    post_texts.append(text.strip())
            extracted["posts"] = post_texts

        # Profile
        profile = _read_csv_from_zip(z, names, ["Profile.csv"])
        if profile:
            extracted["profile"] = profile[0] if profile else {}

        # About / Summary
        about = _read_csv_from_zip(z, names, ["About.csv"])
        if about:
            extracted["about"] = about

    combined_text = _build_combined_text(extracted)
    return {
        "type": "zip",
        "posts_found": len(extracted.get("posts", [])),
        "raw_text": combined_text[:6000],
        "analysis": _analyze_linkedin_data(combined_text, "data archive"),
        "top_posts": extracted.get("posts", [])[:10],
    }


def _read_csv_from_zip(z: zipfile.ZipFile, names: list, candidates: list) -> list[dict]:
    for candidate in candidates:
        # Try exact match and case-insensitive match
        match = next((n for n in names if n.lower().endswith(candidate.lower())), None)
        if match:
            try:
                with z.open(match) as f:
                    content = f.read().decode("utf-8", errors="ignore")
                    reader = csv.DictReader(io.StringIO(content))
                    return [row for row in reader]
            except Exception:
                continue
    return []


def _build_combined_text(extracted: dict) -> str:
    parts = []

    if extracted.get("profile"):
        profile = extracted["profile"]
        parts.append(f"Name: {profile.get('First Name', '')} {profile.get('Last Name', '')}")
        parts.append(f"Headline: {profile.get('Headline', '')}")
        parts.append(f"Summary: {profile.get('Summary', '')}")

    if extracted.get("posts"):
        parts.append("\n--- RECENT LINKEDIN POSTS ---")
        for i, post in enumerate(extracted["posts"][:20], 1):
            parts.append(f"\nPost {i}:\n{post}")

    return "\n".join(parts)


# ── AI Analysis ───────────────────────────────────────────────────────────────

def _analyze_linkedin_data(text: str, source: str) -> dict:
    prompt = f"""Analyze this LinkedIn {source} data and extract insights for content strategy.

{text}

Return a JSON object with these exact keys:
{{
  "writing_style": "description of how they write (formal/casual/storytelling/data-driven)",
  "top_topics": ["topic 1", "topic 2", "topic 3", "topic 4", "topic 5"],
  "tone_examples": ["example phrase 1", "example phrase 2"],
  "content_patterns": ["pattern they use often e.g. lists, questions, stories"],
  "audience_focus": "who they seem to write for",
  "avoid_topics": ["topics they never touch or seem to avoid"],
  "post_style_summary": "2 sentence summary of their LinkedIn content style"
}}

Return ONLY valid JSON, no explanation."""

    try:
        return generate_json(prompt, temperature=0.2)
    except Exception:
        return {}


# ── Pasted posts (fastest voice input — works for your own or a prospect's) ────

def parse_pasted_posts(text: str) -> dict:
    """Turn a blob of pasted LinkedIn posts into voice examples + a style analysis.
    Posts should be separated by a divider line (---) or a big gap; if none is found,
    the whole blob is used as a single voice example (still captures the style)."""
    text = (text or "").strip()
    if len(text) < 20:
        return {"type": "pasted", "top_posts": [], "analysis": {}}
    # Split on a divider line (--- === ___) or 3+ consecutive newlines.
    chunks = re.split(r"\n\s*[-=_]{3,}\s*\n|\n{3,}", text)
    posts = [c.strip() for c in chunks if len(c.strip()) >= 40]
    if not posts:
        posts = [text]
    posts = posts[:10]
    combined = "\n\n---\n\n".join(posts)
    return {
        "type": "pasted",
        "top_posts": posts,
        "analysis": _analyze_linkedin_data(combined[:6000], "recent posts"),
    }


# ── Post screenshots (vision) — screenshot 2-3 posts instead of copying text ───

def parse_post_screenshots(images: list[bytes]) -> dict:
    """Read the post text straight out of LinkedIn-post screenshots (vision model),
    ignoring UI chrome, then analyze the writing style like any other voice source."""
    prompt = """These images are screenshots of LinkedIn posts (possibly cropped).
Transcribe the BODY TEXT of each post exactly as written, preserving line breaks.
IGNORE everything that is not the post body: author name/headline, timestamps,
"...see more" / "Follow" buttons, reaction counts, comment sections, and any other UI text.
If a post is cut off mid-sentence, transcribe what is visible.
Return ONLY JSON: {"posts": ["full text of post 1", "full text of post 2", ...]}"""
    try:
        raw = generate_vision(prompt, images, json_mode=True, max_tokens=4096, temperature=0.1)
        data = _extract_json(raw)
        posts = [p.strip() for p in (data.get("posts") or [])
                 if isinstance(p, str) and len(p.strip()) >= 40][:10]
    except Exception:
        posts = []
    if not posts:
        return {"type": "screenshots", "posts_found": 0, "top_posts": [], "analysis": {}}
    combined = "\n\n---\n\n".join(posts)
    return {
        "type": "screenshots",
        "posts_found": len(posts),
        "top_posts": posts,
        "analysis": _analyze_linkedin_data(combined[:6000], "recent posts"),
    }


# ── Unified entry point ───────────────────────────────────────────────────────

def parse_linkedin_upload(filename: str, file_bytes: bytes) -> dict:
    if filename.lower().endswith(".pdf"):
        return parse_linkedin_pdf(file_bytes)
    elif filename.lower().endswith(".zip"):
        return parse_linkedin_zip(file_bytes)
    else:
        raise ValueError("Unsupported file type. Upload a LinkedIn PDF profile or ZIP data export.")
