"""Write's Recent on the account (5 Dec 2026, fix D). A CUSP seat wrote a post on Write on Wednesday and couldn't find
it again on Saturday: Recent lived only in the browser's own storage (IndexedDB), so another laptop, the phone or a
cleared browser showed nothing, and Write posts never appeared in Post history.

The browser keeps its fast copy; this is the copy that follows the person to any device:
- every draft's text and details (the newest KEEP per person) and a small thumbnail of its picture;
- the picture or carousel PDF itself while the person's files stay within MEDIA_BUDGET, newest first. An older one
  past the budget keeps its text and thumbnail, and says its picture is on the device it was made on;
- a deleted (or pruned) draft leaves a marker, so another device doesn't bring it back;
- everything expires TTL_DAYS after its last change, like write_history."""
import base64
import io
import json
import logging
from datetime import datetime, timezone

import db

logger = logging.getLogger(__name__)

KEEP = 60                          # drafts per person, as Recent keeps in the browser (_DRAFTS_MAX)
TEXT_MAX = 6000                    # a carousel's caption can run longer than a post
CONTENT_MAX = 200_000              # a carousel's slide content (JSON), so it can be redrawn on another device
IMG_MAX = 9 * 1024 * 1024          # base64 characters: a picture up to ~6.7 MB
PDF_MAX = 13 * 1024 * 1024         # ~9.7 MB; a Mongo document holds 16 MB
MEDIA_BUDGET = 10 * 1024 * 1024    # pictures and PDFs kept per person, newest first (the database is shared and small)
SHRINK_OVER = 700 * 1024           # base64 characters: a larger PNG is kept as a JPEG (quality 90, same size in pixels)
TTL_DAYS = 90
_PUBLIC = {"_id": 0, "user_id": 0, "updated_at": 0}


def ensure_indexes() -> None:
    db.write_drafts.create_index("updated_at", expireAfterSeconds=TTL_DAYS * 86400)
    db.write_drafts.create_index([("user_id", 1), ("created_ms", -1)])
    db.write_draft_media.create_index("updated_at", expireAfterSeconds=TTL_DAYS * 86400)
    db.write_draft_media.create_index([("user_id", 1), ("media_ms", -1)])


def _key(user_id: str, cid: int) -> str:
    return f"{user_id}:{int(cid)}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _thumb(img_b64: str) -> str:
    """A small JPEG of the picture for the Recent card and Post history (~20 KB)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(base64.b64decode(img_b64)))
        im = im.convert("RGB")
        im.thumbnail((480, 480))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=72, optimize=True)
        return base64.b64encode(out.getvalue()).decode()
    except Exception:
        return ""


def _shrink(img_b64: str, mime: str) -> tuple[str, str]:
    """A large PNG card kept as a JPEG at quality 90: a quarter of the space, the same picture to the eye. This is the
    copy other devices open; the device that made the draft keeps its original."""
    if len(img_b64) <= SHRINK_OVER or "png" not in (mime or "png"):
        return img_b64, mime
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(base64.b64decode(img_b64)))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, "JPEG", quality=90, optimize=True)
        small = base64.b64encode(out.getvalue()).decode()
        return (small, "image/jpeg") if len(small) < len(img_b64) else (img_b64, mime)
    except Exception:
        return img_b64, mime


def list_for(user_id: str) -> dict:
    """The person's drafts, newest first, without their files or carousel content; and the ids deleted anywhere."""
    rows = list(db.write_drafts.find({"user_id": user_id}, {**_PUBLIC, "content": 0})
                .sort("created_ms", -1).limit(KEEP + 300))
    return {"drafts": [r for r in rows if not r.get("deleted")][:KEEP],
            "deleted": [r["cid"] for r in rows if r.get("deleted")]}


def get(user_id: str, cid: int) -> dict | None:
    """One draft in full, with its picture or PDF when it's kept here."""
    d = db.write_drafts.find_one({"_id": _key(user_id, cid), "deleted": {"$ne": True}}, _PUBLIC)
    if not d:
        return None
    m = db.write_draft_media.find_one({"_id": _key(user_id, cid)}, {"_id": 0, "img": 1, "mime": 1, "pdf": 1}) or {}
    return {**d, **{k: v for k, v in m.items() if v}}


def _own_profile(user_id: str, profile_id: str) -> str:
    if profile_id and db.companies.find_one({"id": profile_id, "user_id": user_id}, {"_id": 1}):
        return profile_id
    return ""


