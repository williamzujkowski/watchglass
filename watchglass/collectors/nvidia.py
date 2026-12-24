"""Optional throttled nvidia-smi fallback collector.

Only runs when enabled AND when Prometheus textfile GPU data is absent or stale,
avoiding redundant GPU wakeups and VRAM contention on Merlin.
"""

from __future__ import annotations

import shutil
import time

from .base import run_bounded

QUERY = "name,temperature.gpu,power.draw,power.limit,utilization.gpu,memory.used,memory.total"


def parse_nvidia_smi_csv(text: str) -> dict | None:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if not line:
        return None
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 7:
        return None

    def _flt(idx: int) -> float | None:
        raw = parts[idx]
        if not raw or raw.upper() in {"N/A", "[N/A]", "NOT SUPPORTED"}:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    used_mib = _flt(5) or 0.0
    total_mib = _flt(6) or 0.0
    used_b = int(used_mib * 1024 * 1024)
    total_b = int(total_mib * 1024 * 1024)
    return {
        "source": "nvidia-smi",
        "stale": False,
        "age_seconds": 0.0,
        "name": parts[0],
        "temp_c": round(_flt(1), 1) if _flt(1) is not None else None,
        "power_w": round(_flt(2), 1) if _flt(2) is not None else None,
        "power_limit_w": round(_flt(3), 1) if _flt(3) is not None else None,
        "utilization_pct": round(_flt(4), 1) if _flt(4) is not None else None,
        "memory_used_bytes": used_b,
        "memory_total_bytes": total_b,
        "memory_pct": round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0,
    }


class NvidiaFallbackCollector:
    def __init__(self, enabled: bool = True, cache_seconds: float = 5.0) -> None:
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
