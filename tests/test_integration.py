"""Opt-in integration against the user's actual, fully resolved Cura stack."""
import json
import math
import os
from pathlib import Path
import tempfile
import unittest

from cura_style_raft import Config, generate, reference_config


def box(x0, y0, x1, y1, height=2):
    v = [(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0),
         (x0, y0, height), (x1, y0, height), (x1, y1, height), (x0, y1, height)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
             (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
             (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return [[v[i] for i in face] for face in faces]


def stl(path, boxes):
    lines = ['solid fixture']
    for bounds in boxes:
        for triangle in box(*bounds):
            lines.extend(('facet normal 0 0 0', 'outer loop'))
            lines.extend('vertex %s %s %s' % point for point in triangle)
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


if __name__ == '__main__':
    unittest.main()
