"""Read Cura's ordered motion stream without modifying the input."""
import math
import re

_WORD = re.compile(r"([A-Za-z])([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
_SAFE_M = {"M104", "M105", "M106", "M107", "M109", "M140", "M190", "M204", "M205", "M400"}


def extract_gcode(path, config, cancelled=None, *, include_diagnostics=True, raft_only=False):
    if raft_only and include_diagnostics:
        raise ValueError('Режим извлечения только подложки несовместим с диагностикой')
    s = config.settings
    schedule = config.schedule()
    layers = []
    z = 0.0
    for kind in ('base', 'interface', 'surface'):
        z += schedule.get(f'{kind}_z_offset', 0.)
        motion = {}
        for setting in ('acceleration', 'jerk'):
            if s.get(setting + '_enabled'):
                motion[setting] = s[f'raft_{kind}_{setting}']
        if f'raft_{kind}_fan_speed' in s:
            motion['fan_percent'] = s[f'raft_{kind}_fan_speed']
        for height in schedule[f'{kind}_heights']:
            z += height
            layer = {'kind': kind, 'z': z, 'height': height, 'paths': []}
            if motion:
                layer['motion'] = motion
            layers.append(layer)
    xyz = {'X': 0.0, 'Y': 0.0, 'Z': 0.0}
    offsets = {'X': 0.0, 'Y': 0.0, 'Z': 0.0}
    e = 0.0
    absolute_xyz = absolute_e = True
    feed = None
    debt = 0.0
    tag = first_tag = previous_tag = None
    stream = [] if include_diagnostics else None
    model_z = None if raft_only else [config.model_z(i) for i in range(3)]
    model = ({str(i): {'z': model_z[i], 'volume_mm3': 0.0, 'length_mm': 0.0}
              for i in range(3)} if include_diagnostics else None)
    seen_model_layers = set()
    highest_model_tag = None
    deposited_model_layers = set()
    last_raft_deposit_line = first_model_deposit_line = None
    layer_count = None
    header_checked = False
    area = math.pi * (s['material_diameter'] / 2) ** 2
    with open(path, 'r', encoding='utf-8') as source:
        for line_no, line in enumerate(source, 1):
            if line_no % 1024 == 1 and cancelled and cancelled():
                raise RuntimeError('Извлечение данных подложки отменено')
            if line_no == 1:
                # Avoid loading a codec and writing its bytecode inside Orca's plugin audit scope.
                line = line.removeprefix('\ufeff')
                header_checked = True
                if raft_only and line.rstrip('\n') != ';CURA_RAFT_PLAN:1':
                    raise ValueError('В заголовке G-code нет признака режима только подложки')
            line = line.strip()
            if line.startswith(';LAYER_COUNT:'):
                try:
                    layer_count = int(line[13:])
                except ValueError as exc:
                    raise ValueError(f'Некорректное число слоёв в строке {line_no}') from exc
                if layer_count < 1:
                    raise ValueError('Некорректное число слоёв модели')
                continue
            if line.startswith(';LAYER:'):
                try:
                    new_tag = int(line[7:])
                except ValueError as exc:
                    raise ValueError(f'Некорректный номер слоя в строке {line_no}') from exc
                if previous_tag is not None and new_tag <= previous_tag:
                    raise ValueError(f'Номера слоёв идут не по порядку в строке {line_no}')
                if raft_only and new_tag >= 0:
                    raise ValueError(f'В плане только подложки обнаружен слой модели в строке {line_no}')
                tag = previous_tag = new_tag
                if first_tag is None:
                    if tag >= 0:
                        raise ValueError('В плане отсутствуют отрицательные номера слоёв подложки')
                    first_tag = tag
                if 0 <= tag < 3:
                    seen_model_layers.add(tag)
                if tag >= 0:
                    highest_model_tag = tag
                if tag >= 3:
                    break
                continue
            code = line.split(';', 1)[0].strip().upper()
            if not code:
                continue
            parts = code.split(maxsplit=1)
            command = parts[0]
            if command in ('G90', 'G91'):
                absolute_xyz = command == 'G90'
                absolute_e = absolute_xyz
                continue
            if command in ('M82', 'M83'):
                absolute_e = command == 'M82'
                continue
            if command in ('M220', 'M221'):
                raw_factor = parts[1] if len(parts) > 1 else ''
                words = _WORD.findall(raw_factor)
                if (_WORD.sub('', raw_factor).strip() or len(words) != 1 or words[0][0] != 'S'
                        or float(words[0][1]) != 100):
                    raise ValueError(f'Неподдерживаемый коэффициент прошивки в строке {line_no}')
                continue
            if command in _SAFE_M:
                continue
            if command == 'T0':
                continue
            if command not in ('G0', 'G1', 'G92'):
                raise ValueError(f'Неподдерживаемая команда {command} в строке {line_no}')
            raw = parts[1] if len(parts) > 1 else ''
            words = _WORD.findall(raw)
            if _WORD.sub('', raw).strip() or len({key for key, _ in words}) != len(words):
                raise ValueError(f'Некорректная команда перемещения в строке {line_no}')
            values = {key: float(value) for key, value in words}
            if any(not math.isfinite(v) for v in values.values()) or set(values) - set('XYZEF'):
                raise ValueError(f'Неподдерживаемый параметр перемещения в строке {line_no}')
            if command == 'G92':
                if 'F' in values or not values:
                    raise ValueError(f'Некорректная команда G92 в строке {line_no}')
                for axis in 'XYZ':
                    if axis in values:
                        offsets[axis] = xyz[axis] - values[axis]
                if 'E' in values:
                    e = values['E']
                continue
            if 'F' in values:
                if values['F'] <= 0:
                    raise ValueError(f'Некорректная скорость подачи в строке {line_no}')
                feed = values['F'] / 60
            start = xyz.copy()
            for axis in 'XYZ':
                if axis in values:
                    xyz[axis] = values[axis] + offsets[axis] if absolute_xyz else xyz[axis] + values[axis]
            for point in (start, xyz):
                if not (0 <= point['X'] <= s['machine_width'] and 0 <= point['Y'] <= s['machine_depth'] and 0 <= point['Z'] <= s['machine_height']):
                    raise ValueError(f'Перемещение выходит за пределы стола в строке {line_no}')
            delta_e = 0.0
            if 'E' in values:
                delta_e = values['E'] - e if absolute_e else values['E']
                e = values['E'] if absolute_e else e + values['E']
            if command == 'G0' and delta_e > 1e-8:
                raise ValueError(f'Экструзия указана для команды G0 в строке {line_no}')
            length = math.dist((start['X'], start['Y']), (xyz['X'], xyz['Y']))
            if delta_e < 0:
                debt -= delta_e
                deposited = 0.0
            else:
                unretract = min(debt, delta_e)
                debt -= unretract
                deposited = delta_e - unretract
                if length > 1e-8 and unretract > 1e-8 and deposited > 1e-8:
                    raise ValueError(f'Неоднозначное перемещение при отмене ретракта в строке {line_no}')
            volume = deposited * area
            if volume > 1e-8 and (length <= 1e-8 or abs(start['Z'] - xyz['Z']) > 0.002):
                raise ValueError(f'Неподдерживаемая продувка или неплоская экструзия в строке {line_no}')
            if tag is None:
                if volume > 1e-8:
                    raise ValueError('Экструзия обнаружена до первого слоя')
                continue
            index = tag - first_tag
            if volume > 1e-8:
                if feed is None:
                    raise ValueError(f'Не задана скорость экструзии в строке {line_no}')
                if tag < 0:
                    if index >= len(layers):
                        raise ValueError('Экструзия во вспомогательном слое не поддерживается')
                    layer = layers[index]
                    if abs(xyz['Z'] - layer['z']) > 0.002:
                        raise ValueError(f'Неожиданная высота Z подложки в строке {line_no}')
                    width = volume / length / layer['height']
                    layer['paths'].append({'points': [[start['X'], start['Y']], [xyz['X'], xyz['Y']]],
                                           'width': width, 'mm3_per_mm': volume / length, 'speed_mm_s': feed})
                    last_raft_deposit_line = line_no
                elif tag < 3:
                    target_z = model_z[tag] if model is None else model[str(tag)]['z']
                    if abs(xyz['Z'] - target_z) > 0.002:
                        raise ValueError(f'Неожиданная высота Z модели в строке {line_no}')
                    deposited_model_layers.add(tag)
                    if model is not None:
                        target = model[str(tag)]
                        target['volume_mm3'] += volume
                        target['length_mm'] += length
                    if tag == 0 and first_model_deposit_line is None:
                        first_model_deposit_line = line_no
            if stream is not None:
                stream.append({'line': line_no, 'layer': tag, 'command': command,
                               'from': [start[a] for a in 'XYZ'], 'to': [xyz[a] for a in 'XYZ'],
                               'e_delta': delta_e, 'volume_mm3': volume, 'speed_mm_s': feed,
                               'kind': ('deposit' if volume > 1e-8 else 'retract' if delta_e < -1e-8
                                        else 'unretract' if delta_e > 1e-8 else 'travel')})
    if raft_only and not header_checked:
        raise ValueError('В заголовке G-code нет признака режима только подложки')
    if first_tag is None or any(not layer['paths'] for layer in layers):
        raise ValueError('Экструзия подложки не завершена')
    if not raft_only:
        expected_count = (min(3, layer_count) if layer_count is not None
                          else min(3, (highest_model_tag if highest_model_tag is not None else -1) + 1))
        if expected_count < 1 or not all(i in seen_model_layers and i in deposited_model_layers
                                         for i in range(expected_count)):
            raise ValueError('Начальные слои модели не завершены')
    if cancelled and cancelled():
        raise RuntimeError('Извлечение данных подложки отменено')
    if last_raft_deposit_line is None or (not raft_only and first_model_deposit_line is None):
        raise ValueError('Некорректный переход от подложки к модели')
    if not raft_only and first_model_deposit_line <= last_raft_deposit_line:
        raise ValueError('Некорректный переход от подложки к модели')
    result = {'schema': 'cura-raft/v1', 'schedule': schedule, 'layers': layers,
              'provenance': {'engine': 'CuraEngine 5.13.0', 'width': 'measured volume / length / height',
                             'coordinates': 'plate-local-mm',
                             'machine': {'nozzle_diameter': s['machine_nozzle_size'],
                                         'filament_diameter': s['material_diameter'],
                                         'bed_width': s['machine_width'], 'bed_depth': s['machine_depth'],
                                         'bed_height': s['machine_height']}}}
    if include_diagnostics:
        totals = {}
        for move in stream:
            key = str(move['layer'])
            summary = totals.setdefault(key, {'deposition_length_mm': 0.0, 'volume_mm3': 0.0,
                                               'travel_length_mm': 0.0, 'move_count': 0})
            summary['move_count'] += 1
            distance = math.dist(move['from'], move['to'])
            if move['volume_mm3'] > 0:
                summary['deposition_length_mm'] += distance
                summary['volume_mm3'] += move['volume_mm3']
            else:
                summary['travel_length_mm'] += distance
        last_raft_deposit = max(i for i, move in enumerate(stream)
                                if move['layer'] < 0 and move['volume_mm3'] > 0)
        first_model_deposit = next(i for i, move in enumerate(stream)
                                   if move['layer'] == 0 and move['volume_mm3'] > 0)
        result.update({'source_stream': stream, 'model_layers': model,
                       'measurements': {'layers': totals,
                                        'transition_moves': stream[last_raft_deposit + 1:first_model_deposit]}})
    return result
