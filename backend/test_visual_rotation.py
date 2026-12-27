"""Offline checks for the layout used on screen and the one remembered by Auto."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch, MagicMock

import autonomous as A
import carousel as C
import draft_pictures as DP
import editorial as E
import myth_cards
import teaching_cards as T
import visual_rotation as V


class Rotation(unittest.TestCase):
    company = dict(name="Alex",id="example")
    stages = ["Leads","Discovery","Customers"]

    def test_two_draft_window(self):
        with patch.object(A.db,"post_log") as log:
            log.find.return_value = [
                {"post_format":"text"},
                {"picture_format":"editorial","picture_kind":"list","picture_design":"roadmap"}]
            self.assertEqual(A._recent_kinds("example"),["text","roadmap"])
            args,kwargs = log.find.call_args
            self.assertEqual(args[0]["company_id"],"example")
            self.assertEqual(kwargs["limit"],2)
            self.assertEqual(args[1]["picture_design"],1)
        self.assertEqual(V.key("editorial","list"),"list")
        self.assertEqual(V.key("list_card"),"list")
        self.assertEqual(V.key("diagram","steps"),V.key("editorial","list","steps"))
        self.assertEqual(V.key("your_photo","photo","grid"),"your_photo")

    def test_different_designs_and_repeat(self):
        for recent,expected in [(["roadmap","cosell"],"funnel"),(["roadmap","funnel"],"steps"),
                                (["steps","funnel"],"explainer")]:
            img = T.render({}, "explainer","Sales funnel",self.stages,"Alex","",None,avoid=recent)
            self.assertEqual(img.info["guide_layout"],expected)
            self.assertIn(". ".join(self.stages),img.info["guide_alt"])

    def test_grid_and_hub(self):
        items = ["People","Product","Partners","Purpose"]
        for kind,design in [("framework","hub"),("list","grid")]:
            args = ({},kind,"Four priorities",items,"Alex","",None)
            self.assertEqual(T.render(*args,structure="peers").info["guide_layout"], design)
            img = T.render(*args,structure="peers",avoid=[design])
            self.assertEqual(V.key("editorial","list",img.info["guide_layout"]),"list")
            self.assertIn(". ".join(items),img.info["guide_alt"])

    def test_myth_protections(self):
        company = {"_recent_visuals":["myth:news"]}
        post = dict(mr_myth="Every team needs meetings", mr_reality="Some teams need focus",mr_design="conversation")
        self.assertEqual(myth_cards.choose(post,company),"markup")
        self.assertEqual(myth_cards.choose(post,{"_recent_visuals":["myth:markup"]}),"news")
        self.assertEqual(myth_cards.choose(dict(post,_manual_design=True),company),"conversation")
        self.assertEqual(myth_cards.choose(dict(post,mr_source="Evidence"),company),"news")

    def test_write_history(self):
        profile = dict(self.company,last_picture_format="editorial",last_picture_kind="list",last_picture_design="funnel")
        self.assertEqual(V.recent(profile),("funnel",))
        self.assertEqual(V.recent(dict(profile,_recent_visuals=[])),())
        post = dict(format="note_card",post_shape="mechanism",ex_title="Sales funnel",ex_labels=self.stages)
        with patch.object(C,"CARD_FAMILY_EDITORIAL",True), patch.object(E,"AUTO_ROUTE_V2",True):
            option = C.render_ai_image_options(post,profile)[0]
        self.assertEqual((option["format"],option["kind"],option["design"]),("editorial","list","steps"))

    def test_scene_compositions_in_write_and_daily(self):
        cases = [
            ("Ready to launch?", ["Yes: Ship today.", "No: Fix the issue."],
             "decision:fork", "decision:stacked"),
            ("A new checkout", ["Visible: One click", "Hidden: Payment checks"],
             "iceberg:peak", "iceberg:waterline"),
            ("At the depot", ["Before: The parcel arrived.", "Action: We scanned the barcode.",
                              "After: The truck left."], "storyboard:columns", "storyboard:rows"),
        ]
        for heading, rows, first, second in cases:
            post = dict(format="note_card", post_shape="mechanism", ex_title=heading, ex_labels=rows)
            with self.subTest(scene=first), patch.object(C, "CARD_FAMILY_EDITORIAL", True), \
                    patch.object(E, "AUTO_ROUTE_V2", True), patch.object(C, "_explainer_image") as ai:
                original = C.render_ai_image_options(post, self.company)[0]
                self.assertEqual(original["design"], first)
                history = A._kind_key(original["format"], original["kind"], original["design"])
                self.assertEqual(history, first)
                write = dict(self.company, last_picture_format="editorial", last_picture_kind="list",
                             last_picture_design=first)
                daily = dict(self.company, _recent_visuals=[history, "text"])
                for profile in (write, daily):
                    option = C.render_ai_image_options(post, profile)[0]
                    self.assertEqual(option["design"], second)
                    for row in rows:
                        self.assertIn(row, option["alt"])
                ai.assert_not_called()

    def test_picture_removal_clears_design(self):
        with patch.object(DP,"db",MagicMock()) as db:
            DP.apply({"status":"pending","id":"abc","company_id":"example","user_id":"owner","picture_design":"hub"},"none")
            db.companies.find_one.assert_called_once_with({"id":"example", "user_id":"owner"}, {"_id":0})
            for coll,method in [(db.pending_posts,"update_one"),(db.post_log,"update_many")]:
                update = getattr(coll,method).call_args.args[1]["$set"]
                self.assertEqual(update["picture_design"],"")
                self.assertEqual(update["picture_kind"],"")

    def test_secondary_drawing_does_not_reuse_or_invent(self):
        post = dict(post_shape="mechanism",dg_number="3",dg_items=["First","Second","Third"],dg_title="Work")
        with patch.object(E,"EDITORIAL_JUDGE",False):
            self.assertEqual(A._other_drawing(post,self.company,None,["list"]),(None,{}))
        with patch.object(E,"render") as render:
            self.assertEqual(A._other_drawing(dict(post,post_shape="claim"),self.company,None,[]),(None,{}))
            render.assert_not_called()
