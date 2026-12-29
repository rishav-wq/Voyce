"""The 1, 3 and 6-month plans (29 Dec 2026): what is offered, to whom, for how much. The full payment run on a test
database (orders, monthly refills, autopay turned off) is voyce-tools/regress/test_p55_pricing.py."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import pathlib
import unittest
from datetime import datetime

import payments as P

FRONTEND = pathlib.Path(__file__).resolve().parent.parent / "frontend"


class PlanTests(unittest.TestCase):
    def test_india(self):
        plans = P.plans_for("IN")
        self.assertEqual([(p["months"], p["amount"], p["per_month"], p["saves"]) for p in plans],
                         [(1, 299900, 299900, 0), (3, 799900, 266600, 99800), (6, 1499900, 250000, 299500)])
        self.assertEqual([p["term"] for p in plans if p.get("suggested")], ["quarter"])
        self.assertEqual([p["autopay"] for p in plans], [True, False, False])

    def test_elsewhere_in_dollars(self):
        plans = P.plans_for("INTL")
        self.assertEqual([(p["usd"], p["usd_per_month"], p["usd_saves"]) for p in plans], [(49, 49, 0), (129, 43, 18), (249, 41.5, 45)])
        rate = P.PRO_PRICE_AMOUNT / P.MONTHLY_USD   # every plan is charged at the monthly plan's rate, to the nearest rupees
        for p in plans:
            self.assertAlmostEqual(p["amount"] / p["usd"] / rate, 1, delta=0.005)

    def test_an_older_price_is_never_offered_a_dearer_plan(self):
        plans = P.plans_for("IN", {"price_in": 199900})
        self.assertEqual([(p["months"], p["amount"]) for p in plans], [(1, 199900)])

    def test_months_end_on_the_same_day(self):
        self.assertEqual(P.add_months(datetime(2026, 12, 29, 9), 3), datetime(2027, 3, 29, 9))
        self.assertEqual(P.add_months(datetime(2026, 11, 30), 3), datetime(2027, 2, 28))
        self.assertEqual(P.add_months(datetime(2026, 12, 31), 6), datetime(2027, 6, 30))
        self.assertEqual(P.add_months(datetime(2026, 6, 15), 6), datetime(2026, 12, 15))

    def test_pages_say_the_same_prices(self):
        for page in ("landing.html", "pricing.html", "llms.txt"):
            text = (FRONTEND / page).read_text(encoding="utf-8")
            for amount in ("₹2,999", "₹7,999", "₹14,999", "$129", "$249"):
                self.assertIn(amount, text, page)
        self.assertIn("₹5,333", (FRONTEND / "refund.html").read_text(encoding="utf-8"))   # two of the three months of ₹7,999
        self.assertEqual(round(P.LONG_PLANS["quarter"]["in"] / 100 * 2 / 3), 5333)

    def test_no_page_sells_a_year(self):
        for f in [*FRONTEND.glob("*.html"), *FRONTEND.glob("*.js"), FRONTEND / "llms.txt"]:
            text = f.read_text(encoding="utf-8")
            for old in ("29,990", "$490", "yearly plan?", "annual_amount"):
                self.assertNotIn(old, text, f.name)


if __name__ == "__main__":
    unittest.main()
