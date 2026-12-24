"""Mounted filesystem usage and block-device I/O collector."""

from __future__ import annotations

import os
from pathlib import Path
import re
import time

from .base import RingBuffer, find_hwmon_temps, read_text, safe_delta

REAL_FS_TYPES = {
    "ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "vfat", "exfat", "ntfs3", "fuseblk",
}
PHYSICAL_DISK_RE = re.compile(r"^(nvme\d+n\d+|sd[a-z]+|vd[a-z]+|mmcblk\d+)$")


def parse_mounts(text: str, allowlist: tuple[str, ...] = ()) -> list[tuple[str, str, str]]:
    """Return deduplicated (device, mountpoint, fstype) tuples for real filesystems."""
    seen_devs: set[str] = set()
    result: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        dev, mount, fstype = parts[0], parts[1], parts[2]
        mount = mount.replace("\\040", " ")
        if allowlist:
            if mount not in allowlist:
                continue
        else:
            if fstype not in REAL_FS_TYPES:
                continue
            if mount.startswith(("/snap/", "/var/snap/", "/run/", "/tmp/", "/boot/efi/EFI")):
                continue
            if dev in seen_devs:
                continue
        seen_devs.add(dev)
        result.append((dev, mount, fstype))
    result.sort(key=lambda item: (0 if item[1] == "/" else 1, item[1]))
    return result


def parse_diskstats(text: str) -> tuple[int, int, int, int]:
    """Sum (read_ops, write_ops, read_sectors, write_sectors) across physical disks."""
    r_ops = w_ops = r_sec = w_sec = 0
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 10:
            continue
        name = parts[2]
        if not PHYSICAL_DISK_RE.match(name):
            continue
        try:
            r_ops += int(parts[3])
            r_sec += int(parts[5])
            w_ops += int(parts[7])
            w_sec += int(parts[9])
        except ValueError:
            continue
    return (r_ops, w_ops, r_sec, w_sec)


class DiskCollector:
    def __init__(
        self,
        history_length: int = 60,
        mount_paths: tuple[str, ...] = (),
        proc_root: str | Path = "/proc",
        sys_root: str | Path = "/sys",
    ) -> None:
        self.mount_paths = mount_paths
        self.proc_root = Path(proc_root)
        self.sys_root = Path(sys_root)
        self._prev_stats: tuple[int, int, int, int] | None = None
        self._prev_time: float | None = None
        self._read_hist = RingBuffer(history_length)
        self._write_hist = RingBuffer(history_length)

    def _collect_mounts(self) -> list[dict]:
        mounts = parse_mounts(read_text(self.proc_root / "mounts"), self.mount_paths)
        items: list[dict] = []
        for dev, mount, fstype in mounts:
            try:
                st = os.statvfs(mount)
            except OSError:
                continue
            total = st.f_blocks * st.f_frsize
            avail = st.f_bavail * st.f_frsize
            free_all = st.f_bfree * st.f_frsize
            used = max(0, total - free_all)
            if total <= 0:
                continue
            pct = round((used / (used + avail)) * 100.0, 1) if (used + avail) > 0 else 0.0
            items.append({
                "device": dev,
                "mount": mount,
                "fstype": fstype,
                "total_bytes": total,
                "used_bytes": used,
                "avail_bytes": avail,
                "used_pct": pct,
            })
        return items

    def collect(self, now_mono: float | None = None) -> dict:
        mono = time.monotonic() if now_mono is None else now_mono
        stats = parse_diskstats(read_text(self.proc_root / "diskstats"))
        read_mb_s = write_mb_s = read_iops = write_iops = 0.0

        if self._prev_stats is not None and self._prev_time is not None:
            dt_s = max(0.05, mono - self._prev_time)
            d_ro = safe_delta(float(stats[0]), float(self._prev_stats[0]))
            d_wo = safe_delta(float(stats[1]), float(self._prev_stats[1]))
            d_rs = safe_delta(float(stats[2]), float(self._prev_stats[2]))
            d_ws = safe_delta(float(stats[3]), float(self._prev_stats[3]))
            read_iops = round(d_ro / dt_s, 1)
            write_iops = round(d_wo / dt_s, 1)
            read_mb_s = round((d_rs * 512.0) / (1024.0 * 1024.0 * dt_s), 2)
            write_mb_s = round((d_ws * 512.0) / (1024.0 * 1024.0 * dt_s), 2)
            self._read_hist.append(read_mb_s)
            self._write_hist.append(write_mb_s)

        self._prev_stats = stats
        self._prev_time = mono

        nvme_temps = find_hwmon_temps(self.sys_root / "class" / "hwmon", name_prefixes=("nvme",))
        temp_c = nvme_temps[0][1] if nvme_temps else None

        return {
            "mounts": self._collect_mounts(),
            "io": {
                "read_mb_s": read_mb_s,
                "write_mb_s": write_mb_s,
                "read_iops": read_iops,
                "write_iops": write_iops,
                "read_history": self._read_hist.values(),
                "write_history": self._write_hist.values(),
            },
            "temp_c": temp_c,
        }
