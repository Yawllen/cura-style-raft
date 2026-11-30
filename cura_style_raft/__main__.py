"""Offline CLI: a JSON file must contain all resolved Cura settings."""
import argparse
import json
from pathlib import Path

from .config import Config, reference_config
from .raft_engine import generate
from .validation.compare import compare_plan


def main():
    parser = argparse.ArgumentParser(description='Extract a raft plan using CuraEngine 5.13.0')
    parser.add_argument('--engine', required=True)
    parser.add_argument('--definition', required=True)
    parser.add_argument('--extruder-definition', help='optional path to the pinned fdmextruder.def.json')
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--settings', help='JSON object of resolved Cura settings')
    selection.add_argument('--machine', help='JSON machine settings for the brief-derived reference preset')
    parser.add_argument('--work-dir', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--source-gcode', help='save the intermediate CuraEngine G-code for diagnostics')
    parser.add_argument('--compare', help='compare every path and recorded move with this separate JSON plan')
    parser.add_argument('models', nargs='+', help='STL files in final bed coordinates')
    args = parser.parse_args()
    inputs = [args.settings or args.machine, args.compare, args.extruder_definition]
    outputs = [args.output, args.source_gcode]
    if any(path and any(out and Path(path).resolve() == Path(out).resolve() for out in outputs) for path in inputs):
        parser.error('output must not overwrite a settings or comparison input')
    with open(args.settings or args.machine, encoding='utf-8') as source:
        data = json.load(source)
    config = Config(data) if args.settings else reference_config(args.definition, data, extruder_definition_path=args.extruder_definition)
    plan = generate(args.models, config, args.engine, args.definition, args.work_dir, args.output,
                    source_gcode_path=args.source_gcode)
    if args.compare:
        result = compare_plan(plan, args.compare)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        if not result['matches']:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
