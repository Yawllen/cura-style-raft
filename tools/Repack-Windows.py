"""Repack a checked Windows runtime when the native build inputs did not change."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath


MANIFEST = "WINDOWS_BINARY_PROVENANCE.json"
INSTALL_STATE = "CuraRaft-install-state.json"
ORCA_PATCH = "patches/orca-raft-api.patch"
CURA_PATCH = "patches/cura-raft-plan.patch"
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){2}(?:(?:a|b|rc)[0-9]+)?")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def native_orca_diff(patch):
    sections = re.split(rb"(?m)(?=^diff --git )", patch)
    return b"".join(
        section for section in sections
        if not re.fullmatch(rb"diff --git a/tests/\S+ b/tests/\S+", section.partition(b"\n")[0])
    )


def check_runtime(repo, provenance, orca_patch, cura_patch):
    versions = json.loads((repo / "VERSIONS.json").read_bytes())
    if versions["orca"]["sha"] != provenance["orcaslicer"]["upstream_commit"]:
        raise ValueError("OrcaSlicer upstream commit changed. Rebuild OrcaSlicer.")
    if versions["curaengine_source"]["sha"] != provenance["curaengine"]["upstream_commit"]:
        raise ValueError("CuraEngine upstream commit changed. Rebuild CuraEngine.")
    if hashlib.sha256(cura_patch).hexdigest() != provenance["curaengine"]["patch_sha256"]:
        raise ValueError("CuraEngine patch changed. Rebuild CuraEngine.")
    tag = provenance["release"]
    if not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
        raise ValueError("Invalid runtime release tag.")
    previous_orca_patch = subprocess.check_output(
        ["git", "-C", str(repo), "show", f"refs/tags/{tag}:{ORCA_PATCH}"]
    )
    if hashlib.sha256(previous_orca_patch).hexdigest() != provenance["orcaslicer"]["patch_sha256"]:
        raise ValueError("The tag and the runtime ZIP disagree about the OrcaSlicer patch.")
    if native_orca_diff(orca_patch) != native_orca_diff(previous_orca_patch):
        raise ValueError("OrcaSlicer production patch changed. Rebuild OrcaSlicer.")
    orca_version = versions["orca"]["tag"].removeprefix("v")
    if not VERSION.fullmatch(orca_version):
        raise ValueError("Invalid OrcaSlicer version in VERSIONS.json.")
    return orca_version


def check_zip(original):
    names = original.namelist()
    if MANIFEST not in names:
        raise ValueError(f"Input ZIP does not contain {MANIFEST}. Use v0.1.0a8 or a newer compatible release.")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("Input ZIP contains duplicate paths on Windows.")
    for name in names:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or ":" in name or "\\" in name:
            raise ValueError(f"Unsafe path in input ZIP: {name}")


def repack(repo, seed, checksums, output):
    expected_checksums = dict(line.split("  ", 1)[::-1] for line in checksums.read_text().splitlines())
    if digest(seed) != expected_checksums.get(seed.name):
        raise ValueError("Input ZIP does not match the previous release checksums.")
    if output.exists() and any(output.iterdir()):
        raise ValueError("Choose an empty output directory.")
    orca_patch = (repo / ORCA_PATCH).read_bytes().replace(b"\r\n", b"\n")
    cura_patch = (repo / CURA_PATCH).read_bytes().replace(b"\r\n", b"\n")
    install_state = (repo / INSTALL_STATE).read_bytes()
    version = json.loads(install_state)["installed_version"]
    if not VERSION.fullmatch(version):
        raise ValueError("Unsupported version in the install state.")

    with zipfile.ZipFile(seed) as original:
        check_zip(original)
        provenance = json.loads(original.read(MANIFEST))
        orca_version = check_runtime(repo, provenance, orca_patch, cura_patch)
        provenance["release"] = f"v{version}"
        provenance["orcaslicer"]["patch_sha256"] = hashlib.sha256(orca_patch).hexdigest()
        provenance_data = (json.dumps(provenance, indent=2) + "\n").encode()
        launcher = (repo / "Start Cura Raft.cmd").read_bytes()
        wheel_name = f"cura_style_raft_prototype-{version}-py3-none-any.whl"
        if wheel_name.encode() not in launcher:
            raise ValueError("The install state and launcher disagree about the wheel version.")
        changed = {
            "Start Cura Raft.cmd": launcher,
            INSTALL_STATE: install_state,
            MANIFEST: provenance_data,
            "INSTALL.md": (repo / "PLUGIN_INSTALL.md").read_bytes(),
            "NOTICE.md": (repo / "NOTICE.md").read_bytes(),
            "prepare_profiles.py": (repo / "prepare_profiles.py").read_bytes(),
            CURA_PATCH: cura_patch,
        }
        output.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, "-B", str(repo / "tools/build_wheel.py"), "--output-dir", str(output)],
            check=True,
        )
        wheel = output / wheel_name
        if not wheel.is_file():
            raise ValueError("The wheel builder and install state disagree about the release version.")
        changed[wheel_name] = wheel.read_bytes()
        destination = output / f"OrcaSlicer-CuraRaft-{orca_version}-{version}-Windows-x64.zip"
        pending = destination.with_suffix(".zip.partial")
        with zipfile.ZipFile(pending, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for entry in original.infolist():
                name = entry.filename
                old_wheel = name.startswith("cura_style_raft_prototype-") and name.endswith(".whl")
                if name in changed or old_wheel:
                    continue
                archive.writestr(name, original.read(entry))
            for name, data in changed.items():
                archive.writestr(name, data)
        pending.rename(destination)
    (output / MANIFEST).write_bytes(provenance_data)
    (output / "WINDOWS-SHA256SUMS.txt").write_text(
        "".join(f"{digest(path)}  {path.name}\n" for path in (destination, wheel)),
        encoding="ascii",
    )
    print(destination)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", required=True, type=Path, help="Checkout with the new release metadata")
    cli.add_argument("--seed", required=True, type=Path, help="Verified Windows ZIP from the previous release")
    cli.add_argument("--checksums", required=True, type=Path, help="SHA256SUMS.txt from the previous release")
    cli.add_argument("--out", required=True, type=Path, help="New or empty output directory")
    args = cli.parse_args()
    try:
        repack(args.repo.resolve(), args.seed, args.checksums, args.out.resolve())
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        cli.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
