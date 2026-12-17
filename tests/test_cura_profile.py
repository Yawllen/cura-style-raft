"""The pinned source definitions are supplied by the integration environment."""
import os
from pathlib import Path
import tempfile
import unittest

from cura_style_raft import reference_config

DEFINITION = Path(os.environ.get('CURA_RAFT_DEFINITION', Path(__file__).resolve().parents[2] / 'fdmprinter.def.json'))
MACHINE = {'machine_width': 220, 'machine_depth': 220, 'machine_height': 250,
           'machine_nozzle_size': 0.4, 'material_diameter': 1.75}


@unittest.skipUnless(DEFINITION.is_file() and DEFINITION.with_name('fdmextruder.def.json').is_file(), 'pinned Cura definitions unavailable')
class DefinitionTests(unittest.TestCase):
    def test_single_extruder_reference_resolves_official_files(self):
        config = reference_config(DEFINITION, MACHINE)
        self.assertAlmostEqual(config.settings['raft_base_thickness'], 0.24)
        self.assertAlmostEqual(config.settings['raft_interface_thickness'], 0.225)
        self.assertAlmostEqual(config.settings['raft_surface_thickness'], 0.15)
        self.assertAlmostEqual(config.settings['raft_base_line_width'], 0.8)
        for key in ('raft_margin', 'raft_base_margin', 'raft_interface_margin', 'raft_surface_margin'):
            self.assertAlmostEqual(config.settings[key], 3.0)
        for key, value in (('raft_interface_line_width', 0.8), ('raft_surface_line_width', 0.4),
                           ('raft_base_line_spacing', 1.6), ('raft_interface_line_spacing', 1.0),
                           ('raft_surface_line_spacing', 0.4)):
            self.assertAlmostEqual(config.settings[key], value)
        self.assertEqual(config.settings['raft_interface_layers'], 1)
        self.assertEqual(config.settings['raft_surface_layers'], 3)
        self.assertAlmostEqual(config.model_z(1) - config.model_z(0), 0.025)
        self.assertEqual(config.settings['machine_nozzle_offset_x'], 0)
        self.assertEqual(config.settings['machine_start_gcode'], '')
        self.assertEqual(config.settings['machine_end_gcode'], '')
        self.assertEqual(config.provenance['source'], 'brief; original Gcode/JSON missing')

    def test_rejects_modified_definition(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fdmprinter.def.json'
            path.write_bytes(DEFINITION.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'не соответствует версии Cura'):
                reference_config(path, MACHINE)
