"""One line per slide: the carousel style chosen on 7 Dec 2026 (Desktop/voyce-samples/carousel-research-2026-12-06).

What the research found, within the same author's own posts (272 carousels from 69 authors, plus published studies):
- one big line per slide beat a headline with bullets (1.81x; 7 of 8 authors who did both); 31-80 words a slide in
  headline-and-bullet layouts was the weakest zone, which is what our decks were;
- diagrams and charts beat plain text (1.47x; 1.89x for accounts under 20k); decorative icons added nothing (0.94x);
- five slides or fewer lost (0.63x); 8-12 is the target;
- a "follow / DM / offer" last slide earned nothing; faces and stock people hurt small accounts;
- since May 2026 LinkedIn shows slides 1 and 2 side by side at half width, so both carry big type and the cover is short;
- 18 Dec 2026 (Desktop/voyce-samples/carousel-looks-2026-12-18): in 144 blind-coded winners and losers, the look did not
  predict results (same author, same look: 19.8x and 0.76x); a slide 2 that re-hooks with a new concrete number or
  fact leaned positive (27% of winners vs 22% of losers, 3 vs 0 within author), so slide 2 carries the strongest fact.

So a deck here is typed slides: a cover (a question or a specific claim), one-line slides, and the visual ones built
only from the author's material: a big number or a bar chart when the material states the numbers, steps, chips or a
comparison when it doesn't, one checklist, and an end line that is the last point, never an ask. The writer returns
them; clean() keeps only what the material supports and the type limits allow; render() draws them in the profile's
own look and font. A deck that doesn't survive clean() (fewer than MIN_SLIDES) goes back to the earlier design.

CAROUSEL_STYLE=v2 switches the whole style off.
"""
import logging
import os
import re

from PIL import Image, ImageDraw, ImageFont

import carousel as C

logger = logging.getLogger(__name__)

STYLE = os.getenv("CAROUSEL_STYLE", "lines").strip().lower()
MIN_SLIDES, MAX_SLIDES = 6, 12
KINDS = ("cover", "line", "big", "bars", "steps", "chips", "compare", "check", "end",
         "dots", "ledger", "framework", "figure")   # the last four: 18 Dec 2026, drawn by deck_report.py
MAX_DOTS = 400


def on() -> bool:
    return STYLE == "lines"


# ── the writer ─────────────────────────────────────────────────────────────────────────────────────
SYSTEM = """You turn an author's own material into a LinkedIn carousel in one style: one idea per slide, set large.

Rules for the slides:
- 8 to 12 slides. The first is the cover, the last is the end line.
- Cover: a question the reader wants answered, or one specific claim, at most 10 words. Prefer a question when it
  comes naturally. Optional "sub": at most 14 words.
- Slide 2 sits beside the cover in the feed, so it is the most concrete thing in the material: its strongest number,
  named result or specific fact, the one a reader would repeat. A "big" slide when the material states a number,
  otherwise a "line" with that fact. Never a list, an agenda or an introduction on slide 2.
- Every inner slide carries ONE idea and makes sense on its own, without the slides around it.
- Slide kinds (use the fields shown, nothing else):
  - "line": one sentence, at most 15 words ("text"), with an optional "sub" of at most 20 words, and an optional
    "mark": 2 to 4 words copied exactly from its own "text" that carry the point (a highlighter). At most two marks.
  - "big": a number from the material ("number", exactly as the material states it), what it counts ("label", at most
    8 words), one line on what it means ("line", at most 20 words) and where it comes from ("source", at most 8 words).
    ONLY a number the material states. Never round, convert or invent one.
  - "bars": a small chart ("title" at most 6 words; "bars": 2 to 5 of {"label" at most 4 words, "value" exactly as the
    material states it}, all in the same unit; "source"). ONLY when the material states every value.
  - "steps": a process in order ("title" at most 7 words; "items": 3 to 6 of {"text" at most 6 words, "note" at most 6
    words or ""}). Only steps the material describes.
  - "chips": a short set ("title" at most 7 words; "items": 2 to 4 phrases of at most 7 words).
  - "compare": two sides ("title" at most 5 words; "left" and "right", each {"head" at most 4 words, "items": 2 to 4 of
    at most 6 words}). The right side is the better way.
  - "check": a checklist the reader can use ("title" at most 5 words; "items": 3 to 5 of at most 7 words). At most one,
    placed second to last.
  - "end": the last point in one line, at most 12 words. Never a call to action, never "follow", "DM", "comment",
    "link", "save this" or an offer.
  - "dots": a count shown as one dot per unit ("number" as the material states it, e.g. "250 + 100"; "label" at most 8
    words; "parts": 1 to 3 of {"label" at most 3 words, "n": a whole number the material states}, together 12 to 400;
    "source"). ONLY counts the material states. At most one.
  - "ledger": the key numbers on one page ("title" at most 6 words; "rows": 3 to 5 of {"label" at most 6 words,
    "value" exactly as the material states it}; "source"). When the material has 3 or more numbers that belong
    together. At most one.
  - "framework": the author's own named method or model ("title" at most 7 words; "items": 3 to 6 parts of at most 3
    words each, in the material's own words). ONLY when the material names it. At most one.
  - "figure": the author's own photos, ONLY from the list "Photos you may use" ("photos": 1 or 2 of their ids;
    "text": optional line of at most 12 words that the photos prove; "caption": what they show, at most 16 words,
    from the photo notes and the material only: never name a campaign, client, place or date the photo's own note or
    tags don't name). At most two. Never without that list.
- At least two visual slides (big, bars, dots, ledger, steps, chips, compare, framework, figure). With numbers in the
  material, use big, bars, dots or ledger for them; without numbers, use steps, chips, compare or framework. A photo
  that shows the work is the strongest proof: use it when one fits.
- No emojis, no icons, no hashtags on slides, no "swipe". Plain words a 15-year-old uses. The author's voice.
- Never invent a fact, number, client, quote or story. Everything comes from the material.

Rules for "post_text" (the LinkedIn caption that goes with it):
- Line 1 under 60 characters; first person (I, my, we) when it is the author's own story or work. Never a question.
- 150 to 300 words, short paragraphs, plain English, the author's voice. Say what the carousel holds in a line.
- End on the point. No "Comment X", no "DM me", no "follow", no question to the reader, no hashtags unless the
  author's own posts use them. No em dashes.

Return ONLY JSON."""

