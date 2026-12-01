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
                   "printhost_user", "printhost_password", "printhost_port", "flashforge_serial_number",
                   "host_type", "printhost_authorization_type", "bbl_use_printhost", "printer_agent"}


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

    def safe_name(value):
        return isinstance(value, str) and not re.search(r"[/\\:]", value)

    models = settings.get("models")
    if isinstance(models, list):
        result["models"] = [{key: model[key] for key in ("vendor", "model", "nozzle_diameter")}
                            for model in models if isinstance(model, dict) and
                            all(safe_name(model.get(key)) for key in ("vendor", "model", "nozzle_diameter"))]
    filaments = settings.get("filaments")
    if isinstance(filaments, list):
        result["filaments"] = [name for name in filaments if safe_name(name)]
    presets = settings.get("presets")
    if isinstance(presets, dict) and safe_name(presets.get("machine")) and presets["machine"]:
        result["presets"] = {"machine": presets["machine"]}
    printer_settings = settings.get("orca_presets")
    if isinstance(printer_settings, list):
        rows = []
        for printer in printer_settings:
            if not isinstance(printer, dict) or not safe_name(printer.get("machine")) or not printer["machine"]:
                continue
            row = {key: value for key, value in printer.items()
                   if (key in ("machine", "process", "filament") or re.fullmatch(r"filament_[0-9]{2,3}", key))
                   and safe_name(value)}
            bed_type = printer.get("curr_bed_type")
            if type(bed_type) in (str, int) and re.fullmatch(r"[0-9]{1,2}", str(bed_type)):
                row["curr_bed_type"] = bed_type
            rows.append(row)
        result["orca_presets"] = rows
    app = settings.get("app")
    if isinstance(app, dict):
        values = {key: app[key] for key in ("language", "user_mode", "dark_color_mode", "use_inches")
                  if isinstance(app.get(key), str) and re.fullmatch(r"[A-Za-z0-9_-]+", app[key])}
        if values:
            result["app"] = values
    return {key: value for key, value in result.items() if value}


def has_presets(profile):
    if not profile.is_dir() or profile.is_symlink() or profile.is_junction():
        return False
    for name in PROFILE_TYPES + PROFILE_BUNDLES:
        source = profile / name
        if source.is_symlink() or source.is_junction():
            continue
        for folder, directories, files in source.walk():
            directories[:] = [name for name in directories
                              if not (folder / name).is_symlink() and not (folder / name).is_junction()]
            if any((folder / name).suffix.lower() == ".json" and
                   not (folder / name).is_symlink() and (folder / name).is_file() for name in files):
                return True
    return False


def choose_profile(source, account):
    users = source / "user"
    if users.is_symlink() or users.is_junction() or not users.is_dir():
        return None
    if isinstance(account, str) and re.fullmatch(r"[A-Za-z0-9_-]+", account):
        if has_presets(users / account):
            return users / account
    if has_presets(users / "default"):
        return users / "default"
    candidates = [profile for profile in users.iterdir() if has_presets(profile)]
    return candidates[0] if len(candidates) == 1 else None


def prepare(source, destination):
    if destination.exists() or not source.is_dir():
        return
    settings = read_settings(source)
    selection = selection_settings(settings)
    app = settings.get("app")
    account = app.get("preset_folder", "") if isinstance(app, dict) else ""
    profile = choose_profile(source, account)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orca-raft-profiles-", dir=destination.parent) as temporary:
        snapshot = Path(temporary) / "profile"
        snapshot.mkdir()
        count = copy_presets(source / "system", snapshot / "system")
        if profile is not None:
            for name in PROFILE_TYPES + PROFILE_BUNDLES:
                count += copy_presets(profile / name, snapshot / "user" / "default" / name)
        if not count and not selection:
            return
        # A fresh portable profile must not load the standard Orca Windows credential.
        selection.setdefault("app", {})["use_encrypted_token_file"] = "true"
        (snapshot / "OrcaSlicer.conf").write_text(
            json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            snapshot.rename(destination)
        except FileExistsError:
            # The other launcher already published its complete profile.
            pass


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
