"""Configuration loading and validation for watchglass."""

from __future__ import annotations

from dataclasses import dataclass, field
import ipaddress
from pathlib import Path
import tomllib
from urllib.parse import urlparse

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "watchglass" / "config.toml"
DEFAULT_THEME = "remarque-dark"
VALID_THEMES = (
    "remarque-dark",
    "catppuccin-mocha",
    "wong-colorblind-safe-dark",
    "remarque-light",
)
VALID_DENSITIES = ("distance", "compact")
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _validate_loopback_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"ollama_url must use http or https scheme: {url!r}")
    host = parsed.hostname or ""
    if host not in LOOPBACK_HOSTS:
        try:
            addr = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError(f"ollama_url must point to a loopback address: {url!r}") from exc
        if not addr.is_loopback:
            raise ValueError(f"ollama_url must point to a loopback address: {url!r}")
    return url.rstrip("/")


def _parse_nvme_baseline(raw: object) -> dict[str, int]:
    if raw is None:
        return {}
    if isinstance(raw, bool):
        raise ValueError("nvme_media_errors_baseline must be an integer or table of device = integer")
    if isinstance(raw, int):
        if raw < 0:
            raise ValueError("nvme_media_errors_baseline values must be >= 0")
        return {"*": raw}
    if isinstance(raw, dict):
        out: dict[str, int] = {}
        for k, v in raw.items():
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError(f"nvme_media_errors_baseline[{k!r}] must be a non-negative integer")
            out[str(k)] = v
        return out
    raise ValueError("nvme_media_errors_baseline must be an integer or table of device = integer")


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 8787
    allow_lan: bool = False
    interval_seconds: float = 1.0
    history_length: int = 60
    theme: str = DEFAULT_THEME
    density: str = "distance"
    fullscreen: bool = True
    pixel_shift: bool = True
    timezone: str = "America/New_York"
    prom_textfile_dir: str = "/var/lib/prometheus/node-exporter"
    ci_status_path: str = "/run/merlin-ci-runner/status.json"
    inference_telemetry_path: str = "/run/merlin-ai-gateway/telemetry.json"
    ollama_url: str = "http://127.0.0.1:11434"
    gpu_poll_seconds: float = 2.0
    enable_nvidia_smi_fallback: bool = True
    enable_sunshine_probe: bool = True
    stale_after_seconds: float = 180.0
    nvme_media_errors_baseline: dict[str, int] = field(default_factory=dict)
    mount_paths: tuple[str, ...] = field(default_factory=tuple)


def load_config(path: str | Path | None = None) -> Config:
    """Load configuration from TOML file, falling back to defaults when absent."""
    target = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
    if not target.is_file():
        return Config()

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Configuration file must contain a TOML table")

    theme = str(data.get("theme", DEFAULT_THEME))
    if theme not in VALID_THEMES:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of {VALID_THEMES}")

    density = str(data.get("density", "distance"))
    if density not in VALID_DENSITIES:
        raise ValueError(f"Unsupported density {density!r}; expected one of {VALID_DENSITIES}")

    interval = float(data.get("interval_seconds", 1.0))
    if not (0.2 <= interval <= 60.0):
        raise ValueError("interval_seconds must be between 0.2 and 60.0")

    gpu_poll = float(data.get("gpu_poll_seconds", 2.0))
    if not (0.5 <= gpu_poll <= 60.0):
        raise ValueError("gpu_poll_seconds must be between 0.5 and 60.0")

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

    ollama_url = _validate_loopback_url(str(data.get("ollama_url", "http://127.0.0.1:11434")))
    nvme_baseline = _parse_nvme_baseline(data.get("nvme_media_errors_baseline"))

    return Config(
        host=str(data.get("host", "127.0.0.1")),
        port=port,
        allow_lan=bool(data.get("allow_lan", False)),
        interval_seconds=interval,
        history_length=history_length,
        theme=theme,
        density=density,
        fullscreen=bool(data.get("fullscreen", True)),
        pixel_shift=bool(data.get("pixel_shift", True)),
        timezone=str(data.get("timezone", "America/New_York")),
        prom_textfile_dir=str(data.get("prom_textfile_dir", "/var/lib/prometheus/node-exporter")),
        ci_status_path=str(data.get("ci_status_path", "/run/merlin-ci-runner/status.json")),
        inference_telemetry_path=str(data.get("inference_telemetry_path", "/run/merlin-ai-gateway/telemetry.json")),
        ollama_url=ollama_url,
        gpu_poll_seconds=gpu_poll,
        enable_nvidia_smi_fallback=bool(data.get("enable_nvidia_smi_fallback", True)),
        enable_sunshine_probe=bool(data.get("enable_sunshine_probe", True)),
        stale_after_seconds=stale_after,
        nvme_media_errors_baseline=nvme_baseline,
        mount_paths=tuple(str(m) for m in mounts_raw),
    )
