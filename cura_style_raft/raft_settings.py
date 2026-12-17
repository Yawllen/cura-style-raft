"""Settings shared by the Orca configuration form and the Cura adapter."""
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import sys


DEFINITION_DIR = (Path(__file__).parent / "data" if (Path(__file__).parent / "data").is_dir()
                  else Path(__file__).parent.parent / "resources")
DEFAULT_CONFIG = {"enabled": True, "engine_path": "", "preset": "CuraDefaults", "overrides": {}}

# Labels follow Cura 5.13's Russian fdmprinter.def.json translation catalog.
_RU_LABELS = {
    "raft_acceleration": "Ускорение печати подложки", "raft_airgap": "Воздушный зазор подложки",
    "raft_base_acceleration": "Ускорение печати нижнего слоя подложки",
    "raft_base_fan_speed": "Скорость вентилятора нижнего слоя подложки",
    "raft_base_flow": "Поток нижнего слоя подложки", "raft_base_infill_overlap": "Перекрытие заполнения нижнего слоя подложки",
    "raft_base_line_spacing": "Расстояние между линиями нижнего слоя подложки",
    "raft_base_line_width": "Ширина линии нижнего слоя подложки", "raft_base_margin": "Дополнительное поле основания подложки",
    "raft_base_remove_inside_corners": "Удалять внутренние углы основания подложки",
    "raft_base_smoothing": "Сглаживание основания подложки", "raft_base_speed": "Скорость печати нижнего слоя подложки",
    "raft_base_thickness": "Толщина нижнего слоя подложки", "raft_base_wall_count": "Количество стенок основания подложки",
    "raft_fan_speed": "Скорость вентилятора для подложки", "raft_flow": "Поток подложки",
    "raft_interface_acceleration": "Ускорение печати среднего слоя подложки",
    "raft_interface_fan_speed": "Скорость вентилятора среднего слоя подложки", "raft_interface_flow": "Поток среднего слоя подложки",
    "raft_interface_infill_overlap": "Перекрытие заполнения среднего слоя подложки",
    "raft_interface_layers": "Средние слои подложки", "raft_interface_line_spacing": "Расстояние между линиями среднего слоя подложки",
    "raft_interface_line_width": "Ширина линий среднего слоя подложки", "raft_interface_margin": "Дополнительное поле среднего слоя подложки",
    "raft_interface_remove_inside_corners": "Удалять внутренние углы среднего слоя подложки",
    "raft_interface_smoothing": "Сглаживание среднего слоя подложки", "raft_interface_speed": "Скорость печати среднего слоя подложки",
    "raft_interface_thickness": "Толщина среднего слоя подложки", "raft_interface_z_offset": "Смещение среднего слоя подложки по Z",
    "raft_jerk": "Рывок при печати подложки", "raft_margin": "Дополнительное поле подложки",
    "raft_remove_inside_corners": "Удалять внутренние углы подложки", "raft_smoothing": "Сглаживание подложки",
    "raft_speed": "Скорость печати подложки", "raft_surface_acceleration": "Ускорение печати верхнего слоя подложки",
    "raft_surface_fan_speed": "Скорость вентилятора верхнего слоя подложки", "raft_surface_flow": "Поток верхнего слоя подложки",
    "raft_surface_infill_overlap": "Перекрытие заполнения верхнего слоя подложки", "raft_surface_layers": "Верхние слои подложки",
    "raft_surface_line_spacing": "Расстояние между линиями верхнего слоя подложки", "raft_surface_line_width": "Ширина линий верхнего слоя подложки",
    "raft_surface_margin": "Дополнительное поле верхнего слоя подложки", "raft_surface_monotonic": "Монотонный порядок печати верхнего слоя подложки",
    "raft_surface_remove_inside_corners": "Удалять внутренние углы верхнего слоя подложки",
    "raft_surface_smoothing": "Сглаживание верхнего слоя подложки", "raft_surface_speed": "Скорость печати верхнего слоя подложки",
    "raft_surface_thickness": "Толщина верхнего слоя подложки", "raft_surface_z_offset": "Смещение верхнего слоя подложки по Z",
    "raft_wall_count": "Количество стенок подложки", "layer_0_z_overlap": "Перекрытие первого слоя по Z",
    "raft_base_infill_overlap_mm": "Перекрытие заполнения нижнего слоя подложки",
    "raft_interface_infill_overlap_mm": "Перекрытие заполнения среднего слоя подложки",
    "raft_surface_infill_overlap_mm": "Перекрытие заполнения верхнего слоя подложки",
    "raft_interface_wall_count": "Количество стенок среднего слоя подложки",
    "raft_surface_wall_count": "Количество стенок верхнего слоя подложки",
    "raft_base_jerk": "Рывок при печати нижнего слоя подложки",
    "raft_interface_jerk": "Рывок при печати среднего слоя подложки",
    "raft_surface_jerk": "Рывок при печати верхнего слоя подложки",
}
_RU_UNITS = {"mm": "мм", "mm/s": "мм/с", "mm/s²": "мм/с²", "mm/s^2": "мм/с²"}
_RU_DESCRIPTIONS = {
    "raft_line_width": "Ширина каждой линии при печати этого слоя.",
    "raft_line_spacing": "Расстояние между центрами соседних линий. Чем оно меньше, тем плотнее слой.",
    "raft_z_offset": "Смещение по Z относительно предыдущей части подложки. Положительное значение увеличивает зазор.",
    "raft_infill_overlap": "Насколько линии заполнения заходят на стенки, в процентах от ширины линии.",
    "raft_infill_overlap_mm": "На какое расстояние линии заполнения заходят на стенки.",
    "raft_surface_monotonic": "Печатает соседние линии по порядку, чтобы верхняя поверхность была однородной.",
    "raft_wall_count": "Количество линий стенки по контуру подложки.",
    "raft_speed": "Скорость перемещения сопла при нанесении материала подложки.",
    "raft_flow": "Количество подаваемого материала в процентах от расчётного объёма.",
    "raft_margin": "Дополнительная область вокруг модели, которую также заполняет подложка. Увеличение поля повышает прочность подложки, но требует больше материала.",
    "raft_base_thickness": "Толщина нижнего слоя подложки. Достаточная толщина помогает подложке надёжно прилипнуть к столу.",
    "raft_interface_thickness": "Толщина средних слоёв подложки.",
    "raft_surface_thickness": "Толщина верхних слоёв подложки.",
    "raft_airgap": "Зазор между последним слоем подложки и первым слоем модели. Он уменьшает сцепление и облегчает отделение подложки.",
    "raft_interface_layers": "Количество слоёв между основанием и верхней частью подложки. Они формируют основную толщину подложки.",
    "raft_surface_layers": "Количество полностью заполненных верхних слоёв, на которых располагается модель. Два слоя дают более гладкую поверхность, чем один.",
    "raft_base_line_width": "Ширина линий нижнего слоя подложки. Более широкие линии улучшают прилипание к столу.",
    "raft_base_speed": "Скорость печати нижнего слоя подложки. Из-за большого объёма подаваемого материала рекомендуется низкая скорость.",
    "raft_remove_inside_corners": "Удаляет внутренние углы контура подложки, делая её выпуклой.",
    "raft_smoothing": "Определяет радиус скругления внутренних углов подложки. Также удаляет отверстия контура меньше этого радиуса.",
    "raft_acceleration": "Ускорение при печати подложки.", "raft_jerk": "Рывок при печати подложки.",
    "raft_fan_speed": "Скорость вентилятора при печати подложки.",
    "layer_0_z_overlap": "Смещает слои модели по оси Z, чтобы компенсировать потерю материала в воздушном зазоре.",
}


