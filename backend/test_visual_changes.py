"""Offline regression coverage for changing carousel visuals and fitting radar labels."""
import offline_tests  # noqa: F401
import io
import unittest
from unittest.mock import patch, MagicMock

from PIL import Image
import draft_pictures as pictures
import report_charts


class CaptionTests(unittest.TestCase):
    def test_preserves_facts_and_spacing(self):
        caption = ("Swipe through for the one exception: existing orders keep their price.\r\n"
                   "New orders cost more.\r\n\r\nThe carousel broke.\r\nCheck the slides for dates.")
        self.assertEqual(pictures.drop_slide_lines(caption), caption)
        self.assertEqual(pictures.drop_slide_lines(caption + "\r\nSwipe through!"), caption)

    def test_only_navigation_never_empties_caption(self):
        self.assertEqual(pictures.drop_slide_lines("Swipe through."), "Swipe through.")
        self.assertEqual(pictures.drop_slide_lines("A\n\nSwipe left 👉\n\nB\nSave this carousel."), "A\n\nB")

    def test_saved_versions_and_revision_guard(self):
        draft = dict(status="pending", id="d", company_id="p", user_id="u", format="carousel",
                     post_text="Swipe through.\nDraft copy.", publish_text="Published copy.\nSwipe left.")
        with patch.object(pictures, "db", MagicMock()) as db:
            result = pictures.apply(draft, "none")
            match, update = db.pending_posts.update_one.call_args.args
            self.assertEqual(result["post_text"], "Draft copy.")
            self.assertEqual(update["$set"]["post_text"], "Draft copy.")
            self.assertEqual(update["$set"]["publish_text"], "Published copy.")
            self.assertEqual(match["publish_text"], draft["publish_text"])

    def test_picture_change_keeps_mixed_line(self):
        caption = "Swipe through for the exception: old orders keep their price.\nNew orders cost more."
        draft = dict(status="pending", id="d", company_id="p", user_id="u", format="carousel",
                     post_text=caption, publish_text=caption)
        with patch.object(pictures, "db", MagicMock()) as db:
            pictures.apply(draft, "none")
            update = db.pending_posts.update_one.call_args.args[1]["$set"]
            self.assertNotIn("post_text", update)
            self.assertNotIn("publish_text", update)


class RadarTests(unittest.TestCase):
    def test_accessibility_fits_without_abbreviation(self):
        keys = ["Phone", "Freshness", "Trust", "Conversion", "AI answers",
                "Structure", "Search", "Accessibility", "Speed"]
        raw = "Title: Website checks\nMetric | New | Old\n" + "\n".join(f"{k} | 71 | 36" for k in keys)
        data, _, alt = report_charts.render(raw, "radar")
        self.assertIn("Accessibility 71 and 36", alt)
        self.assertEqual(Image.open(io.BytesIO(data)).size, (1080, 1080))


class CountSlides(unittest.TestCase):
    def test_count_requires_an_explicit_unqualified_whole(self):
        from deck_lines import _count_pair
        text = "Missing files account for 32 of the 72 returns."
        self.assertEqual(_count_pair(dict(text=text)), (32, 72))
        self.assertEqual(_count_pair(dict(text="3 out of 7 orders")), (3, 7))
        self.assertIsNone(_count_pair(dict(text=text, mark="Missing files")))
        for value in ("About 32 of 72 orders", "3 of 2 cases", "0 of 0 orders", "3 of 7 years",
                      "We may account for 3 of 7 orders.", "12 of 20 sales?", "32 returns and 72 sales"):
            self.assertIsNone(_count_pair(dict(text=value)), value)

    def test_one_mark_per_item(self):
        from deck_lines import _count_grid
        draw = MagicMock()
        _count_grid(draw, (32, 72), 80, 737, 920, 1, (255,255,255), (0,0,0), (55,66,77))
        self.assertEqual(draw.ellipse.call_count, 72)
        self.assertEqual(sum(call.kwargs["fill"] is not None for call in draw.ellipse.call_args_list), 32)
        for call in draw.ellipse.call_args_list:
            x,y,right,bottom = call.args[0]
            self.assertTrue(80 <= x < right <= 1000 and 737 <= y < bottom <= 911)

    def test_dense_scatter_retry_resets_labels(self):
        import infographics as charts
        card = charts.Graphic({}, "scatter")
        def plot(head, rows, peak, normal):
            card.alt.append(str(normal))
            if normal > 33:
                raise charts._LabelCollision()
        with patch.object(card, "_scatter", side_effect=plot):
            card.scatter([], [])
        self.assertEqual(card.alt[-1:], ["33"])
        self.assertNotIn("40", card.alt)


