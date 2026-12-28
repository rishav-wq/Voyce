import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch

import cards_report
import comparison_cards as P
import deck_lines as D
import editorial as E


class CardErrors(unittest.TestCase):
    """The errors found on real cards in the 28 Dec 2026 format audit, one test each."""

    def test_a_guide_never_loses_a_step(self):
        """Six long steps drew as five; now the lines under them go first, or the guide steps aside."""
        long = "Agree what the campaign must do for the business before anybody opens a mood board or names a face"
        items = [f"{w}: {long}" for w in ("Agree the real ask", "Write the brief down", "Pick the right faces", "Book the dates early",
                                         "Check every contract line", "Count what it changed")]
        drawn = []
        spread = cards_report.L._spread
        with patch.object(cards_report.L, "_spread", side_effect=lambda used, room, n, cap: drawn.append(n) or spread(used, room, n, cap)), \
                patch.object(E, "_items", return_value=items):
            im = cards_report.tipsheet({"dg_title": "How a campaign gets planned, from the ask to the last invoice"}, {"name": "Asha Rao"})
        self.assertTrue(im)
        self.assertEqual(drawn, [6])
        with patch.object(E, "_items", return_value=[f"Step {w}: {long}" for w in ("one", "two", "three", "four", "five", "six")]):
            self.assertIsNone(cards_report.tipsheet({"dg_title": "How a campaign gets planned"}, {"name": "Asha Rao"}))

    def test_references_keep_their_case(self):
        self.assertEqual(E.caps("Blocked credit s.17(5)(c)/(d)"), "BLOCKED CREDIT s.17(5)(c)/(d)")
        self.assertEqual(E.caps("What changed in 2026"), "WHAT CHANGED IN 2026")

    def test_a_row_with_two_equal_sides_is_refused(self):
        raw = {"title": "TDS", "left": "Before", "right": "Now",
               "rows": [["Limit", "20,000", "20,000"], ["Rate", "10%", "2%"], ["When", "Paid", "Credited"]]}
        with patch.object(P.C, "generate_json", return_value=raw):
            with self.assertRaises(P.CopyError):
                P.from_post("The limit is 20,000 and 20,000. Rate 10% then 2%.", "pair_matrix")

    def test_a_title_ends_on_a_whole_part(self):
        for title, want in (("Partner-led growth for AWS partners, ISVs and consulting firms across India", "Partner-led growth for AWS partners"),
                            ("Executive coach", "Executive coach")):
            self.assertEqual(E._who({"name": "Asha Rao", "designation": title}, None)[1], want)

    def test_a_figure_with_a_limit(self):
        src = "Less than 10% of leads are called. AWS will spend more than $8 billion here."
        for ok in ("Less than 10%", "<10%", "$8 billion+", "10%"):
            self.assertTrue(D._bounded_in(ok, src), ok)
        for bad in ("More than 10%", "Less than 12%", "<$8 billion"):
            self.assertFalse(D._bounded_in(bad, src), bad)


if __name__ == "__main__":
    unittest.main()
