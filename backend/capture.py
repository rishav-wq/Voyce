"""The weekly capture (2 Dec 2026, growth plan phase 2): once a week Voyce asks the person for one real moment from
their week and 3-8 photos of it. That one answer feeds Monday's LinkedIn trust post and the Instagram photo post.

Why: in the 2 Dec 2026 studies the posts that worked for small accounts needed the person's own material: in Indian
and small LinkedIn feeds, 49% of each creator's top posts needed a real first-hand moment plus a real photo, and on
Instagram photo-led carousels earned 4.9x the same account's text carousels. Voyce can't invent either.

How:
- Sunday 10:00 in the profile's own time zone (before Monday), one clear email with one button. Saturday instead for
  a profile that posts on Sundays but not Saturdays, so the ask never lands on a posting day when it can avoid one
  (18 Dec 2026: Saturday posters like Neha Gupta would otherwise get the draft and the ask the same day).
- The button opens /capture/{token}: a line or two about the moment, and photos. Photos are shrunk on the phone and
  sent one at a time (2 MB each at most), so a big upload never sits in the server's memory.
- The answer is stored as an author note (kind "experience", source "capture") and its photos in moment_photos.
- Every person's own profile that posts on a paid plan gets it (growth_plan.growth_on; the 3 pilots first, everyone
  from 2 Dec 2026); never a partner's seat or a company page.
- Optionally, something a client said, with the person's word that the client agreed to share it: a "client" note
  that Friday's proof post and its client card are built on (save_client).
"""
import base64
import html
import io
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

import db

logger = logging.getLogger(__name__)
ASK_WEEKDAY, ASK_HOUR = 6, 10      # Sunday, 10:00 local (ask_weekday: Saturday for Sunday-not-Saturday posters)
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MAX_PHOTOS = 8
PHOTO_MAX_BYTES = 2 * 1024 * 1024  # one photo per request, already shrunk on the phone
LONG_SIDE = 1600
WEEKLY_RESULTS = os.getenv("WEEKLY_RESULTS", "1") != "0"   # last week's reactions on top of the ask (post_results.py)
FRESH_DAYS = 10                    # a moment feeds the posts of the week after it was given


def _col():
    return db._db["moments"]


def _photos():
    return db._db["moment_photos"]


def _local_now(company: dict) -> datetime:
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    try:
        return datetime.now(ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ))
    except Exception:
        return datetime.now(timezone.utc)


def week_for(local: datetime) -> str:
    """The posting week the moment is for: the Monday after the ask (a weekend ask feeds the coming week)."""
    monday = (local + timedelta(days=(7 - local.weekday()) % 7 or 7)).date()
    y, w, _ = monday.isocalendar()
    return f"{y}-W{w:02d}"


def ask_weekday(company: dict) -> int:
    """Sunday (6), unless the profile posts on Sundays and not on Saturdays: then Saturday (5). Someone who posts
    every day gets Sunday."""
    import autonomous
    days = autonomous.post_days(company)
    return 5 if (6 in days and 5 not in days) else ASK_WEEKDAY


def ask_day_name(company: dict) -> str:
    """The ask's day in words, for the pages and the plan: "Sunday" or "Saturday"."""
    return DAY_NAMES[ask_weekday(company)]


def eligible(company: dict) -> bool:
    import growth_plan
    return bool(company.get("active")) and growth_plan.growth_on(company) and growth_plan.owner_paying(company)


def get_or_create(company: dict, week: str) -> dict:
    doc = _col().find_one({"company_id": company["id"], "week": week}, {"_id": 0})
    if doc:
        return doc
    doc = {"id": "mo_" + secrets.token_hex(6), "token": secrets.token_urlsafe(18), "company_id": company["id"],
           "user_id": company.get("user_id", ""), "week": week, "status": "asked", "text": "", "note_id": "",
           "photos": 0, "asked_at": datetime.now(timezone.utc).isoformat(), "answered_at": ""}
    _col().insert_one(dict(doc))
    return doc


