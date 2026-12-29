import logging
import caption_learning
import os
import re
from datetime import datetime, date, timedelta
from dotenv import load_dotenv

from llm import generate as llm_generate
from generator import (opening_guidance, ending_guidance, voice_examples, voice_guidance, narrative_focus, count_claim_issue, missing_detail_issue, writing_focus, SOURCE_RULES, _plain,
                       clean_generated_tags, FACTS_CHARS, HUMANIZE_PROMPT, _strip_markdown,
                       drop_author_furniture, author_rules, editor_brief,
                       RULES_NOTE, EXAMPLE_CHARS, KNOWLEDGE_CHARS, SAMENESS_RULES, uncopy, fit_length, fit_first_line)
from llm import CLAUDE_EDIT_MODEL, CLAUDE_EDIT_EFFORT
import analytics
import notes as notes_mod
from search import search_industry_news, format_news_context, enrich_lead
import linkedin as li
import auth as auth_module
import hook_card
import db
import notify

load_dotenv()
logger = logging.getLogger(__name__)

# ── Post type pools (picked pseudo-randomly per company per day) ──────────────
COMPANY_ROTATION = {
    0: "trend_commentary",
    1: "expert_insight",
    2: "how_to_playbook",
    3: "product_spotlight",
    4: "industry_stat",
    5: "case_study",
    6: "expert_insight",
    7: "myth_vs_reality",
    8: "teardown",
    9: "prediction",
}

PERSONAL_ROTATION = {
    0: "trend_reaction",
    1: "hot_take",
    2: "lesson_learned",
    3: "expert_insight_p",
    4: "stat_reaction",
    5: "personal_story",
    6: "how_to",
    7: "listicle",
    8: "teardown",
    9: "prediction",
    10: "open_question",
}

# What the author wants from posting (profile.goal, 26 Nov 2026): the type mix leans the way the research says
# each goal is reached, and the writer is told how a post should end. "" keeps the balanced rotations above.
GOAL_ROTATIONS = {
    "leads": {
        "personal": ("lesson_learned", "how_to", "personal_story", "expert_insight_p", "lesson_learned", "hot_take",
                     "personal_story", "listicle", "stat_reaction", "trend_reaction"),
        "company":  ("case_study", "how_to_playbook", "expert_insight", "case_study", "product_spotlight", "industry_stat",
                     "myth_vs_reality", "trend_commentary", "case_study", "teardown"),
    },
    "authority": {
        "personal": ("how_to", "expert_insight_p", "listicle", "teardown", "hot_take", "stat_reaction", "lesson_learned",
                     "prediction", "trend_reaction", "personal_story"),
        "company":  ("expert_insight", "how_to_playbook", "industry_stat", "teardown", "myth_vs_reality", "prediction",
                     "trend_commentary", "case_study", "expert_insight", "product_spotlight"),
    },
    "network": {
        "personal": ("personal_story", "hot_take", "open_question", "lesson_learned", "trend_reaction", "hot_take",
                     "personal_story", "expert_insight_p", "open_question", "how_to"),
        "company":  ("trend_commentary", "myth_vs_reality", "expert_insight", "case_study", "prediction", "trend_commentary",
                     "how_to_playbook", "industry_stat", "case_study", "teardown"),
    },
}
GOAL_LABELS = {"leads": "Clients and enquiries", "authority": "To be known for my field", "network": "Conversations and connections"}
GOAL_BRIEFS = {
    "leads": ("clients and enquiries. A reader with this problem should finish the post thinking \"this person has done "
              "this before\" and want to talk, without ever being asked to. Show the work: what was done, for whom (no "
              "names unless the author gave them), what changed. End on what the reader could do next about this in "
              "their own business, as one specific step, never a pitch or a 'DM me'."),
    "authority": ("to be known for this field. Each post teaches or shows one thing the reader can repeat, with the "
                  "author's own method or evidence behind it, so it is worth saving. End on the sharpest claim or the "
                  "lesson said so someone could repeat it."),
    "network": ("conversation. Write the kind of post people reply to: a real moment, a clear opinion, something "
                "the reader has lived too. End on a specific question only someone in this field could answer from "
                "their own experience, never a generic 'Agree?', 'Thoughts?' or 'What do you think?'."),
}


def rotation_for(company: dict) -> dict:
    """The type rotation for this profile: the goal's, when one is set, else the balanced default."""
    kind = "personal" if company.get("profile_type") == "personal" else "company"
    goal = GOAL_ROTATIONS.get(company.get("goal") or "")
    if goal:
        return dict(enumerate(goal[kind]))
    return PERSONAL_ROTATION if kind == "personal" else COMPANY_ROTATION


def goal_block(company: dict) -> str:
    """Who the posts are for and what the author wants from them, for every writer (empty when neither is set)."""
    lines = []
    audience = " ".join(str(company.get("audience") or "").split())[:200]
    if audience:
        lines.append(f"WHO THESE POSTS ARE FOR: {audience}. Write for them: their situations, their words, what they "
                     "would recognise from their own week.")
    brief = GOAL_BRIEFS.get(company.get("goal") or "")
    if brief:
        lines.append("WHAT THE AUTHOR WANTS FROM POSTING: " + brief)
    return "\n".join(lines)


POST_TYPE_LABELS = {
    # Company
    "trend_commentary":  "Trend Commentary",
    "expert_insight":    "Expert Insight",
    "product_spotlight": "Product Spotlight",
    "industry_stat":     "Industry Stat",
    "case_study":        "Case Study / Story",
    "how_to_playbook":   "Playbook / How-To",
    "myth_vs_reality":   "Myth vs Reality",
    # Personal
    "trend_reaction":    "Trend Reaction",
    "hot_take":          "Hot Take",
    "lesson_learned":    "Lesson Learned",
    "expert_insight_p":  "Expert Insight",
    "stat_reaction":     "Stat Reaction",
    "personal_story":    "Personal Story",
    "how_to":            "How-To / Playbook",
    "listicle":          "Listicle",
    "behind_the_scenes": "Behind the Scenes",   # plan types (2 Dec 2026)
    "origin_story":      "Origin Story",
    "client_result":     "Client Result",
    "method":            "My Method",
    # Shared
    "teardown":          "Teardown",
    "prediction":        "Prediction",
    "open_question":     "Open Question",
}

# One-line, plain-English explanations shown in the dashboard (keyed by LABEL, since
# the API and post log both speak labels).
POST_TYPE_DESCRIPTIONS = {
    "Trend Commentary":  "your take on a real industry news item",
    "Expert Insight":    "a counterintuitive truth only an insider would know",
    "Product Spotlight": "a customer problem and how you solve it, told as a story",
    "Industry Stat":     "a striking statistic and what it really means",
    "Case Study / Story": "a customer challenge, what changed, and the result",
    "Playbook / How-To": "concrete steps to solve one painful problem",
    "Myth vs Reality":   "a belief most people hold, debunked with evidence",
    "Trend Reaction":    "your honest take on today's industry news",
    "Hot Take":          "a bold opinion that makes readers nod or argue",
    "Lesson Learned":    "a mistake or realisation and what it taught you",
    "Stat Reaction":     "a surprising number and your read on it",
    "Personal Story":    "a real moment told as a short narrative",
    "How-To / Playbook": "your method for solving one specific problem",
    "Listicle":          "a tight, save-worthy list of specific insights",
    "Behind the Scenes": "what your work looks like from the inside",
    "Origin Story":      "why you do this work, and who you help now",
    "Client Result":     "one client's situation, what you did, and what changed",
    "My Method":         "your own way of doing one part of your work, step by step",
    "Teardown":          "a sharp breakdown of a real company's move",
    "Prediction":        "a bold, checkable call about where things are heading",
    "Open Question":     "a genuine dilemma posed to start a discussion",
}

# ── Hook style hints (from the profile's allowed_hooks setting) ───────────────
def _hook_guidance(allowed_hooks: list | None) -> str:
    return ("\nOPENING LINE: " + opening_guidance(allowed_hooks)
            + " Follow with a concrete detail that adds information.")


# ── Company prompt templates ──────────────────────────────────────────────────
COMPANY_PROMPTS = {

    "trend_commentary": """You are writing a LinkedIn post for {name} ({industry}).

TODAY'S INDUSTRY NEWS:
{news}

COMPANY CONTEXT (use lightly — you are commentating on the trend, not selling):
{company_brief}

Write a Trend Commentary post:
- Open with the specific trend or news item above — name it
- Your take: what does this actually mean for the industry? (2-3 short paragraphs, one clear opinion)
- End on the takeaway, stated plainly. A question only if it's one only people in this industry would care about — no generic engagement bait
- No hashtags
- Blank line between every paragraph; vary sentence length — not everything short and punchy
- Tone: {tone} — sounds like a smart human, NOT a press release

Return ONLY the post text.""",

    "expert_insight": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY EXPERTISE:
{company_brief}

INDUSTRY CONTEXT:
{news}

Write an Expert Insight post:
- Open with a bold or counterintuitive statement about the industry
- Body: 2-3 paragraphs of genuine insight — things only someone deep in {industry} would know
- End on the strongest point or a specific question — never "What's your experience with this?"
- No hashtags
- Blank line between every section; vary sentence rhythm
- Tone: {tone}

Return ONLY the post text.""",

    "product_spotlight": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY KNOWLEDGE BASE:
{company_brief}

Write a Product Spotlight post using this story structure:
- The Problem: one specific pain point {name}'s customers face
- The Old Way: how companies used to deal with it (briefly)
- The Better Way: how {name} solves it (be specific, use real product details)
- The Result: a concrete outcome (use numbers if possible, or qualitative impact)
- End with a soft CTA (not "buy now" — "curious how this works for your team?")
- No hashtags
- Blank line between every section
- Tone: {tone} — educational not salesy

Return ONLY the post text.""",

    "industry_stat": """You are writing a LinkedIn post for {name} ({industry}).

TODAY'S NEWS AND DATA:
{news}

COMPANY CONTEXT:
{company_brief}

Write an Industry Stat post:
- Lead with a surprising or striking statistic from the news above — name the source
- Explain: why this number matters (1-2 sentences)
- Connect: how this relates to what {name} does or sees in the market
- Insight: what smart companies should do about it
- No hashtags
- Blank line between every paragraph; vary sentence rhythm
- Tone: {tone}

Return ONLY the post text.""",

    "case_study": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY KNOWLEDGE BASE:
{company_brief}

Write a Case Study / Story post:
- Use only a documented customer challenge from the supplied material. Keep identities private.
- If there is no documented customer story, give a practical example explicitly framed as hypothetical.
  Leave out any claimed result, client history or quote. End with one check the reader can try.
- Describe the situation in 2-3 short sentences
- Only describe a change from using {name}'s approach if the source documents both the use and the change.
- Include a result only if the source confirms it. Preserve its timeframe, baseline and uncertainty.
- End with one specific action grounded in the example.
- No hashtags
- Blank line between every section
- Tone: {tone} — storytelling, human, specific

Return ONLY the post text.""",

    "how_to_playbook": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY KNOWLEDGE BASE:
{company_brief}

INDUSTRY CONTEXT:
{news}

Write a Playbook / How-To post:
- Open with the specific, painful problem this playbook solves — not a generic pain point
- Give 3-5 concrete steps. Each step: what to do + one practical detail that shows real expertise
- Every step must be something a reader could start this week — no "align stakeholders" fluff
- Close with the result a team can expect if they actually follow it
- No hashtags
- Blank line between every step; vary sentence rhythm
- Tone: {tone} — practitioner sharing a working method, not a consultant selling one

Return ONLY the post text.""",

    "myth_vs_reality": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY KNOWLEDGE BASE:
{company_brief}

INDUSTRY CONTEXT:
{news}

Write a Myth vs Reality post:
- Open with a belief most people in {industry} genuinely hold — state it the way believers say it
- Show why it's wrong with real evidence: a number, a named example, or a pattern from the company's experience
- Give the reality, and what to do differently because of it
- Don't strawman — the myth must be something reasonable people actually believe
- No hashtags
- Blank line between every paragraph; vary sentence rhythm
- Tone: {tone}

Return ONLY the post text.""",

    "teardown": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY CONTEXT (use lightly — the analysis is the star, not the company):
{company_brief}

INDUSTRY NEWS AND EXAMPLES:
{news}

Write a Teardown post — a sharp breakdown of one specific, real thing a NAMED company did:
- Pick ONE concrete artifact or move from the news/industry knowledge: a pricing page, a launch,
  an onboarding flow, an ad campaign, a product decision. Name the company in the first line.
- Break down 3-4 specific observations: what they did, why it works (or fails), what most
  companies get wrong on the same thing
- Each observation must be concrete enough that the reader can go look at it themselves
- Close with the transferable lesson for {industry} teams
- Only analyze publicly observable things — never claim insider knowledge
- No hashtags
- Blank line between observations; vary sentence rhythm
- Tone: {tone} — analyst dissecting, not fan praising

Return ONLY the post text.""",

    "prediction": """You are writing a LinkedIn post for {name} ({industry}).

COMPANY CONTEXT:
{company_brief}

INDUSTRY NEWS AND SIGNALS:
{news}

Write a Prediction post:
- Open with ONE bold, specific, time-stamped prediction about {industry} (e.g. "By mid-2027, ...").
  It must be falsifiable — a claim you could check on that date
- Build the reasoning chain: 2-3 current signals (from the news or known industry facts) that
  point to it, each named and specific
- Address the obvious counterargument in one sentence — then hold the position
- Close with what smart companies should do NOW if this is right
- No hashtags
- Blank line between paragraphs; vary sentence rhythm
- Tone: {tone} — confident, not breathless

Return ONLY the post text.""",
}

# ── Shared quality rules ──────────────────────────────────────────────────────
_PERSONAL_QUALITY_RULES = """
QUALITY RULES (non-negotiable):
- Try two openings silently and use the more specific, defensible one in this author's voice.
  Aim for under 60 characters unless the author usually opens longer. Start with a real moment, a decision or a plain
  statement. Use first person for the author's own experience. Let line 2 add the missing context
  or consequence, without repeating the hook.
- If voice examples are provided in AUTHOR CONTEXT, match their rhythm, vocabulary, and
  quirks where consistent with the supplied facts and explicit instructions.
- Be specific. Name the actual company, report, or statistic. "AI is changing things" = fail.
- Never fabricate personal history. Do NOT claim the author did/used/built/invested in
  something unless that is explicitly in AUTHOR CONTEXT.
- NO STORY WITHOUT A REAL STORY: if AUTHOR CONTEXT contains no lived events for this topic,
  do NOT write a first-person narrative — no invented timelines, dashboards, user counts,
  launches, or pivots. Write an opinion, observation, or teaching post instead. A fabricated
  "here's what happened to me" post published under the author's real name is the worst
  possible failure of this system.
- If evidence is from external reference material, attribute it ("X reports...", "Y's case
  shows...") instead of "I did...".
- FACTUAL SAFETY (HARD BAN — this is the #1 credibility killer): never state a specific,
  checkable fact unless it appears verbatim in the AUTHOR CONTEXT / news provided. In particular:
  - NO financial figures about named companies ("Elastic grew 20%", "trades at a 6x multiple",
    "raised $40M") unless that exact figure is in the provided news.
  - NO round invented percentages ("92% of SaaS startups run on AI", "70% of teams") — these
    read as made up and a reader will call them out. Say "many" / "a growing share" instead.
  - NO product versions, dates, or named studies you can't source.
  A single checkable stat that turns out wrong destroys the whole post's credibility, on the
  author's REAL profile. When in doubt, drop the number and make the point qualitatively.
- Vary your rhythm: mix short punchy lines with longer natural sentences. A post where
  every sentence is under 10 words reads as AI-generated and gets scrolled past.
- PLAIN ENGLISH, never a whitepaper: write the way a smart person talks. Use contractions
  (I'm, don't, that's). No corporate/academic register: programmatically, systemically,
  mimics, "information density", furthermore, "Ultimately,", "it is worth noting".
- Prefer plain words. Preserve the author's cadence and the terms their audience uses.
  If a sentence needs a second read, rewrite it.
- LENGTH: the author's requested length and format come first. Otherwise aim for 200-350 words and
  let the material set it: posts of 200-400 words do best and posts under 100 do worst (702k posts,
  Nov 2026). Reach the length with the material's own detail and the reader's situation, never with
  an invented scene, quote, number or outcome. A note of a sentence or two has no minimum: stop when
  the reader has the evidence and one useful implication. Cut repeated explanations and extra examples.
- Give readers a concrete example or an action they can apply. Use a list only for parallel items.
- NEVER invent how a platform or algorithm works: no made-up thresholds, mechanisms, or
  rules. If a mechanism isn't in the provided context, state the idea generally or drop it.
- EVERY STAT NAMES ITS SOURCE in the post body ("per LinkedIn's 2026 report...") or gets cut.
  An unverifiable number reads as fabricated and burns the author's credibility.
- SELF-PROMOTION BAN (default): never pitch, name, or link the author's own product, tool, or
  service, and never CTA readers to try/buy/DM for access — even if AUTHOR CONTEXT mentions
  what they're building — UNLESS the context explicitly marks THIS post as a product
  reveal/launch post. Repeated product mentions train both readers and the feed algorithm to
  ignore the account; the author's product may inform their perspective, never the post's ask.
- Follow the purpose of this post and the author's explicit instructions for the ending.
  Never request likes, reposts or keyword comments. Keep the post useful without requiring a click.
- No hashtags: top posts don't use them and they add no reach. (Only if the author's own
  example posts use them, follow the author.)

FORMATTING:
- Blank line between paragraphs. No paragraph over 3 sentences.
- The opening line stands completely alone on line 1.
- PLAIN TEXT ONLY — LinkedIn renders markdown literally. No **bold**, no * or - bullets.
  For list items use "→ " or numbers ("1. ").

NEVER USE (instant AI tells — automatic fail):
- "It's not about X. It's about Y." or any "It's not X — it's Y" construction
- "Here's the thing:" / "Let that sink in" / "Read that again" / "The result?"
- Three-item lists in every paragraph (the rule-of-three tic)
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
- Relentless staccato: every sentence a one-line punch. Mix short punches with natural,
  longer sentences the way people actually talk.
- possibilities are endless, I couldn't help but think, it's amazing to see, the future is
  bright, game-changer, dive deep, landscape, leverage, unlock potential, at the end of the
  day, in today's fast-paced world, I read something this week, thrilled to announce,
  excited to share, synergy, paradigm shift, move the needle, circle back, learnings,
  impactful, groundbreaking, revolutionize, revolutionary, unleash, supercharge, 10x,
  "this will change everything", "went viral" as a boast.
- Em-dashes (—) or en-dashes (–): the single biggest AI tell. Use commas, periods, or
  parentheses. A plain hyphen is fine only inside a number range (e.g. 85-90%). A line made
  only of dashes ("———"), a section divider the author's own rules ask for, stays.

THE BAR (what readers reward — aim every post at it):
- One real datapoint: a specific fact from TODAY'S NEWS or the provided context, never invented.
- One honest opinion: a take a reasonable peer could disagree with, not a platitude.
- One lived detail: ONLY if AUTHOR CONTEXT supplies one (an experience, a project, a number
  from their work). NEVER fabricate personal experience — if context has none, skip the
  lived detail rather than invent it.
- THE NOVELTY TEST: the post must teach a sharp reader ONE thing they likely don't already
  know — a fresh development, a specific number, a named mechanism, a counterintuitive but
  supported claim. If every sentence states what the reader already believes, the post is
  filler: find the most non-obvious point in the news and build the post around IT.
- NEVER STACK TRUISMS: two consensus statements in a row ("focus beats volume", "consistency
  is key", "quality over quantity") is the worst possible output. One consensus line is
  allowed only as setup for a specific, sourced, or contrarian payoff.

""" + SAMENESS_RULES + "\n"

# Which post types are built on the news (no note) and which on one of the author's notes, by kind.
NEWS_LED_TYPES = {"trend_reaction", "stat_reaction", "teardown", "prediction", "expert_insight_p",
                  "trend_commentary", "industry_stat", "expert_insight", "myth_vs_reality"}
NOTE_KINDS_FOR_TYPE = {
    "lesson_learned": ("experience", "achievement"),
    "personal_story": ("experience", "achievement"),
    "hot_take":       ("opinion",),
    "open_question":  ("opinion", "experience"),
    "how_to":         ("process", "experience", "achievement"),
    "listicle":       ("process", "experience", "opinion"),
    "behind_the_scenes": ("process", "experience"),
    "origin_story":   ("experience", "achievement"),
    "client_result":  ("client", "achievement", "data"),
    "method":         ("process",),
}

ONE_STORY_RULE = """

ONE STORY PER POST (hard rule): TODAY'S MATERIAL above is the only story, client, project, result or
number set this post may narrate. Everything else you know about the author (their career, their other
notes, their past posts) is background for voice and credibility only: at most one line naming their role,
company or years of experience. Do NOT bring in a second anecdote, another client's numbers, a lesson from
a different episode, or examples from elsewhere in their past, even when they would "strengthen" the post.
If today's material is thin, go deeper into it (what happened, what changed, what it means for the reader),
never wider. A reader must be able to say in one sentence what this post is about."""


_COMPANY_QUALITY_RULES = _PERSONAL_QUALITY_RULES.replace("AUTHOR CONTEXT", "COMPANY CONTEXT") + """
COMPANY-PAGE EXCEPTION to the self-promotion ban: a post whose instructions explicitly make it
a Product Spotlight IS the sanctioned product post — write it proudly there. The ban still
applies to every other post type: educational posts teach, they never pivot into a pitch."""

