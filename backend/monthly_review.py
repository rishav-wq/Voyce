"""The monthly review (2 Dec 2026, growth plan phase 3): every 4 weeks from the plan's start, one email and a page
that lead with what LinkedIn brought the person, then their numbers, then what went out, and end on four decisions
for the next month: continue, adjust, test, stop.

Research (Desktop/voyce-samples/growth-audit-2026-12-01/funnel-roadmap/REPORT.md §1.3): agencies send the same
three tiers every month, business signals first ("if your monthly report leads with impressions, you're going to
get cancelled", ClientVenue), on the same date, with history kept; Supergrow's monthly review ends in the four
decisions. Voyce can't see LinkedIn's numbers yet, so the review uses what the person noted on Fridays and what Voyce
itself knows (drafts, approvals, jobs, weekly moments, client words). No AI call.

When: the first weekday after each 4-week cycle that isn't one of their posting days (Tuesday for Mon/Wed/Fri), at
10:00 their time, so it never lands on the same day as a draft email. The same profiles as the weekly capture
(capture.eligible): a person's own profile posting on a paid plan, never a partner seat.
"""
import logging
import secrets
from datetime import date, datetime, timedelta, timezone

import db

logger = logging.getLogger(__name__)
CYCLE_DAYS = 28
SEND_HOUR = 10
JOB_NAMES = {"trust": "build trust", "authority": "show what you know", "proof": "prove it works"}


def _col():
    return db._db["monthly_reviews"]


def _local_now(company: dict) -> datetime:
    import capture
    return capture._local_now(company)


def due_date(company: dict, cycle_end: date) -> date:
    """The day this cycle's review goes out: the first weekday after it that isn't a posting day."""
    import autonomous as A
    d = cycle_end + timedelta(days=1)
    for _ in range(7):
        if d.weekday() < 5 and not A.posts_on(company, d):
            return d
        d += timedelta(days=1)
    return cycle_end + timedelta(days=1)


def cycle_for(company: dict, today: date) -> tuple | None:
    """(start, end) of the last finished 4-week cycle whose review is due today, else None."""
    import growth_plan
    start = growth_plan.start_for(company)
    n = (today - start).days // CYCLE_DAYS
    for k in (n, n - 1):   # the review can fall a few days into the next cycle
        if k < 1:
            continue
        end = start + timedelta(days=CYCLE_DAYS * k - 1)
        if due_date(company, end) == today:
            return end - timedelta(days=CYCLE_DAYS - 1), end
    return None


def build(company: dict, start: date, end: date) -> dict:
    """What the review says, from Voyce's own records and the Friday numbers."""
    since, until = start.isoformat(), (end + timedelta(days=1)).isoformat()
    rows = list(db.post_log.find({"company_id": company["id"], "timestamp": {"$gte": since, "$lt": until}},
                                 {"_id": 0, "status": 1, "job": 1, "post_type": 1, "picture_format": 1, "picture_count": 1}))
    written = [r for r in rows if r.get("status") not in ("failed",)]
    posted = [r for r in rows if r.get("status") == "posted"]
    lapsed = [r for r in rows if r.get("status") in ("superseded", "expired")]
    skipped = [r for r in rows if r.get("status") in ("skipped", "discarded")]
    jobs = {j: sum(1 for r in posted if r.get("job") == j) for j in JOB_NAMES}
    photos = sum(1 for r in posted if r.get("picture_format") in ("your_photo", "work"))
    nums = list(db._db["growth_numbers"].find({"company_id": company["id"]}, {"_id": 0}).sort("week", 1))
    first = nums[0] if nums else {}
    in_month = [n for n in nums if since <= str(n.get("at") or "")[:10] < until]   # the Fridays in this cycle
    latest = nums[-1] if nums else {}
    convos = sum(int(n.get("conversations") or 0) for n in in_month)
    sources = sorted({n.get("from") for n in in_month if n.get("from") and int(n.get("conversations") or 0)})
    # the weekly asks sent in this cycle (an ask is for the week after it, so it's dated by when it was sent)
    moments = list(db._db["moments"].find({"company_id": company["id"], "asked_at": {"$gte": since, "$lt": until}},
                                          {"_id": 0, "status": 1, "photos": 1}))
    answered = sum(1 for m in moments if m.get("status") == "answered")
    clients = sum(1 for n in company.get("author_notes") or []
                  if n.get("kind") == "client" and since <= str(n.get("created_at") or "")[:10] < until)

    def delta(k):
        a, b = first.get(k), latest.get(k)
        return {"from": a, "to": b, "change": (b - a) if isinstance(a, int) and isinstance(b, int) else None}

    return {"start": since, "end": end.isoformat(), "written": len(written), "posted": len(posted), "lapsed": len(lapsed),
            "skipped": len(skipped), "jobs": jobs, "photos": photos, "conversations": convos, "sources": sources,
            "numbers": {k: delta(k) for k in ("li_followers", "li_viewers", "ig_followers")}, "numbers_count": len(nums),
            "moments_asked": len(moments), "moments_answered": answered, "client_words": clients,
            "decisions": decisions(len(written), len(posted), len(lapsed), jobs, answered, len(moments), clients, len(nums), photos)}