def by_token(token: str) -> dict | None:
    if not token or len(token) < 16:
        return None
    return _col().find_one({"token": token}, {"_id": 0})


# ── The ask ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _first_name(company: dict) -> str:
    """The name to greet them by: call_name when set ("Baba Sam" goes by Sam), else the profile's first word."""
    return (company.get("call_name") or "").strip() or ((company.get("name") or "").split() or [""])[0]


def moment_day(company: dict) -> str:
    """The day the moment's post goes out: their first posting day of the week (Neha Gupta posts from Tuesday, and
    was told "Monday's post" until 28 Dec 2026)."""
    import autonomous
    return DAY_NAMES[min(autonomous.post_days(company))]


def weekly_email(company: dict, url: str, week: dict | None) -> tuple:
    """(subject, text, html): how last week's posts did, then the one question. Without results (nothing went out, or
    LinkedIn couldn't be read) it is the question alone. The ask by itself was answered once in 19 sends to paying
    customers (28 Dec 2026), and nobody had ever been shown a result."""
    import notify
    import post_results
    hi = f"Hi {_first_name(company)}," if _first_name(company) else "Hi,"
    day = moment_day(company)
    ok = " Nothing goes out until you approve it." if company.get("approval_mode") else ""
    skip = f"No moment this week? Skip it, and {day}'s post will be about your field instead."
    import notes
    if company.get("author_notes") and not any(notes.tellable(n) for n in notes.rested(company)):   # told ones rest
        skip = ("Voyce has now used every story you've given it, so posts will come from the news in your field until "
                "you add one.")
    if not (week and week.get("posts")):
        subject = f"What happened this week? (2 minutes, for {day}'s post)"
        paras = [hi, f"{day}'s post works best when it's about something that really happened to you. So once a week, "
                     "Voyce asks for one moment.",
                 "<b>1. One moment from this week.</b> What happened, who was there, and what it taught you. Two or three "
                 "sentences are enough.",
                 "<b>2. Three to eight photos of it, if you have them.</b> A session, an event, the team, a client visit: "
                 "real photos with people in them work best.",
                 f"Voyce writes {day}'s LinkedIn post from it.{ok}", skip]
        text = (f"{hi}\n\n{day}'s post works best when it's about something that really happened to you. So once a week, "
                "Voyce asks for one moment.\n\n1. One moment from this week: what happened, who was there, and what it "
                "taught you. Two or three sentences are enough.\n2. Three to eight photos of it, if you have them.\n\n"
                f"Add it here: {url}\n\nVoyce writes {day}'s LinkedIn post from it.{ok} {skip}")
        return subject, text, notify._layout("What happened this week?", paras, ("Add this week's moment", url))
    L = post_results.lines(week)
    n = len(week["posts"])
    subject = ("Your week on LinkedIn: " + f"{post_results.count(n, 'post')}, {post_results.count(week['reactions'], 'reaction')}"
               if week["reactions"] >= 5 else f"Your week on LinkedIn, {post_results.span(week)}")
    numbers = " ".join(x for x in (L["head"], L["before"]) if x)
    ask_text = (f"What happened this week? {day}'s post works best when it's about something real. Tell Voyce one moment "
                "in two or three sentences, with photos if you have them: a session, an event, your team, a client visit.")
    short = notes.thin(company)   # something they mentioned in a line: an easier question than an open one
    if short:
        ask_text += (f" Or tell us more about this one: \"{str(short['text']).strip().rstrip('.')}.\" Who was there, and what did "
                     "someone say?")
    paras = [hi, numbers, post_results.table_html(week)] + ([L["note"]] if L["note"] else []) + [L["do"]] + [
        html.escape(ask_text, quote=False).replace("What happened this week?", "<b>What happened this week?</b>", 1)]
    text = "\n\n".join(x for x in (hi, numbers, post_results.table_text(week), L["note"], L["do"], ask_text,
                                   f"Add it here: {url}", skip + ok) if x)
    return subject, text, notify._layout("Your week on LinkedIn", paras, ("Add this week's moment", url), after=[skip + ok])


