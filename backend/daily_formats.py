"""Daily visual choices. Automatic matches use literal caption copy and no image credits."""
import io
import logging
import re

import cheat_sheets
import comparison_cards
import infographics
import narrative_scenes
import report_charts

PAIRS = ("pair_editorial", "pair_edit", "pair_matrix", "pair_bridge")
DATA_PAIRS = ("pair_data", "pair_slope")
MYTHS = ("myth_news", "myth_conversation", "myth_markup")
COPY_CARDS = ("quote_card", "note_card", "page_card", "list_card", "steps_card")
AI_CHOICES = ("concept", "explainer", "notebook")
MANUAL = DATA_PAIRS + COPY_CARDS + AI_CHOICES + ("pair_photo",)
STYLES = frozenset(cheat_sheets.STYLES) | set(PAIRS + MANUAL + MYTHS + ("chart",))


def _structured(text):
    """Return a layout and its complete, validated source. Never guess missing rows."""
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    if not lines or len(text) > 5000:
        return None
    scene = narrative_scenes.from_post(text)
    if scene:
        kind, title, items = scene
        raw = "\n".join(["Title: " + title, *items])
        infographics.parse(raw, kind)
        return "chart", (kind, raw)
    if lines[0].lower().startswith("title:") and "|" in text:
        match = infographics.recommend(text)
        if match and match[0] in infographics.LAYOUTS + report_charts.LAYOUTS:
            return "chart", (match[0], text)
    if lines[0].lower().startswith("title:") and 3 <= len(lines) <= 7 and "|" not in text:
        import carousel as C
        title = lines[0][6:].strip()
        cells = [row.split(":", 1) for row in lines[1:]]
        if 0 < len(title) <= 70 and all(len(row) == 2 for row in cells):
            bars = C._chart_series([dict(label=a, value=b) for a, b in cells], text, 6)
            if bars and any(b["num"] for b in bars):
                return "chart", ("bars", (title, bars))
    revision = comparison_cards.quoted_revision(text)
    if revision:
        return "pair_edit", revision[1]
    if len(lines) in (2, 3):
        left = re.fullmatch(r"(?i)(before|original|old):\s*(.+)", lines[-2])
        right = re.fullmatch(r"(?i)(after|revised|new):\s*(.+)", lines[-1])
        if (left and right and left[2].casefold() != right[2].casefold()
                and all(2 <= len(v.split()) <= 15 for v in (left[2], right[2]))):
            return "pair_editorial", dict(left=left[1], right=right[1], a=left[2], b=right[2])
    if len(lines) < 5 or len(lines[0]) > 72:
        return None
    # Exact four-item cards keep author wording, including negatives and conditions.
    rows = []
    for i, line in enumerate(lines[1:5], 1):
        m = re.fullmatch(rf"(?:{i}[.)]|[-•])\s+(.+)", line)
        if not m:
            return None
        rows.append(m[1])
    if len(lines) > 6 or (len(lines) == 6 and re.match(r"^(?:\d+[.)]|[-•])\s+", lines[5])):
        return None
    title = lines[0].rstrip(":")
    note = ""
    if len(lines) == 5 and all(re.match(r"(?i)^(?:is|are|has|have|can|do|does|did|will|was|were)\b.+\?$", s) for s in rows):
        key, cells = "score", [[s] for s in rows]
    else:
        cells = [s.split(": ", 1) for s in rows]
        if not all(len(row) == 2 for row in cells):
            return None
        if len(lines) == 5 and re.search(r"(?i)\b(?:steps|stages|phases|roadmap)\b", title):
            key = "roadmap"
        elif len(lines) == 6 and all(row[1].endswith("?") for row in cells):
            key, note = "check", lines[5]
        else:
            return None
    mode = "sheet_" + key
    return mode, cheat_sheets.validate(dict(title=title, rows=cells, note=note), text, mode)


def structured(text):
    try:
        return _structured(text)
    except ValueError:
        return None