SCHEMA = """{
  "slides": [
    {"kind": "cover", "text": "...", "sub": "..."},
    {"kind": "line", "text": "...", "sub": ""},
    {"kind": "big", "number": "...", "label": "...", "line": "...", "source": "..."},
    {"kind": "bars", "title": "...", "bars": [{"label": "...", "value": "..."}], "source": "..."},
    {"kind": "steps", "title": "...", "items": [{"text": "...", "note": ""}]},
    {"kind": "chips", "title": "...", "items": ["..."]},
    {"kind": "compare", "title": "...", "left": {"head": "...", "items": ["..."]}, "right": {"head": "...", "items": ["..."]}},
    {"kind": "check", "title": "...", "items": ["..."]},
    {"kind": "dots", "number": "...", "label": "...", "parts": [{"label": "...", "n": 0}], "source": "..."},
    {"kind": "ledger", "title": "...", "rows": [{"label": "...", "value": "..."}], "source": "..."},
    {"kind": "framework", "title": "...", "items": ["..."]},
    {"kind": "figure", "photos": ["wm_..."], "text": "", "caption": "..."},
    {"kind": "end", "text": "..."}
  ],
  "post_text": "..."
}"""


def generate(context: str, source_text: str, company: dict | None = None) -> dict | None:
    """A deck in this style from the same context the earlier writer gets, as a carousel content dict, or None
    (then the caller uses the earlier design)."""
    from llm import generate_json
    photos = _photos_for(company, source_text)
    shelf = ("\n\nPhotos you may use (the author's own; id: what it is, its note):\n" +
             "\n".join(f"- {p['id']}: {p.get('kind', '')}, {', '.join(p.get('tags') or [])}: {p.get('note', '')}"
                       for p in photos.values())) if photos else "\n\nPhotos you may use: none, so no figure slides."
    prompt = (f"{context}{shelf}\n\nBuild the carousel around the most useful or surprising idea in the material. "
              f"Return ONLY valid JSON in this shape:\n{SCHEMA}")
    try:
        raw = generate_json(prompt, system=SYSTEM, max_tokens=5000, temperature=0.7,
                            model=C.CLAUDE_CAROUSEL_MODEL, effort=C.CLAUDE_CAROUSEL_EFFORT)
    except Exception as e:
        logger.warning(f"[Deck] lines writer failed: {e}")
        return None
    deck = clean(raw or {}, source_text, photos)
    if not deck:
        logger.info("[Deck] lines deck too thin after checks; earlier design instead")
        return None
    return to_content(deck)