def ask(company: dict, force: bool = False) -> bool:
    """Send this week's email: last week's results and the ask (once per profile per week). force: send now,
    whatever the day (for a test)."""
    import notify
    import post_results
    local = _local_now(company)
    if not force and not (local.weekday() == ask_weekday(company) and local.hour == ASK_HOUR):
        return False
    doc = get_or_create(company, week_for(local))
    key = f"capture:{company['id']}:{doc['week']}"
    if doc.get("status") != "asked" or notify._already_sent(key):
        return False
    week = None
    if WEEKLY_RESULTS and company.get("weekly_results") is not False:
        try:
            week = post_results.week_for(company, local.date())
        except Exception:
            logger.exception(f"[capture] no results for {company.get('id')}")
    subject, text, html_body = weekly_email(company, f"{notify.APP_URL}/capture/{doc['token']}", week)
    return notify.send(company.get("user_id", ""), key, "capture", subject, text, html_body)


def ask_sweep() -> int:
    """Hourly: profiles whose local time is their ask day (ask_weekday), 10:00, get this week's ask."""
    sent = 0
    for c in db.companies.find({"active": True}, {"_id": 0}):
        try:
            if eligible(c) and ask(c):
                sent += 1
        except Exception:
            logger.exception(f"[capture] ask failed for {c.get('id')}")
    if sent:
        logger.info(f"[capture] asked {sent} profile(s) for this week's moment")
    return sent


# ── The answer ───────────────────────────────────────────────────────────────────────────────────────────────────
def add_photo(doc: dict, b64: str) -> dict:
    """One photo for the moment, shrunk to 1600 px. Raises ValueError with a message the page can show."""
    from PIL import Image, ImageOps
    if int(doc.get("photos") or 0) >= MAX_PHOTOS:
        raise ValueError(f"That's {MAX_PHOTOS} photos already, the most a moment keeps.")
    try:
        raw = base64.b64decode((b64 or "").split(",")[-1], validate=False)
        if not raw or len(raw) > PHOTO_MAX_BYTES:
            raise ValueError("size")
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    except Exception:
        raise ValueError("That file isn't a photo we can read. Try a JPG or PNG.")
    if min(im.size) < 300:
        raise ValueError("That photo is too small: use one at least 300 pixels across.")
    im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=86, optimize=True)
    ph = {"id": "mp_" + secrets.token_hex(5), "moment_id": doc["id"], "company_id": doc["company_id"],
          "image": base64.b64encode(buf.getvalue()).decode(), "w": im.width, "h": im.height,
          "created_at": datetime.now(timezone.utc).isoformat()}
    _photos().insert_one(dict(ph))
    _col().update_one({"id": doc["id"]}, {"$inc": {"photos": 1}})
    return {"id": ph["id"], "w": ph["w"], "h": ph["h"]}


def remove_photo(doc: dict, photo_id: str) -> bool:
    r = _photos().delete_one({"id": photo_id, "moment_id": doc["id"]})
    if r.deleted_count:
        _col().update_one({"id": doc["id"]}, {"$inc": {"photos": -1}})
    return bool(r.deleted_count)


def photo_jpeg(doc: dict, photo_id: str, w: int = 0) -> bytes | None:
    ph = _photos().find_one({"id": photo_id, "moment_id": doc["id"]}, {"_id": 0, "image": 1})
    if not ph:
        return None
    data = base64.b64decode(ph["image"])
    if 80 <= w < LONG_SIDE:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.thumbnail((w, w), Image.LANCZOS)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, format="JPEG", quality=80)
        data = buf.getvalue()
    return data


def photo_ids(doc: dict) -> list:
    return [p["id"] for p in _photos().find({"moment_id": doc["id"]}, {"_id": 0, "id": 1}).sort("created_at", 1)]


