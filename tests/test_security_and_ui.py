"""Static security, CSP, theme provenance, WCAG contrast, and viewer-contract tests."""

from __future__ import annotations

import math
from pathlib import Path
import re
import unittest

from watchglass.config import DEFAULT_THEME, VALID_THEMES

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "watchglass" / "web"
VIEWER_PY = ROOT / "watchglass" / "viewer.py"

OKLCH_RE = re.compile(
    r"^oklch\(\s*([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)(?:\s*/\s*([0-9.]+))?\s*\)$"
)


def _parse_oklch(raw: str) -> tuple[float, float, float, float]:
    m = OKLCH_RE.match(raw.strip())
    if not m:
        raise AssertionError(f"Unparseable OKLCH token: {raw!r}")
    L, C, H = float(m.group(1)), float(m.group(2)), float(m.group(3))
    alpha = float(m.group(4)) if m.group(4) is not None else 1.0
    return (L, C, H, alpha)


def _oklch_to_linear_srgb(L: float, C: float, H_deg: float) -> tuple[float, float, float]:
    h = math.radians(H_deg)
    a = C * math.cos(h)
    b = C * math.sin(h)
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l_lin, m_lin, s_lin = l_**3, m_**3, s_**3
    r = +4.0767416621 * l_lin - 3.3077115913 * m_lin + 0.2309699292 * s_lin
    g = -1.2684380046 * l_lin + 2.6097574011 * m_lin - 0.3413193965 * s_lin
    bl = -0.0041960863 * l_lin - 0.7034186147 * m_lin + 1.7076147010 * s_lin
    return (max(0.0, min(1.0, r)), max(0.0, min(1.0, g)), max(0.0, min(1.0, bl)))


def _lin_to_srgb(v: float) -> float:
    return 12.92 * v if v <= 0.0031308 else 1.055 * (v ** (1.0 / 2.4)) - 0.055


