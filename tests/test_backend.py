import copy
import math
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cura_style_raft import Config, extract_gcode, compare_plan, generate
from cura_style_raft.raft_engine import _run, _validate_stl


def settings():
    return {'machine_width': 220, 'machine_depth': 220, 'machine_height': 250,
            'machine_nozzle_size': .4, 'material_diameter': 1.75,
            'layer_height_0': .2, 'layer_height': .15, 'raft_base_thickness': .24,
            'raft_interface_thickness': .225, 'raft_surface_thickness': .15,
            'raft_airgap': .25, 'layer_0_z_overlap': .125,
            'raft_base_line_width': .8, 'raft_interface_line_width': .8,
            'raft_surface_line_width': .4, 'raft_interface_layers': 1,
            'raft_surface_layers': 3, 'machine_extruder_count': 1,
            'machine_shape': 'rectangular', 'adhesion_type': 'raft',
            'support_enable': False, 'magic_spiralize': False,
            'adaptive_layer_height_enabled': False, 'raft_interface_z_offset': 0,
            'raft_surface_z_offset': 0, 'print_sequence': 'all_at_once',
            'machine_gcode_flavor': 'RepRap (Marlin/Sprinter)', 'machine_center_is_zero': False,
            'material_shrinkage_percentage_xy': 100, 'material_shrinkage_percentage_z': 100,
            'retraction_extra_prime_amount': 0}


def sample():
    lines = ['G90', 'M82', 'G92 E0', 'G1 X10 Y10 F1200']
    for tag, z in zip(range(-5, 3), (.24, .465, .615, .765, .915, 1.365, 1.39, 1.54)):
        lines.extend([f';LAYER:{tag}', f'G0 Z{z}', 'G1 E-1 F1200',
                      'G1 X11', 'G1 E0', 'G1 X12 E1 F900', 'G92 E0', 'G0 X10'])
    return '\n'.join(lines) + '\n'


