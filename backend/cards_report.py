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
    dek = dek if dek and re.sub(r"[^a-z0-9]", "", dek.lower()) != re.sub(r"[^a-z0-9]", "", title.lower()) \
        and len(dek.split()) <= 18 else ""
    band = E._smart(" ".join(str(content.get("key_line") or "").split()))
    same = lambda a, b: re.sub(r"[^a-z0-9]", "", (a or "").lower()) == re.sub(r"[^a-z0-9]", "", (b or "").lower())
    band = band if band and not same(band, title) and not same(band, dek) and 4 <= len(band.split()) <= 14 else ""
    points = [_point(x) for x in items[:6]]
    col = 104 * S

    fitted = {}   # the title at one set of sizes doesn't change with the points: fitting it again took most of the time

    def plan(d, tsizes, with_dek, with_band, lpx, dpx):
        """(fits, parts) for one arrangement: the title, the dek and band if kept, and every point at these sizes."""
        y = 172 * S + L._lh(d, R._sans(30, "bold")) + 28 * S
        if tsizes not in fitted:
            fitted[tsizes] = R._fit_bal(d, title, tsizes, lambda p: R._serif(p), CW, 260 * S, 3, 1.06)
        f, ls, _h = fitted[tsizes]
        y += len(ls) * int(L._lh(d, f) * 1.06) + 18 * S
        fd = R._sans(34)
        dl = L.rows(d, dek, fd, CW) if with_dek and dek else []
        y += len(dl) * int(L._lh(d, fd) * 1.25) + (26 * S if dl else 0) + 14 * S
        band_h = 118 * S if with_band and band else 0
        room = FOOT - 30 * S - y - (band_h + 30 * S if band_h else 0)
        fl, fdt = R._sans(lpx, "semi"), R._sans(dpx)
        rows = []
        for lab, det in points:
            ll = L.rows(d, lab, fl, CW - col)
            dtl = L.rows(d, det, fdt, CW - col) if det else []
            rows.append((ll, dtl, 24 * S + len(ll) * int(L._lh(d, fl) * 1.14) + len(dtl) * int(L._lh(d, fdt) * 1.2) + 22 * S))
        ok = sum(r[2] for r in rows) <= room and all(len(r[0]) <= 2 and len(r[1]) <= 2 for r in rows)
        return ok, (f, ls, fd, dl, band_h, fl, fdt, rows, room)

    img, d = R._page(t)
    # every point first: drop the band, then the dek, then step the type down to the 34/30 px floor; only past that
    # does the last point wait for the post (never fewer than three)
    ok, parts = False, None
    for lp, dp in ((54, 42), (48, 39), (42, 36), (40, 34), (38, 32), (36, 30), (34, 30)):
        barest = plan(d, (66, 60, 56), False, False, lp, dp)
        parts = barest[1]
        if not barest[0]:
            continue   # the points don't fit at this size even alone
        for ts, dk, bd in (((80, 74, 68), True, True), ((72, 66, 60), True, True), ((72, 66, 60), True, False)):
            ok, parts = plan(d, ts, dk, bd, lp, dp)
            if ok:
                break
        else:
            ok, parts = barest
        break
    if not ok:   # the lines under the points go before a point does: a six-step post drew five steps (28 Dec 2026)
        if sum(len(lab.split()) for lab, _ in points) < 3 * len(points):
            return None   # "Step one, Step two" says nothing without its line
        points = [(lab, "") for lab, _ in points]
        for lp in (48, 42, 38, 34):
            ok, parts = plan(d, (66, 60, 56), False, False, lp, 30)
            if ok:
                break
        if not ok and sum(r[2] for r in parts[7]) > parts[8]:
            return None   # another format, never a guide with a step missing
    f, ls, fd, dl, band_h, fl, fdt, rows, room = parts
    while len(rows) > 3 and sum(r[2] for r in rows) > room:
        rows.pop()
    more = L._spread(sum(r[2] for r in rows), room, len(rows), 90 * S)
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
        d.text((M - nb[0], y + 22 * S - nb[1] + 2 * S + more // 2), lab, font=fnum, fill=t["accent_text"])
        ty = L._draw_lines(d, ll, fl, M + col, y + 24 * S + more // 2, t["ink"], 1.14)
        L._draw_lines(d, dtl, fdt, M + col, ty + 2 * S, t["muted"], 1.2)
        y += rh + more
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


def _frame_tag(d, t: dict, x: int, y: int, label: str):
    """A frame number on a paper chip in a photo's corner (the contact sheet's numbers)."""
    f = R._sans(30, "bold")
    w = int(d.textlength(label, font=f)) + 28 * S
    h = L._lh(d, f) + 20 * S
    d.rectangle([x, y, x + w, y + h], fill=t["bg"], outline=t["ink"], width=2 * S)
    d.text((x + 14 * S, y + 10 * S), label, font=f, fill=t["ink"])


def _pencil(d, box, seed: int = 0):
    """The editor's red grease-pencil box round the frame that proves it (Magnum contact sheets): four slightly
    overshooting, slightly tilted strokes. Deterministic: the same picture always gets the same marks."""
    x0, y0, x1, y1 = box
    j = lambda k: ((seed * 31 + k * 17) % 13 - 6) * S
    w = 7 * S
    for a, b in (((x0 - 14 * S, y0 + j(1)), (x1 + 16 * S, y0 + j(2))), ((x1 + j(3), y0 - 16 * S), (x1 + j(4), y1 + 12 * S)),
                 ((x1 + 12 * S, y1 + j(5)), (x0 - 16 * S, y1 + j(6))), ((x0 + j(7), y1 + 14 * S), (x0 + j(8), y0 - 12 * S))):
        d.line([a, b], fill=R.RED_PEN, width=w)


def _caption_bit(note: str) -> str:
    bit = re.split(r"[.;,:(]", note or "", maxsplit=1)[0].strip()
    words = bit.split()
    if len(words) <= 7:
        return bit
    words = words[:7]   # a long note ends before its last "in the ...", never on it ("projected in the")
    joints = {"in", "at", "on", "of", "for", "with", "from", "by", "during", "after", "before", "to", "and", "near", "outside"}
    stop = max((i for i, w in enumerate(words) if w.lower() in joints and i >= 2), default=len(words))
    return " ".join(words[:stop])


def _captions(pics: list, post_text: str) -> list:
    """Short register captions, one per picture, written from each picture's own note (the library's notes read like
    alt text: "Domino's logo over pizza image"); the cleaned notes when the writer is unavailable."""
    plain = [_caption_bit(doc.get("note", "")) for _, doc in pics]
    try:
        from llm import generate_json, CLAUDE_CHECK_MODEL
        notes = "\n".join(f"{i + 1}. {doc.get('kind', '')}, {', '.join(doc.get('tags') or [])}: {doc.get('note', '')}"
                          for i, (_, doc) in enumerate(pics))
        out = generate_json(
            f"The post:\n{(post_text or '')[:1200]}\n\nThe photos, with the library's note on each:\n{notes}\n\n"
            'Return {"captions": ["..."]}: one caption per photo, in order, 2 to 6 words, like a report\'s picture '
            "register (\"The results card\", \"ET Brand Disruption trophy\", \"A creator in a Domino's store\"). Only "
            "what that photo's own note says: never a name, place, date, number or campaign the note doesn't give. "
            "No full stop.", max_tokens=300, temperature=0.2, model=CLAUDE_CHECK_MODEL)
        caps = [" ".join(str(c).split()[:7]).rstrip(".") for c in (out or {}).get("captions") or []]
        if len(caps) == len(pics) and all(caps):
            return caps
    except Exception:
        pass
    return plain


def collage(docs: list, company: dict | None, post_text: str = "") -> Image.Image | None:
    """3 or 4 of the author's own work pictures as one "image register" (+31% for a real group photo in MagicPost,
    +41% on event posts): numbered frames, the proof frame circled in red pencil, captions keyed to the numbers.
    1080 x 1350, or None with fewer than three pictures."""
    import base64, io
    pics = []
    for doc in docs[:4]:
        try:
            pics.append((Image.open(io.BytesIO(base64.b64decode(doc["image"]))).convert("RGB"), doc))
        except Exception:
            continue
    if len(pics) < 3:
        return None
    light, _dark = _palettes(company)
    t = light
    name = (company or {}).get("name", "")
    img, d = R._page(t)
    R._masthead(d, t, name)
    kinds = {doc.get("kind", "") for _, doc in pics}
    tag = next((x for _, doc in pics for x in (doc.get("tags") or []) if x), "")
    kick = ("team" if kinds == {"team"} else next(iter(kinds)) if len(kinds) == 1 else "work") + (f" · {tag}" if tag and kinds != {"team"} else "")
    y = R._kicker(d, t, kick, 172 * S)
    first = next((l.strip() for l in (post_text or "").splitlines() if l.strip()), "")
    first = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0].strip()
    if first and len(first.split()) <= 12:
        f, ls, _h = R._fit_bal(d, first, (64, 58, 54), lambda p: R._serif(p), CW, 150 * S, 2, 1.06)
        y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.06) + 10 * S
    y += 24 * S
    caps = [f"{i + 1:02d} {c}." for i, c in enumerate(_captions(pics, post_text))]
    fc, cap_lines, _h = L._fit(d, " ".join(caps), (30, 28), lambda p: R._sans(p), CW, 200 * S, 3, 1.25)
    cap_h = len(cap_lines) * int(L._lh(d, fc) * 1.25)
    bottom = FOOT - 34 * S - cap_h - 30 * S
    g = 24 * S
    if len(pics) == 3:   # a lead frame, then two
        lead_h = int((bottom - y - g) * 0.56)
        half = (CW - g) // 2
        boxes = [(M, y, W - M, y + lead_h), (M, y + lead_h + g, M + half, bottom), (M + half + g, y + lead_h + g, W - M, bottom)]
    else:                # two by two
        half_w, half_h = (CW - g) // 2, (bottom - y - g) // 2
        boxes = [(M + c * (half_w + g), y + r * (half_h + g), M + c * (half_w + g) + half_w, y + r * (half_h + g) + half_h)
                 for r in (0, 1) for c in (0, 1)]
    proof = next((i for i, (_, doc) in enumerate(pics) if doc.get("kind") in ("results", "award")), None)
    for i, ((im, doc), box) in enumerate(zip(pics, boxes)):
        R._photo_box(img, d, t, {"image": im, "kind": doc.get("kind", "")}, box)
        _frame_tag(d, t, box[0] + 16 * S, box[1] + 16 * S, f"{i + 1:02d}")
    if proof is not None:
        _pencil(d, boxes[proof], seed=proof + 3)
    L._draw_lines(d, cap_lines, fc, M, bottom + 30 * S, t["muted"], 1.25)
    d.rectangle([M, FOOT, W - M, FOOT + 2 * S], fill=t["rule"])
    fo = R._sans(30)
    d.text((M, FOOT + 30 * S), C._fit_one_line(d, f"Photos: {name}, from their own work", fo, CW), font=fo, fill=t["muted"])
    return img.resize((C.IMG_POST_W, C.IMG_POST_H), Image.LANCZOS) if S != 1 else img


def _mount(img, pic, box, t: dict):
    """The screenshot hung as evidence: shown whole (never cropped or redrawn) on a white mat with a 2 px keyline and
    a soft shadow, centred in box. Returns the mat's box."""
    from PIL import ImageFilter, ImageOps
    x0, y0, x1, y1 = box
    pad = 28 * S
    fit = ImageOps.contain(pic, (x1 - x0 - 2 * pad, y1 - y0 - 2 * pad), Image.LANCZOS)
    mw, mh = fit.width + 2 * pad, fit.height + 2 * pad
    mx, my = x0 + (x1 - x0 - mw) // 2, y0
    shadow = Image.new("L", img.size, 0)
    from PIL import ImageDraw as _D
    _D.Draw(shadow).rectangle([mx + 12 * S, my + 12 * S, mx + mw + 12 * S, my + mh + 12 * S], fill=int(255 * 0.22))
    shadow = shadow.filter(ImageFilter.GaussianBlur(24 * S))
    img.paste(Image.new("RGB", img.size, (0, 0, 0)), (0, 0), shadow)
    d = _D.Draw(img)
    d.rectangle([mx, my, mx + mw, my + mh], fill=(255, 255, 255), outline=t["ink"], width=2 * S)
    img.paste(fit, (mx + pad, my + pad))
    return (mx, my, mx + mw, my + mh)


def _label(d, t: dict, x: int, y: int, w: int, title: str, lines: list, note: str = "", key: str = "", draw: bool = True) -> int:
    """The museum label: a white card, a bold title, the line that matters, credit lines, the permission note."""
    pad = 28 * S
    fl, fn = R._sans(32), R._sans(28)
    ft, tl, _h = L._fit(d, title, (36, 34, 32), lambda p: R._sans(p, "bold"), w - 2 * pad, H, 3)
    fk, kl, _h = L._fit(d, f"\u201c{key}\u201d" if key else "", (36, 34, 32), lambda p: R._serif(p, "medium"), w - 2 * pad, H, 4)
    ll = [x for ln in lines if ln for x in C._wrap(d, ln, fl, w - 2 * pad)]
    nl = C._wrap(d, note, fn, w - 2 * pad) if note else []
    h = (pad + len(tl) * int(L._lh(d, ft) * 1.2) + (14 * S + len(kl) * int(L._lh(d, fk) * 1.2) if kl else 0)
         + 12 * S + len(ll) * int(L._lh(d, fl) * 1.25) + (10 * S + len(nl) * int(L._lh(d, fn) * 1.25) if nl else 0) + pad)
    if not draw:   # its height, so the picture can leave it room
        return h
    d.rectangle([x, y, x + w, y + h], fill=(255, 255, 255), outline=t["rule"], width=2 * S)
    yy = L._draw_lines(d, tl, ft, x + pad, y + pad, t["ink"], 1.2)
    if kl:
        yy = L._draw_lines(d, kl, fk, x + pad, yy + 14 * S, t["accent_text"], 1.2)
    yy = L._draw_lines(d, ll, fl, x + pad, yy + 12 * S, t["body"], 1.25)
    if nl:
        L._draw_lines(d, nl, fn, x + pad, yy + 10 * S, t["muted"], 1.25)
    return y + h


def proof(doc: dict, company: dict | None, post_text: str = "") -> Image.Image | None:
    """"The exhibit": the author's real screenshot (a client's message, a review, a result) hung as evidence beside the
    claim it proves, with a museum label (what it is, the line that matters, who it is from as a role, when, and that
    names are hidden or it is shared with permission). A tall phone screenshot stands to the right of the claim; a wide
    one (a dashboard, an article, a review) runs full width under it. 1080 x 1350, or None when it can't be read."""
    import base64, io
    try:
        pic = Image.open(io.BytesIO(base64.b64decode(doc["image"]))).convert("RGB")
    except Exception:
        return None
    light, _dark = _palettes(company)
    t = light
    name = (company or {}).get("name", "")
    img, d = R._page(t)
    R._masthead(d, t, name)
    first = next((l.strip() for l in (post_text or "").splitlines() if l.strip()), "")
    claim = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0].strip()
    claim = claim if 3 <= len(claim.split()) <= 22 else ""
    title = doc.get("note") or "From my own records"
    credit = [doc.get("who", ""), doc.get("when", "")]
    note = "Shared with permission. Names hidden." if doc.get("permission") else ""
    key = doc.get("key_line", "")
    tall = pic.height / max(1, pic.width) >= 1.2
    y = R._kicker(d, t, "Exhibit", 172 * S)

    def whole(lines) -> bool:   # the claim fits whole at a headline's size, or it isn't printed
        return " ".join(lines).split() == claim.split() and f.size >= 40 * S
    if tall:
        lw = 424 * S
        if claim:
            f, ls, _h = R._fit_bal(d, claim, (64, 58, 54, 50, 46), lambda p: R._serif(p), lw, 440 * S, 7, 1.06)
            if whole(ls):
                y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.06) + 36 * S
        _label(d, t, M, y, lw, title, credit, note, key)
        _mount(img, pic, (M + lw + 32 * S, 172 * S, W - M, FOOT - 30 * S), t)
    else:
        lab_h = _label(d, t, M, 0, CW, title, credit, note, key, draw=False)   # a guess ran it through the footer
        if claim:
            f, ls, h = R._fit_bal(d, claim, (64, 58, 54, 50, 46), lambda p: R._serif(p), CW, 200 * S, 3, 1.06)
            # the screenshot is the point: the claim goes only where the picture keeps a good half of the card
            if whole(ls) and FOOT - 70 * S - lab_h - (y + h + 30 * S) >= 480 * S:
                y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.06) + 30 * S
        mat = _mount(img, pic, (M, y, W - M, FOOT - 70 * S - lab_h), t)
        _label(d, t, M, mat[3] + 30 * S, CW, title, credit, note, key)
    d.rectangle([M, FOOT, W - M, FOOT + 2 * S], fill=t["rule"])
    fo = R._sans(30)
    d.text((M, FOOT + 30 * S), C._fit_one_line(d, f"From {name}'s own records", fo, CW), font=fo, fill=t["muted"])
    return img.resize((C.IMG_POST_W, C.IMG_POST_H), Image.LANCZOS) if S != 1 else img


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _month_index(when: str):
    """"14 Mar 2025", "March 2025", "Mar '25", "2024" -> months since year 0 (None when there is no year)."""
    w = (when or "").lower()
    y = re.search(r"\b(19|20)\d{2}\b", w)
    if not y:
        y2 = re.search(r"'(\d{2})\b", w)
        if not y2:
            return None
        year = 2000 + int(y2.group(1))
    else:
        year = int(y.group(0))
    m = next((v for k, v in _MONTHS.items() if re.search(rf"\b{k}", w)), None)
    return year * 12 + (m or 6) if m else year * 12 + 6


