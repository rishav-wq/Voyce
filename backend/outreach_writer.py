"""First messages written for one person each, and the checks that stop a generic one (19 Dec 2026).

Why: the 18 Dec leads went out of the search with generic messages. 77 WhatsApp intros were 7 templates (52 opened
"Hi," with nothing about the firm, 18 training firms got the coach line), and the 42 LinkedIn notes shared the same two
sentences. Rishav: "we need to work on the generic msg, properly fix them and make sure it never happens again".

How it can't happen again:
- Every message is written from facts about that one lead: the firm's own website for a WhatsApp intro, the person's
  own LinkedIn post for a connection note. No facts, no message.
- check() passes a message only when it carries a detail that is really in those facts, shares no sentence with any
  other message (this batch, or any written in the last 60 days), uses none of the stock lines, greets the person by
  the right name, and fits its channel (length, the free-samples offer, an easy way to say no, no link or price).
- A message that fails gets one rewrite with the reasons. If it fails again the lead gets no message
  ("message_status": "needs_message") and stays out of the morning email. There is no template fallback anywhere.
Rishav's calls, 19 Dec 2026: the free-samples offer goes in the LinkedIn note itself (Premium, 300 characters); a firm
with no person's name found still gets a WhatsApp, opening "Hi,".
"""
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone

import db

logger = logging.getLogger("voyce.outreach_writer")

NOTE_MAX, NOTE_MIN = 300, 110            # LinkedIn Premium connection note
WA_MIN_WORDS, WA_MAX_WORDS = 30, 75
FACTS_MAX = 4000
MEMORY_DAYS = 60                         # sentences remembered across days, so tomorrow never repeats today

# Lines that make a message read as a template or a bot. A message with any of them fails.
BANNED = [r"came across .{0,80} while looking at", r"quietly brings in", r"hope (?:this|you|the message)", r"just bumping",
          r"top of mind", r"came across your profile", r"reaching out", r"synerg", r"game.?changer", r"\bai tool\b",
          r"\bleverage\b", r"\bunlock\b", r"\belevate\b", r"in today'?s (?:fast|digital|competitive)", r"₹|\brs\.?\s?\d|\bprice\b|\bdiscount\b",
          r"https?://|www\.|\.com\b|\.in\b", r"!", r"\bi noticed you\b", r"exciting opportunit", r"quick question",
          r"\bimpressive\b", r"caught my eye", r"\bunusual\b", r"\bamazing\b", r"\bstood out\b",
          r"\b(?:his|her|their) linkedin\b",   # talking about them, not to them ("check his LinkedIn", 19 Dec 2026)
          # their website's state is never the detail (19 Dec 2026: "Your Wix domain isn't connected to a site yet")
          r"\bwix\b|\bdomain\b|isn'?t connected|not connected|coming soon|under construction|parked|\b404\b|"
          r"website (?:is|isn'?t|was) (?:down|empty|blank|broken)|placeholder"]
# What Voyce does, said in every message (Rishav's rule since 21 Nov 2026: who he is plus one line on what it does)
_PRODUCT = re.compile(r"(?:in|on) your (?:own )?voice|in your (?:own )?words|sounds? like you|each morning|every morning|"
                      r"\bdaily\b|every day|each day", re.I)
_BANNED = [re.compile(p, re.I) for p in BANNED]
_INTRO = re.compile(r"^(?:hi\b[^,]*,\s*)?(?:rishav here, founder of voyce|i'?m rishav, (?:the )?founder of voyce)\.?$", re.I)
_STOP = set("the a an and or of to in on for with at by from your you their they this that is are was were be been it its as "
            "our we us i me my his her he she them who what when how more most very just also into about over".split())
_PREFIX = re.compile(r"^(?:(?:wg\.?\s*cdr|flt\.?\s*lt|lt\.?\s*col|col|capt|maj|cdr|lt|ca|cs|cma|cpa|adv|er|mr|mrs|ms|miss|"
                     r"prof|shri|smt)\.?\s+)+", re.I)


