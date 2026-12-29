import base64
import os
import re
import secrets
import threading
from html import escape as html_escape
import logging
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, UploadFile, File, Header, Form, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, JSONResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field, field_validator
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.triggers.cron import CronTrigger

# Load backend/.env explicitly BEFORE importing local modules, so config is correct
# no matter which directory uvicorn is launched from. Running from the repo root
# would otherwise pick up the root .env (different key names, missing backend-only
# settings) and cause every authenticated request to 401. load_dotenv does not
# override real host env vars, so production (Render) is unaffected.
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from processor import process_input
from generator import generate_content, author_rules, RULES_NOTE, past_post_gist, SOURCE_RULES
from company import save_company, get_company, list_companies, delete_company, toggle_company, update_company, save_linkedin_data, set_scheduled_type, valid_tz, DEFAULT_TZ
from autonomous import run_for_company, get_post_log, update_post_engagement
from linkedin_data import parse_linkedin_upload, parse_pasted_posts, parse_post_screenshots
import linkedin as li
import report_charts
import infographics
import auth as auth_module
import hook_card
import payments
import partners
import partner_panel
import branding
import llm
import ratelimit
import db
import sales
import analytics
import meta_ads
import notes
import write_drafts
import author_photos
import work_media
from pymongo.errors import DuplicateKeyError

logging.basicConfig(level=logging.INFO)
# No public /docs or /openapi.json: the frontend never uses them, and they hand
# anyone a complete map of every route.
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(sales.router)   # the team's outreach tracker, /sales/*
import outreach
app.include_router(outreach.router)   # the morning "Outreach today" email and its Mark-sent links (16 Dec 2026)
import lead_search
app.include_router(lead_search.router)   # the daily lead search, /lead-search/* (18 Dec 2026)
app.include_router(notes.router)   # what Voyce knows about each author: weekly question, notes, talks
app.include_router(author_photos.router)   # photos of the author for "Your photo" images
app.include_router(work_media.router)   # their campaign, results, award and team pictures, used when a post is about them
app.include_router(partner_panel.router)   # a partner's team panel (/partner/api/*) and Voyce's partner view
import draft_pictures
app.include_router(draft_pictures.router)   # a waiting draft's picture, changed from the Queue (24 Nov 2026)
import draft_styles
app.include_router(draft_styles.router)   # a waiting draft in another style: More story, Bolder, Warmer, Shorter
import steer
app.include_router(steer.router)          # a brief, free-text push-back and "Make it a rule" (26 Nov 2026)
import sample_requests
app.include_router(sample_requests.router)   # POST /sample: free sample posts, the profile's lead magnet

# Set ALLOWED_ORIGINS=https://yourdomain.com (comma-separated) in production
_allowed_origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
if _allowed_origins == ["*"]:
    logging.warning(
        "CORS is open to ALL origins because ALLOWED_ORIGINS is unset. "
        "Set ALLOWED_ORIGINS to your real domain(s) before serving production traffic."
    )
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Partners (partners.py): a request on a partner's address runs as that partner. Added last, so it runs first.
_PARTNER_BLOCKED = ("/payments",)   # a partner's clients never pay Voyce: the partner bills them
# Voyce's own marketing, legal and team pages: not on a partner's address
_PARTNER_HIDDEN = ("/voice-check", "/sample", "/how-to-not-sound-like-ai-on-linkedin", "/about", "/contact", "/refund",
                   "/refunds", "/cancellation", "/shipping", "/delivery", "/pricing", "/sales", "/llms.txt",
                   "/waitlist", "/analytics", "/emails", "/blog", "/best-ai-linkedin-ghostwriters", "/voyce-vs-",
                   "/taplio-alternative", "/linkedin-ghostwriter-cost", "/for/")
# The partner's own files (frontend/<partner assets>/): its landing page and its Terms and Privacy
_PARTNER_OWN = {"/": "landing.html", "/terms": "terms.html", "/privacy": "privacy.html"}


# ── Search engines ────────────────────────────────────────────────────────────
# The public pages, with the date each last changed in a way a reader would notice
# (for sitemap.xml: Google and Bing trust lastmod only while it stays accurate).
SITE_URL = "https://voyce.co.in"
PUBLIC_PAGES = {
    "/": "2026-12-05",
    "/pricing": "2026-12-05",
    "/blog": "2026-12-05",
    "/best-ai-linkedin-ghostwriters-for-consultants": "2026-12-05",
    "/voyce-vs-chatgpt": "2026-12-05",
    "/taplio-alternative": "2026-12-05",
    "/linkedin-ghostwriter-cost-india": "2026-12-05",
    "/for/consultants": "2026-12-05",
    "/voice-check": "2026-11-01",
    "/sample": "2026-12-05",
    "/how-to-not-sound-like-ai-on-linkedin": "2026-11-01",
    "/about": "2026-12-05",
    "/contact": "2026-12-05",
    "/privacy": "2026-11-06",
    "/terms": "2026-10-18",
    "/refund": "2026-10-18",
    "/shipping": "2026-10-18",
}
# Signed-in screens and one-time links: reachable, never listed in search results.
_NOINDEX = ("/tool", "/setup", "/onboarding", "/login", "/signup", "/sales", "/approve/", "/connect/", "/auth/",
            "/emails/", "/ig/", "/capture/", "/review/")


@app.middleware("http")
async def _search_engines(request: Request, call_next):
    """The site has one address: a public page asked for on voyce-1.onrender.com moves to
    voyce.co.in, and anything else there is kept out of search results, as are the app's own
    screens. HEAD (link checkers, some preview bots) gets a page's headers instead of a 405."""
    host = (request.headers.get("host") or "").split(":")[0].lower()
    path = request.url.path
    other_host = host.endswith(".onrender.com")
    if other_host and request.method in ("GET", "HEAD") and path in PUBLIC_PAGES:
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"{SITE_URL}{path}{query}", status_code=301)
    head = request.method == "HEAD" and not path.startswith("/static/")
    if head:
        request.scope["method"] = "GET"
    response = await call_next(request)
    if other_host or path.startswith(_NOINDEX):
        response.headers["X-Robots-Tag"] = "noindex"
    if head:
        async for _ in response.body_iterator:   # drained, not sent: HEAD has no body
            pass
        return Response(status_code=response.status_code, headers=dict(response.headers))
    return response


@app.middleware("http")
async def _partner_context(request: Request, call_next):
    partner = partners.for_host(request.headers.get("host", ""))
    token = partners.set_current(partner)
    try:
        if partner:
            path = request.url.path
            if path.startswith(_PARTNER_BLOCKED) or path.startswith(_PARTNER_HIDDEN):
                return _partner_not_found(request, partner)
            if path == "/analytics.js":   # Voyce's analytics never see a partner's visitors
                return Response("", media_type="application/javascript")
            if path in _PARTNER_OWN and request.method in ("GET", "HEAD"):
                page = branding.partner_file(_PARTNER_OWN[path], partner)
                if page is None:
                    return _partner_not_found(request, partner)
                return HTMLResponse(page, headers={"Cache-Control": "no-cache"})
            if path == "/robots.txt":
                # its share image and icons too: LinkedIn's preview bot obeys robots.txt (and /?utm_… links)
                return PlainTextResponse(
                    "User-agent: *\nAllow: /$\nAllow: /?\nAllow: /terms\nAllow: /privacy\n"
                    f"Allow: /static/{partner['assets']}/\nDisallow: /\n\n"
                    f"Sitemap: {partners.base_url(partner)}/sitemap.xml\n")
            if path == "/sitemap.xml":
                urls = "".join(f"<url><loc>{partners.base_url(partner)}{u}</loc></url>" for u in ("/", "/terms", "/privacy"))
                return Response('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/'
                                f'schemas/sitemap/0.9">{urls}</urlset>', media_type="application/xml")
        return await call_next(request)
    finally:
        partners.reset_current(token)


@app.middleware("http")
async def _visitor_context(request: Request, call_next):
    """The browser behind this request, for the Meta events it can set off (meta_ads.py)."""
    token = meta_ads.set_visitor(request)
    try:
        return await call_next(request)
    finally:
        meta_ads.reset_visitor(token)


# The forms anyone can post to, and the most each may send: a few huge bodies used to be read whole into the
# small server's memory, and stored (security review, 3 Nov 2026)
_PUBLIC_POSTS = ("/waitlist", "/partner/waitlist", "/voice-check", "/sample", "/approve/", "/emails/", "/ig/")
_PUBLIC_MAX_BYTES = 256 * 1024
# The weekly capture page sends one photo per request, shrunk on the phone first (capture.py)
_CAPTURE_POSTS, _CAPTURE_MAX_BYTES = ("/capture/",), int(2.5 * 1024 * 1024)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    """Baseline browser protections on every response, static files included. Registered after the other
    middleware so it wraps them all: a partner's landing page, robots and 404s return from _partner_context
    early, and used to go out without these. No CSP yet: Clerk and Razorpay load scripts and frames from their
    own domains, so a policy needs tuning against the live pages first."""
    if request.method == "POST" and request.url.path.startswith(_PUBLIC_POSTS + _CAPTURE_POSTS):
        cap = _CAPTURE_MAX_BYTES if request.url.path.startswith(_CAPTURE_POSTS) else _PUBLIC_MAX_BYTES
        try:
            too_big = int(request.headers.get("content-length") or 0) > cap
        except ValueError:
            too_big = True
        if too_big:
            return JSONResponse({"detail": "That's too much text to send at once."}, status_code=413)
    response = await call_next(request)
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def _partner_not_found(request: Request, partner: dict):
    if "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(branding.file("404.html", partner), status_code=404,
                            headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex"})
    return JSONResponse({"detail": "Not found"}, status_code=404)


@app.exception_handler(StarletteHTTPException)
async def _not_found_page(request: Request, exc: StarletteHTTPException):
    """A browser that lands on a page that doesn't exist gets a page, not {"detail": "Not Found"};
    the app's own fetches (which don't ask for HTML) keep the JSON they read."""
    if exc.status_code == 404 and "text/html" in request.headers.get("accept", "") and partners.current():
        return _partner_not_found(request, partners.current())
    if exc.status_code == 404 and "text/html" in request.headers.get("accept", ""):
        return FileResponse(os.path.join(frontend_path, "404.html"), status_code=404,
                            headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex"})
    return await http_exception_handler(request, exc)

frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")


class _RevalidatingStatic(StaticFiles):
    """A deploy has to be visible on the next ordinary reload.

    app.js is pinned behind a hand-written `?v=NN` query string, so any deploy
    where nobody remembers to bump the number can serve stale JS to a returning
    browser. `no-cache` does not mean "do not store", it means "revalidate before
    reuse": the browser still keeps the file and still gets a cheap 304 when it
    has not changed, but a changed file is picked up on the next ordinary reload
    with no hard refresh and no version stamp left to maintain.
    """

    async def get_response(self, path, scope):
        partner = partners.current()
        path = path.replace("\\", "/")   # Starlette joins with the OS separator
        low = path.lower().rstrip(". ")   # "Partners/…", "landing.HTML", "landing.html." name the same file on Windows
        if low.startswith("partners/") and (not partner or not low.startswith(partner["assets"] + "/")
                                            or ".htm" in low.rsplit("/", 1)[-1]):
            # a partner's files only on its own address, and its pages only at /, /terms and /privacy
            raise HTTPException(status_code=404)
        if partner and not low.startswith("partners/") and (
                low.endswith((".html", ".htm", ".txt", ".md", ".xml")) or low.startswith(("home/", "proof-", "og-image"))):
            # Voyce's own pages (pricing, terms), its llms.txt and its landing and share images, which loaded raw
            # on a partner's address (4 Nov 2026 launch audit). The app's pages have their own routes.
            raise HTTPException(status_code=404)
        if partner and path.endswith((".js", ".css")) and not path.startswith("partners/"):
            full = os.path.join(frontend_path, path)
            if os.path.isfile(full) and os.path.realpath(full).startswith(os.path.realpath(frontend_path)):
                return Response(branding.file(path, partner), headers={"Cache-Control": "no-cache"},
                                media_type="application/javascript" if path.endswith(".js") else "text/css")
        response = await super().get_response(path, scope)
        if path.endswith((".js", ".css")):
            # Moving between Queue, Write and Settings re-asked for every script and style, 0.4 s each (2 Dec 2026
            # UX audit: a warm reload was slower than a cold one). Within 10 minutes the browser uses its copy at
            # once and checks for a new one in the background, so a deploy still lands on the next load after that.
            response.headers["Cache-Control"] = "max-age=0, stale-while-revalidate=600"
        elif path.endswith((".html", ".svg")):
            response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", _RevalidatingStatic(directory=frontend_path), name="static")


def _page(name: str):
    """An app page, served with the same revalidate-don't-trust rule as /static —
    otherwise a cached shell can outlive the JS it is supposed to load. On a partner's address, in its look."""
    partner = partners.current()
    if partner:
        return HTMLResponse(branding.file(name, partner), headers={"Cache-Control": "no-cache"})
    return FileResponse(os.path.join(frontend_path, name),
                        headers={"Cache-Control": "no-cache"})

# ── Scheduler ────────────────────────────────────────────────────────────────
# APScheduler's defaults drop any run that starts more than 1s late, and one
# autopilot run takes 30–120s, so profiles sharing a post time were silently
# skipped once the pool filled. Allow an hour of lateness, collapse a backlog
# into one run, and keep the pool small so parallel carousel renders can't
# exhaust memory.
scheduler = BackgroundScheduler(
    executors={"default": ThreadPoolExecutor(4)},
    job_defaults={"misfire_grace_time": 3600, "coalesce": True, "max_instances": 1},
)
scheduler.start()


def _as_naive_local(dt: datetime) -> datetime:
    """Normalize an (optionally tz-aware) datetime to naive local time."""
    if dt.tzinfo:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def _require_user(x_token: str = Header(None)):
    user = auth_module.get_user_by_token(x_token or "")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    partner = partners.seat_missing(user)
    if partner:
        # Invite-only, on the server: an uninvited sign-up or a removed client can't write, connect LinkedIn or
        # publish through any route (only /generate checked this before the 3 Nov 2026 security review).
        # /auth/me and the invite join (partner_panel) look the user up themselves, so joining still works.
        raise HTTPException(status_code=402, detail=partners.seat_needed_detail(partner))
    llm.usage_owner.set((user["id"], user.get("partner_id")))   # what this request's AI calls cost, and for whom
    return user


def _check_gen_limit(user: dict):
    info = auth_module.get_gen_info(user["id"])
    if info["limit"] != -1 and info["used"] >= info["limit"]:
        if info.get("plan") == "partner":
            p = partners.get(info.get("partner"))
            if info.get("seat") != "active":
                raise HTTPException(status_code=402, detail=(
                    f"SEAT_NEEDED:Your account doesn't have a {p['brand']} seat yet. "
                    f"Ask {p['company_short']} to invite you."))
            r = datetime.fromisoformat(info["refills_at"])
            refill = f"{r.day} {r.strftime('%b')}"
            raise HTTPException(status_code=402, detail=(
                f"PASS_LIMIT_REACHED:You've used this month's {info['limit']} drafts. They refill on {refill}."))
        if info.get("plan") == "pro":
            # An India plan with its generations used up — not a free account.
            ap = info.get("autopay") or {}
            if ap.get("on") and ap.get("next_charge_at"):
                r = datetime.fromisoformat(ap["next_charge_at"])
                raise HTTPException(status_code=402, detail=(
                    f"PASS_LIMIT_REACHED:You've used this month's {info['limit']} generations. "
                    f"They refill on {r.day} {r.strftime('%b')}, when your plan renews."))
            raise HTTPException(status_code=402, detail=(
                f"PASS_LIMIT_REACHED:You've used this pass's {info['limit']} generations. "
                "Renew to get more — renewing early adds to the days you have left."))
        raise HTTPException(status_code=402, detail="LIMIT_REACHED")


_AI_PICTURE_FORMATS = ("concept", "photo_card", "scene", "notebook", "explainer")   # drawn by the image model, counted per plan
# (the quote on an object is set by Voyce on a blank photo since 2 Dec 2026, object_card.py: not counted)


def _ai_pictures_used_message(info: dict) -> str:
    n = info.get("ai_limit", 0)
    if info.get("plan") == "partner":
        return f"You've used this month's {n} AI picture{'' if n == 1 else 's'}."
    if info.get("plan") == "pro":
        return f"You've used the {n} AI picture{'' if n == 1 else 's'} in this pass."
    return f"Free accounts include {n} AI picture{'' if n == 1 else 's'}, and it's been used."


def _rate_limit(key: str, limit: int, window: float = 60.0):
    """Coarse per-key throttle for cost-incurring / abuse-prone endpoints.
    Raises 429 when exceeded. Complements _check_gen_limit (which caps free
    users by total gens but leaves Pro users and non-gen LLM calls unbounded)."""
    if not ratelimit.allow(key, limit, window):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a minute and try again.",
        )


# What each plan may spend per day on features that cost Gemini and Tavily
# money without using a generation. Previews and idea lists share one pool:
# each runs a paid news search and a writing call. Free accounts have no pool
# — their previews and idea lists come out of the 5 free generations instead.
#                 (free, India pass, Pro)
# (free, India pass, International Pro). International Pro is sold as unlimited: its 200
# is a fair-use backstop that stops a script or a stuck page from running up AI and
# news-search costs, far above what a person uses in a day.
FAIR_USE_DAILY = 200
DAILY_LIMITS = {
    "drafts":    (None, None, FAIR_USE_DAILY),   # Free and India spend generations instead
    "rewrites":  (10,   30, FAIR_USE_DAILY),
    "hashtags":  (10,   30, FAIR_USE_DAILY),
    # Each of these runs a paid Claude (and for screenshots, Gemini) call with no generation spent; they were
    # unmetered until the 3 Nov 2026 security review (a loop on one free account could cost hundreds a day)
    "profile_ai": (5,   20, 40),       # reading pasted posts, a new website, a LinkedIn PDF or post screenshots
    "topics":    (15,   40, 80),       # topic suggestions for a job title
    "profiles":  (5,    10, 20),       # new profiles a day: each one reads a website and starts an ideas run
    # 27 Dec 2026 audit: one AI call a click, with only a per-minute limit; a cover is a paid drawing even when it is
    # turned down, so the tries are counted, not the successes
    "visuals":   (15,   40, 80),
    "covers":    (3,    10, 20),
}
_DAILY_LABELS = {"drafts": "previews and idea lists", "rewrites": "rewrites", "hashtags": "hashtag suggestions",
                 "profile_ai": "profile analyses", "topics": "topic suggestions", "profiles": "new profiles",
                 "visuals": "visual suggestions", "covers": "cover illustrations"}


def _plan_tier(user: dict) -> str:
    """"free", "india" (a ₹ pass), "pro" or "admin"."""
    info = auth_module.get_gen_info(user["id"])
    plan = info.get("plan")
    if plan == "admin":
        return "admin"
    if plan == "partner":
        # a seat's drafts are counted, like an India pass's; an account without a seat gets a free account's
        return "india" if info.get("seat") == "active" else "free"
    if plan == "pro":
        return "india" if info.get("plan_region") == payments.REGION_IN else "pro"
    return "free"


def _use_allowance(key: str, limit: int, window: int = 86400) -> tuple[bool, int]:
    """Count one use against an allowance that starts with the first use and
    lasts `window` seconds. Returns (allowed, seconds until it refills).
    Kept in the database: the in-memory counters this replaces were wiped by
    every deploy, which handed every account a fresh day's worth."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=window)
    try:
        if db.usage.update_one({"_id": key, "started_at": {"$gt": cutoff}, "count": {"$lt": limit}},
                               {"$inc": {"count": 1}}).modified_count:
            return True, 0
        try:
            # No allowance yet, or the last one has run out: start a new one.
            db.usage.update_one({"_id": key, "started_at": {"$lte": cutoff}},
                                {"$set": {"started_at": now, "count": 1}}, upsert=True)
            return True, 0
        except DuplicateKeyError:
            # The current allowance exists and is used up.
            started = (db.usage.find_one({"_id": key}) or {}).get("started_at") or now
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            return False, max(60, int((started + timedelta(seconds=window) - now).total_seconds()))
    except Exception:
        logging.exception("[Usage] allowance store unavailable; using the in-memory limit")
        return ratelimit.allow(f"day:{key}", limit, window), 3600


def _refund_allowance(key: str | None):
    """Give back a use that produced nothing (the AI or the search failed)."""
    if not key:
        return
    try:
        db.usage.update_one({"_id": key, "count": {"$gt": 0}}, {"$inc": {"count": -1}})
    except Exception:
        logging.exception("[Usage] refund failed")


def _refills_in(seconds: int) -> str:
    hours = seconds // 3600
    if hours >= 1:
        return f"about {hours} hour{'s' if hours != 1 else ''}"
    return f"{max(1, seconds // 60)} minutes"


def _daily_cap(user: dict, pool: str) -> str | None:
    """A per-account, per-24h ceiling on endpoints that spend Gemini and Tavily
    money without using a generation. Preview, for one, wrote a full post on
    every click with no limit at all — a free account could loop it forever."""
    tier = _plan_tier(user)
    if tier == "admin":
        return None
    free_n, india_n, pro_n = DAILY_LIMITS[pool]
    n = {"free": free_n, "india": india_n, "pro": pro_n}[tier]
    if n is None:
        return None
    key = f"{pool}:{user['id']}"
    ok, wait = _use_allowance(key, n)
    if not ok:
        raise HTTPException(
            status_code=429,
            detail=(f"You've reached today's fair-use limit of {n} {_DAILY_LABELS[pool]}. More in {_refills_in(wait)}."
                    if tier == "pro" else
                    f"You've used today's {n} {_DAILY_LABELS[pool]}. More in {_refills_in(wait)}."
                    + (" Pro raises the limit." if tier == "free" else "")))
    return key   # so a use that fails can be given back


def _spend_free_generation(user: dict, tier: str):
    """Previews and idea lists come out of the plan's generations on Free (5) and on the
    India pass (60). International Pro is unlimited, so nothing is counted there."""
    if tier not in ("free", "india"):
        return
    try:
        auth_module.increment_gens(user["id"])
    except Exception as e:
        logging.error(f"[Gen] increment_gens failed: {e}")


def _client_ip(request: Request) -> str:
    # CF-Connecting-IP only where Cloudflare really is in front (voyce.co.in): on a partner's address or
    # voyce-1.onrender.com anyone could send it, and reset their limits with it (ratelimit.client_ip).
    return ratelimit.client_ip(request)


def _conn_for(user: dict, profile_id: str = "") -> str:
    """The LinkedIn connection a manual post publishes through: the chosen
    profile's own account if it has one, otherwise the user's."""
    if profile_id:
        company = get_company(profile_id)
        if not company or company.get("user_id") != user["id"]:
            raise HTTPException(status_code=404, detail="Profile not found")
        return li.connection_for(company, user["id"])
    return user["id"]


def _tags_for(user: dict, profile_id: str = "") -> list:
    """The accounts a manual post can tag (tags.py): the chosen profile's, else the account's own list."""
    import tags
    company = get_company(profile_id) if profile_id else None
    if company and company.get("user_id") == user["id"]:
        return tags.for_company(company)
    return tags.for_company({"user_id": user["id"], "partner_id": user.get("partner_id", "")})


def _is_pro(user: dict) -> bool:
    # By plan, not by "unlimited generations": an India pass is Pro with a
    # generation allowance, and must still unlock daily posting.
    info = auth_module.get_gen_info(user["id"])
    return info["plan"] in ("pro", "admin") or (info["plan"] == "partner" and info.get("seat") == "active")


def _require_pro(user: dict, feature: str):
    if not _is_pro(user):
        raise HTTPException(status_code=403, detail=f"PRO_REQUIRED:{feature}")


def _friendly_generation_error(exc: Exception) -> str:
    # Log the real error+traceback to the server console so failures are diagnosable
    # (the user only ever sees the friendly message below).
    import traceback
    print(f"[generation error] {type(exc).__name__}: {exc}", flush=True)
    traceback.print_exc()
    msg = str(exc)
    low = msg.lower()
    if "rate limit" in low or "rate_limit" in low or "quota" in low or "too many requests" in low:
        return "AI generation is temporarily rate-limited. Please try again in a few minutes."
    if "api key" in low or "authentication" in low or "unauthorized" in low:
        return "AI generation is temporarily unavailable. Please contact support if this keeps happening."
    if "timeout" in low or "timed out" in low:
        return "AI generation took too long. Please try again with shorter content."
    return "AI generation is temporarily unavailable. Please try again shortly."


def _friendly_fetch_error(exc: Exception, input_type: str) -> str:
    if input_type == "url":
        return "Could not read that URL. Try pasting the article text instead."
    if input_type == "youtube":
        return "Could not read that YouTube transcript. Try another video or paste the transcript text."
    return "Could not read that content. Please try again."


def _resolve_profile(user_id: str, profile_id: str = ""):
    """Default only when no profile was requested. A saved choice may have gone stale."""
    profiles = list_companies(user_id)
    if not profile_id:
        return profiles[0] if profiles else None
    for profile in profiles:
        if profile.get("id") == profile_id:
            return profile
    if not profiles:   # their only profile was deleted while the browser still named it: write without one
        return None
    raise HTTPException(status_code=404, detail="Select an available profile and try again.")


def _with_profile_context(profile: dict | None, raw_text: str, limit: int | None = None) -> str:
    """The pasted source (cut to limit) with the profile's context in front of it. The cut is
    made here, before the context: the writers used to cut the whole thing, so a long
    knowledge box left little or none of the source."""
    raw_text = raw_text[:limit] if limit else raw_text
    if not profile:
        return raw_text
    context = [
        "Saved profile context for tone and relevance:",
        f"Name: {profile.get('name', '')}",
        f"Profile type: {profile.get('profile_type', 'company')}",
        f"Industry: {profile.get('industry', '')}",
        f"Tone: {profile.get('tone', '')}",
    ]
    if profile.get("designation"):
        context.append(f"Designation: {profile.get('designation')}")
    if profile.get("analysis", {}).get("description"):
        context.append(f"Background: {profile['analysis']['description']}")
    from autonomous import goal_block
    if goal_block(profile):
        context.append(goal_block(profile))
    rules = author_rules(profile)
    if rules:
        context.append(
            "\nKNOWLEDGE BASE — ground the post in these facts/rules; never contradict or "
            "invent around them. " + RULES_NOTE + "\n" + rules)
    return "\n".join(context) + "\n\nContent to repurpose:\n" + raw_text


SAME_DAY_GAP_HOURS = 12   # the shortest gap between two daily posts on different days (see _scheduled_run)


def _too_soon(when, today, now) -> bool:
    """A post went out today (their calendar) or less than SAME_DAY_GAP_HOURS ago: no second one yet."""
    return when is None or when.date() == today or now - when < timedelta(hours=SAME_DAY_GAP_HOURS)


# One scheduled run draws at a time (4 Dec 2026). The server has 512 MB; a carousel's drawing peaks at ~200 MB over
# the app's ~200 MB, and four profiles share 09:00. Four drawing at once went over the limit (the server was killed
# three times that day) and, measured on Linux, left ~230 MB behind even when it survived; the same renders one after
# another left nothing. Scheduled runs queue behind this lock; a "Post now" from the app never waits for it.
_RUN_ONE_AT_A_TIME = threading.Lock()


def _trim_memory() -> bool:
    """Hand freed memory back to the system (glibc keeps it otherwise, and parallel request threads fragment it:
    Render's chart crept to 85% by evening with nothing running). A few milliseconds; a no-op where there's no glibc."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
        return True
    except Exception:
        return False


def _scheduled_run(company: dict):
    """A scheduled daily post, run at most once per profile per local day across
    every server instance (see autonomous.claim_scheduled_run)."""
    from autonomous import (claim_scheduled_run, finish_scheduled_run, posts_on, _local_today, held_by_day,
                            posted_recently, unanswered_streak, UNANSWERED_PAUSE, _append_log)
    from zoneinfo import ZoneInfo
    cid = company.get("id", "")
    today = _local_today(company)
    if not posts_on(company, today):
        logging.info(f"[Cron] {cid} does not post today — skipping")
        return
    # A free account's profile made today isn't drafted today (5 Dec 2026): its first morning draft comes on the
    # next posting day, never within minutes of signing up. A paying customer set up today gets today's.
    try:
        made = datetime.fromisoformat(str(company.get("created_at", ""))[:19]).date()
        if (made == today and not company.get("partner_id")
                and auth_module.get_gen_info(company.get("user_id", "")).get("plan") == "free"):
            logging.info(f"[Cron] {cid} was created today — its first draft comes on its next posting day")
            return
    except ValueError:
        pass
    if today.isoformat() in held_by_day(company):
        logging.info(f"[Cron] {cid}: a held draft covers today — skipping")
        return
    # A late approval of yesterday's draft, or a Write now this morning, and the day's run would make a second
    # post the same day (the "Voyce floods LinkedIn" fear, 2 Nov 2026). One a day: the run is skipped and says so.
    # "A day" is their own calendar day, plus a 12-hour gap (2 Dec 2026): the old rule, anything in the last 20 hours,
    # skipped every second day for someone who approves in the afternoon (Raj Sundaram approves around 13:30 New York
    # time; the next 09:00 run came 19.5 hours later and was skipped, so he posted every other day).
    recent = posted_recently(cid, 20)
    when = None
    if recent:
        try:
            when = datetime.fromisoformat(recent["timestamp"]).astimezone(ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ))
        except Exception:
            when = None
    if recent and _too_soon(when, today, datetime.now(when.tzinfo) if when else None):
        if when is not None:
            ago = f"at {when.strftime('%H:%M')} today" if when.date() == today else f"at {when.strftime('%H:%M')} yesterday"
        else:
            ago = "a few hours ago"
        logging.info(f"[Cron] {cid}: a post went out {ago} — skipping today's draft")
        _append_log({"company_id": cid, "company_name": company.get("name", ""), "product_name": company.get("product_name", ""),
                     "post_type": "", "post_format": "text", "timestamp": datetime.now().isoformat(), "status": "skipped",
                     "post_text": "", "error": f"A post went out {ago}, so Voyce didn't write a second one for today."})
        return
    # Five drafts in a row with no tap: pause rather than keep writing into the void (28 Nov 2026; one user had
    # 34 drafts and 0 approvals). Daily posting goes off with a reason the card shows; one email says so.
    # Not for a partner's seats: those clients are the partner's to follow up, not ours to switch off (28 Nov 2026).
    if (company.get("approval_mode") and not company.get("partner_id")
            and unanswered_streak(cid) >= UNANSWERED_PAUSE):
        toggle_company(cid, False)
        db.companies.update_one({"id": cid}, {"$set": {"paused_reason": "unanswered", "paused_at": datetime.now().isoformat()}})
        try:
            scheduler.remove_job(f"auto_{cid}")
        except Exception:
            pass
        logging.info(f"[Cron] {cid}: {UNANSWERED_PAUSE} drafts unanswered — daily posting paused")
        try:
            import notify
            notify.autopilot_paused(company, reason="unanswered")
        except Exception:
            logging.exception("[Cron] paused email failed")
        return
    key = claim_scheduled_run(company)
    if not key:
        logging.info(f"[Cron] {company.get('id')} already ran today — skipping duplicate")
        return
    try:
        with _RUN_ONE_AT_A_TIME:
            run_for_company(company)
    finally:
        finish_scheduled_run(key)
        _trim_memory()


def _run_company_by_id(company_id: str):
    """Fetch fresh company data at job fire time, then run."""
    company = get_company(company_id)
    if company and company.get("active"):
        _scheduled_run(company)


def _setup_company_cron(company: dict):
    job_id = f"auto_{company['id']}"
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass
    hour, minute = company["post_time"].split(":")
    tz = valid_tz(company.get("timezone", "")) or DEFAULT_TZ
    scheduler.add_job(
        _run_company_by_id,
        trigger=CronTrigger(hour=int(hour), minute=int(minute), timezone=tz),
        args=[company["id"]],
        id=job_id,
        replace_existing=True,
    )


def _refresh_all_crons():
    # Runs at startup: one profile with a bad post_time must not stop the app
    # from booting for everyone else.
    for company in list_companies():
        if company.get("active", True):
            try:
                _setup_company_cron(company)
            except Exception:
                logging.exception(f"[Cron] could not schedule {company.get('id')} "
                                  f"(post_time={company.get('post_time')!r})")


def _ensure_indexes():
    """Let Mongo clean up the short-lived records itself. Best-effort: an index
    problem must never stop the app from starting."""
    try:
        db.oauth_states.create_index("created_at", expireAfterSeconds=600)
        db.ig_versions.create_index("token", unique=True)
        db.ig_versions.create_index("pending_id")
        db.ig_versions.create_index("created_at", expireAfterSeconds=30 * 86400)   # slides are heavy; a month is plenty
        db.ig_connections.create_index("company_id", unique=True)
        db.run_claims.create_index("created", expireAfterSeconds=3 * 86400)
        db.li_invites.create_index("created_at", expireAfterSeconds=8 * 86400)
        db.usage.create_index("started_at", expireAfterSeconds=2 * 86400)
        db.news_pages.create_index("fetched_at", expireAfterSeconds=7 * 86400)
        db.write_history.create_index("created_at", expireAfterSeconds=90 * 86400)
        db.write_history.create_index([("profile_id", 1), ("created_at", -1)])
        write_drafts.ensure_indexes()
        db.daily_ideas.create_index("created_at", expireAfterSeconds=14 * 86400)
        db.partner_invites.create_index("token", unique=True)
        db.partner_activity.create_index([("partner_id", 1), ("at", -1)])
        db.partner_activity.create_index([("user_id", 1), ("kind", 1), ("at", -1)])
        db.ai_usage.create_index([("user_id", 1), ("at", -1)])
    except Exception:
        logging.exception("could not create TTL indexes")


def _scene_history(user_id, profile_id, layout, request):
    """Remember Auto redraws and otherwise prefer unused compositions for this profile."""
    import hashlib
    from narrative_scenes import DESIGNS
    options = DESIGNS.get(layout)
    if not profile_id or not options:
        return (), {}
    digest = hashlib.sha256(request.chart_data.strip().encode()).hexdigest()
    auto = request.scene_design == "auto"
    meta = {"scene_key": digest, "scene_auto": auto}
    if not auto:
        return (), meta
    try:
        query = {"user_id": user_id, "profile_id": profile_id, "kind": "image",
                 "format": layout, "scene_design": {"$exists": True}}
        recent = db.write_history.find(query, {"scene_design": 1, "scene_key": 1, "scene_auto": 1}
                                       ).sort([("created_at", -1), ("_id", -1)]).limit(24)
        used = []
        for row in recent:
            name = row["scene_design"]
            if name not in options:
                continue
            if row.get("scene_auto") and row.get("scene_key") == digest:
                return tuple(f"{layout}:{d}" for d in options if d != name), meta
            if name not in used:
                used.append(name)
        return tuple(f"{layout}:{d}" for d in used[:len(options)-1]), meta
    except Exception:
        logging.exception("[Write] Could not read recent scene layouts")
        return (), meta


def _remember_write(user_id: str, profile_id: str | None, kind: str, request, text: str, fmt: str = "", *, scene=None):
    """Keep what was made on Write, text only, for 90 days: the morning ideas read it so no idea
    repeats a post made last week, and it shows what people actually make. Never stops a generation."""
    try:
        db.write_history.insert_one({
            **(scene or {}),
            "user_id": user_id, "profile_id": profile_id or "", "kind": kind, "format": fmt,
            "input_type": getattr(request, "input_type", ""), "source": (getattr(request, "content", "") or "")[:400],
            "job": getattr(request, "job", "") if getattr(request, "job", "") in STARTER_JOBS else "",
            "text": (text or "")[:3000], "created_at": datetime.now(timezone.utc)})
    except Exception:
        logging.exception("[Write] could not keep the history entry")


