"""Portable multi-vendor GPU auto-discovery (NVIDIA live + AMD DRM sysfs)."""

from __future__ import annotations

from pathlib import Path

from .base import read_text
from .nvidia import NvidiaFallbackCollector


def _read_int(path: Path) -> int | None:
    raw = read_text(path).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _amd_gpu_name(dev_dir: Path) -> str:
    product = read_text(dev_dir / "product_name").strip()
    if product:
        return product
    uevent = read_text(dev_dir / "uevent")
    for line in uevent.splitlines():
        if line.startswith("PCI_ID="):
            pci_id = line.split("=", 1)[1].strip()
            return f"AMD Radeon GPU ({pci_id})"
    return "AMD Radeon GPU"


def collect_amd_drm_gpu(sys_root: str | Path = "/sys") -> dict | None:
    """Read AMD GPU telemetry directly from Linux DRM/hwmon sysfs (zero subprocesses)."""
    drm_dir = Path(sys_root) / "class" / "drm"
    if not drm_dir.is_dir():
        return None
    for card in sorted(drm_dir.glob("card[0-9]*")):
        dev = card / "device"
        vendor = read_text(dev / "vendor").strip().lower()
        if vendor != "0x1002":
            continue
        busy = _read_int(dev / "gpu_busy_percent")
        vram_used = _read_int(dev / "mem_info_vram_used")
        vram_total = _read_int(dev / "mem_info_vram_total")
        temp_c = None
        power_w = None
        power_limit_w = None
        fan_pct = None
        hwmon_root = dev / "hwmon"
        if hwmon_root.is_dir():
            for hdir in sorted(hwmon_root.glob("hwmon*")):
                t_raw = _read_int(hdir / "temp1_input")
                if t_raw is not None:
                    temp_c = round(t_raw / 1000.0, 1)
                p_raw = _read_int(hdir / "power1_average")
                if p_raw is None:
                    p_raw = _read_int(hdir / "power1_input")
                if p_raw is not None:
                    power_w = round(p_raw / 1_000_000.0, 1)
                cap_raw = _read_int(hdir / "power1_cap")
                if cap_raw is not None and cap_raw > 0:
                    power_limit_w = round(cap_raw / 1_000_000.0, 1)
                pwm = _read_int(hdir / "pwm1")
                pwm_max = _read_int(hdir / "pwm1_max") or 255
                if pwm is not None and pwm_max > 0:
                    fan_pct = round(min(100.0, (pwm / pwm_max) * 100.0), 1)
                break
        if busy is None and vram_total is None and temp_c is None and power_w is None:
            continue
        used_b = vram_used or 0
        total_b = vram_total or 0
        return {
            "vendor": "amd",
            "source": "amdgpu-sysfs",
            "stale": False,
            "age_seconds": 0.0,
            "name": _amd_gpu_name(dev),
            "temp_c": temp_c,
            "power_w": power_w,
            "power_limit_w": power_limit_w,
            "utilization_pct": float(busy) if busy is not None else None,
            "memory_used_bytes": used_b,
            "memory_total_bytes": total_b,
            "memory_pct": round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0,
            "memory_util_pct": None,
            "fan_pct": fan_pct,
            "clock_graphics_mhz": None,
            "clock_mem_mhz": None,
            "pstate": None,
            "encoder_fps": None,
        }
    return None


class MultiGpuCollector:
    """Auto-detects live NVIDIA (nvidia-smi) or AMD (DRM sysfs) telemetry."""

    def __init__(
        self,
        enable_nvidia: bool = True,
        nvidia_cache_seconds: float = 2.0,
        sys_root: str | Path = "/sys",
    ) -> None:
        self.nvidia = NvidiaFallbackCollector(enabled=enable_nvidia, cache_seconds=nvidia_cache_seconds)
        self.sys_root = Path(sys_root)

    def collect(self, now_mono: float | None = None, prom_gpu: dict | None = None) -> dict | None:
        nv = self.nvidia.collect(now_mono)
        if nv is not None:
            return nv
        if prom_gpu is not None:
            return {
                "vendor": "nvidia",
                "memory_util_pct": None,
                "fan_pct": None,
                "clock_graphics_mhz": None,
                "clock_mem_mhz": None,
                "pstate": None,
                "encoder_fps": None,
                **prom_gpu,
            }
        return collect_amd_drm_gpu(self.sys_root)
