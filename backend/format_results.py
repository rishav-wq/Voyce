"""Matched comparisons for the four-week LinkedIn tracker. Never persist the CSV."""
import csv
import io
import re
from statistics import median
from datetime import datetime, timezone

FIELDS = ("week", "slot", "content", "format", "url", "age hours", "impressions", "saves", "sends")


def summarize(raw):
    try:
        return _read(csv.reader(io.StringIO(raw.lstrip("\ufeff")), strict=True))
    except csv.Error:
        raise ValueError("Check the CSV quoting and export the tracker again.") from None


def _read(reader):
    header = [v.strip().lower() for v in next(reader, [])]
    if any(header.count(k) != 1 for k in FIELDS):
        raise ValueError("Use the tracker template with its original column names.")
    groups, seen, slots = {}, set(), set()
    for n, row in enumerate(reader, 2):
        if not any(v.strip() for v in row):
            continue
        if len(row) != len(header):
            raise ValueError(f"Row {n} has the wrong number of columns.")
        data = dict(zip(header, (v.strip() for v in row)))
        if data["age hours"] == "48" or not any(data[k] for k in FIELDS[-3:]):
            continue
        if data["age hours"] != "168":
            raise ValueError(f"Check the age in row {n}. Use 48 or 168 hours.")

        def number(key):
            v = data[key]
            if not re.fullmatch(r"[0-9]{1,10}", v):
                raise ValueError(f"Enter a whole number for {key} in row {n}. Enter 0 for none.")
            return int(v)

        week, slot, impressions = number("week"), number("slot"), number("impressions")
        topic, fmt = " ".join(data["content"].casefold().split()), data["format"].lower()
        if not (topic and week and slot and impressions and fmt in ("document", "single image")):
            raise ValueError(f"Check week, slot, content, format and positive impressions in row {n}.")
        match = re.fullmatch(r"https://(?:www\.)?linkedin\.com/(?:posts/[^/?#]*activity-|feed/update/urn:li:(?:activity|share|ugcPost):)([0-9]{15,21})(?:[-/?#].*)?", data["url"], re.I)
        if not match or match[1] in seen or (week, slot) in slots:
            raise ValueError(f"Use a unique LinkedIn post URL and week plus slot in row {n}.")
        seen.add(match[1])
        slots.add((week, slot))
        pair = groups.setdefault(((week - 1) // 2, slot, topic), {})
        if fmt in pair:
            raise ValueError(f"Alternate formats for the same topic and slot in row {n}.")
        pair[fmt] = (impressions, number("saves") + number("sends"))

    pairs = [p for p in groups.values() if len(p) == 2 and min(x[0] for x in p.values()) >= 100]
    if not pairs:
        raise ValueError("No matched 7-day results yet. Use the same slot and topic in weeks 1 and 2 or 3 and 4, with 100+ impressions per post.")

    def rates(fmt):
        return [1000 * p[fmt][1] / p[fmt][0] for p in pairs]

    images, docs = rates("single image"), rates("document")
    result = dict(pairs=len(pairs), excluded=len(seen) - 2 * len(pairs), choice="",
                  image=round(median(images), 2), document=round(median(docs), 2))
    # A conservative suggestion, never a statistical claim. Ties count against both.
    counts = [x[1] for pair in pairs for x in pair.values()]
    events = sum(counts)
    result.update(version=2, imported=datetime.now(timezone.utc).date().isoformat(),
                  events=events, image_wins=sum(a > b for a, b in zip(images, docs)),
                  document_wins=sum(b > a for a, b in zip(images, docs)),
                  concentrated=bool(events and max(counts) * 2 > events))
    # One breakout post can push an otherwise sparse sample over the volume floor.
    if result["concentrated"]:
        return result
    for key, a, b in (("list", images, docs), ("carousel", docs, images)):
        if (len(pairs) >= 6 and events >= 20 and median(a) >= median(b) + 1
                and sum(x > y for x, y in zip(a, b)) * 5 >= len(pairs) * 4):
            result["choice"] = key
    return result