@app.on_event("startup")
def startup():
    _ensure_indexes()
    _refresh_all_crons()
    _restore_scheduled_jobs()
    # Fire a catch-up sweep shortly after boot (off the startup thread, so the
    # health check responds immediately). This covers daily posts missed while
    # the instance was down — e.g. a redeploy or free-tier recycle landing on a
    # profile's post-time, which the in-memory cron would otherwise skip since it
    # only re-registers the NEXT slot on boot.
    scheduler.add_job(
        _catch_up_missed_posts,
        trigger="date",
        run_date=datetime.now() + timedelta(seconds=15),
        id="catchup_startup",
        replace_existing=True,
    )
    # Today's ideas: each hour, the profiles whose local time is 5-7 AM (morning_ideas.morning_sweep)
    import morning_ideas
    scheduler.add_job(
        morning_ideas.morning_sweep,
        trigger=CronTrigger(minute=20, timezone="UTC"),
        id="morning_ideas",
        replace_existing=True,
    )
    # The news search's credits, before the 09:00 IST runs each day (search.search_watch): Firecrawl's running low,
    # and Tavily's month running out when Firecrawl isn't there to take over
    from search import search_watch
    scheduler.add_job(
        search_watch,
        trigger=CronTrigger(hour=2, minute=30, timezone="UTC"),
        id="search_watch",
        replace_existing=True,
    )
    # The daily lead search at 07:30 IST (lead_search.py): new phone and LinkedIn leads in /sales before the email,
    # within 500 Firecrawl credits a day and above the floor kept for customers' news searches (LEAD_SEARCH=0: off)
    scheduler.add_job(
        lead_search.daily,
        trigger=CronTrigger(hour=2, minute=0, timezone="UTC"),
        id="lead_search",
        replace_existing=True,
    )
    # "Outreach today" to Rishav at 08:20 IST: WhatsApp intros and LinkedIn notes to send from his phone, follow-ups,
    # and emails for Claude Duet (outreach.py; OUTREACH_DIGEST=0: off)
    scheduler.add_job(
        outreach.send_today,
        trigger=CronTrigger(hour=2, minute=50, timezone="UTC"),
        id="outreach_today",
        replace_existing=True,
    )
    # The same catch-up every half hour (4 Dec 2026): a run killed mid-way (a redeploy, a crash) is retried once its
    # claim is SWEEP_STALE_MINUTES old, and a saved draft whose email never went gets it, not only when the server
    # next boots. Off the :00/:30 slots, at :25 and :55 UTC.
    scheduler.add_job(
        _sweep_missed_posts,
        trigger=CronTrigger(minute="25,55", timezone="UTC"),
        id="catchup_sweep",
        replace_existing=True,
    )
    # Freed memory back to the system every five minutes (4 Dec 2026, see _trim_memory)
    scheduler.add_job(
        _trim_memory,
        trigger=CronTrigger(minute="*/5", timezone="UTC"),
        id="trim_memory",
        replace_existing=True,
    )
    # Profiles switched on by hand (a setup script for a paying customer, a repair) used to wait for the next
    # restart before their daily job existed (29 Nov 2026, Maddiee). Re-sync every half hour, off the hour and
    # half-hour so a refresh never removes a job in the minute it fires.
    scheduler.add_job(
        _refresh_all_crons,
        trigger=CronTrigger(minute="7,37", timezone="UTC"),
        id="refresh_crons",
        replace_existing=True,
    )
    # Expiry warnings (LinkedIn connection, Pro pass) once a day — 13:00 UTC is
    # evening in India and morning on the US east coast.
    import notify
    scheduler.add_job(
        notify.sweep_expiries,
        trigger=CronTrigger(hour=13, minute=0, timezone="UTC"),
        id="notify_expiries",
        replace_existing=True,
    )
    # Instagram tokens last 60 days: refresh the ones inside their last 15, every Monday (instagram.py)
    import instagram
    scheduler.add_job(
        instagram.refresh_all_stale,
        trigger=CronTrigger(day_of_week="mon", hour=4, minute=20, timezone="UTC"),
        id="ig_refresh",
        replace_existing=True,
    )
    # The weekly capture (capture.py): Sunday 10:00 in each profile's own time (capture.ask_weekday), for profiles with it on
    import capture as _capture
    scheduler.add_job(
        func=_capture.ask_sweep,
        trigger=CronTrigger(minute=45, timezone="UTC"),
        id="capture_ask",
        replace_existing=True,
    )
    # Customers who stop answering (customer_watch.py): one email to the team, 09:10 IST, only when one is due
    import customer_watch
    scheduler.add_job(
        customer_watch.daily,
        trigger=CronTrigger(hour=9, minute=10, timezone="Asia/Kolkata"),
        id="customer_watch",
        replace_existing=True,
    )
    # The monthly review (monthly_review.py): every 4 weeks of a pilot's plan, 10:00 their time, on a day with no draft
    import monthly_review as _review
    scheduler.add_job(
        func=_review.sweep,
        trigger=CronTrigger(minute=50, timezone="UTC"),
        id="monthly_review",
        replace_existing=True,
    )
    # Drafts kept for a later day go out at that day's post time (autonomous.release_held_posts)
    from autonomous import release_held_posts
    scheduler.add_job(
        release_held_posts,
        trigger=CronTrigger(minute="*/5"),
        id="release_held",
        replace_existing=True,
    )
    # A held post gets one reminder ~12 hours before it expires unseen.
    scheduler.add_job(
        notify.approval_reminders,
        trigger=CronTrigger(minute="*/30"),
        id="notify_approval_reminders",
        replace_existing=True,
    )
    # A new free account's first-week notes (an hour in, day 2, day 5)
    scheduler.add_job(
        notify.welcome_sweep,
        trigger=CronTrigger(minute="10,40"),
        id="notify_welcome",
        replace_existing=True,
    )
    # The feature tour, once, a day after a paying account or a partner's seat starts (24 Nov 2026)
    scheduler.add_job(
        notify.tour_sweep,
        trigger=CronTrigger(minute="25,55"),
        id="notify_tour",
        replace_existing=True,
    )


def _do_scheduled_post(text: str, job_id: str, dry_run: bool = False, user_id: str = ""):
    try:
        if dry_run:
            print(f"\n[DRY RUN] Scheduled post fired:\n{text}\n")
        else:
            li.post_to_linkedin(user_id, text)
        db.scheduled.update_one({"id": job_id}, {"$set": {"status": "dry_run_fired" if dry_run else "posted"}})
    except Exception as e:
        db.scheduled.update_one({"id": job_id}, {"$set": {"status": f"failed: {str(e)}"}})


def _restore_scheduled_jobs():
    """Re-register pending one-off posts after a server restart."""
    now = datetime.now()
    for entry in db.scheduled.find({"status": {"$regex": "^scheduled"}}):
        try:
            run_at = _as_naive_local(datetime.fromisoformat(entry["scheduled_at"]))
        except Exception:
            continue
        if run_at <= now:
            db.scheduled.update_one({"id": entry["id"]}, {"$set": {"status": "missed (server was down)"}})
            continue
        scheduler.add_job(
            _do_scheduled_post,
            trigger="date",
            run_date=run_at,
            args=[entry.get("text", ""), entry["id"], "dry run" in entry.get("status", ""),
                  entry.get("li_conn") or entry.get("user_id", "")],
            id=entry["id"],
            replace_existing=True,
        )


# ── Catch-up for missed daily posts: at startup and every half hour ────────────
# 4 Dec 2026: the server went down twice in a morning and three paying customers' runs died part-way. Two had saved
# their draft but never sent its email; the third wasn't retried at all, because the startup sweep (then the only
# one) took the day before's unanswered draft for today's. Now the sweep runs every half hour, looks only at what
# happened since today's slot, and finishes a saved draft instead of writing a second one.
CATCHUP_MAX_LATE_HOURS = 6          # how late a missed post may still be written (no 3am drafts)
CATCHUP_COVERED = ("posted", "delivery_unknown", "dry_run_fired", "pending_approval", "skipped")   # since the slot: nothing to catch up
SWEEP_STALE_MINUTES = 60            # the half-hourly sweep calls a run dead only after this long (runs take 1-3 minutes;
                                    # at 20, a slow run still working got a second one beside it: two drafts, two emails)


def _covered_since(company_id: str, since_naive: datetime) -> bool:
    """A post, a waiting draft or a deliberate skip logged at or after since_naive, on the server's clock (post_log
    timestamps are written with datetime.now()). Unknown counts as covered: never risk a second post."""
    try:
        return bool(db.post_log.find_one({"company_id": company_id, "status": {"$in": list(CATCHUP_COVERED)},
                                          "timestamp": {"$gte": since_naive.isoformat()}}, {"_id": 1}))
    except Exception:
        logging.exception(f"[Catch-up] could not read {company_id}'s log")
        return True


def _finish_saved_draft(company: dict, since_naive: datetime) -> bool:
    """A run that saved today's draft and died before its email and its log entry (a run writes its log entry last,
    so a waiting draft from since_naive with no entry can only be an interrupted run's; "Write now" drafts have
    theirs): send the approval email, then write the entry and close the day's claim, as the run would have. The
    claim stays open while the email can't be confirmed, so a later sweep tries again. True when such a draft
    exists (so no second draft is written), False when there is none."""
    from autonomous import claim_scheduled_run, finish_scheduled_run, _append_log, phase_for_run, _local_today
    import notify
    cid = company["id"]
    pend = None
    for p in db.pending_posts.find({"company_id": cid, "status": "pending", "created_at": {"$gte": since_naive.isoformat()}},
                                   {"_id": 0, "asset_b64": 0, "slide_previews": 0, "extra_b64": 0}).sort("created_at", -1):
        if not db.post_log.find_one({"pending_id": p["id"]}, {"_id": 1}):
            pend = p
            break
    if not pend:
        return False
    key = claim_scheduled_run(company)
    if not key:
        return True   # another server is finishing it
    done = False
    try:
        try:
            sent = notify.post_ready(company, pend["id"], pend.get("post_type", ""), pend.get("post_text", ""),
                                     sources=pend.get("sources") or [], held_reason=pend.get("held_reason", ""))
        except Exception:
            logging.exception(f"[Catch-up] approval email for {cid}'s saved draft failed")
            sent = False
        done = bool(sent) or notify._already_sent(f"ready:{pend['id']}")
        if done:
            _append_log({"company_id": cid, "company_name": company.get("name", ""), "product_name": company.get("product_name", ""),
                         "post_type": pend.get("post_type", ""), "status": "pending_approval", "error": "",
                         "post_format": "carousel" if pend.get("format") == "carousel" else "text",
                         "timestamp": pend.get("created_at") or datetime.now().isoformat(), "pending_id": pend["id"],
                         "post_text": pend.get("post_text", ""), "job": pend.get("job", ""),
                         "phase": phase_for_run(company, _local_today(company)), "sources": str(pend.get("sources") or []),
                         "picture_format": pend.get("picture_format", "")})
            logging.info(f"[Catch-up] {company.get('name')}: today's draft was saved but its run died; email sent")
        else:
            logging.warning(f"[Catch-up] {company.get('name')}: saved draft's email not confirmed; will try again")
    finally:
        if done:
            finish_scheduled_run(key)
    return True


def _sweep_missed_posts():
    """The half-hourly catch-up (scheduler job catchup_sweep)."""
    _catch_up_missed_posts(sweep=True)


def _catch_up_missed_posts(sweep: bool = False):
    """Write any active profile's daily post whose slot passed today but whose run never happened (the server was down
    at the slot) or died part-way (killed mid-run). Runs at startup (sweep=False) and every half hour (sweep=True).
    Guards: only on the profile's posting days and within CATCHUP_MAX_LATE_HOURS of the slot; never when today's run
    finished (a run that failed with an error logged it and isn't retried) or is still under way; never when a post,
    a draft or a skip was logged since the slot. The half-hourly sweep only rescues a run that started and died, after
    SWEEP_STALE_MINUTES: a run that never started is the startup sweep's (the server was down at the slot, so it boots
    after it), and an author who moves today's time earlier doesn't get a draft within the half hour.
    run_for_company itself still enforces gen limits and LinkedIn-connected."""
    # post_time is a wall-clock time in each profile's own zone, matching its cron.
    from zoneinfo import ZoneInfo
    from autonomous import posts_on, held_by_day, CLAIM_STALE_MINUTES
    for company in list_companies():
        if not company.get("active"):
            continue
        cid = company.get("id", "")
        try:
            hh, mm = (int(x) for x in company.get("post_time", "").split(":"))
        except Exception:
            continue
        try:
            now_sched = datetime.now(ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ))
        except Exception:
            now_sched = datetime.now().astimezone()  # fallback: treat the server clock as the schedule clock
        scheduled = now_sched.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if now_sched < scheduled:
            continue  # today's slot hasn't arrived — the normal cron will fire it
        if (now_sched - scheduled) > timedelta(hours=CATCHUP_MAX_LATE_HOURS):
            continue  # too late to post today without looking odd — leave it for tomorrow
        today = scheduled.date()
        try:
            if not posts_on(company, today) or today.isoformat() in held_by_day(company):
                continue
            claim = db.run_claims.find_one({"_id": f"{cid}:{today.isoformat()}"}) or {}
            if claim.get("finished"):
                continue  # today's run ended
            if sweep and not claim:
                continue  # never started: the startup sweep's case, not the half-hourly one's
            stale_after = SWEEP_STALE_MINUTES if sweep else CLAIM_STALE_MINUTES
            fresh = (datetime.now() - timedelta(minutes=stale_after)).isoformat()
            if claim and str(claim.get("started_at", "")) >= fresh:
                continue  # under way
            since = scheduled.astimezone().replace(tzinfo=None)   # the slot, on the server's own clock
            if _finish_saved_draft(company, since):
                continue  # before the log check: a saved draft whose email failed is retried
            if _covered_since(cid, since):
                continue
            logging.info(f"[Catch-up] Missed daily post for {company.get('name')} — firing now")
            _scheduled_run(company)
        except Exception:
            logging.exception(f"[Catch-up] failed for {company.get('name')}")


# ── Models ────────────────────────────────────────────────────────────────────
class GenerateRequest(BaseModel):
    input_type: str
    content: str
    style: str = "illustration"   # image posts: "illustration" (AI) | "card" (insight card)
    profile_id: str = ""          # which saved profile to write as (defaults to the first)
    post_text: str = ""           # source cards: the post's text, so the smart crop knows
                                  # which region of the article page the post actually cites
    carousel_theme: str = ""           # override the profile's carousel theme for this render
    theme: str = ""               # image cards: a colour set (carousel._ED_THEMES), "" = a random one
    options: int = 1              # image cards: 1-3 colour versions to choose from (drawn, not generated)
    reference_b64: str = ""       # AI pictures: a picture the user likes, whose look the new one follows
    instruction: str = ""         # the author's brief for this post: tone, angle, who it's for, length (steer.py)
    comparison: dict | None = None
    chart_layout: str = "auto"
    scene_design: str = "auto"
    chart_wide: bool = False
    chart_data: str = ""          # style "data_chart": the author's own numbers, pasted
    chart_image_b64: str = ""     # style "data_chart": or a screenshot of them (analytics, results)
    chart_source: str = ""        # style "data_chart": where the numbers come from, in their words
    job: str = ""                 # the free first week's post this is (trust | authority | proof), for its card


class VariationsRequest(BaseModel):
    post: str                     # an already-generated post to write alternate versions of
    profile_id: str = ""
    instruction: str = ""         # the brief the post was written to, so the versions keep to it


class HashtagsRequest(BaseModel):
    post: str                     # the post the hashtags have to fit
    profile_id: str = ""


class PostRequest(BaseModel):
    text: str
    dry_run: bool = False
    profile_id: str = ""   # which profile is posting; its own LinkedIn if it has one


class ScheduleRequest(BaseModel):
    text: str
    schedule_time: datetime
    dry_run: bool = False
    profile_id: str = ""


_POST_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class CompanyRequest(BaseModel):
    name: str
    website_url: str = ""
    linkedin_url: str = ""
    industry: str
    tone: str = "professional"
    post_time: str
    profile_type: str = "company"

    @field_validator("post_time")
    @classmethod
    def _valid_post_time(cls, v: str) -> str:
        v = (v or "").strip()
        if not _POST_TIME_RE.match(v):
            raise ValueError("post_time must be HH:MM in 24-hour time, e.g. 09:00")
        return v
    website_type: str = "own"
    carousel_enabled: bool = False
    designation: str = ""
    carousel_theme: str = ""
    allowed_hooks: list[str] = []
    voice_posts: str = ""   # pasted recent posts -> voice examples (fastest way to match a voice)
    tone_shift: bool = False  # opt-in: keep the voice from examples but shift register toward `tone`
    # curated facts/rules/angles the AI must ground every post in; writers read 4,000 (generator.KNOWLEDGE_CHARS)
    # and the box stops there, so more would only be ignored
    knowledge: str = Field("", max_length=6000)
    li_photo: str = ""      # their photo from "Fill from LinkedIn" (data URL), for previews and image cards
    goal: str = ""          # what they want from posting: leads | authority | network | "" (26 Nov 2026)
    audience: str = Field("", max_length=200)   # who should read the posts, in their words
    offer_line: str = Field("", max_length=160)   # their free first step (2 Dec 2026): Friday's P.S. from week 3
    offer_link: str = Field("", max_length=200)   # where it is, typed in the P.S. as written
    start_band: str = ""    # their LinkedIn followers when they start (growth_plan.BANDS), optional
    start_freq: str = ""    # how often they post now (growth_plan.FREQS), optional
    timezone: str = ""      # IANA zone from the browser, e.g. "America/New_York"; post_time is local to it


class ToggleRequest(BaseModel):
    active: bool
    # When turning autopilot on: ask before each post (default), or publish
    # without review — which only happens with auto_consent from the user.
    approval_mode: bool | None = None
    auto_consent: bool = False


class ApprovalRequest(BaseModel):
    approval_mode: bool | None = None   # None = flip the current setting
    auto_consent: bool = False


class TimezoneRequest(BaseModel):
    timezone: str


_CONSENT_DETAIL = "CONSENT_REQUIRED:Posting without review needs your explicit OK."


class AccountTypeRequest(BaseModel):
    account_type: str


class PaymentVerifyRequest(BaseModel):
    razorpay_payment_id: str
    razorpay_signature: str
    razorpay_order_id: str = ""          # a one-time order (passes bought before autopay)
    razorpay_subscription_id: str = ""   # autopay: the first month, charged at checkout


class TopicSuggestRequest(BaseModel):
    designation: str


# ── Frontend ──────────────────────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def serve_landing():
    return _page("landing.html")


@app.get("/partner")
def serve_partner_panel():
    """A partner team's panel; on voyce.co.in, Voyce's view of its partners (both check who's asking)."""
    return _page("partner.html")


@app.get("/tool")
def serve_frontend():
    return _page("index.html")


@app.get("/setup")
def serve_dashboard():
    return _page("dashboard.html")


@app.get("/voice-check")
def serve_voice_check():
    return _page("voice-check.html")


@app.get("/sample")
def serve_sample():
    return _page("sample.html")


@app.get("/how-to-not-sound-like-ai-on-linkedin")
def serve_guide_sound_like_ai():
    return _page("how-to-not-sound-like-ai-on-linkedin.html")


@app.get("/onboarding")
def serve_onboarding():
    return _page("onboarding.html")


@app.get("/analytics.js")
def analytics_js(request: Request):
    # PostHog loader + Voyce helpers (vTrack / vIdentify / vReset); a no-op without a token. Then Meta's pixel
    # for the countries the ads run in (meta_ads.py): the script differs by country, so no shared cache keeps it.
    return Response(analytics.loader_js() + "\n" + meta_ads.loader_js(request.headers.get("cf-ipcountry", "")),
                    media_type="application/javascript", headers={"Cache-Control": "private, max-age=300"})


@app.get("/sales")
def serve_sales():
    # The page itself is public HTML; every /sales/* call checks the team list.
    return _page("sales.html")


@app.get("/login")
def serve_auth():
    return _page("auth.html")


@app.get("/signup")
def serve_signup():
    return _page("auth.html")   # same page; it mounts the sign-up form on this path


@app.get("/terms")
def serve_terms():
    return _page("terms.html")


@app.get("/privacy")
def serve_privacy():
    return _page("privacy.html")


# Business pages Razorpay's website review expects (About, Contact, Refund,
# Shipping/Delivery, Pricing), with the aliases a reviewer might type.
@app.get("/about")
def serve_about():
    return _page("about.html")


@app.get("/contact")
def serve_contact():
    return _page("contact.html")


@app.get("/refund")
@app.get("/refunds")
@app.get("/cancellation")
def serve_refund():
    return _page("refund.html")


@app.get("/shipping")
@app.get("/delivery")
def serve_shipping():
    return _page("shipping.html")


@app.get("/pricing")
def serve_pricing():
    """A real page since 5 Dec 2026 (it redirected to /#pricing, so nothing could rank or be cited for it)."""
    return _page("pricing.html")


# The search pages (5 Dec 2026, GTM audit weeks 3–4): built by voyce-tools/site/build_search_pages.py
SEARCH_PAGES = {
    "/blog": "blog.html",
    "/best-ai-linkedin-ghostwriters-for-consultants": "best-ai-linkedin-ghostwriters-for-consultants.html",
    "/voyce-vs-chatgpt": "voyce-vs-chatgpt.html",
    "/taplio-alternative": "taplio-alternative.html",
    "/linkedin-ghostwriter-cost-india": "linkedin-ghostwriter-cost-india.html",
    "/for/consultants": "for-consultants.html",
}


def _search_page(file: str):
    def serve():
        return _page(file)
    return serve


for _path, _file in SEARCH_PAGES.items():
    app.get(_path)(_search_page(_file))


# AI crawlers are named so it's plain they're welcome: search answers in ChatGPT, Claude,
# Perplexity and Gemini are where people now ask for tools like this.
_AI_CRAWLERS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
                "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended", "CCBot")
# One group: a crawler named in a group of its own would skip the rules of "*".
_ROBOTS = "\n".join(
    ["User-agent: *", *[f"User-agent: {bot}" for bot in _AI_CRAWLERS], "Allow: /",
     # API routes; the app's screens stay crawlable so their noindex header is seen.
     *[f"Disallow: {p}" for p in ("/companies", "/generate", "/payments", "/pending", "/schedule",
                                   "/author", "/topics", "/waitlist")],
     "", f"Sitemap: {SITE_URL}/sitemap.xml", ""])


