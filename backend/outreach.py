"""Outreach today (16 Dec 2026): one email to Rishav each morning with the day's outreach from /sales, every message
already written, for Claude Duet to work through his Zoho mailbox and for him to send by hand on LinkedIn.

Why: the 3 Dec lead pass found the leak comes after the yes (33 sample packs, no follow-up logged), and the 5 Dec
outreach design kept LinkedIn and WhatsApp as a tap-send queue: automating LinkedIn breaks its terms, and his account
is Voyce's main channel. Email goes from his own mailbox (voyce.co.in is on Zoho, with SPF, DKIM and DMARC set), never
from the Resend domain that carries customers' morning drafts.

Four lists:
  whatsapp   WhatsApp intros to leads with a mobile (18 Dec 2026: the stream that has paid), at most WA_DAILY a day
             counting the ones sent from /sales; each opens WhatsApp on his phone with the message typed
  emails     first emails to the best-ranked new leads that have an address (OUTREACH_NEW_EMAILS a day, 0 by default:
             no cold email from voyce.co.in)
  follow-ups leads whose next date has come (email for an email lead, else a LinkedIn or WhatsApp message to send)
  linkedin   connection requests with a note of at most 300 characters, for Rishav to send by hand
Leads the daily lead search (lead_search.py) added come first in the WhatsApp and LinkedIn lists.

Every item carries signed links ("Mark sent", "They replied", "Stop") that move the lead on in /sales the way the
page's buttons do. A link opens a confirm page and only its button changes anything, so a mail scanner opening a link
never moves a lead.

On from 18 Dec 2026 (Rishav's go); OUTREACH_DIGEST=0 turns off the 08:20 IST email. It goes to OUTREACH_TO, else the
address saved as sales_config "outreach_to" (kept out of the code), else the first ADMIN_EMAILS address.
"""
import base64
import hashlib
import hmac
import html
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse

import db
import sales

logger = logging.getLogger("voyce.outreach")
router = APIRouter()

OUTREACH_DIGEST = os.getenv("OUTREACH_DIGEST", "1") == "1"
NEW_EMAILS = int(os.getenv("OUTREACH_NEW_EMAILS", "0"))
WA_DAILY = 20   # as /sales (WA_DAILY): intros go from Rishav's own number, and reports can restrict it
FOLLOW_UPS = int(os.getenv("OUTREACH_FOLLOW_UPS", "8"))
LINKEDIN = int(os.getenv("OUTREACH_LINKEDIN", "15"))
NOTE_MAX = 300
IST = timezone(timedelta(hours=5, minutes=30))
CLOSED = ("lost", "won", "meeting")
FOLLOW_STAGES = ("dm", "fu1", "fu2", "sample", "wa1")
BY = "Outreach today"
LINK_DAYS = 7

# what each action does to a lead: the same steps and dates as the /sales page's buttons
_NEXT = {"dm": ("fu1", 4, "Sent follow-up 1"), "fu1": ("fu2", 7, "Sent follow-up 2"), "fu2": ("fu3", 7, "Sent follow-up 3"),
         "sample": ("sample", 3, "Followed up on the sample"), "wa1": ("wa2", 4, "WhatsApp follow-up sent")}


def _today() -> str:
    return datetime.now(IST).date().isoformat()


def _plus(day: str, n: int) -> str:
    return (datetime.fromisoformat(day).date() + timedelta(days=n)).isoformat()


def _prio(lead: dict) -> int:
    try:
        return int(lead.get("priority"))
    except (TypeError, ValueError):
        return 99999


def _first(name: str) -> str:
    n = re.sub(r"\(.*?\)", "", str(name or "")).strip()
    n = re.sub(r"^(dr|mr|mrs|ms|prof|ca|cs)\.?\s+", "", n, flags=re.I)
    return (n.split() or [""])[0]


