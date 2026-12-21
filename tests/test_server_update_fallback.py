import importlib.util
import subprocess
import threading
import time
import tempfile
import unittest
from pathlib import Path
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "enshrouded_manager" / "manager.py"
SPEC = importlib.util.spec_from_file_location("server_update_fallback_test_module", MODULE_PATH)
manager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manager)


class FakeProcess:
    pid = 4321

    def poll(self):
        return None


class ServerUpdateFallbackTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.original_paths = (manager.DATA_DIR, manager.MANAGER_CONFIG, manager.MANAGER_LOG)
        manager.DATA_DIR = self.temp_path / "data"
        manager.MANAGER_CONFIG = manager.DATA_DIR / "manager_config.json"
        manager.MANAGER_LOG = manager.DATA_DIR / "manager.log"

        self.server_dir = self.temp_path / "server"
        self.server_dir.mkdir()
        (self.server_dir / "enshrouded_server.exe").write_bytes(b"test executable")
        instance = manager.default_instance("Test Server", self.server_dir)
        cfg = manager.default_config()
        cfg["instances"] = [instance]
        cfg["selected_instance_id"] = instance["id"]
        manager.save_json(manager.MANAGER_CONFIG, cfg)
        self.instance_id = instance["id"]
        warnings = manager.bellwright_warning_settings(instance)
        warnings.update(restart_seconds=0, shutdown_seconds=0)
        manager.update_instance_metadata(self.instance_id, bellwright_warnings=warnings)

    def tearDown(self):
        manager.DATA_DIR, manager.MANAGER_CONFIG, manager.MANAGER_LOG = self.original_paths
        self.temp_dir.cleanup()

    def test_failed_prestart_update_warns_and_starts_existing_server(self):
        supervisor = manager.ServerSupervisor(self.instance_id)
        update_error = subprocess.CalledProcessError(8, ["steamcmd", "+app_update"])

        with mock.patch.object(manager, "run_update", side_effect=update_error), \
                mock.patch.object(manager, "validate_instance_can_start"), \
                mock.patch.object(manager, "notify_webhook_event") as notify, \
                mock.patch.object(manager.subprocess, "Popen", return_value=FakeProcess()) as popen, \
                mock.patch.object(manager.time, "sleep"):
            supervisor.start(update_first=True)

        instance = manager.get_instance(self.instance_id)
        self.assertTrue(instance["desired_running"])
        self.assertEqual(4321, instance["pid"])
        self.assertIn("SteamCMD exited with code 8", instance["last_update_warning"])
        self.assertTrue(popen.called)
        notify.assert_called_once_with("server.started", self.instance_id, message="Test Server started.")

    def test_manual_update_failure_is_still_reported(self):
        steamcmd = self.temp_path / "steamcmd" / "steamcmd.exe"
        steamcmd.parent.mkdir()
        steamcmd.write_bytes(b"test executable")
        update_error = subprocess.CalledProcessError(8, [str(steamcmd), "+app_update"])

        with mock.patch.object(manager, "ensure_steamcmd", return_value=steamcmd), \
                mock.patch.object(manager, "prepare_steamcmd"), \
                mock.patch.object(manager, "steamcmd_update_attempt", side_effect=update_error), \
                mock.patch.object(manager, "notify_webhook_event"):
            with self.assertRaises(subprocess.CalledProcessError):
                manager.run_update(self.instance_id)

    def test_successful_update_clears_previous_warning(self):
        manager.update_instance_metadata(self.instance_id, last_update_warning="old warning")
        steamcmd = self.temp_path / "steamcmd" / "steamcmd.exe"
        steamcmd.parent.mkdir()
        steamcmd.write_bytes(b"test executable")

        with mock.patch.object(manager, "ensure_steamcmd", return_value=steamcmd), \
                mock.patch.object(manager, "prepare_steamcmd"), \
                mock.patch.object(manager, "steamcmd_update_attempt"), \
                mock.patch.object(manager, "notify_webhook_event"):
            manager.run_update(self.instance_id)

        instance = manager.get_instance(self.instance_id)
        self.assertEqual("", instance["last_update_warning"])
        self.assertTrue(instance["last_updated_at"])

    def test_bellwright_tracked_process_stops_only_after_confirmed_save(self):
        channel = {"port": 12345, "secret": "test"}
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                         desired_running=True, bellwright_admin_channel=channel)
        supervisor = manager.ServerSupervisor(self.instance_id)
        calls = []
        with mock.patch.object(manager, "process_is_running", return_value=True), \
                mock.patch.object(manager.bellwright_admin, "save_world", side_effect=lambda c: calls.append("save") or True), \
                mock.patch.object(manager, "stop_process_tree", side_effect=lambda *a, **k: calls.append("stop")):
            supervisor.stop()
        self.assertEqual(["save", "stop"], calls)
        self.assertEqual("complete", supervisor.save_status)
        self.assertFalse(manager.get_instance(self.instance_id)["desired_running"])

    def test_bellwright_hard_kill_skips_warning_and_save(self):
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                         desired_running=True)
        supervisor = manager.ServerSupervisor(self.instance_id)
        with mock.patch.object(manager.os, "name", "nt"), \
                mock.patch.object(supervisor, "status", return_value={"pid": 4321}), \
                mock.patch.object(manager, "process_is_running", return_value=False), \
                mock.patch.object(manager.subprocess, "run") as kill, \
                mock.patch.object(supervisor, "warn_players") as warn, \
                mock.patch.object(supervisor, "save_world") as save:
            supervisor.hard_kill()
        kill.assert_called_once_with(["taskkill", "/PID", "4321", "/T", "/F"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        warn.assert_not_called()
        save.assert_not_called()
        inst = manager.get_instance(self.instance_id)
        self.assertFalse(inst["desired_running"])
        self.assertEqual(0, inst["pid"])

    def test_bellwright_failed_save_cancels_shutdown_and_restart(self):
        channel = {"port": 12345, "secret": "test"}
        supervisor = manager.ServerSupervisor(self.instance_id)
        for secret, response in ((channel, False), (channel, OSError("disconnected")), (None, False)):
            manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                             desired_running=True, bellwright_admin_channel=secret)
            with self.subTest(channel=secret is not None, response=response), \
                    mock.patch.object(manager, "process_is_running", return_value=True), \
                    mock.patch.object(manager.bellwright_admin, "save_world", return_value=False,
                                      side_effect=response if isinstance(response, Exception) else None), \
                    mock.patch.object(manager, "stop_process_tree") as stop, \
                    mock.patch.object(supervisor, "start") as start:
                for operation in (supervisor.stop, supervisor.restart):
                    with self.assertRaisesRegex(RuntimeError, "Shutdown cancelled"):
                        operation()
                    stop.assert_not_called()
                    start.assert_not_called()
                    inst = manager.get_instance(self.instance_id)
                    self.assertEqual(4321, inst["pid"])
                    self.assertTrue(inst["desired_running"])
                    self.assertEqual("idle", supervisor.activity)

    def test_scheduled_restart_keeps_bellwright_running_when_save_is_rejected(self):
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                         desired_running=True, bellwright_admin_channel={"port": 12345, "secret": "test"},
                                         scheduled_restarts=[manager.dt.datetime.now().strftime("%H:%M")])
        supervisor = manager.ServerSupervisor(self.instance_id)
        with mock.patch.object(manager, "supervisor", return_value=supervisor), \
                mock.patch.object(manager, "process_is_running", return_value=True), \
                mock.patch.object(manager.bellwright_admin, "save_world", return_value=False) as save, \
                mock.patch.object(manager, "stop_process_tree") as stop:
            manager.scheduled_restart_check(self.instance_id)
            worker = supervisor.operation_thread
            if worker:
                worker.join(timeout=5)
            manager.scheduled_restart_check(self.instance_id)
        save.assert_called_once()
        stop.assert_not_called()
        self.assertTrue(manager.get_instance(self.instance_id)["desired_running"])
        self.assertIn("Operation cancelled", manager.MANAGER_LOG.read_text())

    def test_bellwright_restart_delay_persists_and_cancel_keeps_server_running(self):
        settings = manager.bellwright_warning_settings({})
        settings["restart_seconds"] = 30
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                         desired_running=True, bellwright_warnings=settings,
                                         bellwright_admin_channel={"port": 12345, "secret": "test"})
        supervisor = manager.ServerSupervisor(self.instance_id)
        warned = threading.Event()
        def command(channel, name, args=None):
            if name == "countdown":
                warned.set()
            return {"players": 1}
        with mock.patch.object(manager, "process_is_running", return_value=True), \
                mock.patch.object(manager.bellwright_admin, "command", side_effect=command), \
                mock.patch.object(manager, "stop_process_tree") as stop:
            supervisor.queue_operation(restarting=True)
            try:
                self.assertTrue(warned.wait(3))
                supervisor.change_pending_restart()
                supervisor.change_pending_restart()
                worker = supervisor.operation_thread
                if worker:
                    worker.join(3)
                self.assertIsNone(supervisor.operation_thread)
                deferred = manager.get_instance(self.instance_id)["bellwright_deferred_restart"]
                self.assertGreater(deferred["at"] - time.time(), 3600)
                reattached = manager.ServerSupervisor(self.instance_id)
                self.assertTrue(reattached.status()["restart_controls_enabled"])
                self.assertGreater(reattached.status()["warning_remaining"], 3600)
                self.assertEqual(0, manager.ACTIVE_OPERATIONS)
                reattached.change_pending_restart(cancel=True)
                self.assertFalse(reattached.status()["operation_pending"])
                self.assertTrue(manager.get_instance(self.instance_id)["desired_running"])
                stop.assert_not_called()
            finally:
                if supervisor.operation_thread:
                    supervisor.change_pending_restart(cancel=True)
                    supervisor.operation_thread.join(3)

    def test_due_deferred_restart_resumes_without_requiring_original_manager(self):
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321, desired_running=True,
                                         bellwright_admin_channel={"port": 12345, "secret": "test"},
                                         bellwright_deferred_restart={"at": time.time() - 2, "update_first": True})
        supervisor = manager.ServerSupervisor(self.instance_id)
        with mock.patch.object(manager, "supervisor", return_value=supervisor), \
                mock.patch.object(manager, "process_is_running", return_value=True), \
                mock.patch.object(manager.bellwright_admin, "save_world", return_value=True) as save, \
                mock.patch.object(manager, "stop_process_tree") as stop, \
                mock.patch.object(supervisor, "start") as start:
            manager.scheduled_restart_check(self.instance_id)
            worker = supervisor.operation_thread
            if worker:
                worker.join(3)
            save.assert_called_once()
            stop.assert_called_once()
            start.assert_called_once_with(update_first=True)
        self.assertIsNone(manager.get_instance(self.instance_id)["bellwright_deferred_restart"])
        self.assertEqual("Restart complete.", supervisor.operation_message)

    def test_restart_now_interrupts_warning_and_confirms_save_before_stop(self):
        settings = manager.bellwright_warning_settings({})
        settings["restart_seconds"] = 300
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                         desired_running=True, bellwright_warnings=settings,
                                         bellwright_admin_channel={"port": 12345, "secret": "test"})
        supervisor = manager.ServerSupervisor(self.instance_id)
        announced = threading.Event()
        calls = []
        def command(channel, name, args=None):
            calls.append(name)
            if name == "countdown":
                announced.set()
            return {"players": 1}
        with mock.patch.object(manager, "process_is_running", return_value=True), \
                mock.patch.object(manager.bellwright_admin, "command", side_effect=command), \
                mock.patch.object(manager.bellwright_admin, "save_world", side_effect=lambda c: calls.append("save") or True), \
                mock.patch.object(manager, "stop_process_tree", side_effect=lambda *a, **k: calls.append("stop")), \
                mock.patch.object(supervisor, "start", side_effect=lambda **k: calls.append("start")):
            supervisor.queue_operation(restarting=True)
            self.assertTrue(announced.wait(3))
            supervisor.restart_now()
            worker = supervisor.operation_thread
            if worker:
                worker.join(3)
            self.assertFalse(supervisor.operation_thread)
        self.assertEqual(["countdown", "countdown_cancel", "save", "stop", "start"], calls)

    def test_restart_now_resumes_delayed_restart_without_countdown(self):
        manager.update_instance_metadata(self.instance_id, game="bellwright", pid=4321,
                                         desired_running=True, bellwright_deferred_restart={"at": time.time()+1800, "update_first": True},
                                         bellwright_admin_channel={"port": 12345, "secret": "test"})
        supervisor = manager.ServerSupervisor(self.instance_id)
        with mock.patch.object(manager, "process_is_running", return_value=True), \
                mock.patch.object(manager.bellwright_admin, "command") as command, \
                mock.patch.object(manager.bellwright_admin, "save_world", return_value=True) as save, \
                mock.patch.object(manager, "stop_process_tree") as stop, \
                mock.patch.object(supervisor, "start") as start:
            supervisor.restart_now()
            worker = supervisor.operation_thread
            if worker:
                worker.join(3)
            command.assert_not_called()
            save.assert_called_once()
            stop.assert_called_once()
            start.assert_called_once_with(update_first=True)
        self.assertIsNone(manager.get_instance(self.instance_id)["bellwright_deferred_restart"])

    def test_workshop_update_blocks_bellwright_launch_until_confirmed(self):
        manager.update_instance_metadata(self.instance_id, game="bellwright")
        exe = manager.instance_exe_path(self.instance_id)
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"test executable")
        store = manager.bellwright_mods.ModStore(self.server_dir)
        source = self.temp_path / "workshop"
        source.mkdir()
        (source / "modinfo.json").write_text('{"folderName":"Example","title":"Example Mod","steamId":123}', encoding="utf-8")
        (source / "Example.pak").write_bytes(b"old")
        store.install_workshop(source, "123", 10)
        store.set_enabled("Example", True)
        (source / "Example.pak").write_bytes(b"new")
        supervisor = manager.ServerSupervisor(self.instance_id)

        with mock.patch.object(manager, "bellwright_workshop_details", return_value={"123":20}), \
                mock.patch.object(manager, "download_bellwright_workshop_mod", side_effect=RuntimeError("Steam unavailable")), \
                mock.patch.object(manager.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "Server start cancelled"):
                supervisor.start()
            launch.assert_not_called()
            self.assertFalse(manager.get_instance(self.instance_id)["desired_running"])
            self.assertEqual(10, store.list()[0]["workshop_updated"])

        with mock.patch.object(manager, "bellwright_workshop_details", return_value={"123":20}), \
                mock.patch.object(manager, "validate_instance_can_start"), \
                mock.patch.object(manager, "bellwright_command", return_value=[str(exe)]), \
                mock.patch.object(manager, "notify_webhook_event"), \
                mock.patch.object(manager.time, "sleep"), \
                mock.patch.object(manager.subprocess, "Popen", return_value=FakeProcess()) as launch:
            def download(inst, link, apply, expected_updated):
                launch.assert_not_called()
                self.assertEqual("updating_mods", supervisor.status()["activity"])
                self.assertIn("Example Mod", supervisor.status()["mod_update_message"])
                return apply(source)
            with mock.patch.object(manager, "download_bellwright_workshop_mod", side_effect=download) as download_call:
                supervisor.start()
                download_call.assert_called_once()
            launch.assert_called_once()
            self.assertEqual(20, store.list()[0]["workshop_updated"])
            self.assertEqual(b"new", (store.active / "Example" / "Example.pak").read_bytes())


if __name__ == "__main__":
    unittest.main()