PERSONAL_PROMPTS = {
    # ── Plan types (2 Dec 2026): chosen by the plan's jobs (trust, proof), not the everyday rotation ──
    "behind_the_scenes": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Behind the Scenes post in first person: what the author's work looks like from the inside, the part
readers never see.

Hook (1 line): a specific, unglamorous moment of the work as it happens ("At 7 a.m. I was rewriting slide 3 for
the third time.").

The scene (2-4 sentences): what they were doing, the detail that shows how they really work, and what most people
assume happens instead.

Why it's done that way (2-3 sentences): the reason behind the habit, in their own terms.

Close: what a reader can take from it, in one plain sentence. No pitch.

Use only what AUTHOR CONTEXT and TODAY'S MATERIAL say happened. If they hold no such moment, describe how the
author works in general, without inventing a scene, a time or a person.

THIS WEEK'S NEWS (context only: leave it out unless it genuinely connects):
{news}

Return ONLY the post text.""",

    "origin_story": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write an Origin Story post in first person: why the author does this work.

Hook (1 line): the moment or turn that started it, dropped into mid-scene.

What happened (3-4 sentences): where they were then (the role, place or year only as AUTHOR CONTEXT gives them),
what they saw or went through, and the decision they made.

Today (2-3 sentences): who they help now and what they do for them, in plain words.

Close: one line on what still drives the work. No pitch, never "DM me".

Use only facts AUTHOR CONTEXT and TODAY'S MATERIAL give: never invent a year, an employer, a turning point or a
person. If they hold no origin, say plainly what the author does, for whom, and why it matters to them, without
a story.

Return ONLY the post text.""",

    "client_result": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Client Result post in first person: one client's situation, what the author did, and what changed.

Hook (1 line): the result or the client's problem, specific: a number, or what the client said, exactly as
TODAY'S MATERIAL gives it.

Before (2 sentences): the situation the client was in. Describe the client only as the material does (a role, an
industry, a size): never add a name, a company or a detail it leaves out.

What was done (2-3 sentences): the steps, concretely.

After (1-2 sentences): what changed, in the material's own numbers or words. If the material quotes the client,
use their words exactly, once.

Close: the lesson for a reader in the same spot, in one sentence. At most one soft line about working together,
never a hard sell.

Use only TODAY'S MATERIAL and AUTHOR CONTEXT. Never invent a client, a result or a number.

Return ONLY the post text.""",

    "method": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a My Method post in first person: the author's own way of doing one part of their work.

Hook (1 line): the problem the method answers, the way someone living it would say it.

The method: its steps or parts in the author's own words and order, as TODAY'S MATERIAL or AUTHOR CONTEXT gives
them, one line each on what it is and why it is there. Never rename, add or reorder a part.

An example (2 sentences): where they used it and what happened, only if the material gives one.

Close: when to use it, in one line. No pitch.

Return ONLY the post text.""",


    "trend_reaction": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

TODAY'S NEWS:
{news}

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Trend Reaction post in first person (I, my, I've):

Hook (1 line): The surprising part of what you read, in plain words (a number or a name helps). NOT "I read something this week", and not a press-release sentence ("X just announced..."): lead with what it means, and name the source in line 2 if it doesn't fit. Something like: "80% of new code written by AI by 2027 is the wrong number to watch."

Body (2-3 short paragraphs):
- What the trend actually means — your honest, specific take
- What most people are getting wrong about it
- One non-obvious implication you see coming

Closing: end on your sharpest line: the implication, or what you'd do about it. A question only if it's this specific: "Are you already seeing this in your team?"

Return ONLY the post text.""",

    "hot_take": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

INDUSTRY CONTEXT:
{news}

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Hot Take post in first person:

Hook (1 line): A bold opinion that will make someone in {industry} either nod hard or want to argue. State it plainly — no softening.

Body:
- Line 1-2: Why you believe this (your evidence or experience)
- Line 3-4: The common wisdom you're pushing back against
- Line 5-6: What actually works instead

Counter: the best argument against you, in your own words (never "I know this is controversial" or "Some will say"). Then stand your ground.

Closing: end on the strongest version of your claim. Never a bare "Agree or disagree?"

Return ONLY the post text.""",

    "lesson_learned": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Lesson Learned post in first person:

Hook (1 line): Start mid-story or with the mistake. E.g. "I spent 6 months building the wrong thing. Here's what I missed." NOT a generic opener.

Follow the sequence the author actually supplied. Use a decision or a missing detail to explain
why this matters in {industry}. Only include a realisation or changed practice if documented.
If the outcome is pending, leave it open. End once on the practical lesson, without a recap.

THIS WEEK'S NEWS (context only: use it where it genuinely connects to the story, else leave it out entirely):
{news}

Never invent personal events ("I spent...", "I built...", "I invested...") unless present in AUTHOR CONTEXT or TODAY'S MATERIAL. If neither holds a story, write the lesson as an observation, not a memory.

Return ONLY the post text.""",

    "expert_insight_p": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

INDUSTRY CONTEXT:
{news}

{quality_rules}

Write an Expert Insight post in first person:

Hook (1 line): A counterintuitive truth. Something that sounds wrong at first but is correct. E.g. "The best {industry} people I know rarely follow best practices."

Insight 1 (2-3 sentences): The pattern you've observed. Specific.
Insight 2 (2-3 sentences): Why the common approach fails. Name the mistake.
Insight 3 (2-3 sentences): What actually works. Your take, not generic advice.

Closing: end on what this means for someone in {industry}: the sharpest line in the post.

Return ONLY the post text.""",

    "stat_reaction": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

TODAY'S NEWS AND DATA:
{news}

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Stat Reaction post in first person:

Hook (1 line): Drop the stat immediately — cold, no warm-up. E.g. "43% of AI projects fail at deployment. Not ideation. Deployment."

Your read (2 paragraphs):
- What this number actually means (not just restating it)
- What the industry is doing wrong because of this

What to do instead: 2-3 sentences of concrete advice.

Closing: end on what the number changes, said plainly. A question only if it's this specific: "Have you seen this play out in your org?"

Return ONLY the post text.""",

    "personal_story": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

{quality_rules}

Write a Personal Story post in first person — narrative style:

Hook (1 line): Drop into the scene mid-action. E.g. "My manager called me into a room and said we were shutting down the project." NOT "I want to tell you a story about..."

Stay with one event. Follow the supplied actions in order. Let the detail that changed the
situation carry the story. Do not invent pressure, dialogue, motives or a turning point.
If there is an outcome, show it as documented. Otherwise close on the open decision.
Leave readers in {industry} with one implication rather than a second summary.

THIS WEEK'S NEWS (context only: use it where it genuinely connects to the story, else leave it out entirely):
{news}

If AUTHOR CONTEXT and TODAY'S MATERIAL hold no story, do NOT invent one: write the point as an observation, and use first-person claims only where they are explicitly present in AUTHOR CONTEXT or TODAY'S MATERIAL.

Return ONLY the post text.""",

    "how_to": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

INDUSTRY CONTEXT:
{news}

{quality_rules}

Write a How-To / Playbook post in first person:

Opening (1 line): the specific, painful problem this solves — stated the way someone living it would say it.

The method (3-5 steps): each step is concrete enough to start this week. Include one practical
detail per step that only a practitioner would know. No "align with stakeholders" fluff.

Close: what changes when you do this — a concrete outcome, not a platitude.

IMPORTANT: Only frame this as "my process" / "what I do" if AUTHOR CONTEXT supports it.
Otherwise frame it as "the approach that works" with attributed examples.

Return ONLY the post text.""",

    "listicle": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

INDUSTRY CONTEXT:
{news}

{quality_rules}

Write a Listicle post in first person:

Opening (1 line): what the list delivers and why it's worth reading — specific, with a number
(e.g. "5 things I'd tell anyone starting in {industry} today").

The list (4-6 items): each item is one tight insight — a sentence or two. Every item must be
specific enough that a generic version of it would be obviously worse. Cut any item that
could appear in anyone's list.

Close: the one item that matters most, called out — or what ignoring this list costs.

IMPORTANT: Only use first-person claims supported by AUTHOR CONTEXT; attribute anything external.

Return ONLY the post text.""",

    "teardown": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

INDUSTRY NEWS AND EXAMPLES:
{news}

{quality_rules}

Write a Teardown post in first person — a sharp analysis of one real, NAMED company's move:

Opening (1 line): the company and what's clever or wrong about the specific thing being torn
down — a pricing page, a launch, an onboarding flow, a product decision. Lead with the verdict,
not a press-release sentence ("X just launched..."). Make the reader curious why it matters.

The breakdown (3-4 observations): what they did, why it works or fails, what everyone else
gets wrong on the same thing. Each observation specific enough to verify by looking.

Close: the transferable lesson — what someone in {industry} should steal (or avoid).

IMPORTANT: Analyze only publicly observable things. "X's pricing page does something clever"
is fine; "when I talked to their team" is fabrication unless it's in AUTHOR CONTEXT.

Return ONLY the post text.""",

    "prediction": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

INDUSTRY NEWS AND SIGNALS:
{news}

{quality_rules}

Write a Prediction post in first person:

Opening (1 line): ONE bold, specific, time-stamped prediction (e.g. "By mid-2027, ...").
Falsifiable — something readers could check on that date.

Reasoning (2-3 short paragraphs): the current signals pointing to it — named companies,
real numbers, observable shifts from the news or known industry facts.

The counterargument: deal with the strongest objection in a sentence or two of your own (never
"The obvious objection is..."), then hold the position.

Close: what to do now if this is right — or an invitation to bookmark and check back.

Return ONLY the post text.""",

    "open_question": """You are ghostwriting a LinkedIn post for {name}, a personal brand in {industry}.

AUTHOR CONTEXT:
{company_brief}

INDUSTRY CONTEXT:
{news}

{quality_rules}

Write an Open Question post in first person — SHORT (60-120 words total):

Frame a genuine dilemma the {industry} community is split on — something with real arguments
on both sides, drawn from the news or a recurring debate in the field.

Structure:
- 1-2 lines setting up the dilemma with a specific detail that proves it's a real situation
- One line for each side of the argument — steelman both, don't pick a winner
- End with the question itself, asked plainly. The post's whole job is to start a comment thread.

The tone is genuinely undecided — NOT a rhetorical question with an obvious answer.
No hashtags on this one. No closing summary. The question is the last line.

Return ONLY the post text.""",
}


def _build_company_brief(company: dict, with_knowledge: bool = True, with_notes: bool = True) -> str:
    """with_notes=False leaves the author's notes out: when a post is built on ONE of them (today's
    material), showing the writer the other twelve made it stitch three experiences into one post
    (Thahseen, 26 Nov 2026). The gate still sees every note through _author_record."""
    is_personal = company.get("profile_type") == "personal"
    analysis = company.get("analysis", {})

    # When the merged product view is in play, anchor the subject explicitly —
    # the voice sections below still describe the company/author.
    product_line = ""
    if company.get("product_name"):
        product_line = (
            f"PRODUCT FOCUS FOR THIS POST: {company['product_name']} — keep the "
            f"author's usual voice, but anchor the subject matter in this "
            f"product's niche and audience."
        )

    if is_personal:
        designation = company.get("designation", "").strip()
        author_line = f"Author: {company['name']}"
        if designation:
            author_line += f", {designation}"
        author_line += " (personal brand — write in first person, as if the author is speaking)"
        parts = [
            author_line,
            f"Topics they cover: {company.get('all_topics') or company['industry']}",
        ]
        if designation:
            parts.append(f"Their role gives them credibility on: {designation}")
        if analysis.get("description"):
            parts.append(f"Background: {analysis['description']}")
        if analysis.get("key_topics"):
            parts.append(f"Key topics: {', '.join(analysis['key_topics'])}")
    else:
        parts = [
            f"Company: {company['name']}",
            f"What they do: {analysis.get('description', '')}",
            f"Products/Services: {', '.join(analysis.get('products_services', []))}",
            f"Target audience: {analysis.get('target_audience', '')}",
            f"Unique value: {analysis.get('unique_value', '')}",
            f"Key topics: {', '.join(analysis.get('key_topics', []))}",
            f"Content themes: {', '.join(analysis.get('content_themes', []))}",
        ]
    if company.get("all_topics"):
        parts.append(f"Today's post is about ONE of their topics: {company['industry']}. Keep it to that topic.")
    if goal_block(company):
        parts.append(goal_block(company))
    if company.get("website_content"):
        is_external = (company.get("website_type") == "external")
        if is_external:
            parts.append(
                f"\nEXTERNAL REFERENCE MATERIAL (use as inspiration/context to react to — "
                f"do NOT present this as the author's own work or personal experience):\n"
                f"{company['website_content'][:3000]}"
            )
        else:
            parts.append(f"\nAuthor's own website/blog (treat as their personal background and experience):\n{company['website_content'][:3000]}")

    li_analysis = company.get("linkedin_analysis", {})
    if li_analysis:
        parts.append("\n--- LINKEDIN WRITING STYLE (match this voice) ---")
        parts.append(f"Writing style: {li_analysis.get('writing_style', '')}")
        parts.append(f"Tone examples: {'; '.join(li_analysis.get('tone_examples', []))}")
        parts.append(f"Content patterns: {', '.join(li_analysis.get('content_patterns', []))}")
        parts.append(f"Post style summary: {li_analysis.get('post_style_summary', '')}")
        if li_analysis.get("avoid_topics"):
            parts.append(f"Avoid topics: {', '.join(li_analysis['avoid_topics'])}")

    cues = voice_guidance(company)
    if cues:
        parts.append(cues)
    top_posts = voice_examples(company)
    if top_posts:
        if company.get("tone_shift") and company.get("tone"):
            parts.append(f"\n--- REAL POSTS BY THIS AUTHOR (keep their vocabulary and quirks, but "
                         f"they have asked to shift their register toward '{company['tone']}') ---")
        else:
            parts.append("\n--- REAL POSTS BY THIS AUTHOR (match this voice exactly — rhythm, vocabulary, quirks) ---")
        best = len(company.get("best_posts") or [])
        if best:
            parts.append(f"The first {best} did best with their readers of everything they wrote themselves. Write toward "
                         "what those share: how personal they are, how they open, how long they run, how warm they sound.")
        for i, post in enumerate(top_posts[:6], 1):
            parts.append(f"Example {i}:\n{post[:EXAMPLE_CHARS]}")
        # Without this the daily posts lifted an example's hook and its story as
        # if new ("my last 7 posts bombed", every day, as a carousel).
        parts.append("HOW TO USE THESE EXAMPLES: copy the rhythm, vocabulary and tone only. NEVER reuse "
                     "their hooks, opening lines or phrases, and never retell their stories, numbers or "
                     "experiences as if they just happened. Leave out any series title, episode number "
                     "or sign-off they put on their own posts (\"X NOTES | #5\", \"Day 12 of...\"): those "
                     "belong to the posts they write, and a number you add is made up. Don't sign off "
                     "with their name or title.")

    kb = author_rules(company) if with_knowledge else ""
    if kb:
        parts.append(
            "\n--- KNOWLEDGE BASE (ground every claim in these facts/rules; never "
            "contradict them or invent around them. " + RULES_NOTE + ") ---\n" + kb)
    if (company.get("profile_facts") or "").strip():
        parts.append(
            "\n--- THEIR CAREER (from their LinkedIn profile; real facts you may draw on when they fit. "
            "Never embellish them or add scenes, feelings or results they don't state) ---\n"
            + company["profile_facts"].strip()[:FACTS_CHARS])
    told = notes_mod.record_block(company) if with_notes else ""
    if told:
        parts.append("\n--- " + told)

    return "\n".join(p for p in [product_line, *parts] if p)


_STOP = {"the", "a", "an", "is", "are", "to", "of", "and", "in", "on", "for", "it", "this", "that", "be", "with"}


def _opening_words(text: str) -> set[str]:
    """The first line's words, numbers folded together ("my last 7" = "my last 12")."""
    first = next((ln for ln in (text or "").splitlines() if ln.strip()), "")
    first = re.split(r"(?<=[.!?])\s", first.strip())[0]   # the hook, not "Here's why." after it
    words = re.findall(r"[a-z0-9']+", first.lower())[:10]
    return {"#" if w.isdigit() else w for w in words if w not in _STOP}


def _repeats_opening(text: str, openings: list[str]) -> str:
    """The earlier opening this one copies, or "". Two openings match when most of
    their words are shared — "My last 7 cold pitches completely bombed" against
    "My first 7 LinkedIn posts completely bombed"."""
    mine = _opening_words(text)
    if len(mine) < 3:
        return ""
    for o in openings:
        theirs = _opening_words(o)
        if len(theirs) >= 3 and len(mine & theirs) / len(mine | theirs) >= 0.5:
            return o
    return ""


def _openings_to_avoid(company: dict, n: int = 10) -> list[str]:
    """First lines of the author's example posts and of this profile's recent posts."""
    out = []
    for post in voice_examples(company)[:6]:
        line = next((ln.strip() for ln in str(post).splitlines() if ln.strip()), "")
        if line:
            out.append(line[:160])
    try:
        for e in get_post_log([company.get("id", "")])[:n]:
            line = next((ln.strip() for ln in (e.get("post_text") or "").splitlines() if ln.strip()), "")
            if line:
                out.append(line[:160])
    except Exception:
        logger.exception("[Openings] could not read recent posts")
    seen, uniq = set(), []
    for line in out:
        if line.lower() not in seen:
            seen.add(line.lower()); uniq.append(line)
    return uniq


def profile_topics(company: dict) -> list[str]:
    """The topics a profile posts about, from its one "What are the posts about?" line, split on
    commas, semicolons or new lines. At most 5: more dilutes what LinkedIn reads as their
    expertise (360Brew favours a few related topics, posted consistently)."""
    raw = str(company.get("industry") or "")
    out, seen = [], set()
    for part in re.split(r"[,;\n|]+", raw):
        t = part.strip(" .-–")
        if len(t) >= 3 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:5] or ([raw.strip()] if raw.strip() else [])


def topic_queries(company: dict, topic: str, save: bool = True) -> list[str]:
    """Search phrases for one of a profile's topics, worded the way news headlines are ("AWS partner
    program changes", not "Hyperscaler and marketplace co-sell"). Claude writes them for all the
    profile's topics at once, the first time they're needed, and they're kept on the profile until
    the topics change. [] when they can't be made: the search then falls back to its templates."""
    topic = (topic or "").strip()
    if not topic:
        return []
    saved = company.get("topic_queries")
    if isinstance(saved, dict) and isinstance(saved.get(topic), list) and saved[topic]:
        return [q for q in saved[topic] if isinstance(q, str) and q.strip()][:5]
    topics = profile_topics(company) or [topic]
    if topic not in topics:
        topics.append(topic)
    try:
        made = _write_topic_queries(company, topics)
    except Exception:
        logger.exception("[Topics] could not write search phrases")
        return []
    if not made:
        return []
    company["topic_queries"] = made          # the rest of this run reuses them
    if save and company.get("id"):
        try:
            db.companies.update_one({"id": company["id"], "user_id": company.get("user_id")},
                                    {"$set": {"topic_queries": made}})
        except Exception:
            logger.exception("[Topics] could not save search phrases")
    return made.get(topic, [])[:5]


def _write_topic_queries(company: dict, topics: list[str]) -> dict:
    from llm import generate_json
    from carousel import _region_for
    region = _region_for(company)
    data = generate_json(f"""{company.get('name', '')} ({company.get('designation') or company.get('profile_type', '')}) posts on
LinkedIn about these topics{(', for readers in ' + region + ' and beyond') if region else ''}:
{chr(10).join('- ' + t for t in topics)}

What they know and who they write for:
{(company.get('knowledge') or '')[:2000] or '(not given)'}

For each topic, write 4 web-search phrases that would find this week's news about it: 2-6 words each,
worded the way business and trade-press headlines put it, naming the programmes, companies, roles or
terms that news on this topic actually mentions (for example "AWS Partner Network changes" or
"family business succession India"). {('Two phrases per topic name ' + region + ' (or a city or company there), two are global, so their readers get news from their own market and not only from elsewhere.') if region else 'Keep them global.'}
Never use filler words such as trends, insights, latest, news or strategy alone.

Return ONLY JSON: {{"topics": {{"<topic exactly as given>": ["phrase", "phrase", "phrase", "phrase"]}}}}""",
                         max_tokens=2000)
    out = {}
    for t in topics:
        phrases = (data.get("topics") or {}).get(t) or []
        good = [str(q).strip() for q in phrases if 2 <= len(str(q).split()) <= 8 and len(str(q)) <= 70]
        if good:
            out[t] = good[:5]
    return out


def news_search_args(company: dict) -> dict:
    """How to search the news for this profile: a person's region (from their time zone) and a
    business context, so an Indian coach's "top team effectiveness" finds workplace stories."""
    from carousel import _region_for
    personal = company.get("profile_type") == "personal"
    return {"region": _region_for(company), "context": "business workplace" if personal else "",
            "sites": list(company.get("news_sites") or [])}   # the sites the author reads, searched first


def _topic_for_today(company: dict) -> str:
    """With several topics (an author, consultant and coach), the daily post takes them in turns:
    today's is the one used longest ago, a never-used one first. "" with a single topic."""
    topics = profile_topics(company)
    if len(topics) < 2:
        return ""
    last_used = {}   # topic -> how many posts ago (0 = the latest)
    try:
        for i, e in enumerate(get_post_log([company.get("id", "")])[:60]):
            t = (e.get("topic") or "").lower()
            if t and t not in last_used and e.get("status") not in ("failed", "skipped"):
                last_used[t] = i
    except Exception:
        logger.exception("[Topics] could not read recent posts")
    return max(topics, key=lambda t: (last_used.get(t.lower(), 10 ** 6), -topics.index(t)))


def _avoid_block(openings: list[str]) -> str:
    if not openings:
        return ""
    return ("\nRECENT POSTS (their first lines) — this post must open differently from every one of these, "
            "in wording AND in shape (no new number in the same template), and take a different angle "
            "on its subject, not the same point again:\n"
            + "\n".join(f"- {o}" for o in openings))


def _today_block(company: dict) -> str:
    """The author's own date, so a Saturday draft reads like a Saturday post and a Monday one like a Monday
    (28 Nov 2026: a weekend draft about Monday's training floor read wrong on the day it went out)."""
    d = _local_today(company)
    return (f"\n\nTODAY for the author is {d.strftime('%A %d %B %Y')}. Write for that day: no 'this Monday' or "
            "'start of the week' on a weekend, no weekend framing on a weekday, and no date unless it matters.")


def _runs_today(company) -> int:
    """How many posts this profile already made today, on the author's own calendar (a profile posting
    before 05:30 IST used to count yesterday's post as today's, since this read the server's UTC date)."""
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    if isinstance(company, str):   # a bare id: no zone known, the server's date
        company = {"id": company}
    today = _local_today(company)
    try:
        tz = ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ)
    except Exception:
        tz = None
    n = 0
    for e in get_post_log([company.get("id", "")]):
        if e.get("status") not in ("posted", "dry_run_fired", "pending_approval"):
            continue
        try:
            ts = datetime.fromisoformat(e.get("timestamp", ""))
            when = ts.astimezone(tz).date() if tz else ts.date()
        except Exception:
            continue
        if when == today:
            n += 1
    return n


# Self-promo guardrail: at most this many Product Spotlight posts per company
# per rolling week. Every other post is a value post about the profile's niche,
# not a sales pitch.
SPOTLIGHT_WEEKLY_CAP = 2


def _spotlights_last7(company_id: str) -> int:
    cutoff = (datetime.now() - timedelta(days=7)).isoformat()
    label = POST_TYPE_LABELS.get("product_spotlight", "Product Spotlight")
    return db.post_log.count_documents({
        "company_id": company_id,
        "post_type": label,
        "timestamp": {"$gte": cutoff},
        "status": {"$in": ["posted", "dry_run_fired", "pending_approval"]},
    })


def _get_post_type(company: dict, runs_today: int | None = None) -> str:
    """
    Returns a post type that varies by weekday AND by how many times this company
    has run today, so repeated Run Now clicks always produce a different type.
    """
    rotation = rotation_for(company)
    company_id = company.get("id", "default")
    if runs_today is None:
        runs_today = _runs_today(company)
    local_today = _local_today(company)

    # The author's own week comes first for the day's scheduled post (week_slot); a second run that day
    # (Write now, Write another) steps on along the list, so it never repeats the type just skipped.
    if runs_today == 0:
        chosen = _slot_type(company, local_today, set(rotation.values()))
        if chosen and not (chosen == "product_spotlight" and _spotlights_last7(company_id) >= SPOTLIGHT_WEEKLY_CAP):
            return chosen

    # The day's job (growth_pilot profiles, 2 Dec 2026): the first run of a posting day writes to its job
    if runs_today == 0:
        by_job = _job_type(company, local_today, rotation)
        if by_job:
            return by_job

    # The flow: the list walked one step per posting day (was a hash of the date, which repeated types
    # within a week and skipped others; 28 Nov 2026).
    key = flow_type(company, local_today, rotation, runs_today)
    # Weekly spotlight cap: the flow without spotlights. (get_week_plan doesn't model the cap — a capped
    # day shows Spotlight in the forecast but posts the substitute; acceptable drift.)
    if key == "product_spotlight" and _spotlights_last7(company_id) >= SPOTLIGHT_WEEKLY_CAP:
        return flow_type(company, local_today, rotation, runs_today, skip=("product_spotlight",))
    return key


# ── Post jobs (2 Dec 2026, growth plan phase 2; growth_pilot profiles first) ──────────────────────────────────────
# Each posting day has one job, by its place in the week (creator teardown, 60 creators: trust posts 1.33x a
# creator's usual post, conversion 0.82x; the best steady creators ran one trust, one authority and one proof post a
# week). Trust is built on this week's captured moment (capture.py) and its photo; without one, on the author's
# other real stories; with no story material at all the day becomes an authority post, never an invented story.
JOB_ORDER = {1: ("authority",), 2: ("trust", "authority"), 3: ("trust", "authority", "proof")}
JOB_TYPES = {
    "trust": ("personal_story", "lesson_learned", "behind_the_scenes"),
    "authority": ("hot_take", "how_to", "expert_insight_p", "listicle", "teardown", "prediction", "trend_reaction"),
    "proof": ("client_result", "method", "lesson_learned", "how_to"),
}
JOB_LABELS = {"trust": "Build trust", "authority": "Show what you know", "proof": "Prove it works"}
# The monthly thank-you (6 Dec 2026): a trust day built on a "thanks" note from the Saturday page (capture.thanks_due).
THANKS_BRIEF = ("THIS POST'S JOB: say thank you, in public. The note names the people the author wants to thank and what "
                "they did. Name each person exactly as the note does (no surname, title or company it leaves out, and "
                "nobody it doesn't name), say what they did and why it mattered to the author's work, in the author's "
                "voice, with the one real moment the note gives. Plain and warm, not gushing. No advice list, no pitch, "
                "no \"tag someone\", no question at the end. 130 to 250 words.")
