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
import re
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
                    "text": str(e.get("content") or "").strip()[:3000], "url": str(e.get("linkedinUrl") or ""),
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
            "posts": [{**p, "text": p["text"][:400], "day": day(p).isoformat()} for p in week],
            "reactions": total(week, "reactions"), "comments": total(week, "comments"),
            "before": {"posts": len(before), "reactions": total(before, "reactions"), "comments": total(before, "comments")},
            "usual": median(older) if len(older) >= USUAL_MIN else None,
            "best": best["id"] if best and best["reactions"] + best["comments"] else ""}


def week_for(company: dict, today: date | None = None, posts: list | None = None, fresh: bool = False) -> dict | None:
    """This week's results for one profile: the stored ones when they were already read today, else read now and kept.
    None when there is no LinkedIn address or it couldn't be read. fresh: read now whatever is stored."""
    tz = _tz(company)
    today = today or datetime.now(tz).date()
    end = (today - timedelta(days=1)).isoformat()
    if posts is None:
        kept = _col().find_one({"company_id": company["id"], "end": end}, {"_id": 0})
        if kept and not fresh:
            return kept
        posts = fetch(company.get("linkedin_url", ""))
        if posts is None:
            return None
        since = (today - timedelta(days=100)).isoformat()
        log = list(db.post_log.find({"company_id": company["id"], "status": "posted", "timestamp": {"$gte": since}},
                                    {"_id": 0, "post_urn": 1}))
        w = summary(mark_voyce(posts, log), today, tz)
        keep_best(company, posts)
        w.update(company_id=company["id"], user_id=company.get("user_id", ""), read_at=datetime.now(timezone.utc).isoformat(),
                 recent=_recent(posts))
        _col().update_one({"company_id": company["id"], "end": end}, {"$set": w}, upsert=True)
        return w
    return summary(posts, today, tz)


# ── For the app (28 Dec 2026): Results, the "Posted" page and the end of a plan ─────────────────────────────────
# The Sunday email showed reactions while the app's own Results page said LinkedIn doesn't share them.
RECENT_DAYS, RECENT_MAX, STALE_DAYS = 92, 40, 7


def _recent(posts: list) -> list:
    since = (datetime.now(timezone.utc) - timedelta(days=RECENT_DAYS)).isoformat()
    return [{**p, "text": p["text"][:160]} for p in posts if p["at"] >= since][:RECENT_MAX]


def latest(company_id: str) -> dict | None:
    """The newest reading that has the posts in it."""
    return _col().find_one({"company_id": company_id, "recent": {"$exists": True}}, {"_id": 0}, sort=[("read_at", -1)])


def view(company: dict, days: int = 30, doc: dict | None = None, now: datetime | None = None) -> dict:
    """What the Results page shows. state: ok, unread (an address, never read yet), no_url, or partner (their clients'
    results aren't read)."""
    if company.get("partner_id"):
        return {"state": "partner"}
    if not (company.get("linkedin_url") or "").strip():
        return {"state": "no_url"}
    doc = doc or latest(company["id"])
    if not doc:
        return {"state": "unread"}
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).isoformat()
    posts = [p for p in doc.get("recent") or [] if p["at"] >= since]
    all_r = [p["reactions"] for p in doc.get("recent") or []]
    best = max(posts, key=lambda p: (p["reactions"] + p["comments"], p["at"]), default=None)
    read = datetime.fromisoformat(doc["read_at"])
    return {"state": "ok", "days": days, "read_at": doc["read_at"], "stale": now - read > timedelta(days=STALE_DAYS),
            "posts": [{**p, "line": first_line(p["text"], 90)} for p in posts],
            "reactions": sum(p["reactions"] for p in posts), "comments": sum(p["comments"] for p in posts),
            "voyce": sum(bool(p.get("voyce")) for p in posts),
            "usual": median(all_r) if len(all_r) >= USUAL_MIN else None,
            "best": best["id"] if best and best["reactions"] + best["comments"] else ""}


def last_post_line(company: dict) -> str:
    """One line on how their latest post did, for the page after an approval, or ""."""
    v = view(company, days=21)
    if v["state"] != "ok" or not v["posts"]:
        return ""
    p = v["posts"][0]
    if not p["reactions"] + p["comments"]:
        return ""
    d = datetime.fromisoformat(v["read_at"]).astimezone(_tz(company))
    return (f"Your last post, \"{first_line(p['text'], 60).rstrip('.')}\", had {count(p['reactions'], 'reaction')} and "
            f"{count(p['comments'], 'comment')} on {d.strftime('%A')}.")


