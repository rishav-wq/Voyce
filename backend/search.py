"""
search.py — real-time industry news search: Tavily while its month's free searches last, then Firecrawl.

Key improvements:
- Post-type-aware queries: each post type gets a different search angle
  so consecutive runs never pull the same articles.
- Fresh angle rotation: appends a rotating angle keyword to break query repetition.
- Full snippet (600 chars) so the LLM has richer context to cite specifics.
- Tavily advanced search_depth for better result quality on pro key.
"""

import logging
import os
import random
import re
import requests
import time
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv()

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
# Firecrawl reads the lead article (fetch_article) and takes over the searches when Tavily refuses (_search).
# FIRECRAWL_API_KEY="" switches both off.
FIRECRAWL_API_KEY = os.getenv("FIRECRAWL_API_KEY", "").strip()
# auto: Tavily first, Firecrawl when Tavily refuses; firecrawl: Firecrawl only; tavily: never fall back
SEARCH_PROVIDER = (os.getenv("SEARCH_PROVIDER", "auto") or "auto").strip().lower()

# ── Per-post-type search angle templates ─────────────────────────────────────
# Each produces a different news angle so runs on the same day stay diverse.

_QUERY_TEMPLATES = {
    "trend_commentary":  [
        "breaking news {industry} {year}",
        "latest {industry} industry shift announcement",
        "{industry} new development this week",
    ],
    "trend_reaction":    [
        "biggest {industry} news this month",
        "recent {industry} announcement controversy",
        "{industry} latest report finding {year}",
    ],
    "industry_stat":     [
        "{industry} statistics data report {year}",
        "{industry} research findings percentage survey",
        "{industry} market size growth numbers latest",
    ],
    "stat_reaction":     [
        "{industry} surprising data study result",
        "{industry} research report key statistic",
        "{industry} benchmark report {year} findings",
    ],
    "expert_insight":    [
        "{industry} expert opinion best practice",
        "{industry} lessons learned case study professional",
        "what top {industry} practitioners do differently",
    ],
    "expert_insight_p":  [
        "{industry} contrarian view expert take",
        "{industry} insider perspective real experience",
        "common mistakes in {industry} expert advice",
    ],
    "hot_take":          [
        "{industry} controversy debate opinion {year}",
        "unpopular opinion {industry} professionals",
        "{industry} what everyone gets wrong",
    ],
    "lesson_learned":    [
        "{industry} failure case study lesson",
        "{industry} mistake to avoid real example",
        "{industry} what went wrong story",
    ],
    "personal_story":    [
        "{industry} career turning point story",
        "{industry} founder journey challenge",
        "{industry} real experience startup",
    ],
    "product_spotlight": [
        "{industry} product launch innovation {year}",
        "new {industry} tool solution company",
        "{industry} software feature update announcement",
    ],
    "case_study":        [
        "{industry} success story results metrics",
        "{industry} customer outcome case study {year}",
        "{industry} company transformation results",
    ],
}

_DEFAULT_QUERIES = [
    "latest {industry} trends {year}",
    "{industry} news this week",
    "{industry} industry development announcement",
]

# Extra diversity angles appended to break repetition across same-day runs
_DIVERSITY_ANGLES = [
    "startup",
    "enterprise",
    "layoffs hiring",
    "funding investment",
    "regulation policy",
    "open source",
    "research paper",
    "product launch",
    "CEO announcement",
    "salary compensation",
    "India market",
    "US market",
    "future prediction",
]


# For a person's profile the generic angles above pulled in unrelated stories ("open source",
# "US market" beside "executive coaching"); these suit a professional's niche.
_PRO_ANGLES = ["survey", "research report", "case study", "CEO interview", "leadership", "trend", "new study"]

# Words that mark a sports story. "Coaching", "team" and "season" are business words too, so a
# search for top teams or coaching kept returning NBA predictions and cricket coaches.
_SPORTS = re.compile(r"\b(nba|nfl|mlb|nhl|ipl|bcci|ecb|cricket|wicket|football|soccer|premier league|la liga|rugby|"
                     r"olympics?|fifa|uefa|espn|cricbuzz|playoffs?|quarterback|touchdown|super bowl|world cup|"
                     r"grand slam|formula 1|f1|athletes?|sports?)\b", re.I)


