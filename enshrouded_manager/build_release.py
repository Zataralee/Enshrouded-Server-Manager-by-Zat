"""Build an isolated Python-required release without including local runtime data."""
import argparse
import hashlib
import re
import shutil
import tempfile
import zipfile
from pathlib import Path


def build(single=False):
    app = Path(__file__).resolve().parent
    root = app.parent
    version = re.search(r'^APP_VERSION = "([^"]+)"', (app / "manager.py").read_text(), re.M)[1]
    if (app / "eml_support.py").is_file():
        from build_eml_vendor import prepare
        prepare()
    output = root / "dist" / "versions"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="esm-release-") as temporary:
        stage = Path(temporary)
        target = stage / "enshrouded_manager"
        target.mkdir()
        for source in app.glob("*.py"):
            if not source.name.startswith("build_"):
                shutil.copy2(source, target / source.name)
        for name in ("README.md", "USER_README.md"):
            shutil.copy2(app / name, target / name)
        shutil.copytree(app / "static", target / "static")
        if (app / "vendor").exists():
            shutil.copytree(app / "vendor", target / "vendor")
        shutil.copytree(root / "docs", stage / "docs", ignore=shutil.ignore_patterns("MODDING_VIABILITY_*.md"))
        shutil.copy2(root / "README.md", stage / "PROJECT_README.md")
        (stage / "Run ESM-Z.bat").write_text('@echo off\ncd /d "%~dp0"\npy -3 "%~dp0enshrouded_manager\\manager.py"\nif errorlevel 1 python "%~dp0enshrouded_manager\\manager.py"\npause\n')
        (stage / "README_FIRST.txt").write_text(
            f"ESM-Z v{version}\nRequires Windows and Python 3.11+.\n"
            "Run Run ESM-Z.bat, then open http://127.0.0.1:8080.\n"
            "For manual updates, close the ESM-Z manager and back up its installation.\n"
            "Extract this ZIP over the existing ESM-Z folder. Preserve enshrouded_manager/data and all server folders.\n"
            "Open Setup, select Bellwright, and choose whether to start or import a world.\n"
            "See docs/BELLWRIGHT_UPGRADE.md for the upgrade and live test steps.\n"
            "See docs/BETA_CHANNEL.md for beta switching and installation instructions.\n")
        archive = output / f"ESM-Z-PythonRequired-v{version}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
            for source in sorted(stage.rglob("*")):
                if source.is_file():
                    package.write(source, source.relative_to(stage).as_posix())
    packages = [archive]
    if not single:
        legacy = output / f"EnshroudedServerManager-PythonRequired-v{version}.zip"
        shutil.copy2(archive, legacy)
        packages.append(legacy)
    for package in packages:
        with package.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        package.with_suffix(".zip.sha256").write_text(f"{digest}  {package.name}\n", encoding="ascii")
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--single", action="store_true", help="Build only the main upgrade archive.")
    build(single=parser.parse_args().single)
