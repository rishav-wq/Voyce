"""The growth plan (2 Dec 2026, phase 2): what the person bought decides its length, the week number decides its
phase, and the card on Today shows where they are, this week's posts with their jobs, their own part, the next
milestone and their numbers. Computed from dates each time (nothing stored but the Friday numbers), the way the
posting flow is, so the card, the runner and the week strip agree.

Research: Desktop/voyce-samples/growth-audit-2026-12-01 (funnel-roadmap/REPORT.md: agencies run the same 90-day
shape: set up, get found, earn trust, start conversations; weeks 1-4 count habits, views rise in weeks 5-8,
enquiries usually start in month 2-3; visible progress keeps people going).
"""
import os
from datetime import date, datetime, timedelta, timezone

import db

# The rollout (2 Dec 2026): every person's own profile follows the plan, not only the pilots (growth_pilot=True).
# Never a partner's seat (their emails and look are the partner's) or a company page (the jobs, the weekly moment and
# the profile kit are about a person). growth_pilot=False opts one profile out; GROWTH_FOR_ALL=0 goes back to the pilots.
GROWTH_FOR_ALL = os.getenv("GROWTH_FOR_ALL", "1") != "0"
ROLLOUT_MONDAY = date(2026, 11, 30)   # a profile older than the rollout starts its plan here, not mid-way through


def growth_on(company: dict | None) -> bool:
    c = company or {}
    if c.get("partner_id") or (c.get("profile_type") or "personal") != "personal":
        return False
    if c.get("growth_pilot") is False:
        return False
    return bool(c.get("growth_pilot")) or GROWTH_FOR_ALL


def owner_paying(company: dict | None) -> bool:
    """The profile's owner is on Pro (or the team): the plan's emails go only to people paying for posting."""
    try:
        import auth
        return auth.get_gen_info((company or {}).get("user_id", "")).get("plan") in ("pro", "admin")
    except Exception:
        return False

PHASES = {
    "quarter": [("setup", "Set up", 1, 2), ("found", "Get found", 3, 6), ("trust", "Earn trust", 7, 10),
                ("talk", "Start conversations", 11, 13)],
    "month": [("setup", "Set up", 1, 1), ("found", "Get found", 2, 3), ("trust", "Earn trust", 4, 5)],
    "starter": [("setup", "Your first week", 1, 1)],
}
WEEKS = {"quarter": 13, "month": 5, "starter": 1}

# The starting point (2 Dec 2026; funnel-roadmap REPORT §3.5): follower band and how often they post now.
#   scratch (under 500, or posting rarely): set up runs its full length, connections come first (500+ is a trust signal);
#   standard (500-5,000, posting): the plan as it is;
#   established (5,000+, posting weekly): set up is a one-week profile check, getting found starts in week 2.
# Median views per post by follower band: The Shield Index, Feb 2026 (0-1k 148, 1-5k 479, 5-10k 774, 10-25k 1,216).
BANDS = {"u500": ("Under 500", 148), "500_1k": ("500 to 1,000", 148), "1k_5k": ("1,000 to 5,000", 479),
         "5k_10k": ("5,000 to 10,000", 774), "10k": ("10,000 or more", 1216)}
FREQS = {"rarely": "Rarely or never", "monthly": "About once a month", "weekly": "Every week"}


def segment_for(company: dict | None) -> str:
    c = company or {}
    band, freq = c.get("start_band") or "", c.get("start_freq") or ""
    if band == "u500" or freq == "rarely":
        return "scratch"
    if band in ("5k_10k", "10k") and freq == "weekly":
        return "established"
    return "standard"


def phases_for(length: str, company: dict | None = None) -> list:
    """The plan's phases, fitted to where they start: an established account sets up in one week."""
    seg = segment_for(company)
    if length == "quarter" and seg == "established":
        return [("setup", "Set up", 1, 1), ("found", "Get found", 2, 6), ("trust", "Earn trust", 7, 10),
                ("talk", "Start conversations", 11, 13)]
    if length == "month" and seg == "scratch":   # a new account gets the full two weeks of set-up on a pass too
        return [("setup", "Set up", 1, 2), ("found", "Get found", 3, 4), ("trust", "Earn trust", 5, 5)]
    return PHASES[length]

