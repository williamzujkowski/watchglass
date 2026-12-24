/* watchglass v0.5.0 — zero-CDN, strict-CSP (DOM APIs only), distance-first dynamic UI */
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const DEFAULT_THEME = "remarque-dark";
  const THEMES = [
    "remarque-dark",
    "catppuccin-mocha",
    "wong-colorblind-safe-dark",
    "remarque-light",
  ];
  const THEME_LABELS = {
    "remarque-dark": "REMARQUE DARK",
    "catppuccin-mocha": "CATPPUCCIN",
    "wong-colorblind-safe-dark": "WONG CVD",
    "remarque-light": "REMARQUE LIGHT",
  };
  const DENSITIES = ["distance", "compact"];
  const params = new URLSearchParams(window.location.search);
  const STATIC_MODE = params.get("static") === "1";

  const state = {
    theme: DEFAULT_THEME,
    density: "distance",
    paused: false,
    eventSource: null,
    retryDelay: 1000,
    retryTimer: null,
    lastSnapshot: null,
    lastSnapshotAt: 0,
    pixelShiftEnabled: true,
    shiftStep: 0,
  };

  function el(id) {
    return document.getElementById(id);
  }

  function setText(id, text) {
    const node = el(id);
    if (node) node.textContent = text;
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function make(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function fmtBytes(bytes, decimals) {
    if (bytes === null || bytes === undefined || !isFinite(bytes)) return "–";
    const d = decimals === undefined ? 1 : decimals;
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let v = Math.max(0, bytes);
    let idx = 0;
    while (v >= 1024 && idx < units.length - 1) {
      v /= 1024;
      idx += 1;
    }
    return `${v.toFixed(idx === 0 ? 0 : d)} ${units[idx]}`;
  }

  function fmtCtx(tokens) {
    if (!tokens) return "";
    if (tokens >= 1024) return `${Math.round(tokens / 1024)}K ctx`;
    return `${tokens} ctx`;
  }

  function tempClass(c) {
    if (c === null || c === undefined || !isFinite(c)) return "";
    if (c >= 85) return "temp-crit";
    if (c >= 75) return "temp-hot";
    if (c >= 60) return "temp-warm";
    return "temp-cool";
  }

  function setTemp(id, c) {
    const node = el(id);
    if (!node) return;
    node.classList.remove("temp-cool", "temp-warm", "temp-hot", "temp-crit");
    if (c === null || c === undefined || !isFinite(c)) {
      node.textContent = "–";
      return;
    }
    node.textContent = `${Math.round(c)}°C`;
    const cls = tempClass(c);
    if (cls) node.classList.add(cls);
  }

  function setPill(node, variant, label) {
    if (!node) return;
    node.className = `pill pill-${variant}`;
    node.textContent = label;
  }

  function applyTheme(theme, persist) {
    const chosen = THEMES.includes(theme) ? theme : DEFAULT_THEME;
    state.theme = chosen;
    document.documentElement.setAttribute("data-theme", chosen);
    setText("theme-btn", THEME_LABELS[chosen] || chosen.toUpperCase());
    if (persist) {
      try { window.localStorage.setItem("watchglass-theme", chosen); } catch (_) { /* ignore */ }
    }
  }

  function applyDensity(density, persist) {
    const chosen = DENSITIES.includes(density) ? density : "distance";
    state.density = chosen;
    document.documentElement.setAttribute("data-density", chosen);
    const btn = el("density-btn");
    if (btn) {
      btn.textContent = chosen === "distance" ? "10FT" : "COMPACT";
      btn.setAttribute("aria-pressed", chosen === "distance" ? "true" : "false");
    }
    if (persist) {
      try { window.localStorage.setItem("watchglass-density", chosen); } catch (_) { /* ignore */ }
    }
  }

  function cycleTheme() {
    applyTheme(THEMES[(THEMES.indexOf(state.theme) + 1) % THEMES.length], true);
  }

  function toggleDensity() {
    applyDensity(state.density === "distance" ? "compact" : "distance", true);
  }

  function svgEl(tag, attrs) {
    const n = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
    return n;
  }

  function renderSparkline(svgId, seriesList, maxHint, heightVal) {
    const svg = el(svgId);
    if (!svg) return maxHint || 1;
    const W = 400;
    const H = heightVal || 76;
    const pad = 4;
    clearNode(svg);

    [0.0, 0.5, 1.0].forEach((frac) => {
      const y = pad + (H - pad * 2) * (1 - frac);
      const attrs = {
        x1: 0, x2: W, y1: y.toFixed(1), y2: y.toFixed(1),
        stroke: "var(--rule)", "stroke-width": 1,
      };
      if (frac > 0) attrs["stroke-dasharray"] = "3 4";
      svg.appendChild(svgEl("line", attrs));
    });

    let maxVal = maxHint || 1;
    seriesList.forEach((s) => {
      (s.values || []).forEach((v) => {
        if (isFinite(v) && v > maxVal) maxVal = v;
      });
    });

    seriesList.forEach((s) => {
      const vals = (s.values || []).filter((v) => isFinite(v));
      if (vals.length < 2) return;
      const pts = vals.map((v, idx) => {
        const x = (idx / Math.max(1, vals.length - 1)) * W;
        const norm = Math.min(1, Math.max(0, v / maxVal));
        const y = pad + (H - pad * 2) * (1 - norm);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      });
      if (s.fill) {
        const areaPts = [`0,${H - pad}`, ...pts, `${W},${H - pad}`].join(" ");
        svg.appendChild(svgEl("polygon", { points: areaPts, fill: s.color, opacity: 0.14 }));
      }
      const attrs = {
        points: pts.join(" "),
        fill: "none",
        stroke: s.color,
        "stroke-width": s.strokeWidth || 2.4,
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
      };
      if (s.dashed) attrs["stroke-dasharray"] = "6 4";
      svg.appendChild(svgEl("polyline", attrs));
    });
    return maxVal;
  }

  function renderAlerts(alerts, connBanner) {
    const bar = el("alert-bar");
    const items = el("alert-items");
    clearNode(items);

    const combined = [];
    if (connBanner) combined.push(connBanner);
    (alerts || []).forEach((a) => combined.push(a));

    if (combined.length === 0) {
      bar.classList.add("hidden");
      return;
    }

    const hasCrit = combined.some((a) => a.severity === "crit");
    bar.classList.remove("hidden");
    bar.classList.toggle("warn-only", !hasCrit);
    setText("alert-tag", hasCrit ? "ATTENTION" : "NOTICE");

    combined.slice(0, 3).forEach((a) => {
      const wrap = make("span", "alert-item");
      wrap.appendChild(make("span", "title", a.title || a.code || "Alert"));
      if (a.detail) wrap.appendChild(make("span", "detail", a.detail));
      items.appendChild(wrap);
    });
  }

  function addSvcRow(container, name, detail, rightNodes) {
    const row = make("div", "svc-row");
    const left = make("div", "svc-left");
    left.appendChild(make("span", "svc-name", name));
    if (detail) left.appendChild(make("span", "svc-detail", detail));
    const right = make("div", "svc-right");
    rightNodes.forEach((n) => right.appendChild(n));
    row.appendChild(left);
    row.appendChild(right);
    container.appendChild(row);
  }

  function renderSnapshot(snap) {
    if (!snap || typeof snap !== "object") return;
    state.lastSnapshot = snap;
    state.lastSnapshotAt = Date.now();

    const meta = snap.meta || {};
    state.pixelShiftEnabled = meta.pixel_shift !== false;
    if (!params.get("density") && meta.density && state.density !== meta.density) {
      applyDensity(meta.density, false);
    }

    // Masthead
    const host = snap.host || {};
    setText("hostname", host.hostname || "localhost");
    const subParts = [host.os, host.kernel ? `kernel ${host.kernel}` : "", host.cpu_model].filter(Boolean);
    setText("host-sub", subParts.join(" · ") || "Linux host");
    setText("uptime", host.uptime_display || "–");
    const load = Array.isArray(host.load) ? host.load.map((x) => Number(x).toFixed(2)).join(" / ") : "–";
    setText("loadavg", `load ${load}`);
    setText("local-time", host.local_time || "–");
    setText("local-date", (host.local_date || "–").toUpperCase());
    setText("timezone", host.timezone || "");

    const bat = host.battery;
    const batPill = el("battery-pill");
    if (bat && bat.capacity_pct !== undefined) {
      const pw = bat.power_w ? ` · ${bat.power_w}W` : "";
      const v = bat.capacity_pct <= 15 && bat.status === "Discharging" ? "crit" : bat.status === "Charging" ? "ok" : "muted";
      setPill(batPill, v, `BAT ${bat.capacity_pct}%${pw}`);
    } else {
      batPill.classList.add("hidden");
    }

    const net = snap.network || {};
    const primaryObj = (net.interfaces || []).find((i) => i.name === net.primary) || (net.interfaces || [])[0];
    setText("primary-ip", primaryObj && primaryObj.ipv4 ? primaryObj.ipv4 : "No IPv4");
    const nicParts = [];
    if (primaryObj) {
      nicParts.push(primaryObj.name, (primaryObj.state || "").toUpperCase());
      if (primaryObj.speed_mbps) nicParts.push(`${primaryObj.speed_mbps} Mb/s`);
    }
    setText("primary-nic", nicParts.join(" · ") || "–");

    // Compute, Thermals & Power
    const cpu = snap.cpu || {};
    const pwr = snap.power_summary || {};
    setText("cpu-total", cpu.total_pct !== undefined && cpu.total_pct !== null ? Number(cpu.total_pct).toFixed(0) : "–");
    const cpuMetaParts = [];
    if (cpu.core_count) cpuMetaParts.push(`${cpu.core_count}T`);
    if (cpu.freq_ghz !== null && cpu.freq_ghz !== undefined) cpuMetaParts.push(`${Number(cpu.freq_ghz).toFixed(2)} GHz`);
    setText("cpu-meta", cpuMetaParts.join(" · ") || "–");
    setTemp("cpu-temp", cpu.temp_c);

    if (pwr.cpu_w !== null && pwr.cpu_w !== undefined) {
      el("cpu-power-box").classList.remove("hidden");
      setText("cpu-power", `${Math.round(pwr.cpu_w)}W`);
    } else {
      el("cpu-power-box").classList.add("hidden");
    }
    if (pwr.total_compute_w !== null && pwr.total_compute_w !== undefined && pwr.cpu_w !== null && pwr.gpu_w !== null) {
      el("sys-power-box").classList.remove("hidden");
      setText("sys-power", `${Math.round(pwr.total_compute_w)}W`);
    } else {
      el("sys-power-box").classList.add("hidden");
    }

    renderSparkline("cpu-chart", [{ values: cpu.history || [], color: "var(--accent)", fill: true }], 100, 76);

    // Compact per-core bars
    const coreGrid = el("core-grid");
    clearNode(coreGrid);
    (cpu.cores_pct || []).slice(0, 16).forEach((pct, idx) => {
      const cell = make("div", "core-cell");
      const track = make("div", "core-track");
      const fill = make("div", "core-fill");
      fill.style.height = `${Math.max(4, Math.min(100, pct))}%`;
      track.appendChild(fill);
      cell.appendChild(track);
      cell.appendChild(make("span", "core-lbl", `C${idx}`));
      coreGrid.appendChild(cell);
    });

    // Memory
    const mem = snap.memory || {};
    const memUsedGiB = mem.used_bytes ? mem.used_bytes / 1073741824 : 0;
    const memTotGiB = mem.total_bytes ? mem.total_bytes / 1073741824 : 0;
    setText("mem-headline", mem.total_bytes ? `${memUsedGiB.toFixed(1)} / ${memTotGiB.toFixed(0)} GiB` : "–");
    setText("mem-pct", mem.used_pct !== null && mem.used_pct !== undefined ? `${Math.round(mem.used_pct)}%` : "–");
    setText("swap-val", mem.swap_total_bytes ? `SWAP ${fmtBytes(mem.swap_used_bytes, 1)}` : "NO SWAP");
    el("mem-bar-active").style.width = `${Math.min(100, mem.used_pct || 0)}%`;
    el("mem-bar-cached").style.width = `${Math.min(100 - (mem.used_pct || 0), mem.cached_pct || 0)}%`;
    const memTrack = el("mem-track");
    if (memTrack) memTrack.setAttribute("aria-valuenow", String(Math.round(Math.min(100, mem.used_pct || 0))));
    setText("mem-cap-left", mem.total_bytes ? `cached ${fmtBytes(mem.cached_bytes)}` : "–");
    setText("mem-cap-right", mem.total_bytes ? `avail ${fmtBytes(mem.available_bytes)}` : "–");

    // Accelerator & AI Stage (adaptive!)
    const gpu = snap.gpu;
    const inf = snap.inference;
    const accelCard = el("accel-card");
    const gpuSection = el("gpu-section");
    const infSection = el("inference-section");
    const bandPrimary = el("band-primary");

    if (!gpu && !inf) {
      accelCard.classList.add("hidden");
      bandPrimary.classList.add("no-accel");
    } else {
      accelCard.classList.remove("hidden");
      bandPrimary.classList.remove("no-accel");

      if (gpu) {
        gpuSection.classList.remove("hidden");
        const shortName = (gpu.name || "GPU").replace(/^NVIDIA GeForce\s+/i, "");
        setText("gpu-title", shortName);
        if (gpu.pstate) {
          el("gpu-pstate").classList.remove("hidden");
          setText("gpu-pstate", gpu.pstate);
        } else {
          el("gpu-pstate").classList.add("hidden");
        }
        const drv = (snap.services || {}).driver;
        if (drv) {
          setPill(el("gpu-driver-pill"), drv.mismatch ? "crit" : "ok", drv.mismatch ? "DRV MISMATCH" : "DRV OK");
        } else {
          el("gpu-driver-pill").classList.add("hidden");
        }

        setText("gpu-util", gpu.utilization_pct !== null && gpu.utilization_pct !== undefined ? Math.round(gpu.utilization_pct) : "–");
        setTemp("gpu-temp", gpu.temp_c);
        setText("gpu-power", gpu.power_w !== null && gpu.power_w !== undefined ? `${Math.round(gpu.power_w)}W` : "–");
        if (gpu.fan_pct !== null && gpu.fan_pct !== undefined) {
          el("gpu-fan-box").classList.remove("hidden");
          setText("gpu-fan", `${Math.round(gpu.fan_pct)}%`);
        } else {
          el("gpu-fan-box").classList.add("hidden");
        }

        const lim = gpu.power_limit_w;
        const pBarBlock = el("gpu-power-bar").parentElement.parentElement;
        if (lim) {
          pBarBlock.classList.remove("hidden");
          const pPct = gpu.power_w !== null ? Math.min(100, (gpu.power_w / lim) * 100) : 0;
          const pBar = el("gpu-power-bar");
          pBar.style.width = `${pPct}%`;
          pBar.className = "bar-fill " + (pPct >= 90 ? "bar-crit" : pPct >= 75 ? "bar-warn" : "bar-accent-2");
          const pTrack = el("gpu-power-track");
          if (pTrack) pTrack.setAttribute("aria-valuenow", String(Math.round(pPct)));
          setText("gpu-tdp-left", `TDP ${Math.round(gpu.power_w || 0)} / ${Math.round(lim)} W`);
          el("gpu-tdp-tick").classList.remove("hidden");
        } else {
          pBarBlock.classList.add("hidden");
        }

        const clkParts = [];
        if (gpu.clock_graphics_mhz) clkParts.push(`${gpu.clock_graphics_mhz} MHz`);
        if (gpu.encoder_fps && gpu.encoder_fps > 0) clkParts.push(`NVENC ${Math.round(gpu.encoder_fps)}fps`);
        setText("gpu-clocks", clkParts.join(" · ") || gpu.source || "");

        const vUsedG = (gpu.memory_used_bytes || 0) / 1073741824;
        const vTotG = (gpu.memory_total_bytes || 0) / 1073741824;
        setText("gpu-vram-text", gpu.memory_total_bytes ? `VRAM ${vUsedG.toFixed(1)} / ${vTotG.toFixed(1)} GiB (${Math.round(gpu.memory_pct || 0)}%)` : "VRAM —");
        setText("gpu-mem-util", gpu.memory_util_pct !== null && gpu.memory_util_pct !== undefined ? `BW ${Math.round(gpu.memory_util_pct)}%` : "");
        el("gpu-vram-bar").style.width = `${Math.min(100, gpu.memory_pct || 0)}%`;
        const vTrack = el("gpu-vram-track");
        if (vTrack) vTrack.setAttribute("aria-valuenow", String(Math.round(Math.min(100, gpu.memory_pct || 0))));
      } else {
        gpuSection.classList.add("hidden");
      }

      if (inf) {
        infSection.classList.remove("hidden");
        const model = inf.model;
        const gw = inf.gateway;
        const live = Boolean(inf.streaming);
        infSection.classList.toggle("inference-live", live);

        if (live) {
          setPill(el("inf-state-pill"), "live", "STREAMING");
        } else if (gw && gw.state === "prefilling") {
          setPill(el("inf-state-pill"), "live", "PREFILL");
        } else if (gw && gw.state === "queued") {
          setPill(el("inf-state-pill"), "warn", `QUEUE ${gw.queue_depth}`);
        } else if (model) {
          setPill(el("inf-state-pill"), "ok", "LOADED");
        } else {
          setPill(el("inf-state-pill"), "muted", "IDLE");
        }

        const modelName = (gw && gw.active_profile) || (model && model.name) || (gw && gw.last_profile) || "No model loaded";
        setText("inf-model", modelName);

        const metaParts = [];
        if (model) {
          if (model.context_length) metaParts.push(fmtCtx(model.context_length));
          if (model.size_vram_bytes) metaParts.push(`${fmtBytes(model.size_vram_bytes, 1)} VRAM`);
          if (model.quantization) metaParts.push(model.quantization);
        }
        setText("inf-meta", metaParts.join(" · ") || (gw ? `queue ${gw.queue_depth}` : "–"));

        const subInf = [];
        if (gw) {
          if (gw.last_prompt_tok_s !== null) subInf.push(`prefill ${Math.round(gw.last_prompt_tok_s)} t/s`);
          if (gw.last_ttft_s !== null) subInf.push(`TTFT ${gw.last_ttft_s.toFixed(2)}s`);
          if (gw.requests_ok) subInf.push(`${gw.requests_ok} reqs`);
        } else if (model && model.runner) {
          subInf.push(`runner ${model.runner}`);
        }
        setText("inf-sub", subInf.join(" · ") || "awaiting inference");

        const tokVal = live ? inf.active_tok_s : inf.last_tok_s;
        setText("inf-tok-label", live ? "LIVE TOK/S" : "LAST TOK/S");
        setText("inf-tok-val", tokVal !== null && tokVal !== undefined ? tokVal.toFixed(tokVal >= 100 ? 0 : 1) : "–");

        const chartWrap = el("inf-chart-wrap");
        const hasHistory = (inf.tok_s_history || []).some((v) => v > 0);
        if (live || hasHistory) {
          chartWrap.classList.remove("hidden");
          const infPeak = renderSparkline("inf-chart", [{ values: inf.tok_s_history || [], color: "var(--accent-live)", fill: true, strokeWidth: 2.6 }], 20, 44);
          if (subInf.length < 3) {
            subInf.push(`peak ${Math.round(infPeak)} t/s`);
            setText("inf-sub", subInf.join(" · "));
          }
        } else {
          chartWrap.classList.add("hidden");
        }
      } else {
        infSection.classList.add("hidden");
      }
    }

    // Top 5 Processes (distance-legible with inline load bar)
    const procList = el("proc-list");
    clearNode(procList);
    const procs = (snap.processes || []).slice(0, 5);
    const maxCpu = Math.max(100, ...procs.map((p) => p.cpu_pct || 0));
    procs.forEach((p) => {
      const row = make("div", "proc-row");
      const bar = make("div", "proc-bar");
      bar.style.width = `${Math.min(100, Math.max(2, ((p.cpu_pct || 0) / maxCpu) * 100))}%`;
      row.appendChild(bar);
      row.appendChild(make("span", "proc-name", p.name || "?"));
      const stats = make("div", "proc-stats");
      stats.appendChild(make("span", "proc-cpu", `${Number(p.cpu_pct || 0).toFixed(1)}%`));
      stats.appendChild(make("span", "proc-rss", fmtBytes(p.rss_bytes, 1)));
      row.appendChild(stats);
      procList.appendChild(row);
    });

    // Network & Disk I/O
    setText("net-meta", primaryObj ? `${primaryObj.name} · ${primaryObj.speed_mbps || "?"} Mb/s` : "–");
    setText("net-rx", net.rx_mbps !== null && net.rx_mbps !== undefined ? `${Number(net.rx_mbps).toFixed(2)}` : "–");
    setText("net-tx", net.tx_mbps !== null && net.tx_mbps !== undefined ? `${Number(net.tx_mbps).toFixed(2)}` : "–");
    const netPeak = renderSparkline("net-chart", [
      { values: net.rx_history || [], color: "var(--accent)", fill: true },
      { values: net.tx_history || [], color: "var(--accent-2)", dashed: true },
    ], 1, 58);
    const netTotals = el("net-totals");
    if (netTotals) {
      clearNode(netTotals);
      netTotals.appendChild(make("span", "", `RX ${fmtBytes(net.total_rx_bytes, 0)} · TX ${fmtBytes(net.total_tx_bytes, 0)}`));
      netTotals.appendChild(make("span", "", `max ${netPeak.toFixed(netPeak >= 10 ? 0 : 1)} Mb/s`));
    }

    const disk = snap.disk || {};
    const io = disk.io || {};
    setText("disk-read", io.read_mb_s !== null && io.read_mb_s !== undefined ? `${Number(io.read_mb_s).toFixed(1)}` : "–");
    setText("disk-write", io.write_mb_s !== null && io.write_mb_s !== undefined ? `${Number(io.write_mb_s).toFixed(1)}` : "–");
    const diskPeak = renderSparkline("disk-chart", [
      { values: io.read_history || [], color: "var(--accent)", fill: true },
      { values: io.write_history || [], color: "var(--accent-2)", dashed: true },
    ], 1, 58);
    const diskIops = el("disk-iops");
    if (diskIops) {
      clearNode(diskIops);
      diskIops.appendChild(make("span", "", `${Math.round(io.read_iops || 0)}R / ${Math.round(io.write_iops || 0)}W IOPS`));
      diskIops.appendChild(make("span", "", `max ${diskPeak.toFixed(diskPeak >= 10 ? 0 : 1)} MB/s`));
    }

    // Storage & NVMe
    const nvme = disk.nvme;
    setText("storage-meta", (nvme && nvme.model) || (disk.temp_c ? `NVMe ${Math.round(disk.temp_c)}°C` : "filesystems"));
    const mountList = el("mount-list");
    clearNode(mountList);
    (disk.mounts || []).slice(0, 3).forEach((m) => {
      const item = make("div", "mount-item");
      const head = make("div", "mount-head tabular");
      head.appendChild(make("span", "", m.mount));
      head.appendChild(make("span", "mount-free", `${Math.round(m.used_pct)}% · ${fmtBytes(m.avail_bytes, 0)} free`));
      const track = make("div", "bar-track bar-sm");
      const fill = make("div", "bar-fill " + (m.used_pct >= 90 ? "bar-crit" : m.used_pct >= 75 ? "bar-warn" : "bar-accent"));
      fill.style.width = `${Math.min(100, m.used_pct || 0)}%`;
      track.appendChild(fill);
      item.appendChild(head);
      item.appendChild(track);
      mountList.appendChild(item);
    });

    const smart = el("smart-strip");
    if (nvme) {
      smart.classList.remove("hidden");
      setTemp("nvme-temp", disk.temp_c);
      setText("nvme-spare", nvme.spare_pct !== null && nvme.spare_pct !== undefined ? `${Math.round(nvme.spare_pct)}%` : "–");
      setText("nvme-wear", nvme.wear_pct !== null && nvme.wear_pct !== undefined ? `${Math.round(nvme.wear_pct)}%` : "–");
      setText("nvme-tb", nvme.total_written_tb !== null && nvme.total_written_tb !== undefined ? `${Math.round(nvme.total_written_tb)}T` : "–");
      const errNode = el("nvme-err");
      const errCount = nvme.media_errors || 0;
      const errNew = nvme.media_errors_new !== undefined ? nvme.media_errors_new : errCount;
      const base = nvme.media_errors_baseline || 0;
      if (nvme.critical_warning > 0 || errNew > 0) {
        errNode.className = "smart-v tabular c-warn";
        errNode.textContent = errNew > 0 ? `+${errNew} NEW` : `WARN ${nvme.critical_warning}`;
      } else if (base > 0) {
        errNode.className = "smart-v tabular c-ok";
        errNode.textContent = `${errCount} hist`;
      } else {
        errNode.className = "smart-v tabular c-ok";
        errNode.textContent = "0";
      }
    } else {
      smart.classList.add("hidden");
    }

    // Dynamic Host Services (renders ONLY services present on this host!)
    const svcs = snap.services || {};
    const svcList = el("svc-list");
    clearNode(svcList);
    let shownCount = 0;

    if (svcs.merlin_ai) {
      const ai = svcs.merlin_ai;
      const variant = ai.mode === "ai" && ai.ready ? "ok" : ai.mode === "gaming" ? "warn" : ai.up ? "warn" : "crit";
      addSvcRow(svcList, "AI Controller", `${ai.up ? "up" : "down"} · gen ${ai.generation || "–"}`, [
        make("span", `pill pill-${variant}`, (ai.mode || "OFF").toUpperCase()),
      ]);
      shownCount += 1;
    }

    if (svcs.ci_runner) {
      const ci = svcs.ci_runner;
      const chips = (ci.slots || []).map((s) => make("span", "slot-chip" + (s.active ? "" : " off"), String(s.id).padStart(2, "0")));
      const cv = ci.mode === "serving" ? "ok" : ci.mode === "paused" ? "warn" : "crit";
      chips.push(make("span", `pill pill-${cv}`, (ci.mode || "OFF").toUpperCase()));
      addSvcRow(svcList, "CI Runner", `${ci.slots_registered || 0} slot(s)`, chips);
      shownCount += 1;
    }

    if (svcs.sunshine) {
      const sun = svcs.sunshine;
      addSvcRow(svcList, "Sunshine Stream", `:${sun.port || 47989}`, [
        make("span", `pill pill-${sun.running ? "ok" : "muted"}`, sun.running ? "UP" : "OFF"),
      ]);
      shownCount += 1;
    }

    if (svcs.backups && svcs.backups.length > 0) {
      const chips = svcs.backups.map((b) => {
        const cls = b.ok === true && !b.stale ? "ok" : b.ok === false ? "crit" : "warn";
        return make("span", `pill pill-${cls}`, b.name.toUpperCase());
      });
      addSvcRow(svcList, "Backups", "off-host verification", chips);
      shownCount += 1;
    }

    if (svcs.apt_updates) {
      const apt = svcs.apt_updates;
      const pv = apt.security > 0 ? "crit" : apt.pending > 0 ? "warn" : "ok";
      addSvcRow(svcList, "APT Updates", apt.security > 0 ? `${apt.security} security` : "packages", [
        make("span", `pill pill-${pv}`, `${apt.pending} PENDING`),
      ]);
      shownCount += 1;
    }

    const sd = svcs.systemd || {};
    setText("svc-meta", shownCount > 0 ? `${shownCount} active checks` : "systemd");
    const failedList = el("failed-list");
    const healthyNote = el("healthy-note");
    if (sd.available && sd.failed_count > 0) {
      failedList.classList.remove("hidden");
      healthyNote.classList.add("hidden");
      clearNode(failedList);
      const units = (sd.failed || []).slice(0, 3).map((u) => u.unit.replace(/\.service$/, ""));
      const extra = sd.failed_count > 3 ? ` +${sd.failed_count - 3} more` : "";
      failedList.textContent = `${sd.failed_count} failed: ${units.join(", ")}${extra}`;
    } else if (sd.available) {
      failedList.classList.add("hidden");
      healthyNote.classList.remove("hidden");
    } else {
      failedList.classList.add("hidden");
      healthyNote.classList.add("hidden");
    }

    // Masthead status & alerts
    const hasErrs = Array.isArray(meta.collector_errors) && meta.collector_errors.length > 0;
    if (!state.paused) {
      if (inf && inf.streaming) {
        setPill(el("status-pill"), "live", "INFERENCING");
      } else if (hasErrs) {
        setPill(el("status-pill"), "warn", "DEGRADED");
      } else {
        setPill(el("status-pill"), (snap.alerts || []).some((a) => a.severity === "crit") ? "warn" : "ok", "LIVE");
      }
      el("shell").classList.remove("disconnected-dim");
    }
    renderAlerts(snap.alerts || [], null);

    // Footer
    const errSuffix = hasErrs ? ` · errors: ${meta.collector_errors.join(", ")}` : "";
    setText("footer-left", `watchglass v${meta.version || "0.5.0"} · ${window.location.host} · ${meta.interval_seconds || 1}s SSE${errSuffix}`);
  }

  function showConnectionState(label, variant, detail) {
    setPill(el("status-pill"), variant, label);
    el("shell").classList.toggle("disconnected-dim", variant === "crit" || variant === "warn");
    renderAlerts(state.lastSnapshot ? state.lastSnapshot.alerts || [] : [], {
      severity: variant === "crit" ? "crit" : "warn",
      title: `Telemetry stream ${label.toLowerCase()}`,
      detail: detail || "",
    });
  }

  async function fetchOnce() {
    try {
      const resp = await fetch("/api/snapshot", { cache: "no-store" });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      renderSnapshot(await resp.json());
    } catch (err) {
      showConnectionState("DISCONNECTED", "crit", String(err.message || err));
    }
  }

  function connectSSE() {
    if (state.paused) return;
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    const es = new EventSource("/api/events");
    state.eventSource = es;

    es.addEventListener("snapshot", (evt) => {
      state.retryDelay = 1000;
      try {
        renderSnapshot(JSON.parse(evt.data));
      } catch (_) {
        showConnectionState("PARSE ERROR", "warn", "Malformed snapshot payload");
      }
    });

    es.onerror = () => {
      es.close();
      state.eventSource = null;
      if (state.paused) return;
      const age = state.lastSnapshotAt ? `${Math.round((Date.now() - state.lastSnapshotAt) / 1000)}s ago` : "no data yet";
      showConnectionState("RECONNECTING", "warn", `last update ${age}`);
      clearTimeout(state.retryTimer);
      state.retryTimer = setTimeout(connectSSE, state.retryDelay);
      state.retryDelay = Math.min(15000, state.retryDelay * 1.5);
    };
  }

  function togglePause() {
    state.paused = !state.paused;
    if (state.paused) {
      clearTimeout(state.retryTimer);
      if (state.eventSource) {
        state.eventSource.close();
        state.eventSource = null;
      }
      setPill(el("status-pill"), "warn", "PAUSED");
    } else {
      connectSSE();
    }
  }

  function stepPixelShift() {
    if (!state.pixelShiftEnabled || STATIC_MODE) return;
    const offsets = [
      [0, 0], [2, 1], [3, -1], [1, -2], [-2, -2], [-3, 1], [-1, 2], [2, 2],
    ];
    state.shiftStep = (state.shiftStep + 1) % offsets.length;
    const [dx, dy] = offsets[state.shiftStep];
    el("shell").style.transform = `translate(${dx}px, ${dy}px)`;
  }

  let storedTheme = null;
  let storedDensity = null;
  try {
    storedTheme = window.localStorage.getItem("watchglass-theme");
    storedDensity = window.localStorage.getItem("watchglass-density");
  } catch (_) { /* ignore */ }
  applyTheme(params.get("theme") || storedTheme || DEFAULT_THEME, false);
  applyDensity(params.get("density") || storedDensity || "distance", false);

  el("theme-btn").addEventListener("click", cycleTheme);
  el("density-btn").addEventListener("click", toggleDensity);
  document.addEventListener("keydown", (evt) => {
    if (evt.ctrlKey || evt.metaKey || evt.altKey) return;
    if (evt.key === "t" || evt.key === "T") cycleTheme();
    else if (evt.key === "d" || evt.key === "D") toggleDensity();
    else if (evt.key === "p" || evt.key === "P") togglePause();
    else if (evt.key === "r" || evt.key === "R") fetchOnce();
  });

  fetchOnce().then(() => {
    if (!STATIC_MODE) connectSSE();
  });
  setInterval(stepPixelShift, 75000);
})();