@lru_cache(maxsize=1)
def raft_fields():
    adhesion = json.loads((DEFINITION_DIR / "fdmprinter.def.json").read_text(encoding="utf-8"))
    adhesion = adhesion["settings"]["platform_adhesion"]["children"]
    fields = {}

    def visit(nodes):
        for key, node in nodes.items():
            kind = node.get("type")
            # Cura hides the extruder selectors when only one extruder is enabled.
            if (key.startswith("raft_") or key == "layer_0_z_overlap") and kind in ("int", "float", "bool"):
                fields[key] = {name: node[name] for name in
                               ("label", "description", "type", "unit", "enabled",
                                "minimum_value", "maximum_value") if name in node}
                fields[key]["label"] = _RU_LABELS.get(key, fields[key].get("label", key))
                common = key
                if key.startswith(("raft_base_", "raft_interface_", "raft_surface_")):
                    common = "raft_" + key.split("_", 2)[2]
                fields[key]["description"] = _RU_DESCRIPTIONS.get(key) or _RU_DESCRIPTIONS.get(
                    common, node.get("description", ""))
                if "unit" in node:
                    fields[key]["unit"] = _RU_UNITS.get(node["unit"], node["unit"])
            visit(node.get("children", {}))

    visit(adhesion)
    return fields


