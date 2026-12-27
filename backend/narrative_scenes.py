"""Illustrated explainers. Only explicit roles establish relationships in the drawing."""
from copy import copy
import re

from PIL import Image, ImageDraw
from carousel import _mix

ROLES = {
    "storyboard": ("Before", "Action", "After"),
    "decision": ("Yes", "No"),
    "iceberg": ("Visible", "Hidden"),
}
STORY_KEYS = (("before", "problem", "challenge"), ("action", "change"), ("after", "result", "outcome"))
NAMES = {"storyboard": "Before, action, after", "decision": "Yes or no", "iceberg": "Seen and unseen"}   # as on Write


def match(heading, items):
    if len(items) not in (2,3) or not all(isinstance(s,str) for s in items):
        return ""
    fields = [s.partition(":") for s in items]
    if all(re.fullmatch(r"\s*[$€£₹]?[-+]?\d[\d.,]*%?\s*", body) for _, _, body in fields):
        return ""
    if not all(sep and body.strip() for _, sep, body in fields):
        return ""
    keys = [k.strip().casefold() for k, _, _ in fields]
    if len(keys) == 3 and all(key in options for key, options in zip(keys, STORY_KEYS)):
        return "storyboard"
    for kind, roles in ROLES.items():
        if keys == [r.casefold() for r in roles]:
            if kind == "decision" and not heading.strip().endswith("?"):
                return ""
            return kind
    return ""


def from_post(text):
    """Find a single, complete set of labelled lines under a short heading."""
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    if not lines:
        return None
    title = re.sub(r"^title:\s*", "", lines[0], flags=re.I)
    if not title or len(title)>70:
        return None
    found = []
    for layout, roles in ROLES.items():
        keys = {s.casefold() for s in roles}
        if layout == "storyboard":
            keys = set().union(*STORY_KEYS)
        items = [s for s in lines if ":" in s and s.partition(":")[0].strip().casefold() in keys]
        kind = match(title, items)
        if kind and lines[0] not in items:
            found.append((kind, title, items))
    return found[0] if len(found)==1 else None


def _iceberg(p, values):
    # Waterline separates the two supplied ideas. The facets encode no quantities.
    art = Image.new("RGB", (1840, 1500), p.bg)
    d = ImageDraw.Draw(art)
    def poly(points, fill):
        d.polygon([(2*x,2*y) for x,y in points],fill=fill)
    def tint(t):
        return _mix(p.bg,p.hot,t)
    d.rectangle((0,574,1840,1500),fill=p.ink)
    d.ellipse((236,102,514,380),fill=tint(.17))
    for x,y in ((65,78),(100,53),(352,160)):
        d.line([(2*x,2*y),(2*x+17,2*y+8),(2*x+34,2*y)],fill=p.hot,width=4)
    a,b,c,e,f,g,h = (43,287),(145,205),(169,156),(211,173),(276,82),(314,174),(437,287)
    m,n = (246,287),(334,287)
    poly([a,b,c,e,f,g,h],p.hot)
    poly([a,b,c,(184,249),m],tint(.62))
    poly([c,e,(184,249)],tint(.36))
    poly([e,f,m,(184,249)],tint(.77))
    poly([f,g,n,m],tint(.30))
    poly([g,(356,211),h,n],tint(.48))
    poly([a,(184,249),m],tint(.94))
    for x,y in ((26,353),(119,582),(398,631),(62,502),(429,494)):
        for off,r in ((0,5),(20,3)):
            d.ellipse((2*x-r*2,2*(y+off-r),2*(x+r),2*(y+off+r)),outline=tint(.53),width=2)
    u,v,w,z = (84,445),(172,574),(279,696),(366,516)
    core = (232,425)
    poly([a,h,(421,403),z,w,v,u],tint(.68))
    poly([a,m,core],tint(.22))
    poly([a,core,u],tint(.45))
    poly([u,core,v],tint(.6))
    poly([v,core,w],tint(.34))
    poly([core,m,n],tint(.49))
    poly([core,n,z],tint(.81))
    poly([n,h,z],tint(.38))
    poly([core,z,w],tint(.94))
    d.line((0,574,1840,574),fill=tint(.5),width=7)
    for x,y,width in ((28,301,85),(242,310,112),(390,296,70),(141,327,48)):
        d.line((2*x,2*y,2*(x+width),2*y),fill=p.bg,width=5)
    p.im.paste(art.resize((920,750),Image.Resampling.LANCZOS),(80,418))
    p.text("VISIBLE",(574,447,396,56),32,"bold",p.hot)
    p.text(values[0],(574,511,399,171),48,"bold")
    p.text("HIDDEN",(574,772,396,56),32,"bold",p.bg)
    p.text(values[1],(574,841,399,247),48,"bold",p.bg)


