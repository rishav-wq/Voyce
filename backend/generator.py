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
  doable now, not for those words: say plainly what to do. Never "Here's a move for this week" or "Your move:".
- The closing instruction "Before your next...", "Before you...", "The next time you...": it ended 58 of 102 drafts
  across nine different people. Never end on one. End on the last real detail, the author's view, or what they did.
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


def _example_text(post) -> str:
    text = post.get("text") if isinstance(post, dict) else post
    return text.strip() if isinstance(text, str) else ""


def voice_examples(company: dict | None) -> list[str]:
    """Only post text belongs in a writing sample. Ignore imported metadata."""
    posts = (company or {}).get("linkedin_top_posts") or []
    given = [text for post in posts if (text := _example_text(post))] if isinstance(posts, (list, tuple)) else []
    # Their own posts that people liked most come first (post_results.best_posts, 28 Dec 2026), then the ones pasted
    # at set-up. The callers read the first six.
    best = [text for post in (company or {}).get("best_posts") or [] if (text := _example_text(post))]
    if not best:
        return given
    start = lambda t: re.sub(r"\W+", " ", t.lower()).strip()[:60]
    have = {start(t) for t in best}
    return best + [t for t in given if start(t) not in have]


def voice_guidance(company: dict | None) -> str:
    """Give writer and editor the same style cues without passing more examples."""
    if not company:
        return ""
    cues = []
    if company.get("profile_type") == "company":
        cues.append("Use the organisation's voice. Lead with a concrete distinction the audience needs "
                    "to make. Keep recommendations separate from actual company policy.")
    elif company.get("profile_type") == "personal":
        cues.append("Lead with what actually happened or a detail the author supplied, in their own register. "
                    "Preserve who acted. A team action is not automatically an individual one.")
    if company.get("tone_shift") and company.get("tone"):
        cues.append("Honour the requested tone change over the examples' register.")
    # Count each distinct sample once. A long article should not outweigh several posts.
    from caption_learning import guidance
    learned = guidance(company)
    if learned:
        cues.append(learned)
    samples = list(dict.fromkeys(voice_examples(company)[:6]))
    lines = [_lines(text) for text in samples]
    lines = [post for post in lines if post and len(" ".join(post).split()) >= 10]
    if len(lines) >= 3:
        def recurring(predicate):
            return 3 * sum(bool(predicate(post)) for post in lines) >= 2 * len(lines)

        if not learned and recurring(lambda p: len(" ".join(p).split()) <= 60):
            from statistics import median
            typical = int(median(len(" ".join(p).split()) for p in lines))
            cues.append(f"The author's short posts typically use {typical} words. For sparse material, aim near "
                        "that length. Give one concrete detail and one useful implication. Avoid expanding "
                        "a single fact into a checklist or repeating the hook. Keep necessary context and uncertainty.")
        if recurring(lambda p: len(p[0].split()) <= 8):
            cues.append("Prefer a brief opening in the author's natural phrasing.")
        elif _author_opens_long(company):
            cues.append("Keep a clear longer opening when it fits. The usual first-line cap is optional.")
        if recurring(lambda p: sum(bool(re.match(r"^(?:[-•→]|\d+[.)])\s+", s)) for s in p) >= 2):
            cues.append("For practical steps, favour a compact list in the author's usual format.")
        if not learned and recurring(lambda p: p[-1].endswith("?")):
            cues.append("A concrete question addressed to the reader is a natural ending when relevant.")
        if recurring(lambda p: sum(len(s.split()) for s in p) <= 9 * len(p)):
            cues.append("Keep the author's short, conversational sentences, grouped into short paragraphs. "
                        "Avoid forced transitions.")
    if not cues:
        return ""
    return ("VOICE CUES (explicit writing instructions take priority, never add facts to match a style):\n"
            + "\n".join(cues))


def past_post_gist(post, part: int = 350) -> str:
    """A past post's opening and its ending, for the "don't repeat these" lists: its hook and where it
    lands. The first 300 characters alone missed the argument, so an idea restated an old post as new
    (Raj's 37signals post came back as "cloud vs no cloud is the wrong debate", 8 Nov 2026)."""
    text = " ".join(_example_text(post).split())
    return text if len(text) <= 2 * part + 20 else f"{text[:part]} … {text[-part:]}"


def uses_hashtags(company: dict | None) -> bool:
    return any(re.search(r"(^|\s)#[A-Za-z]\w", p) for p in voice_examples(company))


