"""Host identity, OS, kernel, uptime, load average, and local clock collector."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
import socket
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .base import read_text


def parse_os_release(text: str) -> str:
    pretty = ""
    name = ""
    version = ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip().strip('"').strip("'")
        if key == "PRETTY_NAME":
            pretty = val
        elif key == "NAME":
            name = val
        elif key == "VERSION_ID":
            version = val
    return pretty or f"{name} {version}".strip() or "Linux"


def parse_cpu_model(text: str) -> str:
    for line in text.splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            if key.strip() in {"model name", "Model", "Hardware"}:
                return " ".join(val.split())
    return ""


def parse_uptime(text: str) -> float:
    parts = text.split()
    if not parts:
        return 0.0
    try:
        return max(0.0, float(parts[0]))
    except ValueError:
        return 0.0


def parse_loadavg(text: str) -> tuple[float, float, float]:
    parts = text.split()
    if len(parts) < 3:
        return (0.0, 0.0, 0.0)
    try:
        return (float(parts[0]), float(parts[1]), float(parts[2]))
    except ValueError:
        return (0.0, 0.0, 0.0)


def format_uptime(seconds: float) -> str:
    total = int(max(0.0, seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days > 0:
        return f"{days}d {hours:02d}h {minutes:02d}m"
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def read_battery(sys_root: str | Path = "/sys") -> dict | None:
    """Auto-detect laptop battery telemetry if present."""
    ps_dir = Path(sys_root) / "class" / "power_supply"
    if not ps_dir.is_dir():
        return None
    for bat in sorted(ps_dir.glob("BAT*")):
        cap_raw = read_text(bat / "capacity").strip()
        if not cap_raw:
            continue
        try:
            capacity = int(cap_raw)
        except ValueError:
            continue
        status = read_text(bat / "status").strip() or "Unknown"
        power_w = None
        pw_raw = read_text(bat / "power_now").strip()
        if pw_raw:
            try:
                power_w = round(abs(int(pw_raw)) / 1_000_000.0, 1)
            except ValueError:
                pass
        return {"name": bat.name, "capacity_pct": capacity, "status": status, "power_w": power_w}
    return None


class SystemCollector:
    def __init__(
        self,
        timezone: str = "America/New_York",
        proc_root: str | Path = "/proc",
        sys_root: str | Path = "/sys",
    ) -> None:
        self.proc_root = Path(proc_root)
        self.sys_root = Path(sys_root)
        self.timezone_name = timezone
        try:
            self._tz = ZoneInfo(timezone)
        except ZoneInfoNotFoundError:
            self._tz = dt.timezone.utc
            self.timezone_name = "UTC"
        self._hostname = socket.gethostname()
        self._os = parse_os_release(read_text("/etc/os-release"))
        self._kernel = os.uname().release
        self._cpu_model = parse_cpu_model(read_text(self.proc_root / "cpuinfo"))

    def collect(self, now: dt.datetime | None = None) -> dict:
        uptime_s = parse_uptime(read_text(self.proc_root / "uptime"))
        l1, l5, l15 = parse_loadavg(read_text(self.proc_root / "loadavg"))
        current = now or dt.datetime.now(dt.timezone.utc)
        local_dt = current.astimezone(self._tz)
        return {
            "hostname": self._hostname,
            "os": self._os,
            "kernel": self._kernel,
            "cpu_model": self._cpu_model,
            "uptime_seconds": round(uptime_s, 1),
            "uptime_display": format_uptime(uptime_s),
            "load": [round(l1, 2), round(l5, 2), round(l15, 2)],
            "local_time": local_dt.strftime("%H:%M:%S"),
            "local_date": local_dt.strftime("%a %b %d, %Y"),
            "timezone": local_dt.tzname() or self.timezone_name,
            "battery": read_battery(self.sys_root),
        }
