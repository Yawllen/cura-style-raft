"""Check the definition against a complete externally resolved settings stack."""
import json
import ast
import hashlib
import math
import operator
from pathlib import Path

_PINNED_SHA256 = '8fbbf8b779e806bd8d0b0e2b8b9be17bdd26a575b7ea1875c20481eb2c7e11ee'
_PINNED_EXTRUDER_SHA256 = 'df07327843a3c12d0b0c369ae4aec807da5e4ecf5b6bd9676cc3dc13316b7040'
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Eq: operator.eq,
        ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b}


def resolve_definition(definition_path, overrides, extruder_definition_path=None):
    """Resolve the pinned Cura 5.13 definition for one extruder; never eval code."""
    raw = Path(definition_path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != _PINNED_SHA256:
        raise ValueError('Файл настроек принтера не соответствует версии Cura 5.13')
    definition = json.loads(raw)
    extruder_path = Path(extruder_definition_path) if extruder_definition_path else Path(definition_path).with_name('fdmextruder.def.json')
    extruder_raw = extruder_path.read_bytes()
    if hashlib.sha256(extruder_raw).hexdigest() != _PINNED_EXTRUDER_SHA256:
        raise ValueError('Файл настроек экструдера не соответствует версии Cura 5.13')
    extruder_definition = json.loads(extruder_raw)
    entries = {}

    def collect(nodes):
        for name, entry in nodes.items():
            if entry.get('type') != 'category':
                entries[name] = entry
            collect(entry.get('children', {}))

    collect(definition['settings'])
    collect(extruder_definition['settings'])
    values = {'extruders_enabled_count': 1}
    values.update(overrides)
    active = set()
    global_values = {}
    global_active = set()
    local_names = {}

    def get(name):
        if name in values:
            return values[name]
        if name in active:
            raise ValueError(f'Циклическая зависимость параметра {name}')
        if name not in entries:
            raise ValueError(f'Неизвестный параметр {name}')
        entry = entries[name]
        active.add(name)
        try:
            if 'value' in entry:
                expr = entry['value']
                value = evaluate(ast.parse(expr, mode='eval').body) if isinstance(expr, str) else expr
            elif 'default_value' in entry:
                value = entry['default_value']
            else:
                raise ValueError(f'Не задано значение параметра {name}')
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(f'Значение параметра {name} должно быть конечным')
            values[name] = value
            return value
        finally:
            active.remove(name)

    def global_get(name):
        if name in overrides:
            return overrides[name]
        if name in global_values:
            return global_values[name]
        if name in global_active:
            return get(name)
        entry = entries.get(name, {})
        if 'resolve' not in entry:
            return get(name)
        global_active.add(name)
        try:
            value = evaluate(ast.parse(entry['resolve'], mode='eval').body)
            global_values[name] = value
            return value
        finally:
            global_active.remove(name)

    def evaluate(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            return [evaluate(x) for x in node.elts]
        if isinstance(node, ast.Name):
            if node.id in local_names:
                return local_names[node.id]
            if node.id == 'abs':
                return abs
            return get(node.id)
        if isinstance(node, ast.Subscript):
            return evaluate(node.value)[evaluate(node.slice)]
        if isinstance(node, ast.GeneratorExp) and len(node.generators) == 1:
            gen = node.generators[0]
            if not isinstance(gen.target, ast.Name) or gen.ifs or gen.is_async:
                raise ValueError('Неподдерживаемое выражение генератора')
            name = gen.target.id
            if name in local_names:
                raise ValueError('Вложенная переменная генератора не поддерживается')
            result = []
            try:
                for value in evaluate(gen.iter):
                    local_names[name] = value
                    result.append(evaluate(node.elt))
            finally:
                local_names.pop(name, None)
            return result
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp):
            val = evaluate(node.operand)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.Not):
                return not val
        if isinstance(node, ast.BoolOp):
            val = evaluate(node.values[0])
            for part in node.values[1:]:
                if (isinstance(node.op, ast.And) and not val) or (isinstance(node.op, ast.Or) and val):
                    break
                val = evaluate(part)
            return val
        if isinstance(node, ast.IfExp):
            return evaluate(node.body if evaluate(node.test) else node.orelse)
        if isinstance(node, ast.Compare):
            left = evaluate(node.left)
            for op, right_node in zip(node.ops, node.comparators):
                right = evaluate(right_node)
                if type(op) not in _OPS:
                    raise ValueError('Неподдерживаемая операция сравнения')
                if not _OPS[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'math' and node.attr == 'pi':
            return math.pi
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                name = node.func.id
                args = [evaluate(x) for x in node.args]
                if node.keywords:
                    if (name == 'min' and len(node.keywords) == 1 and node.keywords[0].arg == 'key'
                            and isinstance(node.keywords[0].value, ast.Attribute)
                            and node.keywords[0].value.attr == 'index'):
                        order = evaluate(node.keywords[0].value.value)
                        return min(*args, key=order.index)
                    raise ValueError('Именованный аргумент не поддерживается')
                if name in ('resolveOrValue', 'extruderValues') and len(args) == 1 and isinstance(args[0], str):
                    value = global_get(args[0]) if name == 'resolveOrValue' else get(args[0])
                    return [value] if name == 'extruderValues' else value
                if name == 'extruderValue' and len(args) == 2 and args[0] in (-1, 0) and isinstance(args[1], str):
                    value = get(args[1])
                    return value.lower() if isinstance(value, str) else value
                if name == 'defaultExtruderPosition' and not args:
                    return 0
                if name == 'anyExtruderWithMaterial' and len(args) == 1 and isinstance(args[0], str):
                    return 0
                functions = {'min': min, 'max': max, 'round': round, 'int': int,
                             'sum': sum, 'len': len, 'any': any, 'all': all, 'map': map}
                if name in functions:
                    result = functions[name](*args)
                    return list(result) if name == 'map' else result
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == 'math':
                functions = {'ceil': math.ceil, 'floor': math.floor, 'tan': math.tan, 'radians': math.radians}
                if node.func.attr in functions:
                    return functions[node.func.attr](*(evaluate(x) for x in node.args))
        raise ValueError(f'Неподдерживаемое выражение {ast.dump(node, include_attributes=False)}')

    failures = {}
    for name in entries:
        try:
            global_get(name)
        except (ValueError, TypeError, ArithmeticError, SyntaxError) as exc:
            failures[name] = str(exc)
    if failures:
        raise ValueError('Задайте значения параметров вручную — ' + '; '.join(f'{k}: {v}' for k, v in failures.items()))
    return {name: global_get(name) for name in entries}


def check_resolved(definition_path, settings):
    with open(definition_path, encoding='utf-8') as source:
        definition = json.load(source)
    if definition.get('inherits'):
        raise ValueError('Укажите файл настроек без наследования')
    required = set()

    def visit(nodes):
        for name, node in nodes.items():
            if 'value' in node and node.get('type') != 'category':
                required.add(name)
            visit(node.get('children', {}))

    visit(definition.get('settings', {}))
    missing = required.difference(settings)
    if missing:
        raise ValueError('Не удалось определить параметры Cura — ' + ', '.join(sorted(missing)))
    for name, value in settings.items():
        if not isinstance(name, str) or not name.replace('_', '').isalnum():
            raise ValueError('Недопустимое имя параметра')
        if not isinstance(value, (str, int, float, bool, list)):
            raise ValueError(f'Неподдерживаемое значение параметра {name}')
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f'Значение параметра {name} должно быть конечным')
