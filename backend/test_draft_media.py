"""Media metadata must change with the saved attachment, including on older clients."""
import offline_tests  # noqa: F401
import unittest
from unittest.mock import patch

import write_drafts


class DraftImageTests(unittest.TestCase):
    def test_replace_clear_and_caption_only_edits(self):
        with patch.object(write_drafts.db, "write_drafts") as drafts, \
             patch.object(write_drafts.db, "write_draft_media"), \
             patch.object(write_drafts, "_thumb", return_value="thumb"), \
             patch.object(write_drafts, "_prune"):
            drafts.find_one.return_value = None

            def changes(**body):
                write_drafts.save("author", 123, body)
                return drafts.update_one.call_args.args[1]["$set"]

            meta = dict(alt="Two labels", image_style="pair_photo", image_format="pair", image_upload=False)
            saved = changes(img="png", comparison={"photos":["source"]}, **meta)
            self.assertEqual({k:saved[k] for k in meta}, meta)
            self.assertNotIn("comparison", saved)
            self.assertFalse(meta.keys() & changes(text="Corrected caption").keys())
            self.assertTrue(changes(img="replacement", image_upload=True)["image_upload"])
            for update in [changes(img="new"), changes(img="", **meta)]:
                self.assertFalse(any(update[k] for k in meta))
