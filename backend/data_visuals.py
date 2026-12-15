"""Data layouts for a shared, branded chart frame. Values always come from the checked series."""
from designs import C, M, S, W, _body, _lh, _contrast

KINDS = {"bars": "chart", "columns": "chart", "dots": "chart", "tiles": "chart",
         "slope": "chart", "target": "chart", "funnel": "chart",
         "line": "line", "area": "line", "ring": "share", "grid": "share", "stat": "stat"}


def validate(layout, data):
    """Reject incompatible data instead of silently changing the selected visual."""
    if layout not in KINDS or KINDS[layout] != data.get("diagram_kind"):
        return "This layout needs different data. Check the example or choose Auto."
    rows = data.get("dg_bars") or []
    if layout == "slope" and len(rows) != 2:
        return "Give exactly two comparable values in order, such as Before and After."
    if layout == "target":
        if len(rows) != 2 or {r["label"].lower() for r in rows} != {"actual", "target"}:
            return "Label one value Actual and the other Target."
        if next(r["num"] for r in rows if r["label"].lower() == "target") <= 0:
            return "The target must be greater than zero."
    if layout == "funnel" and (len(rows) < 3 or any(a["num"] < b["num"] for a,b in zip(rows, rows[1:]))):
        return "Use three to six stages of the same group, largest first."
    if layout in ("grid", "ring") and not data.get("dg_share_label"):
        return "Say what the share measures, for example 64% of participants finished."
    if layout == "grid" and not float(data["dg_share_pct"]).is_integer():
        return "Each square represents one percentage point. Use the ring for fractional shares."
    return ""


