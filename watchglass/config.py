"""Configuration loading and validation for watchglass."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tomllib

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "watchglass" / "config.toml"
VALID_THEMES = ("obsidian", "terafox", "paper")


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 8787
    allow_lan: bool = False
    interval_seconds: float = 1.0
    history_length: int = 60
    theme: str = "obsidian"
    fullscreen: bool = True
    pixel_shift: bool = True
    timezone: str = "America/New_York"
    prom_textfile_dir: str = "/var/lib/prometheus/node-exporter"
    ci_status_path: str = "/run/merlin-ci-runner/status.json"
    enable_nvidia_smi_fallback: bool = True
    enable_sunshine_probe: bool = True
    stale_after_seconds: float = 180.0
    mount_paths: tuple[str, ...] = field(default_factory=tuple)


def load_config(path: str | Path | None = None) -> Config:
    """Load configuration from TOML file, falling back to defaults when absent."""
    target = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
    if not target.is_file():
        return Config()

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Configuration file must contain a TOML table")

    theme = str(data.get("theme", "obsidian"))
    if theme not in VALID_THEMES:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of {VALID_THEMES}")

    interval = float(data.get("interval_seconds", 1.0))
    if not (0.2 <= interval <= 60.0):
        raise ValueError("interval_seconds must be between 0.2 and 60.0")

    history_length = int(data.get("history_length", 60))
    if not (10 <= history_length <= 600):
        raise ValueError("history_length must be between 10 and 600")

    port = int(data.get("port", 8787))
    if not (0 <= port <= 65535):
        raise ValueError("port must be between 0 and 65535")

    stale_after = float(data.get("stale_after_seconds", 180.0))
    if stale_after < 5.0:
        raise ValueError("stale_after_seconds must be >= 5.0")

    mounts_raw = data.get("mount_paths", ())
    if not isinstance(mounts_raw, (list, tuple)):
        raise ValueError("mount_paths must be a list of strings")

    return Config(
        host=str(data.get("host", "127.0.0.1")),
        port=port,
        allow_lan=bool(data.get("allow_lan", False)),
        interval_seconds=interval,
        history_length=history_length,
        theme=theme,
        fullscreen=bool(data.get("fullscreen", True)),
        pixel_shift=bool(data.get("pixel_shift", True)),
        timezone=str(data.get("timezone", "America/New_York")),
        prom_textfile_dir=str(data.get("prom_textfile_dir", "/var/lib/prometheus/node-exporter")),
        ci_status_path=str(data.get("ci_status_path", "/run/merlin-ci-runner/status.json")),
        enable_nvidia_smi_fallback=bool(data.get("enable_nvidia_smi_fallback", True)),
        enable_sunshine_probe=bool(data.get("enable_sunshine_probe", True)),
        stale_after_seconds=stale_after,
        mount_paths=tuple(str(m) for m in mounts_raw),
    )
