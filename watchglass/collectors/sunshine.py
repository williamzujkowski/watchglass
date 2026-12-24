"""Lightweight unprivileged Sunshine presence probe (no credentials)."""

from __future__ import annotations

import socket
import time


class SunshineCollector:
    def __init__(self, enabled: bool = True, port: int = 47989, cache_seconds: float = 5.0) -> None:
        self.enabled = enabled
        self.port = port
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

        listening = False
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.3):
                listening = True
        except OSError:
            listening = False

        self._cached = {
            "available": True,
            "running": listening,
            "port": self.port,
        }
        return self._cached