# Getting seen (6 Dec 2026, linkedin-audit-2026-12-06): for accounts under ~5k the biggest lever is the person's own
# commenting and connecting. LinkedIn recommends a post to strangers only after someone outside the network engages
# with it (Profile Relevance, LinkedIn Engineering 9 Nov 2026), and the founders who grew from small accounts commented
# daily and sent 75-100 requests a week. Rishav's call: these are SUGGESTIONS, never ticked tasks, and they don't count
# toward progress. LinkedIn shows AI-written comments less (CPO Hari Srinivasan, 15 Nov 2026), hence "your own words".
COMMENT_TIP = ("Comment on posts by 10 to 20 people you'd like as clients, about 3 times a week each, in your own "
               "words (about 10 minutes a day). It helps your posts reach them; LinkedIn shows AI-written comments less.")
CONNECT_TIP = ("Send about 10 connection requests a weekday to people you'd like as clients. Once they accept, your "
               "posts show in their feed.")
CONNECT_TIP_SMALL = ("Send about 10 connection requests a weekday to people in your field, until you reach 500. Once they "
                     "accept, your posts show in their feed.")
TIPS = [COMMENT_TIP, CONNECT_TIP]

PHASE_TEXT = {
    "setup": {
        "linkedin": "Posts that say who you help and why you do this work.",
        "instagram": "Your first share post and photo post.",
        "you": ["Answer the weekly \"What happened this week?\" email (2 minutes)",
                "Add 10 or more real photos of you at work (Your material, Photos of you)",
                "Make your LinkedIn headline say who you help, not just your job title"],
        "milestone": "Three posts out and your profile ready for visitors",
    },
    "found": {
        "linkedin": "Two posts a week that reach new people, one that builds trust.",
        "instagram": "A post people share, a photo post and a short reel each week.",
        "you": ["Reply to every comment on your posts, the same day",
                "Add Friday's numbers, with your best post's saves and sends (2 minutes)",
                "Film one 20-30 second reel a week, if you use Instagram"],
        "milestone": "More profile viewers on your Friday numbers than in week 1",
    },
    "trust": {
        "linkedin": "Client stories and how you work, from your notes and your weekly moments.",
        "instagram": "Photo posts of real moments, a framework people save.",
        "you": ["Ask one client for two lines you may quote",
                "Keep sending your weekly moment, with photos",
                "Reply to every comment on your posts, the same day"],
        "milestone": "Your first conversation that started from a post",
    },
    "talk": {
        "linkedin": "A client story with one soft line on how to work with you, once a week.",
        "instagram": "The week's free offer, if you set one; photo posts; a reel.",
        "you": ["Reply to everyone who comments, the same day",
                "Message people who engaged with 3 or more posts",
                "Note every enquiry in your Friday numbers"],
        "milestone": "Calls booked from LinkedIn or Instagram",
    },
}
EXPECT = ("Weeks 1-4 build the habit. Views usually rise in weeks 5-8, and enquiries usually start in month 2 or 3. "
          "A typical post from an account with 1,000-5,000 followers gets about 480 views.")
def phase_text(key: str, company: dict | None = None) -> dict:
    """The phase's text, fitted to the starting point."""
    t = dict(PHASE_TEXT[key])
    t["tips"] = list(TIPS)
    seg = segment_for(company)
    # connections first only for an account that is really small (a big one that posts rarely needs posts, not reach)
    if (company or {}).get("start_band") == "u500" and key in ("setup", "found"):
        t["tips"] = [CONNECT_TIP_SMALL, COMMENT_TIP]
    if key == "setup" and (company or {}).get("start_band") == "u500":
        t["milestone"] = "500 connections, three posts out, and your profile ready for visitors"
    elif key == "setup" and seg == "established":
        t["milestone"] = "Your profile checked against your posts, in week 1"
    return t