# ── which leads today ────────────────────────────────────────────────────────────────────────────────────────────
def _channel(lead: dict) -> str:
    """How the next message goes: email for a lead first written to by email or a sample sent to someone with an
    address; WhatsApp for the WhatsApp track and for samples (they went out on WhatsApp); else a LinkedIn message."""
    if lead.get("email") and (lead.get("channel") == "email" or lead.get("stage") == "sample"):
        return "email"
    if lead.get("stage") == "wa1" or (lead.get("stage") == "sample" and _number(lead)):
        return "whatsapp"
    return "linkedin"


def _number(lead: dict) -> str:
    """The number a WhatsApp message goes to: their own, else the firm's line the samples were sent to."""
    return str(lead.get("phone") or lead.get("firm_phone") or "").strip()


def wa_number(lead: dict) -> str:
    """'91XXXXXXXXXX' when the lead's own number or the firm's is an Indian mobile that isn't marked wrong, as /sales
    (waMobile, waTo) decides it; else ''."""
    bad = re.sub(r"\D", "", str(lead.get("bad_number") or ""))
    for raw in (lead.get("phone"), lead.get("firm_phone")):
        d = re.sub(r"\D", "", str(raw or ""))
        if not d or d == bad:
            continue
        d = d[2:] if len(d) == 12 and d.startswith("91") else d[4:] if d.startswith("0091") else d.lstrip("0")
        if len(d) == 10 and d[0] in "6789":
            return "91" + d
    return ""


def _fresh_first(lead: dict) -> tuple:
    """The daily search's newest leads first, then the call-list priority."""
    day = re.sub(r"\D", "", str(lead.get("daily_search") or ""))
    return (0, -int(day), _prio(lead)) if day else (1, 0, _prio(lead))


def _intros_sent(leads: list, today: str) -> int:
    return sum(1 for l in leads for h in (l.get("history") or [])
               if h.get("text") == "WhatsApp intro sent" and str(h.get("at") or "")[:10] == today)


def since() -> str:
    """The first day of leads the email works from (sales_config "outreach_since"). Rishav, 18 Dec 2026: "lets start
    fresh from today's leads": only leads the daily search found from that day on; older ones stay in /sales by hand."""
    return str((db.sales_config.find_one({"id": "outreach_since"}, {"_id": 0, "value": 1}) or {}).get("value") or "").strip()


def plan(today: str = "") -> dict:
    """Today's four lists from the tracker, best first. Nothing is written."""
    today = today or _today()
    everyone = list(db.sales_leads.find({"stage": {"$nin": list(CLOSED)}}, {"_id": 0, "history": {"$slice": -6}}))
    room = max(WA_DAILY - _intros_sent(everyone, today), 0)   # every intro from his number counts, old leads too
    start = since()
    leads = [l for l in everyone if str(l.get("daily_search") or "") >= start] if start else everyone
    whatsapp = sorted((l for l in leads if l.get("stage") == "tocall" and wa_number(l)), key=_fresh_first)[:room]
    emails = sorted((l for l in leads if l.get("stage") == "new" and "@" in str(l.get("email") or "")), key=_prio)[:NEW_EMAILS]
    follow = sorted((l for l in leads if l.get("stage") in FOLLOW_STAGES and l.get("next_due") and l["next_due"] <= today),
                    key=lambda l: (l["next_due"], _prio(l)))[:FOLLOW_UPS]
    taken = {l["id"] for l in emails + follow}
    linked = sorted((l for l in leads if l.get("stage") == "new" and "linkedin.com/" in str(l.get("linkedin") or "")
                     and l["id"] not in taken), key=_fresh_first)[:LINKEDIN]
    return {"today": today, "whatsapp": whatsapp, "emails": emails, "follow_ups": follow, "linkedin": linked}


