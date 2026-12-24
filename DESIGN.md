# watchglass — Design System Contract (`DESIGN.md`)

> OpenDesign-style design contract governing tokens, typography, spacing, layout, contrast, and component states for **watchglass v0.3.0** (`nexus-agents` Vote 5 `vote-1798126960919-8h8v58u`, 6–1).

## 1. Identity & Principles

**Archetype:** Distance-First Dark-Cockpit Broadsheet (10–12 ft viewing distance on `1920x1080` displays).

1. **Reading comfort over ornamentation:** Designed for an always-on `1920x1080` monitor viewed from 6–10 feet away. Calm, low-chroma surfaces; zero neon glows, zero spinning rings, zero gratuitous gradients.
2. **Typography is the primary hierarchy:** Large tabular numerals anchor each band; uppercase tracked micro-labels sit quietly beside them; `1px` hairline rules separate regions without heavy boxes or drop shadows.
3. **Honest telemetry:** Missing, stale, or failed sources are visibly marked with calm semantic color (`amber` / `vermilion`) and plain text — never replaced with silent zeros or fake curves.
4. **Offline & deterministic:** Zero external CDNs, zero font fetches, zero inline scripts. Uses crisp installed system sans & monospace stacks (`Ubuntu`, `Noto Sans`, `DejaVu Sans Mono`, `Liberation Mono`).
5. **Burn-in awareness:** Dark baseline uses low-chroma charcoal (not pure `#000` high-contrast white), subtle hairline rules, and an optional `±3 px` slow pixel-shift orbit over a 10-minute cycle (`?static=1` disables it for screenshots).

## 2. OKLCH Color Tokens

Three complete themes live in `watchglass/web/tokens.css`, selected via `data-theme="obsidian|terafox|paper"` on `<html>`:

| Token | `obsidian` (default) | `terafox` | `paper` (light) | Role |
|---|---|---|---|---|
| `--bg` | `oklch(0.165 0.008 260)` | `oklch(0.175 0.020 215)` | `oklch(0.965 0.008 85)` | Canvas surface |
| `--surface` | `oklch(0.200 0.009 260)` | `oklch(0.212 0.022 215)` | `oklch(0.990 0.004 85)` | Card surface |
| `--surface-sunken` | `oklch(0.145 0.007 260)` | `oklch(0.152 0.018 215)` | `oklch(0.935 0.010 85)` | Track / well / chart bed |
| `--rule` | `oklch(0.290 0.010 260)` | `oklch(0.315 0.024 215)` | `oklch(0.845 0.012 85)` | Secondary hairline divider |
| `--rule-strong` | `oklch(0.390 0.012 260)` | `oklch(0.415 0.026 215)` | `oklch(0.710 0.014 85)` | Masthead / section anchor rule |
| `--ink` | `oklch(0.915 0.008 85)` | `oklch(0.905 0.015 190)` | `oklch(0.205 0.012 260)` | Primary text & hero numerals |
| `--ink-muted` | `oklch(0.690 0.010 250)` | `oklch(0.695 0.022 200)` | `oklch(0.440 0.012 260)` | Labels, units, metadata |
| `--ink-subtle` | `oklch(0.555 0.010 250)` | `oklch(0.560 0.020 200)` | `oklch(0.560 0.012 260)` | Ticks, footer hints |
| `--accent` | `oklch(0.735 0.105 225)` | `oklch(0.740 0.115 185)` | `oklch(0.460 0.125 235)` | Primary series (CPU / RX / GPU) |
| `--accent-2` | `oklch(0.745 0.095 160)` | `oklch(0.755 0.110 140)` | `oklch(0.465 0.115 155)` | Secondary series (TX / Write / OK) |
| `--ok` | `oklch(0.745 0.120 150)` | `oklch(0.755 0.125 148)` | `oklch(0.455 0.130 150)` | Healthy status |
| `--warn` | `oklch(0.790 0.135 78)` | `oklch(0.795 0.140 75)` | `oklch(0.520 0.145 65)` | Caution / stale / degraded |
| `--crit` | `oklch(0.695 0.165 28)` | `oklch(0.700 0.165 26)` | `oklch(0.480 0.175 28)` | Failed unit / mismatch / critical |

Contrast target: primary ink vs canvas ≥ 10:1; muted ink vs surface ≥ 4.5:1; semantic alert text vs alert surface ≥ 4.5:1.

## 3. Typography Scale (`1920x1080` reference)

