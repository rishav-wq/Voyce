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
