"""The author's work pictures (1 Dec 2026): real pictures of their own campaigns, results, awards and team, kept on
the profile and used only when a post is about them.

Why: an agency founder's best proof is the work itself (Maddiee Amrutkar's Domino's campaign: creator frames, the
results card, the ET Brand Disruption trophy), but the photo store (author_photos) is "photos of you", used in turn
on any post, so a Domino's creative would land on a hiring post. Here every picture carries what it is about (the
brands or awards it shows, or "team"), and the daily picture uses one only when the post names that brand or award,
or is about the team. Nothing is generated or retouched: the picture goes out as it is, cropped to the post's shape
when it is upright, or whole on a softened copy of itself when it is wide (a results card keeps all its numbers).
"""
import base64
import io
import os
import re
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import db
import notes   # its sign-in and ownership checks
import ratelimit

router = APIRouter()
MAX_ITEMS = int(os.getenv("MAX_WORK_MEDIA", "300") or 300)
LONG_SIDE = 1600
KINDS = ("campaign", "results", "award", "team", "screenshot", "before", "after")   # screenshot: real proof (18 Dec 2026), a client's
# message, a review, a result, the author's own post with its counts: +61% in MagicPost's study, +91% on opinion posts.
# before / after: a real pair (18 Dec 2026), two photos of the same thing sharing a pair_id, each with its date, and
# optionally one measured change (fact_before -> fact_after, fact_label): +76% for real pairs. Never used alone.
PAIR_KINDS = ("before", "after")
_TEAM_WORDS = re.compile(r"\b(team|teammates?|hiring|hire|interns?|culture|our people|colleagues|office|celebrat\w*|"
                         r"offsite|joined us|welcome|workshops?|sessions?|students?|participants?|classroom|class|"
                         r"trainees?|batch|cohort|masterclass)\b", re.I)
_OCCASION = re.compile(r"costume|halloween|party|diwali|holi|christmas|birthday|puja|pooja|dance|cake|festival|ghost|navratri|ganpati")
_WORK_WORDS = {"team", "office", "working", "work", "meeting", "desk", "discussion", "brainstorm", "interns", "intern",
               "colleagues", "planning", "group", "session", "workshop", "laptop", "laptops", "table", "together",
               "students", "participants", "classroom", "class", "training", "trainer", "speaking", "audience", "children"}


def _col():
    return db.work_media


def count(company_id: str) -> int:
    try:
        return _col().count_documents({"company_id": company_id}) if company_id else 0
    except Exception:
        return 0


def _jpeg(im, q: int = 86) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=q, optimize=True)
    return buf.getvalue()


def add(company: dict, image_bytes: bytes, kind: str, tags: list, note: str = "", source: str = "",
        who: str = "", when: str = "", key_line: str = "", permission: bool = False, pair: dict | None = None) -> dict:
    """Store one work picture: kind (campaign|results|award|team|screenshot) and tags (the brands, awards, clients or
    topics it shows). A screenshot also keeps who it is from (a role, never a name), when, the line that matters and
    the author's word that names are hidden or it may be shared: without that word it isn't stored."""
    from PIL import Image, ImageOps
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    if kind == "screenshot" and not permission:
        raise ValueError("tick that names are hidden or you have permission to share it")
    if count(company["id"]) >= MAX_ITEMS:
        raise ValueError(f"a profile keeps up to {MAX_ITEMS} work pictures")
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
    if (max(im.size) < 400 or min(im.size) < 150) if kind == "screenshot" else min(im.size) < 400:
        raise ValueError("too small")   # a screenshot cropped to the message that matters may be short and wide
    im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    tags = [t.strip() for t in tags or [] if str(t).strip()][:6]
    doc = {"id": "wm_" + secrets.token_hex(5), "company_id": company["id"], "user_id": company.get("user_id", ""),
           "image": base64.b64encode(_jpeg(im)).decode(), "w": im.width, "h": im.height, "kind": kind, "tags": tags,
           "note": (note or "")[:140], "source": (source or "")[:300],
           "who": " ".join(str(who or "").split())[:80], "when": " ".join(str(when or "").split())[:40],
           "key_line": " ".join(str(key_line or "").split())[:160], "permission": bool(permission),
           **({k: " ".join(str((pair or {}).get(k) or "").split())[:60] for k in ("pair_id", "fact_before", "fact_after", "fact_label")}
              if kind in PAIR_KINDS else {}),
           "created_at": datetime.now(timezone.utc).isoformat(), "uses": 0, "used_at": ""}
    _col().insert_one(dict(doc))
    return _public(doc)


