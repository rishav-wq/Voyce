"""Single-image posts in "The Report" family (deck_report.py), for profiles with carousel_look == "report".

18 Dec 2026 (Desktop/voyce-samples/single-image-looks-2026-12-18/REPORT.md): the picture KIND moves results (MagicPost,
88,550 posts within creator: real before/after +76%, proof screenshot +61%, group photo +31%, tip sheet +14% over the
text card it replaces; quote card -26%, question card and poster -28%). The first format built here is the tip sheet,
"Field guide": an advice post's own points as ruled, numbered rows under a promise headline, on the Report's paper,
so a post's picture and its carousel read as one publication. It replaces the editorial list layout for these profiles
(editorial.render); everyone else keeps that layout.
"""
import re

from PIL import Image

import carousel as C
import deck_lines as L
import deck_report as R

S, W, H, M, CW = R.S, R.W, R.H, R.M, R.CW
FOOT = H - 132 * S
_SPLIT = re.compile(r"\s*(?::|\s[-\u2013\u2014]\s)\s*")


def _palettes(company: dict | None) -> tuple[dict, dict]:
    kit = C._brand_kit_theme(company, (company or {}).get("carousel_theme", ""))
    t = kit or C._ed_theme(C._carousel_theme_for(company, ""), C._brand_accent(company))
    return R._palette(t, C._ed_contrast(t), bool(kit))


def _point(item: str) -> tuple[str, str]:
    """A point as (label, one line): "Label: the line" or "Label - the line" split; otherwise the whole as the label."""
    parts = _SPLIT.split(item, maxsplit=1)
    if len(parts) == 2 and 1 <= len(parts[0].split()) <= 7 and parts[1].strip():
        return parts[0].strip(), parts[1].strip()
    return item.strip(), ""


def tipsheet(content: dict, company: dict | None, author: dict | None = None, avatar=None) -> Image.Image | None:
    """The post's own points as a field guide: kicker, promise headline, an optional evidence line, ruled numbered rows,
    and the post's key line in a dark band when there is room. None when the post has fewer than three points."""
    import editorial as E
    items = E._items(content)
    if len(items) < 3:
        return None
    light, dark = _palettes(company)
    t = light
    name = (company or {}).get("name", "")
    title = E._rs(E._smart(content.get("dg_title") or content.get("nb_title") or "") or E._headline(content))
    # the line under the title says where the points come from ("From 40 plant teams, 2024-26"): the writer's subtext
    # or its diagram line only, never the post's key line, which goes in the band (it printed twice otherwise)
    dek = next((E._smart(" ".join(str(content.get(k) or "").split())) for k in ("card_subtext", "dg_line")
                if str(content.get(k) or "").strip()), "")
    dek = dek if dek and dek != title and len(dek.split()) <= 18 else ""
    band = E._smart(" ".join(str(content.get("key_line") or "").split()))
    band = band if band and band not in (title, dek) and 4 <= len(band.split()) <= 14 else ""
    points = [_point(x) for x in items[:6]]
    col = 104 * S

    def plan(d, tsizes, with_dek, with_band, lpx, dpx):
        """(fits, parts) for one arrangement: the title, the dek and band if kept, and every point at these sizes."""
        y = 172 * S + L._lh(d, R._sans(30, "bold")) + 28 * S
        f, ls, _h = R._fit_bal(d, title, tsizes, lambda p: R._serif(p), CW, 260 * S, 3, 1.06)
        y += len(ls) * int(L._lh(d, f) * 1.06) + 18 * S
        fd = R._sans(34)
        dl = C._wrap(d, dek, fd, CW)[:2] if with_dek and dek else []
        y += len(dl) * int(L._lh(d, fd) * 1.25) + (26 * S if dl else 0) + 14 * S
        band_h = 118 * S if with_band and band else 0
        room = FOOT - 30 * S - y - (band_h + 30 * S if band_h else 0)
        fl, fdt = R._sans(lpx, "semi"), R._sans(dpx)
        rows = []
        for lab, det in points:
            ll = C._wrap(d, lab, fl, CW - col)[:2]
            dtl = C._wrap(d, det, fdt, CW - col)[:2] if det else []
            rows.append((ll, dtl, 24 * S + len(ll) * int(L._lh(d, fl) * 1.14) + len(dtl) * int(L._lh(d, fdt) * 1.2) + 22 * S))
        return sum(r[2] for r in rows) <= room, (f, ls, fd, dl, band_h, fl, fdt, rows)

    img, d = R._page(t)
    # every point first: drop the band, then the dek, then step the type down to the 34/30 px floor; only past that
    # does the last point wait for the post (never fewer than three)
    tries = [(ts, dk, bd, lp, dp) for lp, dp in ((42, 36), (40, 34), (38, 32), (36, 30), (34, 30))
             for ts, dk, bd in (((80, 74, 68), True, True), ((72, 66, 60), True, True), ((72, 66, 60), True, False),
                                ((66, 60, 56), False, False))]
    for ts, dk, bd, lp, dp in tries:
        ok, parts = plan(d, ts, dk, bd, lp, dp)
        if ok:
            break
    f, ls, fd, dl, band_h, fl, fdt, rows = parts
    while not ok and len(rows) > 3:
        rows.pop()
        ok = True
    R._masthead(d, t, name)
    y = R._kicker(d, t, "Field guide", 172 * S)
    y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.06) + 18 * S
    if dl:
        y = L._draw_lines(d, dl, fd, M, y, t["muted"], 1.25) + 26 * S
    y += 14 * S
    fnum = R._serif(58)
    for i, (ll, dtl, rh) in enumerate(rows):
        d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
        lab = f"{i + 1:02d}"
        nb = d.textbbox((0, 0), lab, font=fnum)
        d.text((M - nb[0], y + 22 * S - nb[1] + 2 * S), lab, font=fnum, fill=t["accent_text"])
        ty = L._draw_lines(d, ll, fl, M + col, y + 24 * S, t["ink"], 1.14)
        L._draw_lines(d, dtl, fdt, M + col, ty + 2 * S, t["muted"], 1.2)
        y += rh
    d.rectangle([M, y, W - M, y + 2 * S], fill=t["rule"])
    if band_h:
        by = FOOT - 30 * S - band_h
        d.rectangle([M, by, W - M, by + band_h], fill=dark["bg"])
        fb, bl, _h = L._fit(d, band, (40, 36, 32), lambda p: R._sans(p, "semi"), CW - 64 * S, band_h - 30 * S, 2, 1.18)
        th = len(bl) * int(L._lh(d, fb) * 1.18)
        L._draw_lines(d, bl, fb, M + 32 * S, by + (band_h - th) // 2, dark["accent_text"], 1.18)
    d.rectangle([M, FOOT, W - M, FOOT + 2 * S], fill=t["rule"])
    who = ((company or {}).get("designation") or "").split("|")[0].strip()
    if who:
        fo = R._sans(30)
        d.text((M, FOOT + 30 * S), C._fit_one_line(d, who, fo, CW), font=fo, fill=t["muted"])
    return img   # at the drawing scale: editorial._done brings it to 1080 x 1350
