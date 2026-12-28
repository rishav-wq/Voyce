"""A waiting draft's picture, changed on its own (24 Nov 2026: Thahseen asked for photo uploads inside the app; Rishav
asked how a picture-only change on the email review page fits the post). The post's text is the master: a new picture
is drawn from it, or is the author's own photo or upload, so the words never have to change to fit. The one exception
is a carousel turned into a single picture: its lines about swiping point at nothing and come out.
Used by the Queue (signed in: /pending/{id}/picture) and the email review page (its link: main.picture_from_link)."""
import base64
import io
import re

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import auth as auth_module
import hook_card
import db
import notes      # its sign-in check
import ratelimit

router = APIRouter()
MODES = hook_card.STYLES + ("make", "photo", "upload", "none")
# Remove only complete navigation prompts. A reference to slides can carry the post's main point.
_SLIDES_LINE = re.compile(
    r"(?:swipe(?: through| left)?(?: (?:to (?:read|see|learn) more|for more|the slides))?"
    r"|(?:save|read|see|check out) (?:this|the|these) (?:carousel|slides)(?: for later)?)"
    r"[.!… →➡️👉👇]*", re.I,
)


def drop_slide_lines(text: str) -> str:
    lines = (text or "").splitlines(keepends=True)
    kept = [line for line in lines if not _SLIDES_LINE.fullmatch(line.strip())]
    if len(kept) == len(lines):
        return text
    out = re.sub(r"(\r?\n){3,}", r"\1\1", "".join(kept)).strip()
    return out or text


def _jpeg(im) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="JPEG", quality=88, optimize=True)
    return buf.getvalue()


def _picture(pend: dict, company: dict, mode: str, photo_id: str = "", upload_b64: str = "") -> tuple:
    """(image bytes, picture_format, alt text, picture_kind, picture_design) for the draft."""
    from PIL import Image
    import author_photos
    import autonomous
    import carousel as C
    text = pend.get("post_text") or ""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:200] or "post picture"
    if mode in hook_card.STYLES or (mode == "make" and company.get("card_prefer") in hook_card.STYLES):
        import linkedin
        author = linkedin.author_for_profile(company, pend.get("user_id", ""))
        card = hook_card.make(text, company, author, style="" if mode == "make" else mode)
        if card:
            return card["png"], card["format"], card["alt"], card["kind"], ""
        if mode != "make":
            raise HTTPException(status_code=400, detail="Use a complete opening line of up to 180 characters without links or emoji.")
    if mode == "photo":
        doc = db.author_photos.find_one({"company_id": company["id"], "id": photo_id}, {"_id": 0, "image": 1})
        if not doc:
            raise HTTPException(status_code=404, detail="That photo isn't in your photos any more.")
        return _jpeg(C._portrait_crop(Image.open(io.BytesIO(base64.b64decode(doc["image"]))))), "your_photo", first, "photo", ""
    if mode == "upload":
        try:
            im = author_photos._decode(upload_b64)
        except Exception as e:
            raise HTTPException(status_code=400, detail={
                "too large": "That picture is too large: use one under 12 MB.",
                "too small": "That picture is too small: use one at least 400 pixels across.",
            }.get(str(e), "That file isn't a picture we can read."))
        return _jpeg(im), "upload", first, "", ""
    # "make": drawn from the post the way the daily picture is (its job, no repeat of the last one, the weekly AI cap).
    # With the plan's AI pictures used up, the post's line on a handwritten note.
    info = auth_module.get_gen_info(pend.get("user_id", ""))
    ai_left = info.get("ai_limit", 0) == -1 or info.get("ai_used", 0) < info.get("ai_limit", 0)
    # its post type (the draft stores the label), so the story and opinion rules apply as in the morning (15 Dec 2026)
    key = next((k for k, v in autonomous.POST_TYPE_LABELS.items() if v == pend.get("post_type")), "")
    pic = autonomous._daily_picture(text, company, key) if ai_left else None
    if pic:
        if pic.get("format") in autonomous._AI_DRAWN:
            auth_module.increment_ai_pics(pend.get("user_id", ""))
        return pic["png"], pic.get("format", ""), pic.get("alt") or first, pic.get("kind", ""), pic.get("design", "")
    meta: dict = {}
    png = autonomous._tweet_card_for(text, company, meta)
    if not png:
        raise HTTPException(status_code=502, detail="Couldn't draw a picture for this post just now. Try again in a minute.")
    # what was really drawn (the post-style card under the v2 routing, not a handwritten note)
    return png, meta.get("format") or "note_card", first, meta.get("kind", ""), ""


