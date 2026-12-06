"""The profile kit (2 Dec 2026, growth plan phase 3): Voyce writes the copy for the person's LinkedIn and Instagram
profiles from what it knows about them, and they paste it in. The profile is where everyone who sees a post or a
comment lands, and in the Set up phase it is the one result they can see on day one.

Rules (Desktop/voyce-samples/rishav-linkedin/profile-setup.md, 24 Nov 2026; growth-audit-2026-12-01/instagram §5):
- One promise, said three times: the headline's opening (the first ~50 characters show under every comment), the
  banner, the first Featured item.
- Banner = promise + proof + one next step that points down to Featured. Featured: 3 items at most, titles only
  (a description makes LinkedIn open an extra page before the link).
- About: who they help and the problem, how they work, proof, how to start. Links in About aren't clickable, so
  the next step is typed.
- Instagram bio (150 characters): who they help + the outcome + one proof + one action; only 3 of 30 growing
  accounts had all four. A first link, and 3 pinned posts: an intro, a proof or origin story, a free offer.
- Proof only from what the person told Voyce: a number, client or title the facts don't have is taken out.
"""
import logging
import re
from datetime import datetime, timezone

import db

logger = logging.getLogger(__name__)
ITEMS = ("promise", "headline", "about", "skills", "banner", "featured", "ig_bio", "ig_link", "ig_pins")

_SYSTEM = """You write a professional's LinkedIn and Instagram profile copy, in their own plain voice, first person
where a profile uses it. No hype, no emojis unless their own posts use them, no buzzwords (passionate, driven,
results-oriented, thought leader, synergy, leverage, unlock, empower, journey, game-changer).

Facts: use only what you are given. Never add a number, client, employer, award, credential or place that isn't
in the material. When the material has no proof point, leave the proof out rather than inventing one.

Return only JSON."""

_PROMPT = """The person: {who}
What they post about: {topics}
Their goal on LinkedIn: {goal}
Who should read them: {audience}

What Voyce knows about them (their facts, rules and notes; the only facts you may use):
---
{facts}
---
{posts_block}
Write their profile kit as JSON:
{{
  "promise": "...",
  "headline": ["...", "...", "..."],
  "about": "...",
  "skills": ["...", "...", "...", "...", "..."],
  "banner": {{"line": "...", "proof": "...", "next": "..."}},
  "featured": ["...", "...", "..."],
  "ig_bio": ["...", "...", "..."],
  "ig_link": "...",
  "ig_pins": [{{"title": "...", "what": "..."}}, {{"title": "...", "what": "..."}}, {{"title": "...", "what": "..."}}]
}}

promise: who they help and the outcome, in at most 12 words ("I help first-time managers in Indian IT lead without
burning out"). Concrete: a kind of person and a result, not a slogan.

headline: 3 options for the LinkedIn headline, each at most 200 characters. Each one OPENS with the promise or a
short form of it (the first ~50 characters show under every comment and post, so they must say who they help),
then a proof point from the facts if there is one, then their role. Separate parts with " | ". Never open with a
job title alone.

about: the LinkedIn About section, 150-260 words, first person, short paragraphs: who they help and the problem
those people have; how they work (from their facts and notes); proof from the facts (a number, a kind of client,
years); how to start working with them, typed out (links in About aren't clickable), e.g. "Message me here" or
"Write to me at <their email only if the facts give it>". No bullet lists of buzzwords.

skills: the 5 skills for LinkedIn's "Top skills" (shown in About). LinkedIn's recommendation model reads them,
with the headline and About, to decide who sees their posts, so the first 3 name what they post about and do
for clients, and the last 2 their craft. Use the plain names LinkedIn lists ("Executive Coaching", "Leadership
Development", "Content Strategy"), each at most 40 characters, only skills the facts support.

banner: the text for the LinkedIn banner image. line: the promise in at most 8 words. proof: one proof point in at
most 10 words, only from the facts ("" when there is none). next: one next step in at most 8 words that points down
to Featured, ending with "↓" ("Free 20-minute call: see Featured ↓"). Use a free call or a sample only if the facts
suggest they offer one; otherwise "My best posts and how I work ↓".

featured: up to 3 titles (no descriptions) for the Featured section, in order: first the next step from the
banner (the same promise), then their best story or proof, then how to work with them. Each at most 9 words.

ig_bio: 3 options for the Instagram bio, each at most 150 characters, written as 2-4 short lines separated by
"\\n": who they help + the outcome, one proof from the facts, one action ("Tap the link for a free call").

ig_link: what their first bio link should point to, in at most 12 words (a booking page or one free resource, not
a link hub), based on what they offer.

ig_pins: 3 posts to pin on Instagram, in order: an intro ("Hi, I'm ..., I help ..."), their best proof or origin
story from the notes, and a free offer or their most useful framework. title: at most 8 words. what: one sentence
on what goes in it, from their facts."""


