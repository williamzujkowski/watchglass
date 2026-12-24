"""Failed systemd unit collector (read-only, cached)."""

from __future__ import annotations

import json
import time

from .base import run_bounded


def parse_failed_units_json(text: str) -> list[dict]:
    """Parse `systemctl --failed --output=json` output."""
    try:
        raw = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(raw, list):
        return []
    units: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        unit = str(entry.get("unit", "")).strip()
        if not unit:
            continue
        units.append({
            "unit": unit,
            "state": str(entry.get("sub", entry.get("active", "failed"))),
            "description": str(entry.get("description", ""))[:120],
        })
    units.sort(key=lambda u: u["unit"])
    return units


class SystemdCollector:
    def __init__(self, cache_seconds: float = 10.0) -> None:
        self.cache_seconds = cache_seconds
        self._cached: dict = {"available": False, "failed_count": 0, "failed": []}
        self._last_scan: float = -9999.0

    def collect(self, now_mono: float | None = None) -> dict:
        mono = time.monotonic() if now_mono is None else now_mono
        if (mono - self._last_scan) < self.cache_seconds:
            return self._cached
        self._last_scan = mono

        out = run_bounded(
            ["systemctl", "--failed", "--no-legend", "--no-pager", "--output=json"],
            timeout=2.0,
        )
        if out is None:
            self._cached = {"available": False, "failed_count": 0, "failed": []}
            return self._cached
        failed = parse_failed_units_json(out)
        self._cached = {
            "available": True,
            "failed_count": len(failed),
            "failed": failed,
        }
        return self._cached
