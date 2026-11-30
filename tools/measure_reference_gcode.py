"""Measure the raft and initial model layers of the supplied Cura 5.13 G-code."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re


WORD = re.compile(r"([XYZEF])([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
NON_MOTION = {"M104", "M105", "M106", "M107", "M109", "M140", "M190",
              "M204", "M205", "M400"}


def measure(path):
    # Positions are in the program frame. A rapid move with all three coordinates
    # establishes the first position without interpreting the printer's start macro.
    position = {}
    absolute_e = None
    e = None
    retract = 0.0
    relative_xyz = False
    layer = None
    role = ""
    engine = None
    slices = {}
    first_extrusion = {}
    last_extrusion = {}
    movement = {"travel_xyz_mm": 0.0, "deposited_e_mm": 0.0,
                "retracted_e_mm": 0.0, "restored_e_mm": 0.0}
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            line = line.strip()
            if line.startswith(";Generated with "):
                engine = line.removeprefix(";Generated with ")
            elif line.startswith(";LAYER:"):
                layer = int(line.removeprefix(";LAYER:"))
                if layer >= 3:
                    break
                role = ""
                if slices and layer <= next(reversed(slices)):
                    raise ValueError(f"Nonmonotonic layer {layer}")
                slices[layer] = {"deposition": {}, "travel_moves": 0,
                                 "retracted_e_mm": 0.0, "restored_e_mm": 0.0}
            elif line.startswith(";TYPE:"):
                role = line.removeprefix(";TYPE:")

            words = line.split(";", 1)[0].upper().split(maxsplit=1)
            if not words:
                continue
            command = words[0]
            if command in ("G90", "G91"):
                relative_xyz = command == "G91"
                continue
            if command in ("M82", "M83"):
                absolute_e = command == "M82"
                continue
            if command in NON_MOTION or command == "T0":
                continue
            if layer is None and (absolute_e is None or command not in ("G0", "G1", "G92")):
                continue
            if command not in ("G0", "G1", "G92") or relative_xyz or absolute_e is None:
                raise ValueError(f"Unsupported command or position mode in layer {layer}: {command}")
            arguments = words[1] if len(words) == 2 else ""
            matches = WORD.findall(arguments)
            if WORD.sub("", arguments).strip() or len({key for key, _ in matches}) != len(matches):
                raise ValueError(f"Invalid coordinates in layer {layer}")
            values = {key: float(value) for key, value in matches}
            if not all(math.isfinite(value) for value in values.values()):
                raise ValueError(f"Non-finite coordinate in layer {layer}")
            if command == "G92":
                if set(values) != {"E"}:
                    raise ValueError(f"Unsupported coordinate reset in layer {layer}")
                e = values["E"]
                continue

            previous = position.copy()
            position.update({key: value for key, value in values.items() if key in "XYZ"})
            delta_e = 0.0
            if "E" in values:
                if absolute_e and e is None:
                    raise ValueError("Absolute E requires an explicit starting E reset")
                delta_e = values["E"] - e if absolute_e else values["E"]
                e = values["E"] if absolute_e else (e or 0.0) + delta_e
            restored = min(retract, max(delta_e, 0.0))
            retract += max(-delta_e, 0.0) - restored
            deposited = max(delta_e, 0.0) - restored
            if layer is None:
                continue
            stats = slices[layer]
            withdrawn = max(-delta_e, 0.0)
            stats["retracted_e_mm"] += withdrawn
            stats["restored_e_mm"] += restored
            if deposited <= 1e-8:
                stats["travel_moves"] += int(previous != position)
                if len(previous) == 3 and len(position) == 3:
                    movement["travel_xyz_mm"] += math.dist(
                        [previous[axis] for axis in "XYZ"], [position[axis] for axis in "XYZ"])
                movement["retracted_e_mm"] += withdrawn
                movement["restored_e_mm"] += restored
                continue
            if command != "G1" or not role or len(previous) != 3 or len(position) != 3:
                raise ValueError(f"Extrusion without a known role or position in layer {layer}")
            distance = math.hypot(position["X"] - previous["X"], position["Y"] - previous["Y"])
            if distance <= 1e-8 or abs(position["Z"] - previous["Z"]) > 0.001 or restored > 1e-8:
                raise ValueError(f"Ambiguous extrusion in layer {layer}")
            # For the supplied five-layer raft, skip the two filler layers when
            # selecting the print's landmarks. Their moves remain in the totals.
            landmark = layer == -3 or (layer >= 0 and not role.startswith("SUPPORT"))
            if landmark and layer not in first_extrusion:
                first_extrusion[layer] = (position["Z"], movement.copy())
            movement["deposited_e_mm"] += deposited
            if landmark:
                last_extrusion[layer] = (position["Z"], movement.copy())
            group = stats["deposition"].setdefault(role, {"segments": 0, "xy_mm": 0.0, "e_mm": 0.0, "z_mm": []})
            group["segments"] += 1
            group["xy_mm"] += distance
            group["e_mm"] += deposited
            if position["Z"] not in group["z_mm"]:
                group["z_mm"].append(position["Z"])

    if engine != "Cura_SteamEngine 5.13.0" or sorted(slices)[-3:] != [0, 1, 2]:
        raise ValueError("Expected Cura 5.13.0 with three initial model layers")
    if not slices or min(slices) >= 0 or not all(item["deposition"] for item in slices.values()):
        raise ValueError("Expected extrusion on the raft and every measured layer")
    if not {-3, 0, 1, 2}.issubset(first_extrusion):
        raise ValueError("Expected the supplied Cura reference's raft and model landmarks")
    transitions = []
    for start, end in ((-3, 0), (0, 1), (1, 2)):
        first_z, before = last_extrusion[start]
        second_z, after = first_extrusion[end]
        transitions.append({"from_layer": start, "to_layer": end, "from_z_mm": first_z,
                            "to_z_mm": second_z,
                            **{key: after[key] - before[key] for key in before}})
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {"source_sha256": digest, "engine": engine, "layers": slices, "transitions": transitions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gcode", type=Path)
    parser.add_argument("--check", type=Path, help="Compare against a saved measurement JSON")
    args = parser.parse_args()
    # JSON normalizes integer layer keys to strings before comparison with a saved result.
    output = json.dumps(measure(args.gcode), indent=2)
    if args.check:
        if json.loads(output) != json.loads(args.check.read_text(encoding="utf-8")):
            parser.exit(1, "Cura reference G-code measurements differ\n")
        print("Cura reference G-code measurements match")
    else:
        print(output)


if __name__ == "__main__":
    main()
