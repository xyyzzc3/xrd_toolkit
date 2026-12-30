"""用户背景照片（2026-12-18 阶段 3）：复制、渲染、滑块、清除、失效回退。"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from xrd_toolkit.gui import backdrop, theme, ui_state  # noqa: E402
from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.gui.appearance_dialog import AppearanceDialog  # noqa: E402
from xrd_toolkit.simulation import plot_style  # noqa: E402


def _save_solid_png(path: Path, color: str = "#ff00ff") -> Path:
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path)), f"无法保存测试图片 {path}"
    return path


class TestBackdrop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.orig_palette = self.app.palette()
        self.orig_stylesheet = self.app.styleSheet()
        self.orig_state_path = ui_state.STATE_PATH
        self.orig_pref = theme._preference
        self.orig_mode = theme._active_mode
        self.tmpdir = Path(tempfile.mkdtemp(prefix="xrd_backdrop_test_"))
        ui_state.STATE_PATH = self.tmpdir / "ui_state.json"
        theme._preference = "light"
        theme._active_mode = "light"
        theme.set_photo_tokens(None, None)
        theme.apply_theme(self.app, "light")
        plot_style.set_display_mode("light")
        self._windows = []
        self.photo = _save_solid_png(self.tmpdir / "source.png", "#ff00ff")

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
        theme._preference = self.orig_pref
        theme._active_mode = self.orig_mode
        theme.set_photo_tokens(None, None)
        theme.reset_native_color_scheme(self.app)
        self.app.setPalette(self.orig_palette)
        self.app.setStyleSheet(self.orig_stylesheet)
        ui_state.STATE_PATH = self.orig_state_path
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _window(self, *, show=True):
        w = gui_app.create_window()
        self._windows.append(w)
        w.menuBar().setVisible(False)
        if show:
            w.resize(1000, 700)
            w.show()
            QApplication.processEvents()
        return w

    def _mdi_pixel(self, window, image, dx=10, dy=10):
        point = window.mdi.viewport().mapTo(window, QPoint(dx, dy))
        return image.pixelColor(point)

    # ── 复制与持久化 ──────────────────────────────────────────
    def test_install_copies_photo_to_user_dir_and_persists(self):
        ok, msg = backdrop.install_photo(self.photo)
        self.assertTrue(ok, msg)
        stored = self.tmpdir / "theme_background.png"
        self.assertTrue(stored.is_file())
        self.assertEqual(backdrop.load_settings()["photo"],
                         "theme_background.png")
        self.assertEqual(ui_state.load_state()["theme"]["photo"],
                         "theme_background.png")
        # 原图删掉不影响（副本在用户目录）
        self.photo.unlink()
        self.assertTrue(backdrop.path_is_valid_image(stored))
        w = self._window()
        bd = w._photo_backdrop
        self.assertTrue(bd.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)
        self.assertFalse(bd._blurred.isNull(),
                         "毛玻璃底图（模糊照片）应随原图生成")

    def test_photo_survives_restart(self):
        backdrop.install_photo(self.photo)
        w1 = self._window()
        self.assertTrue(w1._photo_backdrop.active)
        w1.hide()
        w1.close()
        w2 = self._window()
        self.assertTrue(w2._photo_backdrop.active)
        self.assertEqual(w2.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)

    def test_clear_removes_copy_and_restores_solid_theme(self):
        backdrop.install_photo(self.photo)
        w = self._window()
        self.assertTrue(w._photo_backdrop.active)
        dialog = AppearanceDialog(w)
        try:
            self.assertIn("theme_background.png", dialog.photo_status.text())
            dialog._clear_photo()
            QApplication.processEvents()
            self.assertEqual(backdrop.load_settings()["photo"], "")
            self.assertFalse((self.tmpdir / "theme_background.png").exists())
            self.assertFalse(w._photo_backdrop.active)
            self.assertEqual(w.mdi.background().style(),
                             Qt.BrushStyle.SolidPattern)
            self.assertEqual(
                w.mdi.background().color().name(),
                theme.LIGHT_TOKENS["MDI_BG"])
            self.assertIn("未设置", dialog.photo_status.text())
            self.assertFalse(dialog.photo_clear_btn.isEnabled())
        finally:
            dialog.deleteLater()

    # ── 绘制：工作区 + 外缘 + 透明度/压暗 ─────────────────────
    def test_photo_paints_workspace_and_frosted_chrome(self):
        from PySide6.QtWidgets import QToolBar
        backdrop.install_photo(self.photo)
        backdrop.save_settings(opacity=1.0, dim=0.0)
        w = self._window(show=True)
        w.grab()
        shot = w.grab().toImage()
        # MDI 空工作区（欢迎卡外）是原图洋红（清晰照片）
        self.assertEqual(self._mdi_pixel(w, shot).name(), "#ff00ff")

        def px(widget, x, y):
            return shot.pixelColor(widget.mapTo(w, QPoint(x, y)))

        # 有文字/控件的区域是半透明毛玻璃：透出洋红（R=B 明显高于 G），
        # 不是纯照片、也不是纯底色
        card = w.welcome_card
        card_px = px(card, card.width() // 2, card.height() - 8)
        self.assertGreater(card_px.red(), card_px.green() + 20)
        self.assertNotEqual(card_px.name(), "#ff00ff")
        tb = w.findChild(QToolBar)
        tb_px = px(tb, tb.width() - 20, 10)
        self.assertGreater(tb_px.red(), tb_px.green() + 40)
        self.assertNotEqual(tb_px.name(), "#ff00ff")
        fl = w.file_list
        fl_px = px(fl, 20, fl.height() - 10)
        self.assertGreater(fl_px.red(), fl_px.green() + 15)
        lt = w.log_text
        lt_px = px(lt, lt.width() - 50, lt.height() - 8)
        self.assertGreater(lt_px.red(), lt_px.green() + 30)
        # 不再有外缘照片画框：窗口最外圈也是玻璃底色，不是照片被裁漏/溢出
        self.assertFalse(hasattr(w._photo_backdrop, "frame"))
        corner = shot.pixelColor(1, 1)
        self.assertNotEqual(corner.name(), "#ff00ff")
        self.assertGreater(corner.red(), corner.green() + 30)

    def test_file_tree_glass_does_not_blacken_checkbox(self):
        """玻璃背景只设在 viewport 上，QTreeWidget 本身不许挂样式表
        （挂上后 Fusion 的条目勾选框会变成实心黑块，日/夜都有）。"""
        w = self._window(show=True)
        self.assertEqual(w.file_list.styleSheet(), "")
        self.assertIn("rgba(", w.file_list.viewport().styleSheet())
        self.assertNotIn("QTreeWidget#file_list", self.app.styleSheet())
        # 日间未勾选状态：渲染出来的勾选框区域不能是实心黑块
        w.grab()
        shot = w.grab().toImage()
        rect = w.file_list.visualItemRect(w.file_list.raw_group)
        origin = w.file_list.viewport().mapTo(w, rect.topLeft())
        # 勾选框在行首约 0..20px 的中间区域
        dark = 0
        for dx in range(2, 18):
            for dy in range(3, max(4, rect.height() - 3)):
                c = shot.pixelColor(origin.x() + dx, origin.y() + dy)
                if c.red() < 40 and c.green() < 40 and c.blue() < 40:
                    dark += 1
        total = 16 * max(1, rect.height() - 6)
        self.assertLess(dark / float(total), 0.35,
                        "文件栏勾选框被画成了黑块")

    def test_blurred_pixmap_reduces_hard_edges(self):
        from PySide6.QtGui import QImage
        img = QImage(64, 16, QImage.Format.Format_RGB32)
        for x in range(64):
            color = QColor("#000000") if x < 32 else QColor("#ffffff")
            for y in range(16):
                img.setPixelColor(x, y, color)
        sharp = QPixmap.fromImage(img)
        blurred = backdrop._blur_pixmap(sharp)
        self.assertFalse(blurred.isNull())
        bimg = blurred.toImage()
        mid = max(1, bimg.width() // 2)
        col = bimg.pixelColor(mid, bimg.height() // 2)
        # 原来的硬边（黑|白）被抹成中间灰
        self.assertGreater(col.red(), 40)
        self.assertLess(col.red(), 215)

    def test_opacity_and_dim_control_render_and_persist(self):
        backdrop.install_photo(self.photo)
        backdrop.save_settings(opacity=1.0, dim=0.0)
        w = self._window()
        dialog = AppearanceDialog(w)
        try:
            dialog.opacity_slider.setValue(50)
            QApplication.processEvents()
            st = backdrop.load_settings()
            self.assertAlmostEqual(st["photo_opacity"], 0.50, places=2)
            w.grab()
            shot = w.grab().toImage()
            c = self._mdi_pixel(w, shot)
            # 洋红与浅色主题 MDI_BG (#eef2f7) 50% 混合：红蓝高、绿居中
            self.assertGreater(c.red(), 200)
            self.assertGreater(c.blue(), 200)
            self.assertLess(c.green(), 180)
            self.assertNotEqual(c.name(), "#ff00ff")
            dialog.dim_slider.setValue(80)
            QApplication.processEvents()
            st = backdrop.load_settings()
            self.assertAlmostEqual(st["photo_dim"], 0.80, places=2)
            dialog.opacity_slider.setValue(100)
            QApplication.processEvents()
            w.grab()
            shot = w.grab().toImage()
            dark = self._mdi_pixel(w, shot)
            self.assertLess(dark.red(), 80)
            self.assertLess(dark.blue(), 90)
        finally:
            dialog.deleteLater()

    def test_workspace_background_tracks_resize_without_overflow(self):
        backdrop.install_photo(self.photo)
        backdrop.save_settings(opacity=1.0, dim=0.0)
        w = self._window(show=True)
        w.resize(900, 620)
        QApplication.processEvents()
        w.grab()
        bd = w._photo_backdrop
        self.assertTrue(bd.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)
        shot = w.grab().toImage()
        self.assertEqual(self._mdi_pixel(w, shot, 8, 8).name(), "#ff00ff")

    def test_workspace_is_uniform_blurred_backdrop_without_sharp_seam(self):
        """中央工作区与窗口底图同一层柔焦壁纸：不再框内清晰/框外模糊。"""
        # 左右黑白硬边照片：清晰时中线两侧是纯黑/纯白，柔焦后中线是灰
        img = QImage(64, 16, QImage.Format.Format_RGB32)
        for x in range(64):
            c = QColor("#000000") if x < 32 else QColor("#ffffff")
            for y in range(16):
                img.setPixelColor(x, y, c)
        split = self.tmpdir / "split.png"
        self.assertTrue(img.save(str(split)))
        ok, msg = backdrop.install_photo(split)
        self.assertTrue(ok, msg)
        backdrop.save_settings(opacity=1.0, dim=0.0)
        w = self._window(show=True)
        w.grab()
        shot = w.grab().toImage()
        vp = w.mdi.viewport()
        c = self._mdi_pixel(w, shot, vp.width() // 2, vp.height() // 2)
        self.assertGreater(c.red(), 30,
                           "MDI 应显示柔焦底图，不能是清晰硬边照片")
        self.assertLess(c.red(), 225)
        self.assertTrue(w.mdi.mask().isEmpty(),
                        "中央工作区不再用圆角遮罩切壁纸")
        self.assertFalse(hasattr(w._workspace_card, "_card_rim"),
                         "中央工作区不再挂一圈卡片描边框")

    def test_blur_slider_persists_and_updates_backdrop(self):
        backdrop.install_photo(self.photo)
        w = self._window(show=True)
        dlg = AppearanceDialog(w)
        try:
            self.assertAlmostEqual(
                backdrop.load_settings()["photo_blur"], 0.55, places=2)
            dlg.blur_slider.setValue(85)
            QApplication.processEvents()
            self.assertAlmostEqual(
                backdrop.load_settings()["photo_blur"], 0.85, places=2)
            self.assertAlmostEqual(w._photo_backdrop.blur, 0.85, places=2)
            dlg.blur_slider.setValue(0)
            QApplication.processEvents()
            self.assertAlmostEqual(
                backdrop.load_settings()["photo_blur"], 0.0, places=2)
            self.assertAlmostEqual(w._photo_backdrop.blur, 0.0, places=2)
        finally:
            dlg.deleteLater()

    # ── 选图校验与外观对话框 ──────────────────────────────────
    def test_choose_photo_rejects_bad_files(self):
        bad = self.tmpdir / "fake.png"
        bad.write_bytes(b"not an image")
        ok, msg = backdrop.install_photo(bad)
        self.assertFalse(ok)
        self.assertIn("无法读取", msg)
        self.assertEqual(backdrop.load_settings()["photo"], "")
        txt = self.tmpdir / "photo.txt"
        txt.write_text("x", encoding="utf-8")
        ok2, msg2 = backdrop.install_photo(txt)
        self.assertFalse(ok2)
        self.assertIn("不支持", msg2)

    def test_dialog_choose_button_updates_window(self):
        w = self._window()
        dlg = AppearanceDialog(w)
        try:
            with mock.patch(
                    "xrd_toolkit.gui.appearance_dialog.QFileDialog."
                    "getOpenFileName",
                    return_value=(str(self.photo), "")):
                dlg.photo_choose_btn.click()
                QApplication.processEvents()
            self.assertEqual(backdrop.load_settings()["photo"],
                             "theme_background.png")
            self.assertTrue(w._photo_backdrop.active)
            self.assertIn("theme_background.png", dlg.photo_status.text())
            self.assertTrue(dlg.photo_clear_btn.isEnabled())
        finally:
            dlg.deleteLater()

    # ── 失效回退与主题切换 ────────────────────────────────────
    def test_missing_and_corrupt_photo_fall_back_to_solid(self):
        backdrop.save_settings(photo="theme_background.png")
        w = self._window()
        bd = w._photo_backdrop
        self.assertFalse(bd.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.SolidPattern)
        self.assertEqual(w.mdi.background().color().name(),
                         theme.LIGHT_TOKENS["MDI_BG"])
        (self.tmpdir / "theme_background.png").write_bytes(b"broken")
        backdrop.refresh_all()
        QApplication.processEvents()
        self.assertFalse(bd.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.SolidPattern)
        dlg = AppearanceDialog(w)
        try:
            self.assertIn("无法读取", dlg.photo_status.text())
        finally:
            dlg.deleteLater()

    def test_theme_switch_keeps_photo_and_rebuilds_base(self):
        backdrop.install_photo(self.photo)
        backdrop.save_settings(opacity=1.0, dim=0.0)
        w = self._window()
        theme.set_preference("dark", app=self.app, persist=False)
        QApplication.processEvents()
        w.grab()
        shot = w.grab().toImage()
        bd = w._photo_backdrop
        self.assertTrue(bd.active)
        self.assertEqual(w.mdi.background().style(),
                         Qt.BrushStyle.TexturePattern)
        # 全不透明 + 不压暗时照片色不随主题变
        self.assertEqual(self._mdi_pixel(w, shot).name(), "#ff00ff")
        # 半透明时按夜间 MDI 底色混合（仍保留照片，不是纯色）
        backdrop.save_settings(opacity=0.5, dim=0.0)
        backdrop.refresh_all()
        QApplication.processEvents()
        w.grab()
        shot = w.grab().toImage()
        c = self._mdi_pixel(w, shot)
        self.assertNotEqual(c.name(), "#ff00ff")
        self.assertNotEqual(c.name(), theme.DARK_TOKENS["MDI_BG"])
        theme.set_preference("light", app=self.app, persist=False)

    def test_theme_settings_merge_preserves_other_fields(self):
        theme.set_preference("dark", app=self.app, persist=True)
        backdrop.install_photo(self.photo)
        backdrop.save_settings(opacity=0.6, dim=0.25)
        section = ui_state.load_state()["theme"]
        self.assertEqual(section.get("mode"), "dark")
        self.assertEqual(section.get("photo"), "theme_background.png")
        self.assertAlmostEqual(section.get("photo_opacity"), 0.6, places=2)
        self.assertAlmostEqual(section.get("photo_dim"), 0.25, places=2)
        # 非法路径样式一律拒绝
        backdrop.save_settings(photo="../escape.png")
        self.assertEqual(backdrop.load_settings()["photo"], "")


if __name__ == "__main__":
    unittest.main()
