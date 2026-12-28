import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import autonomous as A
import generator as G
import notes as N
import post_results as R


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def note(i, text, kind="experience", used=None, uses=0, source="added", made=90):
    return {"id": f"n{i}", "text": text, "kind": kind, "source": source, "uses": uses or (1 if used is not None else 0),
            "used_at": ago(used) if used is not None else "", "created_at": ago(made)}


SHOP = ("Thirty founders toured a village medical shop that sells a fertility medicine for 500 rupees through an unlikely "
        "distributor. " + "We stood by the counter and listened to the owner explain how it all began there. " * 2)
SHOP2 = ("A village medical shop, a fertility medicine at 500 rupees and an unlikely distributor taught thirty founders pricing. "
         "We stood by the counter and listened to the owner explain how it all began there.")
AIRPORT = ("Istanbul airport opened after eighteen months because suppliers shared one planning board every morning. " +
           "Nobody was allowed to leave until each of them had said out loud what they needed from the others that day. " * 2)


class RestTests(unittest.TestCase):
    def test_a_told_story_rests_and_so_does_its_twin(self):
        c = {"id": "c", "author_notes": [note(1, SHOP, used=2), note(2, SHOP2), note(3, AIRPORT)]}
        self.assertEqual([n["id"] for n in N.rested(c)], ["n3"])
        self.assertEqual(N.pick(c, ("experience",))["id"], "n3")

    def test_it_comes_back_after_its_rest_and_a_point_sooner(self):
        story, point = note(1, SHOP, used=40), note(2, AIRPORT, kind="opinion", used=40)
        self.assertEqual([n["id"] for n in N.rested({"author_notes": [story, point]})], ["n2"])
        self.assertEqual(len(N.rested({"author_notes": [note(1, SHOP, used=61)]})), 1)

    def test_nothing_rested_is_none_not_a_repeat(self):
        c = {"id": "c", "author_notes": [note(1, SHOP, used=2)], "profile_facts": "Twenty years in retail"}
        self.assertIsNone(N.pick(c, ("experience",)))
        self.assertFalse(A.has_story_material(c))
        self.assertTrue(A.has_story_material({"profile_facts": "Twenty years in retail"}))

    def test_a_resting_opinion_is_not_swapped_for_a_story(self):
        c = {"author_notes": [note(1, SHOP, kind="opinion", used=5), note(2, AIRPORT)]}
        self.assertIsNone(N.pick(c, ("opinion",)))
        self.assertEqual(N.pick({"author_notes": [note(2, AIRPORT)]}, ("opinion",))["id"], "n2")   # never gave an opinion

    def test_told_in_a_draft_another_way(self):
        c = {"author_notes": [note(1, SHOP)]}
        self.assertEqual(len(N.rested(c, ["Something else entirely about quarterly planning meetings"])), 1)
        self.assertEqual(N.rested(c, ["Last month thirty founders toured a village shop. " + SHOP2]), [])

    def test_use_it_today_still_wins(self):
        c = {"author_notes": [note(1, SHOP, used=1)], "_force_note_id": "n1"}
        self.assertEqual(N.pick(c)["id"], "n1")

    def test_the_writer_is_told_what_not_to_retell(self):
        text = N.record_block({"author_notes": [note(1, SHOP, used=2), note(2, AIRPORT)]})
        before, after = text.split("ALREADY TOLD")
        self.assertIn("Istanbul", before)
        self.assertNotIn("village medical", before)
        self.assertIn("village", after)
        self.assertIn("village", N.record_block({"author_notes": [note(1, SHOP, used=2)]}, gate=True))   # the fact check sees all


class StoryTypeTests(unittest.TestCase):
    def job(self, notes, phase=""):
        c = {"id": "c", "author_notes": notes, "profile_type": "personal"}
        with patch("capture.fresh_moment", return_value=None), patch.object(A, "phase_for_run", return_value=phase):
            return {A.type_for_job(c, "trust", date(2026, 12, 7) + timedelta(days=7 * i)) for i in range(6)}

    def test_personal_story_needs_something_told_lately(self):
        self.assertNotIn("personal_story", self.job([note(1, SHOP)]))
        self.assertNotIn("personal_story", self.job([note(1, SHOP)], phase="setup"))
        self.assertEqual(self.job([note(1, SHOP, source="capture", made=3)]), {"personal_story"})
        self.assertNotIn("personal_story", self.job([note(1, SHOP, source="capture", made=40)]))

    def test_the_flow_follows_the_same_rule(self):
        rotation = {0: "personal_story", 1: "hot_take"}
        for notes, want in (([note(1, SHOP)], {"hot_take"}),
                            ([note(1, SHOP, source="weekly", made=2)], {"personal_story", "hot_take"})):
            c = {"id": "c", "author_notes": notes, "profile_type": "personal", "post_days": [0, 2, 4]}
            self.assertEqual({A.flow_type(c, date(2026, 12, 7) + timedelta(days=i), rotation) for i in (0, 2, 4, 7, 9)}, want)


def post(likes, text="word " * 60, days=30, **extra):
    return {"id": "1", "text": text, "reactions": likes, "comments": 0, "at": ago(days), **extra}


