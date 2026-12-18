import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "enshrouded_manager"))
from bellwright_mods import ModStore, SERVER_SETTINGS, workshop_id


class BellwrightModsTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.store = ModStore(fixture.name)

    def install(self, files):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for path, content in files.items():
                archive.writestr(path, content)
        size = data.tell()
        data.seek(0)
        return self.store.install(data, size)

    def test_modkit_upload_and_configuration_are_preserved_on_enable_and_disable(self):
        self.assertEqual(self.install({
            "WorkshopId/modinfo.json": '{"folderName":"ExampleMod"}',
            "WorkshopId/ExampleMod.pak": b"fixture",
            "WorkshopId/ExampleMod.utoc": b"fixture",
            "WorkshopId/Settings/settings.json": '{"rate":1}',
        }), "ExampleMod")
        self.assertFalse((self.store.active / "ExampleMod").exists())
        self.assertEqual(self.store.list(), [{"id": "ExampleMod", "name": "ExampleMod", "enabled": False,
                                              "config_files": ["Settings/settings.json"]}])
        self.store.config("ExampleMod", "Settings/settings.json", '{"rate":2}')
        self.store.set_enabled("ExampleMod", True)
        active = self.store.active / "ExampleMod"
        self.assertTrue((active / "ExampleMod.pak").exists())
        self.assertEqual(self.store.config("ExampleMod", "Settings/settings.json"), '{"rate":2}')
        self.store.set_enabled("ExampleMod", False)
        self.assertFalse(active.exists())
        self.assertEqual(self.store.config("ExampleMod", "Settings/settings.json"), '{"rate":2}')

    def test_invalid_archives_leave_no_installed_mod(self):
        base = {"modinfo.json": '{"folderName":"ExampleMod"}', "Mod.pak": b"fixture"}
        for path in ("../escape.ini", "Other/file.dll", "modinfo.JSON", "CON.ini"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.install({**base, path: "fixture"})
        self.assertEqual(self.store.list(), [])

    def test_config_editor_rejects_manifest_and_invalid_json(self):
        self.install({"modinfo.json": '{"folderName":"ExampleMod"}', "Mod.pak": b"fixture", "settings.json": "{}"})
        with self.assertRaises(ValueError):
            self.store.config("ExampleMod", "modinfo.json", "{}")
        with self.assertRaises(ValueError):
            self.store.config("ExampleMod", "settings.json", "invalid")
        self.assertEqual(self.store.config("ExampleMod", "settings.json"), "{}")

    def test_workshop_link_and_direct_folder_install(self):
        self.assertEqual(workshop_id("https://steamcommunity.com/sharedfiles/filedetails/?id=3803595829&l=english"),
                         "3803595829")
        for link in ("https://steamcommunity.com.evil.test/sharedfiles/filedetails/?id=1",
                     "https://steamcommunity.com/sharedfiles/filedetails/?id=1&id=2",
                     "https://steamcommunity.com/app/1812450/workshop/"):
            with self.subTest(link=link), self.assertRaises(ValueError):
                workshop_id(link)
        with tempfile.TemporaryDirectory() as download:
            source = Path(download).resolve()
            (source / "modinfo.json").write_text('{"title":"Workshop Example","folderName":"Example"}', encoding="utf-8")
            (source / "Example.utoc").write_bytes(b"fixture")
            (source / "Example.ucas").write_bytes(b"fixture")
            self.assertEqual(self.store.install_workshop(source), "Example")
            self.assertEqual(self.store.list()[0]["name"], "Workshop Example")
            self.assertFalse(self.store.list()[0]["enabled"])
            with self.assertRaises(ValueError):
                self.store.install_workshop(source)

    def test_workshop_replacement_preserves_enabled_state_and_edited_settings(self):
        with tempfile.TemporaryDirectory() as download:
            source = Path(download).resolve()
            (source / "modinfo.json").write_text('{"title":"Example","folderName":"Example","steamId":123}', encoding="utf-8")
            (source / "Example.pak").write_bytes(b"old")
            (source / "edited.json").write_text('{"rate":1}', encoding="utf-8")
            (source / "untouched.json").write_text('{"rate":1}', encoding="utf-8")
            self.store.install_workshop(source, "123", 10)
            self.store.config("Example", "edited.json", '{"rate":7}')
            self.store.set_enabled("Example", True)
            (source / "Example.pak").write_bytes(b"new")
            (source / "edited.json").write_text('{"rate":2}', encoding="utf-8")
            (source / "untouched.json").write_text('{"rate":2}', encoding="utf-8")
            self.store.install_workshop(source, "123", 20, replace_mod="Example")
            mod = self.store.list()[0]
            self.assertTrue(mod["enabled"])
            self.assertEqual(("123", 20), (mod["workshop_id"], mod["workshop_updated"]))
            self.assertEqual(b"new", (self.store.active / "Example" / "Example.pak").read_bytes())
            self.assertEqual({"rate":7}, json.loads(self.store.config("Example", "edited.json")))
            self.assertEqual({"rate":2}, json.loads(self.store.config("Example", "untouched.json")))
            backup = self.store.backups / "active" / "Example"
            backup.parent.mkdir(parents=True, exist_ok=True)
            (self.store.active / "Example").rename(backup)
            self.store.recover_updates()
            self.assertTrue(self.store.list()[0]["enabled"])

    def test_generated_settings_editor_only_updates_the_selected_mod(self):
        self.install({"modinfo.json": '{"folderName":"ExampleMod"}', "Mod.pak": b"fixture"})
        mine = "/Game/Mods/ExampleMod/Settings/Logic.Logic_C"
        other = "/Game/Mods/ExampleModPlus/Settings/Logic.Logic_C"
        path = self.store.root / "Bellwright" / "Saved" / "Config" / "modsettings.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"mods": {mine: {"scale": 1}, other: {"scale": 3}}}), encoding="utf-8")
        self.assertEqual(self.store.list()[0]["config_files"], [SERVER_SETTINGS])
        self.assertEqual(json.loads(self.store.config("ExampleMod", SERVER_SETTINGS)), {mine: {"scale": 1}})
        with self.assertRaises(ValueError):
            self.store.config("ExampleMod", SERVER_SETTINGS, json.dumps({other: {"scale": 2}}))
        self.store.config("ExampleMod", SERVER_SETTINGS, json.dumps({mine: {"scale": 2}}))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["mods"], {mine: {"scale": 2}, other: {"scale": 3}})
