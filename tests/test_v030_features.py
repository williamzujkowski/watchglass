"""Tests for watchglass v0.3.0 dynamic collectors, NVMe baseline, inference, and config."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from watchglass.collectors.cpu import CpuCollector
from watchglass.collectors.gpu import collect_amd_drm_gpu
from watchglass.collectors.inference import InferenceCollector, parse_gateway_telemetry, parse_ollama_ps
from watchglass.collectors.nvidia import parse_nvidia_smi_csv
from watchglass.collectors.registry import build_alerts
from watchglass.collectors.system import read_battery
from watchglass.config import load_config


class TestV030Features(unittest.TestCase):
    def test_config_nvme_baseline_and_loopback_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cfg.toml"
            p.write_text(
                'density = "distance"\n'
                'ollama_url = "http://127.0.0.1:11434"\n'
                "[nvme_media_errors_baseline]\n"
                "nvme0n1 = 1\n",
                encoding="utf-8",
            )
            cfg = load_config(p)
            self.assertEqual(cfg.density, "distance")
            self.assertEqual(cfg.nvme_media_errors_baseline, {"nvme0n1": 1})

            # Integer wildcard form
            p.write_text("nvme_media_errors_baseline = 2\n", encoding="utf-8")
            self.assertEqual(load_config(p).nvme_media_errors_baseline, {"*": 2})

            # Reject non-loopback ollama_url
            p.write_text('ollama_url = "http://198.51.100.10:11434"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(p)

            # Reject negative baseline
            p.write_text("[nvme_media_errors_baseline]\nnvme0n1 = -1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(p)

    def test_nvme_baseline_filters_historical_but_catches_new_or_damage(self):
        base = {"nvme0n1": 1}
        # Exact match to verified baseline -> no media_errors alert
        a0 = build_alerts(
            {"failed_count": 0, "failed": []},
            {"nvme": {"device": "nvme0n1", "critical_warning": 0, "media_errors": 1, "spare_pct": 100.0, "wear_pct": 2.0}},
            None,
            {"mounts": [], "temp_c": 38.0},
            nvme_media_errors_baseline=base,
        )
        self.assertEqual(a0, [])

        # New error above baseline -> alerts!
        a1 = build_alerts(
            {"failed_count": 0, "failed": []},
            {"nvme": {"device": "nvme0n1", "critical_warning": 0, "media_errors": 2, "spare_pct": 100.0, "wear_pct": 2.0}},
            None,
            {"mounts": [], "temp_c": 38.0},
            nvme_media_errors_baseline=base,
        )
        self.assertEqual([x["code"] for x in a1], ["nvme_media_errors"])
        self.assertIn("+1 new", a1[0]["detail"])

        # Real damage flags always fire even when media_errors <= baseline
        a2 = build_alerts(
            {"failed_count": 0, "failed": []},
            {"nvme": {"device": "nvme0n1", "critical_warning": 1, "media_errors": 1, "spare_pct": 8.0, "wear_pct": 90.0}},
            None,
            {"mounts": [], "temp_c": 72.0},
            nvme_media_errors_baseline=base,
        )
        codes = {x["code"] for x in a2}
        self.assertEqual(codes, {"nvme_warning", "nvme_spare_low", "nvme_wear_high", "nvme_temp_high"})

    def test_nvidia_13_col_and_amd_drm_gpu(self):
        row13 = (
            "NVIDIA GeForce RTX 3090, 58, 240.5, 370.0, 91, 7405, 24576, "
            "62, 55, 1890, 9751, P2, 60"
        )
        nv = parse_nvidia_smi_csv(row13)
        self.assertIsNotNone(nv)
        assert nv is not None
        self.assertEqual(nv["vendor"], "nvidia")
        self.assertEqual(nv["memory_util_pct"], 62.0)
        self.assertEqual(nv["fan_pct"], 55.0)
        self.assertEqual(nv["clock_graphics_mhz"], 1890)
        self.assertEqual(nv["pstate"], "P2")
        self.assertEqual(nv["encoder_fps"], 60.0)

        with tempfile.TemporaryDirectory() as tmp:
            sys_root = Path(tmp) / "sys"
            card = sys_root / "class/drm/card1/device"
            hm = card / "hwmon/hwmon3"
            hm.mkdir(parents=True)
            (card / "vendor").write_text("0x1002\n", encoding="utf-8")
            (card / "gpu_busy_percent").write_text("37\n", encoding="utf-8")
            (card / "mem_info_vram_used").write_text("268435456\n", encoding="utf-8")
            (card / "mem_info_vram_total").write_text("536870912\n", encoding="utf-8")
            (hm / "temp1_input").write_text("49000\n", encoding="utf-8")
            (hm / "power1_average").write_text("12500000\n", encoding="utf-8")
            amd = collect_amd_drm_gpu(sys_root)
            self.assertIsNotNone(amd)
            assert amd is not None
            self.assertEqual(amd["vendor"], "amd")
            self.assertEqual(amd["utilization_pct"], 37.0)
            self.assertEqual(amd["temp_c"], 49.0)
            self.assertEqual(amd["power_w"], 12.5)
            self.assertEqual(amd["memory_pct"], 50.0)

    def test_inference_parsers_and_missing_graceful(self):
        ps = parse_ollama_ps({
            "models": [{
                "name": "qwen3.5:9b-q4_K_M",
                "size": 6113858682,
                "size_vram": 6113858682,
                "context_length": 16384,
                "runner": "llamacpp",
                "details": {"parameter_size": "9.0B", "quantization_level": "Q4_K_M"},
            }]
        })
        assert ps is not None
        self.assertEqual(ps["name"], "qwen3.5:9b-q4_K_M")
        self.assertEqual(ps["context_length"], 16384)
        self.assertEqual(ps["quantization"], "Q4_K_M")

        gw = parse_gateway_telemetry(
            '{"state":"streaming","streaming":true,"active_profile":"merlin-gemma4",'
            '"live_tok_s":112.4,"last_tok_s":108.1,"last_ttft_s":0.32,'
            '"requests_total":{"ok":14,"error":0},"queue_depth":0}'
        )
        assert gw is not None
        self.assertTrue(gw["streaming"])
        self.assertEqual(gw["live_tok_s"], 112.4)
        self.assertEqual(gw["requests_ok"], 14)

        ic = InferenceCollector(ollama_url="", telemetry_path="/nonexistent/telemetry.json")
        self.assertIsNone(ic.collect())

    def test_cpu_rapl_power_and_battery(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp) / "proc"
            sys_root = Path(tmp) / "sys"
            proc.mkdir()
            (proc / "stat").write_text("cpu 100 0 100 800 0 0 0 0 0 0\n", encoding="utf-8")
            rapl = sys_root / "class/powercap/intel-rapl:0"
            rapl.mkdir(parents=True)
            (rapl / "max_energy_range_uj").write_text("100000000\n", encoding="utf-8")
            (rapl / "energy_uj").write_text("10000000\n", encoding="utf-8")

            c = CpuCollector(proc_root=proc, sys_root=sys_root)
            self.assertIsNone(c.collect(now_mono=10.0)["power_w"])
            (rapl / "energy_uj").write_text("35000000\n", encoding="utf-8")
            # 25 J over 1.0 s = 25.0 W
            self.assertEqual(c.collect(now_mono=11.0)["power_w"], 25.0)

            bat = sys_root / "class/power_supply/BAT1"
            bat.mkdir(parents=True)
            (bat / "capacity").write_text("78\n", encoding="utf-8")
            (bat / "status").write_text("Discharging\n", encoding="utf-8")
            (bat / "power_now").write_text("9200000\n", encoding="utf-8")
            b = read_battery(sys_root)
            assert b is not None
            self.assertEqual(b["capacity_pct"], 78)
            self.assertEqual(b["power_w"], 9.2)


if __name__ == "__main__":
    unittest.main()
