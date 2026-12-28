"""What Voyce knows about an author: notes only they could give (a real experience, a step
they always take, a number from their work, an opinion they argue), so daily posts carry
something no other AI post has.

Notes come from a weekly question (answered in Queue, or on the approve page straight from
the approval email), from notes the author adds, or from a talk or podcast of theirs (Voyce
reads the transcript). Each daily post is built around one note, rotating so none repeats
soon; the invented-history check treats every note as the author's real past.

Everything here is optional: an author who never answers gets the same news-led posts as
before. Questions follow LinkedIn ghostwriters' interview practice: ask about a recent
moment, never "what do you want to write about".
"""
import hashlib
import logging
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from pydantic import BaseModel

import auth as auth_module
import db
import partners
import ratelimit

router = APIRouter()

KINDS = {"experience": "A real experience", "achievement": "A win or result", "process": "How they do it",
         "data": "A number from their work", "opinion": "An opinion", "other": "Something else",
         "client": "A client's words",   # client: from the weekly capture, shared with the client's OK (2 Dec 2026)
         "thanks": "Someone to thank"}    # thanks: the monthly thank-you post, names as the person typed them (6 Dec 2026)
# Interleaved by kind so consecutive weeks never ask the same sort of thing.
QUESTIONS = [
    ("experience", "What decision took up most of your week, and what made it hard?"),
    ("opinion", "What's something your industry is getting wrong right now?"),
    ("process", "What's a step you always take that most people in your field skip?"),
    ("data", "What number are you watching closely at work right now, and why?"),
    ("experience", "What did a client or colleague say recently that surprised you?"),
    ("opinion", "What common advice sounds good but fails in practice?"),
    ("process", "What question keeps coming up with clients, and how do you answer it?"),
    ("data", "What's a recent result you can share: a before and after, a deal, a metric?"),
    ("experience", "What have you learned the hard way this month?"),
    ("opinion", "What belief about your work have you changed your mind on?"),
    ("process", "What advice do you find yourself repeating to people?"),
    ("experience", "What's a mistake you've seen (or made) lately that others could learn from?"),
]
MAX_NOTES = 80
MIN_LEN, MAX_LEN = 12, 8000   # 8000: a written story of a page or two (it was 3000, cut silently: Thahseen, 24 Nov 2026)
# Long notes (24 Nov 2026): the writer reads each note's first 500 characters (record_block) and the day's note's
# first DAY_NOTE_CHARS, so a story pasted as an article lost its moment and its numbers ("40% of deals closed in 27
# days" sat at character 1,100). A note over SPLIT_OVER is split into post-sized story cards, in the author's words;
# the original stays, counted as used once so its cards come first.
SPLIT_OVER, CARD_MAX, MAX_CARDS = 700, 480, 6
DAY_NOTE_CHARS = 2500
# What the writer and the gate see of the notes (29 Nov 2026 audit: it was the last 12 at 500 characters, so a
# profile with 34 notes had 90% of them invisible and a true number from an unseen note read as invented).
WHOLE_NOTES, WHOLE_NOTE_CHARS, INDEX_CHARS, INDEX_BLOCK_MAX, GATE_NOTES_CHARS = 12, 800, 160, 6000, 40000   # the gate is the only record of the past: every note whole
logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def week_key(when: datetime | None = None) -> str:
    iso = (when or datetime.now(timezone.utc)).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def question_for(company: dict, when: datetime | None = None) -> dict:
    """This week's question for a profile, and whether it was answered or skipped."""
    wk = week_key(when)
    iso_week = int(wk.split("W")[1])
    offset = int(hashlib.md5(str(company.get("id", "")).encode()).hexdigest()[:4], 16)
    kind, text = QUESTIONS[(iso_week + offset) % len(QUESTIONS)]
    state = company.get("weekly_q") or {}
    status = state.get("status", "") if state.get("week") == wk else ""
    return {"week": wk, "kind": kind, "text": text, "status": status}


def _owned(company_id: str, user_id: str) -> dict:
    c = db.companies.find_one({"id": company_id}, {"_id": 0})
    if not c or c.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return c


