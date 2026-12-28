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


_BOUND = {"less": r"less than|under|below|fewer than|<", "more": r"more than|over|above|at least|>",
          "about": r"about|around|nearly|almost|~", "up": r"up to"}


def _bounded_in(num: str, source: str) -> bool:
    """A slide's figure, with its limit when it has one ("Less than 10%", "<10%", "$8 billion+"), is in the post with the
    same limit. Such a slide used to be dropped, because only the bare number was matched (28 Dec 2026)."""
    if C._number_in(num, source):
        return True
    s = " ".join((num or "").split())
    kind = next((k for k, p in _BOUND.items() if re.match(rf"(?:{p})\s*(?=[\d$€£₹])", s, re.I)), "")
    core = re.sub(rf"^(?:{_BOUND[kind]})\s*", "", s, flags=re.I) if kind else ""
    if not kind and s.endswith("+"):
        kind, core = "more", s[:-1].strip()
    if not core or not C._number_in(core, source):
        return False
    figure = re.escape(re.search(r"\d[\d,.]*", core)[0].rstrip(".,"))
    return bool(re.search(rf"(?:{_BOUND[kind]})\s*[$€£₹]?\s*{figure}", source, re.I))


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
                num = " ".join(str(s.get("number") or "").split())[:20]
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
            num = " ".join(str(s.get("number") or "").split())[:20]
            label = _t(s.get("label"), 8)
            if num and label and _bounded_in(num, source):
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
        first = next((x for x in out if x["kind"] in ("cover", "line") and _t(x["text"], 10)), None)
        if not first:
            return None
        out.remove(first)
        out.insert(0, {"kind": "cover", "text": first["text"], "sub": _t(first.get("sub", ""), 14)})
    out = [out[0]] + [x for x in out[1:] if x["kind"] != "cover"]
    if out[-1]["kind"] != "end":
        last = next((x for x in reversed(out[1:]) if x["kind"] in ("end", "line") and _t(x["text"], 12)
                     and not _ASK.search(x["text"])), None)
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
    """The largest size whose wrapped text fits: (font, lines, height). Past the last size it keeps shrinking, and it
    never cuts: until 27 Dec 2026 the words past max_lines were left off the slide."""
    for px in (*sizes, *range(int(sizes[-1]) - 4, 27, -4)):
        f = make(px)
        lines = C._wrap(d, text, f, max_w)
        h = int(len(lines) * _lh(d, f) * gap)
        if len(lines) <= max_lines and h <= max_h:
            if len(lines) > 1 and len(lines[-1].split()) == 1:   # no word alone on the last line
                lines = _balance(d, text, f, lines, max_w)
            return f, lines, h
    return f, lines, h