# ── the messages ────────────────────────────────────────────────────────────────────────────────────────────────
WRITER = """You write Rishav Raj's outreach. Rishav is the founder of Voyce (voyce.co.in). Voyce writes a LinkedIn post
for a professional every morning, in their own voice, from their own stories and that week's news in their field. Each
draft comes to their email first and nothing goes out until they approve it. The offer is always the same: 2-3 free
sample posts written for them, no sign-up, so they can judge for themselves.

Rules for every message:
- He introduces himself as "Rishav, founder of Voyce". Never "I'm building a tool", never "AI tool", never imply that
  Rishav writes their posts by hand every day.
- One line that shows you know who they are, taken ONLY from PUBLIC facts in the lead's details below: their role,
  firm, years in the field, a book, talk or post of theirs. Never invent a fact, a post, a mutual contact or a
  compliment. Thin details: keep it to their role.
- The notes are Voyce's private research. Never repeat its scores, rankings or guesses ("open to AI", "hot intent",
  "voice: talks", "priority", "possible fit") or say how you found them.
- Write as Rishav himself. Never mention anyone else at Voyce, that someone left, or any other internal detail from the
  history: just pick up from the last thing the lead received (the samples, a call, a message).
- Plain words, short sentences, no hype, no exclamation marks, no "hope this finds you well", no "quick question", no
  price in a first message, no links except voyce.co.in in the signature.
- Respect the notes: a CA firm under ICAI rules gets no talk of promotion or testimonials; anyone the notes say to
  reach a certain way is reached that way.
- End on one easy yes/no question ("Shall I send you three?").

Return ONLY JSON with the keys the request asks for."""


def _brief(lead: dict) -> str:
    notes = re.sub(r"\s+", " ", str(lead.get("notes") or ""))[:700]
    last = "; ".join(f"{h.get('at', '')[:10]} {h.get('text', '')}" for h in (lead.get("history") or [])[-3:])
    return (f"id: {lead['id']}\nname: {lead.get('name', '')}\nrole: {lead.get('role', '')}\ncompany: {lead.get('company', '')}\n"
            f"city: {lead.get('city', '')}\nsegment: {lead.get('segment', '')}\nstage: {lead.get('stage', '')}\n"
            f"notes: {notes}\nlatest: {last}")


def _ask(kind: str, leads: list) -> dict:
    """One writer call per list: {lead id: message dict}. {} when the writer is unavailable (the fallbacks stand)."""
    if not leads:
        return {}
    shapes = {
        "emails": ('{"items": [{"id": "...", "subject": "max 7 words, lower case after the first word, no clickbait", '
                   '"body": "60-110 words: Hi <first name>, the line about them, who Rishav is and what Voyce does in one '
                   'sentence, the free samples offer, the yes/no question. No sign-off: it is added."}]}'),
        "follow_ups": ('{"items": [{"id": "...", "subject": "for email only: Re: style is fine, max 7 words", "body": '
                       '"40-80 words, picks up from the latest step in the lead\'s history, one new reason to reply, an easy '
                       'way out. stage sample: ask which of the sample posts they would use, or whether a 20-minute setup '
                       'call with Rishav suits them. No sign-off."}]}'),
        "linkedin": ('{"items": [{"id": "...", "note": "a LinkedIn connection note of at most 280 characters, counted: Hi '
                     '<first name>, I\'m Rishav, founder of Voyce. The line about them. The free samples offer as a question."}]}'),
    }
    prompt = (f"Write the {kind.replace('_', ' ')} for these leads.\n\n" + "\n\n".join(_brief(l) for l in leads) +
              f"\n\nReturn JSON exactly like: {shapes[kind]}")
    try:
        from llm import generate_json, CLAUDE_EDIT_MODEL
        out = generate_json(prompt, system=WRITER, max_tokens=4000, temperature=0.6, model=CLAUDE_EDIT_MODEL, effort="low")
    except Exception as e:
        logger.warning(f"[Outreach] the {kind} writer failed: {type(e).__name__}: {e}")
        return {}
    items = out.get("items") if isinstance(out, dict) else None
    return {str(i.get("id")): i for i in (items or []) if isinstance(i, dict) and i.get("id")}


