"""Instance-scoped browsing and text configuration editing for Bellwright."""

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path


TEXT_LIMIT = 1024 * 1024
UPLOAD_LIMIT = 64 * 1024 * 1024
CONFIG_TYPES = {".ini", ".json", ".cfg", ".conf", ".toml", ".yaml", ".yml", ".xml"}
PREVIEW_TYPES = CONFIG_TYPES | {".txt", ".log", ".md"}


def checked_path(root, relative, allow_missing_file=False):
    current = Path(root).resolve()
    if not isinstance(relative, str):
        raise ValueError("Choose a relative path within this server.")
    if not relative:
        return current
    parts = relative.split("/")
    for index, part in enumerate(parts):
        if not part or part in {".", ".."} or any(c in part for c in '\\:<>"|?*') or any(ord(c) < 32 for c in part) or part.endswith((".", " ")):
            raise ValueError("Choose a relative path within this server.")
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            if allow_missing_file and index == len(parts) - 1:
                return current
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked files and folders cannot be opened.")
        if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("Only regular files and folders can be opened.")
    return current


def editable(relative):
    return (Path(relative).suffix.lower() in CONFIG_TYPES
            and relative.lower() != "bellwright_server.json"
            and Path(relative).name.lower() not in {"modinfo.json", ".esm-workshop.json"})


def read(root, relative):
    path = checked_path(root, relative)
    if path.is_dir():
        entries = []
        for item in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold())):
            item_relative = f"{relative}/{item.name}" if relative else item.name
            try:
                checked = checked_path(root, item_relative)
                folder = checked.is_dir()
                previewable = not folder and checked.suffix.lower() in PREVIEW_TYPES and checked.stat().st_size <= TEXT_LIMIT
            except (ValueError, OSError):
                continue
            entries.append({"name": item.name, "path": item_relative, "folder": folder, "previewable": previewable})
        return {"path": relative, "entries": entries}
    if path.suffix.lower() not in PREVIEW_TYPES or path.stat().st_size > TEXT_LIMIT:
        raise ValueError("This file is not a supported text file up to 1 MiB.")
    data = path.read_bytes()
    if len(data) > TEXT_LIMIT or b"\0" in data:
        raise ValueError("This file is not UTF-8 text up to 1 MiB.")
    return {"path": relative, "text": data.decode("utf-8-sig"), "revision": hashlib.sha256(data).hexdigest(),
            "editable": editable(relative)}


def save(root, relative, revision, content):
    if not isinstance(relative, str) or not editable(relative):
        raise ValueError("Choose an editable configuration file.")
    path = checked_path(root, relative)
    current = read(root, relative)
    if current.get("revision") != revision:
        raise ValueError("This file changed on disk. Reopen it before saving.")
    if not isinstance(content, str) or "\0" in content or len(content.encode("utf-8")) > TEXT_LIMIT:
        raise ValueError("Configuration must be UTF-8 text up to 1 MiB.")
    if path.suffix.lower() == ".json":
        json.loads(content)
    with tempfile.TemporaryDirectory(prefix=".esm-file-", dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        staged.write_text(content, encoding="utf-8", newline="")
        staged.replace(path)
    return read(root, relative)


def open_download(root, relative):
    path = checked_path(root, relative)
    if not path.is_file():
        raise ValueError("Choose a file to download.")
    source = path.open("rb")
    try:
        size = os.fstat(source.fileno()).st_size
    except OSError:
        source.close()
        raise
    return source, size, path.name


def upload(root, directory, name, source, size, replace=False):
    if not name or "/" in name:
        raise ValueError("Choose a single file to upload.")
    relative = f"{directory}/{name}" if directory else name
    parent = checked_path(root, directory)
    if not parent.is_dir() or not 0 < size <= UPLOAD_LIMIT:
        raise ValueError("Choose a folder and a file up to 64 MiB.")
    target = checked_path(root, relative, allow_missing_file=True)
    suffix = target.suffix.lower()
    folder = parent.resolve().relative_to(Path(root).resolve()).as_posix().lower()
    is_save = (folder == "bellwright/saved/savegames" and suffix == ".sav"
               and name.lower() != "serveridentity.sav" and "~" not in name)
    is_config = editable(relative) and "~" not in name and (target.exists() or
                folder == "bellwright/saved/config" or folder.startswith("bellwright/saved/config/"))
    if not (is_save or is_config):
        raise ValueError("Upload a world .sav in SaveGames or a supported configuration file.")
    if is_config and size > TEXT_LIMIT:
        raise ValueError("Configuration files must be up to 1 MiB.")

    def check_destination():
        existing = checked_path(root, relative, allow_missing_file=True)
        if not existing.exists():
            return
        if not existing.is_file():
            raise ValueError("Choose a regular file.")
        if not replace:
            raise FileExistsError("A file with that name already exists.")

    check_destination()
    with tempfile.TemporaryDirectory(prefix=".esm-file-", dir=parent) as temporary:
        staged = Path(temporary) / "upload"
        remaining = size
        with staged.open("wb") as output:
            while remaining:
                chunk = source.read(min(remaining, 64 * 1024))
                if not chunk:
                    raise ValueError("Upload ended before the full file was received.")
                output.write(chunk)
                remaining -= len(chunk)
        if is_config:
            content = staged.read_text(encoding="utf-8-sig")
            if "\0" in content:
                raise ValueError("Configuration must be UTF-8 text.")
            if suffix == ".json":
                json.loads(content)
        check_destination()
        staged.replace(target)
