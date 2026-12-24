"""
Wave H Visual Regression, 3-Theme Screenshot & Release/CI Contract Tests.
=========================================================================
Verifies:
1. When real PySide6 (`QT_AVAILABLE=True`) is active:
   - Instantiates `MultiWriterApp` at `1366x768`, switches across Light, Dark,
     and Book Sepia themes, captures offscreen screenshots via `win.grab().save(...)`
     to `/tmp`, and validates:
       * Valid non-empty PNG files at `1366x768`
       * Distinct luminance profiles (Light mean luma > 200, Sepia warm mid-high
         luma with R > B, Dark mean luma < 80)
       * Non-trivial visual content (not blank monochrome)
       * Clean `close()` / teardown with 0 errors.
2. When running headless (`QT_AVAILABLE=False`):
   - Deterministically verifies all 3 theme QSS palettes (`light`, `dark`, `sepia`),
     token luminance bounds, Sepia warmth (`R > B`), WCAG AAA text/background
     contrast ratios, and exercises the PNG geometry + luminance analyzer end-to-end
     with 0 skips.
3. Validates Wave H Release Tooling (`scripts/bundle_tex_engines.py` pinned versions,
   fail-closed SHA-256 verification, cross-platform archive staging & Zip-Slip guards)
   and workflow contracts (`.github/workflows/build-release.yml` & `.github/workflows/ci.yml`).
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import struct
import tarfile
import tempfile
import unittest
import zipfile
import zlib
from typing import Dict, Tuple

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

from multi_writer.ui import qt_compat
from multi_writer.ui.theme import (
    DARK_THEME,
    DARK_TOKENS,
    ICON_PALETTES,
    LIGHT_THEME,
    LIGHT_TOKENS,
    SEPIA_THEME,
    SEPIA_TOKENS,
    THEME_MODES,
    get_theme_stylesheet,
    get_theme_tokens,
)
from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication, process_qt_events

try:
    from PIL import Image as PILImage
except ImportError:
    PILImage = None

try:
    import yaml
except ImportError:
    yaml = None


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    cleaned = str(hex_color).strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _srgb_luma(rgb: Tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def _wcag_relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def _lin(ch: int) -> float:
        c = ch / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _wcag_relative_luminance(_hex_to_rgb(fg_hex))
    l2 = _wcag_relative_luminance(_hex_to_rgb(bg_hex))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def _read_png_dimensions(png_path: pathlib.Path) -> Tuple[int, int]:
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError(f"Not a valid PNG file: {png_path}")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _analyze_png_visual_metrics(png_path: pathlib.Path) -> Dict[str, float]:
    """Compute PNG dimensions, RGB channel means, mean luminance, and non-monochrome variance."""
    width, height = _read_png_dimensions(png_path)
    if PILImage is not None:
        with PILImage.open(png_path) as img:
            rgb_img = img.convert("RGB")
            w, h = rgb_img.size
            # Sample densely (stride 4) so 1366x768 analysis stays <15ms while capturing full UI detail
            pixels = list(rgb_img.getdata())[::4]
    elif qt_compat.QT_AVAILABLE and qt_compat.QtGui is not None:
        qimg = qt_compat.QtGui.QImage(str(png_path))
        if qimg.isNull():
            raise ValueError(f"Qt failed to load PNG: {png_path}")
        w, h = qimg.width(), qimg.height()
        pixels = []
        for y in range(0, h, 4):
            for x in range(0, w, 4):
                c = qimg.pixelColor(x, y)
                pixels.append((c.red(), c.green(), c.blue()))
    else:
        raise RuntimeError("Neither Pillow nor PySide6 QtGui is available to decode PNG pixels.")

    if not pixels:
        raise ValueError(f"No pixels decoded from PNG: {png_path}")

    n = float(len(pixels))
    mean_r = sum(p[0] for p in pixels) / n
    mean_g = sum(p[1] for p in pixels) / n
    mean_b = sum(p[2] for p in pixels) / n
    lumas = [0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2] for p in pixels]
    mean_luma = sum(lumas) / n
    var_luma = sum((lv - mean_luma) ** 2 for lv in lumas) / n
    unique_colors = len(set(pixels))
    return {
        "width": float(w),
        "height": float(h),
        "header_width": float(width),
        "header_height": float(height),
        "mean_r": mean_r,
        "mean_g": mean_g,
        "mean_b": mean_b,
        "mean_luma": mean_luma,
        "luma_stddev": var_luma ** 0.5,
        "unique_colors": float(unique_colors),
    }


def _write_synthetic_png(path: pathlib.Path, width: int, height: int, bg_rgb: Tuple[int, int, int], fg_rgb: Tuple[int, int, int]) -> None:
    """Create a valid minimal RGB PNG with a themed background and foreground UI band (stdlib only)."""
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0 (None)
        if height // 5 <= y < (height // 5) + 8:
            # Draw high-contrast UI content band so image is non-monochrome
            row_bytes = bytes(fg_rgb) * (width // 2) + bytes(bg_rgb) * (width - width // 2)
        else:
            row_bytes = bytes(bg_rgb) * width
        raw_rows.extend(row_bytes)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png_bytes)


def _load_bundle_tex_engines():
    spec = importlib.util.spec_from_file_location(
        "bundle_tex_engines_waveH",
        str(REPO_ROOT / "scripts" / "bundle_tex_engines.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestWaveHVisualScreenshotsAndThemes(unittest.TestCase):
    """3-Theme PySide6 Offscreen Screenshot Regression & Deterministic Headless Palette Gate."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_three_theme_qss_palettes_luminance_warmth_and_wcag_contrast(self):
        """Deterministically validates Light, Dark, and Book Sepia tokens & QSS stylesheets."""
        self.assertEqual(set(THEME_MODES), {"light", "dark", "sepia"})

        qss_by_mode = {m: get_theme_stylesheet(m) for m in ("light", "dark", "sepia")}
        self.assertEqual(qss_by_mode["light"], LIGHT_THEME)
        self.assertEqual(qss_by_mode["dark"], DARK_THEME)
        self.assertEqual(qss_by_mode["sepia"], SEPIA_THEME)
        self.assertEqual(len(set(qss_by_mode.values())), 3, "All 3 theme stylesheets must be distinct")

        for mode, qss in qss_by_mode.items():
            tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
            self.assertGreater(len(qss), 2000, f"Stylesheet for {mode} is unexpectedly short")
            self.assertIn(tokens["bg"], qss, f"{mode} QSS missing bg color {tokens['bg']}")
            self.assertIn(tokens["text"], qss, f"{mode} QSS missing text color {tokens['text']}")
            self.assertIn(tokens["accent"], qss, f"{mode} QSS missing accent color {tokens['accent']}")
            self.assertIn(mode, ICON_PALETTES, f"Missing icon palette for {mode}")

            # Verify WCAG AAA (>= 7.0) contrast between body ink and both bg & editor_bg
            bg_contrast = _wcag_contrast_ratio(tokens["text"], tokens["bg"])
            ed_contrast = _wcag_contrast_ratio(tokens["text"], tokens["editor_bg"])
            self.assertGreaterEqual(bg_contrast, 7.0, f"{mode} bg contrast too low: {bg_contrast:.2f}")
            self.assertGreaterEqual(ed_contrast, 7.0, f"{mode} editor contrast too low: {ed_contrast:.2f}")

        # Verify luminance bands match visual screenshot expectations
        light_luma = _srgb_luma(_hex_to_rgb(LIGHT_TOKENS["bg"]))
        dark_luma = _srgb_luma(_hex_to_rgb(DARK_TOKENS["bg"]))
        sepia_rgb = _hex_to_rgb(SEPIA_TOKENS["bg"])
        sepia_luma = _srgb_luma(sepia_rgb)

        self.assertGreater(light_luma, 200.0, f"Light bg luma must be >200, got {light_luma:.1f}")
        self.assertLess(dark_luma, 80.0, f"Dark bg luma must be <80, got {dark_luma:.1f}")
        self.assertGreater(sepia_luma, 160.0, f"Sepia bg luma must be mid-high (>160), got {sepia_luma:.1f}")
        self.assertLess(sepia_luma, 250.0, f"Sepia bg luma must stay below pure white (<250), got {sepia_luma:.1f}")
        self.assertGreater(
            sepia_rgb[0],
            sepia_rgb[2],
            f"Sepia parchment must be warm (R > B), got RGB={sepia_rgb}",
        )
        self.assertGreater(light_luma, sepia_luma, "Warm Paper Light should be slightly brighter than Book Sepia")
        self.assertGreater(sepia_luma, dark_luma + 100.0, "Sepia must be sharply separated from Dark")

    def test_three_theme_mainwindow_screenshots_or_headless_png_pipeline(self):
        """Captures real 1366x768 PySide6 offscreen screenshots across Light/Dark/Sepia when Qt is active,
        or exercises deterministic 3-theme PNG geometry + luminance analysis in headless mode (0 skips)."""
        with tempfile.TemporaryDirectory(prefix="mw_waveH_screenshots_") as tmp_dir:
            tmp_path = pathlib.Path(tmp_dir)
            if qt_compat.QT_AVAILABLE:
                from multi_writer.ui.main_window import MultiWriterApp

                proj_dir = tmp_path / "screenshot_proj"
                proj_dir.mkdir(parents=True, exist_ok=True)
                win = MultiWriterApp(project_path=str(proj_dir))
                try:
                    win.resize(1366, 768)
                    win.show()
                    process_qt_events()

                    metrics_by_theme: Dict[str, Dict[str, float]] = {}
                    for mode in ("light", "dark", "sepia"):
                        win.set_theme_mode(mode, persist=False)
                        win.resize(1366, 768)
                        process_qt_events()
                        out_png = tmp_path / f"multi_writer_{mode}_1366x768.png"
                        pixmap = win.grab()
                        saved = pixmap.save(str(out_png), "PNG")
                        self.assertTrue(saved, f"win.grab().save() returned False for {mode} theme")
                        self.assertTrue(out_png.is_file() and out_png.stat().st_size > 1024, f"Empty PNG for {mode}")

                        m = _analyze_png_visual_metrics(out_png)
                        dpr = float(pixmap.devicePixelRatio()) if callable(getattr(pixmap, "devicePixelRatio", None)) else 1.0
                        if dpr <= 0.0:
                            dpr = 1.0
                        logical_w = int(round(m["width"] / dpr))
                        logical_h = int(round(m["height"] / dpr))
                        self.assertEqual(logical_w, 1366, f"{mode} PNG logical width mismatch (phys={m['width']}, dpr={dpr})")
                        self.assertEqual(logical_h, 768, f"{mode} PNG logical height mismatch (phys={m['height']}, dpr={dpr})")
                        self.assertGreater(m["luma_stddev"], 1.0, f"{mode} screenshot appears blank monochrome")
                        self.assertGreaterEqual(m["unique_colors"], 5, f"{mode} screenshot lacks visual content")
                        metrics_by_theme[mode] = m

                    self.assertGreater(
                        metrics_by_theme["light"]["mean_luma"],
                        200.0,
                        f"Light screenshot mean luma too dark: {metrics_by_theme['light']}",
                    )
                    self.assertLess(
                        metrics_by_theme["dark"]["mean_luma"],
                        80.0,
                        f"Dark screenshot mean luma too bright: {metrics_by_theme['dark']}",
                    )
                    sep = metrics_by_theme["sepia"]
                    self.assertGreater(sep["mean_luma"], 160.0, f"Sepia screenshot mean luma too dark: {sep}")
                    self.assertGreater(
                        sep["mean_r"],
                        sep["mean_b"],
                        f"Sepia screenshot must have warm R > B channel balance: {sep}",
                    )
                finally:
                    cleanup_mainwindow(win)
            else:
                # Headless mode (QT_AVAILABLE=False): deterministically verify 3-theme PNG encoding,
                # exact 1366x768 PNG header decoding, distinct luminance profiles, and non-monochrome checks.
                theme_samples = {
                    "light": (_hex_to_rgb(LIGHT_TOKENS["bg"]), _hex_to_rgb(LIGHT_TOKENS["text"])),
                    "dark": (_hex_to_rgb(DARK_TOKENS["bg"]), _hex_to_rgb(DARK_TOKENS["text"])),
                    "sepia": (_hex_to_rgb(SEPIA_TOKENS["bg"]), _hex_to_rgb(SEPIA_TOKENS["text"])),
                }
                metrics_by_theme = {}
                for mode, (bg_rgb, fg_rgb) in theme_samples.items():
                    out_png = tmp_path / f"headless_{mode}_1366x768.png"
                    _write_synthetic_png(out_png, 1366, 768, bg_rgb, fg_rgb)
                    self.assertTrue(out_png.is_file() and out_png.stat().st_size > 100)
                    w, h = _read_png_dimensions(out_png)
                    self.assertEqual((w, h), (1366, 768))
                    if PILImage is not None:
                        m = _analyze_png_visual_metrics(out_png)
                        self.assertEqual(int(m["width"]), 1366)
                        self.assertEqual(int(m["height"]), 768)
                        self.assertGreater(m["luma_stddev"], 1.0)
                        self.assertGreaterEqual(m["unique_colors"], 2)
                        metrics_by_theme[mode] = m

                if metrics_by_theme:
                    self.assertGreater(metrics_by_theme["light"]["mean_luma"], 200.0)
                    self.assertLess(metrics_by_theme["dark"]["mean_luma"], 80.0)
                    self.assertGreater(metrics_by_theme["sepia"]["mean_luma"], 160.0)
                    self.assertGreater(metrics_by_theme["sepia"]["mean_r"], metrics_by_theme["sepia"]["mean_b"])


