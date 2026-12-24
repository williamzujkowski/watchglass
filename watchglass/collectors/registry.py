"""Collector registry assembling versioned snapshots with error isolation."""

from __future__ import annotations

import datetime as dt
import time
from typing import Any, Callable

from .. import __version__
from ..config import Config
from .base import RingBuffer
from .cpu import CpuCollector
from .disk import DiskCollector
from .memory import MemoryCollector
from .network import NetworkCollector
from .nvidia import NvidiaFallbackCollector
from .prom_textfile import PromTextfileCollector
from .sunshine import SunshineCollector
from .system import SystemCollector
from .systemd_units import SystemdCollector


def _safe(errors: list[str], name: str, fn: Callable[[], Any], fallback: Any) -> Any:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{name}: {type(exc).__name__}")
        return fallback


def build_alerts(systemd_data: dict, prom_data: dict, gpu: dict | None, disk: dict) -> list[dict]:
    alerts: list[dict] = []
    if systemd_data.get("failed_count", 0) > 0:
        names = [u["unit"].removesuffix(".service") for u in systemd_data.get("failed", [])[:3]]
        suffix = f" +{systemd_data['failed_count'] - 3} more" if systemd_data["failed_count"] > 3 else ""
        alerts.append({
            "severity": "crit",
            "code": "systemd_failed",
            "title": f"{systemd_data['failed_count']} failed systemd unit(s)",
            "detail": ", ".join(names) + suffix,
        })

    driver = prom_data.get("driver")
    if driver and driver.get("mismatch"):
        alerts.append({
            "severity": "crit",
            "code": "nvidia_driver_mismatch",
            "title": "NVIDIA driver/module mismatch",
            "detail": "Reboot required to restore NVENC/CUDA compatibility",
        })

    nvme = prom_data.get("nvme")
    if nvme:
        if nvme.get("critical_warning", 0) > 0:
            alerts.append({
                "severity": "crit",
                "code": "nvme_warning",
                "title": "NVMe critical warning",
                "detail": f"warning={nvme['critical_warning']}",
            })
        if nvme.get("media_errors", 0) > 0:
            alerts.append({
                "severity": "warn",
                "code": "nvme_media_errors",
                "title": "NVMe media errors detected",
                "detail": f"count={nvme['media_errors']}",
            })

    for stale_file in prom_data.get("stale_files", []):
        alerts.append({
            "severity": "warn",
            "code": "textfile_stale",
            "title": "Stale telemetry textfile",
            "detail": stale_file,
        })

    for mount in disk.get("mounts", []):
        if mount.get("used_pct", 0.0) >= 90.0:
            alerts.append({
                "severity": "warn",
                "code": "disk_full",
                "title": f"High disk usage on {mount['mount']}",
                "detail": f"{mount['used_pct']}% used",
            })

    if gpu and gpu.get("temp_c") is not None and gpu["temp_c"] >= 85.0:
        alerts.append({
            "severity": "warn",
            "code": "gpu_temp_high",
            "title": "High GPU temperature",
            "detail": f"{gpu['temp_c']} C",
        })

    return alerts


