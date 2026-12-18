"""Daily lead search (18 Dec 2026): new leads in /sales every morning, before the 08:20 IST "Outreach today" email.

Why: every paying customer traced on 18 Dec came from a list Voyce could call or a hand-picked list (Neha Gupta and
MB Sam from a cold-call list, Sujata and Vimal from the 23 Nov trainer list with phone numbers, Thahseen from a
LinkedIn post asking for help). The 18 Dec source tests (research_notes/Lead sources for Voyce/) found two streams
worth running every day:

  phone     Google Maps listings (Firecrawl provider firecrawl-maps): CA practices, corporate-training firms, executive
            coaches and management consultancies, city by city. 87% carried an Indian mobile, about 1 credit a lead.
            They land at stage "tocall" with a WhatsApp intro written, for Rishav's permission-first WhatsApp.
  linkedin  LinkedIn posts (Firecrawl provider harvestapi, never linkedin.com itself): trainers and coaches at Indian
            events and awards, new CA or consulting practices, firms hiring for the founder's personal brand. They land
            at stage "new" with a connection note written.

Claude reads every candidate and keeps only the buyer group: owners and senior people at Indian training, coaching,
consulting, CA/tax and small IT-services firms. Students' institutes, recruiters, agencies and vendors are dropped.

Credits (Rishav, 18 Dec 2026: "we will keep the limit of 500 firecrawl credit spend each day"): DAILY_CREDITS is a hard
ceiling, checked before every call against what the day has already spent. The job also stops when the account would
fall below CREDIT_FLOOR, which keeps credits for customers' morning news searches (search.py). A normal day spends
about 70. Nothing here sends a message: WhatsApp and LinkedIn go by hand, from /sales or the morning email.

LEAD_SEARCH=0 turns it off. POST /lead-search/run (admin) runs it now; ?dry_run=1 searches and checks without saving.
"""
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import requests
from fastapi import APIRouter, Header, HTTPException

import db

logger = logging.getLogger("voyce.lead_search")
router = APIRouter()

LEAD_SEARCH = os.getenv("LEAD_SEARCH", "1") != "0"
DAILY_CREDITS = int(os.getenv("LEAD_DAILY_CREDITS", "500"))     # Rishav's ceiling, 18 Dec 2026
CREDIT_FLOOR = int(os.getenv("LEAD_CREDIT_FLOOR", "3000"))      # never below this: customers' news searches need them
PHONE_TARGET = int(os.getenv("LEAD_PHONE_TARGET", "20"))        # /sales sends at most 20 WhatsApp intros a day
MAX_MAPS_PAGES = int(os.getenv("LEAD_MAPS_PAGES", "6"))         # 10 credits a page
LINKEDIN_TARGET = int(os.getenv("LEAD_LINKEDIN_TARGET", "8"))
PER_QUERY = 25              # new posts read per LinkedIn search
IST = timezone(timedelta(hours=5, minutes=30))
API = "https://api.firecrawl.dev/v2"
BY = "Daily lead search"

# ── what to search ───────────────────────────────────────────────────────────────────────────────────────────────
# Maps: the queries that qualified best in the 18 Dec test (CA firms ~17 a page, trainers 7-10, coaches 7, consultants 6),
# walked city by city so each day mixes buyer types. HR consultancies (mostly recruiters) and software firms (export
# unverified) were left out.
MAPS_QUERIES = [
    ("chartered accountant firm in {city}", "CA & tax practice"),
    ("leadership training company in {city}", "Corporate trainer / facilitator"),
    ("executive coach in {city}", "Executive coach / trainer"),
    ("management consultant in {city}", "Management / strategy consultancy"),
    ("corporate training company in {city}", "Corporate trainer / facilitator"),
]
CITIES = ["Ahmedabad", "Mumbai", "Pune", "Bengaluru", "Gurugram", "New Delhi", "Noida", "Hyderabad", "Chennai", "Kolkata",
          "Jaipur", "Indore", "Kochi", "Chandigarh", "Nagpur", "Surat", "Vadodara", "Coimbatore", "Lucknow", "Bhubaneswar",
          "Navi Mumbai", "Thane", "Visakhapatnam", "Mysuru", "Bhopal"]
