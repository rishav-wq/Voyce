import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch
from format_results import summarize


def tracker(images=6, docs=1):
    rows = ["Week,Slot,Content,Format,URL,Age hours,Impressions,Saves,Sends"]
    for i in range(12):
        week, slot = i // 3 + 1, i % 3 + 1
        fmt, saves = ("Single image", images) if (week + slot) % 2 == 0 else ("Document", docs)
        rows.append(f"{week},{slot},topic{slot},{fmt},https://www.linkedin.com/posts/foo-activity-{7300000000000000000+i}-ab,168,1000,{saves},0")
    return "\n".join(rows)


class FormatTests(unittest.TestCase):
    def test_signal(self):
        self.assertEqual(summarize(tracker())["choice"], "list")
        self.assertEqual(summarize(tracker(1, 6))["choice"], "carousel")
        for s in (tracker(1, 1), tracker(1, 0), tracker().rsplit("\n", 1)[0],
                  tracker().replace(",168,", ",48,", 1), tracker().replace("topic1", "other", 1),
                  tracker().replace(",1000,", ",99,", 1), tracker().replace(",6,0", ",0,0", 2)):
            self.assertFalse(summarize(s)["choice"])


    def test_one_breakout_post_pauses_the_recommendation(self):
        for sample in (tracker(1, 0).replace(",1000,1,0", ",1000,15,0", 1),
                       tracker(6, 1).replace(",1000,1,0", ",1000,100,0", 1)):
            r = summarize(sample)
            self.assertTrue(r["concentrated"])
            self.assertEqual(r["choice"], "")
        balanced = summarize(tracker(2, 0).replace(",1000,2,0", ",1000,10,0", 1))
        self.assertEqual((balanced["events"], balanced["image_wins"], balanced["document_wins"]), (20, 6, 0))
        self.assertEqual(balanced["choice"], "list")
        self.assertFalse(balanced["concentrated"])
        self.assertRegex(balanced["imported"], r"^\d{4}-\d{2}-\d{2}$")

    def test_bad_input(self):
        for s in ("", tracker().replace("000001-ab", "000000-ab?tracking=1"),
                  tracker().replace(",6,0", ",6,"), tracker().replace(",6,0", ",-1,0"),
                  tracker().replace(",168,", ",24,"), tracker().replace("1000,", "0,")):
            with self.assertRaises(ValueError):
                summarize(s)

    def test_suggestions_preserve_fit_and_preferences(self):
        from visual_advisor import suggest
        text = "\n".join(f"{i}. Review the order for supplier {i} before approving the date and signing the purchase agreement." for i in range(1, 4))
        p = {"format_results": summarize(tracker())}
        self.assertEqual(suggest(text, {}, False, None)["tile"], "carousel")
        legacy = {"format_results": {"choice": "list"}}
        self.assertEqual(suggest(text, legacy, False, None)["tile"], "carousel")
        self.assertEqual(suggest(text, p, False, None)["tile"], "list")
        self.assertEqual(suggest(text, p, False, lambda *a, **k: {"choice":"post","lines":[0]})["tile"], "post")
        self.assertEqual(suggest("Retention rose from 42% to 53%.", p, False, None)["tile"], "data_chart")
        self.assertNotEqual(suggest(text, dict(p, card_prefer="words"), False, None)["mode"], "profile")

    def test_import_ownership_and_clear(self):
        import main
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        body = dict(profile_id="mine", tracker=tracker())
        with patch.object(main, "_require_user", return_value={"id":"owner"}), \
                patch.object(main, "list_companies", return_value=[{"id":"mine"}]), \
                patch.object(main, "_rate_limit"), patch.object(main.db, "companies") as db:
            url = "/visual/results"
            self.assertEqual(client.post(url, json=dict(body, profile_id="other")).status_code, 404)
            self.assertEqual(client.post(url, json=dict(body, tracker="bad")).status_code, 400)
            db.update_one.assert_not_called()
            expected = summarize(body["tracker"])
            self.assertEqual(client.post(url, json=body).json(), expected)
            query = {"user_id":"owner", "id":"mine"}
            db.update_one.assert_called_once_with(query, {"$set":{"format_results":expected}})
            self.assertEqual(client.delete(url+"?profile_id=mine").status_code, 200)
            db.update_one.assert_called_with(query, {"$unset":{"format_results":""}})
            db.update_one.return_value.matched_count = 0
            self.assertEqual(client.delete(url+"?profile_id=other").status_code, 404)
