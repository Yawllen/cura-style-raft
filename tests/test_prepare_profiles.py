import json
from pathlib import Path
import tempfile
import unittest

from prepare_profiles import prepare


class PrepareProfilesTests(unittest.TestCase):
    def test_selects_one_account_and_filters_private_settings(self):
        cases = (("active", ("active", "default"), "active"),
                 ("active", ("default",), "default"),
                 ("active", ("other",), "other"),
                 ("active", ("first", "second"), None))
        for account, populated, expected in cases:
            with self.subTest(populated=populated), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, destination = root / "source", root / "portable"
                source.mkdir()
                config = {"app": {"preset_folder": account, "language": "ru_RU", "user_mode": "advanced",
                                  "dark_color_mode": "1", "use_inches": "0", "access_token": "secret",
                                  "last_export_path": "C:\\private"},
                          "models": [{"vendor": "Vendor", "model": "Model", "nozzle_diameter": "0.4",
                                      "token": "secret"}],
                          "presets": {"machine": "Model"},
                          "orca_presets": [{"machine": "Model", "process": "Draft", "filament": "PLA",
                                           "filament_01": "PETG", "curr_bed_type": "3", "token": "secret"}]}
                config_path = source / "OrcaSlicer.conf"
                config_path.write_text(json.dumps(config), encoding="utf-8")
                original = config_path.read_bytes()
                for name in populated:
                    machine = source / "user" / name / "machine"
                    machine.mkdir(parents=True)
                    (machine / f"{name}.json").write_text(json.dumps({"name": name, "print_host": "private",
                                                                       "printhost_apikey": "secret"}), encoding="utf-8")
                prepare(source, destination)
                saved = json.loads((destination / "OrcaSlicer.conf").read_text(encoding="utf-8"))
                options = {k: config["app"][k] for k in ("language", "user_mode", "dark_color_mode", "use_inches")}
                self.assertEqual(saved["app"], options | {"use_encrypted_token_file": "true"})
                self.assertNotIn("secret", json.dumps(saved))
                self.assertEqual(saved["presets"], {"machine": "Model"})
                self.assertEqual(saved["orca_presets"], [{"machine": "Model", "process": "Draft",
                                                          "filament": "PLA", "filament_01": "PETG",
                                                          "curr_bed_type": "3"}])
                self.assertEqual(config_path.read_bytes(), original)
                copied = list((destination / "user" / "default" / "machine").glob("*.json"))
                self.assertEqual([p.stem for p in copied], [expected] if expected else [])
                if copied:
                    self.assertEqual(json.loads(copied[0].read_text(encoding="utf-8")), {"name": expected})
                marker = destination / "marker"
                marker.write_text("keep", encoding="utf-8")
                prepare(source, destination)
                self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