def _srgb_to_lin(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _rel_lum(rgb: tuple[float, float, float]) -> float:
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _contrast_ratio(fg: tuple[float, float, float, float], bg: tuple[float, float, float, float]) -> float:
    y1 = _rel_lum(_oklch_to_linear_srgb(fg[0], fg[1], fg[2]))
    y2 = _rel_lum(_oklch_to_linear_srgb(bg[0], bg[1], bg[2]))
    return (max(y1, y2) + 0.05) / (min(y1, y2) + 0.05)


def _contrast_over_composited_bg(
    fg: tuple[float, float, float, float],
    base_bg: tuple[float, float, float, float],
    tint_bg: tuple[float, float, float, float],
) -> float:
    alpha = tint_bg[3]
    b_srgb = [_lin_to_srgb(x) for x in _oklch_to_linear_srgb(base_bg[0], base_bg[1], base_bg[2])]
    t_srgb = [_lin_to_srgb(x) for x in _oklch_to_linear_srgb(tint_bg[0], tint_bg[1], tint_bg[2])]
    comp_lin = (
        _srgb_to_lin(t_srgb[0] * alpha + b_srgb[0] * (1.0 - alpha)),
        _srgb_to_lin(t_srgb[1] * alpha + b_srgb[1] * (1.0 - alpha)),
        _srgb_to_lin(t_srgb[2] * alpha + b_srgb[2] * (1.0 - alpha)),
    )
    y1 = _rel_lum(_oklch_to_linear_srgb(fg[0], fg[1], fg[2]))
    y2 = _rel_lum(comp_lin)
    return (max(y1, y2) + 0.05) / (min(y1, y2) + 0.05)


def _parse_theme_tokens(css: str) -> dict[str, dict[str, tuple[float, float, float, float]]]:
    themes: dict[str, dict[str, tuple[float, float, float, float]]] = {}
    block_re = re.compile(r'\[data-theme="([^"]+)"\]\s*\{([^}]+)\}', re.S)
    prop_re = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")
    for m in block_re.finditer(css):
        slug = m.group(1)
        tokens: dict[str, tuple[float, float, float, float]] = {}
        for pm in prop_re.finditer(m.group(2)):
            val = pm.group(2).strip()
            if val.startswith("oklch("):
                tokens[pm.group(1)] = _parse_oklch(val)
        themes[slug] = tokens
    return themes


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

    def test_oklch_themes_match_config_and_replace_legacy(self):
        css = (WEB_DIR / "tokens.css").read_text(encoding="utf-8")
        app_js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")

        parsed = _parse_theme_tokens(css)
        self.assertEqual(set(parsed.keys()), set(VALID_THEMES))
        for legacy in ("obsidian", "terafox", "paper"):
            self.assertNotIn(f'[data-theme="{legacy}"]', css)

        self.assertIn(f'data-theme="{DEFAULT_THEME}"', html)
        self.assertIn("williamzujkowski/oklch-terminal-themes@v0.10.0", css)
        self.assertGreaterEqual(css.count("oklch("), 80)

        m = re.search(r"const\s+THEMES\s*=\s*\[([^\]]+)\]", app_js)
        self.assertIsNotNone(m, "app.js must define const THEMES = [...]")
        js_themes = tuple(re.findall(r'"([^"]+)"', m.group(1)))
        self.assertEqual(js_themes, VALID_THEMES)

    def test_all_themes_meet_wcag_contrast_contract(self):
        css = (WEB_DIR / "tokens.css").read_text(encoding="utf-8")
        themes = _parse_theme_tokens(css)
        surfaces = ("bg", "surface", "surface-elev", "surface-sunken")
        semantic_tokens = ("accent", "accent-2", "accent-live", "vram", "ok", "warn", "crit", "cool", "warm")
        pill_pairs = (
            ("ok", "ok-bg"),
            ("warn", "warn-bg"),
            ("crit", "crit-bg"),
            ("accent-live", "live-bg"),
        )

        for slug in VALID_THEMES:
            t = themes[slug]
            # Primary text: WCAG AAA (>= 7.0:1) on all four surfaces
            for surf in surfaces:
                ratio = _contrast_ratio(t["ink"], t[surf])
                self.assertGreaterEqual(ratio, 7.0, f"{slug}: --ink on --{surf} = {ratio:.2f}:1 < 7.0")

            # Muted & subtle text: WCAG AA (>= 4.5:1) on bg, surface, surface-elev
            for txt in ("ink-muted", "ink-subtle"):
                for surf in ("bg", "surface", "surface-elev"):
                    ratio = _contrast_ratio(t[txt], t[surf])
                    self.assertGreaterEqual(ratio, 4.5, f"{slug}: --{txt} on --{surf} = {ratio:.2f}:1 < 4.5")

            # Semantic tokens: WCAG AA (>= 4.5:1) on surface, surface-elev, surface-sunken
            for tok in semantic_tokens:
                for surf in ("surface", "surface-elev", "surface-sunken"):
                    ratio = _contrast_ratio(t[tok], t[surf])
                    self.assertGreaterEqual(ratio, 4.5, f"{slug}: --{tok} on --{surf} = {ratio:.2f}:1 < 4.5")

            # Composited status pills & live banner: WCAG AA (>= 4.5:1) on surface & surface-elev
            for fg_tok, bg_tok in pill_pairs:
                for surf in ("surface", "surface-elev"):
                    ratio = _contrast_over_composited_bg(t[fg_tok], t[surf], t[bg_tok])
                    self.assertGreaterEqual(
                        ratio,
                        4.5,
                        f"{slug}: --{fg_tok} on --{bg_tok} over --{surf} = {ratio:.2f}:1 < 4.5",
                    )

    def test_viewer_disables_gpu_hw_accel(self):
        viewer = VIEWER_PY.read_text(encoding="utf-8")
        self.assertIn("HardwareAccelerationPolicy.NEVER", viewer)
        self.assertIn("set_enable_webgl(False)", viewer)
        self.assertIn('os.environ.setdefault("GSK_RENDERER", "cairo")', viewer)
        self.assertIn('os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")', viewer)

    def test_impeccable_craft_invariants(self):
        css = (WEB_DIR / "style.css").read_text(encoding="utf-8")
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn(":focus-visible", css)
        self.assertNotIn("border-left-width: 6px", css)
        self.assertIn("@media (max-width: 1600px)", css)
        self.assertIn("@media (max-width: 1360px)", css)
        m_lh = re.search(r"line-height:\s*([0-9.]+);", css)
        self.assertIsNotNone(m_lh)
        self.assertGreaterEqual(float(m_lh.group(1)), 1.3)
        m_core = re.search(r"\.core-lbl\s*\{[^}]*font-size:\s*([0-9]+)px;", css, re.S)
        self.assertIsNotNone(m_core)
        self.assertGreaterEqual(int(m_core.group(1)), 11)
        self.assertIn('role="progressbar"', html)
        self.assertNotIn("—", html)


if __name__ == "__main__":
    unittest.main()