# Job ads, careers pages and job boards. A partner-ecosystem search came back as CGI, NetApp and
# Neo4j openings and a LinkedIn "Chief AI Officer" listing, and the writer treated them as news.
_LISTING = re.compile(r"\b(jobs?|careers?|hiring|vacanc\w*|apply now|job boards?|job application|we're looking for)\b"
                      r"|/jobs?/|/careers?/|careers\.|jobs\.|njoyn|greenhouse\.io|ashbyhq|lever\.co|workday|"
                      r"linkedin\.com/jobs|naukri|indeed\.|glassdoor|remoterocketship|builtin\w*\.com/job", re.I)


# Words in a search phrase that say nothing about what the story is about (see search_industry_news)
_GENERIC = {"india", "indian", "inc", "global", "new", "the", "and", "for", "with", "launch", "launches", "changes",
            "change", "growth", "announced", "announcement", "companies", "company", "results", "planning", "leadership",
            "business", "businesses", "india's", "plan", "plans", "program", "programme", "programs", "update"}

# Social media posts are someone's post, not news (a LinkedIn "post" that was a job ad, an Instagram reel)
_SOCIAL = re.compile(r"linkedin\.com/(posts|pulse|feed)|instagram\.com|facebook\.com|//(www\.)?(x|twitter)\.com/|"
                     r"youtube\.com|youtu\.be|tiktok\.com|reddit\.com|quora\.com|threads\.(net|com)", re.I)

# Anonymous forums and rumour boards, and trading brokers' "education" pages: no one stands behind what they
# say. A paying consultant's post (21 Nov 2026) was built on a Blind post about ServiceNow layoffs that its own
# author called a rumour; another took Snowflake facts from a broker's explainer.
_UNSOURCED = re.compile(r"teamblind\.com|thelayoff\.com|fishbowlapp\.com|news\.ycombinator\.com|4chan\.org|"
                        r"admiralmarkets\.|admirals\.com|capital\.com/|etoro\.com|plus500\.|xtb\.com|avatrade\.|"
                        r"fxpro\.", re.I)


def _screen(topic: str, query: str, items: list) -> list:
    """Claude keeps only the results that are real news or reports on the topic. Words alone can't
    tell a story from a help page, a course advert or an unrelated local story that shares a word.
    The checker model at low effort, well under ₹1 a search; on any failure the results stay as they are."""
    if not items:
        return items
    from llm import quick_json
    lines = "\n".join(f"{i}. {r.get('title', '')} — {(r.get('content') or r.get('snippet') or '')[:220]}"
                      for i, r in enumerate(items))
    v = quick_json(f"""Topic: {topic}
Search: {query}
Which of these are real news, announcements, data or reports about the topic, that someone who writes
on LinkedIn about it could react to? Not: product documentation, help pages, courses or adverts,
generic how-to guides, stories that only share a word with the topic, anonymous posts or rumours
(forums, "a post claims…"), investing or trading explainer pages, a writer's personal "I tried
these apps" review.
{lines}
Return ONLY JSON: {{"keep": [the numbers of the ones to keep]}}""")
    keep = (v or {}).get("keep")
    if not isinstance(keep, list):
        return items
    return [items[i] for i in keep if isinstance(i, int) and 0 <= i < len(items)]


# Paid press-release wires for market-research reports ("Coaching Platform Market to Reach USD 12.22
# Billion by 2036"): numbers no one can check, written to sell a report
_PR_SPAM = re.compile(r"openpr\.com|einpresswire\.com|einnews\.com/pr_news|market\.us/|marketresearch\.com|"
                      r"\bmarket (size|to (reach|witness|grow|hit))\b|\bCAGR\b", re.I)


def _off_topic(r: dict, topic: str) -> bool:
    """A sports story, unless the topic itself is about sport; any job ad, social media post,
    market-research press release, rumour board or broker's explainer."""
    where = " ".join((r.get("title", ""), r.get("url", "")))
    if _LISTING.search(where) or _SOCIAL.search(r.get("url", "")) or _PR_SPAM.search(where) \
            or _UNSOURCED.search(r.get("url", "")):
        return True
    if _SPORTS.search(topic or ""):
        return False
    return bool(_SPORTS.search(" ".join((r.get("title", ""), r.get("url", ""), (r.get("content") or "")[:200]))))


_NEWS_TYPES = {"trend_commentary", "trend_reaction", "product_spotlight"}
_STAT_TYPES = {"industry_stat", "stat_reaction"}
# A take on what's happening now: the past month first, wider only when that finds too little. Searched
# without a date, Raj's first hot take (8 Nov 2026) was built on a 2024 article, against "this week's news".
_FRESH_TYPES = {"hot_take", "prediction"}


MAX_SITES = 5


