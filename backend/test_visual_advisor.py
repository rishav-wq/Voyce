"""The model can rank supported choices, never generate the evidence."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import json
import unittest
from unittest.mock import Mock

from visual_advisor import suggest


class AdvisorTests(unittest.TestCase):
    def test_exchange_does_not_need_a_diagram_or_generic_photo(self):
        text = "A quote arrived on Monday.\nWe asked for the date first.\nThen we waited."
        profile = {"profile_type": "personal"}
        self.assertEqual(suggest(text, profile, True, None)["tile"], "post")
        profile["card_prefer"] = "hook_highlight"
        self.assertEqual(suggest(text, profile, True, None)["variant"], "hook_native")   # the marker card was withdrawn

    def test_outcomes_are_not_automatically_wording_edits(self):
        text = "Before: We waited for a full week.\nAfter: The answer came the same day."
        pick = suggest(text, {}, False, Mock(return_value={"choice":"revision","lines":[0,1]}))
        self.assertEqual(pick["variant"], "pair_editorial")
        self.assertEqual(pick["evidence"], text.splitlines())
        self.assertEqual(suggest("Draft: Any news?\nRevised: Who signs next?", {}, False, None)["variant"], "pair_edit")

    def test_related_evidence_must_cover_both_sides(self):
        text = "Myth: Activity creates trust.\nReality: Follow through builds trust."
        for refs in ([0], [1,1]):
            pick = suggest(text, {}, False, Mock(return_value={"choice":"myth", "lines":refs}))
            self.assertEqual(pick["mode"], "rules")
            self.assertEqual(pick["evidence"], text.splitlines())
        self.assertNotEqual(suggest("Is this myth actually true?", {}, False, None)["tile"], "myth")

    def test_different_metrics_sharing_units(self):
        for text, refs in (("Churn was 5%.\nMargin was 22%.", [0,1]),
                           ("Retention rose to 70% and churn fell to 5%.", [0]),
                           ("Response time fell to 2 hours.\nResolution time fell to 7 hours.", [0,1])):
            pick = suggest(text, {}, False, Mock(return_value={"choice":"chart", "lines":refs}))
            self.assertNotEqual(pick["tile"], "data_chart")
        self.assertEqual(suggest("Retention rose from 42% to 53%.", {}, False, None)["tile"], "data_chart")

    def test_auto_explainer_uses_source_not_profile_or_unrelated_scene(self):
        import carousel as C
        from unittest.mock import patch
        source = "Parcel delivery and truck\nContent to repurpose:\nAn index made the database lookup faster."
        plan = dict(format="explainer", post_shape="mechanism", ex_title="Shipping",
                    ex_labels=["Parcel", "Truck"], ex_scene="A parcel inside the truck.",
                    card_headline="An index cut search time.")
        def generate(force=None):
            with patch.object(C, "generate_json", return_value=plan.copy()):
                return C.generate_ai_image_post(source, company={}, has_photos=False, force_format=force)
        rejected = generate()
        self.assertEqual(rejected["format"], "note_card")
        self.assertFalse(rejected["ex_labels"])
        self.assertFalse(rejected["ex_scene"])
        self.assertEqual(generate("explainer")["ex_scene"], plan["ex_scene"])
        plan.update(ex_labels=["Database", "Truck"])
        self.assertFalse(generate()["ex_labels"])
        plan.update(ex_labels=["Old database", "New database"])
        self.assertFalse(generate()["ex_labels"])
        plan.update(ex_title="Faster search", ex_labels=["Database", "Index"],
                    ex_scene="A faster truck carrying parcels.")
        local = generate()
        self.assertTrue(local["_local_explainer"])
        with patch("explainer_art.render") as art:
            self.assertIsNone(C._explainer_image(local, {}))
            art.assert_not_called()
        plan.update(ex_scene="A database with its index highlighted.")
        self.assertEqual(generate()["ex_scene"], plan["ex_scene"])

    def test_goal_is_not_an_observation(self):
        judge = Mock(return_value={"choice": "chart", "lines": [0]})
        for text in ("Our goal is to increase orders from 4 orders to 8 orders.",
                     "If wait time fell from 8 hours to 3 hours, what would change?",
                     "We recorded 20 leads.\nNext month's target is 50 leads."):
            self.assertNotEqual(suggest(text, {}, False, judge)["tile"], "data_chart")

    def test_chart_requires_both_values_in_the_cited_lines(self):
        text = "January: 3 hours\nFebruary: 4 hours\nMarch: 5 days\nApril: 6 days"
        for refs in ([0], [0, 0], [1, 2]):
            pick = suggest(text, {}, False, Mock(return_value={"choice": "chart", "lines": refs}))
            self.assertNotEqual(pick["tile"], "data_chart")
        pick = suggest(text, {}, False, Mock(return_value={"choice": "chart", "lines": [3, 2]}))
        self.assertEqual(pick["evidence"], ["March: 5 days", "April: 6 days"])

    def test_chart_fallback_shows_only_the_direct_comparison(self):
        text = "Wait fell from 3 hours to 1 hour.\nWe saw 4 leads.\nWe saw 9 leads."
        pick = suggest(text, {}, False, None)
        self.assertEqual(pick["evidence"], [text.splitlines()[0]])

    def test_explicit_swap_renders_the_supplied_questions_without_a_model(self):
        import comparison_cards as cc
        line = 'In my last coaching session, I replaced "Any blockers?" with "Which decision is waiting on me?"'
        text = "A question changed the conversation.\n\n" + line
        suggestion = suggest(text, {"profile_type": "personal"}, False, None)
        self.assertEqual(suggestion["variant"], "pair_edit")
        self.assertEqual(suggestion["evidence"], [line])
        from unittest.mock import patch
        with patch.object(cc.C, "generate_json", side_effect=AssertionError):
            pair = cc.from_post(text, "pair_edit")
        self.assertEqual((pair["a"], pair["b"]), ("Any blockers?", "Which decision is waiting on me?"))
        for other in (line + "\n" + line, line.replace("I replaced", "I never replaced"),
                      line.replace("Any blockers?", "Which decision is waiting on me?")):
            self.assertIsNone(cc.quoted_revision(other))

    def test_incidental_stage_and_contrast_do_not_override_main_list(self):
        text = ("At this stage we have a question.\n1. Read the brief\n2. Identify the owner\n"
                "3. Check instead of guessing\n4. Ask about delivery")
        self.assertEqual(suggest(text.replace("Check instead", "Ask instead"), {}, False, None)["tile"], "list")

    def test_reader_and_evidence(self):
        lines = ["How do you handle the handoff?", "First review the plan.", "Then share the result."]
        judge = Mock(return_value={"choice":"diagram","lines":[1,2],"reason":"invented"})
        profile = {"analysis":{"target_audience":"Agency owners"}}
        result = suggest("\n".join(lines),profile,False,judge)
        self.assertEqual(json.loads(judge.call_args.args[0])["audience"],"Agency owners")
        self.assertEqual(result["mode"],"model")
        self.assertEqual(result["evidence"],lines[1:])
        self.assertNotIn("invented",result["reason"])

    def test_bad_choices_do_not_create_evidence(self):
        text = "Myth: More meetings fix a handoff.\nReality: Name the owner."
        for result in [None,{},{"choice":"chart","lines":[0]}, {"choice":"hook","lines":[300]},
                       {"choice":[],"lines":[]},{"choice":"hook","lines":[False]}]:
            pick = suggest(text,{},False,Mock(return_value=result))
            self.assertEqual(pick["tile"],"myth")
            self.assertEqual(pick["mode"],"rules")
        self.assertEqual(suggest(text,{},False,Mock(side_effect=TimeoutError))["tile"],"myth")

    def test_photo_requires_a_documentable_event(self):
        for line in ("I had a question about the forecast.", "We spent two days writing SQL."):
            self.assertNotEqual(suggest(line, {}, True, None)["tile"], "your_photo")
        line = "I hosted a workshop on forecasting."
        self.assertEqual(suggest(line, {}, True, None)["tile"], "your_photo")
        self.assertNotEqual(suggest(line, {"knowledge":"Avoid personal photos."}, True, None)["tile"], "your_photo")

    def test_only_known_goals_go_to_visual_judge(self):
        for goal in ("network", "authority", "leads", "unknown"):
            judge = Mock(return_value=None)
            suggest("I met a prospect at a workshop.", {"goal":goal}, True, judge)
            self.assertEqual(json.loads(judge.call_args.args[0])["goal"], "" if goal=="unknown" else goal)

    def test_photos_are_per_profile(self):
        text = "I met my first client in a railway station."
        self.assertEqual(suggest(text,{},True,None)["tile"],"your_photo")
        self.assertEqual(suggest(text,{},False,None)["tile"],"post")
        for profile in ({"card_prefer":"words"},{"picture_style":"Avoid personal photos."},
                        {"knowledge":"Do not use my pictures."}):
            self.assertEqual(suggest(text,profile,True,None)["tile"],"post")

    def test_author_card_preference(self):
        text = "The best co-sell plan reads like the customer wrote it."
        result = suggest(text,{"card_prefer":"hook_highlight"},False,None)
        self.assertEqual(result["variant"],"hook_native")
        self.assertEqual(result["evidence"],[text])

    def test_numbers_require_matching_units(self):
        for text in ("2024 was different from 2025.","5 hours and 30 leads.", "1. Start\n2. Ask\n3. Listen"):
            self.assertNotEqual(suggest(text,{},False,None)["tile"],"data_chart")
        self.assertEqual(suggest("Time went from 6 hours to 2 hours.",{},False,None)["tile"],"data_chart")

    def test_practical_reference(self):
        text = "Four checks before sending\n1. Verify the date\n2. Verify the name\n3. Read the brief\n4. Confirm the owner"
        self.assertEqual(suggest(text,{},False,None)["variant"],"sheet_check")
        self.assertEqual(suggest(text.replace("Four checks","Four steps").replace("Verify","Read"),{},False,None)["variant"],"sheet_roadmap")

    def test_implicit_contrast_needs_two_citations(self):
        lines = ["Two ways to review a project.", "One team counts every meeting.", "Another checks what the buyer decided."]
        for refs in ([1],[1,1],[1,99],[2,1]):
            result = suggest("\n".join(lines),{},False,Mock(return_value={"choice":"compare","lines":refs}))
            if refs==[2,1]:
                self.assertEqual(result["tile"],"pair")
                self.assertEqual(result["evidence"],lines[1:])
            else:
                self.assertNotEqual(result["tile"],"pair")

    def test_unrelated_percentages_do_not_trigger_fallback_chart(self):
        text = "Our churn was 5%.\nThe target margin was 20%."
        self.assertNotEqual(suggest(text,{},False,None)["tile"],"data_chart")