def _photos_for(company: dict | None, text: str, limit: int = 8) -> dict:
    """The author's work pictures this material is about (work_media's own rule: a brand or award the material names,
    or team pictures when it is about the team), as id -> tags, kind and note. No images are read here."""
    cid = (company or {}).get("id")
    if not cid or not text:
        return {}
    try:
        import work_media as WM
        docs = list(WM._col().find({"company_id": cid}, {"_id": 0, "image": 0}))
        docs = [d for d in docs if d.get("kind") not in WM.PAIR_KINDS]   # a before/after goes out whole, not as a figure
        named = [d for d in docs if d.get("kind") != "team" and any(WM._named(t, text) for t in d.get("tags") or [])]
        if not named and WM._TEAM_WORDS.search(text):
            named = [d for d in docs if d.get("kind") == "team"]
        named.sort(key=lambda d: (int(d.get("uses") or 0), d.get("used_at") or ""))
        return {d["id"]: {k: d.get(k) for k in ("id", "kind", "tags", "note")} for d in named[:limit]}
    except Exception:
        logger.warning("[Deck] work pictures unavailable", exc_info=True)
        return {}


def _mark_words(mark, text: str) -> str:
    """The highlighter words, only when they are a run of the line's own words (2 to 4)."""
    norm = lambda w: "".join(ch for ch in w.lower() if ch.isalnum())
    want = [w for w in str(mark or "").split() if norm(w)]
    have = [norm(w) for w in text.split()]
    if not 2 <= len(want) <= 4:
        return ""
    want_n = [norm(w) for w in want]
    ok = any(have[i:i + len(want_n)] == want_n for i in range(len(have) - len(want_n) + 1))
    return " ".join(want) if ok else ""


# ── the checks ─────────────────────────────────────────────────────────────────────────────────────
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿️]")
_ASK = re.compile(r"\b(follow|dm\b|comment|link in|subscribe|sign up|book a|save this|share this|repost|"
                  r"message me|reach out|swipe)\b", re.I)


def _t(v, words: int) -> str:
    """Text cleaned; "" when it runs well past its word limit (a slide that long is the old style)."""
    s = " ".join(_EMOJI.sub("", str(v or "")).replace("—", ",").replace("–", "-").split()).strip()
    return "" if len(s.split()) > int(words * 1.35) + 1 else s


def _items(xs, lo: int, hi: int, words: int) -> list:
    out = [x for x in (_t(x, words) for x in (xs or []) if not isinstance(x, dict)) if x]
    return out[:hi] if len(out) >= lo else []


