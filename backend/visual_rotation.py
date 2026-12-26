"""Layout identity is separate from format (billing) and kind (editing)."""


def key(fmt, kind="", design=""):
    fmt, kind = str(fmt or ""), str(kind or "")
    if design and fmt in ("editorial", "diagram", "list_card") and kind in ("list","steps","checklist","breakdown",""):
        # Frameworks and numbered lists share the same ruled composition.
        return "list" if design in ("framework","list") else str(design)
    if fmt == "editorial" and kind == "myth" and design:
        return "myth:" + str(design)
    if fmt == "list_card":
        return "list"
    return kind if fmt in ("editorial", "diagram", "concept") and kind else fmt


def recent(company):
    """Daily uses its own time window, including text. Write remembers the last render."""
    company = company or {}
    if "_recent_visuals" in company:
        return tuple(company["_recent_visuals"])
    if company.get("last_picture_design"):
        return (key(company.get("last_picture_format"), company.get("last_picture_kind"),
                    company["last_picture_design"]),)
    return ()
