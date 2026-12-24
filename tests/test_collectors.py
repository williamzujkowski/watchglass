"""Unit tests for watchglass telemetry collectors."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from watchglass.collectors.base import RingBuffer, safe_delta
from watchglass.collectors.cpu import CpuCollector, parse_proc_stat
from watchglass.collectors.disk import parse_diskstats, parse_mounts
from watchglass.collectors.memory import parse_meminfo
from watchglass.collectors.network import is_physical_iface, parse_ip_json, parse_net_dev
from watchglass.collectors.nvidia import parse_nvidia_smi_csv
from watchglass.collectors.prom_textfile import PromTextfileCollector, parse_prom_text
from watchglass.collectors.registry import TelemetryRegistry, build_alerts
from watchglass.config import Config
from watchglass.collectors.system import format_uptime, parse_loadavg, parse_os_release, parse_uptime
from watchglass.collectors.systemd_units import parse_failed_units_json


class TestBasePrimitives(unittest.TestCase):
    def test_ring_buffer_bounded(self):
        rb = RingBuffer(maxlen=3)
        for v in (1, 2, 3, 4):
            rb.append(v)
        self.assertEqual(rb.values(), [2.0, 3.0, 4.0])

    def test_safe_delta_handles_first_and_reset(self):
        self.assertEqual(safe_delta(100, None), 0.0)
        self.assertEqual(safe_delta(150, 100), 50.0)
        self.assertEqual(safe_delta(10, 500), 0.0)  # counter reset / wrap


class TestSystemAndCpu(unittest.TestCase):
    def test_system_parsers(self):
        self.assertEqual(parse_os_release('PRETTY_NAME="Ubuntu 26.04.1 LTS"\n'), "Ubuntu 26.04.1 LTS")
        self.assertEqual(parse_uptime("44061.5 88000.0\n"), 44061.5)
        self.assertEqual(parse_loadavg("0.24 0.65 0.55 2/900 12345\n"), (0.24, 0.65, 0.55))
        self.assertEqual(format_uptime(90061), "1d 01h 01m")
        self.assertEqual(format_uptime(3660), "1h 01m")
        self.assertEqual(format_uptime(180), "3m")

    def test_cpu_delta_and_counter_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp) / "proc"
            proc.mkdir()
            (proc / "stat").write_text(
                "cpu  100 0 100 800 0 0 0 0 0 0\n"
                "cpu0 50 0 50 400 0 0 0 0 0 0\n"
                "cpu1 50 0 50 400 0 0 0 0 0 0\n",
                encoding="utf-8",
            )
            c = CpuCollector(history_length=10, proc_root=proc, sys_root=Path(tmp) / "nosys")
            first = c.collect()
            self.assertEqual(first["total_pct"], 0.0)
            self.assertEqual(first["core_count"], 2)

            (proc / "stat").write_text(
                "cpu  150 0 150 850 0 0 0 0 0 0\n"
                "cpu0 80 0 70 400 0 0 0 0 0 0\n"
                "cpu1 70 0 80 450 0 0 0 0 0 0\n",
                encoding="utf-8",
            )
            second = c.collect()
            # d_busy=100, d_idle=50, d_all=150 -> 66.7%
            self.assertEqual(second["total_pct"], 66.7)
            self.assertEqual(len(second["history"]), 1)

            # Simulate counter reset (smaller values) -> must clamp to 0.0, never negative
            (proc / "stat").write_text(
                "cpu  10 0 10 50 0 0 0 0 0 0\n"
                "cpu0 5 0 5 25 0 0 0 0 0 0\n"
                "cpu1 5 0 5 25 0 0 0 0 0 0\n",
                encoding="utf-8",
            )
            reset = c.collect()
            self.assertEqual(reset["total_pct"], 0.0)

    def test_parse_proc_stat_ignores_malformed(self):
        total, cores = parse_proc_stat("cpu bad\ncpu0 1 2 3 4\nintr 999\n")
        self.assertIsNone(total)
        self.assertEqual(cores, {0: (6, 10)})


class TestMemoryDiskNetwork(unittest.TestCase):
    def test_parse_meminfo(self):
        text = (
            "MemTotal:       32000000 kB\n"
            "MemFree:        10000000 kB\n"
            "MemAvailable:   24000000 kB\n"
            "Buffers:         1000000 kB\n"
            "Cached:          5000000 kB\n"
            "SReclaimable:    1000000 kB\n"
            "SwapTotal:       8000000 kB\n"
            "SwapFree:        7000000 kB\n"
        )
        m = parse_meminfo(text)
        self.assertEqual(m["used_pct"], 25.0)
        self.assertEqual(m["swap_pct"], 12.5)

    def test_parse_mounts_filters_virtual_and_snaps(self):
        text = (
            "/dev/mapper/ubuntu--vg-ubuntu--lv / ext4 rw 0 0\n"
            "/dev/nvme0n1p2 /boot ext4 rw 0 0\n"
            "/dev/loop0 /snap/core24/1 squashfs ro 0 0\n"
            "tmpfs /run tmpfs rw 0 0\n"
            "/dev/nvme0n1p2 /boot/dup ext4 rw 0 0\n"
        )
        mounts = parse_mounts(text)
        self.assertEqual([m[1] for m in mounts], ["/", "/boot"])

    def test_parse_diskstats_only_physical(self):
        text = (
            " 259 0 nvme0n1 100 0 800 50 200 0 1600 80 0 100 130\n"
            " 259 1 nvme0n1p1 10 0 80 5 20 0 160 8 0 10 13\n"
            "   7 0 loop0 500 0 4000 10 0 0 0 0 0 0 0\n"
        )
        self.assertEqual(parse_diskstats(text), (100, 200, 800, 1600))

    def test_network_filters_and_ip_json(self):
        self.assertFalse(is_physical_iface("lo"))
        self.assertFalse(is_physical_iface("veth123"))
        self.assertFalse(is_physical_iface("virbr0"))
        self.assertTrue(is_physical_iface("eno1"))
        self.assertTrue(is_physical_iface("wlp192s0"))

        net_dev = (
            "Inter-|   Receive\n"
            " face |bytes packets\n"
            "    lo: 999 10 0 0 0 0 0 0 999 10 0 0 0 0 0 0\n"
            "  eno1: 12345 100 0 0 0 0 0 0 67890 200 0 0 0 0 0 0\n"
        )
        self.assertEqual(parse_net_dev(net_dev), {"eno1": (12345, 67890)})

        ip_json = json.dumps([
            {"ifname": "lo", "operstate": "UNKNOWN", "addr_info": [{"family": "inet", "local": "127.0.0.1", "scope": "host"}]},
            {"ifname": "eno1", "operstate": "UP", "addr_info": [
                {"family": "inet", "local": "198.51.100.10", "scope": "global"},
                {"family": "inet6", "local": "fe80::1", "scope": "link"},
            ]},
        ])
        parsed = parse_ip_json(ip_json)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["ipv4"], ["198.51.100.10"])
        self.assertEqual(parsed[0]["ipv6"], [])


class TestOptionalPlugins(unittest.TestCase):
    def test_parse_prom_text_ignores_malformed_and_nan(self):
        text = (
            "# HELP test_metric Help\n"
            'nvidia_gpu_memory_used_bytes{gpu="0",name="RTX 3090"} 579862528\n'
            "bad line without number\n"
            "nan_metric NaN\n"
            "inf_metric +Inf\n"
            'merlin_ai_mode{mode="ai"} 1\n'
        )
        samples = parse_prom_text(text)
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0][1]["name"], "RTX 3090")

    def test_prom_collector_reads_fresh_and_flags_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp) / "textfile"
            tdir.mkdir()
            prom = tdir / "merlin_host.prom"
            prom.write_text(
                "nvidia_gpu_query_success 1\n"
                'nvidia_gpu_memory_used_bytes{gpu="0",name="NVIDIA GeForce RTX 3090"} 1073741824\n'
                'nvidia_gpu_memory_total_bytes{gpu="0",name="NVIDIA GeForce RTX 3090"} 25769803776\n'
                'nvidia_gpu_temperature_celsius{gpu="0",name="NVIDIA GeForce RTX 3090"} 53\n'
                'nvidia_gpu_utilization_ratio{gpu="0",name="NVIDIA GeForce RTX 3090"} 0.25\n'
                'nvidia_gpu_power_draw_watts{gpu="0",name="NVIDIA GeForce RTX 3090"} 108.9\n'
                "merlin_ai_controller_up 1\n"
                'merlin_ai_mode{mode="maintenance"} 1\n'
                "merlin_ai_mode_generation 319\n"
                "merlin_ai_ready 0\n"
                'merlin_ci_runner_mode{mode="serving"} 1\n'
                "merlin_ci_runner_slots_registered 3\n",
                encoding="utf-8",
            )
            now = 2_000_000_000.0
            os.utime(prom, (now - 30.0, now - 30.0))

            (tdir / "nvidia_driver.prom").write_text("nvidia_driver_module_mismatch 0\n", encoding="utf-8")
            (tdir / "nvme.prom").write_text(
                'nvme_device_info{device="nvme0n1",firmware="2B2QEXE7",model="Samsung SSD 970 EVO 1TB"} 1\n'
                "nvme_available_spare_ratio 1.0\n"
                "nvme_critical_warning 0\n"
                "nvme_media_errors_total 0\n"
                "nvme_data_units_read_total 47106806\n"
                "nvme_data_units_written_total 77719731\n",
                encoding="utf-8",
            )
            ci_json = Path(tmp) / "status.json"
            ci_json.write_text('{"mode":"serving","slots":{"1":101,"2":102,"3":103},"updated":1999999990}', encoding="utf-8")

            collector = PromTextfileCollector(tdir, ci_json, stale_after_seconds=180.0)
            fresh = collector.collect(now_wall=now)
            self.assertFalse(fresh["gpu"]["stale"])
            self.assertEqual(fresh["gpu"]["utilization_pct"], 25.0)
            self.assertEqual(fresh["merlin_ai"]["mode"], "maintenance")
            self.assertEqual(fresh["ci_runner"]["slots_registered"], 3)
            self.assertEqual(len(fresh["ci_runner"]["slots"]), 3)
            self.assertFalse(fresh["driver"]["mismatch"])
            self.assertEqual(fresh["nvme"]["model"], "Samsung SSD 970 EVO 1TB")
            self.assertEqual(fresh["stale_files"], [])

            # Make merlin_host.prom stale
            os.utime(prom, (now - 600.0, now - 600.0))
            stale = collector.collect(now_wall=now)
            self.assertTrue(stale["gpu"]["stale"])
            self.assertIn("merlin_host.prom", stale["stale_files"])

    def test_prom_collector_missing_dir_graceful(self):
        c = PromTextfileCollector("/nonexistent/watchglass/dir", "/nonexistent/status.json")
        res = c.collect()
        self.assertFalse(res["available"])
        self.assertIsNone(res["gpu"])

    def test_nvidia_smi_csv_and_systemd_json(self):
        parsed = parse_nvidia_smi_csv("NVIDIA GeForce RTX 3090, 52, 95.4, 350.0, 12, 1024, 24576\n")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["temp_c"], 52.0)
        self.assertEqual(parsed["power_limit_w"], 350.0)

        units = parse_failed_units_json('[{"unit":"foo.service","sub":"failed","description":"Boom"}]')
        self.assertEqual(units[0]["unit"], "foo.service")
        self.assertEqual(parse_failed_units_json("not json"), [])

    def test_build_alerts(self):
        alerts = build_alerts(
            {"failed_count": 2, "failed": [{"unit": "a.service"}, {"unit": "b.service"}]},
            {"driver": {"mismatch": True}, "nvme": {"critical_warning": 0, "media_errors": 1}, "stale_files": ["x.prom"]},
            {"temp_c": 88.0},
            {"mounts": [{"mount": "/", "used_pct": 95.0}]},
        )
        codes = {a["code"] for a in alerts}
        self.assertEqual(codes, {"systemd_failed", "nvidia_driver_mismatch", "nvme_media_errors", "textfile_stale", "gpu_temp_high", "disk_full"})

    def test_registry_reports_unavailable_and_alert_on_collector_error(self):
        reg = TelemetryRegistry(Config(prom_textfile_dir="/nonexistent", enable_nvidia_smi_fallback=False, enable_sunshine_probe=False))

        def _boom():
            raise RuntimeError("simulated sensor failure")

        reg.cpu.collect = _boom  # type: ignore[method-assign]
        reg.memory.collect = lambda _mono=None: (_ for _ in ()).throw(RuntimeError("mem boom"))  # type: ignore[method-assign]
        snap = reg.collect()
        self.assertIs(snap["cpu"]["available"], False)
        self.assertIsNone(snap["cpu"]["total_pct"])
        self.assertIs(snap["memory"]["available"], False)
        self.assertIsNone(snap["memory"]["used_pct"])
        self.assertTrue(any(e.startswith("cpu:") for e in snap["meta"]["collector_errors"]))
        self.assertTrue(any(e.startswith("memory:") for e in snap["meta"]["collector_errors"]))
        self.assertTrue(any(a["code"] == "collector_error" for a in snap["alerts"]))


if __name__ == "__main__":
    unittest.main()