def _balance(d, text: str, f, lines: list, max_w: int) -> list:
    """The same number of lines, broken as evenly as they go: no word alone on the last line ("Why clients left us in /
    2026")."""
    if len(lines) < 2:
        return lines
    def score(ls):
        ws = [_tw_fb(d, x, f) for x in ls]
        # One word of the next sentence hanging on a line ("week. They") costs more than uneven lines do.
        stubs = sum(1 for x in ls if re.search(r"[.!?] \S+$|^\S+[.!?] \S", x))
        return min(ws) / max(ws) - 0.25 * (stubs + (" " not in ls[-1].strip()))
    def pulled(ls):   # the same lines with one word moved down to join a last word standing alone
        front, _, word = ls[-2].rpartition(" ")
        if " " in ls[-1].strip() or not front or _tw_fb(d, word + " " + ls[-1], f) > max_w:
            return ls
        return ls[:-2] + [front, word + " " + ls[-1]]
    best, top = max(((x, score(x)) for x in (lines, pulled(lines))), key=lambda p: p[1])
    for w in range(max_w, int(max_w * 0.45), -max(8, max_w // 60)):
        ls = C._wrap(d, text, f, w)
        if len(ls) != len(lines):
            break
        for x in (ls, pulled(ls)):
            if score(x) > top + 0.02:
                best, top = x, score(x)
    return best


def rows(d, text: str, f, w: int) -> list:
    """All of a row's words, wrapped with no word alone on the last line."""
    return _balance(d, text, f, C._wrap(d, text, f, w), w)


def fit_steps(d, items: list, make_text, make_note, w: int, room: int, gap: int, least: int = 0):
    """(text font, note font, [(text lines, note lines, height)]) for numbered rows: the largest size at which every word
    of every step and note fits. When none does, the steps go out without their notes: a missing note reads better than
    a sentence cut in half."""
    for notes in (True, False):
        for px, npx in ((60, 44), (54, 40), (48, 36), (44, 34), (40, 32), (36, 32), *(() if notes else ((33, 30),))):
            ft, fn = make_text(px), make_note(npx)
            out = []
            for it in items:
                lt = rows(d, it["text"], ft, w)
                ln = rows(d, it["note"], fn, w) if notes and it.get("note") else []
                out.append((lt, ln, max(least, len(lt) * int(_lh(d, ft) * 1.15) + len(ln) * int(_lh(d, fn) * 1.2) + 6 * S)))
            small = px <= 44
            if (all(len(a) <= (3 if px <= 40 else 2) and len(b) <= (2 if small else 1) for a, b, _h in out)
                    and sum(h for _a, _b, h in out) + gap * (len(out) - 1) <= room):
                return ft, fn, out
        if not any(it.get("note") for it in items):
            break
    return ft, fn, out


def _spread(used: int, room: int, n: int, most: int) -> int:
    """The extra height each of n rows takes so a short slide fills its page: a share of what is left, at most `most`."""
    return max(0, min(most, int((room - used) * 0.8) // max(1, n)))


def dot_key(d, parts: list, shades: list, f, y: int, ink, draw: bool = True) -> int:
    """The key under a dot chart, wrapped inside the margins (long labels ran off the right edge until 27 Dec 2026).
    Returns the rows it takes; draw=False only counts them."""
    x, lines = M, 1
    for p, col in zip(parts, shades):
        lab = f"{p['n']} {p['label'].lower()}"
        w = 40 * S + int(d.textlength(lab, font=f))
        if x > M and x + w > W - M:
            x, y, lines = M, y + 52 * S, lines + 1
        if draw:
            d.ellipse([x, y + 8 * S, x + 26 * S, y + 34 * S], fill=col)
            d.text((x + 40 * S, y), lab, font=f, fill=ink)
        x += w + 60 * S
    return lines


def bar_label(d, bars: list, make, sizes, room: int):
    """The largest font at which every bar's label shows in full."""
    for px in (*sizes, 32, 29, 26):
        f = make(px)
        if all(_tw_fb(d, b["label"], f) <= room for b in bars):
            break
    return f


def acronym(items: list, title: str = "") -> bool:
    """True when the first letters mean something: the title names them ("AIDA") or they are all the same (five C's).
    Big letters that spell nothing are decoration."""
    letters = "".join(str(i).strip()[:1] for i in items).upper()
    return len(letters) > 2 and (len(set(letters)) == 1 or re.search(r"\b" + re.escape(letters) + r"\b", title or "") is not None)


def pair_size(d, sides, make, sizes, w: int, room: int, gap: int):
    """(font, height, sides) for two columns side by side: the size that breaks the fewest items, then the largest.
    "Shared / inbox" at 58 is worse than "Shared inbox" at 46. When even the smallest size is too tall the last item of
    the longer column waits for the post, never half a sentence."""
    sides = [list(side) for side in sides]
    while True:
        f, tall, ok = _pair_size(d, sides, make, (*sizes, 34, 32, 30), w, room, gap)
        if ok or max(map(len, sides)) <= 2:
            return f, tall, sides
        most = max(map(len, sides))
        sides = [side[:most - 1] for side in sides]


def _pair_size(d, sides, make, sizes, w: int, room: int, gap: int):
    best = None
    for px in sizes:
        f = make(px)
        wraps = [[C._wrap(d, it, f, w) for it in side] for side in sides]
        tall = max(sum(len(ls) * int(_lh(d, f) * 1.2) + gap for ls in side) for side in wraps)
        flat = [ls for side in wraps for ls in side]
        if tall < room and all(len(ls) <= (3 if px > 40 else 4) and all(_tw_fb(d, ln, f) <= w for ln in ls) for ls in flat):
            breaks = sum(map(len, flat))
            if best is None or (breaks < best[0] and px >= 42):
                best = (breaks, f, tall)
    return (best[1], best[2], True) if best else (f, tall, False)


def dot_grid(n: int, w: int, h: int, most: int) -> tuple[int, int]:
    """(columns, cell) for n marks as large as the box allows, up to `most`: 17 clients should not be a thin strip."""
    best = (n, 0)
    for cols in range(1, n + 1):
        cell = min(most, w // cols, h // -(-n // cols))
        if cell > best[1] or (cell == best[1] and cell == most):
            best = (cols, cell)
    return best


def part_fills(quiet, ink, accent, n: int) -> list:
    """One colour per part, the last in the accent. With three parts the middle one gets its own shade."""
    return [quiet, C._mix(quiet, ink, 0.55), accent] if n == 3 else ([quiet, accent] if n == 2 else [accent])


def asks(items: list) -> bool:
    """A checklist of questions: its boxes stay empty, for the reader to tick."""
    return any(str(x).strip().endswith("?") for x in items)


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
    return _draw_lines(d, _balance(d, text, f, lines, CW), f, M, y, t["ink"]) + 30 * S


def _cover(s, t, key, name, title, avatar, total, end=False):
    img, d = _page(t)
    if end:
        _mark(d, t, total, total, key)
    sizes = (104, 96, 88, 80, 72) if end else (118, 108, 98, 90, 82)
    f, lines, h = _fit(d, s["text"], sizes, lambda p: _disp(p, key), CW, 620 * S, 6, 1.08)
    lines = _balance(d, s["text"], f, lines, CW)
    y = _draw_lines(d, lines, f, M, (320 if end else 240) * S, t["ink"], 1.08)
    if not end and s.get("sub"):
        fs, ls, _ = _fit(d, s["sub"], (44, 40, 36), lambda p: _body(p, key, "regular"), CW, 220 * S, 3, 1.3)
        _draw_lines(d, ls, fs, M, y + 40 * S, t["body"], 1.3)
    _name_bar(img, d, t, name, title, avatar, key)
    return img


def _count_pair(slide):
    """Only illustrate explicit counts. Leave dates, comparisons and qualified claims alone."""
    value = slide.get("text") or ""
    if len(value) > 80 or slide.get("mark") or len(slide.get("sub") or "") > 90:
        return None
    match = re.fullmatch(
        r"(?:[A-Za-z]+(?: [A-Za-z]+){0,5} (?:account(?:s)? for|represent(?:s)?) )?"
        r"([1-9][0-9]?) (?:out )?of (?:the )?([1-9][0-9]?) "
        r"(returns|orders|customers|requests|replies|buyers|deals|leads|teams|tickets|cases|sales|reviews)[.]?",
        value, re.I)
    if match and not re.search(r"\b(?:no|not|never|cannot|neither|if|may|might|could|would|should|will)\b", value, re.I):
        part,total = map(int,match.group(1,2))
        if part < total:
            return part,total
    return None


def _count_grid(d, pair, x, y, width, scale, bg, ink, hot):
    """One mark per item, read left to right. Hollow marks remain distinct without colour."""
    part,total = pair
    rows = 3 if total > 32 else 2 if total > 16 else 1
    columns = (total + rows - 1) // rows
    step = min(58*scale, width//columns)
    radius = step*3//8
    y += (174*scale - rows*step)//2
    muted = C._mix(bg, ink, .48)
    for i in range(total):
        row,col = divmod(i,columns)
        cx,cy = x+col*step+step//2,y+row*step+step//2
        d.ellipse((cx-radius,cy-radius,cx+radius,cy+radius),
                  fill=hot if i<part else None, outline=hot if i<part else muted, width=3*scale)


def _line(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    pair = _count_pair(s)
    if pair:
        f, lines, h = _fit(d, s["text"], (102, 94, 86, 78), lambda p: _disp(p, key), CW, 480*S, 5, 1.1)
        if h <= 480*S:
            _draw_lines(d, _balance(d, s["text"], f, lines, CW), f, M, 200*S, t["ink"], 1.1)
            _count_grid(d, pair, M, 714*S, CW, S, t["bg"], t["ink"], t["accent_text"])
            if s.get("sub"):
                fs, ls, _ = _fit(d, s["sub"], (56, 50, 44), lambda p: _body(p, key), CW, 250*S, 4, 1.2)
                _draw_lines(d, ls, fs, M, 938*S, t["body"], 1.2)
            return img
    f, lines, h = _fit(d, s["text"], (92, 84, 76, 68), lambda p: _disp(p, key), CW, 620 * S, 6, 1.1)
    lines = _balance(d, s["text"], f, lines, CW)
    y = _draw_lines(d, lines, f, M, 300 * S, t["ink"], 1.1)
    if s.get("sub"):
        fs, ls, _ = _fit(d, s["sub"], (44, 40, 36), lambda p: _body(p, key), CW, min(330 * S, H - 190 * S - y), 5, 1.32)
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
    fl, ll, hl = _fit(d, s["label"], (84, 76, 70, 62, 56), lambda p: _disp(p, key), CW, 280 * S, 3, 1.08)
    y = _draw_lines(d, ll, fl, M, y, t["ink"], 1.08)
    if s.get("line"):
        fs, ls, _ = _fit(d, s["line"], (52, 48, 44, 40, 36), lambda p: _body(p, key), CW, 300 * S, 5, 1.32)
        _draw_lines(d, ls, fs, M, y + 36 * S, t["body"], 1.32)
    _source(d, t, s.get("source", ""), key)
    return img


def _bars(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 200 * S)
    vals = [C._plot_value(b["value"]) or 0 for b in s["bars"]]
    top = max(vals) * 1.08 or 1
    fv = _body(42, key, "bold")
    fl = bar_label(d, s["bars"], lambda p: _body(p, key, "semi"), (40, 36),
                   CW - 40 * S - max(_tw_fb(d, b["value"], fv) for b in s["bars"]))
    y += 50 * S
    for b, v in zip(s["bars"], vals):
        vw = _tw_fb(d, b["value"], fv)
        d.text((M, y), C._fit_one_line(d, b["label"], fl, CW - 40 * S - vw), font=fl, fill=t["ink"])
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
    gap = (34 if len(items) < 6 else 24) * S
    ft, fn, blocks = fit_steps(d, items, lambda p: _body(p, key, "semi"), lambda p: _body(p, key), CW - 2 * r - 34 * S,
                               room, gap, 2 * r)
    gap += _spread(sum(b[2] for b in blocks) + gap * (len(blocks) - 1), room, len(blocks) - 1, 80 * S)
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
    room = H - 160 * S - y
    for px, pad in ((58, 34), (52, 34), (46, 34), (42, 30), (38, 24), (36, 18), (32, 16)):
        f = _body(px, key, "semi")
        blocks = [rows(d, it, f, CW - 80 * S) for it in s["items"]]
        hs = [len(b) * int(_lh(d, f) * 1.18) + 2 * pad * S for b in blocks]
        if max(map(len, blocks)) <= 2 and sum(hs) + 26 * S * (len(hs) - 1) <= room:
            break
    more = _spread(sum(hs) + 26 * S * (len(hs) - 1), room, len(hs), 70 * S)
    for b, h in zip(blocks, hs):
        h += more
        d.rounded_rectangle([M, y, W - M, y + h], radius=22 * S, fill=t["panel"], outline=t["rule"], width=4 * S)
        _draw_lines(d, b, f, M + 40 * S, y + pad * S + more // 2, t["ink"], 1.18)
        y += h + 26 * S
    return img


def _compare(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 170 * S, (76, 70, 64)) + 30 * S
    colw, g = (CW - 28 * S) // 2, 28 * S
    inner = colw - 64 * S
    for px in (46, 42, 38, 34, 30):
        fh = _body(px, key, "bold")
        if max(len(C._wrap(d, s[k]["head"], fh, inner)) for k in ("left", "right")) <= 2:
            break
    fi, tall, sides = pair_size(d, (s["left"]["items"], s["right"]["items"]), lambda p: _body(p, key, "semi"),
                         (58, 54, 50, 46, 42, 38, 36), colw - 64 * S, H - 330 * S - y, 40 * S)
    n = max(map(len, sides))
    gap = 24 * S + _spread(tall, H - 330 * S - y, n, 56 * S)
    cols = [(dict(s["left"], items=sides[0]), M, t["panel"], t["muted"], t["rule"]),
            (dict(s["right"], items=sides[1]), M + colw + g, t["marker"], t["ink"], None)]
    hmax = 0
    rendered = []
    for side, x, fill, col, outline in cols:
        lines = [C._wrap(d, side["head"], fh, inner)] + [C._wrap(d, it, fi, inner) for it in side["items"]]
        h = 40 * S + len(lines[0]) * int(_lh(d, fh) * 1.15) + gap + sum(len(l) * int(_lh(d, fi) * 1.2) + gap for l in lines[1:]) + 16 * S
        hmax = max(hmax, h)
        rendered.append((lines, x, fill, col, outline))
    hmax = min(hmax, H - 150 * S - y)
    for lines, x, fill, col, outline in rendered:
        d.rounded_rectangle([x, y, x + colw, y + hmax], radius=22 * S, fill=fill, outline=outline, width=4 * S if outline else 0)
        yy = _draw_lines(d, lines[0], fh, x + 32 * S, y + 40 * S, col if outline else t["ink"], 1.15) + gap
        for l in lines[1:]:
            yy = _draw_lines(d, l, fi, x + 32 * S, yy, col, 1.2) + gap
    return img


def _check(s, t, key, num, total):
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 170 * S, (76, 70, 64)) + 20 * S
    room = H - 160 * S - y
    for px in (60, 54, 50, 46, 42, 38, 35, 32):
        f = _body(px, key, "semi")
        blocks = [rows(d, it, f, CW - 90 * S) for it in s["items"]]
        used = sum(len(b) * int(_lh(d, f) * 1.25) + 40 * S for b in blocks)
        if max(map(len, blocks)) <= 2 and used <= room:
            break
    box, gap = 54 * S, 40 * S + _spread(used, room, len(blocks), 70 * S)
    for b in blocks:
        by = y + (int(_lh(d, f) * 1.12) - box) // 2
        d.rounded_rectangle([M, by, M + box, by + box], radius=12 * S, outline=t["accent_text"], width=5 * S)
        if not asks(s["items"]):
            d.line([(M + 13 * S, by + 28 * S), (M + 23 * S, by + 39 * S), (M + 41 * S, by + 16 * S)],
                   fill=t["accent_text"], width=6 * S)
        y = _draw_lines(d, b, f, M + box + 30 * S, y, t["ink"], 1.25) + gap
    return img


# The four kinds "The Report" added on 18 Dec 2026, drawn in this look when the author picked it by name (27 Dec 2026:
# they used to be borrowed from the Report, so one deck changed face half way).
def fit_ledger(d, rs: list, make_label, value_sizes, make_value, width, rh: int):
    """(label font, value font, each row's label lines): the largest figures beside which every label shows in full."""
    for lpx in (42 if len(rs) < 5 else 38, 34, 30):
        fl = make_label(lpx)
        for px in value_sizes:
            fv = make_value(px)
            ws = [width(d, r["value"], fv) for r in rs]
            if max(ws) > CW * 0.6:
                continue
            labels = [rows(d, r["label"], fl, CW - w - 40 * S) for r, w in zip(rs, ws)]
            if all(len(lb) <= 3 and len(lb) * int(_lh(d, fl) * 1.2) <= rh - 20 * S for lb in labels):
                return fl, fv, labels
    return fl, fv, [rows(d, r["label"], fl, CW - width(d, r["value"], fv) - 40 * S) for r in rs]


def _ledger(s, t, key, num, total):
    """Key numbers, one a row: what it is on the left, the figure on the right."""
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["title"], key, 170 * S, (76, 70, 64)) + 10 * S
    rs = s["rows"][:5]
    rh = min(230 * S, (H - 160 * S - y) // max(1, len(rs)))
    fl, fv, labels = fit_ledger(d, rs, lambda p: _body(p, key, "semi"), [p for p in range(110, 40, -6) if p * S <= rh * 0.6],
                                lambda p: _disp(p, key), _tw_fb, rh)
    for r, lb in zip(rs, labels):
        d.rectangle([M, y, W - M, y + 3 * S], fill=t["rule"])
        vw = _tw_fb(d, r["value"], fv)
        _text_fb(d, (W - M - vw, y + (rh - _lh(d, fv)) // 2), r["value"], fv, t["accent_text"])
        _draw_lines(d, lb, fl, M, y + (rh - len(lb) * int(_lh(d, fl) * 1.2)) // 2, t["ink"], 1.2)
        y += rh
    _source(d, t, s.get("source", ""), key)
    return img


def _dots(s, t, key, num, total):
    """A count as dots, one per unit, the last part in the accent."""
    img, d = _page(t)
    _mark(d, t, num, total, key)
    f = _disp(150, key)
    _text_fb(d, (M, 150 * S), s["number"], f, t["accent_text"])
    y = 150 * S + int(_lh(d, f) * 1.1)
    fl, ll, _h = _fit(d, s["label"], (56, 50, 44), lambda p: _disp(p, key), CW, 150 * S, 2, 1.1)
    y = _draw_lines(d, ll, fl, M, y, t["ink"], 1.1) + 40 * S
    parts = s["parts"]
    shades = part_fills(_readable(t["rule"], t["bg"], t["ink"], 1.7), t["ink"], t["accent"], len(parts))
    fills = [shades[i] for i, p in enumerate(parts) for _ in range(p["n"])]
    fk = _body(36, key, "semi")
    more = (dot_key(d, parts, shades, fk, 0, None, draw=False) - 1) * 52 * S
    cols, cell = dot_grid(len(fills), CW, H - 290 * S - y - more, 118 * S if not more else 100 * S)
    r = int(cell * 0.36)
    for k, col in enumerate(fills):
        cx, cy = M + (k % cols) * cell + cell // 2, y + (k // cols) * cell + cell // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    y += -(-len(fills) // cols) * cell + 30 * S
    dot_key(d, parts, shades, fk, y, t["ink"])
    _source(d, t, s.get("source", ""), key)
    return img


def _figure(s, t, key, num, total):
    """One or two of the author's own pictures, with their line above and the caption below."""
    import deck_report as report
    pics = [report._load(p, k) for p, k in zip(s["photos"][:2], (s.get("kinds") or []) + [""] * 2)]
    pics = [p for p in pics if p]
    if not pics:
        return _line({"text": s.get("text") or s.get("caption", ""), "sub": ""}, t, key, num, total)
    img, d = _page(t)
    _mark(d, t, num, total, key)
    y = _title(d, t, s["text"], key, 150 * S, (76, 70, 64, 58)) if s.get("text") else 170 * S
    fc, cap, _ = _fit(d, s.get("caption") or "", (34, 32, 30), lambda p: _body(p, key), CW, 130 * S, 2, 1.25)
    bottom = H - 150 * S - len(cap) * int(_lh(d, fc) * 1.25)
    g = 24 * S
    w = (CW - g * (len(pics) - 1)) // len(pics)
    for i, p in enumerate(pics):
        report._photo_box(img, d, t, p, (M + i * (w + g), y, M + i * (w + g) + w, bottom))
    _draw_lines(d, cap, fc, M, bottom + 20 * S, t["body"], 1.25)
    _source(d, t, s.get("source", ""), key)
    return img


# A framework's parts are equals, so they are the unnumbered cards, not steps.
_DRAW = {"line": _line, "big": _big, "bars": _bars, "steps": _steps, "chips": _chips, "compare": _compare, "check": _check,
         "ledger": _ledger, "dots": _dots, "figure": _figure, "framework": _chips}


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
    title = (title or "").split("|")[0].strip()   # the first part of a long headline-style designation
    light, dark = _theme(t), _theme(t_dark)
    total, out = len(slides), []
    for i, s in enumerate(slides, 1):
        if s["kind"] == "cover":
            img = _cover(s, dark, font_key, name, title, avatar, total)
        elif s["kind"] == "end":
            img = _cover(s, dark, font_key, name, title, avatar, total, end=True)
        else:
            img = _DRAW[s["kind"]](s, light, font_key, i, total)
        out.append(img.resize((C.SLIDE_W, C.SLIDE_H), Image.LANCZOS) if S != 1 else img)
    return out
