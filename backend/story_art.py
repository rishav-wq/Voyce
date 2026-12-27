"""Small editorial illustrations for the three-panel story renderer."""
from PIL import Image, ImageDraw
from carousel import _mix


class Panel:
    """Draw in a 256 by 200 coordinate system, then downsample for clean curves."""
    S = 3

    def __init__(self, page):
        self.im = Image.new("RGBA", (256*self.S, 200*self.S))
        self.d = ImageDraw.Draw(self.im)
        self.ink, self.paper, self.accent = page.ink, page.bg, page.hot
        self.light = _mix(page.bg, page.hot, .28)
        self.shade = _mix(page.bg, page.hot, .62)

    def coords(self, points):
        return tuple(v*self.S for v in points)

    def rect(self, box, fill, radius=0, edge=None):
        self.d.rounded_rectangle(self.coords(box), radius*self.S, fill, edge, 4*self.S)

    def oval(self, box, fill, edge=None):
        self.d.ellipse(self.coords(box), fill, edge, 4*self.S)

    def line(self, points, color, width=4):
        self.d.line(self.coords(points), color, width*self.S, joint="curve")

    def shape(self, points, color, edge=None):
        self.d.polygon(self.coords(points), color)
        if edge:
            self.line(points + points[:2], edge)

    def parcel(self):
        self.shape((43,59,128,21,214,59,128,98), self.paper, self.ink)
        self.shape((43,59,128,98,128,182,43,142), self.light, self.ink)
        self.shape((128,98,214,59,214,142,128,182), self.shade, self.ink)
        self.shape((75,45,96,36,183,73,162,83), self.accent)
        self.shape((162,83,183,73,183,113,162,123), self.accent)
        self.shape((55,96,103,118,103,149,55,127), self.paper)
        for x in (64,70,80,87,93):
            y = 107+(x-64)//2
            self.line((x,y,x,y+13), self.ink, 3)

    def barcode(self):
        self.rect((34,46,222,154), self.paper, 12)
        for x,y,dx,dy in ((24,67,1,-1),(232,67,-1,-1),(24,133,1,1),(232,133,-1,1)):
            self.line((x,y,x,y+dy*34,x+dx*40,y+dy*34),self.accent,7)
        x=48
        for w in (6,3,11,5,8,4,4,9,6,12,4,8,3,5):
            self.rect((x,58,x+w,141),self.ink)
            x+=w+5
        self.line((35,100,221,100),self.paper,11)
        self.line((35,100,221,100),self.accent,5)

    def truck(self):
        for x,y in ((4,70),(14,88),(8,106)):
            self.line((x,y,47,y),self.accent,4)
        self.rect((32,43,151,141),self.accent,9,self.ink)
        self.line((43,54,139,54),self.light,3)
        self.line((43,122,139,122),self.shade,5)
        self.shape((155,71,194,71,225,109,225,142,155,142),self.paper,self.ink)
        self.shape((167,83,188,83,207,108,167,108),self.shade)
        self.line((165,116,175,116),self.ink,4)
        self.rect((211,118,225,126),self.accent,2)
        self.rect((22,132,234,149),self.ink,6)
        for x in (68,186):
            self.oval((x-22,122,x+22,166),self.ink)
            self.oval((x-10,134,x+10,154),self.paper)
        self.line((61,88,119,88),self.paper,7)
        self.line((100,70,119,88,100,106),self.paper,7)

    def code(self):
        self.rect((37,42,239,180),self.shade,14)
        self.rect((27,31,229,169),self.paper,14,self.ink)
        self.rect((32,36,224,60),self.light,9)
        self.line((27,65,229,65),self.ink)
        for x in (46,61,76):
            self.oval((x-4,45,x+4,53),self.accent)
        self.line((91,88,61,116,91,144),self.ink,8)
        self.line((141,79,115,152),self.accent,9)
        self.line((165,88,195,116,165,144),self.ink,8)

    def database(self):
        self.oval((42,149,214,185),self.light)
        for y in (113,72,31):
            self.oval((52,y+3,204,y+62),self.ink)
            self.rect((52,y+3,204,y+33),self.ink)
            self.oval((56,y,200,y+57),self.light)
            self.rect((56,y,200,y+29),self.light)
            self.rect((159,y+9,180,y+44),self.shade)
            self.oval((52,y-16,204,y+24),self.paper,self.ink)
            self.oval((76,y+24,87,y+35),self.accent)
            self.oval((94,y+28,105,y+39),self.accent)
        self.oval((76,24,180,45),self.light)

    def dashboard(self):
        # Abstract panes only. Never add data or a trend to the author's dashboard.
        self.oval((45,166,211,185),self.light)
        self.rect((39,35,237,164),self.shade,10)
        self.rect((29,25,227,154),self.paper,10,self.ink)
        self.rect((43,40,86,140),self.accent,5)
        for y in (59,76,93):
            self.line((54,y,75,y),self.paper)
        self.rect((98,40,212,78),self.shade,5)
        self.oval((107,48,125,66),self.paper,self.ink)
        self.line((123,64,130,71),self.ink,4)
        self.rect((98,88,149,140),self.light,5)
        self.rect((159,88,212,140),self.light,5)
        self.line((128,154,128,174),self.ink,10)
        self.line((88,175,168,175),self.ink,6)

    def cart(self):
        self.oval((50,163,222,186), self.light)
        self.shape((53,60,220,60,199,123,74,123),self.paper,self.ink)
        self.line((57,65,216,65),self.shade,5)
        for x in (91,120,149,178):
            self.line((x,69,x,114),self.accent,5)
        self.line((77,91,201,91),self.accent,4)
        self.line((22,34,46,34,80,142,203,142),self.ink,6)
        for x in (98,185):
            self.oval((x-13,151,x+13,177),self.ink)
        self.line((18,34,48,34),self.accent,10)

    def price_tag(self):
        self.shape((58,101,137,24,199,24,199,89,120,165),self.shade)
        self.shape((52,116,124,44,190,44,190,110,118,182),self.paper,self.ink)
        self.oval((150,57,173,80),self.accent)
        self.line((162,67,200,25,222,31,222,50,194,76),self.ink,4)
        self.line((88,119,128,79),self.accent,9)
        self.line((103,135,137,101),self.accent,5)

    def receipt(self):
        self.rect((73,46,205,182),self.light,5)
        self.rect((37,22,219,68),self.accent,14,self.ink)
        self.line((52,48,204,48),self.ink,9)
        edge = tuple(n for i in range(11) for n in (193-13*i,169+10*(i%2)))
        self.shape((63,48,193,48)+edge,self.paper,self.ink)
        for y in (73,93,113):
            self.line((80,y,126,y),self.ink,4)
            self.line((150,y,176,y),self.ink,4)
        self.line((80,138,176,138),self.accent,7)

    def plan(self):
        self.rect((38,24,218,176),self.paper,5,self.ink)
        self.rect((55,40,201,160),self.light,0,self.ink)
        self.line((116,41,116,81,55,81),self.ink,6)
        self.line((116,103,116,161),self.ink,6)
        self.line((135,115,201,115),self.ink,6)
        self.d.arc(self.coords((88,54,144,110)),0,90,fill=self.accent,width=3*self.S)
        self.line((116,81,145,81),self.accent,4)
        for x in (68,150):
            self.line((x,40,x+28,40),self.accent,7)

    def roof(self):
        self.rect((57,94,199,167),self.paper,0,self.ink)
        self.rect((161,37,185,85),self.accent,0,self.ink)
        self.shape((23,99,128,21,233,99,219,112,128,46,37,112),self.accent,self.ink)
        self.shape((61,100,128,51,196,100),self.light)
        self.line((57,102,199,102),self.ink)
        self.oval((118,73,138,93),self.paper,self.ink)
        self.line((45,168,211,168),self.ink,5)
        for x in (78,146):
            self.rect((x,119,x+31,147),self.light,0,self.ink)
            self.line((x+15,120,x+15,146),self.ink,3)

    def keys(self):
        self.oval((64,22,141,99),self.paper,self.ink)
        self.oval((76,34,129,87),self.light,self.ink)
        self.shape((103,100,85,174,104,178,109,160,123,164,129,147,115,142,124,108),self.accent,self.ink)
        self.shape((149,86,217,143,202,161,187,147,180,156,166,144,173,135,132,101),self.paper,self.ink)
        for x,y in ((114,90),(146,75)):
            self.oval((x-28,y-28,x+28,y+28),self.accent,self.ink)
            self.oval((x-9,y-9,x+9,y+9),self.paper)