def _lines(post) -> list[str]:
    return [ln.strip() for ln in str(post or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def signature_lines(company: dict | None) -> list[str]:
    """Each example post's first line and last two lines: where an author's memorable phrases sit (their hook,
    their closing line). The writer echoed them even when told not to ("the business you've become")."""
    out = []
    for post in voice_examples(company)[:5]:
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
A snapshot cannot establish that something never happened. A forecast is not a result.
Separate facts from advice. Preserve who did what. Do not infer a missing event from a missing
field, or a lack of urgency from a missing deadline. Do not fill in other fields, participants or
alternatives just because they are typical. Mark any proposed example clearly as hypothetical.
Test each claim of impossibility against the source. Narrow it to the one thing the reader cannot
know. Other comparisons and actions may still be possible. Check the hook against the body. Say exactly what the numbers cannot establish (for example,
unique customers), never that arithmetic itself is impossible. Keep suggested measurements
distinct from the team's stated protocol. First-person thoughts, reactions, reasons, conversations
and before/after observations need direct support too. Never invent one to make a story vivid.
Do not promise follow-up, publication, or a change of policy unless explicitly supplied.
A named metric need not be the first or only metric. Do not assert exclusivity, or narrate how carefully
you are avoiding claims. Explain what the reader can check instead."""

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
    if re.search(r"\b(?:would|will) (?:fix|solve) (?:this|it|the problem) for good\b", post, re.I):
        return ("Remove the guarantee. Frame the proposed fix as advice and explain what still needs "
                "checking before records can be matched.")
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


def missing_detail_issue(post: str, source: str, instruction: str = "") -> str:
    """Advisory for sparse notes about an omission. Never block on a lexical match."""
    source = _plain(source)
    if not short_material(source) or not re.search(
            r"\b(?:omitted|missing|left out|without|not included|didn't include|was absent)\b", source, re.I):
        return ""
    supplied = set(_words(source + " " + _plain(instruction)))
    missing = re.findall(
        r"\b(?:omitted|missing|left out|without)\s+(?:the\s+)?([a-z-]+(?:[ \t]+[a-z-]+){0,3})",
        source, re.I)
    concerns = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", _plain(post)):
        if sentence.endswith("?") or re.search(
                r"\b(?:if|imagine|suppose|say|example|hypothetical|could|should|might|would|may|suggest)\b",
                sentence, re.I):
            continue
        # Check assertions of presence or an actual disposition, not advice on how to fill a gap.
        match = re.search(
            r"\b(?:the|its|our)\s+([a-z-]+(?:\s+[a-z-]+){0,3}?)\s+"
            r"(?:is|was|were|are)\s+(?:already\s+|right\s+)?(?:there|included|present|listed|provided|shown|on (?:the )?(?:page|record|form))\b"
            r"|\b(?:stays?|remains?|sits?|went|goes)\s+(?:in|into|on)\s+(?:the|our)\s+"
            r"(file|queue|calendar|inbox|register|tracker|spreadsheet|system)\b", sentence, re.I)
        if match:
            field = set(_words(match.group(1) or match.group(2)))
            if not field.issubset(supplied) or any(field.issubset(_words(item)) for item in missing):
                concerns.append(match.group(0))
        channel = re.search(r"\b(?:in|on) (?:our|my) (?:inbox|calendar|spreadsheet|tracker)\b", sentence, re.I)
        if channel and channel.group().lower().split()[-1] not in supplied:
            concerns.append(channel.group())
    if not concerns:
        return ""
    return ("Check these details against the supplied facts: " + ", ".join(dict.fromkeys(concerns))[:220]
            + ". If absent, delete each whole claim AND any later sentence that depends on it. "
            "Do not disguise it with a synonym or pronoun. For any advice that depends on "
            "information not supplied, explicitly introduce the condition with 'if'.")


def narrative_focus(material: str, company: dict | None, instruction: str = "", post_type: str = "") -> str:
    """A source-backed incident can carry the post. Leave deliberate formats alone."""
    text = _plain(material).strip()
    if not company or not short_material(text) or company.get("_thanks"):
        return ""
    if post_type and post_type not in ("lesson_learned", "personal_story", "behind_the_scenes", "story", "case_study"):
        return ""
    if _RECORD_ROW.search(text) or re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s", text):
        return ""
    brief = _plain(instruction) + "\n" + _plain(company.get("knowledge")) + "\n" + text
    if re.search(r"\b(?:checklist|list|numbered|bullets?|steps|how[- ]to|format|template|"
                 r"end with|finish with|close with|closing question|each item)\b|✔|☑", brief, re.I):
        return ""
    if not re.search(r"\b(?:I|we)\s+(?:asked|received|changed|signed|reviewed|shipped|started|stopped|called|replaced|"
                     r"missed|opened|closed|sent|left|took|got|met|lost|saw|wrote|made|found|"
                     r"gave|ran|told|bought|spoke|built|had)\b", text, re.I):
        return ""
    if company.get("goal") == "network":
        return ("Use the documented incident to frame a specific dilemma. Keep it unresolved if necessary. "
                "Close on one question about how the reader would decide, unless instructed otherwise.")
    if company.get("profile_type") == "personal":
        return ("Structure for this incident, subject to the author's instructions: tell one short story in "
                "connected paragraphs. Start inside the documented event. Let the next real action or missing "
                "detail change what the reader understands. Stay with that moment and one practical implication. "
                "No numbered advice, list or second example. An unresolved ending can stay unresolved. "
                "Leave out imagined reasons or motives. Only ask a question if it follows naturally "
                "from this moment.")
    if company.get("profile_type") == "company":
        return ("Structure for this case, subject to the author's instructions: use a decision brief. "
                "State the decision the facts support and what must remain open. Show one concrete way a "
                "reader could record or act on that distinction. Keep advice separate from company actions. "
                "End on the deciding condition in a statement. No closing question or generic "
                "checklist. Use conditional language for advice and skip meta-commentary about company policy.")
    return ""


def writing_focus(material: str, post_type: str = "") -> str:
    """Guidance from the author's OWN material only (the day's note, or what they typed on Write), never from news or
    a pasted article: "verify the comparison" and "keep the unknown explicit" landed last in nearly every news post
    and pushed them all to the same ending (15 Dec 2026 audit, W4). For brief source notes, avoid expanding the same
    observation into multiple explanations just to meet a length target."""
    source = _plain(material).strip()
    if not source:
        return ""
    focus = []
    if short_material(source):
        focus.append("Short note. Build the post from its own detail and the reader's situation; never pad it with an "
                     "invented scene, quote, number or outcome. Open on the decision or consequence in fresh words, "
                     "not the note pasted as the hook. Keep scene details literal, including the timing of any response. "
                     "Unless the author requests otherwise, use the note itself as the example. No additional "
                     "hypothetical dates, numbers, imagined preferences or alternative scenarios. Keep each "
                     "explanation once. Stop at one implication or the requested question. No minimum length.")
        if len(_RECORD_ROW.findall(source)) >= 2:
            focus.append("Preserve the named record, explicit year, labels and values in digits together. Unless the "
                         "author selects a subset, include every supplied row once. If showing a list, leave its "
                         "figures out of the hook and surrounding prose. Do not change the units or infer "
                         "a sequence. Keep any proposed remedy conditional. Do not invent a current "
                         "reporting practice or claim a matching field guarantees a reliable join. "
                         "Use one explanation of the limitation, then show how a reader could check it.")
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


def author_facts(company: dict | None) -> str:
    """The author's real background for the final editor (27 Dec 2026 audit: told to delete whatever the source doesn't
    say, it had never been shown their career, so true lines about them were cut). Shorter than the writer's copy."""
    company = company or {}
    analysis = company.get("analysis") if isinstance(company.get("analysis"), dict) else {}
    parts = [f"{company.get('name', '')}, {company['designation']}" if company.get("designation") else "",
             str(analysis.get("description") or "")[:600],
             "Career: " + str(company["profile_facts"]).strip()[:4000] if str(company.get("profile_facts") or "").strip() else "",
             "Facts they gave: " + str(company["knowledge"]).strip()[:4000] if str(company.get("knowledge") or "").strip() else "",
             "Their site: " + str(company["website_content"])[:1500]
             if company.get("website_content") and company.get("website_type") != "external" else ""]
    return "\n".join(p for p in parts if p.strip())


