"""Optional Prometheus node-exporter textfile collector (read-only, zero GPU polling)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import time

from .base import read_text

METRIC_LINE_RE = re.compile(
    r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{([^}]*)\})?\s+([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|[+-]?Inf|NaN)(?:\s+\S+)?$"
)
LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:\\.|[^"\\])*)"')


def parse_prom_text(text: str) -> list[tuple[str, dict[str, str], float]]:
    """Parse Prometheus exposition text into (metric_name, labels, value) tuples.

    Malformed lines and NaN/Inf values are safely ignored.
    """
    samples: list[tuple[str, dict[str, str], float]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = METRIC_LINE_RE.match(line)
        if not match:
            continue
        name, label_str, val_str = match.group(1), match.group(2), match.group(3)
        try:
            value = float(val_str)
        except ValueError:
            continue
        if value != value or value in (float("inf"), float("-inf")):
            continue
        labels: dict[str, str] = {}
        if label_str:
            for lm in LABEL_RE.finditer(label_str):
                k = lm.group(1)
                v = lm.group(2).replace('\\"', '"').replace("\\\\", "\\").replace("\\n", "\n")
                labels[k] = v
        samples.append((name, labels, value))
    return samples


def _read_prom_file(path: Path, now_wall: float, stale_after: float) -> tuple[list[tuple[str, dict[str, str], float]], bool, float | None]:
    if not path.is_file():
        return ([], False, None)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return ([], False, None)
    age = max(0.0, now_wall - mtime)
    samples = parse_prom_text(read_text(path))
    return (samples, age > stale_after, round(age, 1))


def _first_sample(samples: list[tuple[str, dict[str, str], float]], name: str) -> tuple[dict[str, str], float] | None:
    for s_name, labels, value in samples:
        if s_name == name:
            return (labels, value)
    return None


def _active_mode(samples: list[tuple[str, dict[str, str], float]], metric_name: str) -> str | None:
    for s_name, labels, value in samples:
        if s_name == metric_name and value >= 0.5 and "mode" in labels:
            return labels["mode"]
    return None


def _parse_backup_status(name: str, samples: list[tuple[str, dict[str, str], float]], stale: bool) -> dict | None:
    if not samples:
        return None
    # Support common backup textfile conventions gracefully
    success_ts = None
    ok = None
    for s_name, _labels, val in samples:
        low = s_name.lower()
        if "last_success" in low or "last_run_timestamp" in low:
            if val > 0:
                success_ts = val
        elif low.endswith("_success") or low.endswith("_ok"):
            ok = val >= 0.5
        elif low.endswith("_failed") and val >= 0.5:
            ok = False
    return {
        "name": name,
        "ok": ok,
        "last_success_ts": success_ts,
        "stale": stale,
    }


def _parse_ci_status_json(path: str | Path) -> dict | None:
    target = Path(path)
    if not target.is_file():
        return None
    text = read_text(target)
    if not text:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    slots_raw = data.get("slots")
    slots: list[dict] = []
    if isinstance(slots_raw, dict):
        for key in sorted(slots_raw, key=lambda k: int(k) if str(k).isdigit() else 999):
            slots.append({"id": str(key), "pid": slots_raw[key], "active": bool(slots_raw[key])})
    return {
        "mode": str(data.get("mode", "unknown")),
        "slots": slots,
        "slots_registered": len(slots),
        "updated": data.get("updated"),
    }


class PromTextfileCollector:
    """Reads optional node-exporter textfiles without polling hardware."""

    def __init__(
        self,
        textfile_dir: str | Path = "/var/lib/prometheus/node-exporter",
        ci_status_path: str | Path = "/run/merlin-ci-runner/status.json",
        stale_after_seconds: float = 180.0,
    ) -> None:
        self.textfile_dir = Path(textfile_dir)
        self.ci_status_path = Path(ci_status_path)
        self.stale_after_seconds = stale_after_seconds

    def collect(self, now_wall: float | None = None) -> dict:
        wall = time.time() if now_wall is None else now_wall
        result: dict = {
            "available": self.textfile_dir.is_dir(),
            "stale_files": [],
            "gpu": None,
            "driver": None,
            "nvme": None,
            "rapl_energy_j": None,
            "merlin_ai": None,
            "ci_runner": None,
            "backups": [],
            "apt_updates": None,
        }
        if not self.textfile_dir.is_dir():
            ci_only = _parse_ci_status_json(self.ci_status_path)
            if ci_only:
                result["ci_runner"] = ci_only
            return result

        # merlin_host.prom (GPU + merlin-ai + ci-runner)
        host_s, host_stale, host_age = _read_prom_file(
            self.textfile_dir / "merlin_host.prom", wall, self.stale_after_seconds
        )
        if host_s:
            if host_stale:
                result["stale_files"].append("merlin_host.prom")
            gpu_ok = _first_sample(host_s, "nvidia_gpu_query_success")
            if gpu_ok and gpu_ok[1] >= 0.5:
                mem_used = _first_sample(host_s, "nvidia_gpu_memory_used_bytes")
                mem_total = _first_sample(host_s, "nvidia_gpu_memory_total_bytes")
                temp = _first_sample(host_s, "nvidia_gpu_temperature_celsius")
                util = _first_sample(host_s, "nvidia_gpu_utilization_ratio")
                power = _first_sample(host_s, "nvidia_gpu_power_draw_watts")
                limit = _first_sample(host_s, "nvidia_gpu_power_limit_watts")
                mem_util = _first_sample(host_s, "nvidia_gpu_memory_utilization_ratio")
                fan = _first_sample(host_s, "nvidia_gpu_fan_speed_ratio")
                clk_gfx = _first_sample(host_s, "nvidia_gpu_clock_graphics_hz")
                clk_mem = _first_sample(host_s, "nvidia_gpu_clock_memory_hz")
                pstate = _first_sample(host_s, "nvidia_gpu_pstate")
                name = mem_used[0].get("name", "NVIDIA GPU") if mem_used else "NVIDIA GPU"
                used_b = mem_used[1] if mem_used else 0.0
                total_b = mem_total[1] if mem_total else 0.0
                result["gpu"] = {
                    "vendor": "nvidia",
                    "source": "merlin_host.prom",
                    "stale": host_stale,
                    "age_seconds": host_age,
                    "name": name,
                    "memory_used_bytes": int(used_b),
                    "memory_total_bytes": int(total_b),
                    "memory_pct": round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0,
                    "temp_c": round(temp[1], 1) if temp else None,
                    "utilization_pct": round(util[1] * 100.0, 1) if util else None,
                    "power_w": round(power[1], 1) if power else None,
                    "power_limit_w": round(limit[1], 1) if limit else None,
                    "memory_util_pct": round(mem_util[1] * 100.0, 1) if mem_util else None,
                    "fan_pct": round(fan[1] * 100.0, 1) if fan else None,
                    "clock_graphics_mhz": int(clk_gfx[1] / 1_000_000) if clk_gfx else None,
                    "clock_mem_mhz": int(clk_mem[1] / 1_000_000) if clk_mem else None,
                    "pstate": f"P{int(pstate[1])}" if pstate else None,
                    "encoder_fps": None,
                }

            for s_name, labels, val in host_s:
                if s_name == "merlin_cpu_rapl_energy_joules_total" and labels.get("zone", "").startswith("package"):
                    result["rapl_energy_j"] = val
                    break

            ai_up = _first_sample(host_s, "merlin_ai_controller_up")
            ai_mode = _active_mode(host_s, "merlin_ai_mode")
            if ai_up is not None or ai_mode is not None:
                ready = _first_sample(host_s, "merlin_ai_ready")
                busy = _first_sample(host_s, "merlin_ai_busy")
                opening = _first_sample(host_s, "merlin_ai_opening")
                gen = _first_sample(host_s, "merlin_ai_mode_generation")
                result["merlin_ai"] = {
                    "up": bool(ai_up and ai_up[1] >= 0.5),
                    "mode": ai_mode or "unknown",
                    "ready": bool(ready and ready[1] >= 0.5),
                    "busy": bool(busy and busy[1] >= 0.5),
                    "opening": bool(opening and opening[1] >= 0.5),
                    "generation": int(gen[1]) if gen else None,
                    "stale": host_stale,
                }

            ci_mode = _active_mode(host_s, "merlin_ci_runner_mode")
            ci_slots = _first_sample(host_s, "merlin_ci_runner_slots_registered")
            if ci_mode is not None:
                result["ci_runner"] = {
                    "mode": ci_mode,
                    "slots": [],
                    "slots_registered": int(ci_slots[1]) if ci_slots else 0,
                    "stale": host_stale,
                }

        # Enrich CI runner with live /run/merlin-ci-runner/status.json slots
        ci_live = _parse_ci_status_json(self.ci_status_path)
        if ci_live:
            if result["ci_runner"]:
                result["ci_runner"]["mode"] = ci_live["mode"]
                result["ci_runner"]["slots"] = ci_live["slots"]
                result["ci_runner"]["slots_registered"] = ci_live["slots_registered"]
            else:
                result["ci_runner"] = ci_live

        # nvidia_driver.prom
        drv_s, drv_stale, _drv_age = _read_prom_file(
            self.textfile_dir / "nvidia_driver.prom", wall, 1800.0
        )
        if drv_s:
            mismatch = _first_sample(drv_s, "nvidia_driver_module_mismatch")
            result["driver"] = {
                "mismatch": bool(mismatch and mismatch[1] >= 0.5),
                "stale": drv_stale,
            }

        # nvme.prom
        nvme_s, nvme_stale, _nvme_age = _read_prom_file(
            self.textfile_dir / "nvme.prom", wall, 3600.0
        )
        if nvme_s:
            info = _first_sample(nvme_s, "nvme_device_info")
            spare = _first_sample(nvme_s, "nvme_available_spare_ratio")
            crit = _first_sample(nvme_s, "nvme_critical_warning")
            media_err = _first_sample(nvme_s, "nvme_media_errors_total")
            wear = _first_sample(nvme_s, "nvme_percentage_used_ratio")
            du_read = _first_sample(nvme_s, "nvme_data_units_read_total")
            du_write = _first_sample(nvme_s, "nvme_data_units_written_total")
            # NVMe spec: 1 data unit = 1000 * 512 bytes = 512,000 bytes
            result["nvme"] = {
                "model": info[0].get("model", "") if info else "",
                "device": info[0].get("device", "") if info else "",
                "firmware": info[0].get("firmware", "") if info else "",
                "spare_pct": round(spare[1] * 100.0, 1) if spare else None,
                "wear_pct": round(wear[1] * 100.0, 1) if wear else None,
                "critical_warning": int(crit[1]) if crit else 0,
                "media_errors": int(media_err[1]) if media_err else 0,
                "total_read_tb": round((du_read[1] * 512_000.0) / 1e12, 2) if du_read else None,
                "total_written_tb": round((du_write[1] * 512_000.0) / 1e12, 2) if du_write else None,
                "stale": nvme_stale,
            }

        # Backups (daily timers, generous 36h staleness window)
        for label, filename in (
            ("Chat", "merlin_chat_backup.prom"),
            ("Household", "merlin_ai_household_backup.prom"),
            ("Retention", "merlin_ai_backup_retention.prom"),
        ):
            b_samples, b_stale, _b_age = _read_prom_file(
                self.textfile_dir / filename, wall, 36 * 3600.0
            )
            parsed = _parse_backup_status(label, b_samples, b_stale)
            if parsed:
                result["backups"].append(parsed)

        # apt.prom
        apt_s, _apt_stale, _apt_age = _read_prom_file(
            self.textfile_dir / "apt.prom", wall, 6 * 3600.0
        )
        if apt_s:
            pending = 0
            security = 0
            for s_name, labels, val in apt_s:
                if s_name == "apt_upgrades_pending":
                    pending += int(val)
                    if "security" in labels.get("origin", "").lower():
                        security += int(val)
            result["apt_updates"] = {"pending": pending, "security": security}

        return result
