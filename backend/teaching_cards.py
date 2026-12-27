"""Standalone teaching cards. Reuse the deck's full-field type fitting, without slide chrome."""
import re

from PIL import Image, ImageDraw

import carousel as C
import deck_lines as L
from deck_studio import Page


# Concrete nouns only. If any label lacks a distinct match, use the neutral bracket.
_SYMBOLS = {
    "calendar": "date dates calendar deadline deadlines meeting meetings appointment schedule",
    "people": "owner owners ownership stakeholder stakeholders team teams",
    "doc": "brief document documents paperwork notes contract context proposal",
    "chat": "reply replies feedback conversation conversations message messages",
    "money": "budget cost costs price pricing revenue spend",
    "clock": "time delay delays waiting hours minutes",
    "shield": "trust security safety protection privacy",
    "target": "goal goals objective objectives target targets",
    "search": "research search discovery",
}


def symbol(value):
    words = set(re.findall(r"[a-z]+", value.lower()))
    matches = [k for k, terms in _SYMBOLS.items() if words.intersection(terms.split())]
    return matches[0] if len(matches)==1 else None


class Guide(Page):
    def __init__(self, theme, editorial):
        t = L._theme(theme)
        self.bg, self.ink = t["bg"], t["ink"]
        if L._contrast(self.ink, self.bg) < 4.5:
            self.ink = max([(0,0,0), (255,255,255)], key=lambda c: L._contrast(c, self.bg))
        self.hot = L._readable(t["accent"], self.bg, self.ink, 5)
        self.tint = C._mix(self.bg, self.hot, .10)
        self.rule_color = C._mix(self.bg, self.ink, .23)
        self.font = theme.get("font", "")
        self.style = "memo" if editorial and not self.font else "route"
        self.display = "Newsreader-DisplaySemiBold" if self.style == "memo" else "Inter-Bold"
        self.im = Image.new("RGB", (1080,1350), self.bg)
        self.d = ImageDraw.Draw(self.im)

    def signature(self, name, title, avatar):
        self.rule(1206)
        x = 80
        if avatar is not None:
            mask = Image.new("L", (80,80))
            ImageDraw.Draw(mask).ellipse((0,0,79,79), fill=255)
            self.im.paste(C._cover_crop(avatar.convert("RGB"),80,80), (x,1236), mask)
            x += 104
        elif name:
            self.d.ellipse((80,1236,160,1316), self.hot)
            self.d.text((120,1276),name[0].upper(),font=self.typeface(37,"bold"),anchor="mm",fill=self.bg)
            x += 104
        self.text(name, (x,1230,1000-x,50 if title else 84), 38, "bold")
        self.text(title, (x,1281,1000-x,44), 30, "regular")

    def headline(self, heading):
        words = heading.split()
        if len(words)==3 and words[0].lower() in ("the","a","an","our","my","your"):
            first, last = " ".join(words[:2]), words[2]
            for size in range(108,79,-4):
                face = self.typeface(size,"display")
                if self.d.textlength(heading,font=face) <= 900:
                    break
                if all(self.d.textlength(line,font=face)<=900 for line in (first,last)):
                    self.text(first,(80,257-size-6,920,size+6),size)
                    self.text(last,(80,257,920,size+6),size,focus=True)
                    return
        self.text(heading,(80,128,920,258),108,focus=True)

    def centered(self, value, cx, cy, width, height, maximum, minimum, color, role="bold", *, top=False, measure=False):
        """Reject cramped maps so the full-width layout can take over. measure: only the size it would use, so two
        answers side by side can share the smaller one."""
        for px in range(maximum, minimum-1, -2):
            face = self.typeface(px, role)
            lines = C._wrap(self.d, value, face, width-8)
            if not lines or "".join("".join(lines).split()) != "".join(value.split()):
                continue
            boxes = [self.d.textbbox((0,0), line, font=face) for line in lines]
            advance = max(round(px*1.12), max(b[3]-b[1] for b in boxes)+5)
            if advance*len(lines) > height or any(b[2]-b[0] > width for b in boxes):
                continue
            if measure:
                return px
            # One baseline grid for the block: centring each line on its own ink gave uneven gaps.
            head, tail = boxes[0][1], (len(lines)-1)*advance + boxes[-1][3]
            y = cy - height/2 + (advance-(tail-head-(len(lines)-1)*advance))/2 - head if top else cy - (head+tail)/2
            for i, (line, b) in enumerate(zip(lines, boxes)):
                L._text_fb(self.d, (round(cx-(b[0]+b[2])/2), round(y+i*advance)), line, face, color)
            return px
        raise OverflowError

    def hub(self, heading, items):
        # Clockwise from the top. Spokes indicate membership only.
        top = [(540,246)]
        pair = [(295,250),(785,250)]
        base = [(785,1050),(295,1050)]
        nodes = {
            3: top + [(826,978),(254,978)],
            4: pair + base,
            5: top + [(871,455)] + base + [(209,455)],
            6: pair + [(890,650)] + base + [(190,650)],
        }[len(items)]
        d = self.d
        d.ellipse((169,279,911,1021), outline=self.rule_color, width=3)
        for x,y in nodes:
            d.line((540,650,x,y), fill=self.hot, width=5)
        radius = 181 if len(items)==6 else 198
        for r, fill in ((radius,self.bg),(radius-14,self.hot)):
            d.ellipse((540-r,650-r,540+r,650+r), fill=fill, outline=self.hot, width=4)
        self.centered(heading,540,650,2*radius-94,192,70,42,self.bg,"display")
        for i, ((x,y), value) in enumerate(zip(nodes,items),1):
            half = {650: 133, 455: 146}.get(y, 184)
            d.rounded_rectangle((x-half,y-87,x+half,y+87),30,fill=self.tint)
            d.ellipse((x-32,y-112,x+32,y-48),fill=self.ink)
            d.text((x,y-80),str(i),font=self.typeface(34,"bold"),anchor="mm",fill=self.bg)
            self.centered(value,x,y+14,2*half-34,116,48,36,self.ink)
        self.im.info["guide_layout"] = "hub"

    def illustrated_labels(self, items):
        import designs
        symbols = [symbol(item) for item in items]
        if None in symbols or len(set(symbols)) != len(items):
            return False
        step = 748//len(items)
        for i,(value, icon) in enumerate(zip(items,symbols)):
            y = 424+i*step
            cy = y+step//2
            r = min(86,step//2-10)
            if i:
                self.d.line((296,y,1000,y), self.rule_color, 3)
            self.d.ellipse((172-r,cy-r,172+r,cy+r),fill=self.tint)
            designs.icon(self.d, icon, 172, cy, round(r*.56), self.hot, self.tint)
            self.text(value,(296,y+8,704,step-16),64 if len(items)<4 else 52,"bold")
        self.im.info["guide_layout"] = "illustrated_labels"
        return True

    def labeled_rows(self, items, bottom):
        parts = [value.partition(": ") for value in items]
        if not all(sep and detail.strip() and 1 <= len(label.split()) <= 3
                   and len(label) <= 22 and ":" not in label for label,sep,detail in parts):
            return False
        step = (bottom-424)//len(items)
        for i,(label,_,detail) in enumerate(parts):
            y = 424 + i*step
            if i:
                self.d.line((80,y,1000,y),self.rule_color,3)
            self.text(f"{i+1:02}",(80,y,112,step),56,"bold",self.hot)
            self.text(label+":",(208,y+step//2-76,792,76),54,"bold",self.hot)
            self.text(detail,(208,y+step//2,792,min(90,step//2-12)),48,"regular")
        return True

    def grid(self, items, bottom):
        height = (bottom-448)//2
        for i, value in enumerate(items):
            x, y = 80+(i%2)*470, 428+(i//2)*(height+20)
            self.d.rounded_rectangle((x,y,x+450,y+height), radius=28, fill=self.tint)
            self.d.ellipse((x+34,y+26,x+110,y+102), fill=self.hot)
            self.d.text((x+72,y+64),str(i+1),font=self.typeface(40,"bold"),anchor="mm",fill=self.bg)
            self.d.line((x+136,y+64,x+416,y+64),self.rule_color,3)
            self.text(value, (x+34,y+110,384,height-138), 52, "bold")

    def rows(self, kind, items, bottom):
        step = (bottom-424)//len(items)
        if kind in ("steps","explainer"):
            # Only steps communicate sequence. Explainer labels share a bracket.
            x = 94 if kind=="explainer" else 132
            self.d.line((x,424+step//2,x,424+step//2+(len(items)-1)*step), self.hot, 5)
        for i, value in enumerate(items):
            y = 424 + i*step
            cy = y+step//2
            if i and kind!="explainer":
                self.d.line((208,y,1000,y), self.rule_color, 3)
            if kind=="checklist":
                self.d.rounded_rectangle((92,cy-33,158,cy+33), 15, outline=self.hot, width=5)
                if not L.asks(items):
                    self.d.line([(107,cy),(121,cy+14),(148,cy-17)], self.hot, 8)
            elif kind=="explainer":
                self.d.line((94,cy,172,cy), self.hot, 5)
                self.d.ellipse((150,cy-11,172,cy+11), self.hot)
                self.d.rounded_rectangle((194,y+10,1000,y+step-10), 22, fill=self.tint)
            elif kind=="steps":
                self.d.ellipse((86,cy-46,178,cy+46), self.hot)
                self.d.text((132,cy),str(i+1),font=self.typeface(44,"bold"),anchor="mm",fill=self.bg)
            else:
                self.text(f"{i+1:02}",(80,y,112,step),56,"bold",self.hot)
            inset = 32 if kind=="explainer" else 0
            pad = 18 if inset else 8
            self.text(value,(208+inset,y+pad,792-2*inset,step-2*pad),60 if len(items)<5 else 50,"bold")


def render(theme, kind, heading, items, name, title, avatar, tag="", note="", structure="", scene_only=False, avoid=(), scene_design="auto"):
    if not isinstance(heading, str) or not heading.strip() or not isinstance(items, list) or not 2 <= len(items) <= 7:
        return None
    if not all(isinstance(s, str) and s.strip() for s in items):
        return None
    # A script or symbol these faces can't draw prints as boxes: no card, so the draft keeps its words (27 Dec 2026).
    plain = L._body(40, "", "regular")
    if not all(ch.isspace() or L._has_glyph(plain, ch) for ch in "".join([heading, *items, note or ""])):
        return None
    if kind == "framework" and structure == "steps":
        kind = "steps"
    page = Guide(theme, kind in ("list","framework","explainer"))
    page.im.info["guide_layout"] = kind
    # Only the author's own tag is printed. "Field notes" and "Breakdown" were our names for the layout (27 Dec 2026).
    label = tag
    page.im.info["guide_alt"] = " ".join(
        s if s.endswith((".", "!", "?")) else s + "." for s in [heading, *items, note] if s)
    bottom = 1060 if note else 1174
    try:
        page.d.rectangle((80,72,146,85), page.hot)
        page.text((label or "").upper(), (174,48,826,62), 34, "bold", page.hot)
        if kind=="framework" and structure=="peers" and 3 <= len(items) <= 6 and not note and "hub" not in avoid:
            try:
                page.hub(heading, items)
                page.signature(name, title, avatar)
                return page.im
            except OverflowError:
                return render(theme, kind, heading, items, name, title, avatar, tag, note)
        page.headline(heading)
        page.signature(name, title, avatar)
        if note:
            page.text(note, (80,1076,920,105), 40, "regular", page.hot)
        if kind=="list" and 2 <= len(items) <= 4 and "labeled_rows" not in avoid:
            try:
                if page.labeled_rows(items, bottom):
                    page.im.info["guide_layout"] = "labeled_rows"
                    return page.im
            except OverflowError:
                page.d.rectangle((80,424,1000,bottom), page.bg)
        if kind=="list" and len(items)==4 and max(map(len,items))<=32 and "grid" not in avoid:
            try:
                page.grid(items, bottom)
                page.im.info["guide_layout"] = "grid"
                return page.im
            except OverflowError:
                page.d.rectangle((80,424,1000,bottom), page.bg)
        if kind=="explainer" and not note:
            import explainer_scenes
            symbols = [symbol(item) for item in items]
            scene = explainer_scenes.subject(heading, items, symbols)
            if scene_only and not scene:
                return None
            if scene and scene not in avoid:
                try:
                    explainer_scenes.draw(page, heading, items, symbols, avoid, scene_design)
                    return page.im
                except OverflowError:
                    page.d.rectangle((80,400,1000,bottom), page.bg)
                    if scene_only:
                        return None
            if scene in ("roadmap","funnel") and scene in avoid and "steps" not in avoid:
                try:
                    page.rows("steps", items, bottom)
                    page.im.info["guide_layout"] = "steps"
                    return page.im
                except OverflowError:
                    page.d.rectangle((80,400,1000,bottom), page.bg)
            # A repeated subject keeps its own labels. Never borrow another subject's art.
            try:
                if "illustrated_labels" not in avoid and page.illustrated_labels(items):
                    return page.im
            except OverflowError:
                page.d.rectangle((80,424,1000,bottom), page.bg)
        page.rows(kind, items, bottom)
        return page.im
    except OverflowError:
        return None
