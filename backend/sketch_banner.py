"""An author's own picture template (2 Dec 2026): MB Sam's standard LinkedIn image, made the same way every time.

"sketch_banner" (profile field picture_template): a wide 16:9 picture on flat warm cream; at the top, two short lines of
hand-lettered capitals (the claim in navy, the turn in burnt orange) and one plain sentence under them; below, ONE
everyday object drawn as a fine pencil sketch with a single burnt-orange watercolour accent. No logo, no footer, no
people. Sam set this as the design of his posts and his LinkedIn banner (his posts from 28 Nov 2026 on).

The words are Voyce's (exact, in Patrick Hand, the free font closest to his lettering); the image model draws only the
object under them, then the usual check-and-repair (carousel._checked_image) looks at the finished picture.
make() returns None whenever it can't, so the caller falls back to its usual picture."""
import io
import logging
import os

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)
TEMPLATES = ("sketch_banner",)
W, H = 2048, 1152                       # 16:9 (his own are 2048 x 1143)
BG = (0xFC, 0xF4, 0xE7)                 # his cream
NAVY, ORANGE = (0x20, 0x28, 0x40), (0xB8, 0x58, 0x18)
FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "PatrickHand-Regular.ttf")
TEXT_SPACE = 0.44                       # the top share of the frame kept for the words
TEMPLATE_JUDGE_MIN = 5                  # craft floor (concept pictures need 7: see _draw)
REL_GOOD, REL_FLOOR, CRAFT_FLOOR = 7, 6, 5   # see make(): his own pictures score relevance 8 and 6, craft 5-6

_WORDS_SYSTEM = """You design the picture for one LinkedIn post. The author's picture is always the same template:
two short lines in capitals, then one plain sentence, above a pencil sketch of ONE everyday object that carries the
post's point. Examples from his own pictures:
- "80 PARTNERS SIGNED." / "8 SELLING." / "Stop recruiting logos. Start activating sellers." / object: nine burnt-out
  matches lying in a neat diagonal row and one lit match standing upright at the end
- "YOU HAVE PARTNERS." / "NOBODY IS PITCHING YOU." / "5 signs your partner program is activity without revenue." /
  object: a megaphone with a cork stuck in its mouth, small badge-shaped tags spilling from its back
- "YOUR TEAM IS 95% BUSY." / "WHERE IS THE PROFIT?" / "The 8 hidden wastes disguised as work inside services firms." /
  object: an hourglass with sand leaking out through a crack in the glass

Rules:
- line1: 2-5 words, the claim or the number, in capitals, ending with a full stop or a question mark.
- line2: 2-5 words, the turn or the sting, in capitals, ending with a full stop or a question mark.
- line1 and line2 together: at most 46 characters.
- subtitle: 6-11 words in sentence case, a plain statement or promise like his ("Stop recruiting logos. Start
  activating sellers.", "5 signs your partner program is activity without revenue."), ending with a full stop. Never
  start it with "Why to" or "How to".
- Numbers only as the post gives them. No person's name. No company name unless the whole post is about it.
- object: the picture SHOWS the turn in line2, so that someone who reads only line2 and glances at the picture gets
  it with no explaining. Ways his pictures do it (pick the one that fits THIS post; don't default to the first):
  (a) one everyday object stopped from doing its job (a megaphone with a cork in its mouth = partners nobody pitches;
      an hourglass leaking through a crack = busy, no profit);
  (b) a row of the same object with one different, ONLY when the post is about one-in-many (nine burnt-out matches
      and one lit = 80 signed, 8 selling);
  (c) a tipped or uneven balance (a scale, a seesaw) when the post weighs two things;
  (d) a gap or a break (a bridge with a missing plank, a ladder with a missing rung, a chain with one open link)
      when something is missing between two parts.
  Simple, iconic, everyday objects only. Not a key, a lock or a medal unless the post is literally about one. One
  concrete sentence. It stands or lies on the ground: nothing hanging from above. No people, no hands, no screens,
  no charts, no paper with writing, no words or logos on it.
- link: one sentence, "<the picture> shows <line2's point> because <the obvious reason>". If the reason needs more
  than a few plain words, choose a different object.
- Before answering, think of THREE different objects (using different ways above) and return only the one whose link
  needs the fewest words and that a stranger would read the same way. What the picture shows must be physically right
  (on a scale or seesaw the heavier side goes DOWN).
- alt: one sentence describing the finished picture for someone who can't see it.
Return JSON: {"line1": "...", "line2": "...", "subtitle": "...", "object": "...", "link": "...", "alt": "..."}"""


