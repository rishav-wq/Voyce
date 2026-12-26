"""Regression checks for pasted data. No external services."""
import io
import unittest
from PIL import Image

import infographics as I


EXAMPLES = {
    "swimlane": "Title: After the demo, who moves next?\nPartner | Share the buyer’s goal\nSeller | Draft the next step\nBuyer | Confirm the owner\nSeller | Send the recap",
    "heatmap": "Title: Checkout wait in minutes\nTime | Mon | Tue | Wed | Thu | Fri\n10 am | 3 | 5 | 4 | 6 | 7\nNoon | 7 | 8 | 9 | 8 | 10\n3 pm | 4 | 7 | 8 | 11 | 16\n6 pm | 6 | 6 | 8 | 9 | 12",
    "waterfall": "Title: How a 40-hour brief became 52 hours\nPlan | 40\nNew scope | +16\nQA savings | -8\nReview | +4\nFinal | 52",
    "sankey": "Title: Where learners stood at week six\nEnrolled | 60\nCompleted | 42\nIn progress | 12\nWithdrew | 6",
    "scatter": "Title: Which store deserves a closer look?\nStore | Orders per day | Returns per 100 orders\nA | 12 | 4\nB | 21 | 2\nC | 31 | 8\nD | 41 | 4\nE | 48 | 10\nF | 53 | 5\nG | 62 | 3\nH | 69 | 6",
    "multiples": "Title: First response time in minutes\nChannel | Jan | Feb | Mar | Apr | May | Jun\nEmail | 6 | 7 | 7 | 5 | 4 | 3\nChat | 2 | 3 | 2 | 2 | 3 | 2\nPhone | 3 | 3 | 4 | 5 | 7 | 8\nSocial | 8 | 6 | 5 | 5 | 4 | 4"
}


