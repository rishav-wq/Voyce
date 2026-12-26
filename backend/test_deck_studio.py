"""Local fixtures for layout changes. No model, upload or network calls."""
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
        with patch.dict(D.R._DRAW,{"ledger":unittest.mock.Mock(return_value=Image.new("RGB",(1080,1350))),
                                   "figure":unittest.mock.Mock(return_value=Image.new("RGB",(1080,1350)))}):
            images=C.render_carousel_slides(self.content,{})
            self.assertEqual(len(images),8)
            self.assertEqual(len(D.R._DRAW["ledger"].call_args.args[0]["rows"]),5)
            D.R._DRAW["figure"].assert_called_once()

    def test_dot_marks_and_legend(self):
        for n in (12, 400):
            page=D.Page("route",D.palette("route",{}, {}, False,False),"","Test",None,2,8)
            with patch.object(page,"dot",wraps=page.dot) as draw:
                page.dots(dict(number=str(n),label="Audit",parts=[
                    dict(label="Passed",n=n-5),dict(label="Review",n=3),dict(label="Pending",n=2)]))
                self.assertEqual(draw.call_count, n)
