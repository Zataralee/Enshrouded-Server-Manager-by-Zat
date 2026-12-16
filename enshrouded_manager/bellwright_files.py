"""Instance-scoped browsing and text configuration editing for Bellwright."""

import hashlib
import json
import stat
import tempfile
from pathlib import Path


TEXT_LIMIT = 1024 * 1024
CONFIG_TYPES = {".ini", ".json", ".cfg", ".conf", ".toml", ".yaml", ".yml", ".xml"}


def checked_path(root, relative):
    current = Path(root).resolve()
    if not isinstance(relative, str):
        raise ValueError("Choose a relative path within this server.")
    if not relative:
        return current
    for part in relative.split("/"):
        if not part or part in {".", ".."} or any(c in part for c in "\\:\0") or part.endswith((".", " ")):
            raise ValueError("Choose a relative path within this server.")
        current /= part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked files and folders cannot be opened.")
        if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("Only regular files and folders can be opened.")
    return current


def editable(relative):
    return (Path(relative).suffix.lower() in CONFIG_TYPES
            and relative.lower() != "bellwright_server.json"
            and Path(relative).name.lower() != "modinfo.json")


def read(root, relative):
    path = checked_path(root, relative)
    if path.is_dir():
        entries = []
        for item in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold())):
            item_relative = f"{relative}/{item.name}" if relative else item.name
            try:
                checked_path(root, item_relative)
            except (ValueError, OSError):
                continue
            entries.append({"name": item.name, "path": item_relative, "folder": item.is_dir()})
        return {"path": relative, "entries": entries}
    if path.suffix.lower() not in CONFIG_TYPES | {".txt", ".log", ".md"} or path.stat().st_size > TEXT_LIMIT:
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
