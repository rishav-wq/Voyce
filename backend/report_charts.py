"""Structured, deterministic report graphics. No model guesses at scores or denominators."""
import io
import math
import re
from functools import lru_cache
from PIL import Image, ImageDraw

LAYOUTS = ("report", "radar", "breakdown")


def parse(raw, layout):
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines or not lines[0].lower().startswith("title:"):
        raise ValueError("Begin with Title followed by a colon and your report title.")
    title = lines.pop(0).split(":", 1)[1].strip()
    if not 1 <= len(title) <= 46:
        raise ValueError("Use a title of 1 to 46 characters.")
    counts, series, metrics = [], [], []
    while lines and "|" not in lines[0]:
        key, _, num = lines.pop(0).rpartition(":")
        if not 1 <= len(key.strip()) <= 22 or not re.fullmatch(r"[0-9]{1,6}", num.strip()):
            raise ValueError("Use a short label and a nonnegative whole count on each line, e.g. Passed: 15.")
        counts.append((key.strip(), int(num)))
    if layout != "radar":
        if not 2 <= len(counts) <= 4 or not sum(n for _,n in counts):
            raise ValueError("Enter two to four categories with a positive total. Omit the total row.")
        names = [key.casefold() for key,_ in counts]
        if len(set(names)) != len(names) or "total" in names:
            raise ValueError("Enter each category once and omit totals.")
    elif counts:
        raise ValueError("Use the report layout to combine counts and scores.")
    if layout != "breakdown":
        if not 5 <= len(lines) <= 11:
            raise ValueError("Give two series names, then four to ten metrics scored from 0 to 100.")
        header = [s.strip() for s in lines.pop(0).split("|")]
        if len(header) != 3 or header[0].casefold() != "metric":
            raise ValueError("Start the score table with Metric | Current | Previous.")
        series = header[1:]
        if not all(1 <= len(s) <= 18 for s in series) or series[0].casefold() == series[1].casefold():
            raise ValueError("Give the two series different names of up to 18 characters.")
        for line in lines:
            cells = [s.strip() for s in line.split("|")]
            if len(cells) != 3 or not 1 <= len(cells[0]) <= 18 or not all(
                    re.fullmatch(r"[0-9]{1,3}", s) and int(s) <= 100 for s in cells[1:]):
                raise ValueError("Use one short label and two whole scores from 0 to 100 on every row.")
            metrics.append((cells[0], int(cells[1]), int(cells[2])))
        if len(set(k.casefold() for k,_,_ in metrics)) != len(metrics):
            raise ValueError("Remove repeated metrics.")
    elif lines:
        raise ValueError("Use the report layout to combine counts and scores.")
    return title, counts, series, metrics


