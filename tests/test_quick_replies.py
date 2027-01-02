import tempfile
import unittest
from pathlib import Path

from quick_replies import QuickReplyManager


class TestQuickReplyManager(unittest.TestCase):
    def test_add_filter_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "replies.json"
            mgr = QuickReplyManager(db)
            r1 = mgr.add_reply("Greeting", "Hi! How can I help?", category="Support")
            mgr.add_reply("PR Review", "LGTM! Merging now.", category="GitHub")
            self.assertEqual(r1["category"], "support")

            mgr2 = QuickReplyManager(db)
            self.assertEqual(len(mgr2.list_replies()), 2)
            self.assertEqual(len(mgr2.list_replies(category="github")), 1)

    def test_search_delete_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = QuickReplyManager(Path(tmp) / "replies.json")
            with self.assertRaises(ValueError):
                mgr.add_reply("", "Hello")

            entry = mgr.add_reply("Thanks", "Thank you for contributing!", category="wocs")
            self.assertEqual(len(mgr.search_replies("contributing")), 1)
            self.assertTrue(mgr.delete_reply(entry["id"]))
            self.assertFalse(mgr.delete_reply(entry["id"]))
