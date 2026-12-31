"""Solvai's own words are swapped in by exact sentence, so changing Voyce's sentence silently undoes the swap
(31 Dec 2026: a new sign-up line nearly replaced "Originality, Amplified."). Every swap must still find its sentence."""
import unittest
from pathlib import Path

import partners

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


class PartnerWords(unittest.TestCase):
    def test_every_swap_still_finds_its_sentence(self):
        pages = "\n".join(p.read_text(encoding="utf-8") for ext in ("*.html", "*.js") for p in FRONTEND.glob(ext))
        for partner in partners.PARTNERS.values():
            lost = [old for old, _ in partner["copy"] if old not in pages]
            self.assertEqual(lost, [], partner["id"])


if __name__ == "__main__":
    unittest.main()