def _fallback(kind: str, lead: dict, channel: str = "") -> dict:
    first = _first(lead.get("name")) or "there"
    role = str(lead.get("role") or "").split(",")[0].strip()
    if kind == "emails":
        return {"subject": "a few LinkedIn posts for you",
                "body": (f"Hi {first},\n\nI'm Rishav, founder of Voyce. We write a LinkedIn post every morning for people "
                         f"like you{(' (' + role + ')') if role else ''}, in their own voice, and it comes to your email to "
                         "approve before anything goes out.\n\nI'd like to write 2-3 sample posts for you, free, no sign-up, "
                         "so you can judge for yourself. Shall I send you three?")}
    if kind == "linkedin":
        return {"note": (f"Hi {first}, I'm Rishav, founder of Voyce. We write LinkedIn posts in your own voice that you "
                         "approve each morning. Can I write you 2-3 free samples to judge for yourself?")}
    return {"subject": "Re: the LinkedIn posts",
            "body": (f"Hi {first}, following up on my last note. Happy to write 2-3 free sample posts for you, no sign-up. "
                     "Shall I? If it's not for you, just say so and I won't write again.")}


SIGNATURE = "Rishav Raj\nFounder, Voyce\nvoyce.co.in"
OPT_OUT = "If this isn't useful, reply \"no\" and I won't write again."


def _clean_email(msg: dict, kind: str, lead: dict) -> dict:
    subject = " ".join(str(msg.get("subject") or "").split())[:80]
    body = str(msg.get("body") or "").strip()
    if not subject or len(body.split()) < 25 or len(body.split()) > 160 or "http" in body.lower():
        return _fallback(kind, lead)
    return {"subject": subject, "body": body}


def _clean_note(msg: dict, lead: dict) -> dict:
    note = " ".join(str(msg.get("note") or "").split())
    return {"note": note} if 40 <= len(note) <= NOTE_MAX and "http" not in note.lower() else _fallback("linkedin", lead)


def write(p: dict) -> dict:
    """The plan with every message written: three writer calls at most."""
    got = {k: _ask(k, p[k]) for k in ("emails", "follow_ups", "linkedin")}
    out = {"today": p["today"], "whatsapp": [], "emails": [], "follow_ups": [], "linkedin": []}
    for l in p.get("whatsapp") or []:   # the intro written into its notes, else the /sales intro; no AI call
        out["whatsapp"].append({"lead": l, "channel": "whatsapp", "body": wa_intro(l)})
    for l in p["emails"]:
        out["emails"].append({"lead": l, "channel": "email", **_clean_email(got["emails"].get(l["id"], {}), "emails", l)})
    for l in p["follow_ups"]:
        ch = _channel(l)
        msg = got["follow_ups"].get(l["id"], {})
        msg = _clean_email(msg, "follow_ups", l) if ch == "email" else {
            "body": str(msg.get("body") or "").strip() or _fallback("follow_ups", l)["body"]}
        out["follow_ups"].append({"lead": l, "channel": ch, **msg})
    for l in p["linkedin"]:
        own = note_block(l, "linkedin")   # the note written for this lead (daily search, research passes)
        msg = {"note": own} if own and len(own) <= NOTE_MAX else got["linkedin"].get(l["id"], {})
        out["linkedin"].append({"lead": l, "channel": "linkedin", **_clean_note(msg, l)})
    return out


_HEAD = re.compile(r"^(WhatsApp:|WhatsApp follow-up:|LinkedIn note[^\n]*:|Email \(subject[^\n]*\):)\s*$")


