"""Transactional email: the only way a delegating user learns that autopilot
needs them. Sent through Resend from notify.voyce.co.in.

Every send is keyed in db.notifications so a retry, a catch-up run or a second
instance can never email the same thing twice. Nothing here raises: an email
problem must never stop a post from being written or published.
"""
import html
import logging
import os
import re
from datetime import datetime, timedelta

import requests

import db
import partners

logger = logging.getLogger(__name__)

_API_URL   = "https://api.resend.com/emails"
_FROM      = os.getenv("NOTIFY_FROM", "Voyce <posts@notify.voyce.co.in>")
_REPLY_TO  = os.getenv("NOTIFY_REPLY_TO", "hello@voyce.co.in")
APP_URL    = os.getenv("APP_URL", "https://voyce.co.in").rstrip("/")
_QUEUE_URL = f"{APP_URL}/setup"
FIRST_DRAFTS_TIP = 3   # a person's first drafts say where Gmail may have filed them (2 Dec 2026)
STORY_LABELS = ("Personal Story", "Origin Story", "Behind the Scenes")   # posts that ask for a photo of them
REAL_PICTURES = ("your_photo", "work", "then_now")                        # pictures that are real photos of them


def _already_sent(key: str) -> bool:
    try:
        return db.notifications.find_one({"_id": key}, {"_id": 1}) is not None
    except Exception:
        logger.exception("[notify] dedupe lookup failed")
        return True   # if we can't tell, stay quiet rather than spam


def _mark_sent(key: str, user_id: str, kind: str):
    try:
        db.notifications.update_one(
            {"_id": key},
            {"$setOnInsert": {"user_id": user_id, "kind": kind,
                              "sent_at": datetime.now().isoformat()}},
            upsert=True)
    except Exception:
        logger.exception("[notify] could not record sent email")


def _user_email(user_id: str) -> str:
    try:
        u = db.users.find_one({"id": user_id}, {"email": 1}) or {}
        return (u.get("email") or "").strip()
    except Exception:
        return ""


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def also_emails(company: dict | None) -> list[str]:
    """The profile's extra addresses for its draft emails (also_email, set by hand; 4 Dec 2026: Sujata's drafts go
    to her and to Rajat, who approves for her). Cleaned, at most three, never the account's own address."""
    raw = (company or {}).get("also_email") or []
    if isinstance(raw, str):
        raw = [raw]
    out = []
    for a in raw if isinstance(raw, list) else []:
        a = str(a).strip().lower()
        if _EMAIL.match(a) and a not in out:
            out.append(a)
    return out[:3]


def _layout(heading: str, paragraphs: list[str], button: tuple[str, str] | None = None,
            quote: str = "", footer: str = "", partner: dict | None = None,
            image: tuple[str, str, str] | None = None, after: list[str] | None = None) -> str:
    """Plain on purpose: one heading, a few lines, at most one button. Heavy
    templates land in Promotions; this should read like a note from a person.
    A partner's email uses the partner's colour for the bar and the button.
    image = (src, link, alt): one picture above the quote, e.g. a carousel's cover slide.
    after = lines below the button, for anything optional that shouldn't push the post down."""
    accent = (partner or {}).get("theme", {}).get("orange", "#24365e") if partner else "#24365e"
    parts = []
    if partner:   # the partner's wordmark on top, as on its pages (a partner's email has no other branding)
        logo = f"{partners.base_url(partner)}/static/{partner['assets']}/logo-on-light.png"
        parts.append(f'<img src="{html.escape(logo)}" alt="{html.escape(partner["brand"])}" height="22" '
                     'style="display:block;height:22px;width:auto;margin:0 0 20px;border:0;">')
    parts.append(f'<p style="font-size:17px;font-weight:600;color:#16181d;margin:0 0 14px;">{html.escape(heading)}</p>')
    for p in paragraphs:   # a table (the week's results) stands on its own: it can't sit inside a paragraph
        parts.append(p if p.startswith("<table") else
                     f'<p style="font-size:15px;line-height:1.55;color:#333;margin:0 0 14px;">{p}</p>')
    if image:
        src, link, alt = image
        parts.append(f'<p style="margin:0 0 14px;"><a href="{html.escape(link)}"><img src="{html.escape(src)}" '
                     f'alt="{html.escape(alt)}" width="280" style="display:block;width:280px;max-width:100%;'
                     'height:auto;border:1px solid #e4e7ec;border-radius:8px;"></a></p>')
    if quote:
        parts.append(
            '<div style="white-space:pre-wrap;font-size:14px;line-height:1.55;color:#333;'
            f'border-left:3px solid {accent};background:#f6f7f9;padding:12px 14px;margin:0 0 18px;">'
            f'{html.escape(quote)}</div>')
    if button:
        label, url = button
        parts.append(
            f'<p style="margin:0 0 20px;"><a href="{html.escape(url)}" style="display:inline-block;'
            f'background:{accent};color:#ffffff;text-decoration:none;font-weight:600;font-size:15px;'
            f'padding:11px {"22px" if partner else "20px"};border-radius:{"999px" if partner else "8px"};">'
            f'{html.escape(label)}</a></p>')
    for p in after or []:
        parts.append(f'<p style="font-size:14px;line-height:1.55;color:#333;margin:0 0 14px;">{p}</p>')
    if footer:
        parts.append(f'<p style="font-size:12.5px;line-height:1.5;color:#7a8190;margin:18px 0 0;">{footer}</p>')
    font = "'DM Sans'," if partner else ""   # the partner's type where the reader has it, system fonts otherwise
    return (f'<div style="font-family:{font}-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Arial,sans-serif;'
            'max-width:560px;margin:0 auto;padding:8px 4px;">' + "".join(parts) + "</div>")


def _partner_of(user_id: str) -> dict | None:
    try:
        return partners.for_user(db.users.find_one({"id": user_id}, {"partner_id": 1}))
    except Exception:
        return None


def _in_partner_name(partner: dict, subject: str, text: str, html_body: str) -> tuple:
    """The events below are written for Voyce; a partner's client gets them in the partner's name, with
    links to the partner's address and its colours."""
    import re
    import branding
    base = partners.base_url(partner)
    word = re.compile(r"\bVoyce\b")
    keep = "powered by Voyce"   # the one place Voyce is named on purpose: it runs the service (the privacy notice says so)
    swap = lambda t: word.sub(partner["brand"], (t or "").replace(APP_URL, base).replace(keep, "\0")
                             .replace("Open your queue", "Open Today")).replace("\0", keep)   # the page is Today there
    return swap(subject), swap(text), branding._colours(swap(html_body), partner)


def app_url(partner: dict | None = None) -> str:
    """Where links in an email point: the partner's address for its clients, voyce.co.in otherwise."""
    return partners.base_url(partner) if partner else APP_URL


def send(user_id: str, key: str, kind: str, subject: str, text: str, html_body: str,
         to: str = "", partner: dict | None = None, reply_to: str = "", sender: str = "",
         headers: dict | None = None, cc: list[str] | None = None) -> bool:
    """Send once per key. Returns True only when an email actually went out. A partner's client gets it from
    the partner (its sender and reply-to); to sends to an address that has no account yet (an invite); cc sends
    the same email to more addresses (a profile's also_email), each as a recipient."""
    try:
        api_key = os.getenv("RESEND_API_KEY", "").strip()
        if not api_key:
            logger.warning(f"[notify] RESEND_API_KEY unset — skipped '{kind}' email")
            return False
        to = to or _user_email(user_id)
        if not to or _already_sent(key):
            return False
        recipients = [to] + [a for a in (cc or []) if a and a.lower() != to.lower()]
        partner = partner or (_partner_of(user_id) if user_id else None)
        if partner:
            subject, text, html_body = _in_partner_name(partner, subject, text, html_body)
        sender = partners.sender(partner) if partner else (sender or _FROM)
        reply_to = reply_to or (partner["support_email"] if partner else _REPLY_TO)
        email = {"from": sender, "to": recipients, "reply_to": reply_to, "subject": subject, "text": text, "html": html_body}
        if headers:
            email["headers"] = headers
        r = requests.post(_API_URL, timeout=15, headers={"Authorization": f"Bearer {api_key}"}, json=email)
        if not r.ok:
            logger.error(f"[notify] Resend rejected '{kind}': {r.status_code} {r.text[:200]}")
            return False
        _mark_sent(key, user_id, kind)
        logger.info(f"[notify] sent '{kind}' email ({key})")
        return True
    except Exception:
        logger.exception(f"[notify] '{kind}' email failed")
        return False


# ── Events ────────────────────────────────────────────────────────────────────

def _sources_line(sources: list) -> tuple[str, str]:
    s = [x for x in (sources or []) if x.get("url")][:2]
    if not s:
        return "", ""
    text = "Based on: " + "; ".join(f"{x.get('title') or x['url']} ({x['url']})" for x in s)
    links = ", ".join(f'<a href="{html.escape(x["url"])}" style="color:#24365e;">'
                      f'{html.escape(x.get("title") or x["url"])}</a>' for x in s)
    return text, f"Based on: {links}"


def _picture_url(pending_id: str, pend: dict, partner: dict | None) -> str:
    """A link that shows a draft's picture and nothing else (main.draft_picture), on the partner's address for its
    seats. Its token is the draft's picture_token, made here the first time; it can't open or approve the draft."""
    try:
        import secrets
        t = (pend or {}).get("picture_token") or ""
        if not t:
            t = secrets.token_urlsafe(18)
            db.pending_posts.update_one({"id": pending_id}, {"$set": {"picture_token": t}})
        return f"{app_url(partner)}/draft-picture/{t}/picture.jpg"
    except Exception:
        logger.exception("[notify] picture link failed")
        return ""