def template_of(company: dict | None) -> str:
    t = str((company or {}).get("picture_template") or "")
    return t if t in TEMPLATES else ""


def words_for(post_text: str, company: dict | None, avoid: str = "") -> dict | None:
    from llm import generate_json, CLAUDE_CAROUSEL_MODEL, CLAUDE_CAROUSEL_EFFORT
    ask = "THE POST:\n" + (post_text or "").strip()[:3000]
    if avoid:
        ask += (f"\n\nThese objects were already tried and didn't make the point clearly enough; choose a DIFFERENT object "
                f"with a more obvious link to line2: {avoid}")
    try:
        d = generate_json(ask, system=_WORDS_SYSTEM, max_tokens=600,
                          temperature=0.5, model=CLAUDE_CAROUSEL_MODEL, effort=CLAUDE_CAROUSEL_EFFORT)
    except Exception as e:
        logger.warning(f"[Banner] words failed: {e}")
        return None
    out = {k: " ".join(str(d.get(k) or "").split()) for k in ("line1", "line2", "subtitle", "object", "link", "alt")}
    out["line1"], out["line2"] = out["line1"].upper(), out["line2"].upper()
    if not (out["line1"] and out["line2"] and out["object"]):
        return None
    return out


def _prompt(words: dict, style: str = "") -> str:
    hexbg = "#%02X%02X%02X" % BG
    return (f"A wide 16:9 illustration on flat warm cream paper colour {hexbg} that fills the whole frame edge to edge: "
            f"no texture, no vignette, no frame, no border, no second background colour. The TOP {int(TEXT_SPACE * 100) + 4}% "
            f"of the frame is completely EMPTY cream with nothing in it at all (words are added there later; draw no "
            f"words, letters or numbers anywhere). In the lower part, centred: {words['object']} "
            f"Drawn as a refined hand-drawn pencil sketch: fine graphite outlines, light grey cross-hatching, a soft pale "
            f"watercolour wash, and ONE burnt-orange (#B85818) watercolour accent on the key detail, with a faint soft "
            f"shadow under it. The drawing fills about half of the frame's width, with empty cream on the left and "
            f"right and a clear margin of cream below it: nothing touches or is cut off by any edge. Only the objects "
            f"described, nothing added. Let the objects interact to make the action clear. Use abstract strokes for writing.  Nothing hangs from or reaches up into the top part: no strings, hooks, ropes or poles. No people, "
            f"no hands, no text, no logos, no desk or table."
            + (f" The author's picture style: {style}." if style else ""))


def flatten(img: Image.Image, tol: int = 12) -> Image.Image:
    """Every pixel within tol of the cream becomes exactly the cream: the model's paper isn't quite flat (a faint
    darker panel behind the objects in a 2 Dec 2026 test), and his background is one colour edge to edge. The
    drawing's lines and washes sit well outside tol, and a feathered edge keeps it from looking cut out."""
    from PIL import ImageChops, ImageFilter
    img = img.convert("RGB")
    flat = Image.new("RGB", img.size, BG)
    diff = ImageChops.difference(img, flat)
    far = Image.eval(ImageChops.lighter(ImageChops.lighter(*diff.split()[:2]), diff.split()[2]), lambda v: 255 if v > tol else 0)
    mask = far.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3))   # the drawing, a touch wider, soft edge
    return Image.composite(img, flat, mask)


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT, size)


