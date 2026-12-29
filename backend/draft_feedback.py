"""Why a draft was wrong, in one tap (28 Dec 2026, product audit).

A skip told Voyce nothing: the next draft made the same mistake, and nobody on the team heard. People answer a draft
within about four hours or never, so the skip itself, and the moment Voyce pauses after five unanswered drafts, are the
only times the question gets an answer. The reason goes three ways: into the next drafts (writer_block), into the
team's 09:10 email (customer_watch), and back to the person as a thank-you that says what changes.
"""
import logging
from datetime import datetime, timedelta

import db

logger = logging.getLogger(__name__)
REASONS = {"voice": "Doesn't sound like me", "topic": "Wrong topic", "facts": "Something's not right in it",
           "busy": "Good post, wrong day"}
# What the person reads after tapping: only what really happens next
THANKS = {"voice": "Thanks. The next drafts stay closer to how you write in your own posts.",
          "topic": "Thanks. The next drafts leave that topic alone.",
          "facts": "Thanks. The next drafts say only what your notes and the source say.",
          "busy": "No problem. You can bring it back and keep it for another day."}
_FIX = {"voice": "it didn't sound like them: stay closer to the way their own posts are written",
        "topic": "it was the wrong topic for them: leave that topic alone",
        "facts": "something in it wasn't right: claim only what the material and the source say"}
KEEP_DAYS, DETAIL_MAX = 45, 300


def _clean(detail) -> str:
    return " ".join(str(detail or "").split())[:DETAIL_MAX]


def save(pending_id: str, user_id: str, reason: str, detail: str = "") -> bool:
    """The reason for one skipped draft; a second tap changes it."""
    if reason not in REASONS:
        return False
    r = db.pending_posts.update_one(
        {"id": pending_id, "user_id": user_id, "status": "discarded"},
        {"$set": {"skip_reason": reason, "skip_detail": _clean(detail), "skip_why_at": datetime.now().isoformat()}})
    return r.matched_count > 0


def save_pause(company_id: str, user_id: str, reason: str, detail: str = "") -> bool:
    """The reason the drafts went unanswered, given on the paused card."""
    if reason not in REASONS:
        return False
    r = db.companies.update_one({"id": company_id, "user_id": user_id},
                                {"$set": {"pause_why": {"reason": reason, "detail": _clean(detail), "at": datetime.now().isoformat()}}})
    return r.matched_count > 0


def recent(company_id: str, days: int = KEEP_DAYS, limit: int = 5) -> list:
    since = (datetime.now() - timedelta(days=days)).isoformat()
    return list(db.pending_posts.find({"company_id": company_id, "skip_reason": {"$in": list(REASONS)}, "skip_why_at": {"$gte": since}},
                                      {"_id": 0, "id": 1, "post_text": 1, "created_at": 1, "skip_reason": 1, "skip_detail": 1,
                                       "skip_why_at": 1}).sort("skip_why_at", -1).limit(limit))


def _first_line(text: str) -> str:
    return " ".join((text or "").strip().split("\n")[0].split())[:110]


def writer_block(company: dict) -> str:
    """What they said about the drafts they skipped, for the next one, or ""."""
    try:
        rows = [r for r in recent(company.get("id", "")) if r["skip_reason"] in _FIX]
    except Exception:
        logger.exception("[Feedback] could not read skip reasons")
        rows = []
    lines = [f'- "{_first_line(r.get("post_text"))}": {_FIX[r["skip_reason"]]}.'
             + (f' In their words: "{r["skip_detail"]}"' if r.get("skip_detail") else "") for r in rows]
    why = company.get("pause_why") or {}
    try:
        fresh = datetime.now() - datetime.fromisoformat(str(why.get("at"))) < timedelta(days=KEEP_DAYS)
    except ValueError:
        fresh = False
    if fresh and why.get("reason") in _FIX:
        lines.append(f'- Several drafts in a row went unanswered; they said {_FIX[why["reason"]]}.'
                     + (f' In their words: "{why["detail"]}"' if why.get("detail") else ""))
    if not lines:
        return ""
    return ("\n\nWHAT THE AUTHOR SAID ABOUT DRAFTS THEY TURNED DOWN (put it right today; never mention it):\n" + "\n".join(lines))


def chips_html(action: str, accent: str = "#24365e") -> str:
    """The four answers as buttons, with room for a few words, for a page opened from the email."""
    from html import escape
    btn = ("background:#fff;color:#16181d;border:1.5px solid #d3d8e0;border-radius:999px;padding:11px 16px;min-height:44px;"
           "font:inherit;font-size:14.5px;font-weight:600;cursor:pointer;")
    buttons = "".join(f'<button type="submit" name="reason" value="{k}" style="{btn}">{escape(v)}</button>' for k, v in REASONS.items())
    return (f'<form method="post" action="{escape(action)}" style="margin:18px 0 0;">'
            '<p style="margin:0 0 10px;color:#1d2027;font-weight:600;font-size:15px;">What was wrong with it?</p>'
            f'<div style="display:flex;flex-wrap:wrap;gap:8px;">{buttons}</div>'
            '<input name="detail" maxlength="300" placeholder="In a few words, if you like, then tap one" aria-label="What was wrong, in a few words" '
            'style="width:100%;box-sizing:border-box;margin:12px 0 0;border:1.5px solid #d3d8e0;border-radius:10px;padding:11px 12px;'
            'font:inherit;font-size:14.5px;">'
            '<p style="margin:8px 0 0;font-size:12.5px;color:#6b7180;">One tap is enough. It changes the next drafts.</p></form>')
