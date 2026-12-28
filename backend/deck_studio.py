"""Alternative compositions for the typed carousel. Layout and brand palette are independent."""
from functools import lru_cache
import os

from PIL import Image, ImageDraw, ImageFont

import carousel as C
import deck_lines as L
import deck_report as R

STYLES = ("lines", "report", "memo", "route", "pulse")
PALETTES = {
    "memo": ("#fff7e9", "#311f1a", "#ad3824", "#ffba93"),
    "route": ("#eff4e8", "#062f2e", "#006857", "#cdff58"),
    "pulse": ("#fafaff", "#2024a2", "#3336d4", "#a6f8fb"),
}


def selected(content, company):
    return content.get("deck_style") or (company or {}).get("carousel_look") or (
        "report" if R.on(company) else "lines")


@lru_cache(maxsize=180)
def face(file, px):
    return ImageFont.truetype(os.path.join(C._FONTS_DIR, file + ".ttf"), px)


def palette(style, light, dark, brand, reverse):
    paper, base, accent, bright = map(C._hex_to_rgb, PALETTES[style])
    if brand:
        paper, base = light["bg"], dark["bg"]
        if C._luminance(base) > C._luminance(paper):
            paper, base = base, paper
        accent, bright = light["accent"], dark["accent"]
    bg, ink, hot = (base, paper, bright) if reverse else (paper, base, accent)
    if L._contrast(ink, bg) < 4.5:
        ink = max([(0, 0, 0), (255, 255, 255)], key=lambda c: L._contrast(c, bg))
    return bg, ink, L._readable(hot, bg, ink, 4.5)


def illustrated(content, style, t, dark, name, avatar, font, brand):
    from deck_art import decode
    slide = content["lines_slides"][0]
    if style in PALETTES:
        colors = palette(style,L._theme(t),L._theme(dark),brand,style!="memo")
    elif style=="report":
        lt,_ = R._palette(t,dark,brand)
        colors = lt["bg"],lt["ink"],lt["accent_text"]
    else:
        dk = L._theme(dark)
        colors = dk["bg"],dk["ink"],dk["accent_text"]
    page = Page(style,colors,font,name,avatar,1,len(content["lines_slides"]))
    sub = slide.get("sub")
    page.text(slide["text"],(80,160,920,270 if sub else 405),108,focus=True)
    if sub:
        page.text(sub,(80,448,920,108),42,"regular")
    page.im.paste(decode(content["cover_art"]),(0,582))
    return page.im