- **Display font (`--font-sans`):** `'Ubuntu', 'Noto Sans', 'Liberation Sans', system-ui, sans-serif`
- **Numeric / mono font (`--font-mono`):** `'Ubuntu Mono', 'DejaVu Sans Mono', 'Liberation Mono', ui-monospace, monospace`
- **Numerals:** `font-variant-numeric: tabular-nums lining-nums` on every live value, clock, table cell, and axis label.
- **Scale:**
  - Hostname title: `34px`, weight `600`, letter-spacing `-0.02em`
  - Hero KPI numeral: `44px`, weight `500`, line-height `1.0`
  - Secondary KPI numeral: `22px`, weight `500`
  - Section kicker: `12px`, uppercase, letter-spacing `0.12em`, weight `600`, `--ink-muted`
  - Body / key-value / process row: `14px`, line-height `1.35`
  - Footer / axis micro-label: `12px`, `--ink-subtle`

## 4. Layout Grid (`100vw × 100vh`, zero scrollbars)

Padding: `20px 26px 14px`. Outer shell fills `100vh` as a vertical flex/grid stack:

1. **Masthead (`auto`, ~68px):** Hostname + OS/kernel/CPU subtitle left; 3 compact summary pills (Uptime, Primary IP/NIC, Local Clock) + live/stale status indicator + theme cycle button right. Anchored by a `1px` `--rule-strong` bottom border.
2. **Conditional Alert Strip (`auto`, hidden when 0 alerts):** Slim full-width hairline bar tinted softly with `--crit` or `--warn` listing active failed systemd units, driver mismatches, NVMe warnings, or stale telemetry sources.
3. **Broadsheet Grid (`1fr`, 3 equal columns, `18px` gap, `min-height: 0`):**
   - **Column 1 — Compute & Memory:**
     - **CPU card:** Hero `%`, package temp, load averages (`1 / 5 / 15m`), 60-sample SVG area/line sparkline, compact per-core utilization bars (auto-scales to any core count).
     - **Memory & Swap card:** Hero used/total GiB, segmented bar (Active / Cached / Available), swap row.
     - **Top Processes card:** Clean 5-row tabular list (`PID`, `NAME`, `CPU%`, `MEM`).
   - **Column 2 — Accelerator & Platform:**
     - **GPU card** (shown when GPU data exists; degrades gracefully to host summary on non-GPU hosts): Model label, driver status pill (`MATCH` / `MISMATCH`), hero util `%`, temp, power draw (`W`), VRAM segmented bar, 60-sample dual sparkline (util + power).
     - **Services & Lab card:** Merlin AI mode badge (`AI` / `GAMING` / `MAINTENANCE`) + ready/busy/generation; CI Runner mode + **3 tactile slot indicators** (`01`, `02`, `03`); Sunshine status pill; Backup freshness pills (Chat, Household, Retention); Pending APT updates; Failed systemd unit list (up to 4 visible, `+N more` count).
   - **Column 3 — I/O & Storage:**
     - **Network card:** Primary interface + speed + IPv4/IPv6 + link state; RX/TX Mbps heroes; dual 60-sample SVG sparkline (RX solid `--accent`, TX dashed/distinct `--accent-2`); session totals.
     - **Disk I/O card:** Read/Write MB/s heroes + IOPS; dual 60-sample SVG sparkline.
     - **Storage card:** Real mounted filesystems (`/`, `/boot`, `/boot/efi`, etc.) with crisp utilization bars and free/total GiB; NVMe SMART health footer strip (model, spare `%`, temp, warnings, media errors).
4. **Footer (`auto`, ~24px):** `watchglass v0.3.0` · endpoint · cadence · keyboard hints (`T theme · D 10ft/compact · P pause · R refresh · F11 fullscreen`).

## 5. Component & State Rules

- **Sparklines:** Inline SVG (`viewBox="0 0 400 72"`), crisp `1.75px` stroke, subtle area fill (`opacity: 0.12`), horizontal hairline reference rules at 50% / 100%, auto-scaled floor so flat idle lines remain legible. Zero grid clutter.
- **Segmented bars:** `8px` height, `2px` radius (crisp instrument feel, not pill blobs), `--surface-sunken` track.
- **Status pills:** Compact `1px` border, `2px` radius, dot + uppercase `11px` label (`LIVE`, `STALE`, `RECONNECTING`, `PAUSED`, `OK`, `FAIL`, `MATCH`, `SERVING`).
- **Disconnected / Stale state:** Never freezes silently. Masthead badge switches to `RECONNECTING` / `DISCONNECTED` (`--warn` / `--crit`), alert strip states exact age since last update, and charts preserve last known series at reduced opacity (`0.55`).
- **Motion:** Only crisp state transitions (`180ms ease`) and optional slow pixel-shift (`transform: translate(x, y)` inside `±3px`). No pulsing neon, no spinning icons.
