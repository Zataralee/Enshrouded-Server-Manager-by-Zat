"""Read-only, instance-local Village Pact readiness and bounded log diagnostics."""

import datetime as dt
import json
import re
import time
from pathlib import Path

from bellwright_files import checked_path
from bellwright_mods import ModStore, MAX_MANIFEST


UE4SS = "Bellwright/Binaries/Win64/ue4ss"
HOST = f"{UE4SS}/Mods/VillagePactHost"
TAIL_BYTES = 512 * 1024
STALE_SECONDS = 15 * 60
PAYLOAD_FIELDS = ("panels", "items", "paths", "localized", "activity", "rules", "keeps")
ACTOR_METRICS = ("retained_est", "candidate_est", "limit", "warn", "reserve", "high_water",
                 "panel_est", "area_est", "notice_est", "panel_raw")
ACTOR_FIELDS = {"Villages", "AreaPoints", "AreaRuns", "AreaDots", "VillageColors", "CtaCounts", "CtaHome",
                "VPanel", "VItems", "KeepItemPaths", "VLocalizedPanel", "VLocalizedCaravans", "VKeep",
                "VLocalizedRules", "VGuids", "BWDeliveries", "BWNewline", "ArrivalReadyPlayers", "FarmDenials",
                "KeepFeedback", "SetupNotice", "AreaRev", "PanelRev"}
GUARD_SECTIONS = {"schema", "snapshot", "panel", "area", "setup_notice", "farm_notice", "keep_feedback",
                  "arrival_notice", "geometry", "stock_order", "stock_localization"}
GUARD_WARNINGS = {"display_capped_authoritative_claims_intact", "ambiguous_legacy_rows_preserved", "host_name_fallback"}
GUARD_STATES = {"ok", "over_budget", "schema", "schema_unavailable", "write_failed", "write_failed_rolled_back",
                "rollback_failed_resync", "collection_failed", "rules_collection_failed", "waiting_for_aligned_panel",
                "waiting_for_aligned_area"} | GUARD_WARNINGS


def read_file(root, relative, limit, tail=False):
    """Use the same link/reparse and regular-file checks as Bellwright Files."""
    try:
        path = checked_path(root, relative)
        if not path.is_file():
            return None
        with path.open("rb") as source:
            size = source.seek(0, 2)
            if tail:
                source.seek(max(0, size - limit))
                if size > limit:
                    source.readline(limit)
            else:
                source.seek(0)
                if size > limit:
                    return None
            data = source.read(limit)
        return data.decode("utf-8-sig", errors="replace"), path.stat().st_mtime
    except (OSError, ValueError):
        return None


def present(root, relative):
    try:
        return checked_path(root, relative).is_file()
    except (OSError, ValueError):
        return False


def safe_version(value):
    if isinstance(value, dict):
        parts = [value.get(key) for key in ("Main", "Major", "Minor", "Micro")]
        if all(type(part) is int and 0 <= part <= 999999 for part in parts):
            value = ".".join(map(str, parts))
    if isinstance(value, str) and re.fullmatch(r"[vV]?\d+(?:\.\d+)*(?:[-+][A-Za-z0-9.]+)?", value) and len(value) <= 48:
        return value
    return None


def workshop(root):
    try:
        store = ModStore(root)
        for enabled, folder in store.entries():
            relative = (folder / "modinfo.json").relative_to(store.root).as_posix()
            manifest = read_file(root, relative, MAX_MANIFEST)
            if not manifest:
                continue
            try:
                info = json.loads(manifest[0])
            except ValueError:
                continue
            if not isinstance(info, dict):
                continue
            record = read_file(root, (folder / ".esm-workshop.json").relative_to(store.root).as_posix(), MAX_MANIFEST)
            updated = None
            item = str(info.get("steamId"))
            if record:
                try:
                    data = json.loads(record[0])
                    if isinstance(data, dict):
                        item = str(data.get("id") or item)
                        if type(data.get("updated")) is int and 0 < data["updated"] < 4102444800:
                            updated = data["updated"]
                except ValueError:
                    pass
            if folder.name != "VillagePactClient" and item != "3819265508":
                continue
            version = safe_version(info.get("version")) or safe_version(info.get("modVersion"))
            return {"present": True, "enabled": enabled, "version": version, "workshop_updated": updated}
    except (OSError, ValueError):
        pass
    return {"present": False, "enabled": False, "version": None, "workshop_updated": None}


