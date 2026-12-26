"""Illustrations for specific parts of a system. Never reorder the source labels."""
import re

from carousel import _mix


# The drawing has fixed physical anchors. Every label must match its own
# anchor exclusively. Ambiguous topics and different orders use a plain guide.
_PATTERNS = {
    "soil": (r"soil|soils", r"litter|mulch", r"roots?|rooted", r"clay|subsoil"),
    "stack": (r"apps?|application|software|stack|website|web",
              r"ui|interface|front[ -]?end", r"api|apis|service layer", r"database|databases|data store|storage"),
    "checkout": (r"checkout|check[ -]out", r"cart|basket|order summary",
                 r"shipping|delivery|freight", r"payment|payments|pay|billing"),
    "house": (r"houses?|homes?|building|buildings", r"roof|roofs|roofing",
              r"window|windows|glazing", r"foundation|foundations|footings|slab"),
    "email": (r"email|emails|newsletter|newsletters", r"subject|subject line",
              r"opening|body|introduction|first paragraph", r"cta|call[ -]to[ -]action|action button"),
}


def match(heading, items):
    if len(items) != 3:
        return ""
    def has(pattern, text):
        return re.search(r"\b(?:" + pattern + r")\b", text, re.I) is not None
    hits = []
    for name, (topic, *anchors) in _PATTERNS.items():
        if has(topic, heading) and all(
            [j for j, pattern in enumerate(anchors) if has(pattern, item)] == [i]
            for i, item in enumerate(items)
        ):
            hits.append(name)
    return hits[0] if len(hits) == 1 else ""


def callouts(p, items, anchors):
    for label, (x, y) in zip(items, anchors):
        p.d.line((x,y,603,y), fill=p.bg, width=13)
        p.d.line((x,y,603,y), fill=p.ink, width=4)
        p.d.ellipse((x-15,y-15,x+15,y+15), fill=p.ink,outline=p.bg,width=4)
        p.text(label,(626,y-87,382,174),50,"bold")


def soil(p, items):
    d = p.d
    # A section through three strata, with drawn leaf litter, roots and clay seams.
    d.rounded_rectangle((80,557,539,1148),26,fill=p.hot)
    d.rectangle((80,602,539,938),fill=p.tint)
    for i in range(38):
        x,y = 102+(i*97)%410,627+(i*41)%285
        d.ellipse((x-4,y-3,x+4,y+3),fill=p.rule_color)
    for i in range(6):
        y = 960+31*i
        for x in range(102+25*(i%2),474,87):
            d.line((x,y,x+62,y-6),fill=p.bg,width=4)
    for i in range(13):
        x,y = 89+i*34,553-(i%3)*6
        d.polygon([(x,y),(x+13,y-14),(x+41,y-16),(x+25,y-2)],fill=p.ink)
    for x,y in [(172,453),(287,418),(384,475)]:
        d.line((x,y+18,x,578),fill=p.hot,width=9)
        for k in (-1,1):
            b=y+26*(k+1)//2
            d.polygon([(x,b+55),(x+k*46,b+40),(x+k*61,b),(x+k*14,b+14)],fill=p.hot)
            d.line((x+k*12,b+42,x+k*40,b+18),fill=p.bg,width=3)
        d.line([(x,576),(x+6,672),(x-22,754),(x+3,832),(x-14,895)],p.ink,6)
        for j,(a,b) in enumerate([(3,642),(-5,707),(-16,777),(0,832)]):
            k=(-1)**j
            d.line([(x+a,b),(x+41*k,b+29),(x+56*k,b+54)],p.ink,4)
    callouts(p,items,[(463,559),(365,757),(458,1047)])


def stack(p, items):
    d = p.d
    for i,y in enumerate((973,749,525)):
        top = [(89,y),(309,y-96),(529,y),(309,y+96)]
        edge = [(89,y),(309,y+96),(529,y),(529,y+41),(309,y+137),(89,y+41)]
        d.polygon(edge,fill=p.ink)
        d.polygon(top,fill=p.hot if i==2 else p.tint,outline=p.ink,width=5)
        d.line((310,y+96,310,y+132),fill=p.bg,width=3)
        for dx in (0,17,34):
            cy = y+45-dx*0.435
            d.ellipse((458+dx,cy-4,466+dx,cy+4),fill=p.bg)
        if i==0:
            for offset in (18,0,-18):
                d.ellipse((250,y+offset-24,368,y+offset+24),fill=p.hot,outline=p.bg,width=4)
        elif i==1:
            d.line((235,y,383,y),fill=p.hot,width=6)
            for x in (235,309,383):
                d.ellipse((x-14,y-14,x+14,y+14),fill=p.hot)
        else:
            d.polygon([(216,y),(309,y-39),(402,y),(309,y+39)],outline=p.bg,width=5)
            d.line((243,y+9,330,y-27),fill=p.bg,width=5)
    callouts(p,items,[(483,525),(483,749),(483,973)])


