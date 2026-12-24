"""Portable local AI inference telemetry collector (Ollama /api/ps + gateway JSON).

Reads only strictly loopback Ollama status (never external hosts) and an optional
numeric-only gateway telemetry JSON file. Returns None when neither source exists
so non-AI hosts cleanly omit the inference panel.
"""

from __future__ import annotations

import json
from pathlib import Path
import time
import urllib.error
import urllib.request

from .base import RingBuffer, read_text


def parse_ollama_ps(payload: object) -> dict | None:
    if not isinstance(payload, dict):
        return None
    models = payload.get("models")
    if not isinstance(models, list) or not models:
        return None
    entry = models[0]
    if not isinstance(entry, dict):
        return None
    details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
    size = entry.get("size")
    size_vram = entry.get("size_vram")
    ctx = entry.get("context_length")
    return {
        "name": str(entry.get("name") or entry.get("model") or ""),
        "parameter_size": str(details.get("parameter_size") or "") or None,
        "quantization": str(details.get("quantization_level") or "") or None,
        "size_bytes": int(size) if isinstance(size, (int, float)) else None,
        "size_vram_bytes": int(size_vram) if isinstance(size_vram, (int, float)) else None,
        "context_length": int(ctx) if isinstance(ctx, (int, float)) else None,
        "runner": str(entry.get("runner") or "") or None,
    }


def parse_gateway_telemetry(text: str) -> dict | None:
    if not text:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    state = str(data.get("state") or "idle")
    if state not in {"idle", "queued", "prefilling", "streaming"}:
        state = "idle"
    reqs = data.get("requests_total") if isinstance(data.get("requests_total"), dict) else {}

    def _flt(key: str) -> float | None:
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        return round(float(v), 2)

    def _int(key: str) -> int | None:
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, int):
            return None
        return v

    return {
        "state": state,
        "streaming": bool(data.get("streaming", False)),
        "active_profile": str(data["active_profile"]) if data.get("active_profile") else None,
        "queue_depth": int(data.get("queue_depth") or 0),
        "stream_chunks": int(data.get("stream_chunks") or 0),
        "live_tok_s": _flt("live_tok_s"),
        "ttft_s": _flt("ttft_s"),
        "last_profile": str(data["last_profile"]) if data.get("last_profile") else None,
        "last_tok_s": _flt("last_tok_s"),
        "last_prompt_tok_s": _flt("last_prompt_tok_s"),
        "last_ttft_s": _flt("last_ttft_s"),
        "last_load_s": _flt("last_load_s"),
        "last_eval_tokens": _int("last_eval_tokens"),
        "last_prompt_tokens": _int("last_prompt_tokens"),
        "last_finish_reason": str(data["last_finish_reason"]) if data.get("last_finish_reason") else None,
        "last_completed_at": _flt("last_completed_at"),
        "requests_ok": int(reqs.get("ok") or 0),
        "requests_error": int(reqs.get("error") or 0),
        "completion_tokens_total": int(data.get("completion_tokens_total") or 0),
        "prompt_tokens_total": int(data.get("prompt_tokens_total") or 0),
        "updated_at": _flt("updated_at"),
    }


class InferenceCollector:
    """Combines loopback Ollama /api/ps with optional gateway telemetry.json."""

    def __init__(
        self,
        ollama_url: str = "http://127.0.0.1:11434",
        telemetry_path: str | Path = "/run/merlin-ai-gateway/telemetry.json",
        history_length: int = 60,
        ollama_cache_seconds: float = 2.0,
    ) -> None:
        self.ollama_url = ollama_url.rstrip("/")
        self.telemetry_path = Path(telemetry_path) if telemetry_path else None
        self.ollama_cache_seconds = ollama_cache_seconds
        self._last_ollama_poll: float = -9999.0
        self._cached_model: dict | None = None
        self._tok_s_hist = RingBuffer(history_length)

    def _poll_ollama(self, mono: float) -> dict | None:
        if not self.ollama_url:
            return None
        if (mono - self._last_ollama_poll) < self.ollama_cache_seconds:
            return self._cached_model
        self._last_ollama_poll = mono
        try:
            with urllib.request.urlopen(f"{self.ollama_url}/api/ps", timeout=0.8) as resp:  # noqa: S310
                if resp.status == 200:
                    raw = json.loads(resp.read(65536))
                    self._cached_model = parse_ollama_ps(raw)
                    return self._cached_model
        except (urllib.error.URLError, OSError, ValueError):
            pass
        self._cached_model = None
        return None

    def collect(self, now_mono: float | None = None) -> dict | None:
        mono = time.monotonic() if now_mono is None else now_mono
        model = self._poll_ollama(mono)
        gw = None
        if self.telemetry_path and self.telemetry_path.is_file():
            gw = parse_gateway_telemetry(read_text(self.telemetry_path))

        if model is None and gw is None:
            return None

        active_tok_s = 0.0
        streaming = False
        if gw is not None and gw["streaming"] and gw["live_tok_s"] is not None:
            active_tok_s = gw["live_tok_s"]
            streaming = True
        self._tok_s_hist.append(active_tok_s)

        return {
            "model": model,
            "gateway": gw,
            "streaming": streaming,
            "state": gw["state"] if gw else ("loaded" if model else "idle"),
            "active_tok_s": gw["live_tok_s"] if (gw and gw["streaming"]) else None,
            "last_tok_s": gw["last_tok_s"] if gw else None,
            "tok_s_history": self._tok_s_hist.values(),
        }
