"""Static security, CSP, theme, and viewer-contract tests for watchglass."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "watchglass" / "web"
VIEWER_PY = ROOT / "watchglass" / "viewer.py"


class TestSecurityAndUI(unittest.TestCase):
    def test_no_dangerous_dom_sinks_or_external_urls(self):
        forbidden = ("innerHTML", "outerHTML", "document.write", "eval(", "new Function")
        url_re = re.compile(r"https?://")
        for path in sorted(WEB_DIR.iterdir()):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for sink in forbidden:
                self.assertNotIn(sink, text, f"{path.name} contains {sink}")
            # Allow only W3C SVG namespace URI in app.js
            stripped = text.replace("http://www.w3.org/2000/svg", "")
            self.assertIsNone(url_re.search(stripped), f"{path.name} references external URL")

    def test_no_inline_scripts_or_styles_in_html(self):
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'\sstyle="', html), "Inline style attribute violates CSP")
        self.assertIsNone(re.search(r"<style\b", html), "Inline <style> violates CSP")
        # Only external <script src="..."> allowed
        for m in re.finditer(r"<script\b([^>]*)>", html):
            self.assertIn('src="/static/', m.group(1), "Inline <script> violates CSP")

    def test_all_three_oklch_themes_defined(self):
        css = (WEB_DIR / "tokens.css").read_text(encoding="utf-8")
        for theme in ("obsidian", "terafox", "paper"):
            self.assertIn(f'[data-theme="{theme}"]', css)
        self.assertGreaterEqual(css.count("oklch("), 30)

    def test_viewer_disables_gpu_hw_accel(self):
        viewer = VIEWER_PY.read_text(encoding="utf-8")
        self.assertIn("HardwareAccelerationPolicy.NEVER", viewer)
        self.assertIn("set_enable_webgl(False)", viewer)
        self.assertIn('os.environ.setdefault("GSK_RENDERER", "cairo")', viewer)
        self.assertIn('os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")', viewer)


if __name__ == "__main__":
    unittest.main()