def expect_for(company: dict | None) -> str:
    """What's normal, with the benchmark for their own follower band when they gave it."""
    band = (company or {}).get("start_band") or ""
    if band in BANDS:
        label, views = BANDS[band]
        size = "under 1,000" if band in ("u500", "500_1k") else label.lower().replace(" or more", "+")
        return ("Weeks 1-4 build the habit. Views usually rise in weeks 5-8, and enquiries usually start in month 2 or 3. "
                f"For an account with {size} followers, a typical post gets about {views:,} views (The Shield Index, 2026).")
    return EXPECT


STATUS = {"delivery_unknown": "Check LinkedIn", "posted": "Posted", "pending_approval": "Waiting for you", "superseded": "Replaced unanswered",
          "skipped": "Skipped", "failed": "Didn't run", "held": "Held for later"}


def _numbers():
    return db._db["growth_numbers"]


def _today(company: dict) -> date:
    from autonomous import _local_today
    return _local_today(company)


def _autopay_on(user_id: str) -> bool:
    """Autopay as the app sees it: the subscription records (payments.autopay_info), not a field on the user
    (2 Dec 2026: Sujata pays by autopay and her user has no autopay field)."""
    if not user_id:
        return False
    try:
        import payments
        return bool((payments.autopay_info(user_id) or {}).get("on"))
    except Exception:
        return False


def length_for(user: dict | None) -> str:
    """What they bought: free = starter, autopay = quarter (renewing), a pass of 45+ days left = quarter, else month."""
    u = user or {}
    if u.get("plan") != "pro":
        return "starter"
    if u.get("autopay") or _autopay_on(u.get("id", "")):
        return "quarter"
    try:
        left = (datetime.fromisoformat(str(u.get("plan_expires_at"))[:19]) - datetime.now()).days
    except Exception:
        left = 30
    return "quarter" if left >= 45 else "month"


def start_for(company: dict) -> date:
    """The plan's first Monday: growth_start when set (the Monday daily posting was switched on), else the
    profile's creation week, and never before the rollout."""
    if company.get("growth_start"):
        raw = str(company["growth_start"])[:10]
    else:
        raw = str(company.get("created_at") or "")[:10]
    try:
        d = date.fromisoformat(raw)
    except ValueError:
        d = date.today()
    d = d - timedelta(days=d.weekday())
    return d if company.get("growth_start") else max(d, ROLLOUT_MONDAY)


def week_number(company: dict, length: str, today: date) -> tuple:
    """(week n, of N, round): an ongoing plan starts a new round of 13 weeks."""
    n = (today - start_for(company)).days // 7 + 1
    total = WEEKS[length]
    rnd = 1
    if length == "quarter" and n > total:
        rnd = (n - 1) // total + 1
        n = (n - 1) % total + 1
    return max(1, min(n, total)), total, rnd


def phase_for(length: str, n: int, company: dict | None = None) -> dict:
    for key, label, a, b in phases_for(length, company):
        if a <= n <= b:
            return {"key": key, "label": label, "from": a, "to": b}
    key, label, a, b = phases_for(length, company)[-1]
    return {"key": key, "label": label, "from": a, "to": b}


def _this_week(company: dict, today: date) -> list:
    """Each posting day this week: the job, the type (planned or what happened), its status, and Instagram's job."""
    import autonomous as A
    monday = today - timedelta(days=today.weekday())
    rot = A.rotation_for(company)
    try:
        import instagram_version as IV
        ig_on = IV.settings(company)["enabled"]
    except Exception:
        IV, ig_on = None, False
    rows = list(db.post_log.find({"company_id": company["id"]}, {"_id": 0, "timestamp": 1, "status": 1, "post_type": 1,
                                                                   "job": 1}).sort("timestamp", -1).limit(30))
    out = []
    first = {"posted": 0, "pending_approval": 1}   # what went out, then what's waiting, then the newest of the rest
    for i in range(7):
        d = monday + timedelta(days=i)
        day_rows = [r for r in rows if str(r.get("timestamp", ""))[:10] == d.isoformat()]
        if not A.posts_on(company, d):
            went = next((r for r in day_rows if r.get("status") == "posted"), None)
            if went:   # posted on a day outside the plan: it still counts this week
                out.append({"date": d.isoformat(), "day": d.strftime("%a %d %b"), "job": "", "job_label": "Extra post",
                            "type": went.get("post_type") or "", "status": STATUS["posted"], "instagram": ""})
            continue
        job = A.job_for_day(company, d)
        planned = A.type_for_job(company, job, d, rot) if job else ""
        logged = min(day_rows, key=lambda r: first.get(r.get("status"), 2)) if day_rows else None
        if logged:
            status, label = STATUS.get(logged.get("status"), "Written"), logged.get("post_type") or ""
        else:
            status = "Today" if d == today else ("Planned" if d > today else "No post")
            label = A.POST_TYPE_LABELS.get(planned, planned) if planned else ""
        ig = ""
        if ig_on and IV:
            role = IV.role_for(company, d)
            ig = IV.ROLES[role][0] if role else ""
        out.append({"date": d.isoformat(), "day": d.strftime("%a %d %b"), "job": job,
                    "job_label": A.JOB_LABELS.get(job, ""), "type": label, "status": status, "instagram": ig})
    return out