def _clean_text(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    if len(text) < MIN_LEN:
        raise HTTPException(status_code=400, detail="Write a sentence or two, so there's something to build a post on.")
    return text[:MAX_LEN]


def add(company: dict, text: str, kind: str = "other", source: str = "added", question: str = "") -> dict:
    """Save one note on a profile. Answering this week's question marks the week answered."""
    notes = list(company.get("author_notes") or [])
    if len(notes) >= MAX_NOTES:
        raise HTTPException(status_code=400, detail=f"A profile holds up to {MAX_NOTES} notes. Delete some old ones first.")
    note = {"id": "n_" + secrets.token_urlsafe(6), "text": _clean_text(text), "kind": kind if kind in KINDS else "other",
            "source": source if source in ("weekly", "added", "talk", "email", "capture") else "added",
            "question": str(question or "")[:200], "created_at": _now(), "uses": 0, "used_at": ""}
    update = {"$push": {"author_notes": note}}
    if source in ("weekly", "email"):
        update["$set"] = {"weekly_q": {"week": week_key(), "status": "answered"}}
    db.companies.update_one({"id": company["id"]}, update)
    if len(note["text"]) > SPLIT_OVER:
        note = {**note, "split": True}   # the story cards follow in a few seconds
        threading.Thread(target=split_and_store, args=(company["id"], note["id"], note["text"],
                                                       company.get("name") or "the author"), daemon=True).start()
    return note


def split_story(text: str, name: str) -> list[dict]:
    """A long note -> post-sized story cards: each moment with its numbers, in the author's own words."""
    from llm import generate_json
    prompt = f"""Below is a note {name} wrote about their own work or life. It is too long to build one post on.

Split it into up to {MAX_CARDS} short story cards. Each card is one moment, result, method or opinion that a single
LinkedIn post could be built on.

Rules:
- Use only what the note says. Never invent, embellish or generalise. Keep every number, name and detail exactly
  as written, and never add one.
- Each card: 1 to 3 plain sentences in the first person, the way {name} wrote it, under {CARD_MAX} characters.
- Put the specific moment and its number in each card: what happened, and what it led to.
- Skip scene-setting and anything generic that any professional could say.
- If the note stops mid-sentence, leave the unfinished part out.

NOTE:
{text[:MAX_LEN]}

Return ONLY JSON: {{"cards": [{{"kind": "experience|achievement|process|data|opinion", "text": "..."}}]}}"""
    data = generate_json(prompt, max_tokens=1400, temperature=0.2) or {}
    out = []
    for c in (data.get("cards") or [])[:MAX_CARDS]:
        t = " ".join(str(c.get("text") or "").split())
        if MIN_LEN <= len(t):
            out.append({"kind": c.get("kind") if c.get("kind") in KINDS else "experience", "text": t[:CARD_MAX + 120]})
    return out


def split_and_store(company_id: str, note_id: str, text: str, name: str) -> list[dict]:
    """Store a long note's story cards after it, and count the note as used once so its cards are picked first.
    Never raises: if splitting fails, the note stays as it was."""
    try:
        cards = split_story(text, name)
        if not cards:
            return []
        c = db.companies.find_one({"id": company_id}, {"_id": 0, "author_notes": 1}) or {}
        notes = c.get("author_notes") or []
        orig = next((n for n in notes if n.get("id") == note_id), None)
        if not orig or orig.get("split_into"):
            return []   # deleted meanwhile, or already split
        cards = cards[:max(0, MAX_NOTES - len(notes))]
        title = re.sub(r"^#+\s*", "", orig["text"].strip().split("\n")[0]).strip()
        title = title if len(title) <= 90 else title[:87].rsplit(" ", 1)[0] + "…"
        new = [{"id": "n_" + secrets.token_urlsafe(6), "text": x["text"],
                "kind": x.get("kind") if x.get("kind") in KINDS else "experience", "source": "split",
                "question": f"From your note: {title}"[:200], "created_at": _now(), "uses": 0, "used_at": "",
                "from_note": note_id} for x in cards]
        if not new:
            return []
        db.companies.update_one({"id": company_id, "author_notes.id": note_id},
                                {"$set": {"author_notes.$.split_into": [n["id"] for n in new],
                                          "author_notes.$.uses": max(1, int(orig.get("uses") or 0))}})
        db.companies.update_one({"id": company_id}, {"$push": {"author_notes": {"$each": new}}})
        return new
    except Exception:
        logger.exception("[notes] splitting a long note failed")
        return []


# ── A told story rests (28 Dec 2026, churn audit) ────────────────────────────────────────────────────────────────
# The day's note was the least used one, so a profile with few notes heard its own stories again within days: one
# customer's four unanswered drafts all retold something he had already approved 7 to 17 days before, one opinion went
# out four weeks running, and Thahseen got the same shop story on 26 and 28 Nov from two notes about it. Now a story
# rests 60 days and a point 30, with every other note that tells the same thing. When nothing is rested the post comes
# from the news and what they know, never from a story told again.
STORY_REST_DAYS, POINT_REST_DAYS = 60, 30
OWN_POST_DAYS = 180
POINT_KINDS = ("opinion", "process")
SAME_STORY = 0.6          # shared distinctive words, of the shorter text's
FRESH_ANSWER_DAYS = 30    # what they told Voyce lately, for a Personal Story
_COMMON = set("about above across after again against almost along already always another around because become been "
              "before being below between business client clients company could doesn during every first found going "
              "great group having helped however into just later learn learned little makes making might months more "
              "most myself never often other others people place really right should since small some something still "
              "teams than that their them then there these they thing things think this those three through today "
              "together under until using wanted week weeks were what when where which while with within without "
              "working would years your".split())


def _words(text) -> set:
    return {w.rstrip(".,") for w in re.findall(r"[a-z]{5,}|\d[\d,.]*", str(text or "").lower())} - _COMMON


def same_story(a, b) -> bool:
    """Two texts telling the same thing: most of the shorter one's names, numbers and distinctive words are in the other."""
    a, b = _words(a), _words(b)
    small = min(len(a), len(b))
    return small >= 5 and len(a & b) / small >= SAME_STORY


def _within(iso, days: int) -> bool:
    try:
        d = datetime.fromisoformat(str(iso))
    except ValueError:
        return False
    return datetime.now(timezone.utc) - (d if d.tzinfo else d.replace(tzinfo=timezone.utc)) < timedelta(days=days)


def resting(company: dict, drafts: list | tuple = ()) -> set:
    """The ids of the notes told too recently to tell again: used within their rest, or telling the same thing as one
    that was, or as one of drafts (recent_drafts: what they were sent lately, however it was made)."""
    notes = [n for n in company.get("author_notes") or [] if str(n.get("text") or "").strip()]
    used = [n for n in notes if n.get("used_at") and _within(
        n["used_at"], POINT_REST_DAYS if n.get("kind") in POINT_KINDS else STORY_REST_DAYS)]
    ids = {n.get("id") for n in used}
    # and what they told on LinkedIn themselves in the last half year (post_results.best_posts): their readers saw it
    drafts = list(drafts) + [p.get("text") or "" for p in company.get("best_posts") or [] if _within(p.get("at"), OWN_POST_DAYS)]
    for n in notes:
        if n.get("id") not in ids and (any(same_story(n["text"], u["text"]) for u in used)
                                       or any(same_story(n["text"], d) for d in drafts)):
            ids.add(n.get("id"))
    return ids


def recent_drafts(company_id: str, days: int = POINT_REST_DAYS) -> list:
    """The text of every post this profile was sent lately, posted or not: the author has read them all."""
    try:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        return [r["post_text"] for r in db.post_log.find(
            {"company_id": company_id, "timestamp": {"$gte": since}, "post_text": {"$nin": ["", None]}},
            {"_id": 0, "post_text": 1}).sort("timestamp", -1).limit(40)]
    except Exception:
        logger.exception("[notes] could not read recent drafts")
        return []


def rested(company: dict, drafts: list | tuple = ()) -> list:
    """The notes a new post may be built on."""
    out = resting(company, drafts)
    return [n for n in company.get("author_notes") or [] if str(n.get("text") or "").strip() and n.get("id") not in out]


# What a story post needs to stand on (28 Dec 2026: a 28-word note became a 210-word post, three quarters of it
# general advice; a client's own words can be short).
TELL_WORDS = 35


def tellable(note: dict) -> bool:
    text = str(note.get("text") or "")
    if len(set(re.findall(r"\b(?:19|20)\d\d\b", text))) >= 4:   # a career in dates is a CV, not a moment
        return False
    return len(text.split()) >= (8 if note.get("kind") == "client" else TELL_WORDS)


def thin(company: dict) -> dict | None:
    """A real experience or result they mentioned too briefly to tell: the best thing to ask them about."""
    hits = [n for n in rested(company) if n.get("kind") in ("experience", "achievement") and not tellable(n)
            and len(str(n.get("text") or "").split()) >= 8]
    return hits[0] if hits else None


def fresh_answer(company: dict) -> dict | None:
    """A real experience they told Voyce in the last month (the weekly question or a draft's question), not used yet."""
    hits = [n for n in rested(company) if n.get("source") in ("capture", "weekly", "email", "talk")
            and n.get("kind") in ("experience", "achievement") and not int(n.get("uses") or 0)
            and _within(n.get("created_at"), FRESH_ANSWER_DAYS)]
    return hits[-1] if hits else None


def pick(company: dict, kinds: tuple[str, ...] | None = None, drafts: list | tuple = (), story: bool = False) -> dict | None:
    """The note today's post is built around: the least used, then the longest unused. With kinds, only
    notes of those kinds are considered when any exist (a Lesson Learned wants an experience, a Hot Take an
    opinion), so the writer isn't handed an opinion and told to tell it as a story (26 Nov 2026). A note told lately
    is resting (above); None when all that fit are. story: only a note with enough in it to be the whole post."""
    notes = company.get("author_notes") or []
    if not notes:
        return None
    # "Use it today" (22 Nov 2026): the answer just given is the one today's rewrite is built on
    forced = company.get("_force_note_id")
    if forced:
        hit = next((n for n in notes if n.get("id") == forced), None)
        if hit:
            return hit
    # a "thanks" note is kept for its own thank-you post (capture.thanks_due), never handed to another type
    if not (kinds and "thanks" in kinds):
        notes = [n for n in notes if n.get("kind") != "thanks"] or []
        if not notes:
            return None
    out = resting(company, drafts)
    if kinds:
        fitting = [n for n in notes if n.get("kind") in kinds]
        if fitting:
            notes = fitting
    notes = [n for n in notes if n.get("id") not in out and (not story or tellable(n))]
    if not notes:
        return None
    return sorted(notes, key=lambda n: (int(n.get("uses") or 0), n.get("used_at") or "", n.get("created_at") or ""))[0]


def mark_used(company_id: str, note_id: str) -> None:
    try:
        c = db.companies.find_one({"id": company_id}, {"_id": 0, "author_notes": 1}) or {}
        notes = c.get("author_notes") or []
        for n in notes:
            if n.get("id") == note_id:
                n["uses"] = int(n.get("uses") or 0) + 1
                n["used_at"] = _now()
        db.companies.update_one({"id": company_id}, {"$set": {"author_notes": notes}})
    except Exception:
        pass   # rotation is a nicety; never break a post over it


def _note_line(n: dict, chars: int) -> str:
    text = " ".join(str(n.get("text", "")).split())
    return f"- ({KINDS.get(n.get('kind'), 'Note')}) {text[:chars]}" + ("…" if len(text) > chars else "")


def record_block(company: dict, gate: bool = False) -> str:
    """The author's own notes. For the writer: the most relevant ones whole (unused first, then newest), then an
    index line for every other note, so nothing the author told Voyce is unknown to it. For the gate (gate=True):
    every note whole, within GATE_NOTES_CHARS, newest first, so a real detail never reads as invented."""
    notes = [n for n in (company.get("author_notes") or []) if str(n.get("text", "")).strip()]
    if not notes:
        return ""
    newest_first = list(reversed(notes))
    head = "Things the author told Voyce, in their own words (real; use only what's said, never embellish):\n"
    if gate:
        lines, total = [], 0
        for n in newest_first:
            ln = _note_line(n, MAX_LEN)
            if total + len(ln) > GATE_NOTES_CHARS:
                ln = _note_line(n, INDEX_CHARS)
            lines.append(ln); total += len(ln)
        return head + "\n".join(lines)
    told = resting(company)   # told lately: named at the end as what not to tell again, never handed over whole
    done = [n for n in newest_first if n.get("id") in told]
    newest_first = [n for n in newest_first if n.get("id") not in told]
    whole = sorted(newest_first, key=lambda n: bool(n.get("used_at")))[:WHOLE_NOTES]   # stable: unused first, then newest
    whole_ids = {id(n) for n in whole}
    lines = [_note_line(n, WHOLE_NOTE_CHARS) for n in whole]
    rest, total = [], 0
    for n in newest_first:
        if id(n) in whole_ids:
            continue
        ln = _note_line(n, INDEX_CHARS)
        if total + len(ln) > INDEX_BLOCK_MAX:
            rest.append(f"- (and {len(newest_first) - len(whole) - len(rest)} more notes on file)"); break
        rest.append(ln); total += len(ln)
    out = head + "\n".join(lines)
    if rest:
        out += "\nAlso on file (the start of each; real, so never contradict them; ask nothing of them beyond what is shown):\n" + "\n".join(rest)
    if done:
        out = (out if lines else "") + ("\n" if lines else "") + (
            "ALREADY TOLD in the last weeks (real, but the author and their readers have just seen them: don't tell these "
            "again, and don't build the post on them):\n" + "\n".join(_note_line(n, INDEX_CHARS) for n in done[:20]))
    return out


def prompt_block(note: dict) -> str:
    """Today's material: the post is built around this note and nothing else from the author's past;
    the news is context only where it genuinely connects."""
    return ("\n\nTODAY'S MATERIAL FROM THE AUTHOR (their own words, real):\n"
            f"\"{str(note.get('text', ''))[:DAY_NOTE_CHARS]}\"\n"
            "This post IS this material: tell this one story or make this one point fully. Use today's news "
            "as the hook or as context only where it genuinely connects; if it doesn't, write from this alone "
            "and leave the news out. Keep every detail exactly as they said it: don't add numbers, names, "
            "dates or events they didn't give.\n"
            f"LENGTH: about {_fit_words(note)} words, whatever the general length says. That is what this material "
            "carries; never fill it out with general advice.")


def _fit_words(note: dict) -> int:
    return max(90, min(240, 3 * len(str(note.get("text") or "").split())))


def extract_from_transcript(transcript: str, name: str) -> list[dict]:
    """Pull what only the speaker could say out of a talk or podcast transcript."""
    from llm import generate_json
    prompt = f"""Below is a transcript of a talk, podcast or interview where {name} speaks.

Pull out up to 8 things only {name} could say: a real experience or story, a method or steps
they use, a number from their own work, or an opinion they argue.

Rules:
- Use only what the speaker actually says. Never invent, embellish or generalise.
- Skip anything generic that any professional could say.
- If you can't tell which speaker is {name}, use only clear first-person statements.
- Write each as one or two plain sentences in the first person, the way {name} would say it.

TRANSCRIPT:
{transcript[:14000]}

Return ONLY JSON: {{"notes": [{{"kind": "experience|process|data|opinion", "text": "..."}}]}}"""
    data = generate_json(prompt, max_tokens=1400, temperature=0.2) or {}
    out = []
    for n in (data.get("notes") or [])[:8]:
        text = str(n.get("text") or "").strip()
        if len(text) >= MIN_LEN:
            out.append({"kind": n.get("kind") if n.get("kind") in KINDS else "other", "text": text[:MAX_LEN]})
    return out


# ── API ───────────────────────────────────────────────────────────────────────
def _user(x_token: str | None) -> dict:
    user = auth_module.get_user_by_token(x_token or "")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    partner = partners.seat_missing(user)   # invite-only, as in main._require_user
    if partner:
        raise HTTPException(status_code=402, detail=partners.seat_needed_detail(partner))
    return user


def _public(note: dict) -> dict:
    return {k: note.get(k) for k in ("id", "text", "kind", "source", "question", "created_at", "uses", "used_at",
                                     "from_note", "split_into", "split")}


class NoteIn(BaseModel):
    text: str = ""
    kind: str = "other"
    source: str = "added"
    question: str = ""


class TalkIn(BaseModel):
    url: str = ""


@router.get("/notes/questions")
def questions(x_token: str = Header(None)):
    """This week's question for each of the user's profiles (for Queue)."""
    user = _user(x_token)
    out = []
    for c in db.companies.find({"user_id": user["id"]}, {"_id": 0, "id": 1, "name": 1, "weekly_q": 1}):
        out.append({"company_id": c["id"], "name": c.get("name", ""), **question_for(c)})
    return out


@router.get("/companies/{company_id}/notes")
def list_notes(company_id: str, x_token: str = Header(None)):
    user = _user(x_token)
    c = _owned(company_id, user["id"])
    return {"notes": [_public(n) for n in reversed(c.get("author_notes") or [])], "question": question_for(c)}


@router.post("/companies/{company_id}/notes")
def add_note(company_id: str, body: NoteIn, x_token: str = Header(None)):
    user = _user(x_token)
    ratelimit.allow(f"notes:{user['id']}", 30, 60) or _too_fast()
    c = _owned(company_id, user["id"])
    note = add(c, body.text, body.kind, body.source if body.source in ("weekly", "added") else "added", body.question)
    _track(user["id"], "note_added", {"source": note["source"], "kind": note["kind"]})
    return _public(note)


@router.delete("/companies/{company_id}/notes/{note_id}")
def delete_note(company_id: str, note_id: str, x_token: str = Header(None)):
    user = _user(x_token)
    c = _owned(company_id, user["id"])
    db.companies.update_one({"id": c["id"]}, {"$set": {"author_notes": [n for n in (c.get("author_notes") or []) if n.get("id") != note_id]}})
    return {"ok": True}


@router.post("/companies/{company_id}/notes/transcribe")
async def transcribe_answer(company_id: str, file: UploadFile = File(...), x_token: str = Header(None)):
    """A spoken answer (voice.py) as text, for the answer box in Queue: the author checks it, then saves it as usual.
    Nothing is stored here."""
    import voice
    user = _user(x_token)
    ratelimit.allow(f"voice:{user['id']}", 20, 3600) or _too_fast()
    _owned(company_id, user["id"])
    try:
        return {"text": voice.transcribe(await file.read(), file.filename or "answer.webm", file.content_type or "audio/webm")}
    except voice.VoiceRejected as e:
        raise HTTPException(status_code=400, detail=str(e))
    except voice.VoiceUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/companies/{company_id}/notes/skip-week")
def skip_week(company_id: str, x_token: str = Header(None)):
    user = _user(x_token)
    c = _owned(company_id, user["id"])
    db.companies.update_one({"id": c["id"]}, {"$set": {"weekly_q": {"week": week_key(), "status": "skipped"}}})
    return {"ok": True}


@router.post("/companies/{company_id}/notes/from-talk")
def notes_from_talk(company_id: str, body: TalkIn, x_token: str = Header(None)):
    """A YouTube talk or podcast of theirs → notes, for them to review and keep or delete."""
    user = _user(x_token)
    ratelimit.allow(f"notes-talk:{user['id']}", 5, 3600) or _too_fast()
    c = _owned(company_id, user["id"])
    url = (body.url or "").strip()
    if not re.match(r"^https?://(www\.|m\.)?(youtube\.com|youtu\.be)/", url):
        raise HTTPException(status_code=400, detail="Paste a YouTube link to a talk, podcast or interview of yours.")
    from processor import process_input
    try:
        transcript = process_input("youtube", url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise HTTPException(status_code=502, detail="Couldn't read that video's transcript. Try another link.")
    try:
        found = extract_from_transcript(transcript, c.get("name") or "the speaker")
    except Exception:
        raise HTTPException(status_code=502, detail="Couldn't read the talk just now. Try again in a minute.")
    if not found:
        raise HTTPException(status_code=404, detail="Nothing in that talk sounded like only you could say it. Try another one.")
    room = MAX_NOTES - len(c.get("author_notes") or [])
    added = []
    for n in found[:max(0, room)]:
        note = {"id": "n_" + secrets.token_urlsafe(6), "text": n["text"], "kind": n["kind"], "source": "talk",
                "question": url[:200], "created_at": _now(), "uses": 0, "used_at": ""}
        added.append(note)
    if added:
        db.companies.update_one({"id": c["id"]}, {"$push": {"author_notes": {"$each": added}}})
    _track(user["id"], "notes_from_talk", {"found": len(added)})
    return {"added": [_public(n) for n in added]}


def _too_fast():
    raise HTTPException(status_code=429, detail="Too many at once. Wait a minute and try again.")


def _track(uid, event, props):
    try:
        import analytics
        analytics.capture(uid, event, props)
    except Exception:
        pass