JOB_BRIEFS = {
    "trust": ("THIS POST'S JOB: build trust. Tell the one real moment from the author's note as it happened: the scene, "
              "what was said or done, what changed. Then what it taught them, in their words. No advice list, no pitch."),
    "authority": ("THIS POST'S JOB: show what the author knows. Their own position on their field, stated plainly, "
                  "backed by one specific (a number, a named case, something they have seen). No pitch."),
    "proof": ("THIS POST'S JOB: prove it works. A real result or how the author actually does the work, only as "
              "the note tells it: the situation, what they did, what changed. End on the lesson. At most one soft "
              "line about working with them, never a hard sell, never \"DM me\". When the note is something a "
              "client said, quote their words exactly as the note gives them, once, and name the client only as the "
              "note does (no name it leaves out)."),
}
PROOF_NOTE_KINDS = ("client", "achievement", "data", "process")
# Where the person is in their plan (growth_plan.PHASES), told to the writer after the day's job (2 Dec 2026). The card
# on Today promised each phase's focus ("Set up: posts that say who you help and why you do this work") but only the
# job reached the writer, so a week-1 post fitted its phase by luck. One short brief per phase; the job still leads.
PHASE_BRIEFS = {
    "setup": ("WHERE THEY ARE IN THEIR PLAN: the first weeks. New readers are meeting them for the first time, so let "
              "this post make clear who the author helps and why they do this work, in a line or two that fits the "
              "post. No biography, no pitch."),
    "found": ("WHERE THEY ARE IN THEIR PLAN: getting found. Write for someone in their field who has never seen them: "
              "a first line that stranger would stop for, and a point that is useful without knowing the author."),
    "trust": ("WHERE THEY ARE IN THEIR PLAN: earning trust. Let the post show how the author actually works or what "
              "happened with a real client, only as their notes tell it."),
    "talk": ("WHERE THEY ARE IN THEIR PLAN: starting conversations. Make it easy for the right reader to reply: one "
             "specific question about their own situation is fine to end on, never a generic \"Thoughts?\"."),
}


def phase_for_run(company: dict, day) -> str:
    """The plan phase on that day ("setup", "found", "trust" or "talk"), or "" when there is no plan."""
    try:
        import growth_plan
        if not growth_plan.growth_on(company):
            return ""
        user = db.users.find_one({"id": company.get("user_id", "")}, {"_id": 0}) or {}
        length = growth_plan.length_for({**user, "id": company.get("user_id", "")})
        n, _, _ = growth_plan.week_number(company, length, day)
        return growth_plan.phase_for(length, n, company)["key"]
    except Exception:
        return ""


def job_for_day(company: dict, day) -> str:
    """That posting day's job for a profile on the growth plan (growth_plan.growth_on), or "" (the usual rotation)."""
    import growth_plan
    if not growth_plan.growth_on(company):
        return ""
    days = post_days(company)
    if day.weekday() not in days:
        return ""
    order = JOB_ORDER.get(len(days)) or (JOB_ORDER[3] + ("authority",) * (len(days) - 3))
    job = order[days.index(day.weekday())]
    # The author's own week wins (2 Dec 2026): a type pinned for the day that doesn't do the day's job takes the job it
    # does, so the writer never gets one type and another job's brief (Sujata's week, set before the jobs existed, had
    # an expert insight on a "build trust" Monday).
    t = week_slot(company, day).get("type") or ""
    if t and t not in JOB_TYPES.get(job, ()):
        job = job_of_type(t) or job
    return job


_TYPE_JOB_EXTRA = {"origin_story": "trust", "stat_reaction": "authority", "open_question": "authority"}


def job_of_type(post_type: str) -> str:
    """The job a post type does (the first job whose types include it), or "" for a type outside the jobs."""
    for j in ("trust", "authority", "proof"):
        if post_type in JOB_TYPES[j]:
            return j
    return _TYPE_JOB_EXTRA.get(post_type, "")


