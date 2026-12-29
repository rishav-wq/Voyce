import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import autonomous
import capture
import customer_watch as W
import post_results as R

NOW = datetime(2026, 12, 28, 21, 0)


class Rows:
    """A stand-in for a collection's find(): sorted newest first, as the code asks for it."""
    def __init__(self, rows):
        self.rows = sorted(rows, key=lambda r: r["created_at"], reverse=True)

    def find(self, q, *_):
        since = (q.get("created_at") or {}).get("$gte", "")
        return Rows([r for r in self.rows if r["created_at"] >= since])

    def sort(self, *_):
        return self

    def limit(self, n):
        return self.rows[:n]


def draft(days_ago, status="superseded", hour=9, **extra):
    at = (NOW - timedelta(days=days_ago)).replace(hour=hour)
    return {"id": f"d{days_ago}-{hour}", "created_at": at.isoformat(), "status": status, "post_text": "Line one.\nMore", **extra}


def li_row(pid, at, text="A post.", likes=0, comments=0, **extra):
    return {"id": str(pid), "content": text, "postedAt": {"date": at}, "linkedinUrl": f"https://www.linkedin.com/posts/x-activity-{pid}-a",
            "author": {"type": "profile"}, "engagement": {"likes": likes, "comments": comments, "shares": 0}, **extra}


class UnansweredTests(unittest.TestCase):
    def streak(self, rows, **company):
        with patch.object(W.db, "pending_posts", Rows(rows)):
            return len(W.unanswered({"id": "c", **company}, NOW))

    def test_counts_back_to_the_last_answer(self):
        self.assertEqual(self.streak([draft(0, "pending", hour=9), draft(2), draft(4), draft(6, "approved"), draft(8)]), 3)
        self.assertEqual(self.streak([draft(2, "expired"), draft(4, "discarded"), draft(6)]), 1)

    def test_a_fresh_draft_may_still_be_answered(self):
        self.assertEqual(self.streak([draft(0, "pending", hour=13), draft(2)]), 1)

    def test_an_edited_or_kept_draft_is_an_answer(self):
        self.assertEqual(self.streak([draft(2), draft(4, "pending", edited=True), draft(6)]), 1)
        self.assertEqual(self.streak([draft(2), draft(4, "pending", kept=True), draft(6)]), 1)

    def test_a_days_redrafts_are_one_ask(self):
        self.assertEqual(self.streak([draft(2, hour=8), draft(2, hour=10), draft(2, hour=12)]), 1)

    def test_only_since_daily_posting_was_switched_on(self):
        self.assertEqual(self.streak([draft(1), draft(3), draft(5)], resumed_at=(NOW - timedelta(days=4)).isoformat()), 2)