def clean_domains(sites) -> list[str]:
    """The author's sites as bare domains: "https://www.searchengineland.com/library" → "searchengineland.com".
    Anything that isn't a domain is dropped; at most MAX_SITES."""
    out = []
    for s in sites or []:
        s = str(s or "").strip().lower()
        s = re.sub(r"^[a-z]+://", "", s).split("/", 1)[0].split("?", 1)[0].split(":", 1)[0]
        s = s[4:] if s.startswith("www.") else s
        if re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}", s) and s not in out:
            out.append(s)
    return out[:MAX_SITES]


# Tavily's free tier is 1,000 searches a month and the key ran out on 27 Nov 2026 with nothing to say so: every
# daily post for two days was written with no news (the 28 Nov audit). Now a quota or auth failure alerts the team
# the first time it happens each day, and a daily poll of the usage endpoint warns at 90% before it runs out.
def tavily_usage() -> tuple[int, int]:
    """(used, limit) for the month from Tavily's free usage endpoint; (0, 0) when it can't be read."""
    try:
        r = requests.get("https://api.tavily.com/usage", headers={"Authorization": f"Bearer {TAVILY_API_KEY}"}, timeout=12)
        a = (r.json() or {}).get("account") or {}
        return int(a.get("plan_usage") or 0), int(a.get("plan_limit") or 0)
    except Exception:
        return 0, 0


def tavily_watch() -> None:
    """Daily: warn the team at 90% of the month's searches, and again when they are gone. Only when nothing stands
    behind Tavily: with Firecrawl covering (auto), a used-up Tavily is expected every month and needs no action."""
    if not TAVILY_API_KEY or _firecrawl_covers():
        return
    used, limit = tavily_usage()
    if not limit or used < 0.9 * limit:
        return
    import notify
    day = datetime.now(timezone.utc).date().isoformat()
    out = used >= limit
    notify.ops_alert(f"tavily:{'out' if out else 'low'}:{day}",
                     "Tavily search is used up: daily posts have no news" if out else f"Tavily search at {used}/{limit} this month",
                     (f"The Tavily key has used {used} of {limit} searches this month. "
                      + ("Every daily post is now written without news until a new key or plan is set on Render (TAVILY_API_KEY)."
                         if out else "At about 70 searches a day it runs out within days. Set a new key or plan on Render before it does.")))


def _tavily_down(reason: str, code: int = 0) -> None:
    import notify
    if code in (401, 403):   # the key itself is refused: that needs a new key, not waiting for the month
        notify.ops_alert(f"tavily:key:{_today()[:7]}", "Tavily's key is refused" + (": Firecrawl runs the news searches"
                         if _firecrawl_covers() else ": daily posts have no news"),
                         f"Tavily refused the key ({reason}). " + ("Firecrawl runs every news search meanwhile (2 credits "
                         "each). Set a working TAVILY_API_KEY on Render, or leave Firecrawl to carry them."
                         if _firecrawl_covers() else "Posts are written without news until TAVILY_API_KEY (or "
                         "FIRECRAWL_API_KEY) on Render works."))
        return
    if _firecrawl_covers():   # once a month, for information: nothing stops
        notify.ops_alert(f"tavily:moved:{_today()[:7]}", "Tavily is used up: news searches moved to Firecrawl",
                         f"Tavily refused a search ({reason}). Firecrawl now runs the news searches (2 credits each) "
                         "until Tavily's month resets; Tavily is tried again each day. Nothing to do unless Firecrawl "
                         "runs low, which has its own alert.")
        return
    notify.ops_alert(f"tavily:down:{_today()}", "Tavily search is failing: daily posts have no news",
                     f"Tavily refused a search ({reason}). Posts are written without news until it is fixed: "
                     "check the plan's usage and TAVILY_API_KEY on Render.")


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _firecrawl_covers() -> bool:
    return bool(FIRECRAWL_API_KEY) and SEARCH_PROVIDER != "tavily"


# A refusal (a dead key, a used-up plan, a rate limit), not a bad query. A rate limit (429) is retried once and then
# hands over only that search; a dead key or a used-up month hands over the rest of the day (15 Dec 2026 audit)
REFUSED = (401, 403, 429, 432)
DAY_OUT = (401, 403, 432)
# The day Tavily last refused: Firecrawl takes the rest of that day's searches, and Tavily is tried again the next day
_TAVILY_OUT = {"day": ""}


def tavily_available() -> bool:
    return bool(TAVILY_API_KEY) and SEARCH_PROVIDER != "firecrawl" and _TAVILY_OUT["day"] != _today()