# ── names ────────────────────────────────────────────────────────────────────────────────────────────────────────
def greeting_name(person: str) -> str:
    """The name after "Hi": first name, or "Dr. Surname" for a doctor, or the initials with the surname when the first
    name is only initials ("RD Deshpande"); "" when there is no person."""
    n = re.sub(r"\(.*?\)|\|.*$|,.*$", "", str(person or "")).strip()
    dr = bool(re.search(r"(?:^|\s)dr\.?\s", n + " ", re.I))
    n = _PREFIX.sub("", n)
    n = re.sub(r"(?:^|\s)dr\.?\s+", " ", n, flags=re.I).strip()
    n = _PREFIX.sub("", n).strip()
    parts = [p.strip(".,") for p in n.split() if p.strip(".,")]
    if not parts:
        return ""
    if dr:
        return f"Dr. {parts[-1]}" if len(parts) > 1 else f"Dr. {parts[0]}"
    initials = lambda p: len(p) <= 2 or (p.isupper() and len(p) <= 3)
    if initials(parts[0]) and len(parts) > 1:
        lead = [p for p in parts if not initials(p)]
        return " ".join(parts) if not lead else (" ".join(parts[:parts.index(lead[0]) + 1]))
    return parts[0]


# ── facts ────────────────────────────────────────────────────────────────────────────────────────────────────────
def clean_text(md: str) -> str:
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", str(md or ""))
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[#*_>`\\|]+", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9₹%&+ ]", " ", str(s or "").lower().replace("’", "'"))).strip()


def _words(s: str) -> list:
    return [w for w in _norm(s).split() if len(w) >= 3 and w not in _STOP]


# ── the checks ───────────────────────────────────────────────────────────────────────────────────────────────────
def _sentences(msg: str) -> list:
    out = []
    for s in re.split(r"(?<=[.?])\s+|\n+", str(msg or "")):
        s = s.strip()
        if s and not _INTRO.match(s) and len(_norm(s).split()) >= 6:
            out.append(_norm(s))
    return out


def _shingles(msg: str, n: int = 5, own: str = "") -> set:
    """5-word runs of the message, without the intro and without its own detail (four finalists of one award share the
    award's name; that isn't a copied message)."""
    w = [x for x in _norm(re.sub(r"(?i)rishav here, founder of voyce|i'?m rishav, (?:the )?founder of voyce", "", msg)).split()]
    if own:
        mine = set(_norm(own).split())
        w = [x for x in w if x not in mine]
    return {" ".join(w[i:i + n]) for i in range(max(len(w) - n + 1, 0))}


def _h(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:16]


def remembered() -> set:
    """Sentence hashes of every message accepted in the last MEMORY_DAYS days."""
    since = (datetime.now(timezone.utc) - timedelta(days=MEMORY_DAYS)).isoformat()
    return {d["h"] for d in db._db["outreach_sentences"].find({"at": {"$gte": since}}, {"_id": 0, "h": 1})}


def remember(lead_id: str, msg: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    docs = [{"h": _h(s), "lead": lead_id, "at": now} for s in _sentences(msg)]
    if docs:
        db._db["outreach_sentences"].insert_many(docs)


def _quoted(f: str, facts: str) -> bool:
    """The detail is in the facts: word for word, or (menus and lists lose their separators) every word of it is there
    and at least three of them run in the same order."""
    if f in facts:
        return True
    words = f.split()
    if not all(w in facts.split() for w in words if len(w) >= 3):
        return False
    return any(" ".join(words[i:i + 3]) in facts for i in range(max(len(words) - 2, 1)))


def greetings(person: str, facts: str) -> set:
    """Greetings that are right for this person: their name, and "Dr. Surname" when their own pages call them Dr."""
    g = {greeting_name(person)}
    parts = _norm(person).split()
    if parts and re.search(r"\bdr\.?\s+" + re.escape(parts[0]), str(facts or ""), re.I):
        g.add(greeting_name("Dr. " + person))
    return g


def check(msg: str, channel: str, greet, facts: str, fact: str, others: list, memory: set) -> list:
    """What's wrong with this message, as short reasons ([] = it passes)."""
    m = str(msg or "").strip()
    why = []
    if not m:
        return ["empty"]
    his = {f"Hi {g}," if g else "Hi," for g in ({greet} if isinstance(greet, str) else set(greet))}
    if not any(m.startswith(h) for h in his):
        why.append(f'must open with {" or ".join(sorted(his))}')
    if "founder of voyce" not in m.lower():
        why.append('must say "founder of Voyce"')
    if "sample" not in m.lower():
        why.append("must offer the 2-3 free sample posts")
    if not _PRODUCT.search(m):
        why.append("must say what Voyce does: a LinkedIn post in their own voice, each morning")
    for rx in _BANNED:
        if rx.search(m):
            why.append(f"stock or banned wording: /{rx.pattern}/")
    # a real detail, copied from the facts, carried into the message
    f = _norm(fact)
    if not f or len(f.split()) < 2 or not _quoted(f, _norm(facts)):
        why.append("the detail is not quoted from the facts")
    else:
        fw = set(_words(fact))
        if len(fw & set(_words(m))) < min(2, len(fw)):
            why.append("the message doesn't use the detail")
    # never the same sentence twice, today or in the last 60 days. The closing offer ("Want 2-3 free sample posts on your
    # training work?") may repeat: it's the one line every message must have, and harmless alone (19 Dec 2026)
    mine = [x for x in _sentences(m) if "sample" not in x]
    other_sent = {x for o in others for x in _sentences(o) if "sample" not in x}
    if any(s in other_sent or _h(s) in memory for s in mine):
        why.append("repeats a sentence from another message")
    sh = _shingles(m, own=fact)
    for o in others:
        osh = _shingles(o, own=fact)
        if sh and osh and len(sh & osh) / min(len(sh), len(osh)) > 0.3:
            why.append("too close to another message")
            break
    if channel == "whatsapp":
        n = len(m.split())
        if not WA_MIN_WORDS <= n <= WA_MAX_WORDS:
            why.append(f"{n} words (keep {WA_MIN_WORDS}-{WA_MAX_WORDS})")
        if not re.search(r"no worries|not for you|won'?t (?:message|write|follow|bother)|just say|no problem|ignore|not a fit|"
                         r"if not\b|fine if|no pressure|feel free|leave it|skip it|all good|totally fine|happy to drop|"
                         r"doesn'?t suit|not right now|not useful", m, re.I):
            why.append("needs an easy way to say no")
    else:
        if not NOTE_MIN <= len(m) <= NOTE_MAX:
            why.append(f"{len(m)} characters (keep {NOTE_MIN}-{NOTE_MAX})")
    return why


# ── writing ──────────────────────────────────────────────────────────────────────────────────────────────────────
SYSTEM = """You write Rishav Raj's first message to one person. Rishav is the founder of Voyce (voyce.co.in): every morning
Voyce writes a LinkedIn post in the person's own voice, from their own work and that week's news in their field, and
emails it to them to approve; nothing goes out without their OK. The offer is always: 2-3 free sample posts written for
them, no sign-up, so they can judge.

Write like a busy founder typing on his phone, to one person he has actually looked up:
- Open exactly with the greeting you are given, then "Rishav here, founder of Voyce." (WhatsApp) or "I'm Rishav,
  founder of Voyce." (LinkedIn).
- Then ONE specific thing about them, taken from FACTS only: their MAIN line of work or flagship programme (never a
  side course, never a list of their courses), a niche, a client type, a number, their talk, their new practice, the
  role they are hiring for. Say it the way a person would, keeping its key words. Never
  invent, never flatter, never say how you found them.
- Then why LinkedIn matters for that kind of work, in one plain clause that fits THEM (an IT-training firm is not a
  coach; a CA shares tax and compliance knowledge, never "promotion", "clients" or testimonials, under ICAI rules).
- Then what Voyce does in a few words, always: a LinkedIn post in their own voice, every morning, which they approve.
- Then the offer as a question: 2-3 free sample posts on their kind of work.
- Talk TO them ("your LinkedIn"), never about them ("his LinkedIn").
- WhatsApp only: end with a short, natural way to say no.
- State the detail; never judge or praise their business ("impressive", "unusual mix", "a big base", "caught my eye").
- The detail is about their WORK. Never their website's state (a parked domain, "coming soon", a broken page).
- Write about THIS lead only, from ITS facts only.
- Banned: "came across", "while looking at", "quietly brings in", "hope", "reaching out", "quick question", "AI tool",
  prices, links, exclamation marks, emojis.
- WhatsApp: 35-60 words. LinkedIn note: 150-280 characters, counted.

For each lead also return "fact": the exact words (3-12 of them) you used, COPIED character for character from its
FACTS, so they can be checked. And "person": a person's full name ONLY when the lead has none and FACTS clearly name the
founder, owner, director or managing partner; else "".
Return ONLY JSON: {"items": [{"i": 0, "person": "", "fact": "...", "message": "..."}]}"""


def _ask(batch: list, feedback: dict, used: list | None = None, show: int = 40) -> dict:
    rows = []
    for x in batch:
        rows.append(f"LEAD {x['i']}\nCHANNEL: {x['channel']}\nGREETING: {('Hi ' + x['greet'] + ',') if x['greet'] else 'Hi,'}"
                    f" (if you find the person's name in FACTS, use \"Hi <their first name>,\" instead)\n"
                    f"WHO: {x.get('person') or '(no person named)'} | {x.get('role') or ''} | {x.get('firm') or ''} | "
                    f"{x.get('city') or ''} | {x.get('segment') or ''}\nWHY THEY'RE A LEAD: {x.get('why') or ''}\n"
                    + (f"LAST TRY FAILED BECAUSE: {'; '.join(feedback[x['i']])}\n" if x["i"] in feedback else "")
                    + f"FACTS:\n{x['facts'][:FACTS_MAX]}")
    prompt = "Write one first message for each lead.\n\n" + "\n\n-----\n\n".join(rows)
    if used:   # what other messages already say: the check rejects any sentence repeated word for word
        prompt += ("\n\nSENTENCES OTHER MESSAGES ALREADY USE (say the same things in different words; never repeat one):\n"
                   + "\n".join(f"- {u}" for u in used[-show:]))
    try:
        from llm import generate_json, CLAUDE_EDIT_MODEL
        out = generate_json(prompt, system=SYSTEM, max_tokens=6000, temperature=0.7, model=CLAUDE_EDIT_MODEL, effort="low")
    except Exception as e:
        logger.warning(f"[OutreachWriter] the writer failed: {type(e).__name__}: {e}")
        return {}
    items = [v for v in (out.get("items") or []) if isinstance(v, dict)]
    if len(batch) == 1 and items:   # one lead: its answer, whatever number the writer gave it (19 Dec 2026 trial)
        return {batch[0]["i"]: items[0]}
    return {int(v["i"]): v for v in items if str(v.get("i", "")).isdigit()}


def write(leads: list, batch_size: int = 1, keep: bool = True, prior: list | None = None) -> list:
    """leads: [{"id", "channel": "whatsapp"|"linkedin", "person", "firm", "role", "city", "segment", "why", "facts"}].
    Returns one result each, in order: {"id", "ok", "message", "person", "fact", "problems"}. Only ok messages may be
    sent; each accepted one is remembered so no later message repeats its sentences (keep=False: a trial, nothing kept).
    One lead a call by default: in batches the writer mixed firms up (19 Dec 2026 trial: Bodhih's message named another
    firm), which the facts check caught; one at a time it can't happen."""
    memory = remembered()
    items = []
    for i, l in enumerate(leads):
        items.append({**l, "i": i, "greet": greeting_name(l.get("person")), "facts": clean_text(l.get("facts"))})
    results = {x["i"]: {"id": x["id"], "ok": False, "message": "", "person": x.get("person") or "", "fact": "",
                        "problems": ["no facts to write from"]} for x in items}
    todo = [x for x in items if len(x["facts"]) >= 80]
    accepted = list(prior or [])   # messages already written elsewhere in this batch of work: never repeat them
    for attempt in range(3):
        feedback = {i: r["problems"] for i, r in results.items() if attempt and not r["ok"]}
        pending = [x for x in todo if not results[x["i"]]["ok"] and (attempt == 0 or x["i"] in feedback)]
        for s in range(0, len(pending), batch_size):
            part = pending[s:s + batch_size]
            used = [t for m in accepted for t in re.split(r"(?<=[.?])\s+", m) if len(t.split()) >= 6 and not _INTRO.match(t)]
            got = _ask(part, feedback, used, show=200 if prior else 40)
            for x in part:
                v = got.get(x["i"]) or {}
                msg = str(v.get("message") or "").strip()
                person = x.get("person") or ""
                found = str(v.get("person") or "").strip()
                if not person and found and _norm(found) and _norm(found) in _norm(x["facts"]):
                    person = found          # the founder named on their own site
                greet = greetings(person, x["facts"])
                others = accepted + [results[o["i"]]["message"] for o in part if o is not x and results[o["i"]]["ok"]]
                problems = check(msg, x["channel"], greet, x["facts"], str(v.get("fact") or ""), others, memory)
                results[x["i"]] = {"id": x["id"], "ok": not problems, "message": msg if not problems else "",
                                   "person": person, "fact": str(v.get("fact") or ""), "problems": problems,
                                   "draft": msg}
                if not problems:
                    accepted.append(msg)
                    memory |= {_h(s) for s in _sentences(msg)}
    for x in items:
        if keep and results[x["i"]]["ok"]:
            remember(x["id"], results[x["i"]]["message"])
    return [results[x["i"]] for x in items]


# ── reading the facts ────────────────────────────────────────────────────────────────────────────────────────────
_ABOUT = re.compile(r"about|team|founder|leadership|who-?we-?are|our-?story|partners|people|profile", re.I)
# A "website" that is a social profile or a directory page is never fetched (Voyce never reads linkedin.com itself;
# 19 Dec 2026: two Maps listings gave a LinkedIn profile as their website). The web search stands in.
SOCIAL = re.compile(r"linkedin\.com|facebook\.com|fb\.com|instagram\.com|twitter\.com|\bx\.com|youtube\.com|wa\.me|"
                    r"whatsapp\.com|justdial\.com|sulekha\.com|indiamart\.com|google\.com|g\.page|linktr\.ee", re.I)


def site_facts(budget, url: str) -> str:
    """The firm's homepage and, when it has one, its About page, as plain text (1-2 Firecrawl credits)."""
    import lead_search as S
    url = str(url or "").strip()
    if not url.startswith("http") or SOCIAL.search(url):
        return ""
    home = S.scrape(budget, url, f"site: {S._domain(url)}")
    text = clean_text(home.get("markdown") or "")
    dom = S._domain(url)
    links = [l for l in (home.get("links") or []) if isinstance(l, str) and dom and dom in l.lower() and _ABOUT.search(l.split(dom, 1)[-1])]
    if links:
        about = S.scrape(budget, links[0], f"site about: {dom}")
        text = clean_text(about.get("markdown") or "")[:2500] + "\n" + text
    return text[:FACTS_MAX]


def post_facts(budget, post_url: str) -> str:
    """The text of one LinkedIn post through harvestapi (2 credits), never linkedin.com itself."""
    import lead_search as S
    if "linkedin.com/" not in str(post_url or ""):
        return ""
    data = S._provider(budget, "harvestapi", "linkedin/post", {"url": post_url}, 2, f"post: {post_url[-40:]}")
    el = data.get("element") or {}
    a = el.get("author") or {}
    return (f"Post by {a.get('name', '')} ({a.get('info', '')}):\n{el.get('content') or ''}")[:FACTS_MAX] if el else ""


def web_facts(budget, person: str, firm: str, city: str, segment: str) -> str:
    """For a lead with no website: what the web says about this person or firm (2 Firecrawl credits), as titles and
    snippets. The writer is told to use only lines clearly about them; the facts check still applies."""
    import lead_search as S
    who = person or firm
    if not who:
        return ""
    q = f"\"{who}\" {city} {segment.split('/')[0].strip()}".strip()
    rows = S.search_web(budget, q, f"web: {who[:40]}")
    lines = [f"{x.get('title', '')}: {x.get('description', '')}" for x in rows if who.split()[0].lower() in
             (str(x.get('title', '')) + str(x.get('description', ''))).lower()]
    return ("What the web says about " + who + ":\n" + "\n".join(lines))[:FACTS_MAX] if lines else ""