def type_for_job(company: dict, job: str, day, rotation: dict | None = None) -> str:
    """A type that does the job, walked week by week so the same day doesn't repeat one type. Trust with this
    week's moment and proof with a work note name the type the run will write, so the week strip shows it."""
    if job in ("trust", "proof") and not has_story_material(company):
        job = "authority"
    week = (day - FLOW_EPOCH).days // 7
    if job == "proof":
        pn = _proof_note(company)
        if not pn:
            return "how_to"
        kind = pn.get("kind")
        if kind == "client":
            return "client_result"      # a client's words: their result, their words on the card
        if kind == "process":
            return "method"             # how they work, in their own words and order
        return "client_result" if week % 2 == 0 else "lesson_learned"   # a win or a number: by turns
    if job == "trust":
        try:
            import capture
            if capture.fresh_moment(company):
                return "personal_story"
        except Exception:
            pass
        if notes_mod.fresh_answer(company):
            return "personal_story"
        # the first weeks ("Set up": make clear who you help and why): the origin story, by turns with a lesson
        if phase_for_run(company, day) == "setup" and week % 2 == 0 and "origin_story" in story_types_ready(company):
            return "origin_story"
    pool = list(JOB_TYPES.get(job, ()))
    # A Personal Story needs something that just happened (28 Dec 2026): of the 11 written for people who do approve
    # drafts, 1 went out, and the rest retold their career. The same notes as a Lesson Learned: 8 of 13 went out.
    if job in ("trust", "proof"):
        ready = story_types_ready(company)
        pool = [t for t in pool if t != "personal_story" and (t in ready or t not in STORY_TYPES)] or list(JOB_TYPES["authority"])
    if rotation:
        allowed = set(rotation.values()) | set(PERSONAL_PROMPTS)
        pool = [t for t in pool if t in allowed] or pool
    if not pool:
        return ""
    return pool[((day - FLOW_EPOCH).days // 7) % len(pool)]


def _job_type(company: dict, day, rotation: dict) -> str:
    job = job_for_day(company, day)
    return type_for_job(company, job, day, rotation) if job else ""


def proof_pick(company: dict, day) -> tuple:
    """(type, note) for a "prove it works" day: the type the author pinned for the day when it does that job, with a
    note that suits it (their method: a process note first), else the job's own pick; (None, None) without a work
    note. Before 2 Dec 2026 the job's pick replaced a pinned type (Sujata's "her method" Friday)."""
    slot_t = week_slot(company, day).get("type") or ""
    prefer = ("process",) if slot_t == "method" else (("client", "achievement", "data") if slot_t == "client_result" else ())
    pn = _proof_note(company, prefer)
    if not pn:
        return None, None
    t = slot_t if slot_t in JOB_TYPES["proof"] else (type_for_job(company, "proof", day) or "lesson_learned")
    return t, pn


def _proof_note(company: dict, prefer: tuple = ()) -> dict | None:
    """The least-used work note (a result, a number, how they do it) for a proof day, or None. (notes.pick falls
    back to any note when none of the kinds exist; an opinion is no proof, 2 Dec 2026.) prefer: kinds to try first."""
    if prefer:
        try:
            n = notes_mod.pick({k: v for k, v in company.items() if k != "_force_note_id"}, kinds=prefer)
            if n and n.get("kind") in prefer:
                return n
        except Exception:
            pass
    # a client's words not yet used come first (2 Dec 2026, client-proof cards): the strongest proof there is
    fresh = [n for n in company.get("author_notes") or []
             if n.get("kind") == "client" and n.get("client_ok") and n.get("client_words") and not int(n.get("uses") or 0)]
    if fresh:
        return sorted(fresh, key=lambda n: n.get("created_at") or "")[-1]
    try:
        n = notes_mod.pick({k: v for k, v in company.items() if k != "_force_note_id"}, kinds=PROOF_NOTE_KINDS, story=True)
    except Exception:
        return None
    return n if n and n.get("kind") in PROOF_NOTE_KINDS else None


# Story types ask for a memory. With no note and no career facts the writer could only give advice or an
# invented "Imagine a bank..." under a "Personal Story" label (21 Nov 2026 audit: 7 of 45 drafts).
STORY_TYPES = ("personal_story", "lesson_learned", "behind_the_scenes", "origin_story", "client_result", "method")
# Chosen only by the plan's jobs, never in the everyday rotation (so partner seats and company pages are unchanged), but
# valid wherever a type is picked: the week editor, Write now, a rewrite (known_types).
PLAN_TYPES = ("behind_the_scenes", "origin_story", "client_result", "method")


def known_types(profile_type: str | None) -> set:
    if (profile_type or "") == "personal":
        return set(PERSONAL_ROTATION.values()) | set(PLAN_TYPES)
    return set(COMPANY_ROTATION.values())


def story_types_ready(company: dict) -> set:
    """The story types this profile can fill today: each needs a rested note of its own kind with enough in it to be the
    post (notes.tellable). A profile that never gave a note has its career facts, for all of them."""
    if not company.get("author_notes"):
        return set(STORY_TYPES) if (company.get("profile_facts") or "").strip() else set()
    kinds = {n.get("kind") for n in notes_mod.rested(company) if notes_mod.tellable(n)}
    return {t for t in STORY_TYPES if kinds & set(NOTE_KINDS_FOR_TYPE.get(t, ()))}


def has_story_material(company: dict) -> bool:
    """Something true about the author's own past still to tell: a note that isn't resting (notes.resting), or, for a
    profile that never gave one, their career facts."""
    return bool(story_types_ready(company))


def _ready_type(rotation: dict, idx: int, company: dict, skip: tuple = ()) -> str:
    """The rotation's type at idx, moved on past story types the profile has nothing to tell for, and past
    anything in skip."""
    ready = has_story_material(company)
    for step in range(len(rotation)):
        key = rotation[(idx + step) % len(rotation)]
        if key not in skip and (ready or key not in STORY_TYPES):
            return key
    return rotation[idx]


# ── The author's own week (24 Nov 2026, Thahseen: "choose what order he wants") ───────────────────────────
# week_pattern on the profile: seven slots, Monday first, each {"type": a rotation key or "" for Voyce's
# choice, "format": "auto" | "text" | "picture" | "carousel"}. A date picked in the Queue still wins over it.
WEEK_FORMATS = ("auto", "text", "picture", "carousel")


def week_slot(company: dict, day) -> dict:
    """That weekday's slot of the profile's own week, or {} with none set."""
    pat = company.get("week_pattern")
    if not isinstance(pat, list) or len(pat) != 7:
        return {}
    slot = pat[day.weekday()]
    return slot if isinstance(slot, dict) else {}


# ── The days a profile posts on (28 Nov 2026, Vimal: weekends off; Monotosh: "floods LinkedIn") ────────────
# post_days on the profile: weekday numbers, Monday 0; absent or all seven = every day. A scheduled run on an
# off day writes nothing (main._scheduled_run); "Write now" still works any day.
ALL_DAYS = (0, 1, 2, 3, 4, 5, 6)
FLOW_EPOCH = date(2026, 1, 5)   # a Monday: where a profile with no creation date counts its flow from


def post_days(company: dict) -> tuple:
    v = company.get("post_days")
    if isinstance(v, list):
        days = tuple(sorted({d for d in v if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6}))
        if days:
            return days
    return ALL_DAYS


def posts_on(company: dict, day) -> bool:
    return day.weekday() in post_days(company)


def clean_post_days(days) -> list | None:
    """Days from the app, checked: at least one, Monday 0. None means every day."""
    if days is None:
        return None
    if not isinstance(days, list):
        raise ValueError("Days should be a list.")
    out = sorted({int(d) for d in days if isinstance(d, (int, float)) and not isinstance(d, bool) and 0 <= int(d) <= 6})
    if not out:
        raise ValueError("Pick at least one day to post on.")
    return None if len(out) == 7 else out


def _flow_anchor(company: dict):
    """The Monday the profile's flow counts from: the week it was created, or a fixed one."""
    try:
        made = datetime.fromisoformat(str(company.get("created_at") or "")).date()
    except Exception:
        made = FLOW_EPOCH
    return made - timedelta(days=made.weekday())


def flow_index(company: dict, day, rotation: dict) -> int:
    """How far the flow has walked by that day: one step per posting day whose type the author did not pin,
    counted from the anchor week. The runner and the forecast get the same number with no state to keep,
    and off days do not move it, so a four-day week still walks the whole list."""
    anchor = _flow_anchor(company)
    if day < anchor:
        return 0
    valid = set(rotation.values())

    def counts(d) -> bool:
        return posts_on(company, d) and not _slot_type(company, d, valid)
    per_week = sum(1 for i in range(7) if counts(anchor + timedelta(days=i)))
    full_weeks, rest = divmod((day - anchor).days, 7)
    start = anchor + timedelta(days=full_weeks * 7)
    return full_weeks * per_week + sum(1 for i in range(rest) if counts(start + timedelta(days=i)))


def flow_type(company: dict, day, rotation: dict, step: int = 0, skip: tuple = ()) -> str:
    """The flow's type for that day: the goal's list, minus the types the author pinned to other days of
    that week and minus story types with nothing to tell, walked one step per unpinned posting day. A
    second run the same day (step 1, 2) takes the next ones along."""
    valid = set(rotation.values())
    monday = day - timedelta(days=day.weekday())
    pinned = {_slot_type(company, monday + timedelta(days=i), valid) for i in range(7)} - {""}
    out = pinned | set(skip) | (set(STORY_TYPES) - story_types_ready(company))
    if not notes_mod.fresh_answer(company):
        out.add("personal_story")   # see type_for_job: only something they told Voyce lately
    pool = [t for t in rotation.values() if t not in out] or [t for t in rotation.values() if t not in skip] \
        or list(rotation.values())
    return pool[(flow_index(company, day, rotation) + step) % len(pool)]


def _slot_type(company: dict, day, valid: set) -> str:
    """The type the author chose for that weekday, if it can be written: a story type needs something true
    to tell (has_story_material), else the day falls back to Voyce's choice."""
    t = week_slot(company, day).get("type") or ""
    plan_pick = t in PLAN_TYPES and company.get("profile_type") == "personal"   # pinned by the author (2 Dec 2026)
    if (t in valid or plan_pick) and (t not in STORY_TYPES or t in story_types_ready(company)):
        return t
    return ""


def clean_week_pattern(pattern, profile_type: str) -> list | None:
    """A week from the app, checked: seven slots, known types and formats only. None clears it."""
    if pattern is None:
        return None
    if not isinstance(pattern, list) or len(pattern) != 7:
        raise ValueError("A week has seven days.")
    valid = known_types(profile_type)
    out = []
    for slot in pattern:
        slot = slot if isinstance(slot, dict) else {}
        t = str(slot.get("type") or "")
        f = str(slot.get("format") or "auto")
        out.append({"type": t if t in valid else "", "format": f if f in WEEK_FORMATS else "auto"})
    return None if all(s == {"type": "", "format": "auto"} for s in out) else out


def get_week_plan(company: dict, days: int = 7) -> list[str]:
    """The post type for today + the next N-1 local days, picked the way the daily runner picks it
    (first run of the day); "" on a day the profile does not post."""
    rotation = rotation_for(company)
    valid = set(rotation.values())
    local = _local_today(company)
    plan = []
    for i in range(days):
        d = local + timedelta(days=i)
        if not posts_on(company, d):
            plan.append("")
            continue
        chosen = _slot_type(company, d, valid) or _job_type(company, d, rotation) or flow_type(company, d, rotation)
        plan.append(POST_TYPE_LABELS.get(chosen, chosen))
    return plan


def get_post_type_info(company: dict) -> dict:
    """
    Returns data for the dashboard: the next post type that will be generated,
    and a list of the 3 most recently generated post types.
    """
    company_id = company.get("id", "default")
    # The same forecast the calendar shows: today's post if it hasn't run yet,
    # otherwise tomorrow's. (It used to predict a *second* run today.)
    plan = get_week_plan(company, 8)
    start = 1 if _runs_today(company) else 0
    next_type_label = next((p for p in plan[start:] if p), "")

    log = get_post_log([company_id])
    recent = []
    for entry in log:   # newest first
        if entry.get("company_id") == company_id and entry.get("status") in ("posted", "dry_run_fired", "pending_approval"):
            pt_label = entry.get("post_type", "")
            if pt_label:
                recent.append(pt_label)
            if len(recent) >= 3:
                break

    return {
        "next_post_type": next_type_label,
        "next_post_type_desc": POST_TYPE_DESCRIPTIONS.get(next_type_label, ""),
        "recent_post_types": recent
    }


# For company pages only (Codex's 14 Dec phase, kept after the 15 Dec 2026 audit).
COMPANY_EVIDENCE = """A single reported event cannot establish an ongoing company policy,
habit or process. Do not attribute one to the organisation unless the author documented it.
A recommendation for what to measure next is fine. Keep it separate from what the team does."""


def _revise_post(draft: str, industry: str, company: dict | None = None, source: str = "",
                 *, focus: str | None = None) -> str:
    """Humanizer pass: strip AI tells, vary rhythm, keep voice and facts. It sees the author's own rules and
    the news the post was written from (generator.editor_brief), so its checklist no longer undoes the rules
    and it can check figures. Same model as the Write page's editor (Sonnet, low effort: better and cheaper
    than Opus there, 2 Nov 2026 test). Then sentences copied from the author's past posts are rewritten."""
    try:
        revised = llm_generate(
            f"{editor_brief(company, source, focus=focus)}Industry: {industry}\n\nPost to edit:\n\n{draft}",
            system=HUMANIZE_PROMPT,
            max_tokens=1024,
            temperature=0.6,
            model=CLAUDE_EDIT_MODEL, effort=CLAUDE_EDIT_EFFORT,
        )
        post = _format_linkedin_post(revised) if revised else draft
    except Exception:
        post = draft  # fall back to original if revision fails
    fixed = fit_first_line(fit_length(uncopy(post, company), company), company)
    result = _format_linkedin_post(fixed) if fixed != post else post
    return clean_generated_tags(result, company, source)


# Claim-shaped post types automatically ship with a card of their hook line (deterministic
# typography — no AI-image lottery, safe to run unattended). Since 21 Nov 2026 it is a 4:5 card
# in the author's look, signed with their photo, not the black 2.6:1 "tweet" strip that looked the
# same for every client. Since 22 Nov 2026 the daily post gets a picture by its job (_daily_picture, above); this card
# is what hot takes, predictions and stat reactions fall back to when there is none.
TWEET_CARD_TYPES = ("hot_take", "prediction", "stat_reaction")


# ── the daily post's picture, chosen by the post's job (22 Nov 2026 image-type audit) ───────────────────────────
# The evidence (studies + our 111 top posts + a judge proven on 42 labelled images): not a picture on every post, but
# the right one when it earns its place. The author's real photo wins reactions; teaching visuals (explainer sketch,
# checklist, notebook, before/after) win reposts; text only when no picture adds anything; never an AI photo of a
# person. AI-drawn pictures pass the words check and the craft judge (carousel.JUDGE_MIN) or fall back to an exact
# drawn card, and an author gets at most DAILY_AI_PER_WEEK of them, so no feed turns into "the AI account". Before this,
# 39 of 67 daily drafts (1-22 Nov) went out as text only, teaching posts included. DAILY_PICTURES=0 turns it off.
DAILY_PICTURES = os.getenv("DAILY_PICTURES", "1") != "0"
DAILY_AI_PER_WEEK = int(os.getenv("DAILY_AI_PER_WEEK", "3") or 3)
_AI_DRAWN = ("concept", "explainer", "notebook", "scene")
# 30 Nov 2026 (Rishav): AI pictures stay in the daily mix, made better rather than removed. Since the editorial cards
# (morning of 30 Nov) every daily picture was a drawn card; now an argument post tries the Idea picture again, with
# the new metaphor step and the judge's relevance check, inside DAILY_AI_PER_WEEK, and gets its card when the picture
# doesn't pass. DAILY_AI_PICTURES=0 goes back to cards only. DAILY_AI_PHOTO=1 also gives a story post with no photo
# of the author an AI photo of its moment (off: the 22 Nov rule was never an AI photo of a person in a daily post).
DAILY_AI_PICTURES = os.getenv("DAILY_AI_PICTURES", "1") != "0"
DAILY_AI_PHOTO = os.getenv("DAILY_AI_PHOTO", "0") == "1"

# Auto routing v2 (11 Dec 2026 card research; Rishav's go the same day). MagicPost's 88,550 posts, each measured
# against the same creator's own posts: the KIND of picture moves reach more than its polish. Real proof wins (real
# before/after +76%, a post screenshot +61%, +91% on opinion posts, a group photo +31%); text and quote cards lose
# 22-26%, question cards 28%, AI pictures 14%; on a lived story a text card does 38% worse than no picture at all.
# So in Auto: a story gets the author's real photo or nothing; no AI Idea picture or AI sketch (still made when asked
# for by name, and Sam's own template is untouched); no line on a card (quote, note, object or post card): an opinion
# gets their real photo when one fits, else goes out as text; and a drawn kind used in either of the last two drafts
# (shown or posted) isn't drawn again. AUTO_ROUTE=1 brings back the routing before this.
AUTO_ROUTE_V2 = os.getenv("AUTO_ROUTE", "2").strip() != "1"
# The post-style card for opinions (OPINION_POST_CARD=1). Off: as drawn today it is a line of text on a plain page
# (the -22% bucket), not the +61% screenshot of a real post; a "Picture" day still gets it.
OPINION_POST_CARD = os.getenv("OPINION_POST_CARD", "0") == "1"
_STORY_TYPES = ("personal_story", "origin_story", "behind_the_scenes", "client_result", "case_study", "lesson_learned")
_REAL_PICTURES = ("photo", "your_photo", "work", "upload", "album", "moment", "client", "then_now", "sketch_banner")
_LINE_KINDS = ("quote", "poster", "object", "quote_card", "statement_card", "note_card", "dark_note", "page_card",
               "object_quote")
ROTATE_LAST = 2
TEACHING_CARDS = os.getenv("TEACHING_CARDS", "1") != "0"   # daily_formats.teaching; 0 = the pictures before 28 Dec 2026


def _kind_key(fmt, kind, design=""):
    from visual_rotation import key
    return key(fmt, kind, design)


def _recent_kinds(company_id: str, n: int = ROTATE_LAST) -> list:
    """The picture kinds of the author's last n drafts, newest first ("text" for one without a picture): posted, shown,
    skipped, expired and held ones all count, since a person who never posts (CUSP seats approve by hand) still sees
    each morning's picture (11 Dec 2026: Rajeev got a compare card on 6 of his last 7 drafts, 1-11 Dec, because only
    posted pictures were remembered). A text draft moves the window on too (15 Dec 2026 audit: counting only pictured
    drafts kept a kind blocked for good, so one compare card was followed by text every day after)."""
    try:
        rows = db.post_log.find({"company_id": company_id,
                                 "status": {"$in": list(_DAILY_STATUSES) + ["held", "delivery_unknown", "publishing"]}},
                                {"_id": 0, "picture_format": 1, "picture_kind": 1, "picture_design": 1, "post_format": 1},
                                sort=[("timestamp", -1)], limit=n)
        return [_kind_key(r.get("picture_format"), r.get("picture_kind"), r.get("picture_design"))
                or ("carousel" if r.get("post_format") == "carousel" else "text") for r in rows]
    except Exception:
        return []


def _last_cards(company_id: str) -> dict:
    """The kinds of the author's latest comparison and cheat sheet, and the background of their latest picture, so the
    next teaching card is drawn another way (28 Dec 2026)."""
    def last(field, query):
        row = db.post_log.find_one({"company_id": company_id, "status": {"$ne": "failed"}, **query},
                                   {"_id": 0, field: 1}, sort=[("timestamp", -1)]) or {}
        return row.get(field) or ""
    try:
        return {"compare": last("picture_kind", {"picture_kind": {"$in": ["compare", "turn", "levels", "pair_matrix"]}}),
                "sheet": last("picture_kind", {"picture_format": "cheat_sheet"}),
                "band": last("picture_band", {"picture_band": {"$exists": True}})}
    except Exception:
        return {}


_OPINION_TYPES = ("hot_take", "prediction", "trend_reaction", "trend_commentary", "myth_vs_reality", "teardown",
                  "open_question", "stat_reaction", "expert_insight", "expert_insight_p")


def _is_question(line: str) -> bool:
    return str(line or "").strip().rstrip("\"'”’").endswith("?")


def _first_line_of(text: str) -> str:
    return next((l.strip() for l in str(text or "").splitlines() if l.strip()), "")


def _other_drawing(content: dict, company: dict, author, recent: list) -> tuple:
    """(png, meta) for another exact drawing of the same post, one the last drafts didn't use, or (None, {})."""
    import io
    import editorial
    compare = ("compare",) if editorial.COMPARE_CARDS == "2" else editorial.COMPARE_V3   # 16 Dec 2026 compare cards
    # Use only populated alternatives that can explain this post's argument.
    shape = content.get("post_shape")
    candidates = []
    if editorial._framework(content) or (shape in ("list","mechanism","self_check","journey") and len(editorial._items(content)) >= 3):
        candidates.append("list")
    if shape == "contrast" and not editorial._framework(content):
        candidates.extend(compare)
    if shape == "stat" and content.get("dg_number"):
        candidates.append("stat")
    for layout in candidates:
        if layout in recent and layout not in ("list", "myth"):
            continue
        try:
            img, got = editorial.render(content, company, author=author, layout=layout)
        except Exception:
            continue
        if img is not None and got == layout:   # render falls back to a quote card when the post has no words for it
            design = img.info.get("guide_design") or img.info.get("guide_layout") or img.info.get("myth_design", "")
            if _kind_key("editorial", layout, design) in recent:
                continue
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue(), {"format": "editorial", "kind": layout, "theme": "",
                                    "design": design, "alt": img.info.get("guide_alt", ""),
                                    "band": "dark" if layout=="stat" or (layout=="myth" and design not in ("markup","signature")) else "paper"}
    return None, {}


def _ai_pictures_this_week(company_id: str) -> int:
    """AI-drawn daily pictures in the last 7 days, from the run log (every run writes it; a profile that posts straight
    away never makes a queue item)."""
    since = (datetime.now() - timedelta(days=7)).isoformat()
    return db.post_log.count_documents({"company_id": company_id, "timestamp": {"$gte": since},
                                        "status": {"$ne": "failed"}, "picture_format": {"$in": list(_AI_DRAWN)}})


def _last_daily_picture(company_id: str) -> tuple:
    """(format, kind) of the author's last picture that went out on LinkedIn, so today's isn't the same kind. Only
    posted ones (2 Dec 2026): a draft replaced unanswered never reached a reader, and counting it let Sujata's
    explainer sketch follow the explainer she had posted the day before."""
    p = db.post_log.find_one({"company_id": company_id, "status": "posted", "picture_format": {"$exists": True}},
                             {"_id": 0, "picture_format": 1, "picture_kind": 1}, sort=[("timestamp", -1)]) or {}
    return p.get("picture_format", ""), p.get("picture_kind", "")


def _recent_bands(company_id: str, n: int = 4) -> list:
    """The backgrounds of the author's last few daily pictures, newest first."""
    try:
        rows = db.post_log.find({"company_id": company_id, "picture_band": {"$exists": True}, "status": "posted"},
                                {"_id": 0, "picture_band": 1}, sort=[("timestamp", -1)], limit=n)
        return [r.get("picture_band", "") for r in rows]
    except Exception:
        return []


HANDWRITTEN_PER_MONTH = int(os.getenv("HANDWRITTEN_PER_MONTH", "2"))
# This week's moment with 2+ photos goes out as one post with up to MULTI_IMAGE_MAX of them (2 Dec 2026: multi-image
# was the strongest format in the creator study, 1.37x). MULTI_IMAGE=0: the first photo only, as before.
MULTI_IMAGE = os.getenv("MULTI_IMAGE", "1") != "0"
MULTI_IMAGE_MAX = 4


def _photo_jpeg(img, long_side: int = 1600) -> bytes:
    """A photo as it is (no crop), its long side at most long_side, as JPEG."""
    import io
    im = img.convert("RGB")
    s = min(1.0, long_side / max(im.size))
    if s < 1:
        im = im.resize((round(im.width * s), round(im.height * s)))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88)
    return buf.getvalue()

# Fewer weak pictures (2 Dec 2026 growth plan, visual rule 3): a text card goes on a post only when the post builds to
# one quotable line (post_shape "claim"). An argument, an explanation or advice with nothing to draw and no photo of the
# author goes out as text: a quote card got 25% fewer views than the same kind of post with no picture (MagicPost,
# 88,550 posts), while a lived, quotable line on a card was among the best pictures in our creator study.
# TEXT_ONLY_WHEN_WEAK=0 brings back a card on every post.
TEXT_ONLY_WHEN_WEAK = os.getenv("TEXT_ONLY_WHEN_WEAK", "1") != "0"
_LINE_CARDS = ("quote", "poster", "quote_card", "statement_card", "note_card", "dark_note", "tweet_card", "page_card")


def _weak_picture(meta: dict, content: dict) -> bool:
    """The picture is only a text card and the post has no quotable line to put on one."""
    kind = meta.get("kind") if meta.get("format") == "editorial" else (meta.get("format") or content.get("format"))
    return kind in _LINE_CARDS and (content.get("post_shape") or "").lower() != "claim"


def _turns_this_month(company_id: str) -> int:
    """The two-line card is striking once and a template the third time: at most one a month (28 Dec 2026 audit)."""
    since = (datetime.now() - timedelta(days=30)).isoformat()
    return db.post_log.count_documents({"company_id": company_id, "timestamp": {"$gte": since},
                                        "status": {"$ne": "failed"}, "picture_kind": "turn"})


def _notes_this_month(company_id: str) -> int:
    since = (datetime.now() - timedelta(days=30)).isoformat()
    return db.post_log.count_documents({"company_id": company_id, "timestamp": {"$gte": since},
                                        "status": {"$ne": "failed"}, "picture_format": "note_card"})


def _daily_picture(post_text: str, company: dict, post_type: str = "") -> dict | None:
    """{png, format, kind, alt} for today's post, or None: the post goes out as text (fail-open, never blocks a post).
    post_type: the day's type key (personal_story, hot_take...); a story type gets a real photo or nothing."""
    try:
        import carousel as C
        import author_photos
        # This week's captured moment (trust day): its first photo, clean, full frame (2 Dec 2026)
        if company.get("_moment_id"):
            try:
                import io
                import capture
                mo = capture._col().find_one({"id": company["_moment_id"]}, {"_id": 0})
                pics = capture.moment_images(mo, k=MULTI_IMAGE_MAX if MULTI_IMAGE else 1) if mo else []
                if pics:
                    buf = io.BytesIO()
                    C._portrait_crop(pics[0]).save(buf, format="PNG")
                    first = next((l.strip() for l in post_text.splitlines() if l.strip()), "")
                    # 2+ photos: the rest go with it, as they are, in the order they were added
                    extra = [_photo_jpeg(p) for p in pics[1:MULTI_IMAGE_MAX]] if MULTI_IMAGE else []
                    return {"png": buf.getvalue(), "format": "your_photo", "kind": "moment", "band": "photo",
                            "alt": (first or "photo")[:200], "extra": extra}
            except Exception as e:
                logger.warning(f"[Autonomous] moment photo skipped: {e}")
        # A proof day built on a client's words (shared with their OK): those words on the client card (2 Dec 2026)
        if company.get("_client_note_id"):
            try:
                import io
                import editorial
                cn = next((n for n in company.get("author_notes") or [] if n.get("id") == company["_client_note_id"]), None)
                if cn and cn.get("client_ok") and cn.get("client_words"):
                    author = li.author_for_profile(company, company.get("user_id", ""))
                    im = editorial.client_card(cn["client_words"], cn.get("client_who", ""), company, author=author)
                    if im is not None:
                        buf = io.BytesIO()
                        im.save(buf, format="PNG")
                        who = cn.get("client_who") or "a client"
                        return {"png": buf.getvalue(), "format": "client", "kind": "client", "band": "paper",
                                "alt": f"A message from {who}: {cn['client_words']}"[:200],
                                "line": cn["client_words"], "who": cn.get("client_who", "")}
            except Exception as e:
                logger.warning(f"[Autonomous] client card skipped: {e}")
        # The post is about the author's own campaign, award or team, and we hold a real picture of it: that picture,
        # as it is (1 Dec 2026, work_media), before anything is drawn
        try:
            import io
            import work_media
            # A real before and after the author uploaded, about what this post names (18 Dec 2026): the strongest
            # picture there is (+76% for real pairs), drawn as a "condition report" for every profile that has one
            try:
                pair = work_media.match_pair(company, post_text)
                if pair and all(pair):
                    import cards_report
                    im = cards_report.before_after(pair[0], pair[1], company, post_text)
                    if im is not None:
                        buf = io.BytesIO()
                        im.save(buf, format="PNG")
                        for d in pair:
                            work_media.mark_used(d)
                        return {"png": buf.getvalue(), "format": "work", "kind": "before_after", "band": "photo",
                                "alt": ("Before and after: " + (pair[1].get("note") or pair[0].get("note") or ""))[:200]}
            except Exception as e:
                logger.warning(f"[Autonomous] before/after skipped: {e}")
            # The Report look (18 Dec 2026): three or more of their pictures fit the post, so all of them, as one
            # "image register" (cards_report.collage); one picture goes out as it is, below
            try:
                import deck_report
                if deck_report.on(company):
                    many = work_media.match_many(company, post_text, 4)
                    # one project only: every picture shares the first one's tag (Maddiee's "Domino's" set). Untagged
                    # team pictures come from different days (a trip, a pickleball poster, an office selfie), so a team
                    # post keeps its one best picture
                    lead = next(iter(many[0].get("tags") or []), "") if many else ""
                    many = [d for d in many if lead and lead in (d.get("tags") or [])]
                    if len(many) >= 3:
                        import cards_report
                        im = cards_report.collage(many, company, post_text)
                        if im is not None:
                            buf = io.BytesIO()
                            im.save(buf, format="PNG")
                            for d in many:
                                work_media.mark_used(d)
                            return {"png": buf.getvalue(), "format": "work", "kind": "collage", "band": "photo",
                                    "alt": "; ".join((d.get("note") or "") for d in many)[:200] or "the author's work"}
            except Exception as e:
                logger.warning(f"[Autonomous] work collage skipped: {e}")
            wm = work_media.match(company, post_text)
            if wm is not None and wm.get("kind") == "screenshot":
                # real proof (a client's message, a review, a result): hung as "The exhibit" on the Report look
                # (cards_report.proof, 18 Dec 2026); everyone else posts the screenshot as it is, below
                try:
                    import deck_report
                    if deck_report.on(company):
                        import cards_report
                        im = cards_report.proof(wm, company, post_text)
                        if im is not None:
                            buf = io.BytesIO()
                            im.save(buf, format="PNG")
                            work_media.mark_used(wm)
                            return {"png": buf.getvalue(), "format": "work", "kind": "proof", "band": "photo",
                                    "alt": (wm.get("note") or "A screenshot from the author's own records")[:200]}
                except Exception as e:
                    logger.warning(f"[Autonomous] proof exhibit skipped: {e}")
            if wm is not None:
                im = work_media.picture(wm)
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                work_media.mark_used(wm)
                first = next((l.strip() for l in post_text.splitlines() if l.strip()), "")
                tags = ", ".join(wm.get("tags") or [])
                return {"png": buf.getvalue(), "format": "work", "kind": wm.get("kind", ""), "band": "photo",
                        "alt": ((wm.get("note") or "") + (f" ({tags})" if tags else "") or first or "post picture")[:200]}
        except Exception as e:
            logger.warning(f"[Autonomous] work picture skipped: {e}")
        # The post names one of their albums (an event, a team day, from Settings, Photos): those photos together,
        # as one multi-photo post (2 Dec 2026). Never another event's photos: album_for needs a name the post uses.
        try:
            import io
            cap, album = author_photos.album_for(company, post_text, k=MULTI_IMAGE_MAX)
            if album:
                buf = io.BytesIO()
                C._portrait_crop(album[0]).save(buf, format="PNG")
                return {"png": buf.getvalue(), "format": "your_photo", "kind": "album", "band": "photo",
                        "alt": cap[:200], "extra": [_photo_jpeg(p) for p in album[1:]] if MULTI_IMAGE else []}
        except Exception as e:
            logger.warning(f"[Autonomous] album skipped: {e}")
        # The author's own picture template (sketch_banner.py, 2 Dec 2026: MB Sam's standard image), after their real
        # photos and before anything generic; when it can't be made, the usual picture below
        try:
            import sketch_banner
            if sketch_banner.template_of(company):
                # their chosen standard picture, kept even when the scores are low (5 Dec 2026, Rishav for Sam); the
                # usual picture only when no drawing passed the blocker check at all, so a morning draft never goes empty
                own = sketch_banner.make(post_text, company, keep_best=True)
                if own:
                    return own
                logger.info(f"[Autonomous] {company.get('id')}: own template not drawn, usual picture instead")
        except Exception as e:
            logger.warning(f"[Autonomous] own template skipped: {e}")
        has_photos = author_photos.count(company.get("id", "")) > 0
        # Their choice in Settings: a card of the opening line on days with no matching photo or proof. A lived story
        # still gets their photo (below), and a question is no line for a card.
        if (company.get("card_prefer") in hook_card.STYLES and not (post_type in _STORY_TYPES and has_photos)
                and not hook_card.opening(post_text).endswith("?")):
            try:
                pic = hook_card.make(post_text, company, li.author_for_profile(company, company.get("user_id", "")))
                if pic:
                    return pic
            except Exception:
                logger.exception("[Autonomous] hook card unavailable")
        last_fmt, last_kind = _last_daily_picture(company.get("id", ""))
        subject = {**company, "last_picture_format": last_fmt or company.get("last_picture_format", ""),
                   "last_picture_kind": last_kind if last_fmt else company.get("last_picture_kind", ""),
                   "recent_bands": _recent_bands(company.get("id", ""))}
        if AUTO_ROUTE_V2 and post_type in _STORY_TYPES and not has_photos:
            return None   # a story with no photo of them goes out as text: no planner call for it (15 Dec 2026 audit)
        if AUTO_ROUTE_V2 and post_type not in _STORY_TYPES and not company.get("card_prefer"):
            import daily_formats
            matched = daily_formats.automatic(
                post_text, company, _recent_kinds(company.get("id", "")),
                lambda: li.author_for_profile(company, company.get("user_id", "")))
            if matched:
                return matched
        # Auto never draws an Idea picture, so its two-plan brief isn't asked for (28 Dec 2026)
        content = C.generate_ai_image_post(post_text, company=subject, has_photos=has_photos, idea_plans=not AUTO_ROUTE_V2)
        if content.get("post_shape") == "journey":   # how they got here: then and now, when the library has both
            try:
                then_img, year, now_img = author_photos.then_now(company)
                if then_img is not None and now_img is not None:
                    import io
                    import editorial
                    im = editorial.then_now_card(then_img, year, now_img, company,
                                                 author=li.author_for_profile(company, company.get("user_id", "")))
                    buf = io.BytesIO()
                    im.save(buf, format="PNG")
                    return {"png": buf.getvalue(), "format": "then_now", "kind": "then_now", "band": "photo",
                            "alt": f"Then{f' ({year})' if year else ''} and now"}
            except Exception as e:
                logger.warning(f"[Autonomous] then/now skipped: {e}")
        story = content.get("post_shape") == "moment" or (AUTO_ROUTE_V2 and post_type in _STORY_TYPES)
        story_only = story and not has_photos
        if AUTO_ROUTE_V2 and story:
            if not has_photos:
                return None   # a story with no photo of them goes out as text
            # their photo, clean and full frame, or nothing: never a card or a drawing on a lived story
            content.update(format="your_photo", _post_text=post_text)
            meta: dict = {}
            png = C.render_ai_image_png(content, company, author=li.author_for_profile(company, company.get("user_id", "")),
                                        meta=meta)
            if not png or meta.get("format") != "your_photo":
                return None
            first = next((l.strip() for l in post_text.splitlines() if l.strip()), "")
            return {"line": "", "png": png, "format": "your_photo", "kind": "photo", "band": "photo",
                    "alt": (meta.get("alt") or first or "photo")[:200]}
        if story_only:
            if not (DAILY_AI_PICTURES and DAILY_AI_PHOTO
                    and _ai_pictures_this_week(company.get("id", "")) < DAILY_AI_PER_WEEK):
                return None   # a story: the author's real photo or nothing; a card adds nothing to a moment
            content["format"] = "scene"   # an AI photo of the story's moment, made from the post, or nothing
        if AUTO_ROUTE_V2:   # the hand-lettered ladder is retired (28 Dec 2026 audit: 3 of 10, its labels unreadable on a phone)
            content["dg_levels"] = []
            if content.get("diagram_kind") == "ladder":
                steps = content.get("dg_items") or []
                content.update({"diagram_kind": "steps"} if len(steps) >= 3 else {"format": "note_card", "diagram_kind": ""})
        # A teaching draft: a cheat sheet or a side-by-side table (28 Dec 2026). Their real photo, their own named
        # framework, a chart of their numbers and a myth keep the card made for them.
        own_card = (content.get("format") == "your_photo" or content.get("fw_name") or content.get("compare_kind") == "myth"
                    or content.get("diagram_kind") in ("chart", "line", "share", "stat", "change"))
        if AUTO_ROUTE_V2 and TEACHING_CARDS and not own_card and not company.get("card_prefer"):
            import daily_formats
            made = daily_formats.teaching(post_text, company, post_type, (content.get("post_shape") or "").lower(),
                                          _recent_kinds(company.get("id", "")), _last_cards(company.get("id", "")),
                                          lambda: li.author_for_profile(company, company.get("user_id", "")))
            if made:
                return made
        fmt = content.get("format")
        if AUTO_ROUTE_V2 and fmt in ("concept", "scene", "explainer", "notebook"):
            # No AI picture in Auto (Idea picture, sketch or notebook): the same point drawn exactly on the editorial
            # cards, a compare for two columns and a list for 3+ steps. The chooser reads the post's shape, so the
            # shape is set to match (15 Dec 2026 audit: the plan was rewritten as a diagram the chooser never read,
            # and a how-it-works post with two ready columns went out as text). Else a line card at most, which the
            # rule below turns into text.
            if fmt == "explainer":
                content["_local_explainer"] = True
            items = content.get("dg_items") or content.get("nb_items") or []
            if ((len(content.get("dg_left") or []) >= 2 and len(content.get("dg_right") or []) >= 2)
                    or (content.get("compare_kind") == "myth" and content.get("mr_myth") and content.get("mr_reality"))
                    or (content.get("turn_a") and content.get("turn_b"))):     # 16 Dec 2026: the compare cards' pair
                content.update(format="note_card", post_shape="contrast")
            elif len(items) >= 3:
                content.update(format="note_card", post_shape="list", dg_items=items[:6])
            else:
                content["format"] = "note_card"
            fmt = content["format"]
        if fmt == "note_card" and _notes_this_month(company.get("id", "")) >= HANDWRITTEN_PER_MONTH:
            # the handwritten note is a rare signal in top creators' feeds (a median 3% of their pictures): at most
            # twice a month, then the dark typed note (22 Nov 2026 variety research)
            content["format"] = fmt = "dark_note"
        if fmt in _AI_DRAWN and _ai_pictures_this_week(company.get("id", "")) >= DAILY_AI_PER_WEEK:
            # this week's AI pictures are used: the same point on an exact card Voyce draws
            if fmt == "notebook" and len(content.get("dg_levels") or []) >= 3:
                content.update(format="diagram", diagram_kind="ladder")
            elif fmt == "notebook" and len(content.get("dg_pairs") or []) >= 3:
                content.update(format="diagram", diagram_kind="pairs")
            elif fmt == "notebook" and len(content.get("nb_items") or []) >= 3:
                content.update(format="diagram", diagram_kind="steps", dg_title=content.get("dg_title") or content.get("nb_title", ""),
                               dg_items=content.get("dg_items") or content.get("nb_items") or [])
            elif fmt == "explainer" and content.get("dg_left") and content.get("dg_right"):
                content.update(format="diagram", diagram_kind="compare")
            elif content.get("card_headline") and not story_only:
                content["format"] = C._LINE_CARD          # the handwritten note (statement card with NOTE_CARD=0)
            else:
                return None
        author = li.author_for_profile(company, company.get("user_id", ""))
        # an Idea picture or a story photo is drawn as itself (the editorial cards would otherwise take the post)
        want_ai = content.get("format") if (DAILY_AI_PICTURES and content.get("format") in ("concept", "scene")) else ""
        if want_ai:
            content["forced"] = True
        content["_post_text"] = post_text   # the photo fit check reads the post itself
        if AUTO_ROUTE_V2:
            recent = _recent_kinds(company.get("id", ""))
            company = {**company, "_recent_visuals": recent}
        meta: dict = {}
        png = C.render_ai_image_png(content, company, author=author, meta=meta)
        if want_ai and meta.get("format") != want_ai:
            # the AI picture didn't pass its checks: a story goes out as text, anything else gets its drawn card
            if story_only:
                return None
            content["forced"] = False
            meta = {}
            png = C.render_ai_image_png(content, company, author=author, meta=meta)
        if not png:
            return None
        if AUTO_ROUTE_V2:
            got = _kind_key(meta.get("format"), meta.get("kind"), meta.get("design"))
            if got not in _REAL_PICTURES:
                if got in _LINE_KINDS or got == "tweet_card":
                    # a line on a card: only on an opinion, as the post-style card, never a question, never twice running
                    opinion = ((content.get("post_shape") or "").lower() in ("claim", "argument")
                               or post_type in _OPINION_TYPES)
                    words = (content.get("tweet_text") or content.get("card_headline") or content.get("key_line") or "")
                    if (not OPINION_POST_CARD or not opinion or _is_question(_first_line_of(words))
                            or "tweet_card" in recent):
                        logger.info(f"[Autonomous] {company.get('id')}: no card for this post ({got}); it goes out as text")
                        return None
                    if got != "tweet_card":
                        meta = {}
                        png = C.render_ai_image_png({**content, "format": "tweet_card", "forced": True}, company,
                                                    author=author, meta=meta)
                        if not png or meta.get("format") != "tweet_card":
                            return None
                elif got == "turn" and _turns_this_month(company.get("id", "")):
                    logger.info(f"[Autonomous] {company.get('id')}: a two-line card already this month; text")
                    return None
                elif got in recent:
                    png, meta = _other_drawing(content, company, author, recent)
                    if not png:
                        logger.info(f"[Autonomous] {company.get('id')}: {got} again and nothing else to draw; text")
                        return None
        elif TEXT_ONLY_WHEN_WEAK and _weak_picture(meta, content):
            logger.info(f"[Autonomous] {company.get('id')}: only a text card for a {content.get('post_shape') or 'shapeless'} "
                        "post; it goes out as text")
            return None
        first = next((l.strip() for l in post_text.splitlines() if l.strip()), "")
        line = ""
        if meta.get("format") == "editorial" and meta.get("kind") in ("quote", "object"):
            import editorial
            line = editorial._headline(content)   # the words on the card, for editing them on the review page
        return {"line": line, "png": png, "format": meta.get("format") or content.get("format", ""), "kind": meta.get("kind", ""),
                "design": meta.get("design", ""),
                "band": C.picture_band(meta, content, company),
                "alt": (meta.get("alt") or content.get("alt_text") or first or "post picture")[:300]}
    except Exception as e:
        logger.warning(f"[Autonomous] daily picture failed, posting text: {e}")
        return None


def _tweet_card_for(post_text: str, company: dict, meta: dict | None = None):
    """Render the post's hook line as the post's card PNG: a handwritten note (22 Nov 2026: the tweet-screenshot card
    was the weakest single-line picture; NOTE_CARD=0 brings it back). Fail-open: any problem -> None and the post
    ships as plain text."""
    try:
        import carousel as C
        hook = next((l.strip() for l in post_text.splitlines() if l.strip()), "")
        if not (10 <= len(hook) <= 180):
            return None
        # The account it posts as: its LinkedIn name and photo, else the profile name
        author = li.author_for_profile(company, company.get("user_id", ""))
        if AUTO_ROUTE_V2:
            # the post-style card, never a quote card (11 Dec 2026 routing; see AUTO_ROUTE_V2), and never a question
            # on it (question cards -28%): the post's first statement instead (15 Dec 2026 audit)
            if _is_question(hook):
                hook = next((l.strip() for l in post_text.splitlines()
                             if 10 <= len(l.strip()) <= 180 and not _is_question(l)), hook)
            m = {} if meta is None else meta
            return C.render_ai_image_png({"format": "tweet_card", "card_headline": hook, "post_shape": "claim",
                                          "forced": True}, company, author=author, meta=m)
        if C.CARD_FAMILY_EDITORIAL or (C.NOTE_CARD and len(hook.split()) <= 30):
            # editorial: the line on the author's quote card, or on their photo (30 Nov 2026)
            m = {} if meta is None else meta
            png = C.render_ai_image_png({"format": "note_card", "card_headline": hook, "post_shape": "claim"}, company,
                                        author=author, meta=m)
            if m.get("format") == "editorial" and m.get("kind") in ("quote", "object"):
                m["line"] = hook   # the words on the card, for the review page
            return png
        return C.render_statement_card_png(hook, company, author=author)
    except Exception as e:
        logger.warning(f"[Autonomous] card render failed, posting plain text: {e}")
        return None


# The last few drafts' shape, so today's is built differently (21 Nov 2026 audit: across 45 drafts, a
# "this week" move in 33, a list in 27, a closing question in 23, a mirrored two-line closer in about half).
_STOCK_OBJECTION = re.compile(r"\b(obvious|fair) objection\b|\bsome will say\b|\bI don'?t buy it\b|"
                              r"\bI'?d push back\b|\bI know this is controversial\b", re.I)
_LIST_LINE = re.compile(r"^\s*(\d{1,2}[.)]|\d️⃣|[✔✅•→▪◆-])\s*\S")


def _statements(text: str) -> list[str]:
    return [ln.strip() for ln in str(text or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def _closing_statement(text: str) -> str:
    """The post's last line that isn't a question or hashtags: where its takeaway sits."""
    for ln in reversed(_statements(text)):
        if not ln.endswith("?"):
            return ln
    return ""


def is_mirrored_closer(line: str) -> bool:
    """Two short sentences set against each other: "Code is getting cheaper to move. Knowing what it's for
    isn't." / "Moving data is the easy part. Agreeing what it means is the architecture." """
    parts = [p for p in re.split(r"(?<=[.!])\s+", (line or "").strip()) if p]
    if len(parts) != 2 or any(len(p.split()) > 14 for p in parts):
        return False
    first, second = parts
    return bool(re.search(r"n't\b|\b(not|never|only|real|actually|still|just|always)\b", second, re.I)
                or re.search(r"\b(easy|easier|cheap|cheaper|simple|hard|harder)\b", first, re.I))


def recent_shape(texts: list[str]) -> dict:
    """How a set of drafts was built: how many had a list, "this week", a closing question, a mirrored
    closer, a stock objection."""
    def ends_on_question(t):
        s = _statements(t)
        return bool(s) and s[-1].endswith("?")
    return {
        "n": len(texts),
        "lists": sum(sum(bool(_LIST_LINE.match(ln)) for ln in str(t).splitlines()) >= 3 for t in texts),
        "this_week": sum(bool(re.search(r"\bthis week\b|\byour move\b", str(t), re.I)) for t in texts),
        "questions": sum(ends_on_question(t) for t in texts),
        "mirrored": sum(is_mirrored_closer(_closing_statement(t)) for t in texts),
        "before_next": sum(before_next_ending(t) for t in texts),
        "objections": sum(bool(_STOCK_OBJECTION.search(str(t))) for t in texts),
    }


def _variety_block(company: dict, n: int = 4, post_type: str = "") -> str:
    """Tell the writer how this author's last few drafts were built, and what to do differently today."""
    try:
        texts = [e.get("post_text", "") for e in db.post_log.find(
            {"company_id": company.get("id", ""), "post_format": {"$ne": "carousel"}, "post_text": {"$ne": ""}},
            {"_id": 0, "post_text": 1}).sort("timestamp", -1).limit(n)]
    except Exception:
        logger.exception("[Variety] could not read recent drafts")
        return ""
    if len(texts) < 2:
        return ""
    s = recent_shape(texts)
    todo = []
    # Rules that ask for a checklist in every post ("each item starting with ✔") win: told "no list this time,
    # unless the author's rules require one", the writer still dropped Rajeev's (22 Nov 2026)
    list_required = bool(re.search(r"checklist|each item start|✔|☑", author_rules(company), re.I))
    if s["lists"] >= 2 and not list_required:
        todo.append("No list this time: connected short paragraphs (unless the author's own rules require a list).")
    if s["this_week"] >= 2:
        todo.append('Don\'t write "this week" or "your move". If a practical step is needed, say what to do and when '
                    'it naturally happens.')
    # not for a post whose job is the question (ending_guidance asks those to end on one)
    if s["questions"] >= 2 and company.get("goal") != "network" and post_type != "open_question":
        todo.append("End on a statement, not a question (unless the author's own rules require a closing question).")
    if s["mirrored"]:
        todo.append("Don't end on a two-sentence contrast: end on one plain sentence, a concrete detail or a decision.")
    if s["before_next"]:
        todo.append('Don\'t end on an instruction ("Before your next...", "Next time you..."): the last drafts did.')
    if s["objections"]:
        todo.append("No staged objection.")
    if not todo:
        return ""
    return (f"\n\nHOW THIS AUTHOR'S LAST {s['n']} DRAFTS WERE BUILT: {s['lists']} had a list, {s['this_week']} said "
            f"\"this week\", {s['questions']} ended on a question, {s['mirrored']} ended on a two-sentence contrast. "
            "Their followers would see a template, so build this one differently:\n" + "\n".join(f"- {t}" for t in todo))


def _recent_ideas_block(company: dict, n: int = 12, days: int = 30) -> str:
    """What the author posted or was sent lately, so today's post doesn't say it again (2 Dec 2026: Sujata posted
    "confidence grows like a garden: soil, sunlight, water" on 1 Dec, and the next draft told it again with a tray of
    soil). _variety_block covers how drafts are built; this covers what they said. It was the last 3 posted ones, which
    is three days for someone who posts daily: Sam's 24 Dec draft argued his 10 Dec post again (28 Dec 2026)."""
    try:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        rows = list(db.post_log.find({"company_id": company.get("id", ""), "timestamp": {"$gte": since},
                                      "post_text": {"$nin": ["", None]}}, {"_id": 0, "timestamp": 1, "post_text": 1})
                    .sort("timestamp", -1).limit(n))
    except Exception:
        return ""
    lines = []
    for r in rows:
        gist = " ".join(_statements(r.get("post_text", "")))
        if gist:
            lines.append(f'- {str(r.get("timestamp", ""))[:10]}: "{gist[:220]}{"..." if len(gist) > 220 else ""}"')
    if not lines:
        return ""
    return ("\n\nWHAT THIS AUTHOR POSTED OR WAS SENT RECENTLY (they have read every one). Don't say it again: not the same "
            "idea, not the same metaphor or image, not the same example or story. Today's post takes a different angle "
            "and a different picture of it:\n" + "\n".join(lines))


# ── A story is told, not taught (28 Dec 2026) ───────────────────────────────────────────────────────────────────
# 31 story drafts of December: a typical 58-word note came back as 234 words, three quarters of it general advice; 18
# ended "Before your next..."; 6 had that week's news bolted on. In a blind test a reader called the Voyce draft the
# AI-sounding one 18 times in 24. Written from the same notes with this brief, 8 in 19, closer to the person's own posts
# 27 times in 38, and as likely to be answered. So a story post skips the article prompts, the news and the editor
# (whose rules make every post one voice); the fact check still reads it.
TOLD_TYPES = ("personal_story", "lesson_learned", "behind_the_scenes", "origin_story", "client_result")
TOLD_KINDS = ("experience", "achievement", "client", "data")
STORY_LIGHT = os.getenv("STORY_LIGHT", "1") != "0"
STORY_BRIEF = """Write {name}'s next LinkedIn post from the note below. It is a real thing from their own life or work, told by them.

THE NOTE IS THE POST.
- Tell what happened, in the order it happened, with the people, places, numbers and words the note gives. Say what it
  meant to them only if the note says so.
- About {n} words. That is the size of the material: stop when it is told. Never fill up with general advice, how the
  industry works, steps for the reader, or a second example.
- No news, no study, no company the note doesn't name.
- Don't turn it into a lesson for the reader. If the note states what it taught them, say that in one plain sentence.
- First line: the moment itself, or the fact that makes it unusual, said plainly. Not a paradox, not a saying.
- Last line: a thank-you if the note has someone to thank, or one easy question the reader can answer from their own
  life about the same kind of moment, or simply the last thing that happened. Never "Before your next...", never
  "Thoughts?", never a quotable saying.
- Add nothing: no feeling, person, quote, result, place or time the note doesn't give. If the note doesn't say whether
  someone is a man or a woman, write "they" or name their role.
- If the note quotes someone, quote those words exactly, once.

THE MANNER comes from their own posts: how warm they are, how they join sentences, their emojis and exclamation marks if
they use them, how they lay out lines, their hashtags. Take the manner, never the words or the mistakes.
{context}{posts}{rules}{avoid}

THE NOTE:
{note}

Return only the post."""
_GENDERED = re.compile(r"\b(?:he|she|his|her|hers|him|himself|herself)\b", re.I)


def is_told(company: dict, note: dict | None, post_type: str) -> bool:
    return bool(STORY_LIGHT and note and company.get("profile_type") == "personal" and post_type in TOLD_TYPES
                and note.get("kind") in TOLD_KINDS and not company.get("_thanks"))


def story_prompt(company: dict, note: dict, openings: list | None = None) -> str:
    """The whole prompt for a story post: the note, how they write, their rules, and nothing else."""
    own = [p[:1500] for p in voice_examples(company)[:5]]
    rules = author_rules(company).strip()
    about = ", ".join(x for x in (str(company.get("designation") or "").strip(), str(company.get("industry") or "").strip()) if x)
    words = len(str(note.get("text") or "").split())
    return STORY_BRIEF.format(
        name=company["name"], n=max(50, min(220, 2 * words)), note=str(note.get("text") or "")[:notes_mod.DAY_NOTE_CHARS],
        context=f"\nWho they are, for your understanding only: {about[:300]}\n" if about else "",
        posts=("\nTHEIR POSTS:\n\n" + "\n\n---\n\n".join(own) + "\n") if own else "",
        rules=(f"\nTHEIR WRITTEN RULES (these come first, except that a rule asking for a tip, a step or a takeaway is about "
               f"advice posts, not this one):\n{rules[:8000]}\n") if rules else "",
        avoid=(("\nTheir recent first lines, to open differently from:\n" + "\n".join(f"- {o}" for o in openings[:8]) + "\n")
               if openings else "") + _turned_down(company))


def _turned_down(company: dict) -> str:
    import draft_feedback
    said = draft_feedback.writer_block(company) if company.get("id") else ""
    return said.lstrip("\n") and "\n" + said.lstrip("\n") + "\n"


def told_issue(post: str, note_text: str) -> str:
    """What a story post can't go out with, checked in code: a he or she the note never gave (a customer corrected
    "He has 15 years" to "She has 15+"), and the ending every author got."""
    if _GENDERED.search(re.sub(r'"[^"]*"|“[^”]*”', "", post)) and not _GENDERED.search(note_text or ""):
        return "It says he or she, and the note doesn't. Use their name, role or \"they\"."
    if before_next_ending(post):
        return "It ends on \"Before your next...\". End on the last thing that happened, a thank-you or an easy question."
    return ""


def before_next_ending(text: str) -> bool:
    """The closing instruction nine authors shared: "Before your next...", "Before you...", "Next time you..."."""
    last = _statements(text)[-2:]
    return any(re.match(r"(?:so |and )?(?:before (?:your|you|the|any|we|a)\b|(?:the )?next time you\b)", ln.lower()) for ln in last)


def _write_told(company: dict, note: dict, report: dict | None) -> str:
    """A story post: written from the note, checked against it, rewritten once with the reason when it fails."""
    material = str(note.get("text") or "")[:notes_mod.DAY_NOTE_CHARS]
    prompt = story_prompt(company, note, _openings_to_avoid(company))
    author = _author_record(company, note)
    finish = lambda t: clean_generated_tags(_format_linkedin_post(uncopy(_strip_markdown(t or ""), company)), company, material)
    best, verdict = "", {}
    for attempt in range(2):
        again = (f"\n\nYOUR LAST DRAFT:\n{best}\n\nWHAT WAS WRONG: {verdict.get('reason', '')}\nWrite it again without that. "
                 "Cut what the note doesn't support; a shorter post is fine.") if attempt else ""
        post = finish(llm_generate(prompt + again, max_tokens=1024, temperature=0.9))
        if report is not None:
            import llm as _llm_mod
            report["model"] = getattr(_llm_mod, "last_model", "")
        issue = told_issue(post, material)
        v = {"score": 3, "passes": False, "reason": issue} if issue else _value_gate(
            post, company["industry"], "", author_context=author, day_note=material, told=True)
        if not best or v.get("passes") or v.get("score", 0) >= verdict.get("score", 0):
            best, verdict = post, v
        if v.get("passes") or v.get("unavailable"):
            break
    if report is not None:
        report.update({"passed": bool(verdict.get("passes")), "unavailable": bool(verdict.get("unavailable")), "told": True,
                       "score": verdict.get("score"), "reason": verdict.get("reason", ""), "note_id": note["id"]})
    if company.get("id"):
        notes_mod.mark_used(company["id"], note["id"])
    return drop_author_furniture(best, company)


def generate_autonomous_post(company: dict, news_context: str, post_type: str,
                             gate_context: str | None = None, report: dict | None = None,
                             use_note: bool = True) -> str:
    """Write one post. gate_context is what the fact check may treat as true
    (defaults to news_context); pass a dict as `report` to learn whether the
    returned post actually passed — unattended runs must not publish one that didn't."""
    is_personal = company.get("profile_type") == "personal"
    industry    = company["industry"]

    prompts  = PERSONAL_PROMPTS if is_personal else COMPANY_PROMPTS
    template = prompts[post_type]
    # Today's note is chosen first: a post built on one note must not see the others. News-led types
    # write from the news and the author's voice, with no note (a story welded to an unrelated news hook
    # was the other half of Thahseen's complaint); note-led types get a note whose kind fits the type.
    # "Use it today" (_force_note_id) wins on any type.
    note = None
    if use_note and (company.get("_force_note_id") or post_type not in NEWS_LED_TYPES):
        note = notes_mod.pick(company, kinds=NOTE_KINDS_FOR_TYPE.get(post_type),
                              drafts=notes_mod.recent_drafts(company.get("id", "")), story=post_type in TOLD_TYPES)
    if is_told(company, note, post_type):
        return _apply_ps(_write_told(company, note, report), ps_offer(company))
    prompt = template.format(
        name=company["name"],
        industry=industry,
        tone=company.get("tone", "conversational" if is_personal else "professional"),
        news=news_context or "No news this week: write from the author's own material only, and add no outside facts, figures or events.",
        company_brief=_build_company_brief(company, with_notes=note is None),
        quality_rules=_PERSONAL_QUALITY_RULES if is_personal else "",
    )
    if company.get("_thanks"):   # the monthly thank-you takes the trust brief's place (6 Dec 2026)
        prompt += "\n\n" + THANKS_BRIEF
    elif company.get("_job") in JOB_BRIEFS:   # the day's job (growth plan, 2 Dec 2026)
        prompt += "\n\n" + JOB_BRIEFS[company["_job"]]
        if company.get("_phase") in PHASE_BRIEFS:   # then where they are in their plan
            prompt += "\n\n" + PHASE_BRIEFS[company["_phase"]]
    offer = ps_offer(company)
    if offer:   # the one post a week that mentions how to work with them (see PS_FROM_WEEK)
        prompt += ("\n\nEND WITH ONE SOFT P.S.: after the post, a single last line starting \"P.S.\" that links this "
                   f"post's point to the author's free first step: \"{offer[0]}\""
                   + (f", with this link exactly as written: {offer[1]}" if offer[1] else ", with no link") +
                   ". One plain, warm sentence in their voice. No hype, never \"DM me\", no other link, no other P.S.")
    if not is_personal:
        prompt += "\n" + _COMPANY_QUALITY_RULES
    elif not _knows_their_past(company):
        # Lesson Learned and Personal Story ask for a memory. With nothing about the
        # author's past, the writer made one up, and the fact check then failed it.
        prompt += (
            "\n\nNOTHING IS KNOWN ABOUT THIS AUTHOR'S PAST (no past posts, site or facts). "
            "Do not write a memory: no \"I spent...\", \"for years I...\", \"we missed...\", no "
            "client, team or career story, no result from their own work, no claim about what "
            "they see at work (\"as a CFO I see this every day\"). Write it as a "
            f"present-tense take instead: the lesson people in {industry} keep learning the hard "
            "way, anchored in a real case from the news. \"I think\", \"here's what I'd do\" and "
            "advice to the reader are fine.")
    if note:
        prompt += notes_mod.prompt_block(note) + ONE_STORY_RULE
    prompt += _hook_guidance(company.get("allowed_hooks"))
    openings = _openings_to_avoid(company)
    prompt += _avoid_block(openings)
    variety = _variety_block(company, post_type=post_type)
    prompt += variety
    prompt += _recent_ideas_block(company)
    import draft_feedback
    prompt += draft_feedback.writer_block(company)
    # The author's own note only: focus built from news pushed every news post to the same "verify the comparison"
    # ending (15 Dec 2026 audit, W4).
    material = str(note.get("text") or "")[:notes_mod.DAY_NOTE_CHARS] if note else ""
    # not on the monthly thank-you: "the reader's situation" pulled an advice line onto its end, against THANKS_BRIEF
    # (16 Dec 2026 pilot)
    focus = ""
    if not company.get("_thanks"):
        focus = "\n".join(filter(None, (ending_guidance(company, post_type), writing_focus(material, post_type),
                                        narrative_focus(material, company, post_type=post_type))))
    prompt += _today_block(company) + "\n\n" + SOURCE_RULES + ("\n" + focus if focus else "")
    if not is_personal:
        prompt += "\n" + COMPANY_EVIDENCE

    draft = _format_linkedin_post(
        llm_generate(prompt, max_tokens=1024, temperature=0.85)
    )
    copied = _repeats_opening(draft, openings)
    if copied:
        # The prompt alone didn't stop it: say exactly which opening it reused.
        logger.info(f"[Openings] draft reused an opening ({copied[:60]!r}); rewriting once")
        draft = _format_linkedin_post(llm_generate(
            prompt + f"\n\nYOUR LAST DRAFT OPENED LIKE THIS EARLIER POST: \"{copied}\". "
                     "Write the post again with a completely different first line and angle.",
            max_tokens=1024, temperature=0.9))
    import llm as _llm_mod
    if report is not None:   # the model that wrote the draft (the editor and the gate come after)
        report["model"] = getattr(_llm_mod, "last_model", "")
    facts = news_context if gate_context is None else gate_context
    # The editor needs the same selected note as the writer, even without news.
    # Keep it separate from external evidence for the reviewer's history checks.
    editor_source = facts
    if note:
        editor_source = "The author's note (their own words, real):\n" + material
        if facts:
            editor_source += "\n\nExternal context (not the author's experience):\n" + facts
    if not is_personal:
        focus = (focus + "\n" + COMPANY_EVIDENCE).strip()
    # Keep the editor and retry from rebuilding a pattern the writer was asked to avoid.
    if variety and not company.get("_thanks"):
        focus = (focus + variety).strip()
    post = _revise_post(draft, industry, company, editor_source, focus=focus)

    # VALUE GATE: unattended posts must earn their place in someone's feed. One brutal
    # reader-judge scores the post; a fail triggers exactly one feedback-fed rewrite.
    author = _author_record(company, note)
    day_text = material if note else None
    verdict = _value_gate(post, industry, facts, author_context=author, day_note=day_text)
    chosen, chosen_v = post, verdict
    if not verdict.get("passes") and not verdict.get("unavailable"):
        correction = str(verdict.get("reason") or "")[:200]
        retry = prompt + (
            f"\n\nYOUR PREVIOUS DRAFT FAILED REVIEW.\nWeakness: {correction}\n"
            "Rewrite the post fixing exactly that weakness. Keep every quality rule. If the "
            "weakness is an invented experience, drop the memory and keep the point: make it "
            "an observation, an opinion or advice instead. If the weakness is a second story, "
            "client, project or number brought in from the author's past, cut everything that is "
            "not in TODAY'S MATERIAL and tell that one story fully instead."
        )
        # The editor can reintroduce a detail that the second writer just removed.
        retry_focus = focus
        if correction:
            retry_focus += ("\nPrior review of a different draft (feedback only, never evidence): "
                            + correction + "\nCheck for the same problem and remove any similar embellishment.")
        post2 = _revise_post(_format_linkedin_post(
            llm_generate(retry, max_tokens=1024, temperature=0.9)), industry, company, editor_source, focus=retry_focus)
        v2 = _value_gate(post2, industry, facts, author_context=author, day_note=day_text)
        if v2.get("passes") or v2.get("score", 0) >= verdict.get("score", 0):
            chosen, chosen_v = post2, v2
    if report is not None:
        report.update({"passed": bool(chosen_v.get("passes")), "unavailable": bool(chosen_v.get("unavailable")),
                       "score": chosen_v.get("score"), "reason": chosen_v.get("reason", ""),
                       "note_id": note["id"] if note else ""})
    if note and company.get("id"):
        notes_mod.mark_used(company["id"], note["id"])
    return _apply_ps(drop_author_furniture(chosen, company), offer)


# ── The soft P.S. (2 Dec 2026, growth plan): the person's free first step, once a week ───────────────────────────
# Creator study (60 creators, 2,675 posts): a P.S. line earned 1.12x (1.36x for small accounts); global creators sell
# in a footer to a free first step (a call, a guide, a workshop), never in a standalone promo (0.76x), never "DM me"
# or "comment KEYWORD" (0.66x). So: Friday's proof post ends with one P.S. about their offer, from week PS_FROM_WEEK of
# their plan (weeks 1-2 are setup: people don't know them yet). The writer ties it to the post; _apply_ps keeps
# exactly one P.S. that names the offer and carries no link but theirs, else writes it from their own words.
PS_FROM_WEEK = 3
_URL = re.compile(r"(https?://\S+|www\.\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|in|co|io|org|net|me|app|ai|page|link|ly)(?:/\S*)?)", re.I)
_PS_LINE = re.compile(r"^\s*p\.?\s?s(\.|:|\s|$)", re.I)   # "P.S.", "PS:", "P.S" - not "Psychology"


def ps_offer(company: dict) -> tuple | None:
    """(line, link) when today's post should end with the P.S.: a proof day, an offer, week PS_FROM_WEEK or later."""
    line = " ".join(str(company.get("offer_line") or "").split())
    if company.get("_job") != "proof" or len(line.split()) < 3:
        return None
    try:
        import growth_plan
        week = (_local_today(company) - growth_plan.start_for(company)).days // 7 + 1
    except Exception:
        return None
    if week < PS_FROM_WEEK:
        return None
    return line, " ".join(str(company.get("offer_link") or "").split())


def _norm_link(u: str) -> str:
    return re.sub(r"^(https?://)?(www\.)?", "", (u or "").strip().lower()).rstrip("/.,)")


def _apply_ps(text: str, offer: tuple | None) -> str:
    """Exactly one P.S., last, about the offer and with no link but theirs; written from their words when the
    writer's is missing or wrong."""
    if not offer or not text:
        return text
    line, link = offer
    lines = text.rstrip().splitlines()
    ps = [i for i, l in enumerate(lines) if _PS_LINE.match(l)]
    keep = ""
    if ps:
        cand = lines[ps[-1]].strip()
        words = lambda s: set(re.findall(r"[a-z]{4,}", s.lower()))
        links = [_norm_link(u) for u in _URL.findall(cand)]
        ok_links = all(link and _norm_link(link) in u for u in links) if links else True
        if ok_links and len(words(cand) & words(line)) >= 2 and len(cand.split()) <= 45:
            keep = cand
            if link and _norm_link(link) not in " ".join(links):
                keep = keep.rstrip() + f" {link}"
        lines = [l for i, l in enumerate(lines) if i not in ps]
    if not keep:
        first = line[0].upper() + line[1:]
        keep = "P.S. " + first + ("" if first[-1] in ".!?" else ".") + (f" {link}" if link else "")
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).rstrip()
    return body + "\n\n" + keep


def _knows_their_past(company: dict) -> bool:
    """True when the profile holds anything about the author's real past."""
    return bool(voice_examples(company) or company.get("author_notes")
                or (company.get("knowledge") or "").strip() or (company.get("profile_facts") or "").strip()
                or (company.get("website_content") and company.get("website_type") != "external")
                or (company.get("analysis") or {}).get("description"))


def _author_record(company: dict, day_note: dict | None = None) -> str:
    """What is actually known about the author's past, for the invented-history check:
    their own posts, own site, background and facts. No writing instructions: given the
    full writer brief, the judge enforced those too and failed real memories as
    "retelling an example's story". day_note: the note today's post was built on, as long as
    the writer saw it, or a real number from past the notes' 500-character view reads as invented."""
    role = (company.get("designation") or "").strip()
    parts = [f"Author: {company.get('name', '')}" + (f", {role}" if role else "")]
    analysis = company.get("analysis") or {}
    if analysis.get("description"):
        parts.append(f"Background: {analysis['description']}")
    if analysis.get("products_services"):
        parts.append(f"Products/services: {', '.join(analysis['products_services'])}")
    if company.get("website_content") and company.get("website_type") != "external":
        parts.append("Their own website:\n" + company["website_content"][:3000])
    for i, post in enumerate(voice_examples(company)[:6], 1):
        parts.append(f"Their past post {i}:\n{str(post)[:EXAMPLE_CHARS]}")
    if (company.get("knowledge") or "").strip():   # whole, as the writer saw it: a fact past a cut read as invented
        parts.append("Facts they gave:\n" + company["knowledge"].strip()[:KNOWLEDGE_CHARS])
    if (company.get("profile_facts") or "").strip():
        parts.append("Their LinkedIn profile (career):\n" + company["profile_facts"].strip()[:FACTS_CHARS])
    if (company.get("offer_line") or "").strip():   # their own offer, so a P.S. about it never reads as invented
        parts.append("What they offer (theirs, real): " + " ".join(str(company["offer_line"]).split())
                     + (f" {company['offer_link']}" if company.get("offer_link") else ""))
    told = notes_mod.record_block(company, gate=True)
    if told:
        parts.append(told)
    if day_note and (day_note.get("text") or "").strip():
        parts.append("The note today's post was built on (theirs, real):\n"
                     + str(day_note["text"]).strip()[:notes_mod.DAY_NOTE_CHARS])
    return "\n".join(parts)


_RELEASE_TIME = re.compile(r"\b(today|yesterday|this morning|last night|this week|last week)\b", re.I)
_RELEASE_ACTION = re.compile(r"\b(?:shipped|launched|released|deployed|rolled out|went live|go live|"
                             r"pushed live|published|unveiled)\b", re.I)
# Hinglish markers (aaj = today, kal = yesterday/tomorrow): such a note dates things its own way, so the English check
# stays out of it
_HINDI_TIME = re.compile(r"\b(?:aaj|kal|parso|abhi|hafte|mahine|kiya|kiye|humne|maine)\b", re.I)


def _unsupported_release_time(post: str, evidence: str) -> str:
    """A release the post dates ("we launched it yesterday") that the author's note never dates. The note's timing
    words count from anywhere in it, so "Shipped the new flow yesterday" (no subject), "We’ve launched" (curly
    apostrophe) and "Rolled it out. Took all of last week." all stand. A Hinglish note is skipped (15 Dec 2026 audit,
    W7)."""
    post, evidence = _plain(post), _plain(evidence)
    if not evidence.strip() or _HINDI_TIME.search(evidence):
        return ""
    known = {m.group().casefold() for m in _RELEASE_TIME.finditer(evidence)}
    for clause in re.split(r"[.!?;\n]", post):
        if _RELEASE_ACTION.search(clause):
            for match in _RELEASE_TIME.finditer(clause):
                if match.group().casefold() not in known:
                    return match.group().casefold()
    return ""


def _value_gate(post: str, industry: str, news_context: str = "",
                author_context: str | None = None, day_note: str | None = None, told: bool = False) -> dict:
    """Score a finished post as a busy reader would AND catch unverifiable stats before they
    reach the author's real profile. With author_context (what the writer was told about the
    author), it also fails made-up personal history: a first post for a CFO with no past
    posts opened "I treated finance like a brake pedal for years", a memory she never had.
    With day_note (the one note today's post was built on), it also fails a post that stitches
    a second experience, client, project or number set from the author material into it: real
    material, wrong post (Thahseen, 26 Nov 2026: three experiences in one post, "for the
    audience it would be not understandable"). told: a story post (STORY_BRIEF), which owes the reader a true moment and
    no advice. Unavailable checks hold the draft for review."""
    from llm import generate_json
    if not post.strip():
        return {"score": 1, "passes": False, "reason": "Write a post using only the supplied facts."}
    if day_note:
        issue = count_claim_issue(post, day_note)
        if issue:
            return {"score": 1, "passes": False, "reason": issue}
        unsupported = _unsupported_release_time(post, day_note)
        if unsupported:
            return {"score": 1, "passes": False,
                    "reason": f"The author's note does not date the release to '{unsupported}'. Remove that timing."}
    history_axis, history_rule = "", ""
    story_axis, story_rule = "", ""
    if day_note and day_note.strip():
        story_axis = f"""
TODAY'S MATERIAL (the one story or point this post was meant to be built on):
{day_note.strip()}
"""
        story_rule = """
4. ONE STORY — does the post narrate a SECOND distinct experience, client, project, result or
   number set from the AUTHOR MATERIAL that TODAY'S MATERIAL does not contain? (A one-line
   mention of the author's role, company or years of experience is fine; a second anecdote,
   a second client's numbers or a second lesson from another episode is not.) If yes, that is
   an automatic FAIL — the reader can't tell what the post is about. Points, opinions and news
   context that develop today's material are fine."""
    if author_context is not None:
        history_axis = f"""
AUTHOR MATERIAL (the ONLY record of the author's real past: their own posts, site, facts):
{author_context.strip() or "(none: nothing is known about this author's past)"}
"""
        history_rule = """
3. INVENTED HISTORY — does the post claim something happened to the author in the past
   ("I/we did, built, hired, lost, learned...", "for years I...", "last quarter we...", a
   client or team story, a result or number from their own work) that the AUTHOR MATERIAL
   does not support? If yes, that is an automatic FAIL — it is a made-up memory published
   under their name. So is a claim about what they see or do at work ("As a CFO, I see
   this every day", "my clients keep asking") that the material doesn't support.
   Present-tense opinions, beliefs, advice and hypotheticals ("I think",
   "here's what I'd do", "if you run finance...") are fine, and so is retelling
   anything that IS in the author material."""
    value_rule = """1. VALUE — this is a short personal story, not advice: a real moment, plainly told, is enough, and so is a
   thank-you. Don't fail it for being short or for giving no lesson. Fail it for general advice, filler, or a feeling
   or detail the material doesn't give.""" if told else """1. VALUE — does it teach, reveal, or argue something specific a busy pro is glad they read?
   Generic filler, vague motivation, or obvious advice = fail. For a short note, reward one usable
   action. Flag an unsupported diagnosis, a prescription unrelated to the evidence, or an invented
   setting (such as calling an unspecified change a software release)."""
    prompt = f"""You are a brutal, busy LinkedIn reader in the {industry} space, scrolling fast,
who also fact-checks reflexively.

POST:
{post}

SOURCE NEWS for external claims. Author material and the selected note can support first-party claims:
{news_context or "(none provided)"}
{history_axis}{story_axis}
{missing_detail_issue(post, day_note) if day_note else ""}
{SOURCE_RULES}
{COMPANY_EVIDENCE}
Fail unsupported deductions even when all raw numbers appear in the source. Invented operating
practices and promises are factual claims even in the present tense. A recommendation framed as
a possible next step is different from a claim about what a company routinely does.
Judge on {"FOUR" if story_rule else ("THREE" if history_rule else "TWO")} axes:
{value_rule}
2. FACTUAL SAFETY — does it state any specific checkable fact (a named company's financials,
   a precise percentage like "92%", a funding number, a product version, a study) that is NOT
   supported by the relevant source above? If yes, that is an automatic FAIL — those are fabrications
   on the author's real profile. A fact from the news stated MORE strongly than the news
   states it (dropping "up to", "expected" or "will", turning a plan into a done deal) is a
   fabrication too. So is a hook the body contradicts, or an event, a conversation or an
   observed change that the supplied evidence does not contain. In these cases set passes to
   false even if the post would otherwise score highly. The author's own opinion, feeling or
   reading of a supplied event ("what stays with me", "that was enough") is not a fact to
   check and never fails here.{history_rule}{story_rule}

Return ONLY JSON: {{"score": 1-10, "passes": true or false (passes = score >= 7 AND no
unverifiable stat{" AND no invented history" if history_rule else ""}{" AND no second story" if story_rule else ""}), "reason": "one line naming the biggest problem (quote the fabricated stat, memory or imported story if any)"}}"""
    for attempt in range(2):
        try:
            verdict = generate_json(prompt, max_tokens=300, temperature=0.2)
            score = verdict.get("score")
            passed = verdict.get("passes")
            if not isinstance(score, bool) and isinstance(score, (int, float, str)):
                try:   # 7.5 or "8" from the reviewer is still a score
                    raw_score = float(score)
                    if not 1 <= raw_score <= 10:
                        continue
                    # Keep the integer report consistent with the actual pass threshold.
                    score = int(raw_score) if raw_score < 7 else round(raw_score)
                except (TypeError, ValueError):
                    score = None
            if type(score) is int and 1 <= score <= 10 and isinstance(passed, bool):
                return {"score": score, "passes": passed and raw_score >= 7,
                        "reason": str(verdict.get("reason") or "")[:200]}
        except Exception:
            logger.warning("Post review attempt %d unavailable", attempt + 1)
    return {"score": 0, "passes": False, "unavailable": True,
            "reason": "The automated review was unavailable. Please check the facts and wording."}


# Full stops that don't end a sentence. 24 Dec 2026: a CA's live post read "s.393(1), Sl." and, a paragraph below, "6(iii)".
_ABBREVIATION = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Prof|Adv|Rs|vs|approx|e\.g|i\.e|M/s)\.$")
_NUMBERED = re.compile(r"\b(?:Sl|Sr|No|Nos|Sec|Art|Cl|Reg|Sch|Expl|Para|Fig|Ch|Vol|ss?|pp?)\.$", re.I)


def _format_linkedin_post(text: str) -> str:
    """Normalize spacing and break up only walls of text (4+ sentences in one paragraph)."""
    # LinkedIn renders markdown literally — strip it to plain text
    text = _strip_markdown(text)
    lines = [line.strip() for line in text.splitlines()]
    # Collapse multiple blank lines into one
    collapsed = []
    prev_blank = False
    for line in lines:
        if line == "":
            if not prev_blank:
                collapsed.append("")
            prev_blank = True
        else:
            collapsed.append(line)
            prev_blank = False

    paragraphs = "\n".join(collapsed).split("\n\n")
    result = []
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        # Skip hashtag and list lines, and anything already laid out in lines (an
        # intro with a list under it): splitting those cut "2." off its item.
        if para.startswith("#") or re.match(r"^\s*(\d+[\.\)]|[-•→])", para) or "\n" in para:
            result.append(para)
            continue
        sentences = []
        for s in re.split(r'(?<=[.!?])\s+', para):
            s = s.strip()
            if not s:
                continue
            if sentences and (re.fullmatch(r"\d+[.)]", sentences[-1]) or _ABBREVIATION.search(sentences[-1])
                              or (_NUMBERED.search(sentences[-1]) and re.match(r"[\d(]", s))):
                sentences[-1] += " " + s    # "2." is a list number and "Sl. 6(iii)" one reference, not two sentences
            else:
                sentences.append(s)
        if len(sentences) <= 3:
            result.append(para)
        else:
            # Wall of text — split into blocks of 2-3 sentences
            for i in range(0, len(sentences), 3):
                result.append(" ".join(sentences[i:i+3]))

    return "\n\n".join(result)


# How many daily posts a week are carousels. 1-3 land on fixed weekdays in the
# profile's own time zone (spread out, never back to back); "alt" alternates with
# the profile's last post. Profiles from before the choice existed: switch on = "alt".
CAROUSEL_CHOICES = (0, 1, 2, 3, "alt")
CAROUSEL_WEEKDAYS = {1: {2}, 2: {1, 3}, 3: {0, 2, 4}}   # Mon=0: Wed · Tue+Thu · Mon+Wed+Fri


def carousel_days(company: dict, mode) -> set:
    """Which days carry the week's 1-3 carousels: the fixed weekdays above when the profile posts every day,
    else the first, middle and last of its own posting days."""
    if mode not in (1, 2, 3):
        return set()
    days = post_days(company)
    if days == ALL_DAYS:
        return CAROUSEL_WEEKDAYS[mode]
    first, mid, last = days[0], days[(len(days) - 1) // 2], days[-1]
    return set({1: [mid], 2: [first, last], 3: [first, mid, last]}[mode])


def _split_carousel_plan(plan) -> tuple:
    """A per-day plan "__carousel__:teardown" is a carousel of that post type (set by the team for a day
    whose rotation type finds thin news); returns ("__carousel__", "teardown"). Anything else as it is, ""."""
    if isinstance(plan, str) and plan.startswith("__carousel__:"):
        return "__carousel__", plan.split(":", 1)[1].strip()
    return plan, ""


_DAILY_STATUSES =("posted", "pending_approval", "expired", "discarded", "superseded", "dry_run_fired")


def carousel_mode(company: dict):
    v = company.get("carousels_per_week")
    if v in CAROUSEL_CHOICES:
        return v
    return "alt" if company.get("carousel_enabled") else 0


def _last_daily(company: dict) -> dict | None:
    try:
        return next((e for e in get_post_log([company.get("id", "")]) if e.get("status") in _DAILY_STATUSES), None)
    except Exception:
        logger.exception("[Carousel] could not read the last post")
        return None


def _should_post_carousel(company: dict, day: date | None = None) -> bool:
    fmt = week_slot(company, day or _local_today(company)).get("format")
    if fmt == "carousel":   # the author's own week decides the day's format when it says
        return True
    if fmt in ("text", "picture"):
        return False
    mode = carousel_mode(company)
    if not mode:
        return False
    if mode == "alt":
        last = _last_daily(company)
        return not last or last.get("post_format") != "carousel"
    return (day or _local_today(company)).weekday() in carousel_days(company, mode)


def get_week_forecast(company: dict, days: int = 7) -> list[dict]:
    """What each daily run will write, today first: the profile-local date, the post
    type and the format. Same rules as run_for_company, so the app shows the plan
    instead of guessing it."""
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    labels = get_week_plan(company, days)
    key_of = {v: k for k, v in POST_TYPE_LABELS.items()}
    start = _local_today(company)
    sched = company.get("scheduled_types") or {}
    mode = carousel_mode(company)
    last = _last_daily(company)
    last_car = bool(last) and last.get("post_format") == "carousel"
    ran_today = False
    if last:
        try:
            ts = datetime.fromisoformat(last["timestamp"]).astimezone(ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ))
            ran_today = ts.date() == start
        except Exception:
            pass
    held = held_by_day(company)
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        if not posts_on(company, d):
            out.append({"date": d.isoformat(), "post_type": "", "format": "", "planned": "", "off": True})
            continue
        hp = held.get(d.isoformat())
        if hp:   # approved already, goes out at the post time; nothing new is written that day
            fmt = {"carousel": "carousel", "tweet_card": "card"}.get(hp.get("format"), "text")
            out.append({"date": d.isoformat(), "post_type": hp.get("post_type", ""), "format": fmt, "planned": "", "held": True})
            continue
        label = labels[i] if i < len(labels) else ""
        planned = sched.get(d.isoformat()) or ""
        if isinstance(planned, dict):
            planned = planned.get("type", "")
        planned, car_type = _split_carousel_plan(planned)
        if planned == "__video__":
            fmt = "video"
        elif planned == "__carousel__":
            fmt = "carousel"
            label = POST_TYPE_LABELS.get(car_type, label)   # a carousel of a set type shows that type
        elif planned in POST_TYPE_LABELS:
            label = POST_TYPE_LABELS[planned]   # an explicit type is never a carousel
            fmt = "card" if planned in TWEET_CARD_TYPES and not AUTO_ROUTE_V2 else "text"
        else:
            slot_fmt = week_slot(company, d).get("format")
            if slot_fmt in ("carousel", "text", "picture"):   # the author's own week
                car = slot_fmt == "carousel"
            elif mode == "alt":
                car = (not last_car) if not (i == 0 and ran_today) else last_car
            else:
                car = d.weekday() in carousel_days(company, mode)
            fmt = "carousel" if car else ("picture" if slot_fmt == "picture" else "text" if slot_fmt == "text"
                                          else ("card" if key_of.get(label) in TWEET_CARD_TYPES and not AUTO_ROUTE_V2
                                                else "text"))
        if not (i == 0 and ran_today):
            last_car = fmt == "carousel"
        out.append({"date": d.isoformat(), "post_type": label, "format": fmt, "planned": planned})
    return out


def _video_gen_prompt(subject: dict, post_text: str) -> str:
    """A copy-paste prompt for the user's own AI video tool (Sora/Veo/Runway —
    or Claude for a storyboard). Voyce never generates the video itself; the
    user takes this prompt to whatever they subscribe to and posts natively.
    The profile's stored palette (if any) rides along so DIY assets stay
    on-brand. Fail-open: a template beats a missing prompt."""
    palette = (subject.get("theme_spec") or {}).get("palette") or {}
    brand = ""
    if palette:
        brand = (f"Brand colors: background {palette.get('bg', '')}, "
                 f"accent {palette.get('accent', '')}, text {palette.get('title', '')}. ")
    elif subject.get("brand_color"):
        brand = f"Brand accent color: {subject['brand_color']}. "
    who = subject.get("product_name") or subject.get("name", "")

    fallback = (
        f"Create a 25-second vertical (9:16) social video for {who} "
        f"({subject.get('industry', '')}). {brand}"
        "Open with a bold on-screen text hook taken from the first line of the post "
        "below, then 3 quick scenes that visualize its main point, and end with a "
        "clean logo/name card. Modern, minimal, high-contrast; readable captions; "
        "no stock-footage feel.\n\nThe post this video accompanies:\n" + post_text[:900]
    )
    try:
        prompt = llm_generate(
            f"Brand/product: {who} — {subject.get('industry', '')}\n{brand}\n"
            f"LinkedIn post the video will accompany:\n{post_text[:1200]}",
            system=(
                "Write ONE copy-paste prompt for an AI video generator (Sora, Veo, "
                "Runway) that produces a 20-30s vertical social video to accompany "
                "this LinkedIn post. The prompt must: describe 3-4 concrete scenes "
                "tied to the post's actual argument (not generic b-roll), specify "
                "on-screen text for the hook, name the brand colors if given, and "
                "state format (9:16, readable captions, minimal/premium look). "
                "Return ONLY the prompt text, no preamble."
            ),
            max_tokens=600,
            temperature=0.7,
        )
        return prompt.strip() if prompt and prompt.strip() else fallback
    except Exception:
        return fallback


def _local_today(company: dict) -> date:
    """Today in the profile's own time zone — the calendar plan is keyed by the
    user's local date, which differs from the server's for much of the day."""
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    try:
        return datetime.now(ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ)).date()
    except Exception:
        return date.today()