def note_block(lead: dict, kind: str) -> str:
    """A message written into the lead's notes, as /sales reads it (noteMessage): the lines under "WhatsApp:",
    "WhatsApp follow-up:" or "LinkedIn note…:" up to the next such heading."""
    want = {"whatsapp": re.compile(r"^WhatsApp:$"), "wa_followup": re.compile(r"^WhatsApp follow-up:$"),
            "linkedin": re.compile(r"^LinkedIn note[^\n]*:$")}[kind]
    lines = str(lead.get("notes") or "").split("\n")
    at = next((i for i, x in enumerate(lines) if want.match(x.strip())), -1)
    if at < 0:
        return ""
    out = []
    for x in lines[at + 1:]:
        if _HEAD.match(x.strip()):
            break
        out.append(x)
    return "\n".join(out).strip()


def wa_intro(lead: dict) -> str:
    own = note_block(lead, "whatsapp")
    if own:
        return own
    import lead_search
    name, company = str(lead.get("name") or ""), str(lead.get("company") or "")
    first = "" if _norm_eq(name, company) else lead_search._first_name(name)
    return lead_search.whatsapp_intro(first, company, f"{lead.get('segment', '')} {lead.get('role', '')}", str(lead.get("city") or ""))


def _norm_eq(a: str, b: str) -> bool:
    return bool(a) and re.sub(r"[^a-z0-9]", "", a.lower()) == re.sub(r"[^a-z0-9]", "", b.lower())


def wa_link(number: str, text: str) -> str:
    from urllib.parse import quote
    return f"https://wa.me/{number}?text={quote(text)}"


# ── signed links ────────────────────────────────────────────────────────────────────────────────────────────────
def _secret() -> bytes:
    """OUTREACH_SECRET, else one kept in the database (made once), so links outlive a restart."""
    env = os.getenv("OUTREACH_SECRET", "").strip()
    if env:
        return env.encode()
    doc = db.sales_config.find_one({"id": "outreach_secret"})
    if not doc:
        db.sales_config.update_one({"id": "outreach_secret"}, {"$setOnInsert": {"value": secrets.token_hex(32)}}, upsert=True)
        doc = db.sales_config.find_one({"id": "outreach_secret"})
    return str(doc["value"]).encode()


ACTIONS = {"wa_sent": "Mark the WhatsApp intro sent", "emailed": "Mark the first email sent",
           "li_sent": "Mark the connection request sent",
           "followed": "Mark the follow-up sent", "replied": "They replied", "stop": "Stop: they asked not to be contacted"}


def token(lead_id: str, action: str, today: str = "") -> str:
    exp = _plus(today or _today(), LINK_DAYS)
    body = f"{lead_id}|{action}|{exp}"
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:24]
    return base64.urlsafe_b64encode(f"{body}|{sig}".encode()).decode().rstrip("=")


