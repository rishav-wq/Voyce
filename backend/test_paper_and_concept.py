import offline_tests  # noqa: F401
import io
import unittest
from unittest.mock import patch

from PIL import Image
import carousel as C
import designs


class PaperAndConcept(unittest.TestCase):
    def test_complete_claim_survives_old_word_limits(self):
        for fmt, n in [("page_card", 17), ("note_card", 31)]:
            line = " ".join(["we"]*(n-1)+["stopped."])
            content = dict(format=fmt, forced=True, card_headline=line, page_setup="The call ended.")
            with patch.object(designs, fmt, wraps=getattr(designs, fmt)) as render:
                meta = {}
                C.render_ai_image_png(content, {"name":"Alex"}, theme="light", meta=meta)
                self.assertEqual(meta["format"], fmt)
                self.assertIn(line, render.call_args.args)

    def test_note_only_marks_the_requested_phrase(self):
        with patch.object(designs, "_wobble") as underline:
            designs.note_card((12,45,112), "We ask once. We ask again.", "ask again", surface="white")
            self.assertEqual(underline.call_count, 1)

    def test_handwritten_turn_and_single_highlight(self):
        sentence = "Don’t tell me to listen more. Show me the question I missed."
        for surface in ("paper", "white", "dark"):
            with patch.object(designs, "_hand_words", wraps=designs._hand_words) as draw:
                designs.note_card((24,63,144), sentence, "question I missed", "Asha", surface)
            lines = [call.args for call in draw.call_args_list]
            self.assertEqual(" ".join(w for ln in lines for w in ln[1]), sentence)
            self.assertEqual([ln[1] for ln in lines if any(ln[7])], [["question", "I", "missed."]])
            self.assertTrue(any(ln[1][0] == "Show" for ln in lines))

    def test_comparison_keeps_qualifiers_and_row_order(self):
        rows = ["Only count a deal when the customer signs the agreement.", "Ask again"]
        self.assertEqual(C._comparison_side(rows, "compare"), rows)
        self.assertEqual(C._comparison_side(["First", "", "Third"], "compare"), [])

    def test_comparison_preserves_long_headers_and_unpaired_rows(self):
        content = dict(diagram_kind="compare", dg_title="Call coaching",
                       dg_left_head="From the call recording", dg_right_head="From memory",
                       dg_left=["Check the timing", "Listen again", "Review the next call"],
                       dg_right=["Discuss the call", "Ask the seller"])
        with patch.object(designs, "_write", wraps=designs._write) as write:
            self.assertTrue(C.render_diagram_png(content, {"name":"Alex"}, theme="light"))
        drawn = [call.args[1] for call in write.call_args_list]
        for item in content["dg_left"] + content["dg_right"] + [content["dg_left_head"]]:
            self.assertIn(item, drawn)

    def test_uncertainty_is_distinct_from_inability(self):
        source = "On Friday, nobody knew who could sign."
        self.assertEqual(C._preserve_uncertain_owner("Nobody could sign.",source),
                         "Nobody knew who could sign.")
        for text in ("Nobody could attend.", "Nobody knew who could sign."):
            self.assertEqual(C._preserve_uncertain_owner(text,source),text)
        both = source+" Nobody could sign."
        self.assertEqual(C._preserve_uncertain_owner(both,both),both)

    def test_concrete_sentence_can_replace_two_short_fragments(self):
        source = "The approval matrix named groups. Nobody knew who could sign."
        short = dict(line="The approval matrix named groups, not who could sign.",
                     evidence=source,anchor="approval matrix")
        plan = dict(card_headline="Every row named a group. Nobody knew who could sign.", short_headline=short)
        self.assertEqual(C._choose_concept_plan(plan,source,{})["card_headline"],short["line"])

    def test_short_headline_keeps_the_selected_scene(self):
        source = "When a pricing exception landed on Friday, nobody knew who could sign."
        short = dict(line="Nobody knew who could approve the pricing exception.",
                     anchor="pricing exception", evidence=source, emphasis="the pricing exception.")
        plan = dict(card_headline="On Friday we got a pricing exception and nobody knew who could sign.",
                    card_emphasis="Friday", short_headline=short, image_concept="One unsigned request",
                    post_text="The client had a matrix.", alt_text="An empty signature line.")
        chosen = C._choose_concept_plan(plan,source,{})
        self.assertEqual(chosen["card_headline"],short["line"])
        self.assertEqual(chosen["card_emphasis"],short["emphasis"])
        for key in ("post_text","image_concept","alt_text"):
            self.assertEqual(chosen[key],plan[key])
        invalid = dict(plan,short_headline=dict(short,emphasis="Friday"))
        self.assertEqual(C._choose_concept_plan(invalid,source,{})["card_emphasis"],"")
        for change in (dict(evidence="Nobody signed on Monday."), dict(anchor="the"),
                       dict(line="Every pricing exception could get approved."),
                       dict(line="Nobody could sign 20 pricing exception forms."),
                       dict(line="Nobody could approve the pricing exception...")):
            case = dict(plan, short_headline=dict(short,**change))
            self.assertIs(C._choose_concept_plan(case,source,{}),case)
        duplicate = dict(plan, post_text=short["line"]+"\nHere is what happened.")
        self.assertIs(C._choose_concept_plan(duplicate,source,{}),duplicate)

    def test_short_headline_preserves_conditions_and_concise_originals(self):
        source = "The review may delay launch."
        short = dict(line="The review delays launch.", anchor="review", evidence=source)
        plan = dict(card_headline="Our team may have to delay the launch until the review ends.",
                    short_headline=short)
        self.assertIs(C._choose_concept_plan(plan,source,{}),plan)
        brief = dict(plan,card_headline="Our review may delay the launch.",
                     short_headline=dict(short,line=source))
        self.assertIs(C._choose_concept_plan(brief,source,{}),brief)

    def test_concept_switch_keeps_all_visual_fields_together(self):
        source = "The approval matrix did not name an approver for the pricing exception."
        alternate = dict(card_headline="Who approves the pricing exception?",
                         source_anchor="pricing exception", image_words=["Approver"],
                         image_concept="An empty approval line", alt_text="An unsigned form",
                         concept_shot="detail", reader_artifact="form", post_text="Discard me")
        first = dict(card_headline="The approval matrix", source_anchor="approval matrix",
                     image_words=["Title","Date","Team"], image_concept="A stack of forms",
                     concept_shot="detail", alt_text="Many forms", card_emphasis="matrix",
                     post_text="Original caption", alternative=alternate)
        chosen = C._choose_concept_plan(first,source,{})
        for key in ("card_headline","image_words","image_concept","alt_text","reader_artifact"):
            self.assertEqual(chosen[key],alternate[key])
        self.assertEqual(chosen["post_text"],"Original caption")
        self.assertEqual(chosen["card_emphasis"],"")
        self.assertEqual(first["alt_text"],"Many forms")
        for change in [dict(source_anchor="price"),dict(source_anchor="exceptional"),
                       dict(alt_text=""),dict(image_words=["Approver: Sales leadership"]),dict(image_words=["50%"]),dict(image_words=["a","b","c"]),
                       dict(card_headline="The pricing exception cost $500"),dict(concept_shot="invalid")]:
            original = dict(first,alternative=dict(alternate,**change))
            self.assertIs(C._choose_concept_plan(original,source,{}), original)
        self.assertIs(C._choose_concept_plan(first,source,{"picture_template":"custom"}),first)
        tied = dict(first,image_words=["Team"])
        self.assertIs(C._choose_concept_plan(tied,source,{}),tied)

    def test_unsupported_assignment_is_removed_from_both_scene_and_labels(self):
        plan = dict(image_concept="Form marked Approver: Sales leadership with a signature line.",
                    image_words=["Approver: Sales leadership", "Owner: Alex", "Pricing exception"])
        C._ground_shot_labels(plan, "Alex owns the pricing exception.")
        self.assertEqual(plan["image_words"], ["Owner: Alex", "Pricing exception"])
        self.assertNotIn("Sales leadership", plan["image_concept"])

    def test_legacy_concept_plans_still_work(self):
        for value in (None, [], "invalid", {}, {"image_words":[1]}):
            first = dict(card_headline="Keep me", alternative=value)
            self.assertIs(C._choose_concept_plan(first,"Source",{}),first)

    def test_photo_direction_preserves_profile_and_legacy_choices(self):
        for invalid in (None, "", "studio", "unknown", []):
            self.assertEqual(C._concept_shot(invalid, {}), "studio")
        for profile in ({"picture_style":"Flat, plain paper"}, {"picture_template":"custom"}):
            self.assertEqual(C._concept_shot("detail", profile), "studio")
        self.assertEqual(C._concept_shot("workbench", {}, "sketch"), "studio")

    def test_no_invented_progress_counter_on_workbench(self):
        plan = dict(image_concept="Sheet headed ‘Step 1 of 10’ beside Import sample project.",
                    image_words=["Step 1 of 10", "Import sample project", "12 fields"])
        C._ground_shot_labels(plan, "Replace 12 fields with one click.")
        self.assertEqual(plan["image_words"], ["Import sample project", "12 fields"])
        self.assertNotIn("Step 1", plan["image_concept"])
        self.assertIn("Import sample project", plan["image_concept"])

    def test_first_shot_framing_leaves_profile_rotation_in_charge(self):
        for shot, layout in (("sequence","poster"), ("workbench","classic"), ("detail","editorial")):
            self.assertEqual(C._concept_layout({"concept_shot":shot}, {}),layout)
            self.assertEqual(C._concept_layout({"concept_shot":shot}, {"concept_layout":"classic"}),"editorial")

    def test_location_review_uses_photo_and_no_extra_metaphor(self):
        for shot in ("detail", "workbench", "sequence"):
            post = dict(concept_shot=shot, image_concept="A torn parcel on a conveyor.",
                        image_words=["RETURNS"], card_headline="Inspect the return.",
                        metaphor_concept="Unrelated studio picture", concept_look="still")
            with patch.object(C, "_checked_image", return_value=None) as check:
                self.assertIsNone(C._concept_image(post, {}, C._ed_theme("light"), "Alex"))
                check.assert_called_once()
                self.assertEqual(check.call_args.kwargs["ratio"], "4:3")
                prompt, review = check.call_args.args
                self.assertIn(C._LOCATION_SHOTS[shot], prompt)
                self.assertIn("RETURNS", prompt)
                self.assertIn("real working environment", review)
                self.assertNotIn("Unrelated studio picture", prompt)
                self.assertNotIn("concept_layout", post)

    def test_caption_never_covers_a_location_photo(self):
        photo = Image.new("RGB", (1080,810), (19,70,101))
        theme = dict(C._ed_theme("light"), mark="text")
        with patch.object(C, "_SCALE", 1):
            for layout in C._CONCEPT_LAYOUTS:
                post = dict(concept_shot="workbench", concept_layout=layout,
                            card_headline="The work starts here.")
                card = C._letter_concept(photo, post, theme, "Alex")
                y = 0 if layout=="poster" else 540
                self.assertEqual(card.crop((0,y,1080,y+810)).tobytes(), photo.tobytes())
            with self.assertRaisesRegex(ValueError, "aspect ratio"):
                C._letter_concept(Image.new("RGB",(400,500)),post,theme,"Alex")

    def test_layout_rotation_and_saved_drafts(self):
        for last, expected in zip(C._CONCEPT_LAYOUTS, ("editorial", "poster", "classic")):
            self.assertEqual(C._concept_layout({}, {"concept_layout":last}), expected)
        self.assertEqual(C._concept_layout({"concept_layout":"poster"}, {"concept_layout":"poster"}), "poster")
        self.assertEqual(C._concept_layout({"concept_layout":"unknown"}, None), "editorial")

    def test_concrete_interface_wins_and_only_success_advances_layout(self):
        post = dict(image_concept="Two screens side by side", metaphor_concept="A champagne bottle",
                    card_headline="The first project matters.")
        with patch.object(C, "_checked_image", return_value=None) as check, patch.object(C, "_remember_concept_look") as remember:
            C._concept_image(post, {}, C._ed_theme("light"), "")
            check.assert_called_once()
            self.assertIn("Two screens side by side", check.call_args.args[0])
            self.assertIn("caption band below", check.call_args.args[1])
            self.assertNotIn("concept_layout", post)
            remember.assert_not_called()
            check.return_value = Image.new("RGB", (10,10))
            C._concept_image(post, {}, C._ed_theme("light"), "")
            remember.assert_called_once_with({}, C._next_concept_look({}), "poster")
            self.assertEqual(post["concept_layout"], "poster")

    def test_layouts_keep_subject_and_brand_face(self):
        scene = Image.new("RGB", (1080,1350), "white")
        scene.paste((0,100,20), (300,580,780,1200))
        theme = dict(C._ed_theme("light"), mark="text")
        with patch.object(C, "_SCALE", 1), patch.object(C, "_display_font", wraps=C._display_font) as face:
            for layout in C._CONCEPT_LAYOUTS:
                card = C._letter_concept(scene, dict(card_headline="See the whole queue.", concept_layout=layout),
                                         theme, "Alex", "montserrat")
                self.assertEqual(card.size, scene.size)
                self.assertEqual(face.call_args.args[1], "montserrat")
                self.assertEqual(card.getpixel((540, 260 if layout == "poster" else 840)), (0,100,20))
                if layout == "poster":
                    self.assertEqual(card.getpixel((10,1330)), theme["ink"])

    def test_idea_balances_short_endings_at_phone_size(self):
        content = {"card_headline":"Your returns count as stock. Nobody's checked the zip."}
        with patch.object(C, "_SCALE", 1), patch.object(C, "_ed_draw_marked", return_value=250) as draw:
            C._letter_concept(Image.new("RGB",(1080,1350),"white"), content, {}, "")
        self.assertEqual(draw.call_count, 2)
        for call in draw.call_args_list:
            ctx, text, font, _, _, width = call.args[:6]
            lines = C._wrap(ctx, text, font, width)
            self.assertGreaterEqual(len(lines[-1].split()), 2)

    def test_idea_rejects_unfit_headline_instead_of_overprinting(self):
        with patch.object(C, "_SCALE", 1):
            with self.assertRaisesRegex(ValueError, "Headline does not fit"):
                C._letter_concept(Image.new("RGB",(1080,1350),"white"),
                                  {"card_headline":"Too many words " * 40}, {}, "")

    def test_idea_needs_visible_evidence_only_for_concepts(self):
        data = io.BytesIO()
        Image.new("RGB", (40,50)).save(data, "PNG")
        with patch("llm.generate_image", return_value=data.getvalue()), patch("llm.look_json") as judge:
            judge.return_value = {"ok": True}
            self.assertIsNotNone(C._checked_image("scene", "check"))
            for result in [{"ok":True}, {"ok":True,"connected":False},
                           {"ok":True,"connected":True,"visual_evidence":" "}]:
                judge.return_value = result
                self.assertIsNone(C._checked_image("scene", "check", quick=True, concept_review=True))
            judge.return_value = dict(ok=True, connected=True, visual_evidence="The recording stops at the buyer’s question.")
            self.assertIsNotNone(C._checked_image("scene", "check", concept_review=True))
            self.assertIn("visual_evidence", judge.call_args.kwargs["system"])