def apply(pend: dict, mode: str, photo_id: str = "", upload_b64: str = "", *, custom=None) -> dict:
    """Change the waiting draft's picture; what the page needs to show it."""
    if custom is None and mode not in MODES:
        raise HTTPException(status_code=400, detail="Pick a picture first.")
    if (pend or {}).get("status") != "pending":
        raise HTTPException(status_code=409, detail="This post isn't waiting for approval any more.")
    if pend.get("format") == "diy_video":
        raise HTTPException(status_code=400, detail="A video day has no picture to change.")
    if not pend.get("user_id") or not pend.get("company_id"):
        raise HTTPException(status_code=404, detail="Draft profile not found.")
    company = db.companies.find_one({"id": pend["company_id"], "user_id": pend["user_id"]}, {"_id": 0})
    if not company:
        raise HTTPException(status_code=404, detail="Not found")
    text = pend.get("post_text") or ""
    upd: dict = {"picture_design": "", "picture_kind": "", "card_kind": "", "card_line": "",
                 "card_who": "", "card_edited": False}
    if pend.get("format") == "carousel":
        new_text = drop_slide_lines(text)
        if new_text != text:
            upd["post_text"] = text = new_text
        # Keep any separately edited publication copy intact.
        published = pend.get("publish_text")
        if published:
            cleaned = drop_slide_lines(published)
            if cleaned != published:
                upd["publish_text"] = cleaned
        elif "post_text" in upd:
            upd["publish_text"] = text
    if mode == "none":
        upd.update(format="text", asset_b64="", extra_b64=[], slide_previews=[], alt_text="", picture_format="")
    else:
        from PIL import Image
        from carousel import slide_previews
        if custom:
            rendered = custom(text, company)
            img, pic_fmt, alt = rendered["png"], rendered["format"], rendered["alt"]
            pic_kind, design = rendered["kind"], rendered.get("design", "")
        else:
            img, pic_fmt, alt, pic_kind, design = _picture({**pend, "post_text": text}, company, mode, photo_id, upload_b64)
        upd["picture_kind"] = pic_kind
        upd["picture_design"] = design
        upd.update(format="tweet_card", asset_b64=base64.b64encode(img).decode(), extra_b64=[], alt_text=alt, picture_format=pic_fmt,
                   slide_previews=slide_previews([Image.open(io.BytesIO(img))]))
    # A caption edit, approval or competing picture change must win over a late render.
    from uuid import uuid4
    upd["picture_revision"] = uuid4().hex
    match = {"id": pend["id"], "user_id": pend["user_id"], "status": "pending",
             "company_id": pend["company_id"], "post_text": pend.get("post_text"),
             "picture_revision": pend.get("picture_revision")}
    if pend.get("format") == "carousel":
        match["publish_text"] = pend.get("publish_text")
    if not db.pending_posts.update_one(match, {"$set": upd}).matched_count:
        raise HTTPException(status_code=409, detail="The draft changed. Refresh your queue and try again.")
    # Its log entry says which picture goes with it (4 Dec 2026: Maddiee swapped a work picture for his own photo and
    # the log kept "work"); the picture variety and the weekly AI-picture count read it, the kind too (15 Dec 2026:
    # a redrawn compare was remembered as "editorial", so the no-repeat rule missed it).
    db.post_log.update_many({"pending_id": pend["id"]},
                            {"$set": {"picture_format": upd.get("picture_format", ""),
                                      "picture_kind": upd.get("picture_kind", ""), "picture_design": upd["picture_design"]}})
    return {"format": upd["format"], "slide_previews": upd.get("slide_previews", []), "post_text": text,
            "picture_format": upd.get("picture_format", ""), "picture_kind": upd["picture_kind"],
            "picture_design": upd["picture_design"]}


class PictureIn(BaseModel):
    mode: str
    photo_id: str = ""
    image_base64: str = ""


@router.post("/pending/{pending_id}/picture")
def change_picture(pending_id: str, body: PictureIn, x_token: str = Header(None)):
    user = notes._user(x_token)
    if not ratelimit.allow(f"draftpic:{user['id']}", 20, 3600):
        notes._too_fast()
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user["id"]}, {"_id": 0})
    if not pend:
        raise HTTPException(status_code=404, detail="Not found")
    return apply(pend, body.mode, body.photo_id, body.image_base64)
