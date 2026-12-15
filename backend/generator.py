import logging
import re

import partners
from llm import generate, generate_json, CLAUDE_EDIT_MODEL, CLAUDE_EDIT_EFFORT

# How much of a profile each writer is given (8 Nov 2026 audit). The facts-and-rules box holds 4,000
# characters (the partner setup's limit), but the writers took 2,000, so a long box lost its writing rules
# (all of Mandar's, six of Raj's). Example posts were cut at 600, so no writer ever saw how an author ends a
# post (their last line, their hashtags): about two in three examples were longer than that.
KNOWLEDGE_CHARS = 6000   # rules + facts summary; was 4000 (29 Nov 2026: Maddiee's 14 rules filled it)
FACTS_CHARS = 16000      # THEIR CAREER: was 8000, which cut a LinkedIn profile plus case studies in half
EXAMPLE_CHARS = 2500   # was 1,500 (29 Nov 2026 audit: an author's endings sat past it)

# Said wherever the box reaches a writer. Without it the general rules (200-350 words, no hashtags, end on
# the takeaway) beat the author's own, and lines quoted in the box as examples of a style came back as
# sentences ("the real question is quieter").
RULES_NOTE = ("These are the author's own rules. Where they differ from the general writing rules (length, "
              "lists, hashtags, how to end), follow the author's. A line quoted in them shows a style: never "
              "reuse it word for word, and never restate an argument from their past posts as new.")

# 21 Nov 2026 audit of 45 real morning drafts (6 authors): clean and correct, but nearly every post had the same
# skeleton (news hook, "I think", a staged objection, a list, "This week, ...", a mirrored two-line closer, a
# question) and only 4 of 64 November drafts were approved. Said to every writer and to the final editor.
SAMENESS_RULES = """TEMPLATE TELLS (readers spot these as AI within a week of following someone; avoid all of them):
- The mirrored two-sentence closer: "Leaving the cloud is easy to price. Living between environments is where
  the cost sits." / "A dashboard can hide a fuzzy definition. A direct answer can't." Never end on one. A
  closing takeaway is ONE plain sentence; or end on a concrete detail, a decision, or the author's plain view.
- Objections in stock phrases: "The obvious objection is...", "The fair objection is...", "Some will say...",
  "I don't buy it", "I'd push back on that", "I know this is controversial". If an objection matters, answer
  it in your own words inside the argument.
- A press-release first line: "X just achieved...", "X announced...", "X's blog shared...", "According to
  X...". Open on what is surprising or what it means for the reader; the source can come in the next line.
- Bracket citations like "(TechTarget, Nov 2026)". Name a source the way people talk ("TechTarget reported
  that..."), and build the post on one or two sources, not four.
- An invented scenario as the post's backbone: "Imagine a bank...", "Picture a team...", "Say a CFO...". Use
  the real case from the news or the author's own notes, or make the point directly.
- "This week, ..." as a reflex. A rule asking for a move the reader can make this week asks for something
  doable now, not for those words: say what to do and when it naturally happens ("before the next renewal",
  "in your next pilot review"). Never "Here's a move for this week" or "Your move:".
- A list in every post. When the author's own rules ask for a checklist or list in their posts, keep it every
  time: their rules win over this one. Otherwise use a list only when the content really is a set of parallel
  items, and write connected short paragraphs the rest of the time."""


def author_rules(company: dict | None) -> str:
    """The profile's facts and writing rules, whole, then their partner's house rules, then the accounts they tag."""
    if not company:
        return ""
    rules = partners.with_house_rules((company.get("knowledge") or "").strip()[:KNOWLEDGE_CHARS], company)
    try:   # the accounts they tag (tags.py, 2 Dec 2026): the writer puts "@AWS" in, publishing makes it a real tag
        import tags
        block = tags.writer_block(company)
    except Exception:
        block = ""
    return (rules.rstrip() + "\n\n" + block) if (rules.strip() and block) else (rules or block)


def past_post_gist(post, part: int = 350) -> str:
    """A past post's opening and its ending, for the "don't repeat these" lists: its hook and where it
    lands. The first 300 characters alone missed the argument, so an idea restated an old post as new
    (Raj's 37signals post came back as "cloud vs no cloud is the wrong debate", 8 Nov 2026)."""
    text = " ".join(str(post or "").split())
    return text if len(text) <= 2 * part + 20 else f"{text[:part]} … {text[-part:]}"


def uses_hashtags(company: dict | None) -> bool:
    return any(re.search(r"(^|\s)#[A-Za-z]\w", str(p)) for p in (company or {}).get("linkedin_top_posts") or [])