def _approve_url(pending_id: str) -> str:
    """This post's private approve page, or the queue if it has no link."""
    try:
        tok = (db.pending_posts.find_one({"id": pending_id}, {"approve_token": 1}) or {}).get("approve_token")
    except Exception:
        tok = None
    return f"{APP_URL}/approve/{tok}" if tok else _QUEUE_URL


def free_tries_line(user_id: str) -> str:
    """For a free account: how many tries are left after this draft, with Pro named on the last two. Empty otherwise."""
    try:
        import auth
        info = auth.get_gen_info(user_id)
    except Exception:
        return ""
    if info.get("plan") != "free" or info.get("limit", -1) == -1:
        return ""
    left = max(0, int(info["limit"]) - int(info.get("used", 0)))
    if left >= 2:
        return f"This is one of your free drafts: {left} free tries left after it."
    if left == 1:
        return ("One free try left after this one. Pro keeps the morning drafts coming: ₹2,999 a month in India, "
                "$49 elsewhere, cancel any time. See Pro")
    return ("That was your last free try. Pro keeps the morning drafts coming: ₹2,999 a month in India, $49 elsewhere, "
            "cancel any time. See Pro")


def post_ready(company: dict, pending_id: str, post_type: str, post_text: str,
               sources: list | None = None, held_reason: str = "", key: str = "") -> bool:
    """A post is waiting for the user's OK — either because they asked to approve
    every post, or because it failed the fact check and was held back."""
    name = company.get("name", "your profile")
    preview = (post_text or "").strip()
    if len(preview) > 700:
        preview = preview[:700].rstrip() + "…"
    src_text, src_html = _sources_line(sources)
    partner = partners.for_company(company)
    in_partner = bool(partner)
    # Say what it is in plain words ("a 10-slide carousel"), not the writer's post type ("Teardown"),
    # and show a carousel's cover: the email used to show only the caption, so a carousel looked like text.
    fmt, n_slides, tok, ig, pend = "", 0, "", {}, {}
    try:
        pend = db.pending_posts.find_one({"id": pending_id}, {"format": 1, "slide_previews": 1, "approve_token": 1,
                                                              "ig_token": 1, "ig_format": 1, "ig_slides": 1,
                                                              "ig_role": 1, "job": 1, "extra_b64": 1,
                                                              "picture_format": 1, "alt_text": 1,
                                                              "picture_token": 1}) or {}
        fmt, n_slides, tok = pend.get("format") or "", len(pend.get("slide_previews") or []), pend.get("approve_token") or ""
        ig = pend if pend.get("ig_token") else {}   # with ig_role, read below
    except Exception:
        pass
    if fmt == "carousel":
        kind, short = (f"{n_slides}-slide carousel" if n_slides else "carousel"), "carousel"
    elif fmt == "tweet_card" and pend.get("extra_b64"):
        kind, short = f"post with {1 + len(pend['extra_b64'])} photos", "post"
    elif fmt == "tweet_card":   # say what the picture is: a real photo isn't an "image card" (18 Dec 2026)
        kind = {"your_photo": "post with your photo", "then_now": "post with your photos", "work": "post with a photo of your work",
                "upload": "post with the picture you added"}.get(pend.get("picture_format") or "", "post with an image card")
        short = "post"
    else:
        kind, short = "post", "post"
    if held_reason:
        subject = f"Check this {short} before it goes out ({name})"
        intro = (f"Voyce wrote today's {kind} for {html.escape(name)}, but held it back "
                 f"instead of posting it: {html.escape(held_reason)}")
    elif in_partner:   # a seat is one person: to them, about their own post
        subject = "Today's draft is ready for your OK"
        intro = ("Your draft for today is ready. Read it, change anything you like, and tap Approve when it sounds "
                 "like you. Nothing goes out until you do.")
    else:
        subject = f"Your {short} for {name} is ready to approve"
        intro = (f"Voyce wrote today's {kind} for {html.escape(name)}. "
                 "It won't go out until you approve it.")
    paras = [intro] + ([src_html] if src_html else [])
    job = (pend or {}).get("job") if isinstance(locals().get("pend"), dict) else ""
    if job:   # the post's job in the week (growth plan, 2 Dec 2026)
        why = {"trust": "Build trust: a real moment from your week, told as it happened.",
               "authority": "Show what you know: your own take on your field.",
               "proof": "Prove it works: a real result or how you do the work."}.get(job, "")
        if why:
            paras.append(f"<b>This post's job:</b> {html.escape(why)}")
    # A story told without a real photo of them (2 Dec 2026, PLAN.md §2: real photos 1.18-1.41x a creator's usual
    # post): the email leads with the ask, and the approve page takes the upload.
    photo_ask = ""
    story = job == "trust" or post_type in STORY_LABELS
    if story and (pend or {}).get("picture_format") not in REAL_PICTURES and not held_reason and not in_partner:
        photo_ask = ("This post needs your photo. A story lands better with a real photo of you from that moment: "
                     "the session, the room, the people. On the approve page, open \"Change the picture\" and upload "
                     "one, or approve it as it is.")
        paras.insert(1, f"<b>This post needs your photo.</b> {html.escape(photo_ask.split('. ', 1)[1])}")
        subject = f"Add a photo? Your post for {name} is ready to approve"
    # A partner's client approves signed in, so the button opens Today: the approve link only showed the post
    # again before sending them there (4 Nov 2026 launch audit)
    # ...and at the draft itself: on a phone the menu and banners filled the screen above it (7 Dec 2026)
    url = app_url(partner) + f"/setup#draft-{pending_id}" if in_partner else _approve_url(pending_id)
    image = None
    # The picture or the carousel's cover. A partner's seat gets it too (18 Dec 2026: CUSP seats approved without
    # seeing it), from a picture-only link on the partner's address: a seat approves signed in, so its email never
    # carries the approve token.
    src = ""
    if fmt in ("carousel", "tweet_card") and n_slides:
        src = _picture_url(pending_id, pend, partner) if in_partner else (f"{APP_URL}/approve/{tok}/cover.jpg" if tok else "")
    if src and fmt == "carousel":
        image = (src, url, "The carousel's first slide")
        paras.append("The first slide is below. " + ("Open today's draft to see them all." if in_partner
                                                    else "All the slides are on the approve page."))
    elif src:   # a picture post shows its picture (2 Dec 2026)
        image = (src, url, (pend.get("alt_text") or "The post's picture")[:200])
    if ig and not in_partner:   # its Instagram version (1 Dec 2026)
        role = ig.get("ig_role") or "share"
        if role == "personal":
            what = "a personal post from one of your moments"
        elif role == "reel":
            what = "a reel script to film"
        else:
            what = (f"a {ig.get('ig_slides')}-slide carousel" if ig.get("ig_format") == "carousel" and ig.get("ig_slides")
                    else "a text card")
        paras.append(f"Today is an Instagram day too: {what}, with its caption and the steps to post it, on the same page.")
    ask, after = "", []
    try:
        import notes
        q = notes.question_for(company)
        if not q["status"] and not held_reason and not in_partner:
            # Under the button: optional, so it shouldn't push the post itself down the email
            after.append(f"<b>One question this week</b> (optional): {html.escape(q['text'])} Answer in a line or two "
                         "on the approve page, and Voyce builds an upcoming post around it.")
            ask = f"One question this week (optional): {q['text']} Answer on the approve page.\n\n"
    except Exception:
        pass
    try:
        import author_photos
        if not in_partner and not held_reason and author_photos.count(company.get("id", "")) == 0:
            after.append("<b>Add a few photos of yourself</b> (optional): on the dashboard, under Photos. Your posts then carry "
                         "your real photo, in your colours, instead of a typographic card. Five to eight clear ones are plenty.")
    except Exception:
        pass
    # A person's first few drafts: where to find the next ones (2 Dec 2026: Sujata's drafts were delivered to her Gmail
    # and she couldn't see them; Gmail files a new sender's automated mail under Updates, Promotions or Spam until the
    # reader moves one to the inbox).
    inbox_tip = ""
    if not in_partner:
        try:
            if db.notifications.count_documents({"user_id": company.get("user_id", ""), "kind": "post_ready"}) < FIRST_DRAFTS_TIP:
                after.insert(0, "<b>Found this in Updates, Promotions or Spam?</b> Move it to your main inbox (or tap "
                                "\"Not spam\") and add posts@notify.voyce.co.in to your contacts, so every draft reaches you.")
                inbox_tip = ("Found this in Updates, Promotions or Spam? Move it to your main inbox and add "
                             "posts@notify.voyce.co.in to your contacts, so every draft reaches you.\n\n")
        except Exception:
            pass
    # With daily posting on, tomorrow's post replaces this one (_save_pending), well before the 48 hours.
    expiry = ("If you don't approve it, it never goes out, and your next post replaces it, so stale news never goes out."
              if company.get("active") else "Posts you don't approve expire after 48 hours, so stale news never goes out.")
    free_note = free_tries_line(company.get("user_id", "")) if not in_partner else ""
    if free_note:   # a free account: tries left, and Pro on the last two (5 Dec 2026)
        after.append(html.escape(free_note).replace("See Pro", f'<a href="{APP_URL}/setup#upgrade">See Pro</a>'))
    text = (f"{html.unescape(intro)}\n\n" + (f"{photo_ask}\n\n" if photo_ask else "") + f"{preview}\n\n"
            + (f"{src_text}\n\n" if src_text else "")
            + f"Review and approve{'' if in_partner else ' (no login needed)'}: {url}\n\n" + ask + inbox_tip + expiry
            + (f"\n\n{free_note} {APP_URL}/setup#upgrade" if free_note else ""))
    body = _layout("Ready for your OK" if not held_reason else "Held for your review",
                   paras, button=("Open today's draft" if in_partner else "Review and approve", url),
                   quote=preview, footer=expiry, partner=partner, image=image, after=after)
    return send(company.get("user_id", ""), key or f"ready:{pending_id}", "post_ready", subject, text, body,
                cc=also_emails(company))