class DueTests(unittest.TestCase):
    def due(self, rows, sent=(), plan="pro", left=False, **company):
        c = {"id": "c", "active": True, "approval_mode": True, "name": "Asha Rao", **company}
        with patch.object(W.db, "pending_posts", Rows(rows)), patch.object(W, "_plan", return_value=plan), \
                patch.object(W, "left", return_value=left), patch("notify._already_sent", side_effect=lambda k: k in sent):
            return W.due(c, NOW)

    def test_two_then_four_each_said_once(self):
        two = [draft(1), draft(3), draft(5, "approved")]
        self.assertIsNone(self.due(two[1:]))
        it = self.due(two)
        self.assertEqual(it["keys"], ["quiet:c:d3-9:2"])
        self.assertIsNone(self.due(two, sent=it["keys"]))
        four = [draft(1), draft(3), draft(5), draft(7), draft(9, "approved")]
        self.assertEqual(self.due(four, sent=["quiet:c:d7-9:2"])["keys"], ["quiet:c:d7-9:2", "quiet:c:d7-9:4"])
        self.assertIsNone(self.due(four, sent=["quiet:c:d7-9:2", "quiet:c:d7-9:4"]))

    def test_who_is_left_out(self):
        two = [draft(1), draft(3)]
        self.assertIsNone(self.due(two, partner_id="cusp"))
        self.assertIsNone(self.due(two, plan="admin"))
        self.assertIsNone(self.due(two, approval_mode=False))
        self.assertIsNone(self.due(two, active=False))   # switched off by hand

    def test_a_paused_paying_customer_comes_back_every_week(self):
        paused = dict(active=False, paused_reason="unanswered", paused_at=(NOW - timedelta(days=8)).isoformat())
        it = self.due([], **paused)
        self.assertEqual((it["kind"], it["keys"][0][-2:]), ("paused", ":1"))
        self.assertIsNone(self.due([], sent=it["keys"], **paused))
        self.assertIsNone(self.due([], plan="free", **paused))
        self.assertIsNone(self.due([], left=True, **paused))

    def test_nothing_is_marked_when_the_email_did_not_go(self):
        it = {"kind": "quiet", "company": {"id": "c", "user_id": "u", "name": "Asha Rao"}, "drafts": [draft(1), draft(3)], "since": None, "keys": ["k"]}
        block = {"head": "h", "name": "n", "facts": [], "drafts": [], "message": "m"}
        for went, marks in ((False, 0), (True, 1)):
            with patch.object(W.db, "companies", MagicMock(find=lambda *a: [it["company"]])), patch.object(W, "due", return_value=it), \
                    patch.object(W, "block", return_value=block), patch.object(W, "results_rows", return_value=[]), patch.object(W, "skipped", return_value=[]), \
                    patch("notify.ops_mail", return_value=went), patch("notify._mark_sent") as mark:
                self.assertEqual(W.daily(NOW), went)
                self.assertEqual(mark.call_count, marks)


class ResultsTests(unittest.TestCase):
    def test_reposts_and_other_peoples_posts_are_left_out(self):
        at = "2026-12-23T05:30:00.000Z"
        rows = [li_row(1, at), li_row(2, at, repostId="9"), li_row(3, at, repostedBy={"name": "x"}),
                li_row(4, at, author={"type": "company"}), li_row(1, at), {"id": "5"}, None]
        self.assertEqual([p["id"] for p in R.own_posts(rows)], ["1"])

    def test_voyce_posts_are_matched_by_the_moment_they_were_made(self):
        posts = R.own_posts([li_row(7543186768326639617, "2026-12-28T05:31:11.202Z"), li_row(7542099650036682752, "2026-12-25T05:31:22.004Z")])
        R.mark_voyce(posts, [{"post_urn": "urn:li:share:7543186765033926656"}, {"post_urn": ""}])
        self.assertEqual([p["voyce"] for p in posts], [True, False])

    def test_the_week_in_the_persons_own_days(self):
        from zoneinfo import ZoneInfo
        rows = [li_row(1, "2026-12-19T20:00:00Z", likes=9),   # 20 December in India
                li_row(2, "2026-12-26T19:00:00Z", likes=50),  # 27 December in India: next week's
                li_row(3, "2026-12-15T05:00:00Z", likes=4)]
        w = R.summary(R.own_posts(rows), date(2026, 12, 27), ZoneInfo("Asia/Kolkata"))
        self.assertEqual(([p["id"] for p in w["posts"]], w["reactions"], w["before"]["reactions"]), (["1"], 9, 4))
        self.assertIsNone(w["usual"])   # two older posts say nothing about "usual"

    def test_only_a_clearly_better_post_is_called_out(self):
        old = [li_row(10 + i, f"2026-12-{10 + i:02d}T05:00:00Z", likes=2) for i in range(6)]
        week = [li_row(1, "2026-12-21T05:00:00Z", likes=12, comments=1), li_row(2, "2026-12-23T05:00:00Z")]
        L = R.lines(R.summary(R.own_posts(old + week), date(2026, 12, 27)))
        self.assertEqual(L["note"], "Your best one got 12 reactions. Your posts usually get about 2.")
        week[0]["engagement"]["likes"] = 4
        self.assertEqual(R.lines(R.summary(R.own_posts(old + week), date(2026, 12, 27)))["note"], "")

    def test_a_profile_that_cannot_be_read_is_not_an_empty_week(self):
        with patch.dict("os.environ", {"FIRECRAWL_API_KEY": "x"}), patch.object(R.time, "sleep"):
            for reply in (SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {"data": {"alexandria": {"error": "down"}}}),
                          SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {"data": {"alexandria": [{"data": {"elements": []}}]}})):
                with patch.object(R.requests, "post", return_value=reply):
                    self.assertIsNone(R.fetch("https://www.linkedin.com/in/x"))
            with patch.object(R.requests, "post", side_effect=OSError):
                self.assertIsNone(R.fetch("https://www.linkedin.com/in/x"))
        self.assertIsNone(R.fetch(""))


