"""The Instagram version of a day's post (1 Dec 2026): the same idea, made the way Instagram rewards it, kept beside
the LinkedIn draft for the author to post by hand or, once their account is connected, published when they approve.

What it is (from the 30 Nov 2026 audit, Desktop/voyce-samples/instagram-audit-2026-11-30):
- a carousel of 5-9 slides in the profile's deck design, 4:5 (1080x1350). Slide 2 is written to stand alone, because
  Instagram shows a carousel's second slide to people who didn't swipe; the last slide asks for a save or a send. Small
  accounts' carousels did 1.25x their median against 0.71x for single images, so a card becomes slide 1 of a deck;
- or, when the post is one sharp opinion or a short story that would make a thin deck, one text card in the tweet
  style (the card retired on LinkedIn comes back here, as an image);
- an Instagram caption: the hook in the first line (the feed cuts at about 125 characters), plain words people search
  for early on (Instagram posts are in Google since July 2025, and Meta scores recommended posts on how informative
  they are), one call to action (save or send), 3-5 specific hashtags (Instagram caps a post at 5);
- alt text for the first slide;
- a reel script the author films on their phone: a spoken hook for the first 3 seconds, 3-5 beats with on-screen text,
  a close, the cover text. We can't film them, and reels without a face or real footage don't break out.

Same facts as the post only: the deck is checked for any number the post doesn't have, and falls back to the card.

The week (1 Dec 2026 funnel pass; research in instagram-audit-2026-11-30/research/funnel-2026-12-01 and creators.md §6-10):
- 3 Instagram posts a week by default, 5 when asked, not one a day. Buffer (2.1M posts, 102k accounts): 3-5 posts a
  week more than doubles follower growth against 1-2, with smaller gains above that; in our 40-creator study small
  accounts post about 1.4 a week and posting more didn't raise their per-post numbers.
- Each Instagram day has one job, in this order: "share" (the day's idea as a carousel or card that people send on),
  "personal" (a real moment from the author's notes over their own photo: personal moments were among small
  accounts' top posts, their designed tip carousels at the bottom), "reel" (the script to film, slides as the fallback:
  reels are what Instagram shows to non-followers).
- Every ask is a send ask first ("send this to the founder who..."): Mosseri, Oct 2026, values posts people send to a
  friend far above comments; in our study share/tag asks scored 1.18x, save 0.97x, link in bio 0.72x. A comment
  keyword ask ("Comment PLAN and I'll send you...") only when the author set a free thing to send, once a week:
  keyword asks brought leads only when they gave something usable at once (one 50-post study), and reach no more.
- Posting is by hand until Meta's setup is live (IG_AUTOPOST=1): the page gives the steps, including a trending song
  (Mosseri: music helps photo posts; Instagram's API can't add licensed music to a carousel).
"""
import base64
import io
import logging
import re
import secrets
import threading
import os
import zipfile
from datetime import date, datetime, timezone

import db

logger = logging.getLogger(__name__)
SLIDE_W, SLIDE_H = 1080, 1350
JPEG_Q = 90
MAX_SLIDES = 10
REEL_LANGS = ("English", "Hinglish", "Hindi")
AUTOPOST_LIVE = os.getenv("IG_AUTOPOST", "") == "1"   # posting for them waits for Meta's setup; until then, by hand
PER_WEEK = (3, 5)
_ORDER = {3: ("share", "personal", "reel"), 5: ("share", "personal", "share", "reel", "share")}
# each Instagram day's one job: (label, what to tell the author about it)
ROLES = {
    "share": ("Get it shared", "Made for people to send to a friend. Instagram counts sends more than anything else "
                               "when it decides who else sees a post."),
    "personal": ("Build trust", "A real moment from your work, told with your own photos. Real-photo posts earned "
                                "about 5 times the likes of text posts from the same accounts we studied."),
    "reel": ("Reach new people", "Reels are what Instagram shows to people who don't follow you yet. Film the script "
                                 "below; if you can't today, post the slides instead."),
}

_GENERIC_TAGS = {"#motivation", "#success", "#love", "#instagood", "#viral", "#explore", "#explorepage", "#trending",
                 "#reels", "#instagram", "#fyp", "#foryou", "#inspiration", "#business", "#entrepreneur", "#life",
                 "#goals", "#mindset", "#linkedin", "#follow", "#like", "#likeforlikes"}

_SYSTEM = """You turn one LinkedIn post into its Instagram version, for the same author, in the same voice. You write
like the author, not like a social media manager: no hype, no emojis unless the post uses them, no "Hey fam", no
"link in bio", no questions written to farm comments, no "Comment YES".

Facts: use only what the post says. Never add a number, client, company, place, date or story the post doesn't have.

Return only JSON."""

