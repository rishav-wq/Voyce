import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import auth
import autonomous as A
import customer_watch as W
import draft_feedback as F
import post_results as R

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def post(i, days, likes, comments=0, voyce=True):
    return {"id": str(i), "at": (NOW - timedelta(days=days)).isoformat(), "text": f"Post {i}.\nMore", "url": "https://www.linkedin.com/x",
            "reactions": likes, "comments": comments, "voyce": voyce}


class ResultsViewTests(unittest.TestCase):
    company = {"id": "c", "linkedin_url": "https://www.linkedin.com/in/x/", "timezone": "Asia/Kolkata"}
    doc = {"read_at": (NOW - timedelta(days=1)).isoformat(),
           "recent": [post(1, 1, 9, 2), post(2, 9, 31, 8), post(3, 40, 5), post(4, 45, 7), post(5, 50, 6)]}

    def test_the_last_thirty_days(self):
        v = R.view(self.company, doc=self.doc, now=NOW)
        self.assertEqual((v["state"], len(v["posts"]), v["reactions"], v["comments"], v["best"], v["usual"], v["stale"]), ("ok", 2, 40, 10, "2", 7, False))
        self.assertTrue(R.view(self.company, doc={**self.doc, "read_at": (NOW - timedelta(days=9)).isoformat()}, now=NOW)["stale"])

    def test_without_an_address_or_for_a_partners_client(self):
        self.assertEqual(R.view({"id": "c"}), {"state": "no_url"})
        self.assertEqual(R.view({**self.company, "partner_id": "cusp"}), {"state": "partner"})
        with patch.object(R, "latest", return_value=None):
            self.assertEqual(R.view(self.company), {"state": "unread"})

    def test_a_finished_plan(self):
        log = MagicMock()
        log.count_documents.return_value = 12
        with patch.object(R.db, "post_log", log), patch.object(R, "latest", return_value=self.doc):
            p = R.for_period(self.company, (NOW - timedelta(days=31)).isoformat(), NOW.isoformat())
        self.assertEqual((p["posts"], p["reactions"], p["best"]["reactions"]), (12, 40, 31))
        with patch.object(R.db, "post_log", log), patch.object(R, "latest", return_value=None):
            self.assertEqual(R.for_period(self.company, "2026-11-01", "2026-12-01"), {"posts": 12})   # no numbers, none claimed


class NextDraftTests(unittest.TestCase):
    def test_the_next_posting_day(self):
        c = {"active": True, "post_days": [0, 2, 4], "post_time": "09:00"}
        with patch.object(A, "_local_today", return_value=date(2026, 12, 28)):
            self.assertEqual(A.next_draft(c), {"date": "2026-12-30", "label": "Wednesday 30 December", "time": "9:00"})
            self.assertIsNone(A.next_draft({**c, "active": False}))


class FeedbackTests(unittest.TestCase):
    def rows(self, *rs):
        return patch.object(F, "recent", return_value=[{"id": "p", "post_text": "Hire the VP fourth.\nMore", "created_at": NOW.isoformat(),
                                                        "skip_detail": "", **r} for r in rs])

    def test_the_writer_hears_what_was_wrong(self):
        with self.rows({"skip_reason": "topic", "skip_detail": "I don't write about hiring"}, {"skip_reason": "busy"}):
            text = F.writer_block({"id": "c"})
        self.assertIn('"Hire the VP fourth.": it was the wrong topic', text)
        self.assertIn("I don't write about hiring", text)
        self.assertEqual(text.count("\n- "), 1)   # a good post on the wrong day changes nothing
        with self.rows({"skip_reason": "busy"}):
            self.assertEqual(F.writer_block({"id": "c"}), "")

    def test_a_reason_given_after_a_pause(self):
        c = {"id": "c", "pause_why": {"reason": "voice", "detail": "", "at": datetime.now().isoformat()}}
        with self.rows():
            self.assertIn("didn't sound like them", F.writer_block(c))
            self.assertEqual(F.writer_block({**c, "pause_why": {**c["pause_why"], "at": "2026-01-01T00:00:00"}}), "")

    def test_only_known_reasons_are_saved(self):
        self.assertFalse(F.save("p", "u", "<script>"))
        self.assertFalse(F.save_pause("c", "u", ""))
        self.assertEqual(set(F.REASONS), set(F.THANKS))
        self.assertEqual(F.chips_html("/approve/x/why").count('name="reason"'), 4)

    def test_the_team_hears_it_once(self):
        c = {"id": "c", "name": "Asha Rao"}
        with self.rows({"skip_reason": "facts"}):
            with patch("notify._already_sent", return_value=False):
                said = W.skipped(c)
            with patch("notify._already_sent", return_value=True):
                self.assertEqual(W.skipped(c), [])
        self.assertEqual(said[0]["line"], "skipped 28 December's draft, \"Hire the VP fourth.\": something's not right in it.")
        subject, text, _ = W.email([], [], said)
        self.assertEqual(subject, "Asha Rao said why a draft was wrong")
        self.assertIn("Hire the VP fourth", text)


class PlanEndedTests(unittest.TestCase):
    def info(self, **user):
        users = MagicMock()
        users.find_one.return_value = {"id": "u", "email": "a@b.co", **user}
        with patch.object(auth.db, "users", users):
            return auth.get_gen_info("u")

    def test_a_finished_plan_is_not_just_free(self):
        past = (datetime.now() - timedelta(days=1)).isoformat()
        self.assertEqual(self.info(plan="free", plan_expires_at=past)["ended_at"], past)
        self.assertEqual(self.info(plan="pro", plan_expires_at=past)["ended_at"], past)   # the read that ends it
        self.assertNotIn("ended_at", self.info(plan="free"))


if __name__ == "__main__":
    unittest.main()
