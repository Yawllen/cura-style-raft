"""OrcaSlicer adapter for the explicitly patched external-raft API."""
from contextlib import nullcontext
import json
import math
from pathlib import Path
import struct
import tempfile

import orca
from cura_style_raft import Config, generate, reference_config
from cura_style_raft.cura_compat import resolve_definition
from cura_style_raft.raft_engine import _file_stamp
from cura_style_raft.raft_settings import DEFAULT_CONFIG, DEFINITION_DIR, config_html, find_engine, validate_overrides


def _number(value, name):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name}: укажите конечное положительное число") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name}: укажите конечное положительное число")
    return number


def _single(value, name):
    parts = str(value).split(",")
    if len(parts) != 1:
        raise ValueError(f"{name}: поддерживается только один экструдер и один материал")
    return _number(parts[0], name)


def _machine(ctx):
    area = ctx.config_value("printable_area")
    try:
        points = [tuple(float(c) for c in p.split("x")) for p in area.split(",")]
        if any(len(p) != 2 or not all(math.isfinite(c) for c in p) for p in points):
            raise ValueError()
        width, depth = max(p[0] for p in points), max(p[1] for p in points)
        if len(points) != 4 or set(points) != {(0., 0.), (width, 0.), (width, depth), (0., depth)}:
            raise ValueError()
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("Область печати должна быть прямоугольной, с началом координат в точке 0,0") from exc
    return {"machine_width": _number(width, "bed width"),
            "machine_depth": _number(depth, "bed depth"),
            "machine_height": _number(ctx.config_value("printable_height"), "printable_height"),
            "machine_nozzle_size": _single(ctx.config_value("nozzle_diameter"), "nozzle_diameter"),
            "material_diameter": _single(ctx.config_value("filament_diameter"), "filament_diameter")}, \
           _number(ctx.config_value("initial_layer_print_height"), "initial_layer_print_height")


def _preflight(ctx):
    if not callable(getattr(ctx, "install_raft", None)) or not callable(getattr(ctx, "cancelled", None)):
        raise ValueError("Требуется OrcaSlicer с поддержкой внешней подложки")
    if ctx.print is None or ctx.object is not None:
        raise ValueError("Внешнюю подложку можно подготовить только на этапе prepare_raft")
    objects = ctx.print.objects()
    if not objects:
        raise ValueError("Для подготовки подложки нужна хотя бы одна модель")
    layer = _number(objects[0].config_value("layer_height"), "layer_height")
    for obj in objects:
        model = obj.model_object()
        if not callable(getattr(obj, "mesh", None)):
            raise ValueError("В этой версии OrcaSlicer недоступна функция чтения сетки модели")
        if any(not v.is_model_part() for v in model.volumes()):
            raise ValueError("Поддерживаются только объёмы типа «Модель»")
        if obj.config_value("precise_z_height") == "1":
            raise ValueError("В разделе «Качество» отключите «Точная высота по Z» (precise_z_height).")
        if model.has_custom_layering():
            raise ValueError("Переменная высота слоя не поддерживается")
        if abs(_number(obj.config_value("layer_height"), "layer_height") - layer) > 1e-5:
            raise ValueError("У всех объектов должна быть одинаковая высота слоя")
        if obj.config_value("raft_layers") not in ("0", None):
            raise ValueError("Установите число слоёв штатного рафта OrcaSlicer (raft_layers) равным нулю")
        if obj.config_value("enable_support") not in ("0", None) and not callable(
            getattr(ctx, "raft_support_footprint", None)
        ):
            raise ValueError("Параметр enable_support требует OrcaSlicer с поддержкой внешней подложки")
        if obj.config_value("brim_type") != "no_brim":
            raise ValueError("В поле «Тип каймы» выберите «Без каймы»")
        for key in ("support_filament", "support_interface_filament"):
            value = obj.config_value(key)
            if value is not None and int(value) > 1:
                raise ValueError(f"{key} — выберите первый филамент или значение по умолчанию")
    for key in ("spiral_mode", "belt_printer"):
        if ctx.config_value(key) not in ("0", None):
            raise ValueError(f"Параметр {key} не поддерживается")
    if ctx.config_value("print_sequence") != "by layer":
        raise ValueError("Последовательная печать не поддерживается")
    for key in ("filament_shrink", "filament_shrinkage_compensation_z"):
        value = ctx.config_value(key)
        if not isinstance(value, str) or not value.endswith("%") or _single(value[:-1], key) != 100:
            raise ValueError(f"{key}: задайте 100%. Компенсация усадки материала не поддерживается")
    machine, first = _machine(ctx)
    return objects, machine, layer, first