@app.get("/robots.txt")
def robots_txt():
    return Response(_ROBOTS, media_type="text/plain", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/sitemap.xml")
def sitemap_xml():
    urls = "".join(f"  <url><loc>{SITE_URL}{path}</loc><lastmod>{day}</lastmod></url>\n"
                   for path, day in PUBLIC_PAGES.items())
    body = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'
    return Response(body, media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/llms.txt")
def llms_txt():
    # What AI assistants read to describe Voyce: facts only, kept in step with the site.
    return FileResponse(os.path.join(frontend_path, "llms.txt"), media_type="text/plain; charset=utf-8",
                        headers={"Cache-Control": "public, max-age=3600"})


# ── Waitlist ──────────────────────────────────────────────────────────────────
class WaitlistRequest(BaseModel):
    # bounded: one request once stored a 10 MB name (security review, 3 Nov 2026)
    name: str = Field(..., max_length=200)
    email: str = Field(..., max_length=254)
    plan: str = Field("pro", max_length=20)

@app.post("/waitlist")
def join_waitlist(req: WaitlistRequest, request: Request):
    _rate_limit(f"waitlist:{_client_ip(request)}", 5, 3600)
    import db
    email = req.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Invalid email")
    existing = db.waitlist.find_one({"email": email})
    if existing:
        return {"status": "already_joined", "plan": existing.get("plan")}
    db.waitlist.insert_one({
        "name": req.name.strip(),
        "email": email,
        "plan": req.plan,
        "joined_at": datetime.utcnow().isoformat()
    })
    return {"status": "joined"}


@app.api_route("/emails/stop", methods=["GET", "POST"])
def emails_stop(t: str = ""):
    """The "Stop them" link in a new account's first-week notes (notify.welcome_sweep), and the one-click
    unsubscribe mail apps send to it. The same page whatever the link, so it can't be used to test links."""
    if 10 < len(t) < 100:
        db.users.update_one({"email_token": t}, {"$set": {"welcome_off": True}})
    return HTMLResponse(
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" '
        'content="width=device-width, initial-scale=1.0"><title>Emails stopped · Voyce</title>'
        '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg"></head>'
        '<body style="margin:0;background:#f6f7f9;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,'
        'Arial,sans-serif;color:#16181d;"><main style="max-width:460px;margin:12vh auto;padding:0 20px;">'
        '<p style="font-size:20px;font-weight:700;margin:0 0 10px;">Done. No more first-week notes.</p>'
        '<p style="font-size:15px;line-height:1.55;color:#5b6270;margin:0 0 20px;">Emails about your own posts and '
        'your pass, like a post waiting for your approval, still arrive.</p>'
        '<a href="/tool" style="color:#24365e;font-weight:600;">Open Voyce</a></main></body></html>',
        headers={"Cache-Control": "no-store"})


# ── Voice Check (free, no-login lead tool) ───────────────────────────────────
# Paste your recent LinkedIn posts → a Voice Score, your Voice DNA, and ONE post
# written in your voice + grounded in today's niche news. It's a throttled taste
# of the paid engine (voice-learning + news + generation), so the upgrade to
# "do this every day, auto-posted" is obvious. No scraping — you paste your posts.
class VoiceCheckRequest(BaseModel):
    posts: str          # a blob of your recent posts (blank-line or --- separated)
    niche: str = ""     # what you post about (optional — inferred from posts if blank)
    name: str = ""      # optional first name for the sample post
    email: str = ""     # optional — captured as a lead / "email me the full report"


@app.post("/voice-check")
def voice_check(req: VoiceCheckRequest, request: Request):
    posts_blob = (req.posts or "").strip()
    if len(posts_blob) < 60:
        raise HTTPException(status_code=400,
                            detail="Paste at least one full post — a line or two isn't enough to read your voice.")
    # No login, and each check costs several Gemini calls plus a Tavily search:
    # 3 a day per visitor, and a ceiling no per-IP trick can get around.
    vc_key = f"voicecheck:{_client_ip(request)}"
    ok, wait = _use_allowance(vc_key, 3)
    if not ok:
        raise HTTPException(status_code=429, detail=(
            f"You've run today's 3 Voice Checks. More in {_refills_in(wait)} — "
            "or sign up free to write in your voice inside Voyce."))
    if not _use_allowance("voicecheck:all", 300)[0]:
        _refund_allowance(vc_key)
        raise HTTPException(status_code=429, detail="Voice Check is very busy today. Please try again tomorrow.")
    name  = (req.name or "").strip()[:60] or "You"
    niche = (req.niche or "").strip()[:120]
    try:
        from linkedin_data import parse_pasted_posts
        from search import search_industry_news, format_news_context
        from autonomous import generate_autonomous_post, POST_TYPE_LABELS
        from llm import generate_json

        parsed = parse_pasted_posts(posts_blob)
        top_posts = parsed.get("top_posts") or []
        if not top_posts:
            raise HTTPException(status_code=400,
                                detail="Couldn't read any posts from that. Paste 1-3 posts, each separated by a blank line.")

        # 1) Judge their real posts → score + Voice DNA (signature phrases must be real).
        joined = "\n\n---\n\n".join(p[:800] for p in top_posts[:5])
        judge_prompt = f"""You are a sharp, honest LinkedIn content coach. Analyze the writer's REAL posts and profile their voice so they recognise themselves.

POSTS:
{joined}

Return ONLY JSON:
{{
  "niche": "<their apparent field/topic in 2-4 words>",
  "score": <integer 0-100: how distinct, human, and worth-reading their writing is>,
  "dimensions": {{
    "voice_distinctiveness": {{"score": <0-100>, "note": "<one line>"}},
    "hook_strength": {{"score": <0-100>, "note": "<one line>"}},
    "specificity": {{"score": <0-100>, "note": "<one line>"}},
    "human_not_generic": {{"score": <0-100>, "note": "<how human vs templated-AI it reads, one line>"}}
  }},
  "voice_dna": {{
    "tone": "<2-4 adjectives>",
    "signature_phrases": ["<a word/phrase they ACTUALLY used>", "<another>"],
    "hook_style": "<how they open, one line>",
    "strength": "<the single best thing about their writing, one line>",
    "fix": "<the single highest-leverage improvement, one line>"
  }},
  "verdict": "<one punchy sentence they'd screenshot>"
}}
Reward specificity, a clear point of view, and a human rhythm. Penalise vague motivation, buzzwords, and generic-AI tells (same-y openers, "Here's what I learned", empty closing questions). Base signature_phrases on words they truly used — never invent."""
        analysis = generate_json(judge_prompt, max_tokens=700, temperature=0.4) or {}
        niche = niche or (str(analysis.get("niche") or "").strip()) or "your field"

        # 2) Build a temp profile carrying their voice, then 3) write ONE in-voice,
        # news-grounded post with the REAL generator (same engine the paid product uses).
        temp = {
            "profile_type":      "personal",
            "name":              name,
            "industry":          niche,
            "tone":              "conversational",
            "linkedin_top_posts": top_posts,
            "linkedin_analysis":  parsed.get("analysis") or {},
        }
        post_type = "expert_insight_p"
        news = search_industry_news(niche, name, 3, post_type=post_type, context="business workplace")
        news_ctx = format_news_context(news)
        sample_post = generate_autonomous_post(temp, news_ctx, post_type)
        src = news[0] if news else {}

        # Optional lead capture (funnel) — upsert so repeat checks don't duplicate.
        email = (req.email or "").strip().lower()
        if email and "@" in email:
            try:
                import db
                db.voice_check_leads.update_one(
                    {"email": email},
                    {"$set": {"email": email, "niche": niche, "name": name,
                              "score": analysis.get("score"),
                              "at": datetime.utcnow().isoformat(), "ip": _client_ip(request)}},
                    upsert=True)
            except Exception:
                logging.exception("voice-check lead capture failed")

        return {
            "score":           analysis.get("score"),
            "dimensions":      analysis.get("dimensions") or {},
            "voice_dna":       analysis.get("voice_dna") or {},
            "verdict":         analysis.get("verdict", ""),
            "sample_post":     sample_post,
            "source_title":    src.get("title", ""),
            "source_url":      src.get("url", ""),
            "post_type_label": POST_TYPE_LABELS.get(post_type, "Expert Insight"),
            "niche":           niche,
        }
    except HTTPException:
        _refund_allowance(vc_key)   # the paste couldn't be read: not a run
        raise
    except Exception:
        logging.exception("voice-check failed")
        _refund_allowance(vc_key)
        raise HTTPException(status_code=502,
                            detail="Couldn't run your Voice Check right now. Please try again in a moment.")


# ── App Auth ──────────────────────────────────────────────────────────────────
@app.get("/auth/me")
def me(x_token: str = Header(None)):
    user = auth_module.get_user_by_token(x_token or "")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:   # when they were last here, at most once an hour: the morning ideas are made for people who come back
        now = datetime.now(timezone.utc)
        db.users.update_one({"id": user["id"], "$or": [{"last_seen": {"$exists": False}},
                                                      {"last_seen": {"$lt": now - timedelta(hours=1)}}]},
                            {"$set": {"last_seen": now}})
    except Exception:
        logging.exception("[Auth] could not note the visit")
    out = {**user, "gen_info": auth_module.get_gen_info(user["id"]), "sales_access": sales.is_member(user),
           "needs_onboarding": _needs_onboarding(user)}
    out.pop("meta_pending", None)
    events = meta_ads.for_browser(user["id"])   # sign-up, first post, checkout, payment, for this browser's pixel
    if events:
        out["meta_events"] = events
    p = partners.for_user(user)
    if p:
        out["partner"] = {"id": p["id"], "brand": p["brand"], "team": partners.is_admin(user, p)}
        if out["partner"]["team"] and user.get("seat") != "active":
            out["needs_onboarding"] = False   # the team's own panel doesn't need a profile
    return out


def _needs_onboarding(user: dict) -> bool:
    """A new account goes through onboarding wherever sign-up lands it. Sign-up used to rely
    on Clerk's afterSignUpUrl alone, and a sign-in page that reloaded already signed in sent
    everyone to /tool, so new accounts could skip it entirely."""
    if user.get("onboarding_done"):
        return False
    try:
        return db.companies.count_documents({"user_id": user["id"]}, limit=1) == 0
    except Exception:
        return False   # never trap someone in onboarding because the database hiccupped


@app.post("/auth/onboarding-done")
def onboarding_done(x_token: str = Header(None)):
    """\"Skip\" on onboarding: don't send this account back there."""
    user = _require_user(x_token)
    db.users.update_one({"id": user["id"]}, {"$set": {"onboarding_done": True}})
    return {"ok": True}


@app.patch("/auth/me")
def update_me(req: AccountTypeRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    if req.account_type not in ("company", "personal"):
        raise HTTPException(status_code=400, detail="Invalid account_type")
    auth_module.update_account_type(user["id"], req.account_type)
    return {"ok": True}


@app.post("/auth/logout")
def app_logout():
    return {"logged_out": True}



# ── Topic suggestions ─────────────────────────────────────────────────────────
_topic_cache: dict[str, list] = {}


@app.post("/topics/suggest")
def suggest_topics(req: TopicSuggestRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    _rate_limit(f"topics:{user['id']}", 12)
    designation = req.designation.strip()
    if len(designation) < 3:
        return {"topics": []}
    key = designation.lower()
    if key in _topic_cache:
        return {"topics": _topic_cache[key]}
    _daily_cap(user, "topics")   # a new job title each time used to skip the cache and call Claude forever
    import llm
    try:
        data = llm.generate_json(
            f"Suggest 6 LinkedIn content topic areas for a '{designation}' to post about in "
            f"{datetime.now().year}. Mix the role's core expertise topics with themes currently "
            "trending for that role. Each topic 2-4 words, plain text, no hashtags, no quotes. "
            'Return JSON: {"topics": ["topic", "topic", ...]}',
            temperature=0.7,
            max_tokens=300,
        )
        topics = [str(t).strip().strip('"\'') for t in (data.get("topics") or []) if str(t).strip()][:6]
    except Exception:
        logging.exception("topic suggestion failed")
        topics = []
    if topics:
        _topic_cache[key] = topics
    return {"topics": topics}


# ── Payments (Razorpay) ───────────────────────────────────────────────────────
def _pricing_region(request: Request) -> str:
    # Cloudflare adds the visitor's country to every request it proxies.
    return payments.region_for(request.headers.get("cf-ipcountry", ""))


@app.get("/payments/config")
def payments_config(request: Request, x_token: str = Header(None)):
    # Signed in, an account with its own price (users.price_in) sees that price; the page stays public
    user = auth_module.get_user_by_token(x_token) if x_token else None
    return payments.get_config(_pricing_region(request), user)


class OrderRequest(BaseModel):
    term: str = "monthly"   # "quarter" or "half": 3 or 6 months in one payment (29 Dec 2026)


@app.post("/payments/create-order")
def payments_create_order(request: Request, body: OrderRequest | None = None, x_token: str = Header(None)):
    user = _require_user(x_token)
    if not payments.is_configured():
        raise HTTPException(status_code=503, detail="Payments are not configured")
    term = (body.term if body else "monthly")
    if term != "monthly" and term not in payments.LONG_PLANS:   # a page opened before the plans changed
        raise HTTPException(status_code=409, detail="Our plans have changed since you opened this page. "
                                                    "Refresh it to see them; nothing was charged.")
    try:
        order = payments.create_order(user["id"], user.get("email", ""), _pricing_region(request), term=term)
        analytics.capture(user["id"], "checkout_started", {"region": order.get("region") or _pricing_region(request),
                                                           "term": term})
        meta_ads.checkout(user["id"], order)
    except Exception:
        logging.exception("Razorpay order creation failed")
        raise HTTPException(status_code=502, detail="Could not start payment. Please try again.")
    return {
        "order_id": order["id"],
        "amount":   order["amount"],
        "currency": order["currency"],
        "key_id":   payments.RAZORPAY_KEY_ID,
    }


@app.post("/payments/create-subscription")
def payments_create_subscription(request: Request, x_token: str = Header(None)):
    """Pro is sold on autopay: start a monthly subscription. The first month is charged when the
    buyer approves the mandate (UPI Autopay or card) in Razorpay checkout."""
    user = _require_user(x_token)
    if not payments.is_configured():
        raise HTTPException(status_code=503, detail="Payments are not configured")
    region = _pricing_region(request)
    try:
        sub = payments.create_subscription(user["id"], user.get("email", ""), region)
    except ValueError:
        raise HTTPException(status_code=409, detail="Autopay is already on for your account. "
                                                    "Your plan renews by itself each month.")
    except Exception:
        logging.exception("Razorpay subscription creation failed")
        raise HTTPException(status_code=502, detail="Could not start payment. Please try again.")
    analytics.capture(user["id"], "checkout_started", {"region": region, "autopay": True})
    meta_ads.checkout(user["id"], {"id": sub["id"], "amount": sub["amount"], "currency": sub["currency"]})
    return {"subscription_id": sub["id"], "amount": sub["amount"], "currency": sub["currency"],
            "key_id": payments.RAZORPAY_KEY_ID}


@app.post("/payments/subscription/cancel")
def payments_cancel_subscription(x_token: str = Header(None)):
    """Turn autopay off. Pro stays on until the end of the month already paid for."""
    user = _require_user(x_token)
    try:
        payments.cancel_subscription(user["id"])
    except ValueError:
        raise HTTPException(status_code=404, detail="Autopay isn't on for your account.")
    except Exception:
        logging.exception("Razorpay subscription cancel failed")
        raise HTTPException(status_code=502, detail="Couldn't turn autopay off just now. Please try again, "
                                                    "or email hello@voyce.co.in and we'll do it for you.")
    analytics.capture(user["id"], "autopay_cancelled", {})
    return {"ok": True, "gen_info": auth_module.get_gen_info(user["id"])}


@app.post("/payments/verify")
def payments_verify(req: PaymentVerifyRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    if req.razorpay_subscription_id:   # autopay: the first month, charged as the mandate was approved
        sub = payments.get_subscription_record(req.razorpay_subscription_id)
        if not sub or sub.get("user_id") != user["id"]:
            raise HTTPException(status_code=404, detail="Subscription not found")
        if not payments.verify_subscription_signature(
            req.razorpay_subscription_id, req.razorpay_payment_id, req.razorpay_signature
        ):
            raise HTTPException(status_code=400, detail="Payment verification failed")
        payments.update_subscription(req.razorpay_subscription_id, status="active")
        payments.record_subscription_charge(sub, req.razorpay_payment_id, source="checkout")
        return {"ok": True, "gen_info": auth_module.get_gen_info(user["id"])}
    record = payments.get_order_record(req.razorpay_order_id)
    if not record or record.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Order not found")
    if not payments.verify_payment_signature(
        req.razorpay_order_id, req.razorpay_payment_id, req.razorpay_signature
    ):
        raise HTTPException(status_code=400, detail="Payment verification failed")
    payments.activate_pro(user["id"], req.razorpay_order_id, req.razorpay_payment_id)
    return {"ok": True, "gen_info": auth_module.get_gen_info(user["id"])}


@app.post("/payments/restore")
def payments_restore(x_token: str = Header(None)):
    """Recovery: check Razorpay for captured payments on this user's
    unverified orders (e.g. browser closed mid-checkout) and upgrade."""
    user = _require_user(x_token)
    if not payments.is_configured():
        raise HTTPException(status_code=503, detail="Payments are not configured")
    restored = False
    for record in payments.pending_orders(user["id"]):
        try:
            captured = payments.find_captured_payment(record["order_id"])
        except Exception:
            logging.exception("Razorpay restore lookup failed")
            continue
        if captured:
            payments.activate_pro(user["id"], record["order_id"], captured.get("id", ""), source="restore")
            restored = True
    try:
        restored = payments.restore_subscriptions(user["id"]) or restored
    except Exception:
        logging.exception("Razorpay subscription restore failed")
    return {"restored": restored, "gen_info": auth_module.get_gen_info(user["id"])}


@app.get("/payments/history")
def payments_history(x_token: str = Header(None)):
    user = _require_user(x_token)
    return {"payments": payments.payment_history(user["id"])}


@app.post("/payments/webhook")
async def payments_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("x-razorpay-signature", "")
    if not payments.verify_webhook_signature(body, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    event = await request.json()
    if event.get("event") == "payment.captured":
        entity = event["payload"]["payment"]["entity"]
        order_id = entity.get("order_id", "")
        user_id = (entity.get("notes") or {}).get("user_id", "")
        record = payments.get_order_record(order_id)
        if record and user_id and record.get("user_id") == user_id:
            payments.activate_pro(user_id, order_id, entity.get("id", ""), source="webhook")
    elif str(event.get("event", "")).startswith("subscription."):
        # Autopay: activated, charged (each month: one more month of Pro), pending/halted (a charge
        # failed), cancelled, completed. Razorpay retries failed charges itself.
        try:
            payments.handle_subscription_event(event)
        except Exception:
            logging.exception("Razorpay subscription webhook failed")
            raise HTTPException(status_code=500, detail="retry")   # Razorpay sends it again
    return {"ok": True}


# ── LinkedIn OAuth ─────────────────────────────────────────────────────────────
# What a partner's client agrees to before connecting LinkedIn (shown by partner.js, recorded here)
LI_CONSENT_VERSION = "2026-11-02"


@app.post("/auth/linkedin/start")
def linkedin_start(response: Response, request: Request, x_token: str = Header(None),
                   x_li_consent: str = Header("")):
    """Begin the LinkedIn OAuth handshake.

    The app session token is read from the X-Token header — never a query
    string, which would leak the token into access logs, browser history, and
    the Referer sent to LinkedIn on the redirect. We map a fresh one-time state
    to the user and hand the frontend the authorization URL to open in a popup.
    """
    user = _require_user(x_token)
    partner = partners.current()
    redirect = ""
    if partner:
        # A partner's client says yes to what connecting means (who sees their drafts, what is posted)
        # before the first connect; the page sends the yes with this request.
        if not user.get("li_consent_at"):
            if x_li_consent != "1":
                raise HTTPException(status_code=403, detail="CONSENT_NEEDED")
            db.users.update_one({"id": user["id"]}, {"$set": {"li_consent_at": datetime.now().isoformat(),
                                                              "li_consent_version": LI_CONSENT_VERSION}})
        # Back to the partner's own address: the same LinkedIn app, with this address registered on it
        redirect = f"{partners.url_for_request(partner, request.headers.get('host', ''))}/auth/linkedin/callback"
    state = secrets.token_urlsafe(16)
    nonce = secrets.token_urlsafe(24)
    li.register_state(state, {"conn": user["id"], "owner_id": user["id"], **({"redirect_uri": redirect} if redirect else {})},
                      nonce)
    # The callback only accepts this state from the browser holding this cookie.
    # SameSite=Lax still sends it on LinkedIn's top-level redirect back to us.
    response.set_cookie(_LI_OAUTH_COOKIE, nonce, max_age=int(li.OAUTH_STATE_TTL.total_seconds()),
                        httponly=True, samesite="lax", path="/auth/linkedin",
                        secure=li.REDIRECT_URI.startswith("https://"))
    return {"auth_url": li.get_auth_url(state, redirect)}


_LI_OAUTH_COOKIE = "li_oauth"


def _oauth_result_page(ok: bool, title: str, detail: str) -> HTMLResponse:
    """What the connect popup shows. It used to be a bare script, so whenever
    window.opener was missing (a phone handing off to a new tab, the LinkedIn
    app) the person was left on a blank white page."""
    msg = "linkedin_connected" if ok else "linkedin_error"
    brand = (partners.current() or {}).get("brand", "Voyce")
    title, detail = title.replace("Voyce", brand), detail.replace("Voyce", brand)
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html_escape(brand)} · LinkedIn</title></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,sans-serif;background:#f6f7f9;color:#16181d;margin:0;padding:56px 20px;text-align:center;">
<p style="font-size:18px;font-weight:600;margin:0 0 8px;">{html_escape(title)}</p>
<p style="font-size:15px;color:#5b6270;line-height:1.5;max-width:420px;margin:0 auto 20px;">{html_escape(detail)}</p>
<p><a href="/setup" style="color:#24365e;font-weight:600;">Back to {html_escape(brand)}</a></p>
<script>try {{ if (window.opener) {{ window.opener.postMessage("{msg}", location.origin); window.close(); }} }} catch (e) {{}}</script>
</body></html>"""
    resp = HTMLResponse(page)
    resp.delete_cookie(_LI_OAUTH_COOKIE, path="/auth/linkedin")
    return resp


@app.get("/auth/linkedin/callback")
def linkedin_callback(request: Request, code: str = None, error: str = None, state: str = ""):
    if error or not code:
        return _oauth_result_page(False, "LinkedIn wasn't connected",
                                  "The connection was cancelled. You can close this window and try again from Voyce.")
    target = li.consume_state(state, request.cookies.get(_LI_OAUTH_COOKIE, ""))
    if not target:
        return _oauth_result_page(False, "This connect link has expired",
                                  "Connect links work once, for 10 minutes, in the browser that started them. "
                                  "Go back to Voyce and click Connect LinkedIn again.")
    company_id, invite_id = target.get("company_id"), target.get("invite_id")
    if company_id:
        # Connecting someone's LinkedIn to a profile through an invite: the
        # invite must still be open and the profile still the inviter's.
        invite = db.li_invites.find_one({"_id": invite_id}) if invite_id else None
        company = get_company(company_id)
        if (not invite or invite.get("used") or not company
                or company.get("user_id") != target.get("owner_id") or invite.get("company_id") != company_id):
            return _oauth_result_page(False, "This invite link is no longer valid",
                                      "Ask the person who sent it for a new link.")
    try:
        token_data = li.exchange_code_for_token(code, target.get("redirect_uri", ""))
        li.save_token(target["conn"], token_data)
    except Exception:
        logging.exception("LinkedIn token exchange failed")
        return _oauth_result_page(False, "LinkedIn didn't finish connecting",
                                  "Something went wrong on the way back from LinkedIn. Close this window and try again.")
    if not company_id:
        return _oauth_result_page(True, "LinkedIn connected",
                                  "You can close this window and go back to Voyce.")
    db.companies.update_one({"id": company_id}, {"$set": {"li_conn": target["conn"]}})
    db.li_invites.update_one({"_id": invite_id}, {"$set": {"used": True, "used_at": datetime.now().isoformat()}})
    li_name = li.connection_info(target["conn"]).get("name", "")
    import notify
    notify.client_connected(company, li_name)
    owner = db.users.find_one({"id": target.get("owner_id")}, {"name": 1}) or {}
    return _oauth_result_page(True, "Your LinkedIn is connected",
                              f"{owner.get('name') or 'Your Voyce contact'} can now publish posts they approve "
                              f"to your LinkedIn from Voyce. You can disconnect at any time in LinkedIn's settings, "
                              "under Data privacy → Permitted services. You can close this window.")


@app.get("/author")
def post_author(profile_id: str = "", x_token: str = Header(None)):
    """Who the Write preview shows as the poster: the profile's name and title, and the LinkedIn
    photo only when that account is the profile's own (li.author_for_profile)."""
    import base64
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], profile_id)
    a = li.author_for_profile(profile, user["id"])
    photo = ""
    if a.get("avatar"):
        kind = "png" if a["avatar"].startswith(bytes([0x89]) + b"PNG") else "jpeg"
        photo = f"data:image/{kind};base64," + base64.b64encode(a["avatar"]).decode()
    return {"name": a.get("name") or (profile or {}).get("name") or user.get("name") or "",
            "title": ((profile or {}).get("designation") or "").strip(), "photo": photo}


@app.get("/auth/linkedin/status")
def linkedin_status(x_token: str = Header(None)):
    user = auth_module.get_user_by_token(x_token or "")
    if not user:
        return {"connected": False}
    return {"connected": li.is_connected(user["id"])}


@app.post("/auth/linkedin/logout")
def linkedin_logout(x_token: str = Header(None)):
    user = auth_module.get_user_by_token(x_token or "")
    if user:
        li.logout(user["id"])
    return {"disconnected": True}


# ── A profile on its own LinkedIn account ────────────────────────────────────
# A fractional CMO's client can't connect their LinkedIn from the CMO's browser:
# the connect flow only finishes in the browser that started it. So the owner
# makes an invite link, the client opens it on their own device and approves on
# LinkedIn, and the token lands on that profile alone.

INVITE_TTL = timedelta(days=7)


def _invite_valid(invite: dict | None) -> bool:
    """Unused and under 7 days old. Stored as naive UTC (Mongo returns it that way)."""
    if not invite or invite.get("used"):
        return False
    created = invite.get("created_at")
    if not isinstance(created, datetime):
        return False
    if created.tzinfo is not None:
        created = created.astimezone(timezone.utc).replace(tzinfo=None)
    return datetime.utcnow() - created <= INVITE_TTL


@app.post("/companies/{company_id}/linkedin-invite")
def create_linkedin_invite(company_id: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    if partners.for_user(user):   # a partner's client posts only as themselves
        raise HTTPException(status_code=403, detail="Each client connects their own LinkedIn.")
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    _require_pro(user, "linkedin_accounts")
    _rate_limit(f"li-invite:{user['id']}", 20, 86400)
    token = secrets.token_urlsafe(24)
    db.li_invites.insert_one({"_id": token, "owner_id": user["id"], "company_id": company_id,
                              "used": False, "created_at": datetime.utcnow()})
    import notify
    return {"url": f"{notify.APP_URL}/connect/{token}", "expires_days": INVITE_TTL.days}


def _invite_page(title: str, body_html: str, button: tuple[str, str] | None = None) -> HTMLResponse:
    btn = (f'<p style="margin:26px 0 0;"><a href="{html_escape(button[1])}" style="display:inline-block;background:#24365e;'
           f'color:#fff;text-decoration:none;font-weight:600;padding:12px 22px;border-radius:9px;">{html_escape(button[0])}</a></p>'
           if button else "")
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Connect LinkedIn · Voyce</title>
<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer"></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,sans-serif;background:#f6f7f9;color:#16181d;margin:0;padding:56px 20px;">
<div style="max-width:520px;margin:0 auto;background:#fff;border:1px solid #e4e7ec;border-radius:16px;padding:30px 28px;">
<p style="font-size:20px;font-weight:700;margin:0 0 14px;">{html_escape(title)}</p>
<div style="font-size:15px;color:#444;line-height:1.6;">{body_html}</div>{btn}
</div></body></html>""")


@app.get("/connect/{token}")
def linkedin_invite_page(token: str):
    invite = db.li_invites.find_one({"_id": token})
    company = get_company(invite["company_id"]) if invite else None
    if not _invite_valid(invite) or not company or company.get("user_id") != invite.get("owner_id"):
        return _invite_page("This invite link is no longer valid",
                            "<p>Invite links work once, for 7 days. Ask the person who sent it for a new one.</p>")
    owner = db.users.find_one({"id": invite["owner_id"]}, {"name": 1}) or {}
    who, prof = html_escape(owner.get("name") or "Someone"), html_escape(company.get("name") or "a profile")
    return _invite_page(
        "Connect your LinkedIn to Voyce",
        f"<p><strong>{who}</strong> has invited you to connect your LinkedIn account to the Voyce profile "
        f"<strong>{prof}</strong>. Once connected, {who} can publish LinkedIn posts as you through Voyce.</p>"
        "<p>Voyce uses LinkedIn's official sign-in. It never sees your password, never sends messages or "
        "connection requests, and you can disconnect at any time in LinkedIn's settings, under "
        "Data privacy → Permitted services.</p>"
        "<p style=\"font-size:13px;color:#6b7280;\">Not expecting this? You can simply close this page.</p>",
        ("Connect my LinkedIn", f"/connect/{token}/go"))


@app.get("/connect/{token}/go")
def linkedin_invite_go(token: str):
    """Start the connect flow in the invitee's own browser (so the browser-binding
    cookie belongs to them), then hand them to LinkedIn's consent screen."""
    invite = db.li_invites.find_one({"_id": token})
    company = get_company(invite["company_id"]) if invite else None
    if not _invite_valid(invite) or not company or company.get("user_id") != invite.get("owner_id"):
        return _invite_page("This invite link is no longer valid",
                            "<p>Invite links work once, for 7 days. Ask the person who sent it for a new one.</p>")
    state, nonce = secrets.token_urlsafe(16), secrets.token_urlsafe(24)
    li.register_state(state, {"conn": li.profile_conn_key(company["id"]), "owner_id": invite["owner_id"],
                              "company_id": company["id"], "invite_id": token}, nonce)
    resp = RedirectResponse(li.get_auth_url(state), status_code=302)
    resp.set_cookie(_LI_OAUTH_COOKIE, nonce, max_age=int(li.OAUTH_STATE_TTL.total_seconds()),
                    httponly=True, samesite="lax", path="/auth/linkedin",
                    secure=li.REDIRECT_URI.startswith("https://"))
    return resp


@app.post("/companies/{company_id}/linkedin-disconnect")
def disconnect_profile_linkedin(company_id: str, x_token: str = Header(None)):
    """Stop this profile posting to its own LinkedIn; it falls back to the owner's."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    if company.get("li_conn"):
        li.logout(company["li_conn"])
        db.companies.update_one({"id": company_id}, {"$unset": {"li_conn": ""}})
    return {"ok": True}


# ── Generate ──────────────────────────────────────────────────────────────────
@app.post("/generate")
def generate(request: GenerateRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], request.profile_id)
    _check_gen_limit(user)
    _rate_limit(f"gen:{user['id']}", 20)
    if not request.content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty")
    if request.input_type not in ("text", "url", "youtube"):
        raise HTTPException(status_code=400, detail="Invalid input type")
    from processor import read_source
    try:
        src = read_source(request.input_type, request.content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_fetch_error(e, request.input_type))
    raw_text = src["text"]
    if not raw_text.strip():
        raise HTTPException(status_code=400, detail="No content could be extracted")
    # A short note beside a link ("my take, from our migrations") is what to do with the article: with no brief
    # typed, it is the brief too, so the writer and the final editor both follow it (7 Dec 2026)
    instruction = steer.clean(request.instruction) or (
        steer.clean(src["note"]) if src["note"] and len(src["note"]) <= steer.MAX_CHARS else "")
    try:
        context_text = _with_profile_context(profile, raw_text, 12000)
        result = generate_content(context_text, company=profile, instruction=instruction)
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_generation_error(e))
    if src["skipped"] and isinstance(result, dict):
        result["source_note"] = src["skipped"]
    analytics.capture(user["id"], "post_generated", {"input_type": request.input_type, "format": "text"})
    meta_ads.first_post(user["id"])
    try:
        auth_module.increment_gens(user["id"])
        logging.info(f"[Gen] incremented for user {user['id']}")
    except Exception as e:
        logging.error(f"[Gen] increment_gens failed: {e}")
    _remember_write(user["id"], (profile or {}).get("id"), "post", request, (result or {}).get("linkedin_post", ""))
    return result


@app.post("/generate/carousel")
async def generate_carousel_manual(request: GenerateRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], request.profile_id)
    _check_gen_limit(user)
    _rate_limit(f"gen:{user['id']}", 20)
    if not request.content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty")
    try:
        raw_text = process_input(request.input_type, request.content)
    except ValueError as e:
        # processor.py raises ValueError carrying a message already written for the
        # user (which video, which cause). The generic wrapper below would replace
        # it with "Could not read that YouTube transcript", losing the reason.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=_friendly_fetch_error(e, request.input_type))
    try:
        import base64
        from carousel import generate_carousel_from_text, render_carousel_pdf
        if request.carousel_theme:
            profile = {**(profile or {}), "carousel_theme": request.carousel_theme}
        context_text = _with_profile_context(profile, raw_text, 12000)
        brief = steer.clean(request.instruction)
        if brief:
            context_text = f"[The author's instructions for this carousel: {brief}]\n\n{context_text}"
        content   = generate_carousel_from_text(context_text, company=profile)
        author    = li.author_for_profile(profile, user["id"]) or None   # cover and last slide carry their photo
        if content.get("deck") == "lines":
            import deck_studio
            content["deck_style"] = deck_studio.selected(content, profile)
        pdf_bytes = render_carousel_pdf(content, profile or {"name": "Voyce"}, author=author)
        auth_module.increment_gens(user["id"])
        _remember_write(user["id"], (profile or {}).get("id"), "carousel", request,
                        (content.get("hook_slide", {}).get("headline", "") + "\n\n" + content.get("post_text", "")).strip())
        return {
            "post_text":  content.get("post_text", ""),
            "pdf_base64": base64.b64encode(pdf_bytes).decode(),
            "hook":       content.get("hook_slide", {}).get("headline", ""),
            "content":    content,                                    # so it can be redrawn in another look
            "look":       (profile or {}).get("carousel_theme", ""),
        }
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_generation_error(e))


class CarouselRedrawRequest(BaseModel):
    profile_id: str = ""
    content: dict
    theme: str
    illustrate: bool = False


@app.post("/render/carousel")
def redraw_carousel(request: CarouselRedrawRequest, x_token: str = Header(None)):
    """The carousel just made, drawn again in another look (a brand kit's, or a colour set).
    Only an explicit request for new cover art can use an AI picture."""
    user = _require_user(x_token)
    _rate_limit(f"redraw:{user['id']}", 20)
    import base64
    import json
    from carousel import render_carousel_pdf, _sanitize_carousel_result, _ED_THEMES, BRAND_LOOKS
    typed = request.content.get("deck") == "lines"
    from carousel import _OLD_CAROUSEL_THEMES
    if (not (typed and not request.theme) and request.theme not in BRAND_LOOKS
            and request.theme not in _ED_THEMES and request.theme not in _OLD_CAROUSEL_THEMES):
        raise HTTPException(status_code=400, detail="Unknown carousel look.")
    import deck_art
    if request.illustrate and not typed:
        raise HTTPException(status_code=400, detail="Illustration requires a slide deck.")
    art = request.content.get("cover_art", "")
    if not isinstance(art,str) or len(art)>deck_art.MAX_ART:
        raise HTTPException(status_code=400,detail="Invalid cover art.")
    if len(json.dumps({k:v for k,v in request.content.items() if k!="cover_art"})) > 30000:
        raise HTTPException(status_code=400, detail="That carousel is too large to redraw.")
    profile = _resolve_profile(user["id"], request.profile_id)
    try:
        # The slides come back from the browser: cleaned the same way as when they were written
        if typed:
            import deck_studio
            if request.profile_id and (profile or {}).get("id") != request.profile_id:
                raise ValueError("Unavailable profile")
            content = deck_studio.redraw_content(request.content, profile or {})
            if request.illustrate:
                import carousel
                info = auth_module.get_gen_info(user["id"])
                if info["ai_limit"] != -1 and info["ai_used"] >= info["ai_limit"]:
                    raise HTTPException(status_code=402,detail=_ai_pictures_used_message(info))
                _rate_limit(f"cover-art:{user['id']}", 5)
                _daily_cap(user, "covers")
                kit = carousel._brand_kit_theme(profile,request.theme or (profile or {}).get("carousel_theme",""))
                if kit:
                    palette = [kit[k] for k in ("bg","ink","accent")]
                else:
                    palette = list(deck_studio.PALETTES.get(content["deck_style"], ("ivory","navy","coral")))
                    if carousel._brand_accent(profile):
                        palette[2] = carousel._brand_accent(profile)
                art = deck_art.create(content, profile or {}, palette)
                if not art:
                    raise HTTPException(status_code=502,detail="No usable illustration came back. Your existing cover is unchanged.")
            if art:
                deck_art.decode(art)
                content["cover_art"] = art
                content["hide_art"] = not request.illustrate and request.content.get("hide_art") is True
        else:
            content = _sanitize_carousel_result({k: v for k, v in request.content.items()
                                                 if k not in ("post_text", "lines_slides", "deck_style")}, profile)
        author = li.author_for_profile(profile, user["id"]) or None
        pdf_bytes = render_carousel_pdf(content, profile or {"name": "Voyce"}, author=author, theme=request.theme)
    except HTTPException:
        raise
    except Exception:
        logging.exception("carousel redraw failed")
        raise HTTPException(status_code=400, detail="Couldn't redraw that carousel. Make it again.")
    result = {"pdf_base64": base64.b64encode(pdf_bytes).decode()}
    if request.illustrate:
        auth_module.increment_ai_pics(user["id"])
        result["cover_art"] = art
    return result


@app.post("/generate/variations")
def generate_variations(request: VariationsRequest, x_token: str = Header(None)):
    """Given an already-generated post, write 2 alternate captions — same facts and
    the author's voice, different hook/structure — so the user can pick the best.
    Refinement of existing content, so it doesn't count against the gen limit."""
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], request.profile_id)
    _rate_limit(f"gen:{user['id']}", 20)
    _daily_cap(user, "rewrites")
    if not request.post.strip():
        raise HTTPException(status_code=400, detail="Generate a post first, then I can write variations.")
    try:
        from llm import generate_json
        voice = _with_profile_context(profile, "").split("Content to repurpose:")[0].strip() if profile else ""
        prompt = f"""{voice}

The author wrote this LinkedIn post:
\"\"\"{request.post[:1600]}\"\"\"

{SOURCE_RULES}
Make each opening accurate on its own. Write 2 ALTERNATIVE versions of it. Keep the same core facts and the author's voice, but give each a DIFFERENT hook/opening and a different structure. Similar length. No new statistics, no hashtags unless the original used them. Never contradict any facts in the original.
{steer.prompt_block(request.instruction)}
Use two genuinely different structures. For one, follow the supplied event or observation to its consequence.
For the other, start with the reader's decision and show the evidence that informs it. Avoid giving both the
same list or closing question. Honour any explicit format, preserve unresolved outcomes and never invent a scene.
Return ONLY JSON: {{"variants": ["full post 1", "full post 2"]}}"""
        data = generate_json(prompt, max_tokens=1600, temperature=0.85)
        variants = []
        seen = {" ".join(request.post.split()).casefold()}
        candidates = data.get("variants")
        for value in candidates if isinstance(candidates, list) else []:
            if not isinstance(value, str):
                continue
            key = " ".join(value.split()).casefold()
            if key and key not in seen:
                seen.add(key)
                variants.append(value.strip())
                if len(variants) == 2:
                    break
        return {"variants": variants, "source_truncated": len(request.post) > 1600}
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_generation_error(e))


# A hashtag is one word: letters and digits, no punctuation, no spaces, in CamelCase (#AWSPartners, the way
# authors write them and screen readers read them; all lowercase until 7 Dec 2026). The model is asked for
# that shape, but a model will happily return "#B2B SaaS" or "#growth-marketing", so the server is what
# actually guarantees it. Two tags that differ only in case are the same tag.
_HASHTAG_RE = re.compile(r"[^0-9A-Za-z]")


def _clean_hashtags(raw: list, limit: int = 12) -> list[str]:
    out, seen = [], set()
    for item in raw:
        tag = _HASHTAG_RE.sub("", str(item).strip().lstrip("#"))
        if len(tag) < 2 or len(tag) > 40 or tag.lower() in seen:   # #ai and #hr are real tags
            continue
        seen.add(tag.lower())
        out.append("#" + tag)
        if len(out) >= limit:
            break
    return out


@app.post("/generate/hashtags")
def generate_hashtags(request: HashtagsRequest, x_token: str = Header(None)):
    """Suggest hashtags that fit a post the user already has. Like variations this
    is refinement of existing content, so it doesn't spend a generation."""
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], request.profile_id)
    _rate_limit(f"gen:{user['id']}", 20)
    _daily_cap(user, "hashtags")
    if not request.post.strip():
        raise HTTPException(status_code=400, detail="Generate a post first, then I can suggest hashtags.")
    try:
        from llm import generate_json
        niche = ""
        if profile:
            niche = (profile.get("industry") or "").strip()
        prompt = f"""This LinkedIn post is about to be published{f" by someone who writes about {niche}" if niche else ""}:
\"\"\"{request.post[:1600]}\"\"\"

Suggest 10 LinkedIn hashtags for it, ordered most useful first. Rules:
- Mix the reach: 3 broad industry tags people actually follow, 4 mid-sized topic tags, 3 specific niche tags.
- One word each, letters and digits only, no spaces, hyphens, ampersands or punctuation. Write a tag of several
  words in CamelCase (#CloudMigration, #AWSPartners); a tag of one word as it's usually written (#AI, #leadership).
- Tags must match what the post is genuinely about. Do not invent company or product names.
- No generic filler like #motivation, #success, #linkedin, #love, #follow.
Return ONLY JSON: {{"hashtags": ["#example", "..."]}}"""
        data = generate_json(prompt, max_tokens=400, temperature=0.5)
        tags = _clean_hashtags(data.get("hashtags") or [])
        if not tags:
            raise HTTPException(status_code=502, detail="No usable hashtags came back — try again.")
        return {"hashtags": tags}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_generation_error(e))


def _fetch_article_meta(url: str) -> dict:
    """og-tag scrape for the source-card receipt: publication, headline, author, date, domain.
    The URL is user-supplied and the parsed title is reflected back, so this must go
    through net_guard like every other user-URL fetch."""
    import html as _html
    from urllib.parse import urlparse
    from net_guard import safe_get
    resp = safe_get(url, timeout=12,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; Voyce/1.0; +https://voyce.co.in)"})
    resp.raise_for_status()
    page = resp.text[:400_000]

    def meta_tag(*names):
        for n in names:
            for pat in (
                rf'<meta[^>]+(?:property|name)=["\']{n}["\'][^>]*content=["\']([^"\']+)',
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\']{n}["\']',
            ):
                m = re.search(pat, page, re.I)
                if m:
                    return _html.unescape(m.group(1)).strip()
        return ""

    headline = meta_tag("og:title", "twitter:title")
    if not headline:
        m = re.search(r"<title[^>]*>([^<]+)</title>", page, re.I)
        headline = _html.unescape(m.group(1)).strip() if m else ""
    # Publication titles often ride along as "Headline | Site" — strip the tail.
    headline = re.split(r"\s+[|–—-]\s+(?=[A-Z][\w .]{2,30}$)", headline)[0].strip()

    host = (urlparse(url).netloc or "").replace("www.", "")
    publication = meta_tag("og:site_name") or host.split(".")[0].capitalize()
    date_raw = meta_tag("article:published_time", "og:article:published_time", "date", "publishdate")[:10]
    date_h = date_raw
    try:
        date_h = datetime.strptime(date_raw, "%Y-%m-%d").strftime("%b %d, %Y")
    except ValueError:
        pass
    return {
        "publication": publication,
        "headline": headline,
        "author": meta_tag("author", "article:author", "parsely-author"),
        "date": date_h,
        "domain": host,
    }


class VisualSuggestion(BaseModel):
    post_text: str = Field(min_length=1, max_length=6000)
    profile_id: str = Field(default="", max_length=128)


class CaptionLearning(BaseModel):
    profile_id: str = Field(min_length=1, max_length=128)
    enabled: bool


@app.put("/voice/learning")
def set_caption_learning(request: CaptionLearning, x_token: str = Header(None)):
    from uuid import uuid4
    user = _require_user(x_token)
    query = {"id": request.profile_id, "user_id": user["id"]}
    if request.enabled:
        # Repeated enable requests must preserve existing preferences.
        db.companies.update_one({**query, "caption_learning": {"$exists": False}},
                                {"$set": {"caption_learning": uuid4().hex}})
    else:
        db.companies.update_one(query, {"$unset": {"caption_learning": "", "caption_samples": ""}})
    current = _own_profile(user, request.profile_id)
    return {"enabled": bool(current.get("caption_learning")), "count": len(current.get("caption_samples", []))}


class DailyVisual(BaseModel):
    card_copy: str = Field(default="", max_length=900)
    photo_pair: list[str] = Field(default_factory=list, max_length=2)
    confirm_ai: bool = Field(default=False, strict=True)
    emphasis: str = Field(default="", max_length=80)
    chart_data: str = Field(default="", max_length=5000)
    chart_source: str = Field(default="", max_length=120)
    mode: str = Field(max_length=40)
    caption: str = Field(max_length=6000)


def _waiting_visual(user, pending_id):
    pending = db.pending_posts.find_one({"id": pending_id, "user_id": user["id"]},
                                        {"_id": 0, "asset_b64": 0, "slide_previews": 0, "extra_b64": 0})
    if not pending:
        raise HTTPException(status_code=404, detail="Draft not found.")
    if pending.get("status") != "pending" or pending.get("format") == "diy_video":
        raise HTTPException(status_code=409, detail="Choose a waiting post in the queue.")
    return pending


@app.get("/pending/{pending_id}/visual")
def suggest_daily_visual(pending_id: str, x_token: str = Header(None)):
    import daily_formats
    user = _require_user(x_token)
    pending = _waiting_visual(user, pending_id)
    company = _own_profile(user, pending["company_id"])
    text = pending.get("post_text", "")
    if pending.get("format") == "carousel":
        text = draft_pictures.drop_slide_lines(text)
    return daily_formats.suggestion(text, company)


@app.post("/pending/{pending_id}/visual")
def draw_daily_visual(pending_id: str, request: DailyVisual, x_token: str = Header(None)):
    import daily_formats
    user = _require_user(x_token)
    if request.mode not in daily_formats.STYLES:
        raise HTTPException(status_code=400, detail="Choose a supported draft layout.")
    pending = _waiting_visual(user, pending_id)
    if not request.caption.strip() or request.caption.strip() != (pending.get("post_text") or "").strip():
        raise HTTPException(status_code=409, detail="Save the latest caption and reopen the picture menu.")
    _rate_limit(f"draftpic:{user['id']}", 20, 3600)

    def draw(text, company):
        mode = request.mode
        if mode in daily_formats.AI_CHOICES:
            if not request.confirm_ai:
                raise HTTPException(status_code=400, detail="Confirm the AI picture choice first.")
            info = auth_module.get_gen_info(user["id"])
            if info.get("ai_limit", 0) != -1 and info.get("ai_used", 0) >= info.get("ai_limit", 0):
                raise HTTPException(status_code=402, detail=_ai_pictures_used_message(info))
            exact = None
        elif mode in daily_formats.COPY_CARDS:
            try:
                exact = daily_formats.card_copy(request.card_copy, mode, request.emphasis)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif mode == "pair_photo":
            title = request.card_copy.strip()
            if not title or len(title) > 75 or len(request.photo_pair) != 2:
                raise HTTPException(status_code=400, detail="Enter a title up to 75 characters and choose two photos.")
            if any(len(data) > 6_666_668 for data in request.photo_pair):
                raise HTTPException(status_code=400, detail="Use two photos up to 5 MB each.")
            exact = mode, dict(title=title, left="Before", right="After", images=request.photo_pair)
        elif mode in daily_formats.DATA_PAIRS:
            try:
                exact = daily_formats.paired_table(request.chart_data.strip() or text, mode)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            data = request.chart_data.strip() if mode == "chart" else ""
            exact = daily_formats.structured(data or text)
        if mode == "sheet_auto" and exact and exact[0].startswith("sheet_"):
            mode = exact[0]
        if mode != "chart" and (not exact or exact[0] != mode):
            _daily_cap(user, "visuals")
        author = li.author_for_profile(company, user["id"]) if request.mode != "chart" else None
        try:
            return daily_formats.render(text, company, author, mode, exact, request.chart_source.strip())
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=str(exc) or "Try shorter labels.") from exc

    result = draft_pictures.apply(pending, request.mode, custom=draw)
    if request.mode in daily_formats.AI_CHOICES:
        auth_module.increment_ai_pics(user["id"])
    return result


class FormatResults(BaseModel):
    profile_id: str = Field(min_length=1, max_length=128)
    tracker: str = Field(min_length=1, max_length=150000)


@app.post("/visual/results")
def save_format_results(request: FormatResults, x_token: str = Header(None)):
    from format_results import summarize
    user = _require_user(x_token)
    _rate_limit(f"format-results:{user['id']}", 20)
    _resolve_profile(user["id"], request.profile_id)
    try:
        result = summarize(request.tracker)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _store_format_results(user, request.profile_id, {"$set": {"format_results": result}})
    return result


def _store_format_results(user, profile_id, update):
    if not db.companies.update_one({"user_id": user["id"], "id": profile_id}, update).matched_count:
        raise HTTPException(status_code=404, detail="Select an available profile and try again.")