class QueueComparisons(unittest.TestCase):
    raw = "Title: Days to close\nStage | April | May\nSign | 9 | 5\nReview | 6 | 4\nDemo | 3 | 2"

    def test_two_periods_use_exact_values(self):
        import daily_formats as daily
        with patch.object(daily.comparison_cards, "from_post") as ai:
            for mode in daily.DATA_PAIRS:
                table = daily.paired_table(self.raw, mode)
                card = daily.render("My caption", {"name": "Alex"}, None, mode, table, "CRM export")
                self.assertEqual(card["kind"], mode)
                self.assertIn("Sign: April 9, May 5", card["alt"])
                self.assertIn("CRM export", card["alt"])
                if mode == "pair_slope":
                    self.assertIn("Scale 2 to 9", card["alt"])
            ai.assert_not_called()

    def test_refuse_incomplete_or_ambiguous_tables(self):
        import daily_formats as daily
        for raw in ("", self.raw.replace("Sign", "demo"), self.raw.replace("9", "-9"),
                    self.raw.replace("April", ""), self.raw + "\nOther | 0 | 1"):
            with self.assertRaises(ValueError):
                daily.paired_table(raw, "pair_data")


class IdeaEvidence(unittest.TestCase):
    def test_check_includes_conclusion(self):
        import carousel as C
        post = "Starting claim. " + "background " * 90 + "The buyer never signed."
        with patch.object(C, "_checked_image", return_value=None) as check:
            C._concept_image(dict(post_text=post, concept_look="still", image_concept="An unsigned form",
                                  card_headline="The buyer never signed."), {}, {"bg": (255,255,255), "ink": (15,25,35), "accent": (30,65,130)}, "")
        prompt = check.call_args.args[1]
        self.assertIn("Starting claim.", prompt)
        self.assertIn("The buyer never signed.", prompt.split("POST EXCERPT")[-1])
        self.assertNotIn(post, prompt)

    def test_wrong_scene_requires_a_new_composition(self):
        import carousel as C
        data = io.BytesIO()
        Image.new("RGB", (40,50)).save(data, "PNG")
        for ok in (True, False):
            with patch("llm.generate_image", return_value=data.getvalue()) as draw, patch("llm.look_json") as judge:
                judge.side_effect = [dict(ok=ok, connected=False, fix="keep the scene"),
                                     dict(ok=True, connected=True, visual_evidence="An empty signature line.")]
                self.assertIsNotNone(C._checked_image("scene", "check", concept_review=True))
                self.assertEqual(draw.call_count, 2)
                self.assertNotIn("edit", draw.call_args.kwargs)
                self.assertIn("cause and its consequence", draw.call_args.args[0])


class ScenePlanning(unittest.TestCase):
    def test_specific_evidence_beats_generic_photo(self):
        import carousel as C
        source = "Sealed cartons pile up at the label printer."
        first = dict(card_headline="The label printer is the constraint.", source_anchor="label printer",
                     image_words=[], image_concept="An empty warehouse with concrete flooring.",
                     alt_text="A warehouse", concept_shot="sequence", post_text=source)
        other = dict(first, image_concept="Sealed cartons crowd one label printer.",
                     alt_text="Cartons waiting at the printer")
        first["alternative"] = other
        result = C._choose_concept_plan(first, source, {})
        self.assertEqual(result["alt_text"], other["alt_text"])
        self.assertEqual(result["post_text"], source)
        # A profile-specific studio treatment is deliberate.
        first["concept_shot"] = "studio"
        self.assertIs(C._choose_concept_plan(first, source, {}), first)

    def test_same_label_is_requested_once(self):
        import carousel as C
        plan = dict(image_words=["Full", " FULL ", "full"], image_concept="A bin marked Full.")
        C._ground_shot_labels(plan, "The bin was full.")
        self.assertEqual(plan["image_words"], ["Full"])

    def test_scene_directions(self):
        import carousel as C
        for shot, instruction in (("detail", "side light"), ("workbench", "active control"),
                                  ("sequence", "upstream and downstream")):
            plan = dict(concept_shot=shot, image_concept="A test subject", image_words=[])
            prompt = C._location_prompt(plan, {"accent": (0,40,80)}, "")
            self.assertIn(instruction, prompt)
            self.assertIn("No lettering", prompt)
            self.assertNotIn("6 percent", prompt)


