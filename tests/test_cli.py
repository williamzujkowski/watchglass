"""CLI parsing and invocation tests for watchglass."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from watchglass import __version__
from watchglass.cli import build_parser
from watchglass.config import load_config


class TestCLI(unittest.TestCase):
    def test_config_flag_before_and_after_subcommands(self):
        parser = build_parser()
        for sub in ("snapshot", "daemon", "viewer", "run"):
            args_before = parser.parse_args(["--config", "/tmp/before.toml", sub])
            self.assertEqual(args_before.command, sub)
            self.assertEqual(args_before.config, "/tmp/before.toml")

            args_after = parser.parse_args([sub, "--config", "/tmp/after.toml"])
            self.assertEqual(args_after.command, sub)
            self.assertEqual(args_after.config, "/tmp/after.toml")

            args_none = parser.parse_args([sub])
            self.assertIsNone(args_none.config)

    def test_snapshot_with_config_after_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg_path.write_text('theme = "catppuccin-mocha"\n', encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "watchglass", "snapshot", "--config", str(cfg_path)],
                check=True,
                capture_output=True,
                text=True,
            )
            snap = json.loads(proc.stdout)
            self.assertEqual(snap["schema"], 1)
            self.assertEqual(snap["meta"]["version"], __version__)

    def test_legacy_theme_rejected_by_load_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg_path.write_text('theme = "obsidian"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(cfg_path)


if __name__ == "__main__":
    unittest.main()
