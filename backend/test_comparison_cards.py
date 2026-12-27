"""Offline checks for comparison cards. Never call a model or use customer data."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import base64
import io
import unittest
from unittest.mock import patch
from PIL import Image

import comparison_cards as cc


class Comparisons(unittest.TestCase):
    profile = {"name":"Example author", "brand_color":"#193859"}
    pair = dict(left="An introduction", right="A next step", title="Where does the handoff end?",
                a="Meet my colleague.", b="Can you send two times for a call?")
    data = dict(title="Days to close",left="April", right="May",
                data="Sign | 9 | 5\nReview | 6 | 4\nDemo | 3 | 2")

    def test_all_text_pairs(self):
        for style in ("pair_editorial", "pair_bridge", "pair_edit"):
            image,alt = cc.render(style,self.pair,self.profile)
            self.assertEqual(image.size,(1080,1350))
            self.assertIn(self.pair["b"],alt)

    def test_close_slope_values_share_a_visible_range(self):
        fields = dict(self.data, data="East | 102 | 105\nCentral | 100 | 100\nWest | 99 | 108")
        image, alt = cc.render("pair_slope", fields, self.profile)
        self.assertEqual(image.size, (1080,1350))
        self.assertIn("Scale 99 to 108", alt)
        self.assertIn("West: April 99, May 108", alt)
        self.assertIn("Central: April 100, May 100", alt)

    def test_zero_baseline_and_decimal_changes(self):
        from decimal import Decimal
        self.assertEqual(cc.Card._change(Decimal("0.00"), Decimal("0")), "0")
        self.assertEqual(cc.Card._change(Decimal("1.25"), Decimal("3.50")), "+2.25")
        zero = dict(self.data, data="A | 0 | 0\nB | 0 | 0\nC | 0 | 0")
        self.assertIn("April 0, May 0", cc.render("pair_data", zero, self.profile)[1])
        with self.assertRaises(cc.CopyError):
            cc.render("pair_slope", zero, self.profile)

    def test_revision_does_not_repeat_labels_in_alt(self):
        fields = dict(self.pair, left="Draft", right="Revision", source="Workshop example")
        _, alt = cc.render("pair_edit", fields, self.profile)
        self.assertEqual(alt.count("Draft"), 1)
        self.assertEqual(alt.count("Revision"), 1)
        self.assertIn("Workshop example", alt)
        self.assertNotIn("?.", alt)

    def test_matrix_alt_keeps_criteria_with_their_answers(self):
        fields = dict(self.pair, left="Plan A", right="Plan B",
                      rows=[["Owner","Ada","Sam"],["Place","Paris","Rome"],["Time","AM","PM"]])
        _, alt = cc.render("pair_matrix", fields, self.profile)
        self.assertIn("Owner: Plan A Ada, Plan B Sam", alt)

    def test_brand_contrast(self):
        for color in ("#101c50","#ebde90","#e91276","#16aa9d","#322b36"):
            for dark in (True,False):
                card = cc.Card(dict(self.profile,brand_color=color),dark)
                self.assertGreaterEqual(cc.E._ratio(card.ink,card.bg),4.5)
                self.assertGreaterEqual(cc.E._ratio(card.accent,card.bg),4.5)

    def test_matrix(self):
        fields=dict(self.pair,rows=[["Focus","Name","Task"],["Timing","Later","Today"],["Owner","Unclear","Host"]])
        self.assertIn("Unclear",cc.render("pair_matrix",fields,self.profile)[1])
        fields["rows"].pop()
        with self.assertRaises(cc.CopyError):
            cc.render("pair_matrix",fields,self.profile)

    def test_no_silent_truncation(self):
        with self.assertRaises(cc.CopyError):
            cc.render("pair_editorial",dict(self.pair,a="W"*128),self.profile)

    def test_both_charts(self):
        for style in ("pair_data","pair_slope"):
            _,alt=cc.render(style,self.data,self.profile)
            self.assertIn("Sign: April 9, May 5",alt)

    def test_reject_overlapping_slope_but_allow_bars(self):
        fields=dict(self.data,data="A | 9 | 5\nB | 9 | 4\nC | 3 | 2")
        with self.assertRaises(cc.CopyError):
            cc.render("pair_slope",fields,self.profile)
        cc.render("pair_data",fields,self.profile)

    def test_invalid_numbers(self):
        for v in ("NaN","-2","4%","", "9e9","1,000"):
            with self.assertRaises(cc.CopyError):
                cc.numbers(self.data["data"].replace("9",v))

    def test_edit_requires_exact_lines(self):
        with patch.object(cc.C,"generate_json",return_value=self.pair):
            with self.assertRaises(cc.CopyError):
                cc.from_post(self.pair["a"],"pair_edit")
            self.assertEqual(cc.from_post(self.pair["a"]+" "+self.pair["b"],"pair_edit"),self.pair)

    def test_no_new_figures(self):
        with patch.object(cc.C,"generate_json",return_value=dict(self.pair,a="Revenue rose 30%")):
            with self.assertRaises(cc.CopyError):
                cc.from_post("Revenue rose 130%", "pair_editorial")

    def test_photo_inputs(self):
        images=[]
        for color in ("red","blue"):
            buf=io.BytesIO()
            Image.new("RGB",(640,360),color).save(buf,"PNG")
            images.append(base64.b64encode(buf.getvalue()).decode())
        cc.render("pair_photo",dict(self.pair,images=images),self.profile)
        for invalid in ([],images[:1],[images[0]]*2,["bad",images[1]]):
            with self.assertRaises(cc.CopyError):
                cc.render("pair_photo",dict(self.pair,images=invalid),self.profile)

    def test_rupee_in_a_font_without_one(self):
        """Instrument Sans has no ₹ and drew an empty box; the field moves to a font that has it."""
        profile = dict(self.profile, brand_kit={"font":"Instrument Sans"})
        fields = dict(self.pair, b="Can you decide on the ₹2,50,000 advance by Friday?")
        self.assertIn("₹2,50,000", cc.render("pair_edit", fields, profile)[1])
        with self.assertRaises(cc.CopyError):
            cc.render("pair_edit", dict(self.pair, b="क्या आप शुक्रवार तक तय कर सकते हैं?"), profile)

    def test_no_format_name_printed_as_a_source(self):
        card = cc.Card(self.profile, False)
        self.assertEqual(card.foot(""), "")
        self.assertEqual(card.foot("", "Leadership coach | Speaker"), "Leadership coach")