class TelemetryRegistry:
    """Owns all collectors and produces deterministic schema-v1 JSON snapshots."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.system = SystemCollector(timezone=config.timezone)
        self.cpu = CpuCollector(history_length=config.history_length)
        self.memory = MemoryCollector()
        self.disk = DiskCollector(history_length=config.history_length, mount_paths=config.mount_paths)
        self.network = NetworkCollector(history_length=config.history_length)
        self.systemd = SystemdCollector()
        self.prom = PromTextfileCollector(
            textfile_dir=config.prom_textfile_dir,
            ci_status_path=config.ci_status_path,
            stale_after_seconds=config.stale_after_seconds,
        )
        self.nvidia_fallback = NvidiaFallbackCollector(enabled=config.enable_nvidia_smi_fallback)
        self.sunshine = SunshineCollector(enabled=config.enable_sunshine_probe)
        self._gpu_util_hist = RingBuffer(config.history_length)
        self._gpu_power_hist = RingBuffer(config.history_length)

    def collect(self) -> dict:
        errors: list[str] = []
        now = dt.datetime.now(dt.timezone.utc)
        mono = time.monotonic()

        host = _safe(errors, "system", lambda: self.system.collect(now), {"available": False, "hostname": "unknown"})
        cpu = _safe(errors, "cpu", self.cpu.collect, {"available": False, "total_pct": None, "core_count": 0, "cores_pct": [], "history": []})
        mem_tuple = _safe(
            errors,
            "memory",
            lambda: self.memory.collect(mono),
            ({"available": False, "total_bytes": None, "used_bytes": None, "available_bytes": None, "cached_bytes": None, "used_pct": None, "cached_pct": None, "swap_total_bytes": None, "swap_used_bytes": None, "swap_pct": None}, []),
        )
        memory, processes = mem_tuple
        disk = _safe(errors, "disk", lambda: self.disk.collect(mono), {"available": False, "mounts": [], "io": {"read_mb_s": None, "write_mb_s": None, "read_iops": None, "write_iops": None, "read_history": [], "write_history": []}, "temp_c": None})
        network = _safe(errors, "network", lambda: self.network.collect(mono), {"available": False, "primary": None, "interfaces": [], "rx_mbps": None, "tx_mbps": None, "total_rx_bytes": None, "total_tx_bytes": None, "rx_history": [], "tx_history": []})
        systemd_data = _safe(errors, "systemd", lambda: self.systemd.collect(mono), {"available": False, "failed_count": 0, "failed": []})
        prom_data = _safe(errors, "prom_textfile", lambda: self.prom.collect(now.timestamp()), {"available": False, "stale_files": [], "backups": []})
        sunshine = _safe(errors, "sunshine", lambda: self.sunshine.collect(mono), None)

        gpu = prom_data.get("gpu")
        if gpu is None or gpu.get("stale"):
            fb_gpu = _safe(errors, "nvidia_fallback", lambda: self.nvidia_fallback.collect(mono), None)
            if fb_gpu is not None:
                gpu = fb_gpu

        if gpu is not None:
            if gpu.get("utilization_pct") is not None:
                self._gpu_util_hist.append(gpu["utilization_pct"])
            if gpu.get("power_w") is not None:
                self._gpu_power_hist.append(gpu["power_w"])
            gpu = {
                **gpu,
                "util_history": self._gpu_util_hist.values(),
                "power_history": self._gpu_power_hist.values(),
            }

        services = {
            "merlin_ai": prom_data.get("merlin_ai"),
            "ci_runner": prom_data.get("ci_runner"),
            "sunshine": sunshine,
            "driver": prom_data.get("driver"),
            "backups": prom_data.get("backups", []),
            "apt_updates": prom_data.get("apt_updates"),
            "systemd": systemd_data,
        }
        alerts = build_alerts(systemd_data, prom_data, gpu, disk)
        if errors:
            alerts.insert(0, {
                "severity": "warn",
                "code": "collector_error",
                "title": f"{len(errors)} collector error(s)",
                "detail": ", ".join(errors),
            })

        return {
            "schema": 1,
            "timestamp": now.isoformat(),
            "unix_ts": round(now.timestamp(), 3),
            "host": host,
            "cpu": cpu,
            "memory": memory,
            "processes": processes,
            "disk": {**disk, "nvme": prom_data.get("nvme")},
            "network": network,
            "gpu": gpu,
            "services": services,
            "alerts": alerts,
            "meta": {
                "version": __version__,
                "interval_seconds": self.config.interval_seconds,
                "theme_default": self.config.theme,
                "pixel_shift": self.config.pixel_shift,
                "collector_errors": errors,
                "prom_available": prom_data.get("available", False),
            },
        }