class ParserTests(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'source.gcode'
            path.write_text(text, encoding='utf-8')
            return extract_gcode(path, Config(settings()))

    def test_schedule_preserves_transition(self):
        c = Config(settings())
        self.assertAlmostEqual(c.model_z(0), 1.365)
        self.assertAlmostEqual(c.model_z(1), 1.390)
        self.assertAlmostEqual(c.model_z(2), 1.540)
        self.assertAlmostEqual(c.model_z(1) - c.model_z(0), .025)

    def test_retract_g92_and_complete_stream(self):
        plan = self.parse(sample())
        area = math.pi * (1.75 / 2) ** 2
        self.assertEqual(len(plan['layers']), 5)
        self.assertEqual(plan['provenance']['coordinates'], 'plate-local-mm')
        self.assertEqual(plan['provenance']['machine']['nozzle_diameter'], 0.4)
        self.assertEqual(plan['provenance']['machine']['bed_width'], 220)
        for layer in plan['layers']:
            self.assertEqual(len(layer['paths']), 1)
            self.assertAlmostEqual(layer['paths'][0]['mm3_per_mm'], area)
        self.assertEqual(sum(1 for m in plan['source_stream'] if m['volume_mm3'] > 0), 8)

    def test_relative_modes(self):
        text = sample().replace('G1 X12 E1 F900', 'G91\nM83\nG1 X1 E1 F900\nG90\nM82')
        self.assertEqual(len(self.parse(text)['layers']), 5)

    def test_accepts_a_utf8_byte_order_mark(self):
        self.assertEqual(self.parse('\ufeff' + sample()), self.parse(sample()))

    def test_marlin_g90_g91_clear_e_override(self):
        variants = ('M83\nG90\nG1 X12 E1 F900\nG1 X13 E2',
                    'M82\nG91\nG1 X1 E1 F900\nG1 X1 E1\nG90')
        for motion in variants:
            with self.subTest(motion=motion):
                text = sample().replace('G1 X12 E1 F900', motion, 1)
                paths = self.parse(text)['layers'][0]['paths']
                self.assertEqual(len(paths), 2)
                self.assertAlmostEqual(paths[0]['mm3_per_mm'], paths[1]['mm3_per_mm'])

    def test_nonmonotonic_and_unsupported(self):
        for text in (sample().replace(';LAYER:-4', ';LAYER:-5'),
                     sample().replace('G1 X12 E1 F900', 'G2 X12 E1 F900', 1),
                     sample().replace('G1 X12 E1 F900', 'M200 D1.75', 1)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.parse(text)

    def test_firmware_factors_must_be_identity(self):
        self.parse(sample().replace('M82', 'M82\nM220 S100\nM221 S100', 1))
        for command in ('M220 S90', 'M221 S110', 'M221', 'M220 S100 T0'):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.parse(sample().replace('M82', 'M82\n' + command, 1))

    def test_travel_must_stay_inside_printer_limits(self):
        for motion in ('G0 X-100\nG0 X10', 'G0 Z-1\nG0 Z0.24'):
            with self.subTest(motion=motion), self.assertRaisesRegex(ValueError, 'motion outside bed'):
                self.parse(sample().replace(';LAYER:-5', ';LAYER:-5\n' + motion, 1))
        with self.assertRaisesRegex(ValueError, 'motion outside bed'):
            self.parse(sample().replace('G1 X10 Y10 F1200', 'G0 X-1\nG1 X10 Y10 F1200', 1))

    def test_thin_models_and_declared_truncation(self):
        for count in (1, 2):
            text = ';LAYER_COUNT:' + str(count) + '\n' + sample().split(f';LAYER:{count}')[0]
            plan = self.parse(text)
            self.assertTrue(plan['model_layers'][str(count - 1)]['volume_mm3'] > 0)
        with self.assertRaisesRegex(ValueError, 'initial model layers'):
            self.parse(';LAYER_COUNT:3\n' + sample().split(';LAYER:1')[0])

    def test_model_height_includes_raft_clearance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'model.stl'
            path.write_text('solid x\nvertex 1 1 0\nvertex 2 1 0\nvertex 1 1 249.9\nendsolid x\n')
            with self.assertRaisesRegex(ValueError, 'raft clearance'):
                _validate_stl(path, settings())
            path.write_text('solid x\nvertex 1 1 0\nvertex 2 1 0\nvertex 1 1 1.83\nendsolid x\n')
            config = settings()
            config.update({'machine_height': 3, 'layer_0_z_overlap': 0})
            with self.assertRaisesRegex(ValueError, 'raft clearance'):
                _validate_stl(path, config)

    def test_cancel_after_engine_preserves_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            engine, definition, stl = (folder / name for name in ('engine.exe', 'definition.json', 'model.stl'))
            for path in (engine, definition, stl):
                path.write_text('x')
            output = folder / 'plan.json'
            output.write_text('old plan')
            calls = []

            def run(command, cwd, cancelled):
                calls.append(command)
                if len(calls) == 1:
                    return 0, 'Cura_SteamEngine version 5.13.0'
                Path(command[command.index('-o') + 1]).write_text('mock')
                return 0, ''

            with patch('cura_style_raft.raft_engine._run', side_effect=run), \
                 patch('cura_style_raft.raft_engine._validate_stl'), \
                 patch('cura_style_raft.raft_engine.check_resolved'):
                with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                    generate([stl], Config(settings()), engine, definition, folder, output,
                             cancelled=lambda: len(calls) == 2)
            self.assertEqual(len(calls), 2)
            self.assertEqual(output.read_text(), 'old plan')

    def test_wait_failure_reaps_child_and_cleans_up_temporary_files(self):
        children = []
        real_popen = subprocess.Popen

        def start_child(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            children.append(child)
            real_wait = child.wait

            def wait(timeout=None):
                if timeout == 0.1:
                    raise RuntimeError('wait failed')
                return real_wait(timeout=timeout)

            child.wait = wait
            return child

        try:
            with tempfile.TemporaryDirectory() as tmp, \
                 patch('cura_style_raft.raft_engine.subprocess.Popen', side_effect=start_child):
                with self.assertRaisesRegex(RuntimeError, 'wait failed'):
                    _run([sys.executable, '-c', 'import time; time.sleep(60)'], tmp, None)
                self.assertEqual(len(children), 1)
                self.assertIsNotNone(children[0].poll())
                self.assertEqual(list(Path(tmp).iterdir()), [])
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()

    def test_complete_comparison_reports_later_motion(self):
        plan = self.parse(sample())
        changed = copy.deepcopy(plan)
        changed['source_stream'][-1]['to'][0] += 1
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'reference.json'
            path.write_text(json.dumps(plan), encoding='utf-8')
            self.assertTrue(compare_plan(plan, path)['matches'])
            result = compare_plan(changed, path)
            self.assertFalse(result['matches'])
            self.assertTrue(any('source_stream' in item['path'] for item in result['differences']))
        self.assertTrue(plan['measurements']['transition_moves'])

    def test_invalid_config(self):
        for key, value in [('machine_nozzle_size', float('nan')), ('machine_shape', 'elliptic'),
                           ('support_enable', True), ('raft_interface_layers', -1),
                           ('machine_extruder_count', 2), ('machine_start_gcode', 'G28\nG1 X0'),
                           ('machine_extruder_start_code', 'G28')]:
            invalid = copy.deepcopy(settings())
            invalid[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                Config(invalid)


if __name__ == '__main__':
    unittest.main()