def _capture_state(company: dict, today: date) -> dict:
    try:
        import capture
        y, w, _ = today.isocalendar()
        doc = capture._col().find_one({"company_id": company["id"], "week": f"{y}-W{w:02d}"}, {"_id": 0})
        nxt = None
        if not doc:   # the weekend ask is for next week
            nxt = capture._col().find_one({"company_id": company["id"], "status": {"$in": ["asked", "answered"]},
                                           "week": {"$gt": f"{y}-W{w:02d}"}}, {"_id": 0}, sort=[("week", 1)])
        d = doc or nxt
        if not d:
            return {"status": "none", "text": f"Next question: {capture.ask_day_name(company)}, 10:00. One moment "
                                              "from your week, and photos."}
        if d["status"] == "answered":
            return {"status": "answered", "text": f"This week's moment is saved, with {d.get('photos', 0)} photo(s).",
                    "link": f"/capture/{d['token']}"}
        if d["status"] == "skipped":
            return {"status": "skipped", "text": "You skipped this week's moment. Monday's post is about your field."}
        return {"status": "asked", "text": "This week's question is waiting: add one moment and a few photos.",
                "link": f"/capture/{d['token']}"}
    except Exception:
        return {"status": "none", "text": ""}


def numbers(company: dict) -> dict:
    docs = list(_numbers().find({"company_id": company["id"]}, {"_id": 0}).sort("week", 1))
    return {"first": docs[0] if docs else None, "latest": docs[-1] if docs else None, "count": len(docs)}


def _weeks(company: dict, first: date, total: int, n: int) -> list:
    """Each week of this round, for the roadmap: its Monday, the posts that went out, and the posting days planned."""
    import autonomous as A
    end = first + timedelta(weeks=total)
    try:
        rows = list(db.post_log.find({"company_id": company["id"], "status": "posted",
                                      "timestamp": {"$gte": first.isoformat(), "$lt": end.isoformat()}},
                                     {"_id": 0, "timestamp": 1}))
    except Exception:
        rows = []
    went: dict = {}
    for r in rows:
        try:
            d = date.fromisoformat(str(r.get("timestamp", ""))[:10])
        except ValueError:
            continue
        i = (d - first).days // 7 + 1
        went[i] = went.get(i, 0) + 1
    out = []
    for i in range(1, total + 1):
        mon = first + timedelta(weeks=i - 1)
        try:
            planned = sum(1 for k in range(7) if A.posts_on(company, mon + timedelta(days=k)))
        except Exception:
            planned = 3
        out.append({"n": i, "start": mon.isoformat(), "posted": went.get(i, 0), "planned": planned,
                    "state": "done" if i < n else ("now" if i == n else "next")})
    return out