CLAIM_STALE_MINUTES = 20   # a claimed run older than this that never finished died mid-way


def claim_scheduled_run(company: dict) -> str | None:
    """Claim today's scheduled post for this profile; returns the claim key, or
    None if it's already taken.

    During a deploy the old and new servers both run the scheduler for about a
    minute, and the startup catch-up can fire next to the cron, so the same
    profile's daily post could be written and published twice. The first run to
    claim the profile's local day wins. A claim that never finished (the server
    was killed mid-run) is taken over after CLAIM_STALE_MINUTES, so a deploy can't
    lose the day's post either. Manual "Post now" runs never claim."""
    from pymongo.errors import DuplicateKeyError
    key = f"{company['id']}:{_local_today(company).isoformat()}"
    now = datetime.now()
    try:
        db.run_claims.insert_one({"_id": key, "started_at": now.isoformat(), "finished": False,
                                  "created": datetime.utcnow()})
        return key
    except DuplicateKeyError:
        stale = (now - timedelta(minutes=CLAIM_STALE_MINUTES)).isoformat()
        r = db.run_claims.update_one(
            {"_id": key, "finished": False, "started_at": {"$lt": stale}},
            {"$set": {"started_at": now.isoformat(), "taken_over": True}})
        return key if r.modified_count == 1 else None
    except Exception:
        logger.exception(f"[Claim] could not claim {key}; running anyway rather than skip the day")
        return key