def _decision(p, values):
    # One fork, two equal branches. Neither direction indicates a preferred answer.
    d = p.d
    same = min(p.centered(v,540,961,382,224,51,28,p.ink,measure=True) for v in values)   # neither answer looks bigger
    for side, label in enumerate(ROLES["decision"]):
        cx = 302+476*side
        x = cx-222
        d.line((540,502,cx,502,cx,606),fill=p.hot,width=7)
        d.polygon([(cx-18,591),(cx+18,591),(cx,615)],fill=p.hot)
        d.rounded_rectangle((x,646,x+444,1130),30,fill=p.tint)
        p.centered(label.upper(),cx,738,370,98,68,36,p.hot,"display")
        d.line((x+42,815,x+402,815),fill=p.rule_color,width=3)
        p.centered(values[side],cx,961,382,224,same,28,p.ink)
    d.polygon([(540,408),(641,502),(540,596),(439,502)],fill=p.hot)
    p.centered("?",540,507,110,134,100,64,p.bg,"display")


# Concrete details only. Multiple possible subjects use a neutral chapter number.
_MOTIFS = {
    "paper": r"document|brief|quote|proposal|invoice|form|contract|application|report|draft",
    "mail": r"email|inbox|mail|reply|replies|replied|message|note",
    "date": r"calendar|date|deadline|appointment|schedule|slot",
    "book": r"books?|textbooks?|reading|definition|glossary",
    "exercise": r"worksheet|exercises?|assignment|quiz|practice problem",
    "question": r"questions?|clarification",
    "clock": r"wait|waiting|waited|delay|hours?|minutes?|late",
    "parcel": r"parcels?|cardboard box(?:es)?|shipping box(?:es)?",
    "barcode": r"(?:parcel |product )?bar[ -]?codes?",
    "truck": r"trucks?|lorry|lorries|delivery vans?",
    "code": r"(?:source|application|production|python) code|code reviews?|codebases?|pull requests?|code snippets?",
    "database": r"databases?|sql quer(?:y|ies)",
    "dashboard": r"(?<!car )(?<!vehicle )(?<!truck )dashboards?",
    "cart": r"(?<!golf )(?:shopping |checkout )?carts?",
    "price_tag": r"(?:price|shelf) tags?",
    "receipt": r"(?:sales |store |paper )?receipts?(?! of\b)",
    "plan": r"floor[ -]?plans?|architectural drawings?",
    "roof": r"(?<!through the )roofs?|roofing",
    "keys": r"(?:house|apartment|door|office|property|front door) keys?",
}

# Match whole phrases first, so an application code review does not become a form.
_PATTERNS = {k: re.compile(r"\b(?:" + v + r")\b", re.I) for k,v in _MOTIFS.items()}


def motif_for(value, seen=()):
    """The one thing the line is about. seen: what earlier steps already show, so a repeat gives way to the line's
    other subject, or to none (the step's number)."""
    # Sort longer phrases first at each offset and ignore contained matches.
    matches = sorted((m.start(), -m.end(), key) for key, pattern in _PATTERNS.items()
                     for m in pattern.finditer(value))
    subjects = set()
    right = -1
    for _, neg_end, key in matches:
        if -neg_end > right:
            subjects.add(key)
            right = -neg_end
    subjects -= set(seen)
    return next(iter(subjects)) if len(subjects) == 1 else None


