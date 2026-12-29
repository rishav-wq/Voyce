import offline_tests  # noqa: F401
import io
import unittest
from unittest.mock import patch
from PIL import Image

import daily_formats as D

ROAD = """Four steps to a clean handoff
1. Brief: Write the buyer's goal.
2. Owner: Name the decision maker.
3. Date: Set the review date.
4. Recap: Confirm the next call."""
CHECK = """Four checks before signing
1. Price: Does the price include tax?
2. Date: Is delivery confirmed?
3. Owner: Who will sign?
4. Support: Is support included?
Confirm the scope in writing."""
SCORE = """Is the brief ready?
- Is there a named buyer?
- Do we have a deadline?
- Can the team deliver?
- Has the sponsor agreed?"""
EDIT = 'I replaced "Can we talk?" with "Can we review the quote on Friday?"'
STORY = """Two prices at checkout
Before: The cart showed the old price.
Action: We checked the price tag.
After: The receipt matched the shelf price."""

PROFILE = {"id":"p", "user_id":"u", "name":"Test"}
DATA = "Title: Orders by region\nNorth: 24\nSouth: 31"


class DailyLayouts(unittest.TestCase):
    def test_exact_layouts_need_no_model_or_picture_credit(self):
        with patch("carousel.generate_json", side_effect=AssertionError("Unexpected model call")):
            for text, kind in [(ROAD, "sheet_roadmap"), (CHECK, "sheet_check"), (SCORE, "sheet_score"),
                               (EDIT, "pair_edit"), (STORY, "storyboard"), (DATA, "bars"),
                               ("Before: Ask for a call.\nAfter: Pick a review date.", "pair_editorial")]:
                with self.subTest(kind=kind):
                    result = D.automatic(text, PROFILE, [], lambda: None)
                    self.assertEqual(result["kind"], kind)
                    self.assertTrue(result["alt"])
                    self.assertEqual(Image.open(io.BytesIO(result["png"])).width, 1080)

    def test_skips_repeats_preferences_and_insufficient_copy(self):
        for text, recent in [(ROAD,"cheat_sheet"), (EDIT,"compare"), (STORY,"storyboard")]:
            self.assertIsNone(D.automatic(text, PROFILE, [recent], lambda: None))
            self.assertIsNone(D.automatic(text, dict(PROFILE, card_prefer="words"), [], lambda: None))
        for text in ("One unsupported number 42", DATA + "%", ROAD + "\n5. Sign: Sign it.",
                     "Title: Orders\nNorth: 1\nNorth: 2", CHECK.rsplit("\n",1)[0]):
            self.assertIsNone(D.structured(text), text)

    def test_queue_menu_ids_are_unique(self):
        # 28 Dec 2026: two boxes shared the name dp-photos, so the author's own photos were drawn into the hidden one
        from collections import Counter
        from pathlib import Path
        import re
        for page in ("dashboard.html", "index.html", "onboarding.html"):
            html = (Path(__file__).resolve().parents[1]/"frontend"/page).read_text(encoding="utf8")
            ids = Counter(re.findall(r'<[a-z][^>]*\sid="([^"$`{]+)"', html))
            self.assertEqual([k for k, n in ids.items() if n > 1 and k.startswith("dp-")], [], page)

    TABLE = dict(title="Two ways to brief", left="By call", right="In writing",
                 rows=[["Speed", "Same day", "Two days"], ["Record", "None", "Kept"], ["Best for", "Small jobs", "Big jobs"]])
    LIST = dict(kind="check", title="Is the brief ready?", note="Fix each gap before the call.",
                rows=[["Buyer", "Is there a named person?"], ["Date", "Is the deadline agreed?"],
                      ["Owner", "Can one person decide?"], ["Money", "Has the sponsor agreed?"]])

    def test_teaching_drafts_get_a_checked_card(self):
        def go(shape, kind="", recent=(), last=None, reply=None, ok=True):
            # a list asks for the checklist with examples first (worked_guide); this post has none, so the simpler sheet
            first = [{}] if shape == "list" else []
            with patch("carousel.generate_json", side_effect=[*first, reply, {"ok": ok, "why": "x"}]) as ask:
                got = D.teaching("A post about briefs.", PROFILE, kind, shape, list(recent), last or {}, lambda: None)
            return got, ask.call_count
        got, calls = go("contrast", reply=dict(self.TABLE))
        self.assertEqual((got["kind"], got["format"], got["band"], calls), ("pair_matrix", "compare", "dark", 2))
        got, _ = go("list", reply=dict(self.LIST), last={"band": "dark"})   # never two dark pages running
        self.assertEqual((got["kind"], got["band"]), ("sheet_check", "paper"))
        self.assertIsNone(go("list", reply=dict(self.LIST), ok=False)[0])   # not said by the post: the usual picture
        self.assertIsNone(go("list", reply={})[0])
        for shape, recent, last in [("contrast", ["compare"], {}), ("contrast", [], {"compare": "pair_matrix"}),
                                    ("list", ["text", "cheat_sheet"], {}), ("claim", [], {}), ("moment", [], {})]:
            self.assertEqual(go(shape, recent=recent, last=last), (None, 0), (shape, recent, last))

    def test_checklists_can_be_ticked_and_fit(self):
        import cheat_sheets as S
        bad = {**self.LIST, "rows": [["Buyer", "Who is the buyer?"], *self.LIST["rows"][1:]]}
        with patch("carousel.generate_json", side_effect=[bad, dict(self.LIST)]) as ask:
            fields, _, _ = S.make("A post about briefs.", "sheet_auto", PROFILE, avoid="worked")
        self.assertEqual((ask.call_count, S.not_tickable(fields)), (2, []))
        long = {**self.LIST, "rows": [["Buyer", "Is there one named person " * 9 + "?"], *self.LIST["rows"][1:]]}
        with patch("carousel.generate_json", side_effect=[long, dict(self.LIST)]):   # shortened once, not an error
            self.assertEqual(S.make("A post about briefs.", "sheet_check", PROFILE)[0]["rows"], self.LIST["rows"])
        with patch("carousel.generate_json", return_value=dict(self.LIST)) as ask:   # not the kind they just had
            S.extract("A post about briefs.", "sheet_auto", avoid="score")
        self.assertNotIn("score: ", ask.call_args.kwargs["system"])

    def test_menu_and_backend_agree(self):
        from pathlib import Path
        import re
        html = (Path(__file__).resolve().parents[1]/"frontend"/"dashboard.html").read_text(encoding="utf8")
        select = html.split('id="dp-layout"',1)[1].split("</select>",1)[0]
        menu = set(re.findall('option value="([^"]+)"', select))
        self.assertLessEqual(menu, D.STYLES)   # everything offered can be drawn
        retired = {"quote_card", "note_card", "notebook", "sheet_score", "sheet_flow", "sheet_diagnose", "sheet_lookup", "sheet_pocket",
                   "sheet_radial", "sheet_anatomy", "pair_editorial", "pair_bridge", "myth_conversation", "myth_markup"}
        self.assertEqual(D.STYLES - menu, retired)   # off the menu since 29 Dec 2026; an old draft made with one still redraws
        self.assertNotIn("myth_art", D.STYLES)
        self.assertEqual(D.suggestion(CHECK, PROFILE)["mode"], "sheet_check")

    def test_missing_owner_fails_before_render(self):
        import draft_pictures
        from fastapi import HTTPException
        with patch.object(draft_pictures.db, "companies") as companies:
            with self.assertRaises(HTTPException) as exc:
                draft_pictures.apply(dict(status="pending", id="d", company_id="p"), "none")
            self.assertEqual(exc.exception.status_code, 404)
            companies.find_one.assert_not_called()

    def test_signed_in_draft_switch(self):
        import main
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        pending = dict(id="d", user_id="u", company_id="p", status="pending", format="text", post_text=ROAD)
        url = "/pending/d/visual"
        with patch.object(main, "_require_user", return_value={"id":"u"}), \
             patch.object(main, "_rate_limit"), patch.object(main, "_daily_cap") as cap, \
             patch.object(main.li, "author_for_profile", return_value=None), \
             patch.object(main.db, "pending_posts") as drafts, patch.object(main.db, "post_log") as logs, \
             patch.object(main.db, "companies") as companies:
            companies.find_one.return_value = PROFILE
            drafts.find_one.return_value = None
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(drafts.find_one.call_args.args[0]["user_id"], "u")
            drafts.find_one.return_value = pending
            self.assertEqual(client.get(url).json()["mode"], "sheet_roadmap")
            def make(mode, caption=ROAD, **extra):
                return client.post(url, json=dict(mode=mode, caption=caption, **extra))
            self.assertEqual(make("sheet_roadmap", "older").status_code, 409)
            self.assertEqual(make("myth_art").status_code, 400)
            self.assertEqual(make("chart", chart_data=DATA+"%").status_code, 400)
            drafts.update_one.assert_not_called()
            result = make("chart", chart_data=DATA, chart_source="April report")
            self.assertEqual(result.status_code, 200, result.text[:100])
            query, update = drafts.update_one.call_args.args
            self.assertEqual(query["post_text"], ROAD)
            self.assertEqual(query["user_id"], "u")
            self.assertNotIn("post_text", update["$set"])
            self.assertIn("April report", update["$set"]["alt_text"])
            self.assertTrue(update["$set"]["slide_previews"])
            self.assertEqual(update["$set"]["card_line"], "")
            self.assertEqual(logs.update_many.call_args.args[1]["$set"]["picture_kind"], "bars")
            drafts.update_one.return_value.matched_count = 0
            self.assertEqual(make("sheet_auto").status_code, 409)
            cap.assert_not_called()
            self.assertEqual(logs.update_many.call_count, 1)
            with patch("carousel.generate_json", return_value={}):
                self.assertEqual(make("pair_matrix").status_code, 400)
                cap.assert_called_once()