def _outcome(key: str, company: dict, first: date, start: int, end: int, weeks: list) -> dict:
    """What a finished phase really came to: {"met": True or False, "result": one plain line}. A milestone used to say
    "Done" as soon as its last Sunday passed, even with nothing posted (31 Dec 2026). Only what Voyce can see counts:
    the posts that went out, and the numbers the person added on Fridays."""
    if key == "setup":
        sent = sum(w["posted"] for w in weeks if start <= w["n"] <= end)
        return {"met": sent >= 3, "result": f"{sent} post{'' if sent == 1 else 's'} went out" if sent else "Nothing was posted"}
    y, w, _ = first.isocalendar()
    docs = list(_numbers().find({"company_id": company["id"], "week": {"$gte": f"{y}-W{w:02d}"}}, {"_id": 0}).sort("week", 1))
    if key == "found":
        seen = [d["li_viewers"] for d in docs if d.get("li_viewers") is not None]
        if len(seen) < 2:
            return {"met": False, "result": "Not measured: needs two Fridays' numbers"}
        return {"met": seen[-1] > seen[0], "result": f"Profile viewers: {seen[0]:,} to {seen[-1]:,}"}
    talks = sum(d.get("conversations") or 0 for d in docs)
    return {"met": talks > 0, "result": f"{talks:,} conversation{'' if talks == 1 else 's'} noted" if talks else "No conversations noted yet"}


def plan(company: dict, user: dict | None) -> dict:
    today = _today(company)
    length = length_for(user)
    n, total, rnd = week_number(company, length, today)
    ph = phase_for(length, n, company)
    first = start_for(company) + timedelta(weeks=total * (rnd - 1))   # this round's week 1
    phases = [{"key": k, "label": l, "weeks": f"{a}" if a == b else f"{a}-{b}", "from": a, "to": b,
               "state": "done" if b < n else ("now" if a <= n <= b else "next"),
               "milestone": phase_text(k, company).get("milestone", ""),
               "ends": (first + timedelta(days=7 * b - 1)).isoformat()} for k, l, a, b in phases_for(length, company)]
    weeks = _weeks(company, first, total, n)
    for p in phases:
        if p["state"] == "done":
            p.update(_outcome(p["key"], company, first, p["from"], p["to"], weeks))
    y, w, _ = today.isocalendar()
    nums = numbers(company)
    asked_numbers = today.weekday() >= 4 and not _numbers().find_one({"company_id": company["id"],
                                                                      "week": f"{y}-W{w:02d}"}, {"_id": 1})
    return {"length": length, "week": n, "of": total, "round": rnd, "phase": ph, "phases": phases,
            "text": phase_text(ph["key"], company), "this_week": _this_week(company, today),
            "capture": _capture_state(company, today), "expect": expect_for(company), "numbers": nums,
            "start": {"band": company.get("start_band") or "", "freq": company.get("start_freq") or "",
                      "segment": segment_for(company)},
            "offer": {"line": company.get("offer_line") or "", "link": company.get("offer_link") or "",
                      "from_week": 3, "on": n >= 3 or rnd > 1},
            "ask_numbers": asked_numbers, "instagram": bool(company.get("ig_enabled")),
            # the roadmap (2 Dec 2026): every week's posts, and the weeks a monthly review lands in (every 28 days)
            "first": first.isoformat(), "weeks": weeks,
            "review_weeks": [w for w in range(5, total + 1, 4)]}


def save_numbers(company: dict, data: dict) -> dict:
    """The Friday check-in: what only the person can see (LinkedIn and Instagram don't share it with Voyce yet)."""
    today = _today(company)
    y, w, _ = today.isocalendar()

    def num(k):
        try:
            v = int(str(data.get(k, "")).replace(",", "").strip() or -1)
        except ValueError:
            v = -1
        return v if 0 <= v <= 10_000_000 else None

    doc = {"company_id": company["id"], "week": f"{y}-W{w:02d}", "li_followers": num("li_followers"),
           "li_viewers": num("li_viewers"), "ig_followers": num("ig_followers"), "conversations": num("conversations"),
           "from": str(data.get("from") or "")[:80], "at": datetime.now(timezone.utc).isoformat(),
           # 6 Dec 2026: saves and sends now drive reach more than likes and comments (LinkedIn shows them per post
           # since 3 Nov 2026), and the post a conversation came from is the first measure of business from posts
           "best_saves": num("best_saves"), "best_sends": num("best_sends"),
           "conv_post": " ".join(str(data.get("conv_post") or "").split())[:160]}
    _numbers().update_one({"company_id": company["id"], "week": doc["week"]}, {"$set": doc}, upsert=True)
    return doc