PAGES_PER_SLOT = 2          # page 2 was as good as page 1 for CA firms
# Listings that are never the buyer: dropped before Claude reads them (18 Dec test: these filled half of some pages)
DROP = re.compile(r"spoken english|ielts|toefl|pte\b|gre\b|gmat|software training|coding|computer (?:institute|class)|"
                  r"tuition|coaching (?:centre|center|classes)|academy for students|placement|recruit|staffing|manpower|"
                  r"payroll|employment agency|job consult|event planner|numerolog|astrolog|vastu|healer|healing|reiki|"
                  r"tarot|relationship coach|marriage|matrimon|dance|music|yoga|fitness|gym|driving", re.I)

# LinkedIn posts: one phrase per query (OR is ignored), 1 credit for up to 50 posts. "kind" picks the note's angle.
POST_QUERIES = [
    ("PSS2027", "event"), ("Impactful Speaker Award", "event"), ("ISTD", "event"), ("ICF India", "event"),
    ("coaching conclave", "event"),
    ("started my own practice", "new_practice"), ("started my own CA firm", "new_practice"),
    ("started my own consulting firm", "new_practice"),
    ("founders personal brand hiring", "hiring"), ("CEO personal brand hiring", "hiring"),
    ("personal brand manager hiring", "hiring"),
]
SEGMENTS = ["CA & tax practice", "Corporate trainer / facilitator", "Executive coach / trainer",
            "Management / strategy consultancy", "Boutique consultancy", "IT services / exporter",
            "Asked for LinkedIn help: hiring a LinkedIn writer"]
SOURCES = {"maps": "Daily search: Google Maps", "event": "Daily search: LinkedIn event posts",
           "new_practice": "Daily search: new practice posts", "hiring": "Daily search: hiring for founder's brand"}


def _today() -> str:
    return datetime.now(IST).date().isoformat()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _runs():
    return db._db["lead_search_runs"]


def _state() -> dict:
    return db.sales_config.find_one({"id": "lead_search_state"}, {"_id": 0}) or {"id": "lead_search_state"}


def _save_state(**fields) -> None:
    db.sales_config.update_one({"id": "lead_search_state"}, {"$set": fields}, upsert=True)


# ── the credit ceiling ───────────────────────────────────────────────────────────────────────────────────────────
class OutOfCredits(Exception):
    pass


def spent_today(day: str = "") -> int:
    doc = _runs().find_one({"day": day or _today()}, {"_id": 0, "credits": 1}) or {}
    return int(doc.get("credits") or 0)


class Budget:
    """The day's spend, read from the run log (so a second run the same day counts the first), and the account's
    balance, read once. allow(cost) says whether a call that costs about cost may run."""

    def __init__(self, day: str, balance: int | None):
        self.day, self.balance, self.spent = day, balance, spent_today(day)
        self.now = 0   # this run's spend

    def allow(self, cost: int) -> bool:
        if self.spent + cost > DAILY_CREDITS:
            return False
        if self.balance is not None and self.balance - self.now - cost < CREDIT_FLOOR:
            return False
        return True

    def charge(self, cost: int, what: str) -> None:
        self.spent += cost
        self.now += cost
        _runs().update_one({"day": self.day}, {"$inc": {"credits": cost, "calls": 1},
                                               "$push": {"log": {"$each": [{"at": _now(), "what": what[:120], "credits": cost}],
                                                                 "$slice": -200}}}, upsert=True)


def _key() -> str:
    return os.getenv("FIRECRAWL_API_KEY", "").strip()


def _balance() -> int | None:
    try:
        import search
        return search.firecrawl_credits()
    except Exception:
        return None