def draw(d, t, layout, rows, pick, y, foot, accent, neutral):
    """Draw within the space below the headline and above the signature."""
    n = len(rows)
    w, h = W - 2*M, foot - y
    ink = t["ink"]
    top = max(r[2] for r in rows) or 1
    # a 0-100 axis only when the shares are large enough to read on it (15 Dec 2026 audit: 2.1% -> 6.2% drew flat)
    if layout in ("columns", "line", "area", "slope") and all(r[1].endswith("%") for r in rows) and top >= 30:
        top = max(100,top)
    if h < 320*S:
        raise ValueError("There isn't room for this chart: use fewer rows or a shorter source line.")

    def fit(strings, width, size, minimum=32):
        for px in range(size, minimum-1, -2):
            font = _body(px, bold=True)
            if all(C._tw(d, s, font) <= width for s in strings):
                return font
        raise ValueError("The labels are too long for this chart: keep each to 1-3 words, or pick Bars.")

    def text(x, cy, value, font, colour=ink, align="m"):
        d.text((int(x), int(cy)), value, font=font, fill=colour, anchor=align+"m")

    def dot(x, cy, r, colour):
        d.ellipse((x-r,cy-r,x+r,cy+r), fill=colour)

    labels, values, nums = zip(*rows)
    if layout == "ring":
        label, shown, pct = rows[0]
        # the label in full under the ring, on up to two lines (15 Dec 2026: it was cut at 6 words mid-phrase)
        from designs import _wrap
        lf = _body(46, semi=True)
        lines = _wrap(d, label, lf, w)
        if len(lines) > 2:
            raise ValueError("Say what the share measures in 10 words or fewer.")
        under = 94*S + (len(lines)-1)*_lh(d, lf)
        diameter = min(620*S, h-35*S-under)
        cx, cy = W//2, y+(h-under)//2
        radius = diameter//2
        box = (cx-radius,cy-radius,cx+radius,cy+radius)
        stroke = diameter//10
        d.arc(box,0,360,fill=C._mix(t["bg"],ink,.17),width=stroke)
        if pct > 0:
            d.arc(box,-90,-90+3.6*pct,fill=accent,width=stroke)
        f = fit([shown],diameter-2*stroke-32*S,128)
        text(cx,cy,shown,f)
        for k, ln in enumerate(lines):   # _wrap gives each line as (word, emphasis) pairs
            text(cx, cy+radius+52*S+k*_lh(d, lf), " ".join(tok for tok, _ in ln), lf, accent)
    elif layout == "tiles":
        cols = 1 if n <= 3 else 2
        gap = 18*S
        count = (n+cols-1)//cols
        tw, th = (w+gap)//cols-gap, h//count-gap
        vf = fit(values, tw-60*S, min(124, th//S-86), 42)
        lf = fit(labels, tw-60*S, 42)
        if cols == 1:
            vf = fit(values, tw-max(C._tw(d,l,lf) for l in labels)-96*S, min(128, th//S-36), 42)
        if th < _lh(d,vf) + (16*S if cols==1 else _lh(d,lf)+30*S):
            raise ValueError("Too many rows for tiles: use at most 4, or pick Bars.")
        for i,(label,value,_) in enumerate(rows):
            x, ty = M + (i%cols)*(tw+gap), y+(i//cols)*(th+gap)
            fill = accent if i==pick else C._mix(t["bg"], accent, 0.10)
            color = max([ink,t["bg"]],key=lambda c:_contrast(c,fill))
            d.rounded_rectangle((x,ty,x+tw,ty+th),radius=22*S,fill=fill)
            if cols==1:
                text(x+32*S,ty+th/2,value,vf,color,"l")
                text(x+tw-32*S,ty+th/2,label,lf,color,"r")
            else:
                text(x+30*S,ty+th*.36,value,vf,color,"l")
                text(x+30*S,ty+th*.78,label,lf,color,"l")
    elif layout == "target":
        actual, goal = sorted(rows,key=lambda r:r[0].lower())
        base = y + h*.51
        end = M+w*actual[2]/top
        mark = M+w*goal[2]/top
        big = fit([actual[1]], w, min(160,h//S//3))
        text(M,y+h*.08,actual[0],_body(40,semi=True),ink,"l")
        text(M,y+h*.29,actual[1],big,accent,"l")
        d.rectangle([M,base,W-M,base+84*S],fill=C._mix(t["bg"],ink,.14))
        if end>M:
            d.rectangle([M,base,end,base+84*S],fill=accent)
        d.line((mark,base-16*S,mark,base+106*S),fill=t["bg"],width=20*S)
        d.line((mark,base-16*S,mark,base+106*S),fill=ink,width=9*S)
        value = goal[0]+"  "+goal[1]
        font = fit([value],w,52)
        text(max(M+C._tw(d,value,font),mark),base+154*S,value,font,ink,"r")
    elif layout == "grid":
        label, value, pct = rows[0]
        side = min(w//2, h-28*S)
        step = side//10
        start = y+(h-side)//2
        for i in range(100):
            x, ty = M+i%10*step, start+i//10*step
            d.rounded_rectangle([x,ty,x+step-7*S,ty+step-7*S],radius=5*S,
                                fill=accent if i<pct else C._mix(t["bg"],ink,.15))
        tx = M+side+32*S
        space = W-M-tx
        text(tx,y+h*.36,value,fit([value],space,120),accent,"l")
        from designs import _wrap, _write, _line_w
        f = _body(42,semi=True)
        lines = _wrap(d,label,f,space)
        if len(lines)*54*S>h*.48 or any(_line_w(d,line,f)>space for line in lines):
            raise ValueError("Say what the share measures in 10 words or fewer.")
        _write(d,label,f,tx,int(y+h*.49),space,ink,6*S)
    elif layout == "funnel":
        step = h//n
        vf = fit(values, w*.25, min(52,step//S-25))
        lf = fit(labels, w*.34, 40)
        if step < 75*S:
            raise ValueError("A funnel shows at most 6 stages.")
        for i,(label,value,num) in enumerate(rows):
            cy = y+(i+.5)*step
            text(M,cy,label,lf,ink,"l")
            text(W-M,cy,value,vf,ink,"r")
            half = w*.18*num/top
            cx = M+w*.56
            if half>0:
                # Bands encode exact counts. The lighter joins show the flow between stages.
                if i+1<n:
                    lower = w*.18*nums[i+1]/top
                    d.polygon([(cx-half,cy+step*.2),(cx+half,cy+step*.2),
                               (cx+lower,cy+step*.8),(cx-lower,cy+step*.8)],
                              fill=C._mix(t["bg"],accent,.16))
                d.rectangle([cx-half,cy-step*.20,cx+half,cy+step*.20],fill=accent if i==pick else neutral)
    elif layout in ("columns","area","slope","line"):
        _series(d, t, layout, labels, values, nums, pick, y, foot, accent, fit, text, dot)
    else:
        raise ValueError("Unknown layout")


def _series(d, t, layout, labels, values, nums, pick, y, foot, accent, fit, text, dot):
    # Zero-based scale. Use a numeric axis only when its units are unambiguous.
    import math
    import re
    n = len(labels)
    ink, bg = t["ink"], t["bg"]
    top = max(nums) or 1
    pct = all(v.endswith("%") for v in values)
    scale = pct or all(re.fullmatch(r"[0-9,.]+", v) for v in values)
    if pct and 30 <= top <= 100:
        top, ticks = 100, 4
    else:
        power = 10 ** math.floor(math.log10(top / 4))
        step = next(i*power for i in (1,2,2.5,5,10) if i*power >= top/4)
        if all(float(v).is_integer() for v in nums):
            step = max(1,math.ceil(step))
        ticks = math.ceil(top/step)
        top = step*ticks
    tick_font = _body(30)
    tick_labels = [f"{i*top/ticks:,.6f}".rstrip("0").rstrip(".")+("%" if pct else "")
                   for i in range(ticks+1)]
    pad = max(C._tw(d, v, tick_font) for v in tick_labels)+24*S
    scale = scale and pad < 180*S and len(set(tick_labels))==len(tick_labels)
    left = M+(pad if scale else 0)
    width = W-M-left
    slot = width/n
    # 7-8 periods ("Week 1", "Q1 FY24") don't fit one label each (15 Dec 2026 audit: refused 29 of 30): label every
    # other period, always the last, and give the value only for the first, the last and the one the claim is about
    shown = set(range(n))
    named = set(range(n))
    try:
        label_font = fit(labels, slot-10*S, 38, 30)
        value_font = fit(values, slot-20*S, 54 if n<5 else 42, 30)
    except ValueError:
        if n < 6 or layout == "columns":
            raise
        named = (set(range(0, n-1, 2)) | {n-1}) - {n-2}   # the first and the last always, two apart elsewhere
        shown = {0, n-1} | ({pick} if 0 <= pick < n else set())
        label_font = fit([labels[i] for i in named], 2*slot-14*S, 38, 30)
        value_font = fit([values[i] for i in shown], 2*slot-20*S, 42, 30)
    base = foot-80*S
    high = y + _lh(d,value_font)+68*S
    height = base-high
    if height < 160*S:
        raise ValueError("There isn't room for this chart: use fewer rows or a shorter source line.")
    inset = slot/2 if layout=="columns" else max(slot*.45 if n>4 else 0,
                                                 max(C._tw(d,labels[k],label_font) for k in named)/2+4*S,
                                                 max(C._tw(d,values[k],value_font) for k in shown)/2+8*S, 70*S)
    inset = min(slot/2, inset)
    xs = [left+inset+i*(width-2*inset)/(n-1) for i in range(n)]
    points = [(x,base-height*val/top) for x,val in zip(xs,nums)]
    for i,label in enumerate(tick_labels):
        yy = base-i*height/ticks
        if scale:
            text(left-22*S, yy, label, tick_font, t["muted"], "r")
        d.line((left,yy,W-M,yy),fill=t["rule"],width=2*S)
    if layout=="columns":
        for i,(x,py) in enumerate(points):
            if py<base:
                d.rectangle([x-slot*.32,py,x+slot*.32,base],
                            fill=accent if i==pick else C._mix(bg,accent,.73))
    else:
        if layout=="area":   # one flat fill under the line (15 Dec 2026: it was a vertical gradient)
            d.polygon([(points[0][0], base)] + points + [(points[-1][0], base)], fill=C._mix(bg, accent, .18))
        for x,py in points:
            for yy in range(round(py),base,18*S):
                d.line((x,yy,x,min(yy+8*S,base)),fill=C._mix(bg,accent,.36),width=2*S)
        d.line(points,fill=accent,width=8*S,joint="curve")
        for i,(x,py) in enumerate(points):
            dot(x,py,20*S,bg)
            dot(x,py,15*S,accent)
            if i!=pick:
                dot(x,py,8*S,bg)
    d.line((left,base,W-M,base),fill=C._mix(bg,ink,.3),width=2*S)
    for i,(x,py) in enumerate(points):
        if i not in shown and i not in named:
            continue
        half = C._tw(d,values[i],value_font)/2+10*S
        # Clear both adjoining segments when a point lies in a trough.
        rise = max([0]+[(py-ny)*half/abs(x-nx) for nx,ny in points[max(0,i-1):i+2] if x!=nx])
        offset = rise if layout!="columns" else 0
        ty = py-offset-28*S-_lh(d,value_font)/2
        # Leave a clean break in any guide line that runs behind a value.
        if i in shown:
            bounds = d.textbbox((int(x),int(ty)), values[i], font=value_font, anchor="mm")
            d.rectangle((bounds[0]-5*S,bounds[1]-3*S,bounds[2]+5*S,bounds[3]+3*S),fill=bg)
            text(x,ty,values[i],value_font,accent if i==pick else ink)
        if i in named:
            text(x,base+46*S,labels[i],label_font,ink)
