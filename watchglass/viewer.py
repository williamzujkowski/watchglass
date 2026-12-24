"""Native GTK4 / WebKitGTK 6.0 frameless viewer shell for watchglass.

Automatically falls back to GTK3 / WebKit2GTK 4.1 on older distributions.
Defaults GSK_RENDERER=cairo, WEBKIT_DISABLE_DMABUF_RENDERER=1, and
HardwareAccelerationPolicy.NEVER so GTK4 and WebKit allocate 0 MiB GPU VRAM
on hosts running AI inference or game streaming (e.g., Merlin).
"""

from __future__ import annotations

import os
import signal
import time
import urllib.error
import urllib.request

from .config import VALID_THEMES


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


def _install_unix_signals(gi_module: object, glib_module: object, callback: object) -> None:
    try:
        gi_module.require_version("GLibUnix", "2.0")  # type: ignore[attr-defined]
        from gi.repository import GLibUnix  # type: ignore[import-not-found]

        GLibUnix.signal_add(glib_module.PRIORITY_DEFAULT, signal.SIGTERM, callback)  # type: ignore[attr-defined]
        GLibUnix.signal_add(glib_module.PRIORITY_DEFAULT, signal.SIGINT, callback)  # type: ignore[attr-defined]
    except (ValueError, ImportError, AttributeError):
        glib_module.unix_signal_add(glib_module.PRIORITY_DEFAULT, signal.SIGTERM, callback)  # type: ignore[attr-defined]
        glib_module.unix_signal_add(glib_module.PRIORITY_DEFAULT, signal.SIGINT, callback)  # type: ignore[attr-defined]


def detect_backend() -> str:
    """Return preferred installed GI viewer backend identifier."""
    import gi  # type: ignore[import-not-found]

    repo = gi.Repository.get_default()
    if "6.0" in repo.enumerate_versions("WebKit") and "4.0" in repo.enumerate_versions("Gtk"):
        return "gtk4-webkit6.0"
    if "4.1" in repo.enumerate_versions("WebKit2") and "3.0" in repo.enumerate_versions("Gtk"):
        return "gtk3-webkit2-4.1"
    raise RuntimeError("No supported WebKitGTK backend found (need GTK4/WebKit 6.0 or GTK3/WebKit2 4.1)")


def _run_gtk4_webkit6(
    target_url: str,
    fullscreen: bool,
    width: int,
    height: int,
    title: str,
) -> int:
    # Must be set before GTK4/WebKitGTK initializes its renderer so neither opens
    # a Vulkan/EGL/DMABUF context on discrete GPUs (0 MiB VRAM overhead).
    os.environ.setdefault("GSK_RENDERER", "cairo")
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

    import gi  # type: ignore[import-not-found]

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("Gio", "2.0")
    gi.require_version("GLib", "2.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # type: ignore[import-not-found]

    app = Gtk.Application(
        application_id="io.github.williamzujkowski.watchglass",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    is_full = {"value": fullscreen}

    def on_activate(application: object) -> None:
        window = Gtk.ApplicationWindow(application=application, title=title)
        window.set_default_size(width, height)
        window.set_decorated(not fullscreen)

        webview = WebKit.WebView()
        settings = webview.get_settings()
        settings.set_hardware_acceleration_policy(WebKit.HardwareAccelerationPolicy.NEVER)
        settings.set_enable_webgl(False)
        settings.set_enable_media_stream(False)
        settings.set_enable_developer_extras(False)
        settings.set_allow_file_access_from_file_urls(False)
        settings.set_allow_universal_access_from_file_urls(False)
        webview.connect("context-menu", lambda *_args: True)

        key_ctrl = Gtk.EventControllerKey()

        def on_key_pressed(_ctrl: object, keyval: int, _keycode: int, state: int) -> bool:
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
                app.quit()
                return True
            if keyval in (Gdk.KEY_r, Gdk.KEY_R) and ctrl:
                webview.reload()
                return True
            return False

        key_ctrl.connect("key-pressed", on_key_pressed)
        window.add_controller(key_ctrl)

        window.set_child(webview)
        webview.load_uri(target_url)
        window.present()
        if fullscreen:
            window.fullscreen()

    app.connect("activate", on_activate)
    _install_unix_signals(gi, GLib, lambda *_a: (app.quit(), False)[1])
    print(f"watchglass viewer backend=gtk4-webkit6.0 url={target_url}", flush=True)
    # Pass None so Gio.Application does not try to parse watchglass CLI flags.
    return int(app.run(None))


def _run_gtk3_webkit2(
    target_url: str,
    fullscreen: bool,
    width: int,
    height: int,
    title: str,
) -> int:
    import gi  # type: ignore[import-not-found]

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GLib", "2.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, GLib, Gtk, WebKit2  # type: ignore[import-not-found]

    window = Gtk.Window(title=title)
    window.set_default_size(width, height)
    window.set_decorated(not fullscreen)
    window.set_app_paintable(True)

    settings = WebKit2.Settings()
    settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    settings.set_enable_webgl(False)
    settings.set_enable_media_stream(False)
    settings.set_enable_developer_extras(False)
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

    _install_unix_signals(gi, GLib, lambda *_a: (Gtk.main_quit(), False)[1])
    print(f"watchglass viewer backend=gtk3-webkit2-4.1 url={target_url}", flush=True)
    webview.load_uri(target_url)
    window.show_all()
    if fullscreen:
        window.fullscreen()
    Gtk.main()
    return 0


def run_viewer(
    url: str,
    fullscreen: bool = True,
    width: int = 1920,
    height: int = 1080,
    theme: str | None = None,
    title: str = "watchglass",
) -> int:
    if not wait_for_health(url, timeout_seconds=15.0):
        raise RuntimeError(f"watchglass daemon not reachable at {url}")

    target_url = url.rstrip("/") + "/"
    if theme in VALID_THEMES:
        target_url += f"?theme={theme}"

    backend = detect_backend()
    if backend == "gtk4-webkit6.0":
        return _run_gtk4_webkit6(target_url, fullscreen, width, height, title)
    return _run_gtk3_webkit2(target_url, fullscreen, width, height, title)