def mark_tavily_out(reason: str) -> None:
    if _firecrawl_covers():
        _TAVILY_OUT["day"] = _today()
        logging.warning(f"[News] Tavily refused ({reason}); Firecrawl takes the searches for the rest of today")


def _tavily(query: str, depth: str, num_results: int, **filters) -> dict:
    for attempt in range(2):
        response = _tavily_post(query, depth, num_results, **filters)
        if response.status_code != 429 or attempt:
            break
        time.sleep(2)   # busy, not refused: one more try before this search goes to Firecrawl
    if response.status_code in DAY_OUT:   # a dead key or a used-up month, not a bad query
        try:
            _tavily_down(f"HTTP {response.status_code}: {response.text[:160]}", response.status_code)
        except Exception:
            pass
    response.raise_for_status()
    return response.json()


def _tavily_post(query: str, depth: str, num_results: int, **filters):
    return requests.post(
        "https://api.tavily.com/search",
        json={
            "api_key": TAVILY_API_KEY,
            "query": query,
            "search_depth": depth,
            "max_results": num_results,
            "include_answer": False,   # Tavily's own summary isn't a source; see search_industry_news
            "include_raw_content": False,
            **filters,
        },
        timeout=12,
    )


# ── Firecrawl search (10 Dec 2026) ───────────────────────────────────────────────────────────────────────────
# The free Tavily plan (1,000 searches a month) runs out about two weeks into each month, and every daily post
# after that was written with no news (14 Nov, 27 Nov, 9 Dec). Firecrawl's search costs 2 credits, and its key
# already reads the lead article, so it takes over when Tavily refuses. The answer comes back in Tavily's shape,
# so the filters and the checks below treat both the same.
_TBS = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _fc_text(s, title: str = "") -> str:
    """Firecrawl's snippets are the top of a page's markdown ("# Title\\n![](data:image…)"): its plain words, without
    the title repeated at the start."""
    t = str(s or "")
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)?", " ", t)               # images, a cut-off one too
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)?", r"\1", t)            # links -> their text
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"(?m)^\s*(#{1,6}|[-*>|])\s+", "", t)
    t = re.sub(r"\*\*|__|#{2,}", "", t)
    t = " ".join(t.split())
    tt = " ".join(str(title or "").split())
    if tt and t.lower().startswith(tt.lower()):
        t = t[len(tt):].lstrip(" .:-|")
    return t


def _fc_date(s) -> str:
    """'3 days ago', 'yesterday', 'Dec 5, 2026', '5 December 2026', '2026-12-05' → '2026-12-05'; '' when unreadable."""
    s = str(s or "").strip().lower()
    if not s:
        return ""
    now = datetime.now(timezone.utc)
    from datetime import timedelta
    m = re.match(r"(\d+|an?|one)\s+(minute|min|hour|day|week|month|year)s?\s+ago", s)
    if m or s in ("yesterday", "today", "just now"):
        n = 1 if not m or m.group(1) in ("a", "an", "one") else int(m.group(1))
        unit = (m.group(2) if m else ("day" if s == "yesterday" else "minute"))
        days = {"minute": n / 1440, "min": n / 1440, "hour": n / 24, "day": n, "week": 7 * n, "month": 30 * n, "year": 365 * n}[unit]
        if s in ("today", "just now"):
            days = 0
        return (now - timedelta(days=days)).date().isoformat()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.search(r"\b([a-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", s) or re.search(r"\b(\d{1,2})\s+([a-z]{3})[a-z]*\.?,?\s+(\d{4})", s)
    if m:
        a, b, y = m.groups()
        mon, day = (a, b) if a.isalpha() else (b, a)
        if mon in _MONTHS:
            try:
                return datetime(int(y), _MONTHS[mon], int(day)).date().isoformat()
            except ValueError:
                return ""
    return ""


def _site_refused(r) -> bool:
    """Firecrawl declining one website ("we do not support this site", HTTP 403), not the key or the API failing
    (19 Dec 2026: one such page read sent the "Firecrawl is refusing requests" alert while news worked all day)."""
    return r.status_code == 403 and "not support this site" in (r.text or "").lower()


def _firecrawl_down(reason: str) -> None:
    try:
        import notify
        notify.ops_alert(f"firecrawl:down:{_today()}", "Firecrawl is refusing requests: posts may have no news",
                         f"Firecrawl refused a request ({reason}). The lead article's text, and the news searches "
                         "whenever Tavily is used up, stop until it is fixed: check the credits and FIRECRAWL_API_KEY "
                         "on Render.")
    except Exception:
        pass


