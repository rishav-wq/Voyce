"""Regression checks for pasted data. No external services."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import io
import unittest
from PIL import Image

import infographics as I


EXAMPLES = {
    "storyboard": "Title: A stalled referral\nBefore: The brief named no owner.\nAction: We sent a message asking who would call.\nAfter: The partner confirmed a call date.",
    "decision": "Title: Does the quote include a delivery date?\nYes: Compare the date with the project schedule.\nNo: Ask the supplier for a date before scoring delivery.",
    "iceberg": "Title: The work behind a workshop\nVisible: A one-hour session with the team\nHidden: Interviewing participants, testing exercises and revising the brief",
    "cycle": "Title: A weekly product feedback loop\nCycle | Action\nListen | Collect one friction point\nPrioritise | Pick a change to test\nTry | Release it to a small group\nReview | Ask what still gets in the way",
    "lesson": "Title: Make the handoff specific\nRule | Name the person responsible and the next action.\nExample | Maya will send the revised quote by Tuesday at noon.\nCheck | Could someone tell who goes next without opening the email thread?",
    "interval": "Title: Delivery time in days\nRoute | Low | Median | High\nNorth | 2 | 4 | 7\nEast | 3 | 5 | 9\nSouth | 1 | 2 | 5\nWest | 4 | 6 | 8",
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

    def test_a_group_that_splits_is_recognised_by_its_sums(self):
        self.assertEqual(I.recommend("Title: Last quarter\nEnquiries | 60\nClients | 9\nTalking | 14\nQuiet | 37")[0], "sankey")
        self.assertIsNone(I.recommend("Title: Deals by team\nNorth | 12\nSouth | 9\nWest | 15"))
        self.assertIsNone(I.recommend("Title: Who leads what\nPriya | Sales\nRavi | Finance\nAsha | Delivery"))

    def test_heatmap_highlights(self):
        for values,caption in [
                ("Mon | 0 | 0\nTue | 0 | 0","All values equal 0"),
                ("Mon | 4 | 9\nTue | 9 | 0","Highest: 9, in 2 places"),
                ("Mon | 4 | 9\nTue | 3 | 0","Highest: 9 · B, Mon")]:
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

    def test_range_order_and_labels(self):
        data = EXAMPLES["interval"]
        for changed in (data.replace("2 | 4 | 7", "2 | 8 | 7"),
                        data.replace("2 | 4 | 7", "3 | 2 | 7"),
                        data.replace("East", "North"), data.replace("Median", "Average"),
                        data.replace("2 | 4 | 7", "2 | NaN | 7")):
            with self.subTest(data=changed), self.assertRaises(ValueError):
                I.parse(changed, "interval")

    def test_equal_and_decimal_range_values(self):
        for value in ("0", "0.25", "1.10"):
            data = "Title: Hours\nTeam | Low | Median | High\n" + "\n".join(
                f"{label} | {value} | {value} | {value}" for label in "ABCDE")
            _, head, rows = I.parse(data, "interval")
            card = I.Graphic({}, "interval")
            card.interval(head, rows)
            self.assertGreaterEqual(card.alt.count(value), 15)

    def test_cycle_requires_an_explicit_loop_and_four_different_stages(self):
        raw = EXAMPLES["cycle"]
        self.assertEqual(I.recommend(EXAMPLES["swimlane"])[0], "swimlane")
        for bad in (raw.replace("Review |", "Listen |"), raw.rsplit("\n", 1)[0],
                    raw.replace("Cycle | Action\n", ""), raw + "\nRepeat | Start again"):
            with self.subTest(data=bad), self.assertRaises(ValueError):
                I.parse(bad, "cycle")

    def test_lesson_does_not_invent_or_reorder_text(self):
        raw = EXAMPLES["lesson"]
        for bad in (raw.replace("Example |", "Rule |"), raw.rsplit("\n", 1)[0]):
            with self.assertRaises(ValueError):
                I.parse(bad, "lesson")
        _, head, rows = I.parse(raw, "lesson")
        card = I.Graphic({}, "lesson")
        card.lesson(head, rows)
        self.assertEqual([s for s in card.alt if s in raw], [r[1] for r in rows])

    def test_illustrations_require_complete_ordered_roles(self):
        for kind, old, new in (("storyboard", "After:", "Before:"),
                               ("decision", "?", "."),
                               ("decision", "Yes:", "Maybe:"),
                               ("iceberg", "Hidden:", "Why:")):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                I.parse(EXAMPLES[kind].replace(old, new), kind)
        self.assertIsNone(I.recommend("Title: Results\nBefore: 10\nAfter: 20"))
        self.assertIsNone(I.recommend("Title: Did it help?\nYes: 72%\nNo: 28%"))
        with self.assertRaises(ValueError):
            I.render(EXAMPLES["iceberg"].replace("Interviewing", "W"*300), "iceberg", "", {})

    def test_illustrations_keep_all_text_and_respect_rotation(self):
        import teaching_cards as T
        for kind in ("storyboard", "decision", "iceberg"):
            heading, _, items = I.parse(EXAMPLES[kind], kind)
            for color in ("#131922", "#FFFFFF"):
                with self.subTest(kind=kind, bg=color):
                    args = ({"bg":color, "accent":"#E1AD27"}, "explainer", heading, items, "Test", "", None)
                    page = T.render(*args,scene_only=True)
                    self.assertEqual(page.info["guide_layout"],kind)
                    for line in items:
                        self.assertIn(line,page.info["guide_alt"])
                    alternative = T.render(*args, avoid=(kind,))
                    self.assertNotEqual(alternative.info["guide_layout"],kind)

    def test_advisor_matches_one_scene_only(self):
        from unittest.mock import Mock
        import visual_advisor
        import narrative_scenes as scenes
        judge = Mock()
        for kind in ("storyboard","decision","iceberg"):
            raw = EXAMPLES[kind]
            pick = visual_advisor.suggest(raw, {}, False, judge)
            self.assertEqual(pick["variant"],kind)
            self.assertEqual(pick["evidence"],raw.splitlines()[1:])
            self.assertIsNone(scenes.from_post(raw+"\n"+raw.splitlines()[-1]))
        judge.assert_not_called()
        self.assertIsNone(scenes.from_post(EXAMPLES["storyboard"]+"\nVisible: a\nHidden: b"))

    def test_planner_keeps_long_author_label_and_fallbacks(self):
        from unittest.mock import patch
        import carousel as C
        import editorial as E
        raw = EXAMPLES["storyboard"]
        with patch.object(C, "generate_json", return_value={"format":"note_card","post_shape":"mechanism"}):
            content = C.generate_ai_image_post(raw, company={}, has_photos=False)
        self.assertEqual(content["ex_labels"],raw.splitlines()[1:])
        with patch.object(E,"AUTO_ROUTE_V2",True), patch.object(C,"_explainer_image") as ai:
            page, kind = E.render(content, {"name":"Test"})
            self.assertEqual((kind,page.info["guide_layout"]), ("list","storyboard"))
            ai.assert_not_called()

    def test_story_objects_require_one_clear_subject(self):
        import narrative_scenes as scenes
        examples = {
            "parcel": "shipping box", "barcode": "parcel barcode", "truck": "delivery van",
            "code": "application code", "database": "SQL query", "dashboard": "dashboard",
            "cart": "shopping cart", "price_tag": "price tag", "receipt": "store receipt",
            "plan": "floor plan", "roof": "roofing", "keys": "house keys",
        }
        for key, phrase in examples.items():
            self.assertEqual(scenes.motif_for(phrase), key, phrase)
        for phrase in ("discount code", "keys to growth", "through the roof", "golf cart",
                       "truck and parcel", "receipt of a complaint"):
            self.assertIsNone(scenes.motif_for(phrase), phrase)

    def test_story_aliases_preserve_author_labels(self):
        import narrative_scenes as scenes
        from unittest.mock import Mock, patch
        for labels in (("Problem","Action","Result"), ("Challenge","Change","Outcome")):
            rows = [f"{label}: {body}" for label, body in zip(labels, (
                "The parcel went missing.", "We scanned the barcode.", "It was on the truck."))]
            raw = "\n".join(["Title: A late pickup", *rows])
            self.assertEqual(scenes.from_post(raw), ("storyboard","A late pickup",rows))
            self.assertEqual(I.recommend(raw)[0], "storyboard")
            self.assertIsNone(scenes.from_post(raw + "\nAfter: Another result"))
            self.assertIsNone(scenes.from_post(raw.rsplit("\n", 1)[0]))
            p = Mock()
            p.im.info = {}
            with patch.object(scenes, "story_layout", return_value="rows"), patch.object(scenes, "_panel"):
                scenes.draw(p, "storyboard", rows)
            self.assertEqual([c.args[0] for c in p.text.call_args_list[::2]], [s.upper() for s in labels])
            self.assertIn(raw, I.render(raw, "storyboard", "", {"name": "Test"})[2])
        self.assertIsNone(scenes.from_post("Title: Count\nProblem: 1\nAction: 2\nResult: 3"))

    def test_story_composition_and_overflow(self):
        import narrative_scenes as scenes
        import teaching_cards as cards
        from unittest.mock import patch
        from PIL import ImageChops

        def render(rows):
            look = I.E._looks({"brand_color": "#164871"})
            page = cards.render(dict(look["light"], font=look["font"]), "explainer",
                                "At the depot", rows, "Test", "", None, scene_only=True)
            self.assertEqual(page.info["guide_layout"], "storyboard")
            for row in rows:
                self.assertIn(row, page.info["guide_alt"])
            return page

        rows = ["Before: A parcel arrived.", "Action: We scanned the barcode.", "After: The truck left."]
        self.assertEqual(render(rows).info["story_layout"], "columns")
        result = rows[:2] + ["Result: The truck left."]
        self.assertEqual(render(result).info["story_layout"], "outcome")
        neutral = rows[:2] + ["Result: The discount code worked."]
        self.assertEqual(render(neutral).info["story_layout"], "rows")
        # Force a failure after drawing has begun. No previous marks may remain.
        for sample in (rows, result):
            with patch.object(cards.Guide, "centered", side_effect=OverflowError):
                retry = render(sample)
            with patch.object(scenes, "story_layout", return_value="rows"):
                reference = render(sample)
            self.assertEqual(retry.info["story_layout"], "rows")
            self.assertIsNone(ImageChops.difference(retry, reference).getbbox())

    def test_story_scenery_is_specific_to_related_subjects(self):
        import story_art
        import teaching_cards as cards
        from PIL import ImageChops
        for color in ("#121212", "#FFFFFF"):
            page = cards.Guide({"bg":color, "accent":"#2968AD"}, True)
            for motifs in (("truck","roof","parcel"), ("keys",)*3, (None,"truck","barcode")):
                self.assertFalse(story_art.panorama(page, motifs))
            for motifs in (("barcode","truck","parcel"), ("plan","keys","roof"),
                           ("dashboard","database","code"), ("price_tag","receipt","cart")):
                page = cards.Guide({"bg":color, "accent":"#2968AD"}, True)
                before = page.im.copy()
                self.assertTrue(story_art.panorama(page, motifs))
                self.assertEqual(ImageChops.difference(before, page.im).getbbox(), (80,408,1000,728))

    def test_scene_fit_requires_three_specific_objects_in_one_setting(self):
        import narrative_scenes as scenes
        import story_art
        cases = [
            (["code review", "database index", "dashboard"], "software", 3),
            (["receipt", "shopping cart", "price tag"], "retail", 3),
            (["truck", "dashboard", "database"], None, 2),
            (["cart", "cart", "receipt"], None, 2),
            (["discount code", "database", "car dashboard"], None, 1),
            (["golf cart", "receipt of payment", "keys to growth"], None, 0),
            (["cart and receipt", "shelf tag", "store receipt"], None, 2),
        ]
        for phrases, family, score in cases:
            motifs = [scenes.motif_for(line) for line in phrases]
            self.assertEqual(story_art.scene_fit(motifs), (family, score), phrases)

    def test_connected_scene_rotation_and_text_fit(self):
        import teaching_cards as cards
        rows = ["Problem: A code review flagged a repeated lookup.",
                "Action: We added a database index.",
                "Result: The dashboard showed a shorter search time."]
        for bg in ("#121212", "#FFFFFF"):
            args = ({"bg":bg, "accent":"#2968AD"}, "explainer", "A slower search", rows, "Test", "", None)
            page = cards.render(*args, scene_only=True)
            self.assertEqual(page.info["guide_design"], "storyboard:scene")
            alternative = cards.render(*args, scene_only=True, avoid=("storyboard:scene",))
            self.assertEqual(alternative.info["guide_design"], "storyboard:outcome")
            self.assertEqual(page.info["guide_alt"], alternative.info["guide_alt"])
            for line in rows:
                self.assertIn(line, page.info["guide_alt"])

    def test_manual_scene_designs_and_invalid_choices(self):
        import narrative_scenes as scenes
        for kind, designs in scenes.DESIGNS.items():
            raw = EXAMPLES[kind] if kind != "storyboard" else (
                "Title: Two prices at checkout\nBefore: The cart showed the old price.\n"
                "Action: We checked the price tag.\nAfter: The receipt matched the shelf price.")
            exports = set()
            for design in designs:
                png, _, alt = I.render(raw, kind, "", {}, scene_design=design)
                self.assertIn(raw, alt)
                self.assertEqual(Image.open(io.BytesIO(png)).size, (1080,1350))
                exports.add(png)
            self.assertEqual(len(exports), len(designs))
        with self.assertRaisesRegex(ValueError, "three distinct objects"):
            I.render(EXAMPLES["storyboard"], "storyboard", "", {}, "scene")
        with self.assertRaisesRegex(ValueError, "selected illustration"):
            I.render(EXAMPLES["iceberg"], "iceberg", "", {}, "stacked")

    def test_auto_examples(self):
        for layout,raw in EXAMPLES.items():
            with self.subTest(layout=layout):
                choice,reason = I.recommend(raw)
                self.assertEqual(choice,layout)
                self.assertTrue(reason)

    def test_auto_leaves_ordinary_tables_to_the_chart_reader(self):
        """27 Dec 2026 audit: all ten plain tables tried on Write were refused with an error."""
        for raw in ("Jan: 10\nFeb: 20", "Team | Deals\nNorth | 12\nSouth | 9",
                    "Title: Deals by team\nTeam | Deals\nNorth | 12\nSouth | 9",
                    "Title: Results\nA | 10\nB | 5\nC | 5",
                    "Title: Results\nGroup | East | West\nA | 1 | 2\nB | 2 | 4\nC | 1 | 7",
                    "Title: Fees\nYear | Fee\n2024 | \u20b91.2 lakh\n2025 | \u20b91.5 lakh",
                    "Title: Results\nTeam | Q1\nNorth | 4\nSouth"):
            with self.subTest(raw=raw):
                self.assertIsNone(I.recommend(raw))

    def test_auto_says_when_the_sums_are_wrong(self):
        for data in ("Total | 20\nA | 1\nB | 3",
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
