"""Local explainer illustrations for subjects with a concrete visual analogue."""
import re

import designs
import industry_scenes
import business_scenes
import narrative_scenes


def subject(heading, items, symbols):
    story = narrative_scenes.match(heading, items)
    if story:
        return story
    words = set(re.findall("[a-z]+", heading.lower()))
    if words & {"handoff", "handoffs", "referral", "referrals", "onboarding", "intake"}:
        if (2 <= len(items) <= 4 and len(set(symbols)) == len(items)
                and set(symbols) <= {"calendar", "people", "doc", "chat", "target", "money", "clock"}):
            return "handoff"
    amounts = sum(bool(re.search(r"[₹$€£]\s?\d|\b(?:Rs\.?|INR)\s?\d|\b\d[\d,.]*\s?(?:lakhs?|crores?|k|cr)\b", s, re.I)) for s in items)
    if (words & {"cost", "costs", "price", "bill", "fee", "fees", "paid", "spent"} and amounts == len(items)
            and 2 <= len(items) <= 5 and not words & {"reduce", "avoid", "prevent", "cut", "lower", "reducing", "cutting", "avoiding"}):
        return "receipt"
    return business_scenes.match(heading, items) or industry_scenes.match(heading, items)


def handoff(p, items, symbols):
    """One annotated intake form. Callouts follow the supplied field order."""
    d = p.d
    d.rounded_rectangle((99,486,494,1154),34,fill=p.rule_color)
    d.rounded_rectangle((80,465,475,1133),34,fill=p.hot)
    d.rounded_rectangle((101,488,454,1110),18,fill=p.bg)
    d.ellipse((229,416,325,512),fill=p.ink)
    d.ellipse((265,431,289,455),fill=p.bg)
    d.rounded_rectangle((167,461,387,522),16,fill=p.ink)
    d.line((199,499,355,499),fill=p.bg,width=6)
    step = 554//len(items)
    for i,(item,icon) in enumerate(zip(items,symbols)):
        y = 545+i*step+step//2
        d.rounded_rectangle((122,y-52,431,y+52),16,fill=p.tint)
        designs.icon(d,icon,174,y,31,p.hot,p.tint)
        gap = re.search(r"\b(no|unclear|missing|unknown|absent|without|unassigned)\b",item,re.I)
        if gap:
            for x in range(234,371,26):
                d.line((x,y+15,x+12,y+15),fill=p.hot,width=5)
        else:
            d.line((234,y-10,367,y-10),fill=p.ink,width=8)
            d.line((234,y+12,319,y+12),fill=p.rule_color,width=8)
        d.line((410,y,554,y),fill=p.bg,width=13)
        d.line((410,y,554,y),fill=p.ink,width=4)
        d.ellipse((394,y-16,426,y+16),fill=p.ink)
        d.ellipse((402,y-8,418,y+8),fill=p.bg)
        p.text(item,(576,y-step//2+8,424,step-16),50,"bold")


def receipt(p, heading, items):
    """Line items without invented totals, prices or proportions."""
    d = p.d
    d.rounded_rectangle((84,445,996,536),44,fill=p.ink)
    d.rounded_rectangle((117,477,963,505),14,fill=p.bg)
    # Perforated edge and a small offset shadow.
    edge = [(144+22*i,1130+18*(i%2)) for i in range(37)]
    paper = [(144,491),(936,491)] + list(reversed(edge))
    d.polygon([(x+13,y+16) for x,y in paper],fill=p.rule_color)
    d.polygon(paper,fill=p.tint,outline=p.hot,width=4)
    d.line((144,492,936,492),fill=p.hot,width=9)
    for x in range(188,886,28):
        d.line((x,569,x+14,569),fill=p.hot,width=4)
    # A clock belongs only to a time-related subject.
    if re.search(r"\b(waiting|delays?|late|time|hours|minutes|days)\b",heading,re.I):
        x,y = 889,505
        d.ellipse((x-93,y-93,x+93,y+93),fill=p.bg,outline=p.ink,width=7)
        d.ellipse((x-77,y-77,x+77,y+77),fill=p.hot)
        d.line([(x,y-55),(x,y),(x+40,y+22)],fill=p.bg,width=10,joint="curve")
        d.ellipse((x-9,y-9,x+9,y+9),fill=p.bg)
    step = 500//len(items)
    for i,item in enumerate(items):
        y = 585+i*step
        if i:
            d.line((192,y,888,y),fill=p.rule_color,width=3)
        d.ellipse((198,y+step//2-10,218,y+step//2+10),fill=p.hot)
        p.text(item,(249,y+5,634,step-10),54,"bold")
    for x in range(188,886,28):
        d.line((x,1093,x+14,1093),fill=p.hot,width=4)


def draw(page, heading, items, symbols, avoid=(), design="auto"):
    kind = subject(heading, items, symbols)
    if kind in narrative_scenes.ROLES:
        narrative_scenes.draw(page, kind, items, avoid, design)
    elif kind == "handoff":
        handoff(page,items,symbols)
    elif kind == "receipt":
        receipt(page,heading,items)
    elif kind in business_scenes.DRAW:
        business_scenes.DRAW[kind](page, items)
    elif kind in industry_scenes.DRAW:
        industry_scenes.DRAW[kind](page, items)
    else:
        return False
    page.im.info["guide_layout"] = kind
    return True
