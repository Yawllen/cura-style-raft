import importlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


class Result:
    @staticmethod
    def success(*args):
        return ("success",)

    @staticmethod
    def failure(status, message, *args):
        return (status, message)


orca = types.ModuleType("orca")
orca.slicing = types.SimpleNamespace(SlicingPipelineCapabilityBase=object)
orca.ExecutionResult = Result
orca.PluginResult = types.SimpleNamespace(FatalError="fatal")
orca.base = object
orca.plugin = lambda cls: cls
orca.register_capability = lambda cls: None
sys.modules["orca"] = orca
plugin = importlib.import_module("cura_style_raft.orca_plugin")


class Mesh:
    def __init__(self, copies=1, offset=0):
        self.vertices = [point for copy in range(copies) for point in
                         ((12. + offset + copy * 3, 13., 0.),
                          (14. + offset + copy * 3, 13., 0.),
                          (12. + offset + copy * 3, 15., 2.))]
    def vertex_count(self): return len(self.vertices)
    def triangle_count(self): return len(self.vertices) // 3
    def triangle(self, i): return (i * 3, i * 3 + 1, i * 3 + 2)
    def vertex(self, i): return self.vertices[i]


class Model:
    def volumes(self): return [types.SimpleNamespace(is_model_part=lambda: True)]
    def has_custom_layering(self): return False


class Object:
    values = {"layer_height": "0.15", "enable_support": "0", "raft_layers": "0",
              "brim_type": "no_brim", "support_filament": "1", "support_interface_filament": "1"}
    def __init__(self, model=None, mesh=None):
        self.model = model or Model()
        self._mesh = mesh or Mesh()
    def model_object(self): return self.model
    def mesh(self): return self._mesh
    def config_value(self, key): return self.values.get(key)


