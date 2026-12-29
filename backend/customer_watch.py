"""Customers who stop answering their drafts (28 Dec 2026, churn audit): one email to the team at 09:10 IST, only on a
day when something is due.

Why: Voyce paused Thahseen on 30 Nov 2026 after five unanswered drafts and told only Thahseen. Nobody wrote again until
17 December, 17 paid days later, and Thahseen didn't renew. People answer a draft within about four hours or not at
all, so two in a row with no answer is already the signal.

When: at 2 unanswered drafts, at 4 (the next one pauses them), when Voyce pauses them, and every 7 days while a paying
customer stays paused. On Mondays the same email carries last week's results for every customer (post_results).
Never sent to a customer, and nothing is sent for the team: it has the message to send, the team sends it.

Not covered: partner seats (the partner follows them up and has its own reminders) and the team's own profiles.
"""
import html
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
ALERT_AT = (2, 4)
ANSWER_HOURS = 12          # a draft younger than this may still be answered
REMIND_PAUSED_DAYS = 7


def _day(iso: str) -> date | None:
    try:
        return datetime.fromisoformat(str(iso)[:19]).date()
    except ValueError:
        return None


def say(d: date | None) -> str:
    return f"{d.day} {d.strftime('%B')}" if d else ""


def _plan(company: dict) -> str:
    try:
        import auth
        return auth.get_gen_info(company.get("user_id", "")).get("plan") or "free"
    except Exception:
        return ""


def unanswered(company: dict, now: datetime | None = None) -> list:
    """The drafts in a row with no answer, newest first, one per day (a day's redrafts are one ask). It ends at the
    last one they approved, skipped, edited or kept, and at the last time daily posting was switched on."""
    now = now or datetime.now()
    q: dict = {"company_id": company["id"]}
    if company.get("resumed_at"):
        q["created_at"] = {"$gte": str(company["resumed_at"])}
    out, days = [], set()
    for p in db.pending_posts.find(q, {"_id": 0, "id": 1, "status": 1, "created_at": 1, "post_type": 1, "post_text": 1,
                                       "edited": 1, "kept": 1}).sort("created_at", -1).limit(40):
        st, made = p.get("status"), str(p.get("created_at") or "")
        if st == "pending" and not p.get("edited") and not p.get("kept"):
            try:
                if now - datetime.fromisoformat(made[:19]) < timedelta(hours=ANSWER_HOURS):
                    continue
            except ValueError:
                continue
        elif st not in ("superseded", "expired") or p.get("edited"):
            break
        if made[:10] not in days:
            days.add(made[:10])
            out.append(p)
    return out


def last_answer(company: dict) -> date | None:
    """The last draft they approved, skipped or edited."""
    p = db.pending_posts.find_one({"company_id": company["id"], "$or": [{"status": {"$in": ["approved", "discarded"]}},
                                                                        {"edited": True}]},
                                  {"_id": 0, "approved_at": 1, "edited_at": 1, "created_at": 1}, sort=[("created_at", -1)])
    return _day((p or {}).get("approved_at") or (p or {}).get("edited_at") or (p or {}).get("created_at") or "")


def left(company: dict) -> bool:
    """The team marked them lost in Sales after Voyce paused them: they've gone, there is nothing to chase."""
    name = (company.get("name") or "").strip()
    if not name:
        return False
    return db._db["sales_leads"].find_one({"name": name, "stage": "lost",
                                           "updated_at": {"$gte": str(company.get("paused_at") or "")[:10]}}, {"_id": 1}) is not None


