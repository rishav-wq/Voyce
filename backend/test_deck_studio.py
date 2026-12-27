"""Local fixtures for layout changes. No model, upload or network calls."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch
import carousel as C
import deck_lines as L
import deck_studio as D

SAMPLE=[
 dict(kind="cover",text="Why did requests come back?",sub="An illustrative support team review."),
 dict(kind="big",number="48%",label="Requests that needed a second pass",line="Start by reading the comments on returned requests.",source="Sample audit"),
 dict(kind="bars",title="Reasons for a second pass",bars=[dict(label=k,value=v) for k,v in [("Missing files","32"),("Unclear brief","26"),("Wrong owner","14"),("Other","0")]],source="Example counts"),
 dict(kind="ledger",title="Inside the review queue",rows=[dict(label=k,value=v) for k,v in [("New requests","150"),("Returned for review","72"),("Missing files","32")]],source="Sample audit"),
 dict(kind="chips",title="What the reviewer needs",items=["The original brief","Named owner","Supporting files","A decision date"]),
 dict(kind="line",text="Missing files account for 32 of the 72 returns.",sub="Send the files before the review starts."),
 dict(kind="check",title="Before the next review",items=["Check the attachments","Confirm who owns the decision","Add a date"]),
 dict(kind="end",text="Make the first review count.")]
SOURCE="48% of 150 requests.\nMissing files: 32\nUnclear brief: 26\nWrong owner: 14\nOther: 0\nReturned for review: 72"

class DeckStudio(unittest.TestCase):
    def setUp(self):
        self.content = L.to_content(L.clean({"slides":SAMPLE},SOURCE))

    def test_styles_keep_copy_and_count(self):
        for style in D.STYLES:
            with self.subTest(style=style):
                content = dict(self.content,deck_style=style)
                rebuilt = D.redraw_content(content,{})
                self.assertEqual(rebuilt["lines_slides"],self.content["lines_slides"])
                images = C.render_carousel_slides(rebuilt, {"name":"Alex Morgan"})
                self.assertEqual(len(images),8)
                self.assertTrue(all(im.size==(1080,1350) for im in images))

    def test_palette_and_long_copy(self):
        for style in D.PALETTES:
            profile = dict(name="Design & Research Group for Customer Experience",
                           brand_color="#fedd11",brand_kit={"font":"Poppins"})
            deck = dict(self.content,deck_style=style)
            deck["lines_slides"][0]["text"]="What slows the work after a successful customer demonstration?"
            deck["lines_slides"][4] = dict(kind="steps",title="A detailed handoff",
                 items=[dict(text="Review all customer feedback",note="Record the final decision") for _ in range(6)])
            first = C.render_carousel_slides(deck,profile)
            second = C.render_carousel_slides(deck,profile)
            self.assertEqual(first[0].tobytes(),second[0].tobytes())
            self.assertEqual(len(first),8)

    def test_invalid_redraw(self):
        for key,value in [("deck_style","missing"),("lines_slides",[]),
                          ("lines_slides",self.content["lines_slides"]*2)]:
            with self.assertRaises(ValueError):
                D.redraw_content({**self.content,key:value},{})
        self.content["lines_slides"][2]["bars"][0]["num"] = 100000
        with self.assertRaises(ValueError):
            D.redraw_content(self.content,{})

    def test_profile_scoped_figures(self):
        import db
        self.content["lines_slides"][4] = dict(kind="figure",photos=["wm_test"],kinds=["team"],
                                              text="Our team",caption="Team review",source="")
        with patch.object(db.work_media,"find",return_value=[]) as lookup:
            with self.assertRaises(ValueError):
                D.redraw_content(self.content,{"id":"test"})
            self.assertEqual(lookup.call_args.args[0]["company_id"],"test")

    def test_light_and_dark_contrast(self):
        for style in D.PALETTES:
            for reverse in (True,False):
                for brand in (True,False):
                    palette = dict(bg=(255,252,242),accent=(248,235,200))
                    bg,ink,hot = D.palette(style,palette,palette,brand,reverse)
                    self.assertGreaterEqual(L._contrast(ink,bg),4.5)
                    self.assertGreaterEqual(L._contrast(hot,bg),4.5)

    def test_lines_preserves_five_metrics_and_photo_without_heading(self):
        from PIL import Image
        self.content["deck_style"]="lines"
        metrics=self.content["lines_slides"][3]
        metrics["rows"].extend([dict(label="New",value="12"),dict(label="Old",value="14")])
        self.content["lines_slides"][4]=dict(kind="figure",photos=["wm_example"],kinds=["team"],
                                            caption="Illustrative group",text="",source="")
        with patch.dict(L._DRAW,{"ledger":unittest.mock.Mock(return_value=Image.new("RGB",(1080,1350))),
                                   "figure":unittest.mock.Mock(return_value=Image.new("RGB",(1080,1350)))}):
            images=C.render_carousel_slides(self.content,{})
            self.assertEqual(len(images),8)
            self.assertEqual(len(L._DRAW["ledger"].call_args.args[0]["rows"]),5)
            L._DRAW["figure"].assert_called_once()

    def test_dot_marks_and_legend(self):
        for n in (12, 400):
            page=D.Page("route",D.palette("route",{}, {}, False,False),"","Test",None,2,8)
            with patch.object(page,"dot",wraps=page.dot) as draw:
                page.dots(dict(number=str(n),label="Audit",parts=[
                    dict(label="Passed",n=n-5),dict(label="Review",n=3),dict(label="Pending",n=2)]))
                self.assertEqual(draw.call_count, n)

    def test_big_letters_only_when_they_spell_something(self):
        self.assertTrue(L.acronym(["Attention","Interest","Desire","Action"], "The AIDA order"))
        self.assertTrue(L.acronym(["Clarity","Courage","Care","Craft","Calm"], "Five things I coach"))
        self.assertFalse(L.acronym(["Sales","Delivery","Finance","You"], "The four owners of one account"))

    def test_small_counts_fill_the_slide(self):
        cols, cell = L.dot_grid(17, 936, 700, 118)
        self.assertGreater(cell, 100)
        self.assertLessEqual(cols*cell, 936)
        cols, cell = L.dot_grid(400, 936, 700, 118)
        self.assertGreater(cell, 20)
        self.assertLessEqual(-(-400//cols)*cell, 700)
        fills = L.part_fills((230,230,230), (10,10,10), (0,120,80), 3)
        self.assertEqual(len(set(fills)), 3)   # two groups never share a colour

    def test_every_look_draws_a_photo_free_deck_with_a_rupee(self):
        self.content["lines_slides"][3]["rows"][0]["value"] = "₹14,00,000"
        for style in D.STYLES:
            with self.subTest(style=style):
                images = C.render_carousel_slides(dict(self.content,deck_style=style),
                                                  {"name":"Alex Morgan","brand_kit":{"font":"Instrument Sans"}})
                self.assertEqual(len(images),8)

    def test_no_slide_drops_a_word_or_runs_off_the_page(self):
        """Rows past their line limit used to lose their last words ("One named relationship manager per")."""
        from PIL import ImageDraw
        rows = [dict(kind="cover",text="A review",sub="")] + [
            dict(kind="steps",title="How we rebuilt the quarterly client review",items=[
                dict(text="Assign one relationship manager to every client",note="Before the Friday management review, never after")]*3),
            dict(kind="chips",title="Where the name goes",items=["In the handover note when somebody goes on extended leave"]*4),
            dict(kind="compare",title="Two quarters apart",left=dict(head="Before the big change",items=["Conversations happened only during escalations"]*3),
                 right=dict(head="After the big change",items=["One named relationship manager per account"]*3)),
            dict(kind="check",title="Check your list",items=["When exactly is the next scheduled conversation with them?"]*5),
            dict(kind="ledger",title="What the silence cost",rows=[dict(label="Scheduled conversations we missed since the review",value=v)
                                                                    for v in ("₹14,00,000","₹200","6")]),
            dict(kind="bars",title="Why clients left",bars=[dict(label="Unanswered questions about responsibility documentation",value=v) for v in ("9","4")]),
            dict(kind="dots",number="17 exits",label="Every client who left",parts=[dict(label="price increased without any warning",n=n) for n in (9,4,4)]),
            dict(kind="end",text="Which one?")]
        want = ["Assign one relationship manager to every client","Before the Friday management review, never after",
                "In the handover note when somebody goes on extended leave","Conversations happened only during escalations",
                "One named relationship manager per account","When exactly is the next scheduled conversation with them?",
                "Scheduled conversations we missed since the review","Unanswered questions about responsibility documentation",
                "4 price increased without any warning"]
        original = ImageDraw.ImageDraw.text
        for style in ("lines","report"):
            drawn = []
            def text(canvas, xy, value, *args, **kw):
                font = kw.get("font") or (args[1] if len(args)>1 else None)
                drawn.append((str(value), canvas.textbbox(xy, str(value), font=font)[2]))
                return original(canvas, xy, value, *args, **kw)
            with self.subTest(style=style), patch.object(ImageDraw.ImageDraw,"text",text):
                C.render_carousel_slides(dict(L.to_content({"slides":rows}),deck_style=style),{"name":"Alex Morgan"})
                together = " ".join(value for value,_ in drawn)
                for line in want:
                    self.assertIn(line, together)
                self.assertLessEqual(max(right for _,right in drawn), L.W)