class WeeklyEmailTests(unittest.TestCase):
    company = {"id": "c", "name": "Asha Rao", "post_days": [1, 3, 5], "approval_mode": True}

    def test_results_come_first_and_the_ask_stays(self):
        w = R.summary(R.own_posts([li_row(1, "2026-12-22T05:00:00Z", "<b>Hi</b> & bye.\nMore", 6, 1)]), date(2026, 12, 27))
        subject, text, html = capture.weekly_email(self.company, "https://voyce.co.in/capture/t", w)
        self.assertEqual(subject, "Your week on LinkedIn: 1 post, 6 reactions")
        self.assertIn("&lt;b&gt;Hi&lt;/b&gt; &amp; bye.", html)
        self.assertNotIn("<p style=\"font-size:15px;line-height:1.55;color:#333;margin:0 0 14px;\"><table", html)
        self.assertIn("Tuesday's post", text)   # their first posting day, not always Monday
        self.assertIn("https://voyce.co.in/capture/t", text)

    def test_a_low_week_has_no_number_in_the_subject(self):
        w = R.summary(R.own_posts([li_row(1, "2026-12-22T05:00:00Z", likes=1)]), date(2026, 12, 27))
        self.assertEqual(capture.weekly_email(self.company, "u", w)[0], "Your week on LinkedIn, 20 to 26 December")

    def test_no_results_is_the_ask_alone(self):
        for w in (None, {"posts": []}):
            subject, text, _ = capture.weekly_email(self.company, "u", w)
            self.assertEqual(subject, "What happened this week? (2 minutes, for Tuesday's post)")
            self.assertNotIn("reaction", text)

    def test_no_approval_promise_when_posts_go_out_by_themselves(self):
        w = R.summary(R.own_posts([li_row(1, "2026-12-22T05:00:00Z")]), date(2026, 12, 27))
        for week in (w, None):
            self.assertIn("until you approve it", capture.weekly_email(self.company, "u", week)[1])
            self.assertNotIn("until you approve it", capture.weekly_email({**self.company, "approval_mode": False}, "u", week)[1])

    def test_the_name_they_go_by(self):
        self.assertEqual(capture._first_name({"name": "Baba Sam", "call_name": "Sam"}), "Sam")
        self.assertEqual(capture._first_name({"name": "Asha Rao"}), "Asha")
        self.assertEqual(capture._first_name({}), "")


class LogTests(unittest.TestCase):
    def test_a_post_on_record_is_finished_not_written_twice(self):
        log = MagicMock()
        log.insert_one.return_value.inserted_id = "row"
        with patch.object(autonomous.db, "post_log", log):
            row = autonomous._append_log({"status": "delivery_unknown"})
            log.replace_one.return_value.matched_count = 1
            self.assertEqual(autonomous._append_log({"status": "posted"}, row), "row")
            self.assertEqual(log.insert_one.call_count, 1)
            log.replace_one.assert_called_once_with({"_id": "row"}, {"status": "posted"})

    def test_the_record_comes_before_linkedin(self):
        import inspect
        src = inspect.getsource(autonomous._run_for_company)
        before, after = src.index('"status": "delivery_unknown"'), src.index("result = _publish_payload(")
        self.assertLess(before, after)
        self.assertLess(src.index("_append_log(log_entry, log_row)", after), src.index("instagram_version.for_draft", after))


if __name__ == "__main__":
    unittest.main()