def _col():
    return db._db["profile_kits"]


def _facts(company: dict) -> str:
    parts = []
    for k, label in (("designation", "Role"), ("industry", "Topics"), ("knowledge", "Rules and background"),
                     ("profile_facts", "Career facts")):
        v = str(company.get(k) or "").strip()
        if v:
            parts.append(f"{label}: {v}")
    notes = [n for n in (company.get("author_notes") or []) if str(n.get("text", "")).strip()]
    notes.sort(key=lambda n: (n.get("kind") not in ("achievement", "data", "experience"), -len(str(n.get("text", "")))))
    for n in notes[:12]:
        parts.append(f"Note ({n.get('kind', 'note')}): {' '.join(str(n['text']).split())[:700]}")
    return "\n".join(parts)[:14000]


def _posts_block(company: dict) -> str:
    posts = [str(p.get("text") if isinstance(p, dict) else p or "").strip() for p in (company.get("linkedin_top_posts") or [])]
    posts = [p for p in posts if p][:3]
    if not posts:
        return ""
    return "Their own LinkedIn posts, for their voice only (not as facts):\n---\n" + "\n---\n".join(p[:1200] for p in posts) + "\n---\n"


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _invented_numbers(text: str, source: str) -> list:
    """Numbers in the text that the source doesn't have (small counts like "3 steps" are fine)."""
    have = {n.replace(",", "") for n in _NUM.findall(source or "")}
    out = []
    for n in _NUM.findall(text or ""):
        v = n.replace(",", "")
        try:
            small = float(v) <= 10
        except ValueError:
            small = False
        if v not in have and not small:
            out.append(n)
    return out


def _clean(kit: dict, source: str) -> dict:
    """Shape the writer's answer, and take out any option with a number the facts don't have."""
    def ok(t: str) -> bool:
        return bool(t) and not _invented_numbers(t, source)

    s = lambda v, n: " ".join(str(v or "").split())[:n]
    out = {"promise": s(kit.get("promise"), 140)}
    out["headline"] = [s(h, 220) for h in (kit.get("headline") or []) if ok(s(h, 220))][:3]
    about = str(kit.get("about") or "").strip()[:2600]
    out["about"] = about if ok(about) else ""
    out["skills"] = [s(x, 50) for x in (kit.get("skills") or []) if ok(s(x, 50))][:5]   # 6 Dec 2026
    b = kit.get("banner") if isinstance(kit.get("banner"), dict) else {}
    out["banner"] = {"line": s(b.get("line"), 80), "proof": s(b.get("proof"), 90) if ok(s(b.get("proof"), 90)) else "",
                     "next": s(b.get("next"), 80)}
    out["featured"] = [s(f, 90) for f in (kit.get("featured") or []) if ok(s(f, 90))][:3]
    out["ig_bio"] = [str(x).strip()[:150] for x in (kit.get("ig_bio") or []) if ok(str(x).strip()[:150])][:3]
    out["ig_link"] = s(kit.get("ig_link"), 120)
    out["ig_pins"] = [{"title": s(p.get("title"), 80), "what": s(p.get("what"), 240)}
                      for p in (kit.get("ig_pins") or []) if isinstance(p, dict) and ok(s(p.get("what"), 240))][:3]
    return out


