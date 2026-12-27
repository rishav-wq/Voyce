"""Opt-in art and same-draft redraws do not change the slide copy."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import base64
import io
import unittest
from unittest.mock import patch
from PIL import Image

import carousel as C
import deck_art
import deck_lines as L
import deck_studio as D


class ArtTests(unittest.TestCase):
    review = dict(clean=True, clarity=8, readability=8, originality=7, brand_fit=8)

    def setUp(self):
        buf = io.BytesIO()
        Image.new("RGB",(1280,720),(180,64,45)).save(buf,"PNG")
        self.raw=buf.getvalue()
        self.content=L.to_content({"slides":[dict(kind="cover",text="When does the review start?",sub="A short field guide."),
                                             dict(kind="end",text="Start with the open question.")]})

    def test_review_and_reuse(self):
        with patch.object(deck_art.llm,"quick_json",side_effect=[{"source":2,"scene":"A folder opening","cue":"A review checklist"},{"action_matches":True,"subject_matches":True,"relevance":9}]) as plan, \
             patch.object(deck_art.llm,"generate_image",return_value=self.raw) as image, \
             patch.object(deck_art.llm,"look_json",return_value=dict(self.review, description="A folder is being opened.")) as blind:
            self.content["cover_art"]=deck_art.create(self.content,{"knowledge":"private note"},["red"])
            self.assertNotIn("private note",plan.call_args.args[0])
            self.assertNotIn("A folder opening",plan.call_args.args[0])
            self.assertNotIn("review start",blind.call_args.args[0])
            self.assertNotIn("A folder opening",blind.call_args.args[0])
            self.assertEqual(Image.open(io.BytesIO(blind.call_args.args[1])).size,(360,203))
            self.assertIsNotNone(self.content["cover_art"])
            self.assertNotIn("private note",image.call_args.args[0])
            for style in D.STYLES:
                self.content["deck_style"]=style
                shown=C.render_carousel_slides(self.content,{})
                hidden=C.render_carousel_slides(dict(self.content,hide_art=True),{})
                self.assertEqual(shown[0].size,(1080,1350))
                self.assertNotEqual(shown[0].crop((200,700,900,1100)).tobytes(),
                                    hidden[0].crop((200,700,900,1100)).tobytes())
            self.assertEqual(image.call_count,1)

    def test_review_fails_closed(self):
        with patch.object(deck_art.llm,"quick_json",return_value={"source":2,"scene":"A folder opening","cue":"A review checklist"}), \
             patch.object(deck_art.llm,"generate_image",return_value=self.raw), \
             patch.object(deck_art.llm,"look_json",side_effect=[None,{},{"clean":False},{"clean":"true"}]):
            for _ in range(4):
                self.assertIsNone(deck_art.create(self.content,{},[]))

    def test_cover_quality_before_post_comparison(self):
        value = deck_art.prepare(self.raw)
        for key in ("clarity", "readability", "originality", "brand_fit"):
            observed = dict(self.review, description="A printed quote changes hands.")
            observed[key] = 4
            with patch.object(deck_art.llm, "look_json", return_value=observed), \
                    patch.object(deck_art.llm, "quick_json") as compare:
                self.assertFalse(deck_art.relevant(value, ["A quote"], ["red"]))
                compare.assert_not_called()

    def test_image_limits(self):
        for value in ["a"*(deck_art.MAX_ART+1),base64.b64encode(self.raw).decode(),"not valid!"]:
            with self.assertRaises((ValueError,OSError)):
                deck_art.decode(value)
        self.assertEqual(deck_art.decode(deck_art.prepare(self.raw)).size,(1080,608))

    def test_no_subject_means_no_picture_call(self):
        for brief in [None,{},{"scene":"a bell","source":True},{"scene":"a bell","source":0},
                      {"source":67,"scene":"Off topic"},{"source":2,"scene":" "}]:
            with patch.object(deck_art.llm,"quick_json",return_value=brief), patch.object(deck_art.llm,"generate_image") as draw:
                self.assertIsNone(deck_art.create(self.content,{},[]))
                draw.assert_not_called()


    def test_comparison_requires_both_sides_at_feed_size(self):
        fields = ["Compare the shelf tag with the receipt", "Check the same item at checkout"]
        image = deck_art.prepare(self.raw)
        read = dict(self.review, description="A shopper holds a receipt.")
        verdict = dict(action_matches=True, subject_matches=True, relevance=9)
        with patch.object(deck_art.llm, "look_json", return_value=read), \
             patch.object(deck_art.llm, "quick_json", return_value=verdict) as judge:
            self.assertFalse(deck_art.relevant(image, fields))
            self.assertIn("both_visible", judge.call_args.kwargs["system"])
            read["description"] = "A shelf tag is next to the receipt for the same item."
            verdict["both_visible"] = True
            self.assertTrue(deck_art.relevant(image, fields))
        self.assertTrue(deck_art._comparison(["Delivery date versus dispatch date"]))
        self.assertFalse(deck_art._comparison(["A delivery date"]))

    def test_reject_weak_association(self):
        image=deck_art.prepare(self.raw)
        fields=["Who owns the next move?", "Send the full price to the buyer."]
        observed=dict(self.review, description="A baton rings a bell.")
        with patch.object(deck_art.llm,"look_json",return_value=observed):
            for result in [None,{},{"action_matches":True,"subject_matches":False},
                           {"action_matches":False,"subject_matches":True},
                           {"action_matches":True,"subject_matches":"true","relevance":9},
                           {"action_matches":True,"subject_matches":True,"relevance":6},
                           {"action_matches":True,"subject_matches":True}]:
                with patch.object(deck_art.llm,"quick_json",return_value=result) as judge:
                    self.assertFalse(deck_art.relevant(image,fields))
                    self.assertIn(fields[1],judge.call_args.args[0])
                    self.assertIn(observed["description"],judge.call_args.args[0])

    def test_extract_specifics_without_photo_metadata(self):
        fields=deck_art.selected_text([
            {"kind":"cover","text":"What happens next?","sub":"After the demo"},
            {"kind":"steps","items":[{"text":"Review","note":"Check the cost"}]},
            {"kind":"compare","left":{"head":"Old","items":["Follow up"]},
             "right":{"head":"New","items":["Send quote"]}},
            {"kind":"figure","photos":["wm_private"],"caption":"Private"}])
        self.assertEqual(fields,["What happens next?","After the demo","Review Check the cost",
                                 "Old · Follow up","New · Send quote"])