def for_period(company: dict, start: str, end: str) -> dict:
    """What a finished plan brought: posts sent through Voyce in it, and their reactions when they were read."""
    out = {"posts": db.post_log.count_documents({"company_id": company["id"], "status": "posted", "timestamp": {"$gte": start, "$lte": end}})}
    doc = latest(company["id"]) if company.get("linkedin_url") and not company.get("partner_id") else None
    mine = [p for p in (doc or {}).get("recent") or [] if start[:10] <= p["at"][:10] <= end[:10]]
    if mine:
        best = max(mine, key=lambda p: (p["reactions"] + p["comments"], p["at"]))
        out.update(reactions=sum(p["reactions"] for p in mine), comments=sum(p["comments"] for p in mine), on_linkedin=len(mine),
                   best={"line": first_line(best["text"], 80), "url": best["url"], "reactions": best["reactions"]} if best["reactions"] else None)
    return out


# ── Their own best posts, for the writer (28 Dec 2026) ──────────────────────────────────────────────────────────────
# The examples Voyce learned a voice from were whichever posts were pasted at sign-up: one customer's had 1 to 7
# reactions, while the posts of theirs that people liked had 66, 33 and 28; another's had 2 to 4 against 71 and 50. So
# the writer now learns first from the posts that did best, and only ones they wrote themselves.
BEST_MAX, BEST_DAYS, BEST_WORDS, BEST_MONTHS = 4, 30, 40, 18
_NOTICE = re.compile(r"we(?:['’]re| are) hiring|now hiring|job (?:opening|alert)|send your (?:cv|resume)|"
                     r"happy to share that i(?:['’]m| am) starting a new position|obtained a new certification", re.I)


def best_posts(posts: list, now: datetime | None = None) -> list:
    """Up to four of their own posts people liked most: written by them (not through Voyce), long enough to show how
    they write, no job adverts or LinkedIn's own notices, and above their usual result."""
    now = now or datetime.now(timezone.utc)
    score = lambda p: p["reactions"] + 2 * p["comments"]
    own = [p for p in posts if not p.get("voyce") and now - datetime.fromisoformat(p["at"]) <= timedelta(days=30.4 * BEST_MONTHS)]
    if len(own) < 3:
        return []
    usual = median(score(p) for p in own)
    good = [p for p in own if len(p["text"].split()) >= BEST_WORDS and not _NOTICE.search(p["text"]) and score(p) > max(usual, 2)]
    return [{"text": p["text"], "reactions": p["reactions"], "comments": p["comments"], "at": p["at"][:10]}
            for p in sorted(good, key=score, reverse=True)[:BEST_MAX]]


def keep_best(company: dict, posts: list) -> list:
    """Save them on the profile (and on the dict in hand). Nothing found leaves what was there."""
    best = best_posts(posts)
    fields = {"best_posts_at": datetime.now(timezone.utc).isoformat(), **({"best_posts": best} if best else {})}
    company.update(fields)
    db.companies.update_one({"id": company["id"]}, {"$set": fields})
    return best


def refresh_best(company: dict) -> None:
    """Before a daily draft: read them when they were never read, or a month ago. A failed read is tried again at the
    next draft, and never stops one."""
    if (company.get("profile_type") or "personal") != "personal" or not company.get("linkedin_url") or company.get("partner_id"):
        return   # a partner's clients are under the partner's own privacy notice, which doesn't cover this yet
    try:
        at = datetime.fromisoformat(str(company.get("best_posts_at")))
        if datetime.now(timezone.utc) - at < timedelta(days=BEST_DAYS):
            return
    except ValueError:
        pass
    try:
        posts = fetch(company["linkedin_url"])
        if posts is not None:
            log = list(db.post_log.find({"company_id": company["id"], "status": "posted"}, {"_id": 0, "post_urn": 1}))
            keep_best(company, mark_voyce(posts, log))
    except Exception:
        logger.exception(f"[Results] could not keep the best posts of {company.get('id')}")


_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def brief_conflicts(company: dict) -> list:
    """Where the rules on a profile forbid what the person's own best posts do (28 Dec 2026: one brief banned emojis,
    exclamation marks and closing questions; that person's own warm posts had 60 to 190 reactions, the first post
    written to the brief 1). For the team: the person decides, the writer follows the rules meanwhile."""
    best = [p["text"] for p in company.get("best_posts") or []]
    rules = str(company.get("knowledge") or "").lower()
    if len(best) < 2 or not rules:
        return []
    most = lambda test: sum(bool(test(t)) for t in best) * 2 > len(best)
    out = []
    if re.search(r"\bno emojis?\b|\b(?:never|don't|without) (?:use )?(?:any )?emojis?\b", rules) and most(_EMOJI.search):
        out.append("emojis")
    if re.search(r"no exclamation|(?:never|don't) use exclamation", rules) and most(lambda t: "!" in t):
        out.append("exclamation marks")
    if re.search(r"(?:never|don't|no) (?:end|close|closing|finish)[^.\n]{0,40}question|never \"?agree\?", rules) \
            and most(lambda t: "?" in t[-160:]):
        out.append("a closing question")
    return out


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