def _provider(budget: Budget, provider: str, capability: str, options: dict, cost: int, what: str) -> dict:
    """One Alexandria call within the budget: its data dict, or {} when it failed. Raises OutOfCredits at the ceiling."""
    if not budget.allow(cost):
        raise OutOfCredits(what)
    try:
        r = _post({"alexandria": {"provider": provider, "capability": capability, "options": options}}, 120)
        j = r.json() if r.content else {}
    except Exception as e:
        logger.warning(f"[LeadSearch] {what} failed: {type(e).__name__}: {e}")
        budget.charge(0, f"{what} (failed)")
        return {}
    al = (j.get("data") or {}).get("alexandria") or {}
    al = al[0] if isinstance(al, list) and al else al
    used = (al.get("creditsCost") if isinstance(al, dict) else None)
    used = int(used if isinstance(used, (int, float)) else (j.get("data") or {}).get("creditsCost") or (cost if r.ok else 0))
    budget.charge(used, what)
    if not r.ok or not isinstance(al, dict):
        logger.warning(f"[LeadSearch] {what}: HTTP {r.status_code} {str(j)[:200]}")
        return {}
    return al.get("data") or {}


def _post(body: dict, timeout: int, path: str = "/scrape"):
    """One Firecrawl request, waiting and retrying when its per-minute limit answers 429 (19 Dec 2026: a burst of post
    fetches hit it and came back empty). A 429 costs nothing."""
    import time
    for i in range(4):
        r = requests.post(f"{API}{path}", timeout=timeout, headers={"Authorization": f"Bearer {_key()}"}, json=body)
        if r.status_code != 429:
            return r
        time.sleep(10 * (i + 1))
    return r


def search_web(budget: Budget, query: str, what: str, limit: int = 5) -> list:
    """Web results (title, description, url) for a query within the budget: [] when it failed. 2 credits."""
    if not budget.allow(2):
        raise OutOfCredits(what)
    try:
        r = _post({"query": query, "limit": limit}, 60, "/search")
        j = r.json() if r.content else {}
    except Exception:
        budget.charge(0, f"{what} (failed)")
        return []
    budget.charge(2 if r.ok else 0, what)
    web = (j.get("data") or {}).get("web") if isinstance(j.get("data"), dict) else j.get("data")
    return [x for x in (web or []) if isinstance(x, dict)]


def scrape(budget: Budget, url: str, what: str) -> dict:
    """One web page (markdown and links) within the budget: {} when it failed. 1 credit."""
    if not budget.allow(1):
        raise OutOfCredits(what)
    try:
        r = _post({"url": url, "formats": ["markdown", "links"], "onlyMainContent": True, "timeout": 45000}, 90)
        j = r.json() if r.content else {}
    except Exception as e:
        logger.info(f"[LeadSearch] {what} failed: {type(e).__name__}")
        budget.charge(0, f"{what} (failed)")
        return {}
    data = j.get("data") or {}
    used = (data.get("metadata") or {}).get("creditsUsed")
    budget.charge(int(used) if isinstance(used, (int, float)) else (1 if r.ok else 0), what)
    return data if r.ok else {}


# ── who's already in the tracker ─────────────────────────────────────────────────────────────────────────────────
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _digits10(s: str) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return d[-10:] if len(d) >= 10 else ""


def _domain(url: str) -> str:
    u = re.sub(r"^https?://(www\.)?", "", str(url or "").lower()).split("/")[0].strip()
    return "" if u in ("", "linkedin.com", "facebook.com", "instagram.com", "google.com", "business.site") else u


def _li_id(url: str) -> str:
    m = re.search(r"linkedin\.com/(?:in|company)/([^/?#]+)", str(url or ""), re.I)
    return m.group(1).lower() if m else ""


def known() -> dict:
    """Every phone, website, LinkedIn id and name already in /sales, to skip them."""
    k = {"phone": set(), "site": set(), "li": set(), "name": set()}
    for l in db.sales_leads.find({}, {"_id": 0, "phone": 1, "firm_phone": 1, "website": 1, "linkedin": 1, "name": 1, "company": 1}):
        for f in ("phone", "firm_phone"):
            if _digits10(l.get(f)):
                k["phone"].add(_digits10(l.get(f)))
        if _domain(l.get("website")):
            k["site"].add(_domain(l.get("website")))
        if _li_id(l.get("linkedin")):
            k["li"].add(_li_id(l.get("linkedin")))
        for f in ("name", "company"):
            if len(_norm(l.get(f))) >= 6:
                k["name"].add(_norm(l.get(f)))
    return k


