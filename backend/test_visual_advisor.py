"""The model can rank supported choices, never generate the evidence."""
import json
import unittest
from unittest.mock import Mock

from visual_advisor import suggest


class AdvisorTests(unittest.TestCase):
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
        self.assertEqual(result["variant"],"hook_highlight")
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
