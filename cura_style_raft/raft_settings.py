"""Settings shared by the Orca configuration form and the Cura adapter."""
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import sys


DEFINITION_DIR = (Path(__file__).parent / "data" if (Path(__file__).parent / "data").is_dir()
                  else Path(__file__).parent.parent / "resources")
DEFAULT_CONFIG = {"enabled": True, "engine_path": "", "preset": "CuraDefaults", "overrides": {}}


@lru_cache(maxsize=1)
def raft_fields():
    adhesion = json.loads((DEFINITION_DIR / "fdmprinter.def.json").read_text(encoding="utf-8"))
    adhesion = adhesion["settings"]["platform_adhesion"]["children"]
    fields = {}

    def visit(nodes):
        for key, node in nodes.items():
            kind = node.get("type")
            # Cura hides the extruder selectors when only one extruder is enabled.
            if (key.startswith("raft_") or key == "layer_0_z_overlap") and kind in ("int", "float", "bool"):
                fields[key] = {name: node[name] for name in
                               ("label", "description", "type", "unit", "enabled",
                                "minimum_value", "maximum_value") if name in node}
            visit(node.get("children", {}))

    visit(adhesion)
    return fields


def validate_overrides(overrides):
    if not isinstance(overrides, dict):
        raise ValueError("Raft overrides must be an object")
    fields = raft_fields()
    for key, value in overrides.items():
        field = fields.get(key)
        if field is None:
            raise ValueError(f"Unknown raft setting: {key}")
        kind = field["type"]
        valid = (type(value) is bool if kind == "bool" else
                 type(value) is int if kind == "int" else
                 type(value) in (int, float) and math.isfinite(value))
        if not valid:
            raise ValueError(f"Invalid value for {field['label']}")
        if kind != "bool":
            minimum = _static_bound(field.get("minimum_value"), -1_000_000)
            maximum = _static_bound(field.get("maximum_value"), 1_000_000)
            if not minimum <= value <= maximum:
                raise ValueError(f"{field['label']} is out of range")


def _static_bound(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _windows_install_locations():
    if os.name != "nt":
        return
    import winreg

    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view) as root:
                    for index in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as entry:
                                name, _ = winreg.QueryValueEx(entry, "DisplayName")
                                if name.casefold() != "ultimaker cura 5.13.0":
                                    continue
                                folder, _ = winreg.QueryValueEx(entry, "InstallLocation")
                                if folder:
                                    yield Path(folder)
                        except (OSError, AttributeError, TypeError):
                            continue
            except OSError:
                continue


def find_engine(explicit=""):
    if not isinstance(explicit, str):
        raise ValueError("CuraEngine path must be text")
    filename = "CuraEngine.exe" if os.name == "nt" else "CuraEngine"
    if explicit.strip():
        path = Path(explicit.strip())
        if path.is_absolute() and path.name.casefold() == filename.casefold() and path.is_file():
            return path.resolve()
        raise ValueError(f"Choose an existing {filename} from Cura 5.13.0")

    # The portable launcher sets an absolute path. Keep user-installed Cura as a fallback.
    bundled = os.environ.get("ORCA_CURA_RAFT_ENGINE")
    if bundled:
        candidate = Path(bundled)
        if candidate.is_absolute() and candidate.name.casefold() == filename.casefold() and candidate.is_file():
            return candidate.resolve()
    roots = (Path(sys.prefix).parent, Path(sys.executable).parent)
    for root in roots:
        candidate = root / "CuraEngine-5.13.0" / filename
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        folder = os.environ.get(name)
        if folder:
            root = Path(folder) / "Programs" if name == "LOCALAPPDATA" else Path(folder)
            candidate = root / "UltiMaker Cura 5.13.0" / filename
            if candidate.is_absolute() and candidate.is_file():
                return candidate.resolve()
    for folder in _windows_install_locations():
        candidate = folder / filename
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()
    return None


def config_html():
    html = (Path(__file__).parent / "config_ui.html").read_text(encoding="utf-8")
    try:
        engine = find_engine()
    except OSError:
        engine = None
    data = json.dumps({"fields": raft_fields(), "engine": str(engine) if engine else ""})
    return html.replace("__RAFT_FORM_DATA__", data.replace("<", "\\u003c"), 1)