def suggestion(text, company):
    import visual_advisor
    if not text.strip() or company.get("card_prefer"):
        return {}
    exact = structured(text)
    if exact:
        mode = exact[0]
        reason = {"sheet_score": "Your four questions work as a self-check.",
                  "sheet_check": "Four checks lead to a final action.",
                  "sheet_roadmap": "Each of the four stages has a named action.",
                  "pair_edit": "Both versions of the sentence are in your draft.",
                  "pair_editorial": "Your draft gives both sides of the comparison.",
                  "chart": "Your labelled data can be drawn directly."}
        return dict(mode=mode, reason=reason[mode])
    pick = visual_advisor.suggest(text, company, False, None)
    mode = pick["variant"]
    if mode == "myth":
        mode = "myth_news"
    if mode in STYLES and mode != "chart" and mode not in MANUAL:
        return dict(mode=mode, reason=pick["reason"])
    return {}


def card_copy(raw, mode, emphasis=""):
    """Author-edited copy for one picture. Never rewrite the saved caption."""
    import designs
    lines = [" ".join(line.split()) for line in raw.splitlines() if line.strip()]
    if not lines or mode not in COPY_CARDS:
        raise ValueError("Add the words for this picture.")
    fields = dict(format=mode, forced=True)
    if mode in ("list_card", "steps_card"):
        if not 3 <= len(lines) <= 7 or len(lines[0]) > 75 or max(map(len, lines[1:])) > 75:
            raise ValueError("Use a heading and 2–6 items on separate lines, up to 75 characters each.")
        items = designs.points_from(lines[1:])
        if len(items) != len(lines)-1:
            raise ValueError("Include text for each item.")
        if mode == "steps_card":
            fields.update(format="diagram", diagram_kind="steps", dg_title=lines[0], dg_items=items)
        else:
            fields.update(card_headline=lines[0], card_points=items)
    elif mode == "page_card":
        if len(lines) < 2 or len(" ".join(lines[:-1])) > 360 or len(lines[-1]) > 140:
            raise ValueError("Add a passage up to 360 characters and a closing line up to 140 characters.")
        fields.update(page_setup=" ".join(lines[:-1]), card_headline=lines[-1])
    else:
        line = " ".join(lines)
        if len(line) > 140:
            raise ValueError("Use a complete thought up to 140 characters.")
        emphasis = " ".join(emphasis.split())
        if emphasis and (len(emphasis.split()) > 4 or not any(mark for _, mark in designs._tokens(line, emphasis))):
            raise ValueError("Choose up to four consecutive words from the picture text to emphasise.")
        fields.update(card_headline=line, card_emphasis=emphasis)
    fields["alt_text"] = "\n".join(lines)
    return mode, fields


def requested_image(text, company, author, mode, fields=None):
    import carousel as C
    if mode in AI_CHOICES:
        if mode == "concept":
            import sketch_banner
            if sketch_banner.template_of(company):
                own = sketch_banner.make(text, company, tries=2, keep_best=True)
                if not own:
                    raise ValueError("Your custom design could not be drawn. Your draft is unchanged.")
                return dict(png=own["png"], format=mode, kind="sketch_banner", alt=own.get("alt") or text)
        fields = C.generate_ai_image_post(text, company, force_format=mode)
        # Review the image against the saved caption, not a model rewrite.
        fields = dict(fields, forced=True, post_text=text)
        if fields.get("format") != mode:
            raise ValueError("This post needs more detail for that picture. Your draft is unchanged.")
    if not fields:
        raise ValueError("Add the words for this picture.")
    meta = {}
    png = C.render_ai_image_png(fields, company, author=author, meta=meta)
    expected = "diagram" if mode == "steps_card" else mode
    if not png or meta.get("format") != expected:
        if mode in AI_CHOICES:
            raise ValueError("The AI picture did not pass review. No AI picture was charged. Your draft is unchanged.")
        raise ValueError("Shorten the copy to fit this layout. Your draft is unchanged.")
    return dict(png=png, format=expected, kind=meta.get("kind") or expected, design=meta.get("design", ""),
                alt=meta.get("alt") or fields.get("alt_text") or fields.get("card_headline") or text)


