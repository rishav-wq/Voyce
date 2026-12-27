import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch, MagicMock

import caption_learning as learning
import generator


class LearningTests(unittest.TestCase):
    def test_sparse_profile_length_without_copying(self):
        profile = {"linkedin_top_posts": [("word " * 18) + suffix for suffix in ("alpha", "beta", "gamma")]}
        self.assertIn("19 words", generator.voice_guidance(profile))
        self.assertNotIn("alpha", generator.voice_guidance(profile))

    def test_only_published_patterns_and_minimum_evidence(self):
        db = MagicMock()
        caption = {"post_text":"detail " * 20, "original_text":"detail " * 70 + "why?", "edited":True}
        profile = {"id":"p", "user_id":"u"}
        learning.record(db, profile, caption)
        profile["caption_learning"] = "epoch"
        learning.record(db, profile, dict(caption, post_type="Your post"))
        learning.record(db, profile, {"post_text":"short", "edited":True})
        learning.record(db, profile, dict(caption, edited=False))   # approved as Voyce wrote it
        learning.record(db, profile, dict(caption, post_text="  " + caption["original_text"] + "\n"))
        db.update_one.assert_not_called()
        learning.record(db, profile, caption)
        query, change = db.update_one.call_args.args
        self.assertEqual(query, profile)
        window = change["$push"]["caption_samples"]
        self.assertEqual(window["$slice"], -8)
        samples = window["$each"]
        self.assertEqual(samples, [dict(words=20, question=False, shortened=True, removed_question=True)])
        profile["caption_samples"] = samples * 2
        self.assertEqual(learning.guidance(profile), "")
        profile["caption_samples"].extend(samples)
        cues = generator.voice_guidance(profile)
        self.assertIn("20 words", cues)
        self.assertIn("shortens", cues)
        self.assertIn("removes closing questions", cues)
        profile.pop("caption_learning")
        self.assertEqual(learning.guidance(profile), "")

    def test_switch_and_reset(self):
        import main
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        with patch.object(main, "_require_user", return_value={"id":"owner"}), \
             patch.object(main.db, "companies") as companies:
            companies.find_one.return_value = {"user_id":"other"}
            url = "/voice/learning"
            body = {"profile_id":"p", "enabled":True}
            self.assertEqual(client.put(url, json=body).status_code, 404)
            self.assertEqual(companies.update_one.call_args.args[0]["user_id"], "owner")
            companies.find_one.return_value = {"user_id":"owner"}
            self.assertEqual(client.put(url, json=dict(body, enabled=False)).json(), {"enabled":False, "count":0})
            companies.update_one.assert_called_with({"user_id":"owner","id":"p"},
                                                     {"$unset":{"caption_learning":"","caption_samples":""}})

    def test_profile_save_cannot_restore_cleared_learning(self):
        import company
        before = dict(id="p", user_id="u", name="Old", caption_learning="enabled",
                      caption_samples=[{"words": 24}], format_results={"choice": "list"})
        after = dict(id="p", user_id="u", name="New")
        with patch.object(company.db, "companies") as store:
            store.find_one.side_effect = [before, after]
            self.assertEqual(company.update_company("p", {"name":"New"}), after)
            store.update_one.assert_called_once_with({"id":"p","user_id":"u"}, {"$set":{"name":"New"}})
