# watchglass

An editorial, always-on Linux desktop system telemetry instrument — built as a calm, legible alternative to Conky using Python 3 stdlib, native GTK4/WebKitGTK 6.0 (with GTK3/WebKit2GTK 4.1 fallback), and perceptual OKLCH design tokens.

## Features

- **Zero runtime Python dependencies:** Pure Python 3.12+ standard library daemon pushing 1 Hz Server-Sent Events (SSE) over loopback (`127.0.0.1:8787` default).
- **Zero extra GPU VRAM:** Native GTK4/WebKitGTK 6.0 shell (with GTK3/WebKit2GTK 4.1 fallback) runs with `HardwareAccelerationPolicy.NEVER`, keeping GPU memory free for AI inference and gaming.
- **Zero CDN / offline-first:** All HTML, CSS, SVG, and JS ship locally with strict `Content-Security-Policy` headers and zero `innerHTML` usage on dynamic telemetry.
- **Four WCAG-verified OKLCH themes** from [`oklch-terminal-themes`](https://github.com/williamzujkowski/oklch-terminal-themes) (`v0.10.0`, `203edb0a`, MIT): `remarque-dark` (warm charcoal default), `catppuccin-mocha`, `wong-colorblind-safe-dark` (Bang Wong `cvd-safe`), and `remarque-light` (archival light), cycled with `T` or `?theme=...`. Automated CI verifies WCAG AAA (`>= 7.0:1`) for primary text across all surfaces and WCAG AA (`>= 4.5:1`) for muted/semantic tokens and composited pills, with non-color labels/units preserved.
- **Generic Linux core + optional plugins:**
  - Core: uptime, OS/kernel, load avg, CPU total & per-core utilization + temp + 60 s sparkline, RAM/swap + top 5 processes, real mounted storage + disk I/O MB/s & IOPS, active network interfaces/IPs + RX/TX Mbps & session totals, failed systemd units.
  - Optional: Prometheus node-exporter textfiles (`merlin_host.prom`, `nvme.prom`, `nvidia_driver.prom`, `apt.prom`, backup `.prom` files), throttled `nvidia-smi` fallback (only when textfile GPU data is absent/stale), CI runner status JSON, and Sunshine availability probe.
- **10+ ft Distance-First UI (`D` toggle) & responsive laptop scaling:** Default `distance` mode uses `72px` hero CPU/GPU numerals, `76px` live inference `tok/s` surge, `40px` thermal/wattage readouts (calm neutral ink below `60°C`), `22px` Top 5 Processes with bottom proportional load bars, flat baseline-grounded sparklines with inline `peak` Y-axis labels, and responsive `1440x900` / `1280x800` breakpoints with `:focus-visible` and ARIA progressbar semantics.
- **Portable dynamic auto-discovery:** Zero host hardcoding — auto-detects hostname/OS/kernel/CPU/RAPL-or-hwmon power, multi-vendor GPU (live NVIDIA `nvidia-smi` + AMD DRM `amdgpu` sysfs + graceful no-GPU layout), laptop battery, loopback Ollama `/api/ps` + optional gateway `telemetry.json` for live `tok/s`, and renders only services present on the host.
- **Verified NVMe baseline filtering:** Optional per-device `nvme_media_errors_baseline` suppresses known-healthy historical monotonic counters while alerting on any new media error (`count > baseline`), `critical_warning > 0`, low spare, high wear, or high temp.

## Quick start

```bash
# Print one JSON snapshot and exit
python3 -m watchglass snapshot

# Run daemon + native GTK4/WebKitGTK 6.0 viewer together
python3 -m watchglass run --windowed

# Run loopback SSE daemon only (view at http://127.0.0.1:8787)
python3 -m watchglass daemon

# Preview with a deterministic fixture JSON
python3 -m watchglass daemon --fixture path/to/fixture.json --port 8799
```

## Keyboard shortcuts

| Key | Action |
|---|---|
| `T` | Cycle theme (`remarque-dark` → `catppuccin-mocha` → `wong-colorblind-safe-dark` → `remarque-light`) |
| `D` | Toggle `distance` (10+ ft default) / `compact` density |
| `P` | Pause / resume live SSE stream |
| `R` | Refresh snapshot immediately |
| `F11` | Toggle fullscreen (native viewer) |
| `Q` / `Ctrl+Q` | Quit (native viewer) |

## Configuration

Optional TOML configuration file (default `~/.config/watchglass/config.toml` or `--config <path>`):

```toml
host = "127.0.0.1"
port = 8787
interval_seconds = 1.0
history_length = 60
theme = "remarque-dark"
fullscreen = true
pixel_shift = true
timezone = "America/New_York"
prom_textfile_dir = "/var/lib/prometheus/node-exporter"
ci_status_path = "/run/merlin-ci-runner/status.json"
enable_nvidia_smi_fallback = true
stale_after_seconds = 180
```

Binding to a non-loopback address is refused unless `--allow-lan` is explicitly passed.

## Documentation & Agent Instructions

- Visual tokens, typography scale, WCAG contrast contract, and layout rules: [`DESIGN.md`](DESIGN.md)
- AI agent instructions & hard invariants (`CLAUDE.md` symlinks here): [`AGENTS.md`](AGENTS.md)
- Symptom/fix playbook: [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md)

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall watchglass tests
```

## License

MIT © 2026 William Zujkowski