def paired_table(raw, mode):
    """Manual only. Keep the original units and precision, never ask a model for numbers."""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if mode not in DATA_PAIRS or len(lines) != 5 or not lines[0].lower().startswith("title:"):
        raise ValueError("Use a Title line, a header like Stage | April | May and three rows.")
    title = lines[0].split(":", 1)[1].strip()
    header = [part.strip() for part in lines[1].split("|")]
    if not title or len(header) != 3 or not all(header):
        raise ValueError("Include a title with units, a category and two period names.")
    data = "\n".join(lines[2:])
    rows = comparison_cards.numbers(data)
    if len({comparison_cards.clean(row[0]).casefold() for row in rows}) != 3:
        raise ValueError("Give the three rows distinct labels.")
    return mode, dict(title=title, left=header[1], right=header[2], data=data)


def render(text, company, author, mode, exact=None, source=""):
    """A specific choice either renders as requested or leaves the old picture intact."""
    if mode not in STYLES or not text.strip():
        raise ValueError("Choose a layout and save the caption first.")
    fields = exact[1] if exact and exact[0] == mode else None
    design = ""
    if mode in COPY_CARDS + AI_CHOICES:
        return requested_image(text, company, author, mode, fields)
    if mode == "chart":
        if not fields:
            raise ValueError("Use a title and labelled lines, or paste a supported table. Use the same unit for every value.")
        kind, raw = fields
        if kind == "bars":
            import carousel as C
            title, bars = raw
            alt = ". ".join(filter(None, [title, ", ".join(b["label"] + " " + b["value"] for b in bars), source]))
            content = dict(format="diagram", diagram_kind="chart", chart_layout="bars", forced=True,
                           dg_title=title, dg_bars=bars, dg_source=source, dg_pick=-1, alt_text=alt)
            opts = C.render_ai_image_options(content, company, author=author, n=1)
            if not opts or not opts[0].get("png") or opts[0].get("format") != "diagram":
                raise ValueError("Use shorter labels so all chart values fit.")
            png = opts[0]["png"]
        elif kind in report_charts.LAYOUTS:
            png, _, alt = report_charts.render(raw, kind, source, company)
        else:
            png, _, alt, design = infographics.render_with_design(raw, kind, source, company)
        return dict(png=png, format="diagram", kind=kind, design=design, alt=alt, band="paper")
    if mode in cheat_sheets.STYLES:
        fields = fields or cheat_sheets.extract(text, mode)
        img, alt = cheat_sheets.render(fields, company, author)
        fmt, kind = "cheat_sheet", "sheet_" + fields["kind"]
    elif mode == "pair_photo":
        if not fields:
            raise ValueError("Choose two photos.")
        img, alt = comparison_cards.render(mode, fields, company, author)
        fmt, kind = "compare", mode
    elif mode in PAIRS + DATA_PAIRS:
        if mode in DATA_PAIRS:
            if not fields:
                raise ValueError("Enter a table with two periods and three rows.")
            fields = dict(fields, source=source)
        else:
            fields = fields or comparison_cards.from_post(text, mode)
        img, alt = comparison_cards.render(mode, fields, company, author)
        fmt, kind = "compare", mode
    else:
        import editorial
        import myth_cards
        fields = myth_cards.from_post(text, mode)
        if not fields:
            raise ValueError("Include the belief and the evidence that corrects it in the draft.")
        img, kind = editorial.render(fields, company, author=author, layout="myth")
        if img is None or kind != "myth":
            raise ValueError("Shorten the claim and correction so both fit.")
        fmt, design, alt = "editorial", img.info.get("myth_design", "news"), myth_cards.alt(fields)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return dict(png=buf.getvalue(), format=fmt, kind=kind, design=design, alt=alt, band="paper")


def automatic(text, company, recent, author_for):
    if company.get("card_prefer"):
        return None
    try:
        exact = structured(text)
        if not exact:
            return None
        mode = exact[0]
        key = exact[1][0] if mode == "chart" else "compare" if mode in PAIRS else "cheat_sheet"
        if key in recent:
            return None
        return render(text, company, author_for() if mode != "chart" else None, mode, exact)
    except Exception:
        logging.exception("[Daily] Structured layout unavailable, using the usual picture selection")
        return None
