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
from .gpu import MultiGpuCollector
from .inference import InferenceCollector
from .memory import MemoryCollector
from .network import NetworkCollector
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


def _nvme_baseline(nvme: dict, baselines: dict[str, int] | None) -> int:
    if not baselines:
        return 0
    dev = str(nvme.get("device") or "")
    if dev and dev in baselines:
        return max(0, int(baselines[dev]))
    if "*" in baselines:
        return max(0, int(baselines["*"]))
    return 0


def build_alerts(
    systemd_data: dict,
    prom_data: dict,
    gpu: dict | None,
    disk: dict,
    nvme_media_errors_baseline: dict[str, int] | None = None,
) -> list[dict]:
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
        spare = nvme.get("spare_pct")
        if spare is not None and spare <= 10.0:
            alerts.append({
                "severity": "crit",
                "code": "nvme_spare_low",
                "title": "NVMe available spare low",
                "detail": f"{spare}% remaining",
            })
        wear = nvme.get("wear_pct")
        if wear is not None and wear >= 85.0:
            alerts.append({
                "severity": "warn",
                "code": "nvme_wear_high",
                "title": "NVMe wear high",
                "detail": f"{wear}% used",
            })
        baseline = _nvme_baseline(nvme, nvme_media_errors_baseline)
        media_err = int(nvme.get("media_errors", 0) or 0)
        if media_err > baseline:
            alerts.append({
                "severity": "warn",
                "code": "nvme_media_errors",
                "title": "NVMe media errors detected",
                "detail": f"count={media_err}" + (f" (+{media_err - baseline} new)" if baseline > 0 else ""),
            })

    nvme_temp = disk.get("temp_c")
    if nvme_temp is not None and nvme_temp >= 70.0:
        alerts.append({
            "severity": "warn",
            "code": "nvme_temp_high",
            "title": "High NVMe temperature",
            "detail": f"{nvme_temp} C",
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
        self.gpu = MultiGpuCollector(
            enable_nvidia=config.enable_nvidia_smi_fallback,
            nvidia_cache_seconds=config.gpu_poll_seconds,
        )
        self.inference = InferenceCollector(
            ollama_url=config.ollama_url,
            telemetry_path=config.inference_telemetry_path,
            history_length=config.history_length,
        )
        self.sunshine = SunshineCollector(enabled=config.enable_sunshine_probe)
        self._gpu_util_hist = RingBuffer(config.history_length)
        self._gpu_power_hist = RingBuffer(config.history_length)
        self._prev_prom_rapl: tuple[float, float] | None = None
        self._last_prom_rapl_w: float | None = None

    def _cpu_power_from_prom_rapl(self, energy_j: float | None, now_wall: float) -> float | None:
        if energy_j is None:
            return None
        if self._prev_prom_rapl is not None:
            prev_j, prev_t = self._prev_prom_rapl
            dt_s = now_wall - prev_t
            if energy_j > prev_j and dt_s >= 1.0:
                watts = (energy_j - prev_j) / dt_s
                if 0.0 <= watts <= 1000.0:
                    self._last_prom_rapl_w = round(watts, 1)
                    self._prev_prom_rapl = (energy_j, now_wall)
            elif energy_j < prev_j:
                # Counter reset/reboot
                self._prev_prom_rapl = (energy_j, now_wall)
        else:
            self._prev_prom_rapl = (energy_j, now_wall)
        return self._last_prom_rapl_w

    def collect(self) -> dict:
        errors: list[str] = []
        now = dt.datetime.now(dt.timezone.utc)
        now_wall = now.timestamp()
        mono = time.monotonic()

        host = _safe(errors, "system", lambda: self.system.collect(now), {"available": False, "hostname": "unknown"})
        cpu = _safe(errors, "cpu", lambda: self.cpu.collect(mono), {"available": False, "total_pct": None, "core_count": 0, "cores_pct": [], "history": []})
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
        prom_data = _safe(errors, "prom_textfile", lambda: self.prom.collect(now_wall), {"available": False, "stale_files": [], "backups": []})
        sunshine = _safe(errors, "sunshine", lambda: self.sunshine.collect(mono), None)
        inference = _safe(errors, "inference", lambda: self.inference.collect(mono), None)

        # Fallback to root-exported RAPL Joules delta from merlin_host.prom when unprivileged sysfs RAPL is 0400
        if cpu.get("power_w") is None and prom_data.get("rapl_energy_j") is not None:
            prom_w = self._cpu_power_from_prom_rapl(prom_data.get("rapl_energy_j"), now_wall)
            if prom_w is not None:
                cpu = {**cpu, "power_w": prom_w}
                self.cpu.record_external_power(prom_w)
                cpu["power_history"] = self.cpu._power_history.values()

        gpu = _safe(errors, "gpu", lambda: self.gpu.collect(mono, prom_gpu=prom_data.get("gpu")), None)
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

        cpu_w = cpu.get("power_w")
        gpu_w = gpu.get("power_w") if gpu else None
        total_w = None
        if cpu_w is not None or gpu_w is not None:
            total_w = round((cpu_w or 0.0) + (gpu_w or 0.0), 1)
        power_summary = {
            "cpu_w": cpu_w,
            "gpu_w": gpu_w,
            "total_compute_w": total_w,
            "gpu_limit_w": gpu.get("power_limit_w") if gpu else None,
        }

        nvme_out = prom_data.get("nvme")
        if nvme_out:
            baseline = _nvme_baseline(nvme_out, self.config.nvme_media_errors_baseline)
            media_err = int(nvme_out.get("media_errors", 0) or 0)
            nvme_out = {
                **nvme_out,
                "media_errors_baseline": baseline,
                "media_errors_new": max(0, media_err - baseline),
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
        alerts = build_alerts(
            systemd_data,
            prom_data,
            gpu,
            disk,
            nvme_media_errors_baseline=self.config.nvme_media_errors_baseline,
        )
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
            "unix_ts": round(now_wall, 3),
            "host": host,
            "cpu": cpu,
            "memory": memory,
            "processes": processes,
            "disk": {**disk, "nvme": nvme_out},
            "network": network,
            "gpu": gpu,
            "inference": inference,
            "power_summary": power_summary,
            "services": services,
            "alerts": alerts,
            "meta": {
                "version": __version__,
                "interval_seconds": self.config.interval_seconds,
                "theme_default": self.config.theme,
                "density": self.config.density,
                "pixel_shift": self.config.pixel_shift,
                "collector_errors": errors,
                "prom_available": prom_data.get("available", False),
            },
        }