def indian_mobile(e164: str, local: str = "") -> str:
    """'91XXXXXXXXXX' for an Indian mobile, else ''. Digits alone can't tell: a landline with an area code starting
    7, 8 or 9 (Ahmedabad 079, Bengaluru 080, Indore 0731) has 10 digits starting 7-9 too. So when Maps gives its local
    form, that decides: mobiles are written "0XXXXX XXXXX", landlines "079 2646 1234" or "0731 410 1234" (18 Dec 2026:
    146 and 23 of 169 listings)."""
    d = re.sub(r"\D", "", str(e164 or ""))
    d = d[2:] if d.startswith("91") and len(d) == 12 else d
    if len(d) != 10 or d[0] not in "6789":
        return ""
    if str(local or "").strip() and not re.fullmatch(r"0?[6-9]\d{4}\s?\d{5}", str(local).strip()):
        return ""
    return "91" + d


def spaced(mobile: str) -> str:
    """'+91 98111 22233': the spaced form /sales reads as a mobile (a landline never takes this shape)."""
    return f"+91 {mobile[2:7]} {mobile[7:]}"


# ── Claude reads the candidates ──────────────────────────────────────────────────────────────────────────────────
CHECKER = """You pick sales leads for Voyce (voyce.co.in), an Indian app that writes a LinkedIn post every morning in a
professional's own voice, for ₹2,999 a month. The buyers are owners, partners and senior people at Indian firms of these
kinds: CA and tax practices, corporate-training and leadership-training firms, executive and leadership coaches,
boutique management/HR/strategy consultancies, and small IT-services exporters. Most are 35+ and rarely post.

Keep only real buyers. Drop: institutes that teach students (exams, spoken English, coding, tuition), recruiters,
staffing and payroll firms, marketing or LinkedIn agencies, ghostwriters, freelancers selling services, job seekers,
event organisers selling tickets, big brands and their licensees (Dale Carnegie, FranklinCovey, Blanchard, CCL, the Big
Four), life/relationship/spiritual coaches, and anyone outside India. When unsure, drop.
Never invent a fact. Return ONLY JSON."""


def _check(prompt: str, max_tokens: int = 6000) -> list:
    try:
        from llm import generate_json, CLAUDE_EDIT_MODEL
        out = generate_json(prompt, system=CHECKER, max_tokens=max_tokens, temperature=0.2, model=CLAUDE_EDIT_MODEL,
                            effort="low")
    except Exception as e:
        logger.warning(f"[LeadSearch] the checker failed: {type(e).__name__}: {e}")
        return []
    items = out.get("items") if isinstance(out, dict) else None
    return [i for i in (items or []) if isinstance(i, dict)]


def check_places(places: list) -> dict:
    """{index: verdict} for Maps places: keep, segment, the owner's name when the listing names a person."""
    if not places:
        return {}
    rows = "\n".join(f"{i}. {p.get('name', '')} | {', '.join(p.get('categories') or [])} | {p.get('address', '')} | "
                     f"{_domain(p.get('website'))} | {p.get('review_count') or 0} reviews" for i, p in enumerate(places))
    prompt = (f"Google Maps listings in India. For each, decide if it is a buyer.\n\n{rows}\n\n"
              'Return {"items": [{"i": <number>, "keep": true|false, "segment": one of ' + json.dumps(SEGMENTS[:6]) +
              ', "owner": "the person\'s name ONLY when the listing itself names one (e.g. \\"CA Murli Chandak\\", '
              '\\"Nimit B Shah & Co\\" -> \\"Nimit B Shah\\"), else empty", "why": "a few words"}]}')
    return {int(v["i"]): v for v in _check(prompt) if str(v.get("i", "")).isdigit()}


