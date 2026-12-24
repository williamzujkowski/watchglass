"""Unit tests for watchglass HTTP/SSE server and security invariants."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request

from watchglass.config import Config
from watchglass.server import CSP_HEADER, WatchglassDaemon, resolve_static_path, validate_bind_host


class TestServer(unittest.TestCase):
    def test_refuses_non_loopback_without_opt_in(self):
        with self.assertRaises(ValueError):
            validate_bind_host("0.0.0.0", allow_lan=False)
        with self.assertRaises(ValueError):
            validate_bind_host("198.51.100.10", allow_lan=False)
        # Allowed when loopback or explicitly opted in
        validate_bind_host("127.0.0.1", allow_lan=False)
        validate_bind_host("::1", allow_lan=False)
        validate_bind_host("localhost", allow_lan=False)
        validate_bind_host("0.0.0.0", allow_lan=True)

    def test_static_path_blocks_traversal(self):
        self.assertIsNotNone(resolve_static_path("/"))
        self.assertIsNotNone(resolve_static_path("/static/app.js"))
        self.assertIsNone(resolve_static_path("/static/../server.py"))
        self.assertIsNone(resolve_static_path("/static/../../etc/passwd"))
        self.assertIsNone(resolve_static_path("/static/nonexistent.js"))

    def test_http_endpoints_headers_and_sse(self):
        fixture = {
            "schema": 1,
            "timestamp": "2026-12-24T15:00:00+00:00",
            "host": {"hostname": "fixture-host"},
            "cpu": {"total_pct": 12.5, "history": [10.0, 12.5]},
            "memory": {},
            "processes": [],
            "disk": {"mounts": [], "io": {}},
            "network": {},
            "gpu": None,
            "services": {"systemd": {"available": True, "failed_count": 0, "failed": []}},
            "alerts": [],
            "meta": {"version": "0.1.0", "interval_seconds": 1.0},
        }
        with tempfile.TemporaryDirectory() as tmp:
            fpath = Path(tmp) / "fixture.json"
            fpath.write_text(json.dumps(fixture), encoding="utf-8")
            cfg = Config(host="127.0.0.1", port=0)
            daemon = WatchglassDaemon(cfg, fixture_path=fpath)
            daemon.start()
            try:
                # /api/health
                with urllib.request.urlopen(f"{daemon.url}/api/health", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Security-Policy"), CSP_HEADER)
                    self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                    self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
                    self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                    self.assertTrue(json.loads(resp.read())["ok"])

                # /api/snapshot
                with urllib.request.urlopen(f"{daemon.url}/api/snapshot", timeout=3) as resp:
                    snap = json.loads(resp.read())
                    self.assertEqual(snap["host"]["hostname"], "fixture-host")

                # /api/events SSE framing
                with urllib.request.urlopen(f"{daemon.url}/api/events", timeout=3) as resp:
                    self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
                    line_retry = resp.readline().decode("utf-8")
                    line_event = resp.readline().decode("utf-8")
                    line_data = resp.readline().decode("utf-8")
                    self.assertTrue(line_retry.startswith("retry:"))
                    self.assertEqual(line_event.strip(), "event: snapshot")
                    self.assertTrue(line_data.startswith("data: "))
                    payload = json.loads(line_data.removeprefix("data: "))
                    self.assertEqual(payload["host"]["hostname"], "fixture-host")

                # /static/tokens.css
                with urllib.request.urlopen(f"{daemon.url}/static/tokens.css", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("text/css", resp.headers.get("Content-Type", ""))

                # Traversal blocked
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{daemon.url}/static/../server.py", timeout=3)
                self.assertEqual(ctx.exception.code, 404)
                ctx.exception.close()
            finally:
                daemon.stop()


if __name__ == "__main__":
    unittest.main()
