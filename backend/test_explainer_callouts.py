import offline_tests  # noqa: F401  (first: no live database, no network)
import io
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import carousel as C
import explainer_callouts as labels


class Callouts(unittest.TestCase):
    def setUp(self):
        self.page = Image.new("RGB",(1080,1350),"ivory")
        self.points = [[280,450],[740,760]]
        for x,y in self.points:
            ImageDraw.Draw(self.page).ellipse((x-23,y-23,x+23,y+23),fill="navy")
        self.page.info["marker_centers"] = self.points

    def test_find_centers(self):
        centers = labels.locate(self.page,[[290,456],[752,748]],2)
        self.assertEqual(len(centers),2)
        for (x,y,r),(a,b) in zip(centers,self.points):
            self.assertLessEqual(abs(x-a)+abs(y-b),6)
            self.assertTrue(18<=r<=28)

    def test_incomplete_or_ambiguous(self):
        for points in [None,[],[[1,2]],self.points*3,[[True,0],[740,760]],
                       [[280,450],[281,451]],[[440,540],[740,760]], [[280,450],[740,1070]]]:
            with self.subTest(points=points):
                self.assertFalse(labels.locate(self.page,points,2))
        self.assertTrue(labels.crosses((0,0),(20,20),(20,0),(0,20)))

    def test_review_must_confirm_both(self):
        for decision in [None,{},{"accurate":True,"clearer":False},{"accurate":False,"clearer":True},
                         {"accurate":1,"clearer":"yes"},{"accurate":True,"clearer":True}]:
            with patch("llm.look_json",return_value=decision):
                self.assertEqual(labels.prefer_direct(self.page,self.page),
                                 decision=={"accurate":True,"clearer":True})

    def test_only_verified_direct_copy_loses_numbers(self):
        post = dict(format="explainer",forced=True,ex_title="Delivery delays",
                    ex_scene="A queue at a gate",ex_labels=["Queue","Gate"])
        buf = io.BytesIO()
        self.page.crop((0,240,1080,960)).save(buf,"PNG")
        for ok in (True,False):
            meta={}
            with patch("llm.generate_image",return_value=buf.getvalue()) as gen, \
                    patch("llm.look_json",side_effect=[{"ok":True,"markers":self.points},
                                                       {"accurate":ok,"clearer":ok}]) as vision, \
                    patch.object(C,"_craft_score",return_value=9):
                C.render_ai_image_png(post,{"name":"Alex"},meta=meta)
            gen.assert_called_once()
            self.assertEqual(vision.call_count,2)
            self.assertIn("markers",vision.call_args_list[0].kwargs["system"])
            self.assertEqual(meta["design"],"direct_art" if ok else "numbered_art")
            self.assertEqual("1. Queue" in meta["alt"],not ok)

    def test_dense_or_missing_positions_skip_extra_review(self):
        with patch("llm.look_json") as review:
            for values in (["A"]*5,["A"]*6):
                self.assertIs(labels.select(self.page,values,{}),self.page)
            self.page.info.clear()
            self.assertIs(labels.select(self.page,["A","B"],{}),self.page)
            review.assert_not_called()