def check_posts(posts: list) -> dict:
    """{index: verdict} for LinkedIn posts: keep, in India, the trigger, who they are, and the connection note."""
    if not posts:
        return {}
    rows = "\n\n".join(f"{i}. AUTHOR: {p['author']} | {p['headline']}\nPOSTED: {p['date']} | SEARCH: {p['kind']}\n"
                       f"POST: {p['text'][:700]}" for i, p in enumerate(posts))
    prompt = (f"LinkedIn posts found by search. For each, decide if the author (or, for a hiring post, the hiring firm's "
              f"founder) is a buyer in India with a real, recent reason to want LinkedIn help now.\n\n{rows}\n\n"
              'Return {"items": [{"i": <number>, "keep": true|false, "in_india": true|false, "segment": one of ' +
              json.dumps(SEGMENTS) + ', "role": "their role, from the headline", "company": "their firm, if named", '
              '"city": "if stated, else empty", "trigger": "one line: what happened, with the date if given", '
              '"fit": "high" or "medium"}]}')
    return {int(v["i"]): v for v in _check(prompt, max_tokens=9000) if str(v.get("i", "")).isdigit()}


def clean_firm(name: str) -> str:
    """A Maps listing's name without the keywords sellers add ("Stalwart Learning - Corporate Training Company in
    India" -> "Stalwart Learning")."""
    n = re.split(r"\s+[-|–—:]\s+|\s*\|\s*", str(name or "").strip())[0].strip(" ,.-")
    return n[:80] or str(name or "").strip()[:80]


# ── the two streams ──────────────────────────────────────────────────────────────────────────────────────────────
def _slots() -> list:
    return [(q, seg, city) for city in CITIES for q, seg in MAPS_QUERIES]


def maps_stream(budget: Budget, seen: dict, want: int) -> tuple:
    """(leads, pages searched). Walks the city-by-query slots where yesterday stopped, two pages each."""
    st = _state()
    slots = _slots()
    pos, cursor = int(st.get("maps_pos") or 0) % len(slots), str(st.get("maps_cursor") or "")
    leads, pages = [], 0
    while len(leads) < want and pages < MAX_MAPS_PAGES:
        q, seg, city = slots[pos]
        query = q.format(city=city)
        opts = {"query": query, "country": "in", "include_opening_hours": False, **({"cursor": cursor} if cursor else {})}
        data = _provider(budget, "firecrawl-maps", "businesses/search", opts, 10, f"maps: {query} {cursor or '0'}")
        pages += 1
        places = []
        for p in data.get("results") or []:
            mob = indian_mobile(p.get("phone_e164") or p.get("phone"), p.get("phone") if p.get("phone_e164") else "")
            text = f"{p.get('name', '')} {' '.join(p.get('categories') or [])}"
            if (not mob or DROP.search(text) or p.get("business_status") in ("permanently_closed", "temporarily_closed")
                    or mob[2:] in seen["phone"] or (_domain(p.get("website")) and _domain(p.get("website")) in seen["site"])
                    or _norm(p.get("name")) in seen["name"]):
                continue
            seen["phone"].add(mob[2:])
            if _domain(p.get("website")):
                seen["site"].add(_domain(p.get("website")))
            places.append({**p, "_mobile": mob, "_seg": seg, "_city": city, "_query": query})
        verdicts = check_places(places)
        for i, p in enumerate(places):
            v = verdicts.get(i) or {}
            if not v.get("keep"):
                continue
            seg = v.get("segment") if v.get("segment") in SEGMENTS else p["_seg"]
            leads.append(_maps_lead(p, seg, str(v.get("owner") or "").strip()[:80], str(v.get("why") or "")[:120]))
        # next page of this slot, else the next slot
        nxt = str(data.get("next_cursor") or "")
        if data.get("has_more") and nxt and int(nxt) < 20 * PAGES_PER_SLOT:
            cursor = nxt
        else:
            pos, cursor = (pos + 1) % len(slots), ""
        _save_state(maps_pos=pos, maps_cursor=cursor)
    return leads, pages   # a page's extra leads are kept: /sales holds them for the next days' intros