_PROMPT = """The author: {who}
{place}
Their LinkedIn post (already approved for facts):
---
{post}
---
{deck_note}
Write its Instagram version as JSON:
{{
  "format": "carousel" or "card",
  "card_text": "...",
  "caption": "...",
  "hashtags": ["#...", "#..."],
  "tag": ["..."],
  "reel": {{"hook": "...", "beats": [{{"say": "...", "on_screen": "..."}}], "close": "...", "cover_text": "...",
           "seconds": 25, "film": "..."}}
}}

format: "carousel" when the post has steps, lessons, a method, a list, a before/after or several beats a reader would
save; "card" when it is one sharp opinion or a short story that reads in one go (it would make a thin deck).{fixed_format}

card_text (only for "card"; else ""): the post's sharpest line, 12-25 words, in the author's own words from the post,
as it would read on a text card. One idea only. Line breaks only where a pause belongs. No hashtags, no question.

caption (2 Dec 2026 Instagram study, 5,124 posts): the first line at most 40 characters and never a question: a
moment, a number or a plain claim from the post, and it must make sense on its own. Name the topic naturally in the
first two lines, in the words people search for; never a "This is for…" sentence. Then 2-4 short paragraphs, 50-120
words in all, a blank line between paragraphs, written as paragraphs (not one line per sentence). The slides carry the
points, so the caption gives the why or the story behind them. {cta_rule} No hashtags inside the caption.

hashtags: 2 (3 at most), lowercase, specific to this topic and this author's audience or city (#salesleadership,
#punecoach). Never generic ones (#motivation, #success, #business, #entrepreneur, #viral, #reels).

tag: up to 3 people or organisations the post itself names who took part in it (a client, co-host, partner, event
organiser), exactly as written in the post; [] when it names nobody. Never invent one.

{reel_rules}"""

_REEL_SOLO = """reel: a 20-30 second script the author films on their phone, talking to camera, in {lang}. Short reels
travel furthest for small accounts (under 20 s: 1.27x their usual views; 45-90 s: 0.85x).
- hook: the first sentence, at most 12 words. It puts the viewer inside their own situation ("You've rewritten that
  email three times."), gives a number from the post, or swaps words ("Instead of 'sorry to bother you', say…").
  Never open with a framework's name, a credential, "Hi", "Welcome", "Day N", "In this video" or a question.
- beats: 2 or 3. say = one spoken line of at most 20 words; on_screen = the text shown with it, at most 6 words.
- close: one line that lands the point, then the same ask as the caption.
- cover_text: at most 6 words, for the reel's cover.
- seconds: your estimate of the spoken length (20-30).
- film: one line on where and how to film it (e.g. "At your desk, phone at eye level, one take per beat")."""

_REEL_PAIR = """reel: this week's reel is a TWO-PERSON one (two people on screen were 14% of top small-account reels and
4% of the bottom; collab reels got 1.36x views): the author asks a client or colleague 3 short questions about the
post's topic and they answer in their own words, 30-45 seconds, in {lang}. Write only the author's lines.
- hook: the author's first sentence to camera, at most 12 words, naming the situation the guest will speak to. Never
  a credential, "Hi", "Welcome" or a question.
- beats: exactly 3. say = the question the author asks (at most 15 words); on_screen = the question as on-screen
  text, at most 6 words.
- close: the author's one closing line, then the same ask as the caption.
- cover_text: at most 6 words, for the reel's cover.
- seconds: your estimate (30-45).
- film: one line on who to ask (a client, a colleague, a peer they've worked with) and how (side by side, one phone,
  invite them as collaborator when posting)."""

_IG_DECK = """
This deck is for Instagram, not LinkedIn (2 Dec 2026 study: 8-10 slides scored 1.22x an account's other carousels,
2-3 slides 0.77x; the winning covers carry about 9 words):
- 8 to 10 slides in all: the cover, the context slide, 5 to 7 content slides, a recap only when it helps, the last
  slide. Fewer only when the content truly has less.
- hook_slide: the headline only, at most 12 words, never a question and never a detail-free "N ways…" line; leave
  subtext, audience, wrong_head and right_head empty so the cover stays light.
- context_slide is a second hook: Instagram shows slide 2 to people who didn't swipe, so it must stand alone and pull
  them in (a sharp line or the stakes from the content), never "here's why" or "let's break it down".
- No "Most people… / What works" contrast boxes and no claims about what "most people" do unless the content says it.
- No promotion slides.
- cta_slide: a send ask that names who to send it to ("Send this to the manager who runs your reviews"); a save
  ask only for a checklist or method people come back to. Then follow in 2-5 words.
- Use only facts and numbers that are in the content."""


def _col():
    return db.ig_versions


def settings(company: dict | None) -> dict:
    c = company or {}
    lang = c.get("ig_reel_lang") or "English"
    try:
        per = int(c.get("ig_per_week") or 3)
    except (TypeError, ValueError):
        per = 3
    offer = c.get("ig_offer") if isinstance(c.get("ig_offer"), dict) else {}
    return {"enabled": bool(c.get("ig_enabled")), "autopost": AUTOPOST_LIVE and bool(c.get("ig_autopost")),
            "reel_lang": lang if lang in REEL_LANGS else "English", "per_week": per if per in PER_WEEK else 3,
            "offer_word": str(offer.get("word") or "")[:20], "offer_what": str(offer.get("what") or "")[:120],
            "manual": not AUTOPOST_LIVE}


# ── The week: which days get an Instagram post, and each one's job ───────────────────────────────────────────────
def local_today(company: dict) -> date:
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    try:
        return datetime.now(ZoneInfo(valid_tz((company or {}).get("timezone", "")) or DEFAULT_TZ)).date()
    except Exception:
        return date.today()


