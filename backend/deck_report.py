""""The Report": the one-line-per-slide deck (deck_lines.py) drawn as a page from the author's own annual report.

Why (18 Dec 2026, Desktop/voyce-samples/carousel-looks-2026-12-18): Rishav found the decks plain. The LinkedIn data said
the look doesn't move reach (same author, same look: 19.8x and 0.76x), but every distinctive reference came from print
(annual reports, data journalism), and that reads as credible in a demo. So: the same slides and rules, set as
- warm paper with a fine grain, a serif (Newsreader) for headlines and numbers, Inter for everything else;
- publication furniture: the author's name and the month at the top over a hairline, a "04 / 09" folio, and a source
  line under every exhibit;
- one accent with one job: the number that matters, the bar that matters, the step numerals;
- the end slide on a deep dark ground.
Nothing here is decoration the data counted against: no icons, paper props, stock people, swipe arrows or CTA slide.

DECK_LOOK=report (or a profile's carousel_look == "report") draws decks this way; anything else keeps deck_lines.
"""
import datetime
import os

from PIL import Image, ImageDraw, ImageFont

import carousel as C
import deck_lines as L

S, W, H, M, CW = L.S, L.W, L.H, L.M, L.CW
_SERIF = {"semi": "Newsreader-DisplaySemiBold.ttf", "medium": "Newsreader-DisplayMedium.ttf"}
# contrast on PAPER (18 Dec 2026 check): grey bars #857F75 3.4:1 (was #A39E94, 2.3:1), muted text #6B665E 4.9:1;
# coral #E0452B is 3.6:1, fine for big numbers, so labels under 56 px use the darker small-label colour (4.5:1+)
PAPER, INK, CORAL, GREY, MUTED = (243, 238, 230), (22, 22, 22), (224, 69, 43), (133, 127, 117), (107, 102, 94)
FOREST, LIME = (15, 46, 34), (200, 241, 105)
TOP, BOTTOM = 132 * S, H - 132 * S          # the hairlines under the masthead and over the foot


def on(company: dict | None = None) -> bool:
    return os.getenv("DECK_LOOK", "").strip().lower() == "report" or (company or {}).get("carousel_look") == "report"


def _serif(px: float, w: str = "semi"):
    try:
        return ImageFont.truetype(os.path.join(C._FONTS_DIR, _SERIF[w]), int(px * S))
    except Exception:
        return L._disp(px, "")


def _sans(px: float, w: str = "regular"):
    return L._body(px, "", w)


def _fit_bal(d, text: str, sizes, make, max_w: int, max_h: int, max_lines: int, gap: float = 1.08):
    """deck_lines._fit, then the same size re-wrapped at the narrowest width that keeps the line count, so a headline
    breaks evenly ("Would you turn / down a / celebrity..." left "down a" stranded)."""
    f, lines, h = L._fit(d, text, sizes, make, max_w, max_h, max_lines, gap)
    if len(lines) < 2:
        return f, lines, h
    best, best_score = lines, None
    for w in range(max_w, int(max_w * 0.6), -8 * S):
        ls = C._wrap(d, text, f, w)
        if len(ls) != len(lines):
            break
        widths = [C._tw(d, x, f) for x in ls]   # the last line too: it is where a word gets left alone
        score = min(widths) / max(widths)
        if best_score is None or score > best_score:
            best, best_score = ls, score
    return f, best, h


_NOSERIF = set("★☆✓✔→←↑↓•")   # Newsreader has no ★ (Vimal Suchak's "4.9★ on Google")
RED_PEN = (200, 55, 45)


def _fb(f):
    return C._font(int(f.size * 0.78), bold=True)


def _mwidth(d, text: str, f) -> int:
    return sum(int(d.textlength(ch, font=_fb(f) if ch in _NOSERIF else f)) for ch in text) if any(
        ch in _NOSERIF for ch in text) else int(d.textlength(text, font=f))


