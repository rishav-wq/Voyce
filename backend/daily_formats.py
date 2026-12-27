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
MYTHS = ("myth_news", "myth_conversation", "myth_markup")
STYLES = frozenset(cheat_sheets.STYLES) | set(PAIRS + MYTHS + ("chart",))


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
    if mode in STYLES and mode != "chart":
        return dict(mode=mode, reason=pick["reason"])
    return {}


def render(text, company, author, mode, exact=None, source=""):
    """A specific choice either renders as requested or leaves the old picture intact."""
    if mode not in STYLES or not text.strip():
        raise ValueError("Choose a layout and save the caption first.")
    fields = exact[1] if exact and exact[0] == mode else None
    design = ""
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
    elif mode in PAIRS:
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