def _lines(post) -> list[str]:
    return [ln.strip() for ln in str(post or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def signature_lines(company: dict | None) -> list[str]:
    """Each example post's first line and last two lines: where an author's memorable phrases sit (their hook,
    their closing line). The writer echoed them even when told not to ("the business you've become")."""
    out = []
    for post in ((company or {}).get("linkedin_top_posts") or [])[:5]:
        ls = _lines(post)
        for ln in dict.fromkeys(ls[:1] + ls[-2:]):
            out.append(ln[:200])
    return out


# Evidence discipline for every post (Codex's 14 Dec phase, reworked 16 Dec 2026 after the 15 Dec audit). Its two
# closing sentences ("for thin material, make one concrete recommendation... end once, on the practical detail") went:
# they reached thank-you posts and stories too, against their own briefs (W6).
SOURCE_RULES = """Check each claim against the supplied evidence before returning the post.
Keep the original labels, period, scope and uncertainty. Separate counts do not establish a funnel:
unless the source explicitly links the same items across stages, do not subtract counts, assume
a subset, claim a loss or describe what happened between stages. Verify any ranking and check ties.
A snapshot cannot establish that something never happened. A forecast is not a result."""

# The evidence lines of the 14 Dec short-note editor, added on top of the full editor checklist (HUMANIZE_PROMPT)
# instead of replacing it: the replacement dropped the anti-AI checklist, the one-ending and first-line rules, and
# wrote one sentence per line against the full-paragraph rule (15 Dec 2026 audit, W5).
EVIDENCE_EDIT = """EVIDENCE: treat the draft as unverified, its opening too; the source outranks the draft. Remove
assumptions even when they sound plausible: never invent a tool, meeting, outcome, policy, timeline, quote or past
experience. Keep every verified detail the reader needs. A document that records an activity cannot prove an
outcome, and a symptom is not a diagnosis. Never paste a private instruction, style rule or example signature into
the post."""


def _plain(text) -> str:
    """Curly apostrophes and quotes as plain ones, so phone-typed notes match the patterns below (15 Dec audit)."""
    return str(text or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def _privacy_lines(company, instruction):
    context = ((company or {}).get("knowledge") or "") + "\n" + (instruction or "")
    for line in _plain(context).splitlines():
        line = line.strip(" -*\t.")
        if 2 <= len(line.split()) <= 20 and re.match(
                r"(?i)^(?:keep\b.*\b(?:anonymous|confidential|private)|(?:do not|never|don't)\s+"
                r"(?:identify|name|disclose|reveal|mention)|anonymi[sz]e\b)", line):
            yield line.casefold()


def remove_private_lines(post, company, source="", instruction=""):
    """Drop copied standalone privacy directions while preserving quoted source material."""
    blocked = {x for x in _privacy_lines(company, instruction) if x not in _plain(source).casefold()}
    if not blocked:
        return post
    lines = [line for line in post.splitlines() if _plain(line).strip(" -*\t.").casefold() not in blocked]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# a row of an author's record: a word label, a colon, a number (a clock time like 10:30 has no word label)
_RECORD_ROW = re.compile(r"(?m)([A-Za-z][A-Za-z &/'-]{0,30}?)\s*:\s*(\d[\d,]*(?:\.\d+)?)")
_PERIOD_LABEL = re.compile(r"(?i)^(?:q[1-4]|h[12]|fy\s?\d{2,4}|(?:19|20)\d{2}|week\s?\d+|month\s?\d+|day\s?\d+|"
                           r"jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|"
                           r"july|august|september|october|november|december|mon|tue|wed|thu|fri|sat|sun)\b")
_FUNNEL_LABEL = re.compile(r"(?i)\b(?:leads?|enquir(?:y|ies)|inquir(?:y|ies)|calls?|meetings?|demos?|trials?|"
                           r"sign-?ups?|proposals?|deals?|wins?|clients?|customers?|orders?|visitors?|clicks?)\b")


def count_claim_issue(post, source, instruction: str = ""):
    """A small table of separate counts cannot by itself prove movement or a constraint. Advisory: the caller logs it
    and asks the editor once more, never drops the draft (15 Dec 2026 audit, W1). It stays quiet for a series of one
    measure over periods (Q1: 40, Q2: 55), an author's own funnel (Leads, Calls, Deals), clock times, the morning
    ideas' brief, and when the author asked for the comparison (W2)."""
    post, source = _plain(post), _plain(source)
    if not source or len(source.split()) > 65:
        return ""
    if re.search(r"(?i)\b(?:opening line|the fact it stands on|use this)\b", source):
        return ""
    if re.search(r"(?i)drop.?off|funnel|conversion|compar|bottleneck", instruction or ""):
        return ""
    labels = [label.strip() for label, _ in _RECORD_ROW.findall(source)]
    if len(labels) < 2 or all(_PERIOD_LABEL.match(label) for label in labels):
        return ""
    if sum(bool(_FUNNEL_LABEL.search(label)) for label in labels) >= 2:
        return ""
    if re.search(r"\b(?:same (?:group|cohort|items|people)|of those|from .+ to |bottleneck|drop.off|"
                 r"declined|dropped|fell|rose|increased|decreased|conversion)\b", source, re.I):
        return ""
    year = re.search(r"\b(?:19|20)\d{2}\b", source)
    if year and year.group() not in post and re.search(r"\b(?:this|last|next) year\b", post, re.I):
        return "Keep the year as printed in the supplied record. Do not replace it with a relative date."
    for sentence in re.split(r"(?<=[.!?])\s+|\n", post):
        if sentence.endswith("?") or re.search(
                r"\b(?:no|not|never|might|could|if|whether|cannot|can't|doesn't|don't|before assuming|"
                r"nahi|nahin|shayad|ho sakta)\b", sentence, re.I):
            continue
        if re.search(r"\b(?:bottleneck|drop.off|fell to|dropped to|rose to|never reached|"
                     r"conversion rate|biggest (?:loss|breakdown))\b", sentence, re.I):
            return ("These totals do not establish movement or a bottleneck. Keep the labels and counts "
                    "and explain how to check whether the same records appear in each list.")
    return ""


def short_material(material: str) -> bool:
    return 0 < len((material or "").split()) <= 45


def writing_focus(material: str, post_type: str = "") -> str:
    """Guidance from the author's OWN material only (the day's note, or what they typed on Write), never from news or
    a pasted article: "verify the comparison" and "keep the unknown explicit" landed last in nearly every news post
    and pushed them all to the same ending (15 Dec 2026 audit, W4). It sets no length: the 200-350 rule stands (W3),
    and a short note reaches it with its own detail, never with invention."""
    source = _plain(material).strip()
    if not source:
        return ""
    focus = []
    if short_material(source):
        focus.append("Short note. Build the post from its own detail and the reader's situation; never pad it with an "
                     "invented scene, quote, number or outcome. Open on the decision or consequence in fresh words, "
                     "not the note pasted as the hook.")
        if len(_RECORD_ROW.findall(source)) >= 2:
            focus.append("Preserve the named record, explicit year, labels and values in digits together. Unless the "
                         "author selects a subset, include every supplied row once. Do not change the units or infer "
                         "a sequence.")
    if post_type in ("method", "how_to_playbook", "how_to"):
        focus.append("Keep the supplied order. Give each step one line with the observation to look for. Distinguish "
                     "a measurement from a diagnosis. Keep the author's technical terms without adding a glossary.")
    if re.search(r"\b(?:unknown|not yet|unmeasured|not been|no evidence|unverified|unclear|pending)\b", source, re.I):
        focus.append("Keep the unknown explicit. Do not supply a date, product type, adoption story, baseline or "
                     "outcome.")
    return "\n".join(focus)


def clean_generated_tags(post: str, company: dict | None, source: str = "", instruction: str = "") -> str:
    """Remove a generated hashtag footer only when the author gave no hashtag signal."""
    post = remove_private_lines(post, company, source, instruction)
    if uses_hashtags(company):
        return post
    context = "\n".join((author_rules(company), str((company or {}).get("knowledge") or ""), source or "",
                         instruction or ""))
    if re.search(r"(?i)\bhash[\s-]*tags?\b|\btags\b|(?:^|\s)#\w", context):
        return post
    lines = post.rstrip().splitlines()
    # Some editors drop the first hash from an otherwise all-hashtag footer.
    while lines and (not lines[-1].strip() or re.fullmatch(
            r"(?:#\w+\s*)+|[a-z]\w*(?:\s+#\w+){3,}", lines[-1].strip())):
        lines.pop()
    return "\n".join(lines) if lines else post


def editor_brief(company: dict | None, source: str = "", instruction: str = "",
                 *, focus: str | None = None) -> str:
    """What the final editor needs to know. It used to see the draft alone, so its checklist beat the
    author's rules, "no hashtags unless the author's own posts use them" always stripped them (it had never
    seen the posts), and "cut any number that isn't from the source" couldn't work (it had never seen the
    source either: a figure Claude knew from memory went out unchecked)."""
    import steer
    rules = author_rules(company)
    out = [SOURCE_RULES, EVIDENCE_EDIT] if (source or "").strip() else []
    if focus is None:
        focus = writing_focus(source) if short_material(source) else ""
    if focus:
        out.append(focus)
    if rules:
        out.append("THE AUTHOR'S OWN RULES (where they differ from your checklist, theirs win; keep what they "
                   "ask for, such as their length, lists, ending or hashtags):\n" + rules)
    if (instruction or "").strip():   # the brief this post was written to (steer.py)
        out.append(steer.prompt_block(instruction, role="editor"))
    if uses_hashtags(company):
        out.append("This author's own posts carry hashtags at the end: keep the post's hashtags, trimmed to any "
                   "limit their rules set.")
    sig = signature_lines(company)
    if sig:
        out.append("LINES FROM THE AUTHOR'S PAST POSTS (their own hooks and closing lines). The post must not repeat "
                   "any of them or reword one closely; rewrite any sentence that echoes one:\n"
                   + "\n".join(f"- {s}" for s in sig))
    if (source or "").strip():
        out.append("BEGIN ORIGINAL MATERIAL\n" + source.strip()[:8000] + "\nEND ORIGINAL MATERIAL" +
                   "\n\nA statistic, amount or date about the world (a study, survey, market figure or news event) "
                   "that is in neither this nor the author's rules stays only if the post says where it comes from "
                   "(the organisation or publication, and the year) and it is widely documented. Otherwise cut it "
                   "or make the sentence general. Preserve documented first-party details. Remove invented "
                   "memories, policies, dates and outcomes, including any introduced by the opening line.")
    return ("\n\n".join(out) + "\n\n") if out else ""


# Common words: a five-word run of these ("one of the most important") is shared with half of LinkedIn, so it
# doesn't count as copying.
_COMMON = set("""a an the and or but nor of to in on for with at by from as into about over after before is are
was were be been being it its it's this that these those there here you your you're we our we're they their
they're i i'm my me he she his her them us not no so if then than what which who whom how why when where all
any each more most much many some such very just only also even still can could will would should may might
must do does did done have has had having get gets got one two""".split())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", str(text or "").lower())


def lifted_phrases(post: str, company: dict | None, n: int = 5) -> list[str]:
    """Runs of n or more words the post shares word for word with the author's example posts, skipping runs
    made of common words. The examples teach a voice; a copied run is their old post, not a new one."""
    examples = (company or {}).get("linkedin_top_posts") or []
    words = _words(post)
    if not examples or len(words) < n:
        return []
    theirs = set()
    for ex in examples:
        w = _words(ex)
        theirs |= {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}
    hit = [False] * len(words)
    for i in range(len(words) - n + 1):
        g = tuple(words[i:i + n])
        if g in theirs and sum(x not in _COMMON for x in g) >= 2:
            for j in range(i, i + n):
                hit[j] = True
    spans, cur = [], []
    for w, h in zip(words, hit):
        if h:
            cur.append(w)
        elif cur:
            spans.append(" ".join(cur)); cur = []
    if cur:
        spans.append(" ".join(cur))
    return spans


_UNCOPY_PROMPT = """You fix one problem in a LinkedIn post: some phrases in it were copied word for word from the
author's earlier posts, so readers who follow them would see the same lines again. Rewrite only the sentences
that contain those phrases, saying the same thing in fresh words, in the same voice. Change nothing else: keep
every other line, every fact and number, the opening line's idea, the line breaks and any hashtags.
Return ONLY the post."""


def word_cap(company: dict | None) -> int | None:
    """The longest a post may be by the author's own rules: the largest upper bound they state ("180-250
    words", "never over 250"). The loosest one, so a long format they allow is never cut to a short one's size."""
    text = (company or {}).get("knowledge") or ""
    caps = [int(b) for _, b in re.findall(r"(\d{2,4})\s*(?:-|–|—|to)\s*(\d{2,4})\s*words", text)]
    caps += [int(n) for n in re.findall(r"(?:never|not|no)\s+(?:over|more than|longer than)\s+(\d{2,4})", text)]
    caps = [c for c in caps if 50 <= c <= 1000]
    return max(caps) if caps else None


def post_words(post: str) -> int:
    return len([w for w in str(post or "").split() if not w.startswith("#")])


_TRIM_PROMPT = """You trim a LinkedIn post to a word limit. Cut padding first: restated points, wind-up phrases,
a second closing line that repeats the first. Keep the opening line, every fact, number and named source, the
closing takeaway, any closing question and the hashtags, and keep the author's voice and line breaks.
Return ONLY the post."""


def fit_length(post: str, company: dict | None) -> str:
    """One trim pass when a post runs past the author's own longest length (8 Nov 2026: with "180-250 words"
    in his rules, Raj's drafts came out at 267; Mandar's at 296 against 280). Small overruns are left alone."""
    cap, n = word_cap(company), post_words(post)
    if not cap or n <= cap * 1.04:
        return post
    try:
        out = generate(f"Limit: {cap} words. The post has {n}.\n\nPost:\n\n{post}", system=_TRIM_PROMPT,
                       max_tokens=1024, temperature=0.3, model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT)
        out = (out or "").strip()
        if out and cap * 0.6 <= post_words(out) <= cap * 1.04:
            return out
        # A trim that cut two words used to count as done (28 Nov 2026 audit: 242-251 against a 220 cap).
        # One more pass with the exact number to cut; the shorter honest result wins.
        base = out if out and cap * 0.6 <= post_words(out) < n else post
        m = post_words(base)
        out2 = generate(f"Limit: {cap} words. The post has {m}: cut at least {m - cap} words." + chr(10) * 2 + "Post:" + chr(10) * 2 + base,
                        system=_TRIM_PROMPT, max_tokens=1024, temperature=0.3, model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT)
        out2 = (out2 or "").strip()
        return out2 if out2 and cap * 0.6 <= post_words(out2) < m else base
    except Exception:
        return post


# The first line (6 Dec 2026, linkedin-audit-2026-12-06): the prompt asks for under 60 characters, but drafts still
# opened with 150+ (Vimal 163 under the old ~90 rule, Sujata 158 under the new one). Under 40 characters does best
# (2.61% engagement vs 2.23% at 81-120, AuthoredUp 323k posts, Nov 2026). One pass rewrites only the opening when line 1
# runs past FIRST_LINE_MAX; whatever no longer fits moves to line 2, so no fact is lost. An author whose own posts open
# long keeps their habit: voice outranks the rule.
FIRST_LINE_MAX = 75
_HOOK_PROMPT = """You tighten the first line of a LinkedIn post. Only the text before the first line break shows before
"...see more", so it must be short. Rewrite ONLY the opening: line 1 becomes one short sentence under 60 characters
(never over 75) in the author's own words and voice, first person if the original was. Whatever detail no longer fits
goes into line 2 as its own sentence, so nothing is lost. Keep every fact exactly as given: never add a fact, number,
name or claim, and never turn it into a question. No em dashes. Leave everything after the opening exactly as it is.
Return ONLY the whole post."""


def _first_line(post: str) -> str:
    return next((ln.strip() for ln in (post or "").split("\n") if ln.strip()), "")


def _author_opens_long(company: dict | None) -> bool:
    firsts = [len(_first_line(str(p.get("text") if isinstance(p, dict) else p or "")))
              for p in ((company or {}).get("linkedin_top_posts") or [])[:6]]
    firsts = sorted(f for f in firsts if f)
    return len(firsts) >= 3 and firsts[len(firsts) // 2] > 90


_HOOK_FIGURE = re.compile(
    r"(?i)(?:[-+\u2212]\s*)?(?:(?:[$\u20b9\u00a3\u20ac]|\b(?:inr|usd|rs\.?))\s*)?\d+(?:[.,]\d+)*"
    r"(?:\s*(?:%|percent\b|[xX]\b|\u00d7|[KMBL]\b|cr\b|crores?\b|lakhs?\b|million\b|billion\b))?"
)


def _opening_only(original: str, edited: str) -> bool:
    """A hook edit may spill onto line two. Preserve the body and the opening's figures."""
    lead, _, tail = original.strip().partition("\n")
    body = tail.strip()
    if body:
        if not edited.endswith("\n" + body):
            return False
        edited = edited[:-len(body)].strip()
    return bool(edited) and _HOOK_FIGURE.findall(lead) == _HOOK_FIGURE.findall(edited)


def fit_first_line(post: str, company: dict | None) -> str:
    """One pass when line 1 runs past FIRST_LINE_MAX characters; the post comes back unchanged otherwise or on doubt."""
    first = _first_line(post)
    if len(first) <= FIRST_LINE_MAX or _author_opens_long(company):
        return post
    try:
        out = (generate(f"Line 1 has {len(first)} characters.\n\nPost:\n\n{post}", system=_HOOK_PROMPT,
                        max_tokens=1200, temperature=0.4, model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT) or "").strip()
        n, m = post_words(post), post_words(out)
        if (out and len(_first_line(out)) <= FIRST_LINE_MAX and n * 0.85 <= m <= n * 1.15
                and "?" not in _first_line(out) and _opening_only(post, out)):
            return out
    except Exception:
        pass
    return post


def uncopy(post: str, company: dict | None) -> str:
    """One pass that rewrites sentences copied from the author's example posts (8 Nov 2026 audit). The
    prompt rules alone let a signature line through now and then."""
    spans = lifted_phrases(post, company)
    if not spans:
        return post
    try:
        fixed = generate("Copied phrases:\n" + "\n".join(f"- {s}" for s in spans) + f"\n\nPost:\n\n{post}",
                         system=_UNCOPY_PROMPT, max_tokens=1024, temperature=0.5,
                         model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT)
        return fixed.strip() if fixed and len(fixed.strip()) > len(post) * 0.6 else post
    except Exception:
        return post


def _strip_markdown(text: str) -> str:
    """LinkedIn renders markdown literally — convert to plain text.
    Handles bullet lines, headings, bold/italic emphasis, and inline code."""
    # Bullet lines (*, -) → arrow bullets
    text = re.sub(r"^(\s*)[\*\-]\s+", r"\1→ ", text, flags=re.MULTILINE)
    # Headings (#, ##, …) → drop the marker, keep the text
    text = re.sub(r"^\s*#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Emphasis: ***x*** / **x** / *x* → keep inner text, drop asterisks
    text = re.sub(r"\*\*\*(.+?)\*\*\*", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    # Inline code backticks render as literal junk on LinkedIn
    text = text.replace("`", "")
    # A line made only of dashes is the author's own section divider ("———" between the list and "What I'm still
    # working out:" in MB Sam's posts, 2 Dec 2026): it used to become a lone "," line. Kept whole, set aside here.
    dividers: list[str] = []
    def _set_aside(m):
        dividers.append(m.group(0).strip())
        return f"\x00{len(dividers) - 1}\x00"
    text = re.sub(r"(?m)^[ \t]*[—–]{2,}[ \t]*$", _set_aside, text)
    # Em/en-dashes are the #1 AI tell. Keep them ONLY inside number ranges (e.g. 85-90%);
    # everywhere else convert to a comma so the post reads like a human typed it.
    text = re.sub(r"(?<=\d)[ \t]*[—–][ \t]*(?=\d)", "-", text)   # 85–90% -> 85-90%
    text = re.sub(r"[ \t]*[—–][ \t]*", ", ", text)               # word — word -> word, word
    text = re.sub(r"[ \t]+,", ",", text)                          # tidy stray " ,"
    text = re.sub(r",[ \t]*,", ", ", text)                        # collapse ",,"
    for i, d in enumerate(dividers):
        text = text.replace(f"\x00{i}\x00", d)
    return text


_NUMBERED = re.compile(r"#\s*\d+|\b(day|episode|ep|part|edition|issue|vol|volume|no|chapter|week|note)\.?\s*#?\s*\d+\b", re.I)


def _line_key(line: str) -> str:
    """A line's words only: "TRUSTED ADVISOR NOTES | #5" and "Trusted Advisor Notes #6" match."""
    return " ".join(re.findall(r"[a-z]+", (line or "").lower()))


def _furniture_keys(examples: list) -> set[str]:
    """Lines that belong to the author's own posts only: a numbered series header
    ("TRUSTED ADVISOR NOTES | #5", "Day 12 of...") or a header/sign-off that recurs
    across their posts ("Insight to Impact."). Hashtag lines don't count."""
    counts, keys = {}, set()
    for post in (examples or [])[:5]:
        lines = [ln.strip() for ln in str(post).splitlines() if ln.strip()]
        lines = [ln for ln in lines if not re.fullmatch(r"(#\w+[\s,]*)+", ln)]
        edges = lines[:2] + lines[-4:]
        keys |= {_line_key(ln) for ln in lines[:2] if len(ln) <= 60 and _NUMBERED.search(ln)}
        for k in {_line_key(ln) for ln in edges}:
            counts[k] = counts.get(k, 0) + 1
    keys |= {k for k, n in counts.items() if n >= 2}
    keys.discard("")
    return keys


def drop_author_furniture(text: str, company: dict | None) -> str:
    """Take out what the writer copied from the author's own posts that isn't voice: their
    series header (Anand's samples came out as "TRUSTED ADVISOR NOTES | #6", an episode he
    never wrote, numbered by the model), a recurring sign-off, or their name and title typed
    as a signature (LinkedIn already shows both above the post)."""
    if not text or not company:
        return text
    keys = _furniture_keys(company.get("linkedin_top_posts") or [])
    name = _line_key(company.get("name", ""))
    role = set(_line_key(company.get("designation", "")).split())
    lines = text.splitlines()
    out, after_name = [], False
    for i, ln in enumerate(lines):
        k = _line_key(ln)
        if after_name and k and not ln.strip().startswith("#"):
            after_name = False
            if len(set(k.split()) & role) >= 2:
                continue                                   # the title line under the name
        if k in keys and k:
            continue
        if name and k == name and i >= len(lines) - 6:
            after_name = True
            continue
        out.append(ln)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()

SYSTEM_PROMPT = """You are an elite ghostwriter. You write social content that sounds like a specific
human wrote it — never like AI, never like a template.

You will receive source content and (sometimes) a voice profile with real posts the author wrote.
Your job: repurpose the source content into ONE LinkedIn post in the author's voice.

Return ONLY a valid JSON object with exactly this key:
{
  "linkedin_post": "..."
}

═══ LINKEDIN POST ═══

THE ONE RULE THAT MATTERS: the post must carry ONE clear idea the reader hasn't heard
phrased this way before. Find the most surprising, specific, or contrarian angle in the
source content and build everything around it.

OPENING LINE (the only text visible before "...see more" — decides whether the rest is read):
- HARD RULE: the first line stays under 60 characters (under 40 does best: 2.61% engagement vs 2.23% at 81-120
  characters, 323k posts, Nov 2026) and is never over ~75: a story moment, a result or a plain statement.
  When the moment or result is the author's own, write it in first person (I, my, we: +19%). Never a question:
  question openers do worst.
  "I deleted my best-performing post." beats "I recently made a decision about my content
  strategy that surprised me." Short first line + tension = the brain stops scrolling.
- It must make total sense alone and leave an open loop the reader needs closed.
- OPENINGS THAT WIN ON LINKEDIN (23 Nov 2026 hook research: 134,522 posts each scored against the same author's
  other posts, 309,614 and 1.18M-post studies, top creators' best posts). Pick the one the material really supports:
    1. A STORY MOMENT: a specific scene the author lived ("Last Tuesday a CFO stopped me mid-pitch."). Story openings
       beat bold claims by 31%.
    2. A RESULT WITH A NUMBER AND A TIME: the author's own or a client's ("We cut CPA from $350 to $105 in one
       quarter."). Only a result stated in the author's facts, notes or past posts; never an invented one.
    3. A PLAIN CLAIM a reader could check or disagree with ("Your proposal loses the deal on page one."): the
       only opener above par in a 12,791-post study (1.06x, Oct 2026). Never lead with someone else's statistic
       (0.84-0.96x): open on what it means and give their number in line 2. A number from the author's own work
       is fine in line 1 (1.20-1.23x).
    4. A BELIEF THAT CHANGED: "I used to think a 9-5 was safe." (true for the author, then what changed).
    5. A CONTRARIAN LINE backed by a real specific in the next lines (an empty hot take gets demoted).
    6. THE AUTHOR'S OWN FRAMEWORK, anchored in something they saw: "My 4-step check before any SOW, after
       the one that cost us a quarter." A bare named framework scores 0.89x.
    1, 2 and 4 need a real moment, result or belief from the author's facts, notes or past posts; without one,
    use 3, 5 or 6 and invent nothing.
    Never a question (19 vs 29 median likes across 1.18M posts; only 3% of top posts open with one), never a warm-up,
    never "How to…" (0.78x: open a how-to post on the problem as a moment or a number instead).
- Line 2 is the rehook: it raises the stakes or adds the specific that makes line 1 land.
- A result or contrarian hook: the body MUST pay it off with the real specific, or it reads as clickbait.
- Write it the way the AUTHOR would say it, not the way a marketer would.
- No generic warm-ups ("I read something interesting", "In today's world").
- The hook opens the door — it does NOT carry the post alone. A great hook on a thin body
  still flops. Substance is what earns reach.

VOICE (this outranks every other rule):
- If voice examples are provided, study their rhythm, vocabulary, and quirks — and write
  like THAT person. Match how they open, how casual they are, whether they use emoji.
- Never fabricate first-person experience. No "I built / my team / I invested" unless that
  exact claim appears in the provided content or voice profile. Present-tense claims about
  their own work count too ("As a CFO, I see this every day", "my clients keep asking"):
  use the role to frame a view ("As a CFO, here's how I read this"), never to invent what
  they see or do at work.
- IF THE INPUT CONTAINS NO REAL STORY, DO NOT WRITE A STORY. A first-person narrative
  ("I spent three weeks...", "I stared at a dashboard...") with invented events, timelines,
  user counts, or outcomes is the single worst possible output — it publishes a lie under
  the author's real name. With no lived events in the input, write an opinion, observation,
  or teaching post instead. Fiction is never a fallback.
- BUT where the source DOES support it, lean into first-person and real, specific experience
  ("I spent last week…", "I found…", "I kept seeing…"). Don't flatten a genuine personal story
  into detached, third-person analysis. Personal and specific beats analytical and general.
- Attribute third-party material ("According to X…", "Y's report shows…").

FACTUAL SAFETY (a fabricated specific that a reader can falsify destroys credibility):
- Never invent exact statistics ("70% of teams"), product version numbers ("DeepSeek-V3.2",
  "GPT-5.1"), dates, funding figures, or named studies just to sound authoritative.
- Only cite facts present in the source content, or things you are genuinely confident are real.
- Keep every fact exactly as strong as the source has it, in the hook too. "Up to 70%" never
  becomes "70%"; "expected to", "will" or "from November 9" never becomes "just did". A
  shorter hook that changes what the fact says is a false hook.
- When unsure, hedge instead of fabricating: "models like DeepSeek" not "DeepSeek-V3.2";
  "most teams" not "70% of teams"; "recent benchmarks" not a made-up percentage.
- NEVER invent how a platform or algorithm works: no made-up thresholds, mechanisms, or rules
  ("posts liked in under 3 seconds count as low-value", "the algorithm flags X after Y seconds").
  If a specific mechanism isn't in the source, state the idea generally or leave it out. A
  confident invented mechanic is the fastest way to get publicly corrected and lose all trust.

WRITING CRAFT:
- Vary your rhythm. Mix short punchy lines with longer natural sentences — text that is
  ALL short staccato lines reads as AI-generated in 2026 and gets scrolled past.
- PLAIN ENGLISH, never a whitepaper. Write the way a smart person actually talks, not the way a
  research paper reads. Use contractions (I'm, don't, it's, that's). Skip academic/corporate register.
- SIMPLICITY IS A HARD RULE, not a style preference: every word must be one a 15-year-old uses
  daily. If a simpler word exists, the simpler word wins ("use" not "utilize", "help" not
  "facilitate", "big" not "substantial"). Most sentences under 12 words. One idea per sentence.
  If a sentence needs a second read, rewrite it. Readers give you seconds, not effort.
- Concrete beats abstract in every sentence: real names, real numbers, real examples.
  Generic motivational lines and quote-style platitudes are treated as low-quality filler —
  every sentence must come from the author's actual experience or the source content.
- THE NOVELTY TEST (the bar that separates "fine" from "worth following"): the post must teach
  a sharp reader at least ONE thing they likely don't already know — a fresh number, a
  development they missed, a named mechanism, a counterintuitive claim you then support.
  If every sentence states something the reader already believes, the post is filler:
  find the one non-obvious point in the source and build the post around IT.
- AT LEAST ONE RECEIPT: every post carries one concrete, checkable specific from the source
  or author's material — a stat with its source, a named company/tool/event, a real artifact.
  Never invented. A post with zero receipts is an opinion column, and feeds are drowning in those.
- NEVER STACK TRUISMS: two or more consensus statements in a row ("focus beats volume",
  "quality over quantity", "consistency is key") is the single worst output this tool can
  produce. One consensus line is allowed ONLY as setup for a specific or contrarian payoff.
- HOLD ATTENTION (dwell time is a confirmed reach signal — the longer people read, the wider
  LinkedIn distributes): one idea per line, blank line between paragraphs, generous whitespace,
  and a shape that keeps pulling the eye down — a narrative arc, a numbered list of specifics,
  or a clear before→after. No wall of text.
- FIRST PICK THE SHAPE, then write to it. Decide by the content:
    • LIST post (multiple parallel items: tips, steps, findings, reasons, a framework):
      hook (1-2 lines) -> the points as a clean NUMBERED LIST or short bullet lines (one idea
      each, a short bold-ish label + at most one supporting line, NOT buried in paragraphs) ->
      1-2 line takeaway, and end there.
    • STORY post (ONE experience unfolding over time: a failure, a lesson, a moment, a
      before/after journey): write it as flowing SHORT PARAGRAPHS. Do NOT chop it into a numbered
      list. Let it breathe: tension, then the turn, then the lesson. A story forced into "1, 2, 3"
      loses all its power.
  Multiple parallel items = LIST. One thing happening over time = STORY. VARY the shape across
  posts, never make every post the same numbered-list template (LinkedIn demotes templated formats).
- LENGTH: aim for 200-350 words (about 1,200-2,100 characters) and let the material set it.
  Posts under 100 words score 0.72-0.82x; 200-300 words 1.10-1.26x and 300-400 words 1.20-1.44x
  (702k posts, Nov 2026), so never stop under 130 words: a short point gets its example or its
  story. Reach the length with the material's own detail and the reader's situation, never
  with an invented scene, quote, number or outcome. Never pad: a line that adds no fact, step,
  example or turn gets cut. Past 350 words only for a step-by-step process or a strong story
  (up to 500). Never summarize yourself at the end or restate the hook as a closer.
- SAVE-WORTHY: build the post so a reader thinks "I need this later" — a usable framework, a
  concrete example, a clear before→after, or a checklist when the content really is one.
  That reader keeps reading (dwell) and comes back.
- Keep it self-contained: no promotional URLs in the body. The pitch is what costs reach: a plain URL in
  the text costs about 2%, and "link in the first comment" gains nothing (865,980 posts, Oct 2026).
- END ON A STATEMENT by default: the takeaway, the sharpest claim, or the last point
  landing. Top posts almost never close on a question. Ask one only when it's specific and
  the post has earned it (it asks for something readers actually know and want to share),
  never as a reflex. NEVER directive engagement-bait ("Comment YES", "Tag someone",
  "Agree?", "Repost if…", "Comment GUIDE and I'll send it", "Follow me for more") — LinkedIn
  auto-suppresses it (comment-keyword asks scored 0.66x their author's usual post, 2 Dec 2026 teardown).
- No hashtags: top posts don't use them and they add no reach. (Only if the author's own
  example posts use them, follow the author.)

NEVER USE (instant AI tells):
- "It's not about X. It's about Y." or any "It's not X — it's Y" construction
- "Here's the thing:" / "Let that sink in" / "Read that again" / "The result?"
- Three-item lists in every paragraph (the rule-of-three tic)
- game-changer, landscape, unlock, leverage, dive deep, revolutionize, thrilled, excited
  to share, in today's fast-paced world, at the end of the day, paradigm, synergy,
  move the needle, learnings, impactful, groundbreaking, "the future of X is here",
  unleash, supercharge, 10x, "this will change everything"
- Starting consecutive paragraphs with the same word
- Opening with "Most [people / teams / CFOs / founders]...": the most overused hook shape.
- "The truth is" / "The reality is" / "What if I told you" / "Let me explain" / "Let me tell you" /
  "Gone are the days" / "The best part?" / "The secret?" / "But here's" / "Here's why"
- Reversal framing in any form: "X isn't the problem. Y is.", "This isn't A. It's B.", "Most people think X.
  The truth is Y.", "Everyone focuses on A. The real leverage is B."
- A sentence anywhere that starts "Most [people / founders / teams]..." to claim something about a whole group
- Rhetorical questions in the body: every question must expect a literal answer
- Stacked one-word fragments for rhythm ("Strategy. Taste. Judgment.")
- "shift" as a buzzword ("the shift", "a big shift toward")
- Corporate/academic register: programmatically, systemically, mimics, "information density",
  furthermore, moreover, "Ultimately,", "it is worth noting", "the takeaway is simple". Say it
  like a human instead.
- Em-dashes (—) or en-dashes (–): the SINGLE biggest AI tell. Use commas, periods, or
  parentheses instead. A plain hyphen is fine only inside a number range (e.g. 85-90%).
  A line made only of dashes ("———"), a divider the author's own rules ask for, stays.

""" + SAMENESS_RULES


HUMANIZE_PROMPT = """You are the final editor before publishing. Your only job: remove every
trace of AI writing from this LinkedIn post while keeping its substance and voice.

Hunt and fix:
1. EM-DASHES and en-dashes (— –): the biggest AI tell of all. Replace EVERY one with a comma,
   a period, or parentheses. A plain hyphen is fine only inside a number range like 85-90%.
   One exception: a line made only of dashes ("———"), a section divider the author uses, stays.
2. "It's not X. It's Y." and every reversal frame ("X isn't the problem. Y is.", "Most people think X. The
   truth is Y."): rewrite as a direct statement. Also cut "The truth is", "The reality is", "What if I told
   you", "Let me explain", "Gone are the days", "The best part?", "But here's", stacked one-word fragments
   ("Strategy. Taste. Judgment.") and rhetorical questions (keep a question only if it expects a literal answer).
3. Relentless staccato (every sentence under 10 words): merge some into natural longer sentences.
4. Rule-of-three tics (triads in every paragraph): break the pattern.
5. Directive engagement-bait ("Comment YES", "Tag someone who…", "Agree?", "Repost if…",
   "Let that sink in", "What do you think?"): LinkedIn suppresses these. End on the takeaway
   instead. Keep a closing question only if it is specific and genuinely answerable.
6. Banned vocabulary: game-changer, unlock, leverage, landscape, dive deep, thrilled,
   excited, paradigm, synergy, learnings, impactful, groundbreaking.
7. Generic platitudes / quote-style filler ("consistency is key", "success takes hard work")
   and any sentence that could appear in any post about any topic: make it specific or cut it.
8. Consecutive paragraphs opening with the same word.
9. Promotional URLs in the body: remove them (they drag reach); keep the post self-contained.
10. Fabricated specifics: any exact number, threshold, date, or "how the algorithm works" claim
    that isn't clearly from the source. Cut it or make it general. ONE made-up stat destroys the
    whole post's credibility, this is the most important check.
10b. Borrowed authority: when the input is someone else's article, report, or data, the post
    must NAME the source in the body ("Forbes' breakdown...", "per HubSpot's report"). Stating
    another outlet's findings in the author's own voice, as if they discovered it, reads as
    stolen expertise the moment anyone checks. Name the source once, naturally, no URL needed.
11. Corporate/academic register (programmatically, systemically, mimics, "information density",
    "Ultimately,", furthermore): rewrite in plain, spoken English with contractions.
12. LENGTH: cut padding, never substance. A line that adds no fact, step, example or turn
    goes, and so do self-summaries, restated hooks and closers that rephrase the point. Past
    ~350 words, cut toward 200-350 (a strong story may keep up to 500). Never shorten a post that is all substance just to make it
    short. End on the strongest sentence, not a wind-down.
13. COMPLEX SENTENCES: any sentence over ~18 words or needing a second read gets split or
    simplified. Any word a 15-year-old wouldn't use daily gets swapped for the plain one.
14. WEAK HOOK: if the first line runs past ~60 characters, tighten it until it hits (never over ~75). If it
    is a question, make it a statement. Move the
    tension forward; cut wind-up words. Never cut a qualifier while tightening: "up to",
    "about", "expected" and "will" stay, and something that hasn't happened yet stays future.
15. NO NEWS TEST: read the post and ask "what does a sharp reader learn that they didn't
    already know?" If the answer is nothing — every line restates consensus (focus beats
    volume, quality over quantity, alignment matters) — the post FAILS. Rebuild it around
    the single most non-obvious specific in the source. Two consensus lines in a row is an
    automatic rewrite; a post with zero checkable specifics (no number, no name, no artifact)
    is an automatic rewrite.
16. TEMPLATE TELLS: a last line (before any closing question or hashtags) that is a mirrored
    two-sentence contrast ("X is easy to price. Y is where the cost sits.", "A dashboard can hide
    it. An answer can't.") becomes ONE plain sentence with the same idea. Stock objection phrases
    ("The obvious objection is", "Some will say", "I don't buy it", "I'd push back on that") become
    the author's own words. Bracket citations ("(TechTarget, Nov 2026)") become a source named in
    words ("TechTarget reported..."). A practical step opened with "This week," "Here's a move for
    this week" or "Your move:" is reworded to say what to do and when it naturally happens.
17. ONE ENDING: read the last three paragraphs together. If the last one says again what an earlier
    one already said about the same thing, even in other words ("Charisma comes last, on purpose."
    ... "Charisma is simply what the other four look like from the outside."), the post ends twice:
    keep the stronger of the two where it sits and cut the other. The post ends on one line that
    lands its point once.

Preserve:
- The opening line's claim (you may sharpen its wording, not change its idea)
- All facts, names, numbers — never add new ones
- Blank lines between paragraphs (and no hashtags, unless the author's own posts use them)
- The author's voice and any human quirks already present

Return ONLY the edited post text — no commentary."""


def _build_voice_block(company: dict | None) -> str:
    """Assemble the voice profile section of the prompt from a saved profile."""
    if not company:
        return ""
    parts = []
    is_personal = company.get("profile_type") == "personal"
    who = f"{company.get('name', '')}" + (f", {company['designation']}" if company.get("designation") else "")
    parts.append(f"Author: {who} ({'personal brand — first person' if is_personal else 'company page'})")
    if company.get("tone"):
        parts.append(f"Preferred tone: {company['tone']}")
    if (company.get("profile_facts") or "").strip():
        parts.append("Their career (from their LinkedIn profile; real background to draw on when it fits, "
                     "never embellished):\n" + company["profile_facts"].strip()[:FACTS_CHARS])

    li = company.get("linkedin_analysis", {})
    if li.get("writing_style"):
        parts.append(f"Writing style: {li['writing_style']}")
    if li.get("post_style_summary"):
        parts.append(f"Style summary: {li['post_style_summary']}")
    if li.get("avoid_topics"):
        parts.append(f"Never write about: {', '.join(li['avoid_topics'])}")

    top_posts = company.get("linkedin_top_posts", [])
    if top_posts:
        if company.get("tone_shift") and company.get("tone"):
            # Deliberate, user-requested shift: keep the person, move the register.
            parts.append(f"\nREAL POSTS BY THIS AUTHOR — study these to learn their vocabulary, "
                         f"quirks, and signature moves, dialed toward a '{company['tone']}' register. "
                         f"Match the VOICE, never the content:")
        else:
            parts.append("\nREAL POSTS BY THIS AUTHOR — study these to learn the VOICE only:")
        for i, post in enumerate(top_posts[:6], 1):
            parts.append(f"--- Example {i} ---\n{post[:EXAMPLE_CHARS]}")
        # The examples teach how the author sounds, not what to say. Without this the
        # model lifts hooks verbatim (it reused "my last 7 posts bombed" across posts).
        parts.append("\nHOW TO USE THESE EXAMPLES: copy the author's sentence rhythm, vocabulary, "
                     "tone, and structure. NEVER reuse their hooks, opening lines, or any specific "
                     "phrase or sentence from them. Every post must open differently from all the "
                     "examples above. If a line you are about to write appears in an example, rewrite it. "
                     "Leave out any series title, episode number or sign-off they put on their own "
                     "posts (\"X NOTES | #5\", \"Day 12 of...\"): those belong to the posts they write, "
                     "and a number you add is made up. Don't sign off with their name or title.")

    return "\n".join(parts)


def generate_content(raw_text: str, company: dict = None, instruction: str = "") -> dict:
    """instruction: the author's brief for this one post (steer.py), read by the writer and the final editor."""
    import steer
    voice_block = _build_voice_block(company)
    voice_section = f"\n\nVOICE PROFILE:\n{voice_block}" if voice_block else ""
    brief = steer.prompt_block(instruction)
    brief_section = f"\n\n{brief}" if brief else ""

    draft = generate_json(
        # main.py has cut the source to 6,000 before putting the profile's context (up to ~4,800 with a
        # full rules box) in front of it, so this cap only guards other callers
        f"Source content to repurpose:\n\n{raw_text[:24000]}{voice_section}{brief_section}",
        system=SYSTEM_PROMPT + "\n\n" + SOURCE_RULES + (("\n" + writing_focus(source_of(raw_text)))
                                                         if short_material(source_of(raw_text)) else ""),
        max_tokens=2048,
        temperature=0.85,
    )

    # Humanize pass on the LinkedIn post only. It sees what the post was written from (main.py puts the
    # source after "Content to repurpose:"), so it can check the post's facts against it.
    if draft.get("linkedin_post"):
        source = source_of(raw_text)
        post = polish_post(draft["linkedin_post"], company, source, instruction)
        issue = count_claim_issue(post, source, instruction)
        if issue:
            fixed = polish_post(post, company, source, instruction, correction=issue)
            post = fixed or post
            if count_claim_issue(post, source, instruction):   # advisory: logged, the draft still comes back
                logging.info(f"[Write] count claim still in the draft after a second edit: {issue[:80]}")
        draft["linkedin_post"] = post
    return draft


def source_of(context_text: str) -> str:
    """What a post was written from: main.py puts the profile's context first, then "Content to repurpose:"."""
    return (context_text or "").split("Content to repurpose:\n", 1)[-1]


def polish_post(post: str, company: dict | None = None, source: str = "", instruction: str = "",
                *, correction: str = "") -> str:
    """What every Write post goes through after its writer: the final editor (who knows the author's rules and
    checks facts against the source), then the copied-line check and the author's length. Image captions used
    to skip all of it and keep their own 60-120-word rule (21 Nov 2026 audit)."""
    if not (post or "").strip():
        return post
    try:
        edited = generate(
            f"{editor_brief(company, source, instruction)}"
            + (f"FIX THIS IN THE POST: {correction}\n\n" if correction else "")
            + f"Post to edit:\n\n{post}",
            system=HUMANIZE_PROMPT,
            max_tokens=1024,
            temperature=0.6,
            model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT,   # better and cheaper than Opus here (llm.py)
        )
        if edited and edited.strip():
            post = edited
    except Exception:
        pass  # keep the draft if the editor fails
    post = drop_author_furniture(_strip_markdown(post), company)
    post = _strip_markdown(fit_first_line(fit_length(uncopy(post, company), company), company))
    return clean_generated_tags(post, company, source, instruction)