def ig_days(company: dict) -> list:
    """The weekdays (Monday 0) that get an Instagram post: spread over the profile's posting days. A profile that
    posts every day gets them on weekdays (Mon, Wed, Fri for 3)."""
    try:
        days = sorted({int(d) for d in ((company or {}).get("post_days") or []) if 0 <= int(d) <= 6})
    except (TypeError, ValueError):
        days = []
    days = days or list(range(7))
    if len(days) == 7:
        days = [0, 1, 2, 3, 4]
    n = settings(company)["per_week"]
    if len(days) <= n:
        return days
    return [days[int(i * (len(days) - 1) / (n - 1))] for i in range(n)]   # rounded down: Mon Wed Sat, not Mon Fri Sat


def role_for(company: dict, day: date) -> str:
    """That day's Instagram job ("share", "personal", "reel"), or "" when it isn't an Instagram day."""
    days = ig_days(company)
    if day.weekday() not in days:
        return ""
    order = _ORDER[settings(company)["per_week"]]
    i = days.index(day.weekday())
    return order[i] if i < len(order) else "share"


def lead_day(company: dict, day: date) -> bool:
    """The week's one comment-keyword ask: the first Instagram day, when the author set a free thing to send."""
    s = settings(company)
    days = ig_days(company)
    return bool(s["offer_word"] and s["offer_what"] and days and day.weekday() == days[0])


def week_plan(company: dict) -> list:
    """[{"day": "Mon", "role": "share", "label": "Get it shared"}] for the profile's Instagram days."""
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    order = _ORDER[settings(company)["per_week"]]
    out = []
    for i, d in enumerate(ig_days(company)):
        role = order[i] if i < len(order) else "share"
        out.append({"day": names[d], "role": role, "label": ROLES[role][0]})
    return out


def _who(company: dict) -> str:
    bits = [company.get("name", "")]
    for k in ("designation", "industry"):
        if company.get(k):
            bits.append(str(company[k]))
    return ", ".join(b for b in bits if b)[:300]


def _place(company: dict) -> str:
    for k in ("city", "location", "region", "country"):
        if company.get(k):
            return f"Where they work: {str(company[k])[:80]}"
    return ""


_SEND_RULE = ('End with one call to action on its own line: send it to the one person who needs it, and name who '
              '("Send this to the founder who still runs every sales call"). Ask for a save instead only when the post '
              'is a checklist or a method someone will come back to.')


def _keyword_line(company: dict) -> str:
    s = settings(company)
    word = re.sub(r"[^A-Za-z0-9]", "", s["offer_word"]).upper()
    return f"Comment {word} and I'll send you {s['offer_what'].rstrip('.')}." if word and s["offer_what"] else ""


def pair_week(day: date | None = None) -> bool:
    """Every other week the reel is a two-person one (a client or colleague answering 3 questions)."""
    return (day or date.today()).isocalendar()[1] % 2 == 0


def _plan(company: dict, post_text: str, deck_exists: bool, lead: bool = False) -> dict:
    from llm import claude_json, CLAUDE_CAROUSEL_MODEL, CLAUDE_CAROUSEL_EFFORT
    lang = settings(company)["reel_lang"]
    lang = lang if lang != "Hinglish" else ("Hinglish (Hindi and English mixed, written in Roman letters, as people "
                                            "speak in Indian cities)")
    kw = _keyword_line(company) if lead else ""
    cta_rule = (f'End with this exact line on its own: "{kw}" (it replaces the send ask).' if kw else _SEND_RULE)
    pair = pair_week(local_today(company))
    prompt = _PROMPT.format(cta_rule=cta_rule,
        who=_who(company), place=_place(company), post=post_text.strip()[:6000],
        deck_note=("Its LinkedIn version is a carousel; the same slides go on Instagram.\n" if deck_exists else ""),
        fixed_format=('\nThis one is a carousel already: set format to "carousel".' if deck_exists else ""),
        reel_rules=(_REEL_PAIR if pair else _REEL_SOLO).format(lang=lang))
    plan = claude_json(prompt, system=_SYSTEM, model=CLAUDE_CAROUSEL_MODEL, effort=CLAUDE_CAROUSEL_EFFORT, timeout=180)
    return plan if isinstance(plan, dict) else {}


def _clean_caption(text: str) -> str:
    text = re.sub(r"(?m)^\s*#\w+(\s+#\w+)*\s*$", "", str(text or ""))   # a hashtag line inside the caption
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:2000]


def _clean_tags(tags) -> list:
    out = []
    for t in tags or []:
        t = "#" + re.sub(r"[^a-z0-9_]", "", str(t).lower().lstrip("#"))
        if len(t) > 2 and t not in _GENERIC_TAGS and t not in out:
            out.append(t)
    return out[:3]   # 2 Dec 2026: top carousels use a median of 0 hashtags, 6+ score 0.85x; Instagram caps at 5


def _clean_people(names, source: str) -> list:
    """Who to tag or invite as collaborator: names the writer took from the post or note, kept only when that text
    really names them (never an invented person)."""
    out, low = [], (source or "").lower()
    for n in names or []:
        n = " ".join(str(n).split())[:60]
        if len(n) > 2 and n.lower() in low and n not in out:
            out.append(n)
    return out[:3]


