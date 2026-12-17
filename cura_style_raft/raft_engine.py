"""Run a fixed CuraEngine invocation and export only verified extracted data."""
import json
import hashlib
import math
import os
from pathlib import Path
import re
import subprocess
import struct
import tempfile

from .cura_compat import check_resolved
from .validation.gcode import extract_gcode


_STL_LIMIT_SETTINGS = (
    'machine_width', 'machine_depth', 'machine_height', 'raft_base_thickness',
    'raft_interface_layers', 'raft_interface_thickness', 'raft_surface_layers',
    'raft_surface_thickness', 'raft_airgap', 'layer_height_0', 'layer_height',
)


def _engine_error(code, log):
    errors = [line.strip() for line in log.splitlines()
              if re.search(r"\[(error|critical)\]|^Error:", line, re.IGNORECASE)]
    if errors:
        return f"Сбой CuraEngine (код {code}). Диагностика CuraEngine: " + " | ".join(errors[-3:])[-1000:]
    if code in (0xC000013A, -1073741510):
        return "Windows прервала работу CuraEngine во время создания подложки (0xC000013A)"
    return f"CuraEngine не удалось создать подложку (код завершения {code})"


def _validate_stl(path, settings, cancelled=None, *, check_model_bounds=True):
    bounds = (settings['machine_width'], settings['machine_depth'], settings['machine_height'])
    count = 0
    min_z = float('inf')
    max_z = 0.0

    def vertex(point):
        nonlocal count, min_z, max_z
        count += 1
        if not all(math.isfinite(v) for v in point):
            raise ValueError(f'В STL-модели найдена нечисловая координата вершины: {path}')
        if check_model_bounds:
            if any(not 0 <= v <= bounds[i] for i, v in enumerate(point)):
                raise ValueError(f'Вершина STL-модели выходит за пределы области печати: {path}')
            min_z = min(min_z, point[2])
            max_z = max(max_z, point[2])

    with path.open('rb') as source:
        header = source.read(84)
        triangles = struct.unpack('<I', header[80:84])[0] if len(header) == 84 else 0
        if triangles and 84 + triangles * 50 == path.stat().st_size:
            for index in range(triangles):
                if index % 1024 == 0 and cancelled and cancelled():
                    raise RuntimeError('Создание подложки отменено')
                values = struct.unpack('<12fH', source.read(50))
                for i in (3, 6, 9):
                    vertex(values[i:i + 3])
        else:
            source.seek(0)
            for index, raw in enumerate(source):
                if index % 1024 == 0 and cancelled and cancelled():
                    raise RuntimeError('Создание подложки отменено')
                words = raw.split()
                if words and words[0].lower() == b'vertex':
                    if len(words) != 4:
                        raise ValueError(f'Некорректная вершина STL-модели: {path}')
                    try:
                        vertex(tuple(float(x) for x in words[1:]))
                    except ValueError as exc:
                        raise ValueError(f'Некорректная вершина STL-модели: {path}') from exc
    if count < 3 or count % 3:
        raise ValueError(f'Файл STL пуст или некорректен: {path}')
    if not check_model_bounds:
        return
    if min_z > 0.001:
        raise ValueError(f'Модель STL не касается стола: {path}')
    clearance = (settings['raft_base_thickness']
                 + settings['raft_interface_layers'] * settings['raft_interface_thickness']
                 + settings['raft_surface_layers'] * settings['raft_surface_thickness']
                 + settings['raft_airgap'])
    # Cura can round the last printable layer above the STL's highest vertex.
    layer_allowance = max(settings['layer_height_0'], settings['layer_height'])
    if max_z + clearance + layer_allowance > bounds[2]:
        raise ValueError(f'Высота модели STL с зазором подложки превышает высоту принтера: {path}')


def _run(command, cwd, cancelled):
    if cancelled and cancelled():
        raise RuntimeError('Создание подложки отменено')
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    # Named files under plugin storage can be opened by path under Orca's audit.
    with tempfile.NamedTemporaryFile(dir=cwd) as empty, tempfile.NamedTemporaryFile(dir=cwd) as log:
        process = subprocess.Popen(command, executable=command[0], cwd=cwd,
                                   stdout=log, stderr=subprocess.STDOUT, shell=False, stdin=empty,
                                   creationflags=creationflags)
        try:
            while process.poll() is None:
                if cancelled and cancelled():
                    raise RuntimeError('Создание подложки отменено')
                if os.fstat(log.fileno()).st_size > 16 * 1024 * 1024:
                    raise RuntimeError('Журнал CuraEngine превышает 16 МиБ')
                try:
                    process.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        size = log.seek(0, os.SEEK_END)
        if size > 16 * 1024 * 1024:
            raise RuntimeError('Журнал CuraEngine превышает 16 МиБ')
        log.seek(max(0, size - 65536))
        return process.returncode, log.read().decode('utf-8', errors='replace')


