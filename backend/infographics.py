"""Deterministic infographic cards. Layouts use explicit, ordered rows from Write."""
import io
import re
from PIL import Image, ImageDraw
from decimal import Decimal

from comparison_cards import Card, WHITE, INK, GOLD
import carousel as C
import editorial as E
import narrative_scenes as scenes

LAYOUTS = ("swimlane","heatmap","waterfall","sankey","scatter","multiples",
           "cycle","lesson","interval",*scenes.ROLES)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(raw, signed=False):
    sign = r"[+-]" if signed else ""
    require(re.fullmatch(sign + r"\d{1,8}(?:\.\d{1,2})?",raw),
            "Prefix each change with + or -." if signed else "Use nonnegative numbers with at most two decimals.")
    return Decimal(raw)


def unique(values):
    return len({s.casefold() for s in values}) == len(values)


def axis_limit(peak):
    """Four equal intervals with short ticks, always including the largest value."""
    unit = Decimal(10) ** (peak.adjusted()-1)
    return next(step*unit*4 for step in (3,4,5,6,8,10,15,20,25) if step*unit*4>=peak)


def parse(text, layout):
    require(layout in LAYOUTS and len(text)<=5000, "Choose a layout and use at most 5000 characters.")
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    require(lines and lines[0].lower().startswith("title:"), "Begin with Title: and a short headline.")
    title = lines.pop(0)[6:].strip()
    require(0<len(title)<=70, "Use a headline of 1–70 characters.")
    if layout in scenes.ROLES:
        require(scenes.match(title, lines) == layout,
                "Use one line per label in this order: " + ", ".join(scenes.ROLES[layout])
                + ". Put a colon after each label." + (" End the title with a question mark." if layout=="decision" else ""))
        return title, [], lines
    data = [[v.strip() for v in row.split("|")] for row in lines]
    require(data and all(all(row) and len(row)==len(data[0]) for row in data),
            "Use | between values. Fill every cell and keep all rows the same width.")
    cols = len(data[0])
    header = []
    if layout == "lesson":
        require(cols == 2 and [row[0].casefold() for row in data] == ["rule", "example", "check"],
                "Enter Rule | text, Example | text and Check | text in that order.")
        return title, [], data
    if layout == "cycle":
        require(cols == 2 and [v.casefold() for v in data[0]] == ["cycle", "action"],
                "Start with Cycle | Action before the four stages.")
        data.pop(0)
        require(len(data) == 4 and unique([r[0] for r in data]),
                "Use four distinct stages, each with a short action.")
        return title, [], data
    if layout in ("heatmap","multiples","scatter","interval"):
        header = data.pop(0)
        require(unique(header), "Use distinct column names.")
    else:
        require(cols==2, "Each row needs a label | value.")
    if layout=="swimlane":
        owners = list(dict.fromkeys(k for k,_ in data))
        require(2<=len(owners)<=3 and unique(owners) and 3<=len(data)<=5,
                "Use 2–3 distinct roles across 3–5 steps, in order.")
        return title,owners,data
    require(unique([r[0] for r in data]) or layout=="waterfall", "Give each row a distinct label.")
    if layout == "interval":
        require([v.casefold() for v in header[1:]] == ["low", "median", "high"] and 2 <= len(data) <= 5,
                "Use Label | Low | Median | High and 2–5 rows in the same unit.")
    elif layout=="heatmap":
        require(3<=cols<=6 and 2<=len(data)<=5, "Use 2–5 rows and 2–5 value columns.")
    elif layout=="multiples":
        require(4<=cols<=9 and 2<=len(data)<=4, "Use 2–4 series with 3–8 periods.")
    elif layout=="scatter":
        require(cols==3 and 3<=len(data)<=12, "Add two axis labels and 3–12 rows of label | x | y.")
    elif layout=="waterfall":
        require(4<=len(data)<=6,"Enter a start, 2–4 signed changes and an end.")
        running = number(data[0][1])
        for _,change in data[1:-1]:
            running += number(change,True)
            require(running>=0, "The running total cannot fall below zero.")
        require(running==number(data[-1][1]), "The final total must equal the start plus all changes.")
    elif layout=="sankey":
        require(3<=len(data)<=5 and all(re.fullmatch(r"[1-9]\d{0,7}",v) for _,v in data),
                "Use a positive whole count followed by 2–4 positive outcome counts.")
        require(int(data[0][1])==sum(int(v) for _,v in data[1:]),"Outcomes must add up to the group total.")
    rows = [[row[0]]+[number(v,layout=="waterfall" and 0<i<len(data)-1) for v in row[1:]]
            for i,row in enumerate(data)]
    if layout == "interval":
        require(all(lo <= mid <= hi for _, lo, mid, hi in rows),
                "Every median must fall between its low and high, including either endpoint.")
    return title,header,rows



