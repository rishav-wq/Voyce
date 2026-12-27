"""Write must never substitute a different profile for an explicit selection."""
import offline_tests  # noqa: F401  (first: no live database, no network)
import unittest
from unittest.mock import patch


class WriteProfileTests(unittest.TestCase):
    def test_only_blank_selection_defaults_to_first(self):
        import main
        with patch.object(main, "list_companies", return_value=[{"id":"first"},{"id":"next"}]):
            self.assertEqual(main._resolve_profile("test")["id"], "first")
            self.assertEqual(main._resolve_profile("test", "next")["id"], "next")
        with patch.object(main, "list_companies", return_value=[{"id":"first"}]):
            with self.assertRaises(main.HTTPException) as err:
                main._resolve_profile("test", "removed")
            self.assertEqual(err.exception.status_code, 404)
        with patch.object(main, "list_companies", return_value=[]):   # nothing left to mix it up with
            self.assertIsNone(main._resolve_profile("test"))
            self.assertIsNone(main._resolve_profile("test", "removed"))

    def test_unavailable_profile_stops_before_work_or_charges(self):
        from fastapi.testclient import TestClient
        import main
        client = TestClient(main.app)
        source = dict(input_type="text", content="A supplier quote", profile_id="removed")
        rewrite = dict(post="A supplier quote", profile_id="removed")
        payloads = {
            "/generate":source, "/generate/carousel":source, "/generate/caption":source,
            "/generate/image":dict(source, style="data_chart"),
            "/generate/variations":rewrite, "/generate/hashtags":rewrite,
            "/visual/suggest":dict(post_text="A supplier quote", profile_id="removed"),
            "/render/carousel":dict(content={"deck":"lines"}, profile_id="removed", theme="")
        }
        with patch.object(main, "_require_user", return_value={"id":"test"}), \
                patch.object(main, "list_companies", return_value=[{"id":"first"}]), \
                patch.object(main, "_rate_limit"), patch.object(main, "_daily_cap") as usage, \
                patch.object(main, "process_input") as process, \
                patch.object(main.auth_module, "increment_gens") as charge, \
                patch.object(main, "_remember_write") as history:
            for url, body in payloads.items():
                with self.subTest(url=url):
                    response = client.post(url, json=body)
                    self.assertEqual(response.status_code, 404, response.text[:100])
                    self.assertIn("available profile", response.json()["detail"])
            usage.assert_not_called()
            process.assert_not_called()
            charge.assert_not_called()
            history.assert_not_called()

    def test_rotation_is_scoped_and_reuses_recent_auto_redraws(self):
        from types import SimpleNamespace
        import main
        import infographics
        from unittest.mock import MagicMock

        history = []
        def find(query, projection):
            self.assertEqual(query["user_id"], "user")
            self.assertEqual(query["format"], "storyboard")
            rows = [x for x in reversed(history) if x["profile_id"] == query["profile_id"]]
            cursor = MagicMock()
            cursor.sort.return_value.limit.return_value = rows
            return cursor

        def draw(word, profile="mine", design="auto"):
            raw = (f"Title: Two prices at checkout\nBefore: The cart showed the {word} price.\n"
                   "Action: We checked the price tag.\nAfter: The receipt matched the shelf price.")
            request = SimpleNamespace(scene_design=design, chart_data=raw)
            avoid, meta = main._scene_history("user", profile, "storyboard", request)
            _, _, _, selected = infographics.render_with_design(raw, "storyboard", "", {}, design, avoid)
            meta["scene_design"] = selected
            main._remember_write("user", profile, "image", request, "", fmt="storyboard", scene=meta)
            return selected

        with patch.object(main.db, "write_history") as store:
            store.find.side_effect = find
            store.insert_one.side_effect = history.append
            first = draw("old")
            self.assertEqual(draw("sale", "other"), first)
            second, third = draw("sale"), draw("full")
            self.assertEqual(len({first, second, third}), 3)
            self.assertEqual(draw("old", design="rows"), "rows")
            self.assertEqual(draw("old"), first)
            store.find.side_effect = RuntimeError("history unavailable")
            with self.assertLogs(level="ERROR"):
                self.assertEqual(draw("full"), first)

    def test_visual_suggestions_have_a_daily_cap(self):
        from fastapi.testclient import TestClient
        import main
        stop = main.HTTPException(status_code=429, detail="That's all for today.")
        with patch.object(main, "_require_user", return_value={"id":"test"}), patch.object(main, "_rate_limit"), \
                patch.object(main, "list_companies", return_value=[{"id":"first"}]), \
                patch.object(main, "_daily_cap", side_effect=stop) as cap:
            response = TestClient(main.app).post("/visual/suggest", json=dict(post_text="A supplier quote " * 5, profile_id="first"))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(cap.call_args.args[1], "visuals")