def _maps_lead(p: dict, segment: str, owner: str, why: str) -> dict:
    firm, city = clean_firm(p.get("name")), p["_city"]
    return {"stream": "maps", "id": f"ls-m-{_norm(firm)[:40]}-{p['_mobile'][-4:]}", "name": owner or firm, "company": firm,
            "role": "Owner / partner" if owner else "", "city": city, "segment": segment, "phone": "",
            "firm_phone": spaced(p["_mobile"]), "website": str(p.get("website") or "")[:300], "linkedin": "", "email": "",
            "stage": "tocall", "research_url": str(p.get("maps_url") or "")[:500],
            "signal": f"Google Maps: {', '.join(p.get('categories') or [])[:120]}; {p.get('review_count') or 0} reviews; {why}",
            "address": str(p.get("address") or "")[:200], "person": owner, "why": f"{segment} listed on Google Maps in {city}",
            "facts_url": str(p.get("website") or ""), "channel": "whatsapp", "message_head": "", "message": ""}


def linkedin_stream(budget: Budget, seen: dict, want: int) -> tuple:
    """(leads, searches). Each query for the last week's posts, newest first; posts already read are skipped, and at
    most PER_QUERY new ones a query are read, so the first run's check stays small."""
    st = _state()
    read = set(st.get("posts_read") or [])
    posts, searches = [], 0
    for q, kind in POST_QUERIES:
        data = _provider(budget, "harvestapi", "linkedin/search-posts",
                         {"search": q, "postedLimit": "week", "sortBy": "date"}, 2, f"posts: {q}")
        searches += 1
        fresh = 0
        for e in data.get("elements") or []:
            if fresh >= PER_QUERY:
                break
            a = e.get("author") or {}
            pid, url = str(e.get("id") or ""), str(a.get("linkedinUrl") or "")
            if not pid or pid in read or a.get("type") == "company" or not _li_id(url):
                continue
            read.add(pid)
            if _li_id(url) in seen["li"]:
                continue
            fresh += 1
            posts.append({"pid": pid, "author": str(a.get("name") or "")[:80], "headline": str(a.get("info") or "")[:160],
                          "li": url.split("?")[0], "post": str(e.get("linkedinUrl") or "")[:500],
                          "date": str((e.get("postedAt") or {}).get("date") or "")[:10], "text": str(e.get("content") or ""),
                          "kind": kind, "query": q})
    _save_state(posts_read=list(read)[-3000:])
    leads = []
    for start in range(0, len(posts), 30):
        if len(leads) >= 2 * want:
            break
        batch = posts[start:start + 30]
        verdicts = check_posts(batch)
        for i, p in enumerate(batch):
            v = verdicts.get(i) or {}
            if not (v.get("keep") and v.get("in_india")) or _li_id(p["li"]) in seen["li"]:
                continue
            seen["li"].add(_li_id(p["li"]))
            leads.append(_post_lead(p, v))
    leads.sort(key=lambda l: l["fit"] != "high")
    return leads[:want], searches


def _post_lead(p: dict, v: dict) -> dict:
    seg = v.get("segment") if v.get("segment") in SEGMENTS else ("Asked for LinkedIn help: hiring a LinkedIn writer"
                                                                 if p["kind"] == "hiring" else "Executive coach / trainer")
    return {"stream": p["kind"], "id": f"ls-l-{_li_id(p['li'])[:60]}", "name": p["author"], "company": str(v.get("company") or "")[:160],
            "role": str(v.get("role") or p["headline"])[:160], "city": str(v.get("city") or "")[:80], "segment": seg,
            "phone": "", "firm_phone": "", "website": "", "linkedin": p["li"][:300], "email": "", "stage": "new",
            "research_url": p["post"], "fit": v.get("fit") or "medium",
            "signal": f"LinkedIn post, {p['date']}: {str(v.get('trigger') or '')[:200]}",
            "address": "", "person": p["author"], "why": str(v.get("trigger") or "")[:200], "channel": "linkedin",
            "facts": f"Post by {p['author']} ({p['headline']}):\n{p['text']}", "facts_url": p["post"],
            "message_head": "", "message": ""}


# ── the messages ─────────────────────────────────────────────────────────────────────────────────────────────────
NO_MESSAGE = {"whatsapp": "No WhatsApp message passed the checks (no facts about the firm to write from). Call the "
                          "firm's line, or write one by hand from their website.",
              "linkedin": "No connection note passed the checks. Read their post and write one by hand."}


