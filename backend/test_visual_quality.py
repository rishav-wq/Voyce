"""Offline checks for the visual judge, including unavailable and malformed answers."""
import io
import unittest
from unittest.mock import patch

from PIL import Image
import carousel as C
import sketch_banner


@patch.object(C, "IMAGE_JUDGE", True)
class ReviewTests(unittest.TestCase):
    good = dict(meaning="supported", score=10, relevance=10, clarity=9, readability=9, originality=8, brand_fit=8)

    def setUp(self):
        self.im = Image.new("RGB", (320,400), "white")
        buf = io.BytesIO()
        self.im.save(buf,"PNG")
        self.raw = buf.getvalue()

    def test_each_dimension_blocks_independently(self):
        for field in self.good:
            with self.subTest(field=field), patch("llm.look_json", return_value={**self.good, field:2}):
                score = C._craft_score(self.im, "The main point", {"accent_rgb": [30,80,120]})
                if field == "meaning":
                    self.assertIsNone(score)
                else:
                    self.assertLess(score, 7)

    def test_action_conflict_overrides_high_scores(self):
        for meaning in ("conflict", "topic_only", "unrelated"):
            with patch("llm.look_json", return_value=dict(self.good, meaning=meaning)) as review:
                score = C._craft_score(self.im, "A"*800 + "The queue cleared.")
                self.assertEqual(score, 0)
                self.assertIn("The queue cleared.", review.call_args.args[0])
                self.assertLess(len(review.call_args.args[0].split("Post excerpt: ")[-1]), 704)

    def test_review_scope_and_optional_fields(self):
        brand = C._review_brand({"knowledge":"private", "picture_style":"warm red"})
        with patch("llm.look_json", return_value=self.good) as review:
            self.assertEqual(C._craft_score(self.im, "Point", brand), 10)
            self.assertEqual(self.im.info["visual_quality"], self.good)
            self.assertNotIn("private", review.call_args.args[0])
            self.assertIn("warm red", review.call_args.args[0])
        plain = dict(score=8, clarity=7, readability=7, originality=6)
        with patch("llm.look_json", return_value=plain):
            self.assertEqual(C._craft_score(self.im), 8)
            self.assertIsNone(C._craft_score(self.im, "Point"))
            self.assertIsNone(C._craft_score(self.im, brand=brand))

    def test_invalid_review_never_pays_for_another_drawing(self):
        for result in [None, {}, "pass", TimeoutError(), *[
                dict(self.good, clarity=x) for x in (True, 11, 0, "9", 7.2)]]:
            with patch("llm.generate_image",return_value=self.raw) as draw, \
                    patch("llm.look_json",side_effect=[{"ok":True},result]):
                self.assertIsNone(C._checked_image("draw","check",judge_min=7,point="Point"))
                self.assertEqual(draw.call_count, 1)

    def test_fresh_drawing_must_pass_both_reviews(self):
        for score in (3, 9):
            responses = [{"ok":True},dict(self.good, clarity=3),
                         {"ok":True},dict(self.good, readability=score)]
            with patch("llm.generate_image",return_value=self.raw) as draw, \
                    patch("llm.look_json",side_effect=responses) as review:
                result = C._checked_image("draw","check",judge_min=7,point="Point")
                self.assertEqual(result is not None, score == 9)
                self.assertEqual((draw.call_count, review.call_count), (2,4))

    def test_banner_preference_only_overrides_style_floors(self):
        words = dict(object="a file", line1="Open", line2="the file")
        with patch.object(sketch_banner, "words_for", return_value=words), \
                patch.object(sketch_banner, "_draw", return_value=self.im):
            for readability in (3, 9):
                result = dict(self.good, score=2, readability=readability)
                with patch("llm.look_json", return_value=result):
                    option = sketch_banner.make("Point", {}, tries=1, keep_best=True)
                    self.assertEqual(option is not None, readability == 9)

    def test_banner_cannot_skip_unavailable_review(self):
        with patch.object(sketch_banner, "words_for",return_value={"object":"a file"}), \
                patch.object(sketch_banner, "_draw",return_value=self.im) as draw, \
                patch("llm.look_json",return_value=None):
            self.assertIsNone(sketch_banner.make("Point", {}, keep_best=True))
            self.assertEqual(draw.call_count, 1)