class Context:
    values = {"printable_area": "0x0,220x0,220x220,0x220", "printable_height": "250",
              "nozzle_diameter": "0.4", "filament_diameter": "1.75",
              "initial_layer_print_height": "0.2", "spiral_mode": "0",
              "belt_printer": "0", "print_sequence": "by layer",
              "filament_shrink": "100%", "filament_shrinkage_compensation_z": "100%"}
    def __init__(self):
        self.obj = Object()
        self.objects = [self.obj]
        self.print = types.SimpleNamespace(objects=lambda: self.objects)
        self.object = None
        self.installed = []
    def config_value(self, key): return self.values.get(key)
    def cancelled(self): return False
    def install_raft(self, plan): self.installed.append(plan)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = Path(self.tmp.name) / ("CuraEngine.exe" if sys.platform == "win32" else "CuraEngine")
        self.engine.touch()
        self.storage = Path(self.tmp.name) / "storage"
        self.storage.mkdir()
        self.storage_api = unittest.mock.Mock(return_value=str(self.storage))
        host = types.SimpleNamespace(plugin=types.SimpleNamespace(storage=self.storage_api))
        host_patch = patch.object(orca, "host", host, create=True)
        host_patch.start()
        self.addCleanup(host_patch.stop)
        self.options = {"enabled": True, "engine_path": str(self.engine),
                        "preset": "Cura5.13Reference", "overrides": {}}
        self.ctx = Context()

    def test_disabled_never_uses_context_or_backend(self):
        with patch.object(plugin, "generate", side_effect=AssertionError("backend used")):
            plugin._prepare(None, {"enabled": False})
        self.storage_api.assert_not_called()
        self.assertEqual(list(self.storage.iterdir()), [])

    def test_registration_grants_no_unneeded_permissions(self):
        path = Path(__file__).parents[1] / "cura_raft_plugin.py"
        spec = importlib.util.spec_from_file_location("cura_raft_plugin_entry", path)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        host = types.SimpleNamespace(PrintObject=type("PrintObject", (), {"mesh": lambda self: None}))
        slicing = types.SimpleNamespace(Step=types.SimpleNamespace(psPrepareRaft=1, psFinalizeRaft=2),
            SlicingPipelineContext=type("Context", (), {"external_raft_api": 3, "install_raft": lambda self, plan: None}))
        with patch.object(orca, "host", host), patch.object(orca, "slicing", slicing), \
             patch.object(orca, "request_permissions", create=True) as permissions, \
             patch.object(orca, "register_capability") as register:
            entry.CuraRaftPackage().register_capabilities()
        permissions.assert_not_called()
        register.assert_called_once_with(plugin.CuraRaft)

    def test_unsupported_fails_before_backend(self):
        self.ctx.obj.values = dict(self.ctx.obj.values, enable_support="1")
        with patch.object(plugin, "generate", side_effect=AssertionError("backend used")):
            with self.assertRaisesRegex(ValueError, "enable_support"):
                plugin._prepare(self.ctx, self.options)

    def test_shrinkage_compensation_rejected_before_backend(self):
        for key in ("filament_shrink", "filament_shrinkage_compensation_z"):
            for value in ("99%", "101%"):
                with self.subTest(key=key, value=value):
                    self.ctx.values = dict(Context.values, **{key: value})
                    with patch.object(plugin, "generate", side_effect=AssertionError("backend used")):
                        with self.assertRaisesRegex(ValueError, key):
                            plugin._prepare(self.ctx, self.options)
                    self.assertEqual(self.ctx.installed, [])

    def test_precise_z_reports_the_conflicting_setting_before_slicing(self):
        self.ctx.obj.values = dict(self.ctx.obj.values, precise_z_height="1")
        with patch.object(plugin, "generate", side_effect=AssertionError("backend used")):
            with self.assertRaisesRegex(ValueError, "Точная высота по Z.*precise_z_height"):
                plugin._prepare(self.ctx, self.options)
        self.assertEqual(self.ctx.installed, [])

    def test_reference_rejects_different_layer_height(self):
        self.ctx.obj.values = dict(self.ctx.obj.values, layer_height="0.2")
        with self.assertRaisesRegex(ValueError, "0.15"):
            plugin._prepare(self.ctx, self.options)

    def test_missing_native_api_is_clear(self):
        self.ctx.install_raft = None
        with self.assertRaisesRegex(ValueError, "OrcaSlicer.*внешней подложки"):
            plugin._prepare(self.ctx, self.options)

    def test_missing_print_object_mesh_binding_is_rejected_at_registration(self):
        path = Path(__file__).parents[1] / "cura_raft_plugin.py"
        spec = importlib.util.spec_from_file_location("cura_raft_plugin_entry", path)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        with patch.object(orca, "host", types.SimpleNamespace(PrintObject=object), create=True), \
             patch.object(orca, "slicing", types.SimpleNamespace(
                 Step=types.SimpleNamespace(psPrepareRaft=1, psFinalizeRaft=2),
                 SlicingPipelineContext=type("Context", (), {"external_raft_api": 3, "install_raft": lambda self, plan: None}))):
            with self.assertRaisesRegex(RuntimeError, "совместимая сборка OrcaSlicer"):
                entry.CuraRaftPackage().register_capabilities()

    def test_machine_and_transformed_mesh_are_passed_to_backend(self):
        observed = {}
        def fake_config(definition, machine, overrides):
            observed["machine"] = machine
            return object()
        def fake_generate(paths, config, engine, definition, work, output, cancelled, *,
                          include_diagnostics, reuse_verified_inputs, check_model_bounds,
                          trusted_stl_stamps, raft_slice_cache):
            self.assertEqual(work.parent, self.storage)
            self.assertTrue(work.is_dir())
            self.assertIsNone(output)
            self.assertFalse(include_diagnostics)
            self.assertFalse(reuse_verified_inputs)
            self.assertFalse(check_model_bounds)
            self.assertEqual(trusted_stl_stamps, {})
            self.assertIsNone(raft_slice_cache)
            data = paths[0].read_bytes()
            observed["triangle"] = struct.unpack("<12fH", data[84:])
            return {"schema": "cura-raft/v1", "schedule": {}, "layers": [], "provenance": {},
                    "source_stream": ["diagnostic"]}
        with patch.object(plugin, "reference_config", side_effect=fake_config), \
             patch.object(plugin, "generate", side_effect=fake_generate):
            plugin._prepare(self.ctx, dict(self.options, work_dir="obsolete-invalid-path"))
        self.storage_api.assert_called_once_with()
        self.assertEqual(list(self.storage.iterdir()), [])
        self.assertNotIn("work_dir", plugin.DEFAULT_CONFIG)
        self.assertEqual(observed["machine"], {"machine_width": 220., "machine_depth": 220.,
            "machine_height": 250., "machine_nozzle_size": .4, "material_diameter": 1.75})
        self.assertEqual(observed["triangle"][3:12], (12., 13., 0., 14., 13., 0., 12., 15., 2.))
        self.assertEqual(self.ctx.installed, [{"schema": "cura-raft/v1", "schedule": {},
                                               "layers": [], "provenance": {}}])

    def test_temporary_storage_is_cleaned_after_failure(self):
        with patch.object(plugin, "reference_config", return_value=object()), \
             patch.object(plugin, "generate", side_effect=RuntimeError("backend failed")):
            with self.assertRaisesRegex(RuntimeError, "backend failed"):
                plugin._prepare(self.ctx, self.options)
        self.storage_api.assert_called_once_with()
        self.assertEqual(list(self.storage.iterdir()), [])
        self.assertEqual(self.ctx.installed, [])

    def test_multiple_print_objects_and_copies_are_exported_once_each(self):
        shared_model = Model()
        self.ctx.objects = [Object(shared_model, Mesh(copies=2)),
                            Object(shared_model, Mesh(offset=20))]
        observed = {}
        def fake_generate(paths, config, engine, definition, work, output, cancelled, **kwargs):
            observed["stls"] = [path.read_bytes() for path in paths]
            return {"schema": "cura-raft/v1", "schedule": {}, "layers": [], "provenance": {},
                    "source_stream": ["diagnostic"]}
        with patch.object(plugin, "reference_config", return_value=object()), \
             patch.object(plugin, "generate", side_effect=fake_generate) as generate:
            plugin._prepare(self.ctx, self.options)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual([struct.unpack("<I", data[80:84])[0] for data in observed["stls"]], [2, 1])
        self.assertEqual(struct.unpack_from("<12fH", observed["stls"][0], 84)[3:6], (12., 13., 0.))
        self.assertEqual(struct.unpack_from("<12fH", observed["stls"][0], 134)[3:6], (15., 13., 0.))
        self.assertEqual(struct.unpack_from("<12fH", observed["stls"][1], 84)[3:6], (32., 13., 0.))
        self.assertEqual(self.ctx.installed, [{"schema": "cura-raft/v1", "schedule": {},
                                               "layers": [], "provenance": {}}])

    def test_three_print_objects_include_model_sunk_into_bed(self):
        sunk = Mesh()
        sunk.vertices[0] = (12., 13., -.25)
        self.ctx.objects = [Object(mesh=sunk), Object(mesh=Mesh(offset=20)), Object(mesh=Mesh(offset=40))]
        source = Path(__file__).parents[1] / "examples" / "rectangle.cura-source.gcode"

        def fake_run(command, cwd, cancelled):
            if len(command) == 1:
                return 0, "Cura_SteamEngine version 5.13.0\nCura_RaftPlan version 1"
            self.assertIn("--raft-plan", command)
            models = [Path(command[i + 1]) for i, arg in enumerate(command) if arg == "-l"]
            self.assertEqual([model.name for model in models], ["model-0.stl", "model-1.stl", "model-2.stl"])
            triangle = struct.unpack_from("<12fH", models[0].read_bytes(), 84)
            self.assertEqual(triangle[3:6], (12., 13., -.25))
            partial = b";CURA_RAFT_PLAN:1\n" + source.read_bytes().split(b";LAYER:0", 1)[0]
            Path(command[-1]).write_bytes(partial)
            return 0, ""

        with patch("cura_style_raft.raft_engine._run", side_effect=fake_run):
            plugin._prepare(self.ctx, self.options)
        self.assertEqual(len(self.ctx.installed), 1)
        self.assertTrue(self.ctx.installed[0]["layers"])

    def test_native_workspace_reuses_model_only_within_one_slicing_operation(self):
        first = self.storage / "operation-1"
        second = self.storage / "operation-2"
        first.mkdir()
        second.mkdir()
        self.ctx.raft_workspace = unittest.mock.Mock(side_effect=[str(first), str(first), str(second)])
        self.ctx.obj.raft_mesh_stl = unittest.mock.Mock(side_effect=[b"original model", b"new model"])
        self.ctx.raft_stl = unittest.mock.Mock(side_effect=[b"first supports", b"second supports"])
        self.ctx.raft_support_footprint = unittest.mock.Mock(return_value=Mesh())
        self.ctx.finalize_raft = unittest.mock.Mock()
        config = types.SimpleNamespace(settings={"layer_height_0": .2, "layer_height": .15})
        plan = {"schema": "cura-raft/v1", "schedule": {}, "layers": [], "provenance": {}}
        inputs = []
        trusted_inputs = []
        cache_modes = []
        self.ctx.obj.values = self.ctx.obj.values | {"enable_support": "1"}

        def fake_generate(paths, config, engine, definition, work, output, **kwargs):
            self.assertTrue(kwargs["reuse_verified_inputs"])
            self.assertFalse(kwargs["include_diagnostics"])
            inputs.append((work, [path.read_bytes() for path in paths]))
            trusted_inputs.append({Path(path).name: stamp
                                  for path, stamp in kwargs["trusted_stl_stamps"].items()})
            cache_modes.append(kwargs["raft_slice_cache"])
            return plan

        with patch.object(plugin, "reference_config", return_value=config), \
             patch.object(plugin, "generate", side_effect=fake_generate):
            plugin._prepare(self.ctx, self.options)
            plugin._prepare(self.ctx, self.options, finalize=True)
            plugin._prepare(self.ctx, self.options, finalize=True)

        self.assertEqual(inputs, [(first, [b"original model"]),
                                  (first, [b"original model", b"first supports"]),
                                  (second, [b"new model", b"second supports"])])
        self.assertEqual([set(stamps) for stamps in trusted_inputs],
                         [{"model-0.stl"}, {"support-footprint.stl"},
                          {"model-0.stl", "support-footprint.stl"}])
        self.assertEqual(cache_modes, ["write", "read", "read"])
        self.assertEqual(self.ctx.installed, [plan])
        self.assertEqual(self.ctx.finalize_raft.call_count, 2)
        self.storage_api.assert_not_called()

    def test_different_print_object_layer_heights_fail_before_backend(self):
        second = Object()
        second.values = dict(second.values, layer_height="0.16")
        self.ctx.objects.append(second)
        with patch.object(plugin, "generate", side_effect=AssertionError("backend used")):
            with self.assertRaisesRegex(ValueError, "одинаковая высота слоя"):
                plugin._prepare(self.ctx, self.options)

    def test_cancel_after_generation_never_installs(self):
        state = {"cancelled": False}
        self.ctx.cancelled = lambda: state["cancelled"]
        def fake_generate(*args, **kwargs):
            state["cancelled"] = True
            return {"plan": 1}
        with patch.object(plugin, "reference_config", return_value=object()), \
             patch.object(plugin, "generate", side_effect=fake_generate):
            with self.assertRaisesRegex(RuntimeError, "отменена"):
                plugin._prepare(self.ctx, self.options)
        self.assertEqual(self.ctx.installed, [])

    def test_capability_returns_fatal_failure(self):
        capability = plugin.CuraRaft()
        capability.get_config = lambda: json.dumps(dict(self.options, engine_path=str(self.engine.with_name("missing.exe"))))
        result = capability.prepare_raft(self.ctx)
        self.assertEqual(result[0], "fatal")
        self.assertIn("CuraEngine", result[1])


if __name__ == "__main__":
    unittest.main()
