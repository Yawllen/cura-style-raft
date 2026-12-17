#!/usr/bin/env python3
"""Build a dependency-free wheel for the Cura Style Raft prototype."""

import argparse
import base64
import csv
import hashlib
import io
import zipfile
from pathlib import Path


NAME = "cura_style_raft_prototype"
VERSION = "0.1.0a10"
DIST_INFO = f"{NAME}-{VERSION}.dist-info"
ROOT = Path(__file__).resolve().parent.parent


def record_hash(data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
    return f"sha256={digest.decode('ascii')}", str(len(data))


def build(output_dir):
    entries = {}
    package = ROOT / "cura_style_raft"
    for path in sorted(package.rglob("*.py")):
        if "__pycache__" not in path.parts:
            entries[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    entries["cura_style_raft/config_ui.html"] = (package / "config_ui.html").read_bytes()
    for name in ("fdmprinter.def.json", "fdmextruder.def.json"):
        entries[f"cura_style_raft/data/{name}"] = (ROOT / "resources" / name).read_bytes()
    entries["cura_raft_plugin.py"] = (ROOT / "cura_raft_plugin.py").read_bytes()
    entries[f"{DIST_INFO}/NOTICE.md"] = (ROOT / "NOTICE.md").read_bytes()
    entries[f"{DIST_INFO}/licenses/AGPL-3.0.txt"] = (ROOT / "licenses/AGPL-3.0.txt").read_bytes()
    entries[f"{DIST_INFO}/licenses/Cura-LGPL-3.0.txt"] = (ROOT / "licenses/Cura-LGPL-3.0.txt").read_bytes()
    entries[f"{DIST_INFO}/METADATA"] = (
        "Metadata-Version: 2.1\n"
        "Name: cura-style-raft-prototype\n"
        f"Version: {VERSION}\n"
        "Import-Name: cura_raft_plugin\n"
        "Requires-Python: >=3.12\n"
        "License: AGPL-3.0-or-later\n"
        "Summary: Cura raft plugin for the patched OrcaSlicer external-raft API.\n"
    ).encode()
    entries[f"{DIST_INFO}/WHEEL"] = (
        "Wheel-Version: 1.0\nGenerator: local\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    ).encode()
    entries[f"{DIST_INFO}/entry_points.txt"] = (
        "[console_scripts]\ncura-raft-plan = cura_style_raft.__main__:main\n"
    ).encode()
    entries[f"{DIST_INFO}/top_level.txt"] = b"cura_raft_plugin\n"

    record_name = f"{DIST_INFO}/RECORD"
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for name in sorted(entries):
        writer.writerow((name, *record_hash(entries[name])))
    writer.writerow((record_name, "", ""))
    entries[record_name] = record.getvalue().encode()

    output_dir.mkdir(parents=True, exist_ok=True)
    wheel = output_dir / f"{NAME}-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)

    with zipfile.ZipFile(wheel) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Wheel ZIP integrity check failed")
        names = set(archive.namelist())
        required = {
            f"{DIST_INFO}/METADATA", f"{DIST_INFO}/WHEEL",
            f"{DIST_INFO}/entry_points.txt", record_name,
            f"{DIST_INFO}/top_level.txt", "cura_raft_plugin.py",
            "cura_style_raft/config_ui.html",
            f"{DIST_INFO}/NOTICE.md",
            f"{DIST_INFO}/licenses/AGPL-3.0.txt",
            f"{DIST_INFO}/licenses/Cura-LGPL-3.0.txt",
            "cura_style_raft/data/fdmprinter.def.json",
            "cura_style_raft/data/fdmextruder.def.json",
        }
        if not required <= names:
            raise RuntimeError(f"Wheel is missing required entries: {sorted(required - names)}")
        rows = csv.reader(io.StringIO(archive.read(record_name).decode("utf-8")))
        recorded = {row[0]: row[1:] for row in rows}
        if recorded.keys() != names:
            raise RuntimeError("RECORD entries do not match wheel contents")
        for name in sorted(names - {record_name}):
            if recorded[name] != list(record_hash(archive.read(name))):
                raise RuntimeError(f"RECORD verification failed for {name}")
        if recorded[record_name] != ["", ""]:
            raise RuntimeError("RECORD must have empty hash and size")
    print(wheel.resolve())


def main():
    parser = argparse.ArgumentParser(description="Build the Cura Style Raft prototype wheel")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    build(args.output_dir)


if __name__ == "__main__":
    main()
