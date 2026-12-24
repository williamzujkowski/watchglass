"""Native GTK3 / WebKit2GTK 4.1 frameless viewer shell for watchglass.

Explicitly sets WebKit2.HardwareAccelerationPolicy.NEVER so WebKit allocates
0 MiB GPU VRAM on hosts running AI inference or game streaming (e.g., Merlin).
"""

from __future__ import annotations

import signal
import time
import urllib.error
import urllib.request


def wait_for_health(base_url: str, timeout_seconds: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    health_url = base_url.rstrip("/") + "/api/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:  # noqa: S310
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.2)
    return False


def run_viewer(
    url: str,
    fullscreen: bool = True,
    width: int = 1920,
    height: int = 1080,
    theme: str | None = None,
    title: str = "watchglass",
) -> int:
    import gi  # type: ignore[import-not-found]

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, GLib, Gtk, WebKit2  # type: ignore[import-not-found]

    if not wait_for_health(url, timeout_seconds=15.0):
        raise RuntimeError(f"watchglass daemon not reachable at {url}")

    target_url = url.rstrip("/") + "/"
    if theme in {"obsidian", "terafox", "paper"}:
        target_url += f"?theme={theme}"

    window = Gtk.Window(title=title)
    window.set_default_size(width, height)
    window.set_decorated(not fullscreen)
    window.set_app_paintable(True)

    settings = WebKit2.Settings()
    settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    settings.set_enable_webgl(False)
    settings.set_enable_media_stream(False)
    settings.set_enable_developer_extras(False)
    settings.set_enable_page_cache(False)
    settings.set_allow_file_access_from_file_urls(False)
    settings.set_allow_universal_access_from_file_urls(False)

    webview = WebKit2.WebView.new_with_settings(settings)
    webview.connect("context-menu", lambda *_args: True)

    is_full = {"value": fullscreen}

    def on_key(_widget: object, event: object) -> bool:
        keyval = event.keyval  # type: ignore[attr-defined]
        state = event.state  # type: ignore[attr-defined]
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if keyval == Gdk.KEY_F11:
            if is_full["value"]:
                window.unfullscreen()
                window.set_decorated(True)
                is_full["value"] = False
            else:
                window.set_decorated(False)
                window.fullscreen()
                is_full["value"] = True
            return True
        if keyval in (Gdk.KEY_q, Gdk.KEY_Q) and (ctrl or is_full["value"]):
            Gtk.main_quit()
            return True
        if keyval in (Gdk.KEY_r, Gdk.KEY_R) and ctrl:
            webview.reload()
            return True
        return False

    window.connect("key-press-event", on_key)
    window.connect("destroy", Gtk.main_quit)
    window.add(webview)

    def _on_signal(*_args: object) -> bool:
        Gtk.main_quit()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _on_signal)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _on_signal)

    webview.load_uri(target_url)
    window.show_all()
    if fullscreen:
        window.fullscreen()
    Gtk.main()
    return 0