class ToldTests(unittest.TestCase):
    company = {"id": "c", "name": "Asha Rao", "industry": "Leadership coaching", "profile_type": "personal"}

    def test_a_thin_note_is_asked_about_not_padded(self):
        thin = note(1, "22 managers attended our workshop and attrition came down drastically afterwards")
        c = {**self.company, "author_notes": [thin, note(2, AIRPORT, kind="opinion")]}
        self.assertIsNone(N.pick(c, ("experience",), story=True))
        self.assertEqual(N.pick(c, ("experience",))["id"], "n1")   # an advice post may still use it
        self.assertEqual(N.thin(c)["id"], "n1")
        self.assertNotIn("lesson_learned", A.story_types_ready(c))
        self.assertTrue(N.tellable({"kind": "client", "text": "Asha said: \"They made our managers listen to people again\""}))

    def test_a_career_in_dates_is_not_a_story(self):
        cv = "My first job was in 2006 in HR. In 2011 I moved to sales and in 2019 I founded a training company in Thane. " * 2
        self.assertTrue(N.tellable(note(1, cv)))
        self.assertFalse(N.tellable(note(1, cv + "In 2026 I started a marketplace for trainers.")))

    def test_the_length_follows_the_note(self):
        self.assertIn(f"About {2 * len(SHOP.split())} words", A.story_prompt(self.company, note(1, SHOP)))
        self.assertIn("about 90 words", N.prompt_block({"text": "A short point about pricing."}))

    def test_which_posts_are_told(self):
        n = note(1, SHOP)
        self.assertTrue(A.is_told(self.company, n, "lesson_learned"))
        for c, m, t in ((self.company, n, "how_to"), (self.company, None, "lesson_learned"), (self.company, {**n, "kind": "opinion"}, "lesson_learned"),
                        ({**self.company, "_thanks": True}, n, "personal_story"), ({**self.company, "profile_type": "company"}, n, "client_result")):
            self.assertFalse(A.is_told(c, m, t))

    def test_an_invented_he_or_she(self):
        self.assertIn("they", A.told_issue("Our coach ran a session. He has 15 years in the field.", "Our coach has 15 years of experience"))
        self.assertEqual(A.told_issue("Our coach ran a session. She has 15 years.", "Our coach has 15 years, she ran a session"), "")
        self.assertEqual(A.told_issue('The client wrote: "She changed our team."', "The client praised the coach"), "")

    def test_the_shared_ending(self):
        for end in ("Before your next brief goes out, read its first paragraph.", "So before you shortlist, ask each trainer one thing.",
                    "Next time you hire, ask for three names.\n\n#Hiring"):
            self.assertTrue(A.before_next_ending("We ran a workshop.\n\n" + end), end)
        for end in ("They renewed the contract every year since.", "Who took the first bet on you?", "Before COVID we met every week in one room."):
            self.assertFalse(A.before_next_ending("We ran a workshop.\n\n" + end), end)

    def write(self, posts, verdicts):
        c = {**self.company, "id": ""}
        report = {}
        with patch.object(A, "llm_generate", side_effect=posts) as gen, patch.object(A, "_value_gate", side_effect=verdicts) as gate, \
                patch.object(A, "_openings_to_avoid", return_value=[]), patch.object(A, "uncopy", side_effect=lambda p, _c: p):
            out = A._write_told(c, note(1, SHOP), report)
        return out, report, gen, gate

    def test_a_failed_story_is_rewritten_once_with_the_reason(self):
        out, report, gen, gate = self.write(["He sold it there.", "Thirty founders stood in a village shop."],
                                            [{"score": 8, "passes": True, "reason": ""}])
        self.assertEqual((out, report["passed"], report["told"], gate.call_count), ("Thirty founders stood in a village shop.", True, True, 1))
        self.assertIn("he or she", gen.call_args_list[1].args[0])
        self.assertTrue(gate.call_args.kwargs["told"])

    def test_the_better_of_two_failures_is_held(self):
        out, report, *_ = self.write(["First version of it.", "Second version of it."],
                                     [{"score": 6, "passes": False, "reason": "x"}, {"score": 4, "passes": False, "reason": "y"}])
        self.assertEqual((out, report["passed"], report["reason"]), ("First version of it.", False, "x"))


class BestPostTests(unittest.TestCase):
    def test_the_liked_ones_they_wrote_come_first(self):
        posts = [post(3), post(4), post(2), post(5), post(66, "Began raw. " * 30), post(80, voyce=True), post(90, "We’re hiring a chief of staff " * 10),
                 post(50, "Too short"), post(40, days=900), post(24, "A guest lecture. " * 20)]
        self.assertEqual([p["reactions"] for p in R.best_posts(posts)], [66, 24])
        self.assertEqual(R.best_posts([post(9), post(8)]), [])   # too few to say

    def test_they_lead_the_writers_examples_without_doubles(self):
        c = {"best_posts": [{"text": "I began raw. Then life."}], "linkedin_top_posts": ["Pasted one", "I began raw. Then life."]}
        self.assertEqual(G.voice_examples(c), ["I began raw. Then life.", "Pasted one"])
        self.assertEqual(G.voice_examples({"linkedin_top_posts": ["Pasted one"]}), ["Pasted one"])

    def test_a_brief_that_forbids_what_works(self):
        best = [{"text": "So proud of the children today! 🌸"}, {"text": "What a day! 🎉 Who else was there?"}]
        c = {"best_posts": best, "knowledge": "No exclamation marks, no emojis, no \"Let's\"."}
        self.assertEqual(R.brief_conflicts(c), ["emojis", "exclamation marks"])
        self.assertEqual(R.brief_conflicts({**c, "knowledge": "Keep it short."}), [])


if __name__ == "__main__":
    unittest.main()