REMIND_AFTER_HOURS = (10, 22)   # one nudge in this window, before tomorrow's post replaces it at about 24


def approval_reminders() -> int:
    """One nudge per held post, 10-22 hours after the email: a daily profile's next post replaces it
    at about 24 hours, and anything else expires at 48.

    Only for a profile whose owner turned it on (companies.evening_reminder, Settings; 7 Dec 2026). It used to go to
    everyone, so each draft came with a second email the same evening. A CUSP seat asked for one email a day at
    most, and the record agrees: 113 reminders in 45 days, 6 approvals after one, all from one person."""
    from autonomous import PENDING_TTL_HOURS
    now = datetime.now()
    newest = (now - timedelta(hours=REMIND_AFTER_HOURS[0])).isoformat()
    oldest = (now - timedelta(hours=REMIND_AFTER_HOURS[1])).isoformat()
    sent = 0
    try:
        items = list(db.pending_posts.find({"status": "pending", "created_at": {"$lt": newest, "$gt": oldest}},
                                           {"_id": 0, "id": 1, "user_id": 1, "company_id": 1, "company_name": 1,
                                            "post_type": 1, "post_text": 1, "created_at": 1}))
    except Exception:
        logger.exception("[notify] reminder sweep failed")
        return 0
    for p in items:
        name = p.get("company_name") or "your profile"
        co = db.companies.find_one({"id": p.get("company_id", "")},
                                   {"_id": 0, "active": 1, "also_email": 1, "evening_reminder": 1}) or {}
        if co.get("evening_reminder") is not True:
            continue
        daily = bool(co.get("active"))
        left = timedelta(hours=24 if daily else PENDING_TTL_HOURS) - (now - datetime.fromisoformat(p["created_at"]))
        hours = max(1, int(left.total_seconds() // 3600))
        preview = (p.get("post_text") or "").strip()
        preview = preview[:400].rstrip() + ("…" if len(preview) > 400 else "")
        url = _approve_url(p["id"])
        kind = html.escape(p.get("post_type") or "post")
        partner = _partner_of(p.get("user_id", ""))
        if partner:   # a seat: to the client about their own draft, and straight to it in Today (as post_ready)
            url = app_url(partner) + f"/setup#draft-{p['id']}"
            subject = "Your draft is still waiting for your OK"
            when = ("Your next draft replaces it on your next posting day" if daily   # not always tomorrow (Mon/Wed/Fri)
                    else f"It expires in about {hours} hours")
            intro = f"Your draft is still waiting. {when}, so approve it before then if you want it on LinkedIn."
        elif daily:
            subject = f"Your post for {name} is still waiting"
            intro = (f"Voyce's {kind} for {html.escape(name)} is still waiting for your OK. Your next post replaces "
                     f"it on your next posting day, so approve it before then if you want it on LinkedIn.")
        else:
            subject = f"Your post for {name} expires in {hours} hours"
            intro = (f"Voyce's {kind} for {html.escape(name)} is still waiting. "
                     f"If you don't approve it in the next {hours} hours, it won't go out.")
        no_login = "" if db.users.find_one({"id": p.get("user_id", ""), "partner_id": {"$nin": [None, ""]}},
                                           {"_id": 1}) else " (no login needed)"   # partner clients approve signed in
        text = f"{html.unescape(intro)}\n\n{preview}\n\nReview and approve{no_login}: {url}"
        body = _layout("Still waiting for your OK", [intro],
                       button=("Open today's draft" if partner else "Review and approve", url), quote=preview,
                       footer="This is the only reminder for this post. You turned these reminders on; switch them "
                              "off any time in Settings.", partner=partner)
        if send(p.get("user_id", ""), f"remind:{p['id']}", "approval_reminder", subject, text, body, cc=also_emails(co)):
            sent += 1
    return sent


# Errors already written for people: LinkedIn's (linkedin.describe_api_failure) and our own.
_PLAIN_ERRORS = ("LinkedIn", "Carousel", "Image", "Person ID")


def _plain_reason(error: str) -> str:
    """Why a run failed, in words the customer can use. Raw API errors (a Claude 529 with its JSON,
    a timeout) are logged, not emailed."""
    reason = (error or "").strip()
    if reason.startswith(_PLAIN_ERRORS):
        return reason[:240] + ("…" if len(reason) > 240 else "")
    logger.warning(f"[notify] run failed: {reason[:500]}")
    low = reason.lower()
    if any(k in low for k in ("overloaded", "529", "429", "503", "rate limit", "quota", "resource_exhausted", "busy")):
        return "the AI that writes your posts was overloaded at that moment. Nothing was published."
    if "timed out" in low or "timeout" in low:
        return "writing it took too long and was stopped. Nothing was published."
    return "something went wrong on our side while writing it. Nothing was published, and we've logged the details."


def post_failed(company: dict, error: str, local_day: str) -> bool:
    """Today's run produced nothing on LinkedIn. One email per profile per day."""
    name = company.get("name", "your profile")
    uid = company.get("user_id", "")
    if "LinkedIn not connected" in (error or "") and company.get("li_conn"):
        # The profile posts to someone else's LinkedIn (a client's): they have to
        # reconnect, through a fresh invite link from the owner.
        bucket = datetime.now().toordinal() // 3
        subject = f"{name} needs its LinkedIn reconnected"
        intro = (f"Today's post for {html.escape(name)} couldn't go out: the LinkedIn account connected to "
                 "this profile has expired or was disconnected. LinkedIn asks every app to reconnect about "
                 "every 60 days.")
        nxt = "Open the profile in Voyce, create a new invite link, and send it to them to reconnect."
        text = f"{html.unescape(intro)}\n\n{nxt}\n\nOpen Voyce: {_QUEUE_URL}"
        body = _layout("A profile's LinkedIn needs reconnecting", [intro, nxt], button=("Open Voyce", _QUEUE_URL))
        return send(uid, f"li_reconnect:{company.get('li_conn')}:{bucket}", "li_reconnect", subject, text, body)
    if "LinkedIn not connected" in (error or ""):
        # One reminder every few days, not one per profile per day.
        bucket = datetime.now().toordinal() // 3
        subject = "Reconnect LinkedIn so Voyce can keep posting"
        intro = (f"Today's post for {html.escape(name)} couldn't go out because your LinkedIn "
                 "connection has expired or was removed. LinkedIn asks every app to reconnect "
                 "about every 60 days. It takes about ten seconds.")
        text = f"{html.unescape(intro)}\n\nReconnect: {_QUEUE_URL}"
        body = _layout("Your LinkedIn connection needs a refresh", [intro],
                       button=("Reconnect LinkedIn", _QUEUE_URL))
        return send(uid, f"li_reconnect:{uid}:{bucket}", "li_reconnect", subject, text, body)
    subject = f"Today's post for {name} didn't go out"
    reason = _plain_reason(error)
    intro = (f"Voyce tried to write today's post for {html.escape(name)}, but it failed: "
             f"<em>{html.escape(reason)}</em>")
    button = "✎ Write now" if company.get("approval_mode") else "▶ Post now"
    nxt = (f"You can try again with <strong>{button}</strong> on the profile in Settings, "
           "or it will run again at the next scheduled time.")
    text = f"{html.unescape(intro)}\n\n{html.unescape(nxt)}\n\nOpen Voyce: {_QUEUE_URL}"
    body = _layout("A post didn't go out", [intro, nxt], button=("Open Voyce", _QUEUE_URL))
    return send(uid, f"failed:{company.get('id')}:{local_day}", "post_failed", subject, text, body)


def delivery_check(company: dict, post_text: str = "", key: str = "", in_today: bool = True) -> bool:
    """LinkedIn didn't confirm a post Voyce sent (it may or may not be live). Ask the author to check, never "try
    again": a second send could post it twice (15 Dec 2026 audit: a held post said nothing, and an automatic one got
    the "didn't go out, use Post now" email). in_today: the draft waits in Today with its two buttons; else (an
    automatic post, no draft) the text is in the email to post by hand if it's missing."""
    name = company.get("name", "your profile")
    partner = partners.for_company(company)
    url = app_url(partner) + "/setup"
    subject = f"Check LinkedIn: did today's post for {name} go out?"
    intro = (f"Voyce sent today's post for {html.escape(name)}, but LinkedIn didn't confirm it, so we can't tell "
             "whether it went out.")
    nxt = ("Open your LinkedIn activity. If the post is there, you're done. If it isn't, open Today in Voyce and tap "
           "<strong>It's not there, post it</strong>." if in_today else
           "Open your LinkedIn activity. If the post is there, you're done. If it isn't, copy it from below and post "
           "it on LinkedIn yourself.")
    why = "Voyce won't send it again on its own, so it can't appear twice."
    preview = (post_text or "").strip()[:600]
    nxt_text = html.unescape(nxt).replace("<strong>", '"').replace("</strong>", '"')
    text = (f"{html.unescape(intro)}\n\n{nxt_text} {why}"
            + (f"\n\n{preview}" if preview else "") + f"\n\nOpen Voyce: {url}")
    body = _layout("Check LinkedIn for today's post", [intro, nxt + " " + why], button=("Open Voyce", url),
                   quote=preview, partner=partner)
    return send(company.get("user_id", ""), key or f"unknown:{company.get('id')}", "delivery_check", subject, text,
                body, cc=also_emails(company))


def client_connected(company: dict, li_name: str = "") -> bool:
    """Someone connected their LinkedIn to one of the owner's profiles."""
    uid = company.get("user_id", "")
    prof = company.get("name", "your profile")
    who = li_name or "The person you invited"
    subject = f"{who} connected their LinkedIn to {prof}"
    intro = (f"{html.escape(who)} connected their LinkedIn account to the Voyce profile "
             f"<strong>{html.escape(prof)}</strong>. Posts for this profile will now publish to their LinkedIn.")
    nxt = ("If daily posting is set to ask first, you'll approve each post before it goes out. "
           "You can switch the profile back to your own LinkedIn at any time.")
    text = f"{html.unescape(intro).replace('<strong>', '').replace('</strong>', '')}\n\n{nxt}\n\nOpen Voyce: {_QUEUE_URL}"
    body = _layout("A LinkedIn account was connected", [intro, nxt], button=("Open Voyce", _QUEUE_URL))
    return send(uid, f"client_connected:{company.get('id')}:{datetime.now().isoformat()[:16]}",
                "client_connected", subject, text, body)


def _autopay(uid: str) -> dict | None:
    """The user's autopay as the dashboard sees it (payments.autopay_info), or None."""
    try:
        import payments
        return payments.autopay_info(uid)
    except Exception:
        return None


def _long_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


def pro_started(user_id: str, until: str, months: int = 1) -> bool:
    """Right after a payment (28 Dec 2026: paying started nothing and said nothing). When drafts are already on, the date
    of the next one; otherwise the one step left. Three or six months paid ahead also get the set-up call and the
    30-day refund in writing (29 Dec 2026). Once per paid period."""
    from autonomous import next_draft
    u = db.users.find_one({"id": user_id}, {"_id": 0, "name": 1}) or {}
    cos = list(db.companies.find({"user_id": user_id}, {"_id": 0}))
    on = next((c for c in cos if c.get("active")), None)
    nxt = next_draft(on) if on else None
    paid = f"Your payment went through, and Pro is on until {_long_date(until)}."
    if months > 1:
        paid += " It was one payment, so nothing is charged again. I'll remind you before it ends."
    if nxt:
        subject = f"You're on Pro. Next draft: {nxt['label']}"
        paras = [_hi(u), paid, f"Your next draft comes on <b>{nxt['label']} at {nxt['time']}</b>, to this address. Read it, change "
                 "anything, and tap Approve. Nothing is posted without your tap." if on.get("approval_mode") else
                 f"Your next post goes out on <b>{nxt['label']} at {nxt['time']}</b>."]
        button = ("Open Voyce", f"{APP_URL}/setup")
    else:
        subject = "You're on Pro. One step left: choose your days"
        paras = [_hi(u), paid, "<b>One step left.</b> Choose the days and the time your drafts should come. Three mornings a week "
                 "is what we suggest to start. It takes a minute."]
        button = ("Choose my days", f"{APP_URL}/setup?start=1")
    if months > 1:
        import payments
        paras.append("<b>Your set-up call.</b> Reply with two times that suit you this week and I'll call you for 30 minutes. "
                     "I'll ask about ten moments from your work and for a few of your photos, so your drafts start from "
                     "things only you could write.")
        paras.append(f"If Voyce isn't for you, tell me within {payments.REFUND_DAYS} days and I'll refund the months you haven't used.")
    paras.append("If anything looks wrong, reply to this email. It comes straight to me. Rishav, Voyce")
    plain = "\n\n".join(html.unescape(re.sub(r"<[^>]+>", "", p)) for p in paras) + f"\n\n{button[0]}: {button[1]}"
    return send(user_id, f"pro_started:{user_id}:{until[:10]}", "pro_started", subject, plain, _layout("You're on Pro", paras, button=button))


def setup_call_due(user_id: str, until: str, months: int, amount: int) -> bool:
    """To the team: someone paid for 3 or 6 months, which includes a set-up call. Without this nobody would know to call."""
    u = db.users.find_one({"id": user_id}, {"_id": 0, "name": 1, "email": 1}) or {}
    who, by = u.get("name") or u.get("email") or user_id, datetime.now() + timedelta(days=2)
    return ops_alert(f"setup_call:{user_id}:{until[:10]}", f"Set-up call: {who} took {months} months",
                     f"{who} ({u.get('email', '')}) paid ₹{amount // 100:,} for {months} months of Pro, to {_long_date(until)}.\n\n"
                     "Their plan includes a 30-minute set-up call: ten moments from their work and a few photos, saved as notes on "
                     f"their profile. They've been asked to reply with two times. If you haven't heard by {by.day} {by.strftime('%B')}, "
                     "message them.")


def autopilot_paused(company: dict, reason: str = "") -> bool:
    """Autopilot is still switched on but can't run — usually the Pro pass ended."""
    uid = company.get("user_id", "")
    p = _partner_of(uid)
    if reason == "unanswered":   # five drafts with no tap (main._scheduled_run, 28 Nov 2026)
        name = company.get("name") or "your profile"
        url = (app_url(p) if p else APP_URL) + ("/setup#profiles" if p else "/setup")   # the card there asks why and starts them again
        intro = (f"The last five drafts for {name} went out without an approve or a skip, so Voyce has paused them "
                 "rather than keep writing posts nobody reads. Nothing is lost: your profile, voice and week are saved.")
        nxt = ("If they weren't right, tell Voyce why in one tap and the next ones change. When you're ready, start them "
               "again there too, on the days you want. Or just reply to this email.")
        return send(uid, f"paused:unanswered:{uid}:{company.get('id', '')}:{datetime.now().date().isoformat()}",
                    "autopilot_paused", f"Voyce paused the daily posts for {name}", f"{intro}\n\n{nxt}\n\n{url}",
                    _layout("Daily posts paused", [intro, nxt], button=("Turn them back on" if p else "Say why, or start again", url), partner=p))
    try:
        u = db.users.find_one({"id": uid}, {"plan_expires_at": 1, "plan": 1, "pass_refill_from": 1}) or {}
    except Exception:
        u = {}
    marker = (u.get("plan_expires_at") or "free")[:10]
    if not p and reason != "unanswered" and (u.get("plan") or "free") == "free" and not u.get("plan_expires_at"):
        # a free account's tries are used (5 Dec 2026: free morning drafts); it never had Pro, so nothing "ended"
        intro = ("You've used your 5 free tries, so Voyce has stopped writing your morning drafts. Your profile, "
                 "voice and days are all saved.")
        nxt = ("Pro keeps the drafts coming on the days you choose: ₹2,999 a month in India ($49 elsewhere), cancel any "
               "time, or ₹7,999 for three months ($129) with a set-up call.")
        return send(uid, f"paused:free:{uid}", "autopilot_paused", "Your free tries are used; here's what Pro adds",
                    f"{intro}\n\n{nxt}\n\n{APP_URL}/setup#upgrade",
                    _layout("Your free tries are used", [intro, nxt], button=("See Pro", f"{APP_URL}/setup#upgrade")))
    if p:
        refill = partners.next_month_start()
        when = f"{refill.day} {refill.strftime('%b')}"
        intro = (f"You've used this month's {p['drafts_per_seat']} drafts, so {p['brand']} has paused your daily posts "
                 f"until {when}. Your profile and voice are all still saved.")
        nxt = f"They start again on {when} by themselves. Need more before then? Ask {p['company_short']}."
        url = app_url(p) + "/setup"
        return send(uid, f"paused:month:{uid}:{partners.month_key()}", "autopilot_paused", f"{p['brand']} is paused until {when}",
                    f"{intro}\n\n{nxt}\n\n{url}", _layout("Daily posts paused", [intro, nxt], button=(f"Open {p['brand']}", url),
                                                        partner=p))
    subject = "Voyce autopilot is paused"
    ap = _autopay(uid)
    if reason == "pass_limit" and ap and ap.get("on") and ap.get("next_charge_at"):
        r = datetime.fromisoformat(ap["next_charge_at"])
        when = f"{r.day} {r.strftime('%b')}"
        intro = ("You've used all the generations in this month's Pro plan, so Voyce has paused "
                 "your daily posts. Your profiles, voice and schedule are all still saved.")
        nxt = f"They start again on {when}, when your plan renews by itself."
        return send(uid, f"paused:pass_limit:{uid}:{marker}", "autopilot_paused", subject,
                    f"{intro}\n\n{nxt}\n\n{_QUEUE_URL}",
                    _layout("Autopilot is paused", [intro, nxt], button=("Open Voyce", _QUEUE_URL)))
    if reason == "pass_limit" and u.get("pass_refill_from"):   # 3 or 6 months paid ahead: the allowance comes back by itself
        import auth
        refill = auth.get_gen_info(uid).get("refills_at") or ""
        if refill:
            r = datetime.fromisoformat(refill)
            when = f"{r.day} {r.strftime('%b')}"
            intro = ("You've used this month's generations, so Voyce has paused your daily posts. "
                     "Your profiles, voice and schedule are all still saved.")
            nxt = f"They start again on {when}, when the next month of your plan begins. There's nothing to pay."
            return send(uid, f"paused:pass_limit:{uid}:{refill[:10]}", "autopilot_paused", subject,
                        f"{intro}\n\n{nxt}\n\n{_QUEUE_URL}",
                        _layout("Autopilot is paused", [intro, nxt], button=("Open Voyce", _QUEUE_URL)))
    if reason != "pass_limit" and ap and ap.get("status") == "halted":
        intro = ("Your monthly payment for Voyce Pro didn't go through, so Pro has ended and Voyce has "
                 "stopped writing your daily posts. Your profiles, voice and schedule are all still saved.")
        nxt = "Restart Pro from Settings, and posting picks up again at the next scheduled time."
        return send(uid, f"paused:halted:{uid}:{marker}", "autopilot_paused", "Your Voyce Pro payment didn't go through",
                    f"{intro}\n\n{nxt}\n\n{_QUEUE_URL}",
                    _layout("Your payment didn't go through", [intro, nxt], button=("Restart Pro", _QUEUE_URL)))
    if reason == "pass_limit":
        intro = ("You've used all the generations included in this month of Pro, so Voyce has paused "
                 "your daily posts. Your profiles, voice and schedule are all still saved.")
        nxt = "Renew any time to get more — renewing early adds to the days you have left."
    else:
        intro = ("Your Pro has ended, so Voyce has stopped writing your posts. "
                 "Your profiles, voice and schedule are all still saved.")
        nxt = "Renew any time and posting picks up again at the next scheduled time."
    text = f"{intro}\n\n{nxt}\n\nRenew: {_QUEUE_URL}"
    body = _layout("Autopilot is paused", [intro, nxt], button=("Renew Pro", _QUEUE_URL))
    return send(uid, f"paused:{reason or 'expired'}:{uid}:{marker}", "autopilot_paused", subject, text, body)


def sweep_expiries():
    """Daily: warn before the two things that silently stop autopilot — the
    LinkedIn connection (~60 days) and the Pro pass — while there's time to act."""
    import linkedin as li
    now = datetime.now()
    try:
        users = list(db.users.find({}, {"_id": 0, "id": 1, "plan": 1, "plan_expires_at": 1, "pass_term": 1}))
        active_owners = {c.get("user_id") for c in db.companies.find({"active": True}, {"user_id": 1})}
    except Exception:
        logger.exception("[notify] expiry sweep could not read users")
        return
    for u in users:
        uid = u.get("id")
        if not uid:
            continue
        try:
            # LinkedIn token: only matters to someone whose autopilot is on.
            if uid in active_owners:
                exp = li.token_expires_at(uid)
                if exp:
                    exp_naive = exp.astimezone().replace(tzinfo=None) if exp.tzinfo else exp
                    days = (exp_naive - now).days
                    if 0 <= days <= 7:
                        when = "tomorrow" if days <= 1 else f"in {days} days"
                        intro = (f"Your LinkedIn connection expires {when}. After that, Voyce can't publish "
                                 "for you until you reconnect. Reconnecting now takes about ten seconds.")
                        send(uid, f"li_expiring:{uid}:{exp_naive.date().isoformat()}", "li_expiring",
                             f"Your LinkedIn connection expires {when}",
                             f"{intro}\n\nReconnect: {_QUEUE_URL}",
                             _layout("Reconnect LinkedIn before it expires", [intro],
                                     button=("Reconnect LinkedIn", _QUEUE_URL)))
            # Pro ending: a pass bought before autopay never renews by itself, and autopay that was
            # turned off doesn't either. Autopay that's on renews by itself, and Razorpay tells the
            # buyer before each charge, so there's nothing to warn about.
            ap = _autopay(uid) if u.get("plan") == "pro" else None
            if u.get("plan") == "pro" and u.get("plan_expires_at") and not (ap and ap.get("on")):
                pexp = datetime.fromisoformat(u["plan_expires_at"])
                if pexp.tzinfo:
                    pexp = pexp.astimezone().replace(tzinfo=None)
                left = pexp - now
                for limit, tag in ((timedelta(days=1), "1"), (timedelta(days=5), "5")):
                    if timedelta(0) <= left <= limit:
                        when = "tomorrow" if tag == "1" else f"on {pexp.strftime('%b')} {pexp.day}"
                        intro = (f"Your Voyce Pro ends {when}. Autopay is off, so autopilot stops then unless "
                                 "you restart Pro. Restarting early adds to the days you have left." if ap else
                                 f"Your Voyce Pro ends {when}. It doesn't renew by itself, so autopilot "
                                 "stops then unless you renew. Renewing early adds to the days you have left.")
                        long_plan = {"quarter": "three months", "half": "six months"}.get(u.get("pass_term") or "")
                        if long_plan:   # paid once (29 Dec 2026): nothing renews, whatever an old autopay says
                            intro = (f"Your {long_plan} of Voyce Pro end {when}. It was one payment, so nothing is charged "
                                     "again, and your drafts stop then unless you choose a plan. Doing it now adds to "
                                     "the days you have left.")
                        what, act = ("Pro", "Restart Pro") if ap and not long_plan else ("Pro", "Renew Pro")
                        send(uid, f"pro_exp{tag}:{uid}:{pexp.date().isoformat()}", f"pro_expiring_{tag}",
                             f"Your Voyce {what} ends {when}",
                             f"{intro}\n\n{act}: {_QUEUE_URL}",
                             _layout(f"Your {what} is ending", [intro], button=(act, _QUEUE_URL)))
                        break
        except Exception:
            logger.exception(f"[notify] expiry sweep failed for {uid}")

    # Profiles that post to someone else's LinkedIn: warn the owner before that
    # connection lapses, so they can send a fresh invite in time.
    try:
        profile_conns = list(db.companies.find({"active": True, "li_conn": {"$exists": True}},
                                               {"_id": 0, "id": 1, "name": 1, "user_id": 1, "li_conn": 1}))
    except Exception:
        logger.exception("[notify] expiry sweep could not read profile connections")
        return
    for c in profile_conns:
        try:
            conn, uid = c.get("li_conn"), c.get("user_id")
            exp = li.token_expires_at(conn) if conn else None
            if not exp or not uid:
                continue
            exp_naive = exp.astimezone().replace(tzinfo=None) if exp.tzinfo else exp
            days = (exp_naive - now).days
            if 0 <= days <= 7:
                when = "tomorrow" if days <= 1 else f"in {days} days"
                prof = c.get("name", "a profile")
                intro = (f"The LinkedIn account connected to {html.escape(prof)} expires {when}. After that, "
                         "Voyce can't publish for this profile. Send them a new invite link from the profile "
                         "card so they can reconnect.")
                send(uid, f"li_expiring:{conn}:{exp_naive.date().isoformat()}", "li_expiring",
                     f"{prof}: LinkedIn connection expires {when}",
                     f"{html.unescape(intro)}\n\nOpen Voyce: {_QUEUE_URL}",
                     _layout("A profile's LinkedIn connection is expiring", [intro],
                             button=("Open Voyce", _QUEUE_URL)))
        except Exception:
            logger.exception(f"[notify] profile connection sweep failed for {c.get('id')}")


# ── The first week of a free account ──────────────────────────────────────────
# Three short notes from Rishav: an hour after sign-up, on day 2 and on day 5. Only to free Voyce accounts made
# since WELCOME_SINCE (never a partner's client), at most one a day, none after day 14, each with a link that
# stops them. A late sweep sends only the latest note that is due, never the ones it missed.
WELCOME_SINCE   = os.getenv("WELCOME_SINCE", "2026-11-06")
_WELCOME_FROM   = os.getenv("WELCOME_FROM", "Rishav from Voyce <rishav@notify.voyce.co.in>")
_WELCOME_REPLY  = os.getenv("WELCOME_REPLY_TO", "rishav@voyce.co.in")
_WELCOME_STEPS  = ((1, timedelta(hours=1)), (2, timedelta(days=2)), (3, timedelta(days=5)))
_WELCOME_LAST_DAY = 14


def _stop_url(user: dict) -> str:
    """The user's own link that turns these notes off (main.emails_stop), made the first time it's needed."""
    import secrets
    token = user.get("email_token")
    if not token:
        token = secrets.token_urlsafe(18)
        db.users.update_one({"id": user["id"], "email_token": {"$exists": False}}, {"$set": {"email_token": token}})
        token = (db.users.find_one({"id": user["id"]}, {"email_token": 1}) or {}).get("email_token", token)
    return f"{APP_URL}/emails/stop?t={token}"


def _welcome_note(user: dict, step: int) -> tuple[str, str, list[str], tuple[str, str]]:
    """Subject, heading, paragraphs (HTML) and button for one note."""
    import payments
    word = ((user.get("name") or "").split() or [""])[0]
    hi = f"Hi {html.escape(word)}," if word.isalpha() else "Hi,"
    wrote = int(user.get("gens_used") or 0) > 0
    if step == 1 and not wrote:
        return ("Your first Voyce post takes about a minute", "Your first post takes about a minute",
                [f"{hi} thanks for signing up to Voyce.",
                 "Tell it what you post about and it writes a post you can edit and publish, usually from a recent "
                 "story in your field. Paste two or three of your own LinkedIn posts when it asks, and it writes "
                 "in your words and rhythm instead of AI's."],
                ("Write my first post", f"{APP_URL}/tool"))
    if step == 1:
        has_voice = db.companies.find_one({"user_id": user["id"], "linkedin_top_posts.0": {"$exists": True}},
                                          {"_id": 1}) is not None
        tip = ("If anything in it didn't sound like you, turn it into a rule. In Settings, open your profile and "
               "write it under <b>Key facts &amp; rules</b>: \"no question at the end\", \"never say leverage\", "
               "\"under 150 words\". Every post after that follows them." if has_voice else
               "The biggest thing you can do for the next one: give Voyce three of your own LinkedIn posts. In "
               "Settings, open your profile and paste them, or upload <b>Screenshots</b> of them straight from your "
               "phone. It learns how long your sentences run, the words you use and how you open and close.")
        return ("Getting your next post closer to your voice", "Getting your next post closer to your voice",
                [f"{hi} you've written your first post with Voyce.", tip],
                ("Open Settings", f"{APP_URL}/setup#profiles"))
    if step == 2:
        return ("Why Voyce doesn't write like ChatGPT", "Why it doesn't read like ChatGPT",
                [f"{hi} a quick note on what Voyce does differently.",
                 "Ask ChatGPT for a LinkedIn post and you get the average post on that topic: the same hooks, the "
                 "same closing question, the same words people now skip past.",
                 "Voyce starts from you: the posts you've given it, your topics and your rules. Then it writes about "
                 "something that actually happened in your field, so the post has something new to say."],
                ("Write a post", f"{APP_URL}/tool"))
    try:
        drafts_on = db.companies.count_documents({"user_id": user.get("id", ""), "active": True}) > 0
    except Exception:
        drafts_on = True
    if wrote and not drafts_on and step == 3 and int(user.get("gens_used") or 0) < 5:
        return ("Get your next drafts by email, free", "Your next drafts can come to you",
                [f"{hi} so far you've used Voyce by hand. It can also write for you on the days you choose and email you each "
                 "draft to approve. Your free tries cover the first ones.",
                 "Choose your days and time, and the first one comes on the next of those days. Nothing is posted without "
                 "your tap, and you can switch it off any time.",
                 "If Voyce isn't right for you, a one-line reply telling me why would help me a lot."],
                ("Choose my days", f"{APP_URL}/setup?start=1"))
    if not wrote:
        return ("Your free posts are still here", "Your free posts are still here",
                [f"{hi} you signed up to Voyce a few days ago but haven't written a post yet.",
                 "It takes about a minute: tell it what you post about, and it writes one you can edit and "
                 "publish. If something got in the way, reply and tell me. I'll fix it or walk you through it."],
                ("Write my first post", f"{APP_URL}/tool"))
    # Pro has renewed monthly by autopay since 21 Nov 2026; this note said "never auto-charges" until 5 Dec 2026
    if user.get("signup_country") == "IN":
        price = (f"Pro is ₹{payments.PRO_PRICE_AMOUNT_IN // 100:,} a month by UPI Autopay or card, with "
                 f"{payments.INDIA_PASS_GENERATIONS} posts, carousels or images a month (three posts a week use about 13). "
                 f"Three months is ₹{payments.LONG_PLANS['quarter']['in'] // 100:,}, paid once, with a 30-minute set-up call with me.")
    else:
        price = (f"Pro is $49 a month, charged in rupees (about ₹{payments.PRO_PRICE_AMOUNT // 100:,}). Three months is "
                 f"${payments.LONG_PLANS['quarter']['usd']}, paid once, with a 30-minute set-up call with me.")
    try:
        armed = db.companies.count_documents({"user_id": user.get("id", ""), "active": True}) > 0
    except Exception:
        armed = False
    if armed:   # already on morning drafts (free since 5 Dec 2026): what Pro adds beyond the free ones
        return ("Your morning drafts, and what comes after them", "After your free drafts",
                [f"{hi} your morning drafts are on their way on the days you chose. Each one comes with the news it's "
                 "based on; tap Approve, change it, or skip it.",
                 "The free plan covers your first few. " + price + " The monthly plan renews by itself; turn autopay off in Settings any "
                 "time and you won't be charged again.",
                 "If the drafts aren't right, a one-line reply telling me what's off would help me a lot."],
                ("See Pro", f"{APP_URL}/setup#upgrade"))
    return ("A post in your inbox on your days", "What Pro adds",
            [f"{hi} so far you've used Voyce by hand. Pro turns it into a habit you don't have to remember.",
             "On the days you choose (three mornings a week by default), at the time you pick, Voyce writes that "
             "day's post and emails it to you. Read it on your phone, edit it if you like, tap Approve, and it's on "
             "LinkedIn. Nothing is posted without your tap.",
             price + " The monthly plan renews by itself; turn autopay off in Settings any time and you won't be charged again.",
             "If Voyce isn't right for you, a one-line reply telling me why would help me a lot."],
            ("See Pro", f"{APP_URL}/setup#upgrade"))


def _welcome(user: dict, step: int) -> bool:
    subject, heading, paras, button = _welcome_note(user, step)
    stop = _stop_url(user)
    footer = ("Rishav, founder of Voyce. Reply any time; I read every reply.<br>"
              f"Don't want these first-week notes? <a href=\"{html.escape(stop)}\" style=\"color:#7a8190;\">Stop them</a>.")
    plain = "\n\n".join(html.unescape(re.sub(r"<[^>]+>", "", p)) for p in paras)
    text = (f"{plain}\n\n{button[0]}: {button[1]}\n\n— Rishav, founder of Voyce. Reply any time; I read every reply."
            f"\n\nStop these first-week notes: {stop}")
    return send(user["id"], f"welcome{step}:{user['id']}", f"welcome_{step}", subject, text,
                _layout(heading, paras, button=button, footer=footer),
                sender=_WELCOME_FROM, reply_to=_WELCOME_REPLY,
                headers={"List-Unsubscribe": f"<{stop}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"})


def welcome_sweep() -> int:
    """Every 30 minutes: the first-week note each new free account is due, if any."""
    now = datetime.now()
    since = max(WELCOME_SINCE, (now - timedelta(days=_WELCOME_LAST_DAY)).isoformat())
    try:
        users = list(db.users.find(
            {"plan": "free", "partner_id": {"$in": [None, ""]}, "welcome_off": {"$ne": True},
             "email": {"$nin": [None, ""]}, "created_at": {"$gte": since}},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "created_at": 1, "gens_used": 1, "signup_country": 1,
             "email_token": 1}))
    except Exception:
        logger.exception("[notify] welcome sweep could not read users")
        return 0
    sent = 0
    for u in users:
        try:
            age = now - datetime.fromisoformat(str(u["created_at"])[:19])
            due = [n for n, after in _WELCOME_STEPS if age >= after]
            if not due:
                continue
            keys = [f"welcome{n}:{u['id']}" for n, _ in _WELCOME_STEPS]
            done = list(db.notifications.find({"_id": {"$in": keys}}, {"_id": 1, "sent_at": 1}))
            sent_steps = [int(d["_id"].split(":")[0][len("welcome"):]) for d in done]
            if sent_steps and max(due) <= max(sent_steps):
                continue
            last = max((datetime.fromisoformat(d["sent_at"]) for d in done if d.get("sent_at")), default=None)
            if last and now - last < timedelta(hours=20):
                continue   # one a day at most
            if _welcome(u, max(due)):
                sent += 1
        except Exception:
            logger.exception(f"[notify] welcome note failed for {u.get('id')}")
    return sent


# ── A partner's own emails (partner_panel.py) ─────────────────────────────────

def partner_invite(partner: dict, invite: dict, link: str, inviter: str = "") -> bool:
    """A partner's team invited someone to a seat. The link is theirs alone, for 14 days."""
    brand, firm = partner["brand"], partner["company_short"]
    first = (invite.get("name") or "").split(" ")[0]
    hello = f"Hi {html.escape(first)}," if first else "Hello,"
    intro = (f"{html.escape(inviter or firm)} has invited you to <strong>{html.escape(brand)}</strong>, "
             f"{html.escape(firm)}'s LinkedIn writing studio. It drafts posts in your own voice from your experience "
             "and this week's news in your field, and nothing goes out until you approve it.")
    nxt = (f"Create your account with this email address ({html.escape(invite['email'])}). "
           "The link is yours alone and works for 14 days.")
    text = f"{hello}\n\n{html.unescape(intro).replace('<strong>', '').replace('</strong>', '')}\n\n{html.unescape(nxt)}\n\n{link}"
    body = _layout(f"You're invited to {brand}", [hello, intro, nxt], button=("Accept the invite", link),
                   footer=f"{html.escape(partner['brand_full'])} · powered by Voyce", partner=partner)
    return send("", f"partner_invite:{invite['id']}", "partner_invite", f"{inviter or firm} invited you to {brand}",
                text, body, to=invite["email"], partner=partner)


def partner_reminder(partner: dict, user: dict, waiting: int, sent_by: str = "", step: str = "",
                     first_line: str = "") -> bool:
    """A partner's team nudged a client. The email asks for the one thing the client needs next (the panel's
    "Next step", partner_panel._next_step). At most one a day."""
    brand, firm = html.escape(partner["brand"]), partner["company_short"]
    who = html.escape(sent_by or firm)
    url = app_url(partner) + "/setup"
    n = f"{waiting} draft{'s' if waiting != 1 else ''}"
    if step == "setup":
        subject, heading = f"Finish setting up {partner['brand']}", "One step left"
        intro = (f"A note from {who}: tell {brand} what you write about, and it drafts your first post in about a "
                 "minute. Nothing goes out until you approve it.")
    elif step == "drafts_off":
        subject, heading = "Turn on your morning drafts", "Your morning drafts are off"
        intro = (f"A note from {who}: turn on morning drafts in Settings and {brand} emails you one draft each "
                 "morning to read and approve. Nothing goes out until you do.")
    elif step == "linkedin":
        subject, heading = f"Connect LinkedIn to publish your {partner['brand']} posts", "Connect your LinkedIn"
        intro = (f"A note from {who}: connect your LinkedIn once, so {brand} can publish the posts you approve. "
                 "It uses LinkedIn's own sign-in, and nothing goes out until you tap Approve.")
    elif waiting:
        subject, heading = f"{n.capitalize()} waiting in {partner['brand']}", f"{n.capitalize()} waiting for you"
        quoted = f' "{html.escape(first_line)}"' if first_line else ""
        intro = (f"Your post{quoted} is waiting for your OK. Read it, change anything you like, and tap Approve "
                 "when it sounds like you. It goes out only when you do." if waiting == 1 else
                 f"You have {n} waiting in {brand}. Read them, change anything you like, and tap Approve when they "
                 "sound like you.")
    else:
        subject, heading = f"Your {partner['brand']} posts", f"Your {partner['brand']} posts"
        intro = (f"{who} thought you might like to write this week's post. It takes a few minutes in {brand}, and "
                 "nothing goes out until you approve it.")
    text = f"{html.unescape(intro)}\n\n{url}"
    body = _layout(heading, [intro], button=("Open " + partner["brand"], url), partner=partner)
    return send(user["id"], f"partner_remind:{user['id']}:{datetime.now().strftime('%Y-%m-%d')}", "partner_remind",
                subject, text, body, partner=partner)


def partner_waitlist(partner: dict, entry: dict) -> bool:
    """Someone joined a partner's waiting list on its landing page: to the partner, with Reply-To set to them,
    so answering the email writes to the person who asked."""
    brand = partner["brand"].upper()
    rows = [("Name", entry["name"]), ("Title", entry["title"]), ("Company", entry["company"]),
            ("Email", entry["email"]), ("Phone", entry["phone"] or "Not given (prefers email)")]
    when = (datetime.fromisoformat(entry["at"]) + timedelta(hours=5, minutes=30)).strftime("%d %b %Y, %H:%M")
    intro = (f"{html.escape(entry['name'])} ({html.escape(entry['title'])}, {html.escape(entry['company'])}) "
             f"asked to talk to CUSP about {brand} on {partners.base_url(partner).split('://')[1]}.")
    table = "".join(f'<tr><td style="padding:4px 16px 4px 0;color:#7a8190;">{k}</td>'
                    f'<td style="padding:4px 0;color:#16181d;">{html.escape(v)}</td></tr>' for k, v in rows)
    body = _layout(f"New request for {brand}",
                   [intro, f'<table style="font-size:15px;border-collapse:collapse;">{table}</table>',
                    "Reply to this email to write to them directly."],
                   footer=f"Received {when} IST", partner=partner)
    text = (f"{html.unescape(intro)}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) +
            f"\n\nReply to this email to write to them directly.\nReceived {when} IST")
    return send("", f"partner_waitlist:{entry['id']}", "partner_waitlist",
                f"{brand}: {entry['name']}, {entry['company']} wants to talk", text, body,
                to=partner["waitlist_to"], partner=partner, reply_to=entry["email"])


def ops_alert(key: str, subject: str, text: str) -> bool:
    """Something the team must act on (a search key used up, a service down): one email per key to ADMIN_EMAILS."""
    paras = [html.escape(p) for p in text.split(chr(10) + chr(10)) if p.strip()]
    return ops_mail(key, subject, text, _layout(subject, paras))


def ops_mail(key: str, subject: str, text: str, html_body: str) -> bool:
    """An email to the team, already laid out: once per key to each of ADMIN_EMAILS."""
    sent = False
    for admin in [e.strip() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()]:
        sent |= send("", f"ops:{key}:{admin}", "ops_alert", subject, text, html_body, to=admin)
    return sent


def partner_seat_request(partner: dict, seats: int, note: str, by: str) -> bool:
    """A partner asked Voyce for more seats: to Voyce's team (ADMIN_EMAILS)."""
    sent = False
    for admin in [e.strip() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()]:
        intro = (f"{html.escape(by)} at {html.escape(partner['company'])} asked for "
                 f"<strong>{seats} more seat{'s' if seats != 1 else ''}</strong> on {html.escape(partner['brand'])}.")
        paras = [intro] + ([f"Their note: {html.escape(note)}"] if note else [])
        text = html.unescape(intro).replace("<strong>", "").replace("</strong>", "") + (f"\n\nTheir note: {note}" if note else "")
        sent |= send("", f"seat_request:{partner['id']}:{datetime.now().isoformat()[:16]}:{admin}", "seat_request",
                     f"{partner['brand']}: {seats} more seat{'s' if seats != 1 else ''} requested", text,
                     _layout("More seats requested", paras), to=admin)
    return sent


# ── Product emails (24 Nov 2026, MB Sam's ask): a feature tour for new users and "what's new" editions ─────────
# The tour goes once, a day after a paying account or a partner's seat starts (free accounts have the first-week
# notes above). "What's new" goes only when the team sends an edition (main: /admin/emails/send), to people who used
# Voyce lately. Both show real screens of the app, in the partner's look for its clients (frontend/email/<folder>/),
# and both stop with the same link as the first-week notes.
TOUR_SINCE = os.getenv("TOUR_SINCE", "2026-11-25")   # accounts older than this don't get the tour on their own
_TOUR_AFTER = timedelta(days=1)
_TOUR_LAST_DAY = 21
_PRODUCT_Q = {"welcome_off": {"$ne": True}, "email": {"$nin": [None, ""]}}
_PAYING_OR_SEAT = {"$or": [{"plan": {"$in": ["pro", "partner"]}}, {"partner_id": {"$nin": [None, ""]}}]}
_PRODUCT_FIELDS = {"_id": 0, "id": 1, "name": 1, "email": 1, "email_token": 1, "created_at": 1, "partner_id": 1, "seat": 1}


def _shot(partner: dict | None, name: str) -> str:
    """A screenshot for the emails. Written with Voyce's address; send() moves a partner's links to its own."""
    return f"{APP_URL}/static/email/{partner['id'] if partner else 'voyce'}/{name}.jpg"


def _sections_layout(heading: str, intro: list, sections: list, outro: list | None = None,
                     footer: str = "", partner: dict | None = None) -> str:
    """The tour and what's new: a heading and a line or two, then one block per feature: what it does for you,
    how to use it, a picture of it, and a link straight to it. Plain blocks, no columns, so it reads on a phone."""
    accent = partner["theme"]["orange"] if partner else "#24365e"
    parts = []
    if partner:
        logo = f"{partners.base_url(partner)}/static/{partner['assets']}/logo-on-light.png"
        parts.append(f'<img src="{html.escape(logo)}" alt="{html.escape(partner["brand"])}" height="22" '
                     'style="display:block;height:22px;width:auto;margin:0 0 20px;border:0;">')
    parts.append(f'<p style="font-size:19px;font-weight:700;color:#16181d;margin:0 0 12px;">{html.escape(heading)}</p>')
    for p in intro:
        parts.append(f'<p style="font-size:15px;line-height:1.55;color:#333;margin:0 0 12px;">{p}</p>')
    for i, s in enumerate(sections, 1):
        parts.append('<div style="border-top:1px solid #e9ecf1;margin:22px 0 0;padding:20px 0 0;">')
        parts.append(f'<p style="font-size:12px;font-weight:700;letter-spacing:.5px;text-transform:uppercase;color:{accent};'
                     f'margin:0 0 4px;">{html.escape(s.get("tag") or str(i))}</p>')
        parts.append(f'<p style="font-size:17px;font-weight:600;color:#16181d;margin:0 0 8px;">{html.escape(s["title"])}</p>')
        parts.append(f'<p style="font-size:15px;line-height:1.55;color:#333;margin:0 0 10px;">{s["why"]}</p>')
        if s.get("how"):
            parts.append('<ol style="margin:0 0 12px;padding:0 0 0 20px;font-size:14.5px;line-height:1.55;color:#333;">'
                         + "".join(f'<li style="margin:0 0 4px;">{h}</li>' for h in s["how"]) + "</ol>")
        if s.get("img"):
            parts.append(f'<img src="{html.escape(s["img"])}" alt="{html.escape(s.get("alt") or s["title"])}" width="560" '
                         'style="display:block;width:100%;max-width:560px;height:auto;border:1px solid #e4e7ec;'
                         'border-radius:10px;margin:4px 0 12px;">')
        if s.get("link"):
            label, url = s["link"]
            parts.append(f'<p style="margin:0 0 4px;"><a href="{html.escape(url)}" style="color:{accent};font-weight:600;'
                         f'font-size:15px;text-decoration:none;">{html.escape(label)} &rarr;</a></p>')
        parts.append("</div>")
    for p in outro or []:
        parts.append(f'<p style="font-size:15px;line-height:1.55;color:#333;margin:22px 0 0;">{p}</p>')
    if footer:
        parts.append(f'<p style="font-size:12.5px;line-height:1.5;color:#7a8190;margin:22px 0 0;">{footer}</p>')
    font = "'DM Sans'," if partner else ""
    return (f'<div style="font-family:{font}-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Arial,sans-serif;'
            'max-width:560px;margin:0 auto;padding:8px 4px;">' + "".join(parts) + "</div>")


def _hi(user: dict) -> str:
    word = ((user.get("name") or "").split() or [""])[0]
    return f"Hi {html.escape(word)}," if word.isalpha() else "Hi,"


def _tour(user: dict, partner: dict | None) -> tuple:
    """Subject, heading, intro and the four features a new user should set up first (24 Nov 2026 usage audit: the
    voice gets set up and Write gets used; the morning post, stories and wins, and photos mostly don't)."""
    setup, tool = f"{APP_URL}/setup", f"{APP_URL}/tool"
    morning_how = (["Each morning you get an email that your post is ready.",
                    "Open Voyce to read it, edit it or change its picture, then approve or skip it.",
                    "Skipped one? Ask for a different post for the same day."] if partner else
                   ["In Settings, turn on <b>Daily posting</b> and pick a time.",
                    "Each morning, open the email: approve, edit, change the picture, or skip.",
                    "Skipped one? Ask for a different post for the same day, right from the email."])
    sections = [
        {"tag": "1 · Every morning", "title": "A post waiting for you each morning",
         "why": "At the time you pick, Voyce writes that day's post from the week's news in your field, in your voice. "
                "Nothing goes out until you approve it.",
         "how": morning_how, "img": _shot(partner, "morning-draft"), "alt": "A draft waiting for approval",
         "link": ("Open your queue", f"{setup}#today")},
        {"tag": "2 · Your voice", "title": "Teach it how you write",
         "why": "The more Voyce knows about you, the less it guesses. Settings shows everything your posts are built "
                "from, with a strength score and the one thing to add next.",
         "how": ["Add 2&ndash;3 of your LinkedIn posts (or screenshots of them), so it writes in your rhythm.",
                 "Upload your LinkedIn profile as a PDF, so it knows your real roles and years.",
                 "Write your rules: words to avoid, names never to mention, how long your posts run."],
         "img": _shot(partner, "teach-your-voice"), "alt": "What Voyce knows about you",
         "link": ("See what Voyce knows about you", f"{setup}#profiles")},
        {"tag": "3 · Stories and wins", "title": "Give it what only you could say",
         "why": "Each daily post is built around one real thing from your work. A win with its number is the strongest "
                "proof a post can carry.",
         "how": ["In Settings, tap <b>Add a win</b>: the result, the kind of client and the time it took.",
                 "Answer the weekly question when it arrives. Typing or speaking both work, and it takes a minute.",
                 "Paste a YouTube link to a talk or podcast of yours, and Voyce pulls notes from it."],
         "img": _shot(partner, "add-a-win"), "alt": "Adding a win",
         "link": ("Add a win", f"{setup}#profiles")},
        {"tag": "4 · Write", "title": "Turn any idea into a post",
         "why": "Saw something worth posting about? Give Voyce the idea, an article link or a YouTube video and it "
                "writes the post. One more click makes it a picture post or a carousel.",
         "how": ["Open Write, paste your idea or link, and tap <b>Write my post</b>.",
                 "Pick a format: your own photo, a carousel, an explainer sketch, a handwritten note or an Idea picture.",
                 "Edit it, then post it or schedule it."],
         "img": _shot(partner, "write-formats"), "alt": "The formats Voyce makes",
         "link": ("Write a post", tool)},
    ]
    return ("4 things that make Voyce sound like you", "Get the most from Voyce in four steps",
            [f"{_hi(user)} here are the four things that make the biggest difference to your posts. Each takes a few minutes."],
            sections)


# Editions of "what's new", newest last. Each goes once to each person, only when the team sends it.
WHATS_NEW = [
    {"id": "2026-11-25", "subject": "New in Voyce: plan your week, add your wins, change any picture",
     "heading": "What's new in Voyce this week",
     "intro": "here's what's new in Voyce this week. Most of it came from what you told us, and each part shows how to use it.",
     "items": [
         {"title": "Plan your week", "img": "your-week", "link": ("Edit your week", "/setup#profiles"),
          "why": "Choose what each weekday's post is and how it goes out: text, a picture or a carousel. Days you leave "
                 "on Voyce's choice get the type that fits that day's news best. New profiles start with one carousel a week."},
         {"title": "See what Voyce knows about you", "img": "what-it-knows-top", "link": ("Open Settings", "/setup#profiles"),
          "why": "Settings now shows everything your posts are built from (your voice, career, stories and wins, topics, "
                 "rules, sites and photos) with a strength score and the one thing to add next. You can add a <b>win</b> "
                 "with its number, and posts use it as proof."},
         {"title": "Change just the picture", "img": "change-picture", "link": ("Open your queue", "/setup#today"),
          "email_note": True,
          "why": "On any draft, draw a new picture from the post, use one of your own photos, upload one, or post the "
                 "words alone. The words stay as they are. You can do it from the approval email too, and add photos of "
                 "yourself in Settings."},
         {"title": "Skipped a draft? Get another one", "img": "write-another",
          "why": "Skipping no longer leaves your day empty. Tap <b>Write another one</b> and a different post arrives a "
                 "couple of minutes later, ready to approve."},
         {"title": "Sites Voyce reads first", "img": "sites", "link": ("Add your sites", "/setup#profiles"),
          "why": "Add the sites you trust for news in your field. Voyce looks there first for the week's stories, then "
                 "the wider web."},
     ]},
]


def _news(edition: dict, user: dict, partner: dict | None) -> tuple:
    items = []
    for it in edition["items"]:
        why = it["why"]
        if partner and it.get("email_note"):   # a partner's client approves signed in, not from the email
            why = why.replace(" You can do it from the approval email too, and add", " And you can add")
        items.append({"title": it["title"], "why": why, "tag": "New",
                      "img": _shot(partner, it["img"]) if it.get("img") else "",
                      "link": (it["link"][0], f"{APP_URL}{it['link'][1]}") if it.get("link") else None})
    return edition["subject"], edition["heading"], [f"{_hi(user)} {edition['intro']}"], items


def _strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or ""))


