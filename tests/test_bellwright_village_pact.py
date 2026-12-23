import datetime as dt
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "enshrouded_manager"))
from bellwright_village_pact import HOST, UE4SS, TAIL_BYTES, host_log, network_log, read_file, readiness


class VillagePactReadinessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = dt.datetime.now().replace(microsecond=0)
        self.server = {"running": True, "started_at": (self.now - dt.timedelta(minutes=2)).isoformat()}

    def write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, bytes):
            path.write_bytes(value)
        else:
            path.write_text(value, encoding="utf-8")
        return path

    def installed(self):
        self.write(f"{HOST}/Scripts/main.lua", 'local VERSION = "0.7.42"\n')
        self.write(f"{UE4SS}/Mods/VillagePactNative/dlls/main.dll", b"fixture")
        self.write(f"{UE4SS}/Mods/mods.txt", "VillagePactHost : 1\nVillagePactNative : 1\n")
        self.write("Bellwright/Content/Mods/VillagePactClient/modinfo.json", json.dumps({"steamId": "3819265508", "version": "0.7.7"}))

    def host_line(self, message, when=None):
        return f"{when or self.now:%Y-%m-%d %H:%M:%S} {message}\n"

    def engine_line(self, message, when=None):
        when = (when or self.now).astimezone(dt.timezone.utc)
        return f"[{when:%Y.%m.%d-%H.%M.%S}:123][  0] {message}\n"

    def test_runtime_benchmark_payload_and_ready(self):
        self.installed()
        self.write(f"{HOST}/VillagePact.log", self.host_line("Village Pact Host 0.7.42 loaded, guarding 80 server functions") +
                   self.host_line("BRIDGE compact stock: 185475 -> 115301 raw panel bytes") +
                   self.host_line("BRIDGE PAYLOAD: panels=15228 items=14383 paths=70314 localized=14460 activity=553 rules=223 keeps=140") +
                   self.host_line("[STARTUP] The world is loaded and the Workshop client bridge is ready. Village guard mode: enforce."))
        result = readiness(self.root, self.server)
        self.assertEqual("ready", result["state"])
        self.assertEqual("0.7.42", result["host"]["version"])
        self.assertEqual("0.7.7", result["workshop"]["version"])
        self.assertEqual(115301, result["bridge"]["payload"]["total"])
        self.assertEqual(185475, result["bridge"]["compaction"]["before"])
        self.assertEqual(0, result["network"]["count"])

    def test_workshop_version_object_matches_modkit_manifest(self):
        self.installed()
        self.write("Bellwright/Content/Mods/VillagePactClient/modinfo.json", json.dumps({
            "steamId": "3819265508", "version": {"Main": 0, "Major": 7, "Minor": 10, "Micro": 49}
        }))
        self.assertEqual("0.7.10.49", readiness(self.root, self.server)["workshop"]["version"])

    def test_old_errors_excluded_and_current_oversized_network_bunch_reported(self):
        self.installed()
        old = self.now - dt.timedelta(hours=1)
        self.write(f"{HOST}/VillagePact.log", self.host_line("panel error: private diagnostic", old) +
                   self.host_line("[STARTUP] The world is loaded and the Workshop client bridge is ready."))
        failure = "LogNet: Error: Attempted to send bunch exceeding max allowed size. BunchSize=290526, MaximumSize=262144 BP_VillagePactState_C"
        self.write("logs/bellwright.log", self.engine_line(failure, old) + self.engine_line(failure))
        result = readiness(self.root, self.server)
        self.assertEqual("ready", result["bridge"]["status"])
        self.assertEqual("error", result["state"])
        self.assertEqual(1, result["network"]["count"])
        self.assertEqual(290526, result["network"]["last"]["size"])
        self.assertEqual(262144, result["network"]["last"]["limit"])
        self.assertTrue(result["network"]["last"]["village_pact"])
        self.assertNotIn("private diagnostic", json.dumps(result))

    def test_loading_stale_and_failed_bridge(self):
        self.installed()
        path = self.write(f"{HOST}/VillagePact.log", self.host_line("[STARTUP] Waiting for the world to load."))
        self.assertEqual("loading", readiness(self.root, self.server)["state"])
        self.assertEqual("stale", readiness(self.root, {**self.server, "running": False})["state"])
        self.write(f"{HOST}/VillagePact.log", self.host_line("[STARTUP] The world is loaded and the Workshop client bridge is ready."))
        os.utime(path, (time.time() - 2000, time.time() - 2000))
        self.assertEqual("stale", readiness(self.root, self.server)["state"])
        self.write(f"{HOST}/VillagePact.log", self.host_line("panel error: failed property write"))
        self.assertEqual("error", readiness(self.root, self.server)["state"])

    def test_log_tail_bounded_and_previous_payload_discarded_on_new_host_load(self):
        log = self.host_line("BRIDGE PAYLOAD: panels=1 items=2 paths=3 localized=4 activity=5 rules=6 keeps=7")
        log += self.host_line("Village Pact Host 0.7.45 loaded, guarding 80 server functions")
        path = self.write(f"{HOST}/VillagePact.log", b"x" * (TAIL_BYTES + 1) + b"\n" + log.encode())
        data = read_file(self.root, f"{HOST}/VillagePact.log", TAIL_BYTES, tail=True)
        self.assertLessEqual(len(data[0]), TAIL_BYTES)
        self.assertIsNone(host_log(data, None)["payload"])
        self.assertEqual("0.7.45", host_log(data, None)["version"])
        self.assertGreater(path.stat().st_size, TAIL_BYTES)

    def test_linked_log_and_host_are_not_read(self):
        self.installed()
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / "external.log"
            external.write_text(self.host_line("[STARTUP] The world is loaded and the Workshop client bridge is ready."), encoding="utf-8")
            link = self.root / HOST / "VillagePact.log"
            try:
                os.link(external, link)
            except OSError as exc:
                self.skipTest(f"Hardlinks unavailable: {exc}")
            self.assertIsNone(read_file(self.root, f"{HOST}/VillagePact.log", TAIL_BYTES, tail=True))
            self.assertEqual("unknown", readiness(self.root, self.server)["bridge"]["status"])
            self.assertIsNone(read_file(self.root, "../external.log", TAIL_BYTES, tail=True))

    def test_unrelated_network_events_are_not_counted(self):
        log = self.engine_line("LogNet: Warning: regular bunch sent successfully")
        self.assertEqual(0, network_log((log, time.time()), None)["count"])

    def test_scalable_actor_guard_metrics_and_recovery(self):
        self.installed()
        ready = self.host_line("[STARTUP] The world is loaded and the Workshop client bridge is ready.")
        metrics = ("BRIDGE SIZE v=1 outcome={} retained_est={} candidate_est={} limit=245760 warn=196608 "
                   "reserve=32768 high_water=204800 panel_est=150000 area_est=18000 notice_est=2000 panel_raw=115301")
        fields = self.host_line("BRIDGE FIELDS v=1 candidate=VPanel:4/15228/19812,AreaRuns:550/0/4958,PrivateName:1/2/3")
        error = self.host_line("BRIDGE HEALTH v=1 section=snapshot state=over_budget")
        failed = self.host_line(metrics.format("snapshot_rejected", 180000, 260000))
        self.write(f"{HOST}/VillagePact.log", ready + error + failed + fields)
        result = readiness(self.root, self.server)
        self.assertEqual("error", result["state"])
        self.assertEqual(260000, result["bridge"]["actor_size"]["candidate_est"])
        self.assertEqual(245760, result["bridge"]["actor_size"]["limit"])
        self.assertEqual("over_budget", result["bridge"]["guard_health"]["snapshot"]["state"])
        self.assertEqual({"count": 4, "raw": 15228, "estimated": 19812}, result["bridge"]["actor_fields"]["VPanel"])
        self.assertNotIn("PrivateName", json.dumps(result))
        recovered = self.host_line("BRIDGE HEALTH v=1 section=snapshot state=ok")
        accepted = self.host_line(metrics.format("accepted", 204800, 204800).replace(
            "outcome=accepted ", "outcome=accepted severity=warning "))
        self.write(f"{HOST}/VillagePact.log", ready + error + failed + recovered + accepted + fields)
        result = readiness(self.root, self.server)
        self.assertEqual("warning", result["state"])
        self.assertEqual("ok", result["bridge"]["guard_health"]["snapshot"]["state"])

    def test_geometry_and_localization_limitations_are_reported_as_warnings(self):
        self.installed()
        log = self.host_line("[STARTUP] The world is loaded and the Workshop client bridge is ready.")
        log += self.host_line("BRIDGE GEOMETRY v=1 candidate points=500/550 dots=500/640 runs=400/400")
        log += self.host_line("BRIDGE HEALTH v=1 section=geometry state=display_capped_authoritative_claims_intact")
        log += self.host_line("BRIDGE HEALTH v=1 section=stock_localization state=host_name_fallback")
        log += self.host_line("BRIDGE compact stock: restored localized paths")
        log += self.host_line("[STARTUP] The world is loaded and Village Pact is active, but the client area display is capped. Authoritative land claims remain active.")
        self.write(f"{HOST}/VillagePact.log", log)
        result = readiness(self.root, self.server)
        self.assertEqual("warning", result["state"])
        self.assertEqual(640, result["bridge"]["geometry"]["dots_total"])
        self.assertTrue(result["bridge"]["compaction"]["restored"])
        self.assertEqual("host_name_fallback", result["bridge"]["guard_health"]["stock_localization"]["state"])
        self.assertEqual("warning", result["bridge"]["status"])
        self.write(f"{HOST}/VillagePact.log", log + self.host_line("[STARTUP] The world is loaded, but Village Pact bridge data is unavailable or stale. Check BRIDGE HEALTH and SIZE diagnostics."))
        self.assertEqual("error", readiness(self.root, self.server)["state"])

    def test_ue4ss_utc_fallback_and_private_text_filter(self):
        self.installed()
        utc = self.now.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        prefix = f"[{utc}.1320052] [Lua] "
        self.write(f"{UE4SS}/UE4SS.log", prefix + "[Village Pact Host] [STARTUP] The world is loaded and the Workshop client bridge is ready.\n" +
                   prefix + "[Other Mod] panel error: private string\n")
        result = readiness(self.root, self.server)
        self.assertEqual("ready", result["state"])
        self.assertEqual("ue4ss", result["bridge"]["source"])
        self.assertEqual(self.now.timestamp(), result["bridge"]["observed_at"])
        self.assertNotIn("private string", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