def read_token(tok: str) -> tuple:
    """(lead_id, action) for a good, unexpired token, else raises 404 (never says why)."""
    try:
        raw = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)).decode()
        lead_id, action, exp, sig = raw.split("|")
    except Exception:
        raise HTTPException(status_code=404, detail="This link doesn't work.")
    good = hmac.new(_secret(), f"{lead_id}|{action}|{exp}".encode(), hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(good, sig) or action not in ACTIONS or exp < _today():
        raise HTTPException(status_code=404, detail="This link has expired or doesn't work.")
    return lead_id, action


def apply(lead_id: str, action: str, today: str = "") -> dict:
    """Move the lead on, as the /sales buttons do, with an entry in its history. Returns the lead."""
    today = today or _today()
    lead = db.sales_leads.find_one({"id": lead_id}, {"_id": 0})
    if not lead:
        raise HTTPException(status_code=404, detail="That lead was deleted.")
    stage = lead.get("stage", "")
    if action == "wa_sent":   # as /sales's "Send WhatsApp intro" (the same history text, so its daily count sees it)
        fields, note, st = {"stage": "wa1", "next_due": _plus(today, 3)}, "WhatsApp intro sent", "wa1"
    elif action == "emailed":
        fields, note, st = {"stage": "dm", "next_due": _plus(today, 3), "dm_at": today, "channel": "email"}, "Sent the first email", "dm"
    elif action == "li_sent":
        fields, note, st = ({"stage": "dm", "next_due": _plus(today, 3), "dm_at": today, "channel": "linkedin"},
                            "Sent a LinkedIn connection request with a note", "dm")
    elif action == "followed":
        nxt, days, note = _NEXT.get(stage, (stage, 4, "Followed up"))
        fields, st = {"stage": nxt, "next_due": _plus(today, days)}, nxt
    elif action == "replied":
        fields, note, st = {"stage": "replied", "next_due": today}, "They replied", "replied"
    elif action == "stop":
        fields, note, st = ({"stage": "lost", "next_due": "", "lost_reason": "Asked not to be contacted"},
                            "Closed: asked not to be contacted. Don't message or call again", "lost")
    else:
        raise HTTPException(status_code=400, detail="Unknown action")
    entry = {"at": sales._now(), "by": None, "by_name": BY, "text": note[:300], "stage": st}
    db.sales_leads.update_one({"id": lead_id}, {"$set": {**fields, "updated_at": sales._now()},
                                                "$push": {"history": {"$each": [entry], "$slice": -sales.HISTORY_KEEP}}})
    return db.sales_leads.find_one({"id": lead_id}, {"_id": 0})


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title></head><body style=\"font-family:-apple-system,Segoe UI,Inter,Arial,sans-serif;"
        f"max-width:520px;margin:48px auto;padding:0 18px;color:#16181d\">{body}</body></html>")


@router.get("/outreach/act/{tok}")
def act_page(tok: str):
    """The confirm page: shows what the link will do; only its button does it."""
    lead_id, action = read_token(tok)
    lead = db.sales_leads.find_one({"id": lead_id}, {"_id": 0, "name": 1, "company": 1, "stage": 1})
    if not lead:
        raise HTTPException(status_code=404, detail="That lead was deleted.")
    who = html.escape(f"{lead.get('name', '')}{', ' + lead['company'] if lead.get('company') else ''}")
    return _page(ACTIONS[action], f"<p style='font-size:15px;color:#5b6270'>{who}</p>"
                 f"<form method='post'><button id='confirm' type='submit' style='font-size:16px;font-weight:600;padding:12px 22px;"
                 f"border:0;border-radius:8px;background:#24365e;color:#fff;cursor:pointer'>{html.escape(ACTIONS[action])}</button></form>")


@router.post("/outreach/act/{tok}")
def act_do(tok: str):
    lead_id, action = read_token(tok)
    lead = apply(lead_id, action)
    return _page("Done", f"<p style='font-size:17px;font-weight:600'>Done: {html.escape(ACTIONS[action].lower())}.</p>"
                 f"<p style='color:#5b6270'>{html.escape(lead.get('name', ''))} is now at \"{html.escape(lead.get('stage', ''))}\" "
                 f"in Sales{(', next date ' + lead['next_due']) if lead.get('next_due') else ''}.</p>")


# ── the email ───────────────────────────────────────────────────────────────────────────────────────────────────
def _links(lead: dict, actions: tuple, today: str) -> list:
    from notify import APP_URL
    return [(ACTIONS[a], f"{APP_URL}/outreach/act/{token(lead['id'], a, today)}") for a in actions]


def _who_line(lead: dict) -> str:
    name, company = lead.get("name", ""), lead.get("company", "")
    bits = [name, str(lead.get("role") or "")[:70], "" if _norm_eq(name, company) else company,
            str(lead.get("city") or "")]
    return ", ".join(b for b in bits if b)


