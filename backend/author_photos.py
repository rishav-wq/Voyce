"""Photos of the author for the "Your photo" image (Nov 2026): their real face under the post's line, never an
AI-made one. MagicPost makes "AI photos of you" from selfies and Postiv puts the user's own photo behind a quote;
a consultant's own photo is the people-first picture without the risk of a made-up likeness.

Kept in their own collection (author_photos), not on the profile: /companies sends whole profiles to the app on
every load, and a few photos there would be megabytes each time. Each photo is resized to at most 1600 px on its
long side and stored as JPEG; a profile keeps up to MAX_PHOTOS, used in turn so posts don't repeat one.

The library (2 Dec 2026, growth plan): each photo can sit in a named slot (SLOTS: at work, speaking, with people, at
an event, your face, "then"), carry a caption shared by a batch (an album: "Leadership workshop for Infosys, Pune,
Oct 2026") and, for "then", a year. Picks prefer the slot that fits the post; a post that names an album's event goes
out with that album's photos together (album_for), never another event's; a career-journey post gets then / now.
Research: real photos of the author with others 1.41x, alone 1.30x; group or event photos 1.20x; multi-image posts
1.37x; before-and-after +76% (MagicPost) (Desktop/voyce-samples/growth-audit-2026-12-01/visual-tools/REPORT.md).
"""
import re
import base64
import os
import io
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import db
import notes   # its sign-in and ownership checks
import ratelimit

router = APIRouter()
MAX_PHOTOS = int(os.getenv("MAX_PHOTOS", "40") or 40)   # was 8 (26 Nov 2026: Vimal filled it on day one); a ceiling, not a target
MAX_BYTES = 12 * 1024 * 1024   # the upload as sent; what's stored is far smaller
LONG_SIDE = 1600
# slot: (label, what to send, how many to aim for); about 15 in all, inside the research's 10-20
SLOTS = {
    "working": ("At work", "You at your desk, with a client file, at a whiteboard, on a call", 3),
    "speaking": ("Speaking or training", "On a stage, running a workshop, leading a session", 3),
    "people": ("With clients or your team", "Real people around you: a client visit, the team, a handshake", 3),
    "event": ("At an event", "A conference, an award, a meet-up, a group photo", 3),
    "portrait": ("Your face", "A clear, recent photo of you, looking at the camera", 2),
    "then": ("Then", "One photo from early in your career, with the year, for then-and-now posts", 1),
}
_STOP = set("with from that this your their about into over after before when where what which while were have been "
            "will they them then than also just only very more most some such each other photo photos".split())


def _col():
    return db.author_photos


def count(company_id: str) -> int:
    if not company_id:
        return 0
    try:
        return _col().count_documents({"company_id": company_id})
    except Exception:
        return 0


def _decode(b64: str):
    from PIL import Image, ImageOps
    raw = base64.b64decode((b64 or "").split(",")[-1], validate=False)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("too large")
    im = Image.open(io.BytesIO(raw))
    im = ImageOps.exif_transpose(im).convert("RGB")   # phone photos carry their rotation in EXIF
    if min(im.size) < 400:
        raise ValueError("too small")
    im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    return im


def _jpeg(im, q: int = 86) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=q, optimize=True)
    return buf.getvalue()


def _clean_slot(slot: str) -> str:
    return slot if slot in SLOTS else ""


def _clean_caption(text: str) -> str:
    return " ".join(str(text or "").split())[:120]


def _clean_year(year) -> str:
    y = str(year or "").strip()[:4]
    return y if re.fullmatch(r"(19[5-9]\d|20[0-4]\d)", y) else ""


