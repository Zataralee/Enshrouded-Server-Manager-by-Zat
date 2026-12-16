import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "enshrouded_manager"))
import bellwright_files


class BellwrightFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.relative = "Bellwright/Saved/Config/modsettings.json"
        self.config = self.root / self.relative
        self.config.parent.mkdir(parents=True)
        self.config.write_text('{"mods":{}}', encoding="utf-8")

    def test_browse_edit_and_reject_stale_write(self):
        self.assertEqual(bellwright_files.read(self.root, "")["entries"][0]["name"], "Bellwright")
        original = bellwright_files.read(self.root, self.relative)
        updated = bellwright_files.save(self.root, self.relative, original["revision"], '{"mods":{"example":{}}}')
        self.assertNotEqual(updated["revision"], original["revision"])
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            bellwright_files.save(self.root, self.relative, original["revision"], "{}")
        with self.assertRaises(ValueError):
            bellwright_files.save(self.root, self.relative, updated["revision"], "invalid json")

    def test_path_scope_and_read_only_files(self):
        for path in ("../manager_config.json", "C:/somewhere", "Bellwright\\Saved", self.relative + ":stream"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                bellwright_files.read(self.root, path)
        (self.root / "bellwright_server.json").write_text("{}", encoding="utf-8")
        self.assertFalse(bellwright_files.read(self.root, "bellwright_server.json")["editable"])
        os.link(self.config, self.root / "linked.json")
        with self.assertRaises(ValueError):
            bellwright_files.read(self.root, "linked.json")