def due(company: dict, now: datetime | None = None) -> dict | None:
    """What the team should hear about this profile today, with the keys that stop it being said twice, or None."""
    from notify import _already_sent
    now = now or datetime.now()
    cid = company["id"]
    if company.get("partner_id"):
        return None
    if not company.get("active"):
        if company.get("paused_reason") != "unanswered":
            return None
        since = _day(company.get("paused_at") or "")
        week = (now.date() - since).days // REMIND_PAUSED_DAYS if since else 0
        key = f"quiet:{cid}:paused:{since}:{week}"
        if _already_sent(key) or _plan(company) != "pro" or left(company):
            return None
        return {"kind": "paused", "company": company, "drafts": [], "since": since, "keys": [key]}
    if not company.get("approval_mode"):   # posts by itself: no answer is expected
        return None
    drafts = unanswered(company, now)
    if len(drafts) < ALERT_AT[0] or _plan(company) == "admin":
        return None
    first = drafts[-1]["id"]
    reached = [n for n in ALERT_AT if len(drafts) >= n]
    if _already_sent(f"quiet:{cid}:{first}:{reached[-1]}"):
        return None
    return {"kind": "quiet", "company": company, "drafts": drafts, "since": None,
            "keys": [f"quiet:{cid}:{first}:{n}" for n in reached]}


# ── The email ────────────────────────────────────────────────────────────────────────────────────────────────────
def _on_linkedin(company: dict, since: date | None) -> str:
    """What they've posted since their last answer that wasn't a Voyce draft (their own, or made on the Write page):
    a customer who still posts needs a different message from one who has stopped."""
    import post_results as R
    if not since or not company.get("linkedin_url"):
        return ""
    posts = R.fetch(company["linkedin_url"])
    if posts is None:
        return ""
    log = list(db.post_log.find({"company_id": company["id"], "status": "posted"}, {"_id": 0, "post_urn": 1}))
    tz = R._tz(company)
    own = [p for p in R.mark_voyce(posts, log) if not p["voyce"]
           and datetime.fromisoformat(p["at"]).astimezone(tz).date() > since]
    if not own:
        return f"Nothing new of their own on LinkedIn since {say(since)}."
    p = own[0]
    d = datetime.fromisoformat(p["at"]).astimezone(tz).date()
    return (f"On LinkedIn since then: {R.count(len(own), 'post')} that {'was' if len(own) == 1 else 'were'}n't a Voyce draft. "
            f"The latest, on {say(d)}, has {R.count(p['reactions'], 'reaction')}: \"{R.first_line(p['text'], 70)}\"")


def message_for(item: dict, first: str) -> str:
    """The WhatsApp message to send, plain and short."""
    if item["kind"] == "paused":
        return (f"Hi {first}, Rishav here from Voyce. Your daily drafts are paused because the last few went unanswered, "
                "and I don't want you paying for posts you can't use. What was off about them? Tell me in a line and "
                "I'll fix it and restart them today.")
    n = len(item["drafts"])
    return (f"Hi {first}, Rishav here from Voyce. Your last {n} drafts went unanswered. Were they off, or was it just a "
            "busy week? Tell me what to change and I'll fix it today.")


def block(item: dict, look_up: bool = True) -> dict:
    """One customer in the email: the heading, the facts, the drafts and the message to send."""
    from autonomous import UNANSWERED_PAUSE
    import capture
    import post_results as R
    c = item["company"]
    u = db.users.find_one({"id": c.get("user_id", "")}, {"_id": 0, "plan": 1, "plan_expires_at": 1, "name": 1}) or {}
    name = c.get("name") or "A customer"
    ans = last_answer(c)
    n = len(item["drafts"])
    if item["kind"] == "paused":
        head = f"{name}: paused since {say(item['since'])}"
    else:
        head = f"{name}: {n} drafts with no answer"
    facts = [f"Last answered a draft on {say(ans)}." if ans else "Has never answered a draft."]
    ends = _day(u.get("plan_expires_at") or "")
    if ends:
        facts.append(f"Pro {'until' if ends >= datetime.now(IST).date() else 'ended on'} {say(ends)}.")
    if item["kind"] == "quiet":
        to_go = UNANSWERED_PAUSE - n
        facts.append(f"Voyce pauses their daily posts after {R.count(to_go, 'more draft')} with no answer." if to_go > 0
                     else "Voyce pauses their daily posts at the next draft.")
    elsewhere = _on_linkedin(c, ans) if look_up else ""
    if elsewhere:
        facts.append(elsewhere)
    drafts = [f"{say(_day(p['created_at']))}, {p.get('post_type') or 'post'}: \"{R.first_line(p.get('post_text') or '', 70)}\""
              for p in reversed(item["drafts"][:5])]
    return {"head": head, "name": name, "facts": facts, "drafts": drafts, "message": message_for(item, capture._first_name(c) or "there")}