def add(company: dict, b64: str, slot: str = "", caption: str = "", year: str = "") -> dict:
    """Store one photo for a profile; its public form."""
    if count(company["id"]) >= MAX_PHOTOS:
        raise HTTPException(status_code=400, detail=f"A profile keeps up to {MAX_PHOTOS} photos. Remove one first.")
    try:
        im = _decode(b64)
    except Exception as e:
        msg = {"too large": "That photo is too large: use one under 12 MB.",
               "too small": "That photo is too small: use one at least 400 pixels across."}.get(str(e), "That file isn't a photo we can read.")
        raise HTTPException(status_code=400, detail=msg)
    doc = {"id": "ph_" + secrets.token_hex(5), "company_id": company["id"], "user_id": company.get("user_id", ""),
           "image": base64.b64encode(_jpeg(im)).decode(), "w": im.width, "h": im.height,
           "created_at": datetime.now(timezone.utc).isoformat(), "uses": 0, "used_at": "",
           "slot": _clean_slot(slot), "caption": _clean_caption(caption), "year": _clean_year(year)}
    _col().insert_one(dict(doc))
    return _public(doc)


def _public(doc: dict, thumb: bool = True) -> dict:
    out = {k: doc.get(k) for k in ("id", "w", "h", "created_at", "uses", "slot", "caption", "year")}
    if thumb and doc.get("image"):
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(base64.b64decode(doc["image"])))
            im.thumbnail((320, 320))
            out["thumb"] = base64.b64encode(_jpeg(im, 80)).decode()
        except Exception:
            out["thumb"] = ""
    return out


def _order(docs: list) -> list:
    return sorted(docs, key=lambda x: (int(x.get("uses") or 0), x.get("used_at") or "", x.get("created_at") or ""))


def _image(doc: dict):
    try:
        from PIL import Image
        return Image.open(io.BytesIO(base64.b64decode(doc["image"]))).convert("RGB")
    except Exception:
        return None


def _mark_used(ids: list) -> None:
    try:
        _col().update_many({"id": {"$in": ids}}, {"$inc": {"uses": 1},
                                                  "$set": {"used_at": datetime.now(timezone.utc).isoformat()}})
    except Exception:
        pass


def slots_for(content: dict | None) -> tuple:
    """The slots that fit a post: a story wants people, an opinion wants them speaking or at work."""
    shape = str((content or {}).get("post_shape") or "").lower()
    if shape in ("moment", "journey"):
        return ("people", "event", "working")
    if shape in ("claim", "argument", "mechanism", "contrast"):
        return ("speaking", "working", "portrait")
    return ("working", "speaking", "people", "portrait")


# The photo has to fit the post (2 Dec 2026). Sujata's post about quiet children whose confidence starts "long before
# any stage" went out with her holding a microphone in a banquet hall: it was simply her least-used photo. With the
# post's words, pick() shows Claude up to FIT_MAX of their photos (the preferred slots first, least used first) and
# takes the one that fits, or none. A failed check keeps the old order. PHOTO_FIT=0 switches it off.
PHOTO_FIT = os.getenv("PHOTO_FIT", "1") != "0"
FIT_MAX = 6
_NONE = object()   # "none of them fits"

_FIT_PROMPT = """A LinkedIn post will go out with one of the author's own photos as its picture. The photos are numbered
above. Choose the one that fits THIS post, or none.

THE POST:
<post>
{post}
</post>
{notes}
A photo fits when someone who sees it beside the post's first lines feels it belongs to what the post says:
- It must not contradict the post's point. A stage, a microphone or a grand event beside a post about quiet, small or
  one-on-one beginnings contradicts it; so does a celebration beside a post about a loss or a hard lesson.
- Its setting and mood should suit the subject: teaching, a client conversation, children, a team, an event, a desk.
- A plain portrait of the author fits most posts written in their own voice, unless its setting says something the
  post doesn't.
If two or more fit about equally well, choose the lowest number. Choose none (0) only when every photo would clash
with the post or mislead the reader.

Answer in JSON: {{"photo": <the number, or 0 for none>, "why": "<one short sentence>"}}"""


def fit_text(content: dict | None) -> str:
    """What the fit check reads: the post itself when the caller has it, else the picture plan's own words."""
    c = content or {}
    t = str(c.get("_post_text") or c.get("post_text") or "").strip()
    if t:
        return t
    return " ".join(str(c.get(k) or "").strip() for k in ("card_headline", "key_line", "image_concept", "dg_title", "nb_title")).strip()


def _thumb(im) -> bytes:
    im = im.convert("RGB").copy()
    im.thumbnail((512, 640))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=82)
    return buf.getvalue()


