import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "enshrouded_manager"))
import bellwright_admin
import manager


RULES = [
    {"name": "hunger_speed", "label": "Hunger speed", "kind": "number", "value": 1, "min": 0.25, "max": 2},
    {"name": "raids_enabled", "label": "Raids enabled", "kind": "bool", "value": True},
    {"name": "raid_frequency", "label": "Raid frequency", "kind": "enum", "value": "Medium", "options": ["Low", "Medium", "High"]},
]


class WorldSettingsTests(unittest.TestCase):
    def test_validation_uses_native_schema(self):
        changes = {"hunger_speed": 0.5, "raids_enabled": False, "raid_frequency": "Low"}
        self.assertEqual(bellwright_admin.validate_world_settings(RULES, changes), changes)
        for bad in ({"hunger_speed": True}, {"hunger_speed": 3}, {"hunger_speed": float("nan")},
                    {"raids_enabled": 0}, {"raid_frequency": "low"}, {"unknown": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bellwright_admin.validate_world_settings(RULES, bad)

    def test_save_requires_native_readback(self):
        sup = manager.ServerSupervisor("test")
        updated = [dict(RULES[0], value=0.5), *RULES[1:]]
        with patch.object(sup, "admin_command", side_effect=[{"settings": RULES}, {}, {"settings": updated}, {"saved": True}]) as command:
            self.assertEqual(sup.world_settings({"hunger_speed": 0.5}), {"settings": updated, "saved": True})
            self.assertEqual([call.args[0] for call in command.call_args_list], ["settings_get", "settings_set", "settings_get", "saveworld"])
        with patch.object(sup, "admin_command", side_effect=[{"settings": RULES}, {}, {"settings": RULES}]) as command:
            with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                sup.world_settings({"hunger_speed": 0.5})
            self.assertEqual(command.call_count, 3)
