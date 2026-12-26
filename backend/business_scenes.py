"""Business explainers selected by the relationships explicitly named in the copy."""
import re

from carousel import _mix


def split_label(text):
    match = re.fullmatch(r"(.{1,18}?)(?:\s*[:–—]\s*|\s+-\s+)(.+)", text.strip())
    if not match:
        return "", ""
    return tuple(s.strip() for s in match.groups())


# Labels are kept in author order. Never infer a process from the headline alone.
_GROUPS = {
    "roadmap": (r"roadmap|strategy|priorities|product plan",
                r"now|today|current", r"next|soon", r"later|future"),
    "gap": (r"gap|current vs target|current to future",
            r"today|now|current(?: state)?|as[ -]is", r"gap|barrier|blocker",
            r"target(?: state)?|future(?: state)?|goal|to[ -]be"),
    "cosell": (r"co[ -]?sell(?:ing)?|joint sales|partner sales",
               r"seller|sales|vendor|account executive", r"partner|reseller",
               r"both|shared|together|joint"),
}
_STAGES = (
    r"(?:(?:new|inbound|outbound|initial|raw|all) )?(?:leads?|prospects?|inquiries)",
    r"(?:(?:sales |marketing )?qualified (?:leads?|prospects?|opportunities)|qualification|discovery|opportunities|discovery calls?)",
    r"(?:proposals?|quotes?|demos?)(?: sent| delivered| booked)?",
    r"negotiations?|contracts?(?: sent)?",
    r"closed[ -]won|closed deals?|deals? won|wins?|(?:new |paying )?customers?|contracts? signed",
)


def match(heading, items):
    def has(pattern, value):
        return re.search(r"\b(?:" + pattern + r")\b", value, re.I) is not None

    if len(items)==3:
        fields = [split_label(item) for item in items]
        for name, (topic, *roles) in _GROUPS.items():
            if has(topic,heading) and all(body and re.fullmatch(role,key,re.I)
                                          for role,(key,body) in zip(roles,fields)):
                return name
    if (2 <= len(items) <= 4 and has(r"one[ -]on[ -]one|1[: -]1|1-on-1|coaching|check[ -]in",heading)
            and all(item.strip().endswith("?") for item in items)):
        return "coaching"
    if 3 <= len(items) <= 5 and has(r"(?:sales|deal|lead|conversion) funnel",heading):
        ranks = []
        for item in items:
            hits = [i for i,pattern in enumerate(_STAGES) if re.fullmatch(pattern,item.strip(),re.I)]
            if len(hits)!=1 or (ranks and hits[0]<=ranks[-1]):
                return ""
            ranks.append(hits[0])
        return "funnel"
    return ""


def eyebrow(heading, items):
    return {"roadmap":"Strategy", "funnel":"Sales stages", "coaching":"Coaching questions",
            "gap":"Gap analysis", "cosell":"Shared responsibilities"}.get(match(heading, items))


def roadmap(p, items):
    d = p.d
    # Two gentle bends between the three horizons.
    path = []
    for u in range(501):
        t = 1 - abs(250-u)/250
        path.append((round(166+150*t*t*(3-2*t)),530+u))
    d.line(path,fill=p.hot,width=50,joint="curve")
    for u in range(0,500,38):
        d.line(path[u:u+19],fill=p.bg,width=5)
    for i,item in enumerate(items):
        key, value = split_label(item)
        x,y = path[i*250]
        d.ellipse((x-74,y-74,x+74,y+74),fill=p.bg,outline=p.hot,width=6)
        d.ellipse((x-59,y-59,x+59,y+59),fill=p.hot)
        d.text((x,y),f"{i+1:02}",font=p.typeface(46,"bold"),anchor="mm",fill=p.bg)
        start = x+122
        p.text(key.upper(),(start,y-89,1000-start,52),38,"bold",p.hot)
        p.text(value,(start,y-29,1000-start,150),60,"bold")


def funnel(p, items):
    d = p.d
    n = len(items)
    step = 710//n
    for i,label in enumerate(items):
        y = 435+i*step
        w = 455-(245*i//n)
        base = 455-(245*(i+1)//n)
        end = y+step-29
        color = p.hot if i==n-1 else p.tint
        ink = p.bg if i==n-1 else p.ink
        d.polygon([(540-w,y+18),(540+w,y+18),(540+base,end),(540-base,end)],fill=color)
        d.ellipse((540-base,end-18,540+base,end+18),fill=color)
        d.ellipse((540-w,y,540+w,y+36),fill=_mix(color,ink,.22))
        p.centered(label,540,(y+end)//2+22,2*base-30,step-62,52,36,ink)


def coaching(p, items):
    d = p.d
    step = 746//len(items)
    for i,question in enumerate(items):
        y = 414+i*step
        x = 84+40*(i%2)
        end = y+step-56
        color = p.hot if i==len(items)-1 else p.tint
        ink = p.bg if i==len(items)-1 else p.ink
        d.rounded_rectangle((x,y,x+870,end),42,fill=color)
        d.polygon([(x+80,end-5),(x+62,end+32),(x+145,end-5)],fill=color)
        p.centered(question,x+435,(y+end)//2,790,end-y-20,60,38,ink)

def gap(p, items):
    d = p.d
    # The two endpoints sit on separate banks. The missing span is the gap.
    for i,x in ((0,80),(2,582)):
        key,body = split_label(items[i])
        p.centered(key.upper(),x+209,479,400,75,38,32,p.hot)
        p.centered(body,x+209,612,400,178,54,38,p.ink)
        d.rounded_rectangle((x,735,x+418,777),12,fill=p.ink)
        for a in (x+33,x+335):
            d.rectangle((a,777,a+50,878),fill=p.tint,outline=p.ink,width=5)
            d.rectangle((a-12,878,a+62,890),fill=p.ink)
    for y in range(760,935,27):
        d.line((540,y,540,y+15),fill=p.hot,width=6)
    d.rounded_rectangle((120,943,960,1152),32,fill=p.hot)
    key,body = split_label(items[1])
    p.centered(key.upper(),540,994,764,57,34,30,p.bg)
    p.centered(body,540,1077,774,116,54,36,p.bg)


def cosell(p, items):
    d = p.d
    for i,x in enumerate((80,560)):
        key,body = split_label(items[i])
        d.rounded_rectangle((x,425,x+440,748),32,fill=p.tint)
        p.centered(key.upper(),x+220,506,394,100,39,32,p.hot)
        p.centered(body,x+220,640,392,175,52,36,p.ink)
        d.line([(x+220,748),(x+220,822),(540,822)],fill=p.hot,width=7)
        d.ellipse((x+208,736,x+232,760),fill=p.hot)
    d.line((540,822,540,904),fill=p.hot,width=7)
    d.ellipse((522,804,558,840),fill=p.bg,outline=p.hot,width=7)
    d.rounded_rectangle((80,899,1000,1155),34,fill=p.hot)
    key,body = split_label(items[2])
    p.centered(key.upper(),540,969,812,78,38,32,p.bg)
    p.centered(body,540,1071,816,139,58,38,p.bg)


DRAW = {"roadmap":roadmap, "gap":gap, "coaching":coaching, "cosell":cosell, "funnel":funnel}