def _elapsed(before_when: str, after_when: str) -> str:
    a, b = _month_index(before_when), _month_index(after_when)
    if a is None or b is None or b <= a:
        return ""
    months = b - a
    if months >= 24:
        return f"{months // 12} years later"
    return f"{months} month{'s' if months != 1 else ''} later" if months >= 1 else ""


def _chip(d, x: int, y: int, text: str, fill, ink, outline=None, px: int = 30, right: bool = False):
    f = R._sans(px, "bold")
    w = int(d.textlength(text, font=f)) + 28 * S
    h = L._lh(d, f) + 20 * S
    if right:
        x -= w
    d.rectangle([x, y, x + w, y + h], fill=fill, outline=outline, width=2 * S if outline else 0)
    d.text((x + 14 * S, y + 10 * S), text, font=f, fill=ink)
    return w, h


def before_after(before: dict, after: dict, company: dict | None, post_text: str = "") -> Image.Image | None:
    """"Condition report": the author's real before and after (+76% for real pairs in MagicPost's study; drawn ones
    showed no lift), dated, with the measured change in a record strip when they gave one and the time between them.
    Upright photos stand side by side; wide ones stack. 1080 x 1350, or None when a photo can't be read."""
    import base64, io
    from PIL import ImageOps
    try:
        pb = ImageOps.autocontrast(Image.open(io.BytesIO(base64.b64decode(before["image"]))).convert("RGB"), cutoff=1)
        pa = ImageOps.autocontrast(Image.open(io.BytesIO(base64.b64decode(after["image"]))).convert("RGB"), cutoff=1)
    except Exception:
        return None
    light, _dark = _palettes(company)
    t = light
    name = (company or {}).get("name", "")
    img, d = R._page(t)
    R._masthead(d, t, name)
    y = R._kicker(d, t, "Exhibit · before and after", 172 * S)
    note = " ".join(str(after.get("note") or before.get("note") or "").split())
    first = next((l.strip() for l in (post_text or "").splitlines() if l.strip()), "")
    first = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0].strip()
    head = note if 3 <= len(note.split()) <= 14 else (first if 3 <= len(first.split()) <= 14 else "")
    upright = (pb.height / pb.width + pa.height / pa.width) / 2 >= 0.9
    if head:
        f, ls, _h = R._fit_bal(d, head, (64, 58, 54, 50) if upright else (64, 58, 56), lambda p: R._serif(p), CW, 150 * S, 2, 1.06)
        if " ".join(ls).split() == head.split():   # whole, or not at all
            y = L._draw_lines(d, ls, f, M, y, t["ink"], 1.06) + 26 * S
    fb, fa, flab = (after.get(k) or before.get(k) or "" for k in ("fact_before", "fact_after", "fact_label"))
    has_fact = bool(fb and fa)
    tag_b = ("Before · " + (before.get("when") or "")).strip(" ·").upper()[:26]
    tag_a = ("After · " + (after.get("when") or "")).strip(" ·").upper()[:26]
    later = _elapsed(before.get("when", ""), after.get("when", "")).upper()
    g = 24 * S
    if upright:
        strip_h = 230 * S if has_fact else 0
        bottom = FOOT - 30 * S - strip_h
        w = (CW - g) // 2
        # boxes in the photos' own shape when that fits (a 4:5 pair sat small in blurred filler in taller boxes)
        shape = (pb.height / pb.width + pa.height / pa.width) / 2
        bh = min(bottom - y, int(w * shape))
        y += (bottom - y - bh) // 2
        bottom = y + bh
        boxes = [(M, y, M + w, bottom), (M + w + g, y, W - M, bottom)]
        for pic, box in zip((pb, pa), boxes):
            R._photo_box(img, d, t, {"image": pic, "kind": "campaign"}, box, focus=(0.5, 0.45))
        _chip(d, boxes[0][0] + 16 * S, boxes[0][1] + 16 * S, tag_b, t["bg"], t["ink"], t["ink"])
        _chip(d, boxes[1][0] + 16 * S, boxes[1][1] + 16 * S, tag_a, t["bg"], t["accent_small"], t["accent_small"])
        if later:
            _chip(d, boxes[1][2] - 16 * S, boxes[1][3] - 16 * S - L._lh(d, R._sans(30, "bold")) - 20 * S, later,
                  t["accent"], (255, 255, 255), right=True)
        if has_fact:   # the record strip: before in grey, after in the accent, what the number counts
            sy = bottom + 30 * S
            d.rectangle([M, sy, W - M, sy + 2 * S], fill=t["rule"])
            for i, (lab, val, col) in enumerate((("Before", fb, t["bar"]), ("After", fa, t["accent_text"]))):
                x = M + i * (w + g)
                R._spaced(d, x, sy + 22 * S, lab.upper(), R._sans(30, "bold"), t["muted"], 0.14)
                fv = R._serif(80)
                vb = d.textbbox((0, 0), "0", font=fv)
                R._mtext(d, (x, sy + 62 * S - vb[1]), val, fv, col)
                if flab:   # what the number counts, under it, with the column's whole width (it was cut beside it)
                    fl = R._sans(34)
                    d.text((x, sy + 62 * S + (vb[3] - vb[1]) + 14 * S), C._fit_one_line(d, flab, fl, w), font=fl, fill=t["body"])
    else:
        h = (FOOT - 30 * S - y - g) // 2
        boxes = [(M, y, W - M, y + h), (M, y + h + g, W - M, y + 2 * h + g)]
        for pic, box in zip((pb, pa), boxes):
            R._photo_box(img, d, t, {"image": pic, "kind": "campaign"}, box, focus=(0.5, 0.5))
        _chip(d, M + 16 * S, boxes[0][1] + 16 * S, tag_b, t["bg"], t["ink"], t["ink"])
        _chip(d, M + 16 * S, boxes[1][1] + 16 * S, tag_a, t["bg"], t["accent_small"], t["accent_small"])
        if has_fact:
            for box, val in ((boxes[0], fb), (boxes[1], fa)):
                txt = f"{val} {flab}".strip()
                _chip(d, M + 16 * S, box[3] - 16 * S - L._lh(d, R._sans(34, "bold")) - 20 * S, txt, t["bg"], t["ink"], px=34)
        if later:
            fch = R._sans(30, "bold")
            _chip(d, W - M + 8 * S, boxes[0][3] + g // 2 - (L._lh(d, fch) + 20 * S) // 2, later, t["accent"], (255, 255, 255), right=True)
    d.rectangle([M, FOOT, W - M, FOOT + 2 * S], fill=t["rule"])
    fo = R._sans(30)
    d.text((M, FOOT + 30 * S), C._fit_one_line(d, f"Photos: {name}, shared with permission", fo, CW), font=fo, fill=t["muted"])
    return img.resize((C.IMG_POST_W, C.IMG_POST_H), Image.LANCZOS) if S != 1 else img
