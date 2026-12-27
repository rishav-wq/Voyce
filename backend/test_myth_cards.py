"""Offline checks for Myth vs Truth. Run in backend with python -m unittest test_myth_cards."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch

from PIL import Image

import carousel as C
import editorial as E
import myth_cards as M


class MythCards(unittest.TestCase):
    def setUp(self):
        self.co = {"name": "Alex Morgan", "industry": "Education"}
        self.base = dict(mr_myth="A full classroom means everyone learned.",
                         mr_reality="Ask learners to use the idea without their notes.",
                         mr_emphasis="without their notes", mr_verdict="Myth")
        self.source = self.base["mr_myth"] + " " + self.base["mr_reality"]

    def render(self, **fields):
        with patch.object(E, "EDITORIAL_JUDGE", False):
            img, layout = E.render({**self.base, **fields}, self.co, layout="myth")
        self.assertEqual(layout, "myth")
        self.assertEqual(img.size, (1080, 1350))
        return img.info["myth_design"]

    def test_regulated_or_qualified(self):
        for field in (dict(mr_source="Report"), dict(mr_when="December"), dict(mr_verdict="Half true"),
                      dict(mr_verdict="False"), dict(mr_verdict="Not any more"), dict(mr_myth="Every rule applies.")):
            self.assertEqual(M.choose(dict(self.base, mr_design="conversation", **field), self.co), "news")

    def test_auto(self):
        """Auto is the fact check Rishav picked on 20 Dec 2026; the red pen stands in when the last one was the same."""
        self.assertEqual(self.render(), "news")
        self.assertEqual(self.render(mr_myth="Short interviews mean weak candidates.",
                                     mr_reality="Score the skills the candidate showed during the interview."), "news")
        self.co["_recent_visuals"] = ["myth:news"]
        self.assertEqual(self.render(), "markup")
        self.co = {**self.co, "_recent_visuals": [], "card_prefer": "words"}
        self.assertEqual(self.render(), "markup")

    def test_illustration_requires_explicit_request(self):
        with patch.object(C, "_checked_image", return_value=Image.new("RGB", (700, 300))) as generate:
            self.assertEqual(self.render(mr_object="a bridge"), "news")
            generate.assert_not_called()
            self.assertEqual(self.render(mr_object="a bridge", _request_art=True), "illustrated")
            generate.assert_called_once()

    def test_rejected_art_and_date(self):
        with patch.object(C, "_checked_image", return_value=None) as generate:
            self.assertEqual(self.render(mr_object="a bridge", _request_art=True), "news")
            self.assertEqual(self.render(mr_object="a bridge", _request_art=True, mr_when="Monday"), "news")
            generate.assert_called_once()

    def test_emphasis_and_source(self):
        with patch.object(C, "generate_json", return_value=dict(self.base, mr_emphasis="invented words")):
            self.assertEqual(M.from_post(self.source, "myth")["mr_emphasis"], "")
        for key in ("mr_source", "mr_when"):
            with patch.object(C, "generate_json", return_value={**self.base, key: "Invented"}):
                self.assertIsNone(M.from_post(self.source, "myth"))

    def test_missing_correction(self):
        with patch.object(C, "generate_json", return_value={}):
            self.assertIsNone(M.from_post(self.source, "myth"))

    def test_override(self):
        with patch.object(C, "generate_json", return_value=self.base):
            fields = M.from_post(self.source, "myth_news")
            self.assertEqual(M.choose(fields, self.co), "news")
            self.assertIn(self.base["mr_reality"], M.alt(fields))