DRAW = {f.__name__: f for f in (
    Panel.parcel, Panel.barcode, Panel.truck, Panel.code, Panel.database, Panel.dashboard,
    Panel.cart, Panel.price_tag, Panel.receipt, Panel.plan, Panel.roof, Panel.keys,
)}


def draw(page, motif, y):
    panel = Panel(page)
    DRAW[motif](panel)
    art = panel.im.resize((256,200), Image.Resampling.LANCZOS)
    page.im.paste(art,(97,y+7),art)

_FAMILIES = {
    "freight": {"parcel", "barcode", "truck"},
    "homes": {"plan", "roof", "keys"},
    "software": {"code", "database", "dashboard"},
    "retail": {"cart", "price_tag", "receipt"},
}


def scene_fit(motifs):
    """Score literal coverage from 0 to 3. Only a complete match selects scenery."""
    subjects = set(motifs)
    scores = {name: len(subjects & objects) for name, objects in _FAMILIES.items()}
    best = max(scores, key=scores.get)
    coverage = scores[best]
    return (best if len(motifs) == coverage == 3 else None), coverage


def _software(scene, far, near):
    # A drafting grid and traces connect the components without asserting metrics.
    for x in range(10, 920, 30):
        for y in range(10, 320, 30):
            scene.oval((x-2,y-2,x+2,y+2),far)
    for x in (160,460,760):
        scene.rect((x-123,45,x+123,267),scene.paper,24,far)
        for dx in (-77,0,77):
            scene.line((x+dx,45,x+dx,24),near,4)
            scene.oval((x+dx-5,17,x+dx+5,27),scene.accent)
    for x in (283,583):
        for offset in (-35,0,35):
            y = 156 + offset
            scene.line((x,y,x+54,y),scene.accent,5)
            scene.oval((x+21,y-6,x+33,y+6),scene.paper,scene.accent)
    scene.line((160,267,160,294,760,294,760,267),near,4)
    scene.line((460,267,460,294),near,4)
    for x in (160,460,760):
        scene.oval((x-6,288,x+6,300),scene.accent)