def decisions(written, posted, lapsed, jobs, answered, asked, clients, n_numbers, photos) -> list:
    """Continue, adjust, test, stop: one line each, from what happened."""
    best = max(jobs, key=lambda j: jobs[j]) if any(jobs.values()) else ""
    if answered >= 2:
        cont = f"Your weekly moments: you answered {answered} of {asked}, and they make your trust posts."
    elif best:
        cont = f"Posts that {JOB_NAMES[best]}: {jobs[best]} went out this month."
    else:
        cont = "The rhythm: three posts a week, each with one job."
    if written and lapsed / written >= 0.3:
        adj = (f"Approve on the day: {lapsed} of {written} drafts were replaced before you answered. "
               "The email has the post ready, and one tap sends it.")
    elif not n_numbers:
        adj = "Note your Friday numbers (2 minutes): without them this review can't show your growth."
    else:
        adj = "Answer comments the same day you post: it's when a post reaches the most people."
    if not clients:
        test = ("Ask one client for two lines you may quote. The weekly \"What happened this week?\" email has a box "
                "for them, and Friday's post is built on it.")
    elif photos < 2:
        test = "Send 3 or more photos with your weekly moment: a post with several real photos reaches the most people."
    else:
        test = "Your profile kit: put the new headline and banner up and see if profile viewers rise."
    stop = ("Letting drafts lapse: a replaced draft is a lost post." if written and lapsed / written >= 0.5
            else "Nothing to stop yet. Keep the rhythm.")
    return [("Continue", cont), ("Adjust", adj), ("Test", test), ("Stop", stop)]


