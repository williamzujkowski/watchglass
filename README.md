# watchglass

An editorial, always-on Linux desktop system telemetry instrument — built as a calm, legible alternative to Conky using Python 3 stdlib, native GTK4/WebKitGTK 6.0 (with GTK3/WebKit2GTK 4.1 fallback), and perceptual OKLCH design tokens.

## Features

- **Zero runtime Python dependencies:** Pure Python 3.12+ standard library daemon pushing 1 Hz Server-Sent Events (SSE) over loopback (`127.0.0.1:8787` default).
- **Zero extra GPU VRAM:** Native GTK4/WebKitGTK 6.0 shell (with GTK3/WebKit2GTK 4.1 fallback) runs with `HardwareAccelerationPolicy.NEVER`, keeping GPU memory free for AI inference and gaming.
- **Zero CDN / offline-first:** All HTML, CSS, SVG, and JS ship locally with strict `Content-Security-Policy` headers and zero `innerHTML` usage on dynamic telemetry.
- **Three perceptual OKLCH themes:** `obsidian` (Remarque dark default), `terafox` (deep teal-slate), and `paper` (archival light), cycled with `T` or `?theme=...`.
- **Generic Linux core + optional plugins:**
  - Core: uptime, OS/kernel, load avg, CPU total & per-core utilization + temp + 60 s sparkline, RAM/swap + top 5 processes, real mounted storage + disk I/O MB/s & IOPS, active network interfaces/IPs + RX/TX Mbps & session totals, failed systemd units.
  - Optional: Prometheus node-exporter textfiles (`merlin_host.prom`, `nvme.prom`, `nvidia_driver.prom`, `apt.prom`, backup `.prom` files), throttled `nvidia-smi` fallback (only when textfile GPU data is absent/stale), CI runner status JSON, and Sunshine availability probe.
- **Always-on ergonomics:** High distance legibility at `1920x1080` (6–10 ft), gentle optional burn-in pixel shift (`±3 px` drift), explicit stale/disconnected state banners, and semantic amber/vermilion alert strip for failed units or driver mismatch.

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
| `T` | Cycle theme (`obsidian` → `terafox` → `paper`) |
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
theme = "obsidian"
fullscreen = true
pixel_shift = true
timezone = "America/New_York"
prom_textfile_dir = "/var/lib/prometheus/node-exporter"
ci_status_path = "/run/merlin-ci-runner/status.json"
enable_nvidia_smi_fallback = true
stale_after_seconds = 180
```

Binding to a non-loopback address is refused unless `--allow-lan` is explicitly passed.

## Design contract

Visual tokens, typography scale, layout grid, and component contracts live in [`DESIGN.md`](DESIGN.md).

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall watchglass tests
```

## License

MIT © 2026 William Zujkowski