# Firecrawl searches like Google: every word must match, so the templates' padding ("breaking news … 2026 business
# workplace") found nothing where "executive coaching India" found eight stories (10 Dec 2026). The date window
# does the job of "latest" and the year.
_FC_FILLER = {"breaking", "news", "latest", "recent", "biggest", "new", "this", "week", "month", "today", "development",
              "announcement", "announcements", "update", "updates", "business", "workplace"}


def _fc_query(q: str) -> str:
    words = [w for w in str(q or "").split() if w.lower().strip(",.") not in _FC_FILLER and not re.fullmatch(r"(19|20)\d\d", w)]
    return " ".join(words) or str(q or "")


def _firecrawl_search(query: str, num_results: int, **filters) -> dict:
    """Tavily's arguments in, Tavily's answer shape out: {"results": [{title, url, content, published_date}]}."""
    if not FIRECRAWL_API_KEY:
        raise RuntimeError("no FIRECRAWL_API_KEY")
    doms = list(filters.get("include_domains") or [])
    # Firecrawl's news search returns nothing with a site: filter (tested 10 Dec), so a search kept to the author's
    # sites is a web search over the same dates
    news = filters.get("topic") == "news" and not doms
    body = {"query": _fc_query(query) + (" " + " OR ".join(f"site:{d}" for d in doms) if doms else ""),
            "limit": max(1, min(int(num_results or 5), 20)), "timeout": 20000}
    if news:
        body["sources"] = [{"type": "news"}]
    tbs = _TBS.get(filters.get("time_range") or "")
    if tbs:
        body["tbs"] = tbs
    for attempt in range(2):   # the key allows about 15-25 requests a minute; 09:00 runs several profiles at once
        r = requests.post("https://api.firecrawl.dev/v2/search", headers={"Authorization": f"Bearer {FIRECRAWL_API_KEY}"},
                          json=body, timeout=15)
        if r.status_code != 429 or attempt:
            break
        time.sleep(4 + 4 * random.random())
    if r.status_code in (401, 402, 403):
        _firecrawl_down(f"search: HTTP {r.status_code}: {r.text[:160]}")
    r.raise_for_status()
    data = (r.json() or {}).get("data") or {}
    items = data if isinstance(data, list) else (data.get("news") if news else data.get("web")) or []
    out = []
    for it in items:
        title = _fc_text(it.get("title"))
        if not title or not it.get("url"):   # a bare link with no headline isn't a story the writer can cite
            continue
        out.append({"title": title, "url": it.get("url") or "",
                    "content": _fc_text(it.get("snippet") or it.get("description") or "", title),
                    "published_date": _fc_date(it.get("date")),
                    "windowed": bool(tbs)})   # the search kept to the dates itself, even where a result shows none
    return {"results": out}


def _search(query: str, depth: str, num_results: int, **filters) -> dict:
    """One search: Tavily while it answers, then Firecrawl (SEARCH_PROVIDER). A Tavily refusal hands the rest of
    the day to Firecrawl; a Tavily timeout or server error hands over this one search."""
    if tavily_available():
        try:
            return _tavily(query, depth, num_results, **filters)
        except Exception as e:
            if not _firecrawl_covers():
                raise
            code = getattr(getattr(e, "response", None), "status_code", 0)
            if code in DAY_OUT:
                mark_tavily_out(f"HTTP {code}")
    if not _firecrawl_covers():
        raise RuntimeError("no search provider: TAVILY_API_KEY and FIRECRAWL_API_KEY are unset or switched off")
    return _firecrawl_search(query, num_results, **filters)