def letter(pic: Image.Image, words: dict) -> Image.Image:
    """The drawing at 16:9 with the words set over its empty top: centred, line 1 navy, line 2 orange, both slightly
    thickened (his lettering is heavier than the font), the subtitle in plain navy under them."""
    import carousel as C
    img = C._cover_crop(pic, W, H)
    free, boxed, bg = C._free_top(img)
    if boxed:
        raise ValueError("the object sits in a box of another colour, not on the cream")
    if free < TEXT_SPACE - 0.04:
        img = C._lower_picture(img, free, bg, target=TEXT_SPACE)
        free, boxed, bg = C._free_top(img)
    if free < TEXT_SPACE - 0.06:
        raise ValueError(f"the drawing starts {free:.0%} down, no room for the words")
    # the model's cream drifts (peachier than his): shift the whole picture so its background is exactly his cream
    shift = [BG[i] - int(bg[i]) for i in range(3)]
    if any(abs(d) > 2 for d in shift) and all(abs(d) < 40 for d in shift):
        img = Image.merge("RGB", [band.point(lambda v, d=d: max(0, min(255, v + d)))
                                  for band, d in zip(img.convert("RGB").split(), shift)])
    img = flatten(img)
    draw = ImageDraw.Draw(img)
    l1, l2, sub = words["line1"], words["line2"], words.get("subtitle", "")
    top, bottom, max_w = int(H * 0.055), int(H * min(free, TEXT_SPACE + 0.02) - H * 0.055), int(W * 0.80)
    for s in range(170, 60, -4):
        f = _font(s)
        sw = max(1, s // 34)
        # the subtitle sized on its own (about half the headline, narrower if long), so a long sentence no longer
        # shrinks the headline below his
        ss = int(s * 0.46)
        while sub and ss > 26 and draw.textlength(sub, font=_font(ss)) > W * 0.74:
            ss -= 2
        fs = _font(ss)
        block = s * 0.98 * 2 + (ss * 1.35 + s * 0.2 if sub else 0)
        if max(draw.textlength(l1, font=f), draw.textlength(l2, font=f)) + 2 * sw <= max_w and top + block <= bottom:
            break
    y = top
    for text, colour in ((l1, NAVY), (l2, ORANGE)):
        x = (W - draw.textlength(text, font=f)) / 2
        draw.text((x, y), text, font=f, fill=colour, stroke_width=sw, stroke_fill=colour)
        y += s * 0.98
    if sub:
        y += s * 0.2
        draw.text(((W - draw.textlength(sub, font=fs)) / 2, y), sub, font=fs, fill=NAVY)
    return img


def make(post_text: str, company: dict | None, tries: int = 3, keep_best: bool = False) -> dict | None:
    """{png, format, kind, alt, headline} in the author's template, or None (the caller uses its usual picture).
    Up to three ideas, each a different object. Relevance is scored on its own (his own best picture scored 8, his
    weaker one 6): the first at REL_GOOD or better is used; otherwise the best that reached REL_FLOOR; otherwise None.
    Craft only has to reach CRAFT_FLOOR, because the judge marks his chosen soft-sketch style 5-6 even on his own.
    keep_best: the author asked for their design by name (5 Dec 2026: Sam picked "Your design" on Write and got a
    different design when both tries missed the floors), so the best drawing that passed the blocker check is kept
    whatever its scores, and also when the judge can't answer. A drawing the judge says contradicts the post or
    belongs to another subject is still refused."""
    words, best, tried = None, None, []
    any_best = None   # (relevance, craft, picture, words) of every drawing that passed the blocker check
    for attempt in range(max(1, tries)):
        words = words_for(post_text, company, avoid="; ".join(tried))
        if not words:
            break
        tried.append(words["object"][:120])
        im = _draw(post_text, company, words, 0)   # the blocker check (spelling, meaning, mistakes) still applies
        if im is None:
            logger.info(f"[Banner] try {attempt + 1}: the drawing failed the check ({words['object'][:80]!r})")
            continue
        craft, rel, why = _scores(im, post_text, company)
        if rel is None or craft is None:      # the judge couldn't answer: their design stands, anyone else's waits
            if keep_best and any_best is None:
                any_best = (0, 0, im, words)
            break
        logger.info(f"[Banner] try {attempt + 1}: relevance {rel}, craft {craft} ({why[:140]})")
        if craft == 0:  # A visual veto cannot become the best manual option.
            continue
        if any_best is None or (rel, craft) > (any_best[0], any_best[1]):
            any_best = (rel, craft, im, words)
        if craft < CRAFT_FLOOR or why.startswith(_BELOW):
            continue
        if best is None or rel > best[0]:
            best = (rel, im, words)
        if rel >= REL_GOOD:
            break
    if best is None or best[0] < REL_FLOOR:
        if not (keep_best and any_best):
            return None
        logger.info(f"[Banner] below the floors, kept because the author asked for their design "
                    f"(relevance {any_best[0]}, craft {any_best[1]})")
        best = (any_best[0], any_best[2], any_best[3])
    _, im, words = best
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="PNG")
    return {"png": buf.getvalue(), "format": "concept", "kind": "sketch_banner", "band": "paper",
            "line": f"{words['line1']} {words['line2']}",
            "alt": (words.get("alt") or f"{words['line1']} {words['line2']}")[:200],
            "headline": f"{words['line1']} {words['line2']}", "words": words}


