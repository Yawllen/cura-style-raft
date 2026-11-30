"""Validated, already-resolved Cura settings and layer schedule."""
from dataclasses import dataclass
import json
import math


def _cura_microns(value):
    # CuraEngine rounds each length to microns before accumulating layer positions.
    return int(value * 1000 + (.5 if value >= 0 else -.5))


@dataclass(frozen=True)
class Config:
    settings: dict
    provenance: dict | None = None

    def __post_init__(self):
        s = self.settings
        if not isinstance(s, dict):
            raise ValueError("settings must be a mapping")
        required = ("machine_width", "machine_depth", "machine_height", "machine_nozzle_size",
                    "material_diameter", "layer_height_0", "layer_height", "raft_base_thickness",
                    "raft_interface_thickness", "raft_surface_thickness", "raft_airgap",
                    "layer_0_z_overlap", "raft_base_line_width", "raft_interface_line_width",
                    "raft_surface_line_width")
        for key in required:
            value = s.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{key} must be a finite number")
            if value < 0 or (value == 0 and key not in ("raft_airgap", "layer_0_z_overlap")):
                raise ValueError(f"invalid {key}")
        for key in ("raft_interface_layers", "raft_surface_layers"):
            if type(s.get(key)) is not int or s[key] < 0:
                raise ValueError(f"invalid {key}")
        if s["raft_interface_layers"] + s["raft_surface_layers"] > 255:
            raise ValueError("Raft may contain at most 256 layers in Orca")
        if s.get("machine_extruder_count") != 1:
            raise ValueError("exactly one extruder is supported")
        if s.get("machine_shape") != "rectangular":
            raise ValueError("only rectangular beds are supported")
        if s.get('machine_disallowed_areas', []) or s.get('nozzle_disallowed_areas', []):
            raise ValueError('bed exclusion polygons are unsupported')
        if s.get("adhesion_type") != "raft":
            raise ValueError("adhesion_type must be raft")
        for key in ("support_enable", "magic_spiralize", "adaptive_layer_height_enabled"):
            if key not in s or s[key] not in (False, 0, 0.0):
                raise ValueError(f"{key} must be explicitly disabled")
        for section in ("interface", "surface"):
            offset = s.get(f"raft_{section}_z_offset", 0)
            thickness = s[f"raft_{section}_thickness"]
            if type(offset) not in (float, int) or not math.isfinite(offset) or not -thickness < offset <= thickness:
                raise ValueError(f"Raft {section} Z offset must keep the extrusion heights increasing")
            if _cura_microns(offset) + _cura_microns(thickness) < 1:
                raise ValueError(f"Raft {section} layer Z positions must be at least 0.001 mm apart")
            if offset and not s[f"raft_{section}_layers"]:
                raise ValueError(f"Raft {section} Z offset requires at least one layer")
        for section in ("base", "interface", "surface"):
            fan = s.get(f"raft_{section}_fan_speed", 0)
            if type(fan) not in (float, int) or not 0 <= fan <= 100:
                raise ValueError(f"Raft {section} fan speed must be between 0 and 100%")
        if s.get("print_sequence") != "all_at_once":
            raise ValueError("sequential printing is unsupported")
        for key in ('machine_start_gcode', 'machine_end_gcode',
                    'machine_extruder_start_code', 'machine_extruder_end_code'):
            if s.get(key, '') != '':
                raise ValueError(f'{key} must be empty for the intermediate Cura slice')
        if s.get("machine_center_is_zero") is not False:
            raise ValueError("only a corner-origin bed is supported")
        for key in ("material_shrinkage_percentage_xy", "material_shrinkage_percentage_z"):
            if s.get(key) != 100:
                raise ValueError(f"{key} must be 100")
        if s.get("retraction_extra_prime_amount") != 0:
            raise ValueError("extra priming is unsupported")
        if s.get('machine_firmware_retract', False):
            raise ValueError('firmware retraction is unsupported')
        matrix = s.get('mesh_rotation_matrix', [[1, 0, 0], [0, 1, 0], [0, 0, 1]])
        if isinstance(matrix, str):
            try:
                matrix = json.loads(matrix)
            except ValueError as exc:
                raise ValueError('invalid mesh rotation matrix') from exc
        if matrix != [[1, 0, 0], [0, 1, 0], [0, 0, 1]]:
            raise ValueError('mesh transforms are unsupported')
        if s.get("machine_gcode_flavor") != "RepRap (Marlin/Sprinter)":
            raise ValueError("only Marlin filament-length extrusion is supported")
        if max(s["layer_height"], s["layer_height_0"], s["raft_base_thickness"], s["raft_interface_thickness"], s["raft_surface_thickness"]) > s["machine_nozzle_size"]:
            raise ValueError("layer thickness exceeds nozzle diameter")
        if _cura_microns(s["raft_base_thickness"]) < 1:
            raise ValueError("Raft base thickness must be at least 0.001 mm")
        if _cura_microns(s['layer_0_z_overlap']) >= _cura_microns(s['layer_height']):
            raise ValueError('overlap would make model layer Z nonmonotonic')
        if self.raft_height() + s["raft_airgap"] + s["layer_height_0"] > s["machine_height"]:
            raise ValueError("raft exceeds machine height")

    def schedule(self):
        s = self.settings
        def mm(key):
            return _cura_microns(s.get(key, 0)) / 1000

        schedule = {"base_heights": [mm("raft_base_thickness")],
                    "interface_heights": [mm("raft_interface_thickness")] * s["raft_interface_layers"],
                    "surface_heights": [mm("raft_surface_thickness")] * s["raft_surface_layers"],
                    "airgap": mm("raft_airgap"), "overlap": mm("layer_0_z_overlap"),
                    "first_model_height": s["layer_height_0"], "model_layer_height": s["layer_height"]}
        for section in ("interface", "surface"):
            if offset := mm(f"raft_{section}_z_offset"):
                schedule[f"{section}_z_offset"] = offset
        return schedule

    def raft_height(self):
        sc = self.schedule()
        return (sum(sc["base_heights"] + sc["interface_heights"] + sc["surface_heights"])
                + sc.get("interface_z_offset", 0) + sc.get("surface_z_offset", 0))

    def model_z(self, layer):
        if type(layer) is not int or layer < 0:
            raise ValueError("model layer must be nonnegative")
        sc = self.schedule()
        first = _cura_microns(sc["first_model_height"]) / 1000
        normal = _cura_microns(sc["model_layer_height"]) / 1000
        return self.raft_height() + sc["airgap"] + first + (layer * normal - sc["overlap"] if layer else 0)


