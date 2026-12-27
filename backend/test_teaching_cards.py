import offline_tests  # noqa: F401  (first: no live database, no network)
import io
import unittest
from unittest.mock import patch

from PIL import Image
import carousel as C
import editorial as E
import teaching_cards as T


class TeachingCards(unittest.TestCase):
    company = {"name": "Example"}
    sketch = dict(format="explainer", ex_title="Why handoffs stall", ex_scene="An inbox",
                  ex_labels=["No owner", "No reply date"])

    def test_labeled_list_preserves_detail_and_respects_layout_rotation(self):
        items = ["Replay: Choose a real call.", "Listen: Find the turning point.",
                 "Practice: Try a different question."]
        def render(values, avoid=()):
            return T.render({}, "list", "Coaching", values, "Alex", "", None, avoid=avoid)
        img = render(items)
        self.assertEqual(img.info["guide_layout"], "labeled_rows")
        for value in items:
            self.assertIn(value, img.info["guide_alt"])
        self.assertEqual(render(items, ("labeled_rows",)).info["guide_layout"], "list")
        self.assertEqual(render(items[:2]+["Visit https://example.com"]).info["guide_layout"], "list")

    def test_quote_keeps_closing_phrase_and_all_words(self):
        import designs
        line = "Your best salesperson is often your worst sales coach."
        with patch.object(C, "CARD_FAMILY_EDITORIAL", True), patch.object(designs, "_write", wraps=designs._write) as draw:
            C.render_ai_image_png(dict(format="quote_card", forced=True, card_headline=line,
                                       card_emphasis="worst sales coach"), self.company, theme="light")
        parts = [call.args[1] for call in draw.call_args_list]
        self.assertEqual(" ".join(parts), line)
        self.assertEqual(parts[-1], "worst sales coach.")

    def test_framework_keeps_every_label(self):
        items = ["Part " + str(i) for i in range(1, 8)]
        drawn = []
        original = T.Guide.text

        def record(page, value, *args, **kwargs):
            result = original(page, value, *args, **kwargs)
            drawn.append(value)
            return result

        with patch.object(T.Guide, "text", record), patch.object(E, "EDITORIAL_JUDGE", False):
            img, kind = E.render(dict(fw_name="The plan", fw_parts=items), self.company, layout="list")
        self.assertEqual(kind, "list")
        self.assertEqual([s for s in drawn if s in items], items)
        self.assertIn("Part 7", img.info["guide_alt"])

    def test_sketch_failure_preserves_labels(self):
        with patch.object(C, "_explainer_image", side_effect=RuntimeError("offline")), self.assertLogs(level="ERROR"):
            meta = {}
            data = C.render_ai_image_png(dict(self.sketch, forced=True), self.company, meta=meta)
        self.assertEqual(meta["format"], "list_card")
        self.assertIn("No reply date", meta["alt"])
        self.assertEqual(Image.open(io.BytesIO(data)).size, (1080, 1350))
        with patch.object(C, "_explainer_image", return_value=None):
            img, kind = E.render(self.sketch, self.company, layout="explainer")
        self.assertEqual(kind, "list")
        self.assertIn("No owner", img.info["guide_alt"])

    def test_dark_cards(self):
        for kind in ("steps", "checklist", "list"):
            items = ["Confirm who owns the next call with the customer"] * 7
            img = T.render(dict(bg="#101010", ink="#161616", accent="#222222"), kind,
                           "Before the handoff", items, "Alex", "", None)
            self.assertEqual(img.size, (1080, 1350))
            self.assertEqual(img.info["guide_alt"].count("customer"), 7)

    def test_invalid_fields_decline(self):
        for items in (["one"], ["", "two"], ["one"]*8, ["one", "Q"*500]):
            self.assertIsNone(T.render({}, "list", "Plan", items, "Alex", "", None))

    def test_peer_maps(self):
        for n in range(3,7):
            parts = ["Fit", "Time", "Budget", "Risk", "Trust", "People"][:n]
            img = T.render({}, "framework", "Readiness", parts, "Alex", "", None, structure="peers")
            self.assertEqual(img.info["guide_layout"], "hub")
            self.assertIn(". ".join(parts), img.info["guide_alt"])

    def test_ambiguous_and_long_frameworks(self):
        for parts, structure in [(["One","Two","Three"], ""),
                                 (["One","Two","Three"], "other"),
                                 (["Value"]*7, "peers"),
                                 (["Technical implementation plan","Price","Scope"], "peers")]:
            img = T.render({}, "framework", "The plan", parts, "Alex", "", None, structure=structure)
            self.assertEqual(img.info["guide_layout"], "framework")
            self.assertIn(". ".join(parts), img.info["guide_alt"])

    @patch.object(E, "EDITORIAL_JUDGE", False)
    @patch("deck_report.on", return_value=True)
    def test_structured_daily(self, _report):
        for structure, layout in (("steps","steps"), ("peers","hub")):
            img, kind = E.render(dict(fw_name="Scope", fw_parts=["Price","Timing","Team"],
                                      fw_structure=structure), self.company)
            self.assertEqual(kind,"list")
            self.assertEqual(img.info["guide_layout"], layout)

    def test_label_symbols(self):
        for labels, layout in [(["No owner", "No date"], "illustrated_labels"),
                               (["No owner", "No team"], "explainer"),
                               (["No owner", "Unknown"], "explainer"),
                               (["Meeting budget", "Owner"], "explainer")]:
            img = T.render({}, "explainer", "Review", labels, "Alex", "", None)
            self.assertEqual(img.info["guide_layout"], layout)
            self.assertIn(". ".join(labels),img.info["guide_alt"])

    def test_scene_subject_and_label_guards(self):
        cases = [
            ("Where referrals stall", ["Missing context", "Unclear owner", "No date"], "handoff"),
            ("The cost of delay", ["Lost time", "More meetings", "Budget pressure"], None),   # a bill needs amounts
            ("The cost of delay", ["Overtime: ₹40,000", "Rework: ₹15,000", "Penalty: ₹9,000"], "receipt"),
            ("Cut the cost of delay", ["Time", "Budget"], None),
            ("Handoff", ["Team", "Owner"], None),
            ("Handoff", ["Context", "Unrelated"], None),
            ("Soil moisture", ["Root channels", "Clay"], None),
            ("The cost of delay", ["Q"*300, "Time"], None),
        ]
        for heading, labels, expected in cases:
            with self.subTest(heading=heading):
                img = T.render({}, "explainer", heading, labels, "Alex", "", None, scene_only=True)
                self.assertEqual(img.info["guide_layout"] if img else None, expected)
                if img:
                    self.assertIn(". ".join(labels), img.info["guide_alt"])

    @patch.object(E, "AUTO_ROUTE_V2", True)
    @patch.object(E, "EDITORIAL_JUDGE", False)
    @patch.object(C, "_explainer_image")
    def test_daily_local_illustration_preserves_preferences(self, sketch):
        post = dict(self.sketch, format="note_card", post_shape="mechanism",
                    ex_title="Where referrals stall", ex_labels=["No date","No owner"],
                    key_line="Details matter")
        img, kind = E.render(post,self.company)
        self.assertEqual(kind,"list")
        self.assertEqual(img.info["guide_layout"],"handoff")
        for opts in ({"company":dict(self.company,card_prefer="words")},
                     {"company":self.company,"layout":"quote"}):
            _,kind = E.render(post,**opts)
            self.assertEqual(kind,"quote")
        sketch.assert_not_called()

    @patch.object(C, "_checked_image")
    def test_explicit_sketch_keeps_ai_review(self, checked):
        checked.return_value = Image.new("RGB",(1080,1350))
        meta = {}
        C.render_ai_image_png(dict(self.sketch, forced=True, ex_title="The cost of delay"),
                              self.company, meta=meta)
        self.assertEqual(meta["format"], "explainer")
        checked.assert_called_once()
        self.assertIn("wrong object", checked.call_args.args[1])
        self.assertEqual(checked.call_args.kwargs["ratio"],"3:2")
        prompt = checked.call_args.args[0]
        self.assertIn(self.sketch["ex_scene"], prompt)
        self.assertIn("only the number",prompt)
        self.assertIn("1. No owner",meta["alt"])

    def test_industry_scene_order_and_completeness(self):
        from industry_scenes import match
        for kind, heading, items in [
            ("soil", "How soil holds water", ["Surface litter", "Root channels", "Deep clay"]),
            ("stack", "Inside a web application", ["User interface", "API layer", "Database"]),
            ("house", "House construction", ["Roof structure", "Window frames", "Concrete foundation"]),
            ("checkout", "Mobile checkout", ["Cart summary", "Shipping fees", "Payment options"]),
            ("email", "Welcome email", ["Subject line", "Opening message", "Call to action"]),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(match(heading, items[::-1]), "")
                self.assertEqual(match(heading, items[:2]), "")
                self.assertEqual(match(heading, items + ["One more"]), "")
                self.assertEqual(match("A different topic", items), "")
                self.assertEqual(match(heading,[items[0]+" "+items[1],*items[1:]]), "")
                im = T.render({"bg":"#142b33","accent":"#dbff86","ink":"#ffffff"},
                              "explainer", heading, items, "Alex", "", None, scene_only=True)
                self.assertEqual(im.info["guide_layout"],kind)
                self.assertIn(". ".join(items), im.info["guide_alt"])
                self.assertEqual(im.size,(1080,1350))

    def test_industry_scene_overflow(self):
        labels = ["Subject line", "Opening message", "Call to action for prospective customers"]
        args = ({}, "explainer", "Welcome email", labels, "Alex", "", None)
        self.assertIsNone(T.render(*args,scene_only=True))
        result = T.render(*args)
        self.assertEqual(result.info["guide_layout"],"explainer")
        self.assertIn(labels[-1],result.info["guide_alt"])

    @patch.object(E,"AUTO_ROUTE_V2",True)
    @patch.object(C,"_explainer_image")
    def test_industry_daily_no_image_api(self, sketch):
        post = dict(format="note_card",post_shape="mechanism",ex_title="Inside a web app",
                    ex_labels=["Front end","API","Database"])
        im, kind = E.render(post,self.company)
        self.assertEqual((kind,im.info["guide_layout"]), ("list","stack"))
        sketch.assert_not_called()

    def test_business_scenes_and_alt_text(self):
        for kind, heading, items in [
            ("roadmap", "Product strategy", ["Now: fix setup", "Next: imports", "Later: integrations"]),
            ("funnel", "Sales funnel", ["Leads", "Qualified leads", "Proposals", "Negotiations", "Closed won"]),
            ("coaching", "One-on-one", ["How are you?", "What would help?"]),
            ("gap", "Delivery gap", ["Today: delays", "Barrier: unclear ownership", "Target: same-day decisions"]),
            ("cosell", "Co-selling roles", ["Seller: find buyers", "Partner: check fit", "Both: agree terms"]),
        ]:
            with self.subTest(kind=kind):
                im = T.render({}, "explainer", heading, items, "Alex", "", None, scene_only=True)
                self.assertEqual(im.info["guide_layout"],kind)
                self.assertEqual(im.size,(1080,1350))
                for item in items:
                    self.assertIn(item, im.info["guide_alt"])

    def test_business_scenes_reject_wrong_relationships(self):
        from business_scenes import match
        for heading,items in [
            ("Sales funnel", ["Leads", "Demos", "20 customers"]),
            ("Sales funnel", ["Leads went cold", "Demos", "Customers"]),
            ("Sales funnel", ["Qualified leads", "Leads", "Customers"]),
            ("Team roadmap", ["Today: A", "Later: B", "Next: C"]),
            ("Product strategy", ["Now: A", "Next: B", "Later: "]),
            ("Coaching", ["Who owns this?", "The team"]),
            ("Delivery gap", ["Today: A", "Decision: B", "Goal: C"]),
            ("Co-sell", ["Seller: A", "Buyer: B", "Both: C"]),
        ]:
            self.assertEqual(match(heading,items),"",items)

    @patch.object(E, "AUTO_ROUTE_V2", True)
    @patch.object(C, "_explainer_image")
    def test_daily_coaching_local(self, sketch):
        post = dict(format="note_card",post_shape="mechanism",ex_title="Our one-on-one",
                    ex_labels=["What went well?", "What felt difficult?", "What needs to change?"])
        im, kind = E.render(post,self.company)
        self.assertEqual((kind,im.info["guide_layout"]), ("list","coaching"))
        sketch.assert_not_called()

    def test_scripts_the_fonts_cannot_draw_are_refused(self):
        self.assertIsNone(T.render({}, "list", "ग्राहक जाने से पहले", ["पहला संकेत", "दूसरा संकेत"], "Alex", "", None))