def finish_scheduled_run(key: str):
    try:
        db.run_claims.update_one({"_id": key}, {"$set": {"finished": True,
                                                         "finished_at": datetime.now().isoformat()}})
    except Exception:
        logger.exception(f"[Claim] could not mark {key} finished")


def _strings_in(obj) -> list[str]:
    """Every piece of text in a generated carousel, whatever its schema."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings_in(v)]
    if isinstance(obj, (list, tuple)):
        return [s for v in obj for s in _strings_in(v)]
    return []


def _held_reason(verdict: dict) -> str:
    if verdict.get("unavailable"):   # 15 Dec 2026 audit: this read "didn't pass", telling the author the post failed
        return "Voyce couldn't run its fact check today"
    why = (verdict.get("reason") or "").strip()
    if len(why) > 160:
        why = why[:160].rstrip() + "…"
    return "it didn't pass Voyce's fact and quality check" + (f" ({why})" if why else "")


def run_for_company(company: dict, allow_free_manual: bool = False,
                    post_type_override: str = "", respect_approval: bool = True,
                    notify_user: bool = True) -> dict:
    """notify_user=False for a manual "Post now": the result is already on screen. The run's AI calls are
    counted against the profile's account (llm.usage_owner), so a partner seat's cost is known."""
    import llm as _llm
    owner = _llm.usage_owner.set((company.get("user_id", ""), company.get("partner_id")))
    try:
        return _run_for_company(company, allow_free_manual=allow_free_manual, post_type_override=post_type_override,
                                respect_approval=respect_approval, notify_user=notify_user)
    finally:
        _llm.usage_owner.reset(owner)


def _run_for_company(company: dict, allow_free_manual: bool = False,
                    post_type_override: str = "", respect_approval: bool = True,
                    notify_user: bool = True) -> dict:
    """notify_user=False for a manual "Post now": the result is already on screen."""
    company_id = company["id"]
    if notify_user:   # the daily run, not a "Write now" someone is waiting for
        import post_results
        post_results.refresh_best(company)
    is_personal = company.get("profile_type") == "personal"
    valid_types = known_types("personal" if is_personal else "company")
    runs_today = _runs_today(company)
    local_today = _local_today(company)

    # A per-day plan set from the calendar takes precedence over the rotation (unless a
    # manual "Post now" passed an explicit override, which wins over everything).
    if not post_type_override:
        plan = (company.get("scheduled_types") or {}).get(local_today.isoformat())
        if isinstance(plan, dict):   # tolerate legacy product-pinned rows
            plan = plan.get("type", "")
        plan, carousel_type = _split_carousel_plan(plan)
        if plan in ("__carousel__", "__video__"):
            post_type_override = ""  # keep rotation type, but force the format below
        elif plan in valid_types:
            post_type_override = plan
    else:
        plan, carousel_type = None, ""
    do_diy_video = False
    slot_fmt = ""   # "text" / "picture" from the author's own week, for the day's scheduled post only
    if post_type_override and post_type_override in valid_types:
        post_type = post_type_override
        do_carousel = False  # an explicit type choice is a text/tweet intent, never a carousel
    elif plan == "__carousel__":
        # "__carousel__:teardown" asks for a carousel of that type; plain "__carousel__" keeps the rotation's
        post_type = carousel_type if carousel_type in valid_types else _get_post_type(company, runs_today)
        do_carousel = True
    elif plan == "__video__":
        # DIY video day: Voyce writes the caption + a generation prompt; the user
        # generates the video with their own AI tool and posts natively on
        # LinkedIn. Nothing is auto-published — the item always waits in the queue.
        post_type = _get_post_type(company, runs_today)
        do_carousel = False
        do_diy_video = True
    else:
        post_type  = _get_post_type(company, runs_today)
        do_carousel = _should_post_carousel(company, local_today)
        if runs_today == 0:
            slot_fmt = week_slot(company, local_today).get("format", "")

    # The subject for this post is the profile itself (its voice, niche, knowledge). With several
    # topics, today's is taken in turn: the news search, the post and its checks work on that one,
    # and the brief still lists them all. It was one string searched as a whole, so a profile with
    # three sides got posts about whichever the news favoured that week.
    subject = company
    today_topic = _topic_for_today(company)
    if today_topic:
        subject = {**company, "industry": today_topic, "all_topics": company.get("industry", "")}

    # The day's job (growth_pilot): trust writes this week's captured moment, with its photo; proof a work note
    job = ""
    if runs_today == 0 and not post_type_override and plan is None and not do_diy_video:
        job = job_for_day(company, local_today)
        if job == "trust":
            try:
                import capture
                mo = capture.fresh_moment(company)
            except Exception:
                mo = None
            try:   # about once a month, someone they asked to thank (6 Dec 2026)
                th = capture.thanks_due(company, moment_waiting=bool(mo and mo.get("note_id")))
            except Exception:
                th = None
            if th:
                subject = {**subject, "_force_note_id": th["id"], "_thanks": True}
                post_type = "personal_story"
            elif mo and mo.get("note_id"):
                subject = {**subject, "_force_note_id": mo["note_id"], "_moment_id": mo["id"]}
                post_type = "personal_story"
        elif job == "proof":
            proof_type, pn = proof_pick(company, local_today)
            if pn:
                subject = {**subject, "_force_note_id": pn["id"]}
                post_type = proof_type
                if pn.get("kind") == "client" and pn.get("client_ok"):
                    subject["_client_note_id"] = pn["id"]   # its picture: the client's words on the client card
        if job:   # (was "if job / elif proof", so the proof note was never forced; fixed 2 Dec 2026)
            subject = {**subject, "_job": job, "_phase": phase_for_run(company, local_today)}

    log_entry = {
        "company_id":   company_id,
        "company_name": company["name"],
        "product_name": subject.get("product_name", ""),
        "post_type":    POST_TYPE_LABELS.get(post_type, post_type),
        "post_format":  "diy_video" if do_diy_video else ("carousel" if do_carousel else "text"),
        "timestamp":    datetime.now().isoformat(),
        "status":       "failed",
        "post_text":    "",
        "error":        "",
    }
    log_row = None   # set once the entry is written before a post goes out (approval off)
    if today_topic:
        log_entry["topic"] = today_topic   # so the next run takes the next topic
    if job:
        log_entry["job"] = job
        if subject.get("_thanks"):
            log_entry["thanks"] = True   # capture.thanks_due: one thank-you post a month
        if subject.get("_phase"):
            log_entry["phase"] = subject["_phase"]

    try:
        user_id = company.get("user_id", "")
        gen_info = auth_module.get_gen_info(user_id)
        if gen_info["limit"] != -1 and gen_info["used"] >= gen_info["limit"]:
            pass_used_up = gen_info.get("plan") in ("pro", "partner")   # a pass or a seat's month, not a lapsed plan
            log_entry["status"] = "skipped"
            log_entry["error"] = ("This pass's generations are used up" if pass_used_up
                                  else "Free generation limit reached")
            _append_log(log_entry)
            if notify_user:
                notify.autopilot_paused(company, reason="pass_limit" if pass_used_up else "")
            return log_entry

        # A profile can publish to its own LinkedIn account (see linkedin.connection_for).
        conn = li.connection_for(company, user_id)
        import partners
        # A partner seat never publishes without the client's click (LinkedIn API terms 3.1(26)), whatever the
        # profile's approval flag or the run's caller says: a second lock after the API's (3 Nov 2026 review)
        partner_lock = not (partners.for_company(company) or {}).get("auto_posting", True)
        # So a partner's draft is written without LinkedIn too: the client connects when they approve it, or
        # copies it and posts it themselves (4 Nov 2026 launch audit: unconnected clients got nothing)
        # and so is anyone's draft that waits for their Approve (5 Dec 2026: free accounts get morning drafts before
        # connecting LinkedIn; the approve page offers Copy, or connecting to post from there)
        waits_for_approval = bool(company.get("approval_mode")) and respect_approval
        if not li.is_connected(conn) and not partner_lock and not waits_for_approval:
            raise ValueError("LinkedIn not connected for this profile")

        NEWS_HEAVY  = ("trend_commentary", "industry_stat", "trend_reaction", "stat_reaction")
        num_results = 6 if post_type in NEWS_HEAVY else 3
        # Pass post_type so search uses targeted queries for this specific post angle.
        # The profile carries the niche and any extra search angles.
        news_results = search_industry_news(
            subject["industry"], subject["name"], num_results, post_type=post_type,
            extra_angles=subject.get("search_angles") or [], **news_search_args(company),
            queries=topic_queries(company, subject["industry"]),
        )
        if (not news_results and post_type in NEWS_LED_TYPES and not post_type_override
                and not do_carousel and not do_diy_video):
            # No news (the search is down, or a quiet niche): a news-led type would write "from general knowledge"
            # and the gate would then hold every checkable fact (28 Nov 2026 audit: 3 of 5 held in one day).
            # Step along the flow to a note-led type instead; the author's own material carries the post.
            alt = flow_type(company, local_today, rotation_for(company), runs_today, skip=tuple(NEWS_LED_TYPES))
            if alt and alt not in NEWS_LED_TYPES:
                logger.info(f"[Autopilot] {company.get('id')}: no news for {post_type}, writing {alt} instead")
                log_entry["news_fallback"] = f"{post_type}->{alt}"
                post_type = alt
                log_entry["post_type"] = POST_TYPE_LABELS.get(alt, alt)
        enrich_lead(news_results)   # the lead article's own text, when a Firecrawl key is set
        news_context = format_news_context(news_results)
        # What the post was built from, kept with it so the user can check it. The
        # fact check only accepts real articles as evidence (the search no longer
        # returns Tavily's own AI-written summary, whose mistakes used to pass as "verified").
        articles = [r for r in news_results if r.get("url")]
        sources = [{"title": r.get("title", ""), "url": r["url"]} for r in articles][:3]
        gate_context = format_news_context(articles)
        log_entry["sources"] = sources
        report: dict = {}

        import base64 as _b64
        ig_deck = None   # the LinkedIn carousel's content, reused by its Instagram version
        if do_diy_video:
            post_text = generate_autonomous_post(subject, news_context, post_type,
                                                 gate_context=gate_context, report=report)
            payload = {"format": "diy_video", "post_text": post_text, "publish_text": post_text,
                       "asset_b64": "", "alt_text": "", "title": company["name"],
                       "gen_prompt": _video_gen_prompt(subject, post_text)}
        elif do_carousel:
            from carousel import generate_carousel_content, render_carousel_pdf
            content   = generate_carousel_content(subject, news_context, post_type)
            # Carousels used to skip the fact check entirely, though their prompt
            # demands named companies and numbers. Check every slide's text.
            v = _value_gate("\n".join(_strings_in(content)), subject["industry"], gate_context,
                            author_context=_author_record(subject))
            report.update({"passed": bool(v.get("passes")), "reason": v.get("reason", ""),
                           "unavailable": bool(v.get("unavailable"))})
            previews: list = []
            try:   # their name and photo on the cover and the last slide; a deck without them still posts
                author = li.author_for_profile(company, company.get("user_id", "")) or None
            except Exception:
                logger.exception("[Carousel] author lookup failed")
                author = None
            pdf_bytes = render_carousel_pdf(content, subject, previews=previews, author=author)
            post_text = content.get("post_text", "")
            ig_deck = content
            payload = {"format": "carousel", "post_text": post_text, "publish_text": post_text,
                       "asset_b64": _b64.b64encode(pdf_bytes).decode(), "alt_text": "",
                       "title": company["name"], "slide_previews": previews}
        else:
            post_text = generate_autonomous_post(subject, news_context, post_type,
                                                 gate_context=gate_context, report=report)
            if report.get("told"):   # a story has no news in it: don't show articles it wasn't built on
                sources = []
                log_entry["sources"] = sources
            # The picture by the post's job (see _daily_picture); the old hook card for hot takes, predictions and stat
            # reactions when there's no picture (or pictures are switched off)
            # A "Text" day in the author's week goes out without one; a "Picture" day always gets one (the hook
            # card when the post's picture can't be drawn, e.g. a story with no photo of them)
            want_pic = slot_fmt != "text"
            pic = (_daily_picture(post_text, subject, post_type) if want_pic and (DAILY_PICTURES or slot_fmt == "picture")
                   and (report.get("passed", False) or report.get("unavailable")) else None)
            hook_meta: dict = {}
            # v2 routing: no picture is a decision (a story with no photo, a question, a repeat), so the hook card
            # only fills a "Picture" day
            card_png = pic["png"] if pic else (_tweet_card_for(post_text, subject, hook_meta)
                                               if want_pic and ((post_type in TWEET_CARD_TYPES and not AUTO_ROUTE_V2)
                                                                or slot_fmt == "picture") else None)
            if card_png:
                # The text keeps its hook. On LinkedIn the text sits above the picture and its first lines
                # are all anyone sees before "...see more"; with the hook moved onto the card, 8 of 13 such
                # posts opened on a line pointing at nothing ("That's from the 2024 Verizon DBIR...").
                lines = post_text.splitlines()
                first_idx = next((i for i, l in enumerate(lines) if l.strip()), 0)
                payload = {"format": "tweet_card", "post_text": post_text, "publish_text": post_text,
                           "asset_b64": _b64.b64encode(card_png).decode(),
                           "alt_text": (pic["alt"] if pic else (lines[first_idx].strip()[:120] if lines else "post card")),
                           "title": company["name"],
                           # what was drawn: the weekly AI-picture count and the no-repeat rule read it
                           "picture_format": (pic["format"] if pic else (hook_meta.get("format") or "tweet_card") if AUTO_ROUTE_V2 else
                                              "note_card" if __import__("carousel").NOTE_CARD else "tweet_card")}
                card_kind = (pic or {}).get("kind") if (pic or {}).get("line") else hook_meta.get("kind", "")
                if card_kind in ("quote", "object", "client"):   # words the review page can edit and redraw
                    payload["card_kind"] = card_kind
                    payload["card_line"] = pic["line"] if pic else hook_meta.get("line", "")
                    if card_kind == "client":
                        payload["card_who"] = pic.get("who", "")
                if pic and pic.get("extra"):   # a multi-image post: the first picture above, these after it
                    payload["extra_b64"] = [_b64.b64encode(x).decode() for x in pic["extra"]]
                    log_entry["picture_count"] = 1 + len(pic["extra"])
                log_entry["picture_format"] = payload["picture_format"]
                if pic and pic.get("kind"):
                    log_entry["picture_kind"] = pic["kind"]
                    payload["picture_kind"] = pic["kind"]
                if pic and pic.get("design"):
                    log_entry["picture_design"] = payload["picture_design"] = pic["design"]
                if pic and pic.get("band"):
                    log_entry["picture_band"] = pic["band"]
                elif card_png:
                    log_entry["picture_band"] = "paper" if payload["picture_format"] == "note_card" else "light"
            else:
                payload = {"format": "text", "post_text": post_text, "publish_text": post_text,
                           "asset_b64": "", "alt_text": "", "title": company["name"]}

        # Carry the subject label so pending items + approval-time log entries stay attributable.
        payload["product_name"] = subject.get("product_name", "")
        payload["sources"] = sources
        # A post that failed the fact check never goes out unseen, even with
        # approval mode off and even on a manual run: it waits for a human.
        held_reason = "" if report.get("passed", False) else _held_reason(report)
        payload["held_reason"] = held_reason
        if report.get("unavailable"):
            log_entry["review_unavailable"] = True
        if job:
            payload["job"] = job   # shown on the draft: the email, Today, the roadmap
        log_entry["model"] = report.get("model", "")   # which model wrote it (29 Nov 2026: a silent fallback was invisible)

        log_entry["post_text"] = payload["post_text"]
        # DIY video items can never auto-publish (the asset doesn't exist until
        # the user generates it) — they always wait in the queue, approval mode
        # or not, manual run or not. partner_lock (above) holds every partner seat's post.
        if do_diy_video or held_reason or partner_lock or (respect_approval and company.get("approval_mode")):
            pending_id = _save_pending(company, post_type, payload)
            log_entry["status"] = "pending_approval"
            log_entry["pending_id"] = pending_id
            if held_reason:
                log_entry["held_reason"] = held_reason
            elif not do_diy_video:   # its Instagram version, when the profile has Instagram on (before the email links it)
                import instagram_version
                instagram_version.for_draft(company, payload["post_text"], pending_id, deck=ig_deck)
            auth_module.increment_gens(user_id)
            logger.info(f"[Autonomous] {POST_TYPE_LABELS.get(post_type, post_type)} held for approval "
                        f"({company['name']}){' — failed gate' if held_reason else ''}")
            if notify_user:
                notify.post_ready(company, pending_id, POST_TYPE_LABELS.get(post_type, post_type),
                                  payload["post_text"], sources, held_reason)
            analytics.capture(user_id, "post_queued_for_approval", {"post_type": post_type, "format": payload.get("format", "text"),
                                                                  "emailed": bool(notify_user), "held": bool(held_reason)})
        else:
            import tags as _tags
            mentions = _tags.for_company(company)
            # On record before LinkedIn is called, and again as soon as it answers (28 Dec 2026): the record used to come
            # last, after the Instagram version. On 23 Dec the server restarted in between, the catch-up found no record
            # of Maddiee's 11:01 post and published a second one at 12:26. "Unknown" counts as covered, so it can't now.
            log_row = _append_log({**log_entry, "status": "delivery_unknown", "error": li.DELIVERY_MESSAGE})
            result = _publish_payload(conn, payload, mentions=mentions)
            log_entry["post_urn"] = result.get("id", "")
            log_entry["status"] = "posted"
            _append_log(log_entry, log_row)
            import instagram_version   # approval off: its Instagram version is made, and posted when that's on too
            instagram_version.for_draft(company, payload["post_text"], deck=ig_deck, published=True)
            analytics.capture(user_id, "post_published", {"via": "autopilot", "post_type": post_type,
                                                       "format": payload.get("format", "text")})
            if result.get("fallback_from"):
                log_entry.update({"post_format": "text", "fallback_from": result["fallback_from"],
                                  "post_text": result["fallback_text"],
                                  "error": f"Posted as text: the {result['fallback_from']} failed "
                                           f"({result.get('media_error', '')})"})
            auth_module.increment_gens(user_id)
            logger.info(f"[Autonomous] {POST_TYPE_LABELS.get(post_type, post_type)} posted for {company['name']}")

    except Exception as e:
        if isinstance(e, li.DeliveryUnknown):
            log_entry["status"] = "delivery_unknown"
        log_entry["error"] = str(e)
        logger.error(f"[Autonomous] Failed for {company['name']}: {e}")
        if notify_user and isinstance(e, li.DeliveryUnknown):
            # the payload exists: an unknown delivery can only come from the publish step, after it was built
            notify.delivery_check(company, (locals().get("payload") or {}).get("publish_text", ""),
                                  key=f"unknown:{company.get('id')}:{local_today.isoformat()}", in_today=False)
        elif notify_user:
            notify.post_failed(company, str(e), local_today.isoformat())

    _append_log(log_entry, log_row)
    return log_entry


# ── Approval queue ────────────────────────────────────────────────────────────
# "Ask me before it posts": scheduled runs generate the full post (news, text,
# card/carousel asset) and hold it here instead of publishing. The user approves
# or discards from the dashboard. News posts go stale, so unapproved items
# expire after PENDING_TTL_HOURS rather than publishing outdated takes.

PENDING_TTL_HOURS = 48


def _publish_payload(user_id: str, payload: dict, mentions: list | None = None) -> dict:
    """Submit exactly the approved format. A media error must never create a second post."""
    import base64

    text = str(payload.get("publish_text") or "").strip()
    fmt = payload.get("format", "text")
    if fmt == "text":
        return li.post_to_linkedin(user_id, text, mentions=mentions)
    asset = base64.b64decode(payload.get("asset_b64") or "")
    if not asset:
        raise ValueError("The attachment is missing. Review the draft before publishing.")
    if fmt == "carousel":
        return li.upload_and_post_carousel(user_id, asset, text, title=payload.get("title", ""), mentions=mentions)
    if fmt != "tweet_card":
        raise ValueError("Unsupported post format. Review the draft before publishing.")
    extra = [base64.b64decode(b) for b in payload.get("extra_b64") or []]
    if extra:
        if not all(extra):
            raise ValueError("An album image is missing. Review the draft before publishing.")
        return li.upload_and_post_images(user_id, [asset] + extra, text,
                                         alt_texts=[payload.get("alt_text", "photo")], mentions=mentions)
    return li.upload_and_post_image(user_id, asset, text, alt_text=payload.get("alt_text", "post card"),
                                    mentions=mentions)


def _save_pending(company: dict, post_type: str, payload: dict) -> str:
    """Store a held post. One pending item per profile: a fresh generation supersedes
    any older unapproved one (yesterday's news post shouldn't linger as an option).
    A draft the author edited or brought back is kept (5 Dec 2026, CUSP: an edited draft was replaced by the next
    morning's and couldn't be opened again): it waits beside the new one until they post, keep or skip it."""
    import uuid
    import secrets
    import base64 as _b64
    payload = {**payload, **{k: payload[k].strip() for k in ("post_text", "publish_text") if isinstance(payload.get(k), str)}}
    old = [p["id"] for p in db.pending_posts.find({"company_id": company["id"], "status": "pending", "kept": {"$ne": True}},
                                                  {"id": 1})]
    if old:
        db.pending_posts.update_many({"id": {"$in": old}}, {"$set": {"status": "superseded"}})
        db.post_log.update_many({"pending_id": {"$in": old}, "status": "pending_approval"},
                                {"$set": {"status": "superseded"}})
    if payload.get("format") == "tweet_card" and payload.get("asset_b64") and not payload.get("slide_previews"):
        try:
            from carousel import slide_previews
            from PIL import Image
            import io as _io
            payload = {**payload, "slide_previews": slide_previews(
                [Image.open(_io.BytesIO(_b64.b64decode(b))) for b in [payload["asset_b64"]] + list(payload.get("extra_b64") or [])])}
        except Exception:
            logger.exception("[Pending] card preview failed")
    pend = {
        "id":           uuid.uuid4().hex[:12],
        # The link in the approval email: whoever holds it can approve or skip this
        # one post, until it's handled or expires. Opening it only shows the post.
        "approve_token": secrets.token_urlsafe(24),
        "user_id":      company.get("user_id", ""),
        "company_id":   company["id"],
        "company_name": company.get("name", ""),
        "post_type":    POST_TYPE_LABELS.get(post_type, post_type),
        "status":       "pending",
        "created_at":   datetime.now().isoformat(),
        **payload,
    }
    db.pending_posts.insert_one({**pend})
    return pend["id"]


def expires_at(pend: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(pend["created_at"]) + timedelta(hours=PENDING_TTL_HOURS)
    except Exception:
        return None


def is_expired(pend: dict) -> bool:
    exp = expires_at(pend)
    return bool(exp and datetime.now() >= exp)


# ── A draft kept for a later day (28 Nov 2026, Vimal: a Saturday draft that belonged on Monday) ────────────
# status "held" + publish_on (the profile-local date): it goes out at the profile's post time on that day,
# that day's scheduled run writes nothing, and the next day's draft does not replace it. On a partner's address with
# no auto-posting (CUSP), it comes back to Today for the client's tap instead of going out (release_held_posts).
# 2 Dec 2026 (CUSP: "how many posts can I create and keep... posted with gaps or after a few days"): any of the
# next four weeks' posting days, and posts written on Write can be kept the same way (keep_written_post).
HOLD_WINDOW_DAYS = 28


def next_draft(company: dict) -> dict | None:
    """When their next draft comes, as {"date", "label": "Wednesday 30 December", "time": "9:00"}, or None with daily
    drafts off."""
    if not company.get("active"):
        return None
    today = _local_today(company)
    d = next((today + timedelta(days=i) for i in range(1, 15) if posts_on(company, today + timedelta(days=i))), None)
    if not d:
        return None
    t = str(company.get("post_time") or "09:00")
    return {"date": d.isoformat(), "label": f"{d.strftime('%A')} {d.day} {d.strftime('%B')}", "time": t.lstrip("0") if not t.startswith("00") else t}


def hold_days(company: dict, days: int = HOLD_WINDOW_DAYS) -> list[dict]:
    """The days a draft can be kept for: the profile's next posting days after today, without one already held."""
    today = _local_today(company)
    taken = {p.get("publish_on") for p in db.pending_posts.find(
        {"company_id": company.get("id", ""), "status": "held"}, {"_id": 0, "publish_on": 1})}
    out = []
    for i in range(1, days + 1):
        d = today + timedelta(days=i)
        if posts_on(company, d) and d.isoformat() not in taken:
            out.append({"date": d.isoformat(), "label": d.strftime("%a %d %b")})
    return out