def save(user_id: str, cid: int, body: dict) -> dict:
    """Create or update a draft from the browser. Only the fields sent change; "img": "" means the picture was
    removed. A draft deleted on another device isn't brought back."""
    key = _key(user_id, cid)
    if db.write_drafts.find_one({"_id": key, "deleted": True}, {"_id": 1}):
        return {"error": "deleted"}
    kind = "carousel" if body.get("kind") == "carousel" else "post"
    now_ms = int(_now().timestamp() * 1000)
    fields = {"user_id": user_id, "cid": int(cid), "kind": kind, "updated_at": _now()}
    for k, cap in (("text", TEXT_MAX), ("name", 120), ("hook", 300)):
        if body.get(k) is not None:
            fields[k] = str(body[k])[:cap]
    if "profile_id" in body:
        fields["profile_id"] = _own_profile(user_id, str(body.get("profile_id") or ""))
    fields["updated_ms"] = int(body.get("updated_ms") or now_ms)
    if kind == "carousel":
        if isinstance(body.get("look"), (dict, str)):
            fields["look"] = body["look"]
        if body.get("content") is not None:
            try:
                if len(json.dumps(body["content"], default=str)) <= CONTENT_MAX:
                    fields["content"] = body["content"]
            except Exception:
                pass
    what = data = None
    if kind == "post" and "img" in body:
        what, data, mime = "img", str(body.get("img") or ""), str(body.get("mime") or "image/png")[:40]
        # Metadata belongs to this image. A replacement or removal clears all old values.
        # Never store the input photos, comparison figures or generation request here.
        fields.update(alt=str(body.get("alt") or "")[:600] if data else "",
                      image_style=str(body.get("image_style") or "")[:64] if data else "",
                      image_format=str(body.get("image_format") or "")[:64] if data else "",
                      image_upload=bool(data and body.get("image_upload")))
        if data:
            data, mime = _shrink(data, mime)
    elif kind == "carousel" and body.get("pdf"):
        what, data, mime = "pdf", str(body["pdf"]), "application/pdf"
    elif body.get("media_away"):
        # sent up from a browser without its file (an older draft, to save the upload): its picture stays there
        fields.update({"has_img": kind == "post", "has_pdf": kind == "carousel", "media_dropped": True})
    if what:
        fields["media_ms"] = int(body.get("media_ms") or now_ms)
        if not data:   # the picture was removed
            db.write_draft_media.delete_one({"_id": key})
            fields.update({"has_img": False, "has_pdf": False, "thumb": "", "media_dropped": False})
        elif len(data) > (IMG_MAX if what == "img" else PDF_MAX):   # too big to keep here: the text and a thumbnail
            db.write_draft_media.delete_one({"_id": key})
            fields.update({"has_img": what == "img", "has_pdf": what == "pdf", "media_dropped": True,
                           "thumb": _thumb(data) if what == "img" else ""})
        else:
            db.write_draft_media.replace_one(
                {"_id": key}, {"_id": key, "user_id": user_id, what: data, "mime": mime, "size": len(data),
                               "media_ms": fields["media_ms"], "updated_at": _now()}, upsert=True)
            fields.update({"has_img": what == "img", "has_pdf": what == "pdf", "media_dropped": False,
                           "thumb": _thumb(data) if what == "img" else ""})
    db.write_drafts.update_one({"_id": key}, {"$set": fields,
                                              "$setOnInsert": {"created_ms": int(cid), "status": "", "kept_for": ""}},
                               upsert=True)
    _prune(user_id)
    return {"saved": True, "media_dropped": bool(fields.get("media_dropped"))}


def set_status(user_id: str, cid: int, status: str, kept_for: str = "") -> bool:
    """Posted from Write, or kept for a posting day: Recent and Post history say so on every device."""
    if status not in ("posted", "kept", ""):
        return False
    r = db.write_drafts.update_one({"_id": _key(user_id, cid), "deleted": {"$ne": True}},
                                   {"$set": {"status": status, "kept_for": str(kept_for or "")[:40],
                                             "status_ms": int(_now().timestamp() * 1000), "updated_at": _now()}})
    return r.matched_count > 0


def _tombstone(ids: list[str]) -> None:
    if not ids:
        return
    db.write_draft_media.delete_many({"_id": {"$in": ids}})
    db.write_drafts.update_many({"_id": {"$in": ids}},
                                {"$set": {"deleted": True, "text": "", "thumb": "", "hook": "", "updated_at": _now()},
                                 "$unset": {"content": "", "look": ""}})


def delete(user_id: str, cid: int) -> None:
    """Removed from Recent: gone on every device (a marker stays so no device brings it back)."""
    key = _key(user_id, cid)
    db.write_drafts.update_one({"_id": key}, {"$setOnInsert": {"user_id": user_id, "cid": int(cid), "created_ms": int(cid)}},
                               upsert=True)
    _tombstone([key])


def delete_profile(user_id: str, profile_id: str) -> None:
    """A deleted profile's Write drafts go with it, as its write_history does."""
    if not profile_id:
        return
    _tombstone([r["_id"] for r in db.write_drafts.find({"user_id": user_id, "profile_id": profile_id,
                                                        "deleted": {"$ne": True}}, {"_id": 1})])


def _prune(user_id: str) -> None:
    """The newest KEEP drafts stay; older ones become markers. Files past the budget go, newest kept."""
    try:
        live = [r["_id"] for r in db.write_drafts.find({"user_id": user_id, "deleted": {"$ne": True}}, {"_id": 1})
                .sort("created_ms", -1)]
        _tombstone(live[KEEP:])
        total = 0
        for r in db.write_draft_media.find({"user_id": user_id}, {"_id": 1, "size": 1}).sort("media_ms", -1):
            total += int(r.get("size") or 0)
            if total > MEDIA_BUDGET:
                db.write_draft_media.delete_one({"_id": r["_id"]})
                db.write_drafts.update_one({"_id": r["_id"]}, {"$set": {"media_dropped": True}})
    except Exception:
        logger.exception("[WriteDrafts] prune failed")