def _retail(scene, sky, far, near):
    # Shelves behind a shared checkout counter with a striped shop awning.
    for y in (128,213):
        for x in range(8,910,45):
            h = 34 + ((x//45)%3)*10
            scene.rect((x,y-h,x+37,y),sky,3)
            scene.rect((x+8,y-h+8,x+29,y-h+14),scene.paper,2)
        scene.rect((0,y,920,y+8),far)
    for i in range(16):
        x = i*58
        color = near if i%2==0 else scene.paper
        scene.rect((x,0,x+58,33),color)
        scene.oval((x,10,x+58,61),color)
    scene.rect((0,232,920,320),far)
    scene.rect((0,287,920,320),near)
    scene.line((0,287,920,287),scene.accent,4)


def panorama(page, motifs):
    """Join related objects with one continuous background above the timeline."""
    family, _ = scene_fit(motifs)
    if not family:
        return False

    scene = Panel(page)
    scale = scene.S
    scene.im = Image.new("RGBA", (920*scale, 320*scale), page.tint)
    scene.d = ImageDraw.Draw(scene.im)
    sky = _mix(page.bg, page.hot, .19)
    far = _mix(page.bg, page.hot, .27)
    near = _mix(page.bg, page.hot, .39)
    if family in ("freight", "homes"):
        scene.oval((642, 29, 830, 217), far)
        for x,y in ((44,70), (336,43), (556,78), (790,55)):
            scene.oval((x+18,y-15,x+56,y+17),page.bg)
            scene.rect((x,y,x+82,y+17),page.bg,8)
    if family == "software":
        _software(scene, far, near)
    elif family == "retail":
        _retail(scene, sky, far, near)
    elif family == "freight":
        # Sawtooth warehouse roofs and loading doors.
        for x in range(-56, 920, 134):
            scene.shape((x,163,x+134,98,x+134,268,x,268),sky)
            scene.rect((x+15,174,x+119,189),page.tint)
            scene.rect((x+15,200,x+119,268),far)
            for y in range(210,260,12):
                scene.line((x+15,y,x+119,y),sky,3)
        scene.rect((0,265,920,320),far)
        scene.line((0,265,920,265),near,3)
        for x in range(10,920,82):
            scene.line((x,297,x+42,297),page.bg,4)
    else:
        scene.oval((-250,135,617,584),sky)
        scene.oval((287,165,1234,505),far)
        scene.oval((-75,248,1210,560),near)
        for x,h in ((29,120),(264,87),(298,148),(605,114),(867,90),(900,152)):
            scene.oval((x-17,262-h,x+17,240),near)
            scene.line((x,288,x,301-h),page.hot,3)
            scene.line((x,229,x+11,210),page.hot,3)
    for i,motif in enumerate(motifs):
        tile = Panel(page)
        DRAW[motif](tile)
        x = 160 + i*300
        if family == "software":
            w, y = 252, 58
        else:
            if motif != "cart":  # The cart already casts a shadow under the wheels.
                scene.oval((x-107,258,x+112,279), _mix(page.bg, page.hot, .49))
            bottom = {"truck":166, "parcel":182, "roof":167, "plan":176, "keys":178,
                      "barcode":167, "cart":177, "price_tag":182, "receipt":179}[motif]
            w = 294 if family != "retail" else 282
            y = 266-round(bottom*w/256)
        art = tile.im.resize((w*scale,round(200*w*scale/256)),Image.Resampling.LANCZOS)
        scene.im.alpha_composite(art, ((x-w//2)*scale,y*scale))
    page.im.paste(scene.im.resize((920,320),Image.Resampling.LANCZOS),(80,408))
    return True