def house(p, items):
    d = p.d
    d.rectangle((131,683,500,1035),fill=p.tint,outline=p.ink,width=7)
    d.rectangle((414,490,464,633),fill=p.hot)
    d.polygon([(79,675),(315,442),(552,675),(552,713),(79,713)],fill=p.hot)
    d.line([(119,674),(315,482),(511,674),(119,674)],fill=p.bg,width=7)
    d.line((315,485,315,674),fill=p.bg,width=7)
    for x in (218,412):
        d.line((x,581,315,674),fill=p.bg,width=7)
    d.rectangle((169,789,286,1035),fill=p.ink)
    d.ellipse((257,906,271,920),fill=p.bg)
    d.rectangle((326,773,469,918),fill=p.bg,outline=p.hot,width=11)
    d.line((398,783,398,912),fill=p.hot,width=8)
    d.line((334,843,461,843),fill=p.hot,width=8)
    d.rectangle((98,1034,532,1132),fill=p.ink)
    for x in range(116,483,38):
        d.line((x,1115,x+29,1052),fill=p.bg,width=3)
    callouts(p,items,[(436,586),(462,844),(487,1084)])

def checkout(p, items):
    d = p.d
    d.rounded_rectangle((122,418,511,1161),59,fill=p.ink)
    d.rounded_rectangle((136,432,497,1147),46,fill=p.bg)
    d.rounded_rectangle((254,450,378,472),11,fill=p.ink)
    for i,y in enumerate((579,789,999)):
        d.rounded_rectangle((159,y-83,471,y+83),18,fill=p.tint)
        for j in range(2):
            d.line((301,y-21+j*42,421-38*j,y-21+j*42),fill=p.ink if j==0 else p.rule_color,width=9)
        if i==0:
            d.arc((206,y-50,240,y+10),180,360,fill=p.hot,width=7)
            d.polygon([(184,y-27),(262,y-27),(271,y+43),(175,y+43)],fill=p.hot)
        elif i==1:
            d.rectangle((174,y-37,239,y+18),fill=p.hot)
            d.polygon([(244,y-20),(259,y-20),(276,y+1),(276,y+18),(244,y+18)],fill=p.hot)
            for x in (197,256):
                d.ellipse((x-12,y+9,x+12,y+33),fill=p.ink,outline=p.tint,width=3)
        else:
            d.rounded_rectangle((174,y-34,271,y+34),10,fill=p.hot)
            d.rectangle((174,y-18,271,y-6),fill=p.bg)
            d.line((187,y+16,215,y+16),fill=p.bg,width=5)
    d.rounded_rectangle((252,1110,380,1118),4,fill=p.ink)
    callouts(p,items,[(445,579),(445,789),(445,999)])


def email(p, items):
    d = p.d
    # Use the author's own labels as the subject, body and button.
    d.polygon([(87,739),(540,415),(993,739),(993,1140),(87,1140)],fill=p.ink)
    d.rounded_rectangle((167,482,913,1073),24,fill=p.tint,outline=p.ink,width=5)
    for x in (215,242,269):
        d.ellipse((x,509,x+13,522),fill=p.hot)
    d.line((172,549,908,549),fill=p.ink,width=3)
    p.centered(items[0],540,612,677,104,58,40,p.ink)
    d.line((234,676,846,676),fill=p.rule_color,width=3)
    p.centered(items[1],540,740,634,110,46,38,p.ink,"regular")
    d.rounded_rectangle((298,811,782,915),44,fill=p.hot)
    p.centered(items[2],540,863,388,88,44,36,p.bg)
    side = _mix(p.bg,p.hot,.76)
    d.polygon([(87,739),(540,1046),(993,739),(993,1140),(87,1140)],fill=side)
    d.polygon([(87,1140),(540,944),(993,1140)],fill=p.hot)
    d.line([(87,1140),(540,944),(993,1140)],fill=p.bg,width=6)


DRAW = {"house":house, "soil":soil, "stack":stack, "email":email, "checkout":checkout}