def _public(doc: dict, thumb: bool = True) -> dict:
    out = {k: doc.get(k) for k in ("id", "w", "h", "kind", "tags", "note", "source", "created_at", "uses",
                                   "who", "when", "key_line", "pair_id", "fact_before", "fact_after", "fact_label")}
    if thumb and doc.get("image"):
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(base64.b64decode(doc["image"])))
            im.thumbnail((320, 320))
            out["thumb"] = base64.b64encode(_jpeg(im, 80)).decode()
        except Exception:
            out["thumb"] = ""
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", (s or "").lower().replace("’", "'").replace("'", ""))


# Words that name nobody: a tag word like these never matches on its own (4 Dec 2026: "Marketing Mind Millennial
# Achievers" matched a playbook post through "influencer marketing", and a photo of a colleague holding Maddiee's award
# went out with it; "agency", "luxury", "lifestyle" and "today" did the same in his other tags).
_COMMON = frozenset("""award awards india indian brand brands media group marketing agency agencies luxury lifestyle today
world global united colors colours forum maker makers festival shopping campaign campaigns digital creative excellence
leader leaders under achievers business growth people summit annual national international communicate influencer
influencers fashion beauty""".split())
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’]*")


def _as_name(word: str, text: str, at_start_ok: bool) -> bool:
    """Whether the post writes this (normalised) word as a name: capitalised, and, when at_start_ok is False, not
    just because it opens a sentence or a line."""
    for m in _TOKEN.finditer(text or ""):
        tok = m.group(0)
        bare = re.sub(r"['’]s$", "", tok)   # "Reporter's" names the Reporter; "Domino's" stays "dominos" too
        if not tok[0].isupper() or word not in (_norm(tok), _norm(bare)):
            continue
        before = (text[:m.start()]).rstrip(" \t\"'“‘(")
        if at_start_ok or (before and before[-1] not in ".!?:\n"):
            return True
    return False


def _named(tag: str, text: str) -> bool:
    """Whether the post names this brand or award: the whole tag ("ET Brand Disruption Awards"), or one distinctive
    word of it written as a name ("Brand Disruption", "Benetton"; "Domino's" matches "Dominos"). Common words never
    match on their own, and lowercase prose doesn't name anyone ("influencer marketing" isn't Marketing Mind)."""
    t = _norm(tag)
    parts = t.split()
    if not parts:
        return False
    if len(parts) == 1:   # a one-word tag: written as a name; a common word only mid-sentence
        return _as_name(t, text, at_start_ok=t not in _COMMON)
    if f" {t} " in " " + _norm(text) + " ":
        return True
    words = [w for w in parts if len(w) >= 5 and w not in _COMMON]
    return any(_as_name(w, text, at_start_ok=True) for w in words)


def match(company: dict | None, post_text: str) -> dict | None:
    """The work picture for this post, or None: one whose brand or award the post names (results first when the post
    gives numbers, then campaign, then award), else a team picture when the post is about the team. Least used first."""
    cid = (company or {}).get("id")
    if not cid or not post_text:
        return None
    try:
        # Tags, kinds and notes only: the pictures themselves stay in the database until one is chosen (4 Dec 2026:
        # Maddiee's 92 pictures came down on every run, 29 MB and 56 seconds, to read their tags)
        docs = list(_col().find({"company_id": cid}, {"_id": 0, "image": 0}))
    except Exception:
        return None
    if not docs:
        return None
    pick = _pick(docs, post_text)
    if pick is None:
        return None
    try:
        return _col().find_one({"id": pick["id"]}, {"_id": 0})   # now with its picture
    except Exception:
        return None


def match_many(company: dict | None, post_text: str, k: int = 4) -> list:
    """Up to k work pictures for this post, best first, by the same rule as match() (18 Dec 2026: the Report look's
    collage, cards_report.collage), with their pictures. [] when none fits."""
    cid = (company or {}).get("id")
    if not cid or not post_text:
        return []
    try:
        docs = list(_col().find({"company_id": cid}, {"_id": 0, "image": 0}))
        ids = [d["id"] for d in _pool(docs, post_text)[:k]]
        full = {d["id"]: d for d in _col().find({"id": {"$in": ids}}, {"_id": 0})} if ids else {}
        return [full[i] for i in ids if i in full]
    except Exception:
        return []