def validate_overrides(overrides):
    if not isinstance(overrides, dict):
        raise ValueError("Переопределения параметров подложки должны быть объектом")
    fields = raft_fields()
    for key, value in overrides.items():
        field = fields.get(key)
        if field is None:
            raise ValueError(f"Неизвестный параметр подложки: {key}")
        kind = field["type"]
        valid = (type(value) is bool if kind == "bool" else
                 type(value) is int if kind == "int" else
                 type(value) in (int, float) and math.isfinite(value))
        if not valid:
            raise ValueError(f"Некорректное значение параметра «{field['label']}»")
        if kind != "bool":
            minimum = _static_bound(field.get("minimum_value"), -1_000_000)
            maximum = _static_bound(field.get("maximum_value"), 1_000_000)
            if not minimum <= value <= maximum:
                raise ValueError(f"Значение параметра «{field['label']}» выходит за допустимые пределы")


def _static_bound(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _windows_install_locations():
    if os.name != "nt":
        return
    import winreg

    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view) as root:
                    for index in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as entry:
                                name, _ = winreg.QueryValueEx(entry, "DisplayName")
                                if name.casefold() != "ultimaker cura 5.13.0":
                                    continue
                                folder, _ = winreg.QueryValueEx(entry, "InstallLocation")
                                if folder:
                                    yield Path(folder)
                        except (OSError, AttributeError, TypeError):
                            continue
            except OSError:
                continue


def find_engine(explicit=""):
    if not isinstance(explicit, str):
        raise ValueError("Путь к CuraEngine должен быть текстом")
    filename = "CuraEngine.exe" if os.name == "nt" else "CuraEngine"
    if explicit.strip():
        path = Path(explicit.strip())
        if path.is_absolute() and path.name.casefold() == filename.casefold() and path.is_file():
            return path.resolve()
        raise ValueError(f"Укажите существующий файл {filename} из Cura 5.13.0")

    # The portable launcher sets an absolute path. Keep user-installed Cura as a fallback.
    bundled = os.environ.get("ORCA_CURA_RAFT_ENGINE")
    if bundled:
        candidate = Path(bundled)
        if candidate.is_absolute() and candidate.name.casefold() == filename.casefold() and candidate.is_file():
            return candidate.resolve()
    roots = (Path(sys.prefix).parent, Path(sys.executable).parent)
    for root in roots:
        candidate = root / "CuraEngine-5.13.0" / filename
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        folder = os.environ.get(name)
        if folder:
            root = Path(folder) / "Programs" if name == "LOCALAPPDATA" else Path(folder)
            candidate = root / "UltiMaker Cura 5.13.0" / filename
            if candidate.is_absolute() and candidate.is_file():
                return candidate.resolve()
    for folder in _windows_install_locations():
        candidate = folder / filename
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()
    return None


def config_html():
    html = (Path(__file__).parent / "config_ui.html").read_text(encoding="utf-8")
    try:
        engine = find_engine()
    except OSError:
        engine = None
    data = json.dumps({"fields": raft_fields(), "engine": str(engine) if engine else ""})
    return html.replace("__RAFT_FORM_DATA__", data.replace("<", "\\u003c"), 1)
