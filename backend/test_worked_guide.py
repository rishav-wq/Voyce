import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch

import cheat_sheets as H
import daily_formats as F
import worked_guide as G

POST = ("Coaching reps gets easier when you stop answering for them.\n\nAsk first: \"What did the buyer ask that you didn't answer?\"\n\n"
        "Then fix one habit, like talking over the pause after the price. Watch the next call within 7 days and stay silent.")
ROWS = [{"check": "Did the rep speak before you did?", "example": '"What did the buyer ask that you didn\'t answer?"'},
        {"check": "Did you pick one habit to fix?", "example": "Talking over the pause after the price"},
        {"check": "Will you stay silent on the next call?", "example": "Within 7 days, no notes to the rep"}]
RAW = {"title": "Coach a rep without taking over", "note": "Sit in on one call and stay silent."}
WHO = {"name": "Asha Rao", "designation": "Sales coach"}


class CopyTests(unittest.TestCase):
    def test_three_points_with_a_true_example_each(self):
        f = G.validate({**RAW, "rows": ROWS}, POST)
        self.assertEqual((f["kind"], len(f["rows"])), ("worked", 3))
        for rows in (ROWS[:2], [*ROWS[:2], {**ROWS[2], "example": ""}], [*ROWS[:2], {**ROWS[2], "example": ROWS[2]["check"]}],
                     [*ROWS[:2], {**ROWS[2], "check": "Which call will you watch?"}]):   # nothing to tick

            with self.assertRaises(G.CopyError):
                G.validate({**RAW, "rows": rows}, POST)
        with self.assertRaises(G.CopyError):
            G.validate({**RAW, "rows": ROWS, "note": ""}, POST)   # it always ends on the next action

    def test_no_figure_or_name_that_the_post_leaves_out(self):
        for example in ("Within 14 days, no notes", "Priya at Cloud.in did this", "The TCS call"):
            with self.assertRaises(G.CopyError):
                G.validate({**RAW, "rows": [*ROWS[:2], {**ROWS[2], "example": example}]}, POST, "Priya at Cloud.in ran the TCS call")

    def test_the_last_line_is_the_readers_next_step_never_a_pitch(self):
        for note in ("Book a complimentary clarity call on your role", "DM me for the template", "Schedule a demo this week"):
            with self.assertRaises(G.CopyError):
                G.validate({**RAW, "note": note, "rows": ROWS}, POST)
        f = G.validate({**RAW, "note": "Sit in on one call", "rows": ROWS}, POST)
        self.assertEqual(f["note"], "Sit in on one call.")
        self.assertIn("not a question: Sit in on one call.", G.said(f)[-1])

    def test_a_title_never_counts_steps_the_card_does_not_have(self):
        for title in ("Four steps to coach a rep", "5 ways to coach"):
            with self.assertRaises(G.CopyError):
                G.validate({**RAW, "title": title, "rows": ROWS}, POST + " Four 5")


class DrawingTests(unittest.TestCase):
    def test_every_word_is_drawn_and_nothing_shrinks_past_reading(self):
        long = [["Is one seller named on each side of the partnership today?", "“Can each of them name the other one without checking a list first?”"]] * 3
        im, alt = G.render({"title": "Turn a certified partner into one that sells", "rows": long, "note": "Name both owners this week."}, WHO)
        self.assertEqual(im.size, (1080, 1350))
        self.assertEqual(alt.count("Is one seller"), 3)
        with self.assertRaises(G.CopyError):
            G.render({"title": "Too much", "rows": [["word " * 40, "word " * 40]] * 3, "note": "Go."}, WHO)

    def test_a_quiet_colour_on_a_dark_page_becomes_gold(self):
        with patch.object(G.E, "_ratio", return_value=3.0), patch.object(G.Guide, "rows") as rows:
            G.render({"title": "A title", "rows": [], "note": "Go."}, WHO, dark=True)
        self.assertTrue(rows.called)


class ChoiceTests(unittest.TestCase):
    def test_it_comes_first_and_steps_aside(self):
        with patch.object(G, "make", return_value=("guide",)) as made, patch.object(G, "notes_behind", return_value=""):
            self.assertEqual(H.make(POST, "sheet_auto", WHO), ("guide",))
        with patch.object(G, "make", side_effect=G.CopyError("no")), patch.object(G, "notes_behind", return_value=""), \
                patch.object(H, "extract", side_effect=RuntimeError("the simpler sheet")):
            with self.assertRaises(RuntimeError):
                H.make(POST, "sheet_auto", WHO)
            with self.assertRaises(G.CopyError):   # asked for by name: say why, never another card
                H.make(POST, "sheet_worked", WHO)
        with patch.object(G, "make") as made, patch.object(H, "extract", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                H.make(POST, "sheet_auto", WHO, avoid="worked")   # not two running
            self.assertFalse(made.called)

    def test_retired_sheets_still_open_but_are_never_picked(self):
        with patch.object(H.C, "generate_json", return_value={}) as ask:
            with self.assertRaises(H.CopyError):
                H.extract(POST, "sheet_auto")
        prompt = ask.call_args.kwargs["system"]
        self.assertNotIn("\nscore:", prompt)
        self.assertIn("\nroadmap:", prompt)
        self.assertIn("sheet_score", H.STYLES)

    def test_an_argument_gets_the_guide_or_no_card(self):
        sheet = ({"kind": "check", "title": "t", "rows": [["a", "b"]], "note": "n"}, None, "alt")
        with patch.object(F.cheat_sheets, "make", return_value=sheet), patch.object(F, "supported", return_value=True):
            self.assertIsNone(F.teaching(POST, WHO, "expert_insight_p", "argument", [], {}, lambda: None))


if __name__ == "__main__":
    unittest.main()
