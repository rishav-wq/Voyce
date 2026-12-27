"""Offline checks for the visual judge, including unavailable and malformed answers."""
import offline_tests  # noqa: F401  (first: no live database, no network)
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

    def test_phone_transcript_is_read_from_feed_size_without_label_hints(self):
        picture = Image.new("RGB", (1080,1350), "white")
        with patch("llm.look_json", return_value=dict(self.good, object_labels=["OPEN", "import\nproject"])) as review:
            self.assertEqual(C._craft_score(picture, "Point", phone_labels=["Import project","Open"]),10)
            prompt, jpg = review.call_args.args
            self.assertNotIn("Import project", prompt)
            self.assertEqual(Image.open(io.BytesIO(jpg)).size, (320,400))
            self.assertEqual(C._craft_score(picture, "Point"),10)
            self.assertEqual(Image.open(io.BytesIO(review.call_args.args[1])).size, (880,1100))

    def test_missing_label_rejects_even_a_high_score(self):
        for expected, actual in [(["-5%"],["5%"]), (["A","A"],["A"]), (["Not ready"],["Ready"])]:
            with patch("llm.look_json", return_value=dict(self.good,object_labels=actual)):
                self.assertEqual(C._craft_score(self.im,"Point",phone_labels=expected),0)
                self.assertTrue(self.im.info["visual_quality"]["unreadable_labels"])
                self.assertEqual(self.im.info["visual_quality"]["readability"],9)
        with patch("llm.look_json",return_value=self.good):
            self.assertIsNone(C._craft_score(self.im,"Point",phone_labels=["Open"]))
            self.assertEqual(C._craft_score(self.im,"Point",phone_labels=[]),10)

    def test_failed_phone_read_after_repair_guides_the_final_attempt(self):
        ok = dict(ok=True,connected=True,visual_evidence="A signed order.")
        results = [dict(ok=False, fix="Correct spelling"),ok,dict(self.good,object_labels=[]),
                   ok,dict(self.good,object_labels=["Signed"])]
        with patch("llm.look_json",side_effect=results), patch("llm.generate_image",return_value=self.raw) as draw:
            self.assertIsNotNone(C._checked_image("Draw", "Check", concept_review=True,
                                                 phone_labels=["Signed"], judge_min=7,point="An order"))
            self.assertEqual(draw.call_count,3)
            self.assertIn("required labels much larger",draw.call_args.args[0])

    def test_each_dimension_blocks_independently(self):
        for field in self.good:
            with self.subTest(field=field), patch("llm.look_json", return_value={**self.good, field:2}):
                score = C._craft_score(self.im, "The main point", {"accent_rgb": [30,80,120]})
                if field == "meaning":
                    self.assertIsNone(score)
                else:
                    self.assertLess(score, 7)

    def test_disconnected_concept_gets_a_spatial_retry(self):
        failed = dict(ok=False, connected=False, fix="")
        with patch("llm.look_json", return_value=failed), patch("llm.generate_image",return_value=self.raw) as draw:
            self.assertIsNone(C._checked_image("Draw","Check",concept_review=True))
            self.assertEqual(draw.call_count,2)
            self.assertIn("Verify counts",draw.call_args.args[0])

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

    def test_the_authors_own_design_is_kept_whatever_its_scores(self):
        """5 Dec 2026, Rishav for Sam: their design, never a different one in its place. Only a drawing that
        contradicts the post is refused."""
        words = dict(object="a file", line1="Open", line2="the file")
        with patch.object(sketch_banner, "words_for", return_value=words), \
                patch.object(sketch_banner, "_draw", return_value=self.im) as draw:
            for change, kept in ((dict(score=2, readability=3), True), (dict(originality=4), True),
                                 (dict(meaning="topic_only", relevance=5), True),
                                 (dict(meaning="conflict", relevance=2), False)):
                with self.subTest(change=change), patch("llm.look_json", return_value=dict(self.good, **change)):
                    option = sketch_banner.make("Point", {}, tries=2, keep_best=True)
                    self.assertEqual(option is not None, kept)
            draw.reset_mock()
            # The judge marks the style low on originality every time: no second paid drawing for that.
            with patch("llm.look_json", return_value=dict(self.good, originality=4)):
                sketch_banner.make("Point", {}, keep_best=True)
            self.assertEqual(draw.call_count, 1)

    def test_banner_without_a_review(self):
        words = dict(object="a file", line1="Open", line2="the file")
        with patch.object(sketch_banner, "words_for", return_value=words), \
                patch.object(sketch_banner, "_draw", return_value=self.im) as draw, \
                patch("llm.look_json", return_value=None):
            self.assertIsNotNone(sketch_banner.make("Point", {}, keep_best=True))
            self.assertIsNone(sketch_banner.make("Point", {}))
            self.assertEqual(draw.call_count, 2)