def clean(raw: dict, source: str, photos: dict | None = None) -> dict | None:
    """The writer's slides that the material and the type limits allow; None when fewer than MIN_SLIDES remain.
    photos: the work pictures the writer was offered (a figure may use only those)."""
    slides = raw.get("slides") if isinstance(raw, dict) else None
    if not isinstance(slides, list):
        return None
    out = []
    for s in slides:
        if not isinstance(s, dict) or s.get("kind") not in KINDS:
            continue
        k = s["kind"]
        if k in ("cover", "line"):
            text = _t(s.get("text"), 10 if k == "cover" else 15)
            if text:
                out.append({"kind": k, "text": text, "sub": _t(s.get("sub"), 14 if k == "cover" else 20)})
                if k == "line" and sum(1 for x in out if x.get("mark")) < 2:
                    mk = _mark_words(s.get("mark"), text)
                    if mk:
                        out[-1]["mark"] = mk
        elif k == "dots" and not any(x["kind"] == "dots" for x in out):
            parts = []
            for pt in (s.get("parts") or [])[:3]:
                try:
                    n = int(str((pt or {}).get("n", "")).replace(",", ""))
                except (TypeError, ValueError):
                    parts = []
                    break
                lab = _t((pt or {}).get("label"), 3)
                if not (lab and n > 0 and C._number_in(str(n), source)):
                    parts = []
                    break
                parts.append({"label": lab, "n": n})
            label = _t(s.get("label"), 8)
            if parts and label and 12 <= sum(p["n"] for p in parts) <= MAX_DOTS:
                num = " ".join(str(s.get("number") or "").split())[:14]
                num = num if num and C._number_in(num.split()[0], source) else " + ".join(str(p["n"]) for p in parts)
                out.append({"kind": "dots", "number": num, "label": label, "parts": parts, "source": _t(s.get("source"), 8)})
        elif k == "ledger" and not any(x["kind"] == "ledger" for x in out):
            rows = []
            for r in (s.get("rows") or [])[:5]:
                lab = _t((r or {}).get("label"), 6)
                val = " ".join(str((r or {}).get("value") or "").split())[:14]
                if lab and val and C._number_in(val, source):
                    rows.append({"label": lab, "value": val})
            title = _t(s.get("title"), 6)
            if title and len(rows) >= 3:
                out.append({"kind": "ledger", "title": title, "rows": rows, "source": _t(s.get("source"), 8)})
        elif k == "framework" and not any(x["kind"] == "framework" for x in out):
            items = [x for x in (_t(i, 3) for i in (s.get("items") or [])[:6] if not isinstance(i, dict)) if x]
            title = _t(s.get("title"), 7)
            fw = C._framework_parts(title, items, source) if title and items else {"fw_parts": []}
            if fw.get("fw_parts") and len(fw["fw_parts"]) == len(items):
                out.append({"kind": "framework", "title": title, "items": fw["fw_parts"]})
        elif k == "figure" and photos and sum(1 for x in out if x["kind"] == "figure") < 2:
            ids = [i for i in (s.get("photos") or []) if isinstance(i, str) and i in photos][:2]
            used = {i for x in out if x["kind"] == "figure" for i in x["photos"]}
            ids = [i for i in ids if i not in used]
            if ids:
                kinds = [photos[i].get("kind", "") for i in ids]
                out.append({"kind": "figure", "photos": ids, "kinds": kinds, "text": _t(s.get("text"), 12),
                            "caption": _t(s.get("caption"), 16), "source": _t(s.get("source"), 8)})
        elif k == "end":
            text = _t(s.get("text"), 12)
            if text and not _ASK.search(text):
                out.append({"kind": "end", "text": text})
        elif k == "big":
            num = " ".join(str(s.get("number") or "").split())[:14]
            label = _t(s.get("label"), 8)
            if num and label and C._number_in(num, source):
                out.append({"kind": "big", "number": num, "label": label, "line": _t(s.get("line"), 20),
                            "source": _t(s.get("source"), 8)})
        elif k == "bars":
            bars = [b for b in C._chart_bars(s.get("bars"), source) if C._plot_value(b["value"]) is not None]
            title = _t(s.get("title"), 6)
            if title and len(bars) >= 2:
                out.append({"kind": "bars", "title": title, "bars": bars[:5], "source": _t(s.get("source"), 8)})
        elif k == "steps":
            items = []
            for it in s.get("items") or []:
                it = it if isinstance(it, dict) else {"text": it}
                tx = _t(it.get("text"), 6)
                if tx:
                    items.append({"text": tx, "note": _t(it.get("note"), 6)})
            title = _t(s.get("title"), 7)
            if title and 3 <= len(items):
                out.append({"kind": "steps", "title": title, "items": items[:6]})
        elif k == "chips":
            items, title = _items(s.get("items"), 2, 4, 7), _t(s.get("title"), 7)
            if title and items:
                out.append({"kind": "chips", "title": title, "items": items})
        elif k == "compare":
            sides = []
            for side in (s.get("left"), s.get("right")):
                side = side if isinstance(side, dict) else {}
                head, items = _t(side.get("head"), 4), _items(side.get("items"), 2, 4, 6)
                if head and items:
                    sides.append({"head": head, "items": items})
            title = _t(s.get("title"), 5)
            if title and len(sides) == 2:
                out.append({"kind": "compare", "title": title, "left": sides[0], "right": sides[1]})
        elif k == "check":
            items, title = _items(s.get("items"), 3, 5, 7), _t(s.get("title"), 5)
            if title and items and not any(x["kind"] == "check" for x in out):
                out.append({"kind": "check", "title": title, "items": items})
    # a cover first and an end line last, made from the nearest line slide when the writer's didn't survive
    if not out:
        return None
    if out[0]["kind"] != "cover":
        first = next((x for x in out if x["kind"] in ("cover", "line")), None)
        if not first:
            return None
        out.remove(first)
        out.insert(0, {"kind": "cover", "text": first["text"], "sub": first.get("sub", "")})
    out = [out[0]] + [x for x in out[1:] if x["kind"] != "cover"]
    if out[-1]["kind"] != "end":
        last = next((x for x in reversed(out[1:]) if x["kind"] in ("end", "line")), None)
        if not last:
            return None
        out.remove(last)
        out.append({"kind": "end", "text": last["text"]})
    out = out[:1] + [x for x in out[1:-1] if x["kind"] != "end"] + out[-1:]
    if len(out) > MAX_SLIDES:   # keep the cover, the end and the checklist; trim from the middle
        keep_check = [x for x in out[1:-1] if x["kind"] == "check"]
        middle = [x for x in out[1:-1] if x["kind"] != "check"][:MAX_SLIDES - 2 - len(keep_check)]
        out = out[:1] + middle + keep_check + out[-1:]
    if len(out) < MIN_SLIDES:
        return None
    post = str(raw.get("post_text") or "").replace("—", ",").strip()
    return {"slides": out, "post_text": post}


def to_content(deck: dict) -> dict:
    """The deck in the carousel content shape the rest of Voyce reads (cover headline, caption), with its slides."""
    s = deck["slides"]
    return {"deck": "lines", "lines_slides": s,
            "hook_slide": {"headline": s[0]["text"], "subtext": s[0].get("sub", "")},
            "content_slides": [], "recap_slide": None,
            "cta_slide": {"headline": s[-1]["text"], "cta": ""},
            "post_text": deck.get("post_text", "")}


