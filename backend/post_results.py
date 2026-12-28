"""How a customer's LinkedIn posts did (28 Dec 2026, churn audit): the reactions and comments LinkedIn shows publicly,
read from their own profile once a week and put at the top of the Sunday email (capture.ask).

Why: 0 of the first 3 customers renewed, and Voyce never showed any of them a single reaction. Sam's monthly review of
28 Dec had every number empty. LinkedIn's own API gives posting apps no reactions (0 of 59 posts had any), so this reads
the public numbers through Firecrawl's harvestapi provider: 2 credits for a profile's last 50 posts.

What the email may say: only what the numbers show. The person's own posts all count, whoever wrote them; reposts and
other people's posts don't. "Usual" is the middle result of their posts of the 8 weeks before, and only with 5 or more.
"""
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone
from statistics import median

import requests

import db

logger = logging.getLogger(__name__)
USUAL_WEEKS, USUAL_MIN = 8, 5
LOW = 5                    # fewer reactions a post than this: the email says what brings more people
SAME_POST_MS = 60_000      # a post's share id and its feed id are minted within seconds of each other


def _col():
    return db._db["post_results"]


# ── Reading LinkedIn ─────────────────────────────────────────────────────────────────────────────────────────────
def fetch(profile_url: str) -> list | None:
    """The person's own recent posts, newest first, or None when they couldn't be read (never an empty week)."""
    key = os.getenv("FIRECRAWL_API_KEY", "").strip()
    if not key or not (profile_url or "").strip():
        return None
    body = {"alexandria": {"provider": "harvestapi", "capability": "linkedin/profile-posts",
                           "options": {"profile": profile_url.strip()}}}
    for i in range(2):
        try:
            r = requests.post("https://api.firecrawl.dev/v2/scrape", json=body, timeout=90,
                              headers={"Authorization": f"Bearer {key}"})
            if r.status_code == 429 and not i:
                time.sleep(10)
                continue
            r.raise_for_status()
            a = (r.json().get("data") or {}).get("alexandria")
            a = a[0] if isinstance(a, list) and a else (a or {})
            if not isinstance(a, dict) or a.get("error"):
                logger.warning(f"[Results] provider error: {str(a)[:160]}")
                return None
            rows = (a.get("data") or {}).get("elements")
            rows = rows if isinstance(rows, list) else a.get("records")
            return own_posts(rows) if isinstance(rows, list) and rows else None
        except Exception as e:
            logger.warning(f"[Results] could not read a profile's posts: {type(e).__name__}")
    return None


def _n(v) -> int:
    return int(v) if isinstance(v, (int, float)) or str(v).isdigit() else 0


def own_posts(rows: list) -> list:
    """The provider's rows as {id, share, at, text, reactions, comments, reposts, url}: reposts and other people's or
    a company's posts left out."""
    out, seen = [], set()
    for e in rows or []:
        if not isinstance(e, dict) or e.get("repostId") or e.get("repost") or e.get("repostedBy"):
            continue
        if ((e.get("author") or {}).get("type") or "profile") != "profile":
            continue
        try:
            at = datetime.fromisoformat(str((e.get("postedAt") or {}).get("date")).replace("Z", "+00:00"))
        except ValueError:
            continue
        pid = str(e.get("id") or "")
        if pid in seen:
            continue
        seen.add(pid)
        g = e.get("engagement") or {}
        out.append({"id": pid, "share": str(e.get("shareUrn") or "").rsplit(":", 1)[-1],
                    "at": (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).isoformat(),
                    "text": str(e.get("content") or "").strip()[:400], "url": str(e.get("linkedinUrl") or ""),
                    "reactions": _n(g.get("likes")), "comments": _n(g.get("comments")), "reposts": _n(g.get("shares"))})
    return sorted(out, key=lambda p: p["at"], reverse=True)


def _minted(pid: str) -> int | None:
    """LinkedIn's ids carry the moment they were made, in milliseconds."""
    return int(pid) >> 22 if str(pid).isdigit() else None


def mark_voyce(posts: list, log: list) -> list:
    """Which of these went out through Voyce: its log's share id, or an id minted within a minute of it."""
    ids = [str(r.get("post_urn") or "").rsplit(":", 1)[-1] for r in log]
    times = [t for t in map(_minted, ids) if t]
    for p in posts:
        t = _minted(p["id"])
        p["voyce"] = p["id"] in ids or (p["share"] and p["share"] in ids) or bool(
            t and any(abs(t - x) < SAME_POST_MS for x in times))
    return posts


# ── The week ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _tz(company: dict):
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    return ZoneInfo(valid_tz((company or {}).get("timezone", "")) or DEFAULT_TZ)


