# watchglass — Troubleshooting

Symptom-to-fix guide for operators and AI agents running `watchglass`.

| Symptom | Likely root cause | Diagnostic command | Fix |
|---|---|---|---|
| `nvidia-smi` shows WebKit or Python using ~50 MiB VRAM | GTK4/WebKitGTK fell back to Vulkan/EGL/DMABUF renderer instead of Cairo | `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv` and `systemctl --user show watchglass-viewer.service -p Environment` | Ensure `GSK_RENDERER=cairo` and `WEBKIT_DISABLE_DMABUF_RENDERER=1` are set in both `watchglass/viewer.py` and the systemd user unit, then restart `watchglass-viewer.service`. |
| Blank window or `watchglass daemon not reachable` | Daemon stopped, crashed, or bound to a different port | `systemctl --user is-active watchglass-daemon.service` and `curl -fsS http://127.0.0.1:8787/api/health` | Check `journalctl --user -u watchglass-daemon.service -n 50 --no-pager`. Verify `host` / `port` in `~/.config/watchglass/config.toml`. |
| Viewer falls back to `gtk3-webkit2-4.1` or fails to launch | Missing GTK4/WebKitGTK 6.0 GI typelibs or missing graphical session env | `journalctl --user -u watchglass-viewer.service -n 20 --no-pager` | Install `gir1.2-webkit-6.0`, `gir1.2-gtk-4.0`, and `python3-gi`. Confirm `DISPLAY` / `WAYLAND_DISPLAY` and `graphical-session.target` are active. |
| Stale theme name after upgrade (e.g. `obsidian`, `terafox`, `paper`) | Removed legacy theme still in browser `localStorage` or `config.toml` | `grep '^theme' ~/.config/watchglass/config.toml` | Browser `localStorage` falls back to `remarque-dark` automatically (or press `T`). Replace removed names in `config.toml` with a theme in `VALID_THEMES` (`remarque-dark`, `catppuccin-mocha`, `wong-colorblind-safe-dark`, `remarque-light`). |
| Missing `AI Inference` card or `tok/s` stays `–` | No loopback Ollama running or missing/unreadable gateway `telemetry.json` | `curl -fsS http://127.0.0.1:11434/api/ps` and `ls -l /run/merlin-ai-gateway/telemetry.json` | Confirm `ollama_url` is loopback, gateway writes numeric-only `0644` `telemetry.json`, and the file is fresher than `stale_after_seconds`. |
| `CPU PWR` (`RAPL`) missing right after restart or on a VM/laptop | RAPL delta requires 2 consecutive polls; some hosts lack readable RAPL/hwmon power counters | `ls -l /sys/class/powercap/intel-rapl*` | Wait 2–3 polling intervals after restart. On hosts without readable power counters, the box hides cleanly by design. |
| NVMe `ERRORS` badge alerts on a healthy drive with old historical counter | Unbaselined monotonic `media_errors` counter from an earlier event | `sudo nvme smart-log /dev/nvme0` and `sudo nvme device-self-test /dev/nvme0 -s 1` | Only add `nvme_media_errors_baseline = { nvme0n1 = <count> }` after verifying `critical_warning == 0`, healthy spare/wear, and short self-test `Operation Result: 0`. Any new error above baseline still alerts. |
| `test_no_dangerous_dom_sinks_or_external_urls` fails after an edit | Added an `http://`/`https://` URL or forbidden sink substring in `watchglass/web/`, even in a comment | `python3 -m unittest tests.test_security_and_ui -v` | Remove URL schemes and literal sink names (`innerHTML`, `outerHTML`, `document.write`, `eval(`, `new Function`) from all files under `watchglass/web/`. |
| `Services & Health` or I/O caption clips on `1280x800` / `1440x900` | Responsive CSS breakpoint regression or long caption text | Run `npx -y impeccable detect http://127.0.0.1:<port>/?static=1 --viewport 1280x800` | Restore/adjust the `@media (max-width: 1600px)` / `@media (max-width: 1360px)` rules in `watchglass/web/style.css` and inspect rendered screenshots in both `distance` and `compact` modes. |

## Quick live verification

```bash
curl -fsS http://127.0.0.1:8787/api/health
systemctl --user status watchglass-daemon.service watchglass-viewer.service --no-pager
python3 -m watchglass snapshot --pretty | head -n 40
```

For full Ansible deployment and rollback procedures (including the `homelab-iac` `watchglass` role), see `docs/components/watchglass.md` and `skills/update-watchglass/SKILL.md` in `williamzujkowski/homelab-iac`.