def _fit(post: str, docs: list):
    """The doc that fits the post, _NONE when none does, None when the check couldn't run."""
    import llm
    shown, thumbs = [], []
    for d in docs:
        im = _image(d)
        if im is not None:
            shown.append(d)
            thumbs.append(_thumb(im))
    if not thumbs:
        return None
    notes = "".join(f"Photo {i}: {', '.join(x for x in (d.get('caption') or '', d.get('slot') or '', d.get('year') or '') if x)}\n"
                    for i, d in enumerate(shown, 1) if d.get("caption") or d.get("slot") or d.get("year"))
    got = llm.look_many_json(_FIT_PROMPT.format(post=post.strip()[:1800], notes=("\nWHAT WE KNOW ABOUT THE PHOTOS:\n" + notes) if notes else ""),
                             thumbs)
    try:
        n = int((got or {}).get("photo"))
    except (TypeError, ValueError):
        return None
    why = str((got or {}).get("why") or "")[:160]
    if n == 0:
        print(f"[photos] none of {len(shown)} fits: {why}", flush=True)
        return _NONE
    if 1 <= n <= len(shown):
        print(f"[photos] photo {n} of {len(shown)} fits: {why}", flush=True)
        return shown[n - 1]
    return None


REPEAT_DAYS = int(os.getenv("PHOTO_REPEAT_DAYS", "10"))


def pick(company: dict | None, prefer: tuple | None = None, post: str = ""):
    """The photo for the next picture, as a PIL image: from the preferred slots when the library has them, else any
    (never the "then" photo, which belongs to then-and-now posts); the least used, then the longest unused. Marks it
    used. None when the profile has none. With the post's words, the one that fits it, or None when none does."""
    cid = (company or {}).get("id")
    if not cid:
        return None
    try:
        docs = [d for d in _col().find({"company_id": cid}, {"_id": 0}) if d.get("slot") != "then"]
    except Exception:
        return None
    if not docs:
        return None
    # No repeats (6 Dec 2026, Sujata): the fit check below picks the photo that fits best, and with a small library it
    # kept picking the same one (her desk photo: 4 of her last drafts, two never used). A photo used in the last
    # REPEAT_DAYS sits out; when every photo has been used lately, only the last one sits out. When none of the rest
    # fits the post, there is no photo (the picture falls back to a card) rather than the same face again.
    cut = (datetime.now(timezone.utc) - timedelta(days=REPEAT_DAYS)).isoformat()
    rested = [d for d in docs if (d.get("used_at") or "") < cut]
    if rested:
        docs = rested
    elif len(docs) > 1:
        last = max(docs, key=lambda d: d.get("used_at") or "")
        docs = [d for d in docs if d is not last]
    fitting = [d for d in docs if d.get("slot") in (prefer or ())]
    doc = _order(fitting or docs)[0]
    if PHOTO_FIT and (post or "").strip():
        got = _fit(post, (_order(fitting) + _order([d for d in docs if d not in fitting]))[:FIT_MAX])
        if got is _NONE:
            return None
        doc = got or doc
    im = _image(doc)
    if im is not None:
        _mark_used([doc["id"]])
        im.info["voyce_caption"] = str(doc.get("caption") or "").strip()[:160]   # for the picture's alt text
    return im


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z][a-z0-9]{3,}", (text or "").lower()) if w not in _STOP}


