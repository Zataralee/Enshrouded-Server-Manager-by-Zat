import io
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

    def test_binary_save_upload_download_and_replace(self):
        saves = "Bellwright/Saved/SaveGames"
        (self.root / saves).mkdir()
        data = b"\x00\xffBellwright"
        bellwright_files.upload(self.root, saves, "World_auto.sav", io.BytesIO(data), len(data))
        source, size, name = bellwright_files.open_download(self.root, saves + "/World_auto.sav")
        with source:
            self.assertEqual(data, source.read())
        self.assertEqual((len(data), "World_auto.sav"), (size, name))
        with self.assertRaises(FileExistsError):
            bellwright_files.upload(self.root, saves, name, io.BytesIO(data), len(data))
        with self.assertRaises(ValueError):
            bellwright_files.upload(self.root, saves, name, io.BytesIO(b"x"), 2, replace=True)
        self.assertEqual(data, (self.root / saves / name).read_bytes())
        bellwright_files.upload(self.root, saves, name, io.BytesIO(b"new"), 3, replace=True)
        self.assertEqual(b"new", (self.root / saves / name).read_bytes())
        for filename in ("../World_auto.sav", "ServerIdentity.sav", "plugin.dll", "World.sav:stream"):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                bellwright_files.upload(self.root, saves, filename, io.BytesIO(data), len(data))