def results_rows(today: date) -> list:
    """Every direct customer's week for Monday's email: the one read for their own weekly email, or read now."""
    import post_results as R
    rows = []
    for c in db.companies.find({"active": True, "partner_id": {"$in": [None, ""]}}, {"_id": 0}).sort("name", 1):
        if _plan(c) != "pro":
            continue
        w = db._db["post_results"].find_one({"company_id": c["id"], "end": {"$gte": (today - timedelta(days=4)).isoformat()}},
                                            {"_id": 0}, sort=[("end", -1)]) or R.week_for(c)
        if not w:
            rows.append({"name": c.get("name", ""), "line": "No LinkedIn address saved, so their posts can't be read."
                         if not c.get("linkedin_url") else "Their LinkedIn posts couldn't be read this week."})
            continue
        line = (f"{R.count(len(w['posts']), 'post')}, {R.count(w['reactions'], 'reaction')}, {R.count(w['comments'], 'comment')}"
                f" (week before: {R.count(w['before']['posts'], 'post')}, {R.count(w['before']['reactions'], 'reaction')})")
        by = [p for p in w["posts"] if p.get("voyce")]
        if w["posts"] and len(by) < len(w["posts"]):
            line += f". {len(by)} of the {len(w['posts'])} went out through Voyce"
        line += "." + _to_ask(c)
        rows.append({"name": c.get("name", ""), "line": line})
    return rows


def _to_ask(company: dict) -> str:
    """What the team should ask this customer for: new stories when theirs have all been told lately (Voyce then writes
    from the news alone), and a word on a brief that forbids what their own best posts do."""
    import notes
    import post_results as R
    out = ""
    had, left_over = len(company.get("author_notes") or []), len(notes.rested(company))
    if left_over < 3:
        out += (f" Ask them for new stories: {left_over or 'none'} of the {had} they gave {'is' if left_over == 1 else 'are'} "
                "still untold." if had else " They've given no stories: ask for three.")
    clash = R.brief_conflicts(company)
    if clash:
        out += f" Check the brief: it rules out {' and '.join(clash)}, which their own best posts use."
    return out


def email(blocks: list, results: list, said: list | tuple = ()) -> tuple:
    """(subject, text, html) of the team's email."""
    from notify import _layout
    if blocks:
        names = [b["name"] for b in blocks]
        subject = blocks[0]["head"] if len(blocks) == 1 else f"{len(blocks)} customers need a message: {', '.join(names)}"
    elif said:
        subject = f"{said[0]['name']} said why a draft was wrong" if len({s["name"] for s in said}) == 1 else f"{len(said)} drafts skipped, with reasons"
    else:
        subject = "Last week's LinkedIn results, by customer"
    text, paras = [], []
    for b in blocks:
        text += [b["head"].upper(), " ".join(b["facts"])]
        paras += [f"<b style=\"font-size:16px;\">{html.escape(b['head'])}</b><br>{html.escape(' '.join(b['facts']))}"]
        if b["drafts"]:
            text.append("Drafts with no answer:\n" + "\n".join(b["drafts"]))
            paras.append("Drafts with no answer:<br>" + "<br>".join(html.escape(x) for x in b["drafts"]))
        text.append("Message to send on WhatsApp:\n" + b["message"])
        paras.append("Message to send on WhatsApp:<br><span style=\"display:block;background:#f6f7f9;padding:12px 14px;"
                     f"border-radius:8px;margin-top:6px;\">{html.escape(b['message'])}</span>")
    if said:
        text.append("What customers said about their drafts:\n" + "\n".join(f"{s['name']} {s['line']}" for s in said))
        paras.append("<b style=\"font-size:16px;\">What customers said about their drafts</b><br>" + "<br>".join(
            f"<b>{html.escape(s['name'])}</b> {html.escape(s['line'])}" for s in said))
    if results:
        text.append("Last week on LinkedIn:\n" + "\n".join(f"{r['name']}: {r['line']}" for r in results))
        paras.append("<b style=\"font-size:16px;\">Last week on LinkedIn</b><br>" + "<br>".join(
            f"<b>{html.escape(r['name'])}</b>: {html.escape(r['line'])}" for r in results))
    heading = "Customers to message today" if blocks else "What customers said" if said else "Last week on LinkedIn"
    return subject, "\n\n".join(text), _layout(heading, paras)