class Page:
    def __init__(self, style, colors, font, name, avatar, number, total):
        self.style = style
        self.bg, self.ink, self.hot = colors
        self.im = Image.new("RGB", (1080, 1350), self.bg)
        self.d = ImageDraw.Draw(self.im)
        self.font = font
        self.display = {"memo":"Newsreader-DisplaySemiBold", "route":"Inter-Bold",
                        "pulse":"Inter-Black","report":"Newsreader-DisplaySemiBold","lines":"Inter-Black"}[style]
        name_font = self.typeface(32,"bold")
        self.text(C._fit_one_line(self.d, name, name_font, 906), (80, 47, 920, 71), 36, "bold")
        self.rule(139)
        self.rule(1199)
        if avatar is not None and number in (1, total):
            photo = C._cover_crop(avatar.convert("RGB"), 76, 76)
            mask = Image.new("L", (76, 76))
            ImageDraw.Draw(mask).ellipse((0,0,75,75), fill=255)
            self.im.paste(photo, (80, 1230), mask)
        self.text(f"{number:02d} / {total:02d}", (183 if avatar is not None and number in (1,total) else 80, 1230, 230, 70), 32, "bold")
        step = 500 // total
        for i in range(total):
            x = 505 + i * step
            self.d.rectangle((x, 1259, x+step-10, 1271), outline=self.hot,
                             fill=self.hot if i<number else None, width=2)

    def rule(self, y):
        self.d.line((80,y,1000,y), fill=self.ink, width=2)

    def typeface(self, px, role):
        if role in ("bold","regular") or (self.font and self.style!="memo"):
            return L._body(px/L.S, self.font, "regular" if role=="regular" else "bold")
        return face(self.display, px)

    def text(self, value, box, size, role="display", color=None, focus=False):
        """Fit the whole field, never shorten it to create a one-line label."""
        if not value:
            return
        x,y,w,h = box
        # Coarse fitting at display sizes, then smaller steps at reading sizes.
        sizes = list(range(size, 80, -8)) + list(range(min(size,80), 27, -4))
        for px in dict.fromkeys(sizes + [28]):
            f = self.typeface(px, role)
            lines = C._wrap(self.d, value, f, w-12)
            if len(lines)>1 and (len(lines)-1)*int(px*1.1) >= h:
                continue
            if not lines or "".join("".join(lines).split()) != "".join(value.split()):
                continue
            # Headlines break evenly; other text only when its last word would stand alone.
            if len(lines)>1 and (role=="display" or len(lines[-1].split())==1):
                lines = L._balance(self.d, value, f, lines, w-12)
            fonts = [f]*len(lines)
            if focus and self.style=="memo" and len(lines)>1:
                fonts[-1] = face("InstrumentSerif-Italic", px)
            boxes = [self.d.textbbox((0,0), s, font=g) for s,g in zip(lines,fonts)]
            if any(b[2]-b[0]>w-6 for b in boxes):
                continue
            # A third line only when a smaller size can't avoid it: a label broken after every other word reads badly.
            if role!="display" and len(lines)>2 and px>44 and h<260:
                continue
            # Every line sits on one baseline grid. Placing each by its own ink left uneven gaps between lines.
            asc = [g.getmetrics()[0] for g in fonts]
            inks = [(b[1]-a, b[3]-a) for a,b in zip(asc,boxes)]
            step = max(int(px*1.1), max(i[1] for i in inks)-min(i[0] for i in inks)+3)
            height = (len(lines)-1)*step + inks[-1][1]-inks[0][0]
            if height>h or (focus and px>size*.78 and len(lines)>2 and len(value.split())<=5):
                continue
            top = y+(h-height)//2
            for i,(s,g,b) in enumerate(zip(lines,fonts,boxes)):
                col = self.hot if focus and i==len(lines)-1 else color or self.ink
                L._text_fb(self.d,(x-b[0],top-inks[0][0]+i*step-asc[i]),s,g,col)
            return
        raise OverflowError("Use a shorter field for this layout.")

    def arrow(self,x,y,end,col):
        self.d.line((x,y,end,y),fill=col,width=9)
        self.d.line([(end-26,y-26),(end,y),(end-26,y+26)],fill=col,width=9)

    def closing(self, slide):
        self.d.rectangle((80,278,238,293), fill=self.hot)
        self.text(slide["text"],(80,329,920,598),126,focus=True)
        if slide["text"].rstrip().endswith("?"):   # a tick beside a question answers it
            return
        self.d.ellipse((904,1007,998,1101), fill=self.hot)
        self.d.line([(925,1054),(945,1074),(978,1035)],fill=self.bg,width=9)

    def exhibit(self, s):
        from PIL import ImageOps
        kinds = list(s.get("kinds") or []) + ["",""]
        photos = [R._load(p,kinds[i]) for i,p in enumerate(s["photos"][:2])]
        if not all(photos):
            raise ValueError("A photo in this deck is no longer available.")
        top = 410 if s.get("text") else 192
        self.text(s.get("text"), (80,166,920,213),83,focus=True)
        height = (994 if s.get("caption") else 1080)-top
        width = 920 if len(photos)==1 else 448
        for j,pic in enumerate(photos):
            x = 80+472*j
            # Keep the complete original, including the edges of work samples.
            im = pic["image"] if isinstance(pic,dict) else pic
            if not isinstance(im,Image.Image):
                raise ValueError("Expected a library image")
            im = ImageOps.contain(im.convert("RGB"),(width-16,height-16),Image.Resampling.LANCZOS)
            self.d.rectangle((x,top,x+width,top+height),fill=C._mix(self.bg,self.hot,.10))
            self.im.paste(im,(x+(width-im.width)//2,top+(height-im.height)//2))
        self.text(s.get("caption"),(80,1005,920,90),40,"bold",self.hot)
        self.source(s)

    def framework(self, s):
        items = s["items"]
        if self.style=="memo" and not L.acronym(items, s["title"]):
            self.groups(s)
            return
        self.text(s["title"],(80,174,920,227),90,focus=True)
        if self.style=="memo":
            stride=704//len(items)
            for i,label in enumerate(items):
                y=438+i*stride
                self.rule(y)
                self.text(label[:1].upper(),(80,y+6,154,stride-15),106,color=self.hot)
                self.text(label,(255,y+6,745,stride-15),61)
        elif self.style=="route":
            # A common spine joins the parts without implying time or causation.
            stride=704//len(items)
            self.d.line((119,432+stride//2,119,432+stride*(len(items)-1)+stride//2),fill=self.hot,width=7)
            for i,label in enumerate(items):
                y=432+i*stride
                cy=y+stride//2
                self.d.line((119,cy,202,cy),fill=self.hot,width=6)
                self.d.ellipse((101,cy-18,137,cy+18),fill=self.bg,outline=self.hot,width=7)
                self.d.rounded_rectangle((200,y+7,1000,y+stride-7),17,fill=self.hot)
                self.text(label,(228,y+12,741,stride-24),58,color=self.bg)
        else:
            self.groups(s,heading=False)

    def preview_topic(self, s):
        """A small, literal preview of material already on a later slide."""
        if s["kind"]=="big":
            self.rule(796)
            self.text(s["number"],(80,820,415,208),130,color=self.hot)
            self.text(s["label"],(528,820,472,208),47,"bold")
            self.source(s)
        elif s["kind"]=="framework":
            items=s["items"]
            rows=(len(items)+1)//2
            stride=354//rows
            for i,item in enumerate(items):
                x=80+i%2*470
                y=796+i//2*stride
                width=920 if i==len(items)-1 and i%2==0 else 450
                self.d.rounded_rectangle((x,y,x+width,y+stride-14),14,outline=self.hot,width=4)
                self.text(item,(x+22,y+5,width-44,stride-24),44,"bold",self.hot)

    def cover(self,s,preview=None):
        self.text(s["text"],(80,185,920,394 if s.get("sub") else 490),130,focus=True)
        self.text(s.get("sub"),(80,610,920,150),44,"regular")
        if preview:
            self.preview_topic(preview)
        elif self.style=="memo":
            for j in range(3):
                x,y=105+j*68,870-j*47
                self.d.rounded_rectangle((x,y,x+706,y+270),14,self.ink if not j else self.bg,self.ink,5)
            for r in range(3):
                self.d.line((x+52,y+62+r*50,x+388-r*45,y+62+r*50),fill=self.ink,width=9)
            self.d.ellipse((x+450,y+22,x+676,y+248),fill=self.hot)
            self.arrow(x+492,y+135,x+625,self.bg)
        elif self.style=="route":
            for j in range(3):
                x=86+j*314
                col=self.hot if j==2 else self.ink
                for inset in (0,25):
                    self.d.arc((x+inset,790+inset,x+291-inset,1081-inset),-45,225,col,13)
                self.arrow(x+10,936,x+255,col)
        else:
            for j in range(8):
                x=80+j*103
                self.d.polygon([(x,790),(x+77,790),(x+190,943),(x+77,1096),(x,1096),(x+113,943)],
                               fill=self.hot if j>=5 else self.ink)

    def line(self,s):
        sub=s.get("sub")
        quote=s["text"].endswith(("”","’",chr(34))) and s["text"].startswith(('“','"','‘'))
        pair = L._count_pair(s)
        if pair:
            self.text(s["text"], (80,183,920,485), 116, focus=True)
            L._count_grid(self.d, pair, 80, 737, 920, 1, self.bg, self.ink, self.hot)
            self.text(sub, (80,900,920,255), 59, "regular")
            return
        if quote:
            self.d.rounded_rectangle((80,250,1000,824),25,fill=self.ink)
            self.text(s["text"],(126,280,828,510),92,color=self.bg)
        else:
            # Keep a short quoted opening together when it fits across the page.
            first = s["text"].partition("”")[0] + "”"
            size = 120
            if s["text"].startswith("“") and "”" in s["text"] and len(first.split())<=5:
                while size>88 and self.d.textlength(first,font=self.typeface(size,"display"))>894:
                    size -= 4
            self.text(s["text"],(80,205,920,583 if sub else 800),size,focus=True)
            if sub:
                if self.style=="pulse":
                    self.arrow(85,832,330,self.hot)
                else:
                    self.d.line((80,830,710,825 if self.style=="memo" else 830),fill=self.hot,width=7)
        self.text(sub,(80,880,920,255),52,"regular")

    def source(self, s):
        if s.get("source"):
            self.text(s["source"], (80,1100,920,78), 34, "regular")

    def big(self, s):
        self.text(s["label"], (80,206,920,191), 70, "bold")
        self.text(s["number"], (80,410,920,365), 310, color=self.hot)
        self.rule(804)
        self.text(s.get("line"), (80,848,920,222), 56, "regular")
        self.source(s)

    def bars(self, s):
        self.text(s["title"], (80,169,920,212), 88, focus=True)
        rows = s["bars"]
        values = [C._plot_value(row["value"]) for row in rows]
        peak = max(values)
        muted = C._mix(self.bg, self.ink, .62)
        grid = C._mix(self.bg, self.ink, .19)
        if self.style == "pulse":
            width = 920 // len(rows)
            self.rule(905)
            for i,(row,v) in enumerate(zip(rows,values)):
                x = 80+i*width
                top = 905-round(396*v/(peak or 1))
                col = self.hot if v==peak else muted
                if top<905:
                    self.d.rectangle((x,top,x+width-34,904),fill=col)
                self.text(row["value"],(x,top-94,width-10,78),60,"bold",
                          self.hot if v==peak else self.ink)
                self.text(row["label"],(x,924,width-20,146),41,"bold")
        else:
            stride = 660//len(rows)
            for i,(row,v) in enumerate(zip(rows,values)):
                y = 411+i*stride
                highlight = v==peak
                self.text(row["label"],(80,y,590,stride-53),52,"bold")
                self.text(row["value"],(694,y,306,stride-53),68,
                          color=self.hot if highlight else self.ink)
                line = y+stride-29
                self.d.line((80,line,985,line),fill=grid,width=5)
                end = 80+round(905*v/(peak or 1))
                col = self.hot if highlight else muted
                if end>80:
                    self.d.line((80,line,end,line),fill=col,width=10 if self.style=="route" else 23)
                if self.style=="route":
                    self.d.ellipse((end-15,line-15,end+15,line+15),fill=col)
        self.source(s)

    def dots(self, s):
        """One mark per unit. Numbered group labels keep the split explicit."""
        parts = s["parts"]
        count = sum(part["n"] for part in parts)
        self.text(s["label"],(80,174,920,146),65,"bold")
        self.text(s["number"],(80,340,920,178),161,color=self.hot)
        if self.style == "route":
            # Keep the same unit size across groups, even when a group wraps.
            tallest = max(p["n"] for p in parts)
            stride = 532//len(parts)
            cols, step = L.dot_grid(tallest, 920, stride-65, 84)
            for group,part in enumerate(parts):
                y = 554+group*stride
                color = self.hot if group==0 else self.ink
                self.text(f"{part['n']}  {part['label']}",(80,y,920,49),40,"bold",color)
                for i in range(part["n"]):
                    self.dot(80+(i%cols)*step+step//2,y+59+(i//cols)*step+step//2,
                             max(3,int(step*.35)),group,color)
            self.source(s)
            return
        if self.style == "memo":
            cols = max(1, int(count**.5))
            rows = (count+cols-1)//cols
            step = min(92, 490//cols, 518//rows)
            index = 0
            for group,part in enumerate(parts):
                color = self.hot if group==0 else self.ink
                for _ in range(part["n"]):
                    self.dot(80+(index%cols)*step+step//2,550+(index//cols)*step+step//2,
                             max(3,int(step*.36)),group,color)
                    index += 1
                y = 546+group*177
                self.dot(638,y+44,16,group,color)
                self.text(str(part["n"]),(689,y,300,83),76,color=color)
                self.text(part["label"],(620,y+86,380,87),39,"bold",color)
            self.source(s)
            return
        cols = min(count, max(6, int((count*2.35)**.5)))
        rows = (count+cols-1)//cols
        step = min(88, 920//cols, 358//rows)
        r = max(4, int(step*.36))
        start = 0
        for group,part in enumerate(parts):
            color = self.hot if group==0 else self.ink
            for index in range(start, start+part["n"]):
                x = 80+(index%cols)*step+step//2
                y = 550+(index//cols)*step+step//2
                self.dot(x,y,r,group,color)
            start += part["n"]
            y = 927+group*55
            self.dot(98,y+22,15,group,color)
            self.text(f"{part['n']}  {part['label']}",(138,y,862,47),37,"bold",color)
        self.source(s)

    def dot(self,x,y,r,group,color):
        box = (x-r,y-r,x+r,y+r)
        if group==1:
            self.d.ellipse(box,outline=color,width=max(2,r//3))
        elif group==2:
            self.d.rectangle(box,fill=color)
        else:
            self.d.ellipse(box,fill=color)

    def ledger(self, s):
        self.text(s["title"],(80,175,920,205),89,focus=True)
        stride = 675//len(s["rows"])
        for j,row in enumerate(s["rows"]):
            y=413+j*stride
            self.rule(y)
            self.text(row["label"],(80,y+5,492,stride-12),46,"bold")
            self.text(row["value"],(590,y+5,410,stride-12),85,color=self.hot)
        self.source(s)

    def groups(self, s, heading=True):
        """Unordered concepts are grouped, without implying a sequence."""
        if heading:
            self.text(s["title"],(80,175,920,215),84,focus=True)
        items = s["items"]
        rows = (len(items)+1)//2
        height = 714//rows
        for j,label in enumerate(items):
            x,y=80+470*(j%2),433+height*(j//2)
            width = 920 if j==len(items)-1 and len(items)%2 else 450
            fill=C._mix(self.bg, self.hot, .085)
            self.d.rounded_rectangle((x,y,x+width,y+height-18),22,fill=fill)
            self.d.line((x+30,y+32,x+97,y+32),fill=self.hot,width=8)
            self.text(label,(x+30,y+55,width-60,height-96),64,
                      color=L._readable(self.ink,fill,self.ink,4.5))

    def compare(self,s):
        self.text(s["title"],(80,178,920,198),98)
        for j,side in enumerate([s["left"],s["right"]]):
            y=406+j*388
            if self.style=="memo":
                self.rule(y)
                col=self.hot if j else self.ink
            else:
                self.d.rounded_rectangle((80,y,1000,y+366),16,fill=self.hot if j else self.bg,
                                         outline=self.hot if j else self.ink,width=3)
                col=self.bg if j else self.ink
            self.text(side["head"],(112,y+22,856,65),44,"bold",col)
            stride=252//len(side["items"])
            for i,item in enumerate(side["items"]):
                self.text(item,(112,y+94+i*stride,856,stride-6),67,color=col)

    def items(self,s):
        self.text(s["title"],(80,174,920,235),96,focus=True)
        steps=s["kind"]=="steps"
        stride=720//len(s["items"])
        for i,item in enumerate(s["items"]):
            y=446+i*stride
            if not steps:
                self.rule(y)
                if s["kind"]=="check":
                    self.d.rounded_rectangle((82,y+stride//2-25,132,y+stride//2+25),7,outline=self.hot,width=5)
                else:
                    self.d.ellipse((87,y+stride//2-13,113,y+stride//2+13),fill=self.hot)
                self.text(item,(168,y+6,832,stride-12),61)
                continue
            pulse=self.style=="pulse"
            x=80+(i*210//len(s["items"]) if pulse else 0)
            if pulse:
                self.d.rectangle((x,y,1000,y+stride-12),fill=self.hot if i==len(s["items"])-1 else self.ink)
            else:
                if i<len(s["items"])-1:
                    self.d.line((119,y+55,119,y+stride+55),fill=self.hot,width=5)
                self.d.ellipse((80,y+16,158,y+94),fill=self.hot)
            self.text(f"{i+1:02d}",(x+17,y+26,60,58),34,"bold",self.bg)
            note=item.get("note")
            pad=20 if pulse else 3   # inside a filled card the words keep off its edges
            room=stride-12-2*pad
            # The step leads and its note supports it (27 Dec 2026: the note was set larger than the step).
            hh=room*11//20 if note else room
            wide=792-(x-80)-(pad if pulse else 0)
            self.text(item["text"],(x+100,y+pad,wide,hh),62,color=self.bg if pulse else self.ink)
            if note:
                self.text(note,(x+100,y+pad+hh,wide,room-hh),44,"regular",self.bg if pulse else self.ink)


def render(content, style, t, dark, name, avatar, font, brand):
    """Share Report's source-aware exhibits for data, frameworks and real photos."""
    slides = content["lines_slides"]
    lt, dk = L._theme(t), L._theme(dark)
    report_light, report_dark = R._palette(t, dark, brand)
    output = []
    preview = next((s for s in slides[1:4] if s["kind"]=="big" and s.get("source")),None)
    preview = preview or next((s for s in slides if s["kind"]=="framework"),None)
    exhibit = figure = 0
    for n, s in enumerate(slides, 1):
        k = s["kind"]
        if k in ("big","bars","dots","ledger"):
            exhibit += 1
        if k=="figure":
            figure += 1
        if k in ("cover","end","line","steps","compare","check","chips","big","ledger","bars","framework","dots","figure"):
            reverse = (k in ("cover","end") and style!="memo" or
                       k=="line" and ((style=="memo" and n%2==0) or (style!="memo" and n%5==0)) or
                       k=="steps" and style=="pulse" or k=="big" and style!="route")
            colors = palette(style, lt, dk, brand, reverse)
            try:
                page = Page(style, colors, font, name, avatar, n, len(slides))
                if k=="cover":
                    page.cover(s,preview)
                elif k=="end":
                    page.closing(s)
                elif k=="figure":
                    page.exhibit(s)
                elif k=="framework":
                    page.framework(s)
                elif k=="chips":
                    page.groups(s)
                elif k in ("big","ledger","bars","dots"):
                    getattr(page,k)(s)
                elif k in ("steps","check"):
                    page.items(s)
                elif k=="compare":
                    page.compare(s)
                else:
                    page.line(s)
                output.append(page.im)
                continue
            except OverflowError:
                if k in ("cover","end"):
                    img = R._cover(s, report_dark if k=="end" else report_light, name, "", avatar,
                                   len(slides), end=k=="end")
                    output.append(img.resize((1080,1350), Image.LANCZOS) if L.S!=1 else img)
                    continue
                # Dense multi-part slides can use the larger Report text area.
        img = R._DRAW[k](s, report_dark if k=="ledger" else report_light, n, len(slides),
                         exhibit=exhibit, fig=figure, name=name)
        output.append(img.resize((1080,1350), Image.LANCZOS) if L.S!=1 else img)
    return output


def redraw_content(raw, profile):
    """Bound client-supplied slides and resolve only this profile's work media."""
    slides = raw["lines_slides"]
    if not isinstance(slides,list) or not L.MIN_SLIDES<=len(slides)<=L.MAX_SLIDES:
        raise ValueError("Invalid deck length")
    ids = []
    for s in slides:
        if not isinstance(s,dict) or s.get("kind") not in L.KINDS:
            raise ValueError("Unknown slide type")
        if s["kind"]=="figure":
            ids.extend(s["photos"])
    photos = {}
    if ids:
        import db
        if not profile.get("id") or any(not isinstance(pid,str) or not pid.startswith("wm_") for pid in ids):
            raise ValueError("Invalid work media")
        photos = {doc["id"]:doc for doc in db.work_media.find(
            {"company_id":profile["id"],"id":{"$in":ids}}, {"_id":0,"id":1,"kind":1})}
        if set(ids)!=set(photos):
            raise ValueError("Unavailable work media")
    # The original source was checked on creation. On redraw only the supplied slide values are available.
    # Rebuild plain source rows so the chart parser checks label/value pairs and
    # recomputes its numeric fields. Never trust a browser-supplied bar length.
    source = []
    for slide in slides:
        kind = slide["kind"]
        if kind=="bars":
            source.extend(f"{bar['label']}: {bar['value']}" for bar in slide["bars"])
        elif kind=="ledger":
            source.extend(row["value"] for row in slide["rows"])
        elif kind in ("big","dots"):
            source.append(slide["number"])
            if kind=="dots":
                source.extend(str(part["n"]) for part in slide["parts"])
        elif kind=="framework":
            source.extend(slide["items"])
    cleaned = L.clean({"slides":slides}, "\n".join(source), photos)
    if not cleaned or cleaned["slides"]!=slides:
        raise ValueError("Invalid or incomplete slide data")
    result = L.to_content(cleaned)
    result["deck_style"] = raw.get("deck_style","")
    if result["deck_style"] not in ("", *STYLES):
        raise ValueError("Unknown layout")
    return result
