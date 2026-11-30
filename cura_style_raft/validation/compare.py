"""Compare all recorded moves and raft paths with a separate JSON plan."""
import json
import math


def compare_plan(plan, reference_path, tolerance=1e-6):
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError('invalid comparison tolerance')
    with open(reference_path, encoding='utf-8') as source:
        expected = json.load(source)
    if expected.get('schema') != 'cura-raft/v1' or plan.get('schema') != 'cura-raft/v1':
        raise ValueError('both plans must use cura-raft/v1')
    differences = []

    def compare(a, b, path):
        if isinstance(a, bool) or isinstance(b, bool):
            if a != b or type(a) is not type(b):
                differences.append({'path': path, 'expected': a, 'actual': b})
        elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if not math.isfinite(a) or not math.isfinite(b) or abs(a - b) > tolerance:
                differences.append({'path': path, 'expected': a, 'actual': b})
        elif isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(a.keys() | b.keys()):
                if key not in a or key not in b:
                    differences.append({'path': path + '.' + key, 'expected': a.get(key), 'actual': b.get(key)})
                else:
                    compare(a[key], b[key], path + '.' + key)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                differences.append({'path': path + '.length', 'expected': len(a), 'actual': len(b)})
            for i, (left, right) in enumerate(zip(a, b)):
                compare(left, right, f'{path}[{i}]')
        elif type(a) is not type(b) or a != b:
            differences.append({'path': path, 'expected': a, 'actual': b})

    for key in ('schedule', 'layers', 'source_stream', 'model_layers', 'measurements'):
        if key not in expected or key not in plan:
            differences.append({'path': key, 'expected': 'present', 'actual': 'missing'})
        else:
            compare(expected[key], plan[key], key)
    return {'matches': not differences, 'tolerance': tolerance, 'differences': differences,
            'reference': str(reference_path), 'source': 'caller-supplied JSON; origin not inferred'}