def reference_config(definition_path, machine, overrides=None, extruder_definition_path=None):
    """Brief-derived settings; machine dimensions and material are supplied by the caller."""
    from .cura_compat import resolve_definition

    required = {'machine_width', 'machine_depth', 'machine_height', 'machine_nozzle_size', 'material_diameter'}
    if not required.issubset(machine):
        raise ValueError('machine must specify: ' + ', '.join(sorted(required)))
    values = {'adhesion_type': 'raft', 'layer_height_0': 0.2, 'layer_height': 0.15,
              'raft_margin': 3.0, 'raft_airgap': 0.25, 'layer_0_z_overlap': 0.125,
              'raft_interface_layers': 1, 'raft_surface_layers': 3,
              'support_enable': False, 'magic_spiralize': False,
              'adaptive_layer_height_enabled': False, 'machine_center_is_zero': False,
              'machine_shape': 'rectangular', 'machine_extruder_count': 1,
              'print_sequence': 'all_at_once', 'machine_gcode_flavor': 'RepRap (Marlin/Sprinter)',
              'raft_interface_z_offset': 0, 'raft_surface_z_offset': 0,
              'material_shrinkage_percentage_xy': 100, 'material_shrinkage_percentage_z': 100,
              'retraction_extra_prime_amount': 0, 'machine_start_gcode': '', 'machine_end_gcode': '',
              'machine_extruder_start_code': '', 'machine_extruder_end_code': ''}
    values.update(machine)
    if overrides:
        values.update(overrides)
    return Config(resolve_definition(definition_path, values, extruder_definition_path),
                  {'preset': 'Cura 5.13 Reference', 'source': 'brief; original Gcode/JSON missing',
                   'widths': 'approximate, derived from the pinned Cura definition and supplied nozzle'})
