# watchglass — Design System Contract (`DESIGN.md`)

> OpenDesign-style design contract governing tokens, typography, spacing, layout, contrast, and component states for **watchglass v0.5.0** (`nexus-agents` Vote 5 `vote-1798126960919-8h8v58u` 6–1; theme replacement Vote `vote-1798136840921-ov1we73` 7–0; Impeccable polish Vote `vote-1798140768084-yzsjewx` 7–0).

## 1. Identity & Principles

**Archetype:** Distance-First Dark-Cockpit Broadsheet (10–12 ft viewing distance on `1920x1080` displays).

1. **Reading comfort over ornamentation:** Designed for an always-on `1920x1080` monitor viewed from 6–10 feet away. Calm, low-chroma surfaces; zero neon glows, zero spinning rings, zero gratuitous gradients.
2. **Typography is the primary hierarchy:** Large tabular numerals anchor each band; uppercase tracked micro-labels sit quietly beside them; `1px` hairline rules separate regions without heavy boxes or drop shadows.
3. **Honest telemetry:** Missing, stale, or failed sources are visibly marked with calm semantic color (`amber` / `vermilion`) and plain text — never replaced with silent zeros or fake curves.
4. **Offline & deterministic:** Zero external CDNs, zero font fetches, zero inline scripts. Uses crisp installed system sans & monospace stacks (`Ubuntu`, `Noto Sans`, `DejaVu Sans Mono`, `Liberation Mono`).
5. **Burn-in awareness:** Dark baseline uses low-chroma charcoal (not pure `#000` high-contrast white), subtle hairline rules, and an optional `±3 px` slow pixel-shift orbit over a 10-minute cycle (`?static=1` disables it for screenshots).

## 2. OKLCH Color Tokens

Four themes live in `watchglass/web/tokens.css`, sourced verbatim from `williamzujkowski/oklch-terminal-themes@v0.10.0` (commit `203edb0a1d87b4f339cfeaba30ce1d7d7e728d6b`, MIT) and selected via `data-theme="remarque-dark|catppuccin-mocha|wong-colorblind-safe-dark|remarque-light"` on `<html>`:

| Theme | Provenance | Upstream `fg/bg` | Button Label | Character |
|---|---|---|---|---|
| `remarque-dark` (default) | `native@local` (MIT) | `14.43:1` | `REMARQUE DARK` | Warm charcoal-ink dark; bright ANSI accents |
| `catppuccin-mocha` | `iterm2-color-schemes@04a98db0` (MIT) | `11.34:1` | `CATPPUCCIN` | Muted indigo-plum dark (`minAnsi 7.08:1`) |
| `wong-colorblind-safe-dark` | `native@local` (MIT, `cvd-safe`) | `18.16:1` | `WONG CVD` | Bang Wong qualitative CVD-safe dark |
| `remarque-light` | `native@local` (MIT) | `17.45:1` | `REMARQUE LIGHT` | Warm archival paper light |

**Verified contrast contract (not a blanket whole-page AAA claim):** All four palettes carry upstream `wcag-aaa` (≥ 7:1 `fg/bg`) and `ansi-legible` tags. Neutral UI surfaces (`--surface`, `--surface-elev`, `--surface-sunken`), rules, and muted inks follow the `oklch-terminal-themes` `ui-v1` derivation discipline while ANSI slots remain verbatim. Automated CI (`tests/test_security_and_ui.py::test_all_themes_meet_wcag_contrast_contract`) converts OKLCH → linear sRGB relative luminance and enforces for every theme:

- Primary text (`--ink`) vs `--bg`, `--surface`, `--surface-elev`, `--surface-sunken`: **≥ 7.0:1 (WCAG AAA)**
- Muted/subtle text (`--ink-muted`, `--ink-subtle`) vs `--bg`, `--surface`, `--surface-elev`: **≥ 4.5:1 (WCAG AA)**
- All semantic accents (`--accent`, `--accent-2`, `--accent-live`, `--vram`, `--ok`, `--warn`, `--crit`, `--cool`, `--warm`) vs `--surface`, `--surface-elev`, `--surface-sunken`: **≥ 4.5:1 (WCAG AA)**
- Composited status pill and live-panel fills (`--ok-bg`, `--warn-bg`, `--crit-bg`, `--live-bg`) over both `--surface` and `--surface-elev`: **≥ 4.5:1 (WCAG AA)**
- Explicit non-color cues (text labels, units, pills, dashed TX/Write lines) are preserved across every theme.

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
4. **Footer (`auto`, ~24px):** `watchglass v0.5.0` · endpoint · cadence · keyboard hints (`T theme · D 10ft/compact · P pause · R refresh · F11 fullscreen`).

## 5. Impeccable Operational Craft Refinements (`v0.5.0`)

- **Flattened hierarchy:** Borderless flat sparklines grounded by a solid `0.0` baseline rule and dashed `0.5` / `1.0` reference rules; hairline-separated Top Processes rows with a bottom `4px` proportional load bar instead of nested boxes or left-stripe side-tabs; uniform `2px` border on `#alert-bar`.
- **Honest scaling:** Network (`Mb/s`), Disk (`MB/s`), and AI Inference (`tok/s`) sparklines display their exact live Y-axis `peak` value inline so flat idle ticks and saturated spikes are never visually conflated.
- **Calm operational color:** Normal/cool temperatures (`< 60°C`) render in neutral `--ink` so warm/hot/critical bands pop; inference metadata uses `--ink-muted` while the VRAM bar retains `--vram`.
- **Responsive & accessible:** Dedicated `@media` breakpoints keep zero text occlusion across `1280x800`, `1440x900`, and `1920x1080` in both `distance` and `compact` densities (`11px` minimum label floor, `1.4` body leading, explicit `2px` `--accent` `:focus-visible` ring, `role="progressbar"` and `aria-valuenow` on live bars, `aria-pressed` on the density toggle).

## 5. Component & State Rules

- **Sparklines:** Inline SVG (`viewBox="0 0 400 72"`), crisp `1.75px` stroke, subtle area fill (`opacity: 0.12`), horizontal hairline reference rules at 50% / 100%, auto-scaled floor so flat idle lines remain legible. Zero grid clutter.
- **Segmented bars:** `8px` height, `2px` radius (crisp instrument feel, not pill blobs), `--surface-sunken` track.
- **Status pills:** Compact `1px` border, `2px` radius, dot + uppercase `11px` label (`LIVE`, `STALE`, `RECONNECTING`, `PAUSED`, `OK`, `FAIL`, `MATCH`, `SERVING`).
- **Disconnected / Stale state:** Never freezes silently. Masthead badge switches to `RECONNECTING` / `DISCONNECTED` (`--warn` / `--crit`), alert strip states exact age since last update, and charts preserve last known series at reduced opacity (`0.55`).
- **Motion:** Only crisp state transitions (`180ms ease`) and optional slow pixel-shift (`transform: translate(x, y)` inside `±3px`). No pulsing neon, no spinning icons.