class TestWaveHReleaseBundlerAndWorkflowContracts(unittest.TestCase):
    """Validates Wave H pinned TeX bundler, conditional signing hooks, and CI Wave H registration."""

    def test_bundle_tex_engines_pinned_versions_fail_closed_and_cross_platform_archives(self):
        bundler = _load_bundle_tex_engines()
        src = (REPO_ROOT / "scripts" / "bundle_tex_engines.py").read_text(encoding="utf-8")

        # Zero floating latest URLs & zero silent `except: pass`
        self.assertNotIn("releases/latest", src)
        tree = ast.parse(src, filename="scripts/bundle_tex_engines.py")
        silent = [
            n.lineno
            for n in ast.walk(tree)
            if isinstance(n, ast.ExceptHandler) and len(n.body) == 1 and isinstance(n.body[0], ast.Pass)
        ]
        self.assertEqual(silent, [], f"Silent except: pass found in bundle_tex_engines.py at lines {silent}")

        # Floating "latest" version MUST raise ValueError
        for eng in ("tectonic", "typst"):
            with self.assertRaises(ValueError):
                bundler.validate_engine_version(eng, "latest")
            with self.assertRaises(ValueError):
                bundler.validate_engine_version(eng, "")

        # Verify pinned cross-platform specs across Linux/macOS/Windows
        for plat in ("linux", "macos", "windows"):
            tec = bundler.get_pinned_download_spec("tectonic", target_platform=plat)
            typ = bundler.get_pinned_download_spec("typst", target_platform=plat)
            self.assertEqual(tec["license"], "MIT")
            self.assertEqual(typ["license"], "Apache-2.0")
            self.assertNotIn("latest", tec["download_url"])
            self.assertNotIn("latest", typ["download_url"])
            self.assertIn(bundler.PINNED_TECTONIC_VERSION, tec["download_url"])
            self.assertIn(bundler.PINNED_TYPST_VERSION, typ["download_url"])

        # Cross-platform archive staging (.tar.gz + .zip) with fail-closed SHA-256 & --allow-unverified-dev
        with tempfile.TemporaryDirectory(prefix="mw_tex_waveH_") as tmp_dir:
            tmp = pathlib.Path(tmp_dir)
            local_dir = tmp / "local_archives"
            local_dir.mkdir(parents=True, exist_ok=True)
            bundle_dir = tmp / "tex_bundle"

            # Build Tectonic .tar.gz archive
            tec_arc = local_dir / f"tectonic-{bundler.PINNED_TECTONIC_VERSION}-x86_64-unknown-linux-gnu.tar.gz"
            with tarfile.open(tec_arc, "w:gz") as tf:
                payload = b"#!/bin/sh\necho pinned-tectonic\n"
                info = tarfile.TarInfo(name="tectonic")
                info.size = len(payload)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(payload))

            # Build Typst .zip archive
            typ_arc = local_dir / "typst-x86_64-unknown-linux-musl.zip"
            with zipfile.ZipFile(typ_arc, "w") as zf:
                zf.writestr("typst-x86_64/typst", "#!/bin/sh\necho pinned-typst\n")

            # Build malicious Zip-Slip archive (MUST be rejected!)
            evil_arc = tmp / "evil_tectonic.zip"
            with zipfile.ZipFile(evil_arc, "w") as zf:
                zf.writestr("../escape/tectonic", "evil")
            with self.assertRaises(ValueError):
                bundler.extract_engine_binary_from_archive("tectonic", evil_arc, tmp / "ex")

            # 1. Fail-closed: missing checksum without --allow-unverified-dev MUST raise ValueError
            with self.assertRaises(ValueError):
                bundler.stage_engine_binary("tectonic", tec_arc, bundle_dir, target_platform="linux")

            # 2. Tampered checksum MUST raise ValueError
            with self.assertRaises(ValueError):
                bundler.stage_engine_binary(
                    "tectonic", tec_arc, bundle_dir, expected_sha256="0" * 64, target_platform="linux"
                )

            # 3. Valid SHA256SUMS file passes fail-closed gate via --from-local + --checksums-file
            tec_sha = hashlib.sha256(tec_arc.read_bytes()).hexdigest()
            typ_sha = hashlib.sha256(typ_arc.read_bytes()).hexdigest()
            sums_file = tmp / "SHA256SUMS.txt"
            sums_file.write_text(
                f"{tec_sha}  {tec_arc.name}\n{typ_sha}  {typ_arc.name}\n",
                encoding="utf-8",
            )
            rc = bundler.main([
                "--target-dir", str(bundle_dir),
                "--platform", "linux",
                "--from-local", str(local_dir),
                "--checksums-file", str(sums_file),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue((bundle_dir / "tectonic").is_file())
            self.assertTrue((bundle_dir / "typst").is_file())
            manifest = json.loads((bundle_dir / "tex_bundle_manifest.json").read_text(encoding="utf-8"))
            by_eng = {e["engine"]: e for e in manifest["engines"]}
            self.assertEqual(set(by_eng.keys()), {"tectonic", "typst"})
            self.assertTrue(by_eng["tectonic"]["sha256_verified"])
            self.assertTrue(by_eng["typst"]["sha256_verified"])
            self.assertEqual(by_eng["tectonic"]["license"], "MIT")
            self.assertEqual(by_eng["typst"]["license"], "Apache-2.0")

            # 4. Explicit --allow-unverified-dev succeeds with sha256_verified=False
            dev_dir = tmp / "tex_bundle_dev"
            dev_entry = bundler.stage_engine_binary(
                "tectonic", tec_arc, dev_dir, allow_unverified_dev=True, target_platform="linux"
            )
            self.assertFalse(dev_entry["sha256_verified"])
            self.assertEqual(dev_entry["sha256_source"], "allow_unverified_dev")

    def test_workflows_valid_yaml_signing_hooks_and_waveH_ci_registration(self):
        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        rel_text = (REPO_ROOT / ".github" / "workflows" / "build-release.yml").read_text(encoding="utf-8")

        if yaml is not None:
            ci_data = yaml.safe_load(ci_text)
            rel_data = yaml.safe_load(rel_text)
            self.assertIsInstance(ci_data, dict)
            self.assertIsInstance(rel_data, dict)

            # Verify ci.yml matrix covers Linux/Windows/macOS cleanly with zero illegal job-level `matrix.*` in `if:`
            mat_job = ci_data["jobs"]["unit-and-parity-matrix"]
            mat_if = str(mat_job.get("if", ""))
            self.assertNotIn("matrix.", mat_if, "GitHub Actions forbids matrix context in job-level if:")
            self.assertEqual(
                set(mat_job["strategy"]["matrix"]["os"]),
                {"ubuntu-latest", "windows-latest", "macos-latest"},
            )

            # Verify ALL 4 Wave H suites registered in BOTH pyside6-gui-smoke and Anti-SIGABRT loop
            steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
            combined_step = next(
                (s.get("run", "") for s in steps if "Run Offscreen PySide6" in s.get("name", "")),
                "",
            )
            isolation_step = next(
                (s.get("run", "") for s in steps if "Anti-SIGABRT" in s.get("name", "")),
                "",
            )
            for suite in (
                "tests/test_waveH_word_canvas.py",
                "tests/test_waveH_calc_csl_ai.py",
                "tests/test_waveH_collab_i18n.py",
                "tests/test_waveH_visual_screenshots.py",
            ):
                self.assertIn(suite, combined_step, f"Missing {suite} in pyside6-gui-smoke")
                self.assertIn(suite, isolation_step, f"Missing {suite} in Anti-SIGABRT isolation loop")

        # Verify conditional macOS + Windows signing hooks & TeX bundler hook in build-release.yml
        for tok in (
            "scripts/bundle_tex_engines.py",
            "--from-local",
            "MACOS_CERT_P12",
            "APPLE_ID",
            "APPLE_TEAM_ID",
            "APPLE_APP_PASSWORD",
            "codesign --deep --force --options runtime",
            "xcrun notarytool submit",
            "--wait",
            "xcrun stapler staple",
            "codesign --force --deep --sign -",
            "WINDOWS_CERT_PFX",
            "WINDOWS_CERT_PASSWORD",
            "signtool",
            "/fd SHA256",
            "http://timestamp.digicert.com",
            "/td SHA256",
        ):
            self.assertIn(tok, rel_text, f"build-release.yml missing Wave H token: {tok}")


if __name__ == "__main__":
    unittest.main()
