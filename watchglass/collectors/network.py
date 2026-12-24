"""Network interface addresses, link state, and throughput collector."""

from __future__ import annotations

import json
from pathlib import Path
import time

from .base import RingBuffer, read_text, run_bounded, safe_delta

VIRTUAL_PREFIXES = ("lo", "veth", "docker", "br-", "virbr", "vnet", "cni", "flannel", "tun", "tap")


def is_physical_iface(name: str) -> bool:
    return not any(name == p or name.startswith(p) for p in VIRTUAL_PREFIXES)


def parse_net_dev(text: str) -> dict[str, tuple[int, int]]:
    """Parse /proc/net/dev returning {iface: (rx_bytes, tx_bytes)} for real interfaces."""
    result: dict[str, tuple[int, int]] = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        name = name.strip()
        if not name or not is_physical_iface(name):
            continue
        fields = rest.split()
        if len(fields) < 10:
            continue
        try:
            result[name] = (int(fields[0]), int(fields[8]))
        except ValueError:
            continue
    return result


def parse_ip_json(text: str) -> list[dict]:
    """Parse `ip -j addr` JSON output into compact interface descriptors."""
    try:
        raw = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(raw, list):
        return []
    items: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("ifname", ""))
        if not name or not is_physical_iface(name):
            continue
        ipv4: list[str] = []
        ipv6: list[str] = []
        for addr in entry.get("addr_info", []):
            if not isinstance(addr, dict):
                continue
            local = str(addr.get("local", ""))
            scope = str(addr.get("scope", ""))
            if not local or scope == "link":
                continue
            if addr.get("family") == "inet":
                ipv4.append(local)
            elif addr.get("family") == "inet6":
                ipv6.append(local)
        items.append({
            "name": name,
            "state": str(entry.get("operstate", "UNKNOWN")).upper(),
            "ipv4": ipv4,
            "ipv6": ipv6,
        })
    return items


class NetworkCollector:
    def __init__(
        self,
        history_length: int = 60,
        proc_root: str | Path = "/proc",
        sys_root: str | Path = "/sys",
    ) -> None:
        self.proc_root = Path(proc_root)
        self.sys_root = Path(sys_root)
        self._prev_counters: dict[str, tuple[int, int]] | None = None
        self._prev_time: float | None = None
        self._rx_hist = RingBuffer(history_length)
        self._tx_hist = RingBuffer(history_length)
        self._cached_ifaces: list[dict] = []
        self._last_addr_scan: float = 0.0
        self._session_rx: int = 0
        self._session_tx: int = 0

    def _iface_speed_mbps(self, name: str) -> int | None:
        raw = read_text(self.sys_root / "class" / "net" / name / "speed").strip()
        if not raw:
            return None
        try:
            speed = int(raw)
        except ValueError:
            return None
        return speed if speed > 0 else None

    def _refresh_ifaces(self, now_mono: float) -> list[dict]:
        if self._cached_ifaces and (now_mono - self._last_addr_scan) < 10.0:
            return self._cached_ifaces
        self._last_addr_scan = now_mono
        raw = run_bounded(["ip", "-j", "addr"], timeout=2.0)
        ifaces = parse_ip_json(raw) if raw else []
        for iface in ifaces:
            iface["speed_mbps"] = self._iface_speed_mbps(iface["name"])
        ifaces.sort(key=lambda i: (0 if i["ipv4"] else 1, 0 if i["state"] == "UP" else 1, i["name"]))
        self._cached_ifaces = ifaces
        return ifaces

    def collect(self, now_mono: float | None = None) -> dict:
        mono = time.monotonic() if now_mono is None else now_mono
        counters = parse_net_dev(read_text(self.proc_root / "net" / "dev"))
        rx_mbps = tx_mbps = 0.0
        total_rx = sum(v[0] for v in counters.values())
        total_tx = sum(v[1] for v in counters.values())

        if self._prev_counters is not None and self._prev_time is not None:
            dt_s = max(0.05, mono - self._prev_time)
            d_rx = sum(
                safe_delta(float(rx), float(self._prev_counters[n][0]))
                for n, (rx, _) in counters.items()
                if n in self._prev_counters
            )
            d_tx = sum(
                safe_delta(float(tx), float(self._prev_counters[n][1]))
                for n, (_, tx) in counters.items()
                if n in self._prev_counters
            )
            self._session_rx += int(d_rx)
            self._session_tx += int(d_tx)
            rx_mbps = round((d_rx * 8.0) / (1_000_000.0 * dt_s), 2)
            tx_mbps = round((d_tx * 8.0) / (1_000_000.0 * dt_s), 2)
            self._rx_hist.append(rx_mbps)
            self._tx_hist.append(tx_mbps)

        self._prev_counters = counters
        self._prev_time = mono

        ifaces = self._refresh_ifaces(mono)
        primary = ifaces[0] if ifaces else None

        return {
            "primary": primary,
            "interfaces": ifaces,
            "rx_mbps": rx_mbps,
            "tx_mbps": tx_mbps,
            "total_rx_bytes": total_rx,
            "total_tx_bytes": total_tx,
            "session_rx_bytes": self._session_rx,
            "session_tx_bytes": self._session_tx,
            "rx_history": self._rx_hist.values(),
            "tx_history": self._tx_hist.values(),
        }