def album_for(company: dict | None, post_text: str, k: int = 4) -> tuple:
    """(caption, [PIL images]) of the album whose caption the post names (2+ of its words, or its proper name), with
    2+ photos; ([], "") otherwise. Photos of one event never go out with a post about another."""
    cid = (company or {}).get("id")
    if not cid or not post_text:
        return "", []
    try:
        docs = [d for d in _col().find({"company_id": cid, "caption": {"$nin": ["", None]}}, {"_id": 0})
                if d.get("slot") != "then"]
    except Exception:
        return "", []
    albums: dict = {}
    for d in docs:
        albums.setdefault(d["caption"].lower(), []).append(d)
    text_words = _words(post_text)
    best, best_score = None, 0
    for cap, ds in albums.items():
        if len(ds) < 2:
            continue
        cap_words = _words(cap)
        # proper names: capitalised words after the caption's first word ("Leadership workshop for Infosys" -> infosys)
        names = {w.lower() for w in re.findall(r"\b[A-Z][A-Za-z0-9&]{3,}\b", ds[0]["caption"].split(" ", 1)[-1])} - _STOP
        hit = cap_words & text_words
        # two shared words, one of them a name: "the Infosys workshop" matches; "Pune" or "leadership" alone doesn't
        if len(hit) >= 2 and hit & names and len(hit) > best_score:
            best, best_score = ds, len(hit)
    if not best:
        return "", []
    chosen = _order(best)[:k]
    images = [im for im in (_image(d) for d in chosen) if im is not None]
    if len(images) < 2:
        return "", []
    _mark_used([d["id"] for d in chosen])
    return chosen[0]["caption"], images


def then_now(company: dict | None) -> tuple:
    """(then image, its year, now image) for a career-journey post, or (None, "", None)."""
    cid = (company or {}).get("id")
    if not cid:
        return None, "", None
    try:
        docs = list(_col().find({"company_id": cid}, {"_id": 0}))
    except Exception:
        return None, "", None
    then = [d for d in docs if d.get("slot") == "then"]
    now = [d for d in docs if d.get("slot") in ("portrait", "working", "speaking")]
    if not then or not now:
        return None, "", None
    t = sorted(then, key=lambda d: d.get("created_at") or "")[-1]
    rank = {"portrait": 0, "speaking": 1, "working": 2}
    n = sorted(now, key=lambda d: (rank.get(d.get("slot"), 3), -(len(d.get("created_at") or ""))))[0]
    return _image(t), t.get("year", ""), _image(n)


# ── API ───────────────────────────────────────────────────────────────────────
class PhotoIn(BaseModel):
    image_base64: str = ""
    slot: str = ""
    caption: str = ""
    year: str = ""


class PhotoPatch(BaseModel):
    slot: str | None = None
    caption: str | None = None
    year: str | None = None


@router.get("/profiles/{company_id}/photos")
def list_photos(company_id: str, x_token: str = Header(None)):
    user = notes._user(x_token)
    notes._owned(company_id, user["id"])
    return [_public(d) for d in _col().find({"company_id": company_id}, {"_id": 0}).sort("created_at", 1)]


@router.post("/profiles/{company_id}/photos")
def add_photo(company_id: str, body: PhotoIn, x_token: str = Header(None)):
    user = notes._user(x_token)
    if not ratelimit.allow(f"photos:{user['id']}", 20, 3600):
        notes._too_fast()
    company = notes._owned(company_id, user["id"])
    return add(company, body.image_base64, body.slot, body.caption, body.year)


@router.patch("/profiles/{company_id}/photos/{photo_id}")
def edit_photo(company_id: str, photo_id: str, body: PhotoPatch, x_token: str = Header(None)):
    """Move a photo to a slot, or change its caption (its album) or year."""
    user = notes._user(x_token)
    notes._owned(company_id, user["id"])
    upd = {}
    if body.slot is not None:
        upd["slot"] = _clean_slot(body.slot)
    if body.caption is not None:
        upd["caption"] = _clean_caption(body.caption)
    if body.year is not None:
        upd["year"] = _clean_year(body.year)
    if not upd or not _col().update_one({"company_id": company_id, "id": photo_id}, {"$set": upd}).matched_count:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True, **upd}


@router.get("/photo-slots")
def photo_slots():
    """The library's slots, for the Settings panel."""
    return [{"key": k, "label": v[0], "hint": v[1], "aim": v[2]} for k, v in SLOTS.items()]


@router.delete("/profiles/{company_id}/photos/{photo_id}")
def delete_photo(company_id: str, photo_id: str, x_token: str = Header(None)):
    user = notes._user(x_token)
    notes._owned(company_id, user["id"])
    res = _col().delete_one({"company_id": company_id, "id": photo_id})
    if not res.deleted_count:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}
