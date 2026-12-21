"""日/夜主题即时切换 + 图表显示层 + 导出白底（2026-12-17）。

只在本文件内验证；setUp 保存/tearDown 还原 QApplication 的
palette/stylesheet，并把 ui_state.STATE_PATH 指到临时文件，避免污染
同进程其他用例或用户状态。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget)

from xrd_toolkit.gui import theme  # noqa: E402
from xrd_toolkit.gui import ui_state  # noqa: E402
from xrd_toolkit.gui.appearance_dialog import AppearanceDialog  # noqa: E402
from xrd_toolkit.simulation import plot_style as theme_plot_style  # noqa: E402


class TestThemeSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.orig_palette = self.app.palette()
        self.orig_stylesheet = self.app.styleSheet()
        self.orig_state_path = ui_state.STATE_PATH
        ui_state.STATE_PATH = Path(tempfile.mktemp(suffix="_ui_state.json"))
        self._orig_pref = theme._preference
        self._orig_mode = theme._active_mode
        theme._preference = "system"
        theme._active_mode = "light"
        theme.set_photo_tokens(None, None)
        from xrd_toolkit.simulation import plot_style
        plot_style.set_display_mode("light")

    def tearDown(self):
        from xrd_toolkit.simulation import plot_style
        plot_style.set_display_mode("light")
        theme._preference = self._orig_pref
        theme._active_mode = self._orig_mode
        theme.set_photo_tokens(None, None)
        theme.reset_native_color_scheme(self.app)
        self.app.setPalette(self.orig_palette)
        self.app.setStyleSheet(self.orig_stylesheet)
        ui_state.STATE_PATH = self.orig_state_path
        try:
            ui_state.STATE_PATH.unlink(missing_ok=True)
        except OSError:
            pass

    # ── 令牌与生成 ─────────────────────────────────────────────
    def test_light_and_dark_tokens_cover_same_keys(self):
        self.assertEqual(set(theme.LIGHT_TOKENS), set(theme.DARK_TOKENS))
        self.assertNotEqual(theme.LIGHT_TOKENS["BG"], theme.DARK_TOKENS["BG"])
        # 深色主题是深灰蓝：底比文字暗
        self.assertLess(theme.DARK_TOKENS["BG"], "#808080")

    def test_build_palette_follows_mode(self):
        light = theme.build_palette("light")
        dark = theme.build_palette("dark")
        self.assertEqual(light.color(QPalette.ColorRole.Window).name(),
                         theme.LIGHT_TOKENS["BG"])
        self.assertEqual(dark.color(QPalette.ColorRole.Window).name(),
                         theme.DARK_TOKENS["BG"])
        self.assertEqual(dark.color(QPalette.ColorRole.Text).name(),
                         theme.DARK_TOKENS["TEXT"])

    def test_stylesheet_uses_each_modes_tokens(self):
        light = theme.build_stylesheet("light")
        dark = theme.build_stylesheet("dark")
        self.assertIn(theme.LIGHT_TOKENS["BG"], light)
        self.assertIn(theme.DARK_TOKENS["BG"], dark)
        self.assertNotIn(theme.DARK_TOKENS["BG"], light)
        # 旧测试依赖的日间常量表仍指向日间
        self.assertEqual(theme._STYLE_SHEET, light)

    # ── 即时重刷控件样式 ──────────────────────────────────────
    def test_hint_and_tone_follow_instant_switch(self):
        label = QLabel("提示")
        theme.hint(label)
        self.assertIn(theme.LIGHT_TOKENS["MUTED"], label.styleSheet())
        danger = QLabel("警告")
        theme.tone(danger, "danger", extra="font-weight: 600;")
        self.assertIn(theme.LIGHT_TOKENS["DANGER_TEXT"],
                      danger.styleSheet())
        try:
            theme.set_preference("dark", persist=False)
            self.assertIn(theme.DARK_TOKENS["MUTED"], label.styleSheet())
            self.assertIn(theme.DARK_TOKENS["DANGER_TEXT"],
                          danger.styleSheet())
            self.assertIn("font-weight: 600", danger.styleSheet())
            theme.set_preference("light", persist=False)
            self.assertIn(theme.LIGHT_TOKENS["MUTED"], label.styleSheet())
            self.assertIn(theme.LIGHT_TOKENS["DANGER_TEXT"],
                          danger.styleSheet())
        finally:
            label.deleteLater()
            danger.deleteLater()

    def test_clear_style_unregisters_template(self):
        label = QLabel("x")
        theme.tone(label, "danger")
        theme.clear_style(label)
        self.assertEqual(label.styleSheet(), "")
        theme.set_preference("dark", persist=False)
        self.assertEqual(label.styleSheet(), "")
        label.deleteLater()

    def test_mdi_background_and_toolbar_style_follow_theme(self):
        from PySide6.QtWidgets import QMdiArea
        win = QMainWindow()
        mdi = QMdiArea()
        win.setCentralWidget(mdi)
        btn = QPushButton("外观")
        btn.setProperty("role", "primary")
        try:
            theme.apply_theme(self.app, "light")
            self.assertEqual(mdi.background().color().name(),
                             theme.LIGHT_TOKENS["MDI_BG"])
            theme.apply_theme(self.app, "dark")
            self.assertEqual(mdi.background().color().name(),
                             theme.DARK_TOKENS["MDI_BG"])
            self.assertEqual(
                self.app.palette().color(QPalette.ColorRole.Window).name(),
                theme.DARK_TOKENS["BG"])
            qss = self.app.styleSheet()
            self.assertIn(theme.DARK_TOKENS["SURFACE_ALT"], qss)
            self.assertNotIn(theme.LIGHT_TOKENS["SURFACE_ALT"], qss)
        finally:
            win.close()
            win.deleteLater()
            btn.deleteLater()

    def test_native_titlebar_scheme_follows_preference(self):
        """原生窗口标题栏：明确日/夜强制外观；回到跟随系统先释放强制。"""
        class _FakeHints:
            def __init__(self):
                self.calls = []

            def setColorScheme(self, scheme):
                self.calls.append(("set", scheme.name))

            def unsetColorScheme(self):
                self.calls.append(("unset",))

        fake = _FakeHints()
        orig_forced = theme._native_forced
        orig_ign = theme._ignore_scheme_signal
        try:
            with mock.patch.object(theme, "_style_hints",
                                   return_value=fake), \
                 mock.patch.object(theme, "_system_is_dark",
                                   return_value=False):
                theme._native_forced = None
                theme._preference = "dark"
                theme._apply_native_color_scheme()
                self.assertEqual(fake.calls[-1], ("set", "Dark"))
                self.assertEqual(theme._native_forced, "dark")
                theme._preference = "light"
                theme._apply_native_color_scheme()
                self.assertEqual(fake.calls[-1], ("set", "Light"))
                self.assertEqual(theme._native_forced, "light")
                # 回到跟随系统：先 unset 再读系统值，不能被自己强制的 light 误导
                theme._preference = "system"
                with mock.patch.object(theme, "_system_is_dark",
                                       return_value=True):
                    mode = theme.resolve_mode("system")
                self.assertEqual(fake.calls[-1], ("unset",))
                self.assertIsNone(theme._native_forced)
                self.assertEqual(mode, "dark")
        finally:
            theme._native_forced = orig_forced
            theme._ignore_scheme_signal = orig_ign

    # ── 跟随系统偏好 ──────────────────────────────────────────
    def test_system_preference_resolves_and_manual_overrides(self):
        with mock.patch.object(theme, "_system_is_dark", return_value=True):
            self.assertEqual(theme.resolve_mode("system"), "dark")
            self.assertEqual(theme.resolve_mode("light"), "light")
        with mock.patch.object(theme, "_system_is_dark", return_value=False):
            self.assertEqual(theme.resolve_mode("system"), "light")
            self.assertEqual(theme.resolve_mode("dark"), "dark")

    def test_preference_persists_to_ui_state(self):
        theme.set_preference("dark", app=self.app, persist=True)
        state = ui_state.load_state()
        self.assertEqual(state.get("theme", {}).get("mode"), "dark")
        self.assertEqual(theme.load_preference(), "dark")
        theme.set_preference("light", app=self.app, persist=True)
        self.assertEqual(ui_state.load_state()["theme"]["mode"], "light")
        # 保留 theme 一节里的其他字段（阶段 3 背景照片）
        ui_state.update_section("theme", {"photo": "abc.jpg"})
        theme.set_preference("dark", app=self.app, persist=True)
        section = ui_state.load_state()["theme"]
        self.assertEqual(section.get("photo"), "abc.jpg")
        self.assertEqual(section.get("mode"), "dark")

    # ── 外观对话框 ────────────────────────────────────────────
    def test_appearance_dialog_switches_immediately(self):
        dlg = AppearanceDialog()
        try:
            self.assertEqual(dlg.theme_combo.count(), 3)
            idx = dlg.theme_combo.findData("dark")
            dlg.theme_combo.setCurrentIndex(idx)
            self.assertEqual(theme.effective_mode(), "dark")
            self.assertEqual(theme.preference(), "dark")
            self.assertIn("夜间", dlg.status.text())
            dlg.theme_combo.setCurrentIndex(dlg.theme_combo.findData("light"))
            self.assertEqual(theme.effective_mode(), "light")
            self.assertIn("日间", dlg.status.text())
        finally:
            dlg.deleteLater()

    def test_toolbar_has_appearance_button(self):
        import re
        from xrd_toolkit.gui import app as gui_app
        win = gui_app.create_window()
        try:
            self.assertTrue(hasattr(win, "appearance_btn"))
            self.assertEqual(win.appearance_btn.text(), "外观")
            self.assertEqual(win.appearance_btn.objectName(), "appearance_btn")
            # 模板都真的被格式化过：不许残留 {TOKEN} / {{ }} 字面量
            leftovers = []
            for w in self.app.allWidgets():
                try:
                    css = w.styleSheet()
                except RuntimeError:
                    continue
                if css and (re.search(r"\{[A-Z_]+\}", css) or "{{" in css):
                    leftovers.append((type(w).__name__, w.objectName(),
                                      css[:80]))
            self.assertEqual(leftovers, [])
            # 底部横带的最小宽度靠压紧按钮样式表撑住 960 窗口
            self.assertLessEqual(win._bottom_strip.minimumSizeHint().width(),
                                 300)
        finally:
            win.close()
            win.deleteLater()

    def test_appearance_dialog_content_is_not_squeezed(self):
        """外观/换肤弹窗按完整内容定高，说明文字和按钮不被挤扁（2026-12-21）。"""
        from xrd_toolkit.gui import app as gui_app
        win = gui_app.create_window()
        win.show()
        self.app.processEvents()
        dlg = AppearanceDialog(win)
        try:
            dlg.show()
            self.app.processEvents()
            for btn in (dlg.photo_choose_btn, dlg.photo_clear_btn,
                        dlg.close_btn):
                self.assertGreaterEqual(
                    btn.height(), btn.sizeHint().height(),
                    f"外观弹窗按钮被挤扁：{btn.text()}")
            self.assertGreaterEqual(dlg.height(), dlg.sizeHint().height())
        finally:
            dlg.close()
            win.hide()
            win.close()
            self.app.processEvents()



    # ── 图表显示层 / 导出白底 ─────────────────────────────────
    def _make_canvas(self):
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        fig = Figure(figsize=(4, 3))
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        x = np.linspace(0, 10, 50)
        line_a, = ax.plot(x, np.sin(x), color=theme_plot_style.SERIES_COLORS[0],
                          label="a")
        line_b, = ax.plot(x, np.cos(x), color=theme_plot_style.SERIES_COLORS[1],
                          label="b")
        ax.set_title("title")
        ax.set_xlabel("2θ")
        ax.grid(alpha=0.3, linestyle=":")
        ax.legend()
        ax.text(0.1, 0.8, "note",
                bbox=dict(facecolor="white", alpha=0.7, edgecolor="none"))
        canvas.draw()
        return fig, canvas, ax, line_a, line_b

    def test_charts_stay_paper_white_in_dark_mode(self):
        """2026-12-18：夜间（及照片配色）下图表屏上也保持白底。"""
        from matplotlib import colors as mcolors
        fig, canvas, ax, la, lb = self._make_canvas()
        try:
            self.assertEqual(mcolors.to_hex(ax.get_facecolor()), "#ffffff")
            from xrd_toolkit.simulation import plot_style
            plot_style.set_display_mode("dark")
            canvas.draw()
            self.assertEqual(mcolors.to_hex(ax.get_facecolor()), "#ffffff")
            self.assertEqual(mcolors.to_hex(fig.get_facecolor()), "#ffffff")
            self.assertEqual(mcolors.to_hex(la.get_color()),
                             theme_plot_style.SERIES_COLORS[0].lower())
            self.assertEqual(mcolors.to_hex(lb.get_color()),
                             theme_plot_style.SERIES_COLORS[1].lower())
            tick_rgb = mcolors.to_rgba(
                ax.xaxis.get_major_ticks()[0].label1.get_color())
            self.assertLess(0.299 * tick_rgb[0] + 0.587 * tick_rgb[1]
                            + 0.114 * tick_rgb[2], 0.4)
            patch = ax.texts[0].get_bbox_patch()
            self.assertEqual(mcolors.to_hex(patch.get_facecolor()), "#ffffff")
            plot_style.set_display_mode("light")
            canvas.draw()
            self.assertEqual(mcolors.to_hex(ax.get_facecolor()), "#ffffff")
            self.assertEqual(mcolors.to_hex(la.get_color()),
                             theme_plot_style.SERIES_COLORS[0].lower())
        finally:
            canvas.deleteLater()

    def test_data_line_colors_stay_original_across_theme_modes(self):
        """数据曲线不随主题换色（对比图渐变两端保持原色且可区分）。"""
        from matplotlib import colors as mcolors
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot.colors import _gradient_color
        from xrd_toolkit.simulation import plot_style
        c0 = _gradient_color("蓝", 0, 2)
        c1 = _gradient_color("蓝", 1, 2)
        fig = Figure()
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        l0, = ax.plot([0, 1], [0, 1], color=c0)
        l1, = ax.plot([0, 1], [1, 0], color=c1)
        try:
            for mode in ("dark", "light"):
                plot_style.set_display_mode(mode)
                canvas.draw()
                self.assertEqual(mcolors.to_hex(l0.get_color()),
                                 mcolors.to_hex(c0))
                self.assertEqual(mcolors.to_hex(l1.get_color()),
                                 mcolors.to_hex(c1))
        finally:
            canvas.deleteLater()

    def test_table_item_tones_follow_theme(self):
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
        table = QTableWidget(1, 1)
        item = QTableWidgetItem("异常")
        table.setItem(0, 0, item)
        theme.tone_item(item, "danger")
        try:
            self.assertEqual(item.foreground().color().name(),
                             theme.LIGHT_TOKENS["DANGER_TEXT"])
            theme.set_preference("dark", persist=False)
            self.assertEqual(item.foreground().color().name(),
                             theme.DARK_TOKENS["DANGER_TEXT"])
            theme.tone_item(item, "warn")
            self.assertEqual(item.foreground().color().name(),
                             theme.DARK_TOKENS["WARN"])
            theme.set_preference("light", persist=False)
            self.assertEqual(item.foreground().color().name(),
                             theme.LIGHT_TOKENS["WARN"])
        finally:
            table.deleteLater()

    def test_savefig_paper_stays_white_in_dark_mode(self):
        from matplotlib import colors as mcolors
        from matplotlib.image import imread
        from xrd_toolkit.simulation import plot_style
        fig, canvas, ax, _la, _lb = self._make_canvas()
        try:
            plot_style.set_display_mode("dark")
            canvas.draw()
            self.assertEqual(mcolors.to_hex(ax.get_facecolor()), "#ffffff")
            out = Path(tempfile.mktemp(suffix=".png"))
            plot_style.savefig_paper(fig, out, dpi=60)
            img = imread(out)
            self.assertGreater(img[0, 0, 0], 0.95)       # 白底角落
            self.assertGreater(img[0, 0, 1], 0.95)
            # 导完界面中的图仍是白底
            self.assertEqual(mcolors.to_hex(ax.get_facecolor()), "#ffffff")
            out.unlink(missing_ok=True)
            plot_style.set_display_mode("light")
        finally:
            canvas.deleteLater()

    def test_scatter_and_image_dark_display_no_crash(self):
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        from xrd_toolkit.simulation import plot_style
        fig = Figure()
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        ax.scatter(np.arange(10), np.arange(10),
                   c=[theme_plot_style.SERIES_COLORS[0]] * 10)
        ax.imshow(np.random.rand(8, 8), cmap="magma", aspect="auto")
        try:
            plot_style.set_display_mode("dark")
            canvas.draw()
            # 图像本身保持原色图（不整体改色）
            self.assertIsNotNone(ax.images[0].get_array())
            plot_style.set_display_mode("light")
            canvas.draw()
        finally:
            canvas.deleteLater()

    def test_chromatic_data_patches_keep_their_colors_in_dark(self):
        """数据色块（对比色标等）不能当成白底注释压暗。"""
        from matplotlib import colors as mcolors
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure
        from matplotlib.patches import Rectangle
        from xrd_toolkit.simulation import plot_style
        fig = Figure()
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        swatch = Rectangle((0, 0), 1, 1, facecolor="#9dc3ee",
                           edgecolor="none")
        ax.add_patch(swatch)
        try:
            plot_style.set_display_mode("dark")
            canvas.draw()
            self.assertEqual(mcolors.to_hex(swatch.get_facecolor()),
                             "#9dc3ee")
            plot_style.set_display_mode("light")
            canvas.draw()
        finally:
            canvas.deleteLater()


if __name__ == "__main__":
    unittest.main()