def search_industry_news(
    industry: str,
    company_name: str,
    num_results: int = 5,
    post_type: str = "",
    extra_angles: list[str] | None = None,
    region: str = "",
    context: str = "",
    queries: list[str] | None = None,
    sites: list[str] | None = None,
) -> list[dict]:
    """region: where the author works ("India"), so the news is theirs; context: words that keep
    an ambiguous topic in the business world ("business workplace" for a person). queries: search
    phrases written for this topic the way headlines word it (autonomous.topic_queries); one is
    used as it is, without the templates, region or context, which turned a topic like "Hyperscaler
    and marketplace co-sell" into job ads and workplace reports."""
    if not (TAVILY_API_KEY or FIRECRAWL_API_KEY):
        return []

    year = datetime.now(timezone.utc).year
    phrases = [q.strip() for q in (queries or []) if isinstance(q, str) and q.strip()]
    if phrases:
        query = random.choice(phrases)
    else:
        # Pick a query template based on post type
        templates = _QUERY_TEMPLATES.get(post_type, _DEFAULT_QUERIES)
        template = random.choice(templates)

        # Add a random diversity angle to break repetition. Product-level angles
        # (e.g. "LinkedIn algorithm change", "creator monetization" for a content product)
        # join the generic pool so each product's news stays niche-appropriate.
        angle = random.choice((_PRO_ANGLES if context else _DIVERSITY_ANGLES) + [a for a in (extra_angles or []) if a])
        query = " ".join(x for x in (template.format(industry=industry, year=year), context, region, angle) if x).strip()

    # A post that reacts to news must not treat an old story as new: those
    # types search news only, from the past week. Stats may come from this
    # year's reports. Ideas, lessons and stories aren't dated, so they search
    # everything.
    if post_type in _STAT_TYPES:
        window = {"time_range": "year"}
    elif post_type in _FRESH_TYPES:
        window = {"time_range": "month"}
    elif post_type in _NEWS_TYPES or post_type not in _QUERY_TEMPLATES:
        window = {"topic": "news", "time_range": "week"}
    else:
        window = {}
    fresh = post_type in _FRESH_TYPES

    # A few more than asked for: job ads, sports, social posts and repeats are dropped after the search
    fetch = num_results + 4
    news_only = window.get("topic") == "news"

    def usable(d: dict, q: str) -> list:
        # A phrase's own words keep a story on it: "partner program overhaul OEM" brought back a
        # theme-park maintenance feature and an aero-engine earnings call
        anchors = {w for w in re.findall(r"[a-z0-9][a-z0-9-]{2,}", q.lower()) if w not in _GENERIC} if phrases else set()
        out, seen = [], set()
        for r in d.get("results", []):
            if _off_topic(r, industry):
                continue
            title = (r.get("title") or "").lower()
            body = (r.get("content") or r.get("snippet") or "")[:700].lower()
            if anchors and not (any(a in title for a in anchors) or sum(a in body for a in anchors) >= 2):
                continue
            # a "this week" search: an undated page isn't this week's news, unless the search engine kept to the dates
            if news_only and not (r.get("published_date") or r.get("windowed")):
                continue
            key = " ".join(re.findall(r"[a-z0-9]+", title)[:7])
            if key in seen:                                   # one story, syndicated to several sites
                continue
            seen.add(key)
            out.append(r)
        return out

    def gather(q: str) -> list:
        try:
            data = _search(q, "advanced", fetch, **window)
            if news_only and len(usable(data, q)) < 2:
                # A quiet week in a small niche: widen to the month rather than
                # drop the date limit.
                data = _search(q, "advanced", fetch, topic="news", time_range="month")
            elif fresh and len(usable(data, q)) < 2:
                # A take with too little from the past month: the past year, and only then anything
                data = _search(q, "advanced", fetch, time_range="year")
                if len(usable(data, q)) < 2:
                    data = _search(q, "advanced", fetch)
        except Exception:
            # Fallback: a simpler query, still recent
            try:
                data = _search(f"{industry} latest news {year}", "basic", fetch, time_range="month")
            except Exception:
                return []
        return _screen(industry, q, usable(data, q))

    # The sites the author reads come first (24 Nov 2026, Thahseen: "use a specific website"): the same search
    # kept to them, then the open web for whatever they don't cover. A quiet week on their sites widens to the
    # month there before giving up on them.
    found = []
    doms = clean_domains(sites)
    if doms:
        try:
            d = _search(query, "advanced", fetch, include_domains=doms, **window)
            if not usable(d, query) and window:
                d = _search(query, "advanced", fetch, include_domains=doms, time_range="month")
            found = _screen(industry, query, usable(d, query))
        except Exception:
            found = []
    if len(found) < num_results:
        urls = {r.get("url") for r in found}
        found += [r for r in gather(query) if r.get("url") not in urls]
    others = [q for q in phrases if q != query]
    if len(found) < 2 and others:   # too little real news for this phrase: try another of the topic's phrases
        urls = {r.get("url") for r in found}
        found += [r for r in gather(random.choice(others)) if r.get("url") not in urls]

    # Only real articles. Tavily's own AI-written summary used to lead the list as a source with no
    # link, and writers took facts from it that no page says.
    results = []
    for r in found:
        snippet = r.get("content", "") or r.get("snippet", "")
        results.append({
            "title": re.sub(r"<!--.*?-->|\s+", " ", r.get("title") or "").strip(),   # Storyboard18 titles carry "<!-- -->"
            "snippet": snippet[:600],   # more context for LLM specificity
            "url": r.get("url", ""),
            "published": (r.get("published_date") or "")[:16],
        })

    return results[:num_results]