def _write_stl(mesh, path, cancelled):
    triangles = mesh.triangle_count()
    vertices = mesh.vertex_count()
    if not triangles or not vertices or triangles > 0xFFFFFFFF:
        raise ValueError("Сетка модели пуста или превышает допустимое для STL число граней")
    with path.open("wb") as output:
        output.write(bytes(80) + struct.pack("<I", triangles))
        for index in range(triangles):
            if index % 1024 == 0 and cancelled():
                raise RuntimeError("Нарезка отменена")
            indices = mesh.triangle(index)
            if len(indices) != 3 or any(i < 0 or i >= vertices for i in indices):
                raise ValueError("Некорректные индексы треугольника в сетке модели")
            coords = [float(c) for i in indices for c in mesh.vertex(i)]
            if len(coords) != 9 or not all(math.isfinite(c) for c in coords):
                raise ValueError("Некорректные координаты вершины сетки модели")
            output.write(struct.pack("<12fH", 0., 0., 0., *coords, 0))


def _prepare(ctx, options, *, finalize=False):
    options = DEFAULT_CONFIG | options
    if type(options.get("enabled")) is not bool:
        raise ValueError("Параметр включения подложки должен содержать логическое значение")
    if not options["enabled"]:
        return
    objects, machine, layer, first = _preflight(ctx)
    validate_overrides(options["overrides"])
    overrides = dict(options["overrides"])
    for section in ("interface", "surface"):
        if overrides.get(f"raft_{section}_layers") == 0:
            overrides[f"raft_{section}_z_offset"] = 0.
    preset = options.get("preset")
    if preset == "Cura5.13Reference" and (abs(layer - 0.15) > 1e-5 or abs(first - 0.2) > 1e-5):
        raise ValueError("Профиль «Эталон Cura 5.13» требует высоту слоя 0,15 мм и высоту первого слоя 0,2 мм")
    if preset not in ("Cura5.13Reference", "CuraDefaults"):
        raise ValueError("Выбран неизвестный профиль подложки")
    engine = find_engine(options["engine_path"])
    if engine is None:
        raise ValueError("Не найден CuraEngine 5.13.0. Укажите путь к нему в настройках конфигурации плагина")
    definition = DEFINITION_DIR / "fdmprinter.def.json"
    for setting in ("acceleration", "jerk"):
        if any(key.endswith("_" + setting) for key in overrides):
            overrides[setting + "_enabled"] = True
    if preset == "Cura5.13Reference":
        config = reference_config(definition, machine, overrides)
    else:
        base = {"adhesion_type": "raft", "layer_height_0": first, "layer_height": layer,
                "raft_margin": 1.5,
                "support_enable": False, "magic_spiralize": False,
                "adaptive_layer_height_enabled": False, "machine_center_is_zero": False,
                "machine_shape": "rectangular", "machine_extruder_count": 1,
                "print_sequence": "all_at_once", "machine_gcode_flavor": "RepRap (Marlin/Sprinter)",
                "raft_interface_z_offset": 0, "raft_surface_z_offset": 0,
                "material_shrinkage_percentage_xy": 100, "material_shrinkage_percentage_z": 100,
                "retraction_extra_prime_amount": 0, "machine_start_gcode": "", "machine_end_gcode": "",
                "machine_extruder_start_code": "", "machine_extruder_end_code": ""}
        base.update(machine)
        base.update(overrides)
        resolved = resolve_definition(definition, base)
        if "layer_0_z_overlap" not in overrides:
            resolved["layer_0_z_overlap"] = min(resolved["layer_0_z_overlap"], max(0., layer - .003))
        config = Config(resolved, {"preset": "CuraDefaults"})
    if ctx.cancelled():
        raise RuntimeError("Нарезка отменена")
    footprint = None
    if finalize:
        # Cura must intersect the footprint mesh on its first model layer.
        height = config.settings["layer_height_0"] + config.settings["layer_height"]
        footprint = ctx.raft_support_footprint(height)
        if footprint.triangle_count() == 0:
            return
    workspace = getattr(ctx, "raft_workspace", None)
    native_export = callable(workspace)
    directory = (nullcontext(workspace()) if native_export else
                 tempfile.TemporaryDirectory(prefix="orca-cura-raft-", dir=orca.host.plugin.storage()))
    with directory as temporary:
        folder = Path(temporary)
        stls = []
        native_stl_stamps = {}
        for index, obj in enumerate(objects):
            if ctx.cancelled():
                raise RuntimeError("Нарезка отменена")
            stl = folder / f"model-{index}.stl"
            if native_export:
                # The host owns this directory for exactly one Print::process invocation.
                if not stl.is_file():
                    stl.write_bytes(obj.raft_mesh_stl())
                    native_stl_stamps[str(stl.resolve(strict=True))] = _file_stamp(stl)
            else:
                _write_stl(obj.mesh(), stl, ctx.cancelled)
            stls.append(stl)
        if footprint is not None:
            stl = folder / "support-footprint.stl"
            if native_export:
                stl.write_bytes(ctx.raft_stl(footprint))
                native_stl_stamps[str(stl.resolve(strict=True))] = _file_stamp(stl)
            else:
                _write_stl(footprint, stl, ctx.cancelled)
            stls.append(stl)
        raft_slice_cache = None
        if native_export:
            if finalize:
                raft_slice_cache = "read"
            elif any(obj.config_value("enable_support") not in ("0", None) for obj in objects):
                raft_slice_cache = "write"
        # Orca validates printable instances and the finished raft; mesh vertices can be below the bed.
        plan = generate(stls, config, engine, definition, folder, None, cancelled=ctx.cancelled,
                        include_diagnostics=False, reuse_verified_inputs=native_export,
                        trusted_stl_stamps=native_stl_stamps,
                        check_model_bounds=False, raft_slice_cache=raft_slice_cache)
        if ctx.cancelled():
            raise RuntimeError("Нарезка отменена")
        plan = {key: plan[key] for key in ("schema", "schedule", "layers", "provenance")}
        if finalize:
            ctx.finalize_raft(plan)
        else:
            ctx.install_raft(plan)