def editor_brief(company: dict | None, source: str = "", instruction: str = "",
                 *, focus: str | None = None) -> str:
    """What the final editor needs to know. It used to see the draft alone, so its checklist beat the
    author's rules, "no hashtags unless the author's own posts use them" always stripped them (it had never
    seen the posts), and "cut any number that isn't from the source" couldn't work (it had never seen the
    source either: a figure Claude knew from memory went out unchecked)."""
    import steer
    rules = author_rules(company)
    out = [SOURCE_RULES, EVIDENCE_EDIT] if (source or "").strip() else []
    cues = voice_guidance(company)
    if cues:
        out.append(cues)
    use_defaults = focus is None
    if use_defaults:
        focus = "\n".join(filter(None, (writing_focus(source) if short_material(source) else "",
                                         narrative_focus(source, company, instruction))))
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
                   "\n\nCut external figures, studies and dates absent from the supplied material and facts. "
                   "An attribution in the draft alone is not evidence. Preserve documented first-party details. "
                   "Before editing, silently map each factual clause of the draft to words in the original or in "
                   "what is known about the author. "
                   "Delete unmatched details even if normal for the industry. A missing field tells you nothing "
                   "about the other fields. Check both the hook and the final sentence against the body. "
                   "If the source establishes a comparison on one dimension, never imply in the advice "
                   "that another missing detail prevents that comparison. A difference in what labels mean "
                   "does not establish a difference in the underlying values. "
                   "Remove invented "
                   "memories, policies, dates and outcomes, including any introduced by the opening line.")
        known = author_facts(company)
        if known:
            out.append("KNOWN ABOUT THE AUTHOR (true, from their own profile, site and posts. Keep what the draft uses "
                       "from here. Never add more of it, and never call it the original material):\n" + known)
    if use_defaults and ending_guidance(company):
        out.append("Final check, subject to the explicit author brief. " + ending_guidance(company))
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
    examples = voice_examples(company)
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
        if out and not _trim_safe(post, out):
            out = ""
        if out and cap * 0.6 <= post_words(out) <= cap * 1.04:
            return out
        # A trim that cut two words used to count as done (28 Nov 2026 audit: 242-251 against a 220 cap).
        # One more pass with the exact number to cut; the shorter honest result wins.
        base = out if out and cap * 0.6 <= post_words(out) < n else post
        m = post_words(base)
        out2 = generate(f"Limit: {cap} words. The post has {m}: cut at least {m - cap} words." + chr(10) * 2 + "Post:" + chr(10) * 2 + base,
                        system=_TRIM_PROMPT, max_tokens=1024, temperature=0.3, model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT)
        out2 = (out2 or "").strip()
        if out2 and cap * 0.6 <= post_words(out2) < m and _trim_safe(base, out2):
            return out2
        return base
    except Exception:
        return post