def make(company: dict) -> dict:
    """Write the kit (one Claude call) and keep it; the ticks of an earlier kit stay."""
    from llm import claude_json
    goal = {"leads": "clients and enquiries", "authority": "to be known for their field",
            "network": "to grow their network"}.get(company.get("goal") or "", "not set")
    facts = _facts(company)
    prompt = _PROMPT.format(who=f"{company.get('name', '')}, {company.get('designation', '')}".strip(", "),
                            topics=company.get("industry", ""), goal=goal,
                            audience=company.get("audience") or "not set", facts=facts or "(very little)",
                            posts_block=_posts_block(company))
    raw = claude_json(prompt, system=_SYSTEM, timeout=240)
    kit = _clean(raw if isinstance(raw, dict) else {}, facts + " " + str(company.get("industry") or ""))
    old = _col().find_one({"company_id": company["id"]}, {"_id": 0, "ticks": 1}) or {}
    doc = {"company_id": company["id"], "user_id": company.get("user_id", ""), "kit": kit,
           "ticks": old.get("ticks") or {}, "made_at": datetime.now(timezone.utc).isoformat()}
    _col().update_one({"company_id": company["id"]}, {"$set": doc}, upsert=True)
    logger.info(f"[profile kit] made for {company.get('id')}")
    return doc


def get(company: dict) -> dict | None:
    return _col().find_one({"company_id": company["id"]}, {"_id": 0})


def tick(company: dict, item: str, done: bool) -> dict:
    if item not in ITEMS:
        raise ValueError("Unknown item.")
    _col().update_one({"company_id": company["id"]}, {"$set": {f"ticks.{item}": bool(done)}}, upsert=True)
    return get(company) or {}


def banner_png(company: dict, kit: dict) -> bytes:
    """The banner text (promise, proof, next step) as a LinkedIn banner, 1584 x 396, on a flat fill in their own look.
    The text sits right of centre: on a desktop profile the photo covers the bottom left, and phones crop the sides
    (rules in Desktop/voyce-samples/rishav-linkedin/profile-setup.md)."""
    import io
    from PIL import Image, ImageDraw
    import editorial as E
    S = E.S
    W, H = 1584 * S, 396 * S
    L = E._looks(company)
    t = L["dark"]
    img = Image.new("RGB", (W, H), t["bg"])
    d = ImageDraw.Draw(img)
    b = kit.get("banner") or {}
    line, proof, nxt = (" ".join(str(b.get(k) or "").split()) for k in ("line", "proof", "next"))
    x0, x1 = int(W * 0.34), W - 90 * S
    max_w = x1 - x0
    for px in (60, 54, 48, 43, 38):
        f_line = E.serif(px)
        rows = E._wrap(d, [(w, False) for w in line.split()], lambda h: f_line, max_w)
        if len(rows) <= 2:
            break
    f_proof, f_next = E.sans(25, "regular", L["font"]), E.sans(22, "semi", L["font"])
    lh = E._lh(d, f_line)
    pad_x, pad_y = 20 * S, 11 * S
    pill_h = E._lh(d, f_next) + 2 * pad_y
    block = len(rows) * lh + (10 * S) * (len(rows) - 1) + (26 * S + E._lh(d, f_proof) if proof else 0) + (30 * S + pill_h if nxt else 0)
    y = (H - block) // 2
    for r in rows:
        d.text((x0, y), " ".join(w for w, _ in r), font=f_line, fill=t["ink"])
        y += lh + 10 * S
    y += 16 * S
    if proof:
        d.text((x0, y), proof, font=f_proof, fill=t["body"])
        y += E._lh(d, f_proof) + 30 * S
    if nxt:
        w = E._tw(d, nxt, f_next) + 2 * pad_x
        d.rounded_rectangle([x0, y, x0 + w, y + pill_h], radius=pill_h // 2, fill=t["marker"])
        d.text((x0 + pad_x, y + pad_y), nxt, font=f_next, fill=t["on_marker"])
    logo = (L.get("logo") or {}).get("dark")
    if logo is not None:
        lh_logo = 46 * S
        mark = logo.resize((int(logo.width * lh_logo / logo.height), lh_logo))
        img.paste(mark, (W - 90 * S - mark.width, 40 * S), mark)
    buf = io.BytesIO()
    img.resize((1584, 396), Image.LANCZOS).save(buf, format="PNG")
    return buf.getvalue()
