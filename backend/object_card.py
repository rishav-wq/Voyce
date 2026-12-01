"""Quote on a real object (2 Dec 2026, growth plan phase 3): the author's exact line set by our code on a photo of a
blank book page, typewriter paper, whiteboard, poster, notebook or sticky note.

Why: in the 2 Dec 2026 competitor-visuals study (2,468 posts from 25 creators, each against the author's own median)
a lived line on a real-looking object was among the strongest pictures: Alec Rickard 1.6x over 24 posts with hits at
51.8x and 32.1x, Stephanie Hills' typewriter quote 31.9x. MagicPost and Postiv draw these with an image model, which
misspells and carries an AI badge. Here the plates (backend/plates/*.jpg) were made once with no text in them, and
the words are set in code with perspective: exact spelling, no per-post AI cost.

The line must be a strong, lived one (a reframe, something said, a hard-won rule): a weak line on a card loses
(text on a plain background -26% in MagicPost's 88,550-post study).
"""
import io
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
W, H = 1080, 1350

# quad: the text area's corners on the 1080x1350 plate (top-left, top-right, bottom-right, bottom-left). No size
# below 42: at phone width (about a third of 1080) that is the smallest type that still reads, so a line too long
# for a small object goes on a bigger one.
PLATES = {
    "book_hand":       {"quad": [(320, 335), (840, 335), (840, 860), (320, 860)], "font": "CrimsonText-Regular.ttf",
                        "ink": (43, 38, 32), "align": "left", "sizes": (64, 58, 52, 47, 42)},
    "book_desk":       {"quad": [(592, 505), (928, 498), (962, 958), (592, 965)], "font": "CrimsonText-Regular.ttf",
                        "ink": (43, 38, 32), "align": "left", "sizes": (52, 47, 42)},
    "typewriter":      {"quad": [(330, 290), (845, 290), (845, 685), (330, 685)], "font": "CourierPrime-Regular.ttf",
                        "ink": (34, 32, 30), "align": "left", "sizes": (58, 52, 47, 42)},
    "whiteboard":      {"quad": [(295, 240), (875, 240), (875, 1010), (295, 1010)], "font": "Kalam-Bold.ttf",
                        "ink": (24, 52, 110), "align": "center", "sizes": (84, 76, 68, 61, 55, 50)},
    "whiteboard_room": {"quad": [(275, 365), (885, 340), (885, 790), (275, 800)], "font": "Kalam-Bold.ttf",
                        "ink": (28, 30, 34), "align": "center", "sizes": (72, 64, 57, 51, 46, 42)},
    "poster_wall":     {"quad": [(285, 300), (825, 300), (825, 1070), (285, 1070)], "font": "Inter-Bold.ttf",
                        "ink": (20, 20, 22), "align": "left", "sizes": (78, 70, 63, 56, 50, 45)},
    "notebook":        {"quad": [(372, 380), (878, 380), (878, 1090), (372, 1090)], "font": "Caveat-Variable.ttf",
                        "ink": (30, 52, 120), "align": "left", "sizes": (80, 72, 65, 58, 52, 47)},
    "sticky_note":     {"quad": [(472, 388), (852, 383), (872, 760), (505, 818)], "font": "Kalam-Regular.ttf",
                        "ink": (36, 34, 30), "align": "center", "sizes": (64, 57, 51, 46, 42)},
}
# the turn order keeps two of the same kind of object apart (the two books, the two whiteboards)
ORDER = ("book_hand", "whiteboard", "typewriter", "poster_wall", "book_desk", "notebook", "whiteboard_room", "sticky_note")


def kind(plate: str) -> str:
    """book, whiteboard, typewriter, poster, notebook or sticky."""
    return plate.split("_")[0]


def _coeffs(src: list, dst: list) -> list:
    """Coefficients for Image.transform(PERSPECTIVE): maps each output point in dst to the input point in src."""
    m = []
    for (x, y), (u, v) in zip(dst, src):
        m.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        m.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    n = 8   # Gauss-Jordan with partial pivoting on the 8x9 augmented matrix (no numpy on the server)
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        piv = m[c][c]
        m[c] = [v / piv for v in m[c]]
        for r in range(n):
            if r != c and m[r][c]:
                k = m[r][c]
                m[r] = [a - k * b for a, b in zip(m[r], m[c])]
    return [m[r][n] for r in range(n)]