class ManualQueue(unittest.TestCase):
    def test_manual_card_validation(self):
        import daily_formats as daily
        for mode, copy in (("quote_card", "x"*141), ("note_card", ""), ("list_card", "One\nTwo"),
                           ("page_card", "No closing line"), ("steps_card", "Title\n1.\n2. Next")):
            with self.assertRaises(ValueError):
                daily.card_copy(copy, mode)
        _, fields = daily.card_copy("Title\n1. One\n2. Two", "steps_card")
        self.assertEqual(fields["dg_items"], ["One", "Two"])

    def test_explicit_ai_confirmation_credit_failure_and_race(self):
        import main
        import daily_formats as daily
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        caption = "A forwarded email is not a handoff."
        draft = dict(status="pending", id="d", company_id="p", user_id="u", format="text",
                     post_text=caption, publish_text=caption)
        def submit(mode, confirmed=True):
            return client.post("/pending/d/visual", json=dict(mode=mode, caption=caption, confirm_ai=confirmed))
        buf = io.BytesIO()
        Image.new("RGB", (108,135)).save(buf, "PNG")
        with patch.object(main, "_require_user", return_value={"id":"u"}), \
             patch.object(main, "_rate_limit"), patch.object(main, "_daily_cap") as cap, \
             patch.object(main.li, "author_for_profile", return_value=None), \
             patch.object(main.auth_module, "get_gen_info") as info, \
             patch.object(main.auth_module, "increment_ai_pics") as charge, \
             patch.object(main.db, "pending_posts") as posts, patch.object(main.db, "post_log"), \
             patch.object(main.db, "companies") as companies, \
             patch("carousel.generate_ai_image_post") as plan, patch("carousel.render_ai_image_png") as render:
            companies.find_one.return_value = {"id":"p", "name":"Sample"}
            posts.find_one.return_value = draft
            info.return_value = {"ai_limit":1, "ai_used":1}
            for mode in daily.AI_CHOICES:
                self.assertEqual(submit(mode, False).status_code, 400)
                self.assertEqual(submit(mode).status_code, 402)
            plan.assert_not_called()
            cap.assert_not_called()
            info.return_value = {"ai_limit":1, "ai_used":0}
            plan.return_value = dict(format="notebook", post_text="Changed")
            render.return_value = buf.getvalue()
            self.assertEqual(submit("notebook").status_code, 400)
            posts.update_one.assert_not_called()
            charge.assert_not_called()
            def draw(fields, company, author, meta):
                self.assertEqual(fields["post_text"], caption)
                meta.update(format=fields["format"])
                return buf.getvalue()
            render.side_effect = draw
            posts.update_one.return_value.matched_count = 0
            self.assertEqual(submit("notebook").status_code, 409)
            charge.assert_not_called()
            posts.update_one.return_value.matched_count = 1
            for mode in daily.AI_CHOICES:
                plan.return_value = dict(format=mode, post_text="Changed")
                response = submit(mode)
                self.assertEqual(response.status_code, 200, response.text[:150])
                self.assertEqual(response.json()["post_text"], caption)
                self.assertEqual(response.json()["picture_format"], mode)
                charge.assert_called_once_with("u")
                charge.reset_mock()

    def test_custom_design_has_priority(self):
        import daily_formats as daily
        with patch("sketch_banner.template_of",return_value="my design"), \
             patch("sketch_banner.make",return_value={"png":b"approved"}), \
             patch("carousel.generate_ai_image_post") as planner:
            self.assertEqual(daily.requested_image("text", {}, None, "concept")["kind"], "sketch_banner")
            planner.assert_not_called()


class FinalRenderChecks(unittest.TestCase):
    def test_two_steps_and_author_emphasis(self):
        import daily_formats as daily
        for mode, text, phrase in (("steps_card", "The handoff\nCall the buyer\nConfirm the date", ""),
                                   ("quote_card", "The dates matter.", "dates"),
                                   ("note_card", "Call the buyer.", "the buyer")):
            exact = daily.card_copy(text, mode, phrase)
            result = daily.render("Original", {"name":"Alex"}, None, mode, exact)
            self.assertEqual(Image.open(io.BytesIO(result["png"])).size, (1080,1350))
            self.assertIn(text.splitlines()[-1],result["alt"])
        with self.assertRaises(ValueError):
            daily.card_copy("Call the buyer.", "note_card", "call the owner")

    def test_preserve_token_order_and_emphasis(self):
        import designs
        lines = [[("when",False),("we",False),("all",False)], [("finally",False),("accept",True)], [("it.",True)]]
        with patch.object(designs, "_line_w", return_value=45):
            result = designs._balance_ending(None, lines, None, 50)
            self.assertEqual([len(line) for line in result], [2,2,2])
            self.assertEqual(sum(lines,[]),sum(result,[]))
            self.assertEqual(designs._balance_ending(None, lines, None, 40),lines)

    def test_overhead_only_for_a_backlog(self):
        import carousel as C
        theme = dict(accent=(20,40,90))
        prompt = C._location_prompt(dict(concept_shot="sequence", image_concept="A queue of parcels."),theme,"")
        self.assertIn("directly overhead", prompt)
        plain = C._location_prompt(dict(concept_shot="sequence", image_concept="A handoff."),theme,"")
        self.assertNotIn("directly overhead", plain)