def skipped(company: dict) -> list:
    """Reasons given for skipped drafts since the last email, as lines with the keys that stop them being said twice."""
    import draft_feedback as F
    import post_results as R
    from notify import _already_sent
    out = []
    for r in F.recent(company["id"], days=7):
        key = f"skip:{r['id']}:{r['skip_reason']}"
        if not _already_sent(key):
            out.append({"key": key, "name": company.get("name") or "A customer", "line":
                        f"skipped {say(_day(r['created_at']))}'s draft, \"{R.first_line(r.get('post_text') or '', 60)}\": "
                        f"{F.REASONS[r['skip_reason']].lower()}." + (f" \"{r['skip_detail']}\"" if r.get("skip_detail") else "")})
    why = company.get("pause_why") or {}
    if why.get("reason") in F.REASONS and not _already_sent(f"pausewhy:{company['id']}:{why.get('at')}"):
        out.append({"key": f"pausewhy:{company['id']}:{why.get('at')}", "name": company.get("name") or "A customer", "line":
                    f"said why the drafts went unanswered: {F.REASONS[why['reason']].lower()}." + (f" \"{why['detail']}\"" if why.get("detail") else "")})
    return out


def daily(now: datetime | None = None) -> bool:
    """The 09:10 IST check: one email when somebody needs a message, or on Mondays with the week's results."""
    import notify
    now = now or datetime.now()
    today = datetime.now(IST).date()
    items, said = [], []
    for c in db.companies.find({"$or": [{"active": True}, {"paused_reason": "unanswered"}, {"pause_why": {"$exists": True}}]}, {"_id": 0}):
        try:
            if not c.get("partner_id") and _plan(c) != "admin":
                try:
                    said += skipped(c)
                except Exception:   # a quiet customer still gets checked
                    logger.exception(f"[Watch] skip reasons failed for {c.get('id')}")
            it = due(c, now)
            if it:
                items.append(it)
        except Exception:
            logger.exception(f"[Watch] check failed for {c.get('id')}")
    results = results_rows(today) if today.weekday() == 0 else []
    if not items and not results and not said:
        return False
    blocks = []
    for it in items:
        try:
            blocks.append(block(it))
        except Exception:
            logger.exception(f"[Watch] could not describe {it['company'].get('id')}")
            blocks.append({"head": f"{it['company'].get('name')}: not answering their drafts", "name": it["company"].get("name") or "",
                           "facts": [], "drafts": [], "message": message_for(it, "there")})
    subject, text, body = email(blocks, results, said)
    sent = notify.ops_mail(f"customers:{today.isoformat()}", subject, text, body)
    if sent:   # only a sent email counts as said
        for it in items:
            for k in it["keys"]:
                notify._mark_sent(k, it["company"].get("user_id", ""), "quiet_customer")
        for s in said:
            notify._mark_sent(s["key"], "", "skip_reason")
    logger.info(f"[Watch] {len(items)} quiet customer(s), {len(results)} result row(s), sent={sent}")
    return sent
