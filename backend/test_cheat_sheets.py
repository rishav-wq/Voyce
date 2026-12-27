"""Offline regression checks for Write cheat sheets."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch

import cheat_sheets as S


def sample(kind):
    count, width, _ = S.FORMATS[kind]
    rows = [[f"{word} {n}" for word in ["Step", "Action", "Reason"][:width]]
            for n in ["one","two","three","four"][:count]]
    note = "Next action"
    if kind == "timer":
        rows = [[str(i),r[0],r[1]] for i,r in enumerate(rows,1)]
    if kind == "fill":
        rows = [["[Owner] will call [customer].", "Ravi will call Jo."]]
    if kind == "annotate":
        note = "Step one, Step two, Step three."
    source = note+" "+" ".join(" ".join(r) for r in rows)
    if kind == "timer":
        source = " ".join(f"{v} min {a} {b}" for v,a,b in rows)
    if kind == "fill":
        source = rows[0][1]
    return dict(kind=kind,title="A practical guide",note=note,rows=rows),source


class SheetTests(unittest.TestCase):
    def test_formats(self):
        for i,key in enumerate(S.FORMATS):
            with self.subTest(key=key):
                fields,text = sample(key)
                with patch.object(S.C,"generate_json",return_value=fields):
                    data = S.extract(text,"sheet_auto")
                    self.assertEqual(data,S.extract(text,"sheet_"+key))
                co = dict(name="Alex Morgan",brand_color=["#14265b","#eee78d","#137560"][i%3])
                img,alt = S.render(data,co)
                self.assertEqual(img.size,(1080,1350))
                self.assertIn(fields['title'],alt)
                for row in data["rows"]:
                    for value in row:
                        self.assertIn(value,alt)

    def test_duration_copy(self):
        self.assertEqual(S._timed_instruction("2","Take 2 minutes to recall the idea."),"Recall the idea.")
        self.assertEqual(S._timed_instruction("2","Allow 3 minutes to read."),"Allow 3 minutes to read.")

    def test_labels(self):
        self.assertTrue(S.redundant_label("Recall idea", "Recall the idea."))
        self.assertFalse(S.redundant_label("Risk", "What could stop the order?"))
        self.assertFalse(S.redundant_label("Do not share", "Share the result."))

    def test_wrong_counts_and_new_numbers(self):
        for key in S.FORMATS:
            fields,text = sample(key)
            with self.assertRaises(S.CopyError):
                S.validate(dict(fields,rows=fields['rows'][:-1]),text,'sheet_auto')
            with self.assertRaises(S.CopyError):
                S.validate(dict(fields,title="A 72% gain"),text,"sheet_auto")

    def test_wrong_source(self):
        for key in ("annotate","timer","fill","anatomy","rewrite"):
            fields,_ = sample(key)
            with self.assertRaises(S.CopyError):
                S.validate(fields,"Unrelated advice.","sheet_auto")

    def test_duration_must_be_minutes(self):
        fields,text=sample('timer')
        with self.assertRaises(S.CopyError):
            S.validate(fields,text.replace("2 min","2 people"),"sheet_timer")

    def test_highlights_follow_text(self):
        fields,source=sample('annotate')
        with self.assertRaises(S.CopyError):
            S.validate(dict(fields,rows=list(reversed(fields["rows"]))),source,"sheet_annotate")

    def test_template_matches_example(self):
        fields,source=sample("fill")
        template,filled=fields['rows'][0]
        with self.assertRaises(S.CopyError):
            S.validate(dict(fields,rows=[[template.replace("call","email"),filled]]),source,"sheet_fill")

    def test_reject_invalid_style_before_generation(self):
        with patch.object(S.C,"generate_json") as gen:
            with self.assertRaises(S.CopyError):
                S.extract("More detail", "sheet_invalid")
            gen.assert_not_called()

    def test_no_truncation(self):
        fields,_=sample("score")
        with self.assertRaises(S.CopyError):
            S.render(dict(fields,title="W"*120),dict(name="Alex Morgan"))