def hold_pending_post(pending_id: str, user_id: str, publish_on: str, edited_text: str = "") -> dict:
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user_id, "status": "pending"},
                                     {"_id": 0, "company_id": 1, "post_text": 1, "format": 1})
    if not pend or pend.get("format") == "diy_video":
        return {"error": "not_found"}
    company = db.companies.find_one({"id": pend.get("company_id", ""), "user_id": user_id}, {"_id": 0})
    if not company:
        return {"error": "not_found"}
    day = next((d for d in hold_days(company) if d["date"] == publish_on), None)
    if not day:
        return {"error": "bad_day"}
    fields = {"status": "held", "publish_on": publish_on, "held_at": datetime.now().isoformat()}
    edited_text = (edited_text or "").replace("\r\n", "\n").strip()
    if edited_text and edited_text != (pend.get("post_text") or "").strip():
        # publish_text too: it's what goes out on the day (5 Dec 2026: an edit kept for later posted the original)
        fields.update({"post_text": edited_text, "publish_text": edited_text, "edited": True})
        if company.get("caption_learning"):
            fields["caption_baseline"] = caption_learning.shape(pend.get("post_text"))
    if not db.pending_posts.update_one({"id": pending_id, "status": "pending"}, {"$set": fields}).modified_count:
        return {"error": "not_found"}
    db.post_log.update_many({"pending_id": pending_id, "status": "pending_approval"},
                            {"$set": {"status": "held", "publish_on": publish_on}})
    logger.info(f"[Held] {pending_id} kept for {publish_on}")
    return {"status": "held", "publish_on": publish_on, "label": day["label"]}


WRITTEN_POST_TYPE = "Your post"


def keep_written_post(company: dict, publish_on: str, text: str, fmt: str = "text", asset_b64: str = "",
                      slides_b64: list | None = None, alt_text: str = "") -> dict:
    """A post made on Write, kept for one of the profile's next posting days instead of posted now (2 Dec 2026).
    It is held exactly like a morning draft kept for later: it goes out at the profile's post time that day,
    that day's draft isn't written, one post a day. fmt: "text", "image" (asset_b64 = the picture) or
    "carousel" (asset_b64 = the PDF, slides_b64 = the slides as pictures, for the queue)."""
    import uuid
    import secrets
    import base64 as _b64
    text = (text or "").strip()
    if not text:
        return {"error": "empty"}
    day = next((d for d in hold_days(company) if d["date"] == publish_on), None)
    if not day:
        return {"error": "bad_day"}
    pend = {
        "id": uuid.uuid4().hex[:12], "approve_token": secrets.token_urlsafe(24),
        "user_id": company.get("user_id", ""), "company_id": company["id"], "company_name": company.get("name", ""),
        "post_type": WRITTEN_POST_TYPE, "source": "write", "kept": True,
        "status": "held", "publish_on": publish_on, "held_at": datetime.now().isoformat(),
        "created_at": datetime.now().isoformat(),
        "format": "text", "post_text": text, "publish_text": text, "alt_text": (alt_text or "")[:300],
    }
    if fmt in ("image", "carousel") and asset_b64:
        pend.update({"format": "tweet_card" if fmt == "image" else "carousel", "asset_b64": asset_b64,
                     "title": company.get("name", "")})
        try:
            from carousel import slide_previews
            from PIL import Image
            import io as _io
            pics = [asset_b64] if fmt == "image" else list(slides_b64 or [])[:20]
            pend["slide_previews"] = slide_previews([Image.open(_io.BytesIO(_b64.b64decode(b))) for b in pics])
        except Exception:
            logger.exception("[Held] previews of a kept post failed")
    db.pending_posts.insert_one(dict(pend))
    logger.info(f"[Held] a post written on Write kept for {publish_on} ({company['id']}, {pend['format']})")
    return {"status": "held", "id": pend["id"], "publish_on": publish_on, "label": day["label"]}