def format_news_context(results: list[dict]) -> str:
    if not results:
        return ""
    lines = ["Real-time industry context (use specific facts, numbers, and company names from these):"]
    for i, r in enumerate(results, 1):
        source = f" ({r['url']})" if r.get("url") else ""
        when = f" — published {r['published']}" if r.get("published") else ""
        lines.append(f"\n[{i}] {r['title']}{source}{when}\n{r['snippet']}")
        if r.get("body"):   # the lead article's own text (fetch_article): exact figures and lines, not a teaser's
            lines.append(f"From the article itself:\n{r['body']}")
    return "\n".join(lines)


# ── The lead article's own text (26 Nov 2026) ────────────────────────────────────────────────────────────────
# Tavily gives the writer a title and a search snippet of a few hundred characters, so a post built on a report
# or a statistic worked from a teaser: the figure, the sample, the quotable line were often not in it. With a
# Firecrawl key, the first article of a search is fetched once (one credit), cached a week for every profile that
# meets it, and the writer and the fact check see up to NEWS_ARTICLE_CHARS of it. Without a key, or on any
# failure, nothing changes: the snippet alone, as before. FIRECRAWL_API_KEY="" switches it off.
NEWS_ARTICLE_CHARS = int(os.getenv("NEWS_ARTICLE_CHARS", "4000") or 4000)
_ARTICLE_SKIP = re.compile(r"\.(pdf|png|jpe?g|gif|mp4|zip)(\?|$)|linkedin\.com|facebook\.com|x\.com|twitter\.com|youtube\.com", re.I)


def _article_text(markdown: str, cap: int) -> str:
    """Readable prose from a page's markdown: links become their text, images, headings, tables, navigation
    fragments and one-word lines go, and the cut lands on a sentence end."""
    t = str(markdown or "")
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)              # images
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)           # links -> their text
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"(\*\*|__)(?=\S)|(?<=\S)(\*\*|__)", "", t)      # bold markers
    lines = []
    for ln in t.splitlines():
        ln = re.sub(r"^\s*(#{1,6}|[-*>|]|\d+\.)\s*", "", ln).strip(" *_|")
        if len(ln.split()) < 6 or ln.endswith(":"):              # menus, bylines, share bars, captions
            continue
        lines.append(" ".join(ln.split()))
    out = "\n".join(lines).strip()
    if len(out) > cap:
        cut = out[:cap]
        end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("? "), cut.rfind("! "))
        out = (cut[:end + 1] if end > cap // 2 else cut).rstrip()
    return out


def fetch_article(url: str) -> str:
    """The article at url as plain text, at most NEWS_ARTICLE_CHARS; "" when there is no key, the page is not an
    article, or anything fails. Never raises: a post must not wait on a page."""
    url = str(url or "").strip()
    if not FIRECRAWL_API_KEY or not url.startswith("http") or _ARTICLE_SKIP.search(url):
        return ""
    try:
        import db
        hit = db.news_pages.find_one({"url": url}, {"_id": 0, "text": 1})
        if hit is not None:
            return hit.get("text") or ""
    except Exception:
        hit = None
    text = ""
    try:
        r = requests.post("https://api.firecrawl.dev/v2/scrape",   # v1 answers 410 for newer keys (15 Dec 2026)
                          headers={"Authorization": f"Bearer {FIRECRAWL_API_KEY}"},
                          json={"url": url, "formats": ["markdown"], "onlyMainContent": True, "timeout": 15000},
                          timeout=20)
        if r.status_code == 200:
            data = (r.json() or {}).get("data") or {}
            text = _article_text(data.get("markdown") or "", NEWS_ARTICLE_CHARS)
        else:
            logging.warning(f"[News] article fetch {r.status_code} for {url[:80]}")
            if r.status_code in (401, 402, 403, 410) and not _site_refused(r):   # the key or the API, not the page:
                _firecrawl_down(f"article: HTTP {r.status_code}: {r.text[:160]}")   # from 4 Dec 2026 every fetch failed unseen
            if r.status_code in (401, 402, 403, 408, 410, 429) or r.status_code >= 500:
                return ""   # not the page's fault: try it again next time instead of caching nothing for a week
    except Exception as e:
        logging.warning(f"[News] article fetch failed for {url[:80]}: {e}")
        return ""
    try:
        import db
        db.news_pages.update_one({"url": url}, {"$set": {"url": url, "text": text, "fetched_at": datetime.now(timezone.utc)}},
                                 upsert=True)   # a failure is cached too: no retry storm on a page that will not open
    except Exception:
        pass
    return text


def enrich_lead(results: list[dict]) -> list[dict]:
    """The first real article of a search gets its text under "body". One fetch per post; the others stay snippets."""
    for r in results or []:
        if r.get("url"):
            body = fetch_article(r["url"])
            if body:
                r["body"] = body
            break
    return results


def read_pages(urls: list[str], cap: int = 30000) -> dict:
    """{url: the page's text, at most cap characters} through Firecrawl, 1 credit a page, three at a time. Pages that
    fail, PDFs and social posts are left out; {} without a key. For the morning ideas' fact check when Tavily's
    extract is used up."""
    urls = [u for u in dict.fromkeys(urls or []) if str(u or "").startswith("http") and not _ARTICLE_SKIP.search(u)]
    if not urls or not FIRECRAWL_API_KEY:
        return {}
    from concurrent.futures import ThreadPoolExecutor

    def one(u: str):
        try:
            r = requests.post("https://api.firecrawl.dev/v2/scrape", headers={"Authorization": f"Bearer {FIRECRAWL_API_KEY}"},
                              json={"url": u, "formats": ["markdown"], "onlyMainContent": True, "timeout": 15000}, timeout=25)
            if r.status_code in (401, 402, 403, 410) and not _site_refused(r):   # one unsupported site is not an outage
                _firecrawl_down(f"page read: HTTP {r.status_code}: {r.text[:160]}")
            if r.status_code == 200:
                md = ((r.json() or {}).get("data") or {}).get("markdown") or ""
                md = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", md)          # images
                md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)      # links -> their text (a URL's digits are not a source's numbers)
                return u, md[:cap]
        except Exception:
            logging.warning(f"[News] page read failed for {u[:80]}")
        return u, ""

    with ThreadPoolExecutor(3) as ex:
        return {u: t for u, t in ex.map(one, urls) if t}