def render(raw, layout, source="", company=None, wide=False):
    if len(raw or "") > 5000:   # 15 Dec 2026 audit: an uncapped paste could stall the server
        raise ValueError("Paste up to 5,000 characters: just the rows you want drawn.")
    import carousel as c
    from designs import _contrast
    title, counts, series, metrics = parse(raw, layout)
    both = bool(counts and metrics)
    wide = False   # 15 Dec 2026 audit: the 1600x860 layout showed its text at 6-7 px on a phone; portrait only
    w, h = (1600, 860) if wide else (1080, 1350 if both else 1080)
    s = 2
    img = Image.new("RGB",(w*s,h*s),"white")
    d = ImageDraw.Draw(img,"RGBA")
    navy, muted = (24,38,64), (70,87,117)
    violet = (102,83,239)
    kit = c._brand_kit_theme(company,"brand") if company else None
    primary = (kit or {}).get("accent") or c._brand_accent(company) or violet
    if _contrast(primary,(255,255,255)) < 3:
        primary = c._mix(primary,navy,.4)
    teal = (0,135,128) if math.dist(primary,(0,135,128)) > 105 else violet

    def readable(col, need=3.0):   # every segment at 3:1 or better on white (its orange was 2.07, its grey 1.78)
        for k in range(11):
            mixed = c._mix(col, navy, k/10)
            if _contrast(mixed, (255,255,255)) >= need:
                return mixed
        return navy
    colors = [primary, readable((242,164,56)), readable((181,195,219)), readable(teal)]
    rule = (222,229,242)

    @lru_cache(None)
    def font(px,weight):
        return c._font(px*s,bold=weight==2,semi=weight==1)

    def label(x,y,txt,px,limit,col=navy,align="m",weight=0,minimum=30):   # 30 px floor (11 Dec craft rules)
        while px >= minimum:
            f=font(px,weight)
            if d.textlength(txt,font=f) <= limit*s:
                d.text((round(x*s),round(y*s)),txt,font=f,anchor=align+"m",fill=col)
                return
            px -= 1
        raise ValueError("Shorten the label '" + txt[:28] + "' so it stays readable.")

    def line(a,b,color,width=2,dashed=False):
        if dashed:
            dist=math.dist(a,b)
            for i in range(0,int(dist),23):
                sub=lambda j: tuple(x+(y-x)*min(1,j/dist) for x,y in zip(a,b))
                line(sub(i),sub(i+14),color,width)
            return
        d.line([tuple(round(v*s) for v in p) for p in (a,b)],fill=color,width=width*s)

    def circle(x,y,r,col):
        d.ellipse(((x-r)*s,(y-r)*s,(x+r)*s,(y+r)*s),fill=col)

    pad=64
    label(pad,78,title,54 if wide else 52,w-2*pad,navy,"l",2,34)
    line((pad,143),(w-pad,143),rule)
    alt=[title]
    if wide:
        line((710,189),(710,726),rule)
    if counts:
        total=sum(n for _,n in counts)
        first, passed=counts[0]
        pct=100*passed/total
        shown=(f"{pct:.1f}" if (0<pct<.5 or 99.5<=pct<100) else f"{pct:.0f}")+"%"
        if 0<pct<.1:
            shown="<0.1%"
        if 99.9<pct<100:
            shown=">99.9%"
        if wide:
            cx,cy,r=360,367,176
            start,end=105,615
            row=54
            ty=654-row*(len(counts)-1)/2
        elif both:
            cx,cy,r=258,374,178
            start,end=515,1016
            row=79
            ty=cy-row*(len(counts)-1)/2
            line((pad,603),(w-pad,603),rule)
        else:
            cx,cy,r=540,417,220
            start,end=138,942
            row=68
            ty=821-row*(len(counts)-1)/2
        angle=-90
        box=tuple(int(k*s) for k in (cx-r,cy-r,cx+r,cy+r))
        for idx,(key,count) in enumerate(counts):
            span=360*count/total
            gap=min(1.8,span*.12) if count<total else 0
            if count:
                d.arc(box,angle+gap/2,angle+span-gap/2,fill=colors[idx],width=round(r*.205*s))
            angle+=span
            y=ty+row*idx
            circle(start+11,y,11,colors[idx])
            value=f"{count:,} of {total:,}" if idx==0 else f"{count:,}"
            value_width=d.textlength(value,font=font(32,2))/s
            label(start+45,y,key,32,end-start-value_width-68,navy,"l",0)
            label(end,y,value,32,value_width+2,navy,"r",2)
            if idx+1<len(counts) and not wide:
                line((start,y+row/2),(end,y+row/2),rule,1)
            alt.append(f"{key} {count} of {total}")
        label(cx,cy-21,shown,round(r*.49),r*1.39,navy,"m",2)
        label(cx,cy+51,first,32,r*1.29,muted)
    if metrics:
        cx,cy,r=(1150,413,185) if wide else ((540,908,215) if both else (540,510,280))
        legend_y=705 if wide else (1195 if both else 921)
        n=len(metrics)
        # Reserve room for single words at the sides before drawing the grid.
        # Keep the full label and 30 px minimum, with the same radius floor as the report.
        if not both and not wide:
            for i,(key,_,_) in enumerate(metrics):
                horizontal=abs(math.sin(2*math.pi*i/n))
                if horizontal<0.01:
                    continue
                needed=max(d.textlength(word,font=font(30,0))/s for word in key.split())
                available=(cx-pad-23-needed)/horizontal
                r=min(r,max(215,math.floor(available)))
        def point(i,factor):
            theta=2*math.pi*i/n
            return cx+r*factor*math.sin(theta),cy-r*factor*math.cos(theta)
        def polygon(points,color):
            d.polygon([(round(x*s),round(y*s)) for x,y in points],fill=color)
        for level in range(5,0,-1):
            pts=[point(i,level/5) for i in range(n)]
            polygon(pts,(246,248,254) if level%2 else (255,255,255))
            for a,b in zip(pts,pts[1:]+pts[:1]):
                line(a,b,(212,222,243),2)
        for i,(key,_,_) in enumerate(metrics):
            line((cx,cy),point(i,1),(212,222,243))
            x,y=point(i,1)
            side=0 if abs(x-cx)<3 else (1 if x>cx else -1)
            x+=side*23
            y+=39*(y-cy)/r
            space=(min(w-pad-x,x-(740 if wide else pad))*2 if not side else
                   w-pad-x if side==1 else x-(740 if wide else pad))
            if d.textlength(key,font=font(32,0))>space*s and " " in key:
                words=key.split()
                split=min(range(1,len(words)),key=lambda j:abs(len(" ".join(words[:j]))-len(" ".join(words[j:]))))
                parts=[" ".join(words[:split])," ".join(words[split:])]
            else:
                parts=[key]
            for j,part in enumerate(parts):
                label(x,y+(j-(len(parts)-1)/2)*36,part,32,space,navy,{-1:"r",0:"m",1:"l"}[side])
        for column,color in ((1,primary),(2,teal)):
            pts=[point(i,m[column]/100) for i,m in enumerate(metrics)]
            polygon(pts,tuple(color)+(40 if column==1 else 16,))
            for a,b in zip(pts,pts[1:]+pts[:1]):
                line(a,b,color,5,column==2)
            for x,y in pts:
                circle(x,y,7,color)
                if column==2:
                    circle(x,y,3,(255,255,255))
        items=[d.textlength(key,font=font(30,1))/s+80 for key in series]
        if sum(items)+52>(740 if wide else 950):
            raise ValueError("Shorten the two series names.")
        left=cx-(sum(items)+52)/2
        for idx,text in enumerate(series):
            line((left,legend_y),(left+59,legend_y),primary if idx==0 else teal,5,idx==1)
            label(left+75,legend_y,text,30,items[idx]-70,navy,"l",1)
            left+=items[idx]+52
        alt.append("Scores out of 100 for "+series[0]+" and "+series[1])
        alt.extend(f"{k} {a} and {b}" for k,a,b in metrics)
    line((pad,h-94),(w-pad,h-94),rule)
    name=str((company or {}).get("name") or "")
    detail="Scores out of 100" if metrics else f"{total:,} total"
    # The footer at 30 px (11 Dec floors): the name with the full line if it fits, else the name with the source,
    # else the line without the name, else the source alone (15 Dec 2026: sources over ~36 characters were refused)
    fits = lambda txt, room: d.textlength(txt, font=font(30,0)) <= room*s
    src = source.strip()
    for who, parts in ((name, [src, detail]), (name, [src]), ("", [src, detail]), ("", [src])):
        info = "   /   ".join(x for x in parts if x)
        room = w-2*pad-(w*.34 if who else 0)
        if info and fits(info, room):
            name = who
            break
    else:
        raise ValueError("The source is too long for this layout: keep it to about 40 characters.")
    if name:
        label(pad,h-49,name,30,w*.32,navy,"l",1,30)
    label(w-pad,h-49,info,30,room,muted,"r",0,30)
    buf=io.BytesIO()
    img.resize((w,h),Image.Resampling.LANCZOS).save(buf,"PNG")
    return buf.getvalue(),title,". ".join(alt+[source] if source else alt)
