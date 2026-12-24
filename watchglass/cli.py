"""Command-line entry point for watchglass."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
import signal
import sys
import threading

from . import __version__
from .collectors.registry import TelemetryRegistry
from .config import VALID_DENSITIES, VALID_THEMES, load_config
from .server import WatchglassDaemon
from .viewer import run_viewer


def _apply_overrides(args: argparse.Namespace):
    cfg = load_config(args.config)
    overrides: dict = {}
    if getattr(args, "host", None) is not None:
        overrides["host"] = args.host
    if getattr(args, "port", None) is not None:
        overrides["port"] = args.port
    if getattr(args, "allow_lan", False):
        overrides["allow_lan"] = True
    if getattr(args, "interval", None) is not None:
        overrides["interval_seconds"] = args.interval
    if getattr(args, "theme", None) is not None:
        overrides["theme"] = args.theme
    if getattr(args, "density", None) is not None:
        overrides["density"] = args.density
    if getattr(args, "windowed", False):
        overrides["fullscreen"] = False
    if getattr(args, "fullscreen", False):
        overrides["fullscreen"] = True
    if getattr(args, "no_pixel_shift", False):
        overrides["pixel_shift"] = False
    return replace(cfg, **overrides) if overrides else cfg


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="watchglass", description="Editorial Linux system telemetry instrument")
    parser.add_argument("--version", action="version", version=f"watchglass {__version__}")
    parser.add_argument("--config", default=None, help="Path to TOML config file")

    sub = parser.add_subparsers(dest="command")

    def _add_config_flag(p: argparse.ArgumentParser) -> None:
        # Use SUPPRESS so a subparser without --config does not clobber a root-level --config value.
        p.add_argument("--config", default=argparse.SUPPRESS, help="Path to TOML config file")

    def _add_server_flags(p: argparse.ArgumentParser) -> None:
        _add_config_flag(p)
        p.add_argument("--host", help="Bind address (default: 127.0.0.1)")
        p.add_argument("--port", type=int, help="Bind port (default: 8787)")
        p.add_argument("--allow-lan", action="store_true", help="Explicitly permit non-loopback bind")
        p.add_argument("--interval", type=float, help="Collection interval in seconds")
        p.add_argument("--theme", choices=VALID_THEMES, help="Default theme")
        p.add_argument("--density", choices=VALID_DENSITIES, help="Display density (distance or compact)")
        p.add_argument("--no-pixel-shift", action="store_true", help="Disable burn-in pixel shift")
        p.add_argument("--fixture", help="Serve a static JSON snapshot fixture instead of live collectors")

    p_snap = sub.add_parser("snapshot", help="Print a single JSON telemetry snapshot and exit")
    _add_config_flag(p_snap)
    p_snap.add_argument("--pretty", action="store_true", help="Pretty-print JSON output")

    p_daemon = sub.add_parser("daemon", help="Run the loopback HTTP/SSE telemetry daemon")
    _add_server_flags(p_daemon)

    p_viewer = sub.add_parser("viewer", help="Launch the native GTK4/WebKitGTK 6.0 viewer shell (with GTK3 fallback)")
    _add_config_flag(p_viewer)
    p_viewer.add_argument("--url", help="Daemon base URL (default: from config)")
    p_viewer.add_argument("--theme", choices=VALID_THEMES, help="Initial theme")
    p_viewer.add_argument("--fullscreen", action="store_true", help="Open fullscreen (default)")
    p_viewer.add_argument("--windowed", action="store_true", help="Open as a normal window")
    p_viewer.add_argument("--width", type=int, default=1920)
    p_viewer.add_argument("--height", type=int, default=1080)

    p_run = sub.add_parser("run", help="Run daemon and native viewer together")
    _add_server_flags(p_run)
    p_run.add_argument("--fullscreen", action="store_true", help="Open fullscreen")
    p_run.add_argument("--windowed", action="store_true", help="Open as a normal window")
    p_run.add_argument("--width", type=int, default=1920)
    p_run.add_argument("--height", type=int, default=1080)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "snapshot"

    if cmd == "snapshot":
        cfg = _apply_overrides(args)
        reg = TelemetryRegistry(cfg)
        snap = reg.collect()
        print(json.dumps(snap, indent=2 if args.pretty else None))
        return 0

    if cmd == "daemon":
        cfg = _apply_overrides(args)
        daemon = WatchglassDaemon(cfg, fixture_path=args.fixture)
        done = threading.Event()

        def _handle(_sig: int, _frame: object) -> None:
            done.set()

        signal.signal(signal.SIGTERM, _handle)
        signal.signal(signal.SIGINT, _handle)
        daemon.start()
        print(f"watchglass daemon listening on {daemon.url}", flush=True)
        try:
            done.wait()
        finally:
            daemon.stop()
        return 0

    if cmd == "viewer":
        cfg = _apply_overrides(args)
        url = args.url or f"http://{cfg.host}:{cfg.port}"
        return run_viewer(
            url=url,
            fullscreen=cfg.fullscreen,
            width=args.width,
            height=args.height,
            theme=args.theme,
        )

    if cmd == "run":
        cfg = _apply_overrides(args)
        daemon = WatchglassDaemon(cfg, fixture_path=args.fixture)
        daemon.start()
        try:
            return run_viewer(
                url=daemon.url,
                fullscreen=cfg.fullscreen,
                width=args.width,
                height=args.height,
                theme=cfg.theme,
            )
        finally:
            daemon.stop()

    print(f"Unknown command: {cmd}", file=sys.stderr)
    return 2
