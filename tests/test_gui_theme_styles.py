"""内置渐变主题风格（2026-12-18）：森林/海洋/晚霞/极光 + 玻璃质感。"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from xrd_toolkit.gui import (  # noqa: E402
    backdrop, photo_theme, theme, theme_styles, ui_state)
from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.gui.appearance_dialog import AppearanceDialog  # noqa: E402


def _solid_png(path: Path, color: str) -> Path:
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


def _hue(hex_color: str) -> float:
    return photo_theme._hex_hsl(hex_color)[0]


class TestThemeStyleTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_all_styles_have_tokens_and_contrast(self):
        self.assertEqual(theme_styles.STYLE_ORDER[0], "default")
        self.assertIn("forest", theme_styles.STYLE_ORDER)
        self.assertIn("ocean", theme_styles.STYLE_ORDER)
        for name in ("forest", "ocean", "sunset", "aurora"):
            pair = theme_styles.style_tokens(name)
            light, dark = pair["light"], pair["dark"]
            self.assertEqual(set(light), set(theme.LIGHT_TOKENS), name)
            self.assertEqual(set(dark), set(theme.DARK_TOKENS), name)
            seed_h = theme_styles.STYLES[name]["hue"]
            self.assertLess(abs(_hue(light["ACCENT"]) - seed_h), 35.0, name)
            self.assertLess(abs(_hue(dark["ACCENT"]) - seed_h), 35.0, name)
            for tokens in (light, dark):
                self.assertGreaterEqual(
                    photo_theme.contrast_ratio(tokens["TEXT"],
                                               tokens["SURFACE"]), 7.0)
                self.assertGreaterEqual(
                    photo_theme.contrast_ratio(tokens["MUTED"],
                                               tokens["SURFACE"]), 4.5)
                self.assertGreaterEqual(
                    photo_theme.contrast_ratio(tokens["ACCENT_TEXT"],
                                               tokens["SURFACE"]), 4.5)
                self.assertGreaterEqual(
                    photo_theme.contrast_ratio("#ffffff",
                                               tokens["ACCENT"]), 4.5)
                self.assertGreaterEqual(
                    photo_theme.contrast_ratio(tokens["SELECT_TEXT"],
                                               tokens["SELECT"]), 4.5)
                for fg in ("DANGER", "DANGER_TEXT", "WARN"):
                    for bg in ("BG", "SURFACE", "CARD_BG"):
                        self.assertGreaterEqual(
                            photo_theme.contrast_ratio(tokens[fg],
                                                       tokens[bg]), 4.5)
            self.assertGreater(
                photo_theme._rel_lum(light["BG"]),
                photo_theme._rel_lum(dark["BG"]) + 0.5)

    def test_gradients_are_generated_not_external_assets(self):
        self.assertTrue(theme_styles.style_pixmap("default", "light").isNull())
        light = theme_styles.style_pixmap("forest", "light")
        dark = theme_styles.style_pixmap("forest", "dark")
        self.assertFalse(light.isNull())
        self.assertFalse(dark.isNull())
        self.assertGreater(light.width(), 200)
        li = light.toImage()
        di = dark.toImage()
        self.assertGreater(
            photo_theme._rel_lum_rgb(
                (li.pixelColor(5, 5).redF(), li.pixelColor(5, 5).greenF(),
                 li.pixelColor(5, 5).blueF())),
            photo_theme._rel_lum_rgb(
                (di.pixelColor(5, 5).redF(), di.pixelColor(5, 5).greenF(),
                 di.pixelColor(5, 5).blueF())) + 0.2)

    def test_unknown_style_falls_back_to_default(self):
        self.assertEqual(theme_styles.style_tokens("nope")["light"],
                         theme.LIGHT_TOKENS)


class TestThemeStyleIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.orig_palette = self.app.palette()
        self.orig_stylesheet = self.app.styleSheet()
        self.orig_state_path = ui_state.STATE_PATH
        self.orig_pref = theme._preference
        self.orig_mode = theme._active_mode
        self.tmpdir = Path(tempfile.mkdtemp(prefix="xrd_style_test_"))
        ui_state.STATE_PATH = self.tmpdir / "ui_state.json"
        theme._preference = "light"
        theme._active_mode = "light"
        theme.set_photo_tokens(None, None)
        theme.apply_theme(self.app, "light")
        self._windows = []
        self.photo = _solid_png(self.tmpdir / "warm.png", "#d06030")

    def tearDown(self):
        for win in self._windows:
            try:
                win.hide()
                win.close()
            except RuntimeError:
                pass
        self._windows.clear()
        QApplication.processEvents()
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
        w.menuBar().setVisible(False)
        if show:
            w.resize(1100, 760)
            w.show()
            QApplication.processEvents()
        return w

    def test_style_applies_palette_and_generated_gradient_background(self):
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        self.assertTrue(theme.photo_theme_active())
        want = theme_styles.style_tokens("forest")["light"]
        self.assertEqual(theme.tokens("light"), want)
        self.assertEqual(
            self.app.palette().color(QPalette.ColorRole.Window).name(),
            want["BG"])
        w = self._window(show=True)
        bd = w._photo_backdrop
        self.assertTrue(bd.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)
        self.assertEqual(bd.style, "forest")
        w.grab()
        shot = w.grab().toImage()
        # 中央工作区清晰渐变是绿色调（绿通道高于红）
        vp = w.mdi.viewport()
        p = vp.mapTo(w, QPoint(vp.width() - 20, 20))
        c = shot.pixelColor(p)
        self.assertGreater(c.green(), c.red())
        # 工具栏毛玻璃也透出绿色调，而不是纯底色
        tb_px = shot.pixelColor(900, 15)
        self.assertNotEqual(tb_px.name(), want["BG"])
        self.assertGreater(tb_px.green(), tb_px.red())

    def test_style_works_with_dark_mode(self):
        backdrop.save_settings(style="ocean")
        backdrop.notify_photo_changed()
        w = self._window(show=True)
        light_tokens = dict(theme.tokens("light"))
        theme.set_preference("dark", app=self.app, persist=False)
        dark_tokens = dict(theme.tokens("dark"))
        self.assertEqual(dark_tokens,
                         theme_styles.style_tokens("ocean")["dark"])
        self.assertNotEqual(light_tokens["BG"], dark_tokens["BG"])
        self.assertTrue(w._photo_backdrop.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)
        self.assertEqual(w._photo_backdrop.style, "ocean")
        self.assertEqual(
            self.app.palette().color(QPalette.ColorRole.Window).name(),
            dark_tokens["BG"])
        theme.set_preference("light", app=self.app, persist=False)
        self.assertEqual(theme.tokens("light"), light_tokens)

    def test_log_dock_joins_sidebars_without_seam(self):
        """方案 A：日志坞与左右侧栏之间的 6px 分隔热区补成同色玻璃。"""
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        w = self._window(show=False)
        w.param_dock.show()
        w.resize(1400, 860)
        w.show()
        QApplication.processEvents()
        QApplication.processEvents()
        rects = w._dock_connector_rects()
        self.assertEqual(len(rects), 3,
                         "左右两个竖向热区 + 中央与日志之间的横向热区都应补玻璃")
        for r in rects:
            self.assertGreaterEqual(min(r.width(), r.height()), 5.0,
                                    "拖动热区宽度/高度要保留")
        shot = w.grab().toImage()
        log = w.log_dock
        log_left = log.mapTo(w, QPoint(0, 0)).x()
        log_top = log.mapTo(w, QPoint(0, 0)).y()
        y = log_top + log.height() // 2
        # 左：文件坞玻璃右缘 ↔ 连接玻璃 ↔ 日志坞玻璃左缘
        file_d = w.file_dock
        file_right = (file_d.mapTo(w, QPoint(0, 0)).x()
                      + file_d.width())
        near_file = shot.pixelColor(file_right - 3, y)
        gap = shot.pixelColor((file_right + log_left) // 2, y)
        near_log = shot.pixelColor(log_left + 3, y)
        for other in (near_file, near_log):
            diff = max(abs(gap.red() - other.red()),
                       abs(gap.green() - other.green()),
                       abs(gap.blue() - other.blue()))
            self.assertLessEqual(diff, 2, (gap.getRgb(), other.getRgb()))
        # 右：参数坞玻璃左缘 ↔ 连接玻璃 ↔ 日志坞玻璃右缘
        param = w.param_dock
        param_left = (param.mapTo(w, QPoint(0, 0)).x())
        log_right = log_left + log.width()
        near_param = shot.pixelColor(param_left + 3, y)
        gap_r = shot.pixelColor((log_right + param_left) // 2, y)
        near_log_r = shot.pixelColor(log_right - 3, y)
        for other in (near_param, near_log_r):
            diff = max(abs(gap_r.red() - other.red()),
                       abs(gap_r.green() - other.green()),
                       abs(gap_r.blue() - other.blue()))
            self.assertLessEqual(diff, 2,
                                 (gap_r.getRgb(), other.getRgb()))

    def test_toolbar_group_separators_are_visible_fading_lines(self):
        """顶部工具栏分组竖线：毛玻璃模式下也要画出可见的渐隐发丝线。"""
        from PySide6.QtWidgets import QToolBar
        from xrd_toolkit.gui.polish import ToolbarSeparator
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        w = self._window(show=True)
        tb = w.findChild(QToolBar)
        seps = tb.findChildren(ToolbarSeparator)
        self.assertEqual(len(seps), 6, "6 处分组都应有竖线")
        sep = seps[0]
        self.assertEqual(sep.width(), 11)
        shot = w.grab().toImage()
        pt = sep.mapTo(w, QPoint(0, 0))
        mid_y = pt.y() + sep.height() // 2
        line = shot.pixelColor(pt.x() + sep.width() // 2, mid_y)
        bg = shot.pixelColor(pt.x() + 2, mid_y)
        diff = max(abs(line.red() - bg.red()),
                   abs(line.green() - bg.green()),
                   abs(line.blue() - bg.blue()))
        self.assertGreaterEqual(diff, 8,
                                (line.getRgb(), bg.getRgb()))

    def test_dock_titlebars_and_mdi_title_style_are_unified(self):
        from xrd_toolkit.gui.polish import (
            ChromeButton, DockTitleBar, WindowTitleStyle)
        w = self._window(show=True)
        self.assertTrue(bool(self.app.property(
            "_xrd_window_title_style_installed")))
        for dock in (w.file_dock, w.param_dock, w.log_dock):
            bar = dock.titleBarWidget()
            self.assertIsInstance(bar, DockTitleBar)
            self.assertIsInstance(bar.float_btn, ChromeButton)
            self.assertIsInstance(bar.close_btn, ChromeButton)
            self.assertEqual(bar.close_btn._size, 18)

    def test_bottom_strip_and_coord_readout_are_harmonized(self):
        """分析条以轻玻璃 + 中性双层边呈现；坐标读数无硬边框、柔和圆角。"""
        w = self._window(show=True)
        strip = w._bottom_strip
        self.assertIsNotNone(getattr(strip, "_card_rim", None),
                             "分析条应与其他卡片共用双层描边")
        css = strip.styleSheet()
        self.assertIn("border: none", css)
        self.assertIn("rgba(", css)
        coord_css = w.coord_label.styleSheet()
        self.assertIn("border: none", coord_css)
        self.assertIn("border-radius: 6px", coord_css)
        self.assertIn("background: rgba(", coord_css)
        self.assertIn("Microsoft YaHei", coord_css)

    def test_bottom_strip_aligns_with_workspace_and_is_fully_rounded(self):
        """底栏只在有图时出现，与画图卡片左右对齐、四角 8px、离日志留间距。"""
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        w = self._window(show=False)
        w.param_dock.show()
        w.resize(1400, 860)
        w.show()
        QApplication.processEvents()
        QApplication.processEvents()
        strip = w._bottom_strip
        self.assertTrue(strip.isHidden(), "空工作区不显示底栏")
        # 开一个假图面板：底栏才出现，用于检查与画图卡片/日志的几何关系
        sub = w.mdi.addSubWindow(QWidget())
        sub.resize(220, 160)
        sub.show()
        QApplication.processEvents()
        QApplication.processEvents()
        self.assertFalse(strip.isHidden())
        card = w._workspace_card
        log = w.log_dock
        st = strip.mapTo(w, QPoint(0, 0))
        ct = card.mapTo(w, QPoint(0, 0))
        lt = log.mapTo(w, QPoint(0, 0))
        self.assertEqual(st.x(), ct.x(),
                         "底栏应与中央画图卡片左边对齐")
        self.assertEqual(strip.width(), card.width(),
                         "底栏应与中央画图卡片等宽")
        gap = lt.y() - (st.y() + strip.height())
        self.assertGreaterEqual(gap, 6)
        self.assertLessEqual(gap, 12,
                             "底栏与日志之间要留出呼吸间距，不能贴边遮挡")
        css = strip.styleSheet()
        self.assertIn("border-radius: 8px", css,
                      "分析条四个角都应为 8px 圆角")
        self.assertNotIn("border-bottom-left-radius: 0", css)
        self.assertNotIn("border-bottom-right-radius: 0", css)

    def test_sidebar_seam_caps_join_single_continuous_border(self):
        """日志坞顶/底边在 6px 接缝热区处也要连续（不能断一截露缝）。"""
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        w = self._window(show=False)
        w.param_dock.show()
        w.resize(1400, 860)
        w.show()
        QApplication.processEvents()
        QApplication.processEvents()
        shot = w.grab().toImage()
        log = w.log_dock
        lt = log.mapTo(w, QPoint(0, 0))
        fd = w.file_dock
        file_right = (fd.mapTo(w, QPoint(0, 0)).x() + fd.width())
        log_left = lt.x()
        mx = (file_right + log_left) // 2
        self.assertGreater(log_left, file_right,
                           "拖动热区应保留")
        for y_edge, y_in in ((lt.y(), lt.y() + 4),
                             (lt.y() + log.height() - 1,
                              lt.y() + log.height() - 5)):
            cap = shot.pixelColor(mx, y_edge)
            inside = shot.pixelColor(mx, y_in)
            diff = max(abs(cap.red() - inside.red()),
                       abs(cap.green() - inside.green()),
                       abs(cap.blue() - inside.blue()))
            self.assertGreaterEqual(diff, 8,
                                    (cap.getRgb(), inside.getRgb()))
            log_edge = shot.pixelColor(log_left + 20, y_edge)
            join = max(abs(cap.red() - log_edge.red()),
                       abs(cap.green() - log_edge.green()),
                       abs(cap.blue() - log_edge.blue()))
            self.assertLessEqual(join, 12,
                                 (cap.getRgb(), log_edge.getRgb()))

    def test_side_dock_cards_have_visible_outlines(self):
        """文件/参数/日志同时打开时，每张侧栏卡片要有 1px 细描边分界。"""
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        w = self._window(show=False)
        w.param_dock.show()
        w.resize(1400, 860)
        w.show()
        QApplication.processEvents()
        QApplication.processEvents()
        shot = w.grab().toImage()

        def _diff(c1, c2):
            return max(abs(c1.red() - c2.red()),
                       abs(c1.green() - c2.green()),
                       abs(c1.blue() - c2.blue()))

        fd = w.file_dock
        ft = fd.mapTo(w, QPoint(0, 0))
        y = ft.y() + 80
        edge = shot.pixelColor(ft.x() + fd.width() - 1, y)
        inside = shot.pixelColor(ft.x() + fd.width() - 6, y)
        self.assertGreaterEqual(_diff(edge, inside), 8,
                                (edge.getRgb(), inside.getRgb()))
        pd = w.param_dock
        pt = pd.mapTo(w, QPoint(0, 0))
        edge_p = shot.pixelColor(pt.x(), pt.y() + 80)
        inside_p = shot.pixelColor(pt.x() + 5, pt.y() + 80)
        self.assertGreaterEqual(_diff(edge_p, inside_p), 8,
                                (edge_p.getRgb(), inside_p.getRgb()))
        log = w.log_dock
        lt = log.mapTo(w, QPoint(0, 0))
        mx = lt.x() + log.width() // 2
        edge_top = shot.pixelColor(mx, lt.y())
        inside_top = shot.pixelColor(mx, lt.y() + 4)
        self.assertGreaterEqual(_diff(edge_top, inside_top), 8,
                                (edge_top.getRgb(), inside_top.getRgb()))
        edge_bot = shot.pixelColor(mx, lt.y() + log.height() - 1)
        inside_bot = shot.pixelColor(mx, lt.y() + log.height() - 5)
        self.assertGreaterEqual(_diff(edge_bot, inside_bot), 8,
                                (edge_bot.getRgb(), inside_bot.getRgb()))

    def test_dock_outer_window_corners_stay_square(self):
        """靠窗口外侧的角保持直角——不能做出圆角把窗口底色露出来。"""
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        w = self._window(show=False)
        w.param_dock.show()
        w.resize(1400, 860)
        w.show()
        QApplication.processEvents()
        QApplication.processEvents()
        shot = w.grab().toImage()

        def _diff(c1, c2):
            return max(abs(c1.red() - c2.red()),
                       abs(c1.green() - c2.green()),
                       abs(c1.blue() - c2.blue()))

        fd = w.file_dock
        ft = fd.mapTo(w, QPoint(0, 0))
        # 文件坞：左上标题角 + 左下内容角（x=1/2 处仍应是玻璃色，
        # 不能是窗口渐变底图）。对比同排/同列的卡片内部像素。
        tl = shot.pixelColor(ft.x() + 2, ft.y() + 2)
        tl_in = shot.pixelColor(ft.x() + 2, ft.y() + 14)
        self.assertLessEqual(_diff(tl, tl_in), 18,
                             (tl.getRgb(), tl_in.getRgb()))
        bl = shot.pixelColor(ft.x() + 2,
                             ft.y() + fd.height() - 2)
        bl_in = shot.pixelColor(ft.x() + 14,
                                ft.y() + fd.height() - 2)
        self.assertLessEqual(_diff(bl, bl_in), 18,
                             (bl.getRgb(), bl_in.getRgb()))
        # 内侧顶角也不能再做圆角露黑三角：文件坞右上 / 参数坞左上
        inner_tr = shot.pixelColor(ft.x() + fd.width() - 3, ft.y() + 3)
        inner_tr_in = shot.pixelColor(ft.x() + fd.width() - 3, ft.y() + 16)
        self.assertLessEqual(_diff(inner_tr, inner_tr_in), 18,
                             (inner_tr.getRgb(), inner_tr_in.getRgb()))
        pd = w.param_dock
        pt = pd.mapTo(w, QPoint(0, 0))
        inner_tl = shot.pixelColor(pt.x() + 3, pt.y() + 3)
        inner_tl_in = shot.pixelColor(pt.x() + 3, pt.y() + 16)
        self.assertLessEqual(_diff(inner_tl, inner_tl_in), 18,
                             (inner_tl.getRgb(), inner_tl_in.getRgb()))
        # 参数坞：右上标题角 + 右下内容角
        tr = shot.pixelColor(pt.x() + pd.width() - 3, pt.y() + 2)
        tr_in = shot.pixelColor(pt.x() + pd.width() - 3, pt.y() + 14)
        self.assertLessEqual(_diff(tr, tr_in), 18,
                             (tr.getRgb(), tr_in.getRgb()))
        br = shot.pixelColor(pt.x() + pd.width() - 3,
                             pt.y() + pd.height() - 2)
        br_in = shot.pixelColor(pt.x() + pd.width() - 15,
                                pt.y() + pd.height() - 2)
        self.assertLessEqual(_diff(br, br_in), 18,
                             (br.getRgb(), br_in.getRgb()))

    def test_style_persists_across_window_creation(self):
        backdrop.save_settings(style="sunset")
        backdrop.notify_photo_changed()
        theme.set_photo_tokens(None, None)
        w = self._window(show=True)
        self.assertTrue(theme.photo_theme_active())
        self.assertEqual(theme.tokens("light"),
                         theme_styles.style_tokens("sunset")["light"])
        self.assertTrue(w._photo_backdrop.active)
        self.assertEqual(w._photo_backdrop.style, "sunset")
        self.assertEqual(ui_state.load_state()["theme"]["style"], "sunset")

    def test_photo_and_style_coordination(self):
        backdrop.save_settings(style="forest")
        backdrop.notify_photo_changed()
        forest_tokens = theme_styles.style_tokens("forest")["light"]
        # 选照片默认开启「配色跟随照片」→ 配色改跟照片，照片作背景
        ok, msg = backdrop.install_photo(self.photo)
        self.assertTrue(ok, msg)
        self.assertTrue(backdrop.load_settings()["photo_theme"])
        # 暖色照片 vs 森林绿：强调色相明显不同
        self.assertGreater(
            abs(_hue(theme.tokens("light")["ACCENT"])
                - _hue(forest_tokens["ACCENT"])), 60.0)
        # 关掉「配色跟随照片」→ 配色回到森林风格，照片仍作背景
        backdrop.set_theme_follow_photo(False)
        self.assertEqual(theme.tokens("light"), forest_tokens)
        w = self._window(show=True)
        self.assertTrue(w._photo_backdrop.active)
        self.assertEqual(w._photo_backdrop.style, "forest")
        # 清除照片 → 回森林渐变背景 + 森林配色
        backdrop.clear_photo()
        QApplication.processEvents()
        self.assertEqual(theme.tokens("light"), forest_tokens)
        self.assertTrue(w._photo_backdrop.active)
        self.assertEqual(w._photo_backdrop.style, "forest")
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)

    def test_corrupt_photo_falls_back_to_style_gradient(self):
        backdrop.save_settings(
            style="ocean", photo="theme_background.png", photo_theme=True)
        (self.tmpdir / "theme_background.png").write_bytes(b"broken")
        theme.set_photo_tokens(None, None)
        w = self._window(show=True)
        self.assertEqual(theme.tokens("light"),
                         theme_styles.style_tokens("ocean")["light"])
        bd = w._photo_backdrop
        self.assertTrue(bd.active, "坏照片应回退到风格渐变背景")
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)
        self.assertEqual(bd.style, "ocean")
        # 换风格仍能刷新回退渐变
        backdrop.save_settings(style="sunset")
        backdrop.notify_photo_changed()
        QApplication.processEvents()
        self.assertEqual(theme.tokens("light"),
                         theme_styles.style_tokens("sunset")["light"])
        self.assertEqual(bd.style, "sunset")
        self.assertTrue(bd.active)

    def test_dialog_style_combo_coordinates_with_photo(self):
        w = self._window()
        dlg = AppearanceDialog(w)
        try:
            self.assertEqual(dlg.style_combo.count(),
                             len(theme_styles.STYLE_ORDER))
            self.assertEqual(dlg.style_combo.currentData(), "default")
            dlg.style_combo.setCurrentIndex(
                dlg.style_combo.findData("forest"))
            QApplication.processEvents()
            self.assertEqual(backdrop.load_settings()["style"], "forest")
            self.assertEqual(theme.tokens("light"),
                             theme_styles.style_tokens("forest")["light"])
            self.assertIn("森林", dlg.photo_status.text())
            # 选照片 → 默认跟随照片配色
            ok, _ = backdrop.install_photo(self.photo)
            self.assertTrue(ok)
            self.assertTrue(backdrop.load_settings()["photo_theme"])
            self.assertNotEqual(theme.tokens("light")["ACCENT"],
                                theme_styles.style_tokens(
                                    "forest")["light"]["ACCENT"])
            # 再手动选风格 → 自动关闭照片配色跟随，照片仍作背景
            dlg.style_combo.setCurrentIndex(
                dlg.style_combo.findData("ocean"))
            QApplication.processEvents()
            self.assertEqual(backdrop.load_settings()["style"], "ocean")
            self.assertFalse(backdrop.load_settings()["photo_theme"])
            self.assertEqual(theme.tokens("light"),
                             theme_styles.style_tokens("ocean")["light"])
            self.assertTrue(w._photo_backdrop.active)
            self.assertEqual(dlg.style_combo.currentData(), "ocean")
            self.assertFalse(dlg.photo_theme_chk.isChecked())
            # 清除照片 → 保留海洋风格渐变
            dlg._clear_photo()
            QApplication.processEvents()
            self.assertEqual(theme.tokens("light"),
                             theme_styles.style_tokens("ocean")["light"])
            self.assertTrue(w._photo_backdrop.active)
            self.assertEqual(dlg.style_combo.currentData(), "ocean")
        finally:
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
