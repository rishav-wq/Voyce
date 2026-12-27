"""Run from backend with python -m unittest test_hook_card. No network or account required."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import io
import unittest
from unittest.mock import patch

from PIL import Image

import hook_card as card


class HookCardTests(unittest.TestCase):
    first = "Who owns the next customer call?"
    takeaway = "A co-sell plan needs a named owner for the next call."
    post = first + "\n\n" + takeaway

    def test_exact(self):
        with patch("llm.generate_json") as ai:
            self.assertEqual(card.select_line(self.post, "hook"), self.first)
            self.assertEqual(card.select_line(self.post, "hook_modern"), self.first)
            ai.assert_not_called()

    def test_smart(self):
        with patch("llm.generate_json", return_value={"index": 1, "text": "never print this"}):
            self.assertEqual(card.select_line(self.post, "hook_smart"), self.takeaway)
        for index in (-1, 0, 5, True, "1", None):
            with patch("llm.generate_json", return_value={"index": index}):
                self.assertEqual(card.select_line(self.post, "hook_smart"), self.first)
        with patch("llm.generate_json", side_effect=TimeoutError):
            self.assertEqual(card.select_line(self.post, "hook_smart"), self.first)

    def test_invalid(self):
        for line in ("", "#advert", "https://example.com", "More here:", "a"*181, "Hello 👋"):
            self.assertFalse(card.opening(line))
        self.assertIsNone(card.make("W"*90, {"name": "A"}, None))

    def test_portrait(self):
        images = []
        for style in ("hook", "hook_modern"):
            result = card.make(self.post, {"name": "Other"}, {"name": "Alex Lee", "avatar": b"broken"}, "light", style)
            self.assertEqual(result["alt"], "Alex Lee: " + self.first)
            self.assertEqual(Image.open(io.BytesIO(result["png"])).size, (1080, 1350))
            images.append(result["png"])
        self.assertNotEqual(*images)

    def test_three_treatments(self):
        text = "The best co-sell plan reads like the customer wrote it."
        outputs = set()
        for style in ("hook_native", "hook", "hook_modern"):
            result = card.make(text, {"name": "Test User", "card_prefer": style}, None)
            self.assertEqual(result["kind"], style)
            self.assertEqual(result["theme"], "light")
            self.assertEqual(result["alt"], "Test User: " + text)
            outputs.add(result["png"])
        self.assertEqual(len(outputs), 3)
        # The marker was withdrawn on 27 Dec 2026: a profile that saved it gets the plain post card.
        old = card.make(text, {"name": "Test User", "card_prefer": "hook_highlight"}, None)
        self.assertEqual(old["kind"], "hook_native")

    def test_focus_is_verbatim(self):
        words = "The best co-sell plan reads like the customer wrote it.".split()
        self.assertEqual(card._focus(words, "customer wrote it", "hook"), (7, 10))
        self.assertEqual(card._focus(words, "invented", "hook_native"), (7, 10))
        with patch("llm.generate_json", return_value={"index": 1, "emphasis": "named owner"}) as ai:
            selection = card.select_copy(self.post, "hook_smart")
            for theme in ("dark", "light"):
                pic = card.make(self.post, {"name": "Test"}, None, theme, "hook_smart", selection)
                self.assertEqual(pic["alt"], "Test: " + self.takeaway)
            ai.assert_called_once()

    def test_layout_bounds(self):
        for text in ("Who owns the next call?", "A customer wants a better way to follow up. " * 4):
            words = text.split()
            for style in card.STYLES:
                rows, step, space = card._layout(words, card._focus(words, "", style), style, 1800, 1740)
                self.assertLessEqual(len(rows)*step, 1740)
                self.assertEqual([run[0] for row in rows for run in row], words)
                for row in rows:
                    width = sum(run[3] for run in row) + space*(len(row)-1) + row[-1][4]
                    self.assertLessEqual(width, 1800)

    def test_low_contrast_and_brand(self):
        for bg in ((15, 15, 15), (123, 128, 131), (255, 255, 255)):
            self.assertGreaterEqual(card._contrast(bg, card._readable(bg, bg)), 4.5)
        self.assertEqual(card.default_theme({"card_theme": "forest"}), "forest")

    def test_brand_rotation(self):
        import sys
        from unittest.mock import Mock
        db = Mock()
        co = {"id": "sample", "brand_kit": {"looks": [
            dict.fromkeys(card.C._KIT_COLOURS, "#111111") | {"name": n}
            for n in ("White", "Cream", "Navy")]}}
        with patch.dict(sys.modules, {"db": db}):
            db.post_log.count_documents.side_effect = range(11)
            sequence = [card.preferred_theme(co, "hook_rotate") for _ in range(11)]
            self.assertEqual([sequence[:10].count(t) for t in ("brand-2", "brand-3", "brand")], [6, 3, 1])
            self.assertEqual(sequence[0], sequence[10])
            self.assertEqual(db.post_log.count_documents.call_args.args[0]["company_id"], "sample")
            self.assertEqual(card.make(self.first, dict(co, name="Test"), None, "dark", "hook_rotate")["theme"], "dark")
            self.assertEqual(db.post_log.count_documents.call_count, 11)

    def test_brand_orange(self):
        orange = (242, 105, 35)
        for bg, expected in [((244, 241, 234), (182, 79, 26)), ((11, 38, 68), orange),
                             ((255, 255, 255), (196, 85, 28))]:
            self.assertEqual(card._brand_text(bg, orange), expected)
