"""Whose LinkedIn is this? A title in front of the name must not hide the author's own photo (1 Jan 2027)."""
import unittest
from unittest import mock

import linkedin as li


class NameMatch(unittest.TestCase):
    def test_same(self):
        for a, b in (("Neha Gupta", "CA Neha Gupta"), ("Asha Rao", "Dr. Asha Rao"), ("Prof Dr Asha Rao", "Asha Rao"),
                     ("CA Neha Gupta", "CA Neha Gupta"), ("Anan Zahra", "Anan Zahra K S"), ("AR Rahman", "AR Rahman Khan"),
                     ("Neha Gupta", "Neha Gupta, CA"), ("neha gupta", "CA NEHA GUPTA")):
            self.assertTrue(li._same_person(a, b), (a, b))
            self.assertTrue(li._same_person(b, a), (b, a))

    def test_different(self):
        for a, b in (("Ravichandran V", "Rishav Raj"), ("Neha Gupta", "CA Neha Sharma"), ("Sonia Gupta", "CA Neha Gupta"),
                     ("CA Amit Shah", "CA Neha Gupta"), ("Dr Rao", "Dr Singh"), ("", "CA Neha Gupta"), ("Neha Gupta", "")):
            self.assertFalse(li._same_person(a, b), (a, b))
            self.assertFalse(li._same_person(b, a), (b, a))

    def test_the_card_gets_her_photo_and_a_sample_never_the_owners(self):
        entry = {"access_token": "t", "name": "CA Neha Gupta"}
        with mock.patch.object(li, "_get_token_entry", return_value=entry), \
                mock.patch.object(li, "author_for", return_value={"name": "CA Neha Gupta", "avatar": b"face"}):
            self.assertEqual(li.author_for_profile({"name": "Neha Gupta", "user_id": "u"}, "u").get("avatar"), b"face")
            self.assertEqual(li.author_for_profile({"name": "Sonia Gupta", "user_id": "u"}, "u"), {})


if __name__ == "__main__":
    unittest.main()
