"""照片派生主题（2026-12-18）：取色、日夜派生、对比度护栏、与界面/图表联动。"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from xrd_toolkit.gui import backdrop, photo_theme, theme, ui_state  # noqa: E402
from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.gui.appearance_dialog import AppearanceDialog  # noqa: E402
from xrd_toolkit.simulation import plot_style  # noqa: E402


def _solid_image(color: str) -> QImage:
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


def _hue(hex_color: str) -> float:
    return theme_hsl_hue(hex_color)


def theme_hsl_hue(hex_color: str) -> float:
    import colorsys
    r, g, b = (int(hex_color.lstrip("#")[i:i + 2], 16) / 255.0
               for i in (0, 2, 4))
    h, _l, _s = colorsys.rgb_to_hls(r, g, b)
    return h * 360.0


class TestPhotoPalette(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_green_photo_derives_contrast_safe_tokens(self):
        pair = photo_theme.derive_tokens(_solid_image("#2e7d32"))
        self.assertIsNotNone(pair)
        light, dark = pair["light"], pair["dark"]
        self.assertEqual(set(light), set(theme.LIGHT_TOKENS))
        self.assertEqual(set(dark), set(theme.DARK_TOKENS))
        expected_h = theme_hsl_hue("#2e7d32")
        self.assertLess(abs(_hue(light["ACCENT"]) - expected_h), 30.0)
        self.assertLess(abs(_hue(dark["ACCENT"]) - expected_h), 30.0)
        for tokens in (light, dark):
            self.assertGreaterEqual(
                photo_theme.contrast_ratio(tokens["TEXT"],
                                           tokens["SURFACE"]), 7.0)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio(tokens["TEXT"], tokens["BG"]), 7.0)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio(tokens["MUTED"],
                                           tokens["SURFACE"]), 4.5)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio(tokens["ACCENT_TEXT"],
                                           tokens["SURFACE"]), 4.5)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio(tokens["ACCENT_TEXT"],
                                           tokens["ACCENT_SOFT"]), 4.5)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio("#ffffff", tokens["ACCENT"]), 4.5)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio(tokens["SELECT_TEXT"],
                                           tokens["SELECT"]), 4.5)
            for fg in ("DANGER", "DANGER_TEXT", "WARN", "ACCENT_TEXT"):
                for bg in ("BG", "SURFACE", "SURFACE_ALT", "CARD_BG"):
                    self.assertGreaterEqual(
                        photo_theme.contrast_ratio(tokens[fg], tokens[bg]),
                        4.5, f"{fg} on {bg}")
        # 日间亮底、夜间暗底
        self.assertGreater(
            photo_theme._rel_lum(light["BG"]),
            photo_theme._rel_lum(dark["BG"]) + 0.5)

    def test_warm_and_blue_photos_get_different_hues(self):
        warm = photo_theme.derive_tokens(_solid_image("#c96a2b"))
        blue = photo_theme.derive_tokens(_solid_image("#1f5fa8"))
        hw = _hue(warm["light"]["ACCENT"])
        hb = _hue(blue["light"]["ACCENT"])
        diff = abs(hw - hb)
        self.assertGreater(min(diff, 360 - diff), 60.0)
        # 同照片的日/夜强调色相基本一致（只换明暗）
        self.assertLess(abs(_hue(warm["light"]["ACCENT"])
                            - _hue(warm["dark"]["ACCENT"])), 25.0)

    def test_grayscale_photo_falls_back_to_brand_accent(self):
        gray = photo_theme.derive_tokens(_solid_image("#808080"))
        brand_h = _hue(theme.LIGHT_TOKENS["ACCENT"])
        self.assertLess(abs(_hue(gray["light"]["ACCENT"]) - brand_h), 30.0)
        # 中性灰底：背景几乎不带色
        _h, _l, s = photo_theme._hex_hsl(gray["light"]["BG"])
        self.assertLess(s, 0.05)
        self.assertGreaterEqual(
            photo_theme.contrast_ratio(gray["light"]["TEXT"],
                                       gray["light"]["SURFACE"]), 7.0)

    def test_base_semantic_tokens_meet_contrast_floor(self):
        """内置日/夜主题的语义色（危险/警告/强调文字）对比度 ≥4.5。"""
        for tokens in (theme.LIGHT_TOKENS, theme.DARK_TOKENS):
            for fg in ("DANGER", "DANGER_TEXT", "WARN"):
                for bg in ("BG", "SURFACE", "SURFACE_ALT", "CARD_BG"):
                    self.assertGreaterEqual(
                        photo_theme.contrast_ratio(tokens[fg], tokens[bg]),
                        4.5, f"{fg} on {bg} ({tokens[fg]}/{tokens[bg]})")
            for bg in ("SURFACE", "SURFACE_ALT", "ACCENT_SOFT"):
                self.assertGreaterEqual(
                    photo_theme.contrast_ratio(tokens["ACCENT_TEXT"],
                                               tokens[bg]), 4.5)
            self.assertGreaterEqual(
                photo_theme.contrast_ratio("#ffffff",
                                           tokens["ACCENT_HOVER"]), 4.5)

    def test_invalid_image_and_missing_file_return_none(self):
        self.assertIsNone(photo_theme.derive_tokens(None))
        self.assertIsNone(photo_theme.derive_tokens(QImage()))
        tmp = Path(tempfile.mkdtemp(prefix="xrd_pt_"))
        try:
            missing = tmp / "no.png"
            self.assertIsNone(photo_theme.tokens_for_file(missing))
            bad = tmp / "bad.png"
            bad.write_bytes(b"not image")
            self.assertIsNone(photo_theme.tokens_for_file(bad))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPhotoThemeIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.orig_palette = self.app.palette()
        self.orig_stylesheet = self.app.styleSheet()
        self.orig_state_path = ui_state.STATE_PATH
        self.orig_pref = theme._preference
        self.orig_mode = theme._active_mode
        self.tmpdir = Path(tempfile.mkdtemp(prefix="xrd_phototheme_test_"))
        ui_state.STATE_PATH = self.tmpdir / "ui_state.json"
        theme._preference = "light"
        theme._active_mode = "light"
        theme.set_photo_tokens(None, None)
        plot_style.set_display_mode("light")
        self._windows = []
        self.green = self.tmpdir / "green.png"
        self.warm = self.tmpdir / "warm.png"
        assert _solid_image("#2e7d32").save(str(self.green))
        assert _solid_image("#c96a2b").save(str(self.warm))

    def tearDown(self):
        for win in self._windows:
            try:
                win.hide()
                win.close()
            except RuntimeError:
                pass
        self._windows.clear()
        QApplication.processEvents()
        plot_style.set_display_mode("light")
        theme.set_photo_tokens(None, None)
        theme._preference = self.orig_pref
        theme._active_mode = self.orig_mode
        theme.reset_native_color_scheme(self.app)
        self.app.setPalette(self.orig_palette)
        self.app.setStyleSheet(self.orig_stylesheet)
        ui_state.STATE_PATH = self.orig_state_path
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _window(self, *, show=False):
        w = gui_app.create_window()
        self._windows.append(w)
        if show:
            w.resize(900, 620)
            w.show()
            QApplication.processEvents()
        return w

    # ── 开关与持久化 ──────────────────────────────────────────
    def test_install_photo_enables_photo_theme_and_recolors_ui(self):
        ok, msg = backdrop.install_photo(self.green)
        self.assertTrue(ok, msg)
        self.assertTrue(backdrop.load_settings()["photo_theme"])
        self.assertTrue(theme.photo_theme_active())
        derived_light = theme.tokens("light")
        self.assertNotEqual(derived_light["BG"], theme.LIGHT_TOKENS["BG"])
        self.assertEqual(
            self.app.palette().color(QPalette.ColorRole.Window).name(),
            derived_light["BG"])
        w = self._window(show=True)
        card_css = w.welcome_card.styleSheet()
        self.assertIn(derived_light["SURFACE"], card_css)
        # 关掉开关：照片还在（背景仍铺），界面配色回默认品牌蓝
        backdrop.set_theme_follow_photo(False)
        self.assertFalse(backdrop.load_settings()["photo_theme"])
        self.assertFalse(theme.photo_theme_active())
        self.assertEqual(theme.tokens("light"), theme.LIGHT_TOKENS)
        self.assertTrue(w._photo_backdrop.active)
        self.assertEqual(
            self.app.palette().color(QPalette.ColorRole.Window).name(),
            theme.LIGHT_TOKENS["BG"])
        # 再选一张图 = 重新默认开启
        backdrop.install_photo(self.warm)
        self.assertTrue(backdrop.load_settings()["photo_theme"])
        self.assertTrue(theme.photo_theme_active())
        self.assertLess(abs(_hue(theme.tokens("light")["ACCENT"])
                            - _hue("#c96a2b")), 30.0)

    def test_clear_photo_restores_brand_tokens(self):
        backdrop.install_photo(self.green)
        self.assertTrue(theme.photo_theme_active())
        backdrop.clear_photo()
        self.assertFalse(theme.photo_theme_active())
        self.assertEqual(theme.tokens("light"), theme.LIGHT_TOKENS)
        self.assertEqual(theme.tokens("dark"), theme.DARK_TOKENS)
        self.assertEqual(
            self.app.palette().color(QPalette.ColorRole.Window).name(),
            theme.LIGHT_TOKENS["BG"])

    def test_day_night_switch_uses_same_photo_hue(self):
        backdrop.install_photo(self.green)
        w = self._window(show=True)
        light_tokens = dict(theme.tokens("light"))
        theme.set_preference("dark", app=self.app, persist=False)
        self.assertTrue(theme.photo_theme_active())
        dark_tokens = dict(theme.tokens("dark"))
        self.assertNotEqual(light_tokens["BG"], dark_tokens["BG"])
        self.assertLess(abs(_hue(light_tokens["ACCENT"])
                            - _hue(dark_tokens["ACCENT"])), 25.0)
        self.assertEqual(
            self.app.palette().color(QPalette.ColorRole.Window).name(),
            dark_tokens["BG"])
        self.assertTrue(w._photo_backdrop.active)
        # 日/夜参数本身不变：派生令牌仍覆盖在正确模式下
        theme.set_preference("light", app=self.app, persist=False)
        self.assertEqual(theme.tokens("light")["BG"], light_tokens["BG"])

    def test_photo_tokens_persist_across_window_creation(self):
        backdrop.install_photo(self.green)
        # 模拟重启：清掉内存覆盖，再建窗口（无 apply_app_theme）
        theme.set_photo_tokens(None, None)
        self.assertFalse(theme.photo_theme_active())
        w = self._window()
        self.assertTrue(theme.photo_theme_active())
        self.assertIn(theme.tokens("light")["SURFACE"],
                      w.welcome_card.styleSheet())
        self.assertEqual(ui_state.load_state()["theme"]["photo_theme"], True)

    def test_corrupt_stored_photo_falls_back_to_brand_tokens(self):
        backdrop.save_settings(photo="theme_background.png", photo_theme=True)
        (self.tmpdir / "theme_background.png").write_bytes(b"broken")
        theme.set_photo_tokens(None, None)
        w = self._window()
        self.assertFalse(theme.photo_theme_active())
        self.assertEqual(theme.tokens("light"), theme.LIGHT_TOKENS)
        self.assertFalse(w._photo_backdrop.active)
        dlg = AppearanceDialog(w)
        try:
            self.assertIn("无法读取", dlg.photo_status.text())
            self.assertFalse(dlg.photo_theme_chk.isEnabled())
        finally:
            dlg.deleteLater()

    # ── 外观对话框 ────────────────────────────────────────────
    def test_appearance_dialog_checkbox_and_swatches(self):
        w = self._window()
        dlg = AppearanceDialog(w)
        try:
            self.assertFalse(dlg.photo_theme_chk.isEnabled())
            with mock.patch(
                    "xrd_toolkit.gui.appearance_dialog.QFileDialog."
                    "getOpenFileName",
                    return_value=(str(self.green), "")):
                dlg.photo_choose_btn.click()
                QApplication.processEvents()
            self.assertTrue(dlg.photo_theme_chk.isEnabled())
            self.assertTrue(dlg.photo_theme_chk.isChecked())
            self.assertTrue(theme.photo_theme_active())
            self.assertEqual(len(dlg._swatches), 4)
            derived = theme.tokens("light")
            self.assertIn(f"background: {derived['ACCENT']};",
                          dlg._swatches[2].styleSheet())
            dlg.photo_theme_chk.setChecked(False)
            QApplication.processEvents()
            self.assertFalse(theme.photo_theme_active())
            self.assertTrue(w._photo_backdrop.active)
            dlg.photo_theme_chk.setChecked(True)
            QApplication.processEvents()
            self.assertTrue(theme.photo_theme_active())
        finally:
            dlg.deleteLater()

    def test_open_dot_icon_follows_theme_and_photo_palette(self):
        from xrd_toolkit.gui.files import open_figures

        def dot_color(icon):
            img = icon.pixmap(10, 10).toImage()
            return img.pixelColor(5, 5).name()

        icon_light = open_figures._open_dot_icon()
        self.assertEqual(dot_color(icon_light),
                         theme.LIGHT_TOKENS["ACCENT_TEXT"])
        theme.set_preference("dark", app=self.app, persist=False)
        icon_dark = open_figures._open_dot_icon()
        self.assertIsNot(icon_dark, icon_light)
        self.assertEqual(dot_color(icon_dark),
                         theme.DARK_TOKENS["ACCENT_TEXT"])
        backdrop.install_photo(self.green)
        icon_photo = open_figures._open_dot_icon()
        self.assertEqual(dot_color(icon_photo),
                         theme.tokens("dark")["ACCENT_TEXT"])

    # ── 图表显示层 ────────────────────────────────────────────
    def test_charts_stay_white_under_photo_theme_and_export_paper(self):
        """界面换照片配色时，图表屏上与导出都保持论文白底、数据色不变。"""
        from matplotlib import colors as mcolors
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        from matplotlib.image import imread
        backdrop.install_photo(self.green)
        self.assertTrue(theme.photo_theme_active())
        fig = Figure(figsize=(4, 3))
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        ax.plot([0, 1], [1, 0], color=plot_style.SERIES_COLORS[0])
        ax.set_title("title")
        ax.grid(alpha=0.3, linestyle=":")
        ax.text(0.1, 0.8, "note",
                bbox=dict(facecolor="white", alpha=0.7, edgecolor="none"))
        try:
            for mode in ("light", "dark"):
                theme.set_preference(mode, app=self.app, persist=False)
                plot_style.set_display_mode(mode)
                canvas.draw()
                self.assertEqual(mcolors.to_hex(ax.get_facecolor()),
                                 "#ffffff")
                self.assertEqual(mcolors.to_hex(fig.get_facecolor()),
                                 "#ffffff")
                self.assertEqual(mcolors.to_hex(ax.lines[0].get_color()),
                                 plot_style.SERIES_COLORS[0].lower())
                patch = ax.texts[0].get_bbox_patch()
                self.assertEqual(mcolors.to_hex(patch.get_facecolor()),
                                 "#ffffff")
                out = Path(tempfile.mktemp(suffix=".png"))
                plot_style.savefig_paper(fig, out, dpi=60)
                img = imread(out)
                self.assertGreater(img[0, 0, 0], 0.95)
                self.assertGreater(img[0, 0, 1], 0.95)
                out.unlink(missing_ok=True)
            # 关掉照片配色后图表也仍是白底
            backdrop.set_theme_follow_photo(False)
            theme.set_preference("light", app=self.app, persist=False)
            plot_style.set_display_mode("light")
            canvas.draw()
            self.assertEqual(mcolors.to_hex(ax.get_facecolor()), "#ffffff")
            self.assertEqual(mcolors.to_hex(ax.lines[0].get_color()),
                             plot_style.SERIES_COLORS[0].lower())
        finally:
            canvas.deleteLater()

if __name__ == "__main__":
    unittest.main()
