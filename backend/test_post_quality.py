"""Offline regressions for the shared Write / Daily final edits."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch

import autonomous
import generator
import llm


class FinalEditTests(unittest.TestCase):
    def test_a_reference_is_never_split_across_paragraphs(self):
        # Neha's live post, 24 Dec 2026: "s.393(1), Sl." and, a paragraph below, "6(iii)"
        text = ("I get this question every week. The answer sits in the new Act. Fees fall under s.393(1), Sl. 6(iii) "
                "(earlier 194J): 10% above the limit. Mr. Rao asked about No. 4 as well. It is due on the 7th.")
        out = autonomous._format_linkedin_post(text)
        for whole in ("Sl. 6(iii)", "Mr. Rao", "No. 4"):
            self.assertIn(whole, out)
        self.assertEqual(len(out.split("\n\n")), 2)
        self.assertEqual(" ".join(out.split()), text)

    def test_short_source_has_no_word_floor(self):
        note = "On Tuesday I asked the supplier for a delivery date. I am waiting for a reply."
        for prompt in (generator.SYSTEM_PROMPT, autonomous._PERSONAL_QUALITY_RULES,
                       autonomous._COMPANY_QUALITY_RULES):
            self.assertNotIn("never stop under 130", prompt)
        self.assertIn("No minimum length", generator.editor_brief({}, note))
        self.assertIn("hypothetical dates", generator.writing_focus(note))

    def test_goals_and_open_questions_survive_editing(self):
        for profile, phrase in (({"goal":"leads"}, "potential buyer"), ({"goal":"network"}, "one specific question"),
                                ({"goal":"authority"}, "last useful detail")):
            self.assertIn(phrase, generator.editor_brief(profile, "A simple note."))
        self.assertIn("specific question", generator.ending_guidance({"goal":"authority"}, "open_question"))
        self.assertEqual(generator.ending_guidance({"goal":"network", "_thanks":True}), "")
        self.assertNotIn("No closing question", generator.narrative_focus(
            "We asked for clarification on Tuesday.", {"profile_type":"company", "goal":"network"}))
        post = "Which part of the review would you keep if the team had time for just one more check?\nThe quote came back."
        with patch.object(generator, "generate") as edit:
            self.assertEqual(generator.fit_first_line(post, {}), post)
            edit.assert_not_called()

    def test_write_and_daily_share_author_preferences(self):
        profile = {"allowed_hooks":["how_to"], "goal":"leads"}
        with patch.object(generator, "generate_json", return_value={}) as draft:
            generator.generate_content("Review a quote.", profile)
        guidance = generator.opening_guidance(profile["allowed_hooks"])
        self.assertIn(guidance, draft.call_args.args[0])
        self.assertIn(guidance, autonomous._hook_guidance(profile["allowed_hooks"]))
        self.assertIn("never invent", guidance.lower())
        self.assertIn("potential buyer", draft.call_args.args[0])
        self.assertIn("documented moment", generator.opening_guidance(["unknown"]))

    def test_hook_can_split_but_must_keep_claim(self):
        body = "\n\nReview time is the measure."
        original = "We plan to test with up to 12 teams next quarter." + body
        split = "We plan a test next quarter.\nUp to 12 teams." + body
        self.assertTrue(generator._opening_only(original, split))
        for edited in ("We tested with up to 12 teams.", "We plan to test with 12 teams.",
                       "We plan to test with up to 12 users.", "We plan to test with up to 11 teams."):
            with self.subTest(edited=edited):
                self.assertFalse(generator._opening_only(original, edited + body))

    def test_other_claim_changes(self):
        for source, edited in (("We didn't win.", "We did win."), ("It may help.", "It helps."),
                               ("We expect 8% growth.", "We got 8% growth."),
                               ("It took 2 days.", "It took 2 hours."),
                               ("At least 10 users, up to 20 users.", "Up to 10 users, at least 20 users."),
                               ("We lost $20.", "We lost $200.")):
            with self.subTest(source=source):
                self.assertFalse(generator._claims_preserved(source, edited))

    def test_bad_trim_does_not_seed_retry(self):
        source = "We plan to test with up to 12 teams. " + "context " * 70
        good = "We plan to test with up to 12 teams. " + "context " * 36
        bad = good.replace("up to ", "")
        with patch.object(generator, "generate", side_effect=[bad, good]) as trim:
            self.assertEqual(generator.fit_length(source, {"knowledge": "never over 50 words"}), good.strip())
            self.assertIn(source, trim.call_args.args[0])

    def test_bad_second_trim_keeps_safe_first_trim(self):
        source = "We have no results. " + "context " * 70
        first = "We have no results. " + "context " * 55
        bad = "We have results. " + "context " * 40
        with patch.object(generator, "generate", side_effect=[first, bad]):
            self.assertEqual(generator.fit_length(source, {"knowledge": "never over 50 words"}), first.strip())

    def test_a_trim_may_drop_facts_but_not_turn_one_round(self):
        """27 Dec 2026 audit: 86% of honest trims were refused, so posts ran past the author's own limit."""
        full = ("We opened in Pune, and we will not go to Delhi before March. It cost \u20b912 lakh. "
                "I didn't call the old clients. That was the mistake.")
        for kept in ("We opened in Pune. It cost \u20b912 lakh. That was the mistake.",
                     "We opened in Pune, and we won't go to Delhi before March.",
                     "It cost \u20b912 lakh. I did not call the old clients."):
            with self.subTest(kept=kept):
                self.assertTrue(generator._trim_safe(full, kept))
        for bad in (full.replace("will not", "will"), full.replace("12 lakh", "21 lakh"),
                    full.replace("March", "May"), full.replace("didn't call", "called")):
            with self.subTest(bad=bad):
                self.assertFalse(generator._trim_safe(full, bad))

    def test_copied_lines_can_be_said_in_fresh_words(self):
        self.assertTrue(generator._reword_safe("We didn't win the bid.", "We lost the bid."))
        self.assertFalse(generator._reword_safe("We did not win the bid.", "We did win the bid."))
        self.assertFalse(generator._reword_safe("We plan to hire 2 people.", "We hired 2 people."))

    def test_editor_is_told_what_is_true_about_the_author(self):
        brief = generator.editor_brief({"name": "Asha", "profile_facts": "Ran the Pune plant for nine years."},
                                       "We received one quote.")
        self.assertIn("Ran the Pune plant", brief)
        self.assertIn("what is known about the author", brief)

    def test_uncopy_cannot_change_units(self):
        source = "It took 3 weeks to get through the queue."
        with patch.object(generator, "lifted_phrases", return_value=[source]), \
             patch.object(generator, "generate", return_value=source.replace("weeks", "hours")):
            self.assertEqual(generator.uncopy(source, {}), source)

    def test_review_feedback_reaches_retry_editor_only(self):
        note = {"id": "case", "text": "We signed the request that afternoon."}
        profile = {"id": "case", "name": "Test", "industry": "Ops", "profile_type": "personal",
                   "_force_note_id": "case"}
        reviews = [{"score": 5, "passes": False, "reason": "Unsupported reaction"},
                   {"score": 8, "passes": True}]
        with patch.object(autonomous.notes_mod, "pick", return_value=note), \
             patch.object(autonomous.notes_mod, "mark_used"), \
             patch.object(autonomous, "llm_generate", return_value=note["text"]) as calls, \
             patch.object(llm, "generate_json", side_effect=reviews):
            autonomous.generate_autonomous_post(profile, "", "lesson_learned", report={})
            self.assertEqual(len(calls.call_args_list), 4)
            for index, call in enumerate(calls.call_args_list):
                self.assertEqual("Unsupported reaction" in call.args[0], index >= 2)

    def test_record_remedy_advisory(self):
        source = "Support tickets: 42\nRefund requests: 18"
        self.assertTrue(generator.count_claim_issue("A shared ID would fix this for good.", source))
        self.assertFalse(generator.count_claim_issue("Check whether a shared ID exists.", source))

    def test_variations_flag_truncation_and_ignore_duplicate_outputs(self):
        import main
        post = "Review queue. " * 135 + "The pilot has not started."
        request = main.VariationsRequest(post=post)
        outputs = [post, None, " First version ", "first  version", "Second version", "Third"]
        with patch.object(main, "_require_user", return_value={"id": "test"}), \
             patch.object(main, "_rate_limit"), patch.object(main, "_daily_cap"), \
             patch.object(main, "_resolve_profile", return_value=None), \
             patch.object(llm, "generate_json", return_value={"variants": outputs}) as writer:
            result = main.generate_variations(request, "test")
            self.assertEqual(result["variants"], ["First version", "Second version"])
            self.assertTrue(result['source_truncated'])
            self.assertNotIn('The pilot has not started.', writer.call_args.args[0])
            self.assertIn(generator.SOURCE_RULES, writer.call_args.args[0])

    def test_voice_samples_exclude_import_metadata(self):
        example = "A supplier changed the packaging for this shipment.\nWhat would you check?"
        profile = {"name": "Test", "industry": "Procurement", "profile_type": "personal",
                   "linkedin_top_posts": [None, {"text": example, "memo": "hidden #private"},
                                          {"memo": "hidden"}, {"text": 18}, " "]}
        self.assertEqual(generator.voice_examples(profile), [example])
        self.assertFalse(generator.uses_hashtags(profile))
        self.assertEqual(generator.past_post_gist(profile["linkedin_top_posts"][1]), " ".join(example.split()))
        self.assertEqual(generator.past_post_gist({"memo": "hidden"}), "")
        self.assertTrue(generator.lifted_phrases(example, profile))
        for prompt in (generator._build_voice_block(profile), autonomous._build_company_brief(profile),
                       autonomous._author_record(profile), generator.editor_brief(profile, "A quote arrived.")):
            self.assertIn("A supplier changed", prompt)
            self.assertNotIn("hidden", prompt)

    def test_voice_cues_are_shared_and_profile_specific(self):
        personal = {"profile_type": "personal", "industry": "Procurement", "name": "Test",
                    "linkedin_top_posts": [f"I saw a missing {word}.\nWhat would you check before signing?"
                                           for word in ("date", "price", "signature")]}
        company = {"profile_type": "company", "tone": "formal", "tone_shift": True,
                   "linkedin_top_posts": [f"Consider each {word} in the signed agreement.\n1. Review terms.\n2. Compare prices."
                                          for word in ("clause", "term", "exception")]}
        cues = generator.voice_guidance(personal)
        self.assertIn("concrete question", cues)
        self.assertNotIn("compact list", cues)
        self.assertNotIn("missing", cues)
        self.assertIn(cues, generator._build_voice_block(personal))
        self.assertIn(cues, autonomous._build_company_brief(personal))
        self.assertIn(cues, generator.editor_brief(personal, "A quote.", "End with a statement."))
        other = generator.voice_guidance(company)
        self.assertIn("compact list", other)
        self.assertIn("tone change", other)
        self.assertNotIn("concrete question", other)

    def test_repeats_and_sparse_examples_do_not_define_a_voice(self):
        post = "I checked the supplier's offer yesterday.\nWhat else would you look for?"
        self.assertFalse(generator._author_opens_long({"linkedin_top_posts": ["long " * 30] * 3}))
        for samples in ([], [post], [post] * 4, [None, {}, " "], "bad import"):
            self.assertEqual(generator.voice_guidance({"linkedin_top_posts": samples}), "")

    def test_late_edits_keep_dates_and_status(self):
        for original, changed in (("We asked on Monday.", "We asked on Friday."),
                                  ("The pilot starts next week.", "The pilot starts this week."),
                                  ("It has not started yet.", "It has not started.")):
            self.assertFalse(generator._claims_preserved(original, changed))

    def test_editor_requires_supplied_evidence(self):
        brief = generator.editor_brief({}, "We received one quote.")
        self.assertIn("attribution in the draft alone", brief)
        self.assertNotIn("widely documented", brief)
        self.assertNotIn("genuinely confident", generator.SYSTEM_PROMPT)

    def test_missing_detail_is_advisory_and_source_specific(self):
        source = "The application omitted the reference number."
        for claim in ("The address was there.", "The number is on the page.", "The application stays in our queue."):
            self.assertTrue(generator.missing_detail_issue(claim, source))
        issue = generator.missing_detail_issue("The fee is listed. It is in our inbox.", source)
        self.assertIn("fee is listed", issue)
        self.assertIn("in our inbox", issue)
        for advice in ("If the address was there, use it.", "The address might be present.",
                       "Was the address listed?", "Check whether a name appears."):
            self.assertFalse(generator.missing_detail_issue(advice, source))
        self.assertFalse(generator.missing_detail_issue("The address was there.", source + " Address included."))

    def test_write_corrects_unverified_detail_once(self):
        source = "The form was missing the renewal date."
        draft = "The fee was listed. The renewal date was missing."
        fixed = "The renewal date was missing."
        with patch.object(generator, "generate_json", return_value={"linkedin_post": draft}), \
             patch.object(generator, "polish_post", side_effect=[draft, fixed]) as polish:
            self.assertEqual(generator.generate_content(source)["linkedin_post"], fixed)
            self.assertEqual(polish.call_count, 2)
            self.assertIn("fee was listed", polish.call_args.kwargs["correction"])

    def test_same_event_can_have_different_structures(self):
        source = "We asked for the missing date. We have no reply yet."
        for kind, expected in (("personal", "connected paragraphs"), ("company", "decision brief")):
            profile = {"profile_type": kind}
            with patch.object(generator, "generate_json", return_value={}) as writer:
                generator.generate_content(source, profile)
                self.assertIn(expected, writer.call_args.args[0])
                self.assertIn(expected, generator.editor_brief(profile, source))

    def test_story_defaults_yield_to_specific_briefs(self):
        source = "I asked for the delivery date."
        profile = {"profile_type": "personal"}
        for instruction in ("Use a checklist.", "End with a question.", "Write three numbered steps."):
            self.assertFalse(generator.narrative_focus(source, profile, instruction))
        for post_type in ("how_to", "listicle", "open_question"):
            self.assertFalse(generator.narrative_focus(source, profile, post_type=post_type))
        for text in ("We need a delivery date.", "I asked for two totals.\nCalls: 42\nVisits: 18"):
            self.assertFalse(generator.narrative_focus(text, profile))
        self.assertFalse(generator.narrative_focus(source, dict(profile, _thanks=True)))

    def test_daily_editor_sees_recent_shape(self):
        note = {"id": "case", "text": "We asked for clarification on Tuesday."}
        profile = {"id": "case", "name": "Test", "industry": "Ops", "profile_type": "personal",
                   "_force_note_id": "case"}
        with patch.object(autonomous.notes_mod, "pick", return_value=note), \
             patch.object(autonomous.notes_mod, "mark_used"), \
             patch.object(autonomous, "_variety_block", return_value="\nAvoid another list today."), \
             patch.object(autonomous, "llm_generate", return_value=note["text"]) as calls, \
             patch.object(llm, "generate_json", return_value={"score": 8, "passes": True}):
            autonomous.generate_autonomous_post(profile, "", "lesson_learned", report={})
            self.assertEqual(calls.call_count, 2)
            for call in calls.call_args_list:
                self.assertIn("Avoid another list today.", call.args[0])
                self.assertIn("connected paragraphs", call.args[0])

    def test_daily_threshold_before_rounding(self):
        for score, passes in ((6.9, False), ("7", True), ("7.5", True), (10.2, False), ("nan", False)):
            with self.subTest(score=score), patch.object(llm, "generate_json",
                    return_value={"score": score, "passes": True}):
                result = autonomous._value_gate("We are testing.", "Engineering")
                self.assertEqual(result["passes"], passes)
                self.assertEqual(result["score"] >= 7, passes)