def _fmt_day(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d %b").lstrip("0")


def _lines(r: dict) -> dict:
    """The review in plain sentences, for the email and the page."""
    if r["conversations"]:
        signals = (f"{r['conversations']} conversation{'s' if r['conversations'] != 1 else ''} started"
                   + (f", from {', '.join(r['sources'])}" if r["sources"] else "") + ".")
    else:
        signals = ("No conversations noted yet. That's normal in the first months: enquiries usually start in month "
                   "2 or 3, once people have seen a few of your posts.")
    nums = []
    names = {"li_followers": "LinkedIn followers", "li_viewers": "Profile viewers (7 days)", "ig_followers": "Instagram followers"}
    for k, label in names.items():
        d = r["numbers"].get(k) or {}
        if d.get("to") is None:
            continue
        ch = d.get("change")
        nums.append(f"{label}: {d['to']:,}" + (f" ({'+' if ch >= 0 else ''}{ch:,} since you started)" if ch is not None and d.get("from") is not None else ""))
    if not nums:
        nums = ["No Friday numbers yet. LinkedIn doesn't share them with Voyce, so the review shows only what you note."]
    jobs = ", ".join(f"{n} to {JOB_NAMES[j]}" for j, n in r["jobs"].items() if n)
    went = [f"{r['posted']} post{'s' if r['posted'] != 1 else ''} went out of {r['written']} written"
            + (f" ({jobs})" if jobs else "") + "."]
    if r["moments_asked"]:
        went.append(f"Weekly moments: {r['moments_answered']} of {r['moments_asked']} answered.")
    if r["client_words"]:
        went.append(f"Client words collected: {r['client_words']}.")
    return {"period": f"{_fmt_day(r['start'])} – {_fmt_day(r['end'])}", "signals": signals, "numbers": nums, "went": went}


def send(company: dict, force_today: date | None = None) -> bool:
    """Build, keep and email this cycle's review if it's due (once per cycle)."""
    import notify
    today = force_today or _local_now(company).date()
    cyc = cycle_for(company, today)
    if not cyc:
        return False
    start, end = cyc
    if _col().find_one({"company_id": company["id"], "end": end.isoformat()}, {"_id": 1}):
        return False
    r = build(company, start, end)
    token = secrets.token_urlsafe(18)
    _col().insert_one({"company_id": company["id"], "user_id": company.get("user_id", ""), "token": token, **r,
                       "sent_at": datetime.now(timezone.utc).isoformat()})
    L = _lines(r)
    first = (company.get("name") or "").split()[0] if company.get("name") else ""
    url = f"{notify.APP_URL}/review/{token}"
    paras = [f"Hi {first}," if first else "Hi,",
             f"Here's your month on LinkedIn, {L['period']}.",
             f"<b>What it brought you.</b> {L['signals']}",
             "<b>Your numbers.</b> " + " ".join(n + "." if not n.endswith(".") else n for n in L["numbers"]),
             "<b>What went out.</b> " + " ".join(L["went"]),
             "<b>Next month.</b><br>" + "<br>".join(f"<b>{k}:</b> {v}" for k, v in r["decisions"])]
    text = "\n\n".join([paras[0], paras[1], "What it brought you. " + L["signals"], "Your numbers. " + " ".join(L["numbers"]),
                        "What went out. " + " ".join(L["went"]),
                        "Next month:\n" + "\n".join(f"{k}: {v}" for k, v in r["decisions"]), f"The full review: {url}"])
    html_body = notify._layout("Your month on LinkedIn", paras, ("See the full review", url))
    return notify.send(company.get("user_id", ""), f"review:{company['id']}:{end.isoformat()}", "monthly_review",
                       f"Your month on LinkedIn ({L['period']})", text, html_body)


def sweep() -> int:
    """Hourly: profiles whose local time is 10:00 on their review day get it."""
    import capture
    sent = 0
    for c in db.companies.find({"active": True}, {"_id": 0}):
        try:
            if capture.eligible(c) and _local_now(c).hour == SEND_HOUR and send(c):
                sent += 1
        except Exception:
            logger.exception(f"[review] failed for {c.get('id')}")
    if sent:
        logger.info(f"[review] sent {sent} monthly review(s)")
    return sent


def by_token(token: str) -> dict | None:
    return _col().find_one({"token": token}, {"_id": 0}) if token else None


def latest(company: dict) -> dict | None:
    return _col().find_one({"company_id": company["id"]}, {"_id": 0}, sort=[("end", -1)])


def next_date(company: dict, today: date) -> date:
    """When the next review comes."""
    import growth_plan
    start = growth_plan.start_for(company)
    k = max(1, (today - start).days // CYCLE_DAYS + 1)
    d = due_date(company, start + timedelta(days=CYCLE_DAYS * k - 1))
    if d < today:
        d = due_date(company, start + timedelta(days=CYCLE_DAYS * (k + 1) - 1))
    return d


def page_html(r: dict) -> str:
    L = _lines(r)
    li = lambda xs: "".join(f'<li style="margin:4px 0;">{x}</li>' for x in xs)
    dec = "".join(f'<div style="padding:10px 12px;border:1px solid #eef1f6;border-radius:10px;margin:8px 0 0;background:#fbfcfe;">'
                  f'<b>{k}</b><br><span style="color:#3b4350;">{v}</span></div>' for k, v in r["decisions"])
    sec = lambda t, body: f'<p style="font-size:15px;font-weight:700;margin:22px 0 6px;">{t}</p>{body}'
    return (f'<p style="font-size:13.5px;color:#6b7280;margin:0;">{L["period"]}</p>'
            + sec("What it brought you", f'<p style="margin:0;line-height:1.6;color:#1d2027;">{L["signals"]}</p>')
            + sec("Your numbers", f'<ul style="margin:0;padding-left:18px;line-height:1.5;color:#1d2027;">{li(L["numbers"])}</ul>')
            + sec("What went out", f'<ul style="margin:0;padding-left:18px;line-height:1.5;color:#1d2027;">{li(L["went"])}</ul>')
            + sec("Next month: four decisions", dec))
