"""Write must never substitute a different profile for an explicit selection."""
import unittest
from unittest.mock import patch


class WriteProfileTests(unittest.TestCase):
    def test_only_blank_selection_defaults_to_first(self):
        import main
        with patch.object(main, "list_companies", return_value=[{"id":"first"},{"id":"next"}]):
            self.assertEqual(main._resolve_profile("test")["id"], "first")
            self.assertEqual(main._resolve_profile("test", "next")["id"], "next")
        with patch.object(main, "list_companies", return_value=[]):
            self.assertIsNone(main._resolve_profile("test"))
            with self.assertRaises(main.HTTPException) as err:
                main._resolve_profile("test", "removed")
            self.assertEqual(err.exception.status_code, 404)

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