def _clean_reel(reel) -> dict:
    r = reel if isinstance(reel, dict) else {}
    beats = [{"say": str(b.get("say", "")).strip()[:300], "on_screen": str(b.get("on_screen", "")).strip()[:60]}
             for b in (r.get("beats") or []) if isinstance(b, dict) and str(b.get("say", "")).strip()][:5]
    try:
        secs = max(10, min(180, int(r.get("seconds") or 25)))
    except (TypeError, ValueError):
        secs = 25
    return {"hook": str(r.get("hook", "")).strip()[:200], "beats": beats, "close": str(r.get("close", "")).strip()[:300],
            "cover_text": str(r.get("cover_text", "")).strip()[:60], "seconds": secs,
            "film": str(r.get("film", "")).strip()[:200], "pair": bool(r.get("pair"))}


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _new_numbers(deck: dict, post_text: str) -> list:
    """Numbers on the slides that the post doesn't have (small counts like "3 steps" are fine)."""
    from autonomous import _strings_in
    have = {n.replace(",", "") for n in _NUM.findall(post_text or "")}
    out = []
    for s in _strings_in({k: v for k, v in deck.items() if k != "post_text"}):
        for n in _NUM.findall(s):
            v = n.replace(",", "")
            try:
                small = float(v) <= 10
            except ValueError:
                small = False
            if v not in have and not small:
                out.append(n)
    return out


def _jpeg_b64(im) -> str:
    from PIL import Image
    im = im.convert("RGB")
    if im.size != (SLIDE_W, SLIDE_H):
        im = im.resize((SLIDE_W, SLIDE_H), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=JPEG_Q, optimize=True, progressive=True)
    return base64.b64encode(buf.getvalue()).decode()


def _author(company: dict) -> dict | None:
    try:
        import linkedin as li
        return li.author_for_profile(company, company.get("user_id", "")) or None
    except Exception:
        return None


