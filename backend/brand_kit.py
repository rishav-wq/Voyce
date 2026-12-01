"""The self-serve brand kit (2 Dec 2026, growth plan phase 3; visual-tools REPORT §8): the person sets their own
colour, background, font, logo and website in Settings, with a live preview card, instead of asking the team.

Why: every competitor with visuals has one (MagicPost, Postiv, Taplio, Supergrow, ContentIn, PostNitro, aiCarousels,
Contentdrips), and a consistent look is what the leading feeds share. Low engagement impact, high for scale: kits were
set by hand per profile.

One main colour is enough: the light, dark and tinted looks the cards and carousels use (carousel._brand_looks,
editorial._looks) are derived from it, readable by construction. A kit the team set by hand (no "self_serve") is
replaced only when the person confirms it.
"""
import base64
import io

import db

FONTS = {"": "Voyce default (Inter)", "poppins": "Poppins", "instrument sans": "Instrument Sans", "montserrat": "Montserrat"}
PAPERS = {"white": (255, 255, 255), "warm": (247, 246, 242), "cool": (244, 246, 249)}
INK, BODY, MUTED, WHITE, BLACK = (21, 25, 33), (52, 58, 70), (108, 114, 126), (255, 255, 255), (0, 0, 0)
LOGO_MAX_BYTES = 2 * 1024 * 1024


def _rgb(hx: str):
    hx = str(hx or "").strip().lstrip("#")
    if len(hx) == 3:
        hx = "".join(c * 2 for c in hx)
    if len(hx) != 6:
        return None
    try:
        return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _hex(c) -> str:
    return "#{:02X}{:02X}{:02X}".format(*[max(0, min(255, int(round(v)))) for v in c])


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def _lum(c) -> float:
    def ch(v):
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _readable_on(colour, bg, toward, need: float = 4.5):
    """colour, moved toward `toward` until it reads on bg (WCAG 4.5:1 for text)."""
    c = colour
    for t in (0, 0.15, 0.3, 0.45, 0.6, 0.75, 0.9):
        c = _mix(colour, toward, t)
        if _contrast(c, bg) >= need:
            return c
    return c


def looks_from(accent: str, paper: str = "warm") -> list:
    """The light, dark and tinted looks for one main colour. ValueError when the colour can't carry them."""
    a = _rgb(accent)
    if not a:
        raise ValueError("Pick a colour, or type it as a hex code like #1F4E79.")
    if _lum(a) > 0.8:
        raise ValueError("That colour is too light to read on a card. Pick a deeper shade of it.")
    bg = PAPERS.get(paper, PAPERS["warm"])
    light = {"name": "Light", "bg": bg, "ink": INK, "body": BODY, "muted": MUTED, "rule": _mix(bg, INK, 0.12),
             "accent": _readable_on(a, bg, INK, 3.0), "marker": _mix(a, WHITE, 0.75), "on_marker": INK, "mark": "text"}
    dark_bg = a if _lum(a) < 0.06 else _mix(a, BLACK, 0.72 if _lum(a) > 0.2 else 0.5)
    dark = {"name": "Dark", "bg": dark_bg, "ink": WHITE, "body": (222, 228, 234), "muted": (170, 180, 192),
            "rule": _mix(dark_bg, WHITE, 0.16), "accent": _readable_on(a, dark_bg, WHITE, 3.0), "marker": a,
            "on_marker": WHITE if _lum(a) < 0.4 else INK, "mark": "text"}
    tint_bg = _mix(a, WHITE, 0.84)
    tint = {"name": "Tint", "bg": tint_bg, "ink": INK, "body": BODY, "muted": (90, 98, 110), "rule": _mix(a, WHITE, 0.6),
            "accent": _readable_on(a, tint_bg, INK, 3.0), "marker": a, "on_marker": WHITE if _lum(a) < 0.4 else INK,
            "mark": "text"}
    return [{k: (_hex(v) if isinstance(v, tuple) else v) for k, v in look.items()} for look in (light, dark, tint)]


def logo_png(b64: str) -> str:
    """An uploaded logo as a PNG (transparency kept), at most 600x200, base64. ValueError when it isn't a picture."""
    from PIL import Image
    raw = base64.b64decode(str(b64 or "").split(",")[-1] or b"")
    if not raw:
        raise ValueError("Choose a logo file first.")
    if len(raw) > LOGO_MAX_BYTES:
        raise ValueError("That logo file is too big: use one under 2 MB.")
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        raise ValueError("That file isn't a picture we can read. Use a PNG or JPG.")
    im.thumbnail((600, 200))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def current(company: dict) -> dict:
    """What the Settings panel starts from."""
    kit = company.get("brand_kit") if isinstance(company.get("brand_kit"), dict) else {}
    looks = kit.get("looks") or []
    first = looks[0] if looks and isinstance(looks[0], dict) else {}
    accent = kit.get("accent") or first.get("accent") or company.get("brand_color") or "#1F4E79"
    return {"accent": accent, "paper": kit.get("paper") or "warm", "font": kit.get("font") or "",
            "site": kit.get("site") or "", "has_logo": bool((kit.get("logo") or {}).get("light")),
            "self_serve": bool(kit.get("self_serve")), "hand_set": bool(looks) and not kit.get("self_serve"),
            "fonts": FONTS, "papers": list(PAPERS)}


def build(company: dict, accent: str, paper: str, font: str, site: str, logo_b64: str = "", remove_logo: bool = False) -> dict:
    """The kit these choices make (not saved). The logo: a new upload, else the one already held, unless removed."""
    font = font if font in FONTS else ""
    site = " ".join(str(site or "").split())[:40]
    kit = {"self_serve": True, "accent": _hex(_rgb(accent) or (31, 78, 121)), "paper": paper if paper in PAPERS else "warm",
           "font": font, "site": site, "looks": looks_from(accent, paper)}
    old = company.get("brand_kit") if isinstance(company.get("brand_kit"), dict) else {}
    if logo_b64:
        kit["logo"] = {"light": logo_png(logo_b64)}
    elif not remove_logo and isinstance(old.get("logo"), dict) and old["logo"].get("light"):
        kit["logo"] = {"light": old["logo"]["light"], **({"dark": old["logo"]["dark"]} if old["logo"].get("dark") else {})}
    return kit


def save(company: dict, kit: dict) -> None:
    db.companies.update_one({"id": company["id"]}, {"$set": {"brand_kit": kit, "brand_color": kit["accent"]}})


def reset(company: dict) -> None:
    db.companies.update_one({"id": company["id"]}, {"$unset": {"brand_kit": "", "brand_color": ""}})


def preview_png(company: dict, kit: dict, author: dict | None = None) -> bytes:
    """A sample card in these colours: the quote card the daily pictures use most."""
    import editorial
    sample = {**company, "brand_kit": kit, "brand_color": kit["accent"]}
    img, _ = editorial.render({"post_shape": "claim", "card_headline": "This is how your line looks, in your colours.",
                               "card_emphasis": "your colours"}, sample, author=author, layout="quote")
    buf = io.BytesIO()
    img.resize((540, 675)).save(buf, format="PNG")
    return buf.getvalue()