def summary(posts: list, today: date, tz=timezone.utc) -> dict:
    """The 7 days before today, the 7 before those, and what is usual for this person."""
    day = lambda p: datetime.fromisoformat(p["at"]).astimezone(tz).date()
    start, prev = today - timedelta(days=7), today - timedelta(days=14)
    week = sorted([p for p in posts if start <= day(p) < today], key=lambda p: p["at"])
    before = [p for p in posts if prev <= day(p) < start]
    older = [p["reactions"] for p in posts if start - timedelta(weeks=USUAL_WEEKS) <= day(p) < start]
    best = max(week, key=lambda p: (p["reactions"] + p["comments"], p["at"]), default=None)
    total = lambda ps, k: sum(p[k] for p in ps)
    return {"start": start.isoformat(), "end": (today - timedelta(days=1)).isoformat(),
            "posts": [{**p, "day": day(p).isoformat()} for p in week],
            "reactions": total(week, "reactions"), "comments": total(week, "comments"),
            "before": {"posts": len(before), "reactions": total(before, "reactions"), "comments": total(before, "comments")},
            "usual": median(older) if len(older) >= USUAL_MIN else None,
            "best": best["id"] if best and best["reactions"] + best["comments"] else ""}


def week_for(company: dict, today: date | None = None, posts: list | None = None) -> dict | None:
    """This week's results for one profile: the stored ones when they were already read today, else read now and kept.
    None when there is no LinkedIn address or it couldn't be read."""
    tz = _tz(company)
    today = today or datetime.now(tz).date()
    end = (today - timedelta(days=1)).isoformat()
    if posts is None:
        kept = _col().find_one({"company_id": company["id"], "end": end}, {"_id": 0})
        if kept:
            return kept
        posts = fetch(company.get("linkedin_url", ""))
        if posts is None:
            return None
        since = (today - timedelta(days=100)).isoformat()
        log = list(db.post_log.find({"company_id": company["id"], "status": "posted", "timestamp": {"$gte": since}},
                                    {"_id": 0, "post_urn": 1}))
        w = summary(mark_voyce(posts, log), today, tz)
        w.update(company_id=company["id"], user_id=company.get("user_id", ""), read_at=datetime.now(timezone.utc).isoformat())
        _col().update_one({"company_id": company["id"], "end": end}, {"$set": w}, upsert=True)
        return w
    return summary(posts, today, tz)


# ── In words ─────────────────────────────────────────────────────────────────────────────────────────────────────
def count(n: int, one: str) -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}" if n else f"no {one}s"


def first_line(text: str, limit: int = 78) -> str:
    """A post's opening, whole words only."""
    s = " ".join((text or "").strip().split("\n")[0].split()) or "Your post"
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-–—.")
    return cut + "…"


def span(w: dict) -> str:
    a, b = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
    return f"{a.day} to {b.day} {b.strftime('%B')}" if a.month == b.month else f"{a.day} {a.strftime('%B')} to {b.day} {b.strftime('%B')}"


def lines(w: dict) -> dict:
    """What the email says about the week, from the numbers alone."""
    n = len(w["posts"])
    head = f"{count(n, 'post')}, {count(w['reactions'], 'reaction')} and {count(w['comments'], 'comment')}, {span(w)}."
    b = w["before"]
    prev = (f"The week before: {count(b['posts'], 'post')}, {count(b['reactions'], 'reaction')} and "
            f"{count(b['comments'], 'comment')}." if b["posts"] else "")
    best = next((p for p in w["posts"] if p["id"] == w["best"]), None)
    note, u = "", w.get("usual")
    if best and n > 1 and u is not None:
        usual = f"{u:g}" if u == int(u) else f"{int(u)} to {int(u) + 1}"
        if best["reactions"] >= max(LOW, 2 * u):
            note = f"Your best one got {count(best['reactions'], 'reaction')}. Your posts usually get about {usual}."
    do = []
    if w["comments"]:
        do.append("If a comment is still waiting for your reply, answer it today.")
    if w["reactions"] < LOW * n or not do:
        do.append("What helps next week's posts: leave a few comments, in your own words, on posts by people you'd like "
                  "as clients. They'll know your name when your next post reaches them.")
    return {"head": head, "before": prev, "note": note, "do": " ".join(do)}


def table_html(w: dict) -> str:
    """The week's posts, one row each, for an email: the day, the opening line (a link to the post) and its numbers."""
    from html import escape
    cell = "padding:10px 0;border-top:1px solid #e9ecf1;vertical-align:top;font-size:14.5px;line-height:1.45;"
    rows = ""
    for p in w["posts"]:
        d = date.fromisoformat(p["day"])
        opening = escape(first_line(p["text"]))
        if p["url"].startswith("https://www.linkedin.com/"):
            opening = f'<a href="{escape(p["url"])}" style="color:#16181d;text-decoration:underline;">{opening}</a>'
        best = ' <span style="color:#24365e;font-weight:600;">Best of the week</span>' if p["id"] == w["best"] and len(w["posts"]) > 1 and p["reactions"] >= LOW else ""
        rows += (f'<tr><td style="{cell}color:#7a8190;white-space:nowrap;padding-right:14px;">{d.strftime("%a")}</td>'
                 f'<td style="{cell}color:#16181d;">{opening}<br><span style="color:#555d6b;">'
                 f'{count(p["reactions"], "reaction").capitalize()}, {count(p["comments"], "comment")}</span>{best}</td></tr>')
    return ('<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;'
            f'margin:0 0 16px;border-bottom:1px solid #e9ecf1;">{rows}</table>')


def table_text(w: dict) -> str:
    return "\n".join(f"{date.fromisoformat(p['day']).strftime('%a')}: {first_line(p['text'])} "
                     f"({count(p['reactions'], 'reaction')}, {count(p['comments'], 'comment')})" for p in w["posts"])