def _panel(p, value, i, y, framed=True, seen=()):
    motif = motif_for(value, seen)
    d = p.d
    if framed:
        d.rounded_rectangle((82,y,367,y+214),20,fill=p.tint)
    import story_art
    if motif not in story_art.DRAW:
        d.ellipse((148,y+26,308,y+186),fill=_mix(p.bg,p.hot,.21))
    if not motif:
        p.centered(f"{i+1:02}",224,y+108,240,164,136,60,p.hot,"display")
        return
    if motif in story_art.DRAW:
        story_art.draw(p, motif, y)
    elif motif=="mail":
        d.rounded_rectangle((133,y+56,317,y+164),10,fill=p.bg,outline=p.ink,width=5)
        d.line([(137,y+158),(224,y+89),(312,y+158)],fill=p.ink,width=4)
        d.polygon([(133,y+58),(317,y+58),(225,y+128)],fill=p.hot)
    elif motif=="date":
        d.rounded_rectangle((145,y+49,305,y+175),12,fill=p.bg,outline=p.ink,width=5)
        d.rectangle((146,y+49,304,y+86),fill=p.hot)
        for x in (180,270):
            d.rounded_rectangle((x-5,y+32,x+5,y+67),5,fill=p.ink)
        for x in range(164,285,34):
            for v in (99,132):
                d.rectangle((x,y+v,x+18,y+v+17),fill=p.rule_color)
    elif motif=="book":
        # Two facing pages with a curved gutter and a ribbon bookmark.
        d.rounded_rectangle((127,y+54,321,y+172),10,fill=p.hot)
        for sign in (-1,1):
            page = [(224,y+57),(224+sign*35,y+38),(224+sign*87,y+38),
                    (224+sign*87,y+151),(224+sign*35,y+151),(224,y+164)]
            d.polygon(page,fill=p.bg,outline=p.ink,width=4)
            for offset in (72,94,116):
                d.line((224+sign*23,y+offset,224+sign*68,y+offset),p.ink,width=4)
        d.polygon([(157,y+38),(175,y+38),(175,y+90),(166,y+82),(157,y+90)],p.hot)
    elif motif=="exercise":
        d.rounded_rectangle((149,y+36,301,y+181),10,fill=p.ink)
        d.rounded_rectangle((156,y+43,294,y+174),6,fill=p.bg)
        d.rounded_rectangle((195,y+26,255,y+57),9,fill=p.hot)
        for offset in (81,115,149):
            d.rectangle((172,y+offset-9,189,y+offset+8),outline=p.ink,width=3)
            d.line((204,y+offset,271,y+offset),p.ink,width=4)
        d.polygon([(245,y+133),(308,y+70),(325,y+87),(262,y+150),(238,y+157)],p.hot)
        d.line((303,y+77,317,y+91),p.bg,width=4)
    elif motif=="question":
        d.rounded_rectangle((148,y+43,302,y+150),30,fill=p.hot)
        d.polygon([(174,y+142),(174,y+179),(215,y+142)],p.hot)
        p.centered("?",225,y+98,115,95,80,42,p.bg,"display")
    elif motif=="clock":
        d.ellipse((155,y+38,295,y+178),fill=p.bg,outline=p.hot,width=9)
        d.line([(225,y+62),(225,y+108),(256,y+129)],fill=p.ink,width=8)
        d.ellipse((216,y+99,234,y+117),fill=p.ink)
    else:
        d.rounded_rectangle((155,y+45,278,y+189),10,fill=p.hot)
        d.rounded_rectangle((173,y+24,296,y+171),10,fill=p.bg,outline=p.ink,width=5)
        for j,length in enumerate((60,84,78,46)):
            d.line((192,y+56+j*25,192+length,y+56+j*25),fill=p.ink if j else p.hot,width=6)


def story_layout(values, labels):
    """Keep numbered fallbacks in rows. Give explicit results more room."""
    if not all(motif_for(value) for value in values):
        return "rows"
    if labels[-1].casefold() in {"result", "outcome"} or (
        len(values[2]) > 41 and len(values[2]) == max(map(len, values))
    ):
        return "outcome"
    if max(map(len, values)) <= 42:
        return "columns"
    return "rows"


def _vignette(p, value, i, cx, cy, seen=()):
    # Reuse the exact illustrations and typefaces from the vertical sequence.
    tile = copy(p)
    # Preserve the background beneath the tile, including any rounded inset.
    tile.im = p.im.crop((cx-225, cy-107, cx+143, cy+109))
    tile.d = ImageDraw.Draw(tile.im)
    _panel(tile, value, i, 0, framed=False, seen=seen)
    p.im.paste(tile.im.crop((82, 0, 368, 215)), (cx-143, cy-107))


