"""Loopback-only HTTP + 1 Hz SSE telemetry server (Python 3 stdlib)."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import mimetypes
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .collectors.registry import TelemetryRegistry
from .config import Config

WEB_DIR = (Path(__file__).resolve().parent / "web").resolve()

CSP_HEADER = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'none'"
)


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_bind_host(host: str, allow_lan: bool = False) -> None:
    if not allow_lan and not is_loopback_host(host):
        raise ValueError(
            f"Refusing to bind non-loopback address {host!r} without explicit allow_lan=True"
        )


def resolve_static_path(req_path: str, web_dir: Path = WEB_DIR) -> Path | None:
    """Safely map URL path to a file strictly inside web_dir."""
    if req_path == "/":
        candidate = web_dir / "index.html"
    elif req_path.startswith("/static/"):
        rel = req_path.removeprefix("/static/")
        if not rel or "\x00" in rel:
            return None
        candidate = web_dir / rel
    else:
        return None
    try:
        resolved = candidate.resolve(strict=True)
    except OSError:
        return None
    if not resolved.is_relative_to(web_dir.resolve()) or not resolved.is_file():
        return None
    return resolved


class SnapshotStore:
    """Holds the latest JSON snapshot and notifies SSE subscribers."""

    def __init__(self, initial: dict[str, Any]) -> None:
        self._cond = threading.Condition()
        self._snapshot = initial
        self._seq = 1
        self._payload = json.dumps(initial, separators=(",", ":")).encode("utf-8")

    def update(self, snapshot: dict[str, Any]) -> None:
        payload = json.dumps(snapshot, separators=(",", ":")).encode("utf-8")
        with self._cond:
            self._snapshot = snapshot
            self._payload = payload
            self._seq += 1
            self._cond.notify_all()

    def current(self) -> tuple[int, bytes]:
        with self._cond:
            return (self._seq, self._payload)

    def wait_next(self, last_seq: int, timeout: float = 15.0) -> tuple[int, bytes | None]:
        with self._cond:
            if self._seq == last_seq:
                self._cond.wait(timeout=timeout)
            if self._seq == last_seq:
                return (self._seq, None)
            return (self._seq, self._payload)

    def wake_all(self) -> None:
        with self._cond:
            self._cond.notify_all()


class WatchglassHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        store: SnapshotStore,
        stop_event: threading.Event,
    ) -> None:
        self.store = store
        self.stop_event = stop_event
        super().__init__(server_address, _Handler)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _add_security_headers(self, no_store: bool = False) -> None:
        self.send_header("Content-Security-Policy", CSP_HEADER)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if no_store:
            self.send_header("Cache-Control", "no-store")
        else:
            self.send_header("Cache-Control", "no-cache")

    def _send_bytes(self, code: int, body: bytes, content_type: str, no_store: bool = False) -> None:
        self.send_response(code)
        self._add_security_headers(no_store=no_store)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/api/health":
            body = json.dumps({"ok": True, "version": __version__}).encode("utf-8")
            self._send_bytes(HTTPStatus.OK, body, "application/json; charset=utf-8", no_store=True)
            return

        if route == "/api/snapshot":
            _seq, payload = self.server.store.current()  # type: ignore[attr-defined]
            self._send_bytes(HTTPStatus.OK, payload, "application/json; charset=utf-8", no_store=True)
            return

        if route == "/api/events":
            self._serve_sse()
            return

        target = resolve_static_path(route)
        if target is None:
            self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found\n", "text/plain; charset=utf-8", no_store=True)
            return

        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype, no_store=False)

    def _serve_sse(self) -> None:
        srv: WatchglassHTTPServer = self.server  # type: ignore[assignment]
        self.send_response(HTTPStatus.OK)
        self._add_security_headers(no_store=True)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Connection", "close")
        self.end_headers()

        seq, payload = srv.store.current()
        try:
            self.wfile.write(b"retry: 2000\n")
            self.wfile.write(b"event: snapshot\ndata: " + payload + b"\n\n")
            self.wfile.flush()
            while not srv.stop_event.is_set():
                seq, next_payload = srv.store.wait_next(seq, timeout=10.0)
                if srv.stop_event.is_set():
                    break
                if next_payload is None:
                    self.wfile.write(b": keepalive\n\n")
                else:
                    self.wfile.write(b"event: snapshot\ndata: " + next_payload + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


class WatchglassDaemon:
    """Manages collector thread and HTTP/SSE server lifecycle."""

    def __init__(self, config: Config, fixture_path: str | Path | None = None) -> None:
        validate_bind_host(config.host, allow_lan=config.allow_lan)
        self.config = config
        self.fixture_path = Path(fixture_path) if fixture_path else None
        self.stop_event = threading.Event()
        self._registry: TelemetryRegistry | None = None

        if self.fixture_path is not None:
            initial = json.loads(self.fixture_path.read_text(encoding="utf-8"))
        else:
            self._registry = TelemetryRegistry(config)
            # Prime delta-based collectors briefly so the very first snapshot is clean
            self._registry.collect()
            time.sleep(0.15)
            initial = self._registry.collect()

        self.store = SnapshotStore(initial)
        self.httpd = WatchglassHTTPServer((config.host, config.port), self.store, self.stop_event)
        self.bound_host, self.bound_port = self.httpd.server_address[:2]
        self._http_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)

    @property
    def url(self) -> str:
        return f"http://{self.bound_host}:{self.bound_port}"

    def _poll_loop(self) -> None:
        if self._registry is None:
            # Fixture mode serves static deterministic data
            self.stop_event.wait()
            return
        while not self.stop_event.is_set():
            started = time.monotonic()
            snapshot = self._registry.collect()
            self.store.update(snapshot)
            elapsed = time.monotonic() - started
            wait_for = max(0.1, self.config.interval_seconds - elapsed)
            self.stop_event.wait(wait_for)

    def start(self) -> None:
        self._http_thread.start()
        self._poll_thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.store.wake_all()
        self.httpd.shutdown()
        self.httpd.server_close()
        self._http_thread.join(timeout=2.0)
        self._poll_thread.join(timeout=2.0)