_BELOW = "Below the visual floors"


def _scores(im: Image.Image, post_text: str, company=None) -> tuple:
    """(craft, relevance, why) from the app's picture judge (carousel._CRAFT_SYSTEM), read separately; Nones when it
    can't answer, craft 0 when the drawing contradicts the post, why starting with _BELOW when it misses a floor."""
    import carousel as C
    from llm import look_json
    try:
        import visual_quality
        brand = C._review_brand(company)
        ask = ("Return JSON including integer score for craft (1 to 10) and one short reason in why. "
               + visual_quality.instructions(brand) + visual_quality.meaning_prompt(post_text or ""))
        r = look_json(ask, C._small_jpeg(im.copy(), 1100), system=C._CRAFT_SYSTEM) or {}
        values = visual_quality.scores(r, branded=bool(brand), extra=("score", "relevance"))
        if not values:
            return None, None, ""
        if values["meaning"] in ("conflict", "unrelated"):
            return 0, 0, "The drawing says something else than the post"
    except Exception:
        return None, None, ""
    why = str(r.get("why") or "")
    # Worth another try only when it can't be read at a glance. The judge marks this chosen style low on originality
    # every time, and relevance has its own floors in make().
    if min(values["clarity"], values["readability"]) < visual_quality.MINIMUM["clarity"]:
        why = f"{_BELOW}: {why}"
    return values["score"], values["relevance"], why


def _draw(post_text: str, company: dict | None, words: dict, judge_min: int = TEMPLATE_JUDGE_MIN):
    import carousel as C
    import picture_style
    check = (f"This picture was made for a LinkedIn post in the author's fixed template. The two lines of capitals and "
             f"the sentence at the top are set by Voyce in the author's font: never ask to change their words or font; "
             f"every fix must be to the drawing below them.\n"
             f"THE WORDS: \"{words['line1']} {words['line2']}\" / \"{words.get('subtitle', '')}\"\n"
             f"THE DRAWING SHOULD BE: {words['object']}, as a pencil sketch with one burnt-orange accent, on flat cream, "
             f"with no other words, letters, logos, people or hands\n"
             + (f"WHAT IT MUST MAKE OBVIOUS (a MEANING blocker when the drawing shows something else, e.g. the wrong side "
                f"of a scale down, or the different object not clearly different): {words['link']}\n" if words.get("link") else "")
             + f""
             f"THE POST IT GOES WITH (start): {(post_text or '')[:500]}")
    # the craft judge marks this soft-sketch look as "standard AI illustration"; it is the style the author chose, so
    # the bar sits lower here (relevance and the blocker check still apply in full)
    return C._checked_image(_prompt(words, picture_style.for_prompt(company)), check, ratio="16:9", size=C.AI_IMAGE_SIZE,
                            compose=lambda pic: letter(pic, words), quick=True, judge_min=judge_min,
                            point=post_text or "")