def held_by_day(company: dict) -> dict:
    """The profile's held drafts by date, for the forecast and the scheduled run."""
    return {p.get("publish_on", ""): p for p in db.pending_posts.find(
        {"company_id": company.get("id", ""), "status": "held"},
        {"_id": 0, "id": 1, "post_type": 1, "format": 1, "publish_on": 1})}


def release_held_posts() -> None:
    """Every few minutes: publish the held drafts whose day and post time have come in the profile's own zone."""
    from zoneinfo import ZoneInfo
    from company import valid_tz, DEFAULT_TZ
    import llm as _llm
    import partners
    for pend in list(db.pending_posts.find({"status": "held"},
                                           {"_id": 0, "id": 1, "user_id": 1, "company_id": 1, "publish_on": 1, "release_failures": 1})):
        company = db.companies.find_one({"id": pend.get("company_id", "")}, {"_id": 0}) or {}
        try:
            tz = ZoneInfo(valid_tz(company.get("timezone", "")) or DEFAULT_TZ)
            hh, mm = (int(x) for x in (company.get("post_time") or "09:00").split(":"))
            due = datetime.fromisoformat(pend["publish_on"]).replace(hour=hh, minute=mm, tzinfo=tz)
        except Exception:
            logger.exception(f"[Held] bad hold {pend.get('id')}")
            continue
        if datetime.now(tz) < due:
            continue
        partner = partners.for_company(company)
        if partner and not partner.get("auto_posting", True):
            # A partner's client: a post goes live only from their own tap (LinkedIn API terms 3.1(26); CUSP decided
            # 29 Oct 2026). So a saved post doesn't publish itself: on its day it comes back to Today as that day's
            # draft, kept (the next draft won't replace it), and the usual "ready for your OK" email goes (7 Dec 2026).
            if not db.pending_posts.update_one({"id": pend["id"], "status": "held"},
                                               {"$set": {"status": "pending", "kept": True, "returned_on": pend["publish_on"]},
                                                "$unset": {"publish_on": "", "held_at": ""}}).modified_count:
                continue
            db.post_log.update_many({"pending_id": pend["id"], "status": "held"},
                                    {"$set": {"status": "pending_approval"}, "$unset": {"publish_on": ""}})
            full = db.pending_posts.find_one({"id": pend["id"]}, {"_id": 0, "post_type": 1, "post_text": 1,
                                                                   "publish_text": 1, "sources": 1}) or {}
            try:
                notify.post_ready(company, pend["id"], full.get("post_type", ""),
                                  full.get("publish_text") or full.get("post_text", ""), full.get("sources") or [],
                                  key=f"ready:{pend['id']}:{pend['publish_on']}")
            except Exception:
                logger.exception(f"[Held] the email for a returned post {pend['id']} failed")
            logger.info(f"[Held] {pend['id']} back in Today for its approval ({company.get('id')}, {pend['publish_on']})")
            continue
        if not db.pending_posts.update_one({"id": pend["id"], "status": "held"}, {"$set": {"status": "pending"}}).modified_count:
            continue   # another server took it
        owner = _llm.usage_owner.set((company.get("user_id", ""), company.get("partner_id")))
        try:
            result = approve_pending_post(pend["id"], pend.get("user_id", ""))
            if result.get("error"):
                logger.warning(f"[Held] {pend['id']} did not publish: {result['error']}")
        except li.DeliveryUnknown:
            logger.warning("[Held] Delivery unconfirmed for %s. Automatic retry stopped.", pend["id"])
            try:
                notify.delivery_check(company, pend.get("publish_text") or pend.get("post_text", ""),
                                      key=f"unknown:{pend['id']}")
            except Exception:
                logger.exception(f"[Held] the check-LinkedIn email for {pend['id']} failed")
        except Exception:
            # Back on hold for the next pass; after three failures it waits in the queue for a tap instead.
            logger.exception(f"[Held] publishing {pend['id']} failed")
            tries = int(pend.get("release_failures") or 0) + 1
            db.pending_posts.update_one({"id": pend["id"], "status": "pending"},
                                        {"$set": {"release_failures": tries, **({"status": "held"} if tries < 3 else {})}})
        finally:
            _llm.usage_owner.reset(owner)


def posted_recently(company_id: str, hours: int) -> dict | None:
    """The profile's latest confirmed or possible LinkedIn post within `hours`, so a late approval and the day's run don't make two."""
    cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
    return db.post_log.find_one({"company_id": company_id, "status": {"$in": ["posted", "delivery_unknown"]},
                                 "timestamp": {"$gte": cutoff}},
                                {"_id": 0, "timestamp": 1}, sort=[("timestamp", -1)])


UNANSWERED_PAUSE = 5


def unanswered_streak(company_id: str) -> int:
    """How many drafts in a row went out without a tap (replaced or expired), back to the last one the author
    approved, kept or skipped. Today's open draft is not counted either way. Only drafts written since daily posting
    was last turned on count (15 Dec 2026: Sujata, paused after 5 unanswered drafts, would have been paused again at
    the very next run after a resume, before a single new draft, because the old streak still stood)."""
    since = str((db.companies.find_one({"id": company_id}, {"_id": 0, "resumed_at": 1}) or {}).get("resumed_at") or "")
    query = {"company_id": company_id, **({"created_at": {"$gte": since}} if since else {})}
    n = 0
    for p in db.pending_posts.find(query, {"_id": 0, "status": 1}).sort("created_at", -1).limit(20):
        st = p.get("status")
        if st in ("superseded", "expired"):
            n += 1
        elif st != "pending":
            break
    return n


def list_pending_posts(user_id: str) -> list:
    """Pending and held items for the dashboard queue (assets excluded — they're big).
    Lazily expires stale items first."""
    cutoff = (datetime.now() - timedelta(hours=PENDING_TTL_HOURS)).isoformat()
    stale = [p["id"] for p in db.pending_posts.find(
        {"user_id": user_id, "status": "pending", "created_at": {"$lt": cutoff}, "publish_on": {"$exists": False},
         "kept": {"$ne": True}}, {"id": 1})]
    if stale:
        db.pending_posts.update_many({"id": {"$in": stale}}, {"$set": {"status": "expired"}})
        db.post_log.update_many({"pending_id": {"$in": stale}, "status": "pending_approval"},
                                {"$set": {"status": "expired"}})
    # A post LinkedIn didn't confirm stays in Today for a week as "Check LinkedIn", until the author says whether it
    # went out (15 Dec 2026 audit: it left Today with no way to approve it again or bring it back)
    week = (datetime.now() - timedelta(days=UNKNOWN_SHOWN_DAYS)).isoformat()
    items = list(db.pending_posts.find(
        {"user_id": user_id, "$or": [{"status": {"$in": ["pending", "held"]}},
                                     {"status": "delivery_unknown", "unknown_at": {"$gte": week}}]},
        {"_id": 0, "asset_b64": 0, "approve_token": 0}).sort("created_at", -1))
    companies = {}
    for p in items:
        cid = p.get("company_id", "")
        if cid not in companies:
            companies[cid] = db.companies.find_one({"id": cid}, {"_id": 0, "id": 1, "post_days": 1, "timezone": 1, "post_time": 1}) or {}
        if p.get("status") == "pending" and p.get("format") != "diy_video":
            p["hold_days"] = hold_days(companies[cid])   # the days Approve can keep it for
        p["post_time"] = companies[cid].get("post_time", "")
        exp = expires_at(p)
        # With their offset, so the browser reads them right (server time is UTC
        # in production; a bare "09:00" was read as 9am local — 5½ hours off in India).
        p["expires_at"] = exp.astimezone().isoformat() if exp else None
        try:
            p["created_at"] = datetime.fromisoformat(p["created_at"]).astimezone().isoformat()
        except Exception:
            pass
        try:   # when its email went out, so Today can say where to look for it (2 Dec 2026)
            sent = db.notifications.find_one({"_id": f"ready:{p['id']}"}, {"_id": 0, "sent_at": 1})
            p["emailed_at"] = datetime.fromisoformat(sent["sent_at"]).astimezone().isoformat() if sent else None
        except Exception:
            p["emailed_at"] = None
    return items


def mark_posted_by_hand(pending_id: str, user_id: str) -> dict:
    """The person copied the draft and posted it on LinkedIn themselves (5 Dec 2026: accounts that haven't connected
    LinkedIn, free ones first). Counts as posted for the one-a-day guard, the streak and the week; no URN."""
    pend = db.pending_posts.find_one_and_update(
        {"id": pending_id, "user_id": user_id, "status": "pending"},
        {"$set": {"status": "approved", "approved_at": datetime.now().isoformat(), "posted_by_hand": True},
         "$unset": {"asset_b64": "", "extra_b64": ""}})
    if not pend:
        return {"error": "not_found"}
    db.post_log.update_many({"pending_id": pending_id, "status": {"$in": ["pending_approval", "held"]}},
                            {"$set": {"status": "posted", "timestamp": datetime.now().isoformat(), "post_urn": "",
                                      "posted_by_hand": True, "post_text": pend.get("post_text", "")}})
    logger.info(f"[Approval] {pending_id} posted by hand")
    return {"status": "posted_manually"}


def approve_pending_post(pending_id: str, user_id: str, edited_text: str = "") -> dict:
    """Publish a held post through the normal publish path. On publish failure the
    item stays pending so the user can retry.

    edited_text replaces the caption when the user tweaked it in the queue — the
    generated asset (tweet card, carousel) is kept as-is, since it carries its own
    line rather than a copy of the caption."""
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user_id}, {"_id": 0})
    if not pend or pend.get("status") != "pending":
        return {"error": "not_found"}
    if is_expired(pend) and not pend.get("publish_on") and not pend.get("kept"):
        # Stale news must not ship — an email link opened days later included. A draft kept for a later day
        # was approved on time; it publishes when that day comes.
        db.pending_posts.update_one({"id": pending_id, "status": "pending"}, {"$set": {"status": "expired"}})
        db.post_log.update_many({"pending_id": pending_id, "status": "pending_approval"}, {"$set": {"status": "expired"}})
        return {"error": "expired"}
    # Claim the current asset and persist both caption fields in one write. Older failed
    # attempts sometimes saved only the display text, so repair those on retry too.
    baseline = caption_learning.shape(pend.get("original_text") or pend.get("post_text"))
    fields = {"status": "publishing"}
    edited_text = (edited_text or "").strip()
    if edited_text and edited_text != (pend.get("post_text") or "").strip():
        fields.update(post_text=edited_text, publish_text=edited_text, edited=True)
    elif pend.get("edited") and pend.get("post_text"):
        fields["publish_text"] = pend["post_text"]
    from pymongo import ReturnDocument
    pend = db.pending_posts.find_one_and_update(
        {"id": pending_id, "user_id": user_id, "status": "pending", "post_text": pend.get("post_text")},
        {"$set": fields}, return_document=ReturnDocument.AFTER)
    if not pend:
        return {"error": "not_found"}
    if pend.get("format") == "diy_video":
        # "I posted it": the user generated the video and published natively on
        # LinkedIn themselves — record the day as covered, publish nothing.
        db.pending_posts.update_one(
            {"id": pending_id},
            {"$set": {"status": "approved", "approved_at": datetime.now().isoformat()}})
        _append_log({
            "company_id":   pend.get("company_id", ""),
            "company_name": pend.get("company_name", ""),
            "product_name": pend.get("product_name", ""),
            "post_type":    pend.get("post_type", ""),
            "post_format":  "diy_video",
            "timestamp":    datetime.now().isoformat(),
            "status":       "posted",
            "post_text":    pend.get("post_text", ""),
            "post_urn":     "",   # posted natively — no URN, so engagement refresh skips it
            "error":        "",
        })
        logger.info(f"[Approval] DIY video {pending_id} marked as posted manually")
        return {"status": "posted_manually"}
    # Publish through the profile's own LinkedIn if it has one, else the owner's. The profile must still be
    # this account's: a deleted profile's id can be given to someone else's new profile, and a draft left
    # over from the old one published on the new owner's LinkedIn (security review, 3 Nov 2026).
    company = db.companies.find_one({"id": pend.get("company_id", ""), "user_id": user_id}, {"_id": 0})
    if not company:
        db.pending_posts.update_one({"id": pending_id, "status": "publishing"}, {"$set": {"status": "discarded"}})
        return {"error": "not_found"}
    conn = li.connection_for(company, user_id)
    try:
        import tags as _tags
        result = _publish_payload(conn, pend, mentions=_tags.for_company(company))
    except li.DeliveryUnknown:
        db.pending_posts.update_one({"id": pending_id, "status": "publishing"},
                                    {"$set": {"status": "delivery_unknown", "unknown_at": datetime.now().isoformat()}})
        db.post_log.update_many(
            {"pending_id": pending_id},
            {"$set": {"status": "delivery_unknown", "error": li.DELIVERY_MESSAGE,
                      "post_text": pend.get("post_text", ""), "timestamp": datetime.now().isoformat()},
             "$setOnInsert": {"company_id": pend["company_id"], "company_name": pend.get("company_name", "")}},
            upsert=True)
        raise
    except Exception:
        # Publishing failed: back in the queue, so the user can retry.
        db.pending_posts.update_one({"id": pending_id, "status": "publishing"}, {"$set": {"status": "pending"}})
        raise
    db.pending_posts.update_one(
        {"id": pending_id},
        {"$set": {"status": "approved", "approved_at": datetime.now().isoformat()},
         "$unset": {"asset_b64": "", "extra_b64": ""}})
    fell_back = result.get("fallback_from", "")
    published = {
        "post_format":  "carousel" if pend.get("format") == "carousel" and not fell_back else "text",
        "timestamp":    datetime.now().isoformat(),   # when it went out
        "status":       "posted",
        "post_text":    result.get("fallback_text") or pend.get("post_text", ""),
        "post_urn":     result.get("id", ""),
        "sources":      pend.get("sources", []),
        "fallback_from": fell_back,
        "error":        (f"Posted as text: the {fell_back} failed ({result.get('media_error', '')})"
                         if fell_back else ""),
    }
    # The picture that went out (4 Dec 2026): none when it fell back to text, else the draft's own, which a change
    # before approval may have replaced. A draft without the field (a carousel, an old draft) leaves the log's as it is.
    if fell_back:
        published.update(picture_format="", picture_kind="", picture_design="")
    elif "picture_format" in pend:
        published["picture_format"] = pend.get("picture_format") or ""
        published["picture_design"] = pend.get("picture_design") or ""
        if "picture_kind" in pend:
            published["picture_kind"] = pend["picture_kind"]
    if company.get("caption_learning") and not fell_back:
        try:
            pend.setdefault("caption_baseline", baseline)
            caption_learning.record(db.companies, company, pend)
        except Exception:
            logger.exception("[Approval] Could not record caption preferences")
    # One row per post: the "Waiting for approval" row becomes the posted one.
    # Appending a second row left the first saying "waiting" forever.
    if not db.post_log.update_one({"pending_id": pending_id},
                                  {"$set": {**published, "approved_at": published["timestamp"]}}).matched_count:
        _append_log({
            "company_id":   pend.get("company_id", ""),
            "company_name": pend.get("company_name", ""),
            "product_name": pend.get("product_name", ""),
            "post_type":    pend.get("post_type", ""),
            **published,
        })
    logger.info(f"[Approval] Pending post {pending_id} approved and published"
                + (f" as text ({fell_back} failed)" if fell_back else ""))
    import instagram_version   # its Instagram version goes too, when the profile has posting there on
    instagram_version.after_approve(pend)
    import partner_panel
    partner_panel.log_for(user_id, "posted", (published["post_text"] or "")[:140])
    return {"status": "posted", "post_urn": result.get("id", ""),
            **({"posted_as": "text", "media_error": result.get("media_error", "")} if fell_back else {})}


def discard_pending_post(pending_id: str, user_id: str) -> dict:
    r = db.pending_posts.update_one(
        {"id": pending_id, "user_id": user_id, "status": {"$in": ["pending", "held"]}},
        {"$set": {"status": "discarded"}, "$unset": {"asset_b64": "", "extra_b64": "", "publish_on": ""}})
    if r.modified_count:
        import partner_panel
        partner_panel.log_for(user_id, "skipped", pending_id)
        db.post_log.update_many({"pending_id": pending_id, "status": {"$in": ["pending_approval", "held"]}},
                                {"$set": {"status": "discarded"}})
    return {"ok": r.modified_count > 0}


# ── Edits that stay, and drafts that come back (5 Dec 2026, CUSP: "I edited it, couldn't post it, I can see it in the
# older list but can't open it"). An edit on the Today card is saved as it's typed, and an edited draft is kept: it
# doesn't expire and the next morning's draft doesn't replace it. A draft that was replaced, expired or skipped can
# be brought back from Post history to Today, where it is approved, kept for a day or skipped like any other.
RESTORABLE = ("superseded", "expired", "discarded")


def _clean_text(text: str) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def save_pending_text(pending_id: str, user_id: str, text: str) -> dict:
    """The Today card's text, saved: post_text (what's shown) and publish_text (what goes out) both change."""
    text = _clean_text(text)
    if not text:
        return {"error": "empty"}
    if len(text) > 3000:
        return {"error": "too_long"}
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user_id, "status": {"$in": ["pending", "held"]}},
                                     {"_id": 0, "post_text": 1, "original_text": 1, "kept": 1})
    if not pend:
        return {"error": "not_found"}
    if text == _clean_text(pend.get("post_text")):
        return {"status": "unchanged", "first": False}
    fields = {"post_text": text, "publish_text": text, "edited": True, "kept": True,
              "edited_at": datetime.now().isoformat()}
    first = not pend.get("original_text")
    if first:
        fields["original_text"] = pend.get("post_text") or ""
    if not db.pending_posts.update_one({"id": pending_id, "status": {"$in": ["pending", "held"]}},
                                       {"$set": fields}).modified_count:
        return {"error": "not_found"}
    db.post_log.update_many({"pending_id": pending_id, "status": {"$in": ["pending_approval", "held"]}},
                            {"$set": {"post_text": text}})
    return {"status": "saved", "first": first}


UNKNOWN_SHOWN_DAYS = 7


def resolve_unknown(pending_id: str, user_id: str, live: bool) -> dict:
    """The author's answer for a post LinkedIn didn't confirm (Voyce can't read their posts back without a restricted
    LinkedIn scope, so they check). live: it's on LinkedIn, so it counts as posted. Not live: back in Today, kept, as
    a waiting draft with its picture, and its "possible post" no longer blocks the day."""
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user_id, "status": "delivery_unknown"},
                                     {"_id": 0, "id": 1})
    if not pend:
        return {"error": "not_found"}
    now = datetime.now().isoformat()
    if live:
        if not db.pending_posts.update_one({"id": pending_id, "status": "delivery_unknown"},
                                           {"$set": {"status": "approved", "approved_at": now, "confirmed_by_author": True},
                                            "$unset": {"asset_b64": "", "extra_b64": ""}}).modified_count:
            return {"error": "not_found"}
        db.post_log.update_many({"pending_id": pending_id, "status": "delivery_unknown"},
                                {"$set": {"status": "posted", "error": "", "confirmed_by_author": True}})
        logger.info(f"[Approval] {pending_id}: the author confirmed it is on LinkedIn")
        return {"status": "posted"}
    if not db.pending_posts.update_one({"id": pending_id, "status": "delivery_unknown"},
                                       {"$set": {"status": "pending", "kept": True, "restored_at": now}}).modified_count:
        return {"error": "not_found"}
    db.post_log.update_many({"pending_id": pending_id, "status": "delivery_unknown"},
                            {"$set": {"status": "pending_approval", "error": ""}})
    logger.info(f"[Approval] {pending_id}: not on LinkedIn, back in Today")
    return {"status": "pending"}


def unconfirmed_recently(company_id: str, hours: int = 20) -> bool:
    """A post LinkedIn didn't confirm in the last `hours` that the author hasn't checked yet."""
    cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
    return bool(db.post_log.find_one({"company_id": company_id, "status": "delivery_unknown",
                                      "timestamp": {"$gte": cutoff}}, {"_id": 1}))


def restore_pending(pending_id: str, user_id: str) -> dict:
    """A replaced, expired or skipped draft back in Today, kept (it won't expire or be replaced). A picture or
    carousel whose file was cleared (a skipped draft's is) comes back as a text post."""
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user_id},
                                     {"_id": 0, "status": 1, "format": 1, "company_id": 1, "kept": 1, "created_at": 1,
                                      "publish_on": 1})
    if not pend:
        return {"error": "not_found"}
    st = pend.get("status")
    if st == "pending" and not pend.get("kept") and not pend.get("publish_on") and is_expired(pend):
        # past its 48 hours but not yet marked expired (that happens lazily): keeping it is enough
        db.pending_posts.update_one({"id": pending_id, "status": "pending"},
                                    {"$set": {"kept": True, "restored_at": datetime.now().isoformat()}})
        return {"status": "pending", "was": "expired", "picture_lost": False}
    if st in ("pending", "held"):
        return {"status": st, "already": True}
    if st not in RESTORABLE or pend.get("format") == "diy_video":
        return {"error": "not_restorable"}
    if not db.companies.find_one({"id": pend.get("company_id", ""), "user_id": user_id}, {"_id": 1}):
        return {"error": "no_profile"}
    fields = {"status": "pending", "kept": True, "restored_at": datetime.now().isoformat()}
    unset = {"replaced_by": "", "publish_on": "", "held_at": ""}
    picture_lost = False
    if pend.get("format") in ("tweet_card", "carousel") and not db.pending_posts.find_one(
            {"id": pending_id, "asset_b64": {"$exists": True, "$nin": ["", None]}}, {"_id": 1}):
        fields["format"] = "text"
        unset.update({"slide_previews": "", "card_line": "", "card_kind": ""})
        picture_lost = True
    if not db.pending_posts.update_one({"id": pending_id, "status": st}, {"$set": fields, "$unset": unset}).modified_count:
        return {"error": "not_found"}
    db.post_log.update_many({"pending_id": pending_id, "status": {"$in": list(RESTORABLE)}},
                            {"$set": {"status": "pending_approval"}})
    logger.info(f"[Approval] {pending_id} brought back from {st}" + (" as text" if picture_lost else ""))
    return {"status": "pending", "was": st, "picture_lost": picture_lost}


def pending_view(pending_id: str, user_id: str) -> dict | None:
    """One draft in full for Post history: its text, its slide or card previews, and whether it can come back."""
    pend = db.pending_posts.find_one({"id": pending_id, "user_id": user_id},
                                     {"_id": 0, "asset_b64": 0, "extra_b64": 0, "approve_token": 0, "token": 0})
    if not pend:
        return None
    st = pend.get("status", "")
    restorable = st in RESTORABLE and pend.get("format") != "diy_video" and bool(
        db.companies.find_one({"id": pend.get("company_id", ""), "user_id": user_id}, {"_id": 1}))
    return {"id": pend["id"], "status": st, "format": pend.get("format", "text"), "post_type": pend.get("post_type", ""),
            "post_text": pend.get("post_text", ""), "company_id": pend.get("company_id", ""),
            "company_name": pend.get("company_name", ""), "created_at": pend.get("created_at", ""),
            "slide_previews": (pend.get("slide_previews") or [])[:12], "edited": bool(pend.get("edited")),
            "kept": bool(pend.get("kept")), "restorable": restorable}


def _append_log(entry: dict, row=None):
    """Write a log entry, or finish the one already written (row, what this returned the first time)."""
    if row is not None and db.post_log.replace_one({"_id": row}, {**entry}).matched_count:
        return row
    return db.post_log.insert_one({**entry}).inserted_id


def get_post_log(company_ids: list[str] | None = None) -> list:
    """Post log entries, newest first. Pass company_ids to scope the query —
    loading the whole collection degrades with global volume and leaks other
    tenants' entries to the caller's filter step."""
    q = {"company_id": {"$in": company_ids}} if company_ids is not None else {}
    return list(db.post_log.find(q, {"_id": 0}).sort("timestamp", -1))


def update_post_engagement(company_id: str, post_urn: str, engagement: dict) -> bool:
    """Targeted engagement update for one log entry. Replaces the old
    delete_many + insert_many full-collection rewrite, which any single user
    could trigger and which destroyed everyone's history on a concurrent call
    or a crash between the delete and the insert."""
    r = db.post_log.update_one(
        {"company_id": company_id, "post_urn": post_urn},
        {"$set": {"engagement": engagement}})
    return r.matched_count > 0
