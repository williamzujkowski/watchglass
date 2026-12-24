"""Shared collector primitives: ring buffers, safe deltas, bounded subprocesses."""

from __future__ import annotations

from collections import deque
from pathlib import Path
import subprocess


class RingBuffer:
    """Fixed-capacity numeric history buffer."""

    def __init__(self, maxlen: int = 60) -> None:
        self._buf: deque[float] = deque(maxlen=max(2, maxlen))

    def append(self, value: float) -> None:
        self._buf.append(round(float(value), 3))

    def values(self) -> list[float]:
        return list(self._buf)


def safe_delta(current: float, previous: float | None) -> float:
    """Return non-negative monotonic counter delta; 0.0 on first sample or reset/wrap."""
    if previous is None or current < previous:
        return 0.0
    return current - previous


def read_text(path: str | Path, default: str = "") -> str:
    """Read a UTF-8 text file safely, returning default if unreadable."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return default


def run_bounded(argv: list[str], timeout: float = 2.0) -> str | None:
    """Run a read-only command with a strict timeout; return stdout or None."""
    try:
        proc = subprocess.run(  # noqa: S603
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def find_hwmon_temps(
    hwmon_root: str | Path = "/sys/class/hwmon",
    name_prefixes: tuple[str, ...] = (),
) -> list[tuple[str, float]]:
    """Read Celsius temperatures from sysfs hwmon matching given driver names."""
    root = Path(hwmon_root)
    if not root.is_dir():
        return []
    results: list[tuple[str, float]] = []
    for entry in sorted(root.iterdir()):
        driver = read_text(entry / "name").strip()
        if not driver:
            continue
        if name_prefixes and not any(driver.startswith(p) for p in name_prefixes):
            continue
        for temp_input in sorted(entry.glob("temp*_input")):
            raw = read_text(temp_input).strip()
            if not raw:
                continue
            try:
                celsius = float(raw) / 1000.0
            except ValueError:
                continue
            if -40.0 <= celsius <= 150.0:
                label_path = entry / temp_input.name.replace("_input", "_label")
                label = read_text(label_path).strip() or driver
                results.append((label, round(celsius, 1)))
    return results
