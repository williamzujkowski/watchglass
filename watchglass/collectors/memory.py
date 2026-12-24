"""Memory, swap, and top-process collector (pure procfs, zero subprocesses)."""

from __future__ import annotations

import os
from pathlib import Path
import time

from .base import read_text, safe_delta


def parse_meminfo(text: str) -> dict:
    kv: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.split()
        if not parts:
            continue
        try:
            kv[key.strip()] = int(parts[0]) * 1024
        except ValueError:
            continue

    total = kv.get("MemTotal", 0)
    available = kv.get("MemAvailable", kv.get("MemFree", 0))
    buffers = kv.get("Buffers", 0)
    cached = kv.get("Cached", 0) + kv.get("SReclaimable", 0)
    used = max(0, total - available)
    swap_total = kv.get("SwapTotal", 0)
    swap_free = kv.get("SwapFree", 0)
    swap_used = max(0, swap_total - swap_free)

    return {
        "total_bytes": total,
        "used_bytes": used,
        "available_bytes": available,
        "cached_bytes": buffers + cached,
        "used_pct": round((used / total) * 100.0, 1) if total > 0 else 0.0,
        "cached_pct": round(((buffers + cached) / total) * 100.0, 1) if total > 0 else 0.0,
        "swap_total_bytes": swap_total,
        "swap_used_bytes": swap_used,
        "swap_pct": round((swap_used / swap_total) * 100.0, 1) if swap_total > 0 else 0.0,
    }


def _read_proc_total_ticks(proc_root: Path) -> int:
    text = read_text(proc_root / "stat")
    for line in text.splitlines():
        if line.startswith("cpu "):
            parts = line.split()[1:]
            try:
                return sum(int(x) for x in parts)
            except ValueError:
                return 0
    return 0


class MemoryCollector:
    def __init__(self, proc_root: str | Path = "/proc", top_n: int = 7) -> None:
        self.proc_root = Path(proc_root)
        self.top_n = top_n
        self._page_size = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
        self._prev_cpu_ticks: dict[int, int] = {}
        self._prev_total_ticks: int | None = None
        self._cached_procs: list[dict] = []
        self._last_proc_scan: float = 0.0

    def _scan_processes(self, now_mono: float) -> list[dict]:
        # Scan /proc/[pid] every 3s so 1Hz daemon stays <0.3% CPU
        if self._cached_procs and (now_mono - self._last_proc_scan) < 3.0:
            return self._cached_procs
        self._last_proc_scan = now_mono

        total_ticks = _read_proc_total_ticks(self.proc_root)
        d_total = safe_delta(float(total_ticks), float(self._prev_total_ticks) if self._prev_total_ticks is not None else None)
        num_cpus = max(1, os.cpu_count() or 1)

        current_ticks: dict[int, int] = {}
        entries: list[dict] = []
        try:
            pids = [p for p in self.proc_root.iterdir() if p.name.isdigit()]
        except OSError:
            return self._cached_procs

        for pdir in pids:
            stat_text = read_text(pdir / "stat")
            if not stat_text:
                continue
            rparen = stat_text.rfind(")")
            lparen = stat_text.find("(")
            if lparen < 0 or rparen <= lparen:
                continue
            pid = int(pdir.name)
            comm = stat_text[lparen + 1 : rparen][:24]
            rest = stat_text[rparen + 2 :].split()
            if len(rest) < 22:
                continue
            try:
                utime = int(rest[11])
                stime = int(rest[12])
                rss_pages = int(rest[21])
            except ValueError:
                continue
            ticks = utime + stime
            current_ticks[pid] = ticks
            prev = self._prev_cpu_ticks.get(pid)
            d_proc = safe_delta(float(ticks), float(prev) if prev is not None else None)
            cpu_pct = round((d_proc / d_total) * 100.0 * num_cpus, 1) if d_total > 0 else 0.0
            rss_bytes = max(0, rss_pages * self._page_size)
            entries.append({
                "pid": pid,
                "name": comm,
                "cpu_pct": min(100.0 * num_cpus, cpu_pct),
                "rss_bytes": rss_bytes,
            })

        self._prev_cpu_ticks = current_ticks
        self._prev_total_ticks = total_ticks
        entries.sort(key=lambda e: (e["cpu_pct"], e["rss_bytes"]), reverse=True)
        self._cached_procs = entries[: self.top_n]
        return self._cached_procs

    def collect(self, now_mono: float | None = None) -> tuple[dict, list[dict]]:
        mem = parse_meminfo(read_text(self.proc_root / "meminfo"))
        mono = time.monotonic() if now_mono is None else now_mono
        procs = self._scan_processes(mono)
        return mem, procs