@app.delete("/visual/results")
def clear_format_results(profile_id: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    if not profile_id:
        raise HTTPException(status_code=400, detail="Select a profile.")
    _store_format_results(user, profile_id, {"$unset": {"format_results": ""}})
    return {"ok": True}


@app.post("/visual/suggest")
def suggest_visual(request: VisualSuggestion, x_token: str = Header(None)):
    import author_photos
    import visual_advisor

    user = _require_user(x_token)
    _rate_limit(f"visual-suggest:{user['id']}", 10)
    profile = _resolve_profile(user["id"], request.profile_id) or {}
    if not request.post_text.strip():
        raise HTTPException(status_code=400, detail="Write your post first.")
    _daily_cap(user, "visuals")
    return visual_advisor.suggest(request.post_text, profile,
                                  author_photos.count(profile.get("id", "")) > 0, llm.quick_json)


class ChartSuggestion(BaseModel):
    chart_data: str = Field(max_length=5000)


@app.post("/chart/suggest")
def suggest_chart(request: ChartSuggestion, x_token: str = Header(None)):
    user = _require_user(x_token)
    _rate_limit(f"chart-suggest:{user['id']}", 40)
    try:
        match = infographics.recommend(request.chart_data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not match:
        return {"layout":"auto", "reason":"For simple numbers, Auto chooses the chart during generation."}
    return {"layout":match[0], "reason":match[1]}


@app.post("/generate/image")
async def generate_image_manual(request: GenerateRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], request.profile_id)
    _check_gen_limit(user)
    _rate_limit(f"gen:{user['id']}", 20)
    if not request.content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty")

    # "source" — citation receipt: real capture of the article page (vision-cropped to the
    # most relevant region), falling back to a card rendered from the page's own metadata.
    if request.style == "source":
        from processor import split_links
        links, _ = split_links(request.content)   # the box may hold a note beside the link (7 Dec 2026)
        target = links[0] if links and request.input_type in ("url", "text") else ""
        if not target:
            raise HTTPException(status_code=400,
                                detail="Source cards need an article link: paste one in the box above the post.")
        import base64
        from carousel import capture_source_receipt, render_source_card_png
        try:
            png_bytes = capture_source_receipt(target, request.post_text or "")
        except Exception:
            png_bytes = None
        try:
            meta = _fetch_article_meta(target)
        except Exception:
            meta = {}
        if not png_bytes:
            if not meta.get("headline"):
                raise HTTPException(status_code=502,
                                    detail="Couldn't read that article page for the source card.")
            png_bytes = render_source_card_png(meta, profile or {"name": "Voyce"})
        auth_module.increment_gens(user["id"])
        return {
            "post_text": "",
            "image_base64": base64.b64encode(png_bytes).decode(),
            "headline": meta.get("headline", ""),
            "alt_text": f"Article headline from {meta.get('publication') or meta.get('domain') or 'the source'}",
        }

    try:
        raw_text = process_input(request.input_type, request.content)
    except ValueError as e:
        # processor.py raises ValueError carrying a message already written for the
        # user (which video, which cause). The generic wrapper below would replace
        # it with "Could not read that YouTube transcript", losing the reason.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=_friendly_fetch_error(e, request.input_type))
    # AI pictures have their own allowance inside the plan; asking for one by name past it is
    # refused before anything is spent
    gen_info = auth_module.get_gen_info(user["id"])
    ai_left = gen_info["ai_limit"] == -1 or gen_info["ai_used"] < gen_info["ai_limit"]
    if request.style in ("concept", "scene", "photo_text", "notebook", "explainer") and not ai_left:
        raise HTTPException(status_code=402, detail="AI_PICTURES_USED:" + _ai_pictures_used_message(gen_info)
                            + " Diagram, list, quote and statement cards are still included.")
    notice = ""
    style_token = None
    try:
        import base64
        context_text = _with_profile_context(profile, raw_text, 12000)
        ref = _style_reference_bytes(request.reference_b64)
        if ref:   # a picture they like: every drawing in this request follows its look
            import llm as _llm
            style_token = _llm.style_reference.set(ref)
        chart_layout = request.chart_layout
        if request.style == "data_chart" and chart_layout == "auto" and not request.chart_image_b64:
            try:
                match = infographics.recommend(request.chart_data)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="CHART_DATA:" + str(exc)) from exc
            if match:
                chart_layout, explanation = match
                notice = explanation.split(". ",1)[0].rstrip(".") + "."
        if request.style == "data_chart" and chart_layout in infographics.LAYOUTS:
            if request.chart_image_b64:
                raise HTTPException(status_code=400, detail="CHART_DATA:Paste the rows for this layout.")
            try:
                avoid, scene = _scene_history(user["id"], (profile or {}).get("id"), chart_layout, request)
                png, title, alt, design = infographics.render_with_design(
                    request.chart_data, chart_layout, request.chart_source, profile, request.scene_design, avoid)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="CHART_DATA:" + str(exc)) from exc
            text = request.post_text or (request.content if request.input_type == "text" else raw_text)
            auth_module.increment_gens(user["id"])
            if design and scene:
                scene["scene_design"] = design
            _remember_write(user["id"], (profile or {}).get("id", ""), "image", request, text,
                            fmt=chart_layout, scene=scene if design else None)
            return {"image_base64": base64.b64encode(png).decode(), "format": "diagram",
                    "kind": chart_layout, "scene_design": design, "headline": title, "alt_text": alt, "rendered_alt": alt,
                    "post_text": text, "notice": notice, "options": [], "theme": ""}
        if request.style.startswith(("pair_", "sheet_")):
            import io as image_io
            import comparison_cards as pairs
            style = request.style
            is_sheet = style.startswith("sheet_")
            if not is_sheet and style not in pairs.STYLES:
                raise HTTPException(status_code=400, detail="Choose a comparison layout.")
            text = request.post_text or (request.content if request.input_type == "text" else raw_text)
            owner = profile or {"name": user.get("name", "")}
            try:
                author = li.author_for_profile(profile, user["id"])
                if is_sheet:
                    import cheat_sheets
                    fields, img, alt = cheat_sheets.make(text, style, owner, author)
                    style = "sheet_" + fields["kind"]
                else:
                    fields = (request.comparison if style in ("pair_photo", "pair_data", "pair_slope")
                              else pairs.from_post(text, style))
                    img, alt = pairs.render(style, fields, owner, author)
            except pairs.CopyError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            buf = image_io.BytesIO()
            img.save(buf, "PNG")
            auth_module.increment_gens(user["id"])
            _remember_write(user["id"], owner.get("id", ""), "image", request, text, fmt=style)
            return {"image_base64": base64.b64encode(buf.getvalue()).decode(),
                    "format": "cheat_sheet" if is_sheet else "compare",
                    "kind": style, "headline": fields.get("title") or fields.get("a"), "alt_text": alt, "rendered_alt": alt,
                    "post_text": text, "notice": "", "options": [], "theme": ""}
        if request.style in ("myth", "myth_news", "myth_art", "myth_conversation", "myth_markup"):
            import editorial
            import myth_cards
            if request.style == "myth_art" and not ai_left:
                raise HTTPException(status_code=402, detail="AI_PICTURES_USED:" + _ai_pictures_used_message(gen_info))
            text = request.post_text or request.content
            fields = myth_cards.from_post(text, request.style)
            if not fields:
                raise HTTPException(status_code=400, detail="Include a specific belief and what corrects it in your post.")
            owner = profile or {"name": user.get("name", "")}
            author = li.author_for_profile(profile, user["id"])
            img, kind = editorial.render(fields, owner, author=author, layout="myth")
            if kind != "myth" or img is None:
                raise HTTPException(status_code=400, detail="Try a shorter claim and correction so both fit on the card.")
            design = img.info.get("myth_design", "news")
            import io as image_io
            buf = image_io.BytesIO()
            img.save(buf, "PNG")
            if design == "illustrated":
                auth_module.increment_ai_pics(user["id"])
                notice = "One AI picture used."
            elif request.style == "myth_art":
                notice = "Used a drawn card instead. No AI picture charged."
            elif request.style != "myth" and request.style != "myth_" + design:
                notice = "Used the news layout to fit the full correction and its context."
            auth_module.increment_gens(user["id"])
            _remember_write(user["id"], owner.get("id", ""), "image", request, text, fmt="myth")
            return {"image_base64": base64.b64encode(buf.getvalue()).decode(), "format": "myth",
                    "kind": design, "headline": fields["mr_myth"], "alt_text": myth_cards.alt(fields),
                    "rendered_alt": myth_cards.alt(fields),
                    "post_text": text, "notice": notice, "options": [], "theme": ""}
        # Write sends the edited post in content. A hook card must never rewrite it.
        prefer = (profile or {}).get("card_prefer")
        explicit_hook = request.style in hook_card.STYLES
        if explicit_hook or (request.style == "illustration" and prefer in hook_card.STYLES
                             and request.post_text.strip() and not ref):
            import carousel
            text = request.post_text or request.content
            owner = profile or {"name": user.get("name", "")}
            author = li.author_for_profile(profile, user["id"])
            style = request.style if explicit_hook else prefer
            selection = hook_card.select_copy(text, style)
            headline = selection[0]
            first_theme = request.theme or hook_card.preferred_theme(owner, style)
            cards = []
            for theme in carousel._option_themes(first_theme, max(1, min(request.options, 3)), owner):
                card = hook_card.make(text, owner, author, theme, style, selection)
                if card:
                    cards.append({"image_base64": base64.b64encode(card["png"]).decode(),
                                  "format": card["format"], "kind": style, "theme": theme, "alt_text": card["alt"], "rendered_alt": card["alt"]})
            if cards:
                auth_module.increment_gens(user["id"])
                _remember_write(user["id"], owner.get("id", ""), "image", request, text, fmt="tweet_card")
                return {**cards[0], "headline": headline, "post_text": text, "notice": "",
                        "options": cards if len(cards) > 1 else []}
            if explicit_hook:
                raise HTTPException(status_code=400, detail="Use a complete opening line of up to 180 characters without links or emoji.")
        # The caption gets the same editor, copied-line check and length fit as a text post, while the
        # image is drawn (21 Nov 2026 audit: image captions skipped all three)
        from concurrent.futures import ThreadPoolExecutor
        from generator import polish_post, source_of
        polish_pool = ThreadPoolExecutor(max_workers=1)

        def _polished(c: dict):
            return polish_pool.submit(polish_post, c.get("post_text", ""), profile, source_of(context_text))

        def _caption(fut, c: dict) -> str:
            try:
                return fut.result(timeout=90) or c.get("post_text", "")
            except Exception:
                return c.get("post_text", "")
        if request.style == "card":
            from carousel import generate_image_post_from_text, render_image_post_png
            content = generate_image_post_from_text(context_text, company=profile)
            caption = _polished(content)
            author = li.author_for_profile(profile, user["id"]) or None   # the card is signed with their photo
            meta: dict = {}
            png_bytes = render_image_post_png(content, profile or {"name": "Voyce"}, author=author,
                                              theme=request.theme, meta=meta)
            opts = [{"png": png_bytes, **meta}]
            headline = content.get("card_headline", "")
        elif request.style == "data_chart" and chart_layout in report_charts.LAYOUTS:
            if request.chart_image_b64:
                raise HTTPException(status_code=400, detail="CHART_DATA:Paste the counts or scores for this format.")
            try:
                png_bytes, headline, alt = report_charts.render(
                    request.chart_data, chart_layout, request.chart_source, profile, request.chart_wide)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="CHART_DATA:" + str(exc)) from exc
            content = {"format": "diagram", "diagram_kind": chart_layout,
                       "post_text": raw_text, "alt_text": alt}
            caption = None
            opts = [{"png": png_bytes, "format": "diagram", "kind": chart_layout}]
        elif request.style == "data_chart":
            # the author's own numbers, pasted or in a screenshot, as an honest chart (30 Nov 2026); drawn by
            # Voyce, so it uses a generation, not an AI picture, and the post's text stays as written
            from carousel import chart_from_data, render_ai_image_options
            shot = _chart_image_bytes(request.chart_image_b64)
            if not (request.chart_data or "").strip() and not shot:
                raise HTTPException(status_code=400, detail="CHART_DATA:Paste your numbers or add a screenshot first.")
            content = chart_from_data(request.chart_data, shot, raw_text, profile, request.chart_source,
                                      layout=request.chart_layout)
            if content.get("error"):
                raise HTTPException(status_code=400, detail="CHART_DATA:" + content["error"])
            caption = None
            author = li.author_for_profile(profile, user["id"]) or None
            chart_profile = profile or {"name": user.get("name") or "Voyce"}
            try:
                opts = render_ai_image_options(content, chart_profile, author=author,
                                               theme=request.theme, n=request.options)
            except ValueError as exc:
                why = str(exc) if str(exc).endswith(".") else ""   # the drawing's own reason, for the author
                if request.chart_layout == "auto" and content.get("diagram_kind") == "chart":
                    content["chart_layout"] = "bars"
                    try:
                        opts = render_ai_image_options(content, chart_profile, author=author,
                                                       theme=request.theme, n=request.options)
                    except ValueError:
                        opts = []
                else:
                    opts = []
            if not opts or any(o.get("format") != "diagram" for o in opts):
                why = locals().get("why") or content.get("_draw_error") or ""
                raise HTTPException(status_code=400, detail="CHART_DATA:" + (why or "These labels do not fit. Shorten them "
                                                                                     "or try horizontal bars."))
            png_bytes = opts[0]["png"]
            headline = content.get("dg_title", "") or content.get("dg_line", "")
            if shot:
                notice = "The numbers were read from your screenshot: check them before you post."
        else:  # "illustration" — model picks the format; "tweet" — forced tweet card (rendered
            # server-side, never touches the image API); "scene" — forced AI illustration
            from carousel import generate_ai_image_post, render_ai_image_options
            # The design picked on Write; "illustration" (Auto) lets the writer choose
            force = {"concept": "concept", "tweet": "tweet_card", "scene": "scene", "photo_text": "photo_card",
                     "list": "list_card", "quote": "quote_card", "notebook": "notebook", "handwritten": "object_quote",
                     "diagram": "diagram", "your_photo": "your_photo", "statement": "statement_card",
                     "explainer": "explainer", "note": "note_card", "page": "page_card"}.get(request.style)
            if request.style == "your_photo" and not author_photos.count((profile or {}).get("id", "")):
                raise HTTPException(status_code=400, detail="NO_PHOTOS:Add a photo or two of yourself first, then make it again.")
            content = generate_ai_image_post(context_text, company=profile, force_format=force)
            caption = _polished(content)
            # The author's own picture template (sketch_banner.py, 2 Dec 2026: MB Sam's standard image) for Auto and
            # Idea picture while the plan has AI pictures; when it can't be made, the usual picture below
            import sketch_banner
            # "Your design" picked by name (the Idea picture tile, renamed for a profile with a template): their design
            # or a plain "try again", never a different design in its place (5 Dec 2026, Sam)
            own_asked = request.style == "concept" and bool(sketch_banner.template_of(profile))
            own = (sketch_banner.make(request.post_text or raw_text, profile, tries=2, keep_best=own_asked)
                   if request.style in ("illustration", "concept") and ai_left and sketch_banner.template_of(profile)
                   else None)
            if own_asked and not own:
                raise HTTPException(status_code=502, detail="Your design couldn't be drawn for this post just now. "
                                                            "Try again in a minute; nothing was taken from your plan.")
            # With the plan's AI pictures used up, Auto makes the card its writer would
            # otherwise have drawn (asking for a drawing by name was refused above)
            if content["format"] in _AI_PICTURE_FORMATS and not ai_left:
                if content["format"] == "explainer" and content.get("dg_left") and content.get("dg_right"):
                    content.update(format="diagram", diagram_kind="compare")   # the same point, drawn exactly
                elif content["format"] == "notebook" and len(content.get("dg_levels") or []) >= 3:
                    content.update(format="diagram", diagram_kind="ladder")    # hand-lettered by Voyce, exact
                elif content["format"] == "notebook" and len(content.get("dg_pairs") or []) >= 3:
                    content.update(format="diagram", diagram_kind="pairs")
                elif content["format"] == "notebook" and len(content.get("nb_items") or []) >= 3:
                    # the same framework as steps Voyce draws: no AI picture, every word exact
                    content.update(format="diagram", diagram_kind="steps", dg_title=content.get("nb_title", ""),
                                   dg_items=content.get("nb_items") or [])
                else:
                    content["format"] = "list_card" if content.get("card_points") else "quote_card"
                notice = _ai_pictures_used_message(gen_info) + " This one is a card."
            # Tweet, list and quote cards (and the card a failed photo falls back to) carry the
            # author's name and photo
            author = li.author_for_profile(profile, user["id"]) or None
            fallback_name = (profile or {}).get("name") or user.get("name") or "Voyce"
            if own:
                opts = [{"png": own["png"], "format": "concept", "kind": "sketch_banner"}]
                content["alt_text"] = own.get("alt", "") or content.get("alt_text", "")
            else:
                opts = render_ai_image_options(content, profile or {"name": fallback_name}, author=author,
                                               theme=request.theme, n=request.options)
            png_bytes = opts[0]["png"]
            headline = content.get("alt_text", "")
            if opts[0].get("format") in _AI_PICTURE_FORMATS:   # a drawing that fell back to a card isn't one
                auth_module.increment_ai_pics(user["id"])
                if gen_info["ai_limit"] != -1:
                    ai_after = max(0, gen_info["ai_limit"] - gen_info["ai_used"] - 1)
                    notice = f"{ai_after} AI picture{'' if ai_after == 1 else 's'} left in your plan."
            elif content["format"] in _AI_PICTURE_FORMATS and request.style != "illustration":
                # Only for a picture asked for by name: Auto may have chosen the card without trying to draw. It used to fall back without a word, even when the picture was asked for by name
                notice = ("The picture didn't pass Voyce's check, so this one is a card. Try again for a new "
                          "picture: this one isn't counted.")
        content["post_text"] = _caption(caption, content)
        polish_pool.shutdown(wait=False)
        if profile and profile.get("id") and opts and opts[0].get("format"):
            try:   # so Auto doesn't make the same kind of picture next time
                db.companies.update_one({"id": profile["id"]}, {"$set": {"last_picture_format": opts[0]["format"],
                                                                          "last_picture_kind": opts[0].get("kind", ""),
                                                                          "last_picture_design": opts[0].get("design", "")}})
            except Exception:
                logging.exception("could not store the last picture's format")
        auth_module.increment_gens(user["id"])   # one write-up, however many colour versions
        _remember_write(user["id"], (profile or {}).get("id"), "image", request,
                        (content.get("card_headline") or headline or "") + "\n\n" + content.get("post_text", ""),
                        fmt=opts[0].get("format", ""))
        return {
            "notice":       notice,
            "post_text":    content.get("post_text", ""),
            "image_base64": base64.b64encode(png_bytes).decode(),
            "headline":     headline,
            "alt_text":     opts[0].get("alt") or content.get("alt_text", ""),
            "rendered_alt": opts[0].get("alt", "") if opts[0].get("design") else "",
            "format":       opts[0].get("format", ""),
            "theme":        opts[0].get("theme", ""),
            "options":      ([{"image_base64": base64.b64encode(o["png"]).decode(), "theme": o.get("theme", ""),
                               "rendered_alt": o.get("alt", "") if o.get("design") else ""}
                              for o in opts] if len(opts) > 1 else []),
        }
    except HTTPException:
        raise   # a message meant for the user ("add a photo first"), not a generation failure
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_generation_error(e))
    finally:
        if style_token is not None:
            import llm as _llm
            _llm.style_reference.reset(style_token)


def _style_reference_bytes(b64: str) -> bytes | None:
    """The style reference picture, checked and shrunk to at most 1024 px (enough for a look, cheaper to send)."""
    if not (b64 or "").strip():
        return None
    import base64, io
    from PIL import Image
    try:
        raw = base64.b64decode(b64.split(",")[-1])
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im.thumbnail((1024, 1024))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
        return buf.getvalue()
    except Exception:
        raise HTTPException(status_code=400, detail="That style picture couldn't be read. Try a PNG or JPG under 10 MB.")


def _chart_image_bytes(b64: str) -> bytes | None:
    """The screenshot of the author's numbers, checked and kept at up to 1600 px so small figures stay legible."""
    if not (b64 or "").strip():
        return None
    import base64, io
    from PIL import Image
    try:
        raw = base64.b64decode(b64.split(",")[-1])
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=90)
        return buf.getvalue()
    except Exception:
        raise HTTPException(status_code=400, detail="CHART_DATA:That screenshot couldn't be read. Try a PNG or JPG under 10 MB.")


class ImageEditRequest(BaseModel):
    image_base64: str
    instruction: str
    profile_id: str = ""


@app.post("/generate/image/edit")
def edit_image(request: ImageEditRequest, x_token: str = Header(None)):
    """Change a picture in words ("fix the word on the folder", "make the background darker"): the image model
    edits the same picture, then Claude checks the change was made without breaking any words. Postiv and MagicPost
    let users do this; Voyce already repaired its own pictures this way behind the scenes. Not counted as a new
    picture; up to 15 changes a day."""
    import base64, io
    from PIL import Image
    from llm import generate_image, look_json
    from carousel import _small_jpeg, _cover_crop, _IMAGE_CHECK_SYSTEM, IMG_POST_W, IMG_POST_H
    user = _require_user(x_token)
    _rate_limit(f"imgedit:{user['id']}", 5)
    if not ratelimit.allow(f"imgedit-day:{user['id']}", 15, 86400):
        raise HTTPException(status_code=429, detail="That's 15 picture changes today. Make a new picture instead.")
    instr = " ".join((request.instruction or "").split())[:300]
    if len(instr) < 4:
        raise HTTPException(status_code=400, detail="Say what to change, for example \"make the folder blue\".")
    try:
        raw = base64.b64decode(request.image_base64.split(",")[-1])
        if not raw or len(raw) > 10 * 1024 * 1024:
            raise ValueError
        Image.open(io.BytesIO(raw)).verify()
    except Exception:
        raise HTTPException(status_code=400, detail="That picture couldn't be read. Make it again.")
    try:
        out = generate_image(
            f"Edit this image. {instr} Keep everything else exactly as it is: the same layout, colours, words, people "
            "and style. Every word already on it stays spelled exactly as it is now.",
            aspect_ratio="4:5", size="1K", edit=raw)
    except Exception:
        logging.exception("picture change failed")
        out = None
    if not out:
        raise HTTPException(status_code=502, detail="Couldn't make that change. Try saying it another way.")
    im = _cover_crop(Image.open(io.BytesIO(out)), IMG_POST_W, IMG_POST_H)
    try:
        verdict = look_json(
            f"The author asked for this change to their LinkedIn picture: \"{instr}\". This is the picture after it.\n"
            "A blocker here is also: the change they asked for was not made.", _small_jpeg(im.copy()),
            system=_IMAGE_CHECK_SYSTEM) or {}
    except Exception:
        verdict = {}
    if verdict.get("ok") is False:
        why = "; ".join(str(p) for p in (verdict.get("problems") or [])[:1])
        raise HTTPException(status_code=422, detail="The change didn't come out cleanly" + (f" ({why[:160]})" if why else "")
                            + ". Your picture is unchanged: try saying it another way.")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return {"image_base64": base64.b64encode(buf.getvalue()).decode()}


@app.post("/generate/caption")
async def generate_caption_manual(request: GenerateRequest, x_token: str = Header(None)):
    """Caption for a user-uploaded image post — no image is generated here."""
    user = _require_user(x_token)
    profile = _resolve_profile(user["id"], request.profile_id)
    _check_gen_limit(user)
    _rate_limit(f"gen:{user['id']}", 20)
    if not request.content.strip():
        raise HTTPException(status_code=400, detail="Add a few words about the image or paste your content.")
    try:
        raw_text = process_input(request.input_type, request.content)
    except ValueError as e:
        # processor.py raises ValueError carrying a message already written for the
        # user (which video, which cause). The generic wrapper below would replace
        # it with "Could not read that YouTube transcript", losing the reason.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=_friendly_fetch_error(e, request.input_type))
    try:
        from carousel import generate_caption_from_text
        context_text = _with_profile_context(profile, raw_text, 12000)
        data = generate_caption_from_text(context_text, company=profile)
        auth_module.increment_gens(user["id"])
        return {"post_text": data.get("post_text", ""), "alt_text": data.get("alt_text", "")}
    except Exception as e:
        raise HTTPException(status_code=502, detail=_friendly_generation_error(e))