def _deck_slides(content: dict, company: dict, author) -> list:
    """The deck within MAX_SLIDES, trimmed BEFORE it's drawn: cutting the drawn deck dropped its last slide (the
    save/send ask) and left every page numbered "n / 11" in a 10-slide post (2 Dec 2026). The pull quote goes first,
    then the context slide, then middle points; the cover, the cheat sheet and the ask always stay."""
    from carousel import render_carousel_slides
    content = dict(content or {})
    slides = render_carousel_slides(content, company, author=author)
    # the deck design adds slides of its own (a pull quote, an overview, a cheat sheet), so it's drawn, then trimmed
    # and drawn again until it fits: the pull quote first, then the context slide, then middle points
    for key in ("pull_quote", "context_slide"):
        if len(slides) <= MAX_SLIDES:
            break
        if content.get(key):
            content[key] = None
            slides = render_carousel_slides(content, company, author=author)
    steps = list(content.get("content_slides") or [])
    while len(slides) > MAX_SLIDES and len(steps) > 2:
        steps.pop(len(steps) // 2)
        content["content_slides"] = steps
        slides = render_carousel_slides(content, company, author=author)
    return slides[:MAX_SLIDES]


def _card_slide(text: str, company: dict, author):
    import designs
    from carousel import _card_author
    name, avatar = _card_author(company.get("name", "") or "Voyce", author)
    return designs.post_card("light", text, name, avatar)


def _proof(company: dict, post_text: str, k: int = 3) -> list:
    """The author's real work pictures for this post (work_media.py): when the post names a brand or award they have
    pictures of, up to k of them (results first when the post has numbers), else the one team picture that fits.
    On Instagram the work itself is the strongest proof, and it turns a single card into a carousel."""
    try:
        import work_media
        top = work_media.match(company, post_text)
        if not top:
            return []
        if top.get("kind") == "team":
            return [top]
        tags = {t.lower() for t in top.get("tags") or []}
        same = [d for d in db.work_media.find({"company_id": company["id"], "kind": {"$ne": "team"}}, {"_id": 0})
                if d["id"] != top["id"] and tags & {t.lower() for t in d.get("tags") or []}]
        order = {"results": 0, "campaign": 1, "award": 2}
        same.sort(key=lambda d: (order.get(d.get("kind"), 3), int(d.get("uses") or 0)))
        return [top] + same[:k - 1]
    except Exception:
        logger.exception("[Instagram] work pictures")
        return []


def _proof_slides(docs: list) -> tuple[list, list]:
    import work_media
    slides, alts = [], []
    for d in docs:
        try:
            slides.append(_jpeg_b64(work_media.picture(d, SLIDE_W, SLIDE_H)))
            what = d.get("note") or ", ".join(d.get("tags") or [])
            alts.append(f"{d.get('kind', 'work').capitalize()} picture: {what}"[:1000] if what else "")
        except Exception:
            logger.exception("[Instagram] work picture failed")
    return slides, alts


def _deck_alt(deck: dict, company: dict) -> str:
    hook = deck.get("hook_slide") or {}
    line = " ".join(x for x in (hook.get("headline", ""), hook.get("subtext", "")) if x).strip()
    return f"Carousel by {company.get('name', '')}: {line}"[:1000] if line else ""


# ── The personal post (1 Dec 2026) ────────────────────────────────────────────────────────────────────────────────
# A real moment from the author's notes (an experience or achievement they told Voyce), told over their own photo:
# slide 1 their photo with the moment in one line, then the moment in 2-4 short text slides, then what it taught
# them. Nothing is invented: the writer only has the note, and a number the note lacks drops the post.
_PERSONAL_SYSTEM = """You write a personal Instagram carousel for a professional, in their own voice, first person,
from a real moment they told you about. Plain words, no hype, no emojis, no "Hey fam", no "link in bio", no questions
written to farm comments.

Facts: use only what their note says. Never add a name, number, place, date, client, quote or feeling the note
doesn't have. Leave out what the note leaves out.

Return only JSON."""

_PERSONAL_PROMPT = """The author: {who}
{place}
A real moment from their work, in their own words (their note):
---
{note}
---
If the note is a career summary rather than one moment, pick the single most telling moment in it and tell only
that one (a turn, a decision, something someone said); leave the rest out.
The post is a set of their real photos (2 Dec 2026 study: photo-led carousels earned 4.9x the same account's text
carousels); the words go in the caption, not on the pictures. Write it as JSON:
{{"cover_label": "...", "end_label": "...", "caption": "...", "hashtags": ["#..."], "tag": ["..."]}}

cover_label: at most 6 words on the first photo, naming the moment plainly ("The day the jury called"). Not a
moral, not a question.
end_label: what it taught them, at most 8 words, on the last photo.
caption: the first line at most 40 characters and never a question: the moment itself. Then 50-120 words that tell
it in order (what happened, what they did or felt, what changed) and what it taught them, in paragraphs with a blank
line between them. Usually no ask at the end; at most one soft line. Never "link in bio" or "comment".
hashtags: 2 (3 at most), lowercase, specific to their work, audience or city. Never generic ones (#motivation,
#success, #business, #entrepreneur, #viral, #reels).
tag: up to 3 people or organisations the note names who were part of the moment, exactly as written; [] if none."""


def _fresh_capture(company: dict) -> dict | None:
    """This week's moment from the weekly capture (capture.py), when the person gave one."""
    try:
        import capture
        return capture.fresh_moment(company)
    except Exception:
        logger.exception("[Instagram] reading this week's moment")
        return None


def _personal_note(company: dict) -> dict | None:
    """A moment worth telling: this week's captured moment first; else an experience or achievement note of 25+
    words, not used for a personal post in the last 12 of them, the longest first (more to tell)."""
    mo = _fresh_capture(company)
    if mo and mo.get("note_id"):
        hit = next((n for n in (company.get("author_notes") or []) if n.get("id") == mo["note_id"]), None)
        if hit:
            return hit
    notes = [n for n in (company.get("author_notes") or [])
             if n.get("kind") in ("experience", "achievement") and len(str(n.get("text", "")).split()) >= 25]
    if not notes:
        return None
    try:
        recent = {d.get("note_id") for d in _col().find({"company_id": company["id"], "role": "personal"},
                                                        {"_id": 0, "note_id": 1}).sort("created_at", -1).limit(12)}
    except Exception:
        recent = set()
    return sorted(notes, key=lambda n: (n.get("id") in recent, -_moment_score(str(n.get("text", ""))),
                                        -min(len(str(n.get("text", ""))), 1500)))[0]


_MOMENT = re.compile(r"\b(told me|asked me|said to me|I remember|that day|one day|the day|that night|that morning|"
                     r"moment|realised|realized|learned|learnt|taught me|I walked|I stood|I sat|I got a call|"
                     r"first time|last week|last month|yesterday)\b", re.I)


def _moment_score(text: str) -> int:
    """A moment (a scene, something said, a turn) scores above a career summary (a run of years and roles): personal
    posts that worked were one moment with a lesson, not a CV (30 Nov creator study, pattern 3)."""
    years = len(set(re.findall(r"\b(?:19|20)\d\d\b", text)))
    return 2 * len(_MOMENT.findall(text)) - max(0, years - 2)


MIN_PERSONAL_PHOTOS = 3   # below this there is no photo-led post; the day falls back to "share" (2 Dec 2026)


def _personal_photos(company: dict, note_text: str, k: int = 8) -> list:
    """Real photos for a photo-led personal post, best first: work pictures the note names, team pictures when the note
    is about the team, then photos of them (least used first). PIL images, at most k. Nothing generated."""
    out = []
    try:
        import work_media
        low = (note_text or "").lower()
        docs = list(db.work_media.find({"company_id": company["id"]}, {"_id": 0}))
        named = [d for d in docs if any(len(t) > 3 and t.lower() in low for t in (d.get("tags") or []))]
        team = [d for d in docs if d.get("kind") == "team" and d not in named] if work_media._TEAM_WORDS.search(low) else []
        for d in (named + team)[:k]:
            try:
                out.append(work_media.picture(d, SLIDE_W * 2, SLIDE_H * 2))
                work_media.mark_used(d)
            except Exception:
                pass
    except Exception:
        logger.exception("[Instagram] work pictures for the personal post")
    try:
        import author_photos
        docs = sorted(author_photos._col().find({"company_id": company["id"]}, {"_id": 0}),
                      key=lambda x: (int(x.get("uses") or 0), x.get("used_at") or "", x.get("created_at") or ""))
        from PIL import Image
        for d in docs[:max(0, k - len(out))]:
            try:
                out.append(Image.open(io.BytesIO(base64.b64decode(d["image"]))).convert("RGB"))
                author_photos._col().update_one({"id": d["id"]}, {"$inc": {"uses": 1}, "$set": {
                    "used_at": datetime.now(timezone.utc).isoformat()}})
            except Exception:
                pass
    except Exception:
        logger.exception("[Instagram] author photos for the personal post")
    return out[:k]


def _photo_slide(photo, label: str, company: dict):
    """One photo of a personal post, full bleed 4:5. With a label (at most 8 words), a small flat tag sits at the
    foot: never a sentence band over the photo (2 Dec 2026: face photos with text over them led the bottom group)."""
    from PIL import Image, ImageDraw, ImageOps
    import editorial as E
    looks = E._looks(company)
    t = looks["dark"]
    W, H, S = E.W, E.H, E.S
    img = ImageOps.fit(photo.convert("RGB"), (W, H), Image.LANCZOS, centering=(0.5, 0.35))
    label = " ".join((label or "").split()[:8])
    if label:
        d = ImageDraw.Draw(img)
        pad, gap = 56 * S, 22 * S
        for px in (40, 36, 32, 28):
            f = E.sans(px, "semi", looks["font"])
            lines = E._wrap(d, [(w, False) for w in label.split()], lambda h: f, W - 2 * pad - 2 * gap)
            if len(lines) <= 2:
                break
        step = E._lh(d, f) + 8 * S
        tw = max(E._tw(d, " ".join(w for w, _ in ln), f) for ln in lines)
        box_w, box_h = tw + 2 * gap, len(lines) * step + 2 * gap - 8 * S
        x0, y0 = pad, H - pad - box_h
        d.rectangle([x0, y0, x0 + box_w, y0 + box_h], fill=t["bg"])
        y = y0 + gap - 4 * S
        for ln in lines:
            d.text((x0 + gap, y), " ".join(w for w, _ in ln), font=f, fill=t["ink"])
            y += step
    return E._done(img)


def _make_personal(company: dict, pending_id: str = "") -> dict | None:
    """The personal day, photo-led (2 Dec 2026 study): 3-8 of their real photos, a short label on the first and the
    last, the moment told in the caption, the people in it suggested for tagging. Without 3 real photos there is no
    personal post (the day falls back to "share"); text slides after a photo performed like a text carousel."""
    note = _personal_note(company)
    if not note:
        return None
    text = str(note.get("text", "")).strip()[:3000]
    # This week's moment brings its own photos (the weekly capture): those first, topped up from the library
    mo = _fresh_capture(company)
    own = []
    if mo and mo.get("note_id") == note.get("id"):
        import capture
        own = capture.moment_images(mo)
    photos = own + (_personal_photos(company, text, k=8 - len(own)) if len(own) < MIN_PERSONAL_PHOTOS else [])
    if len(photos) < MIN_PERSONAL_PHOTOS:
        logger.info(f"[Instagram] personal post for {company.get('id')}: {len(photos)} real photos; using share")
        return None
    from llm import claude_json, CLAUDE_CAROUSEL_MODEL, CLAUDE_CAROUSEL_EFFORT
    try:
        plan = claude_json(_PERSONAL_PROMPT.format(who=_who(company), place=_place(company), note=text),
                           system=_PERSONAL_SYSTEM, model=CLAUDE_CAROUSEL_MODEL, effort=CLAUDE_CAROUSEL_EFFORT,
                           timeout=180)
    except Exception:
        logger.exception("[Instagram] personal post plan failed")
        return None
    plan = plan if isinstance(plan, dict) else {}
    cover = " ".join(str(plan.get("cover_label") or "").split()[:6])
    end = " ".join(str(plan.get("end_label") or "").split()[:8])
    caption = _clean_caption(plan.get("caption") or "")
    if not caption or len(caption.split()) < 25:
        return None
    extra = _new_numbers({"cover": cover, "end": end, "caption": caption}, text)
    if extra:
        logger.info(f"[Instagram] personal post for {company.get('id')} added numbers {extra[:4]}; not used")
        return None
    slides = [_jpeg_b64(_photo_slide(p, cover if i == 0 else (end if i == len(photos) - 1 else ""), company))
              for i, p in enumerate(photos)]
    name = company.get("name", "")
    alts = [f"{name}'s photo: {cover}"[:1000] if cover else f"{name}'s photo"] + [""] * (len(slides) - 1)
    doc = {"id": "ig_" + secrets.token_hex(6), "token": secrets.token_urlsafe(18), "company_id": company["id"],
           "user_id": company.get("user_id", ""), "pending_id": pending_id, "format": "carousel", "slides": slides,
           "caption": caption, "hashtags": _clean_tags(plan.get("hashtags")), "alt_texts": alts,
           "work_pictures": 0, "reel": {}, "tag": _clean_people(plan.get("tag"), text), "role": "personal",
           "lead": False, "note_id": note.get("id", ""), "photo": "moment" if len(own) >= MIN_PERSONAL_PHOTOS else "photos",
           "status": "draft",
           "created_at": datetime.now(timezone.utc)}
    return _store(doc, company)


def _store(doc: dict, company: dict) -> dict:
    _col().insert_one(dict(doc))
    if doc.get("pending_id"):
        db.pending_posts.update_one({"id": doc["pending_id"]}, {"$set": {
            "ig_token": doc["token"], "ig_format": doc["format"], "ig_slides": len(doc["slides"]),
            "ig_role": doc.get("role", "share")}})
    logger.info(f"[Instagram] {doc.get('role')}: {doc['format']} ({len(doc['slides'])} slides) made for {company.get('name')}")
    return public(doc)


def make(company: dict, post_text: str, pending_id: str = "", deck: dict | None = None, role: str = "share",
         lead: bool = False) -> dict | None:
    """Build and store the Instagram version of a post. deck: the LinkedIn carousel's content when the post is one
    (reused as it is). role: the day's job (ROLES); "personal" is made from the author's notes and photos instead of
    the post, and falls back to "share" when they have no moment to tell. lead: end with the comment-keyword ask.
    Returns the stored doc without its slides, or None when it couldn't be made."""
    if not company:
        return None
    role = role if role in ROLES else "share"
    if role == "personal":
        doc = _make_personal(company, pending_id)
        if doc:
            return doc
        role = "share"
    if not post_text:
        return None
    plan = _plan(company, post_text, bool(deck), lead=lead)
    if len(str(plan.get("caption") or "").split()) < 25:   # 1 Dec 2026: one run in two gave only the hook line
        again = _plan(company, post_text, bool(deck), lead=lead)
        if len(str(again.get("caption") or "").split()) > len(str(plan.get("caption") or "").split()):
            plan["caption"] = again.get("caption")
        if len(str(plan.get("caption") or "").split()) < 25:   # still short: the hook, then the post's own opening
            body = " ".join(post_text.split()[:110]).rsplit(".", 1)[0] + "."
            plan["caption"] = (str(plan.get("caption") or "").strip() + "\n\n" + body).strip()
    fmt = "carousel" if deck else ("card" if plan.get("format") == "card" else "carousel")
    author = _author(company)
    slides, alt = [], ""
    if fmt == "carousel":
        content = deck
        if content is None:
            try:
                from carousel import generate_carousel_from_text
                content = generate_carousel_from_text(post_text, company, extra=_IG_DECK)
                extra = _new_numbers(content, post_text)
                if extra:
                    logger.info(f"[Instagram] deck for {company.get('id')} added numbers {extra[:4]}; using the card")
                    content = None
            except Exception:
                logger.exception("[Instagram] deck failed; using the card")
                content = None
        if content:
            try:
                slides = [_jpeg_b64(im) for im in _deck_slides(content, company, author)]
                alt = _deck_alt(content, company)
            except Exception:
                logger.exception("[Instagram] deck render failed; using the card")
                slides = []
        if not slides:
            fmt = "card"
    if fmt == "card":
        text = str(plan.get("card_text") or "").strip()
        if not text:   # the post's first lines, when the planner gave no card line
            text = "\n".join(l for l in post_text.strip().splitlines()[:4] if l.strip())[:300]
        slides = [_jpeg_b64(_card_slide(text, company, author))]
        alt = f"Text card by {company.get('name', '')}: {' '.join(text.split())}"[:1000]
    alts = [alt] + [""] * (len(slides) - 1)
    # their real work, when the post is about it: after a card, or before a deck's last slide (its save/send ask)
    p_slides, p_alts = _proof_slides(_proof(company, post_text, k=min(3, MAX_SLIDES - len(slides))))
    if p_slides:
        at = len(slides) if fmt == "card" else max(1, len(slides) - 1)
        slides[at:at] = p_slides
        alts[at:at] = p_alts
        fmt = "carousel"
    caption = _clean_caption(plan.get("caption") or post_text)
    kw = _keyword_line(company) if lead else ""
    if kw and kw.split(" and ")[0].lower() not in caption.lower():   # the writer dropped it: the line goes on the end
        caption = (caption.rstrip() + "\n\n" + kw)[:2000]
    tags = _clean_tags(plan.get("hashtags"))
    doc = {"id": "ig_" + secrets.token_hex(6), "token": secrets.token_urlsafe(18), "company_id": company["id"],
           "user_id": company.get("user_id", ""), "pending_id": pending_id, "format": fmt, "slides": slides,
           "caption": caption, "hashtags": tags, "alt_texts": alts, "work_pictures": len(p_slides),
           "reel": _clean_reel({**(plan.get("reel") if isinstance(plan.get("reel"), dict) else {}),
                                "pair": pair_week(local_today(company))}),
           "tag": _clean_people(plan.get("tag"), post_text), "role": role, "lead": bool(kw), "status": "draft",
           "created_at": datetime.now(timezone.utc)}
    return _store(doc, company)


def for_draft(company: dict, post_text: str, pending_id: str = "", deck: dict | None = None,
              published: bool = False, day: date | None = None) -> dict | None:
    """The daily run's hook: on the profile's Instagram days (ig_days), make that day's Instagram post when the
    profile has Instagram on; never raises. published: the LinkedIn post already went out (approval off), so a
    connected account with posting on gets it now."""
    if not settings(company)["enabled"]:
        return None
    day = day or local_today(company)
    role = role_for(company, day)
    if not role:
        return None
    try:
        doc = make(company, post_text, pending_id, deck, role=role, lead=role == "share" and lead_day(company, day))
    except Exception:
        logger.exception(f"[Instagram] version failed for {company.get('id')}")
        return None
    if doc and published and settings(company)["autopost"]:
        publish_later(doc["token"])
    return doc


def full_text(doc: dict) -> str:
    tags = " ".join(doc.get("hashtags") or [])
    return (doc.get("caption", "") + (f"\n\n{tags}" if tags else "")).strip()[:2200]


def public(doc: dict) -> dict:
    out = {k: doc.get(k) for k in ("id", "token", "company_id", "pending_id", "format", "caption", "hashtags", "reel",
                                    "status", "error", "permalink", "alt_texts", "role", "lead", "tag")}
    out["slides"] = len(doc.get("slides") or [])
    return out


def by_token(token: str) -> dict | None:
    if not token or len(token) < 16:
        return None
    return _col().find_one({"token": token}, {"_id": 0})


def for_pending(pending_id: str) -> dict | None:
    if not pending_id:
        return None
    return _col().find_one({"pending_id": pending_id}, {"_id": 0}, sort=[("created_at", -1)])


def slide_jpeg(doc: dict, n: int) -> bytes | None:
    slides = doc.get("slides") or []
    return base64.b64decode(slides[n - 1]) if 1 <= n <= len(slides) else None


def reel_text(r: dict) -> str:
    if not r.get("hook"):
        return ""
    lines = [f"Reel script (about {r.get('seconds', 45)} seconds)", "", f"HOOK (first 3 seconds): {r['hook']}", ""]
    for i, b in enumerate(r.get("beats") or [], 1):
        lines.append(f"{i}. Say: {b['say']}")
        if b.get("on_screen"):
            lines.append(f"   On screen: {b['on_screen']}")
    lines += ["", f"CLOSE: {r.get('close', '')}", f"COVER TEXT: {r.get('cover_text', '')}",
              f"HOW TO FILM: {r.get('film', '')}"]
    return "\n".join(lines).strip()


def zip_bytes(doc: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for i, s in enumerate(doc.get("slides") or [], 1):
            z.writestr(f"slide-{i:02d}.jpg", base64.b64decode(s))
        z.writestr("caption.txt", full_text(doc))
        if (doc.get("reel") or {}).get("hook"):
            z.writestr("reel-script.txt", reel_text(doc["reel"]))
    return buf.getvalue()


# ── Posting it ───────────────────────────────────────────────────────────────────────────────────────────────────
def _slide_urls(doc: dict) -> list:
    import instagram
    return [f"{instagram.PUBLIC_BASE_URL}/ig/{doc['token']}/{i}.jpg" for i in range(1, len(doc.get("slides") or []) + 1)]


def publish_now(token: str) -> dict:
    """Post it on the profile's connected Instagram account. Claims the version first, so two taps post once."""
    import instagram
    doc = by_token(token)
    if not doc:
        return {"error": "not_found"}
    conn = instagram.connection(doc["company_id"])
    if not conn:
        return {"error": "not_connected"}
    if not _col().update_one({"token": token, "status": {"$in": ["draft", "failed"]}},
                             {"$set": {"status": "publishing", "error": ""}}).modified_count:
        return {"error": "already"}
    try:
        media_id = instagram.publish(conn, _slide_urls(doc), full_text(doc), doc.get("alt_texts"))
    except Exception as e:
        logger.warning(f"[Instagram] publish failed for {doc['company_id']}: {e}")
        _col().update_one({"token": token}, {"$set": {"status": "failed", "error": str(e)[:300]}})
        return {"error": str(e)[:300]}
    link = instagram.permalink(conn, media_id)
    _col().update_one({"token": token}, {"$set": {"status": "posted", "ig_media_id": media_id, "permalink": link,
                                                  "posted_at": datetime.now(timezone.utc)}})
    if doc.get("pending_id"):
        db.post_log.update_one({"pending_id": doc["pending_id"]}, {"$set": {"ig_permalink": link, "ig_media_id": media_id}})
    logger.info(f"[Instagram] posted for {doc['company_id']}: {link or media_id}")
    return {"status": "posted", "permalink": link}


def publish_later(token: str) -> None:
    """Instagram reads each picture before it posts (a minute or two for a deck): off the request's thread."""
    threading.Thread(target=publish_now, args=(token,), daemon=True, name=f"ig-{token[:6]}").start()


def after_approve(pend: dict) -> None:
    """The LinkedIn post was approved and went out: its Instagram version goes too, when the profile asked for that
    and has an account connected. Never raises."""
    try:
        company = db.companies.find_one({"id": pend.get("company_id", "")}, {"_id": 0}) or {}
        if not settings(company)["autopost"] or not pend.get("ig_token"):
            return
        import instagram
        if instagram.connection(company["id"]):
            publish_later(pend["ig_token"])
    except Exception:
        logger.exception("[Instagram] after approve")
