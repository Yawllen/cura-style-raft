"""Opt-in integration against the user's actual, fully resolved Cura stack."""
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cura_style_raft import Config, generate, reference_config
from cura_style_raft.raft_engine import _run


def box(x0, y0, x1, y1, height=2):
    v = [(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0),
         (x0, y0, height), (x1, y0, height), (x1, y1, height), (x0, y1, height)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
             (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
             (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return [[v[i] for i in face] for face in faces]


def stl(path, boxes, z_offset=0):
    lines = ['solid fixture']
    for bounds in boxes:
        for triangle in box(*bounds):
            lines.extend(('facet normal 0 0 0', 'outer loop'))
            lines.extend('vertex %s %s %s' % (x, y, z + z_offset) for x, y, z in triangle)
            lines.extend(('endloop', 'endfacet'))
    path.write_text('\n'.join(lines + ['endsolid fixture', '']), encoding='ascii')


@unittest.skipUnless(os.environ.get('CURA_RAFT_INTEGRATION') == '1', 'explicit opt-in required')
class EngineTests(unittest.TestCase):
    def test_geometries_and_all_motion_volumes(self):
        if os.environ.get('CURA_RAFT_SETTINGS'):
            config = Config(json.loads(Path(os.environ['CURA_RAFT_SETTINGS']).read_text(encoding='utf-8')))
        else:
            # This is a synthetic test printer, not a user's profile.
            config = reference_config(os.environ['CURA_RAFT_DEFINITION'],
                                      {'machine_width': 220, 'machine_depth': 220,
                                       'machine_height': 250, 'machine_nozzle_size': 0.4,
                                       'material_diameter': 1.75})
        self.assertAlmostEqual(config.model_z(1) - config.model_z(0), 0.025)
        geometries = {
            'rectangle': [(40, 40, 60, 60)],
            'disjoint': [(40, 40, 50, 50), (65, 40, 75, 50)],
            'ring': [(40, 40, 70, 44), (40, 66, 70, 70), (40, 44, 44, 66), (66, 44, 70, 66)],
            'thin_islands': [(40, 40, 42, 55), (48, 40, 50, 55), (56, 40, 58, 55)],
            'close_models': [(40, 40, 50, 50), (51, 40, 61, 50)],
            'complex': [(40, 40, 50, 70), (50, 40, 70, 50), (60, 50, 70, 65)],
            'one_layer': [(40, 40, 60, 60, .2)],
            'two_layers': [(40, 40, 60, 60, .3)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, boxes in geometries.items():
                with self.subTest(name=name):
                    model = Path(tmp) / f'{name}.stl'
                    stl(model, boxes)
                    plan = generate([model], config, os.environ['CURA_RAFT_ENGINE'],
                                    os.environ['CURA_RAFT_DEFINITION'], tmp, Path(tmp) / f'{name}.json')
                    self.assertEqual(plan['provenance']['filament_diameter_mm'], config.settings['material_diameter'])
                    self.assertRegex(plan['provenance']['settings_sha256'], r'^[0-9a-f]{64}$')
                    tags = sorted({m['layer'] for m in plan['source_stream'] if m['layer'] < 0})
                    for tag, layer in zip(tags, plan['layers']):
                        source = [m for m in plan['source_stream'] if m['layer'] == tag and m['volume_mm3'] > 0]
                        self.assertEqual(len(source), len(layer['paths']))
                        for move, path in zip(source, layer['paths']):
                            length = math.dist(path['points'][0], path['points'][1])
                            self.assertAlmostEqual(path['mm3_per_mm'] * length, move['volume_mm3'])
                            self.assertEqual(path['points'], [move['from'][:2], move['to'][:2]])
                        kind = layer['kind']
                        expected = (config.settings[f'raft_{kind}_line_width'] * layer['height']
                                    * config.settings[f'raft_{kind}_flow'] / 100)
                        filament_area = math.pi * (config.settings['material_diameter'] / 2) ** 2
                        long_paths = [p for p in layer['paths'] if math.dist(*p['points']) >= 5]
                        self.assertTrue(long_paths, f'{name}: no long {kind} extrusion')
                        # E is printed to 5 decimals and XY to 0.001 mm in CuraEngine 5.13.
                        self.assertTrue(any(abs(p['mm3_per_mm'] - expected) <=
                                            (filament_area * 0.00001 + expected * math.sqrt(2) * 0.001)
                                            / math.dist(*p['points']) + 1e-6 for p in long_paths),
                                        f'{name}: no {kind} segment matches configured volume per mm')

    @unittest.skipUnless(os.environ.get('CURA_RAFT_PLAN_INTEGRATION') == '1', 'requires the patched CuraEngine')
    def test_raft_plan_matches_full_slice_including_support_footprint(self):
        examples = Path(__file__).resolve().parents[1] / 'examples'
        config = Config(json.loads((examples / 'resolved-settings.json').read_text(encoding='utf-8')))
        engine = os.environ['CURA_RAFT_ENGINE']
        definition = os.environ['CURA_RAFT_DEFINITION']
        raft_only_runs = []
        cache_hits = []

        def run_one_thread(command, cwd, cancelled):
            cmd = [*command[:2], '-m1', *command[2:]] if len(command) > 1 else command
            result = _run(cmd, cwd, cancelled)
            if '--raft-plan' in command:
                raft_only_runs.append(result[0])
            if '--raft-slice-cache-read' in command:
                cache_hits.append('CURA_RAFT_SLICE_CACHE_HIT: ' in result[1])
            return result

        with tempfile.TemporaryDirectory() as tmp, \
             patch('cura_style_raft.raft_engine._run', side_effect=run_one_thread):
            footprint = Path(tmp) / 'support-footprint.stl'
            stl(footprint, [(68, 38, 72, 44, .35)])
            sunk = Path(tmp) / 'sunk.stl'
            stl(sunk, [(40, 40, 60, 60, 2)], z_offset=-.05)
            for name, support in (('rectangle', False), ('ring', False), ('one_layer', False),
                                  ('rectangle', True), ('sunk', False)):
                with self.subTest(model=name, support_footprint=support):
                    meshes = [sunk if name == 'sunk' else examples / f'{name}.stl']
                    if support:
                        meshes.append(footprint)
                    check_bounds = name != 'sunk'
                    baseline = generate(meshes, config, engine, definition, tmp, None, check_model_bounds=check_bounds)
                    raft_only_runs.clear()
                    plan = generate(meshes, config, engine, definition, tmp, None, include_diagnostics=False,
                                    check_model_bounds=check_bounds)
                    self.assertEqual(raft_only_runs, [0])
                    if support:
                        options = dict(include_diagnostics=False, reuse_verified_inputs=True, check_model_bounds=False)
                        generate(meshes[:-1], config, engine, definition, tmp, None, raft_slice_cache='write', **options)
                        cached = generate(meshes, config, engine, definition, tmp, None, raft_slice_cache='read', **options)
                        self.assertEqual(cache_hits, [True])
                        self.assertEqual((cached['schedule'], cached['layers']), (plan['schedule'], plan['layers']))
                    self.assertEqual(baseline['schedule'], plan['schedule'])
                    self.assertEqual(len(baseline['layers']), len(plan['layers']))
                    for expected, actual in zip(baseline['layers'], plan['layers']):
                        self.assertEqual(len(expected['paths']), len(actual['paths']))
                        self.assertEqual({k: v for k, v in expected.items() if k != 'paths'},
                                         {k: v for k, v in actual.items() if k != 'paths'})
                        for want, got in zip(expected['paths'], actual['paths']):
                            self.assertEqual(want['points'], got['points'])
                            for key in ('width', 'mm3_per_mm', 'speed_mm_s'):
                                self.assertAlmostEqual(want[key], got[key], places=6)


if __name__ == '__main__':
    unittest.main()
