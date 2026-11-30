"""The author's picture style (30 Nov 2026): one line that tells Voyce's AI picture steps what the author's own feed
looks like (its places and objects, light, palette, mood), so a photo or an Idea picture looks like it belongs there.

Why: Sujata Mukherjee's feed is warm natural light, plants, soil and calm spiritual spaces in greens and golds; a cold
office still life beside her posts reads as somebody else's. The line is kept on the profile (picture_style), edited in
Settings, and can be suggested from the pictures in the author's recent LinkedIn posts: Firecrawl fetches the posts
(one call), the pictures go on one labelled sheet with their likes, and Claude describes the look of the best ones.
"""
import io
import json
import logging
import os
import re

import requests
from PIL import Image, ImageDraw, ImageFont

MAX_LEN = 300
_SHEET_MAX = 9


def clean(text: str) -> str:
    """The style line as stored: one line, plain, at most MAX_LEN characters, never cut mid-word."""
    s = " ".join(str(text or "").split())
    if len(s) <= MAX_LEN:
        return s
    cut = s[:MAX_LEN]
    cut = cut[:cut.rfind(" ")] if " " in cut else cut
    return cut.rstrip(" ,;:-")


def for_prompt(company: dict | None) -> str:
    """The style line to give a picture step, or "" when the profile has none."""
    return clean((company or {}).get("picture_style") or "")


def _recent_pictures(linkedin_url: str) -> list:
    """[(image url, likes)] from the author's recent LinkedIn posts, via Firecrawl's profile-posts provider."""
    key = os.getenv("FIRECRAWL_API_KEY", "")
    if not key or not linkedin_url:
        return []
    body = {"alexandria": {"provider": "harvestapi", "capability": "linkedin/profile-posts",
                           "options": {"profile": linkedin_url}}}
    r = requests.post("https://api.firecrawl.dev/v2/scrape", json=body, timeout=150,
                      headers={"Authorization": f"Bearer {key}"})
    r.raise_for_status()
    a = (r.json().get("data") or {}).get("alexandria")
    a = a[0] if isinstance(a, list) else (a or {})
    out = []
    for e in ((a.get("data") or {}).get("elements") or a.get("records") or []):
        likes = ((e.get("engagement") or {}).get("likes")) or 0
        for im in (e.get("postImages") or [])[:1]:     # one picture per post: the first is the one in the feed
            url = im.get("url") if isinstance(im, dict) else im
            if url:
                out.append((url, int(likes) if str(likes).isdigit() else 0))
    return out


def _pick(pictures: list) -> list:
    """What goes on the sheet: the six best-liked pictures (what works) and the three least liked (what to avoid)."""
    ranked = sorted(pictures, key=lambda p: -p[1])
    if len(ranked) <= _SHEET_MAX:
        return ranked
    return ranked[:6] + ranked[-3:]


def _sheet(pictures: list) -> bytes | None:
    """The pictures on one sheet, three across, each with its likes above it; None when none downloads."""
    tiles = []
    for url, likes in _pick(pictures):
        if len(tiles) >= _SHEET_MAX:
            break
        try:
            b = requests.get(url, timeout=15).content
            im = Image.open(io.BytesIO(b)).convert("RGB")
            im.thumbnail((400, 400))
            tiles.append((im, likes))
        except Exception:
            continue
    if not tiles:
        return None
    w, h, lab, pad = 400, 400, 34, 12
    cols = 3
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (w + pad) + pad, rows * (h + lab + pad) + pad), (245, 245, 245))
    d = ImageDraw.Draw(sheet)
    try:
        f = ImageFont.truetype(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "Inter-SemiBold.ttf"), 22)
    except Exception:
        f = ImageFont.load_default()
    for k, (im, likes) in enumerate(tiles):
        x, y = pad + (k % cols) * (w + pad), pad + (k // cols) * (h + lab + pad)
        d.text((x, y + 4), f"{likes} likes", fill=(20, 20, 20), font=f)
        sheet.paste(im, (x + (w - im.width) // 2, y + lab + (h - im.height) // 2))
    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


_SUGGEST_SYSTEM = """You are an art director setting up an AI picture tool for one LinkedIn author. You describe the look
of their own feed so new pictures belong in it. Plain words, no jargon, no praise."""


def suggest(company: dict) -> dict:
    """{"style": the suggested line, "seen": what was looked at, "pictures": n} or {"error": a plain message}."""
    url = (company or {}).get("linkedin_url") or ""
    if not url:
        return {"error": "Add your LinkedIn profile link to this profile first, or write your style in a line."}
    try:
        pics = _recent_pictures(url)
    except Exception as e:
        logging.info(f"[PictureStyle] fetching posts failed: {e}")
        return {"error": "Voyce couldn't read your recent LinkedIn posts just now. Write your style in a line instead."}
    sheet = _sheet(pics)
    if not sheet:
        return {"error": "No pictures in your recent LinkedIn posts to learn from. Write your style in a line instead."}
    from llm import look_json
    prompt = (f"These are pictures from {company.get('name') or 'the author'}'s LinkedIn posts, each with its likes above "
              "it: their best-liked and their least-liked. Describe the look an AI picture tool should follow so new "
              "pictures belong in this feed, favouring the better-liked pictures.\n"
              "Describe the pictures only, leading with the light, the colours and the mood, then the kinds of "
              "settings. It is a look every picture can follow, not a list of objects to put in every picture: never "
              "name things like plants or props as must-haves. Leave out text, fonts, logos, watermarks and layout: "
              "the tool sets those itself. Never one specific scene or pose.\n"
              'Return JSON: {"style": "one line, max 40 words, e.g. Warm natural daylight; greens, golds and earthy '
              'tans; calm, uplifting mood; real, well-kept Indian homes, classrooms and green outdoor spaces", '
              '"avoid": "max 12 words: the look of their '
              'weakest pictures (not their text or layout), or empty", "seen": "max 25 words: what kinds of pictures '
              'are on the sheet"}')
    r = look_json(prompt, sheet, system=_SUGGEST_SYSTEM) or {}
    style = " ".join(str(r.get("style") or "").split())
    avoid = " ".join(str(r.get("avoid") or "").split())
    if not style:
        return {"error": "Voyce couldn't describe your pictures this time. Write your style in a line instead."}
    if avoid:   # the look comes first and whole; the avoid clause gets what room is left, cut at a word
        head = clean(style).rstrip(".")
        room = MAX_LEN - len(head) - len(". Avoid .")
        if room >= 20:
            tail = avoid[0].lower() + avoid[1:]
            tail = tail if len(tail) <= room else tail[:room][:tail[:room].rfind(" ")].rstrip(" ,;:-")
            style = f"{head}. Avoid {tail.rstrip('.')}."
    style = clean(style)
    return {"style": style, "seen": " ".join(str(r.get("seen") or "").split())[:200], "pictures": min(len(pics), _SHEET_MAX)}