def timestamp(line):
    # VillagePact.log uses local time. Unreal and observed UE4SS timestamps use UTC.
    match = re.match(r"^(\[?)(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", line)
    if match:
        when = dt.datetime.fromisoformat(match[2])
        return when.replace(tzinfo=dt.timezone.utc).timestamp() if match[1] else when.timestamp()
    match = re.match(r"^\[(\d{4}\.\d{2}\.\d{2}-\d{2}\.\d{2}\.\d{2})", line)
    if match:
        return dt.datetime.strptime(match[1], "%Y.%m.%d-%H.%M.%S").replace(tzinfo=dt.timezone.utc).timestamp()
    return None


def log_lines(log, started):
    if not log:
        return
    for line in log[0].splitlines():
        try:
            when = timestamp(line)
        except (ValueError, OverflowError, OSError):
            continue
        if when is not None and (started is None or when >= started):
            yield when, line


def host_log(log, started, ue4ss=False):
    result = {"status": "unknown", "observed_at": None, "version": None, "payload": None,
              "compaction": None, "actor_size": None, "guard_health": {}, "actor_fields": {}, "geometry": None}
    for when, line in log_lines(log, started):
        if ue4ss and "[Village Pact Host]" not in line:
            continue
        match = re.search(r"Village Pact Host ([\w.+-]+) loaded, guarding", line)
        if match:
            result.update(status="loading", observed_at=when, version=safe_version(match[1]), payload=None,
                          compaction=None, actor_size=None, guard_health={}, actor_fields={}, geometry=None)
        elif "[STARTUP] Dedicated Host loaded." in line or "[STARTUP] Waiting for the world to load." in line:
            result.update(status="loading", observed_at=when)
        elif "[STARTUP] The world is loaded and the Workshop client bridge is ready." in line:
            result.update(status="ready", observed_at=when)
        elif "[STARTUP] The world is loaded and Village Pact is active, but the client area display is capped." in line:
            result.update(status="warning", observed_at=when)
        elif "[STARTUP] Village rules are off" in line:
            result.update(status="off", observed_at=when)
        elif ("[STARTUP] The world is loaded, but the Workshop client bridge is unavailable." in line
              or "[STARTUP] The world is loaded, but Village Pact bridge data is unavailable or stale." in line
              or "bridge error:" in line or "panel error:" in line or "[ERROR] unsupported executable" in line):
            result.update(status="error", observed_at=when)
        match = re.search(r"BRIDGE PAYLOAD: " + " ".join(rf"{field}=(\d{{1,12}})" for field in PAYLOAD_FIELDS), line)
        if match:
            fields = dict(zip(PAYLOAD_FIELDS, map(int, match.groups())))
            result["payload"] = {"at": when, "fields": fields, "total": sum(fields.values())}
        match = re.search(r"BRIDGE compact stock: (\d{1,12}) -> (\d{1,12}) raw panel bytes", line)
        if match:
            result["compaction"] = {"at": when, "before": int(match[1]), "after": int(match[2])}
        elif "BRIDGE compact stock: restored localized paths" in line:
            result["compaction"] = {"at": when, "restored": True}
        if "BRIDGE SCHEMA v=1 missing=" in line:
            result.update(guard_health={}, actor_fields={}, geometry=None, actor_size=None)
        match = re.search(r"BRIDGE HEALTH v=1 section=([a-z_]+) state=([A-Za-z0-9_]+)", line)
        if match and match[1] in GUARD_SECTIONS:
            section, state = match.groups()
            if state not in GUARD_STATES:
                # Only permit schema names from the known property list. Never return raw log text.
                if not any(state.startswith(prefix) and state[len(prefix):] in ACTOR_FIELDS
                           for prefix in ("unreadable_", "missing_", "array_mismatch_")):
                    state = "issue"
            result["guard_health"][section] = {"state": state, "at": when}
        match = re.search(r"BRIDGE GEOMETRY v=1 candidate points=(\d{1,12})/(\d{1,12}) dots=(\d{1,12})/(\d{1,12}) runs=(\d{1,12})/(\d{1,12})", line)
        if match:
            result["geometry"] = {"at": when, **dict(zip(("points_shown", "points_total", "dots_shown", "dots_total", "runs_shown", "runs_total"), map(int, match.groups())))}
        match = re.search(r"BRIDGE SIZE v=1 outcome=([a-z_]+) (?:severity=(?:normal|warning) )?" +
                          " ".join(rf"{field}=(\d{{1,12}})" for field in ACTOR_METRICS), line)
        if match:
            outcome = match[1]
            expected = ("accepted", "unchanged") + tuple(f"{section}_{suffix}" for section in GUARD_SECTIONS for suffix in ("rejected", "write_failed"))
            result["actor_size"] = {"at": when, "outcome": outcome if outcome in expected else "unknown",
                                    **dict(zip(ACTOR_METRICS, map(int, match.groups()[1:])))}
            result["actor_fields"] = {}
        match = re.search(r"BRIDGE FIELDS v=1 candidate=([^\r\n]+)", line)
        if match and result["actor_size"]:
            for field in match[1].split(","):
                detail = re.fullmatch(r"([A-Za-z]+):(\d{1,12})/(\d{1,12})/(\d{1,12})", field)
                if detail and detail[1] in ACTOR_FIELDS:
                    result["actor_fields"][detail[1]] = dict(zip(("count", "raw", "estimated"), map(int, detail.groups()[1:])))
    return result