def save_text(doc: dict, text: str) -> dict:
    """The moment itself, kept as an author note the writer and the fact check treat as the author's real past."""
    import notes
    text = " ".join(str(text or "").split())[:3000]
    if len(text.split()) < 8:
        raise ValueError("Tell it in a sentence or two: what happened, who was there, what it taught you.")
    company = db.companies.find_one({"id": doc["company_id"]}, {"_id": 0}) or {}
    if not company:
        raise ValueError("This profile no longer exists.")
    if doc.get("note_id"):   # an edit: the same note, new words
        db.companies.update_one({"id": company["id"], "author_notes.id": doc["note_id"]},
                                {"$set": {"author_notes.$.text": text}})
        note_id = doc["note_id"]
    else:
        try:
            note_id = notes.add(company, text, kind="experience", source="capture",
                                question="What happened this week?").get("id", "")
        except Exception as e:   # a full notes list (HTTPException) reads as a message on the page
            raise ValueError(getattr(e, "detail", "") or "It couldn't be saved. Try again in a minute.")
    _col().update_one({"id": doc["id"]}, {"$set": {"text": text, "note_id": note_id, "status": "answered",
                                                   "answered_at": datetime.now(timezone.utc).isoformat()}})
    return {**doc, "text": text, "note_id": note_id, "status": "answered"}


def skip(doc: dict) -> None:
    if doc.get("status") == "asked":
        _col().update_one({"id": doc["id"]}, {"$set": {"status": "skipped"}})


# ── A client's words (2 Dec 2026, client-proof cards) ────────────────────────────────────────────────────────────
CLIENT_MAX = 500   # one message or testimonial; under notes.SPLIT_OVER so it is never split into story cards


def save_client(doc: dict, words: str, who: str, ok: bool) -> dict:
    """Something a client said or wrote, kept as a "client" note with the words exactly as given. Only with the
    person's word that the client agreed to share it: the card shows it publicly (with the name only if they typed
    one). Friday's proof post and its picture are built on it."""
    import notes
    words = " ".join(str(words or "").split()).strip().strip('"“”')
    who = " ".join(str(who or "").split())[:80].strip(" -—,")
    if len(words.split()) < 4:
        raise ValueError("Paste what they said or wrote: a sentence or more.")
    if len(words) > CLIENT_MAX:
        raise ValueError(f"Keep it to the part worth sharing (up to {CLIENT_MAX} characters).")
    if not ok:
        raise ValueError("Tick the box once they've said it's fine to share.")
    company = db.companies.find_one({"id": doc["company_id"]}, {"_id": 0}) or {}
    if not company:
        raise ValueError("This profile no longer exists.")
    text = f'{who or "A client"} said: "{words}"'
    fields = {"client_words": words, "client_who": who, "client_ok": True}
    if doc.get("client_note_id"):   # an edit: the same note
        db.companies.update_one({"id": company["id"], "author_notes.id": doc["client_note_id"]},
                                {"$set": {"author_notes.$.text": text, **{f"author_notes.$.{k}": v for k, v in fields.items()}}})
        note_id = doc["client_note_id"]
    else:
        try:
            note_id = notes.add(company, text, kind="client", source="capture",
                                question="Something a client said").get("id", "")
        except Exception as e:
            raise ValueError(getattr(e, "detail", "") or "It couldn't be saved. Try again in a minute.")
        db.companies.update_one({"id": company["id"], "author_notes.id": note_id},
                                {"$set": {f"author_notes.$.{k}": v for k, v in fields.items()}})
    _col().update_one({"id": doc["id"]}, {"$set": {"client_note_id": note_id, "client_words": words, "client_who": who}})
    return {**doc, "client_note_id": note_id, "client_words": words, "client_who": who}


# ── Someone to thank (6 Dec 2026, linkedin-audit-2026-12-06) ──────────────────────────────────────────────────────
# Thank-you posts naming real people got +90% engagement against the same authors' advice posts (LigoSocial, 134,522
# posts, Oct 2026), and "celebrate an occasion" posts reach more than they did in March (Van der Blom, Nov 2026). Only
# the person knows who deserves it, so they type it on the weekly moment page; the post names people only as typed.
THANKS_MAX = 400          # under notes.SPLIT_OVER, so it stays one note
THANKS_FRESH_DAYS = 35    # an unused thanks waits about a month for its post
THANKS_EVERY_DAYS = 28    # at most one thank-you post a month
THANKS_WAIT_DAYS = 14     # a fresh moment goes first; a thanks that has waited this long goes before it


