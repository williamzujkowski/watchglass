"""Optional throttled nvidia-smi collector (read-only, zero VRAM allocation).

Supports both the legacy 7-column CSV format (backwards-compatible with tests)
and the extended 13-column CSV format exposing memory bandwidth utilization,
fan speed, graphics/memory clocks, pstate, and NVENC encoder FPS.
"""

from __future__ import annotations

import shutil
import time

from .base import run_bounded

QUERY = (
    "name,temperature.gpu,power.draw,power.limit,utilization.gpu,memory.used,memory.total,"
    "utilization.memory,fan.speed,clocks.current.graphics,clocks.current.memory,pstate,encoder.stats.averageFps"
)


def parse_nvidia_smi_csv(text: str) -> dict | None:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if not line:
        return None
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 7:
        return None

    def _flt(idx: int) -> float | None:
        if idx >= len(parts):
            return None
        raw = parts[idx]
        if not raw or raw.upper() in {"N/A", "[N/A]", "NOT SUPPORTED", "[NOT SUPPORTED]"}:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _str(idx: int) -> str | None:
        if idx >= len(parts):
            return None
        raw = parts[idx]
        if not raw or raw.upper() in {"N/A", "[N/A]", "NOT SUPPORTED", "[NOT SUPPORTED]"}:
            return None
        return raw

    used_mib = _flt(5) or 0.0
    total_mib = _flt(6) or 0.0
    used_b = int(used_mib * 1024 * 1024)
    total_b = int(total_mib * 1024 * 1024)
    temp = _flt(1)
    power = _flt(2)
    limit = _flt(3)
    util = _flt(4)
    mem_util = _flt(7)
    fan = _flt(8)
    clk_gfx = _flt(9)
    clk_mem = _flt(10)
    pstate = _str(11)
    enc_fps = _flt(12)
    return {
        "vendor": "nvidia",
        "source": "nvidia-smi",
        "stale": False,
        "age_seconds": 0.0,
        "name": parts[0],
        "temp_c": round(temp, 1) if temp is not None else None,
        "power_w": round(power, 1) if power is not None else None,
        "power_limit_w": round(limit, 1) if limit is not None else None,
        "utilization_pct": round(util, 1) if util is not None else None,
        "memory_used_bytes": used_b,
        "memory_total_bytes": total_b,
        "memory_pct": round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0,
        "memory_util_pct": round(mem_util, 1) if mem_util is not None else None,
        "fan_pct": round(fan, 1) if fan is not None else None,
        "clock_graphics_mhz": int(clk_gfx) if clk_gfx is not None else None,
        "clock_mem_mhz": int(clk_mem) if clk_mem is not None else None,
        "pstate": pstate,
        "encoder_fps": round(enc_fps, 1) if enc_fps is not None else None,
    }


class NvidiaFallbackCollector:
    def __init__(self, enabled: bool = True, cache_seconds: float = 2.0) -> None:
        self.enabled = enabled and (shutil.which("nvidia-smi") is not None)
        self.cache_seconds = cache_seconds
        self._cached: dict | None = None
        self._last_scan: float = -9999.0

    def collect(self, now_mono: float | None = None) -> dict | None:
        if not self.enabled:
            return None
        mono = time.monotonic() if now_mono is None else now_mono
        if (mono - self._last_scan) < self.cache_seconds:
            return self._cached
        self._last_scan = mono
        out = run_bounded(
            ["nvidia-smi", f"--query-gpu={QUERY}", "--format=csv,noheader,nounits"],
            timeout=2.0,
        )
        self._cached = parse_nvidia_smi_csv(out) if out else None
        return self._cached
