"""Voyce's editorial cards (30 Nov 2026 visual audit): one design system per author, drawn in Pillow.

Why: since 1 Nov the daily pictures were a hand-lettered pyramid, a dark tech card and an AI stock metaphor, in
turns, for the same author. Graded 3-6 by the audit. What a strong feed has instead is one look, many posts:
two brand colours, a serif display face against a sans, a real photo of the author whenever there is one, and
no AI pictures. Six layouts, rotated so no two consecutive posts share one:

  photo    the author's own photo (duotone in the brand's dark colour) with the line in serif
  quote    a pull quote: big quotation mark, the line in sans with its turn in italic serif
  poster   one big serif phrase, a short body, the key line in a dark panel
  compare  two columns, what most do against what works
  list     numbered points with large serif numerals
  stat     one number from the post, large, with its line and source

Colours come from the profile's brand kit looks (carousel._brand_looks); without a kit, from brand_color; without
that, Voyce's house navy and paper. Fonts: Instrument Serif (OFL) for display, the brand's sans when held
(Poppins, Instrument Sans, Montserrat), else Inter. Everything is drawn at 4x and downscaled.

render(content, company, author) -> (PIL.Image 1080x1350, layout) or (None, "") when the post's shape is one the
v2 diagrams still draw better (chart, spectrum, venn, gap, scorecard, table, timeline, matrix). carousel.py calls
this first when CARD_FAMILY=editorial and falls back to its own chain if it raises.
"""
import os
import re
import logging

from PIL import Image, ImageDraw, ImageFont, ImageOps

import carousel as C
import visual_rotation

logger = logging.getLogger("voyce.editorial")

S = C._SCALE
W, H = C.SLIDE_W * S, C.SLIDE_H * S
M = 80 * S
_FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
LAYOUTS = ("photo", "quote", "poster", "compare", "list", "stat")
COMPARE_V3 = ("turn", "levels", "myth")
# The compare cards (16 Dec 2026, reports/LinkedIn compare card design.md): a contrast post gets the Turn, the Levels
# sheet or Myth/Reality from the writer's compare fields, and the old two-column grid only when none was written.
# COMPARE_CARDS=2 brings the grid back for every contrast post.
COMPARE_CARDS = os.getenv("COMPARE_CARDS", "3").strip()
CARD_FAMILY = os.getenv("CARD_FAMILY", "editorial").strip().lower()
EDITORIAL_JUDGE = os.getenv("EDITORIAL_JUDGE", "0") != "0"      # the vision judge on code-drawn cards (cost: one Sonnet look)
# The "photo" layout posts their photo clean, full frame (2 Dec 2026 studies: a real photo of the author scored
# 1.18-1.30x their usual post, a photo with text on it below a clean one). EDITORIAL_PHOTO_CLEAN=0 brings back the
# tinted photo card with the headline.
EDITORIAL_PHOTO_CLEAN = os.getenv("EDITORIAL_PHOTO_CLEAN", "1") != "0"
# A claim's line set on a real object, a book page, typewriter, whiteboard, poster, notebook or sticky note
# (object_card.py, 2 Dec 2026: growth plan picture rank 5, "a quote on a real object, only when the line is a strong,
# lived one"); it takes turns with the quote card. OBJECT_QUOTES=0 turns it off.
OBJECT_QUOTES = os.getenv("OBJECT_QUOTES", "1") != "0"
# Auto routing v2 (11 Dec 2026, autonomous.AUTO_ROUTE_V2): no AI sketch and no AI-photographed object quote in Auto
# (AI pictures -14%, a photo with text on it -13%, quote cards -22%: MagicPost, 88,550 posts); both still draw when
# asked for by name. AUTO_ROUTE=1 brings them back.
AUTO_ROUTE_V2 = os.getenv("AUTO_ROUTE", "2").strip() != "1"

# Small labels (eyebrow, site, column heads): 30 px caps at 1080 wide with 0.12 em tracking (11 Dec 2026: they were
# 19-21 px, 6-7 px on a phone).
LABEL_PX, LABEL_TRACK = 30, 0.12

_HOUSE_ACCENT = (16, 42, 67)          # Voyce navy, for a profile with no colours of its own
_PAPER = (247, 246, 242)


# ── fonts ─────────────────────────────────────────────────────────────────────────────────────────
def _tt(name: str, px: float):
    try:
        return ImageFont.truetype(os.path.join(_FONTS, name), max(8, int(px * S)))
    except Exception:
        return None


def serif(px: float, italic: bool = False):
    return _tt("InstrumentSerif-Italic.ttf" if italic else "InstrumentSerif-Regular.ttf", px) \
        or _tt("CrimsonText-Regular.ttf", px) or C._font(int(px * S), bold=True)


def sans(px: float, weight: str = "regular", family: str = ""):
    """weight: regular | semi | bold. family: the brand kit's font key when held."""
    fam = (family or "").strip().lower()
    if fam == "poppins":
        f = _tt({"regular": "Poppins-Regular.ttf", "semi": "Poppins-SemiBold.ttf", "bold": "Poppins-Bold.ttf"}[weight], px)
        if f:
            return f
    if fam == "instrument sans":
        f = _tt("InstrumentSans-Variable.ttf", px)
        if f:
            try:
                f.set_variation_by_axes([100, {"regular": 400, "semi": 600, "bold": 700}[weight]])
            except Exception:
                pass
            return f
    if fam == "montserrat" and weight == "bold":
        f = _tt("Montserrat-Bold.ttf", px)
        if f:
            return f
    return C._font(int(px * S), bold=(weight == "bold"), semi=(weight == "semi"))


# ── colour ────────────────────────────────────────────────────────────────────────────────────────
def _rgb(v):
    if isinstance(v, (tuple, list)) and len(v) == 3:
        return tuple(int(x) for x in v)
    if isinstance(v, str):
        return C._hex_to_rgb(v)
    return None


def _lum(c) -> float:
    return C._luminance(c)