# The first line (6 Dec 2026, linkedin-audit-2026-12-06): the prompt asks for under 60 characters, but drafts still
# opened with 150+ (Vimal 163 under the old ~90 rule, Sujata 158 under the new one). Under 40 characters does best
# (2.61% engagement vs 2.23% at 81-120, AuthoredUp 323k posts, Nov 2026). One pass rewrites only the opening when line 1
# runs past FIRST_LINE_MAX; whatever no longer fits moves to line 2, so no fact is lost. An author whose own posts open
# long keeps their habit: voice outranks the rule.
FIRST_LINE_MAX = 75
_HOOK_PROMPT = """You tighten the first line of a LinkedIn post. Aim for a short, self-contained first sentence. Rewrite ONLY the opening: line 1 becomes one short sentence under 60 characters
(never over 75) in the author's own words and voice, first person if the original was. Whatever detail no longer fits
goes into line 2 as its own sentence, so nothing is lost. Keep every fact exactly as given: never add a fact, number,
name or claim. Preserve negations, units, limits and uncertainty. Never turn it into a question. No em dashes. Leave everything after the opening exactly as it is.
Return ONLY the whole post."""


def _first_line(post: str) -> str:
    return next((ln.strip() for ln in (post or "").split("\n") if ln.strip()), "")


