import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "upgrade-risk/scripts/upgrade_risk.py"
CONFIG = (
    "# rollout config\n"
    "litellm_settings:\n"
    "  autorouter_savings_baseline_model: internal-model # used on old releases\n"
    "  drop_params: false\n"
    "general_settings:\n"
    "  master_key: os.environ/LITELLM_MASTER_KEY\n"
)


@unittest.skipUnless(importlib.util.find_spec("yaml"), "PyYAML enables automatic config edits")
class ConfigMigrationTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "config.yaml"
        self.output = Path(directory.name) / "target.yaml"
        self.source.write_text(CONFIG)

    def migrate(self, *flags, current="v1.99.0", target="v1.100.0", check=True):
        return subprocess.run(
            [
                sys.executable, str(CLI), "migrate-config",
                "--config", str(self.source), "--out", str(self.output),
                "--from", current, "--to", target, *flags,
            ],
            env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, text=True, check=check,
        )

    def test_preview_then_approval_creates_only_the_expected_copy(self):
        preview = self.migrate()
        plan = json.loads(preview.stdout)
        self.assertEqual(plan["status"], "preview")
        self.assertFalse(plan["required"])
        self.assertNotIn("internal-model", preview.stdout)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_text(), CONFIG)

        applied = self.migrate("--approve", plan["approval_digest"])
        self.assertEqual(json.loads(applied.stdout)["status"], "written")
        self.assertEqual(self.output.read_text(), CONFIG.replace(
            "autorouter_savings_baseline_model: internal-model #", "#",
        ))
        self.assertEqual(self.source.read_text(), CONFIG)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)

    def test_approval_cannot_be_reused_after_the_config_changes(self):
        plan = json.loads(self.migrate().stdout)
        self.source.write_text(CONFIG.replace("drop_params: false", "drop_params: true"))
        result = self.migrate("--approve", plan["approval_digest"], check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("preview changed", result.stderr)
        self.assertFalse(self.output.exists())

    def test_approval_cannot_overwrite_an_existing_file(self):
        plan = json.loads(self.migrate().stdout)
        self.output.write_text("existing config")
        result = self.migrate("--approve", plan["approval_digest"], check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(), "existing config")

    def test_nearby_upgrade_and_missing_setting_require_no_edit(self):
        for current, target in [("v1.99.0", "v1.99.3"), ("v1.100.0", "v1.101.0")]:
            self.assertEqual(json.loads(self.migrate(current=current, target=target).stdout)["status"],
                             "no_supported_edit")
        self.source.write_text("litellm_settings:\n  drop_params: false\n")
        self.assertEqual(json.loads(self.migrate().stdout)["status"], "no_supported_edit")
        self.assertFalse(self.output.exists())

    def test_removing_the_only_setting_leaves_an_empty_mapping(self):
        self.source.write_text("litellm_settings:\n  autorouter_savings_baseline_model: internal-model\n")
        plan = json.loads(self.migrate(target="v1.100.0-stable").stdout)
        self.migrate("--approve", plan["approval_digest"], target="v1.100.0-stable")
        import yaml

        self.assertEqual(yaml.safe_load(self.output.read_text()), {"litellm_settings": {}})

    def test_ambiguous_yaml_and_prereleases_stay_manual(self):
        for config in (
            CONFIG.replace("  drop_params: false", "  autorouter_savings_baseline_model: other"),
            CONFIG.replace("internal-model", "&baseline internal-model") + "extra: *baseline\n",
            "litellm_settings: {autorouter_savings_baseline_model: internal-model}\n",
        ):
            with self.subTest(config=config):
                self.source.write_text(config)
                self.assertEqual(json.loads(self.migrate().stdout)["status"], "manual")
                self.assertFalse(self.output.exists())
        self.source.write_text(CONFIG)
        self.assertEqual(json.loads(self.migrate(target="v1.100.0-rc.1").stdout)["status"], "manual")


if __name__ == "__main__":
    unittest.main()
