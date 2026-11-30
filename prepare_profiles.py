"""Copy existing Orca presets into a fresh, independent Cura Raft profile."""
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile


PROFILE_TYPES = ("machine", "process", "filament")
PROFILE_BUNDLES = ("_local", "_subscribed")
PROFILE_EXTENSIONS = {".json", ".stl", ".obj", ".svg", ".png", ".jpg", ".jpeg", ".bmp", ".webp"}
CONNECTION_KEYS = {"print_host", "print_host_webui", "printhost_apikey", "printhost_cafile",
                   "printhost_user", "printhost_password", "printhost_port", "flashforge_serial_number"}


def read_settings(source):
    decoder = json.JSONDecoder()
    for name in ("OrcaSlicer.conf", "OrcaSlicer.conf.bak"):
        try:
            settings, _ = decoder.raw_decode((source / name).read_text(encoding="utf-8-sig").lstrip())
        except (FileNotFoundError, ValueError):
            continue
        if isinstance(settings, dict):
            return settings
    return {}


def copy_presets(source, destination):
    count = 0
    if source.is_symlink() or source.is_junction():
        return count
    for folder, directories, files in source.walk():
        directories[:] = [name for name in directories
                          if not (folder / name).is_symlink() and not (folder / name).is_junction()]
        target = destination / folder.relative_to(source)
        for name in files:
            entry = folder / name
            extension = entry.suffix.lower()
            supported = extension in PROFILE_EXTENSIONS or (source.name == "system" and extension == ".opc")
            if not supported or entry.is_symlink() or not entry.is_file():
                continue
            target.mkdir(parents=True, exist_ok=True)
            output = target / name
            machine = source.name == "machine" or "machine" in folder.relative_to(source).parts
            if machine and extension == ".json":
                try:
                    profile = json.loads(entry.read_text(encoding="utf-8-sig"))
                except ValueError:
                    continue
                if isinstance(profile, dict) and CONNECTION_KEYS.intersection(profile):
                    profile = {key: value for key, value in profile.items() if key not in CONNECTION_KEYS}
                    output.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    count += 1
                    continue
            shutil.copyfile(entry, output)
            count += 1
    return count


def selection_settings(settings):
    result = {}
    for key in ("models", "filaments", "orca_presets"):
        if isinstance(settings.get(key), list) and settings[key]:
            result[key] = settings[key]
    presets = settings.get("presets")
    if isinstance(presets, dict) and isinstance(presets.get("machine"), str) and presets["machine"]:
        result["presets"] = {"machine": presets["machine"]}
    return result


def prepare(source, destination):
    if destination.exists() or not source.is_dir():
        return
    settings = read_settings(source)
    selection = selection_settings(settings)
    app = settings.get("app")
    account = app.get("preset_folder", "") if isinstance(app, dict) else ""
    user_folders = ["default"]
    if isinstance(account, str) and account != "default" and re.fullmatch(r"[A-Za-z0-9_-]+", account):
        user_folders.append(account)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orca-raft-profiles-", dir=destination.parent) as temporary:
        snapshot = Path(temporary) / "profile"
        snapshot.mkdir()
        count = copy_presets(source / "system", snapshot / "system")
        for folder in user_folders:
            profile = source / "user" / folder
            if profile.is_symlink() or profile.is_junction():
                continue
            for name in PROFILE_TYPES + PROFILE_BUNDLES:
                count += copy_presets(profile / name, snapshot / "user" / "default" / name)
        if not count and not selection:
            return
        if selection:
            (snapshot / "OrcaSlicer.conf").write_text(
                json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            snapshot.rename(destination)
        except FileExistsError:
            # The other launcher already published its complete profile.
            pass


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
