"""Offline checks for the local copy and generated artwork boundary."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import io
import unittest
from unittest.mock import patch

from PIL import Image
import carousel as C
import explainer_art as art


class ExplainerArt(unittest.TestCase):
    post = dict(ex_title="Where work waits", ex_scene="A gate with a long queue.",
                ex_labels=["Reviewer", "Incoming changes"], post_text="The queue grows at review.")

    def test_directions_follow_subject(self):
        styles = {art.direction(s) for s in ("A gate", "A soil cutaway", "A form", "A sailboat")}
        self.assertEqual(len(styles), 4)
        self.assertNotIn("hand entering", art.direction("A soil cutaway"))

    def test_reject_unfit_copy_before_generation(self):
        with patch.object(C,"_checked_image") as checked:
            for labels in (["First"], ["First"]*7, ["First","X"*190]):
                self.assertIsNone(art.render(dict(self.post,ex_labels=labels),{}))
            checked.assert_not_called()

    def test_marker_key_fits_all_counts(self):
        labels = ["Annual review","Lead engineer","Planned maintenance","Triage","Budget","Final owner"]
        for count in range(2,7):
            with self.subTest(count=count):
                base = art.page_for({"brand_kit":{"font":"Poppins"}}, "A better project review",
                                    labels[:count], "Alex")
                scene = Image.new("RGB",(1536,1024),"orange")
                result = art.compose(base,scene)
                self.assertEqual(result.size,(1080,1350))
                self.assertNotEqual(base.getpixel((5,500)),result.getpixel((5,500)))
                self.assertEqual(base.crop((0,960,1080,1350)).tobytes(),result.crop((0,960,1080,1350)).tobytes())
                with self.assertRaises(ValueError):
                    art.compose(base,Image.new("RGB",(540,675)))

    def test_review_sees_card_repair_receives_only_art(self):
        buf=io.BytesIO()
        Image.new("RGB",(900,600),"ivory").save(buf,"PNG")
        raw=buf.getvalue()
        with patch("llm.generate_image",return_value=raw) as gen, patch("llm.look_json",side_effect=[
                {"ok":False,"fix":"Move marker one to the reviewer."},{"ok":True}]) as review, \
                patch.object(C,"_craft_score",return_value=9), patch.object(C,"IMAGE_JUDGE",True):
            im = art.render(self.post,{"name":"Alex Rivera"})
            self.assertEqual(gen.call_count,2)
            self.assertEqual(gen.call_args.kwargs["edit"],raw)
            self.assertEqual(review.call_count,2)
            self.assertEqual(Image.open(io.BytesIO(review.call_args.args[1])).size,(1080,1350))
            self.assertIn("2. Incoming changes",im.info["guide_alt"])

    @patch.object(C,"_checked_image",return_value=None)
    def test_visual_targets_are_separate_from_printed_copy(self, checked):
        fields = dict(self.post,ex_targets=["person at a gate","paper stack"])
        art.render(fields,{"name":"Alex Rivera"})
        prompt, check = checked.call_args.args
        self.assertIn("paper stack", prompt)
        self.assertNotIn("Incoming changes",prompt)
        self.assertIn("Incoming changes",check)
        self.assertIn("By Alex",check)
        for broken in (["person"], ["","paper"], [None,"paper"], "person"):
            self.assertEqual(C._explainer_targets(dict(fields,ex_targets=broken)),[])

    def test_paperwork_with_a_layer_of_dust(self):
        scene = "A layer of dust on a sheet with blue handwritten lines."
        self.assertIn("screen print",art.direction(scene))
        self.assertNotIn("handwritten",art.drawable(scene))
        self.assertIn("horizontal bars",art.drawable(scene))
        self.assertEqual(art.drawable("A handwritten invitation"),"A handwritten invitation")

    def test_balanced_title(self):
        im = art.page_for({}, "How mulch protects soil", ["Leaves","Soil"],"By Alex")
        self.assertEqual(im.size,(1080,1350))