def match_pair(company: dict | None, post_text: str) -> tuple | None:
    """(before, after) for this post, with their pictures: a pair whose tags the post names, least used first."""
    cid = (company or {}).get("id")
    if not cid or not post_text:
        return None
    try:
        docs = list(_col().find({"company_id": cid, "kind": {"$in": list(PAIR_KINDS)}}, {"_id": 0, "image": 0}))
        pairs = {}
        for d in docs:
            pairs.setdefault(d.get("pair_id") or "", {})[d["kind"]] = d
        ok = [p for pid, p in pairs.items() if pid and "before" in p and "after" in p
              and any(_named(t, post_text) for t in (p["after"].get("tags") or p["before"].get("tags") or []))]
        if not ok:
            return None
        best = min(ok, key=lambda p: (int(p["after"].get("uses") or 0), p["after"].get("used_at") or ""))
        full = {d["id"]: d for d in _col().find({"id": {"$in": [best["before"]["id"], best["after"]["id"]]}}, {"_id": 0})}
        return full.get(best["before"]["id"]), full.get(best["after"]["id"])
    except Exception:
        return None


def _pick(docs: list, post_text: str) -> dict | None:
    """The best of these pictures for the post, by their tags, kinds and notes (no images needed)."""
    pool = _pool(docs, post_text)
    return pool[0] if pool else None


def _pool(docs: list, post_text: str) -> list:
    """The pictures that fit the post, best first (match's rule; see _pick). Halves of a before/after pair are left
    out: they go out together or not at all (match_pair)."""
    docs = [d for d in docs if d.get("kind") not in PAIR_KINDS]
    named = [d for d in docs if d.get("kind") != "team" and any(_named(t, post_text) for t in d.get("tags") or [])]
    has_numbers = bool(re.search(r"\d[\d,.]*\s*(%|x\b|m\b|cr\b|crore|lakh|million|k\b)", post_text, re.I))
    order = {"screenshot": -1, "results": 0 if has_numbers else 2, "campaign": 1, "award": 1}   # real proof first
    pool = sorted(named, key=lambda d: (order.get(d.get("kind"), 3), int(d.get("uses") or 0), d.get("used_at") or ""))
    if not pool and _TEAM_WORDS.search(post_text):
        # a team picture that fits the post: people at work by default; a party, costume or festival picture only when
        # the post is about that occasion (1 Dec 2026: a hiring post first drew a Halloween ghost-bride prize photo)
        body = set(re.findall(r"[a-z]{4,}", _norm(post_text)))
        def fit(d):
            note = _norm(d.get("note") or "")
            occasion = _OCCASION.search(note)
            if occasion and occasion.group(0) not in _norm(post_text):
                return None
            words = set(re.findall(r"[a-z]{4,}", note))
            return len(words & body) * 2 + len(words & _WORK_WORDS)
        scored = [(fit(d), d) for d in docs if d.get("kind") == "team"]
        scored = [(s, d) for s, d in scored if s is not None and s > 0]
        pool = [d for s, d in sorted(scored, key=lambda x: (-x[0], int(x[1].get("uses") or 0), x[1].get("used_at") or ""))]
    return pool


def picture(doc: dict, w: int = 1080, h: int = 1350):
    """The work picture at the post's size: an upright picture cropped to fill, a wide one whole on a softened,
    darkened copy of itself. A PIL image."""
    from PIL import Image, ImageFilter, ImageEnhance
    im = Image.open(io.BytesIO(base64.b64decode(doc["image"]))).convert("RGB")
    target = w / h
    if im.width / im.height <= target * 1.25:      # upright or near the post's shape: fill and crop the centre
        scale = max(w / im.width, h / im.height)
        r = im.resize((int(im.width * scale + 0.5), int(im.height * scale + 0.5)), Image.LANCZOS)
        x, y = (r.width - w) // 2, (r.height - h) // 2
        return r.crop((x, y, x + w, y + h))
    scale = max(w / im.width, h / im.height)        # wide: whole picture on a blurred copy of itself
    bg = im.resize((int(im.width * scale + 0.5), int(im.height * scale + 0.5)), Image.LANCZOS)
    x, y = (bg.width - w) // 2, (bg.height - h) // 2
    bg = ImageEnhance.Brightness(bg.crop((x, y, x + w, y + h)).filter(ImageFilter.GaussianBlur(40))).enhance(0.55)
    fit = min(w / im.width, h / im.height)
    fg = im.resize((int(im.width * fit), int(im.height * fit)), Image.LANCZOS)
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return bg


def mark_used(doc: dict) -> None:
    try:
        _col().update_one({"id": doc["id"]}, {"$inc": {"uses": 1}, "$set": {"used_at": datetime.now(timezone.utc).isoformat()}})
    except Exception:
        pass