def render(w: dict) -> tuple:
    """(subject, text, html) of the morning email. The text part is what Duet reads; it is laid out for that."""
    today = w["today"]
    day = datetime.fromisoformat(today).strftime("%a %d %b")
    wa, emails, follows, linked = w.get("whatsapp") or [], w["emails"], w["follow_ups"], w["linkedin"]
    f_mail = [f for f in follows if f["channel"] == "email"]
    f_hand = [f for f in follows if f["channel"] != "email"]
    subject = (f"Outreach today, {day}: {len(wa)} WhatsApp, {len(linked)} LinkedIn, {len(f_hand)} follow-ups"
               + (f", {len(emails) + len(f_mail)} emails" if emails or f_mail else ""))
    T, H = [], []

    def both(text_line: str, html_line: str = ""):
        T.append(text_line)
        H.append(html_line if html_line else f"<p style='margin:0 0 8px'>{html.escape(text_line)}</p>")

    both("On your phone: tap Open WhatsApp, check the message and press send, then tap Mark sent. For LinkedIn, open the "
         "profile, press Connect, add the note and send. Send WhatsApp intros one at a time, and stop when people "
         "start saying no.")
    both("FOR DUET: draft every item under EMAILS in Zoho Mail from rishav@voyce.co.in, exactly as written, with the "
         "signature and the last line. Show Rishav all the drafts together and send only the ones he approves. After "
         "sending one, open its \"Mark sent\" link and press the button. Never send a LinkedIn or WhatsApp message "
         "yourself: those lists are for Rishav to send by hand.")
    sections = (("WHATSAPP INTROS, FOR RISHAV TO SEND FROM HIS PHONE", [("W", x, ("wa_sent", "stop")) for x in wa]),
                ("EMAILS", [("E", e, ("emailed", "replied", "stop")) for e in emails] +
                 [("F", f, ("followed", "replied", "stop")) for f in f_mail]),
                ("MESSAGES FOR RISHAV TO SEND BY HAND (LinkedIn or WhatsApp)", [("M", f, ("followed", "replied", "stop")) for f in f_hand]),
                ("LINKEDIN CONNECTION REQUESTS, FOR RISHAV TO SEND BY HAND", [("L", l, ("li_sent", "stop")) for l in linked]))
    for title, items in sections:
        T.append(f"\n== {title} ({len(items)}) ==")
        H.append(f"<h3 style='margin:26px 0 10px;font-size:15px;letter-spacing:.04em;color:#24365e'>{html.escape(title)} ({len(items)})</h3>")
        if not items:
            both("Nothing today.")
        for n, (tag, it, acts) in enumerate(items, 1):
            lead = it["lead"]
            head = f"{tag}{n}. {_who_line(lead)}"
            T.append("\n" + head)
            H.append(f"<div style='border:1px solid #e4e7ec;border-radius:10px;padding:14px 16px;margin:0 0 12px'>"
                     f"<p style='margin:0 0 8px;font-weight:600'>{html.escape(head)}</p>")
            button = None   # (label, url): the big tap target on a phone
            if tag == "W":
                num = wa_number(lead)
                lines = [f"WhatsApp: +{num}", "Message:", it["body"]]
                button = ("Open WhatsApp", wa_link(num, it["body"]))
            elif tag in ("E", "F"):
                body = f"{it['body']}\n\n{SIGNATURE}\n\n{OPT_OUT}"
                lines = [f"To: {lead.get('email', '')}", f"Subject: {it['subject']}", "Body:", body]
            elif tag == "M":
                where = {"whatsapp": f"WhatsApp: {_number(lead)}",
                         "linkedin": f"LinkedIn: {lead.get('linkedin') or '(no profile saved: find them on LinkedIn)'}"}[it["channel"]]
                lines = [where, f"Step: follow-up on \"{lead.get('stage', '')}\" (due {lead.get('next_due', '')})", "Message:", it["body"]]
                if it["channel"] == "whatsapp" and wa_number(lead):
                    button = ("Open WhatsApp", wa_link(wa_number(lead), it["body"]))
                elif it["channel"] == "linkedin" and "linkedin.com/" in str(lead.get("linkedin") or ""):
                    button = ("Open their LinkedIn", lead["linkedin"])
            else:
                lines = [f"Profile: {lead.get('linkedin', '')}", f"Note ({len(it['note'])} characters):", it["note"]]
                button = ("Open their LinkedIn", lead.get("linkedin", ""))
            T.extend(lines)
            for ln in lines:
                H.append(f"<div style='white-space:pre-wrap;font-size:14px;line-height:1.5;margin:0 0 6px'>{html.escape(ln)}</div>")
            if button and button[1]:
                T.append(f"{button[0]}: {button[1]}")
                H.append(f"<p style='margin:10px 0 4px'><a href='{html.escape(button[1])}' style='display:inline-block;"
                         "background:#1f6b45;color:#fff;font-weight:600;font-size:15px;padding:11px 18px;border-radius:8px;"
                         f"text-decoration:none'>{html.escape(button[0])}</a></p>")
            for label, url in _links(lead, acts, today):
                T.append(f"{label}: {url}")
            H.append("<p style='margin:8px 0 0;font-size:13px'>" + " &middot; ".join(
                f"<a href='{html.escape(url)}'>{html.escape(label)}</a>" for label, url in _links(lead, acts, today)) + "</p></div>")
    T.append("\nEach link opens a page with one button; only the button changes the lead in Sales.")
    text = "\n".join(T)
    page = ("<div style=\"font-family:-apple-system,Segoe UI,Inter,Arial,sans-serif;max-width:640px;margin:0 auto;color:#16181d\">"
            + "".join(H) + "</div>")
    return subject, text, page