def _mtext(d, xy, text: str, f, fill):
    """Text in the serif, with any glyph it lacks drawn in Inter on the same baseline."""
    if not any(ch in _NOSERIF for ch in text):
        d.text(xy, text, font=f, fill=fill)
        return
    x, y = xy
    asc = f.getmetrics()[0]
    for ch in text:
        if ch in _NOSERIF:
            fb = _fb(f)
            d.text((x, y + asc - fb.getmetrics()[0] - int(f.size * 0.04)), ch, font=fb, fill=fill)
            x += int(d.textlength(ch, font=fb))
        else:
            d.text((x, y), ch, font=f, fill=fill)
            x += int(d.textlength(ch, font=f))


_GRAIN = None


def _grain():
    """One fine paper grain for the whole process (a 5.8 MB mask, made once)."""
    global _GRAIN
    if _GRAIN is None:
        n = Image.effect_noise((W // 2, H // 2), 22).resize((W, H), Image.BILINEAR)
        _GRAIN = n.point(lambda v: max(0, v - 132) // 5)   # 0..24 alpha: specks, never a pattern
    return _GRAIN


def _palette(t: dict, t_dark: dict, brand: bool) -> tuple[dict, dict]:
    """Light and dark sets. A brand kit keeps its own accent and dark ground; otherwise the Report's coral and forest."""
    lt, dk = L._theme(t), L._theme(t_dark)
    acc = lt["accent"] if brand else CORAL
    dacc = dk["accent"] if brand else LIME
    dbg = dk["bg"] if brand and C._luminance(dk["bg"]) < 0.25 else FOREST
    light = {"bg": PAPER, "ink": INK, "body": C._mix(INK, PAPER, 0.18), "muted": MUTED,
             "rule": C._mix(INK, PAPER, 0.78), "bar": GREY, "accent": acc}
    light["accent_text"] = L._readable(acc, PAPER, INK, 3.0)
    light["accent_small"] = L._readable(acc, PAPER, INK, 4.5)
    dark = {"bg": dbg, "ink": PAPER, "body": C._mix(PAPER, dbg, 0.15), "muted": C._mix(PAPER, dbg, 0.45),
            "rule": C._mix(PAPER, dbg, 0.72), "bar": C._mix(PAPER, dbg, 0.6), "accent": dacc}
    dark["accent_text"] = L._readable(dacc, dbg, PAPER, 3.0)
    dark["accent_small"] = L._readable(dacc, dbg, PAPER, 4.5)
    return light, dark


def _page(t: dict, grain: bool = True):
    img = Image.new("RGB", (W, H), t["bg"])
    if grain:
        speck = C._mix(t["ink"], t["bg"], 0.55)
        img.paste(Image.new("RGB", (W, H), speck), (0, 0), _grain())
    return img, ImageDraw.Draw(img)


def _spaced(d, x: int, y: int, text: str, f, fill, track: float = 0.12) -> int:
    """Small caps meta, letter-spaced; returns the right edge."""
    gap = int(f.size * track)
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += int(d.textlength(ch, font=f)) + gap
    return x - gap


def _spaced_w(d, text: str, f, track: float = 0.12) -> int:
    return sum(int(d.textlength(ch, font=f)) for ch in text) + int(f.size * track) * max(0, len(text) - 1)


def _masthead(d, t: dict, name: str):
    f = _sans(28, "semi")
    _spaced(d, M, 70 * S, (name or "").upper()[:34], f, t["ink"])
    when = datetime.date.today().strftime("%b %Y").upper()
    _spaced(d, W - M - _spaced_w(d, when, f), 70 * S, when, f, t["muted"])
    d.rectangle([M, TOP, W - M, TOP + 2 * S], fill=t["ink"])


def _foot(d, t: dict, num: int, total: int, source: str = ""):
    d.rectangle([M, BOTTOM, W - M, BOTTOM + 2 * S], fill=t["rule"])
    f = _sans(30)
    folio = f"{num:02d} / {total:02d}"
    fw = _spaced_w(d, folio, f, 0.06)
    _spaced(d, W - M - fw, BOTTOM + 30 * S, folio, f, t["muted"], 0.06)
    if source:
        src = source if source.lower().startswith("source") else f"Source: {source}"
        d.text((M, BOTTOM + 30 * S), C._fit_one_line(d, src, f, CW - fw - 40 * S), font=f, fill=t["muted"])


def _kicker(d, t: dict, text: str, y: int) -> int:
    f = _sans(30, "bold")
    _spaced(d, M, y, text.upper(), f, t["accent_small"], 0.14)
    return y + L._lh(d, f) + 28 * S


def _headline(d, t: dict, text: str, y: int, sizes=(80, 74, 68, 64), max_h: int = 300, lines: int = 3) -> int:
    f, ls, _ = _fit_bal(d, text, sizes, lambda p: _serif(p), CW, max_h * S, lines, 1.08)
    return L._draw_lines(d, ls, f, M, y, t["ink"], 1.08) + 34 * S


def _cover(s, t, name, title, avatar, total, end=False):
    img, d = _page(t, grain=not end)
    _masthead(d, t, name)
    y = (330 if end else 250) * S
    d.rectangle([M, y, M + 96 * S, y + 10 * S], fill=t["accent"])
    y += 64 * S
    sizes = (100, 92, 86, 80, 74) if end else (116, 106, 98, 90, 82)
    f, ls, _ = _fit_bal(d, s["text"], sizes, lambda p: _serif(p), CW, 600 * S, 6, 1.06)
    y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.06)
    if not end and s.get("sub"):
        fs, lss, _ = L._fit(d, s["sub"], (44, 40, 36), lambda p: _sans(p), CW, 220 * S, 3, 1.3)
        L._draw_lines(d, lss, fs, M, y + 36 * S, t["body"], 1.3)
    L._name_bar(img, d, t, name, title, avatar, "")
    return img


def _line(s, t, num, total, **_):
    """One line on the page; the words of `mark` in the accent colour (never a marker box behind them)."""
    img, d = _page(t)
    _masthead(d, t, _.get("name", ""))
    pair = L._count_pair(s)
    if pair:
        f, ls, height = _fit_bal(d, s["text"], (106, 98, 90, 82), lambda p: _serif(p, "medium"), CW, 475*S, 5, 1.1)
        if height <= 475*S:
            L._draw_lines(d, ls, f, M, 200*S, t["ink"], 1.1)
            L._count_grid(d, pair, M, 710*S, CW, S, t["bg"], t["ink"], t["accent"])
            if s.get("sub"):
                fs, lss, _h = L._fit(d, s["sub"], (54, 48, 42), lambda p: _sans(p), CW, 230*S, 4, 1.2)
                L._draw_lines(d, lss, fs, M, 930*S, t["body"], 1.2)
            _foot(d, t, num, total)
            return img
    y = 330 * S
    d.rectangle([M, y, M + 64 * S, y + 8 * S], fill=t["accent"])
    f, ls, _h = _fit_bal(d, s["text"], (92, 84, 76, 68), lambda p: _serif(p, "medium"), CW, 560 * S, 6, 1.1)
    y += 56 * S
    y = _marked_lines(d, t, ls, f, s.get("mark") or "", M, y, 1.1)
    if s.get("sub"):
        fs, lss, _h = L._fit(d, s["sub"], (44, 40, 36), lambda p: _sans(p), CW, min(300 * S, BOTTOM - 74 * S - y), 5, 1.32)
        L._draw_lines(d, lss, fs, M, y + 44 * S, t["body"], 1.32)
    _foot(d, t, num, total)
    return img


def _marked_lines(d, t: dict, lines, f, mark: str, x: int, y: int, gap: float) -> int:
    """The wrapped lines, with the words of `mark` in the accent colour where they are an exact run of the line's own
    words. It was a marker swipe until 27 Dec 2026: no highlighter boxes."""
    norm = lambda w: "".join(ch for ch in w.lower() if ch.isalnum())
    words = [w for ln in lines for w in ln.split()]
    want = [norm(w) for w in mark.split() if norm(w)]
    have = [norm(w) for w in words]
    start = next((i for i in range(len(have) - len(want) + 1) if have[i:i + len(want)] == want), None) if want else None
    if start is None:
        return L._draw_lines(d, lines, f, x, y, t["ink"], gap)
    marked, k = set(range(start, start + len(want))), 0
    lh = L._lh(d, f)
    for ln in lines:
        ws = ln.split()
        for j, w in enumerate(ws):
            before = " ".join(ws[:j]) + (" " if j else "")
            L._text_fb(d, (x + L._tw_fb(d, before, f), y), w, f, t["accent_text"] if k + j in marked else t["ink"])
        k += len(ws)
        y += int(lh * gap)
    return y


def _big(s, t, num, total, exhibit=1, **kw):
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _kicker(d, t, f"Exhibit {exhibit:02d}", 210 * S)
    n = s["number"]
    px = 330 if len(n) <= 4 else (260 if len(n) <= 7 else 190)
    f = _serif(px)
    pct = C._plot_value(n) if n.strip().endswith("%") else None
    room = CW - (380 * S if pct is not None and 0 < pct <= 100 else 0)
    while _mwidth(d, n, f) > room and px > 110:
        px -= 20
        f = _serif(px)
    bb = d.textbbox((0, 0), n.replace("★", ""), font=f)
    _mtext(d, (M, y - bb[1]), n, f, t["accent_text"])
    if room < CW:   # a share of a whole: the ring beside it (the annual-report rings on the Pinterest sheet)
        r, wd = 150 * S, 34 * S
        cx, cy = W - M - r, y + (bb[3] - bb[1]) // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=t["rule"], width=wd)
        d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * pct / 100, fill=t["accent"], width=wd)
    y += bb[3] - bb[1] + 48 * S
    fl, ll, _h = _fit_bal(d, s["label"], (80, 72, 64, 58, 52), lambda p: _serif(p, "medium"), CW, 270 * S, 3, 1.08)
    y = L._draw_lines(d, ll, fl, M, y, t["ink"], 1.08)
    if s.get("line"):
        fs, ls, _h = L._fit(d, s["line"], (50, 46, 42, 38, 36), lambda p: _sans(p), CW, BOTTOM - y - 80 * S, 5, 1.34)
        L._draw_lines(d, ls, fs, M, y + 34 * S, t["body"], 1.34)
    _foot(d, t, num, total, s.get("source", ""))
    return img


def _bars(s, t, num, total, exhibit=1, **kw):
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _kicker(d, t, f"Exhibit {exhibit:02d}", 210 * S)
    y = _headline(d, t, s["title"], y)
    vals = [b.get("num") or C._plot_value(b["value"]) or 0 for b in s["bars"]]
    top = max(vals) or 1
    hi = vals.index(max(vals))
    fv = _serif(52)
    fl = L.bar_label(d, s["bars"], lambda p: _sans(p, "semi"), (38, 35), CW - 40 * S - max(C._tw(d, b["value"], fv) for b in s["bars"]))
    n = len(s["bars"])
    bh = 64 * S if n <= 3 else 52 * S
    step = min(250 * S, (BOTTOM - 60 * S - y) // max(1, n))
    y += 20 * S
    for i, (b, v) in enumerate(zip(s["bars"], vals)):
        vw = C._tw(d, b["value"], fv)
        d.text((M, y), C._fit_one_line(d, b["label"], fl, CW - 40 * S - vw), font=fl, fill=t["ink"])
        vb = d.textbbox((0, 0), b["value"], font=fv)
        d.text((W - M - vw, y + L._lh(d, fl) - vb[3] + 4 * S), b["value"], font=fv,
               fill=t["accent_text"] if i == hi else t["ink"])
        by = y + L._lh(d, fl) + 22 * S
        width = max(6 * S, round(CW * v / top))
        d.rectangle([M, by, M + width, by + bh], fill=t["accent"] if i == hi else t["bar"])
        y += step
    _foot(d, t, num, total, s.get("source", ""))
    return img


def _steps(s, t, num, total, **kw):
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y0 = _headline(d, t, s["title"], 210 * S, (76, 70, 64))
    items = s["items"]
    room = BOTTOM - 40 * S - y0
    col = 140 * S
    pad = (38 if len(items) < 6 else 28) * S
    ft, fn, blocks = L.fit_steps(d, items, lambda p: _sans(p, "semi"), lambda p: _sans(p), CW - col, room - pad * len(items), 0)
    blocks = [(lt, ln, bh + pad) for lt, ln, bh in blocks]
    px = ft.size // S
    more = L._spread(sum(b[2] for b in blocks), room, len(blocks), 90 * S)
    fnum = _serif(56 if px < 52 else 68)
    y = y0
    for i, (lt, ln, bh) in enumerate(blocks):
        d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
        lab = f"{i + 1:02d}"
        nb = d.textbbox((0, 0), lab, font=fnum)
        d.text((M, y + 22 * S - nb[1] + 4 * S + more // 2), lab, font=fnum, fill=t["accent_text"])
        ty = L._draw_lines(d, lt, ft, M + col, y + 24 * S + more // 2, t["ink"], 1.15)
        L._draw_lines(d, ln, fn, M + col, ty + 2 * S, t["muted"], 1.2)
        y += bh + more
    _foot(d, t, num, total)
    return img


def _chips(s, t, num, total, **kw):
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _headline(d, t, s["title"], 210 * S) + 10 * S
    for px in (58, 54, 50, 46, 42, 38, 35, 32):
        f = _sans(px, "semi")
        blocks = [L.rows(d, it, f, CW - 70 * S) for it in s["items"]]
        hs = [len(b) * int(L._lh(d, f) * 1.18) + 70 * S for b in blocks]
        if max(map(len, blocks)) <= 2 and sum(hs) <= BOTTOM - 40 * S - y:
            break
    more = L._spread(sum(hs), BOTTOM - 40 * S - y, len(hs), 80 * S)
    sq = 18 * S
    for b, h in zip(blocks, hs):
        d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
        ty = y + 32 * S + more // 2
        sy = ty + (L._lh(d, f) - sq) // 2 + 4 * S
        d.rectangle([M, sy, M + sq, sy + sq], fill=t["accent"])
        L._draw_lines(d, b, f, M + 70 * S, ty, t["ink"], 1.18)
        y += h + more
    d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
    _foot(d, t, num, total)
    return img


def _compare(s, t, num, total, **kw):
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _headline(d, t, s["title"], 210 * S, (76, 70, 64)) + 10 * S
    g = 56 * S
    colw = (CW - g) // 2
    sides = (s["left"]["items"], s["right"]["items"])
    room = BOTTOM - 110 * S - y
    for px in (32, 30, 28, 26):   # a head keeps to two lines; its letters are spaced, so they need more width than plain
        fh = _sans(px, "bold")
        if max(len(C._wrap(d, s[k]["head"].upper(), fh, int(colw * 0.86))) for k in ("left", "right")) <= 2:
            break
    fi, tall, sides = L.pair_size(d, sides, lambda p: _sans(p, "semi"), (60, 56, 52, 48, 44, 40, 38), colw, room, 54 * S)
    pad = 26 * S + L._spread(tall, room, max(map(len, sides)), 90 * S) // 2
    d.rectangle([M + colw + g // 2 - S, y, M + colw + g // 2 + S, BOTTOM - 40 * S], fill=t["rule"])
    for side, x, head_col, item_col in ((dict(s["left"], items=sides[0]), M, t["muted"], t["muted"]),
                                         (dict(s["right"], items=sides[1]), M + colw + g, t["accent_small"], t["ink"])):
        yy = y
        for ln in C._wrap(d, side["head"].upper(), fh, int(colw * 0.86)):
            _spaced(d, x, yy, ln, fh, head_col, 0.1)
            yy += int(L._lh(d, fh) * 1.25)
        yy += 24 * S
        for it in side["items"]:
            d.rectangle([x, yy, x + colw, yy + 2 * S], fill=t["rule"])
            lines = C._wrap(d, it, fi, colw)
            ly = yy + pad
            yy = L._draw_lines(d, lines, fi, x, ly, item_col, 1.2) + pad
            if x == M:   # the usual way, crossed out in red pen (the red-pen poster on the Pinterest sheet)
                for ln in lines:
                    lw, mid = int(d.textlength(ln, font=fi)), ly + int(L._lh(d, fi) * 0.55)
                    d.line([(x - 4 * S, mid + 4 * S), (x + lw + 6 * S, mid - 3 * S)], fill=RED_PEN, width=4 * S)
                    ly += int(L._lh(d, fi) * 1.2)
    _foot(d, t, num, total)
    return img


def _check(s, t, num, total, **kw):
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _headline(d, t, s["title"], 210 * S, (76, 70, 64)) + 10 * S
    room = BOTTOM - 40 * S - y
    pad = (64 if len(s["items"]) < 5 else 44) * S
    for px in (58, 52, 46, 42, 38, 35, 32):
        f = _sans(px, "semi")
        blocks = [L.rows(d, it, f, CW - 90 * S) for it in s["items"]]
        used = sum(len(b) * int(L._lh(d, f) * 1.25) + pad for b in blocks)
        if max(map(len, blocks)) <= 2 and used <= room:
            break
    more = L._spread(used, room, len(blocks), 80 * S)
    box = 44 * S
    for b in blocks:
        d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
        ty = y + pad // 2 - 2 * S + more // 2
        by = ty + (int(L._lh(d, f) * 1.12) - box) // 2
        d.rectangle([M, by, M + box, by + box], outline=t["accent_text"], width=4 * S)
        if not L.asks(s["items"]):
            d.line([(M + 10 * S, by + 23 * S), (M + 19 * S, by + 32 * S), (M + 35 * S, by + 12 * S)], fill=t["accent_text"], width=5 * S)
        y = L._draw_lines(d, b, f, M + box + 34 * S, ty, t["ink"], 1.25) + pad // 2 + 2 * S + more - more // 2
    d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
    _foot(d, t, num, total)
    return img


def _dots(s, t, num, total, exhibit=1, **kw):
    """A count drawn as dots, one per unit (the "7,845,622" pictogram on the Pinterest sheet): parts in order, the
    last part in the accent. Only for counts the material states, at most 400 dots."""
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _kicker(d, t, f"Exhibit {exhibit:02d}", 210 * S)
    f = _serif(150)
    top = d.textbbox((0, 0), s["number"], font=f)[1]
    d.text((M, y - top), s["number"], font=f, fill=t["accent_text"])
    y += d.textbbox((0, 0), s["number"], font=f)[3] - top + 40 * S
    fl, ll, _h = L._fit(d, s["label"], (52, 48, 44), lambda p: _serif(p, "medium"), CW, 140 * S, 2, 1.08)
    y = L._draw_lines(d, ll, fl, M, y, t["ink"], 1.08) + 40 * S
    parts = s["parts"]
    n = sum(p["n"] for p in parts)
    shades = L.part_fills(L._readable(t["rule"], t["bg"], t["ink"], 1.7), t["ink"], t["accent"], len(parts))
    fk = _sans(34, "semi")
    more = (L.dot_key(d, parts, shades, fk, 0, None, draw=False) - 1) * 52 * S
    cols, cell = L.dot_grid(n, CW, BOTTOM - 130 * S - y - more, 118 * S)
    r = int(cell * 0.36)
    cols_fill = []
    for i, p in enumerate(parts):
        cols_fill += [shades[i]] * p["n"]
    for k, col in enumerate(cols_fill):
        cx, cy = M + (k % cols) * cell + cell // 2, y + (k // cols) * cell + cell // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    y += (-(-n // cols)) * cell + 34 * S
    L.dot_key(d, parts, shades, fk, y, t["ink"])
    _foot(d, t, num, total, s.get("source", ""))
    return img


def _ledger(s, t, num, total, exhibit=1, **kw):
    """Key numbers on the dark ground (the "Key Numbers" annual-report page): label left, the figure right, ruled."""
    img, d = _page(t, grain=False)
    _masthead(d, t, kw.get("name", ""))
    y = _kicker(d, t, f"Exhibit {exhibit:02d}", 210 * S)
    y = _headline(d, t, s["title"], y, (76, 70, 64))
    rows = s["rows"][:5]
    room = BOTTOM - 40 * S - y
    rh = min(240 * S, room // max(1, len(rows)))
    fl, fv, labels = L.fit_ledger(d, rows, lambda p: _sans(p, "semi"), range(min(128, int(rh / S * 0.62)), 40, -6), _serif, _mwidth, rh)
    for row, lb in zip(rows, labels):
        d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
        L._draw_lines(d, lb, fl, M, y + (rh - len(lb) * int(L._lh(d, fl) * 1.2)) // 2, t["body"], 1.2)
        vb = d.textbbox((0, 0), row["value"].replace("★", ""), font=fv)
        _mtext(d, (W - M - _mwidth(d, row["value"], fv) - vb[0], y + (rh - (vb[3] - vb[1])) // 2 - vb[1]), row["value"], fv, t["accent_text"])
        y += rh
    _foot(d, t, num, total, s.get("source", ""))
    return img


def _photo_box(img, d, t, pic, box, focus=(0.5, 0.4)):
    """A photo in its box: cropped to fill when its shape is close to the box's; shown whole over a blurred copy of
    itself when it isn't, or when it is an award, results card, certificate, press clip or screenshot, whose text runs to
    its edges (Maddiee's ET award card lost "GLAD U CAME" at the top)."""
    from PIL import ImageFilter, ImageOps
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    kind = pic.get("kind", "") if isinstance(pic, dict) else ""   # the media library's kind: award, results, campaign...
    pic = pic.get("image") or pic.get("path") if isinstance(pic, dict) else pic
    im = (pic if isinstance(pic, Image.Image) else Image.open(pic)).convert("RGB")
    whole_kind = kind in ("award", "results", "certificate", "press", "screenshot")   # text runs to their edges
    if not whole_kind and abs((im.width / im.height) / (bw / bh) - 1) <= 0.35:
        img.paste(ImageOps.fit(im, (bw, bh), Image.LANCZOS, centering=focus), (x0, y0))
    else:
        back = ImageOps.fit(im, (bw // 8, bh // 8), Image.BILINEAR).filter(ImageFilter.GaussianBlur(6)).resize((bw, bh))
        back = Image.blend(back, Image.new("RGB", (bw, bh), t["ink"]), 0.35)
        whole = ImageOps.contain(im, (bw, bh), Image.LANCZOS)
        back.paste(whole, ((bw - whole.width) // 2, (bh - whole.height) // 2))
        img.paste(back, (x0, y0))
    d.rectangle(box, outline=t["rule"], width=2 * S)


def _load(p, kind: str = ""):
    """A figure's photo: a work_media id (as the writer gives it), a path or an image; None when it can't be read."""
    if not isinstance(p, str) or not p.startswith("wm_"):
        return p
    try:
        import base64, io
        import db
        doc = db.work_media.find_one({"id": p}, {"_id": 0, "image": 1, "kind": 1})
        im = Image.open(io.BytesIO(base64.b64decode(doc["image"]))).convert("RGB")
        return {"image": im, "kind": doc.get("kind") or kind}
    except Exception:
        return None


def _figure(s, t, num, total, fig=1, **kw):
    """The author's own work pictures as a report figure: one or two photos, a "Fig." caption and the source.
    A line above them when the slide makes a point (the photos are the proof of it)."""
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = 200 * S
    if s.get("text"):
        f, ls, _h = _fit_bal(d, s["text"], (70, 64, 58), lambda p: _serif(p, "medium"), CW, 260 * S, 3, 1.08)
        y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.08) + 40 * S
    pics = [_load(p, k) for p, k in zip(s["photos"][:2], (s.get("kinds") or []) + [""] * 2)]
    pics = [p for p in pics if p]
    if not pics:
        return _line({"text": s.get("text") or s.get("caption", ""), "sub": ""}, t, num, total, **kw)
    fc, cl, _h = L._fit(d, f"Fig. {fig}. {s.get('caption', '')}".strip(), (30, 28), lambda p: _sans(p), CW, 120 * S, 2, 1.25)
    cap_h = L._lh(d, fc) * 2 + 40 * S
    bottom = BOTTOM - 30 * S - cap_h
    if len(pics) == 2:
        g = 24 * S
        w = (CW - g) // 2
        for i, p in enumerate(pics):
            _photo_box(img, d, t, p, (M + i * (w + g), y, M + i * (w + g) + w, bottom))
    else:
        _photo_box(img, d, t, pics[0], (M, y, W - M, bottom))
    L._draw_lines(d, cl, fc, M, bottom + 22 * S, t["muted"], 1.25)
    _foot(d, t, num, total, s.get("source", ""))
    return img


def _framework(s, t, num, total, **kw):
    if not L.acronym(s["items"], s["title"]):
        return _chips(s, t, num, total, **kw)
    img, d = _page(t)
    _masthead(d, t, kw.get("name", ""))
    y = _headline(d, t, s["title"], 210 * S, (76, 70, 64)) + 6 * S
    items = s["items"][:6]
    cols = 2 if len(items) > 3 else 1
    rows = -(-len(items) // cols)
    g = 40 * S
    cw = (CW - g * (cols - 1)) // cols
    rh = min(230 * S, (BOTTOM - 40 * S - y) // rows)
    fl, fw = _serif(min(150, int(rh / S * 0.7))), _sans(44 if cols == 2 else 50, "semi")
    for i, it in enumerate(items):
        x, yy = M + (i % cols) * (cw + g), y + (i // cols) * rh
        d.rectangle([x, yy, x + cw, yy + 2 * S], fill=t["rule"])
        letter = it.strip()[:1].upper()
        lb = d.textbbox((0, 0), letter, font=fl)
        d.text((x - lb[0], yy + (rh - (lb[3] - lb[1])) // 2 - lb[1]), letter, font=fl, fill=t["accent_text"])
        lx = x + max(lb[2] - lb[0], int(fl.size * 0.62)) + 26 * S
        # Fit a complete label alongside its initial, including multiword names.
        available = x + cw - lx
        for px in range(44 if cols == 2 else 50, 21, -2):
            fw = _sans(px,"semi")
            lines = C._wrap(d,it,fw,available)
            step = max(L._lh(d,fw), int(px*S*1.2))
            if len(lines)*step <= rh-10*S and all(d.textlength(t,font=fw)<=available for t in lines):
                break
        for j,line in enumerate(lines):
            d.text((lx,yy+(rh-len(lines)*step)//2+j*step),line,font=fw,fill=t["ink"])
    _foot(d, t, num, total)
    return img


_DRAW = {"line": _line, "big": _big, "bars": _bars, "steps": _steps, "chips": _chips, "compare": _compare, "check": _check,
         "dots": _dots, "ledger": _ledger, "figure": _figure, "framework": _framework}


def render(content: dict, t: dict, t_dark: dict, name: str, title: str, avatar, brand: bool = False) -> list:
    """The deck's slides as 1080 x 1350 images: cover on paper, exhibits numbered, the end line on the dark ground."""
    slides = content.get("lines_slides") or []
    title = (title or "").split("|")[0].strip()
    light, dark = _palette(t, t_dark, brand)
    total, out, exhibit, fig = len(slides), [], 0, 0
    for i, s in enumerate(slides, 1):
        k = s["kind"]
        if k == "cover":
            img = _cover(s, light, name, title, avatar, total)
        elif k == "end":
            img = _cover(s, dark, name, title, avatar, total, end=True)
        elif k == "figure":
            fig += 1
            img = _figure(s, light, i, total, fig=fig, name=name)
        else:
            if k in ("big", "bars", "dots", "ledger"):
                exhibit += 1
            img = _DRAW[k](s, dark if k == "ledger" else light, i, total, exhibit=exhibit, name=name)
        out.append(img.resize((C.SLIDE_W, C.SLIDE_H), Image.LANCZOS) if S != 1 else img)
    return out