def write_messages(budget: Budget, leads: list, keep: bool = True) -> None:
    """Each lead's first message, written from its own facts (outreach_writer): the firm's website for a WhatsApp
    intro, the person's post for a LinkedIn note. A lead whose message fails the checks gets none: no template."""
    import outreach_writer as W
    for l in leads:
        if l.get("facts") is None:
            try:
                if l["channel"] == "whatsapp":
                    l["facts"] = W.site_facts(budget, l.get("facts_url"))
                    if len(l["facts"]) < 80:   # no website, or an empty one: what the web says about them
                        l["facts"] = W.web_facts(budget, l.get("person"), l.get("company"), l.get("city"), l.get("segment"))
                else:
                    l["facts"] = W.post_facts(budget, l.get("research_url"))
            except OutOfCredits:
                l["facts"] = ""
    out = W.write([{"id": l["id"], "channel": l["channel"], "person": l.get("person") or "", "firm": l.get("company"),
                    "role": l.get("role"), "city": l.get("city"), "segment": l.get("segment"), "why": l.get("why"),
                    "facts": l.get("facts") or ""} for l in leads], keep=keep)
    for l, r in zip(leads, out):
        if r["ok"]:
            l["message_head"] = "WhatsApp:" if l["channel"] == "whatsapp" else "LinkedIn note (Premium, ≤300):"
            l["message"], l["message_status"], l["message_fact"] = r["message"], "ok", r["fact"]
            if r["person"] and not l.get("person"):    # the founder named on their own site
                l["person"], l["name"], l["role"] = r["person"], r["person"][:120], l.get("role") or "Founder / owner"
        else:
            l["message_head"], l["message"] = "Next step:", NO_MESSAGE[l["channel"]]
            l["message_status"], l["message_problems"] = "needs_message", r["problems"][:6]


# ── saving ───────────────────────────────────────────────────────────────────────────────────────────────────────
def save(leads: list, today: str = "") -> int:
    """Add the leads to /sales (stage tocall or new, due today), each with its message in the notes. Returns how many."""
    today = today or _today()
    if not leads:
        return 0
    have = {d["id"] for d in db.sales_leads.find({"id": {"$in": [l["id"] for l in leads]}}, {"id": 1})}
    top = max([int(x["priority"]) for x in db.sales_leads.find({}, {"priority": 1}) if str(x.get("priority", "")).isdigit()] or [0])
    total = db.sales_leads.count_documents({}) + len(leads)
    now, n = _now(), 0
    for l in leads:
        if l["id"] in have:
            continue
        top += 1
        src = SOURCES.get(l["stream"], "Daily search") + f" ({datetime.fromisoformat(today).strftime('%d %b')})"
        notes = (f"Priority #{top} of {total} ({src}{'; fit ' + l['fit'] if l.get('fit') else ''})\n"
                 f"Signal: {l['signal']}\n"
                 + (f"Address: {l['address']}\n" if l.get("address") else "")
                 + (f"Listing/post: {l['research_url']}\n" if l.get("research_url") else "")
                 + f"\n{l['message_head']}\n{l['message']}")[:3990]
        doc = {"id": l["id"], "name": l["name"][:120], "role": l["role"][:160], "company": l["company"][:160],
               "city": l["city"][:80], "linkedin": l["linkedin"], "website": l["website"], "phone": l["phone"],
               "firm_phone": l["firm_phone"], "email": l["email"], "source": src, "segment": l["segment"], "stage": l["stage"],
               "next_due": today, "notes": notes, "research_url": l["research_url"], "lost_reason": "", "meeting_at": "",
               "dm_at": "", "lookup": "", "lookup_note": "", "lookup_at": "", "owner": "", "owner_name": "", "created_by": "",
               "created_at": now, "updated_at": now, "priority": top, "daily_search": today,
               "message_status": l.get("message_status", ""), "message_fact": l.get("message_fact", ""),
               "message_problems": l.get("message_problems", []), "facts_url": l.get("facts_url", ""),
               "history": [{"at": now, "by": None, "by_name": BY, "kind": "created", "stage": l["stage"],
                            "text": f"Added by the daily lead search: {l['signal'][:200]}"}]}
        db.sales_leads.insert_one(doc)
        n += 1
    return n