def _author_opens_long(company: dict | None) -> bool:
    firsts = [len(_first_line(p)) for p in dict.fromkeys(voice_examples(company)[:6])]
    firsts = sorted(f for f in firsts if f)
    return len(firsts) >= 3 and firsts[len(firsts) // 2] > 90


_HOOK_FIGURE = re.compile(
    r"(?i)(?:[-+\u2212]\s*)?(?:(?:[$\u20b9\u00a3\u20ac]|\b(?:inr|usd|rs\.?))\s*)?\d+(?:[.,]\d+)*"
    r"(?:\s*(?:%|percent\b|[xX]\b|\u00d7|[KMBL]\b|cr\b|crores?\b|lakhs?\b|million\b|billion\b))?"
)


# Late edits only change presentation. Prefer the previous text on a detectable
# change in meaning. The drafting/editor passes can still correct source errors.
_CLAIM_MARKERS = tuple(re.compile(pattern, re.I) for pattern in (
    r"\b(?:no|not|never|none|without|neither|cannot)\b|n['’]t\b",
    r"\b(?:plan(?:s|ned|ning)?|intend(?:s|ed)?|aim(?:s|ed)?|propos(?:e|ed|al))\b",
    r"\b(?:could|may|might|possibly|possible|potentially|perhaps)\b",
    r"\b(?:forecast\w*|expect\w*|estimate[ds]?|projected|predicted)\b",
    r"\b(?:will|would|pending|upcoming)\b|['’]ll\b",
))
_TIME_REFERENCE = re.compile(
    r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|yesterday|tomorrow|yet|"
    r"(?:last|this|next) (?:week|month|quarter|year)|"
    r"january|february|march|april|may|june|july|august|september|october|november|december)\b"
)
_BOUND = re.compile(
    r"(?i)(?:\b(?:up to|at most|at least|(?:no )?(?:less|more|fewer) than|over|under|"
    r"about|around|approximately|nearly|almost|roughly)|[~<>≤≥])\s*$"
)
_UNIT = re.compile(
    r"(?i)\s*(?:seconds?|minutes?|hours?|days?|weeks?|months?|quarters?|years?|"
    r"teams?|people|users?|customers?|accounts?|tickets?|requests?|records?|percentage points?)\b"
)


def _expand(text: str) -> str:
    """"won't" and "will not" are the same claim."""
    text = str(text or "").replace("\u2019", "'")
    text = re.sub(r"(?i)\bwon't\b", "will not", text)
    text = re.sub(r"(?i)\bcan't\b|\bcan not\b", "cannot", text)
    text = re.sub(r"(?i)n't\b", " not", text)
    return re.sub(r"(?i)'ll\b", " will", text)


def _claim_signature(text: str) -> tuple:
    text = _expand(text)
    figures = []
    for match in _HOOK_FIGURE.finditer(text):
        bound = _BOUND.search(text, max(0, match.start() - 24), match.start())
        unit = _UNIT.match(text, match.end())
        figures.append((bound.group().strip().lower() if bound else "", match.group(),
                        unit.group().strip().lower() if unit else ""))
    dates = _TIME_REFERENCE.findall(text.casefold())
    return figures, dates, tuple(len(marker.findall(text)) for marker in _CLAIM_MARKERS)


def _claims_preserved(original: str, edited: str) -> bool:
    return _claim_signature(original) == _claim_signature(edited)


def _claim_flipped(original: str, edited: str, reach: int) -> bool:
    """A small word change that turns a claim round: a "not", "may" or "plan" taken out of a sentence that stays, or
    one put in. A sentence that left whole is no flip. reach: the longest change, in words, that counts as small."""
    from difflib import SequenceMatcher
    def cut(text):
        return re.findall(r"[^\W_]+(?:[.,'][^\W_]+)*|[.!?\n]+", _expand(text).casefold())
    def markers(tokens):
        return [len(m.findall(" ".join(tokens))) for m in _CLAIM_MARKERS]
    a, b = cut(original), cut(edited)
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        gone, new = markers(a[i1:i2]), markers(b[j1:j2])
        if any(n > g for g, n in zip(gone, new)):
            return True
        if gone != new and i2 - i1 <= reach and not any(t[0] in ".!?\n" for t in a[i1:i2]):
            return True
    return False


def _trim_safe(original: str, trimmed: str) -> bool:
    """A trim may leave facts out. What it keeps must stand as it was: every figure (with its bound and unit) and
    every day or month comes from the original, and no claim is turned round."""
    old, new = _claim_signature(original), _claim_signature(trimmed)
    return (set(new[0]) <= set(old[0]) and set(new[1]) <= set(old[1])
            and not _claim_flipped(original, trimmed, 5))


def _reword_safe(original: str, reworded: str) -> bool:
    """Fresh words for the same facts: the figures, dates, plans and forecasts match, and no "not" was dropped."""
    old, new = _claim_signature(original), _claim_signature(reworded)
    return (old[0] == new[0] and old[1] == new[1] and old[2][1] == new[2][1] and old[2][3] == new[2][3]
            and not _claim_flipped(original, reworded, 2))


def _opening_only(original: str, edited: str) -> bool:
    """A hook edit may spill onto line two. Preserve the body and the opening's figures."""
    lead, _, tail = original.strip().partition("\n")
    body = tail.strip()
    if body:
        if not edited.endswith("\n" + body):
            return False
        edited = edited[:-len(body)].strip()
    return bool(edited) and _claims_preserved(lead, edited)


def fit_first_line(post: str, company: dict | None) -> str:
    """One pass when line 1 runs past FIRST_LINE_MAX characters; the post comes back unchanged otherwise or on doubt."""
    first = _first_line(post)
    if len(first) <= FIRST_LINE_MAX or _author_opens_long(company) or "?" in first:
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
        if fixed and len(fixed.strip()) > len(post) * 0.6 and _reword_safe(post, fixed):
            return fixed.strip()
        return post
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
    keys = _furniture_keys(voice_examples(company))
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

_HOOK_STYLE_HINTS = {
    "story_moment":    "opening on a specific moment the author lived",
    "own_result":      "leading with the author's own or a client's result, with a number and a time (only a real one)",
    "how_to":          "promising how to solve one problem, or N ways to do it",
    "belief_shift":    "saying what the author used to believe and what changed",
    "framework":       "naming the author's own framework or method",
    "specific_number": "leading with a striking, specific number or percentage",
    "named_event":     "reacting to a named company, report, or event",
    "counterintuitive": "stating a counterintuitive truth that sounds wrong until explained",
    "confession":      "opening with an honest confession or a mistake",
    "myth_buster":     "challenging a belief most people in the field hold",
    "unexpected_comparison": "drawing an unexpected comparison ('X is like Y') that reframes the topic",
}


def opening_guidance(allowed_hooks=None):
    """Use the author's preferred approach where the current material supports it."""
    choices = [_HOOK_STYLE_HINTS[k] for k in (allowed_hooks or []) if isinstance(k, str) and k in _HOOK_STYLE_HINTS]
    if choices:
        return ("Preferred opening styles, subject to the supplied evidence: " + " or ".join(choices)
                + ". If none fits, lead with a supported decision or consequence. Never invent a scene, "
                  "result, time period or belief to fit a style.")
    # Ranked by the 23 Nov 2026 hook research (134,522 posts scored against the same author's other posts).
    return ("Pick the first of these the material really supports. 1. A documented moment the author lived, opened on "
            "the action that exposed the problem. 2. A result with its number and time, the author's own or a "
            "client's. 3. A plain claim a reader could check or disagree with. 4. A belief the author changed. "
            "5. A contrarian line the next lines prove. Skip setup and invented dialogue. Keep a number's scope and "
            "attribution, and never lead with someone else's statistic: say what it means first. "
            "Do not open on a question (openings that ask do worst) or on \"How to\", unless the author asked for one "
            "or it is a question a customer really asked.")


def ending_guidance(company=None, post_type=""):
    """Choose a useful ending for this post, with explicit briefs taking priority."""
    company = company or {}
    if company.get("_thanks") or company.get("_story"):
        return ""
    if post_type == "open_question" or company.get("goal") == "network":
        return ("For a discussion, end with one specific question about a real decision the reader has faced. "
                "Ask it briefly without retelling the example or inventing a forced choice. The final sentence must be that question, ending "
                "in a question mark. Replace any trailing advice with it. No second ask.")
    if company.get("goal") == "leads":
        return ("Where it fits, include one step a potential buyer can take to assess their situation, inside the post "
                "rather than as its last line. "
                "Keep any invitation limited to an offer the author explicitly supplied.")
    return ("Let the last useful detail close the post. For a lesson, give the reader one action or decision. "
            "For an unresolved story, stop at what is known. Omit a question unless the author requests "
            "discussion. No request for agreement or a keyword comment.")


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

OPENING LINE:
- Choose an opening that holds up alone and gives this audience a reason to read on. Keep it concise
  unless the author prefers longer openings. Keep company announcements in the team's voice.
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
  exact claim is in the source or supplied profile facts. Voice examples are style only. Present-tense claims about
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
- Use the supplied material for factual claims. Do not cite outside studies from memory.
- Keep every fact exactly as strong as the source has it, in the hook too. "Up to 70%" never
  becomes "70%"; "expected to", "will" or "from November 9" never becomes "just did". A
  shorter hook that changes what the fact says is a false hook.
- Drop unsupported claims entirely. Removing a percentage does not prove a majority or a trend.
- NEVER invent how a platform or algorithm works: no made-up thresholds, mechanisms, or rules
  ("posts liked in under 3 seconds count as low-value", "the algorithm flags X after Y seconds").
  If a specific mechanism isn't in the source, state the idea generally or leave it out. A
  confident invented mechanic is the fastest way to get publicly corrected and lose all trust.

WRITING CRAFT:
- Follow the author's phrasing and sentence lengths. Without samples, vary the rhythm naturally.
- PLAIN ENGLISH, never a whitepaper. Write the way a smart person actually talks, not the way a
  research paper reads. Match the register the author asked for and keep necessary technical terms.
- Prefer plain words. Preserve the author's cadence and precise terms their audience uses.
  Use the voice cues over general style defaults when they differ.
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
- LENGTH: the author's requested length and format come first. Otherwise aim for 200-350 words and
  let the material set it: posts of 200-400 words do best and posts under 100 do worst (702k posts,
  Nov 2026). Reach the length with the material's own detail and the reader's situation, never with
  an invented scene, quote, number or outcome. A note of a sentence or two has no minimum: stop when
  the reader has the evidence and one useful implication. Cut repeated explanations and extra examples.
- SAVE-WORTHY: build the post so a reader thinks "I need this later" — a usable framework, a
  concrete example, a clear before→after, or a checklist when the content really is one.
  That reader keeps reading (dwell) and comes back.
- Make the lesson usable without requiring a click. Respect the author's requested ending.
  Avoid generic requests for likes, follows, comments or reposts. Use hashtags only when requested
  or consistent with the author's own posts.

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


HUMANIZE_PROMPT = """You are the final editor before publishing.
Read the opening alone. Make it accurate without a correction further down. Follow with a detail
that earns the next paragraph. Cut restatements, including lists that repeat the prose. Each
paragraph should add evidence, explain a consequence or help the reader make a decision. For a
short note, keep one useful implication or discussion question without inventing a memory or result.
Remove invented reflections such as "what stays with me" unless the author actually expressed them.
Show a recommendation through a conditional verb. Cut disclaimers about the writing process,
hypothetical status or company policy when the wording already makes that distinction clear.
Keep the ending the author asked for. If a question fits, ask about a concrete choice the reader
faces, without also adding a second task or a request for agreement.
Remove every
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
   "Let that sink in", "What do you think?"): cut these. Preserve a requested discussion question.
   Make it specific and answerable from the reader's own experience.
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
11. Replace empty corporate phrasing with precise language. Respect the author's register and
    use contractions only if natural in their voice.
12. LENGTH: cut padding, never substance. A line that adds no fact, step, example or turn
    goes, and so do self-summaries, restated hooks and closers that rephrase the point. Past
    ~350 words, cut toward 200-350 (a strong story may keep up to 500). Never shorten a post that is all substance just to make it
    short. End on the strongest sentence, not a wind-down.
13. COMPLEX SENTENCES: simplify sentences needing a second read. Preserve deliberate cadence,
    the author's working vocabulary and terms their readers use.
14. WEAK HOOK: unless the voice cues favour longer openings, aim for under 60 characters (max 75). If it
    is a generic rhetorical question, lead with the actual decision instead. Preserve a requested
    question or an actual customer question. Move the tension forward and cut wind-up words. Never cut a qualifier while tightening: "up to",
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

    cues = voice_guidance(company)
    if cues:
        parts.append(cues)
    top_posts = voice_examples(company)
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
    guidance = "\n".join((opening_guidance((company or {}).get("allowed_hooks")), ending_guidance(company)))
    voice_block = (voice_block + "\nDefaults unless the author specifies otherwise. " + guidance).strip()
    source = source_of(raw_text)
    structure = narrative_focus(source, company, instruction)
    if structure:
        voice_block = (voice_block + "\n" + structure).strip()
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
        post = polish_post(draft["linkedin_post"], company, source, instruction)
        issue = count_claim_issue(post, source, instruction) or missing_detail_issue(post, source, instruction)
        if issue:
            fixed = polish_post(post, company, source, instruction, correction=issue)
            post = fixed or post
            if count_claim_issue(post, source, instruction) or missing_detail_issue(post, source, instruction):
                logging.info("[Write] A source concern remains after a second edit.")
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
