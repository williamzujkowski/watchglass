# watchglass — AI agent instructions

Canonical guidance for AI coding agents working in `williamzujkowski/watchglass`. `CLAUDE.md` is a symlink to this file. Keep this file under **6 KiB**; put symptom/fix details in [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) and visual tokens/contracts in [`DESIGN.md`](DESIGN.md).

## Architecture

- **Daemon (`watchglass/server.py`, `watchglass/collectors/`):** Pure Python 3.12+ stdlib HTTP/SSE server (`127.0.0.1:8787` default), 1 Hz push, dynamic Linux auto-discovery (CPU/RAPL power, memory, mounts, I/O, network, NVIDIA `nvidia-smi` / AMD DRM `amdgpu`, battery, loopback Ollama `/api/ps`, optional gateway `telemetry.json`, node-exporter textfiles, CI runner JSON, Sunshine probe, failed systemd units).
- **Config & CLI (`watchglass/config.py`, `watchglass/cli.py`):** TOML config loader, validation, single source of truth for `DEFAULT_THEME`, `VALID_THEMES`, `VALID_DENSITIES`.
- **Viewer (`watchglass/viewer.py`):** Native frameless GTK4 / WebKitGTK 6.0 shell (with GTK3 / WebKit2GTK 4.1 fallback) and `GLibUnix.signal_add` cleanup.
- **Frontend (`watchglass/web/{index.html,tokens.css,style.css,app.js}`):** Zero-build, zero-CDN static assets. No bundler, no npm runtime deps.

## Hard invariants (never break)

- **Zero runtime Python dependencies:** Keep `dependencies = []` and PEP 639 metadata (`setuptools>=77`, `license = "MIT"`, `license-files = ["LICENSE"]`, `requires-python = ">=3.12"`) in `pyproject.toml`.
- **Zero discrete GPU VRAM overhead:** `watchglass/viewer.py` MUST set `GSK_RENDERER=cairo` and `WEBKIT_DISABLE_DMABUF_RENDERER=1` before GTK imports, plus `WebKit.HardwareAccelerationPolicy.NEVER` and `set_enable_webgl(False)`. Removing Cairo/DMABUF leaks ~50 MiB VRAM on NVIDIA GPUs (e.g., Merlin RTX 3090).
- **Loopback-only security posture:** Refuse non-loopback bind hosts without explicit `--allow-lan`. `ollama_url` must resolve to loopback. Never put secrets, tokens, or prompts in telemetry payloads or logs.
- **Strict CSP & zero-CDN:** `tests/test_security_and_ui.py` scans every file in `watchglass/web/` (including comments):
  - No `http://` or `https://` URLs anywhere in `watchglass/web/` except `http://www.w3.org/2000/svg` in `app.js`.
  - No forbidden DOM sink substrings (`innerHTML`, `outerHTML`, `document.write`, `eval(`, `new Function`) **even inside comments**.
  - No inline `<style>`, `style="..."`, or inline `<script>` in `index.html`.

## Theme provenance & WCAG contract

Four verbatim palettes from `williamzujkowski/oklch-terminal-themes@v0.10.0` (`203edb0a`, MIT):

- `remarque-dark` (default, button `REMARQUE DARK`)
- `catppuccin-mocha` (`CATPPUCCIN`)
- `wong-colorblind-safe-dark` (`WONG CVD`, `cvd-safe`)
- `remarque-light` (`REMARQUE LIGHT`)

Keep theme IDs synchronized across:

1. `watchglass/config.py` (`DEFAULT_THEME`, `VALID_THEMES`; imported by `viewer.py`)
2. `watchglass/web/tokens.css` (`[data-theme="..."]` blocks, no URL schemes in comments)
3. `watchglass/web/app.js` (`DEFAULT_THEME`, `THEMES`, `THEME_LABELS`)
4. `watchglass/web/index.html` (`data-theme` and default `#theme-btn` label)
5. Downstream `homelab-iac` `ansible/roles/watchglass/{defaults,tasks}/main.yml` and tests

`test_all_themes_meet_wcag_contrast_contract` converts OKLCH to linear sRGB and enforces **WCAG AAA (`>= 7.0:1`)** for `--ink` on all 4 surfaces and **WCAG AA (`>= 4.5:1`)** for muted/subtle text, semantic accents, and sRGB-composited pill fills. Describe this accurately — never claim "whole-page WCAG AAA", and preserve non-color cues (text labels, units, dashed lines).

## Verification workflow

```bash
python3 -m compileall -q watchglass tests
python3 -W error::DeprecationWarning -W error::PendingDeprecationWarning -m unittest discover -s tests -v
```

For UI/CSS changes, run `pbakaus/impeccable` against a live fixture daemon across `1920x1080`, `1440x900`, and `1280x800` in both `distance` and `compact` densities (expect 0 anti-patterns / 0 advisories), run `impeccable measure align` (`1920x1080`: 0 findings), check `--element ".mast-btns"` focus/contrast, and visually inspect rendered screenshots before releasing.

## Release & downstream pinning checklist

1. Bump version in `watchglass/__init__.py`, `pyproject.toml`, `.github/workflows/ci.yml`, `watchglass/web/{index.html,app.js,style.css}`, `tests/test_server.py`, and `DESIGN.md`.
2. Push `main` and confirm GitHub Actions CI is green on Python 3.12, 3.13, and 3.14.
3. Create annotated tag `vX.Y.Z`, push it, and create GitHub Release `vX.Y.Z`.
4. Download `archive/refs/tags/vX.Y.Z.tar.gz` and compute its 64-hex `sha256sum`.
5. Pin version and SHA-256 in `homelab-iac` (`ansible/roles/watchglass/defaults/main.yml`) via PR, dry-run with `--check --diff`, apply, confirm idempotency (`changed=0`), and verify `0 MiB` viewer GPU VRAM.

## References

- Design contract: [`DESIGN.md`](DESIGN.md)
- User & config guide: [`README.md`](README.md)
- Symptom/fix playbook: [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md)