def _wrap(draw, text: str, font, max_w: int) -> list:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _balanced(draw, text: str, font, max_w: int) -> list:
    """The same number of lines as a plain wrap, but as even as they can be: no word left alone on the last line."""
    lines = _wrap(draw, text, font, max_w)
    if len(lines) < 2:
        return lines
    lo, hi = max_w // 3, max_w
    while lo < hi:   # the narrowest width that still needs no more lines
        mid = (lo + hi) // 2
        if len(_wrap(draw, text, font, mid)) <= len(lines):
            hi = mid
        else:
            lo = mid + 1
    return _wrap(draw, text, font, hi)


S = 2   # draw at twice the size, then warp down: cleaner edges


def _box(plate: str) -> tuple:
    quad = PLATES[plate]["quad"]
    qw = int(max(quad[1][0] - quad[0][0], quad[2][0] - quad[3][0]))
    qh = int(max(quad[3][1] - quad[0][1], quad[2][1] - quad[1][1]))
    return qw * S, qh * S


def _layout(text: str, plate: str, author: str):
    """The font, lines and spacing for the text on this plate, or None when it doesn't fit at the smallest size."""
    spec = PLATES[plate]
    cw, ch = _box(plate)
    d = ImageDraw.Draw(Image.new("L", (8, 8)))
    a = f"— {author}" if author else ""
    fits = []   # every size that fits, largest first
    for px in spec["sizes"]:
        f = ImageFont.truetype(os.path.join(FONTS, spec["font"]), px * S)
        fa = ImageFont.truetype(os.path.join(FONTS, spec["font"]), int(px * S * 0.62))
        lines = _balanced(d, text, f, cw)
        lh = int(px * S * 1.28)
        total = lh * len(lines) + (int(lh * 1.1) if a else 0)
        widest = max([d.textlength(l, font=f) for l in lines] + [d.textlength(a, font=fa) if a else 0])
        if total <= ch and widest <= cw:
            fits.append((f, fa, lines, lh, total))
            if len(lines) < 2 or len(lines[-1].split()) > 1 or len(fits) == 3:
                break
    if not fits:
        return None
    # the largest size that doesn't leave one word alone on the last line, else the largest that fits
    return next((x for x in fits if len(x[2]) < 2 or len(x[2][-1].split()) > 1), fits[0])


def fits(line: str, plate: str, author: str = "") -> bool:
    text = " ".join((line or "").split())
    return bool(text) and plate in PLATES and _layout(text, plate, author) is not None


def render(line: str, plate: str, author: str = "") -> Image.Image:
    """The line on the plate, 1080x1350 RGB. author adds a small "— Name" under it.
    ValueError when the line is empty or too long for this object (choose() picks one it fits on)."""
    spec = PLATES[plate]
    text = " ".join((line or "").split())
    lay = _layout(text, plate, author) if text else None
    if not lay:
        raise ValueError("The line is empty or too long for this object.")
    f, fa, lines, lh, total = lay
    cw, ch = _box(plate)
    base = Image.open(os.path.join(HERE, "plates", f"{plate}.jpg")).convert("RGB").resize((W, H))
    canvas = Image.new("L", (cw, ch), 0)
    d = ImageDraw.Draw(canvas)
    y = (ch - total) // 2
    block = max(d.textlength(l, font=f) for l in lines)
    left = int((cw - block) // 2)   # a left-aligned block still sits in the middle of the page
    for l in lines:
        tw = d.textlength(l, font=f)
        x = (cw - tw) // 2 if spec["align"] == "center" else left
        d.text((x, y), l, font=f, fill=255)
        y += lh
    if author:
        a = f"— {author}"
        tw = d.textlength(a, font=fa)
        x = (cw - tw) // 2 if spec["align"] == "center" else left
        d.text((x, y + int(lh * 0.25)), a, font=fa, fill=230)
    rect = [(0, 0), (cw, 0), (cw, ch), (0, ch)]
    mask = canvas.transform((W, H), Image.PERSPECTIVE, _coeffs(rect, spec["quad"]), Image.BICUBIC)
    mask = mask.filter(ImageFilter.GaussianBlur(0.6)).point(lambda v: int(v * 0.93))
    ink = Image.new("RGB", (W, H), spec["ink"])
    return Image.composite(ink, base, mask)


def png(line: str, plate: str, author: str = "") -> bytes:
    buf = io.BytesIO()
    render(line, plate, author).save(buf, format="PNG")
    return buf.getvalue()


def choose(line: str, author: str = "", last: str = "", seed: int = 0) -> str:
    """The next object in turn that the line fits on, never the same kind as the last one; "" when it fits on none."""
    start = (ORDER.index(last) + 1 + seed) % len(ORDER) if last in ORDER else seed % len(ORDER)
    for k in range(len(ORDER)):
        p = ORDER[(start + k) % len(ORDER)]
        if kind(p) != kind(last or "-") and fits(line, p, author):
            return p
    return ""