def _file_stamp(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def _verify_inputs(models, settings, engine, definition, work, cancelled, reuse, *, check_model_bounds,
                   trusted_stl_stamps=None):
    cache_path = work / '.cura-raft-verified.json' if reuse else None
    cached = {}
    if cache_path is not None:
        try:
            data = json.loads(cache_path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                cached = data
        except (FileNotFoundError, ValueError):
            pass

    limits = [settings[key] for key in _STL_LIMIT_SETTINGS] if check_model_bounds else []
    cached_models = cached.get('models') if cached.get('limits') == limits else None
    verified_models = {}
    for model in models:
        if cancelled and cancelled():
            raise RuntimeError('Создание подложки отменено')
        stamp = _file_stamp(model)
        if model.suffix.lower() != '.stl' or not model.is_file() or stamp[2] <= 0:
            raise ValueError(f'Некорректная STL-модель: {model}')
        trusted_stamp_matches = (not check_model_bounds and isinstance(trusted_stl_stamps, dict)
                                 and trusted_stl_stamps.get(str(model)) == stamp)
        if (not trusted_stamp_matches and
                (not isinstance(cached_models, dict) or cached_models.get(str(model)) != stamp)):
            _validate_stl(model, settings, cancelled, check_model_bounds=check_model_bounds)
        verified_models[str(model)] = stamp

    check_resolved(definition, settings)
    identity = [str(engine), *_file_stamp(engine)]
    supports_raft_plan = cached.get('raft_plan')
    supports_slice_cache = cached.get('raft_slice_cache')
    if (cached.get('engine') != identity or type(supports_raft_plan) is not bool
            or type(supports_slice_cache) is not bool):
        _, banner = _run([str(engine)], str(work), cancelled)
        if not re.search(r'Cura_SteamEngine version 5\.13\.0(?:\b|$)', banner):
            raise ValueError('Движок не распознан как CuraEngine 5.13.0')
        if _file_stamp(engine) != identity[1:]:
            raise RuntimeError('Файл CuraEngine изменился во время проверки версии')
        banner_lines = [line.strip() for line in banner.splitlines()]
        supports_raft_plan = 'Cura_RaftPlan version 1' in banner_lines
        supports_slice_cache = 'Cura_RaftSliceCache version 1' in banner_lines
    if cache_path is not None:
        cache_path.write_text(json.dumps({'limits': limits, 'models': verified_models, 'engine': identity,
                                          'raft_plan': supports_raft_plan,
                                          'raft_slice_cache': supports_slice_cache}), encoding='utf-8')
    return supports_raft_plan, supports_slice_cache


def _raft_slice_cache_args(mode, work, engine, definition, models, settings_digest):
    # On read the last mesh is the newly exported support footprint. A new
    # engine, configuration or model export selects a different cache directory.
    source_models = models[:-1] if mode == 'read' else models
    if not source_models:
        return []
    inputs = [[str(path), _file_stamp(path)] for path in (engine, definition, *source_models)]
    digest = hashlib.sha256(json.dumps([settings_digest, inputs]).encode()).hexdigest()
    directory = work / f'.cura-raft-slices-{digest}'
    if mode == 'write':
        try:
            directory.mkdir(exist_ok=True)
        except OSError:
            return []
    if directory.is_dir():
        return [f'--raft-slice-cache-{mode}', str(directory)]
    return []


def generate(stl_paths, config, engine_path, definition_path, work_dir, output_path, cancelled=None,
             source_gcode_path=None, *, include_diagnostics=True, reuse_verified_inputs=False,
             check_model_bounds=True, trusted_stl_stamps=None, raft_slice_cache=None):
    engine = Path(engine_path).resolve(strict=True)
    definition = Path(definition_path).resolve(strict=True)
    work = Path(work_dir).resolve(strict=True)
    output = Path(output_path).resolve() if output_path is not None else None
    source_output = Path(source_gcode_path).resolve() if source_gcode_path is not None else None
    models = [Path(path).resolve(strict=True) for path in stl_paths]
    if not models or not work.is_dir() or not engine.is_file() or not definition.is_file():
        raise ValueError('Некорректный движок, файл определений, рабочая папка или список моделей')
    if output is not None and (output in models or output in (engine, definition)):
        raise ValueError('Выходной файл не должен перезаписывать входной')
    if output is not None and output.suffix.lower() != '.json':
        raise ValueError('Для выходного файла требуется формат JSON')
    if source_output and (source_output in models or source_output in (engine, definition, output)
                          or source_output.suffix.lower() != '.gcode'):
        raise ValueError('Диагностический G-code нужно сохранить в отдельный файл .gcode')
    supports_raft_plan, supports_slice_cache = _verify_inputs(
        models, config.settings, engine, definition, work, cancelled, reuse_verified_inputs,
        check_model_bounds=check_model_bounds, trusted_stl_stamps=trusted_stl_stamps)
    raft_only = supports_raft_plan and not include_diagnostics and source_output is None
    with tempfile.TemporaryDirectory(prefix='cura-raft-', dir=work) as tmp:
        gcode = Path(tmp) / 'source.gcode'
        settings = dict(config.settings)
        settings.update({'machine_start_gcode': '', 'machine_end_gcode': '', 'center_object': False,
                         'mesh_position_x': 0, 'mesh_position_y': 0, 'mesh_position_z': 0,
                         'mesh_rotation_matrix': '[[1,0,0],[0,1,0],[0,0,1]]',
                         'machine_firmware_retract': False, 'relative_extrusion': False})
        # Cura adds half the bed dimensions when machine_center_is_zero is false.
        if not settings.get('machine_center_is_zero'):
            settings['mesh_position_x'] = -settings['machine_width'] / 2
            settings['mesh_position_y'] = -settings['machine_depth'] / 2
        resolved_file = Path(tmp) / 'resolved.json'
        resolved_bytes = json.dumps({'global': settings, 'extruder.0': settings}, sort_keys=True,
                                    separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('utf-8')
        settings_digest = hashlib.sha256(resolved_bytes).hexdigest()
        resolved_file.write_bytes(resolved_bytes)
        cmd = [str(engine), 'slice', '-j', str(definition), '-r', str(resolved_file)]
        for model in models:
            cmd.extend(['-l', str(model), '-s', 'center_object=false',
                        '-s', f"mesh_position_x={settings['mesh_position_x']}",
                        '-s', f"mesh_position_y={settings['mesh_position_y']}", '-s', 'mesh_position_z=0'])
        cmd.extend(['-o', str(gcode)])
        if raft_only:
            cache_args = []
            if (supports_slice_cache and reuse_verified_inputs and not check_model_bounds
                    and raft_slice_cache in ('write', 'read')):
                cache_args = _raft_slice_cache_args(raft_slice_cache, work, engine, definition,
                                                    models, settings_digest)
            code, log = _run([*cmd[:2], '--raft-plan', *cache_args, *cmd[2:]], str(work), cancelled)
            if code == 42 and any('CURA_RAFT_PLAN_UNSUPPORTED: ' in line for line in log.splitlines()):
                gcode.unlink(missing_ok=True)
                raft_only = False
                code, log = _run(cmd, str(work), cancelled)
        else:
            code, log = _run(cmd, str(work), cancelled)
        if code or not gcode.is_file() or not (0 < gcode.stat().st_size <= 1024 * 1024 * 1024):
            raise RuntimeError(_engine_error(code, log))
        if cancelled and cancelled():
            raise RuntimeError('Создание подложки отменено')
        plan = extract_gcode(gcode, config, cancelled, include_diagnostics=include_diagnostics,
                             raft_only=raft_only)
        plan['provenance']['inputs'] = [p.name for p in models]
        plan['provenance']['filament_diameter_mm'] = settings['material_diameter']
        plan['provenance']['settings_sha256'] = settings_digest
        if config.provenance:
            plan['provenance']['profile'] = config.provenance
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
        temp_name = source_temp = None
        try:
            if output is not None:
                with tempfile.NamedTemporaryFile(mode='w', prefix='.cura-raft-', suffix='.json',
                                                 dir=output.parent, encoding='utf-8', newline='\n',
                                                 delete=False) as target:
                    temp_name = target.name
                    json.dump(plan, target, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
                    target.flush()
                    os.fsync(target.fileno())
            if source_output:
                source_output.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(prefix='.cura-raft-', suffix='.gcode',
                                                 dir=source_output.parent, delete=False) as target:
                    source_temp = target.name
                    with gcode.open('rb') as original:
                        while True:
                            if cancelled and cancelled():
                                raise RuntimeError('Создание подложки отменено')
                            chunk = original.read(1024 * 1024)
                            if not chunk:
                                break
                            target.write(chunk)
                    target.flush()
                    os.fsync(target.fileno())
            if cancelled and cancelled():
                raise RuntimeError('Создание подложки отменено')
            if source_output:
                os.replace(source_temp, source_output)
            if output is not None:
                os.replace(temp_name, output)
        finally:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
            if source_temp and os.path.exists(source_temp):
                os.unlink(source_temp)
    return plan