def network_log(log, started):
    result = {"count": 0, "last": None}
    for when, line in log_lines(log, started):
        if not re.search(r"\bbunch\b.{0,80}(?:exceed|too large|oversiz)|\b(?:oversiz|exceed)\w*\b.{0,80}\bbunch\b", line, re.I):
            continue
        size = re.search(r"(?:BunchSize|bunch size)\s*[:=]\s*(\d{1,12})", line, re.I)
        limit = re.search(r"(?:MaximumSize|MaxSize|maximum size|max(?:imum)? allowed size|limit)\s*[:=]\s*(\d{1,12})", line, re.I)
        result["count"] += 1
        result["last"] = {"at": when, "size": int(size[1]) if size else None,
                          "limit": int(limit[1]) if limit else None, "village_pact": "BP_VillagePactState" in line}
    return result


def readiness(root, server):
    root = Path(root).resolve()
    script = read_file(root, f"{HOST}/Scripts/main.lua", 1024 * 1024)
    version = re.search(r'^\s*local VERSION\s*=\s*"([^"]+)"', script[0], re.M) if script else None
    mod_list = read_file(root, f"{UE4SS}/Mods/mods.txt", 64 * 1024)
    host = {"present": bool(script), "version": safe_version(version[1]) if version else None,
            "native_present": present(root, f"{UE4SS}/Mods/VillagePactNative/dlls/main.dll"),
            "enabled": None, "native_enabled": None}
    if mod_list:
        for field, name in (("enabled", "VillagePactHost"), ("native_enabled", "VillagePactNative")):
            enabled = re.search(rf"^\s*{name}\s*:\s*([01])\s*$", mod_list[0], re.M)
            host[field] = enabled[1] == "1" if enabled else None
    client = workshop(root)
    try:
        started = dt.datetime.fromisoformat(server.get("started_at") or "").timestamp()
    except (ValueError, TypeError, OSError, OverflowError):
        started = None
    running = bool(server.get("running"))
    host_file = read_file(root, f"{HOST}/VillagePact.log", TAIL_BYTES, tail=True)
    ue4ss_file = read_file(root, f"{UE4SS}/UE4SS.log", TAIL_BYTES, tail=True)
    game_file = read_file(root, "logs/bellwright.log", TAIL_BYTES, tail=True)
    bridge = host_log(host_file, started)
    source = "host"
    if bridge["status"] == "unknown" and bridge["payload"] is None and bridge["compaction"] is None and bridge["actor_size"] is None and not bridge["guard_health"]:
        bridge = host_log(ue4ss_file, started, ue4ss=True)
        source = "ue4ss"
    bridge["source"] = source
    network = network_log(game_file, started)
    log_times = {"host": host_file[1] if host_file else None, "game": game_file[1] if game_file else None,
                 "ue4ss": ue4ss_file[1] if ue4ss_file else None}
    if not running or started is None:
        state = "stale" if host_file or game_file or ue4ss_file else "unknown"
    elif not host["present"] or not client["enabled"] or not host["native_present"] or host["enabled"] is False or host["native_enabled"] is False:
        state = "error"
    elif (bridge["status"] == "error" or network["count"] or
          any(event["state"] not in GUARD_WARNINGS | {"ok"} for event in bridge["guard_health"].values()) or
          (bridge["actor_size"] and (bridge["actor_size"]["retained_est"] > bridge["actor_size"]["limit"] or
                                     bridge["actor_size"]["outcome"].endswith(("_rejected", "_write_failed"))))):
        state = "error"
    elif bridge["status"] == "off":
        state = "off"
    elif bridge["status"] in {"ready", "warning"}:
        if time.time() - log_times[source] > STALE_SECONDS:
            state = "stale"
        elif (bridge["status"] == "warning" or any(event["state"] in GUARD_WARNINGS for event in bridge["guard_health"].values()) or
              (bridge["actor_size"] and bridge["actor_size"]["retained_est"] >= bridge["actor_size"]["warn"])):
            state = "warning"
        else:
            state = "ready"
    else:
        state = "loading" if time.time() - started < STALE_SECONDS else "stale"
    return {"state": state, "running": running, "started_at": started, "host": host, "workshop": client,
            "bridge": bridge, "network": network, "log_times": log_times}
