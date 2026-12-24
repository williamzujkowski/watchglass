"""CPU utilization (total + per-core), frequency, thermal, and power collector."""

from __future__ import annotations

from pathlib import Path
import time

from .base import RingBuffer, find_hwmon_temps, read_text, safe_delta


def parse_proc_stat(text: str) -> tuple[tuple[int, int] | None, dict[int, tuple[int, int]]]:
    """Parse /proc/stat returning (total_busy, total_all) and per-core map."""
    total: tuple[int, int] | None = None
    cores: dict[int, tuple[int, int]] = {}
    for line in text.splitlines():
        if not line.startswith("cpu"):
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        label = parts[0]
        try:
            nums = [int(x) for x in parts[1:]]
        except ValueError:
            continue
        idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
        all_ticks = sum(nums)
        busy = max(0, all_ticks - idle)
        if label == "cpu":
            total = (busy, all_ticks)
        else:
            suffix = label[3:]
            if suffix.isdigit():
                cores[int(suffix)] = (busy, all_ticks)
    return total, cores


def _pct(curr: tuple[int, int], prev: tuple[int, int] | None) -> float:
    if prev is None:
        return 0.0
    d_all = safe_delta(float(curr[1]), float(prev[1]))
    d_busy = safe_delta(float(curr[0]), float(prev[0]))
    if d_all <= 0.0:
        return 0.0
    return round(min(100.0, max(0.0, (d_busy / d_all) * 100.0)), 1)


def _read_int(path: Path) -> int | None:
    raw = read_text(path).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


class CpuCollector:
    def __init__(
        self,
        history_length: int = 60,
        proc_root: str | Path = "/proc",
        sys_root: str | Path = "/sys",
    ) -> None:
        self.proc_root = Path(proc_root)
        self.sys_root = Path(sys_root)
        self._prev_total: tuple[int, int] | None = None
        self._prev_cores: dict[int, tuple[int, int]] = {}
        self._prev_rapl: tuple[int, float] | None = None
        self._history = RingBuffer(history_length)
        self._temp_history = RingBuffer(history_length)
        self._power_history = RingBuffer(history_length)

    def _read_freq_ghz(self) -> float | None:
        freqs: list[float] = []
        cpu_dir = self.sys_root / "devices" / "system" / "cpu"
        if not cpu_dir.is_dir():
            return None
        for path in cpu_dir.glob("cpu[0-9]*/cpufreq/scaling_cur_freq"):
            raw = read_text(path).strip()
            if not raw:
                continue
            try:
                freqs.append(float(raw) / 1_000_000.0)
            except ValueError:
                continue
        if not freqs:
            return None
        return round(sum(freqs) / len(freqs), 2)

    def _read_temp_c(self) -> float | None:
        temps = find_hwmon_temps(
            self.sys_root / "class" / "hwmon",
            name_prefixes=("coretemp", "k10temp", "zenpower", "cpu_thermal"),
        )
        if not temps:
            return None
        for label, val in temps:
            if "Package" in label or "Tctl" in label or "Tdie" in label:
                return val
        return max(val for _, val in temps)

    def _read_power_w(self, mono: float) -> float | None:
        # 1. Intel/AMD RAPL energy counter (when readable by current user)
        rapl_dir = self.sys_root / "class" / "powercap" / "intel-rapl:0"
        energy = _read_int(rapl_dir / "energy_uj")
        if energy is not None:
            max_energy = _read_int(rapl_dir / "max_energy_range_uj") or 0
            watts: float | None = None
            if self._prev_rapl is not None:
                prev_e, prev_t = self._prev_rapl
                dt_s = mono - prev_t
                if dt_s >= 0.1:
                    delta_uj = energy - prev_e
                    if delta_uj < 0 and max_energy > 0:
                        delta_uj += max_energy
                    if delta_uj >= 0:
                        w = (delta_uj / 1_000_000.0) / dt_s
                        if 0.0 <= w <= 1000.0:
                            watts = round(w, 1)
            self._prev_rapl = (energy, mono)
            return watts

        # 2. CPU hwmon power sensors (if exposed)
        hwmon_root = self.sys_root / "class" / "hwmon"
        if hwmon_root.is_dir():
            for hdir in sorted(hwmon_root.glob("hwmon*")):
                name = read_text(hdir / "name").strip()
                if not name.startswith(("coretemp", "k10temp", "zenpower", "cpu_thermal")):
                    continue
                for fname in ("power1_average", "power1_input"):
                    uw = _read_int(hdir / fname)
                    if uw is not None and uw >= 0:
                        return round(uw / 1_000_000.0, 1)
        return None

    def record_external_power(self, watts: float | None) -> None:
        if watts is not None:
            self._power_history.append(watts)

    def collect(self, now_mono: float | None = None) -> dict:
        mono = time.monotonic() if now_mono is None else now_mono
        total, cores = parse_proc_stat(read_text(self.proc_root / "stat"))
        total_pct = _pct(total, self._prev_total) if total is not None else 0.0
        core_pcts = [
            _pct(cores[idx], self._prev_cores.get(idx))
            for idx in sorted(cores)
        ]
        if self._prev_total is not None:
            self._history.append(total_pct)
        self._prev_total = total
        self._prev_cores = cores

        temp_c = self._read_temp_c()
        if temp_c is not None:
            self._temp_history.append(temp_c)

        power_w = self._read_power_w(mono)
        if power_w is not None:
            self._power_history.append(power_w)

        return {
            "total_pct": total_pct,
            "core_count": len(cores),
            "cores_pct": core_pcts,
            "freq_ghz": self._read_freq_ghz(),
            "temp_c": temp_c,
            "power_w": power_w,
            "history": self._history.values(),
            "temp_history": self._temp_history.values(),
            "power_history": self._power_history.values(),
        }