def _ratio(a, b) -> float:
    """WCAG contrast ratio of two colours."""
    def rel(rgb):
        ch = [v / 255 for v in tuple(rgb)[:3]]
        ch = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in ch]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    la, lb = sorted((rel(a), rel(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _legible(col, bg, ink, need: float = 4.5):
    """col pulled toward the page's ink until it reads on bg (11 Dec 2026 card research: muted titles and sources
    measured 3.76-4.47:1, under the 4.5:1 small text needs). The hue stays; only as far as needed."""
    c = tuple(col)
    for k in range(0, 11):
        cc = C._mix(c, ink, k * 0.1)
        if _ratio(cc, bg) >= need:
            return cc
    return tuple(ink)


def _smart(text: str) -> str:
    """Typesetter's punctuation (11 Dec 2026): curly apostrophes and quotes, a spaced hyphen as an en dash."""
    s = str(text or "")
    s = re.sub(r"(\w)'(\w)", "\\1\u2019\\2", s)           # don't, it's, India's
    s = re.sub(r"(^|[\s(\[])'", "\\1\u2018", s)            # opening single
    s = s.replace("'", "\u2019")
    s = re.sub(r'(^|[\s(\[])"', "\\1\u201c", s)            # opening double
    s = s.replace('"', "\u201d")
    s = re.sub(r"\s+-{1,2}\s+", " \u2013 ", s)              # a spaced hyphen or double hyphen: an en dash
    return s


def _looks(company: dict | None) -> dict:
    """{dark, light, tint, accent, font, site, logo} for the profile."""
    kit_looks = [l for l in C._brand_looks(company) if l]
    font = str(((company or {}).get("brand_kit") or {}).get("font") or "")
    site = (kit_looks[0].get("site") if kit_looks else "") or ""
    logo = (kit_looks[0].get("logo") if kit_looks else {}) or {}
    accent = None
    for l in kit_looks:
        a = _rgb(l.get("accent"))
        if a and 0.08 < _lum(a) < 0.9:
            accent = a
            break
    accent = accent or C._brand_accent(company) or _HOUSE_ACCENT
    dark = next((l for l in kit_looks if _lum(_rgb(l["bg"])) < 0.25), None)
    light = next((l for l in kit_looks if _lum(_rgb(l["bg"])) > 0.85), None)
    tint = next((l for l in kit_looks if 0.25 <= _lum(_rgb(l["bg"])) <= 0.85), None)

    def norm(l, fallback):
        if not l:
            return fallback
        return {k: _rgb(l[k]) for k in ("bg", "ink", "body", "muted", "rule", "accent", "marker", "on_marker")}

    base_dark = C._mix(accent, (0, 0, 0), 0.72) if _lum(accent) > 0.2 else C._mix(accent, (0, 0, 0), 0.35)
    d_fallback = {"bg": base_dark, "ink": (255, 255, 255), "body": (222, 228, 234), "muted": (158, 172, 186),
                  "rule": C._mix(base_dark, (255, 255, 255), 0.14), "accent": C._mix(accent, (255, 255, 255), 0.45) if _lum(accent) < 0.3 else accent,
                  "marker": accent, "on_marker": (255, 255, 255)}
    l_fallback = {"bg": _PAPER, "ink": (21, 25, 33), "body": (52, 58, 70), "muted": (108, 114, 126), "rule": (224, 222, 216),
                  "accent": accent, "marker": C._mix(accent, (255, 255, 255), 0.75), "on_marker": (21, 25, 33)}
    t_fallback = {"bg": C._mix(accent, (255, 255, 255), 0.80), "ink": (21, 25, 33), "body": (52, 58, 70), "muted": (96, 104, 116),
                  "rule": C._mix(accent, (255, 255, 255), 0.55), "accent": accent if _lum(accent) < 0.5 else C._mix(accent, (0, 0, 0), 0.4),
                  "marker": accent, "on_marker": (255, 255, 255)}
    out = {"dark": norm(dark, d_fallback), "light": norm(light, l_fallback), "tint": norm(tint, t_fallback),
           "accent": accent, "font": font, "site": site, "logo": logo}
    # a dark look whose accent is as dark as its page gets a readable accent
    for key in ("dark",):
        t = out[key]
        if abs(_lum(t["accent"]) - _lum(t["bg"])) < 0.25:
            t["accent"] = C._mix(t["accent"], (255, 255, 255), 0.55)
    # every text colour readable at feed size (11 Dec 2026): body and muted 4.5:1, the accent 3:1 (it stays the brand's)
    for key in ("dark", "light", "tint"):
        t = out[key]
        t["body"] = _legible(t["body"], t["bg"], t["ink"])
        t["muted"] = _legible(t["muted"], t["bg"], t["ink"])
        t["accent"] = _legible(t["accent"], t["bg"], t["ink"], 3.0)
    return out


# ── text ──────────────────────────────────────────────────────────────────────────────────────────
def _tw(d, text, f) -> int:
    return C._tw(d, text, f)


def _lh(d, f) -> int:
    return d.textbbox((0, 0), "Hg", font=f)[3]


def _wrap(d, words: list, f_of, max_w: int) -> list:
    """words: [(word, hot)]; f_of(hot) -> font. Lines of [(word, hot)]."""
    lines, cur, cur_w = [], [], 0
    for w, hot in words:
        f = f_of(hot)
        ww = _tw(d, w, f)
        sp = _tw(d, " ", f)
        if cur and cur_w + sp + ww > max_w:
            lines.append(cur)
            cur, cur_w = [(w, hot)], ww
        else:
            cur_w = cur_w + (sp if cur else 0) + ww
            cur.append((w, hot))
    if cur:
        lines.append(cur)
    # no word alone on the last line (11 Dec 2026): the line above gives it a partner when it can spare one
    if len(lines) >= 2 and len(lines[-1]) == 1 and len(lines[-2]) >= 3:
        pair = [lines[-2][-1]] + lines[-1]
        if sum(_tw(d, w, f_of(h)) for w, h in pair) + _tw(d, " ", f_of(pair[0][1])) <= max_w:
            lines[-1] = pair
            lines[-2] = lines[-2][:-1]
    return lines


def _split_emph(text: str, emph: str) -> list:
    """(word, hot) for the text; hot = the emphasis phrase (given, else the last clause of a two-part line)."""
    text = " ".join((text or "").split())
    words = text.split()
    norm = lambda w: w.strip('.,!?;:"\'“”‘’()').lower()
    hot = set()
    target = [norm(w) for w in (emph or "").split() if norm(w)]
    if target:
        for i in range(len(words) - len(target) + 1):
            if [norm(w) for w in words[i:i + len(target)]] == target:
                hot = set(range(i, i + len(target)))
                break
    if not hot:
        # the turn: after the last full stop or colon that is not the final character
        m = None
        for mm in re.finditer(r"[.:]\s+", text):
            m = mm
        if m and len(text[m.end():].split()) >= 2:
            start = len(text[:m.end()].split())
            hot = set(range(start, len(words)))
    return [(w, i in hot) for i, w in enumerate(words)]


def _draw_rich(d, words: list, x: int, y: int, max_w: int, f_plain, f_hot, ink, hot_ink, gap: int = 0,
               align: str = "left") -> int:
    """Wrapped mixed-font text. Returns the y under it."""
    f_of = lambda hot: f_hot if hot else f_plain
    step = max(_lh(d, f_plain), _lh(d, f_hot))
    for line in _wrap(d, words, f_of, max_w):
        lw = sum(_tw(d, w, f_of(h)) for w, h in line) + sum(_tw(d, " ", f_of(h)) for w, h in line[:-1])
        px = x + ((max_w - lw) // 2 if align == "center" else 0)
        base = y + step
        for w, h in line:
            f = f_of(h)
            # align baselines of the two faces
            asc = d.textbbox((0, 0), "H", font=f)[3]
            d.text((px, base - asc), w, font=f, fill=hot_ink if h else ink)
            px += _tw(d, w, f) + _tw(d, " ", f)
        y += step + gap
    return y


def _measure_rich(d, words, max_w, f_plain, f_hot, gap=0) -> tuple:
    f_of = lambda hot: f_hot if hot else f_plain
    lines = _wrap(d, words, f_of, max_w)
    step = max(_lh(d, f_plain), _lh(d, f_hot))
    return len(lines), len(lines) * (step + gap)


def _fit_rich(d, words, max_w, sizes, maker_plain, maker_hot, max_lines, gap_ratio=0.0):
    """The largest size whose wrapped lines are no more than max_lines. (f_plain, f_hot, gap, height)."""
    for px in sizes:
        fp, fh = maker_plain(px), maker_hot(px)
        gap = int(px * S * gap_ratio)
        n, h = _measure_rich(d, words, max_w, fp, fh, gap)
        if n <= max_lines:
            return fp, fh, gap, h
    px = sizes[-1]
    fp, fh = maker_plain(px), maker_hot(px)
    gap = int(px * S * gap_ratio)
    return fp, fh, gap, _measure_rich(d, words, max_w, fp, fh, gap)[1]


def _plain(d, text: str, x: int, y: int, max_w: int, f, ink, gap: int = 0, max_lines: int = 0) -> int:
    words = [(w, False) for w in " ".join((text or "").split()).split()]
    lines = _wrap(d, words, lambda h: f, max_w)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = [w for w, _ in lines[-1]]
        while last and _tw(d, " ".join(last) + "…", f) > max_w:
            last.pop()
        lines[-1] = [(w, False) for w in last[:-1]] + [(last[-1] + "…" if last else "…", False)]
    step = _lh(d, f)
    for line in lines:
        d.text((x, y), " ".join(w for w, _ in line), font=f, fill=ink)
        y += step + gap
    return y


def _cut_label(d, text: str, f, max_w: int, tracking: float = LABEL_TRACK) -> str:
    """A label cut at a whole word with "…" until it fits max_w as drawn."""
    if _spaced_w(d, text, f, tracking) <= max_w:
        return text
    words = (text or "").split()
    while len(words) > 1 and _spaced_w(d, " ".join(words) + "…", f, tracking) > max_w:
        words.pop()
    return " ".join(words) + "…"


_NO_RUPEE = ("InstrumentSerif", "CrimsonText", "InstrumentSans")     # faces with no ₹ (checked 11 Dec 2026)


def _rs(text: str) -> str:
    """₹ as "Rs" for the serif faces, which have no rupee sign (it printed as an empty box)."""
    return re.sub(r"₹\s*", "Rs ", text or "")


def _rupee_font(f):
    return C._font(int(f.size * 0.82))


def number_w(d, num: str, f) -> int:
    """The width draw_number takes."""
    if num.startswith("₹") and os.path.basename(getattr(f, "path", "")).startswith(_NO_RUPEE):
        return _tw(d, "₹", _rupee_font(f)) + int(f.size * 0.04) + _tw(d, num[1:].lstrip(), f)
    return _tw(d, num, f)


def draw_number(d, x: int, y: int, num: str, f, fill):
    """A big number; a leading ₹ drawn in Inter, its foot on the figures' baseline, when the face has none."""
    if num.startswith("₹") and os.path.basename(getattr(f, "path", "")).startswith(_NO_RUPEE):
        fr, rest = _rupee_font(f), num[1:].lstrip()
        base = y + d.textbbox((0, 0), "0", font=f)[3]
        d.text((x, base - d.textbbox((0, 0), "₹", font=fr)[3]), "₹", font=fr, fill=fill)
        d.text((x + _tw(d, "₹", fr) + int(f.size * 0.04), y), rest, font=f, fill=fill)
        return
    d.text((x, y), num, font=f, fill=fill)


def caps(text: str) -> str:
    """Capitals for a label, but never for a reference: "s.17(5)(c)" printed as "S.17(5)(C)" on a CA's card."""
    return " ".join(w if re.search(r"\d.*[a-z]|\([a-z]{1,4}\)", w) else w.upper() for w in (text or "").split(" "))


def _spaced_w(d, text: str, f, tracking: float) -> int:
    text = caps(text)
    adv = int(f.size * tracking)
    return sum(_tw(d, ch, f) + adv for ch in text) - adv if text else 0


def _spaced(d, text: str, x: int, y: int, f, ink, tracking: float = 0.22, right: bool = False):
    """Letter-spaced small caps label; returns its width."""
    text = caps(text)
    adv = int(f.size * tracking)
    width = sum(_tw(d, ch, f) + adv for ch in text) - adv if text else 0
    px = x - width if right else x
    for ch in text:
        d.text((px, y), ch, font=f, fill=ink)
        px += _tw(d, ch, f) + adv
    return width


# ── parts ─────────────────────────────────────────────────────────────────────────────────────────
def _page(t: dict):
    img = Image.new("RGB", (W, H), t["bg"])
    return img, ImageDraw.Draw(img)


def _done(img):
    return img.resize((W // S, H // S), Image.LANCZOS)


def _avatar(img, avatar, name: str, x: int, y: int, size: int, t: dict):
    d = ImageDraw.Draw(img)
    if avatar is not None:
        av = ImageOps.fit(avatar.convert("RGB"), (size, size), Image.LANCZOS, centering=(0.5, 0.3))
        m = Image.new("L", (size, size), 0)
        ImageDraw.Draw(m).ellipse([0, 0, size, size], fill=255)
        img.paste(av, (x, y), m)
        return
    d.ellipse([x, y, x + size, y + size], fill=t["accent"])
    f = sans(size / S * 0.42, "bold")
    ini = ((name or "V").strip()[:1] or "V").upper()
    b = d.textbbox((0, 0), ini, font=f)
    d.text((x + (size - (b[2] - b[0])) // 2 - b[0], y + (size - (b[3] - b[1])) // 2 - b[1]), ini, font=f, fill=t["on_marker"])


def _byline(img, d, t: dict, L: dict, name: str, title: str, y_bottom: int, avatar=None, rule: bool = True,
            x: int = M, max_w: int = 0, reserve: int = 0):
    """Name and title at the bottom left; the brand mark at the bottom right. Returns the top y used.
    Sizes (11 Dec 2026 card research): name 36, title 32 at 1080 wide, so both still read on a 390-px phone (they
    were 27 and 22, 9 and 7 px on the phone). reserve: the width the site mark takes at the bottom right."""
    fn, ft = sans(36, "semi", L["font"]), sans(32, "regular", L["font"])
    size = 100 * S if avatar is not None else 0
    text_h = _lh(d, fn) + 6 * S + _lh(d, ft)
    block = max(size, text_h)
    top = y_bottom - block
    tx = x + (size + 20 * S if avatar is not None else 0)
    if avatar is not None:
        _avatar(img, avatar, name, x, top, size, t)
    ty = top + (block - text_h) // 2
    max_w = max_w or (W - M - tx - (reserve + 40 * S if reserve else 0))     # the full width when no site sits beside it
    d.text((tx, ty), C._fit_one_line(d, name, fn, max_w), font=fn, fill=t["ink"])
    d.text((tx, ty + _lh(d, fn) + 6 * S), C._fit_one_line(d, title, ft, max_w), font=ft, fill=t["muted"])
    if rule:
        d.line([(x, top - 30 * S), (W - M, top - 30 * S)], fill=t["rule"], width=max(2, S // 2))
    return top - 30 * S


def _site_bottom(d, t: dict, L: dict) -> int:
    """The site, letter-spaced, at the bottom right beside the byline; its width (0 when there is none)."""
    label = (L["site"] or "").replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
    f = sans(LABEL_PX, "semi", L["font"])
    if not label or _spaced_w(d, label, f, LABEL_TRACK) > 380 * S:
        return 0
    return _spaced(d, label, W - M, H - M - 52 * S, f, t["accent"], LABEL_TRACK, right=True)


def _mark(d, t: dict, L: dict, y: int, x_right: int = W - M, px: float = 0):
    """The brand mark at the top right: the company's short name or site, letter-spaced."""
    label = (L["site"] or "").replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
    label = label or ""
    if not label:
        return
    _spaced(d, label, x_right, y, sans(px or LABEL_PX, "semi", L["font"]), t["accent"], LABEL_TRACK, right=True)


def _duotone(photo: Image.Image, t: dict) -> Image.Image:
    """The author's photo in the brand's dark colour: a mono photo tinted between the page and near-white."""
    g = ImageOps.autocontrast(photo.convert("L"), cutoff=1)
    dark = C._mix(t["bg"], (0, 0, 0), 0.25)
    light = C._mix(t["bg"], (255, 255, 255), 0.88)
    return ImageOps.colorize(g, black=dark, white=light, mid=C._mix(dark, light, 0.5))


def _fit_photo(photo: Image.Image, box_w: int, box_h: int, focus_y: float = 0.25) -> Image.Image:
    return ImageOps.fit(photo, (box_w, box_h), Image.LANCZOS, centering=(0.5, focus_y))


# ── content ───────────────────────────────────────────────────────────────────────────────────────
def _first_line(text: str) -> str:
    return next((l.strip() for l in (text or "").splitlines() if l.strip()), "")


def _headline(content: dict) -> str:
    for k in ("card_headline", "key_line", "dg_line", "dg_title", "nb_title", "ex_title"):
        v = " ".join(str(content.get(k) or "").split())
        if len(v.split()) >= 3:
            return _smart(v)
    return _smart(_first_line(content.get("post_text", ""))[:140])


def _subtext(content: dict, headline: str) -> str:
    for k in ("card_subtext", "dg_line", "key_line", "page_setup"):
        v = " ".join(str(content.get(k) or "").split())
        if v and _smart(v) != headline and len(v.split()) >= 4:
            return _smart(v)
    return ""


def _items(content: dict) -> list:
    for k in ("dg_items", "dg_levels", "nb_items", "card_points", "checklist"):
        v = content.get(k)
        if isinstance(v, list) and len([x for x in v if str(x).strip()]) >= 3:
            return [_smart(" ".join(str(x).split())) for x in v if str(x).strip()][:7]
    return []


def _pairs(content: dict) -> list:
    v = content.get("dg_pairs")
    out = []
    if isinstance(v, list):
        for p in v:
            if isinstance(p, dict):
                a, b = p.get("problem") or p.get("from") or p.get("left") or "", p.get("fix") or p.get("to") or p.get("right") or ""
            elif isinstance(p, (list, tuple)) and len(p) >= 2:
                a, b = p[0], p[1]
            else:
                continue
            if str(a).strip() and str(b).strip():
                out.append((_smart(" ".join(str(a).split())), _smart(" ".join(str(b).split()))))
    return out[:5]


def _framework(content: dict) -> list:
    """The author's own named framework's parts, in order (her five C's), when the post names one."""
    v = content.get("fw_parts") or []
    return [" ".join(str(x).split()) for x in v if str(x).strip()][:7] if len(v) >= 3 else []


def _compare_card(content: dict, words_only: bool = False) -> str:
    """The compare card the writer's fields can fill, its own pick first: Levels for one task at two levels (6 of 7
    above their author's usual in the research sample), Myth/Reality for a belief corrected, else the Turn. words_only
    (the profile prefers words to grids): the Turn or Myth/Reality, the author's own lines set large, never the
    Levels grid."""
    if COMPARE_CARDS == "2":
        return ""
    has_turn = all(_turn_pair(content))
    has_myth = bool(str(content.get("mr_reality") or "").strip() and str(content.get("mr_myth") or "").strip())
    kind = str(content.get("compare_kind") or "").lower()
    if words_only:
        return "myth" if kind == "myth" and has_myth else ("turn" if has_turn else "")
    has_levels = len(_level_rows(content)) >= 3 and len(content.get("lv_heads") or []) == 2
    if kind == "levels" and has_levels:
        return "levels"
    if kind == "myth" and has_myth:
        return "myth"
    if has_turn:
        return "turn"
    return "levels" if has_levels else ("myth" if has_myth else "")


def choose_layout(content: dict, has_photo: bool, last_kind: str = "", prefer: str = "") -> str:
    """The layout for this post, from its shape, with the author's last card kept different. prefer "words" (a profile
    setting, 1 Dec 2026): the author's line on a quote or photo card instead of the compare and list grids."""
    shape = (content.get("post_shape") or "").lower()
    last = (last_kind or "").replace("editorial:", "")
    pairs, items = _pairs(content), _items(content)
    left, right = content.get("dg_left") or [], content.get("dg_right") or []
    if _framework(content):
        return "list"       # the author's own method, drawn as their method: its parts, in order, in their words
    if shape == "contrast" and _compare_card(content, words_only=(prefer == "words")):
        return _compare_card(content, words_only=(prefer == "words"))
    if prefer == "words":
        shape = "" if shape in ("contrast", "list") else shape
    if shape == "contrast" and len(left) >= 2 and len(right) >= 2:
        return "compare"
    if shape == "list":
        if len(pairs) >= 3 and (last != "compare" or len(items) < 3):
            return "compare"
        if len(items) >= 3:
            return "list"
    if shape == "stat" and content.get("dg_number"):
        return "stat"
    # A real photo of them comes before the AI sketch (2 Dec 2026 growth plan: real photos 1.18-1.41x a creator's usual
    # post, AI pictures -14%): the explainer only when they have no photo, or the last posted picture was already one.
    if (not AUTO_ROUTE_V2 and shape == "mechanism" and content.get("ex_scene") and len(content.get("ex_labels") or []) >= 2 and last != "explainer"
            and not (has_photo and last != "photo")):
        return "explainer"      # the one AI drawing kept (30 Nov 2026): a mechanism, drawn, judged at 7, else a card
    if shape in ("numbers", "trend", "share", "range", "overlap", "gap", "self_check", "options", "journey", "tradeoff"):
        return ""          # the v2 diagrams draw these (trend and share: the real charts, 30 Nov 2026)
    # claim, argument, mechanism, moment and anything else: the author, or a typographic card
    if has_photo and last != "photo":
        return "photo"
    if shape == "claim" and OBJECT_QUOTES and not AUTO_ROUTE_V2 and last != "object":
        return "object"         # the claim's line on a real object, the quote card next time
    # The line on the author's quote card. No poster in Auto any more (2 Dec 2026 growth plan: posters and text on a
    # colour background lost in every study, -26% to -28% in MagicPost's 88,550 posts); asked for by name it still draws.
    return "quote"


# ── layouts ───────────────────────────────────────────────────────────────────────────────────────
def _photo_layout(content, company, L, author, photo):
    t = L["dark"]
    img, d = _page(t)
    name, title = _who(company, author)
    eyebrow = _eyebrow_text(content)
    y = M
    if eyebrow:
        _spaced(d, eyebrow, M, y, sans(LABEL_PX, "semi", L["font"]), t["accent"], LABEL_TRACK)
    _mark(d, t, L, y)
    # the photo: bottom right, about 46% wide, 50% tall; duotone
    pw, ph = int(W * 0.46), int(H * 0.50)
    pic = _duotone(_fit_photo(photo, pw, ph, 0.2), t)
    img.paste(pic, (W - pw, H - ph))
    # the line: serif, the turn in italic accent; sits above the photo's top, in the full width
    words = _split_emph(_rs(_headline(content)), content.get("card_emphasis", ""))
    top = M + 70 * S
    avail_h = (H - ph) - top - 60 * S
    fp, fh, gap, hh = _fit_rich(d, words, W - 2 * M, (112, 104, 96, 88, 80, 72, 64), lambda p: serif(p), lambda p: serif(p, True), 6, 0.02)
    if hh > avail_h:
        fp, fh, gap, hh = _fit_rich(d, words, int(W * 0.56) - M, (88, 80, 72, 64, 56), lambda p: serif(p), lambda p: serif(p, True), 8, 0.02)
    _draw_rich(d, words, M, top, W - 2 * M if hh <= avail_h else int(W * 0.56) - M, fp, fh, t["ink"], t["accent"], gap)
    # byline bottom left, left of the photo
    d.line([(M, H - M - 150 * S), (M + 300 * S, H - M - 150 * S)], fill=t["accent"], width=3 * S)
    fn, ft = sans(36, "semi", L["font"]), sans(32, "regular", L["font"])
    d.text((M, H - M - 120 * S), C._fit_one_line(d, name, fn, W - pw - M - 30 * S), font=fn, fill=t["ink"])
    d.text((M, H - M - 120 * S + _lh(d, fn) + 8 * S), C._fit_one_line(d, title, ft, W - pw - M - 30 * S), font=ft, fill=t["accent"])
    return img


def _quote_layout(content, company, L, author, avatar):
    t = L["light"]
    img, d = _page(t)
    name, title = _who(company, author)
    # the big quotation mark in the marker tint
    fq = serif(400)
    d.text((M - 14 * S, M - 90 * S), "“", font=fq, fill=t["marker"])
    words = _split_emph(_headline(content), content.get("card_emphasis", ""))
    sizes = (96, 88, 80, 74, 68, 62, 56, 50, 44) if len(words) <= 12 else (74, 68, 62, 56, 50, 44)
    fp, fh, gap, hh = _fit_rich(d, words, W - 2 * M, sizes, lambda p: sans(p, "semi", L["font"]), lambda p: serif(p * 1.16, True), 5, 0.08)
    sub = _subtext(content, _headline(content))
    fs = sans(40, "regular", L["font"])
    sub_h = 0
    if sub:
        n_sub = min(3, len(_wrap(d, [(w, False) for w in sub.split()], lambda h: fs, int((W - 2 * M) * 0.92))))
        sub_h = 34 * S + n_sub * (_lh(d, fs) + 10 * S)
    top, bottom = M + 220 * S, H - M - 200 * S
    y = top + max(0, (bottom - top - hh - sub_h) // 2) - 40 * S
    y = _draw_rich(d, words, M, y, W - 2 * M, fp, fh, t["ink"], t["accent"], gap)
    if sub:
        y = _plain(d, sub, M, y + 34 * S, int((W - 2 * M) * 0.92), fs, t["body"], 12 * S, max_lines=3)
    _byline(img, d, t, L, name, title, H - M, avatar=avatar, reserve=_site_bottom(d, t, L))
    return img


def _poster_layout(content, company, L, author, avatar):
    t = L["tint"]
    img, d = _page(t)
    name, title = _who(company, author)
    eyebrow = _eyebrow_text(content)
    if eyebrow:
        _spaced(d, eyebrow, M, M, sans(LABEL_PX, "semi", L["font"]), t["accent"], LABEL_TRACK)
    _mark(d, t, L, M)
    head = _rs(_headline(content))
    # the big phrase: the first clause, up to 4 words; the rest is the body
    m = re.search(r"[.:;,!?]\s", head)
    big = head[:m.end()].strip() if m and len(head[:m.end()].split()) <= 5 else " ".join(head.split()[:3])
    rest = head[len(big):].strip() if head.startswith(big) else head
    big = big.rstrip(",;:")
    if not big.endswith((".", "?", "!")):
        big += "."
    y = M + 150 * S
    fb = None
    for px in (200, 180, 160, 140, 120, 104):
        fb = serif(px)
        n, hh = _measure_rich(d, [(w, False) for w in big.split()], W - 2 * M, fb, fb)
        if n <= 2:
            break
    y = _draw_rich(d, [(w, False) for w in big.split()], M, y, W - 2 * M, fb, fb, t["ink"], t["ink"], 0)
    if rest and len(rest.split()) >= 2:
        y = _plain(d, rest, M, y + 40 * S, int((W - 2 * M) * 0.9), sans(40, "regular", L["font"]), t["body"], 12 * S, max_lines=4)
    key = _subtext(content, head)
    if key:
        # the dark panel with the key line
        words = _split_emph(key, "")
        fp, fh, gap, hh = _fit_rich(d, words, W - 2 * M - 2 * 44 * S, (50, 46, 42, 38, 34), lambda p: serif(p), lambda p: serif(p, True), 3, 0.06)
        py = y + 60 * S
        d.rectangle([M, py, W - M, py + hh + 2 * 40 * S], fill=L["dark"]["bg"])
        _draw_rich(d, words, M + 44 * S, py + 40 * S, W - 2 * M - 2 * 44 * S, fp, fh, (255, 255, 255), L["dark"]["accent"], gap)
    _byline(img, d, t, L, name, title, H - M, avatar=avatar, rule=False)
    return img


def _compare_layout(content, company, L, author, avatar):
    t = L["light"]
    img, d = _page(t)
    name, title = _who(company, author)
    pairs = _pairs(content)
    if pairs:
        left, right = [a for a, _ in pairs], [b for _, b in pairs]
        lh, rh = content.get("dg_left_head") or "What most do", content.get("dg_right_head") or "What works"
    else:
        left, right = [_smart(x) for x in list(content.get("dg_left") or [])[:5]], [_smart(x) for x in list(content.get("dg_right") or [])[:5]]
        lh, rh = content.get("dg_left_head") or "Most teams", content.get("dg_right_head") or "What works"
    _mark(d, t, L, M)
    eyebrow = _eyebrow_text(content)
    if eyebrow:
        _spaced(d, eyebrow, M, M, sans(LABEL_PX, "semi", L["font"]), t["accent"], LABEL_TRACK)
    head = _rs(_smart(content.get("dg_title") or "") or _headline(content))
    words = [(w, False) for w in head.split()]
    fp, fh, gap, hh = _fit_rich(d, words, W - 2 * M, (76, 70, 64, 58, 52), lambda p: serif(p), lambda p: serif(p), 3, 0.02)
    y = _draw_rich(d, words, M, M + 70 * S, W - 2 * M, fp, fh, t["ink"], t["ink"], gap) + 50 * S
    col_w = (W - 2 * M - 56 * S) // 2
    xl, xr = M, M + col_w + 56 * S
    for px in (LABEL_PX, 28, 26, 24):          # both column heads on one line each
        fhd = sans(px, "semi", L["font"])
        if max(_spaced_w(d, lh, fhd, LABEL_TRACK), _spaced_w(d, rh, fhd, LABEL_TRACK)) <= col_w:
            break
    lh, rh = _cut_label(d, lh, fhd, col_w), _cut_label(d, rh, fhd, col_w)
    _spaced(d, lh, xl, y, fhd, t["muted"], LABEL_TRACK)
    _spaced(d, rh, xr, y, fhd, t["accent"], LABEL_TRACK)
    y += _lh(d, fhd) + 26 * S
    d.line([(xl, y), (xl + col_w, y)], fill=t["rule"], width=2 * S)
    d.line([(xr, y), (xr + col_w, y)], fill=t["accent"], width=2 * S)
    y += 34 * S
    avail = (H - M - 190 * S) - y
    cw = col_w - 46 * S
    rows = [(left[i] if i < len(left) else "", right[i] if i < len(right) else "") for i in range(max(len(left), len(right)))]

    cap = 0      # most lines a cell may take (0: no cap)

    def heights(fi, fr, rs):
        out = []
        for a, b in rs:
            la = len(_wrap(d, [(w, False) for w in a.split()], lambda h: fi, cw)) if a else 0
            lb = len(_wrap(d, [(w, False) for w in b.split()], lambda h: fr, cw)) if b else 0
            n_l = min(max(la, lb, 1), cap) if cap else max(la, lb, 1)
            out.append(n_l * (_lh(d, fi) + 6 * S) - 6 * S)
        return out
    # The largest size that fits, never under 34 px (11 Dec 2026: it shrank to 23, 7.7 px on a phone); past that a row
    # is left off the card (the post still says it) rather than set too small to read.
    while True:
        for px in (46, 42, 39, 36, 34):
            fi, fr = sans(px, "regular", L["font"]), sans(px, "semi", L["font"])
            hs = heights(fi, fr, rows)
            min_gap = int(fi.size * 1.1)
            if sum(hs) + min_gap * len(rows) <= avail:
                break
        else:
            if len(rows) > 2:
                rows = rows[:-1]
                continue
            # two rows still too tall: each cell cut to the lines that fit, ending "…"
            cap = max(2, int((avail / len(rows) - min_gap + 6 * S) // (_lh(d, fi) + 6 * S)))
            hs = heights(fi, fr, rows)
        break
    # the room left goes into the rows' spacing first (no empty band under the last row), the rest above them
    extra = max(0, avail - sum(hs) - min_gap * len(rows))
    row_gap = min_gap + min(extra // max(1, len(rows)), int(fi.size * 1.4))
    y += max(0, int((avail - sum(hs) - row_gap * len(rows)) * 0.4))
    for (a, b), h in zip(rows, hs):
        if a:
            _plain(d, a, xl + 46 * S, y, cw, fi, t["body"], 6 * S, max_lines=cap)
            d.text((xl, y), "×", font=sans(fi.size / S, "regular", L["font"]), fill=t["muted"])
        if b:
            _plain(d, b, xr + 46 * S, y, cw, fr, t["ink"], 6 * S, max_lines=cap)
            dot = int(fi.size * 0.5)
            cy = y + _lh(d, fr) // 2
            d.ellipse([xr + 2 * S, cy - dot // 2, xr + 2 * S + dot, cy + dot // 2], fill=t["accent"])
        y += h + row_gap // 2
        d.line([(xl, y), (xr + col_w, y)], fill=t["rule"], width=max(1, S // 2))
        y += row_gap - row_gap // 2
    _byline(img, d, t, L, name, title, H - M, avatar=avatar)
    return img


# ── compare cards, v3 (16 Dec 2026 compare-card research, reports/LinkedIn compare card design.md) ─────────────────
# The old two-column grid sat in the middle top creators skip: 3-5 rows, 30 px heads (11 px on a phone), sides told
# apart only by a small x against a dot. Three replacements, each drawn only when asked for by name until routing
# picks them: the Turn (one mirrored pair at poster size), the Sheet in Levels mode (one task at two levels, 3-6
# situations) and Myth/Reality (claim, verdict, correction). Emphasis is the accent as text colour plus a weight
# step (option A: no highlighter box behind words). Every side is told apart by more than one channel: words,
# weight, a lightness gap, position, and a drawn tick or cross where one side is wrong.

def _no_rupee_face(f) -> bool:
    return os.path.basename(getattr(f, "path", "")).startswith(_NO_RUPEE)


def _rs_for(text: str, f) -> str:
    return _rs(text) if _no_rupee_face(f) else text


def _tick(d, x: int, y: int, size: int, fill, width: int):
    """A drawn tick in a size x size box (fonts differ on whether they hold one)."""
    d.line([(x + size * 0.06, y + size * 0.55), (x + size * 0.38, y + size * 0.86), (x + size * 0.96, y + size * 0.16)],
           fill=fill, width=width, joint="curve")


def _cross(d, x: int, y: int, size: int, fill, width: int):
    i = size * 0.14
    d.line([(x + i, y + i), (x + size - i, y + size - i)], fill=fill, width=width)
    d.line([(x + size - i, y + i), (x + i, y + size - i)], fill=fill, width=width)


def _glyph_label(d, text: str, x: int, y: int, f, ink, glyph: str = "", tracking: float = 0.06) -> int:
    """✓ or ✗ drawn at the label's cap height, then the label in tracked caps. Returns the width used."""
    cap = d.textbbox((0, 0), "H", font=f)
    gh = cap[3] - cap[1]
    gx = x
    if glyph:
        (_tick if glyph == "tick" else _cross)(d, x, y + cap[1], gh, ink, max(3, int(gh * 0.16)))
        gx = x + gh + int(gh * 0.45)
    return gx - x + _spaced(d, text, gx, y, f, ink, tracking)


def _norm_word(w: str) -> str:
    return w.strip('.,!?;:"\'\u201c\u201d\u2018\u2019()').lower()


def _diff_words(a: str, b: str) -> tuple:
    """Each sentence as [(word, differs)]: the words the two sentences do not share carry the turn. When they share
    under a third of their words they are not a mirrored pair, and nothing is marked."""
    import difflib
    wa, wb = a.split(), b.split()
    na, nb = [_norm_word(w) for w in wa], [_norm_word(w) for w in wb]
    sm = difflib.SequenceMatcher(a=na, b=nb, autojunk=False)
    same_a, same_b = set(), set()
    for blk in sm.get_matching_blocks():
        same_a.update(range(blk.a, blk.a + blk.size))
        same_b.update(range(blk.b, blk.b + blk.size))
    if len(same_b) < max(2, len(wb) / 3):
        return [(w, False) for w in wa], [(w, False) for w in wb]
    return [(w, i not in same_a) for i, w in enumerate(wa)], [(w, i not in same_b) for i, w in enumerate(wb)]


def _turn_pair(content: dict) -> tuple:
    a, b = " ".join(str(content.get("turn_a") or "").split()), " ".join(str(content.get("turn_b") or "").split())
    return _smart(a), _smart(b)


def _turn_layout(content, company, L, author, avatar):
    """One mirrored pair at poster size: two sentences of 6-14 words that share most of their words; the differing
    words carry the turn. One side wins (turn_wins, the default): the first sentence regular in a muted ink, the
    second semibold in ink with its differing words in the accent. Both hold: both in ink, both turns in the accent.
    113 px when each sentence is 9 words or fewer, else 96, never under 85 (16 px in the two-up feed)."""
    t = L["light"]
    img, d = _page(t)
    name, title = _who(company, author)
    a, b = _turn_pair(content)
    wins = content.get("turn_wins", True) is not False
    # What each line is, in the post's own words (28 Dec 2026: "sits on the CTO's list" above "sits on a BU head's
    # scorecard" read as one card contradicting itself). Both or neither, one line each.
    heads = [caps(" ".join(str(content.get(k) or "").split())) for k in ("dg_left_head", "dg_right_head")]
    fh = sans(34, "bold", L["font"])
    heads = heads if all(heads) and heads[0] != heads[1] and all(fh.getlength(h) <= W - 2 * M for h in heads) else []
    label = 62 * S if heads else 0
    _mark(d, t, L, M, px=32)
    max_w = W - 2 * M
    top, bottom = 160 * S, 1150 * S - 40 * S
    each = max(len(a.split()), len(b.split()))
    fit = None
    # 85 px reads in the two-up feed; 80 and 76 only so a long pair still gets its card (16 Dec 2026: two 11-word
    # sentences took 4 lines each at 85)
    for px in ((113, 104, 96, 90, 85, 80) if each <= 9 else (96, 90, 85, 80, 76)):
        fa = sans(px, "regular" if wins else "semi", L["font"])
        fb = sans(px, "semi", L["font"])
        wa, wb = _diff_words(_rs_for(a, fa), _rs_for(b, fb))
        gap = int(px * S * 0.06)
        ha = _measure_rich(d, wa, max_w, fa, fa, gap)[1]
        hb = _measure_rich(d, wb, max_w, fb, fb, gap)[1]
        between = int(px * S * 0.9)
        if ha + hb + between + 2 * label <= bottom - top:
            fit = (fa, fb, wa, wb, gap, ha + hb + between + 2 * label, between)
            break
    if not fit:
        return None
    fa, fb, wa, wb, gap, total, between = fit
    y = top + (bottom - top - total) // 2
    loser = t["muted"] if wins else t["ink"]
    if heads:
        d.text((M, y), heads[0], font=fh, fill=t["muted"])
    y = _draw_rich(d, wa, M, y + label, max_w, fa, fa, loser, loser if wins else t["accent"], gap)
    if heads:
        d.text((M, y + between - gap), heads[1], font=fh, fill=_legible(t["accent"], t["bg"], t["ink"]))
    _draw_rich(d, wb, M, y + between - gap + label, max_w, fb, fb, t["ink"], t["accent"], gap)
    _byline(img, d, t, L, name, title, H - M, avatar=avatar)
    return img


def _level_rows(content: dict) -> list:
    out = []
    for r in content.get("lv_rows") or []:
        if isinstance(r, dict):
            sit, a, b = r.get("situation") or "", r.get("a") or r.get("left") or "", r.get("b") or r.get("right") or ""
        elif isinstance(r, (list, tuple)) and len(r) >= 2:
            sit, a, b = (r[0], r[1], r[2]) if len(r) >= 3 else ("", r[0], r[1])
        else:
            continue
        if str(a).strip() and str(b).strip():
            out.append(tuple(_smart(" ".join(str(x).split())) for x in (sit, a, b)))
    return out[:6]


def _levels_layout(content, company, L, author, avatar):
    """The Sheet in Levels mode: one task or situation handled at two levels (a first-time manager and a seasoned
    one), 3-6 rows. The research's one mid-size card that earned its rows (6 of 7 above their author's usual, 11.9x
    median). No tick or cross: the first level is a stage, not an error. The level words, a lightness gap between
    the head bands and position (the later level on the right) tell the sides apart."""
    t = L["light"]
    img, d = _page(t)
    name, title = _who(company, author)
    rows = _level_rows(content)
    with_sit = all(sit for sit, _, _ in rows)
    rows = rows[:4] if with_sit else rows
    heads = [str(x) for x in (content.get("lv_heads") or [])][:2]
    lh_txt, rh_txt = (heads + ["", ""])[:2]
    lh_txt, rh_txt = lh_txt or "Then", rh_txt or "Now"
    head = _smart(" ".join(str(content.get("lv_title") or "").split()) or _headline(content))
    fs = serif(85)
    head = _rs_for(head, fs)
    words = [(w, False) for w in head.split()]
    site = (L["site"] or "").replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
    mark_w = _spaced_w(d, site, sans(LABEL_PX, "semi", L["font"]), LABEL_TRACK) if site else 0
    head_w = W - 2 * M - (mark_w + 40 * S if 0 < mark_w <= 380 * S else 0)
    if 0 < mark_w <= 380 * S:     # the site up here, so the byline keeps the author's whole title (16 Dec 2026)
        _mark(d, t, L, M)
    fp, fh, gap, hh = _fit_rich(d, words, head_w, (85, 78, 72, 64), lambda p: serif(p), lambda p: serif(p), 2, 0.02)
    y = _draw_rich(d, words, M, M - 10 * S, head_w, fp, fh, t["ink"], t["ink"], gap)
    seam = 40 * S
    col_w = (W - 2 * M - seam) // 2
    xl, xr = M, M + col_w + seam
    deep = L["dark"]["bg"]
    lose_fill = C._mix(t["bg"], t["ink"], 0.09)
    win_tint = C._mix(deep, t["bg"], 0.9)
    lose_ink = _legible(t["muted"], lose_fill, t["ink"])
    # level heads: 64 px bold caps, down to 44 on two lines before a label is cut
    pad = 22 * S
    band_top = max(y + 56 * S, 270 * S)
    for px in (64, 58, 52, 48, 44):
        fl = sans(px, "bold", L["font"])
        def lines_of(txt):
            return _wrap(d, [(w, False) for w in caps(txt).split()], lambda h: fl, col_w - 2 * pad)
        ll, rl = lines_of(lh_txt), lines_of(rh_txt)
        if max(len(ll), len(rl)) <= (1 if px >= 58 else 2) and all(
                _spaced_w(d, " ".join(w for w, _ in ln), fl, 0.06) <= col_w - 2 * pad for ln in ll + rl):
            break
    n_lines = max(len(ll), len(rl))
    cap = d.textbbox((0, 0), "H", font=fl)
    line_h = (cap[3] - cap[1]) + int(fl.size * 0.28)
    band_h = n_lines * line_h - int(fl.size * 0.28) + 2 * pad
    band_bot = band_top + band_h
    bottom = 1150 * S - 40 * S
    d.rectangle([xl, band_top, xl + col_w, band_bot], fill=lose_fill)
    d.rectangle([xr, band_top, xr + col_w, band_bot], fill=deep)
    for lines, x0, ink in ((ll, xl, lose_ink), (rl, xr, L["dark"]["ink"])):
        yy = band_top + pad + (n_lines - len(lines)) * line_h // 2 - cap[1]
        for ln in lines:
            _spaced(d, " ".join(w for w, _ in ln), x0 + pad, yy, fl, ink, 0.06)
            yy += line_h
    # rows: the largest cell size that fits, never under 40 px; past that a row is left off (the post still says it)
    y0 = band_bot + 28 * S
    cw = col_w - 2 * pad
    f_sit = sans(34, "semi", L["font"])
    def cell_lines(txt, f):
        return len(_wrap(d, [(w, False) for w in txt.split()], lambda h: f, cw))
    sit_h = (_lh(d, f_sit) + 18 * S) if with_sit else 0
    while True:
        for px in (44, 42, 40, 38, 36):
            fa, fb = sans(px, "regular", L["font"]), sans(px, "semi", L["font"])
            lines = [max(cell_lines(a, fa), cell_lines(b, fb)) for _, a, b in rows]
            hs = [n * (_lh(d, fa) + 6 * S) - 6 * S for n in lines]
            row_pad = 24 * S
            if max(lines) <= 3 and sum(hs) + (sit_h + row_pad * 2) * len(rows) <= bottom - y0:
                break
        else:
            if len(rows) > 3:
                rows = rows[:-1]
                continue
        break
    extra = max(0, (bottom - y0) - sum(hs) - (sit_h + row_pad * 2) * len(rows))
    row_pad += min(extra // max(1, 2 * len(rows)), 26 * S)
    y = y0 - 28 * S
    for i, ((sit, a, b), h) in enumerate(zip(rows, hs)):
        if with_sit:
            y += row_pad
            _spaced(d, _cut_label(d, sit, f_sit, W - 2 * M - 2 * pad, 0.06), xl + pad, y, f_sit, t["muted"], 0.06)
            y += _lh(d, f_sit) + 18 * S - row_pad // 2
        cell_top = y
        y += row_pad if not with_sit else row_pad // 2 + 6 * S
        d.rectangle([xr, cell_top, xr + col_w, y + h + row_pad], fill=win_tint)
        _plain(d, _rs_for(a, fa), xl + pad, y, cw, fa, t["body"], 6 * S, max_lines=3)
        _plain(d, _rs_for(b, fb), xr + pad, y, cw, fb, t["ink"], 6 * S, max_lines=3)
        y += h + row_pad
        if i < len(rows) - 1:
            d.line([(xl, y), (xl + col_w, y)], fill=t["rule"], width=max(2, S // 2))
    verdict = _smart(" ".join(str(content.get("lv_verdict") or "").split()))
    fv = sans(44, "semi", L["font"])
    if verdict and y + 30 * S + _lh(d, fv) <= bottom:
        _plain(d, _rs_for(verdict, fv), M, y + 30 * S, W - 2 * M, fv, t["ink"], 0, max_lines=1)
    _byline(img, d, t, L, name, title, H - M, avatar=avatar)
    return img


_MYTH_RED = (196, 52, 44)      # the verdict tag: white on it is 5.6:1
MYTH_VERDICTS = ("False", "Myth", "Not any more", "Half true")


def myth_verdict(v) -> str:
    """The verdict tag's words: one of MYTH_VERDICTS, matched loosely; Myth for anything else."""
    k = " ".join(str(v or "").replace("-", " ").split()).lower().rstrip(".!")
    k = {"no longer": "not any more", "outdated": "not any more", "not anymore": "not any more",
         "partly true": "half true", "partially true": "half true"}.get(k, k)
    return next((x for x in MYTH_VERDICTS if x.lower() == k), "Myth")


def _fact_lines(d, text, face, width):
    """Balance complete words across lines, including the last line of a short headline."""
    words = text.split()
    best = {len(words): (0, [])}
    widths = [_tw(d, word, face) for word in words]
    space = _tw(d, " ", face)
    for i in reversed(range(len(words))):
        used = 0
        for j in range(i+1, len(words)+1):
            used += widths[j-1] + (space if j > i+1 else 0)
            if used > width:
                break
            if j not in best:
                continue
            cost = ((width-used)/width)**2 + best[j][0] + .18
            if j < len(words) and words[j-1].lower() in ("an", "a", "the", "to", "of", "and", "for"):
                cost += .26
            if j < len(words) and words[j-1].endswith((".", "!", "?")):
                cost -= .35
            if j == len(words) and i and j == i+1:
                cost += .32
            if i not in best or cost < best[i][0]:
                best[i] = cost, [words[i:j]] + best[j][1]
    return best.get(0, (0, []))[1]


def _myth_layout(content, company, L, author, avatar):
    import myth_cards
    try:
        image = myth_cards.render(content, company, L, author, avatar)
        if image is not None:
            return image
    except Exception:
        logger.exception("Myth variant unavailable, falling back to the full fact check")
    image = _news_layout(content, company, L, author, avatar)
    if image is not None:
        image.info["myth_design"] = "news"
    return image


def _news_layout(content, company, L, author, avatar):
    """A quoted belief, a verdict across the fold and an evidence-led correction."""
    t, dk = L["light"], L["dark"]

    name, title = _who(company, author)
    def field(key):
        return " ".join(str(content.get(key) or "").split())

    claim = _smart(field("mr_myth")).strip('“”"')
    fact = _smart(field("mr_reality"))
    if not claim or not fact:
        return None
    img, d = _page(t)
    width = W - 2*M
    verdict = myth_verdict(field("mr_verdict"))
    when, source = field("mr_when"), field("mr_source")
    label = field("mr_reality_label") or "The reality"
    heading = field("mr_myth_label") or "Fact check"
    font = L["font"]
    small = sans(32, "bold", font)
    note = sans(33, "regular", font)
    vt = sans(47, "bold", font)
    badge_w = _spaced_w(d, verdict, vt, .055) + 70*S
    badge_h = 98*S
    # Reserve the source and date first. A truncated effective date changes the meaning.
    date = _rs_for(when, note)
    inline = _tw(d, date, note) + badge_w + 42*S <= width
    notes = []
    for val in ("" if inline else date, "Source: " + source if source else ""):
        if val:
            lines = _fact_lines(d, _rs_for(val, note), note, width)
            if not lines:
                return None
            notes.extend(" ".join(row) for row in lines)
    footer = H - 202*S
    note_y = footer - len(notes)*43*S - 28*S
    body_end = note_y - (24*S if notes else 0)
    # Scale the pair together, keeping both statements in view on smaller phones.
    # The fact is always set larger than the claim: a feed reader must leave with the fact (20 Dec 2026).
    for size in range(84, 43, -4):
        cf = _tt("Newsreader-DisplaySemiBold.ttf", size) or sans(size, "bold", font)
        ff = sans(min(100, round(size*1.2)), "semi", font)
        cs, fs = round(cf.size*1.07), round(ff.size*1.17)
        crows = _fact_lines(d, _rs_for("“"+claim+"”", cf), cf, width-6*S)
        frows = _fact_lines(d, _rs_for(fact, ff), ff, width-6*S)
        if not crows or not frows:
            continue
        ch, fh = len(crows)*cs, len(frows)*fs
        spare = body_end - (156*S + ch + 92*S + 166*S + fh)
        if spare >= 0:
            break
    else:
        return None

    split = 156*S + ch + 92*S + spare//2
    d.rectangle((0, 0, W, split), fill=dk["bg"])
    heading = heading if _spaced_w(d, heading, small, .1) <= width else "Fact check"
    heading_w = _spaced(d, heading, M, 55*S, small, dk["ink"], .1)
    site = re.sub(r"^(https?://)?(www\.)?", "", L.get("site") or "").strip("/")
    if site and _spaced_w(d, site, small, .04) + heading_w + 60*S <= width:
        _spaced(d, site, W-M, 55*S, small, dk["ink"], .04, right=True)
    d.line((M, 114*S, W-M, 114*S), fill=C._mix(dk["bg"], dk["ink"], .32), width=2*S)
    y = 156*S + spare//4
    for row in crows:
        d.text((M, y+round(cf.size*.77)), " ".join(row), font=cf, anchor="ls", fill=dk["ink"])
        y += cs

    # A qualification is not a flat denial. Give the two conditional verdicts their own colour.
    badge = (247, 191, 76) if verdict in ("Half true", "Not any more") else _MYTH_RED
    fg = (38, 26, 12) if verdict in ("Half true", "Not any more") else (255, 255, 255)
    top = split-badge_h//2
    d.rectangle((M, top, M+badge_w, top+badge_h), fill=badge)
    cap = d.textbbox((0, 0), "H", font=vt)
    _spaced(d, verdict, M+35*S, split-(cap[1]+cap[3])//2, vt, fg, .055)
    if inline and date:
        d.text((W-M, split-36*S), date, font=note, fill=dk["ink"], anchor="rs")

    y = split + 97*S + spare//5
    if _spaced_w(d, label, small, .09) > width:
        label = "The reality"
    _spaced(d, label, M, y, small, _legible(t["accent"], t["bg"], t["ink"]), .09)
    y += 69*S
    emphasis = _smart(field("mr_emphasis") or field("card_emphasis"))
    # Key words in the accent colour, never on a highlighter box.
    strong = iter(flag for _, flag in _split_emph(fact, emphasis))
    hot = _legible(t["accent"], t["bg"], t["ink"])
    for row in frows:
        x, baseline = M, y+round(ff.size*.82)
        for word in row:
            ww = _tw(d, word, ff)
            d.text((x, baseline), word, font=ff, fill=hot if next(strong, False) else t["ink"], anchor="ls")
            x += ww + _tw(d, " ", ff)
        y += fs
    for line in notes:
        d.text((M, note_y), line, font=note, fill=t["body"])
        note_y += 43*S
    d.line((M, footer, W-M, footer), fill=C._mix(t["bg"], t["ink"], .26), width=2*S)
    _byline(img, d, t, L, name, title, H-55*S, avatar=avatar, rule=False)
    return img


def _list_or_tipsheet(content, company, L, author, avatar):
    """The Report family's tip sheet ("Field guide", cards_report.py) for profiles with that look (18 Dec 2026);
    the list layout for everyone else, or when the tip sheet can't be drawn."""
    try:
        import deck_report
        structured = _framework(content) and content.get("fw_structure") in ("peers", "steps")
        if (deck_report.on(company) and not structured and len(_items(content)) <= 6
                and "tipsheet" not in visual_rotation.recent(company)):
            import cards_report
            img = cards_report.tipsheet(content, company, author, avatar)
            if img is not None:
                img.info["guide_layout"] = "tipsheet"
                return img
    except Exception as e:
        logger.warning(f"[Editorial] tip sheet failed, drawing the list layout: {e}")
    from teaching_cards import render
    kind = "framework" if _framework(content) else content.get("diagram_kind")
    if kind not in ("framework", "steps", "checklist"):
        kind = "list"
    name, title = _who(company, author)
    heading = content.get("dg_title") or content.get("nb_title") or _headline(content)
    return render(dict(L["light"], font=L["font"]), kind, heading, _items(content),
                  name, title, avatar, _eyebrow_text(content),
                  content.get("dg_line") if kind=="checklist" else "",
                  structure=content.get("fw_structure", ""), avoid=visual_rotation.recent(company))


def _stat_layout(content, company, L, author, avatar):
    t = L["dark"]
    img, d = _page(t)
    name, title = _who(company, author)
    _mark(d, t, L, M)
    eyebrow = _eyebrow_text(content)
    if eyebrow:
        _spaced(d, eyebrow, M, M, sans(LABEL_PX, "semi", L["font"]), t["accent"], LABEL_TRACK)
    num = str(content.get("dg_number") or "").strip()
    fnum = serif(300)
    for px in (300, 260, 220, 180, 150):
        fnum = serif(px)
        if number_w(d, num, fnum) <= W - 2 * M:
            break
    line = content.get("dg_line") or _headline(content)
    words = _split_emph(_rs(_smart(line)), content.get("card_emphasis", ""))
    fp, fh, gap, hh = _fit_rich(d, words, W - 2 * M, (64, 60, 54, 48, 44, 40), lambda p: serif(p), lambda p: serif(p, True), 4, 0.06)
    src = _smart(str(content.get("dg_source") or "").strip())
    f_src = sans(32, "regular", L["font"])
    block = _lh(d, fnum) + 40 * S + hh + ((30 * S + _lh(d, f_src)) if src else 0)
    top, bottom = M + 90 * S, H - M - 190 * S
    # centred a little high in the room between the label and the byline (11 Dec 2026: the number sat at the top over
    # a 30% empty band)
    y = top + max(0, int((bottom - top - block) * 0.42))
    draw_number(d, M - 6 * S, y, num, fnum, t["ink"])
    y += _lh(d, fnum) + 40 * S
    y = _draw_rich(d, words, M, y, W - 2 * M, fp, fh, t["body"], t["accent"], gap)
    if src:
        _plain(d, "Source: " + src, M, y + 30 * S, W - 2 * M, f_src, t["muted"], 0, max_lines=2)
    _byline(img, d, t, L, name, title, H - M, avatar=avatar)
    return img


def _who(company: dict, author: dict | None) -> tuple:
    name, _ = C._card_author((company or {}).get("name", ""), author)
    title = (company or {}).get("designation") or (author or {}).get("title") or ""
    title = " ".join(str(title).split()).split(" | ")[0].strip()
    if len(title) > 56:   # the first whole part that fits, before a cut: "Partner-led growth for AWS partners, ISVs and…"
        part = next((p for p in (re.split(r"\s*[,;·•|]\s*|\s+[-–—]\s+", title)[0], re.split(r"\s+(?:and|who|that|helping)\s+", title)[0])
                     if 8 <= len(p) <= 56), "")
        title = part or title[:53].rsplit(" ", 1)[0] + "…"
    return name, title


def _eyebrow_text(content: dict) -> str:
    """A short label, four words at most: the writer's tag, else nothing (the audience line is too long for a label)."""
    for k in ("card_tag", "reader_artifact"):
        v = " ".join(str(content.get(k) or "").split())
        if 1 <= len(v.split()) <= 4 and len(v) <= 30:
            return v
    return ""


def _client_layout(content, company, L, author, avatar):
    """A client's message, shown with their OK (growth plan phase 3, client-proof cards): their words in a message
    bubble, who said it, and the author it was said to, in the author's own look. Proof in the reader's own words is
    what worked in the 2 Dec 2026 visual study (Colleen Paulson's "Hi Colleen, I got the job…" cards, best 22.5x)."""
    t = L["light"]
    img, d = _page(t)
    name, title = _who(company, author)
    words = _smart(" ".join(str(content.get("client_words") or "").split()[:90]))
    who = " ".join(str(content.get("client_who") or "").split())[:80]
    _spaced(d, "From a client", M, M + 6 * S, sans(LABEL_PX, "semi", L["font"]), t["accent"], LABEL_TRACK)
    pad = 54 * S
    inner = W - 2 * M - 2 * pad
    fw = sans(32, "semi", L["font"])
    who_h = (_lh(d, fw) + 40 * S) if who else 0
    top, bottom = M + 100 * S, H - M - 200 * S          # the byline sits below `bottom`
    room = bottom - top - who_h - 40 * S                 # 40: the bubble's tail
    for px in (76, 68, 62, 56, 51, 46, 42, 38, 35, 32):
        f = sans(px, "regular", L["font"])
        ws = [(w, False) for w in words.split()]
        lines = _wrap(d, ws, lambda h: f, inner)
        if len(lines) > 1:   # the same number of lines, as even as they can be: no word alone on the last one
            lo, hi = inner // 3, inner
            while lo < hi:
                mid = (lo + hi) // 2
                if len(_wrap(d, ws, lambda h: f, mid)) <= len(lines):
                    hi = mid
                else:
                    lo = mid + 1
            lines = _wrap(d, ws, lambda h: f, hi)
        step = _lh(d, f) + int(px * 0.36 * S)
        bh = step * len(lines) - int(px * 0.36 * S) + 2 * pad
        if bh <= room:
            break
    y0 = top + max(0, (room - bh) // 2)
    bubble = (255, 255, 255) if _lum(t["bg"]) < 0.985 else C._mix(t["bg"], t["accent"], 0.06)
    x0, x1 = M, W - M
    d.rounded_rectangle([x0, y0, x1, y0 + bh], radius=34 * S, fill=bubble, outline=t["rule"], width=max(2, S))
    # the tail, bottom left, as on a message
    tail = [(x0 + 64 * S, y0 + bh - 3 * S), (x0 + 56 * S, y0 + bh + 38 * S), (x0 + 122 * S, y0 + bh - 3 * S)]
    d.polygon(tail, fill=bubble)
    d.line([tail[0], tail[1], tail[2]], fill=t["rule"], width=max(2, S), joint="curve")
    y = y0 + pad
    for line in lines:
        d.text((x0 + pad, y), " ".join(w for w, _ in line), font=f, fill=t["ink"])
        y += step
    if who:
        d.text((x0 + 140 * S, y0 + bh + 26 * S), C._fit_one_line(d, f"— {who}", fw, x1 - x0 - 140 * S), font=fw, fill=t["body"])
    _byline(img, d, t, L, name, title, H - M, avatar=avatar, reserve=_site_bottom(d, t, L))
    return img


def then_now_card(then_img, year: str, now_img, company: dict | None, author: dict | None = None):
    """Then and now, side by side, for a career-journey post (2 Dec 2026; MagicPost: before-and-after pictures +76%):
    the two real photos as they are, each labelled under it (no words on the photos), the author's name below."""
    L = _looks(company)
    t = L["light"]
    img, d = _page(t)
    name, title = _who(company or {}, author)
    gap = 18 * S
    col_w = (W - 2 * M - gap) // 2
    label_h = 64 * S
    ph_h = H - 2 * M - label_h - 150 * S
    f = sans(36, "semi", L["font"])
    for i, (im, label) in enumerate(((then_img, f"Then · {year}" if year else "Then"), (now_img, "Now"))):
        x = M + i * (col_w + gap)
        img.paste(_fit_photo(im, col_w, ph_h, focus_y=0.3), (x, M))
        d.text((x, M + ph_h + 22 * S), label, font=f, fill=t["ink"] if i else t["muted"])
    _byline(img, d, t, L, name, title, H - M, avatar=None)
    return _done(img)


def client_card(words: str, who: str, company: dict | None, author: dict | None = None):
    """The client-proof card at 1080x1350, or None when there are no words."""
    if len(" ".join(str(words or "").split()).split()) < 3:
        return None
    L = _looks(company)
    _, avatar = C._card_author((company or {}).get("name", ""), author)
    return _done(_client_layout({"client_words": words, "client_who": who}, company, L, author, avatar))


def _object_layout(content: dict, company: dict | None, author: dict | None):
    """The headline on the next real object in turn for this author (never the last one), signed with their name;
    None when it fits on none. The object is kept on the profile so the next one differs."""
    import object_card
    line = _headline(content)
    if not line or len(line.split()) > 30:
        return None
    name, _ = _who(company or {}, author)
    last = str((company or {}).get("object_plate") or "")
    seed = 0 if last else sum(map(ord, str((company or {}).get("id", "")))) % len(object_card.ORDER)
    plate = object_card.choose(line, name, last, seed)
    if not plate:
        return None
    img = object_card.render(line, plate, name)
    if company is not None:
        company["object_plate"] = plate
        if company.get("id"):
            try:
                import db
                db.companies.update_one({"id": company["id"]}, {"$set": {"object_plate": plate}})
            except Exception:
                logger.warning("[Editorial] could not keep the object")
    return img


# ── entry ─────────────────────────────────────────────────────────────────────────────────────────
def render(content: dict, company: dict, author: dict | None = None, last_kind: str = "",
           photo: Image.Image | None = None, layout: str = "") -> tuple:
    """(image at 1080x1350, layout) or (None, "")."""
    import author_photos
    cid = (company or {}).get("id", "")
    has_photo = photo is not None or (bool(cid) and author_photos.count(cid) > 0)
    automatic = not layout and not content.get("forced")
    layout = layout if layout in LAYOUTS + ("explainer", "object") + COMPARE_V3 else choose_layout(
        content, has_photo, last_kind or (company or {}).get("last_picture_kind", ""),
        prefer=str((company or {}).get("card_prefer") or ""))
    if layout == "photo" and photo is None:
        photo = author_photos.pick(company, prefer=author_photos.slots_for(content), post=author_photos.fit_text(content))
        if photo is None:   # none of their photos fits this post (2 Dec 2026): what it would get without photos
            has_photo = False
            layout = choose_layout(content, False, last_kind or (company or {}).get("last_picture_kind", ""),
                                   prefer=str((company or {}).get("card_prefer") or ""))
    if not layout:
        return None, ""
    fw = _framework(content)
    if layout == "list" and fw:   # the method's own name over its own parts, numbered in its order
        content = {**content, "dg_title": content.get("fw_name") or content.get("dg_title") or "", "dg_items": fw}
    L = _looks(company)
    _, avatar = C._card_author((company or {}).get("name", ""), author)
    # Auto may have converted an explainer to a note or list. Try a local
    # illustration only when the chooser hasn't selected a photo or framework.
    local_candidate = (automatic and layout in ("quote", "list") and not fw
                       and (company or {}).get("card_prefer") != "words"
                       and (content.get("post_shape") == "mechanism" or content.get("_local_explainer"))
                       and content.get("ex_title") and content.get("ex_labels"))
    if layout == "explainer" or local_candidate:
        from teaching_cards import render as guide
        name, title = _who(company, author)
        args = (dict(L["light"], font=L["font"]), "explainer", content.get("ex_title") or _headline(content),
                content.get("ex_labels"), name, title, avatar)
        if automatic:
            local = guide(*args, scene_only=True, avoid=visual_rotation.recent(company))
            if local is not None:
                return local, "list"
    if layout == "explainer":
        try:
            pic = C._explainer_image(content, company)
        except Exception as e:
            logger.warning(f"[Editorial] explainer failed: {e}")
            pic = None
        if pic is not None:
            return C._cover_crop(pic, C.IMG_POST_W, C.IMG_POST_H), "explainer"
        fallback = guide(*args)
        if fallback is not None:
            return fallback, "list"
        layout = "photo" if has_photo and (last_kind or "").replace("editorial:", "") != "photo" else "quote"
    if layout == "object":
        pic = _object_layout(content, company, author)
        if pic is not None:
            return pic, "object"
        layout = "quote"   # too long for every object: the same line on the quote card
    if layout == "photo":
        photo = photo or author_photos.pick(company, prefer=author_photos.slots_for(content),
                                            post=author_photos.fit_text(content))   # the slot, and the post, that fit
        if photo is None:
            layout = "quote"
        elif EDITORIAL_PHOTO_CLEAN:
            out = C._portrait_crop(photo)
            out.info["voyce_caption"] = (getattr(photo, "info", None) or {}).get("voyce_caption", "")
            return out, "photo"
    if layout == "compare" and not (_pairs(content) or (len(content.get("dg_left") or []) >= 2 and len(content.get("dg_right") or []) >= 2)):
        layout = "quote"
    if layout == "list" and len(_items(content)) < 3:
        layout = "quote"
    if layout == "stat" and not str(content.get("dg_number") or "").strip():
        layout = "quote"
    if layout == "turn" and not all(_turn_pair(content)):
        layout = "quote"
    if layout == "levels" and len(_level_rows(content)) < 3:
        layout = "turn" if all(_turn_pair(content)) else "quote"
    if layout == "myth" and not (str(content.get("mr_reality") or "").strip() and str(content.get("mr_myth") or "").strip()):
        layout = "quote"
    draw = {"photo": lambda: _photo_layout(content, company, L, author, photo),
            "quote": lambda: _quote_layout(content, company, L, author, avatar),
            "poster": lambda: _poster_layout(content, company, L, author, avatar),
            "compare": lambda: _compare_layout(content, company, L, author, avatar),
            "list": lambda: _list_or_tipsheet(content, company, L, author, avatar),
            "stat": lambda: _stat_layout(content, company, L, author, avatar),
            "turn": lambda: _turn_layout(content, company, L, author, avatar),
            "levels": lambda: _levels_layout(content, company, L, author, avatar),
            "myth": lambda: _myth_layout(content, company, L, author, avatar)}[layout]
    drawn = draw()
    if drawn is None:     # the Turn's pair would need type under 85 px: the line on the quote card
        layout = "quote"
        drawn = _quote_layout(content, company, L, author, avatar)
    img = _done(drawn)
    for field in ("guide_alt", "guide_layout", "guide_design", "story_layout"):
        if field in drawn.info:
            img.info[field] = drawn.info[field]
    if layout == "myth":
        img.info["myth_design"] = drawn.info.get("myth_design", "news")
    if EDITORIAL_JUDGE:
        try:
            score = C._craft_score(img)
            if score is not None and score < 6:
                logger.info(f"[Editorial] {cid} {layout} judged {score}; trying another layout")
                alt = "quote" if layout != "quote" else "poster"
                img = _done(draw if False else {"quote": lambda: _quote_layout(content, company, L, author, avatar),
                                                "poster": lambda: _poster_layout(content, company, L, author, avatar)}[alt]())
                layout = alt
        except Exception:
            pass
    return img, layout