# ── Credits watch ──────────────────────────────────────────────────────────────────────────────────────────────
# The live Firecrawl key ran out around 4 Dec 2026 and nothing said so: every article read failed for six days.
FIRECRAWL_LOW = int(os.getenv("FIRECRAWL_LOW_CREDITS", "1000") or 1000)


def firecrawl_credits() -> int | None:
    """Credits left on the Firecrawl key (a free call); None when it can't be read."""
    return _firecrawl_credit_check()[0]


def _firecrawl_credit_check() -> tuple:
    """(credits left or None, HTTP status or 0 when the call itself failed)."""
    try:
        r = requests.get("https://api.firecrawl.dev/v2/team/credit-usage",
                         headers={"Authorization": f"Bearer {FIRECRAWL_API_KEY}"}, timeout=12)
    except Exception:
        return None, 0
    try:
        return int(((r.json() or {}).get("data") or {}).get("remainingCredits")), r.status_code
    except Exception:
        return None, r.status_code


def firecrawl_watch() -> None:
    """Daily: warn the team when Firecrawl's credits fall below FIRECRAWL_LOW."""
    if not FIRECRAWL_API_KEY:
        return
    left, status = _firecrawl_credit_check()
    import notify
    if status in (401, 402, 403):   # the key is refused: say so every day until it's fixed (15 Dec 2026 audit)
        notify.ops_alert(f"firecrawl:key:{_today()}", "Firecrawl's key is refused: news searches and article reads fail",
                         f"Firecrawl answered HTTP {status} for the FIRECRAWL_API_KEY on Render. With Tavily also out, "
                         "every daily post is written without news. Set a working key on Render.")
        return
    if left is None or left >= FIRECRAWL_LOW:
        return
    notify.ops_alert(f"firecrawl:low:{_today()}", f"Firecrawl credits low: {left} left",
                     f"The Firecrawl key has {left} credits left. A news search costs 2 and an article read 1: about "
                     "200-500 a day with Firecrawl running every search. Top it up, or set another key as "
                     "FIRECRAWL_API_KEY on Render, before it runs out.")


def search_watch() -> None:
    """Daily, before the 09:00 IST runs: Firecrawl's credits, and Tavily's month when nothing stands behind it."""
    firecrawl_watch()
    tavily_watch()