def _product_email(user: dict, kind: str, edition: dict | None = None, partner: dict | None = None,
                   partner_known: bool = False) -> tuple:
    """(subject, text, html, headers, partner) for the tour or an edition, as this person would get it."""
    if not partner_known:
        partner = _partner_of(user.get("id", "")) if user.get("id") else None
    subject, heading, intro, sections = _tour(user, partner) if kind == "tour" else _news(edition, user, partner)
    stop = _stop_url(user) if user.get("id") else f"{APP_URL}/emails/stop"
    footer = ("You're getting this because you use Voyce. Reply any time; a person reads every reply.<br>"
              f"Don't want these? <a href=\"{html.escape(stop)}\" style=\"color:#7a8190;\">Stop them</a>.")
    body = _sections_layout(heading, intro, sections, outro=["Questions or ideas? Just reply to this email."],
                            footer=footer, partner=partner)
    blocks = [_strip(p) for p in intro]
    for s in sections:
        block = f"{s['title']}\n{_strip(s['why'])}" + "".join(f"\n- {_strip(h)}" for h in s.get("how") or [])
        if s.get("link"):
            block += f"\n{s['link'][0]}: {s['link'][1]}"
        blocks.append(block)
    text = "\n\n".join(blocks) + f"\n\nQuestions or ideas? Just reply to this email.\n\nStop these emails: {stop}"
    headers = {"List-Unsubscribe": f"<{stop}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    return subject, text, body, headers, partner


def _edition(edition_id: str = "") -> dict:
    return next((e for e in WHATS_NEW if e["id"] == edition_id), WHATS_NEW[-1])


def preview_product_email(kind: str, partner_id: str = "", edition_id: str = "") -> tuple:
    """(subject, html) for the team to check before sending: a made-up reader, in Voyce's or a partner's look."""
    partner = partners.get(partner_id) if partner_id else None
    subject, text, body, _, _ = _product_email({"name": "Asha Rao"}, kind, _edition(edition_id), partner=partner,
                                               partner_known=True)
    if partner:
        subject, text, body = _in_partner_name(partner, subject, text, body)
    return subject, body


def _audience(kind: str, days: int) -> list:
    """Who an email goes to. tour: paying accounts and partner seats made in the last `days` days. news: people seen
    in the last `days` days. Never anyone who stopped these emails, with no address, or a seat not yet given."""
    since = (datetime.now() - timedelta(days=days)).isoformat()
    q = dict(_PRODUCT_Q)
    if kind == "tour":
        q.update({"created_at": {"$gte": since}, **_PAYING_OR_SEAT})
    else:
        q["last_seen"] = {"$gte": since}
    users = list(db.users.find(q, _PRODUCT_FIELDS))
    return [u for u in users if not (u.get("partner_id") and u.get("seat") not in (None, "active"))]


def _send_one(u: dict, kind: str, key: str, edition: dict | None = None) -> bool:
    subject, text, body, headers, partner = _product_email(u, kind, edition)
    return send(u["id"], key, f"product_{kind}", subject, text, body, partner=partner,
                sender="" if partner else _WELCOME_FROM, reply_to="" if partner else _WELCOME_REPLY, headers=headers)


def send_product_email(kind: str, days: int = 14, edition_id: str = "", dry_run: bool = True) -> dict:
    """The team's send (main /admin/emails/send): the tour to recent accounts, or an edition of what's new to people
    who used Voyce lately. Each person gets each one once. dry_run counts without sending."""
    edition = _edition(edition_id) if kind == "news" else None
    key_of = (lambda u: f"tour:{u['id']}") if kind == "tour" else (lambda u: f"news:{edition['id']}:{u['id']}")
    users = _audience(kind, days)
    due = [u for u in users if not _already_sent(key_of(u))]
    out = {"kind": kind, "edition": (edition or {}).get("id", ""), "audience": len(users), "already_sent": len(users) - len(due)}
    if dry_run:
        return {**out, "would_send": len(due)}
    return {**out, "sent": sum(1 for u in due if _send_one(u, kind, key_of(u), edition))}


def tour_sweep() -> int:
    """Twice an hour: the feature tour to each paying account or partner seat a day after it started, once."""
    now = datetime.now()
    try:
        users = [u for u in _audience("tour", _TOUR_LAST_DAY) if str(u.get("created_at") or "") >= TOUR_SINCE]
    except Exception:
        logger.exception("[notify] tour sweep could not read users")
        return 0
    sent = 0
    for u in users:
        try:
            if now - datetime.fromisoformat(str(u["created_at"])[:19]) < _TOUR_AFTER or _already_sent(f"tour:{u['id']}"):
                continue
            if _send_one(u, "tour", f"tour:{u['id']}"):
                sent += 1
        except Exception:
            logger.exception(f"[notify] tour failed for {u.get('id')}")
    return sent