# ── the renderer ───────────────────────────────────────────────────────────────────────────────────
S = C._SCALE
W, H = C.SLIDE_W * S, C.SLIDE_H * S
M = 96 * S
CW = W - 2 * M
_BODY_FONTS = {"poppins": ("Poppins-Regular.ttf", "Poppins-SemiBold.ttf", "Poppins-Bold.ttf"),
               "montserrat": (None, None, "Montserrat-Bold.ttf"),
               "instrument sans": ("InstrumentSans-Variable.ttf", "InstrumentSans-Bold.ttf", "InstrumentSans-Bold.ttf")}


def _disp(px: float, key: str):
    return C._display_font(int(px * S), key)


def _body(px: float, key: str, w: str = "regular"):
    names = _BODY_FONTS.get((key or "").strip().lower())
    name = names and names[{"regular": 0, "semi": 1, "bold": 2}[w]]
    if name:
        try:
            return ImageFont.truetype(os.path.join(C._FONTS_DIR, name), int(px * S))
        except Exception:
            pass
    return C._font(int(px * S), bold=(w == "bold"), semi=(w == "semi"))


_GLYPH_OK: dict = {}


def _has_glyph(f, ch: str) -> bool:
    """Whether the font draws ch itself, not its empty box: a glyph whose bitmap is the missing-glyph box is missing
    (18 Dec 2026: Vimal Suchak's "4.9★ on Google" came out as "4.9□")."""
    key = (getattr(f, "path", ""), f.size, ch)
    if key not in _GLYPH_OK:
        a, b = f.getmask(ch), f.getmask("\u0378")   # U+0378 is unassigned: every font draws its missing box
        _GLYPH_OK[key] = not (a.size == b.size and bytes(a) == bytes(b))
    return _GLYPH_OK[key]


def _fb_font(f):
    return C._font(int(f.size * 0.8), bold=True)   # Inter has the stars, ticks and arrows the display fonts lack


def _tw_fb(d, text: str, f) -> int:
    return sum(int(d.textlength(ch, font=f if ch.isspace() or _has_glyph(f, ch) else _fb_font(f))) for ch in text)


def _text_fb(d, xy, text: str, f, fill):
    """d.text, with any character the font lacks drawn in Inter on the same baseline."""
    if all(ch.isascii() or _has_glyph(f, ch) for ch in text):
        d.text(xy, text, font=f, fill=fill)
        return
    x, y = xy
    asc = f.getmetrics()[0]
    for ch in text:
        if ch.isspace() or _has_glyph(f, ch):
            d.text((x, y), ch, font=f, fill=fill)
            x += int(d.textlength(ch, font=f))
        else:
            fb = _fb_font(f)
            d.text((x, y + asc - fb.getmetrics()[0]), ch, font=fb, fill=fill)
            x += int(d.textlength(ch, font=fb))


def _lh(d, f) -> int:
    return d.textbbox((0, 0), "Hg", font=f)[3]


def _fit(d, text: str, sizes, make, max_w: int, max_h: int, max_lines: int, gap: float = 1.12):
    """The largest size whose wrapped text fits: (font, lines, height), or the smallest size cut to max_lines."""
    for px in sizes:
        f = make(px)
        lines = C._wrap(d, text, f, max_w)
        h = int(len(lines) * _lh(d, f) * gap)
        if len(lines) <= max_lines and h <= max_h:
            return f, lines, h
    f = make(sizes[-1])
    lines = C._wrap(d, text, f, max_w)[:max_lines]
    return f, lines, int(len(lines) * _lh(d, f) * gap)


def _draw_lines(d, lines, f, x: int, y: int, col, gap: float = 1.12) -> int:
    for ln in lines:
        d.text((x, y), ln, font=f, fill=col)
        y += int(_lh(d, f) * gap)
    return y