def _columns(p, values, labels):
    import story_art
    scenic = story_art.panorama(p, [motif_for(value) for value in values])
    if not scenic:
        p.d.rounded_rectangle((80, 425, 1000, 1154), 30, fill=p.tint)
    for i, (label, value) in enumerate(zip(labels, values)):
        x = 240 + 300*i
        if not scenic:
            _vignette(p, value, i, x, 591, [motif_for(v) for v in values[:i]])
        if i < 2:
            p.d.line((x+49, 752, x+251, 752), fill=p.hot, width=3)
            p.d.line([(x+233, 740), (x+251, 752), (x+233, 764)], fill=p.hot, width=4)
        p.d.ellipse((x-33,719,x+33,785), fill=p.hot)
        p.centered(str(i+1), x, 752, 52, 52, 34, 30, p.bg)
        p.centered(label.upper(), x, 837, 278, 51, 31, 28, p.hot)
        p.centered(value, x, 996, 270, 236, 40, 34, p.ink, top=True)


def _outcome(p, values, labels):
    p.d.line((540, 430, 540, 822), fill=p.rule_color, width=3)
    for i, x in enumerate((300, 780)):
        _vignette(p, values[i], i, x, 525, [motif_for(v) for v in values[:i]])
        p.centered(labels[i].upper(), x, 663, 422, 48, 32, 28, p.hot)
        p.centered(values[i], x, 758, 422, 144, 42, 34, p.ink)
    p.d.rounded_rectangle((80, 868, 1000, 1164), 28, fill=p.hot)
    p.d.rounded_rectangle((109, 900, 395, 1132), 22, fill=p.bg)
    _vignette(p, values[2], 2, 252, 1016, [motif_for(v) for v in values[:2]])
    p.text(labels[2].upper(), (423, 888, 545, 56), 32, "bold", p.bg)
    p.text(values[2], (423, 948, 545, 190), 53, "bold", p.bg)


def _stacked(p, values):
    # Both outcomes get the same space, colour and type hierarchy.
    same = min(p.centered(v, 660, 595, 595, 284, 53, 34, p.ink, measure=True) for v in values)
    for i, label in enumerate(ROLES["decision"]):
        y = 425 + 386*i
        p.d.rounded_rectangle((80, y, 1000, y+340), 28, fill=p.tint)
        p.d.rounded_rectangle((80, y, 311, y+340), 28, fill=p.hot)
        p.d.polygon([(310,y+138),(342,y+170),(310,y+202)], fill=p.hot)
        p.centered(label.upper(), 195, y+170, 192, 120, 76, 48, p.bg, "display")
        p.centered(values[i], 660, y+170, 595, 284, same, 34, p.ink)


def _waterline(p, values):
    # The shoreline is decorative. Its depth doesn't encode a measured ratio.
    d = p.d
    def tint(t):
        return _mix(p.bg, p.hot, t)
    d.rectangle((80,420,1000,710), fill=p.tint)
    d.rectangle((80,710,1000,1160), fill=p.ink)
    d.ellipse((778,458,906,586), fill=tint(.34))
    a,b,c,e,f = (694,710),(780,582),(812,609),(882,509),(980,710)
    ridge, low, tip = (852,710),(922,894),(828,1114)
    for points, color in (
        ([a,b,c,ridge],p.hot), ([c,e,ridge],tint(.58)), ([ridge,e,f],p.hot),
        ([a,ridge,(743,931)],tint(.34)), ([ridge,f,low],tint(.55)),
        ([ridge,low,tip],tint(.84)), ([(743,931),ridge,tip],tint(.65))
    ):
        d.polygon(points, fill=color)
    d.line((80,710,1000,710), fill=p.bg, width=5)
    for x,y,r in ((957,825,8),(953,863,4),(722,985,5),(734,1015,10)):
        d.ellipse((x-r,y-r,x+r,y+r), outline=tint(.48), width=3)
    p.text("VISIBLE", (117,445,550,54), 32, "bold", p.hot)
    p.text(values[0], (117,509,550,175), 51, "bold")
    p.text("HIDDEN", (117,751,550,56), 32, "bold", p.bg)
    p.text(values[1], (117,830,550,286), 50, "bold", p.bg)


