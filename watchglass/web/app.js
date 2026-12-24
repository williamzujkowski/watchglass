/* watchglass — zero-CDN, strict-CSP, textContent-only telemetry renderer */
(function () {
  "use strict";

  const THEMES = ["obsidian", "terafox", "paper"];
  const SVG_NS = "http://www.w3.org/2000/svg";
  const params = new URLSearchParams(window.location.search);
  const STATIC_MODE = params.get("static") === "1";

  let state = {
    theme: "obsidian",
    paused: false,
    lastSnapshotAt: 0,
    lastSnapshot: null,
    eventSource: null,
    retryDelay: 1000,
    retryTimer: null,
    shiftStep: 0,
    pixelShiftEnabled: !STATIC_MODE,
  };

  function el(id) {
    return document.getElementById(id);
  }

  function setText(id, value) {
    const node = el(id);
    if (node) node.textContent = value;
  }

  function clearChildren(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      node.setAttribute(k, String(v));
    }
    return node;
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "—";
    if (bytes >= 1e12) return (bytes / 1e12).toFixed(2) + " TB";
    if (bytes >= 1024 ** 3) return (bytes / 1024 ** 3).toFixed(1) + " GiB";
    if (bytes >= 1024 ** 2) return (bytes / 1024 ** 2).toFixed(0) + " MiB";
    if (bytes >= 1024) return (bytes / 1024).toFixed(0) + " KiB";
    return bytes + " B";
  }

  function applyTheme(name, persist) {
    const chosen = THEMES.includes(name) ? name : "obsidian";
    state.theme = chosen;
    document.documentElement.setAttribute("data-theme", chosen);
    setText("theme-btn", chosen.toUpperCase());
    if (persist) {
      try { window.localStorage.setItem("watchglass-theme", chosen); } catch (_) { /* ignore */ }
    }
  }

  function cycleTheme() {
    const idx = THEMES.indexOf(state.theme);
    applyTheme(THEMES[(idx + 1) % THEMES.length], true);
  }

  function setPill(pillEl, variant, text) {
    if (!pillEl) return;
    pillEl.className = "pill" + (variant ? " pill-" + variant : "");
    const spans = pillEl.querySelectorAll("span");
    if (spans.length >= 2) {
      spans[1].textContent = text;
    } else if (spans.length === 1 && !spans[0].classList.contains("dot")) {
      spans[0].textContent = text;
    } else {
      clearChildren(pillEl);
      pillEl.appendChild(document.createTextNode(text));
    }
  }

  function renderChart(svgId, seriesA, seriesB, fixedMax) {
    const svg = el(svgId);
    if (!svg) return 0;
    clearChildren(svg);

    const W = 400;
    const H = 76;
    const PAD = 5;
    const usableH = H - PAD * 2;

    svg.appendChild(svgEl("line", { x1: 0, y1: PAD, x2: W, y2: PAD, class: "chart-ref" }));
    svg.appendChild(svgEl("line", { x1: 0, y1: H / 2, x2: W, y2: H / 2, class: "chart-ref" }));

    const valsA = Array.isArray(seriesA) ? seriesA : [];
    const valsB = Array.isArray(seriesB) ? seriesB : [];
    const maxObserved = Math.max(
      fixedMax || 0,
      ...valsA,
      ...valsB,
      fixedMax ? fixedMax : 1
    );
    const scaleMax = fixedMax ? fixedMax : Math.ceil(maxObserved * 1.15);

    function pathPoints(arr) {
      if (arr.length === 0) return [];
      const denom = Math.max(1, arr.length - 1);
      return arr.map((v, i) => {
        const x = arr.length === 1 ? W : (i / denom) * W;
        const clamped = Math.max(0, Math.min(scaleMax, Number(v) || 0));
        const y = H - PAD - (clamped / scaleMax) * usableH;
        return [x.toFixed(1), y.toFixed(1)];
      });
    }

    if (valsA.length > 0) {
      const pts = pathPoints(valsA);
      const dLine = pts.map((p, i) => (i === 0 ? "M" : "L") + p[0] + " " + p[1]).join(" ");
      const dArea = dLine + ` L${pts[pts.length - 1][0]} ${H - PAD} L${pts[0][0]} ${H - PAD} Z`;
      svg.appendChild(svgEl("path", { d: dArea, class: "chart-area-1" }));
      svg.appendChild(svgEl("path", { d: dLine, class: "chart-line-1" }));
    }

    if (valsB.length > 0) {
      const ptsB = pathPoints(valsB);
      const dLineB = ptsB.map((p, i) => (i === 0 ? "M" : "L") + p[0] + " " + p[1]).join(" ");
      svg.appendChild(svgEl("path", { d: dLineB, class: "chart-line-2" }));
    }

    return scaleMax;
  }

  function renderCores(cores) {
    const container = el("core-grid");
    if (!container) return;
    if (!Array.isArray(cores) || cores.length === 0) {
      container.classList.add("hidden");
      return;
    }
    container.classList.remove("hidden");
    const cols = cores.length <= 8 ? cores.length : 8;
    container.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;

    if (container.childElementCount !== cores.length) {
      clearChildren(container);
      cores.forEach((_, idx) => {
        const cell = document.createElement("div");
        cell.className = "core-cell";
        const track = document.createElement("div");
        track.className = "core-track";
        const fill = document.createElement("div");
        fill.className = "core-fill";
        track.appendChild(fill);
        const lbl = document.createElement("span");
        lbl.className = "core-lbl";
        lbl.textContent = "C" + idx;
        cell.appendChild(track);
        cell.appendChild(lbl);
        container.appendChild(cell);
      });
    }

    cores.forEach((pct, idx) => {
      const fill = container.children[idx].querySelector(".core-fill");
      const val = Math.max(0, Math.min(100, Number(pct) || 0));
      fill.style.height = Math.max(2, val).toFixed(0) + "%";
      fill.className = "core-fill" + (val >= 90 ? " crit" : val >= 70 ? " warn" : "");
    });
  }

  function formatRate(val) {
    const num = Number(val || 0);
    return num >= 10 ? num.toFixed(1) : num.toFixed(2);
  }

  function formatAge(seconds) {
    const s = Math.max(0, Math.round(Number(seconds || 0)));
    if (s >= 3600) return `${Math.floor(s / 3600)}h ago`;
    if (s >= 60) return `${Math.floor(s / 60)}m ago`;
    return `${s}s ago`;
  }

  function renderProcesses(procs) {
    const tbody = el("proc-body");
    if (!tbody) return;
    clearChildren(tbody);
    const list = Array.isArray(procs) ? procs.slice(0, 7) : [];
    if (list.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 4;
      td.textContent = "No process data";
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    list.forEach((p) => {
      const tr = document.createElement("tr");
      const tdPid = document.createElement("td");
      tdPid.className = "mono";
      tdPid.textContent = String(p.pid);
      const tdName = document.createElement("td");
      tdName.className = "proc-name";
      tdName.textContent = String(p.name || "—");
      const tdCpu = document.createElement("td");
      tdCpu.className = "r mono";
      tdCpu.textContent = Number(p.cpu_pct || 0).toFixed(1) + "%";
      const tdRss = document.createElement("td");
      tdRss.className = "r mono";
      tdRss.textContent = formatBytes(Number(p.rss_bytes || 0));
      tr.append(tdPid, tdName, tdCpu, tdRss);
      tbody.appendChild(tr);
    });
  }

  function renderMounts(mounts) {
    const container = el("mount-list");
    if (!container) return;
    clearChildren(container);
    const list = Array.isArray(mounts) ? mounts.slice(0, 4) : [];
    list.forEach((m) => {
      const pct = Math.max(0, Math.min(100, Number(m.used_pct) || 0));
      const item = document.createElement("div");
      item.className = "mount-item";

      const head = document.createElement("div");
      head.className = "mount-head";
      const path = document.createElement("span");
      path.className = "mount-path";
      path.textContent = String(m.mount);
      const stats = document.createElement("span");
      stats.className = "mount-stats";
      stats.textContent = `${formatBytes(m.used_bytes)} / ${formatBytes(m.total_bytes)} (${pct.toFixed(0)}%)`;
      head.append(path, stats);

      const track = document.createElement("div");
      track.className = "bar-track";
      const fill = document.createElement("div");
      fill.className = "bar-fill" + (pct >= 90 ? " crit" : pct >= 75 ? " warn" : "");
      fill.style.width = pct.toFixed(1) + "%";
      track.appendChild(fill);

      const sub = document.createElement("div");
      sub.className = "mount-sub";
      const fsSpan = document.createElement("span");
      fsSpan.textContent = String(m.fstype || "fs") + (m.device ? " · " + String(m.device) : "");
      const freeSpan = document.createElement("span");
      freeSpan.textContent = m.avail_bytes != null ? `${formatBytes(m.avail_bytes)} free` : "";
      sub.append(fsSpan, freeSpan);

      item.append(head, track, sub);
      container.appendChild(item);
    });
  }

  function renderAlerts(alerts, connectionNote) {
    const bar = el("alert-bar");
    const items = el("alert-items");
    const tag = el("alert-tag");
    if (!bar || !items || !tag) return;

    const list = Array.isArray(alerts) ? alerts.slice() : [];
    if (connectionNote) {
      list.unshift(connectionNote);
    }

    if (list.length === 0) {
      bar.classList.add("hidden");
      return;
    }

    const hasCrit = list.some((a) => a.severity === "crit");
    bar.classList.remove("hidden");
    bar.classList.toggle("warn-only", !hasCrit);
    tag.textContent = hasCrit ? "ATTENTION" : "NOTICE";

    clearChildren(items);
    list.slice(0, 4).forEach((a) => {
      const span = document.createElement("span");
      span.className = "alert-item";
      const title = document.createElement("strong");
      title.textContent = String(a.title || a.code || "Alert");
      span.appendChild(title);
      if (a.detail) {
        const det = document.createElement("span");
        det.className = "detail";
        det.textContent = String(a.detail);
        span.appendChild(det);
      }
      items.appendChild(span);
    });
  }

  function renderSnapshot(snap) {
    state.lastSnapshot = snap;
    state.lastSnapshotAt = Date.now();
    if (snap.meta && typeof snap.meta.pixel_shift === "boolean" && !STATIC_MODE) {
      state.pixelShiftEnabled = snap.meta.pixel_shift;
    }

    // Masthead
    const host = snap.host || {};
    setText("hostname", host.hostname || "unknown");
    const subParts = [host.os, host.kernel ? "kernel " + host.kernel : "", host.cpu_model].filter(Boolean);
    setText("host-sub", subParts.join(" · "));
    setText("uptime", host.uptime_display || "—");
    const load = Array.isArray(host.load) ? host.load.map((v) => Number(v).toFixed(2)).join(" / ") : "—";
    setText("load-inline", "load " + load);
    setText("local-date", host.local_date || "—");
    setText("local-time", host.local_time || "—");
    setText("local-tz", host.timezone || "");

    const net = snap.network || {};
    const primary = net.primary;
    setText("primary-ip", primary && primary.ipv4 && primary.ipv4.length ? primary.ipv4[0] : "No IPv4");
    if (primary) {
      const spd = primary.speed_mbps ? ` · ${primary.speed_mbps} Mb/s` : "";
      setText("primary-iface", `${primary.name} · ${primary.state}${spd}`);
      setText("net-meta", `${primary.name}${spd}`);
    } else {
      setText("primary-iface", "no active link");
      setText("net-meta", "offline");
    }

    // CPU
    const cpu = snap.cpu || {};
    const cpuOk = cpu.available !== false && cpu.total_pct != null;
    el("cpu-pct").closest(".card").classList.toggle("is-stale", !cpuOk);
    setText("cpu-pct", cpuOk ? Number(cpu.total_pct).toFixed(1) : "—");
    setText("cpu-meta", !cpuOk ? "unavailable" : cpu.core_count ? `${cpu.core_count} threads` : "procfs");
    setText("cpu-temp", cpu.temp_c != null ? `${Number(cpu.temp_c).toFixed(0)}°C` : "—");
    setText("cpu-freq", cpu.freq_ghz != null ? `${Number(cpu.freq_ghz).toFixed(2)} GHz` : "—");
    renderChart("cpu-chart", cpu.history || [], [], 100);
    renderCores(cpu.cores_pct || []);

    // Memory & Swap
    const mem = snap.memory || {};
    const memOk = mem.available !== false && mem.total_bytes != null && mem.used_bytes != null;
    el("mem-used").closest(".card").classList.toggle("is-stale", !memOk);
    if (memOk) {
      const usedGiB = (Number(mem.used_bytes) / 1024 ** 3).toFixed(1);
      const totalGiB = (Number(mem.total_bytes) / 1024 ** 3).toFixed(1);
      setText("mem-used", usedGiB);
      setText("mem-unit", `/ ${totalGiB} GiB`);
      setText("mem-pct", `${Number(mem.used_pct || 0).toFixed(0)}%`);
      setText("mem-meta", mem.total_bytes ? `${totalGiB} GiB total` : "—");
      const swapUsed = Number(mem.swap_used_bytes || 0);
      const swapTot = Number(mem.swap_total_bytes || 0);
      setText("swap-val", swapTot > 0 ? `${(swapUsed / 1024 ** 3).toFixed(1)}G` : "off");
      const memUsedPct = Math.max(0, Math.min(100, Number(mem.used_pct) || 0));
      const memCachedPct = Math.max(0, Math.min(100 - memUsedPct, Number(mem.cached_pct) || 0));
      el("mem-bar-used").style.width = memUsedPct.toFixed(1) + "%";
      el("mem-bar-used").className = "bar-fill" + (memUsedPct >= 90 ? " crit" : memUsedPct >= 80 ? " warn" : "");
      el("mem-bar-cached").style.width = memCachedPct.toFixed(1) + "%";
      setText("mem-caption-left", `active ${usedGiB} GiB · cached ${(Number(mem.cached_bytes || 0) / 1024 ** 3).toFixed(1)} GiB`);
      setText("mem-caption-right", `avail ${(Number(mem.available_bytes || 0) / 1024 ** 3).toFixed(1)} GiB`);
    } else {
      setText("mem-used", "—");
      setText("mem-unit", "GiB");
      setText("mem-pct", "—");
      setText("mem-meta", "unavailable");
      setText("swap-val", "—");
      el("mem-bar-used").style.width = "0%";
      el("mem-bar-cached").style.width = "0%";
      setText("mem-caption-left", "active — · cached —");
      setText("mem-caption-right", "avail —");
    }

    renderProcesses(snap.processes || []);

    // GPU
    const gpuCard = el("gpu-card");
    const gpu = snap.gpu;
    const svc = snap.services || {};
    if (gpu) {
      gpuCard.classList.remove("hidden");
      gpuCard.classList.toggle("is-stale", Boolean(gpu.stale));
      setText("gpu-kicker", gpu.name || "GPU");
      setText("gpu-util", gpu.utilization_pct != null ? Number(gpu.utilization_pct).toFixed(0) : "—");
      setText("gpu-temp", gpu.temp_c != null ? `${Number(gpu.temp_c).toFixed(0)}°C` : "—");
      const pwr = gpu.power_w != null ? `${Number(gpu.power_w).toFixed(0)}W` : "—";
      const lim = gpu.power_limit_w != null ? ` / ${Number(gpu.power_limit_w).toFixed(0)}W` : "";
      setText("gpu-power", pwr + lim);
      const vramPct = Math.max(0, Math.min(100, Number(gpu.memory_pct) || 0));
      el("gpu-vram-bar").style.width = vramPct.toFixed(1) + "%";
      el("gpu-vram-bar").className = "bar-fill" + (vramPct >= 92 ? " crit" : vramPct >= 80 ? " warn" : "");
      setText(
        "gpu-vram-left",
        `VRAM ${(Number(gpu.memory_used_bytes || 0) / 1024 ** 3).toFixed(1)} / ${(Number(gpu.memory_total_bytes || 0) / 1024 ** 3).toFixed(1)} GiB (${vramPct.toFixed(0)}%)`
      );
      const ageSuffix = gpu.stale && gpu.age_seconds != null ? ` · stale ${formatAge(gpu.age_seconds)}` : "";
      setText("gpu-source", gpu.source + ageSuffix);
      renderChart("gpu-chart", gpu.util_history || [], (gpu.power_history || []).map((w) => Math.min(100, w / 3.5)), 100);
      const drv = svc.driver;
      if (drv) {
        setPill(el("gpu-driver-pill"), drv.mismatch ? "crit" : "ok", drv.mismatch ? "DRV MISMATCH" : "DRIVER OK");
      } else {
        setPill(el("gpu-driver-pill"), gpu.stale ? "warn" : "ok", gpu.stale ? "STALE" : "ONLINE");
      }
    } else {
      gpuCard.classList.add("hidden");
    }

    // Services
    const ai = svc.merlin_ai;
    el("row-ai").classList.toggle("hidden", !ai);
    if (ai) {
      const mode = String(ai.mode || "unknown").toUpperCase();
      const variant = ai.mode === "ai" && ai.ready ? "ok" : ai.mode === "gaming" ? "accent" : "warn";
      setPill(el("ai-pill"), variant, mode);
      const parts = [ai.up ? "controller up" : "controller down", ai.ready ? "ready" : "not ready"];
      if (ai.busy) parts.push("busy");
      if (ai.generation != null) parts.push("gen " + ai.generation);
      setText("ai-detail", parts.join(" · "));
    }

    const ci = svc.ci_runner;
    el("row-ci").classList.toggle("hidden", !ci);
    if (ci) {
      const mode = String(ci.mode || "unknown").toUpperCase();
      setPill(el("ci-pill"), ci.mode === "serving" ? "ok" : ci.mode === "error" ? "crit" : "warn", mode);
      setText("ci-detail", `${ci.slots_registered || 0} JIT slot(s) registered`);
      const slotsEl = el("ci-slots");
      clearChildren(slotsEl);
      const slots = Array.isArray(ci.slots) && ci.slots.length > 0
        ? ci.slots
        : Array.from({ length: Math.min(3, ci.slots_registered || 0) }, (_, i) => ({ id: String(i + 1), active: true }));
      slots.slice(0, 4).forEach((s) => {
        const chip = document.createElement("span");
        chip.className = "slot-chip" + (s.active ? " active" : "");
        chip.textContent = "0" + s.id;
        slotsEl.appendChild(chip);
      });
    }

    const sun = svc.sunshine;
    el("row-sunshine").classList.toggle("hidden", !sun || !sun.available);
    if (sun && sun.available) {
      setPill(el("sunshine-pill"), sun.running ? "ok" : "warn", sun.running ? "LISTENING" : "STOPPED");
    }

    const backups = Array.isArray(svc.backups) ? svc.backups : [];
    el("row-backups").classList.toggle("hidden", backups.length === 0);
    if (backups.length > 0) {
      const bPills = el("backups-pills");
      clearChildren(bPills);
      backups.forEach((b) => {
        const chip = document.createElement("span");
        const v = b.ok === false ? "crit" : b.stale ? "warn" : b.ok === true ? "ok" : "";
        chip.className = "pill" + (v ? " pill-" + v : "");
        chip.textContent = String(b.name || "").toUpperCase();
        bPills.appendChild(chip);
      });
    }

    const apt = svc.apt_updates;
    el("row-apt").classList.toggle("hidden", !apt);
    if (apt) {
      const sec = Number(apt.security || 0);
      const pend = Number(apt.pending || 0);
      const v = sec > 0 ? "warn" : pend > 0 ? "accent" : "ok";
      setPill(el("apt-pill"), v, `${pend} PENDING${sec > 0 ? ` (${sec} SEC)` : ""}`);
    }

    const sd = svc.systemd || {};
    const fCount = Number(sd.failed_count || 0);
    setPill(el("systemd-pill"), !sd.available ? "" : fCount > 0 ? "crit" : "ok", !sd.available ? "N/A" : `${fCount} FAILED`);
    const fl = el("failed-list");
    const hn = el("healthy-note");
    if (fCount > 0 && Array.isArray(sd.failed)) {
      fl.classList.remove("hidden");
      if (hn) hn.classList.add("hidden");
      clearChildren(fl);
      sd.failed.slice(0, 5).forEach((u) => {
        const li = document.createElement("li");
        const n = document.createElement("span");
        n.className = "u-name";
        n.textContent = String(u.unit);
        const s = document.createElement("span");
        s.className = "u-state";
        s.textContent = String(u.state || "failed");
        li.append(n, s);
        fl.appendChild(li);
      });
      if (sd.failed.length > 5) {
        const li = document.createElement("li");
        const n = document.createElement("span");
        n.className = "u-state";
        n.textContent = `+${sd.failed.length - 5} more failed unit(s)`;
        li.appendChild(n);
        fl.appendChild(li);
      }
    } else {
      fl.classList.add("hidden");
      if (hn) hn.classList.toggle("hidden", !sd.available);
    }

    // Network
    const netOk = net.available !== false && net.rx_mbps != null && net.tx_mbps != null;
    el("net-rx").closest(".card").classList.toggle("is-stale", !netOk);
    setText("net-rx", netOk ? formatRate(net.rx_mbps) : "—");
    setText("net-tx", netOk ? formatRate(net.tx_mbps) : "—");
    const netMax = renderChart("net-chart", net.rx_history || [], net.tx_history || [], 0);
    setText("net-chart-scale", netOk ? `auto 0–${netMax} Mb/s` : "unavailable");
    setText("net-total-rx", `total RX ${net.total_rx_bytes != null ? formatBytes(Number(net.total_rx_bytes)) : "—"}`);
    setText("net-total-tx", `total TX ${net.total_tx_bytes != null ? formatBytes(Number(net.total_tx_bytes)) : "—"}`);

    // Disk
    const disk = snap.disk || {};
    const io = disk.io || {};
    const diskOk = disk.available !== false && io.read_mb_s != null && io.write_mb_s != null;
    el("disk-read").closest(".card").classList.toggle("is-stale", !diskOk);
    setText("disk-read", diskOk ? formatRate(io.read_mb_s) : "—");
    setText("disk-write", diskOk ? formatRate(io.write_mb_s) : "—");
    setText("disk-io-meta", diskOk ? `${Number(io.read_iops || 0).toFixed(0)} R / ${Number(io.write_iops || 0).toFixed(0)} W IOPS` : "unavailable");
    const diskMax = renderChart("disk-chart", io.read_history || [], io.write_history || [], 0);
    setText("disk-chart-scale", diskOk ? `auto 0–${diskMax} MB/s` : "unavailable");

    renderMounts(disk.mounts || []);
    const nvme = disk.nvme;
    setText("storage-meta", nvme && nvme.model ? nvme.model : `${(disk.mounts || []).length} mount(s)`);
    const smart = el("smart-strip");
    if (nvme) {
      smart.classList.remove("hidden");
      setText("nvme-spare", nvme.spare_pct != null ? `${Number(nvme.spare_pct).toFixed(0)}%` : "—");
      setText("nvme-temp", disk.temp_c != null ? `${Number(disk.temp_c).toFixed(0)}°C` : "—");
      setText("nvme-tb", nvme.total_read_tb != null ? `${nvme.total_read_tb} / ${nvme.total_written_tb} TB` : "—");
      setText("nvme-err", `${nvme.media_errors || 0} / warn ${nvme.critical_warning || 0}`);
    } else {
      smart.classList.add("hidden");
    }

    // Alerts & status pill
    const meta = snap.meta || {};
    const hasCollectorErrors = Array.isArray(meta.collector_errors) && meta.collector_errors.length > 0;
    if (!state.paused) {
      const hasCrit = (snap.alerts || []).some((a) => a.severity === "crit");
      if (hasCollectorErrors) {
        setPill(el("status-pill"), "warn", "DEGRADED");
      } else {
        setPill(el("status-pill"), hasCrit ? "warn" : "ok", "LIVE");
      }
      el("shell").classList.remove("disconnected-dim");
    }
    renderAlerts(snap.alerts || [], null);

    // Footer
    const errs = hasCollectorErrors
      ? ` · collector errors: ${meta.collector_errors.join(", ")}`
      : "";
    setText("footer-left", `watchglass v${meta.version || "0.2.1"} · ${window.location.host} · ${meta.interval_seconds || 1}s SSE${errs}`);
  }

  function showConnectionState(label, variant, detail) {
    setPill(el("status-pill"), variant, label);
    el("shell").classList.toggle("disconnected-dim", variant === "crit" || variant === "warn");
    const alerts = state.lastSnapshot ? state.lastSnapshot.alerts || [] : [];
    renderAlerts(alerts, {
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

  // Initialize theme (URL query > localStorage > obsidian)
  let stored = null;
  try { stored = window.localStorage.getItem("watchglass-theme"); } catch (_) { /* ignore */ }
  applyTheme(params.get("theme") || stored || "obsidian", false);

  el("theme-btn").addEventListener("click", cycleTheme);
  document.addEventListener("keydown", (evt) => {
    if (evt.ctrlKey || evt.metaKey || evt.altKey) return;
    if (evt.key === "t" || evt.key === "T") cycleTheme();
    else if (evt.key === "p" || evt.key === "P") togglePause();
    else if (evt.key === "r" || evt.key === "R") fetchOnce();
  });

  fetchOnce().then(() => {
    if (!STATIC_MODE) connectSSE();
  });
  setInterval(stepPixelShift, 75000);
})();