def _to() -> str:
    """OUTREACH_TO, else the address saved in Sales settings (sales_config "outreach_to": the inbox Rishav's Claude Duet
    reads, set 18 Dec 2026), else the first admin address."""
    env = os.getenv("OUTREACH_TO", "").strip()
    if env:
        return env
    saved = str((db.sales_config.find_one({"id": "outreach_to"}, {"_id": 0, "value": 1}) or {}).get("value") or "").strip()
    if "@" in saved:
        return saved
    import auth
    return sorted(auth._ADMIN_EMAILS)[0] if auth._ADMIN_EMAILS else ""


def send_today(force: bool = False) -> bool:
    """Build and send today's email once a day (force: again, for a resend). Off unless OUTREACH_DIGEST=1 or forced."""
    if not (OUTREACH_DIGEST or force):
        return False
    to = _to()
    if not to:
        logger.warning("[Outreach] no address to send to (OUTREACH_TO / ADMIN_EMAILS)")
        return False
    w = write(plan())
    if not (w.get("whatsapp") or w["emails"] or w["follow_ups"] or w["linkedin"]):
        return False
    subject, text, page = render(w)
    import notify
    key = f"outreach:{w['today']}" + (f":{datetime.now(timezone.utc).strftime('%H%M%S')}" if force else "")
    return notify.send("", key, "outreach_today", subject, text, page, to=to)


def _admin(x_token: str | None) -> dict:
    user = sales._team_user(x_token)
    if not sales._is_admin(user):
        raise HTTPException(status_code=403, detail="Only Rishav gets the outreach email.")
    return user


@router.get("/outreach/today")
def preview(x_token: str = Header(None)):
    """Today's lists without writing or sending anything (admin only)."""
    _admin(x_token)
    p = plan()
    slim = lambda l: {k: l.get(k) for k in ("id", "name", "company", "stage", "next_due", "email", "linkedin", "priority")}
    return {"today": p["today"], **{k: [slim(l) for l in p[k]] for k in ("whatsapp", "emails", "follow_ups", "linkedin")}}


@router.post("/outreach/send")
def send_now(x_token: str = Header(None)):
    """Write and send today's email now (admin only)."""
    _admin(x_token)
    return {"sent": send_today(force=True)}