def _scene(p, values, labels):
    import story_art
    if not story_art.panorama(p, [motif_for(value) for value in values]):
        raise OverflowError("No shared setting")
    for i, (label, value) in enumerate(zip(labels, values)):
        y = 744 + 141*i
        if i == 1:
            p.d.line((80,y,1000,y),fill=p.rule_color,width=3)
        if i == 2:
            p.d.rounded_rectangle((80,y,1000,y+141),20,fill=p.hot)
        p.centered(label.upper(), 207, y+70, 232, 69, 33, 28, p.bg if i==2 else p.hot)
        p.centered(value, 654, y+70, 641, 124, 46, 34, p.bg if i==2 else p.ink)


def _storyboard(p, values, labels, avoid=()):
    preferred = story_layout(values, labels)
    import story_art
    motifs = [motif_for(value) for value in values]
    family, _ = story_art.scene_fit(motifs)
    layouts = [preferred]
    if family in ("software", "retail"):
        compact = preferred != "outcome" and max(map(len, values)) <= 46
        layouts = ["columns", "scene"] if compact else ["scene", preferred]
    if all(motifs):
        layouts.extend(["rows", "columns", "outcome"])
    _compose(p, "storyboard", layouts, avoid, values, labels)


def _compose(p, kind, layouts, avoid, *args):
    # Try unseen compositions first. A legible repeat beats losing a label.
    options = sorted(dict.fromkeys(layouts), key=lambda name: f"{kind}:{name}" in avoid)
    for name in options:
        try:
            _DRAW[name](p, *args)
        except OverflowError:
            p.d.rectangle((80, 400, 1000, 1180), fill=p.bg)
            continue
        p.im.info["guide_design"] = f"{kind}:{name}"
        if kind == "storyboard":
            p.im.info["story_layout"] = name
        return
    raise OverflowError("No composition fits the supplied labels.")


def _rows(p, values, labels):
    for i,(key,value) in enumerate(zip(labels, values)):
        y = 424+i*254
        if i:
            p.d.line((224,y-40,224,y),fill=p.hot,width=5)
            p.d.polygon([(211,y-19),(237,y-19),(224,y-3)],fill=p.hot)
        _panel(p,value,i,y,seen=[motif_for(v) for v in values[:i]])
        p.text(key.upper(),(414,y,586,55),33,"bold",p.hot)
        p.text(value,(414,y+61,586,151),50,"bold")


_DRAW = {"scene": _scene, "rows": _rows, "columns": _columns, "outcome": _outcome,
         "fork": _decision, "stacked": _stacked, "peak": _iceberg, "waterline": _waterline}


DESIGNS = {"storyboard": ("rows", "columns", "outcome", "scene"),
           "decision": ("fork", "stacked"), "iceberg": ("peak", "waterline")}


def draw(p, kind, items, avoid=(), design="auto"):
    values = [s.partition(":")[2].strip() for s in items]
    if design != "auto":
        if design not in DESIGNS.get(kind, ()):
            raise ValueError("Choose a layout for the selected illustration.")
        if design == "scene":
            import story_art
            if not story_art.scene_fit([motif_for(v) for v in values])[0]:
                raise ValueError("A connected scene needs three distinct objects in the same setting. Try vertical rows or Auto.")
        args = ([s.partition(":")[0].strip() for s in items],) if kind == "storyboard" else ()
        return _compose(p, kind, [design], (), values, *args)
    if kind == "storyboard":
        return _storyboard(p, values, [s.partition(":")[0].strip() for s in items], avoid)
    if kind == "decision":
        layouts = ["fork", "stacked"]
        if max(map(len, values)) > 45:
            layouts.reverse()
    elif kind == "iceberg":
        layouts = ["peak", "waterline"]
        if len(values[0]) > 32 or len(values[1]) > 60:
            layouts.reverse()
    else:
        raise ValueError("Unknown scene type")
    _compose(p, kind, layouts, avoid, values)