def save_thanks(doc: dict, text: str) -> dict:
    """Who they'd like to thank and what that person did, kept as a "thanks" note for the monthly thank-you post."""
    import notes
    text = " ".join(str(text or "").split()).strip()
    if len(text.split()) < 4:
        raise ValueError("Write their name and what they did: a sentence is enough.")
    if len(text) > THANKS_MAX:
        raise ValueError(f"Keep it to the people and what they did (up to {THANKS_MAX} characters).")
    company = db.companies.find_one({"id": doc["company_id"]}, {"_id": 0}) or {}
    if not company:
        raise ValueError("This profile no longer exists.")
    if doc.get("thanks_note_id") and any(n.get("id") == doc["thanks_note_id"] for n in company.get("author_notes") or []):
        db.companies.update_one({"id": company["id"], "author_notes.id": doc["thanks_note_id"]},
                                {"$set": {"author_notes.$.text": text}})
        note_id = doc["thanks_note_id"]
    else:
        try:
            note_id = notes.add(company, text, kind="thanks", source="capture", question="Someone to thank").get("id", "")
        except Exception as e:
            raise ValueError(getattr(e, "detail", "") or "It couldn't be saved. Try again in a minute.")
    _col().update_one({"id": doc["id"]}, {"$set": {"thanks_note_id": note_id, "thanks_text": text}})
    return {**doc, "thanks_note_id": note_id, "thanks_text": text}


def thanks_due(company: dict, moment_waiting: bool = False) -> dict | None:
    """The thanks note a trust day should be built on, or None: an unused one from the last month, and no thank-you
    post in the last 28 days. A fresh moment goes first unless the thanks has already waited two weeks."""
    now = datetime.now(timezone.utc)
    fresh = (now - timedelta(days=THANKS_FRESH_DAYS)).isoformat()
    waiting = [n for n in company.get("author_notes") or [] if n.get("kind") == "thanks"
               and not int(n.get("uses") or 0) and (n.get("created_at") or "") >= fresh]
    if not waiting:
        return None
    n = min(waiting, key=lambda x: x.get("created_at") or "")   # the one that has waited longest
    if moment_waiting and (n.get("created_at") or "") > (now - timedelta(days=THANKS_WAIT_DAYS)).isoformat():
        return None
    since = (datetime.now() - timedelta(days=THANKS_EVERY_DAYS)).isoformat()   # post_log keeps local naive times
    if db.post_log.find_one({"company_id": company.get("id", ""), "thanks": True, "timestamp": {"$gte": since}},
                            {"_id": 1}):
        return None
    return n


# ── For the writers ──────────────────────────────────────────────────────────────────────────────────────────────
def fresh_moment(company: dict) -> dict | None:
    """The latest answered moment of the last FRESH_DAYS days, or None: what Monday's trust post and the
    Instagram photo post are built on."""
    since = (datetime.now(timezone.utc) - timedelta(days=FRESH_DAYS)).isoformat()
    return _col().find_one({"company_id": company.get("id", ""), "status": "answered", "answered_at": {"$gte": since}},
                           {"_id": 0}, sort=[("answered_at", -1)])


def moment_images(doc: dict, k: int = MAX_PHOTOS) -> list:
    """The moment's photos as PIL images, in the order they were added."""
    from PIL import Image
    out = []
    for ph in _photos().find({"moment_id": doc["id"]}, {"_id": 0, "image": 1}).sort("created_at", 1).limit(k):
        try:
            out.append(Image.open(io.BytesIO(base64.b64decode(ph["image"]))).convert("RGB"))
        except Exception:
            pass
    return out
