import tempfile
import unittest
from pathlib import Path

from quick_commands import CommandAliasRegistry


class TestCommandAliasRegistry(unittest.TestCase):
    def test_register_resolve_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "aliases.json"
            reg = CommandAliasRegistry(db)
            reg.register("s", "/search")
            self.assertEqual(reg.resolve("/s python"), "/search python")
            self.assertEqual(reg.resolve("/unknown arg"), "/unknown arg")

            reg2 = CommandAliasRegistry(db)
            self.assertEqual(reg2.list_aliases(), {"/s": "/search"})

    def test_remove_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = CommandAliasRegistry(Path(tmp) / "aliases.json")
            with self.assertRaises(ValueError):
                reg.register("", "/search")
            with self.assertRaises(ValueError):
                reg.register("/s", "/s")

            reg.register("/b", "/bookmarks")
            self.assertTrue(reg.remove("b"))
            self.assertFalse(reg.remove("b"))
