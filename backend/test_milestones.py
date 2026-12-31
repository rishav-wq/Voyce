"""My plan says what really happened, not that a date has passed (31 Dec 2026). In-memory data only."""
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import growth_plan as G

FIRST = date(2026, 11, 30)


class Numbers:
    def __init__(self, docs): self.docs = docs
    def find(self, q, _=None):
        since = q["week"]["$gte"]; self.docs = [d for d in self.docs if d["week"] >= since]; return self
    def sort(self, key, way): return sorted(self.docs, key=lambda d: d[key])


def weeks(*posted):
    return [{"n": i + 1, "posted": p} for i, p in enumerate(posted)]


class Milestones(unittest.TestCase):
    def out(self, key, a, b, posted=(), docs=()):
        with patch.object(G, "_numbers", return_value=Numbers(list(docs))):
            return G._outcome(key, {"id": "c"}, FIRST, a, b, weeks(*posted))

    def test_nothing_posted_is_never_done(self):
        self.assertEqual(self.out("setup", 1, 2, (0, 0, 3)), {"met": False, "result": "Nothing was posted"})

    def test_three_posts_reach_it_and_fewer_do_not(self):
        self.assertEqual(self.out("setup", 1, 2, (1, 2)), {"met": True, "result": "3 posts went out"})
        self.assertEqual(self.out("setup", 1, 2, (1, 0)), {"met": False, "result": "1 post went out"})

    def test_viewers_need_two_fridays_and_a_rise(self):
        one, two, low = [dict(week=w, li_viewers=v) for w, v in (("2026-W49", 40), ("2026-W51", 62), ("2026-W51", 30))]
        self.assertFalse(self.out("found", 2, 3, docs=[one])["met"])
        self.assertEqual(self.out("found", 2, 3, docs=[one, two]), {"met": True, "result": "Profile viewers: 40 to 62"})
        self.assertFalse(self.out("found", 2, 3, docs=[one, low])["met"])

    def test_conversations_come_from_this_round_only(self):
        old, new = dict(week="2026-W40", conversations=5), dict(week="2026-W50", conversations=1)
        self.assertEqual(self.out("trust", 4, 5, docs=[old]), {"met": False, "result": "No conversations noted yet"})
        self.assertEqual(self.out("trust", 4, 5, docs=[old, new]), {"met": True, "result": "1 conversation noted"})


if __name__ == "__main__":
    unittest.main()