def period_order(labels):
    """Only draw time trends when the spacing can be checked."""
    months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
    keys = [s.lower() for s in labels]
    if all(re.fullmatch(r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?",s) for s in keys):
        values = [months.index(s[:3]) for s in keys]
        if len(set(values))!=len(values):
            return False
        steps = [(b-a)%12 for a,b in zip(values,values[1:])]
        return len(set(steps))==1 and sum(steps)<12
    matches = [re.fullmatch(r"(q|week |day |month )?(\d{1,4})",s) for s in keys]
    if not all(matches) or len({m[1] for m in matches})!=1:
        return False
    values = [int(m[2]) for m in matches]
    if matches[0][1] is None and not all(1000<=v<=2999 for v in values):
        return False
    if matches[0][1]=="q" and not all(1<=v<=4 for v in values):
        return False
    steps = [b-a for a,b in zip(values,values[1:])]
    return len(set(steps))==1 and steps[0]>0


def recommend(raw):
    """Return a layout and explanation, or defer unstructured input to the existing chart path."""
    if raw.lstrip().lower().startswith("title:"):
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        scene = scenes.match(lines[0][6:].strip(),lines[1:])
        if scene:
            parse(raw,scene)
            return scene, f"Use {scenes.NAMES[scene]} for these labelled lines."
        # A numeric Before/After series still belongs to the original chart path.
        if ("|" not in raw and len(lines)>1
                and re.match(r"(?i)^(before|problem|challenge|visible|yes)\s*:\s*[a-z]",lines[1])):
            raise ValueError("Check the labelled lines and their order. Use a question title for Yes and No.")
    if "|" not in raw:
        return None
    require(len(raw)<=5000,"Paste up to 5000 characters.")
    # None means "no special layout here": the ordinary chart reader takes the table. An error is only for a table that
    # clearly wants one of these layouts and has a mistake in it (27 Dec 2026: every plain table was refused).
    lines = [s.strip() for s in raw.splitlines() if s.strip()]
    if not lines[0].lower().startswith("title:"):
        return None
    require(len(lines)>1,"Add the table below your title.")
    table = [[s.strip() for s in line.split("|")] for line in lines[1:]]
    header = table[0]
    first_table_row = next((r for r in table if len(r)>1),[])
    if len(first_table_row)==3 and first_table_row[0].casefold()=="metric":
        import report_charts
        layout = "report" if len(header)==1 else "radar"
        report_charts.parse(raw,layout)
        return (layout,"Report combines counts and metric scores." if layout=="report"
                else "Radar compares two sets of scores on the same scale.")
    if not all(len(r)==len(header) and all(r) for r in table):
        return None
    normalized = [s.casefold() for s in header]
    if normalized == ["cycle", "action"]:
        layout, why = "cycle", "Cycle connects four stages that repeat."
    elif len(header)==2 and [r[0].casefold() for r in table] == ["rule","example","check"]:
        layout, why = "lesson", "Lesson pairs a rule with a worked example and a reader check."
    elif normalized[1:] == ["low", "median", "high"]:
        layout, why = "interval", "Range shows each median between the supplied endpoints."
    elif len(header)==2:
        values = [r[1] for r in table]
        if any(re.match(r"[+-]\d",s) for s in values):
            layout,why = "waterfall","This chart shows how each change leads to the final total."
        elif all(re.fullmatch(r"\d+",s) for s in values):
            counts = [int(v) for v in values]
            split = len(counts) > 3 and counts[0] and counts[0] == sum(counts[1:])   # 60 enquiries = 9 + 14 + 37; 10 = 5 + 5 may be chance
            if not split and not re.search(r"\b(total|enrolled|started|entrants|applicants|cohort|received|all)\b",header[0],re.I):
                return None
            layout,why = "sankey","This chart shows how the starting group splits into outcomes."
        elif all(s[:1].isalpha() and len(s.split())>1 for s in values):   # an action in words, never "₹1.2 lakh"
            layout,why = "swimlane","The handoff diagram shows who owns each step."
        else:
            return None
    elif len(header)>=3:
        grid = header[0].casefold() in {"time","hour","day","weekday","week","month","date"}
        if len(header)>=4 and period_order(header[1:]) and not grid:
            layout,why = "multiples","One small trend line for each series, on the same scale."
        elif len(header)==3 and not grid and not period_order(header[1:]):
            named_axes = [s.lower() for s in header[1:]]==["x","y"] or any(
                re.search(r"\b(per|rate|cost|price|orders|sales|revenue|returns|volume|score|time|hours|visits|spend|profit|minutes|distance|age|height|weight)\b",s,re.I)
                for s in header[1:])
            if not (len(table)>=4 and (named_axes or len(table)>6)):
                return None
            layout,why = "scatter","Each point compares two measures for one row."
        else:
            if not (grid or period_order(header[1:]) or header[0].casefold() in {"region","location","category","team","store","site"}):
                return None
            layout,why = "heatmap","Heatmap highlights high and low values across a grid. Use one unit throughout."
    else:
        raise ValueError("Use | between the cells in each row.")
    _,head,rows = parse(raw,layout)
    return layout,(why+" "+takeaway(layout,head,rows)).strip()


def takeaway(layout,head,rows):
    if layout == "cycle":
        return "Repeat from " + rows[0][0] + " after " + rows[-1][0] + "."
    if layout == "lesson":
        return ""
    if layout == "interval":
        return f"Lowest to highest value across all rows · {min(r[1] for r in rows)} to {max(r[3] for r in rows)}"
    if layout=="swimlane":
        changes = sum(a[0]!=b[0] for a,b in zip(rows,rows[1:]))
        return f"{len(rows)} steps · {len(head)} roles · {changes} "+("handoff" if changes==1 else "handoffs")
    if layout=="scatter":
        peak = max(r[2] for r in rows)
        leaders = [r[0] for r in rows if r[2]==peak]
        if len(leaders)==len(rows):
            return f"{head[2]} is constant at {peak}"
        return f"Highest {head[2]} · {peak} ({', '.join(leaders)})"
    if layout=="sankey":
        peak = max(v for _,v in rows[1:])
        leaders = [name for name,v in rows[1:] if v==peak]
        label = leaders[0] if len(leaders)==1 else f"{len(leaders)} joint leaders"
        return f"{label} · {peak} of {rows[0][1]}"+(" each" if len(leaders)>1 else "")
    if layout=="waterfall":
        delta = rows[-1][1]-rows[0][1]
        return f"Net change {delta:+}" if delta else "No net change"
    if layout=="multiples":
        changes = [r[-1]-r[1] for r in rows]
        largest = max(map(abs,changes))
        leaders = [f"{r[0]} ({v:+})" for r,v in zip(rows,changes) if abs(v)==largest]
        return ("Largest change from first to last period — " + ", ".join(leaders)
                if largest else "Every series ends at its starting value")
    cells = [(v,row[0],col) for row in rows for col,v in zip(head[1:],row[1:])]
    peak = max(v for v,_,_ in cells)
    highs = [(r,c) for v,r,c in cells if v==peak]
    if len(highs)==len(cells):
        return f"All values equal {peak}"
    if len(highs)>1:
        return f"Highest: {peak}, in {len(highs)} places"
    r,c = highs[0]
    return f"Highest: {peak} · {c}, {r}"


class _LabelCollision(ValueError):
    pass


class Graphic(Card):
    def center(self,s,x,y,w,h,size=37,ink=None):
        self.text(str(s),x,y,w,h,size,28,"bold",ink or self.ink,"center")

    def cycle(self, head, rows):
        # Number the four quadrants clockwise from the upper left. Draw the curved
        # arrows at double resolution so the tips stay clean on small previews.
        from math import cos, sin, radians
        wheel = Image.new("RGB", (1000,1000), self.bg)
        ink = ImageDraw.Draw(wheel)
        colors = [self.hot, C._mix(self.hot,WHITE,.60), WHITE, E._legible(self.accent,self.bg,WHITE)]
        for i, color in enumerate(colors):
            angle = 180+i*90
            def point(a, radius):
                return (500 + radius*cos(radians(a)), 500 + radius*sin(radians(a)))
            edge = [point(angle+t, 466) for t in range(2,80)]
            edge += [point(angle+89,345)]
            edge += [point(angle+t,224) for t in range(79,1,-1)]
            edge += [point(angle+12,345)]
            ink.polygon(edge,fill=color)
        self.image.paste(wheel.resize((500,500),Image.Resampling.LANCZOS),(290,532))
        self.center("REPEAT",445,742,190,80,38,self.ink)
        for i, (stage, action) in enumerate(rows):
            x = 72 if i in (0,3) else 560
            y = 340 if i<2 else 1028
            color = colors[i]
            self.d.rounded_rectangle((x,y+8,x+68,y+73),13,fill=color)
            self.center(str(i+1),x,y+8,68,65,39,INK if E._ratio(color,INK)>=4.5 else self.bg)
            self.text(stage,x+86,y,360,86,49,30,color=self.ink)   # the badge carries the colour, the word is read
            self.text(action,x,y+87,448,110,40,29,"regular")

    def lesson(self, head, rows):
        rule, example, check = (r[1] for r in rows)
        self.rule(352)
        self.text("THE RULE",72,374,936,56,32,28,color=self.accent)
        self.text(rule,72,442,936,162,54,37)
        panel = self.accent
        ink = WHITE if E._ratio(WHITE,panel)>=4.5 else (0,0,0)
        self.d.rounded_rectangle((60,635,1020,956),24,fill=panel)
        self.text("EXAMPLE",108,667,860,48,32,28,color=ink)
        self.text(example,108,728,864,194,60,36,"display",ink)
        # A checkbox marks the question as a self-check rather than a second claim.
        self.d.rounded_rectangle((73,1011,114,1052),8,outline=self.accent,width=4)
        self.text("CHECK",138,1002,870,58,32,28,color=self.accent)
        self.text(check,72,1072,936,139,45,32,"regular")

    def interval(self, head, rows):
        # Exact values stay outside the plot, including coincident endpoints.
        peak = max(r[3] for r in rows)
        limit = axis_limit(peak) if peak else Decimal(1)
        def x(value):
            return 89 + round(906*value/limit)
        for i in range(5):
            tick = limit*i/4
            at = x(tick)
            self.d.line((at,454,at,1143),self.tint,width=2)
            self.text(format(tick.normalize(),"f"),max(72,min(at-92,824)),1146,184,70,31,26,
                      align="left" if i==0 else "right" if i==4 else "center")
        self.text(head[0].upper(),72,352,370,74,34,28)
        for i, label in enumerate(head[1:]):
            self.text(label,449+i*189,350,181,76,35,27,color=self.hot if i==1 else self.ink,align="right")
        self.rule(444)
        step = 680//len(rows)
        for i, (label, low, mid, high) in enumerate(rows):
            top = 460+i*step
            cy = top + step//2
            # The cell background masks grid lines behind each row of text.
            self.d.rectangle((72,top,1008,cy+1),fill=self.bg)
            self.text(label,72,cy-62,370,62,41,28)
            for j, value in enumerate((low,mid,high)):
                self.text(str(value),449+j*189,cy-63,181,64,42,26,
                          color=self.hot if j==1 else self.ink,align="right")
            y = cy+33
            self.d.line((x(low),y,x(high),y),fill=self.ink,width=6)
            for end in (x(low),x(high)):
                self.d.line((end,y-14,end,y+14),fill=self.ink,width=5)
            at = x(mid)
            self.d.ellipse((at-18,y-18,at+18,y+18),fill=self.hot,outline=self.bg,width=4)

    def swimlane(self,roles,rows):
        w = 948//len(roles)
        step = 770//len(rows)
        height = min(164,step-32)
        for i,role in enumerate(roles):
            x = 72+i*w
            self.d.rounded_rectangle((x,348,x+w-12,1210),26,self.tint)
            self.center(role,x+10,351,w-32,72,45,self.hot)
            self.d.line((x+24,424,x+w-36,424),fill=C._mix(self.tint,self.hot,.4),width=2)
        for i,(role,action) in enumerate(rows):
            x = 72+roles.index(role)*w
            cy = 432+i*step+step//2
            y = cy-height//2
            if i:
                prev = 72+roles.index(rows[i-1][0])*w
                start = prev+w//2-6
                bottom = y-step+height
                if prev == x:
                    self.d.line((start,bottom,start,y-6),fill=self.hot,width=6)
                    self.d.polygon([(start-13,y-21),(start,y-3),(start+13,y-21)],self.hot)
                else:
                    direction = 1 if prev<x else -1
                    end = x+7 if prev<x else x+w-19
                    corner = start+direction*22
                    self.d.line((start,bottom,start,cy-22),fill=self.hot,width=6)
                    angles = (90,180) if direction==1 else (0,90)
                    self.d.arc((corner-25,cy-47,corner+25,cy+3),*angles,fill=self.hot,width=6)
                    self.d.line((corner,cy,end-direction*9,cy),fill=self.hot,width=6)
                    self.d.polygon([(end-direction*20,cy-14),(end,cy),(end-direction*20,cy+14)],self.hot)
            fill = GOLD if i==len(rows)-1 else C._mix(WHITE,self.bg,.06)
            self.d.rounded_rectangle((x+12,y,x+w-24,y+height),17,fill)
            self.d.rounded_rectangle((x+22,y-15,x+92,y+25),15,INK,outline=fill,width=2)
            self.center(f"{i+1:02}",x+22,y-14,70,39,32,fill)
            self.center(action,x+20,y+26,w-52,height-34,44,INK)

    def heatmap(self,head,rows):
        cells = [(v,row[0],col) for row in rows for col,v in zip(head[1:],row[1:])]
        low = min(v for v,_,_ in cells)
        peak = max(v for v,_,_ in cells)
        caption = takeaway("heatmap",head,rows)
        self.summary = caption
        self.text(caption,72,337,936,75,42,28,color=self.accent)

        def shade(fraction):
            return C._mix(self.bg,self.accent,.09+.91*float(fraction))

        w = 755//(len(head)-1)
        h = 595//len(rows)
        self.center(head[0],72,423,170,87,32)
        for j,title in enumerate(head[1:]):
            self.center(title,256+j*w,423,w-8,87,37)
        for i,row in enumerate(rows):
            y = 522+i*h
            self.center(row[0],72,y,170,h-8,35)
            for j,v in enumerate(row[1:]):
                x = 256+j*w
                color = shade((v-low)/(peak-low) if peak!=low else 0)
                ink = WHITE if E._ratio(color,WHITE)>E._ratio(color,(0,0,0)) else (0,0,0)
                self.d.rounded_rectangle((x,y,x+w-10,y+h-10),14,color)
                if v==peak and low!=peak:
                    self.d.rounded_rectangle((x+7,y+7,x+w-17,y+h-17),10,outline=ink,width=3)
                self.center(v,x+12,y,w-34,h-10,49,ink)
        if peak!=low:
            self.text(f"Min {low}",72,1134,276,72,34,28,color=self.accent,align="right")
            for i in range(6):
                x = 372+57*i
                self.d.rounded_rectangle((x,1152,x+51,1188),6,shade(i/5))
            self.text(f"Max {peak}",732,1134,276,72,34,28,color=self.accent)


    def waterfall(self,head,rows):
        start,end = rows[0][1],rows[-1][1]
        delta = end-start
        summary = takeaway("waterfall",head,rows)
        self.d.rounded_rectangle((72,344,1008,440),18,self.tint)
        ink = E._legible(self.accent,self.tint,self.ink)
        # Suppress undefined ratios and changes that would round to zero.
        pct = 100*delta/start if start else None
        show_pct = pct is not None and Decimal("0.05")<abs(pct)<100000
        self.text(summary,100,352,570 if show_pct else 880,80,46,28,color=ink)
        self.summary = summary
        if show_pct:
            rate = f"{pct:+.1f}".removesuffix(".0")
            self.summary += f" ({rate}% vs start)"
            self.text(rate+"% vs start",682,352,298,80,34,28,color=ink,align="right")

        runs = [start]
        for row in rows[1:-1]:
            runs.append(runs[-1]+row[1])
        scale = max(runs) or 1
        stride = 936//len(rows)
        w = stride-40
        self.rule(1040)
        for i,(name,v) in enumerate(rows):
            x = 92+i*stride
            total = i in (0,len(rows)-1)
            a,b = (0,v) if total else (runs[i-1],runs[i])
            y,z = [1040-round(490*n/scale) for n in (a,b)]
            color = self.ink if total else (C._mix(self.bg,self.ink,.42) if v<0 else self.accent)
            if i:
                level = z if total else y
                self.d.line((x-40,level,x,level),fill=self.ink,width=3)
            require(not v or y!=z, "A change is too small to see on this scale.")
            if y!=z:
                self.d.rectangle((x,min(y,z),x+w-1,max(y,z)-1),fill=color)
            label = str(v) if total or not v else f"{v:+}"
            self.center(label,x-14,min(y,z)-88,w+28,74,50,E._legible(color,self.bg,self.ink))
            self.center(name,x-14,1059,w+28,142,36)

    def sankey(self,head,rows):
        name,total = rows[0]
        values = [value for _,value in rows[1:]]
        # Round cumulative boundaries so every source pixel belongs to one flow.
        # Reserve room for captions independently of the width of each ribbon.
        for span in range(520,359,-1):
            edges = [round(span*sum(values[:i])/total) for i in range(len(rows))]
            widths = [b-a for a,b in zip(edges,edges[1:])]
            bands = [max(h,134) for h in widths]
            if sum(bands)+24*(len(values)-1)<=856:
                break
        require(min(widths)>=6,"An outcome is too narrow to display. Choose a bar chart.")
        gap = min(118,(856-sum(bands))//(len(values)-1))
        band_y = 348+(856-sum(bands)-gap*(len(values)-1))//2
        origin = 805-span//2
        self.d.rectangle((72,origin,95,origin+span-1),fill=WHITE)
        # Supersample just the ribbons to smooth the cubic curves.
        scale = 3
        field = Image.new("RGB",(500*scale,860*scale),self.bg)
        draw = ImageDraw.Draw(field)
        for i,(label,value) in enumerate(rows[1:]):
            h = widths[i]
            mid = band_y+bands[i]//2
            top = mid-h//2
            band_y += bands[i]+gap
            color = [(138,221,202),(195,184,255),GOLD,(246,162,135)][i]
            start = origin+edges[i]
            shade = C._mix(self.bg,color,.75)
            for x in range(field.width):
                t = x/(field.width-1)
                # Keep the upper left clear for the source caption.
                t = max(0,(t-.26)/.74)
                yy = round(scale*(start-346+(top-start)*t*t*(3-2*t)))
                draw.line((x,yy,x,yy+scale*h-1),fill=shade)
            self.d.rectangle((596,top,614,top+h-1),fill=color)
            share = f"{100*value/total:.1f}".removesuffix(".0")+"%"
            self.text(str(value),638,mid-65,218,65,60,29,"bold",color)
            self.text(share,864,mid-60,144,58,36,28,"bold",color,"right")
            self.text(label,638,mid+4,370,62,36,28)
        self.image.paste(field.resize((500,860),Image.Resampling.LANCZOS),(96,346))
        self.text(name,72,origin-204,280,72,38,28)
        self.text(str(total),72,origin-128,228,94,86,32,"display",self.hot)

    def scatter(self,head,rows):
        # A larger label can block a later point. Retry the entire plot at the
        # previous size so a previously valid dense series still fits.
        original = self.image.copy()
        start = len(self.alt)
        try:
            self._scatter(head,rows,44,40)
        except _LabelCollision:
            self.image.paste(original)
            del self.alt[start:]
            self._scatter(head,rows,36,33)

    def _scatter(self,head,rows,peak_size,normal_size):
        xmax,ymax = [axis_limit(max(r[k] for r in rows) or Decimal(1)) for k in (1,2)]
        self.label_axes(head[2],head[1])
        for i in range(5):
            x,y = 242+i*161,1040-i*135
            self.d.line((242,y,886,y),fill=self.tint,width=3)
            self.center(format(ymax*i/4,"f") if ymax*i%4 else int(ymax*i/4),72,y-26,150,52,38)
            self.center(format(xmax*i/4,"f") if xmax*i%4 else int(xmax*i/4),x-77,1060,154,53,38)
        points = [(242+round(x*644/xmax),1040-round(y*540/ymax)) for _,x,y in rows]
        peak = max(r[2] for r in rows)
        # Keep the halo only where it fits without hiding a neighbouring observation.
        radii = []
        for i,(x,y) in enumerate(points):
            clear = all(i==j or max(abs(x-u),abs(y-v))>=64 for j,(u,v) in enumerate(points))
            radii.append(31 if rows[i][2]==peak and clear else 20)
        boxes = [(x-r,y-r,x+r,y+r) for (x,y),r in zip(points,radii)]
        def overlap(a,b):
            return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]

        used = []
        for i,((name,x,y),(u,v)) in enumerate(zip(rows,points)):
            require(not any(overlap(boxes[i],b) for b in boxes[:i]), "Overlapping points. Use fewer observations.")
            if radii[i]==31:
                self.d.ellipse(boxes[i],fill=C._mix(self.bg,self.accent,.18))
                self.d.ellipse((u-23,v-23,u+23,v+23),fill=self.accent,outline=self.bg,width=3)
            else:
                self.d.ellipse(boxes[i],fill=self.accent if y==peak else C._mix(self.ink,self.bg,.18))

        # Place highlighted labels first. Fall back to the original name in dense plots.
        for i in sorted(range(len(rows)),key=lambda j:rows[j][2]==peak,reverse=True):
            name,_,y = rows[i]
            u,v = points[i]
            r = radii[i]+8
            highlight = y==peak
            candidates = [f"{name}  ·  {y}",name] if highlight else [name]
            for label in candidates:
                size = peak_size if highlight else normal_size
                font = E.sans(size/E.S,"bold",self.font)
                width = round(self.d.textlength(label,font=font))+8
                if width>300 and label!=name:
                    continue
                width = min(width,300)
                offsets = [(r,-24),(-r-width,-24),(-width//2,-r-48),(-width//2,r),
                           (r,-56),(-r-width,-56),(r,8),(-r-width,8)]
                for dx,dy in offsets:
                    rect = (u+dx,v+dy,u+dx+width,v+dy+48)
                    if rect[0]<219 or rect[2]>1008 or rect[1]<431 or rect[3]>1059:
                        continue
                    if not any(overlap(rect,b) for b in boxes+used):
                        self.d.rectangle(rect,fill=self.bg)
                        self.center(label,u+dx,v+dy,width,48,size,self.accent if highlight else self.ink)
                        used.append(rect)
                        break
                else:
                    continue
                break
            else:
                raise _LabelCollision("The point labels overlap. Use fewer observations.")

    def label_axes(self,vertical,horizontal):
        self.center(vertical,72,350,936,75,40)
        self.center(horizontal,72,1130,936,82,40)

    def multiples(self,head,rows):
        peak = max(max(row[1:]) for row in rows)
        changes = [row[-1]-row[1] for row in rows]
        largest = max(map(abs,changes))
        self.summary = takeaway("multiples",head,rows)
        wide = len(rows)<4
        w = 936 if wide else 456
        stride = 810//(len(rows) if wide else 2)
        h = stride-20
        self.text(head[0],72,336,438,68,37,28)
        scale_label = f"Shared scale  0 – {peak}" if peak else "All values are zero"
        self.text(scale_label,525,336,483,68,32,28,color=self.accent,align="right")
        stacked = not wide and any(len(str(d))>=5 or len(str(r[1]))+len(str(r[-1]))>10
                                   for d,r in zip(changes,rows))
        for i,row in enumerate(rows):
            x = 72 if wide else 72+(i%2)*480
            y = 418+(i if wide else i//2)*stride
            change = changes[i]
            # Emphasize absolute endpoint movement, regardless of direction.
            focus = largest>0 and abs(change)==largest
            bg = self.accent if focus else WHITE
            ink = WHITE if focus else self.ink
            line = WHITE if focus else self.accent
            self.d.rounded_rectangle((x,y,x+w,y+h),22,bg,outline=bg if focus else self.tint,width=3)
            self.text(row[0],x+25,y+15,400 if wide else w-50,68,43,28,color=ink)
            first,last = row[1],row[-1]
            value_y = y+91 if wide else y+h-(139 if stacked else 83)
            value_w = 406 if wide or stacked else 260
            # Some brand fonts lack the arrow glyph. Keep both endpoints readable.
            self.text(f"{first} to {last}",x+25,value_y,value_w,62,39,28,color=ink)
            delta = f"{change:+}" if change else "0"
            badge = 252 if stacked or wide else 136
            left = x+25 if wide else x+(w-badge)//2 if stacked else x+295
            top = y+h-(73 if stacked else 83)
            self.d.rounded_rectangle((left,top,left+badge,top+62),14,WHITE if focus else self.tint)
            self.center(delta,left+5,top,badge-10,62,37,E._legible(self.accent,self.tint,self.ink))

            x0,x1 = x+(442 if wide else 34),x+w-34
            y0,y1 = y+(40 if wide else 110),y+h-(40 if wide else 165 if stacked else 114)
            for level in [y0,(y0+y1)//2,y1]:
                self.d.line((x0,level,x1,level),fill=C._mix(bg,ink,.22),width=2)
            points = [(x0+round((x1-x0)*j/(len(row)-2)),y1-round(v*(y1-y0)/(peak or 1)))
                      for j,v in enumerate(row[1:])]
            self.d.line(points,fill=line,width=8,joint="curve")
            for u,v in points:
                self.d.ellipse((u-9,v-9,u+9,v+9),fill=line)
            u,v = points[-1]
            self.d.ellipse((u-14,v-14,u+14,v+14),fill=bg,outline=line,width=7)
        if wide and max(map(len,head[1:]))*(len(head)-1) <= 40:   # each period under its own point
            left,right = 72+442,72+w-34
            for j,period in enumerate(head[1:]):
                at = left+round((right-left)*j/max(1,len(head)-2))
                self.center(period,max(72,min(at-60,1008-120)),1222,120,60,29)
        else:
            self.center("  ·  ".join(head[1:]),72,1222,936,60,30)

    def __init__(self,company,layout):
        dark = layout in ("swimlane","sankey","cycle")
        super().__init__(company,dark)
        self.hot = E._legible(GOLD,self.bg,self.ink) if dark else self.accent
        self.tint = C._mix(self.bg,self.ink if dark else self.accent,.11)


def render(raw,layout,source,company,scene_design="auto"):
    return render_with_design(raw, layout, source, company, scene_design)[:3]


def render_with_design(raw, layout, source, company, scene_design="auto", avoid=()):
    title,head,rows = parse(raw,layout)
    require(scene_design == "auto" or scene_design in scenes.DESIGNS.get(layout, ()),
            "Choose a layout for the selected illustration.")
    if layout in scenes.ROLES:
        from teaching_cards import render as guide
        company = company or {}
        look = E._looks(company)
        name = company.get("name") or ""
        page = guide(dict(look["light"],font=look["font"]), "explainer", title, rows,
                     name or source.strip(), source.strip() if name else "", None, scene_only=True, scene_design=scene_design, avoid=avoid)
        require(page is not None and page.info.get("guide_layout")==layout,
                "Shorten the title or labels so the illustration fits without cutting text.")
        buf = io.BytesIO()
        page.save(buf, "PNG")
        return buf.getvalue(), title, raw.strip()+("\n"+source.strip() if source.strip() else ""), page.info.get("guide_design", "").partition(":")[2]
    card = Graphic(company or {},layout)
    who, position = E._who(company or {},None)
    if who:
        card.text(who,72,33,936,66,37,25)
        card.rule(114)
    card.text(title,72,143,936,185,90,49,"display")
    getattr(card,layout)(head,rows)
    card.foot(source,position,*((1288,42) if layout=="multiples" else (1237,77)),align="center")
    buf=io.BytesIO()
    card.image.save(buf,"PNG")
    summary = getattr(card,"summary","") or takeaway(layout,head,rows)
    alt = raw.strip()+("\n"+summary if summary else "")
    return buf.getvalue(),title,alt+("\n"+source.strip() if source.strip() else ""), ""