# ── API: Settings lists them and can remove one ───────────────────────────────────────────────────────────────────
@router.get("/profiles/{company_id}/work-media")
def list_work_media(company_id: str, x_token: str = Header(None)):
    user = notes._user(x_token)
    notes._owned(company_id, user["id"])
    return [_public(d) for d in _col().find({"company_id": company_id}, {"_id": 0}).sort("created_at", 1)]


class WorkMediaIn(BaseModel):
    image_base64: str
    kind: str = "screenshot"
    tags: list[str] = []
    note: str = ""
    who: str = ""
    when: str = ""
    key_line: str = ""
    permission: bool = False


@router.post("/profiles/{company_id}/work-media")
def add_work_media(company_id: str, body: WorkMediaIn, x_token: str = Header(None)):
    """Settings, Your work (18 Dec 2026): the author adds proof or a work picture themselves (until now only the
    team could, by script)."""
    user = notes._user(x_token)
    if not ratelimit.allow(f"work-media:{user['id']}", 30, 3600):
        notes._too_fast()
    company = notes._owned(company_id, user["id"])
    raw = body.image_base64.split(",", 1)[1] if body.image_base64.startswith("data:") else body.image_base64
    try:
        data = base64.b64decode(raw, validate=False)
    except Exception:
        raise HTTPException(status_code=400, detail="That file isn't a picture.")
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="That picture is over 12 MB.")
    tags = [t for t in (" ".join(str(x).split())[:40] for x in body.tags or []) if t]
    try:
        return add(company, data, (body.kind or "").strip().lower(), tags, body.note, "upload",
                   who=body.who, when=body.when, key_line=body.key_line, permission=body.permission)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e).capitalize() + ".")
    except Exception:
        raise HTTPException(status_code=400, detail="That picture couldn't be read.")


class WorkPairIn(BaseModel):
    before_base64: str
    after_base64: str
    before_when: str = ""
    after_when: str = ""
    note: str = ""            # what changed, in plain words
    tags: list[str] = []
    fact_before: str = ""     # one measured change, e.g. "45"
    fact_after: str = ""      # e.g. "12"
    fact_label: str = ""      # e.g. "days to close a role"
    permission: bool = False


def _b64_bytes(v: str) -> bytes:
    raw = v.split(",", 1)[1] if v.startswith("data:") else v
    data = base64.b64decode(raw, validate=False)
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="A picture is over 12 MB.")
    return data


@router.post("/profiles/{company_id}/work-media/pair")
def add_work_pair(company_id: str, body: WorkPairIn, x_token: str = Header(None)):
    """A real before and after (18 Dec 2026): both photos at once, so a half is never stored alone."""
    user = notes._user(x_token)
    if not ratelimit.allow(f"work-media:{user['id']}", 30, 3600):
        notes._too_fast()
    company = notes._owned(company_id, user["id"])
    if not body.permission:
        raise HTTPException(status_code=400, detail="Tick that you may share both photos (faces, client sites).")
    if count(company_id) + 2 > MAX_ITEMS:
        raise HTTPException(status_code=400, detail=f"A profile keeps up to {MAX_ITEMS} work pictures.")
    pair = {"pair_id": "pr_" + secrets.token_hex(4), "fact_before": body.fact_before, "fact_after": body.fact_after,
            "fact_label": body.fact_label}
    tags = [t for t in (" ".join(str(x).split())[:40] for x in body.tags or []) if t]
    try:
        b, a = _b64_bytes(body.before_base64), _b64_bytes(body.after_base64)
        first = add(company, b, "before", tags, body.note, "upload", when=body.before_when, permission=True, pair=pair)
        try:
            second = add(company, a, "after", tags, body.note, "upload", when=body.after_when, permission=True, pair=pair)
        except Exception:
            _col().delete_one({"id": first["id"]})   # never half a pair
            raise
        return {"before": first, "after": second}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e).capitalize() + ".")
    except Exception:
        raise HTTPException(status_code=400, detail="Those pictures couldn't be read.")


@router.delete("/profiles/{company_id}/work-media/{media_id}")
def delete_work_media(company_id: str, media_id: str, x_token: str = Header(None)):
    user = notes._user(x_token)
    notes._owned(company_id, user["id"])
    doc = _col().find_one({"company_id": company_id, "id": media_id}, {"pair_id": 1})
    if doc and doc.get("pair_id"):   # a before/after goes as a pair, never half
        res = _col().delete_many({"company_id": company_id, "pair_id": doc["pair_id"]})
    else:
        res = _col().delete_one({"company_id": company_id, "id": media_id})
    if not res.deleted_count:
        raise HTTPException(status_code=404, detail="Not found")
    return {"ok": True}