# ── the run ──────────────────────────────────────────────────────────────────────────────────────────────────────
def run(force: bool = False, dry_run: bool = False) -> dict:
    """Today's search: the phone stream first, then LinkedIn, within the budget. Once a day unless forced."""
    today = _today()
    if not (LEAD_SEARCH or force):
        return {"ran": False, "why": "off (LEAD_SEARCH=0)"}
    if not _key():
        return {"ran": False, "why": "no FIRECRAWL_API_KEY"}
    if not force and not dry_run:   # the scheduled run, once a day (one server, so no race)
        if (_runs().find_one({"day": today}, {"_id": 0, "started": 1}) or {}).get("started"):
            return {"ran": False, "why": "already ran today"}
        _runs().update_one({"day": today}, {"$set": {"started": _now()}}, upsert=True)
    budget = Budget(today, _balance())
    seen = known()
    out = {"ran": True, "day": today, "dry_run": dry_run, "phone": 0, "linkedin": 0, "maps_pages": 0, "post_searches": 0}
    leads = []
    try:
        phone, out["maps_pages"] = maps_stream(budget, seen, PHONE_TARGET)
        leads += phone
        li, out["post_searches"] = linkedin_stream(budget, seen, LINKEDIN_TARGET)
        leads += li
    except OutOfCredits as e:
        out["stopped"] = f"credit limit reached before: {e}"
        logger.info(f"[LeadSearch] stopped at the credit limit ({budget.spent} spent today)")
    write_messages(budget, leads, keep=not dry_run)   # a dry run remembers no sentences
    out["messages_ok"] = sum(1 for l in leads if l.get("message_status") == "ok")
    out["needs_message"] = sum(1 for l in leads if l.get("message_status") == "needs_message")
    out["phone"] = sum(1 for l in leads if l["stream"] == "maps")
    out["linkedin"] = len(leads) - out["phone"]
    out["saved"] = 0 if dry_run else save(leads, today)
    out["credits_this_run"], out["credits_today"] = budget.now, budget.spent
    if dry_run:
        out["leads"] = [{k: l.get(k) for k in ("id", "name", "company", "city", "segment", "stage", "signal", "message",
                                                "message_status", "message_problems")} for l in leads]
    else:
        _runs().update_one({"day": today}, {"$set": {"finished": _now(), "result": {k: v for k, v in out.items() if k != "leads"}}},
                           upsert=True)
    logger.info(f"[LeadSearch] {out['phone']} phone + {out['linkedin']} LinkedIn leads, {budget.now} credits")
    return out


def daily() -> None:
    """The scheduler's entry (07:30 IST): never raises."""
    try:
        run()
    except Exception:
        logger.exception("[LeadSearch] the daily run failed")


# ── admin ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _admin(x_token: str | None) -> dict:
    import sales
    user = sales._team_user(x_token)
    if not sales._is_admin(user):
        raise HTTPException(status_code=403, detail="Admins only.")
    return user


@router.post("/lead-search/run")
def run_now(dry_run: int = 0, x_token: str = Header(None)):
    """Run today's search now (admin). dry_run=1 searches and checks, and saves nothing (credits are still spent)."""
    _admin(x_token)
    return run(force=True, dry_run=bool(dry_run))


@router.get("/lead-search/status")
def status(x_token: str = Header(None)):
    """The last 14 days: credits spent and leads added (admin)."""
    _admin(x_token)
    days = list(_runs().find({}, {"_id": 0, "log": 0}).sort("day", -1).limit(14))
    q, _, city = _slots()[int(_state().get("maps_pos") or 0) % len(_slots())]
    return {"limit": DAILY_CREDITS, "floor": CREDIT_FLOOR, "spent_today": spent_today(), "days": days,
            "next_maps_search": q.format(city=city)}