# ── LinkedIn Post ──────────────────────────────────────────────────────────────
@app.post("/post/linkedin")
def post_linkedin(request: PostRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    conn = _conn_for(user, request.profile_id)
    if not li.is_connected(conn):
        raise HTTPException(status_code=401, detail="LinkedIn not connected.")
    text = "\n".join(line.strip() for line in request.text.splitlines())
    if request.dry_run:
        print(f"\n[DRY RUN] Would post to LinkedIn:\n{text}\n")
        return {"status": "dry_run", "preview": text}
    try:
        result = li.post_to_linkedin(conn, text, mentions=_tags_for(user, request.profile_id))
        analytics.capture(user["id"], "post_published", {"via": "write", "chars": len(text)})
        partner_panel.log(user, "posted", text[:140])
        return result
    except ValueError as e:
        # linkedin.py already turned the API status into something actionable;
        # the blanket handler below would replace it with "reconnect LinkedIn",
        # which is the wrong advice for a rate limit or a duplicate post.
        logging.exception("LinkedIn text post rejected")
        raise HTTPException(status_code=502, detail=str(e))
    except li.DeliveryUnknown as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        logging.exception("LinkedIn text post failed")
        raise HTTPException(status_code=502, detail="Failed to post to LinkedIn. Please reconnect LinkedIn and try again.")


# ── Scheduled Posts ────────────────────────────────────────────────────────────
@app.post("/schedule/linkedin")
def schedule_linkedin(request: ScheduleRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    p = partners.for_user(user)
    if p and not p["scheduling"]:
        raise HTTPException(status_code=403, detail=f"Scheduling isn't part of {p['brand']}. Post it when it's ready.")
    conn = _conn_for(user, request.profile_id)
    if not li.is_connected(conn):
        raise HTTPException(status_code=401, detail="LinkedIn not connected.")
    run_at = _as_naive_local(request.schedule_time)
    if run_at <= datetime.now():
        raise HTTPException(status_code=400, detail="Schedule time must be in the future.")
    job_id = secrets.token_urlsafe(8)
    scheduler.add_job(
        _do_scheduled_post,
        trigger="date",
        run_date=run_at,
        args=[request.text, job_id, request.dry_run, conn],
        id=job_id,
    )
    entry = {
        "id": job_id,
        "user_id": user["id"],
        "li_conn": conn,
        "text": request.text,
        "preview": request.text[:80] + ("..." if len(request.text) > 80 else ""),
        "scheduled_at": run_at.isoformat(),
        "status": "scheduled (dry run)" if request.dry_run else "scheduled",
    }
    db.scheduled.insert_one({**entry})
    entry.pop("text")
    return entry


@app.get("/schedule/list")
def list_scheduled(x_token: str = Header(None)):
    user = _require_user(x_token)
    rows = list(db.scheduled.find({"user_id": user["id"]}, {"_id": 0, "text": 0}).sort("scheduled_at", 1))
    for r in rows:
        try:   # with its offset, so the browser shows the right local time
            r["scheduled_at"] = datetime.fromisoformat(r["scheduled_at"]).astimezone().isoformat()
        except Exception:
            pass
    return rows


@app.delete("/schedule/{job_id}")
def cancel_scheduled(job_id: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    entry = db.scheduled.find_one({"id": job_id})
    if not entry or entry.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        scheduler.remove_job(job_id)
    except Exception:
        pass
    db.scheduled.update_one({"id": job_id}, {"$set": {"status": "cancelled"}})
    return {"cancelled": job_id}


# ── Company / Profile Management ───────────────────────────────────────────────
def _voice_sha(voice_posts: str) -> str:
    import hashlib
    return hashlib.sha256(" ".join((voice_posts or "").split()).encode()).hexdigest()[:16]


def _apply_voice_posts(company_id: str, voice_posts: str) -> dict | None:
    """Parse pasted recent posts into voice examples + a style analysis and store them. The same posts
    again (a save that resends the box unchanged) are not read twice: each reading is a paid Claude call."""
    if not (voice_posts or "").strip():
        return None
    sha = _voice_sha(voice_posts)
    if (get_company(company_id) or {}).get("voice_posts_sha") == sha:
        return None
    try:
        result = parse_pasted_posts(voice_posts)
        if result.get("top_posts"):
            save_linkedin_data(company_id, result)
            db.companies.update_one({"id": company_id}, {"$set": {"voice_posts_sha": sha}})
            return result
    except Exception:
        pass
    return None


def _profile_ai_cap(user: dict, company: dict | None, voice_posts: str, website_url: str):
    """Count a profile save against the day's profile analyses only when it makes the AI read something
    new: posts it hasn't read, or a website that changed."""
    new_posts = bool((voice_posts or "").strip()) and _voice_sha(voice_posts) != (company or {}).get("voice_posts_sha")
    new_site = bool((website_url or "").strip()) and website_url.strip() != (company or {}).get("website_url", "")
    if new_posts or new_site:
        _daily_cap(user, "profile_ai")


def _clean_li_photo(data: dict) -> dict:
    """Keep a profile's photo only with a LinkedIn link, and only as a real image: re-encoded
    to a small JPEG (base64), whatever was sent."""
    raw = (data.get("li_photo") or "").strip()
    data["li_photo"] = ""
    if not raw or not (data.get("linkedin_url") or "").strip():
        return data
    try:
        import base64, io
        from PIL import Image
        blob = base64.b64decode(raw.split(",", 1)[1] if raw.startswith("data:") else raw)
        if len(blob) <= 2_000_000:
            im = Image.open(io.BytesIO(blob)).convert("RGB")
            im.thumbnail((256, 256))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
            data["li_photo"] = base64.b64encode(buf.getvalue()).decode()
    except Exception:
        pass
    return data


TEAM_MAX_PROFILES = 200   # Sales team (admins / sales_access): sample profiles for prospects; a cap only against runaway loops
DEFAULT_POST_DAYS = [0, 2, 4]   # a new profile posts Mon, Wed, Fri (2 Dec 2026)


@app.post("/companies")
def create_company(request: CompanyRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    pro = _is_pro(user)
    existing = list_companies(user["id"])
    # Three profiles on every plan; on Pro each can post to its own LinkedIn
    # account. Accounts that already have more keep them — this only blocks new ones.
    max_profiles = payments.MAX_PROFILES
    import sales
    partner = partners.for_user(user)
    if partner:
        max_profiles = partner["profiles_per_seat"]   # each client posts as themselves
    elif sales.is_member(user):
        max_profiles = TEAM_MAX_PROFILES   # the Voyce team makes a profile per prospect sample
    if len(existing) >= max_profiles:
        raise HTTPException(status_code=400, detail=(
            f"You've reached the limit of {max_profiles} profiles. Delete one to add another."))
    if not sales.is_member(user):   # the team makes a profile per prospect sample
        # delete-and-recreate started a fresh website read and ideas run each time (3 Nov 2026 review)
        _daily_cap(user, "profiles")
    _profile_ai_cap(user, None, request.voice_posts, request.website_url)
    try:
        data = _clean_li_photo(request.model_dump())
        data["user_id"] = user["id"]
        # Daily automation is an explicit opt-in: every new profile starts paused so
        # nothing ever auto-posts before the user deliberately turns it on. A partner's client is the exception:
        # the morning draft is what their seat is for, and on a partner's address nothing posts without Approve.
        data["active"] = bool(partner and not partner["auto_posting"])
        if data["active"]:
            data["approval_mode"] = True
        if not pro:
            # Automated carousels are a Pro feature
            data["carousel_enabled"] = False
        # A Pro profile starts with one carousel a week (24 Nov 2026: off by default hid the format that gets
        # saved most); the card and the author's own week change it
        data["carousels_per_week"] = 1 if pro else 0
        company = save_company(data)
        if partner:   # save_company keeps only its own fields: the partner's tag goes on here
            db.companies.update_one({"id": company["id"]}, {"$set": {"partner_id": partner["id"]}})
            company["partner_id"] = partner["id"]
        else:
            # 3 posts a week, Mon/Wed/Fri, by default (2 Dec 2026, Rishav; the creator teardown: total engagement
            # peaks at 2-4 posts a week, and a post within 24 h of the last one costs about 8%). Edit your week
            # changes it; partner seats keep their partner's daily drafts.
            db.companies.update_one({"id": company["id"]}, {"$set": {"post_days": DEFAULT_POST_DAYS}})
            company["post_days"] = list(DEFAULT_POST_DAYS)
        vp = _apply_voice_posts(company["id"], request.voice_posts)
        if vp:
            company["linkedin_top_posts"] = vp["top_posts"]
            company["linkedin_analysis"] = vp["analysis"]
        if company.get("active", True):
            _setup_company_cron(company)
        db.users.update_one({"id": user["id"]}, {"$set": {"onboarding_done": True}})
        analytics.capture(user["id"], "profile_created", {"profile_type": company.get("profile_type", ""),
                                                          "has_voice_posts": bool(vp), "profiles": len(existing) + 1})
        return company
    except Exception:
        logging.exception("company save failed")
        raise HTTPException(status_code=500, detail="Could not save the profile. Please try again.")


def partner_profile_from_invite(user: dict, partner: dict, setup: dict) -> dict | None:
    """A client the partner set up when inviting them (partner_panel.invite): their profile is made as they
    join, with daily drafts on and approval locked, so they skip onboarding and land on Today. The landing page
    promises that CUSP sets up the voice; this is where it does (4 Nov 2026 launch audit)."""
    if not (setup.get("industry") or "").strip() or list_companies(user["id"]):
        return None
    post_time = setup.get("post_time") or "09:00"
    data = {"name": (setup.get("name") or user.get("name") or user.get("email", "").split("@")[0])[:80],
            "industry": setup["industry"], "designation": setup.get("designation", ""),
            "tone": setup.get("tone") or "professional", "knowledge": setup.get("knowledge", ""),
            "post_time": post_time if re.fullmatch(r"\d{2}:\d{2}", post_time) else "09:00",
            "timezone": valid_tz(setup.get("timezone", "")) or "", "profile_type": "personal",
            "user_id": user["id"], "active": not partner["auto_posting"], "approval_mode": True}
    company = save_company(data)
    db.companies.update_one({"id": company["id"]}, {"$set": {"partner_id": partner["id"]}})
    company["partner_id"] = partner["id"]
    if company.get("active"):
        _setup_company_cron(company)
    db.users.update_one({"id": user["id"]}, {"$set": {"onboarding_done": True}})
    if (setup.get("voice_posts") or "").strip():   # a paid read of their posts: not in the way of joining
        threading.Thread(target=_apply_voice_posts, args=(company["id"], setup["voice_posts"]), daemon=True).start()
    analytics.capture(user["id"], "profile_created", {"profile_type": "personal", "via": "partner_invite",
                                                      "has_voice_posts": bool(setup.get("voice_posts"))})
    return company


@app.delete("/companies/{company_id}/voice")
def reset_company_voice(company_id: str, x_token: str = Header(None)):
    """Clear a profile's learned voice (style analysis + stored sample posts).

    Posts fall back to the selected tone until the user teaches a fresh voice —
    the escape hatch for voice trained on posts the user regrets."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    save_linkedin_data(company_id, {})
    return {"ok": True}


@app.get("/companies")
def get_companies(x_token: str = Header(None)):
    user = _require_user(x_token)
    companies = list_companies(user["id"])
    from autonomous import get_post_type_info, get_week_plan, get_week_forecast, carousel_mode, POST_TYPE_DESCRIPTIONS
    from concurrent.futures import ThreadPoolExecutor

    # Each profile needs a few database reads, and the database is a 60 ms round trip away
    # (Render Singapore to Atlas Mumbai): one after another, 15 profiles took about 5 s on every
    # load of Write or Settings. They run side by side now, and the LinkedIn account behind them
    # (usually one, shared) is read once instead of three times per profile.
    def plan(c: dict) -> None:
        c["carousels_per_week"] = carousel_mode(c)
        try:
            c["week_forecast"] = get_week_forecast(c)
        except Exception:
            logging.exception("[Forecast] failed")
            c["week_forecast"] = []
        info = get_post_type_info(c)
        c["next_post_type"] = info["next_post_type"]
        c["next_post_type_desc"] = info.get("next_post_type_desc", "")
        c["recent_post_types"] = info["recent_post_types"]
        c["week_plan"] = get_week_plan(c)
        c["post_type_descriptions"] = POST_TYPE_DESCRIPTIONS
        try:   # several topics: which one the next daily post is about
            from autonomous import _topic_for_today
            c["next_topic"] = _topic_for_today(c)
        except Exception:
            c["next_topic"] = ""

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(plan, companies))   # list() so an error in one surfaces here, as it did in the loop
    import growth_plan
    for c in companies:   # the plan card on Today, for a person's own profile (2 Dec 2026 rollout)
        c["growth_on"] = growth_plan.growth_on(c)
    # How many photos each profile has, for "What Voyce knows" in Settings: one query for all of them
    try:
        counts = {r["_id"]: r["n"] for r in db.author_photos.aggregate([
            {"$match": {"company_id": {"$in": [c["id"] for c in companies]}}},
            {"$group": {"_id": "$company_id", "n": {"$sum": 1}}}])}
    except Exception:
        counts = {}
    try:   # and their work pictures (campaigns, results, awards, team: 1 Dec 2026)
        wcounts = {r["_id"]: r["n"] for r in db.work_media.aggregate([
            {"$match": {"company_id": {"$in": [c["id"] for c in companies]}}},
            {"$group": {"_id": "$company_id", "n": {"$sum": 1}}}])}
    except Exception:
        wcounts = {}
    try:   # the Instagram account each profile posts to (1 Dec 2026)
        igs = {r["company_id"]: r.get("username", "") for r in db.ig_connections.find(
            {"company_id": {"$in": [c["id"] for c in companies]}}, {"company_id": 1, "username": 1})}
    except Exception:
        igs = {}
    for c in companies:
        c["photo_count"] = counts.get(c["id"], 0)
        c["work_count"] = wcounts.get(c["id"], 0)
        c["ig_username"] = igs.get(c["id"], "")
    accounts: dict = {}
    for c in companies:
        # Which LinkedIn this profile publishes to: its own (a client's), or the user's.
        conn = li.connection_for(c, user["id"])
        if conn not in accounts:
            accounts[conn] = li.connection_info(conn)
        info = accounts[conn]
        c["li"] = {"own_account": bool(c.get("li_conn")), "connected": info["connected"],
                   "name": info["name"] if c.get("li_conn") else "", "expires_at": info["expires_at"]}
        c.pop("li_conn", None)
        c["caption_learning"] = bool(c.get("caption_learning"))
        c["caption_count"] = len(c.pop("caption_samples", []))
    return companies


class SetupAnswers(BaseModel):
    goal: str | None = None
    audience: str | None = None
    start_band: str | None = None
    start_freq: str | None = None
    offer_line: str | None = None
    offer_link: str | None = None


@app.post("/companies/{company_id}/setup-answers")
def setup_answers(company_id: str, body: SetupAnswers, x_token: str = Header(None)):
    """The onboarding questions answered while the first post is written (2 Dec 2026: the form had grown to 11
    questions above its button, so only the topic stays on screen 1). Sets only what was sent, cleaned as on create."""
    from company import (clean_goal, clean_audience, clean_choice, clean_offer_line, clean_offer_link,
                         START_BANDS, START_FREQS)
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    _rate_limit(f"setup-answers:{user['id']}", 60)
    clean = {"goal": clean_goal, "audience": clean_audience, "offer_line": clean_offer_line, "offer_link": clean_offer_link,
             "start_band": lambda v: clean_choice(v, START_BANDS), "start_freq": lambda v: clean_choice(v, START_FREQS)}
    upd = {k: clean[k](getattr(body, k) or "") for k in body.model_fields_set if k in clean}
    if upd:
        db.companies.update_one({"id": company_id}, {"$set": upd})
    return {"saved": sorted(upd)}


@app.put("/companies/{company_id}")
def edit_company(company_id: str, request: CompanyRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    _rate_limit(f"profile-edit:{user['id']}", 30, 3600)
    _profile_ai_cap(user, company, request.voice_posts, request.website_url)
    try:
        data = _clean_li_photo(request.model_dump())
        if not _is_pro(user):
            data["carousel_enabled"] = False
        for k in ("offer_line", "offer_link", "start_band", "start_freq"):   # a form without these leaves them as they are
            if k not in request.model_fields_set:
                data.pop(k, None)
            else:
                data[k] = " ".join(str(data[k] or "").split())
        updated = update_company(company_id, data)
        vp = _apply_voice_posts(company_id, request.voice_posts)
        if vp and updated:
            updated["linkedin_top_posts"] = vp["top_posts"]
            updated["linkedin_analysis"] = vp["analysis"]
        if updated and updated.get("active", True):
            _setup_company_cron(updated)
        return updated
    except Exception:
        logging.exception("company save failed")
        raise HTTPException(status_code=500, detail="Could not save the profile. Please try again.")


@app.delete("/companies/{company_id}")
def remove_company(company_id: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        scheduler.remove_job(f"auto_{company_id}")
    except Exception:
        pass
    if company.get("li_conn"):
        li.logout(company["li_conn"])
    delete_company(company_id)
    try:   # what they made on Write goes with the profile
        db.write_history.delete_many({"profile_id": company_id, "user_id": user["id"]})
        write_drafts.delete_profile(user["id"], company_id)
    except Exception:
        logging.exception("[Write] could not delete the profile's history")
    try:
        # The id can be given to the next profile with the same name, someone else's included, so nothing of
        # this one may stay attached to it: drafts waiting for approval go, today's ideas (made from its notes)
        # go, and its post log is kept for the counts under an id no profile can get (3 Nov 2026 review).
        db.pending_posts.update_many({"company_id": company_id, "user_id": user["id"], "status": "pending"},
                                     {"$set": {"status": "discarded"}})
        db.daily_ideas.delete_many({"profile_id": company_id, "user_id": user["id"]})
        db.post_log.update_many({"company_id": company_id},
                                {"$set": {"company_id": f"{company_id}~deleted~{datetime.now():%Y%m%d%H%M%S}"}})
    except Exception:
        logging.exception("[Profiles] could not detach the deleted profile's drafts and log")
    return {"deleted": company_id}


@app.post("/companies/{company_id}/toggle")
def toggle(company_id: str, request: ToggleRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    if request.active:
        info = auth_module.get_gen_info(user["id"])
        free_drafts = False
        if not _is_pro(user):
            # Free morning drafts (5 Dec 2026, GTM audit: free sign-ups never saw the product). A free account turns on
            # drafts for ONE profile, within its tries, always with approval; a partner seat stays the partner's rule.
            if partners.for_user(user):
                _require_pro(user, "automation")
            if info.get("limit", -1) != -1 and info.get("used", 0) >= info["limit"]:
                raise HTTPException(status_code=403, detail=(
                    "PLAN_LIMIT:Your free tries are used up. Pro continues the morning drafts: ₹2,999 a month in India, "
                    "$49 elsewhere."))
            others = [c for c in list_companies(user["id"]) if c.get("active") and c.get("id") != company_id]
            if others:
                raise HTTPException(status_code=403, detail=(
                    f"PLAN_LIMIT:The free plan sends morning drafts for one profile. Turn them off on "
                    f"\"{others[0].get('name', 'your other profile')}\" first, or see Pro for up to 3."))
            free_drafts = True
        # Every Pro covers one profile on morning drafts (5 Dec 2026; India since 16 Nov): AI cost grows with
        # daily profiles. Writing by hand works with every profile. Admins and partner seats are not capped here.
        if info.get("plan") == "pro":
            others = [c for c in list_companies(user["id"]) if c.get("active") and c.get("id") != company_id]
            if len(others) >= payments.PRO_AUTOPILOT_PROFILES:
                raise HTTPException(status_code=403, detail=(
                    f"PLAN_LIMIT:Pro includes {payments.PRO_AUTOPILOT_PROFILES} profile on morning drafts. Turn them "
                    f"off on \"{others[0].get('name', 'your other profile')}\" first; you can still write with every "
                    "profile by hand. Need drafts for more profiles? Email hello@voyce.co.in."))
        # Arming chooses the review mode in the same step. Without an explicit
        # choice it asks before every post; publishing unreviewed needs consent.
        approval = True if request.approval_mode is None else request.approval_mode
        if partners.for_user(user) and not partners.for_user(user)["auto_posting"]:
            approval = True   # a partner seat's daily post always waits for the client's Approve
        if free_drafts:
            approval = True   # free drafts are always approved by the person; automatic posting is Pro
        if not approval and not request.auto_consent:
            raise HTTPException(status_code=400, detail=_CONSENT_DETAIL)
        fields = {"approval_mode": approval, "resumed_at": datetime.now().isoformat()}   # the unanswered count restarts
        if not approval:
            fields["auto_post_consent_at"] = datetime.now().isoformat()
        import growth_plan
        if growth_plan.growth_on(company) and not company.get("growth_start"):
            # the growth plan starts the week posting does (2 Dec 2026 rollout), at week 1
            from autonomous import _local_today
            day = _local_today(company)
            fields["growth_start"] = (day - timedelta(days=day.weekday())).isoformat()
        db.companies.update_one({"id": company_id}, {"$set": fields, "$unset": {"paused_reason": "", "paused_at": ""}})
    toggle_company(company_id, request.active)
    analytics.capture(user["id"], "daily_posting_enabled" if request.active else "daily_posting_disabled",
                      {"approval_mode": bool(request.approval_mode is not False)})
    company = get_company(company_id)
    if company:
        if request.active:
            _setup_company_cron(company)
        else:
            try:
                scheduler.remove_job(f"auto_{company_id}")
            except Exception:
                pass
    return {"active": request.active}


class CarouselPatch(BaseModel):
    theme: str | None = None
    per_week: int | str | None = None   # 0-3, or "alt" (every other day)


@app.patch("/companies/{company_id}/carousel")
def toggle_carousel(company_id: str, request: CarouselPatch | None = None, x_token: str = Header(None)):
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    import db as _db
    from autonomous import CAROUSEL_CHOICES
    if request is not None and request.per_week is not None:
        n = request.per_week
        if isinstance(n, str) and n.isdigit():
            n = int(n)
        if n not in CAROUSEL_CHOICES:
            raise HTTPException(status_code=400, detail="Carousels per week: 0, 1, 2, 3 or every other day.")
        if n:
            _require_pro(user, "carousel")
        _db.companies.update_one({"id": company_id}, {"$set": {"carousels_per_week": n, "carousel_enabled": bool(n)}})
        return {"carousels_per_week": n, "carousel_enabled": bool(n), "carousel_theme": company.get("carousel_theme", "")}
    # With a theme in the body this sets the theme; with no body it toggles on/off.
    if request is not None and request.theme is not None:
        _db.companies.update_one({"id": company_id}, {"$set": {"carousel_theme": request.theme}})
        return {"carousel_enabled": company.get("carousel_enabled", False), "carousel_theme": request.theme}
    new_val = not company.get("carousel_enabled", False)
    if new_val:
        _require_pro(user, "carousel")
    _db.companies.update_one({"id": company_id}, {"$set": {"carousel_enabled": new_val,
                                                           "carousels_per_week": "alt" if new_val else 0}})
    return {"carousel_enabled": new_val, "carousel_theme": company.get("carousel_theme", "")}


@app.patch("/companies/{company_id}/approval")
def toggle_approval(company_id: str, request: ApprovalRequest | None = None,
                    x_token: str = Header(None)):
    """Set 'ask me before it posts': scheduled runs hold posts for approval
    instead of publishing. Switching it OFF means publishing without review,
    so that direction needs the user's explicit consent."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    req = request or ApprovalRequest()
    new_val = (not company.get("approval_mode", False)) if req.approval_mode is None else req.approval_mode
    p = partners.for_user(user)
    if p and not p["auto_posting"] and not new_val:
        raise HTTPException(status_code=403, detail=(
            f"On {p['brand']}, every post waits for your Approve: LinkedIn's rules don't allow posting without it."))
    fields = {"approval_mode": new_val}
    if not new_val:
        if not req.auto_consent:
            raise HTTPException(status_code=400, detail=_CONSENT_DETAIL)
        fields["auto_post_consent_at"] = datetime.now().isoformat()
    db.companies.update_one({"id": company_id}, {"$set": fields})
    return {"approval_mode": new_val}


class ReminderRequest(BaseModel):
    on: bool


@app.patch("/companies/{company_id}/reminder")
def set_evening_reminder(company_id: str, request: ReminderRequest, x_token: str = Header(None)):
    """The one reminder for a draft still waiting about 10 hours later (notify.approval_reminders). Off unless the
    person turns it on in Settings (7 Dec 2026): by default each draft is one email."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    db.companies.update_one({"id": company_id}, {"$set": {"evening_reminder": bool(request.on)}})
    return {"evening_reminder": bool(request.on)}


@app.patch("/companies/{company_id}/timezone")
def set_timezone(company_id: str, request: TimezoneRequest, x_token: str = Header(None)):
    """Move a profile's post time to another zone (same wall-clock time)."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    tz = valid_tz(request.timezone)
    if not tz:
        raise HTTPException(status_code=400, detail="Unknown time zone")
    db.companies.update_one({"id": company_id}, {"$set": {"timezone": tz}})
    company["timezone"] = tz
    if company.get("active"):
        _setup_company_cron(company)
    return {"timezone": tz}


@app.get("/pending")
def pending_posts(x_token: str = Header(None)):
    user = _require_user(x_token)
    from autonomous import list_pending_posts
    return list_pending_posts(user["id"])


class ApproveRequest(BaseModel):
    text: str = ""       # caption edited in the queue; empty means publish as generated
    publish_on: str = ""  # a later posting day (profile-local date) to keep it for; empty posts now


@app.post("/pending/{pending_id}/approve")
def approve_pending(pending_id: str, request: ApproveRequest | None = None,
                    x_token: str = Header(None)):
    user = _require_user(x_token)
    from autonomous import approve_pending_post, hold_pending_post
    if request and request.publish_on:
        result = hold_pending_post(pending_id, user["id"], request.publish_on[:10], edited_text=request.text)
        if result.get("error") == "bad_day":
            raise HTTPException(status_code=400, detail="Pick one of the next days you post on.")
        if result.get("error"):
            raise HTTPException(status_code=404, detail="That post is no longer pending.")
        analytics.capture(user["id"], "post_held", {"via": "app", "edited": bool(request.text)})
        return result
    # Drafts are written before LinkedIn is connected (a partner's client), so say so instead of "try again"
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user["id"], "status": "pending"},
                                     {"_id": 0, "company_id": 1, "format": 1})
    if pend and pend.get("format") != "diy_video":
        company = db.companies.find_one({"id": pend.get("company_id"), "user_id": user["id"]}, {"_id": 0}) or {}
        if not li.is_connected(li.connection_for(company, user["id"])):
            raise HTTPException(status_code=409, detail="LINKEDIN_NEEDED: Connect your LinkedIn to publish this post. "
                                                        "It waits here until you do.")
    try:
        result = approve_pending_post(pending_id, user["id"],
                                      edited_text=(request.text if request else ""))
    except li.DeliveryUnknown as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        logging.exception("pending approve failed")
        raise HTTPException(status_code=502,
                            detail="LinkedIn publish failed — the post is still waiting here; try again.")
    if result.get("error") == "expired":
        raise HTTPException(status_code=410, detail="This post expired before it was approved, so it won't go out.")
    if result.get("error"):
        raise HTTPException(status_code=404, detail="That post is no longer pending.")
    analytics.capture(user["id"], "post_approved", {"via": "app", "edited": bool(request and request.text)})
    return result


@app.post("/pending/{pending_id}/unhold")
def unhold_pending(pending_id: str, x_token: str = Header(None)):
    """A draft kept for a later day, back to waiting: "Post it now instead" approves it straight after."""
    user = _require_user(x_token)
    r = db.pending_posts.update_one({"id": pending_id, "user_id": user["id"], "status": "held"},
                                    {"$set": {"status": "pending", "kept": True}, "$unset": {"publish_on": "", "held_at": ""}})
    if not r.modified_count:
        raise HTTPException(status_code=404, detail="That post is not on hold.")
    db.post_log.update_many({"pending_id": pending_id, "status": "held"},
                            {"$set": {"status": "pending_approval"}, "$unset": {"publish_on": ""}})
    return {"status": "pending"}


# ── Edits that stay, drafts that come back (5 Dec 2026, CUSP) ────────────────────────────────────────────────
class PendingTextRequest(BaseModel):
    text: str = ""


@app.post("/pending/{pending_id}/text")
def save_pending_text_route(pending_id: str, request: PendingTextRequest, x_token: str = Header(None)):
    """The Today card's text, saved as it's typed: the edited draft is kept until it's posted, kept for a day or
    skipped, and the next morning's draft doesn't replace it."""
    user = _require_user(x_token)
    _rate_limit(f"pendtext:{user['id']}", 120)
    from autonomous import save_pending_text
    result = save_pending_text(pending_id, user["id"], request.text)
    if result.get("error") == "empty":
        raise HTTPException(status_code=400, detail="The post is empty. Write something, or skip it.")
    if result.get("error") == "too_long":
        raise HTTPException(status_code=400, detail="LinkedIn posts can be up to 3,000 characters.")
    if result.get("error"):
        raise HTTPException(status_code=404, detail="That post is no longer waiting, so the change wasn't saved.")
    if result.get("first"):
        analytics.capture(user["id"], "draft_edit_saved", {})
    return {"status": result["status"]}


class LinkedInCheckRequest(BaseModel):
    live: bool   # True: the post is on LinkedIn; False: it isn't, so it goes back to Today


@app.post("/pending/{pending_id}/linkedin-check")
def linkedin_check_route(pending_id: str, request: LinkedInCheckRequest, x_token: str = Header(None)):
    """The author's answer for a post LinkedIn didn't confirm (15 Dec 2026): it's live, or it isn't and waits in
    Today again (the page then approves it)."""
    user = _require_user(x_token)
    _rate_limit(f"pendcheck:{user['id']}", 20)
    from autonomous import resolve_unknown
    result = resolve_unknown(pending_id, user["id"], request.live)
    if result.get("error"):
        raise HTTPException(status_code=404, detail="This post isn't waiting for a check any more.")
    analytics.capture(user["id"], "delivery_checked", {"live": request.live})
    return result


@app.post("/pending/{pending_id}/restore")
def restore_pending_route(pending_id: str, x_token: str = Header(None)):
    """From Post history: a replaced, expired or skipped draft back in Today."""
    user = _require_user(x_token)
    _rate_limit(f"pendrestore:{user['id']}", 20)
    from autonomous import restore_pending
    result = restore_pending(pending_id, user["id"])
    if result.get("error") == "no_profile":
        raise HTTPException(status_code=409, detail="The profile this post was written for has been deleted.")
    if result.get("error") == "not_restorable":
        raise HTTPException(status_code=409, detail="This one can't come back: it was posted, or it's a video day.")
    if result.get("error"):
        raise HTTPException(status_code=404, detail="Post not found.")
    if not result.get("already"):
        analytics.capture(user["id"], "draft_restored", {"was": result.get("was", "")})
        partner_panel.log(user, "restored", "Brought back a draft from Post history")
    return result


@app.get("/pending/{pending_id}/view")
def view_pending_route(pending_id: str, x_token: str = Header(None)):
    """One draft in full, for Post history."""
    user = _require_user(x_token)
    from autonomous import pending_view
    view = pending_view(pending_id, user["id"])
    if not view:
        raise HTTPException(status_code=404, detail="Post not found.")
    return view


# ── Write's Recent on the account (5 Dec 2026, fix D: write_drafts.py) ────────────────────────────────────────
class WriteDraftBody(BaseModel):
    kind: str = "post"
    profile_id: str | None = None
    name: str | None = None
    text: str | None = None
    hook: str | None = None
    look: dict | str | None = None
    content: dict | list | None = None
    img: str | None = None        # "" = the picture was removed; left out = unchanged
    mime: str | None = None
    image_style: str | None = Field(default=None, max_length=64)
    image_format: str | None = Field(default=None, max_length=64)
    image_upload: bool | None = None
    alt: str | None = None        # the picture's description, read out by screen readers on LinkedIn
    pdf: str | None = None
    updated_ms: int | None = None
    media_ms: int | None = None
    media_away: bool | None = None   # sent without its picture/PDF (an older draft): the file stays on that device


class WriteDraftStatus(BaseModel):
    status: str = ""             # "posted" | "kept" | ""
    kept_for: str = ""


def _draft_id(cid: str) -> int:
    try:
        n = int(cid)
    except ValueError:
        raise HTTPException(status_code=404, detail="Draft not found.")
    if not 1_000_000_000_000 <= n <= 9_999_999_999_999:   # a browser draft id is a millisecond timestamp
        raise HTTPException(status_code=404, detail="Draft not found.")
    return n


@app.get("/write-drafts")
def list_write_drafts(x_token: str = Header(None)):
    """What this account made on Write, newest first, for Recent on any device and for Post history."""
    user = _require_user(x_token)
    return write_drafts.list_for(user["id"])


@app.get("/write-drafts/{cid}")
def get_write_draft(cid: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    d = write_drafts.get(user["id"], _draft_id(cid))
    if not d:
        raise HTTPException(status_code=404, detail="Draft not found.")
    return d


@app.put("/write-drafts/{cid}")
def put_write_draft(cid: str, body: WriteDraftBody, x_token: str = Header(None)):
    user = _require_user(x_token)
    _rate_limit(f"wdraft:{user['id']}", 300)
    result = write_drafts.save(user["id"], _draft_id(cid), body.model_dump(exclude_unset=True))
    if result.get("error") == "deleted":
        raise HTTPException(status_code=410, detail="This draft was removed on another device.")
    return result


@app.post("/write-drafts/{cid}/status")
def status_write_draft(cid: str, body: WriteDraftStatus, x_token: str = Header(None)):
    user = _require_user(x_token)
    if not write_drafts.set_status(user["id"], _draft_id(cid), body.status, body.kept_for):
        raise HTTPException(status_code=404, detail="Draft not found.")
    return {"ok": True}


@app.delete("/write-drafts/{cid}")
def delete_write_draft(cid: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    write_drafts.delete(user["id"], _draft_id(cid))
    return {"ok": True}


# ── Keep a post made on Write for a later posting day (2 Dec 2026, CUSP) ─────────────────────────────────────
def _own_profile(user: dict, profile_id: str) -> dict:
    company = get_company(profile_id) if profile_id else None
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Profile not found")
    return company


@app.get("/hold-days")
def keep_days(profile_id: str = "", x_token: str = Header(None)):
    """The days a post can be kept for: the profile's posting days in the next four weeks, one post a day."""
    user = _require_user(x_token)
    from autonomous import hold_days
    company = _own_profile(user, profile_id or ((_resolve_profile(user["id"]) or {}).get("id", "")))
    return {"days": hold_days(company), "post_time": company.get("post_time", "09:00"),
            "profile_id": company["id"]}


@app.post("/pending/keep")
async def keep_for_later(text: str = Form(...), publish_on: str = Form(...), profile_id: str = Form(""),
                         kind: str = Form("text"), alt_text: str = Form(""), file: UploadFile | None = File(None),
                         slides: list[UploadFile] = File(default=[]), x_token: str = Header(None)):
    """A post made on Write, kept for one of the profile's next posting days: it goes out at the profile's post
    time that day, and shows in Today until then (Post it now instead, or Skip)."""
    user = _require_user(x_token)
    _rate_limit(f"keep:{user['id']}", 30)
    company = _own_profile(user, profile_id or ((_resolve_profile(user["id"]) or {}).get("id", "")))
    text = "\n".join(line.strip() for line in (text or "").splitlines()).strip()
    if not text:
        raise HTTPException(status_code=400, detail="Write the post first.")
    if len(text) > 3000:
        raise HTTPException(status_code=400, detail="LinkedIn posts can be up to 3,000 characters.")
    kind = kind if kind in ("text", "image", "carousel") else "text"
    asset_b64, slides_b64 = "", []
    if kind != "text":
        if not file:
            raise HTTPException(status_code=400, detail="The picture didn't come through. Try again.")
        raw = await file.read()
        if len(raw) > (20 if kind == "carousel" else 8) * 1024 * 1024:
            raise HTTPException(status_code=400, detail="That file is too large to keep.")
        asset_b64 = base64.b64encode(raw).decode()
        for f in slides[:20]:
            b = await f.read()
            if 0 < len(b) <= 3 * 1024 * 1024:
                slides_b64.append(base64.b64encode(b).decode())
    from autonomous import keep_written_post
    result = keep_written_post(company, publish_on[:10], text, fmt=kind, asset_b64=asset_b64,
                               slides_b64=slides_b64, alt_text=alt_text)
    if result.get("error") == "bad_day":
        raise HTTPException(status_code=400, detail="Pick one of the posting days in the list. That day may already have a post.")
    if result.get("error"):
        raise HTTPException(status_code=400, detail="Write the post first.")
    analytics.capture(user["id"], "post_kept", {"via": "write", "kind": kind})
    partner_panel.log(user, "kept", f"For {result['label']}: " + text[:120])
    return {**result, "post_time": company.get("post_time", "09:00")}


# ── The accounts a post can tag on LinkedIn (tags.py, 2 Dec 2026) ───────────────────────────────────────────
class TagListRequest(BaseModel):
    items: list = []


@app.get("/tags")
def get_tags(x_token: str = Header(None)):
    """The account's own list (editable), its partner team's (read-only here), and the people it can add."""
    import tags
    user = _require_user(x_token)
    pid = user.get("partner_id", "")
    return {"mine": tags.get_list(f"user:{user['id']}"),
            "team": tags.get_list(f"partner:{pid}") if pid else [],
            "team_name": (partners.get(pid) or {}).get("company_short", "") if pid else "",
            "people": tags.people_options([user["id"]]), "max": tags.MAX_ITEMS}


@app.put("/tags")
def put_tags(req: TagListRequest, x_token: str = Header(None)):
    import tags
    user = _require_user(x_token)
    _rate_limit(f"tags:{user['id']}", 30)
    try:
        items = tags.validate(req.items, tags.people_options([user["id"]]))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    tags.save_list(f"user:{user['id']}", items, by=user["id"])
    return {"mine": items}


_APPROVE_DONE = {
    "delivery_unknown": ("Check LinkedIn", "LinkedIn didn't confirm this post, so it may or may not be live. Check your "
                                            "LinkedIn activity: if it's there, you're done. If it isn't, open Today in "
                                            "Voyce and tap \"It's not there, post it\". Voyce won't send it twice on its own."),
    "approved":   ("Already posted", "This post was approved and is live on LinkedIn."),
    "publishing": ("Posting now", "This post is being published. Check LinkedIn in a minute."),
    "discarded":  ("Skipped", "You skipped this post, so it won't go out."),
    "superseded": ("Replaced by a newer post", "Voyce wrote a newer post for this profile. That one is waiting in your queue. "
                                               "Still want this one? Bring it back and it waits beside the new one."),
    "expired":    ("This post expired", "It wasn't approved within 48 hours, so it won't go out on its own. "
                                        "Still want it? Bring it back and it waits for you."),
}


def _li_post_url(urn: str) -> str:
    return f"https://www.linkedin.com/feed/update/{urn}/" if urn else ""


def _approve_shell(title: str, inner: str) -> HTMLResponse:
    page = _approve_shell_html(title, inner)
    partner = partners.current()
    if partner:   # a partner client's approve page, in the partner's look
        page = page.replace('<span style="font-family:Georgia,serif;font-style:italic;font-size:26px;">V</span>oyce',
                            f'<img src="/static/{partner["assets"]}/logo-on-light.png" alt="{partner["brand"]}" style="height:24px;">')
        page = branding.transform(page, "html", partner, "on-light")
    return HTMLResponse(page)


def _approve_shell_html(title: str, inner: str) -> str:
    return (f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html_escape(title)} · Voyce</title>
<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer"></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,sans-serif;background:#f6f7f9;color:#16181d;margin:0;padding:28px 16px 48px;">
<div style="max-width:560px;margin:0 auto;">
<div style="font-weight:700;font-size:18px;letter-spacing:-.02em;margin:0 0 18px 2px;"><span style="font-family:Georgia,serif;font-style:italic;font-size:26px;">V</span>oyce</div>
<div style="background:#fff;border:1px solid #e4e7ec;border-radius:16px;padding:24px 22px;">
<p style="font-size:20px;font-weight:700;margin:0 0 8px;">{html_escape(title)}</p>{inner}
</div></div></body></html>""")


def _btn(label: str, href: str = "", primary: bool = False, form_action: str = "", form_id: str = "") -> str:
    """form_id names the form, so a field elsewhere on the page can belong to it (form="…")."""
    partner = partners.current()   # a partner's page: its orange pill, as on its landing and in the app
    accent, radius = (partner["theme"]["orange"], "999px") if partner else ("#24365e", "10px")
    style = (f"display:inline-block;text-decoration:none;font-weight:600;font-size:15px;padding:12px 20px;border-radius:{radius};"
             + (f"background:{accent};color:#fff;border:1px solid {accent};" if primary
                else "background:#fff;color:#24365e;border:1px solid #d3d8e0;"))
    if form_action:
        fid = f' id="{html_escape(form_id)}"' if form_id else ""
        return (f'<form{fid} method="post" action="{html_escape(form_action)}" style="display:inline;margin:0;">'
                f'<button type="submit" style="{style}cursor:pointer;font-family:inherit;">{html_escape(label)}</button></form>')
    return f'<a href="{html_escape(href)}" style="{style}">{html_escape(label)}</a>'


def _pending_by_token(token: str) -> dict | None:
    """The post an approve link is for, on its own brand's address only: a partner client's link on
    voyce.co.in (or a Voyce link on a partner's address) is treated as not valid."""
    if not token or len(token) < 20:
        return None
    pend = db.pending_posts.find_one({"approve_token": token}, {"_id": 0})
    if pend:
        owner = db.users.find_one({"id": pend.get("user_id", "")}, {"partner_id": 1}) or {}
        here = (partners.current() or {}).get("id")
        if (owner.get("partner_id") or None) != (here or None):
            return None
    return pend


@app.get("/approve/{token}")
def approve_page(token: str, request: Request):
    """What the approval email opens. Showing the post changes nothing — email
    scanners open links on their own — approving takes a tap on this page."""
    _rate_limit(f"approvepage:{_client_ip(request)}", 30)
    from autonomous import expires_at, is_expired
    pend = _pending_by_token(token)
    if not pend:
        return _approve_shell("This link isn't valid", '<p style="color:#444;line-height:1.6;">It may be from an old email. '
                              'Your queue in Voyce has everything waiting for you.</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup", primary=True)}</p>')
    status = pend.get("status")
    if status == "pending" and is_expired(pend) and not pend.get("publish_on") and not pend.get("kept"):
        status = "expired"
    if status == "held":
        return _approve_shell("Kept for later ✓", f'<p style="color:#444;line-height:1.6;">It goes out on '
                              f'<b>{html_escape(_day_label(pend.get("publish_on", "")))}</b> at your usual time. Nothing new is '
                              'written for that day.</p>'
                              + (f'<div style="margin:14px 0 0;">{_btn("Skip it instead", form_action=f"/approve/{token}/skip")}</div>'
                                 if not partners.current() else "")
                              + f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup")}</p>')
    if status != "pending":
        title, msg = _APPROVE_DONE.get(status, ("Nothing to do here", "This post is no longer waiting."))
        live = ""
        if status == "approved":
            row = db.post_log.find_one({"pending_id": pend["id"], "status": "posted"}, {"post_urn": 1}) or {}
            if row.get("post_urn"):
                live = _btn("View it on LinkedIn", _li_post_url(row["post_urn"]), primary=True) + " "
            if pend.get("ig_token") and not partners.current():
                live += _btn("Instagram version", f"/ig/{pend['ig_token']}") + " "
        # A replaced or expired draft can come back (5 Dec 2026): it waits, kept, until it's posted, saved or skipped
        back = (_btn("Bring it back", primary=True, form_action=f"/approve/{token}/restore") + " "
                if status in ("superseded", "expired") and pend.get("format") != "diy_video" else "")
        return _approve_shell(title, f'<p style="color:#444;line-height:1.6;">{html_escape(msg)}</p>'
                              + (_why_box(pend, token) + _another_box(pend, token) if status == "discarded" else "")
                              + f'<p style="margin:22px 0 0;display:flex;gap:10px;flex-wrap:wrap;">{back}{live}{_btn("Open Voyce", "/setup")}</p>')
    if pend.get("format") == "diy_video":
        return _approve_shell("Your video day", '<p style="color:#444;line-height:1.6;">This one is a video you make '
                              'yourself. Open Voyce for the caption and the prompt for your video tool.</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup", primary=True)}</p>')
    exp = expires_at(pend)
    hours = max(1, int((exp - datetime.now()).total_seconds() // 3600)) if exp else 0
    fmt = {"carousel": "Carousel", "tweet_card": "Picture post"}.get(pend.get("format"), "Text post")
    if pend.get("format") == "tweet_card" and pend.get("extra_b64"):
        fmt = f"Post with {1 + len(pend['extra_b64'])} photos"
    slides = "".join(f'<img src="data:image/jpeg;base64,{b}" alt="Slide {i}" style="height:220px;width:auto;border-radius:8px;'
                     f'border:1px solid #e4e7ec;flex:none;">' for i, b in enumerate(pend.get("slide_previews") or [], 1))
    if slides:
        slides = (f'<div style="display:flex;gap:8px;overflow-x:auto;padding:4px 0 10px;margin:14px 0 4px;">{slides}</div>'
                  + ('<p style="font-size:12.5px;color:#6b7280;margin:0 0 6px;">Swipe to see every slide.</p>' if pend.get("format") == "carousel" else ""))
    elif pend.get("format") == "carousel":
        slides = (f'<p style="margin:14px 0 4px;"><a href="/approve/{html_escape(token)}/slides.pdf" '
                  'style="color:#24365e;font-weight:600;">View the slides (PDF)</a></p>')
    # With daily posting on, the next post replaces this one well before it expires, as the email says
    company = db.companies.find_one({"id": pend.get("company_id", "")}, {"_id": 0}) or {}
    daily = bool(company.get("active"))
    when = ("saved, waits for you" if pend.get("kept")   # edited or brought back: not replaced, doesn't expire (5 Dec 2026)
            else "replaced by your next post" if daily else f"expires in {hours} h")
    import draft_card
    preview = draft_card.preview_html(pend, company)   # the post as it looks in the LinkedIn feed (2 Dec 2026)
    from autonomous import hold_days
    days = hold_days(company) if company and not partners.current() else []
    day_pick = ("" if not days else
                '<p style="font-size:13.5px;color:#3f4554;margin:18px 0 0;line-height:1.5;">Post it '
                '<select name="publish_on" form="approve-form" style="font:inherit;font-size:13.5px;padding:6px 8px;'
                'border:1.5px solid #d3d8e0;border-radius:8px;background:#fff;"><option value="">now</option>'
                + "".join(f'<option value="{html_escape(d["date"])}">on {html_escape(d["label"])}</option>' for d in days)
                + '</select> <span style="color:#6b7280;">at your usual time</span></p>')
    by_hand = not partners.current() and not li.is_connected(li.connection_for(company, pend.get("user_id", "")))
    inner = (f'<p style="font-size:13.5px;color:#6b7280;margin:0;">{html_escape(pend.get("company_name") or "")} · '
             f'{html_escape(pend.get("post_type") or "")} · {fmt} · <b style="color:#b45309;">{when}</b></p>'
             + preview
             + (slides if pend.get("format") == "carousel" else "")
             + (f'<div style="white-space:pre-wrap;font-size:15px;line-height:1.6;color:#1d2027;border:1px solid #eef1f6;'
                f'border-radius:12px;padding:16px;margin:14px 0 0;background:#fbfcfe;">{html_escape(pend.get("post_text") or "")}</div>'
                if partners.current() else _edit_box(pend))
             + _style_box(pend, token)
             + ("" if partners.current() else _picture_box(pend, token))
             + ("" if by_hand else day_pick)
             + (_partner_approve_actions() if partners.current() else
                _by_hand_actions(pend, token) if by_hand else
                f'<div style="display:flex;gap:10px;flex-wrap:wrap;margin:20px 0 0;">'
                f'{_btn("Approve & post to LinkedIn", primary=True, form_action=f"/approve/{token}", form_id="approve-form")}'
                f'{_btn("Open in Voyce", "/setup#today")}</div>'
                f'<div style="margin:14px 0 0;">{_btn("Skip this post", form_action=f"/approve/{token}/skip", form_id="skip-form")}</div>'
                '<p style="font-size:12.5px;color:#6b7280;margin:18px 0 0;line-height:1.5;">Approving posts it to the LinkedIn '
                'account on this profile. This link is just for you: please don\'t forward the email.</p>'
                + _approve_bar()
                + _ig_box(pend, company)
                + _question_box(pend, token)))
    return _approve_shell("Ready for your OK", inner)


def _approve_bar() -> str:
    """Phones: Approve and Skip in a bar fixed to the bottom (the buttons sat ~1,700 px down; 2 Dec 2026 visual audit).
    They submit the page's own forms, so the edited text and the chosen day go with them."""
    return ('<style>.ap-bar{display:none}@media (max-width:640px){.ap-bar{display:flex;position:fixed;left:0;right:0;bottom:0;'
            'z-index:50;gap:10px;align-items:center;padding:10px 14px calc(10px + env(safe-area-inset-bottom));background:#fff;'
            'border-top:1px solid #e4e7ec}.ap-bar button{font:inherit;font-weight:600;font-size:15px;border-radius:10px;'
            'padding:12px 16px;cursor:pointer}.ap-bar .go{flex:1;background:#24365e;color:#fff;border:1px solid #24365e}'
            '.ap-bar .no{background:#fff;color:#24365e;border:1px solid #d3d8e0}body{padding-bottom:96px!important}}</style>'
            '<div class="ap-bar" role="region" aria-label="Approve or skip">'
            '<button type="submit" form="approve-form" class="go" id="ap-go">Approve &amp; post</button>'
            '<button type="submit" form="skip-form" class="no">Skip</button></div>'
            '<script>(function(){var s=document.querySelector(\'select[name="publish_on"]\'),b=document.getElementById("ap-go");'
            'if(!s||!b)return;s.addEventListener("change",function(){var o=s.options[s.selectedIndex];'
            'b.textContent=s.value?"Approve for "+o.text.replace(/^on /,""):"Approve & post";});})();</script>')


def _ig_box(pend: dict, company: dict) -> str:
    """The draft's Instagram version (1 Dec 2026): the first slides and a link to its own page."""
    tok = pend.get("ig_token") or ""
    if not tok:
        return ""
    import instagram
    import instagram_version
    n = int(pend.get("ig_slides") or 0)
    role = pend.get("ig_role") or "share"
    label = instagram_version.ROLES.get(role, instagram_version.ROLES["share"])[0]
    if role == "personal":
        what = f"A personal post ({n} slides): a real moment from your notes, with what it taught you"
    elif role == "reel":
        what = "A reel script to film, with slides to post instead if you can't film today"
    else:
        what = f"A {n}-slide carousel" if pend.get("ig_format") == "carousel" and n > 1 else "A text card"
    conn = instagram.public_info(company.get("id", "")) if company else {}
    if conn.get("connected") and instagram_version.settings(company)["autopost"]:
        how = f"It goes on Instagram (@{html_escape(conn['username'])}) too when you approve."
    elif conn.get("connected") and instagram_version.AUTOPOST_LIVE:
        how = "Post it from its page when you're ready."
    else:
        how = "Its page has the slides, the caption and the steps to post it from your phone."
    thumbs = "".join(f'<img src="/ig/{html_escape(tok)}/{i}.jpg?w=360" alt="Instagram slide {i}" loading="lazy" '
                     'style="height:150px;width:auto;border-radius:8px;border:1px solid #e4e7ec;flex:none;">'
                     for i in range(1, min(n, 4) + 1))
    return ('<div style="margin:22px 0 0;border-top:1px solid #eef1f6;padding-top:18px;">'
            f'<p style="font-size:15px;font-weight:700;margin:0 0 4px;">Instagram today · {html_escape(label)}</p>'
            f'<p style="font-size:13px;color:#4b5263;margin:0 0 10px;line-height:1.5;">{what}, and its caption. {how}</p>'
            f'<div style="display:flex;gap:8px;overflow-x:auto;padding:2px 0 10px;">{thumbs}</div>'
            f'{_btn("Open the Instagram version", f"/ig/{tok}")}</div>')


def _day_label(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%A %d %B")
    except Exception:
        return iso


def _edit_box(pend: dict) -> str:
    """The draft as an editable box that belongs to the Approve form (26 Nov 2026, Thahseen: "doesn't ask for any
    edit… before posting"; the old "Edit first" button opened the app with no hint where to edit). What is in
    the box is what approve_from_link publishes; untouched text is published as generated."""
    text = pend.get("post_text") or ""
    rows = min(28, max(8, text.count("\n") + len(text) // 70 + 2))
    grow = "this.style.height='auto';this.style.height=(this.scrollHeight+2)+'px';"
    return (f'<textarea name="text" form="approve-form" rows="{rows}" spellcheck="true" aria-label="The post text; edit it before approving" '
            f'oninput="{grow}" '
            'style="display:block;width:100%;box-sizing:border-box;white-space:pre-wrap;font-size:15px;line-height:1.6;color:#1d2027;'
            'border:1px solid #d9dee8;border-radius:12px;padding:16px;margin:14px 0 0;background:#fff;font-family:inherit;resize:vertical;overflow:hidden;">'
            f'{html_escape(text)}</textarea>'
            # sized to its text once the page has laid out (no CSS can do this; the handler is the same as oninput)
            '<script>(function(){var t=document.querySelector(\'textarea[name="text"]\');if(t){' + grow.replace("this", "t") + '}})();</script>'
            '<p id="edit-note" style="font-size:12.5px;color:#6b7280;margin:6px 0 0;line-height:1.5;">✎ Edit it here: what\'s in '
            'the box is what posts. Changes save as you type.</p>'
            # Saved as it's typed (5 Dec 2026): an edit left without approving used to be lost, and the next draft replaced it
            + _EDIT_SAVE_JS)


_EDIT_SAVE_JS = """<script>(function(){
var t=document.querySelector('textarea[name="text"]'),n=document.getElementById('edit-note');if(!t||!n)return;
var url=location.pathname.split('/').slice(0,3).join('/')+'/text',last=t.value.trim(),timer=null;
function say(s,c){n.textContent=s;n.style.color=c||'#6b7280';}
function save(keep){clearTimeout(timer);timer=null;var v=t.value.trim();if(!v||v===last)return;
 fetch(url,{method:'POST',keepalive:!!keep,headers:{'Content-Type':'application/json'},body:JSON.stringify({text:v})})
 .then(function(r){if(!r.ok)throw 0;last=v;say('✓ Your edits are saved. This version waits for you until you post, keep or skip it.','#1d7a4a');})
 .catch(function(){say('Your last change didn\\'t save. It tries again as you type.','#b3261e');});}
t.addEventListener('input',function(){clearTimeout(timer);say('Saving your edit…');timer=setTimeout(save,900);});
t.addEventListener('blur',function(){if(timer)save();});
document.addEventListener('visibilitychange',function(){if(document.visibilityState==='hidden'&&timer)save(true);});
})();</script>"""


def _style_box(pend: dict, token: str) -> str:
    """Try another style on the review page (24 Nov 2026, Thahseen: "at the time of approval, I need a regeneration
    with different styles... the tone, it's very flat"): the same draft as More story, Bolder, Warmer or Shorter, with
    the facts unchanged (draft_styles). The first version is one tap away."""
    import draft_styles
    if pend.get("format") == "diy_video":
        return ""
    t = html_escape(token)
    # The tapped button's own name=style is lost once it's disabled (a disabled button isn't sent), so every style
    # answered "Unknown style" (8 Dec 2026): copy it into a hidden field first, then disable
    busy = ("onsubmit=\"var t=event.submitter;if(t&&t.name){var h=document.createElement('input');h.type='hidden';"
            "h.name=t.name;h.value=t.value;this.appendChild(h);}"
            "this.querySelectorAll('button').forEach(function(b){b.disabled=true;});"
            "var s=this.querySelector('.st-busy');if(s){s.style.display='block';}\"")
    btn = ("background:#fff;color:#24365e;border:1px solid #d3d8e0;border-radius:999px;padding:8px 14px;font:inherit;"
           "font-weight:600;font-size:14px;cursor:pointer;")
    chips = "".join(f'<button type="submit" name="style" value="{k}" style="{btn}">{html_escape(v[0])}</button>'
                    for k, v in draft_styles.STYLES.items())
    now = pend.get("style") or ""
    back = (f'<button type="submit" name="style" value="first" style="background:none;border:0;padding:0;color:#6b7280;'
            'text-decoration:underline;font:inherit;font-size:13px;cursor:pointer;margin-top:10px;">'
            'Back to the first version</button>' if now else "")
    pic = (" The picture stays. Change it below if it no longer fits." if pend.get("format") in ("tweet_card", "carousel") else "")
    # The ask box (26 Nov 2026): say what to change in your own words. A guardrail it ran into is said in one line.
    notes = "".join(f'<p style="font-size:12.5px;color:#a1780a;margin:8px 0 0;line-height:1.5;">{html_escape(n)}</p>'
                    for n in (pend.get("steer_notes") or []))
    last = html_escape(pend.get("steer_last") or "")
    rule = (f'<form method="post" action="/approve/{t}/rule" style="margin:8px 0 0;">'
            f'<span style="font-size:12.5px;color:#6b7280;">You\'ve asked for this before. </span>'
            f'<button type="submit" style="background:none;border:0;padding:0;color:#24365e;text-decoration:underline;'
            f'font:inherit;font-size:12.5px;font-weight:600;cursor:pointer;">Make it a rule for every post</button></form>'
            if pend.get("steer_suggest_rule") and last else "")
    ask = (f'<div style="margin-top:12px;">'
           f'<input name="instruction" maxlength="400" value="{last}" placeholder="Or say what to change: less formal, lead with the client moment, cut the last paragraph…" '
           f'style="display:block;width:100%;box-sizing:border-box;border:1px solid #d3d8e0;border-radius:10px;padding:9px 12px;font:inherit;font-size:14px;">'
           f'<button type="submit" name="style" value="custom" style="{btn}margin-top:8px;">Rewrite with this</button>'
           f'{notes}{rule}</div>')
    return (
        f'<details {"open " if now else ""}style="margin:16px 0 0;border:1px solid #e4e7ec;border-radius:12px;background:#fbfcfe;padding:12px 16px;">'
        f'<summary style="cursor:pointer;font-weight:600;color:#24365e;font-size:14.5px;">'
        f'{"Change the tone, the hook, or anything else" if not now else "Style: " + html_escape(now) + " (change it again)"}</summary>'
        f'<p style="font-size:13px;color:#6b7280;margin:10px 0 12px;line-height:1.5;">The same post, told differently. '
        f'Your facts and numbers stay exactly as they are.{pic}</p>'
        f'<form method="post" action="/approve/{t}/style" style="margin:0;" {busy}>'
        f'<div style="display:flex;gap:8px;flex-wrap:wrap;">{chips}</div>{ask}{back}'
        '<span class="st-busy" style="display:none;font-size:13px;color:#6b7280;margin-top:10px;">Rewriting… about 20 seconds</span>'
        '</form></details>')


@app.post("/approve/{token}/posted-by-hand")
def posted_by_hand_from_link(token: str, request: Request):
    """The person copied the draft and posted it themselves (no LinkedIn connected on the profile)."""
    from autonomous import mark_posted_by_hand
    pend = _pending_by_token(token)
    if not pend:
        return _approve_shell("Link not found", "<p>This link has already been used or has expired.</p>")
    result = mark_posted_by_hand(pend["id"], pend["user_id"])
    if result.get("error"):
        return _approve_shell("Already handled", "<p>This post was already approved, skipped or replaced.</p>")
    note = _free_tries_note(pend.get("user_id", ""))
    return _approve_shell("Posted ✓", '<p style="color:#444;line-height:1.6;">Marked as posted. Connect LinkedIn in '
                          '<a href="/setup#profiles" style="color:#24365e;font-weight:600;">Settings</a> and the next one '
                          'posts from the email in one tap.</p>' + note + _another_box(pend, token))


@app.post("/approve/{token}/restore")
def restore_from_link(token: str, request: Request):
    """"Bring it back" on a replaced or expired draft's page: it waits again, kept, beside any newer one."""
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    from autonomous import restore_pending
    pend = _pending_by_token(token)
    if not pend:
        return approve_page(token, request)
    result = restore_pending(pend["id"], pend["user_id"])
    if result.get("error") == "no_profile":
        return _approve_shell("Can't bring it back", '<p style="color:#444;line-height:1.6;">The profile this post was '
                              'written for has been deleted.</p>' + f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup")}</p>')
    if not result.get("error") and not result.get("already"):
        analytics.capture(pend["user_id"], "draft_restored", {"was": result.get("was", ""), "via": "email"})
    return RedirectResponse(f"/approve/{token}", status_code=303)


class LinkTextRequest(BaseModel):
    text: str = ""


@app.post("/approve/{token}/text")
def save_text_from_link(token: str, req: LinkTextRequest, request: Request):
    """The review page's text box, saved as it's typed (5 Dec 2026): leaving without approving no longer loses the
    edit, and the edited draft is kept until it's posted, kept for a day or skipped."""
    _rate_limit(f"approvetext:{_client_ip(request)}", 120)
    from autonomous import save_pending_text
    pend = _pending_by_token(token)
    if not pend or pend.get("status") not in ("pending", "held"):
        raise HTTPException(status_code=404, detail="This post is no longer waiting.")
    result = save_pending_text(pend["id"], pend["user_id"], req.text)
    if result.get("error"):
        raise HTTPException(status_code=400 if result["error"] in ("empty", "too_long") else 404,
                            detail="The change wasn't saved.")
    if result.get("first"):
        analytics.capture(pend["user_id"], "draft_edit_saved", {"via": "email"})
    return {"status": result["status"]}


def _free_tries_note(user_id: str) -> str:
    """On a free account, how many tries are left and what Pro adds (5 Dec 2026)."""
    try:
        info = auth_module.get_gen_info(user_id)
    except Exception:
        return ""
    if info.get("plan") != "free" or info.get("limit", -1) == -1:
        return ""
    left = max(0, int(info["limit"]) - int(info.get("used", 0)))
    what = (f"{left} free {'try' if left == 1 else 'tries'} left." if left else "That was your last free try.")
    return (f'<p style="font-size:13.5px;color:#3f4554;margin:14px 0 0;line-height:1.6;">{what} Pro keeps the morning '
            'drafts coming: ₹2,999 a month in India, $49 elsewhere. <a href="/setup#upgrade" style="color:#24365e;'
            'font-weight:600;">See Pro</a></p>')


@app.post("/approve/{token}/style")
async def style_from_link(token: str, request: Request):
    from starlette.concurrency import run_in_threadpool
    import draft_styles
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    pend = _pending_by_token(token)
    if not pend or pend.get("status") != "pending":
        return approve_page(token, request)
    form = await request.form()
    try:
        await run_in_threadpool(draft_styles.apply, pend, str(form.get("style") or ""), "", str(form.get("instruction") or ""))
    except HTTPException as e:
        if e.status_code in (409,):
            return approve_page(token, request)
        return _approve_shell("Couldn't change the style", f'<p style="color:#444;line-height:1.6;">{html_escape(str(e.detail))}</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Back to the post", f"/approve/{token}", primary=True)}</p>')
    return RedirectResponse(f"/approve/{token}", status_code=303)


@app.post("/approve/{token}/rule")
def rule_from_link(token: str, request: Request):
    """"Make it a rule" from the review page: the ask just made becomes a standing writing rule (steer.py)."""
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    pend = _pending_by_token(token)
    if not pend or pend.get("status") != "pending" or partners.current() or not pend.get("steer_last"):
        return approve_page(token, request)
    company = get_company(pend.get("company_id", ""))
    if not company or company.get("user_id") != pend.get("user_id"):
        return approve_page(token, request)
    try:
        steer.add_rule(company, pend["steer_last"])
    except HTTPException as e:
        return _approve_shell("Couldn't add the rule", f'<p style="color:#444;line-height:1.6;">{html_escape(str(e.detail))}</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Back to the post", f"/approve/{token}", primary=True)}</p>')
    db.pending_posts.update_one({"id": pend["id"]}, {"$set": {"steer_suggest_rule": False}})
    return _approve_shell("Added to your writing rules", (
        '<h1 style="font-size:22px;margin:0 0 10px;">Added to your writing rules</h1>'
        f'<p style="color:#444;line-height:1.6;margin:0;">“{html_escape(steer.clean(pend["steer_last"]))}” now applies to every post Voyce '
        'writes for this profile. You can change it any time in the profile\'s writing rules.</p>'
        f'<p style="margin:22px 0 0;">{_btn("Back to the post", f"/approve/{token}", primary=True)}</p>'))


def _picture_box(pend: dict, token: str) -> str:
    """Change only the picture, right on the review page (24 Nov 2026, Rishav): a new one drawn from this post, one of
    their photos, an upload, or none. The words stay; a carousel turned into one picture loses its lines about swiping
    (draft_pictures.apply). Each form shows it's working, since drawing takes up to a minute."""
    if pend.get("format") == "diy_video":
        return ""
    t = html_escape(token)
    has_pic = pend.get("format") in ("tweet_card", "carousel")
    busy = ("onsubmit=\"var b=this.querySelector('button[type=submit]');if(b){b.disabled=true;"
            "b.textContent='Working on it… up to a minute';}\"")
    btn = ("background:#fff;color:#24365e;border:1px solid #d3d8e0;border-radius:10px;padding:9px 14px;font:inherit;"
           "font-weight:600;font-size:14px;cursor:pointer;")
    try:
        import author_photos
        photos = [author_photos._public(d) for d in db.author_photos.find(
            {"company_id": pend.get("company_id", "")}, {"_id": 0}).sort("created_at", 1).limit(8)]
    except Exception:
        photos = []
    thumbs = "".join(
        f'<form method="post" action="/approve/{t}/picture" style="margin:0;" {busy}>'
        f'<input type="hidden" name="mode" value="photo"><input type="hidden" name="photo_id" value="{html_escape(p["id"])}">'
        f'<button type="submit" title="Use this photo" style="padding:0;border:2px solid #e4e7ec;border-radius:9px;'
        f'background:none;cursor:pointer;"><img src="data:image/jpeg;base64,{p.get("thumb", "")}" alt="Your photo" '
        f'style="width:64px;height:64px;object-fit:cover;border-radius:7px;display:block;"></button></form>'
        for p in photos if p.get("thumb"))
    note = ("It becomes one picture, and the lines about swiping come out." if pend.get("format") == "carousel"
            else "The words stay as they are. Only the picture changes.")
    import draft_card
    card_editor = draft_card.editor_html(pend, token)   # the words on a card Voyce draws, by hand (2 Dec 2026)
    if card_editor:
        note = "Or a different picture altogether. The post's own words stay as they are."
    return (
        f'<details {"open " if card_editor and pend.get("card_edited") else ""}style="margin:16px 0 0;border:1px solid #e4e7ec;border-radius:12px;background:#fbfcfe;padding:12px 16px;">'
        f'<summary style="cursor:pointer;font-weight:600;color:#24365e;font-size:14.5px;">'
        f'{"Change the picture or its words" if card_editor else "Change the picture" if has_pic else "Add a picture"}</summary>'
        f'<div style="margin-top:12px;">{card_editor}</div>'
        f'<p style="font-size:13px;color:#6b7280;margin:10px 0 12px;line-height:1.5;">{note}</p>'
        f'<form method="post" action="/approve/{t}/picture" style="margin:0 0 12px;" {busy}>'
        f'<input type="hidden" name="mode" value="make"><button type="submit" style="{btn}">Draw a different picture</button>'
        '<span style="display:block;font-size:12px;color:#6b7280;margin-top:5px;">Drawn from this post. It can use 1 AI '
        'picture from your plan.</span></form>'
        + (f'<p style="font-size:13px;color:#1d2027;margin:0 0 6px;font-weight:600;">Use one of your photos</p>'
           f'<div style="display:flex;gap:8px;flex-wrap:wrap;margin:0 0 12px;">{thumbs}</div>' if thumbs else "")
        + f'<form method="post" action="/approve/{t}/picture" enctype="multipart/form-data" style="margin:0 0 4px;" {busy}>'
        '<input type="hidden" name="mode" value="upload">'
        '<p style="font-size:13px;color:#1d2027;margin:0 0 6px;font-weight:600;">Or upload a picture</p>'
        '<input type="file" name="file" accept="image/*" required style="font-size:13px;max-width:100%;">'
        f'<button type="submit" style="{btn}margin-top:8px;display:block;">Use this picture</button></form>'
        + (f'<form method="post" action="/approve/{t}/picture" style="margin:12px 0 0;">'
           '<input type="hidden" name="mode" value="none">'
           '<button type="submit" style="background:none;border:0;padding:0;color:#6b7280;text-decoration:underline;'
           'font:inherit;font-size:13px;cursor:pointer;">No picture: post the words only</button></form>' if has_pic else "")
        + '</details>')


@app.post("/approve/{token}/card")
async def card_from_link(token: str, request: Request):
    """New words on the draft's card, or one of its ready variants (another object, the quote card), redrawn by
    Voyce on the review page (draft_card.py). No AI call."""
    from starlette.concurrency import run_in_threadpool
    import draft_card
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    pend = _pending_by_token(token)
    if not pend or pend.get("status") != "pending" or partners.current() or not draft_card.editable(pend):
        return approve_page(token, request)
    form = await request.form()
    company = get_company(pend.get("company_id", "")) or {}
    try:
        await run_in_threadpool(draft_card.redraw, pend, company, str(form.get("line") or ""), str(form.get("kind") or ""))
    except ValueError as e:
        return _approve_shell("Couldn't redraw the picture", f'<p style="color:#444;line-height:1.6;">{html_escape(str(e))}</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Back to the post", f"/approve/{token}", primary=True)}</p>')
    db.pending_posts.update_one({"id": pend["id"]}, {"$set": {"card_edited": True}})
    analytics.capture(pend.get("user_id", ""), "draft_card_redrawn", {"via": "email", "kind": str(form.get("kind") or "")})
    return RedirectResponse(f"/approve/{token}", status_code=303)


@app.post("/approve/{token}/picture")
async def picture_from_link(token: str, request: Request):
    from starlette.concurrency import run_in_threadpool
    import draft_pictures
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    pend = _pending_by_token(token)
    if not pend or pend.get("status") != "pending" or partners.current():
        return approve_page(token, request)
    form = await request.form()
    mode = str(form.get("mode") or "")
    back = _btn("Back to the post", f"/approve/{token}", primary=True)
    failed = lambda why: _approve_shell("Couldn't change the picture", f'<p style="color:#444;line-height:1.6;">'
                                        f'{html_escape(why)}</p><p style="margin:22px 0 0;">{back}</p>')
    upload_b64 = ""
    if mode == "upload":
        f = form.get("file")
        raw = await f.read() if f is not None and hasattr(f, "read") else b""
        if not raw:
            return failed("Choose a picture to upload first.")
        upload_b64 = base64.b64encode(raw).decode()
    try:   # drawing takes up to a minute: off the event loop
        await run_in_threadpool(draft_pictures.apply, pend, mode, str(form.get("photo_id") or ""), upload_b64)
    except HTTPException as e:
        return failed(str(e.detail))
    analytics.capture(pend.get("user_id", ""), "draft_picture_changed", {"via": "email", "mode": mode})
    return RedirectResponse(f"/approve/{token}", status_code=303)


def _by_hand_actions(pend: dict, token: str) -> str:
    """No LinkedIn connected on this profile (5 Dec 2026: free accounts get morning drafts before connecting): copy
    the post, download its picture, say it's posted, or connect LinkedIn to post from here next time."""
    t = html_escape(token)
    pic = ""
    if pend.get("format") == "tweet_card":
        pic = f'<a href="/approve/{t}/cover.jpg" download="voyce-post.jpg" style="color:#24365e;font-weight:600;">Download the picture</a> · '
    elif pend.get("format") == "carousel":
        pic = f'<a href="/approve/{t}/slides.pdf" download="voyce-carousel.pdf" style="color:#24365e;font-weight:600;">Download the slides (PDF)</a> · '
    return (f'<div style="display:flex;gap:10px;flex-wrap:wrap;margin:20px 0 0;">'
            f'<button type="button" onclick="vCopyPost(this)" style="font:inherit;font-weight:600;font-size:15px;color:#fff;'
            'background:#24365e;border:0;border-radius:10px;padding:13px 20px;cursor:pointer;">Copy the post</button>'
            f'{_btn("I posted it on LinkedIn", form_action=f"/approve/{token}/posted-by-hand", form_id="byhand-form")}</div>'
            f'<form id="byhand-form" method="post" action="/approve/{t}/posted-by-hand"></form>'
            f'<p style="font-size:13.5px;color:#3f4554;margin:16px 0 0;line-height:1.6;">{pic}'
            '<a href="/setup#profiles" style="color:#24365e;font-weight:600;">Connect LinkedIn</a> and the next draft posts '
            'from this page in one tap.</p>'
            f'<div style="margin:14px 0 0;">{_btn("Skip this post", form_action=f"/approve/{token}/skip", form_id="skip-form")}</div>'
            '<p style="font-size:12.5px;color:#6b7280;margin:18px 0 0;line-height:1.5;">This link is just for you: please '
            'don\'t forward the email.</p>'
            '<script>function vCopyPost(b){var ta=document.querySelector("textarea[name=text]");var t=ta?ta.value:'
            '(document.querySelector(".v-post-text")||{}).textContent||"";navigator.clipboard.writeText(t).then(function(){'
            'b.textContent="Copied ✓ Paste it into a LinkedIn post";},function(){if(ta){ta.select();document.execCommand("copy");'
            'b.textContent="Copied ✓";}});}</script>')


def _partner_approve_actions() -> str:
    """On a partner's address the emailed link only shows the post: approving, skipping and answering happen
    signed in. A client's reply to the partner quotes the link, and the partner must never be able to publish
    for a client (LinkedIn User Agreement 2.2, 8.2; security review, 3 Nov 2026)."""
    return (f'<div style="display:flex;gap:10px;flex-wrap:wrap;margin:20px 0 0;">'
            f'{_btn("Review and approve", "/setup#today", primary=True)}</div>'
            '<p style="font-size:12.5px;color:#6b7280;margin:18px 0 0;line-height:1.5;">You approve it inside Voyce, '
            'signed in as yourself, so only you can publish to your LinkedIn.</p>')


def _question_box(pend: dict, token: str) -> str:
    """This week's question, answerable right here with no login. Optional."""
    try:
        company = get_company(pend.get("company_id", ""))
        q = notes.question_for(company) if company else None
    except Exception:
        q = None
    if not q or q["status"] == "skipped":
        return ""
    t = html_escape(token)
    if q["status"] == "answered":
        from autonomous import is_expired
        # "Use it today" (22 Nov 2026): while today's draft still waits, it can be rewritten around the answer now
        if pend.get("status") == "pending" and not pend.get("rewrite_started") and not is_expired(pend) \
                and pend.get("format") != "diy_video" and not partners.current():
            return (f'<form method="post" action="/approve/{t}/use-today" style="margin:22px 0 0;padding:14px 16px;'
                    'border-radius:12px;background:#e6f4ea;color:#05603a;font-size:14px;line-height:1.5;">'
                    '<p style="margin:0 0 10px;">Thanks, your answer is saved.</p>'
                    '<button type="submit" style="background:#05603a;color:#fff;border:0;border-radius:10px;padding:10px 16px;'
                    'font:inherit;font-weight:600;font-size:14px;cursor:pointer;">Rewrite today\'s post around it</button>'
                    '<p style="margin:10px 0 0;font-size:12.5px;color:#346a4d;">Or leave it: Voyce will build an upcoming '
                    'post around it.</p></form>')
        return ('<div style="margin:22px 0 0;padding:14px 16px;border-radius:12px;background:#e6f4ea;color:#05603a;'
                'font-size:14px;line-height:1.5;">Thanks, your answer is saved. Voyce will build an upcoming post around it.</div>')
    import voice
    # Record instead of typing (voice.py): the words land in the box for the author to check, then save as usual
    rec = ('<div id="vq-rec" style="display:none;margin-top:10px;">'
           '<button type="button" id="vq-btn" style="background:#fff;color:#24365e;border:1px solid #24365e;border-radius:10px;'
           'padding:10px 16px;font:inherit;font-weight:600;font-size:14px;cursor:pointer;">Record instead of typing</button>'
           '<span id="vq-msg" style="margin-left:10px;font-size:13px;color:#6b7280;"></span></div>'
           '<script>(function(){var w=document.getElementById("vq-rec"),b=document.getElementById("vq-btn"),'
           'm=document.getElementById("vq-msg"),ta=document.getElementById("vq-text");'
           'if(!window.MediaRecorder||!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia)return;w.style.display="block";'
           'var rec=null,chunks=[],timer=null,secs=0;'
           'function say(s){m.textContent=s;}'
           'b.onclick=function(){if(rec&&rec.state==="recording"){rec.stop();return;}'
           'navigator.mediaDevices.getUserMedia({audio:true}).then(function(st){chunks=[];secs=0;'
           'rec=new MediaRecorder(st);rec.ondataavailable=function(e){if(e.data&&e.data.size)chunks.push(e.data);};'
           'rec.onstop=function(){clearInterval(timer);st.getTracks().forEach(function(x){x.stop();});'
           'b.textContent="Record instead of typing";b.disabled=true;say("Turning it into text…");'
           'var type=(rec.mimeType||"audio/webm").split(";")[0],fd=new FormData();'
           'fd.append("file",new Blob(chunks,{type:type}),"answer."+(type.indexOf("mp4")>=0?"m4a":type.indexOf("ogg")>=0?"ogg":"webm"));'
           f'fetch("/approve/{t}/voice",{{method:"POST",body:fd}}).then(function(r){{return r.json().then(function(j){{return [r.ok,j];}});}})'
           '.then(function(x){b.disabled=false;if(x[0]&&x[1].text){ta.value=(ta.value?ta.value+" ":"")+x[1].text;'
           'say("Check the words, then save your answer.");ta.focus();}else{say((x[1]&&x[1].detail)||"That didn\'t work. Type it instead.");}})'
           '.catch(function(){b.disabled=false;say("That didn\'t work. Type it instead.");});};'
           'rec.start();b.textContent="Stop";say("Recording… 0s");'
           'timer=setInterval(function(){secs++;say("Recording… "+secs+"s");if(secs>=170)rec.stop();},1000);'
           '}).catch(function(){say("Allow the microphone to record, or type instead.");});};})();</script>'
           ) if voice.available() else ""
    return (f'<form method="post" action="/approve/{t}/note" style="margin:22px 0 0;padding:16px;'
            'border:1px solid #e4e7ec;border-radius:12px;background:#fbfcfe;">'
            '<p style="font-weight:600;margin:0 0 4px;color:#16181d;">This week\'s question '
            '<span style="font-weight:400;color:#6b7280;">(optional)</span></p>'
            f'<p style="margin:0 0 10px;color:#333;line-height:1.5;">{html_escape(q["text"])}</p>'
            '<textarea id="vq-text" name="text" rows="3" required minlength="12" maxlength="3000" '
            'placeholder="A sentence or two is plenty. Or record it and talk for a minute." '
            'style="width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid #d3d8e0;border-radius:9px;'
            'font:inherit;font-size:14px;line-height:1.5;"></textarea>'
            + rec +
            '<button type="submit" style="margin-top:10px;background:#24365e;color:#fff;border:0;border-radius:10px;'
            'padding:11px 18px;font:inherit;font-weight:600;font-size:14px;cursor:pointer;">Save my answer</button>'
            '<p style="font-size:12.5px;color:#6b7280;margin:10px 0 0;line-height:1.5;">Voyce builds an upcoming post '
            'around your answer, in your words. Only you see this.</p></form>')


@app.post("/approve/{token}/note")
def answer_from_link(token: str, request: Request, text: str = Form("")):
    """The weekly question answered from the approve page (no login: the token is the key)."""
    _rate_limit(f"approvenote:{_client_ip(request)}", 10)
    pend = _pending_by_token(token)
    fresh = False
    try:
        # While the post waits, or in the hour after it was approved here (the "Posted" page asks too): the
        # times the author is on this page. A forwarded or leaked link used to add notes for a week, which
        # later posts were written from as the author's own words (security review, 3 Nov 2026).
        status = (pend or {}).get("status")
        fresh = bool(pend) and (status == "pending" or (
            status == "approved" and datetime.fromisoformat(pend.get("approved_at", "")) > datetime.now() - timedelta(hours=1)))
    except ValueError:
        pass
    if fresh and not partners.current():   # on a partner's address the link only shows the post
        company = get_company(pend.get("company_id", ""))
        if company and company.get("user_id") == pend.get("user_id"):
            q = notes.question_for(company)
            if not q or q.get("status") in ("answered", "skipped"):
                # One answer per week's question: a forwarded or leaked link used to add up to 80 "notes in the
                # author's own words" that later posts were built on (security review, 3 Nov 2026).
                return approve_page(token, request)
            try:
                notes.add(company, text, q["kind"], "email", q["text"])
                analytics.capture(pend["user_id"], "note_added", {"source": "email", "kind": q["kind"]})
            except HTTPException:
                pass   # too short: the page shows the box again
    return approve_page(token, request)


# ── voice answers and "use it today" (22 Nov 2026) ─────────────────────────────────────────────────
# Senior authors skip a typing box but will talk for a minute (voice.py); and an answer that only shows up in
# tomorrow's post feels like it went nowhere, so the author can have today's waiting draft rewritten around it.
def _link_question(token: str):
    """(pend, company, question) when this approve link may take this week's answer now, by the same rules as
    answer_from_link (while the post waits or in the hour after approving it here; one answer a week), else None."""
    pend = _pending_by_token(token)
    if not pend or partners.current():
        return None
    try:
        status = pend.get("status")
        fresh = status == "pending" or (status == "approved" and
                                        datetime.fromisoformat(pend.get("approved_at", "")) > datetime.now() - timedelta(hours=1))
    except ValueError:
        fresh = False
    company = get_company(pend.get("company_id", "")) if fresh else None
    if not company or company.get("user_id") != pend.get("user_id"):
        return None
    return pend, company, notes.question_for(company)


def _transcribed(data: bytes, filename: str, mime: str) -> dict:
    import voice
    try:
        return {"text": voice.transcribe(data, filename or "answer.webm", mime or "audio/webm")}
    except voice.VoiceRejected as e:
        raise HTTPException(status_code=400, detail=str(e))
    except voice.VoiceUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.post("/approve/{token}/voice")
async def voice_from_link(token: str, request: Request, file: UploadFile = File(...)):
    """A spoken answer to this week's question, as text for the author to check in the box before saving."""
    _rate_limit(f"approvevoice:{_client_ip(request)}", 6)
    if not ratelimit.allow(f"approvevoice-token:{token[:24]}", 8, 3600):
        raise HTTPException(status_code=429, detail="That's a lot of recordings. Type your answer, or try again later.")
    found = _link_question(token)
    if not found or found[2].get("status") in ("answered", "skipped"):
        raise HTTPException(status_code=404, detail="This link can't take an answer right now.")
    return _transcribed(await file.read(), file.filename, file.content_type)


def _rewrite_type_key(pend: dict, company: dict) -> str:
    """The waiting draft's post type as the run's key ("Personal Story" → personal_story); "" when unknown."""
    from autonomous import POST_TYPE_LABELS, known_types
    valid = known_types(company.get("profile_type"))
    label = str(pend.get("post_type") or "")
    key = next((k for k, v in POST_TYPE_LABELS.items() if v == label or k == label), "")
    return key if key in valid else ""


def _start_rewrite(company: dict, pend: dict, note_id: str) -> bool:
    """Rewrite today's waiting draft around the author's new answer, once per draft, in the background. The new
    draft replaces the old one and is always held for approval (never posted straight to LinkedIn); its approval
    email goes out as usual. False when this draft was already rewritten or isn't waiting any more."""
    from autonomous import is_expired
    if pend.get("status") != "pending" or is_expired(pend) or pend.get("format") == "diy_video":
        return False
    got = db.pending_posts.update_one({"id": pend["id"], "status": "pending", "rewrite_started": {"$exists": False}},
                                      {"$set": {"rewrite_started": datetime.now().isoformat()}})
    if not got.modified_count:
        return False
    scheduler.add_job(_rewrite_job, trigger="date", run_date=datetime.now() + timedelta(seconds=1),
                      args=[company["id"], note_id, _rewrite_type_key(pend, company)])
    return True


def _rewrite_job(company_id: str, note_id: str, type_key: str):
    company = get_company(company_id)
    if not company:
        return
    try:
        run_for_company({**company, "_force_note_id": note_id, "approval_mode": True},
                        post_type_override=type_key, respect_approval=True, notify_user=True)
    except Exception:
        logging.exception("[Notes] rewrite around the new answer failed")


def _newest_note(company: dict) -> dict | None:
    ns = [n for n in (company.get("author_notes") or []) if n.get("id")]
    return max(ns, key=lambda n: n.get("created_at") or "") if ns else None


@app.post("/approve/{token}/use-today")
def use_today_from_link(token: str, request: Request):
    """'Rewrite today's post around it': the answer just saved here becomes today's draft."""
    _rate_limit(f"approveuse:{_client_ip(request)}", 5)
    found = _link_question(token)
    if not found:
        return approve_page(token, request)
    pend, company, q = found
    note = _newest_note(company)
    if q.get("status") != "answered" or not note or not _start_rewrite(company, pend, note["id"]):
        return approve_page(token, request)
    return _approve_shell("Rewriting today's post", (
        '<h1 style="font-size:22px;margin:0 0 10px;">Rewriting today\'s post around your answer</h1>'
        '<p style="color:#444;line-height:1.6;margin:0;">A new draft built on what you just told Voyce arrives by email '
        'in about two minutes, for you to approve as usual. It replaces the one on this page.</p>'))


@app.post("/companies/{company_id}/notes/{note_id}/use-today")
def use_today_signed_in(company_id: str, note_id: str, x_token: str = Header(None)):
    """The same from Queue: rewrite this profile's waiting draft around one of its notes."""
    user = _require_user(x_token)
    _rate_limit(f"usetoday:{user['id']}", 5)
    company = db.companies.find_one({"id": company_id, "user_id": user["id"]}, {"_id": 0})
    if not company or not any(n.get("id") == note_id for n in company.get("author_notes") or []):
        raise HTTPException(status_code=404, detail="Not found")
    pend = db.pending_posts.find_one({"company_id": company_id, "user_id": user["id"], "status": "pending"},
                                     {"_id": 0}, sort=[("created_at", -1)])
    if not pend:
        raise HTTPException(status_code=409, detail="NO_DRAFT: There's no draft waiting today. Voyce will use your answer in an upcoming post.")
    if not _start_rewrite(company, pend, note_id):
        raise HTTPException(status_code=409, detail="ALREADY: Today's draft is already being rewritten, or can't be any more.")
    return {"ok": True, "message": "Rewriting today's draft around your answer. The new one arrives in about two minutes."}


@app.post("/approve/{token}")
def approve_from_link(token: str, request: Request, text: str = Form(""), publish_on: str = Form("")):
    """text: the review page's editable box (26 Nov 2026). approve_pending_post swaps it in only when it differs
    from what was generated, so an untouched box changes nothing. publish_on: a later posting day to keep it for."""
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    from autonomous import approve_pending_post, hold_pending_post
    pend = _pending_by_token(token)
    if not pend or pend.get("status") != "pending" or partners.current():
        return approve_page(token, request)   # a partner's client approves signed in (_partner_approve_actions)
    if publish_on:
        result = hold_pending_post(pend["id"], pend["user_id"], publish_on[:10], edited_text=(text or "").strip()[:6000])
        if not result.get("error"):
            analytics.capture(pend["user_id"], "post_held", {"via": "email", "post_type": pend.get("post_type", "")})
        return approve_page(token, request)
    try:
        result = approve_pending_post(pend["id"], pend["user_id"], edited_text=(text or "").strip()[:6000])
    except li.DeliveryUnknown:
        return _approve_shell("Check LinkedIn", f'<p style="color:#444;line-height:1.6;">{_APPROVE_DONE["delivery_unknown"][1]}</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup", primary=True)}</p>')
    except Exception as e:
        logging.exception("link approve failed")
        # Publish errors are already written for people ("…reconnect LinkedIn from the sidebar").
        reason = html_escape(str(e)[:300] or "LinkedIn didn't accept the post.")
        return _approve_shell("It didn't go out", f'<p style="color:#444;line-height:1.6;">{reason}</p>'
                              '<p style="color:#444;line-height:1.6;">The post is still waiting, so you can try again.</p>'
                              f'<p style="margin:22px 0 0;display:flex;gap:10px;flex-wrap:wrap;">{_btn("Try again", primary=True, form_action=f"/approve/{token}")}'
                              f'{_btn("Open Voyce", "/setup")}</p>')
    if result.get("error"):
        return approve_page(token, request)
    analytics.capture(pend["user_id"], "post_approved", {"via": "email", "post_type": pend.get("post_type", "")})
    live = _btn("View it on LinkedIn", _li_post_url(result.get("post_urn", "")), primary=True) if result.get("post_urn") else ""
    note = (f'<p style="color:#b45309;line-height:1.6;">It went out as text: the {html_escape(result.get("posted_as", ""))} '
            'version failed.</p>' if result.get("posted_as") else "")
    free = _free_tries_note(pend.get("user_id", ""))
    return _approve_shell("Posted ✓", f'<p style="color:#444;line-height:1.6;">It\'s live on LinkedIn. When the first comments '
                          f'come, reply to them.</p>{note}{_what_next(pend)}{free}'
                          f'<p style="margin:22px 0 0;display:flex;gap:10px;flex-wrap:wrap;">{live}{_btn("Open Voyce", "/setup")}</p>'
                          + _question_box(pend, token))


def _what_next(pend: dict) -> str:
    """After an approval: when the next draft comes, and how the last post did (28 Dec 2026: this page is where customers
    are, and it ended at "it's live")."""
    from autonomous import next_draft
    import post_results
    company = db.companies.find_one({"id": pend.get("company_id", "")}, {"_id": 0}) or {}
    rows = []
    try:
        nxt = next_draft(company)
        rows.append(("Next draft", f"{nxt['label']}, {nxt['time']}, by email" if nxt else
                     'Daily drafts are off. <a href="/setup?start=1" style="color:#24365e;font-weight:600;">Choose your days</a>'))
        last = post_results.last_post_line(company)
        if last:
            rows.append(("How it's going", html_escape(last) + ' <a href="/setup#results" style="color:#24365e;font-weight:600;">All results</a>'))
    except Exception:
        logging.exception("[Approve] what-next lines failed")
    if not rows:
        return ""
    return ('<div style="margin:16px 0 0;border:1px solid #e4e7ec;border-radius:12px;background:#fbfcfe;padding:4px 16px;">' + "".join(
        f'<div style="padding:12px 0;{"border-top:1px solid #e9ecf1;" if i else ""}"><div style="font-size:12.5px;font-weight:600;color:#6b7180;">{k}</div>'
        f'<div style="margin-top:2px;font-size:15px;line-height:1.5;color:#1d2027;">{v}</div></div>' for i, (k, v) in enumerate(rows)) + "</div>")


@app.post("/approve/{token}/skip")
def skip_from_link(token: str, request: Request):
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    from autonomous import discard_pending_post
    pend = _pending_by_token(token)
    if pend and pend.get("status") in ("pending", "held") and not partners.current():   # signed in on a partner's address
        discard_pending_post(pend["id"], pend["user_id"])
        analytics.capture(pend["user_id"], "post_skipped", {"via": "email"})
    return approve_page(token, request)


@app.post("/approve/{token}/why")
def why_from_link(token: str, request: Request, reason: str = Form(""), detail: str = Form("")):
    """What was wrong with a skipped draft, from the page the email opens."""
    _rate_limit(f"approvelink:{_client_ip(request)}", 20)
    import draft_feedback
    pend = _pending_by_token(token)
    if pend and not partners.current() and draft_feedback.save(pend["id"], pend["user_id"], reason, detail):
        analytics.capture(pend["user_id"], "skip_reason", {"reason": reason, "via": "email", "words": bool(detail.strip())})
    return approve_page(token, request)


def _why_box(pend: dict, token: str) -> str:
    import draft_feedback as F
    if partners.current():
        return ""
    reason = pend.get("skip_reason")
    if reason not in F.REASONS:
        return F.chips_html(f"/approve/{token}/why")
    back = _btn("Bring it back", form_action=f"/approve/{token}/restore") if reason == "busy" and pend.get("format") != "diy_video" else ""
    return ('<div style="margin:18px 0 0;padding:14px 16px;border-radius:12px;background:#e6f4ea;color:#05603a;font-size:15px;line-height:1.5;">'
            f'{html_escape(F.THANKS[reason])}</div>' + (f'<p style="margin:12px 0 0;">{back}</p>' if back else ""))


def _another_box(pend: dict, token: str) -> str:
    """After a skip, the offer of a different post for today (24 Nov 2026, Thahseen: a skipped draft left the day
    with nothing). Asked for, never automatic: a skip is sometimes a day off, and each one uses a generation."""
    if partners.current():   # a partner seat skips signed in; its own panel handles the day
        return ""
    if pend.get("replaced_by"):
        return ('<p style="margin:18px 0 0;padding:12px 14px;border-radius:12px;background:#e6f4ea;color:#05603a;'
                'font-size:14px;line-height:1.5;">A different post for today is on its way. It arrives by email in a couple '
                'of minutes and waits in your Voyce queue.</p>')
    t = html_escape(token)
    return (f'<form method="post" action="/approve/{t}/another" style="margin:20px 0 0;padding:14px 16px;'
            'border:1px solid #e4e7ec;border-radius:12px;background:#fbfcfe;">'
            '<p style="margin:0 0 10px;color:#1d2027;font-weight:600;font-size:15px;">Want a different post for today?</p>'
            '<button type="submit" style="background:#24365e;color:#fff;border:0;border-radius:10px;padding:10px 16px;'
            'font:inherit;font-weight:600;font-size:14px;cursor:pointer;">Write another one</button>'
            '<p style="margin:10px 0 0;font-size:12.5px;color:#6b7280;">It uses 1 generation from your plan and comes to you '
            'by email to approve, like this one.</p></form>')


def _write_another(company: dict, skipped_id: str):
    """The new post for a skipped day, written after the page has answered (a post takes a minute or two). The
    usual approval email carries it. The skipped draft remembers it, so a second tap can't write a third."""
    from autonomous import run_for_company
    new_id = ""
    try:
        new_id = (run_for_company(company, allow_free_manual=True, notify_user=True) or {}).get("pending_id") or ""
    except Exception:
        logging.exception("[Another] writing a different post failed")
    if new_id:
        db.pending_posts.update_one({"id": skipped_id}, {"$set": {"replaced_by": new_id}})
    else:   # nothing was written: let them try again from the page
        db.pending_posts.update_one({"id": skipped_id, "replaced_by": "writing"}, {"$unset": {"replaced_by": ""}})


@app.post("/approve/{token}/another")
def another_from_link(token: str, request: Request):
    _rate_limit(f"approvelink:{_client_ip(request)}", 10)
    from autonomous import is_expired
    pend = _pending_by_token(token)
    if not pend or pend.get("status") != "discarded" or pend.get("replaced_by") or partners.current():
        return approve_page(token, request)
    company = get_company(pend.get("company_id", ""))
    user = db.users.find_one({"id": pend.get("user_id", "")}, {"_id": 0})
    if not company or not user or company.get("user_id") != user["id"]:
        return approve_page(token, request)
    open_btn = f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup", primary=True)}</p>'
    try:
        _check_gen_limit(user)
    except HTTPException as e:
        reason = html_escape(str(e.detail).split(":", 1)[-1])
        return _approve_shell("No drafts left", f'<p style="color:#444;line-height:1.6;">{reason}</p>{open_btn}')
    waiting = db.pending_posts.find_one({"company_id": company["id"], "status": "pending"}, {"_id": 0, "created_at": 1})
    if waiting and not is_expired(waiting):
        return _approve_shell("A post is already waiting", '<p style="color:#444;line-height:1.6;">There\'s already a post '
                              'waiting for your OK for this profile. Open Voyce to see it.</p>' + open_btn)
    claimed = db.pending_posts.update_one({"id": pend["id"], "status": "discarded", "replaced_by": {"$exists": False}},
                                          {"$set": {"replaced_by": "writing"}})
    if not claimed.modified_count:   # a second tap while the first is writing
        return approve_page(token, request)
    threading.Thread(target=_write_another, args=(company, pend["id"]), daemon=True).start()
    analytics.capture(user["id"], "post_another", {"via": "email"})
    return _approve_shell("Writing a different one", '<p style="color:#444;line-height:1.6;">Voyce is writing a different '
                          'post for today. It arrives by email in a couple of minutes, ready to approve, and waits in your '
                          'Voyce queue.</p>' + open_btn)


@app.get("/approve/{token}/slides.pdf")
def approve_slides(token: str, request: Request):
    _rate_limit(f"approvepage:{_client_ip(request)}", 30)
    import base64
    pend = _pending_by_token(token)
    full = db.pending_posts.find_one({"id": pend["id"]}, {"asset_b64": 1}) if pend else None
    if not pend or pend.get("format") != "carousel" or not (full or {}).get("asset_b64"):
        raise HTTPException(status_code=404, detail="Not found")
    return Response(content=base64.b64decode(full["asset_b64"]), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="carousel.pdf"', "Cache-Control": "private, no-store"})


@app.get("/approve/{token}/cover.jpg")
def approve_cover(token: str, request: Request):
    """A carousel's first slide or a picture post's picture, for the approval email (the approve page shows them all;
    picture posts were shown as text only until 2 Dec 2026). Fetching it changes nothing, so mail scanners and image
    proxies opening it are harmless."""
    _rate_limit(f"approvecover:{_client_ip(request)}", 60)
    import base64
    pend = _pending_by_token(token)
    previews = (pend or {}).get("slide_previews") or []
    if not pend or pend.get("format") not in ("carousel", "tweet_card") or not previews:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(content=base64.b64decode(previews[0]), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})


@app.get("/draft-picture/{token}/picture.jpg")
def draft_picture(token: str, request: Request):
    """A draft's picture or carousel cover for a partner seat's email (18 Dec 2026): a picture-only token
    (notify._picture_url), so the email shows the picture without carrying the approve token."""
    _rate_limit(f"draftpicture:{_client_ip(request)}", 60)
    import base64
    pend = db.pending_posts.find_one({"picture_token": token}, {"_id": 0, "format": 1, "slide_previews": 1}) \
        if len(token) >= 16 else None
    previews = (pend or {}).get("slide_previews") or []
    if not pend or pend.get("format") not in ("carousel", "tweet_card") or not previews:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(content=base64.b64decode(previews[0]), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})


class CardRedraw(BaseModel):
    line: str = ""
    kind: str = ""


@app.post("/pending/{pending_id}/card")
def redraw_pending_card(pending_id: str, body: CardRedraw, x_token: str = Header(None)):
    """The words on a waiting draft's card, redrawn from Today (draft_card.py; the approve page has the same)."""
    import draft_card
    user = _require_user(x_token)
    _rate_limit(f"cardredraw:{user['id']}", 30)
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user["id"]}, {"_id": 0})
    if not pend:
        raise HTTPException(status_code=404, detail="Not found")
    if pend.get("status") != "pending" or not draft_card.editable(pend):
        raise HTTPException(status_code=409, detail="This picture can't be redrawn.")
    try:
        upd = draft_card.redraw(pend, get_company(pend.get("company_id", "")) or {}, body.line, body.kind)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"slide_previews": upd["slide_previews"], "card_line": upd["card_line"], "card_kind": upd["card_kind"]}


@app.post("/pending/{pending_id}/discard")
def discard_pending(pending_id: str, x_token: str = Header(None)):
    user = _require_user(x_token)
    from autonomous import discard_pending_post
    return discard_pending_post(pending_id, user["id"])


class SkipWhy(BaseModel):
    reason: str
    detail: str = ""


@app.post("/pending/{pending_id}/why")
def skip_why(pending_id: str, body: SkipWhy, x_token: str = Header(None)):
    """What was wrong with a draft skipped in the app."""
    user = _require_user(x_token)
    _rate_limit(f"skipwhy:{user['id']}", 30)
    import draft_feedback
    if not draft_feedback.save(pending_id, user["id"], body.reason, body.detail):
        raise HTTPException(status_code=404, detail="Not found")
    analytics.capture(user["id"], "skip_reason", {"reason": body.reason, "via": "app", "words": bool(body.detail.strip())})
    return {"message": draft_feedback.THANKS[body.reason]}


@app.post("/companies/{company_id}/pause-why")
def pause_why(company_id: str, body: SkipWhy, x_token: str = Header(None)):
    """Why the drafts went unanswered, asked on the card after Voyce pauses a profile."""
    user = _require_user(x_token)
    _rate_limit(f"skipwhy:{user['id']}", 30)
    import draft_feedback
    if not draft_feedback.save_pause(company_id, user["id"], body.reason, body.detail):
        raise HTTPException(status_code=404, detail="Not found")
    analytics.capture(user["id"], "pause_reason", {"reason": body.reason, "words": bool(body.detail.strip())})
    return {"message": draft_feedback.THANKS[body.reason] if body.reason != "busy" else "No problem. Start again whenever you're ready."}


class StartDrafts(BaseModel):
    days: list[int]
    post_time: str
    timezone: str = ""

    @field_validator("post_time")
    @classmethod
    def _time(cls, v: str) -> str:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v or ""):
            raise ValueError("post_time must be HH:MM in 24-hour time, e.g. 09:00")
        return v


@app.post("/companies/{company_id}/start")
def start_drafts(company_id: str, body: StartDrafts, x_token: str = Header(None)):
    """One screen, one tap: the days, the time, and drafts on, each one waiting for approval (28 Dec 2026: after a
    payment, a sign-up or a pause people landed on "Daily posting is off" with a button that opened Settings)."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    from autonomous import clean_post_days, next_draft
    try:
        days = clean_post_days(body.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    result = toggle(company_id, ToggleRequest(active=True, approval_mode=True), x_token)   # its plan rules hold
    upd = {"$set": {"post_time": body.post_time, **({"timezone": body.timezone} if valid_tz(body.timezone) else {})}}
    if days:
        upd["$set"]["post_days"] = days
    else:
        upd["$unset"] = {"post_days": ""}
    db.companies.update_one({"id": company_id}, upd)
    company = get_company(company_id)
    _setup_company_cron(company)
    return {**result, "next": next_draft(company)}


@app.get("/companies/{company_id}/results")
def company_results(company_id: str, x_token: str = Header(None)):
    """The public reactions on their own posts, as last read, and what a finished plan brought."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    import post_results
    out = post_results.view(company)
    info = auth_module.get_gen_info(user["id"])
    if info.get("ended_at"):
        start = info.get("started_at") or (datetime.fromisoformat(info["ended_at"]) - timedelta(days=31)).isoformat()
        out["period"] = {**post_results.for_period(company, start, info["ended_at"]), "start": start, "end": info["ended_at"]}
    return out


class LinkedInAddress(BaseModel):
    url: str = ""


@app.post("/companies/{company_id}/results/read")
def read_results(company_id: str, body: LinkedInAddress | None = None, x_token: str = Header(None)):
    """Read their results now: once a day per profile, and after they add their LinkedIn address."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"] or company.get("partner_id"):
        raise HTTPException(status_code=404, detail="Not found")
    url = (body.url if body else "").strip()
    if url:
        m = re.search(r"linkedin\.com/in/([^/?#\s]+)", url, re.I)
        if not m:
            raise HTTPException(status_code=400, detail="Paste the address of your own LinkedIn profile, like linkedin.com/in/your-name.")
        company["linkedin_url"] = f"https://www.linkedin.com/in/{m[1]}/"
        db.companies.update_one({"id": company_id}, {"$set": {"linkedin_url": company["linkedin_url"]}})
    _rate_limit(f"readresults:{company_id}", 2, 86400)
    import post_results
    from autonomous import _local_today
    post_results.week_for(company, _local_today(company), fresh=True)
    return company_results(company_id, x_token)


@app.post("/companies/{company_id}/preview")
def preview_post(company_id: str, post_type: str = "", seed: str = "",
                 x_token: str = Header(None)):
    """Generate a sample post ON DEMAND — the real autopilot pipeline (rotation
    post-type + live news → post) but WITHOUT publishing. On Pro it draws on the
    daily previews-and-ideas allowance, not the generation count; on Free it
    uses one of the 5 generations. Works whether or not daily automation is on.
    Optional: post_type forces a type (e.g. from a chosen idea); seed steers the
    post around a specific angle."""
    user = _require_user(x_token)
    _rate_limit(f"gen:{user['id']}", 20)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    tier = _plan_tier(user)
    if tier in ("free", "india"):   # their previews and idea lists use generations
        _check_gen_limit(user)
    cap = _daily_cap(user, "drafts")
    try:
        from autonomous import (generate_autonomous_post, _get_post_type, POST_TYPE_LABELS,
                                COMPANY_ROTATION, PERSONAL_ROTATION)
        from search import search_industry_news, format_news_context
        from autonomous import _topic_for_today, news_search_args, topic_queries
        subject = company   # the profile is the subject (voice + niche + knowledge)
        today_topic = _topic_for_today(company)   # several topics: the one the next daily post is about
        if today_topic:
            subject = {**company, "industry": today_topic, "all_topics": company.get("industry", "")}
        from autonomous import known_types
        valid = known_types(company.get("profile_type"))
        pt = post_type if post_type in valid else _get_post_type(company)
        news_results = search_industry_news(
            subject["industry"], subject["name"], 3, post_type=pt,
            extra_angles=subject.get("search_angles") or [], **news_search_args(company),
            queries=topic_queries(company, subject["industry"]))
        news_context = format_news_context(news_results)
        if seed.strip():
            # A chosen idea: make the generator build the post around this angle.
            news_context = f"PRIORITY ANGLE — write the post around this idea: {seed.strip()[:400]}\n\n" + news_context
        post_text = generate_autonomous_post(subject, news_context, pt)
        _spend_free_generation(user, tier)
        analytics.capture(user["id"], "preview_generated", {"post_type": pt, "plan": tier})
        meta_ads.first_post(user["id"])
        return {"post": post_text, "post_type": POST_TYPE_LABELS.get(pt, pt),
                "product_name": subject.get("product_name", "")}
    except Exception:
        logging.exception("preview generation failed")
        _refund_allowance(cap)
        raise HTTPException(status_code=502, detail="Could not generate a preview. Please try again.")


class IdeasRequest(BaseModel):
    # Whatever the user typed into the composer: a topic, rough notes, a link's
    # text. Ideas were niche + news only, so there was no way to steer them.
    context: str = ""


def _clip_words(text: str, n: int) -> str:
    """At most n characters, cut at a word, with an ellipsis when cut."""
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(" ,;:-(")
    return cut + "…"


@app.get("/companies/{company_id}/today-ideas")
def today_ideas(company_id: str, x_token: str = Header(None)):
    """Today's ideas for the Write page, free to look at: {"status": "ready", "ideas": [...]}, or
    "making" (started now if the morning job didn't make them: they weren't around lately), "failed",
    or "off" (a free account past its first week). Before 5 AM there it is still yesterday's ideas day."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    import morning_ideas
    if not morning_ideas.eligible(user):
        return {"status": "off", "ideas": []}
    morning_ideas.note_opened(company)
    morning_ideas.retry_if_failed(company)
    doc = morning_ideas.stored(company_id, morning_ideas.local_today(company))
    if doc:
        return {"status": doc.get("status", "making"), "ideas": doc.get("ideas") or [], "made_at": doc.get("made_at", "")}
    import sales
    if not sales.is_member(user):
        # A run costs ₹20+ of Claude and news searches and shares the post scheduler's threads: recreating a
        # profile used to start a new one every time (3 Nov 2026 review). 4 a day covers 3 profiles and a retry.
        ok, _ = _use_allowance(f"ideas_runs:{user['id']}", 4)
        if not ok:
            return {"status": "off", "ideas": []}
    scheduler.add_job(morning_ideas.make_and_store, trigger="date", run_date=datetime.now() + timedelta(seconds=1),
                      args=[company], id=f"ideas_{company_id}", replace_existing=True)
    return {"status": "making", "ideas": []}


@app.post("/companies/{company_id}/ideas")
def suggest_ideas(company_id: str, request: IdeasRequest | None = None,
                  x_token: str = Header(None)):
    """Propose a short menu of post ideas for the coming days, tailored to the
    profile and grounded in today's live news — spanning different post types so
    the menu covers strategy, not five news reactions. Nothing is posted. It
    shares the daily allowance with previews on Pro and uses a generation on
    Free. Each idea can be expanded via /preview (post_type + seed)."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    _rate_limit(f"ideas:{user['id']}", 12)
    tier = _plan_tier(user)
    if tier in ("free", "india"):   # their previews and idea lists use generations
        _check_gen_limit(user)
    cap = _daily_cap(user, "drafts")
    try:
        from autonomous import (COMPANY_ROTATION, PERSONAL_ROTATION, POST_TYPE_LABELS,
                                POST_TYPE_DESCRIPTIONS)
        from search import search_industry_news, format_news_context
        from llm import generate_json
        subject = company
        is_personal = company.get("profile_type") == "personal"
        rotation = PERSONAL_ROTATION if is_personal else COMPANY_ROTATION
        types = list(dict.fromkeys(rotation.values()))
        type_menu = "\n".join(
            f"- {t}: {POST_TYPE_LABELS.get(t, t)}"
            f"{' — ' + POST_TYPE_DESCRIPTIONS[POST_TYPE_LABELS[t]] if POST_TYPE_LABELS.get(t) in POST_TYPE_DESCRIPTIONS else ''}"
            for t in types)
        from autonomous import profile_topics, news_search_args, topic_queries
        topics = profile_topics(subject)
        nargs = news_search_args(subject)
        if len(topics) > 1:   # news for each topic, so every side of their work gets ideas
            news = []
            for t in topics:
                news += search_industry_news(t, subject["name"], 2, extra_angles=subject.get("search_angles") or [],
                                             queries=topic_queries(subject, t), **nargs)
        else:
            news = search_industry_news(subject["industry"], subject["name"], 6,
                                        extra_angles=subject.get("search_angles") or [],
                                        queries=topic_queries(subject, subject["industry"]), **nargs)
        news_ctx = format_news_context(news)
        topics_block = (f"\nTHEIR TOPICS: {'; '.join(topics)}. Spread the 5 ideas across these: at least one idea for each topic.\n"
                        if len(topics) > 1 else "")
        who = subject.get("product_name") or subject.get("name", "")
        # whole: the second 2,000 cut here used to drop the partner's house rules from any long box
        kb = author_rules(subject)
        kb_block = ("\nKNOWLEDGE BASE — draw ideas from these facts/rules and honour any "
                    "'never say' rules; do not contradict or invent around them:\n" + kb + "\n") if kb else ""
        # What makes ideas theirs: their career (profile PDF), what they posted lately, what they told us
        role = (subject.get("designation") or "").strip()
        from generator import FACTS_CHARS
        facts = (subject.get("profile_facts") or "").strip()
        facts_block = ("\nTHEIR CAREER (their LinkedIn profile; real facts to build ideas on):\n" + facts[:FACTS_CHARS] + "\n") if facts else ""
        recent = [past_post_gist(p) for p in (subject.get("linkedin_top_posts") or [])[:5] if str(p).strip()]
        recent_block = ("\nTHEIR RECENT POSTS (don't repeat these topics or hooks; build on what they're focused on now):\n"
                        + "\n---\n".join(recent) + "\n") if recent else ""
        import notes as _notes_mod
        told = _notes_mod.record_block(subject)   # every note (29 Nov 2026: it was the 8 oldest at 300 characters)
        notes_block = ("\nTHINGS THEY TOLD US (their own words, real; at least two ideas should build on these):\n" + told + "\n") if told else ""
        today_str = datetime.now(timezone.utc).strftime("%d %B %Y")
        NL = chr(10)
        steer = (request.context if request else "").strip()[:2000]
        steer_block = ((NL + "WHAT THEY WANT TO POST ABOUT — this is the brief, and it "
                        "outranks the news below. Every idea must be about this. Use the "
                        "news only where it genuinely supports it, and ignore it entirely "
                        "where it does not:" + NL + steer + NL) if steer else "")

        prompt = f"""You are a LinkedIn content strategist for {who}{(', ' + role) if role else ''} ({subject.get('industry', '')}).
TODAY is {today_str}. Dates in what follows are correct as of today.
{facts_block}{kb_block}{recent_block}{notes_block}{steer_block}{topics_block}
Propose 5 DISTINCT post ideas for the coming days that only THIS person could write. Each must use a DIFFERENT post type from this menu — spread across the menu, do not repeat a type:
{type_menu}

Build every idea on something real and say what in "based_on": copy the exact phrase from THEIR CAREER, the KNOWLEDGE BASE, THINGS THEY TOLD US, or a recent post it builds on, or the news title.
{('- At least 2 ideas come from THEIR CAREER (a role, a responsibility, a move they made).' + chr(10)) if facts else ''}- Prefer a specific item from the news for the rest and name it in "source"; an evergreen angle is fine too (empty source).
- No embellishment: never invent scenes, feelings, quotes, lessons they didn't state, clients, numbers or results. Say what the record says, in plain words.
- Where the record gives different numbers for the same thing (e.g. 30+, 33 and 35 years), don't state an exact count.
- Never invent a statistic or a source.
NEWS:
{news_ctx or '(no fresh news — propose evergreen angles from the niche)'}

Return ONLY JSON:
{{"ideas":[{{"hook":"the post's premise in <=14 words","post_type":"<one key from the menu>","why":"one line: why it lands or what it teaches","based_on":"the exact fact or news title it is built on","source":"exact news title it draws on, or empty if evergreen"}}]}}"""
        data = generate_json(prompt, max_tokens=1400, temperature=0.7)
        src_url = {(n.get("title") or ""): (n.get("url") or "") for n in news}

        def _news_title(t: str) -> str:
            """The model sometimes shortens a headline; map it back to the real one so the link survives."""
            if not t or t in src_url:
                return t
            words = set(re.findall(r"[a-z0-9]+", t.lower()))
            best = max(src_url, key=lambda title: len(words & set(re.findall(r"[a-z0-9]+", title.lower()))), default="")
            overlap = len(words & set(re.findall(r"[a-z0-9]+", best.lower())))
            return best if words and overlap >= max(2, len(words) * 0.6) else t
        ideas = []
        for it in (data.get("ideas") or [])[:6]:
            pt = str(it.get("post_type", "")).strip()
            src = _news_title(str(it.get("source", "")).strip())
            ideas.append({
                "hook": str(it.get("hook", "")).strip()[:160],
                "post_type": pt,
                "post_type_label": POST_TYPE_LABELS.get(pt, pt.replace("_", " ").title() if pt else "Post"),
                "why": str(it.get("why", "")).strip()[:200],
                "based_on": _clip_words(str(it.get("based_on", "")).strip(), 160),
                "source": src[:160],
                "source_url": src_url.get(src, ""),
            })
        ideas = [i for i in ideas if i["hook"]]
        if ideas:
            _spend_free_generation(user, tier)
        else:
            _refund_allowance(cap)
        return {"ideas": ideas, "product_name": subject.get("product_name", "")}
    except Exception:
        logging.exception("idea generation failed")
        _refund_allowance(cap)
        raise HTTPException(status_code=502, detail="Could not generate ideas right now. Please try again.")


class RunNowRequest(BaseModel):
    post_type: str = ""   # optional override — e.g. "hot_take" to force a tweet-card day


@app.post("/companies/{company_id}/run")
def run_company_now(company_id: str, request: RunNowRequest | None = None,
                    x_token: str = Header(None)):
    user = _require_user(x_token)
    _check_gen_limit(user)
    _rate_limit(f"gen:{user['id']}", 20)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    override = (request.post_type if request else "") or ""
    from autonomous import unconfirmed_recently
    if unconfirmed_recently(company_id):
        # a post LinkedIn didn't confirm may be live: a new one now could make two (15 Dec 2026 audit)
        raise HTTPException(status_code=409, detail=(
            "UNCONFIRMED:LinkedIn didn't confirm your last post, so it may already be live. Check your LinkedIn "
            "activity first, then answer on its card in Today."))
    if company.get("approval_mode", True):
        waiting = db.pending_posts.find_one({"company_id": company_id, "status": "pending"}, {"_id": 0, "created_at": 1})
        from autonomous import is_expired
        if waiting and not is_expired(waiting):
            # Writing a new one would quietly replace it (one waiting post per profile).
            raise HTTPException(status_code=409, detail=(
                f"WAITING:A post for {company.get('name', 'this profile')} is already waiting for your OK. "
                "Approve or skip it first, so it isn't replaced."))
    # "Ask me before it posts" is a promise about everything Voyce writes, so it holds
    # here too: Post now generates immediately, but a profile in approval mode still
    # gets the post queued for review rather than published unseen.
    result = run_for_company(company, allow_free_manual=True, post_type_override=override,
                             notify_user=False)   # the result is already on their screen
    return result


@app.get("/admin/emails/preview")
def preview_product_email(kind: str = "tour", partner: str = "", edition: str = "", x_token: str = Header(None),
                          t: str = ""):
    """The feature tour or a "what's new" edition as a reader gets it, for the team to check before a send
    (24 Nov 2026). partner=cusp shows a partner's clients' version. Admins only."""
    user = _require_user(x_token or t)
    if not sales._is_admin(user):
        raise HTTPException(status_code=404, detail="Not found")
    if kind not in ("tour", "news"):
        raise HTTPException(status_code=400, detail="kind is tour or news")
    if partner and not partners.get(partner):
        raise HTTPException(status_code=400, detail="Unknown partner")
    import notify
    subject, body = notify.preview_product_email(kind, partner, edition)
    return HTMLResponse(f"<!doctype html><meta charset='utf-8'><title>{html_escape(subject)}</title>"
                        f"<p style='font:13px sans-serif;color:#666;max-width:560px;margin:16px auto;'>Subject: "
                        f"<b>{html_escape(subject)}</b></p>{body}")


class ProductEmailSend(BaseModel):
    kind: str                 # "tour" (recent accounts) or "news" (people seen lately)
    days: int = 14
    edition: str = ""         # a WHATS_NEW id; the newest when empty
    dry_run: bool = True


@app.post("/admin/emails/send")
def send_product_email(request: ProductEmailSend, x_token: str = Header(None)):
    """The team sends the tour to recent accounts or an edition of what's new (24 Nov 2026, Sam's ask). Each person
    gets each one once; dry_run (the default) only counts. Admins only."""
    user = _require_user(x_token)
    if not sales._is_admin(user):
        raise HTTPException(status_code=404, detail="Not found")
    if request.kind not in ("tour", "news") or not 1 <= request.days <= 90:
        raise HTTPException(status_code=400, detail="kind is tour or news; days 1-90")
    import notify
    return notify.send_product_email(request.kind, request.days, request.edition, request.dry_run)


class WeekPatternRequest(BaseModel):
    pattern: list | None = None   # seven {"type", "format"} slots, Monday first; None goes back to Voyce's choice
    days: list | None = None      # the weekdays to post on, Monday 0; None or all seven = every day


@app.put("/companies/{company_id}/week-pattern")
def set_week_pattern(company_id: str, request: WeekPatternRequest, x_token: str = Header(None)):
    """The author's own week (24 Nov 2026, Thahseen: choose the order): a type and a format per weekday."""
    user = _require_user(x_token)
    _rate_limit(f"profile-edit:{user['id']}", 30, 3600)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    from autonomous import clean_week_pattern, clean_post_days
    try:
        pattern = clean_week_pattern(request.pattern, company.get("profile_type", ""))
        days = clean_post_days(request.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if pattern and not _is_pro(user) and any(s["format"] == "carousel" for s in pattern):
        raise HTTPException(status_code=402, detail="Carousel days are part of Pro.")
    update = {"$set": {}, "$unset": {}}
    update["$set" if pattern else "$unset"]["week_pattern"] = pattern or ""
    update["$set" if days else "$unset"]["post_days"] = days or ""
    db.companies.update_one({"id": company_id}, {k: v for k, v in update.items() if v})
    return {"week_pattern": pattern, "post_days": days}


class NewsSitesRequest(BaseModel):
    sites: list[str] = []


@app.put("/companies/{company_id}/news-sites")
def set_news_sites(company_id: str, request: NewsSitesRequest, x_token: str = Header(None)):
    """The sites the author reads (24 Nov 2026, Thahseen): the news search tries them first."""
    user = _require_user(x_token)
    _rate_limit(f"profile-edit:{user['id']}", 30, 3600)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    from search import clean_domains, MAX_SITES
    if len(request.sites or []) > 20:
        raise HTTPException(status_code=400, detail="Too many sites.")
    sites = clean_domains(request.sites)
    if request.sites and not sites:
        raise HTTPException(status_code=400, detail="That doesn't look like a website. Try one like searchengineland.com.")
    db.companies.update_one({"id": company_id}, {"$set": {"news_sites": sites}})
    return {"news_sites": sites, "max": MAX_SITES}


class PictureStyleRequest(BaseModel):
    style: str | None = None
    card_prefer: str | None = None   # mix, words or one of hook_card.STYLES


@app.put("/companies/{company_id}/picture-style")
def set_picture_style(company_id: str, request: PictureStyleRequest, x_token: str = Header(None)):
    """The author's picture style (30 Nov 2026): one line every AI picture step follows, so pictures look like their
    own feed. Empty clears it."""
    user = _require_user(x_token)
    _rate_limit(f"profile-edit:{user['id']}", 30, 3600)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    import picture_style
    upd = {}
    if request.style is not None:
        upd["picture_style"] = picture_style.clean(request.style)
    if request.card_prefer is not None:
        if request.card_prefer not in ("", "words") + hook_card.STYLES:
            raise HTTPException(status_code=400, detail="Unknown card setting.")
        if request.card_prefer == "hook_rotate":
            import carousel
            if len(carousel._valid_brand_looks(company)) != 3:
                raise HTTPException(status_code=400, detail="Editorial rotation needs three brand colours saved as separate looks.")
        upd["card_prefer"] = request.card_prefer
    if upd:
        db.companies.update_one({"id": company_id}, {"$set": upd})
    fresh = get_company(company_id) or {}
    return {"picture_style": fresh.get("picture_style", ""), "card_prefer": fresh.get("card_prefer", ""),
            "max": picture_style.MAX_LEN}


@app.post("/companies/{company_id}/picture-style/suggest")
def suggest_picture_style(company_id: str, x_token: str = Header(None)):
    """A picture style suggested from the pictures in the author's recent LinkedIn posts; shown to them to keep or
    edit, never saved here."""
    user = _require_user(x_token)
    _rate_limit(f"picture-style:{user['id']}", 5, 86400)   # a Firecrawl call and a Claude look each time
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    import picture_style
    out = picture_style.suggest(company)
    if out.get("error"):
        raise HTTPException(status_code=400, detail=out["error"])
    return out


# ── Instagram (1 Dec 2026) ────────────────────────────────────────────────────────────────────────────────────────
# Each daily draft can carry an Instagram version (instagram_version.py), on its own page that whoever holds the link
# can open, like the approve link. Its slides are public JPEGs because Instagram fetches them from a URL to post them.
class InstagramSettingsRequest(BaseModel):
    enabled: bool | None = None     # make the Instagram version of every draft
    autopost: bool | None = None    # post it on the connected account when the LinkedIn post is approved
    reel_lang: str | None = None    # the reel script's language: English | Hinglish | Hindi
    per_week: int | None = None     # Instagram posts a week: 3 (default) or 5
    offer_word: str | None = None   # the word people comment for the free thing ("" with offer_what "" clears it)
    offer_what: str | None = None   # the free thing sent to them, e.g. "my one-page hiring checklist"


def _owned_company(company_id: str, x_token: str) -> tuple[dict, dict]:
    user = _require_user(x_token)
    if partners.current() or user.get("partner_id"):   # a partner's seat: the partner runs their posting
        raise HTTPException(status_code=403, detail="Instagram isn't part of this plan.")
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    return user, company


def _ig_state(company: dict) -> dict:
    import instagram
    import instagram_version
    return {**instagram_version.settings(company), "account": instagram.public_info(company["id"]),
            "can_connect": instagram.configured() and instagram_version.AUTOPOST_LIVE,
            "week": instagram_version.week_plan(company)}


@app.get("/companies/{company_id}/instagram")
def get_instagram(company_id: str, x_token: str = Header(None)):
    _, company = _owned_company(company_id, x_token)
    return _ig_state(company)


@app.put("/companies/{company_id}/instagram")
def set_instagram(company_id: str, request: InstagramSettingsRequest, x_token: str = Header(None)):
    user, company = _owned_company(company_id, x_token)
    _rate_limit(f"profile-edit:{user['id']}", 30, 3600)
    import instagram
    import instagram_version
    upd = {}
    if request.enabled is not None:
        upd["ig_enabled"] = bool(request.enabled)
    if request.autopost is not None:
        if request.autopost and not (instagram_version.AUTOPOST_LIVE and instagram.connection(company_id)):
            raise HTTPException(status_code=400, detail="Connect Instagram first.")
        upd["ig_autopost"] = bool(request.autopost)
    if request.per_week is not None:
        if request.per_week not in instagram_version.PER_WEEK:
            raise HTTPException(status_code=400, detail="Pick 3 or 5 posts a week.")
        upd["ig_per_week"] = int(request.per_week)
    if request.offer_word is not None or request.offer_what is not None:
        word = re.sub(r"[^A-Za-z0-9]", "", request.offer_word or "").upper()[:20]
        what = " ".join((request.offer_what or "").split())[:120]
        if bool(word) != bool(what):
            raise HTTPException(status_code=400, detail="Give both the word and what you'll send, or neither.")
        upd["ig_offer"] = {"word": word, "what": what} if word else {}
    if request.reel_lang is not None:
        if request.reel_lang not in instagram_version.REEL_LANGS:
            raise HTTPException(status_code=400, detail="Unknown language.")
        upd["ig_reel_lang"] = request.reel_lang
    if upd:
        db.companies.update_one({"id": company_id}, {"$set": upd})
    return _ig_state(get_company(company_id) or company)


@app.post("/companies/{company_id}/instagram/make")
def make_instagram_now(company_id: str, x_token: str = Header(None)):
    """The Instagram version of the draft waiting for approval, made now (it is made with each draft once Instagram
    is on; this one is for the draft already waiting when they turn it on)."""
    user, company = _owned_company(company_id, x_token)
    _rate_limit(f"ig-make:{user['id']}", 6, 86400)   # two Claude calls and a deck each time
    pend = db.pending_posts.find_one({"company_id": company_id, "status": "pending"}, {"_id": 0},
                                     sort=[("created_at", -1)])
    if not pend:
        raise HTTPException(status_code=404, detail="No draft is waiting for approval.")
    if pend.get("format") == "diy_video":
        raise HTTPException(status_code=400, detail="A video day has no Instagram version.")
    import instagram_version
    day = instagram_version.local_today(company)
    role = instagram_version.role_for(company, day) or "share"
    doc = instagram_version.make(company, pend.get("publish_text") or pend.get("post_text") or "", pend["id"],
                                 role=role, lead=role == "share" and instagram_version.lead_day(company, day))
    if not doc:
        raise HTTPException(status_code=500, detail="It couldn't be made. Try again in a minute.")
    return doc


_IG_OAUTH_COOKIE = "ig_oauth"


@app.post("/companies/{company_id}/instagram/connect")
def instagram_connect(company_id: str, response: Response, x_token: str = Header(None)):
    """Start connecting the profile's Instagram (a Business or Creator account) through Instagram Login."""
    import instagram
    user, company = _owned_company(company_id, x_token)
    if not instagram.configured():
        raise HTTPException(status_code=503, detail="Instagram isn't set up on this server yet.")
    state, nonce = secrets.token_urlsafe(16), secrets.token_urlsafe(24)
    li.register_state(state, {"conn": "instagram", "kind": "instagram", "owner_id": user["id"],
                              "company_id": company_id}, nonce)
    # The callback only accepts this state from the browser holding this cookie (as LinkedIn's connect does)
    response.set_cookie(_IG_OAUTH_COOKIE, nonce, max_age=int(li.OAUTH_STATE_TTL.total_seconds()),
                        httponly=True, samesite="lax", path="/auth/instagram",
                        secure=instagram.REDIRECT_URI.startswith("https://"))
    return {"auth_url": instagram.auth_url(state)}


def _ig_result_page(ok: bool, title: str, detail: str) -> HTMLResponse:
    msg = "instagram_connected" if ok else "instagram_error"
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Voyce · Instagram</title></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,sans-serif;background:#f6f7f9;color:#16181d;margin:0;padding:56px 20px;text-align:center;">
<p style="font-size:18px;font-weight:600;margin:0 0 8px;">{html_escape(title)}</p>
<p style="font-size:15px;color:#5b6270;line-height:1.5;max-width:420px;margin:0 auto 20px;">{html_escape(detail)}</p>
<p><a href="/setup" style="color:#24365e;font-weight:600;">Back to Voyce</a></p>
<script>try {{ if (window.opener) {{ window.opener.postMessage("{msg}", location.origin); window.close(); }} }} catch (e) {{}}</script>
</body></html>"""
    resp = HTMLResponse(page)
    resp.delete_cookie(_IG_OAUTH_COOKIE, path="/auth/instagram")
    return resp


@app.get("/auth/instagram/callback")
def instagram_callback(request: Request, code: str = None, error: str = None, state: str = ""):
    import instagram
    if error or not code:
        return _ig_result_page(False, "Instagram wasn't connected",
                               "The connection was cancelled. You can close this window and try again from Voyce.")
    target = li.consume_state(state, request.cookies.get(_IG_OAUTH_COOKIE, ""))
    if not target or target.get("kind") != "instagram" or not target.get("company_id"):
        return _ig_result_page(False, "This connect link has expired",
                               "Connect links work once, for 10 minutes, in the browser that started them. "
                               "Go back to Voyce and click Connect Instagram again.")
    company = get_company(target["company_id"])
    if not company or company.get("user_id") != target.get("owner_id"):
        return _ig_result_page(False, "Instagram wasn't connected", "That profile isn't yours any more.")
    try:
        data = instagram.exchange_code(code)
    except Exception as e:
        logging.warning(f"[Instagram] connect failed for {company['id']}: {e}")
        if "No Instagram account was shared" in str(e):
            return _ig_result_page(False, "No Instagram account was picked",
                                   "In the Facebook window, tick the Instagram account Voyce should post to, then finish. "
                                   "Go back to Voyce and click Connect Instagram again.")
        return _ig_result_page(False, "Instagram wasn't connected",
                               "Instagram didn't let us in. It works for Instagram Business and Creator accounts. While "
                               "Voyce's Instagram app is in review, the account also has to accept our tester invite "
                               "first (Instagram on the web: Settings, Apps and websites, Tester invites).")
    instagram.save_connection(company["id"], data, target.get("owner_id", ""))
    who = f"@{data['username']}" if data.get("username") else "Your Instagram"
    return _ig_result_page(True, f"{who} is connected",
                           f"Voyce can now post {company.get('name', 'this profile')}'s Instagram version there. "
                           "You can close this window.")


@app.delete("/companies/{company_id}/instagram/connection")
def instagram_disconnect(company_id: str, x_token: str = Header(None)):
    import instagram
    _, company = _owned_company(company_id, x_token)
    instagram.disconnect(company_id)
    db.companies.update_one({"id": company_id}, {"$set": {"ig_autopost": False}})
    return _ig_state(get_company(company_id) or company)


def _ig_doc(token: str) -> dict:
    import instagram_version
    doc = instagram_version.by_token(token)
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    return doc


@app.get("/ig/{token}/instagram.zip")
def ig_zip(token: str):
    import instagram_version
    doc = _ig_doc(token)
    return Response(instagram_version.zip_bytes(doc), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="instagram-version.zip"',
                             "Cache-Control": "private, max-age=600"})


@app.get("/ig/{token}/{n}.jpg")
def ig_slide(token: str, n: int, w: int = 0):
    """One slide as a JPEG. Instagram fetches these to post them, so they are public to whoever has the link.
    w: a smaller copy for the previews."""
    import instagram_version
    data = instagram_version.slide_jpeg(_ig_doc(token), n)
    if not data:
        raise HTTPException(status_code=404, detail="Not found")
    if 100 <= w < 1080:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.thumbnail((w, int(w * 1.25)))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=80)
        data = buf.getvalue()
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.post("/ig/{token}/post")
def ig_post(token: str):
    """Post it on the profile's connected Instagram now (off the request: Instagram reads each picture first)."""
    import instagram
    import instagram_version
    doc = _ig_doc(token)
    if instagram_version.AUTOPOST_LIVE and instagram.connection(doc["company_id"]) and doc.get("status") in ("draft", "failed"):
        instagram_version.publish_later(token)
    return RedirectResponse(f"/ig/{token}?posting=1", status_code=303)


@app.get("/ig/{token}")
def ig_page(token: str, posting: str = ""):
    """The Instagram post's own page: the day's job, the slides to save, the caption to copy, the steps to post it by
    hand (with a trending song), the reel script, and a Post button once posting for them is live and connected."""
    import instagram
    import instagram_version
    doc = instagram_version.by_token(token)
    if not doc:
        return _approve_shell("This link isn't valid", '<p style="color:#444;line-height:1.6;">It may be from an old '
                              'email: Instagram posts are kept for a month.</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup")}</p>')
    company = get_company(doc["company_id"]) or {}
    conn = instagram.public_info(doc["company_id"])
    live = instagram_version.AUTOPOST_LIVE
    n = len(doc.get("slides") or [])
    t = html_escape(token)
    role = doc.get("role") or "share"
    label, why = instagram_version.ROLES.get(role, instagram_version.ROLES["share"])
    what = (f"Personal post · {n} slides" if role == "personal" else
            f"Carousel · {n} slides" if doc.get("format") == "carousel" and n > 1 else "Text card")
    slides = "".join(f'<a href="/ig/{t}/{i}.jpg" download="slide-{i:02d}.jpg" style="flex:none;">'
                     f'<img src="/ig/{t}/{i}.jpg?w=540" alt="Slide {i}" style="height:280px;width:auto;border-radius:10px;'
                     'border:1px solid #e4e7ec;display:block;"></a>' for i in range(1, n + 1))
    caption = instagram_version.full_text(doc)
    reel = doc.get("reel") or {}
    status = doc.get("status", "draft")
    box = ("white-space:pre-wrap;font-size:14.5px;line-height:1.6;color:#1d2027;border:1px solid #eef1f6;"
           "border-radius:12px;padding:14px 16px;margin:8px 0 0;background:#fbfcfe;")
    copy_js = ("navigator.clipboard.writeText(document.getElementById(this.dataset.src).innerText)"
               ".then(()=>{this.textContent='Copied'})")
    h2 = 'font-size:15px;font-weight:700;margin:26px 0 2px;'
    small = 'font-size:13px;color:#6b7280;margin:0;line-height:1.5;'

    def copy_btn(src: str, label_: str) -> str:
        return (f'<button type="button" data-src="{src}" onclick="{html_escape(copy_js)}" style="font:inherit;'
                'font-size:13.5px;font-weight:600;padding:8px 14px;border-radius:10px;border:1px solid #d3d8e0;'
                f'background:#fff;color:#24365e;cursor:pointer;">{label_}</button>')

    def steps(items: list) -> str:
        lis = "".join(f'<li style="margin:0 0 8px;">{x}</li>' for x in items)
        return (f'<ol style="margin:8px 0 0;padding-left:20px;font-size:14px;line-height:1.55;color:#1d2027;">{lis}</ol>')

    if status == "posted":
        post = (f'<p style="margin:18px 0 0;">{_btn("View it on Instagram", doc["permalink"], primary=True)}</p>'
                if doc.get("permalink") else
                '<p style="color:#15803d;font-weight:600;margin:18px 0 0;">Posted on Instagram.</p>')
    elif live and (status == "publishing" or posting):
        post = ('<p style="color:#4b5263;margin:18px 0 0;line-height:1.5;">Posting to Instagram. It reads each slide '
                'first, so this takes a minute or two. Refresh this page to see it.</p>')
    elif live and conn.get("connected"):
        err = (f'<p style="color:#b91c1c;font-size:13px;margin:18px 0 0;line-height:1.5;">The last try failed: '
               f'{html_escape(doc.get("error") or "")}</p>' if status == "failed" else "")
        post = err + (f'<div style="margin:18px 0 0;">'
                      f'{_btn("Post to Instagram (@" + conn["username"] + ")", primary=True, form_action=f"/ig/{token}/post")}'
                      '</div>')
    else:
        post = ""

    word = re.search(r"Comment ([A-Z0-9]+) and I'll send you (.+?)\.?$", doc.get("caption") or "", re.M)
    post_steps = [
        '<b>Save the slides.</b> Tap "Download all", or on your phone press and hold each slide.',
        '<b>In Instagram,</b> tap +, then Post, and pick the slides in order.',
        '<b>Tap "Add music"</b> and pick a song from the Trending list. Music helps photo posts reach more people.',
        '<b>Paste the caption</b> (Copy it below), then Share.',
        '<i>Optional:</i> share it to your Story for your followers. It won\'t add reach, so skip it on a busy day.',
    ]
    people = [p for p in (doc.get("tag") or []) if p]
    if people:   # 2 Dec 2026: top photo carousels were 68% tagged and 46% collabs; collab reels got 1.36x views
        names = html_escape(", ".join(people))
        post_steps.insert(3, f'<b>Tag {names}.</b> Before sharing, tap "Tag people" and add them, then "Invite '
                             f'collaborator" for {html_escape(people[0])}: the post then shows on their profile too.')
    else:
        post_steps.insert(4, '<i>If a client or partner is in it:</i> tap "Tag people", then "Invite collaborator", '
                             'so it shows on their profile too.')
    if word:
        post_steps.insert(4, f'<b>When people comment {html_escape(word.group(1))},</b> send them '
                             f'{html_escape(word.group(2))} in a DM the same day.')
    slides_html = (f'<div style="display:flex;gap:8px;overflow-x:auto;padding:4px 0 10px;margin:14px 0 4px;">{slides}</div>'
                   f'<p style="margin:0;">{_btn("Download all (zip)", f"/ig/{token}/instagram.zip")}</p>')
    caption_html = (f'<p style="{h2}">Caption</p>'
                    f'<div id="ig-caption" style="{box}">{html_escape(caption)}</div>'
                    f'<div style="margin:8px 0 0;">{copy_btn("ig-caption", "Copy the caption")}</div>')

    def reel_block(title: str) -> str:
        if not reel.get("hook"):
            return ""
        pair = bool(reel.get("pair"))
        beats = "".join(f'<li style="margin:0 0 8px;">{"<b>You ask:</b> " if pair else ""}{html_escape(b["say"])}'
                        + (f'<br><span style="color:#6b7280;font-size:13px;">On screen: {html_escape(b["on_screen"])}</span>'
                           if b.get("on_screen") else "") + '</li>' for b in reel.get("beats") or [])
        how = ("with a client or colleague: you ask the 3 questions, they answer in their own words."
               if pair else "talking to the camera.")
        return (f'<p style="{h2}">{title}</p>'
                f'<p style="{small}">About {int(reel.get("seconds") or 25)} seconds, {how} '
                f'{html_escape(reel.get("film") or "")}</p>'
                f'<div id="ig-reel" style="{box}white-space:normal;">'
                f'<p style="margin:0 0 10px;"><b>First 3 seconds:</b> {html_escape(reel["hook"])}</p>'
                f'<ol style="margin:0 0 10px;padding-left:20px;">{beats}</ol>'
                f'<p style="margin:0 0 6px;"><b>Close:</b> {html_escape(reel.get("close") or "")}</p>'
                f'<p style="margin:0;"><b>Cover text:</b> {html_escape(reel.get("cover_text") or "")}</p></div>'
                f'<div style="margin:8px 0 0;">{copy_btn("ig-reel", "Copy the script")}</div>')

    head = (f'<p style="font-size:13.5px;color:#6b7280;margin:0;">{html_escape(company.get("name") or "")} · {what}</p>'
            f'<p style="font-size:20px;font-weight:700;margin:8px 0 0;">Today\'s job: {html_escape(label)}</p>'
            f'<p style="font-size:13.5px;color:#3f4554;margin:6px 0 0;line-height:1.5;">{html_escape(why)}</p>'
            + ('<p style="font-size:13px;color:#6b7280;margin:8px 0 0;line-height:1.5;">These photos come from your '
               'Voyce photo library. If you have photos from this exact moment, post those instead: they work '
               'best.</p>' if role == "personal" and doc.get("photo") != "moment" else ""))
    if role == "reel" and reel.get("hook"):
        reel_steps = steps([
            '<b>Film it</b> in the Instagram app (+, then Reel) or with your phone camera, one take per beat.',
            '<b>Add the on-screen text</b> from the script, and a song from Trending kept quiet under your voice.',
            '<b>Paste the caption</b> (Copy it below), put the cover text on the cover, then Share.',
        ])
        title = "Film this reel with a client or colleague" if reel.get("pair") else "Film this reel"
        inner = (head + reel_block(title) + f'<p style="{h2}">How to post it</p>' + reel_steps
                 + caption_html
                 + f'<p style="{h2}">Can\'t film today? Post these slides instead</p>' + slides_html
                 + steps(post_steps[:3] + ['<b>Paste the same caption</b>, then Share.']) + post)
    else:
        inner = (head + slides_html + f'<p style="{h2}">How to post it</p>' + steps(post_steps) + caption_html + post
                 + reel_block("Optional: film it as a reel"))
    return _approve_shell("Instagram post", inner)


# ── The weekly capture (2 Dec 2026, capture.py) ──────────────────────────────────────────────────────────────────
class CaptureText(BaseModel):
    text: str = ""


class CapturePhoto(BaseModel):
    image_base64: str = ""


class CaptureClient(BaseModel):
    words: str = ""
    who: str = ""
    ok: bool = False


class CaptureThanks(BaseModel):   # someone to thank: the monthly thank-you post (6 Dec 2026)
    text: str = ""


def _capture_doc(token: str) -> dict:
    import capture
    doc = capture.by_token(token)
    if not doc:
        raise HTTPException(status_code=404, detail="This link isn't valid any more.")
    return doc


@app.post("/capture/{token}/photo")
def capture_add_photo(token: str, body: CapturePhoto, request: Request):
    import capture
    if not ratelimit.allow(f"capture-photo:{ratelimit.client_ip(request)}", 40, 3600):
        raise HTTPException(status_code=429, detail="That's a lot of photos at once. Try again in a while.")
    doc = _capture_doc(token)
    try:
        return capture.add_photo(doc, body.image_base64)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/capture/{token}/photo/{photo_id}/delete")
def capture_remove_photo(token: str, photo_id: str):
    import capture
    return {"removed": capture.remove_photo(_capture_doc(token), photo_id)}


@app.get("/capture/{token}/photo/{photo_id}.jpg")
def capture_photo(token: str, photo_id: str, w: int = 0):
    import capture
    data = capture.photo_jpeg(_capture_doc(token), photo_id, w)
    if not data:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/capture/{token}")
def capture_save(token: str, body: CaptureText):
    import capture
    doc = _capture_doc(token)
    try:
        doc = capture.save_text(doc, body.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "photos": int(doc.get("photos") or 0)}


@app.post("/capture/{token}/client")
def capture_client(token: str, body: CaptureClient):
    import capture
    try:
        capture.save_client(_capture_doc(token), body.words, body.who, body.ok)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}


@app.post("/capture/{token}/thanks")
def capture_thanks(token: str, body: CaptureThanks):
    import capture
    try:
        capture.save_thanks(_capture_doc(token), body.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}


@app.post("/capture/{token}/skip")
def capture_skip(token: str):
    import capture
    capture.skip(_capture_doc(token))
    return {"ok": True}


@app.get("/capture/{token}")
def capture_page(token: str):
    """One moment from the week and its photos, on the phone: the weekly capture's page."""
    import capture
    import json as _json
    doc = capture.by_token(token)
    if not doc:
        return _approve_shell("This link isn't valid", '<p style="color:#444;line-height:1.6;">It may be from an old '
                              'email. A new one comes every weekend.</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup")}</p>')
    company = get_company(doc["company_id"]) or {}
    t = html_escape(token)
    first = html_escape((company.get("name") or "").split()[0]) if company.get("name") else ""
    ids = capture.photo_ids(doc)
    thumbs = "".join(f'<div class="cp-ph" data-id="{html_escape(i)}"><img src="/capture/{t}/photo/{html_escape(i)}.jpg?w=300" '
                     f'alt="Photo {n}"><button type="button" aria-label="Remove photo {n}" onclick="cpRemove(this)">×</button></div>'
                     for n, i in enumerate(ids, 1))
    done = doc.get("status") == "answered"
    inner = f"""
<style>
.cp-lab{{font-size:15px;font-weight:700;margin:22px 0 4px;color:#16181d;}}
.cp-hint{{font-size:13.5px;color:#5b6270;margin:0 0 8px;line-height:1.5;}}
.cp-ta{{width:100%;box-sizing:border-box;min-height:130px;font:inherit;font-size:15px;line-height:1.55;padding:12px 14px;
  border:1px solid #d3d8e0;border-radius:12px;resize:vertical;}}
.cp-grid{{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 0;}}
.cp-ph{{position:relative;width:92px;height:92px;border-radius:10px;overflow:hidden;border:1px solid #e4e7ec;}}
.cp-ph img{{width:100%;height:100%;object-fit:cover;display:block;}}
.cp-ph button{{position:absolute;top:4px;right:4px;width:26px;height:26px;border-radius:50%;border:0;background:rgba(0,0,0,.6);
  color:#fff;font-size:16px;line-height:26px;cursor:pointer;}}
.cp-add{{display:inline-flex;align-items:center;gap:8px;margin:10px 0 0;font:inherit;font-size:14.5px;font-weight:600;
  padding:11px 16px;border-radius:12px;border:1px dashed #9aa3b2;background:#fbfcfe;color:#24365e;cursor:pointer;}}
.cp-err{{color:#b91c1c;font-size:13.5px;margin:8px 0 0;min-height:1px;}}
.cp-ok{{color:#15803d;font-size:14px;font-weight:600;margin:12px 0 0;}}
.cp-skip{{background:none;border:0;color:#5b6270;font:inherit;font-size:13.5px;text-decoration:underline;cursor:pointer;padding:0;}}
</style>
<p style="font-size:20px;font-weight:700;margin:0;">{"Hi " + first + ", w" if first else "W"}hat happened this week?</p>
<p class="cp-hint" style="margin-top:8px;">Monday's post will be about this. Voyce writes it and emails it to you to approve on Monday morning. Nothing goes out without your OK.</p>

<p class="cp-lab">1. One moment</p>
<p class="cp-hint">What happened, who was there, and what it taught you. Two or three sentences are enough.</p>
<textarea id="cp-text" class="cp-ta" maxlength="3000" placeholder="For example: On Thursday I ran a workshop for 20 new managers at a Pune IT firm. One of them said she'd never been told how to give feedback, only that she should. It reminded me that most first-time managers are promoted for doing, not for leading.">{html_escape(doc.get("text") or "")}</textarea>

<p class="cp-lab">2. Photos of it (3 to 8, if you have them)</p>
<p class="cp-hint">Real photos with people in them work best: the session, the event, the team, a client visit.</p>
<div class="cp-grid" id="cp-grid">{thumbs}</div>
<label class="cp-add"><input type="file" id="cp-file" accept="image/*" multiple style="display:none;"> + Add photos</label>
<p class="cp-err" id="cp-err"></p>

<p class="cp-lab">3. Something a client said (optional)</p>
<p class="cp-hint">A message, a thank-you or a question from a client, in their words. Friday's post can be built on it, with their words on the picture. Only with their OK.</p>
<textarea id="cp-cw" class="cp-ta" style="min-height:90px;" maxlength="500" placeholder="For example: I spoke up in the leadership meeting today for the first time in two years. Thank you.">{html_escape(doc.get("client_words") or "")}</textarea>
<input id="cp-who" class="cp-ta" style="min-height:0;margin-top:8px;" maxlength="80" value="{html_escape(doc.get("client_who") or "")}" placeholder="Who said it: 'Priya, team lead at a bank', or just 'a team lead at a bank'">
<label style="display:flex;gap:10px;align-items:flex-start;margin:10px 0 0;font-size:14px;color:#16181d;line-height:1.45;cursor:pointer;"><input type="checkbox" id="cp-share" style="margin-top:3px;" {"checked" if doc.get("client_note_id") else ""}> They're happy for me to share this. (Leave their name out above if they'd rather not be named.)</label>

<p class="cp-lab">4. Someone to thank (optional)</p>
<p class="cp-hint">A client, colleague or mentor who helped lately: their name and what they did. About once a month, Voyce writes a short thank-you post naming them, using only the names you write here.</p>
<textarea id="cp-ty" class="cp-ta" style="min-height:80px;" maxlength="400" placeholder="For example: Meera from the Pune L&amp;D team, who stayed late to rework the workshop slides after the client changed the brief.">{html_escape(doc.get("thanks_text") or "")}</textarea>

<div style="margin:22px 0 0;"><button type="button" id="cp-save" class="btn primary" onclick="cpSave()" style="font:inherit;font-size:15px;font-weight:700;padding:13px 20px;border-radius:12px;border:0;background:#24365e;color:#fff;cursor:pointer;">{"Update my moment" if done else "Save my moment"}</button></div>
<p class="cp-ok" id="cp-ok" style="{"" if done else "display:none;"}">Saved. Monday's post will be about this moment.</p>
{"" if done else '<p style="margin:18px 0 0;"><button type="button" class="cp-skip" onclick="cpSkip()">No moment this week: skip it</button></p>'}
<script>
(function () {{
  var T = {_json.dumps(token)};
  var grid = document.getElementById("cp-grid"), err = document.getElementById("cp-err");
  function shrink(file) {{
    return new Promise(function (res, rej) {{
      var img = new Image(), url = URL.createObjectURL(file);
      img.onload = function () {{
        var s = Math.min(1, 1600 / Math.max(img.width, img.height));
        var c = document.createElement("canvas"); c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url);
        res(c.toDataURL("image/jpeg", 0.85));
      }};
      img.onerror = function () {{ rej(new Error("That file isn't a photo we can read.")); }};
      img.src = url;
    }});
  }}
  document.getElementById("cp-file").addEventListener("change", async function (e) {{
    err.textContent = "";
    var files = Array.prototype.slice.call(e.target.files || []);
    for (var i = 0; i < files.length; i++) {{
      try {{
        var data = await shrink(files[i]);
        var r = await fetch("/capture/" + T + "/photo", {{method: "POST", headers: {{"Content-Type": "application/json"}},
          body: JSON.stringify({{image_base64: data}})}});
        var d = await r.json().catch(function () {{ return {{}}; }});
        if (!r.ok) {{ err.textContent = d.detail || "That photo couldn't be added."; break; }}
        var div = document.createElement("div"); div.className = "cp-ph"; div.dataset.id = d.id;
        div.innerHTML = '<img alt="Photo" src="/capture/' + T + '/photo/' + d.id + '.jpg?w=300"><button type="button" aria-label="Remove photo" onclick="cpRemove(this)">×</button>';
        grid.appendChild(div);
      }} catch (x) {{ err.textContent = x.message || "That photo couldn't be added."; }}
    }}
    e.target.value = "";
  }});
  window.cpRemove = async function (b) {{
    var div = b.parentNode;
    await fetch("/capture/" + T + "/photo/" + div.dataset.id + "/delete", {{method: "POST"}});
    div.remove();
  }};
  window.cpSave = async function () {{
    err.textContent = "";
    var btn = document.getElementById("cp-save"); btn.disabled = true;
    var mt = document.getElementById("cp-text").value.trim(), cw = document.getElementById("cp-cw").value.trim();
    var ty = document.getElementById("cp-ty").value.trim();
    var d = {{}};
    if (mt || (!cw && !ty)) {{   // the client's words or a thank-you can be saved on their own, in a week with no moment
      var r = await fetch("/capture/" + T, {{method: "POST", headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{text: mt}})}});
      d = await r.json().catch(function () {{ return {{}}; }});
      if (!r.ok) {{ btn.disabled = false; err.textContent = d.detail || "It couldn't be saved. Try again in a minute."; return; }}
    }}
    if (cw) {{
      var rc = await fetch("/capture/" + T + "/client", {{method: "POST", headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{words: cw, who: document.getElementById("cp-who").value, ok: document.getElementById("cp-share").checked}})}});
      var dc = await rc.json().catch(function () {{ return {{}}; }});
      if (!rc.ok) {{ btn.disabled = false; err.textContent = (mt ? "Your moment is saved. The client's words aren't: " : "") + (dc.detail || "Try again in a minute."); return; }}
    }}
    if (ty) {{
      var rt = await fetch("/capture/" + T + "/thanks", {{method: "POST", headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{text: ty}})}});
      var dt = await rt.json().catch(function () {{ return {{}}; }});
      if (!rt.ok) {{ btn.disabled = false; err.textContent = ((mt || cw) ? "The rest is saved. The thank-you isn't: " : "") + (dt.detail || "Try again in a minute."); return; }}
    }}
    btn.disabled = false;
    var ok = document.getElementById("cp-ok");
    ok.style.display = "";
    if (!mt) {{ ok.textContent = cw ? "Saved. Friday's post can be built on your client's words." : "Saved. Voyce will write the thank-you on a coming Monday."; return; }}
    btn.textContent = "Update my moment";
    ok.textContent = d.photos >= 3 ? "Saved, with your photos. Monday's post will be about this moment."
      : (d.photos ? "Saved. Add a few more photos if you have them: 3 or more make the Instagram photo post."
                  : "Saved. Monday's post will be about this moment. Photos are optional, but they help.");
  }};
  window.cpSkip = async function () {{
    await fetch("/capture/" + T + "/skip", {{method: "POST"}});
    document.querySelector(".cp-skip").outerHTML = '<span style="color:#5b6270;font-size:13.5px;">Skipped. Monday\u2019s post will be about your field. See you next {capture.ask_day_name(company)}.</span>';
  }};
}})();
</script>"""
    return _approve_shell("This week's moment", inner)


# ── The free first week (2 Dec 2026): the 5 free tries as a plan ────────────────────────────────────────────────
# Decision 2 of the growth plan: the bare "5 free posts" becomes a first week with a shape: three posts, one job each
# (the creator study's trust / authority / proof week), two spare tries, and the profile ready for visitors. Same 5
# tries, no expiry. The card on Today opens Write with each job's brief filled in, and ticks a job off when a post
# made for it exists (write_history.job).
STARTER_JOBS = ("trust", "authority", "proof")
STARTER_TEXT = {
    "trust": ("Build trust", "A real moment from your work: what happened, who was there, what it taught you."),
    "authority": ("Show what you know", "Your own take on something in your field, with one example you've seen."),
    "proof": ("Prove it works", "A result you got for someone, or how you actually do the work."),
}


@app.get("/me/starter")
def my_starter(x_token: str = Header(None)):
    user = _require_user(x_token)
    info = auth_module.get_gen_info(user["id"])
    if info.get("plan") != "free":
        return {"show": False}
    made = set(j for j in db.write_history.distinct("job", {"user_id": user["id"]}) if j)
    jobs = [{"job": j, "label": STARTER_TEXT[j][0], "what": STARTER_TEXT[j][1], "done": j in made} for j in STARTER_JOBS]
    return {"show": True, "used": int(info.get("used") or 0), "limit": int(info.get("limit") or 5), "jobs": jobs}


# ── The growth plan (2 Dec 2026, growth_plan.py): the card on Today and the Friday numbers ───────────────────────
class GrowthNumbers(BaseModel):
    li_followers: str = ""
    li_viewers: str = ""
    ig_followers: str = ""
    conversations: str = ""
    source: str = ""
    best_saves: str = ""     # 6 Dec 2026: the week's best post
    best_sends: str = ""
    conv_post: str = ""      # which post or comment started a conversation


def _my_company(company_id: str, x_token: str) -> tuple[dict, dict]:
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    return user, company


@app.get("/companies/{company_id}/plan")
def get_growth_plan(company_id: str, x_token: str = Header(None)):
    import growth_plan
    user, company = _my_company(company_id, x_token)
    if not growth_plan.growth_on(company):
        return {"enabled": False}
    import monthly_review
    out = {"enabled": True, "name": company.get("name", ""), **growth_plan.plan(company, user)}
    last = monthly_review.latest(company)
    out["review"] = {"next": monthly_review.next_date(company, growth_plan._today(company)).isoformat(),
                     "last": ({"period": monthly_review._lines(last)["period"], "link": f"/review/{last['token']}"} if last else None)}
    return out


@app.get("/review/{token}")
def review_page(token: str, request: Request):
    """The monthly review, from its email: no login, like the approve and capture pages."""
    import monthly_review
    _rate_limit(f"reviewpage:{_client_ip(request)}", 30)
    r = monthly_review.by_token(token)
    if not r:
        return _approve_shell("This link isn't valid", '<p style="color:#444;line-height:1.6;">It may be from an old email. '
                              'Your plan in Voyce has every review.</p>'
                              f'<p style="margin:22px 0 0;">{_btn("Open Voyce", "/setup", primary=True)}</p>')
    return _approve_shell("Your month on LinkedIn", monthly_review.page_html(r)
                          + f'<p style="margin:24px 0 0;">{_btn("Open your plan", "/setup", primary=True)}</p>')


@app.post("/companies/{company_id}/numbers")
def save_growth_numbers(company_id: str, body: GrowthNumbers, x_token: str = Header(None)):
    import growth_plan
    user, company = _my_company(company_id, x_token)
    _rate_limit(f"numbers:{user['id']}", 20, 3600)
    doc = growth_plan.save_numbers(company, {"li_followers": body.li_followers, "li_viewers": body.li_viewers,
                                             "ig_followers": body.ig_followers, "conversations": body.conversations,
                                             "from": body.source, "best_saves": body.best_saves,
                                             "best_sends": body.best_sends, "conv_post": body.conv_post})
    return {"ok": True, "week": doc["week"]}


# ── The brand kit, set by the person (2 Dec 2026, brand_kit.py) ───────────────────────────────────────────────
class BrandKitIn(BaseModel):
    accent: str = ""
    paper: str = "warm"
    font: str = ""
    site: str = ""
    logo_b64: str = ""
    remove_logo: bool = False
    replace: bool = False   # they confirmed replacing colours the team set by hand
    reset: bool = False     # back to Voyce's own colours


@app.get("/companies/{company_id}/brand-kit")
def get_brand_kit(company_id: str, x_token: str = Header(None)):
    import brand_kit
    _, company = _my_company(company_id, x_token)
    return brand_kit.current(company)


@app.post("/companies/{company_id}/brand-kit/preview")
def preview_brand_kit(company_id: str, body: BrandKitIn, x_token: str = Header(None)):
    import brand_kit
    user, company = _my_company(company_id, x_token)
    _rate_limit(f"brandkit-preview:{user['id']}", 60)
    try:
        kit = brand_kit.build(company, body.accent, body.paper, body.font, body.site, body.logo_b64, body.remove_logo)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return Response(brand_kit.preview_png(company, kit), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/companies/{company_id}/brand-kit")
def save_brand_kit(company_id: str, body: BrandKitIn, x_token: str = Header(None)):
    import brand_kit
    user, company = _my_company(company_id, x_token)
    _rate_limit(f"brandkit-save:{user['id']}", 20)
    if brand_kit.current(company)["hand_set"] and not body.replace:
        raise HTTPException(status_code=409, detail="The Voyce team set up your current colours by hand. "
                                                    "Saving replaces them: tick the box to go ahead.")
    if body.reset:
        brand_kit.reset(company)
    else:
        try:
            brand_kit.save(company, brand_kit.build(company, body.accent, body.paper, body.font, body.site,
                                                    body.logo_b64, body.remove_logo))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    analytics.capture(user["id"], "brand_kit_saved", {"reset": body.reset, "font": body.font})
    return brand_kit.current(get_company(company_id) or {})


# ── The profile kit (2 Dec 2026, profile_kit.py): LinkedIn and Instagram profile copy, for growth_pilot profiles ──
class KitTick(BaseModel):
    item: str
    done: bool = True


@app.get("/companies/{company_id}/profile-kit")
def get_profile_kit(company_id: str, x_token: str = Header(None)):
    import profile_kit
    _, company = _my_company(company_id, x_token)
    return profile_kit.get(company) or {"kit": None, "ticks": {}}


@app.post("/companies/{company_id}/profile-kit")
def make_profile_kit(company_id: str, x_token: str = Header(None)):
    import profile_kit
    user, company = _my_company(company_id, x_token)
    import growth_plan
    if not growth_plan.growth_on(company):
        raise HTTPException(status_code=403, detail="The profile kit is for a person's own profile.")
    if not growth_plan.owner_paying(company):
        raise HTTPException(status_code=403, detail="The profile kit comes with Pro.")
    _rate_limit(f"profile-kit:{user['id']}", 5, 86400)   # one Claude call each
    try:
        return profile_kit.make(company)
    except Exception:
        logging.exception("profile kit failed")
        raise HTTPException(status_code=500, detail="It couldn't be written just now. Try again in a minute.")


@app.get("/companies/{company_id}/profile-kit/banner.png")
def profile_kit_banner(company_id: str, x_token: str = Header(None)):
    """The kit's banner text as a ready-to-upload LinkedIn banner (1584 x 396), in their own look."""
    import profile_kit
    _, company = _my_company(company_id, x_token)
    doc = profile_kit.get(company) or {}
    if not ((doc.get("kit") or {}).get("banner") or {}).get("line"):
        raise HTTPException(status_code=404, detail="Write your profile kit first.")
    return Response(profile_kit.banner_png(company, doc["kit"]), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/companies/{company_id}/profile-kit/tick")
def tick_profile_kit(company_id: str, body: KitTick, x_token: str = Header(None)):
    import profile_kit
    _, company = _my_company(company_id, x_token)
    try:
        return profile_kit.tick(company, body.item, body.done)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class SchedulePlanRequest(BaseModel):
    date: str          # "YYYY-MM-DD"
    post_type: str = ""  # a rotation type, "__carousel__", "__video__" (DIY day), or "" to clear back to auto


@app.patch("/companies/{company_id}/schedule")
def set_schedule(company_id: str, request: SchedulePlanRequest, x_token: str = Header(None)):
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", request.date or ""):
        raise HTTPException(status_code=400, detail="Bad date")
    set_scheduled_type(company_id, request.date, (request.post_type or "").strip())
    return {"ok": True}


@app.get("/companies/log")
def post_log(x_token: str = Header(None)):
    user = _require_user(x_token)
    user_company_ids = [c["id"] for c in list_companies(user["id"])]
    return _with_outcomes(get_post_log(user_company_ids))


def _with_outcomes(log: list) -> list:
    """A row written as "Waiting for approval" shows what became of the post. Rows
    from before approvals updated their own row: an approved one already has its
    "Posted" twin, so it's dropped; an unapproved one past 48 hours expired."""
    from autonomous import PENDING_TTL_HOURS
    ids = [e["pending_id"] for e in log if e.get("status") == "pending_approval" and e.get("pending_id")]
    states = {}
    if ids:
        try:
            states = {p["id"]: (p.get("status"), bool(p.get("kept")))
                      for p in db.pending_posts.find({"id": {"$in": ids}}, {"id": 1, "status": 1, "kept": 1})}
        except Exception:
            logging.exception("[Log] could not read pending posts")
    cutoff = (datetime.now() - timedelta(hours=PENDING_TTL_HOURS)).isoformat()
    out = []
    for e in log:
        if e.get("status") == "pending_approval":
            st, kept = states.get(e.get("pending_id"), (None, False))
            if st == "approved":
                continue
            if st in ("expired", "discarded", "superseded"):
                e = {**e, "status": st}
            elif st == "held" or (st == "pending" and kept):
                pass   # edited or brought back: still waiting, however old (5 Dec 2026)
            elif (e.get("timestamp") or "") < cutoff:
                e = {**e, "status": "expired"}
        out.append(e)
    return out


@app.get("/analytics")
def get_analytics(x_token: str = Header(None)):
    user = _require_user(x_token)
    user_company_ids = [c["id"] for c in list_companies(user["id"])]
    log = get_post_log(user_company_ids)
    # Every published post, so "Published" is a real count (it was capped at 14);
    # the per-post chart takes the latest 14 itself.
    return [e for e in log if e.get("status") == "posted"][:500]


@app.post("/analytics/refresh")
def refresh_analytics(x_token: str = Header(None)):
    user = _require_user(x_token)
    companies = list_companies(user["id"])
    user_company_ids = [c["id"] for c in companies]
    conns = {c["id"]: li.connection_for(c, user["id"]) for c in companies}
    log = get_post_log(user_company_ids)
    # Update each entry in place — never rewrite the collection. Only this
    # user's posted entries are even fetched, and each engagement result lands
    # via a targeted update keyed on (company_id, post_urn).
    for entry in log:
        if entry.get("status") != "posted":
            continue
        urn = entry.get("post_urn", "")
        if not urn:
            continue
        engagement = li.get_post_engagement(conns.get(entry.get("company_id", ""), user["id"]), urn)
        if engagement:
            entry["engagement"] = engagement
            update_post_engagement(entry.get("company_id", ""), urn, engagement)
    posts = [e for e in log if e.get("status") == "posted"]
    return posts[:14]   # newest-first, same as /analytics


@app.post("/post/linkedin/carousel")
async def post_linkedin_carousel(
    file: UploadFile = File(...),
    text: str = Form(...),
    dry_run: bool = Form(False),
    profile_id: str = Form(""),
    x_token: str = Header(None),
):
    user = _require_user(x_token)
    conn = _conn_for(user, profile_id)
    if not li.is_connected(conn):
        raise HTTPException(status_code=401, detail="LinkedIn not connected.")
    pdf_bytes = await file.read()
    if dry_run:
        print(f"\n[DRY RUN] Would post carousel to LinkedIn:\n{text}\n")
        return {"status": "dry_run", "preview": text}
    try:
        result = li.upload_and_post_carousel(conn, pdf_bytes, text, mentions=_tags_for(user, profile_id))
        partner_panel.log(user, "posted", "Carousel: " + text[:120])
        return result
    except li.DeliveryUnknown as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        logging.exception("LinkedIn carousel post failed")
        raise HTTPException(status_code=502, detail="Failed to post the carousel to LinkedIn. Please reconnect LinkedIn and try again.")


@app.post("/post/linkedin/image")
async def post_linkedin_image(
    file: UploadFile = File(...),
    alt_text: str = Form(""),
    text: str = Form(...),
    dry_run: bool = Form(False),
    profile_id: str = Form(""),
    x_token: str = Header(None),
):
    user = _require_user(x_token)
    conn = _conn_for(user, profile_id)
    if not li.is_connected(conn):
        raise HTTPException(status_code=401, detail="LinkedIn not connected.")
    image_bytes = await file.read()
    if dry_run:
        print(f"\n[DRY RUN] Would post image to LinkedIn:\n{text}\n")
        return {"status": "dry_run", "preview": text}
    try:
        result = li.upload_and_post_image(conn, image_bytes, text, alt_text=alt_text[:300], mentions=_tags_for(user, profile_id))
        partner_panel.log(user, "posted", "Image post: " + text[:120])
        return result
    except li.DeliveryUnknown as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        logging.exception("LinkedIn image post failed")
        raise HTTPException(status_code=502, detail="Failed to post the image to LinkedIn. Please reconnect LinkedIn and try again.")


@app.post("/companies/{company_id}/upload-linkedin")
async def upload_linkedin_data(company_id: str, file: UploadFile = File(...), x_token: str = Header(None)):
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")

    filename = file.filename or ""
    if not (filename.lower().endswith(".pdf") or filename.lower().endswith(".zip")):
        raise HTTPException(status_code=400, detail="Upload a LinkedIn profile PDF or data export ZIP")

    cap_key = _daily_cap(user, "profile_ai")   # each upload is a paid Claude reading
    file_bytes = await file.read()
    try:
        result = parse_linkedin_upload(filename, file_bytes)
    except ValueError as e:
        _refund_allowance(cap_key)
        raise HTTPException(status_code=422, detail=str(e))
    except Exception:
        _refund_allowance(cap_key)
        logging.exception("LinkedIn data parse failed")
        raise HTTPException(status_code=422, detail="Could not read that file. Try a LinkedIn profile PDF or the data-export ZIP, or paste your posts instead.")

    save_linkedin_data(company_id, result)
    return {
        "status": "ok",
        "type": result["type"],
        "posts_found": result.get("posts_found", 0),
        "analysis": result.get("analysis", {}),
        "facts": result["type"] == "pdf",
    }


@app.post("/companies/{company_id}/upload-post-screenshots")
async def upload_post_screenshots(company_id: str, files: list[UploadFile] = File(...),
                                  x_token: str = Header(None)):
    """Learn a voice from screenshots of LinkedIn posts (yours or a prospect's)."""
    user = _require_user(x_token)
    company = get_company(company_id)
    if not company or company.get("user_id") != user["id"]:
        raise HTTPException(status_code=404, detail="Not found")
    _daily_cap(user, "profile_ai")   # up to 8 images through Gemini vision, then Claude

    images = []
    for f in files[:8]:  # cap: 8 screenshots is plenty for a voice
        if not (f.content_type or "").startswith("image/"):
            raise HTTPException(status_code=400, detail="Upload image screenshots (PNG or JPG)")
        data = await f.read()
        if len(data) > 8 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Each screenshot must be under 8 MB")
        images.append(data)
    if not images:
        raise HTTPException(status_code=400, detail="No screenshots received")

    try:
        result = parse_post_screenshots(images)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception:
        logging.exception("screenshot parse failed")
        raise HTTPException(status_code=422, detail="Couldn't read those screenshots. Try clearer full-post images, or paste the text instead.")
    if not result.get("top_posts"):
        raise HTTPException(status_code=422, detail="Couldn't read post text from those screenshots. Try clearer full-post screenshots, or paste the text instead.")

    save_linkedin_data(company_id, result)
    return {
        "status": "ok",
        "type": "screenshots",
        "posts_found": result["posts_found"],
        "analysis": result.get("analysis", {}),
    }