class Infographics(unittest.TestCase):
    def test_export(self):
        for layout,data in EXAMPLES.items():
            with self.subTest(layout=layout):
                png,title,alt = I.render(data,layout,"Sample only",{"brand_color":"#1d7068"})
                self.assertEqual(Image.open(io.BytesIO(png)).size,(1080,1350))
                self.assertIn(title,alt)
                self.assertIn(data,alt)
                self.assertIn("Sample only",alt)

    def test_multiples_brand_endpoints(self):
        from unittest.mock import patch
        seen = []
        draw = I.Graphic.text
        def record(card, value, *args, **kwargs):
            seen.append(value)
            return draw(card, value, *args, **kwargs)
        with patch.object(I.Graphic, "text", record):
            I.render(EXAMPLES["multiples"], "multiples", "Sample", {"brand_kit":{"font":"Poppins"}})
        self.assertIn("6 to 3", seen)
        self.assertIn("3 to 8", seen)

    def test_reconcile(self):
        for key,old,new in (("waterfall","52","50"),("waterfall","+16","16"),
                            ("waterfall","-8","-80"),("sankey","42","41"),("sankey","42","42.0")):
            with self.assertRaises(ValueError):
                I.parse(EXAMPLES[key].replace(old,new),key)

    def test_preserve_decimals(self):
        result = I.parse("Title: Cost\nStart | 0.10\nA | +0.20\nB | -0.01\nEnd | 0.29","waterfall")
        self.assertEqual(str(result[2][-1][1]),"0.29")

    def test_missing_or_ambiguous(self):
        for key,old,new in (("heatmap","| 5 |","|  |"),("heatmap","Mon","Tue"),
                            ("multiples","Chat","Phone"),("scatter","31","NaN"),
                            ("swimlane","Send the recap","")):
            with self.assertRaises(ValueError):
                I.parse(EXAMPLES[key].replace(old,new),key)

    def test_reject_collisions(self):
        with self.assertRaises(ValueError):
            I.render(EXAMPLES["scatter"].replace('21 | 2','12 | 4'),"scatter","",{})

    def test_zero_is_valid(self):
        I.render("Title: Counts\nDay | Mon | Tue\nAM | 0 | 0\nPM | 0 | 0","heatmap","",{})

    def test_sankey_uneven_outcomes(self):
        for counts in [(94,2,2,2),(2,2,2,94),(1,1,1),(55,45)]:
            with self.subTest(counts=counts):
                rows = [["Enrolled",I.Decimal(sum(counts))]] + [
                    [str(i),I.Decimal(v)] for i,v in enumerate(counts)]
                card = I.Graphic({},"sankey")
                card.sankey([],rows)
                self.assertIn("Enrolled",card.alt)
                self.assertIn("33.3%" if len(counts)==3 else f"{counts[0]}%",card.alt)
                self.assertTrue(any(card.image.getpixel((x,y))==card.hot
                                    for x in range(100,250) for y in range(420,580)))

    def test_swimlane_repeat_owner_and_return(self):
        card = I.Graphic({},"swimlane")
        card.swimlane(["A","B"],[("A","Start"),("A","Check"),("B","Sign"),
                                  ("B","Send"),("A","Archive")])
        self.assertEqual([v for v in card.alt if v.isdigit()],["01","02","03","04","05"])

    def test_scatter_shared_high(self):
        _,head,rows = I.parse("Title: Counts\nSite | Orders | Returns\nA | 0 | 8\nB | 10 | 8\nC | 5 | 0","scatter")
        card = I.Graphic({},"scatter")
        card.scatter(head,rows)
        self.assertIn("A · 8",card.alt)
        self.assertIn("B · 8",card.alt)
        self.assertIn("C",card.alt)
        self.assertEqual(card.image.getpixel((284,500)),card.bg)

    def test_nearby_highs_without_halo(self):
        I.render("Title: Counts\nSite | Orders | Returns\nA | 0 | 8\nB | 0.8 | 8\nC | 10 | 0",
                 "scatter","",{})

    def draw_data(self,layout,data):
        _,head,rows = I.parse("Title: Test\n"+data,layout)
        card = I.Graphic({"brand_color":"#eecc33"},layout)
        getattr(card,layout)(head,rows)
        return card

    def test_heatmap_highlights(self):
        for values,caption in [
                ("Mon | 0 | 0\nTue | 0 | 0","All values equal 0"),
                ("Mon | 4 | 9\nTue | 9 | 0","Peak of 9 across 2 cells"),
                ("Mon | 4 | 9\nTue | 3 | 0","Peak of 9 · Mon / B")]:
            card = self.draw_data("heatmap","Day | A | B\n"+values)
            self.assertIn(caption,card.alt)

    def test_waterfall_summary(self):
        for start,gain,loss,end,summary,rate in [
                ("0","10","8","2","Net change +2",None),
                ("0.25","0.12","0.30","0.07","Net change -0.18","-72% vs start"),
                ("10","2","2","10","No net change",None),
                ("40","16","4","52","Net change +12","+30% vs start")]:
            card = self.draw_data("waterfall",f"Base | {start}\nA | +{gain}\nB | -{loss}\nEnd | {end}")
            self.assertIn(summary,card.alt)
            self.assertEqual([s for s in card.alt if "%" in s],[rate] if rate else [])

    def test_multiples_ties_and_flat(self):
        header = "Team | Jan | Feb | Mar\n"
        card = self.draw_data("multiples",header+"A | 2 | 6 | 0\nB | 2 | 4 | 4\nC | 5 | 1 | 5")
        for i,background in enumerate([card.accent,card.accent,I.WHITE]):
            self.assertEqual(card.image.getpixel((90,470+270*i)),background)
        self.assertIn("-2",card.alt)
        self.assertIn("+2",card.alt)
        flat = self.draw_data("multiples",header+"A | 0 | 0 | 0\nB | 0 | 0 | 0")
        self.assertIn("All values are zero",flat.alt)
        self.assertEqual(flat.image.getpixel((90,470)),I.WHITE)

    def test_auto_examples(self):
        for layout,raw in EXAMPLES.items():
            with self.subTest(layout=layout):
                choice,reason = I.recommend(raw)
                self.assertEqual(choice,layout)
                self.assertTrue(reason)

    def test_auto_declines_ambiguous_tables(self):
        self.assertIsNone(I.recommend("Jan: 10\nFeb: 20"))
        for data in ("A | 10\nB | 5\nC | 5",
                     "Group | East | West\nA | 1 | 2\nB | 2 | 4\nC | 1 | 7",
                     "Total | 20\nA | 1\nB | 3",
                     "Plan | 30\nWork | +5\nQA | -3\nFinal | 90"):
            with self.assertRaises(ValueError):
                I.recommend("Title: Results\n"+data)

    def test_auto_periods(self):
        for labels in (["Nov","Dec","Jan"],["Q1","Q2","Q3"],["2020","2022","2024"]):
            self.assertTrue(I.period_order(labels))
        for labels in (["Jan","Mar","Apr"],["Q1","Q3","Q2"],["2025","2024","2023"]):
            self.assertFalse(I.period_order(labels))

    def test_auto_reports(self):
        scores = "Metric | Now | Before\nA | 1 | 2\nB | 3 | 4\nC | 4 | 5\nD | 3 | 6"
        self.assertEqual(I.recommend("Title: Performance\n"+scores)[0],"radar")
        self.assertEqual(I.recommend("Title: Performance\nDone: 7\nOpen: 1\n"+scores)[0],"report")

    def test_auto_tied_and_flat_values(self):
        for table,phrase in [
                ("Total | 10\nA | 5\nB | 5","5 of 10 each"),
                ("Store | X | Y\nA | 1 | 8\nB | 2 | 8\nC | 3 | 8","constant at 8"),
                ("Team | Jan | Feb | Mar\nNorth | 1 | 3 | 1\nEast | 4 | 2 | 4","starting value")]:
            self.assertIn(phrase,I.recommend("Title: Summary\n"+table)[1])
