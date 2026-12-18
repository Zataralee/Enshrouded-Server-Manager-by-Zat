"""Manage server-side Bellwright ModKit packages within one instance."""

import json
import hashlib
import re
import shutil
import stat
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlsplit


MAX_UPLOAD = 256 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024
MAX_CONFIG = 512 * 1024
MAX_MANIFEST = 4 * 1024 * 1024
WORKSHOP_APP_ID = "1812450"
SERVER_SETTINGS = "@server-settings"
WORKSHOP_RECORD = ".esm-workshop.json"
CONFIG_TYPES = {".ini", ".json", ".cfg", ".toml", ".yaml", ".yml", ".txt"}
PACKAGE_TYPES = CONFIG_TYPES | {".pak", ".sig", ".ucas", ".utoc", ".md", ".png", ".jpg", ".jpeg", ".webp"}


def valid_component(name):
    return (bool(re.fullmatch(r"[A-Za-z0-9_ .-]{1,128}", name))
            and not name.startswith(".") and not name.endswith((".", " "))
            and not re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", name))


def archive_path(name):
    parts = name.rstrip("/").split("/")
    if not all(valid_component(part) for part in parts):
        raise ValueError("The mod contains an unsafe file name or path.")
    return PurePosixPath(*parts)


def workshop_id(link):
    if not isinstance(link, str):
        raise ValueError("Paste a Steam Workshop item link.")
    url = urlsplit(link.strip())
    ids = parse_qs(url.query).get("id", [])
    if (url.scheme not in {"https", "http"} or url.netloc.lower() != "steamcommunity.com"
            or url.path.rstrip("/") not in {"/sharedfiles/filedetails", "/workshop/filedetails"}
            or len(ids) != 1 or not re.fullmatch(r"[1-9][0-9]{0,19}", ids[0])):
        raise ValueError("Paste a Steam Workshop item link, such as steamcommunity.com/sharedfiles/filedetails/?id=123.")
    return ids[0]


class ModStore:
    def __init__(self, instance_path):
        self.root = Path(instance_path).resolve()
        self.active = self.path(self.root / "Bellwright" / "Content" / "Mods")
        self.disabled = self.path(self.root / ".esm-disabled-bellwright-mods")
        self.backups = self.path(self.root / ".esm-workshop-update-backups")

    def path(self, path):
        path = Path(path)
        if path.resolve() != path or not path.is_relative_to(self.root):
            raise ValueError("Linked mod folders and files are unavailable.")
        return path

    def entries(self):
        for enabled, root in ((True, self.active), (False, self.disabled)):
            if not root.is_dir():
                continue
            for folder in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
                if valid_component(folder.name) and folder.is_dir() and folder.resolve() == folder:
                    manifest = folder / "modinfo.json"
                    if manifest.is_file() and manifest.resolve() == manifest:
                        yield enabled, folder

    def list(self):
        mods = []
        for enabled, folder in self.entries():
            manifest = folder / "modinfo.json"
            name = folder.name
            workshop_id = ""
            if manifest.stat().st_size <= MAX_MANIFEST:
                try:
                    info = json.loads(manifest.read_text(encoding="utf-8-sig"))
                    if isinstance(info, dict) and isinstance(info.get("title"), str):
                        name = info["title"].strip()[:120] or name
                    if isinstance(info, dict):
                        workshop_id = str(info.get("steamId", ""))
                except (OSError, ValueError):
                    pass
            mod = {"id": folder.name, "name": name, "enabled": enabled, "config_files": self.config_files(folder)}
            record = self.workshop_record(folder)
            workshop_id = record.get("id") or workshop_id
            if isinstance(workshop_id, str) and re.fullmatch(r"[1-9][0-9]{0,19}", workshop_id):
                mod["workshop_id"] = workshop_id
                mod["workshop_updated"] = record.get("updated")
                mod["workshop_installed_at"] = record.get("installed_at")
            if workshop_id == "3819265508" or folder.name == "VillagePactClient":
                mod["host_required"] = True
            mods.append(mod)
        return mods

    def workshop_record(self, folder):
        path = self.path(folder / WORKSHOP_RECORD)
        if not path.is_file() or path.stat().st_size > MAX_MANIFEST:
            return {}
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            return record if isinstance(record, dict) else {}
        except (OSError, ValueError):
            return {}

    def recover_updates(self):
        for state, destination in (("active", self.active), ("disabled", self.disabled)):
            backup_root = self.path(self.backups / state)
            if not backup_root.is_dir():
                continue
            for backup in backup_root.iterdir():
                backup = self.path(backup)
                if not valid_component(backup.name) or not backup.is_dir():
                    raise ValueError("Invalid Workshop update backup.")
                target = self.path(destination / backup.name)
                if target.exists():
                    shutil.rmtree(backup)
                else:
                    destination.mkdir(parents=True, exist_ok=True)
                    backup.rename(target)

    def config_files(self, folder):
        files = sorted(file.relative_to(folder).as_posix() for file in folder.rglob("*")
                       if file.is_file() and file.resolve() == file and file.suffix.lower() in CONFIG_TYPES
                       and file.name.lower() != "modinfo.json" and file.stat().st_size <= MAX_CONFIG
                       and all(valid_component(part) for part in file.relative_to(folder).parts))
        _, _, settings = self.server_settings(folder.name)
        if settings:
            files.insert(0, SERVER_SETTINGS)
        return files

    def server_settings(self, folder_name):
        path = self.path(self.root / "Bellwright" / "Saved" / "Config" / "modsettings.json")
        if not path.is_file() or path.stat().st_size > MAX_MANIFEST:
            return path, {}, {}
        try:
            document = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError):
            return path, {}, {}
        mods = document.get("mods") if isinstance(document, dict) else None
        if not isinstance(mods, dict):
            return path, {}, {}
        prefix = f"/Game/Mods/{folder_name}/"
        return path, document, {key: value for key, value in mods.items()
                                if key.startswith(prefix) and isinstance(value, dict)}

    def lookup(self, mod_id):
        matches = [(enabled, folder) for enabled, folder in self.entries() if folder.name == mod_id]
        if len(matches) != 1:
            raise ValueError("The mod is missing or has duplicate folders.")
        return matches[0]

    def install(self, stream, length):
        if not 0 < length <= MAX_UPLOAD:
            raise ValueError("Choose a ModKit ZIP up to 256 MiB.")
        with tempfile.TemporaryFile() as upload:
            while length:
                chunk = stream.read(min(length, 1024 * 1024))
                if not chunk:
                    raise ValueError("The mod upload ended early.")
                upload.write(chunk)
                length -= len(chunk)
            upload.seek(0)
            try:
                with zipfile.ZipFile(upload) as archive:
                    return self.extract(archive)
            except zipfile.BadZipFile as exc:
                raise ValueError("Choose a valid Bellwright ModKit ZIP.") from exc

    def extract(self, archive):
        items = archive.infolist()
        if len(items) > 2000 or sum(item.file_size for item in items) > MAX_EXPANDED:
            raise ValueError("The mod exceeds 2,000 files or 1 GiB when unpacked.")
        files = {}
        seen = set()
        for item in items:
            path = archive_path(item.orig_filename)
            key = str(path).casefold()
            if key in seen or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1:
                raise ValueError("The mod contains duplicate, linked, or encrypted files.")
            seen.add(key)
            if not item.is_dir():
                files[path] = item
        def copy(path, destination):
            with archive.open(files[path]) as source, destination.open("xb") as output:
                shutil.copyfileobj(source, output)

        return self.install_files({p: item.file_size for p, item in files.items()},
                                  lambda path: archive.read(files[path]), copy)

    def install_workshop(self, source, item_id=None, updated=None, replace_mod=None):
        source = Path(source)
        if not source.is_dir() or source.resolve() != source:
            raise ValueError("SteamCMD did not produce a Workshop mod folder.")
        sizes = {}
        seen = set()
        for file in source.rglob("*"):
            if file.resolve() != file:
                raise ValueError("The Workshop mod contains a linked file or folder.")
            if not file.is_file():
                continue
            path = archive_path(file.relative_to(source).as_posix())
            key = str(path).casefold()
            if key in seen:
                raise ValueError("The Workshop mod contains duplicate paths.")
            seen.add(key)
            sizes[path] = file.stat().st_size
            if len(sizes) > 2000:
                raise ValueError("The Workshop mod exceeds 2,000 files.")
        return self.install_files(sizes, lambda path: (source / path).read_bytes(),
                                  lambda path, destination: shutil.copyfile(source / path, destination),
                                  item_id=item_id, updated=updated, replace_mod=replace_mod)

    def install_files(self, files, read, copy, item_id=None, updated=None, replace_mod=None):
        if sum(files.values()) > MAX_EXPANDED:
            raise ValueError("The mod exceeds 1 GiB when unpacked.")
        manifests = [path for path in files if path.name == "modinfo.json"]
        if len(manifests) != 1 or files[manifests[0]] > MAX_MANIFEST:
            raise ValueError("The mod must contain exactly one Bellwright modinfo.json up to 4 MiB.")
        manifest = manifests[0]
        info = json.loads(read(manifest).decode("utf-8-sig"))
        folder_name = info.get("folderName") if isinstance(info, dict) else None
        if not isinstance(folder_name, str) or not valid_component(folder_name):
            raise ValueError("modinfo.json must define a valid folderName.")
        if any(not path.is_relative_to(manifest.parent) or path.suffix.lower() not in PACKAGE_TYPES for path in files):
            raise ValueError("The mod includes files outside its folder or unsupported file types.")
        if not any(path.suffix.lower() in {".pak", ".utoc"} for path in files):
            raise ValueError("The ZIP is missing its ModKit content files.")
        if item_id and str(info.get("steamId") or item_id) not in {item_id, "0"}:
            raise ValueError("The Workshop package identifies a different item.")
        previous = None
        if replace_mod is not None:
            enabled, previous = self.lookup(replace_mod)
            if folder_name != previous.name:
                raise ValueError("The Workshop update changed its mod folder name.")
        for root in (self.active, self.disabled):
            if root.exists() and any(path.name.casefold() == folder_name.casefold() and path != previous for path in root.iterdir()):
                raise ValueError("A mod with this folder name is already installed.")
        self.disabled.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".esm-mod-", dir=self.root) as temporary:
            stage = Path(temporary) / folder_name
            for path in files:
                destination = stage.joinpath(*path.relative_to(manifest.parent).parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                copy(path, destination)
            if item_id:
                defaults = {}
                for file in stage.rglob("*"):
                    if file.is_file() and file.suffix.lower() in CONFIG_TYPES and file.name.lower() != "modinfo.json":
                        with file.open("rb") as source:
                            defaults[file.relative_to(stage).as_posix()] = hashlib.file_digest(source, "sha256").hexdigest()
                if previous:
                    old_defaults = self.workshop_record(previous).get("defaults", {})
                    if not isinstance(old_defaults, dict):
                        old_defaults = {}
                    for relative in self.config_files(previous):
                        if relative == SERVER_SETTINGS:
                            continue
                        old = self.path(previous / relative)
                        if hashlib.sha256(old.read_bytes()).hexdigest() != old_defaults.get(relative):
                            target = stage / relative
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(old, target)
                (stage / WORKSHOP_RECORD).write_text(json.dumps({
                    "id": item_id, "updated": updated, "installed_at": int(time.time()), "defaults": defaults,
                }), encoding="utf-8")
            if previous:
                backup_root = self.path(self.backups / ("active" if enabled else "disabled"))
                backup_root.mkdir(parents=True, exist_ok=True)
                backup = self.path(backup_root / folder_name)
                if backup.exists():
                    raise ValueError("A previous Workshop update must be recovered first.")
                previous.rename(backup)
                try:
                    stage.rename(previous)
                except Exception:
                    backup.rename(previous)
                    raise
                shutil.rmtree(backup)
            else:
                stage.rename(self.path(self.disabled / folder_name))
        return folder_name

    def set_enabled(self, mod_id, enabled):
        old_enabled, folder = self.lookup(mod_id)
        if old_enabled != enabled:
            root = self.active if enabled else self.disabled
            root.mkdir(parents=True, exist_ok=True)
            destination = self.path(root / folder.name)
            if destination.exists():
                raise ValueError("A mod folder already exists at the destination.")
            folder.rename(destination)

    def config(self, mod_id, relative, content=None):
        _, folder = self.lookup(mod_id)
        if relative == SERVER_SETTINGS:
            path, document, settings = self.server_settings(folder.name)
            if not settings:
                raise ValueError("Start the server with this mod enabled so Bellwright can generate its settings.")
            if content is None:
                return json.dumps(settings, indent=2, ensure_ascii=False)
            replacement = json.loads(content)
            if not isinstance(replacement, dict) or replacement.keys() != settings.keys():
                raise ValueError("Edit settings within the displayed mod entries. Keep the mod entry names unchanged.")
            for key, values in replacement.items():
                if not isinstance(values, dict) or values.keys() != settings[key].keys():
                    raise ValueError("Change setting values without adding or removing setting names.")
            document["mods"].update(replacement)
            self.write_config(path, json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n", MAX_MANIFEST)
            return content
        relative = str(archive_path(relative))
        if relative not in self.config_files(folder):
            raise ValueError("Select an existing text configuration file for this mod.")
        path = self.path(folder / relative)
        if content is None:
            return path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".json":
            json.loads(content)
        self.write_config(path, content, MAX_CONFIG)
        return content

    def write_config(self, path, content, limit):
        if not isinstance(content, str) or len(content.encode("utf-8")) > limit or "\0" in content:
            raise ValueError("Configuration text is too large or contains invalid characters.")
        with tempfile.TemporaryDirectory(prefix=".esm-config-", dir=path.parent) as temporary:
            staged = Path(temporary) / path.name
            staged.write_text(content, encoding="utf-8", newline="")
            staged.replace(path)