def _rel_lum(c) -> float:
    """WCAG relative luminance (carousel._luminance is a quick perceived brightness, not this)."""
    def ch(v):
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in tuple(c)[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b) -> float:
    la, lb = sorted((_rel_lum(a), _rel_lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _readable(col, bg, ink, need: float = 3.0):
    """col, pulled toward ink until it reads on bg (a pale brand orange on white became a dark orange)."""
    c = tuple(col)
    dark_bg = C._luminance(bg) < 0.5
    toward = (255, 255, 255) if dark_bg else (0, 0, 0)   # darkening keeps the hue (orange stays orange); ink made it muddy
    for t in (0.0, 0.12, 0.24, 0.36, 0.5):
        cc = C._mix(c, toward, t)
        if _contrast(cc, bg) >= need:
            return cc
    return tuple(ink)


def _theme(t: dict) -> dict:
    def g(k, dflt):
        v = t.get(k)
        if isinstance(v, str):   # a hex colour from a kit stored as text
            v = C._hex_to_rgb(v)
        return tuple(v) if v else tuple(dflt)
    bg, ink = g("bg", (247, 245, 240)), g("ink", (18, 20, 26))
    out = {"bg": bg, "ink": ink, "body": g("body", C._mix(ink, bg, 0.2)), "muted": g("muted", C._mix(ink, bg, 0.45)),
           "rule": g("rule", C._mix(ink, bg, 0.85)), "accent": g("accent", ink), "marker": g("marker", C._mix(ink, bg, 0.85))}
    out["accent_text"] = _readable(out["accent"], bg, ink)
    out["panel"] = C._mix(bg, (255, 255, 255), 0.6) if C._luminance(bg) > 0.5 else C._mix(bg, (255, 255, 255), 0.08)
    return out


def _page(t: dict):
    img = Image.new("RGB", (W, H), t["bg"])
    return img, ImageDraw.Draw(img)


def _mark(d, t: dict, num: int, total: int, key: str):
    d.text((M, 56 * S), f"{num} / {total}", font=_body(30, key, "semi"), fill=t["muted"])   # 30 px floor (16 Dec 2026)


def _name_bar(img, d, t: dict, name: str, title: str, avatar, key: str):
    """The author on the cover and the last slide. 16 Dec 2026: name 36 and title 32 px with an 84 px photo, as on the
    cards (they were 30 and 24, about 11 and 9 px on a phone)."""
    size = 84 * S
    y = H - 64 * S - size
    try:
        import designs
        designs._photo(img, avatar, name, M, y, size, {**t, "accent": t["accent"]}, ring=False)
    except Exception:
        d.ellipse([M, y, M + size, y + size], fill=t["accent"])
    fn, ft = _body(36, key, "semi"), _body(32, key)
    x = M + size + 22 * S
    if title:
        top = y + (size - (_lh(d, fn) + 4 * S + _lh(d, ft))) // 2
        d.text((x, top), C._fit_one_line(d, name, fn, CW - size), font=fn, fill=t["ink"])
        d.text((x, top + _lh(d, fn) + 4 * S), C._fit_one_line(d, title, ft, CW - size), font=ft, fill=t["muted"])
    else:
        d.text((x, y + (size - _lh(d, fn)) // 2), C._fit_one_line(d, name, fn, CW - size), font=fn, fill=t["ink"])


def _source(d, t: dict, text: str, key: str):
    if text:
        f = _body(32, key)   # 32 px floor (16 Dec 2026; it was 26)
        d.text((M, H - 64 * S - _lh(d, f)), C._fit_one_line(d, text, f, CW), font=f, fill=t["muted"])


def _title(d, t: dict, text: str, key: str, y: int, sizes=(84, 76, 70, 64)) -> int:   # 64+ reads two-up
    f, lines, h = _fit(d, text, sizes, lambda p: _disp(p, key), CW, 260 * S, 3)
    return _draw_lines(d, lines, f, M, y, t["ink"]) + 30 * S


def _cover(s, t, key, name, title, avatar, total, end=False):
    img, d = _page(t)
    if end:
        _mark(d, t, total, total, key)
    sizes = (104, 96, 88, 80, 72) if end else (118, 108, 98, 90, 82)
    f, lines, h = _fit(d, s["text"], sizes, lambda p: _disp(p, key), CW, 620 * S, 6, 1.08)
    y = _draw_lines(d, lines, f, M, (320 if end else 240) * S, t["ink"], 1.08)
    if not end and s.get("sub"):
        fs, ls, _ = _fit(d, s["sub"], (44, 40, 36), lambda p: _body(p, key, "regular"), CW, 220 * S, 3, 1.3)
        _draw_lines(d, ls, fs, M, y + 40 * S, t["body"], 1.3)
    _name_bar(img, d, t, name, title, avatar, key)
    return img


def _line(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    f, lines, h = _fit(d, s["text"], (92, 84, 76, 68), lambda p: _disp(p, key), CW, 620 * S, 6, 1.1)
    y = _draw_lines(d, lines, f, M, 300 * S, t["ink"], 1.1)
    if s.get("sub"):
        fs, ls, _ = _fit(d, s["sub"], (44, 40, 36), lambda p: _body(p, key), CW, 330 * S, 5, 1.32)
        _draw_lines(d, ls, fs, M, y + 50 * S, t["body"], 1.32)
    return img


def _big(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    n = s["number"]
    px = 300 if len(n) <= 5 else (220 if len(n) <= 8 else 160)
    f = _disp(px, key)
    while _tw_fb(d, n, f) > CW and px > 100:
        px -= 20
        f = _disp(px, key)
    y = 250 * S
    _text_fb(d, (M, y), n, f, t["accent_text"])
    y += int(_lh(d, f) * 1.02) + 40 * S
    fl, ll, hl = _fit(d, s["label"], (70, 62, 56), lambda p: _disp(p, key), CW, 260 * S, 3, 1.08)
    y = _draw_lines(d, ll, fl, M, y, t["ink"], 1.08)
    if s.get("line"):
        fs, ls, _ = _fit(d, s["line"], (44, 40, 36), lambda p: _body(p, key), CW, 300 * S, 5, 1.32)
        _draw_lines(d, ls, fs, M, y + 36 * S, t["body"], 1.32)
    _source(d, t, s.get("source", ""), key)
    return img


def _bars(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 200 * S)
    vals = [C._plot_value(b["value"]) or 0 for b in s["bars"]]
    top = max(vals) * 1.08 or 1
    fl, fv = _body(40, key, "semi"), _body(42, key, "bold")
    y += 50 * S
    for b, v in zip(s["bars"], vals):
        d.text((M, y), C._fit_one_line(d, b["label"], fl, CW - 260 * S), font=fl, fill=t["ink"])
        vw = _tw_fb(d, b["value"], fv)
        _text_fb(d, (W - M - vw, y - 2 * S), b["value"], fv, t["accent_text"])
        y += _lh(d, fl) + 16 * S
        d.rounded_rectangle([M, y, W - M, y + 60 * S], radius=8 * S, fill=t["rule"])
        width = round(CW * v / top) if top else 0
        if width > 0:
            d.rounded_rectangle([M, y, M + width, y + 60 * S], radius=8 * S, fill=t["accent"])
        y += 60 * S + 48 * S
    _source(d, t, s.get("source", ""), key)
    return img


def _steps(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y0 = _title(d, t, s["title"], key, 170 * S, (76, 70, 64))
    items, room = s["items"], H - 150 * S - y0
    r = 40 * S
    for px, npx in ((48, 36), (44, 34), (40, 32), (36, 32)):
        ft, fn = _body(px, key, "semi"), _body(npx, key)
        blocks = []
        for it in items:
            lt = C._wrap(d, it["text"], ft, CW - 2 * r - 34 * S)[:2]
            ln = C._wrap(d, it["note"], fn, CW - 2 * r - 34 * S)[:1] if it.get("note") else []
            blocks.append((lt, ln, max(2 * r, len(lt) * int(_lh(d, ft) * 1.15) + len(ln) * int(_lh(d, fn) * 1.2) + 6 * S)))
        gap = 34 * S
        if sum(b[2] for b in blocks) + gap * (len(blocks) - 1) <= room:
            break
    y = y0 + 20 * S
    nf = _body(38, key, "bold")
    for i, (lt, ln, bh) in enumerate(blocks):
        if i < len(blocks) - 1:
            d.rectangle([M + r - 2 * S, y + 2 * r, M + r + 2 * S, y + bh + gap], fill=t["rule"])
        d.ellipse([M, y, M + 2 * r, y + 2 * r], fill=t["accent"])
        lab = str(i + 1)
        b = d.textbbox((0, 0), lab, font=nf)
        on = (255, 255, 255) if C._luminance(t["accent"]) < 0.55 else t["ink"]
        d.text((M + r - (b[2] - b[0]) // 2 - b[0], y + r - (b[3] - b[1]) // 2 - b[1]), lab, font=nf, fill=on)
        ty = y + 8 * S
        ty = _draw_lines(d, lt, ft, M + 2 * r + 34 * S, ty, t["ink"], 1.15)
        _draw_lines(d, ln, fn, M + 2 * r + 34 * S, ty + 2 * S, t["body"], 1.2)
        y += bh + gap
    return img


def _chips(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 200 * S) + 40 * S
    for px in (52, 46, 42, 38):
        f = _body(px, key, "semi")
        blocks = [C._wrap(d, it, f, CW - 80 * S)[:2] for it in s["items"]]
        hs = [len(b) * int(_lh(d, f) * 1.18) + 68 * S for b in blocks]
        if sum(hs) + 26 * S * (len(hs) - 1) <= H - 160 * S - y:
            break
    for b, h in zip(blocks, hs):
        d.rounded_rectangle([M, y, W - M, y + h], radius=22 * S, fill=t["panel"], outline=t["rule"], width=4 * S)
        _draw_lines(d, b, f, M + 40 * S, y + 34 * S, t["ink"], 1.18)
        y += h + 26 * S
    return img


def _compare(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 170 * S, (76, 70, 64)) + 30 * S
    colw, g = (CW - 28 * S) // 2, 28 * S
    fh, fi = _body(42, key, "bold"), _body(36, key, "semi")
    cols = [(s["left"], M, t["panel"], t["muted"], t["rule"]), (s["right"], M + colw + g, t["marker"], t["ink"], None)]
    hmax = 0
    rendered = []
    for side, x, fill, col, outline in cols:
        lines = [C._wrap(d, side["head"], fh, colw - 64 * S)[:2]] + [C._wrap(d, it, fi, colw - 64 * S)[:3] for it in side["items"]]
        h = 40 * S + len(lines[0]) * int(_lh(d, fh) * 1.15) + 24 * S + sum(len(l) * int(_lh(d, fi) * 1.2) + 24 * S for l in lines[1:]) + 20 * S
        hmax = max(hmax, h)
        rendered.append((lines, x, fill, col, outline))
    hmax = min(hmax, H - 150 * S - y)
    for lines, x, fill, col, outline in rendered:
        d.rounded_rectangle([x, y, x + colw, y + hmax], radius=22 * S, fill=fill, outline=outline, width=4 * S if outline else 0)
        yy = _draw_lines(d, lines[0], fh, x + 32 * S, y + 40 * S, col if outline else t["ink"], 1.15) + 24 * S
        for l in lines[1:]:
            yy = _draw_lines(d, l, fi, x + 32 * S, yy, col, 1.2) + 24 * S
    return img


def _check(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 170 * S, (76, 70, 64)) + 20 * S
    for px in (46, 42, 38):
        f = _body(px, key, "semi")
        blocks = [C._wrap(d, it, f, CW - 90 * S)[:2] for it in s["items"]]
        if sum(len(b) * int(_lh(d, f) * 1.25) + 40 * S for b in blocks) <= H - 160 * S - y:
            break
    box = 54 * S
    for b in blocks:
        d.rounded_rectangle([M, y + 4 * S, M + box, y + 4 * S + box], radius=12 * S, outline=t["accent_text"], width=5 * S)
        d.line([(M + 13 * S, y + 4 * S + 28 * S), (M + 23 * S, y + 4 * S + 39 * S), (M + 41 * S, y + 4 * S + 16 * S)],
               fill=t["accent_text"], width=6 * S)
        y = _draw_lines(d, b, f, M + box + 30 * S, y, t["ink"], 1.25) + 40 * S
    return img


_DRAW = {"line": _line, "big": _big, "bars": _bars, "steps": _steps, "chips": _chips, "compare": _compare, "check": _check}


def _plain(s: dict) -> dict | None:
    """A slide of a kind only "The Report" draws (deck_report.py), as the nearest kind this look has; None to leave it
    out (a figure with no line: this look has no photo slide)."""
    k = s.get("kind")
    if k == "dots":
        return {"kind": "big", "number": s["number"], "label": s["label"], "line": "", "source": s.get("source", "")}
    if k == "ledger":
        return {"kind": "chips", "title": s["title"], "items": [f"{r['label']}: {r['value']}" for r in s["rows"][:4]]}
    if k == "framework":
        return {"kind": "steps", "title": s["title"], "items": [{"text": x, "note": ""} for x in s["items"]]}
    if k == "figure":
        return {"kind": "line", "text": s["text"], "sub": ""} if s.get("text") else None
    return s


def render(content: dict, t: dict, t_dark: dict, name: str, title: str, avatar, font_key: str = "") -> list:
    """The deck's slides as images (1080 x 1350): the cover and end line on the dark set, the rest on the light one."""
    slides = content.get("lines_slides") or []
    keep_exhibits = content.get("deck_style") == "lines"
    if not keep_exhibits:
        slides = [x for x in (_plain(s) for s in slides) if x]
    exhibit = figure = 0
    title = (title or "").split("|")[0].strip()   # the first part of a long headline-style designation
    light, dark = _theme(t), _theme(t_dark)
    total, out = len(slides), []
    for i, s in enumerate(slides, 1):
        if s["kind"] == "cover":
            img = _cover(s, dark, font_key, name, title, avatar, total)
        elif s["kind"] == "end":
            img = _cover(s, dark, font_key, name, title, avatar, total, end=True)
        elif keep_exhibits and s["kind"] in ("dots", "ledger", "figure", "framework"):
            # Switching layouts must keep photos, dot groups, source lines and the fifth metric.
            import deck_report as report
            paper, reverse = report._palette(t, t_dark, True)
            exhibit += s["kind"] in ("dots", "ledger")
            figure += s["kind"] == "figure"
            img = report._DRAW[s["kind"]](s, reverse if s["kind"]=="ledger" else paper,
                                          i,total,exhibit=exhibit,fig=figure,name=name)
        else:
            img = _DRAW[s["kind"]](s, light, font_key, i, total)
        out.append(img.resize((C.SLIDE_W, C.SLIDE_H), Image.LANCZOS) if S != 1 else img)
    return out