class CuraRaft(orca.slicing.SlicingPipelineCapabilityBase):
    def get_name(self):
        return "Cura-style raft"

    def get_default_config(self):
        return DEFAULT_CONFIG | {"overrides": {}}

    def has_config_ui(self):
        return True

    def get_config_ui(self):
        return config_html()

    def execute(self, ctx):
        final_step = getattr(getattr(orca.slicing, "Step", None), "psFinalizeRaft", None)
        if final_step is not None and ctx.step == final_step:
            return self._run(ctx, finalize=True)
        return orca.ExecutionResult.success()

    def prepare_raft(self, ctx):
        return self._run(ctx, finalize=False)

    def _run(self, ctx, *, finalize):
        try:
            options = json.loads(self.get_config())
            if not isinstance(options, dict):
                raise ValueError("Настройки плагина должны быть объектом JSON")
            _prepare(ctx, options, finalize=finalize)
            return orca.ExecutionResult.success()
        except PermissionError as exc:
            if "subprocess.Popen" in str(exc) and "audit permission required" in str(exc):
                return orca.ExecutionResult.failure(
                    orca.PluginResult.FatalError,
                    "Разрешите запуск CuraEngine в запросе OrcaSlicer, затем запустите нарезку ещё раз.",
                )
            return orca.ExecutionResult.failure(orca.PluginResult.FatalError, str(exc))
        except Exception as exc:
            return orca.ExecutionResult.failure(orca.PluginResult.FatalError, str(exc))
