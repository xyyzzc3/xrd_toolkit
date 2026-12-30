"""其余工作台（精修/物相/序列批处理）也用中央堆叠页：进出不动底层 MDI。"""
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication, QMdiSubWindow  # noqa: E402

from tests import _gui_integration_support as _support  # noqa: E402
from tests._gui_integration_support import (  # noqa: E402
    _prime_1d, _wait_until, create_window)
from xrd_toolkit.gui import panel_state as gui_state  # noqa: E402
from xrd_toolkit.gui import theme  # noqa: E402


def setUpModule():
    _support.setUpModule()


def _curves(path_str, geom, npt):
    x = np.linspace(0.5, 8.5, 200)
    base = 1.0 if path_str.endswith("fake_a.tif") else 2.0
    y = 10.0 + base * 150.0 * np.exp(-0.5 * ((x - 3.0) / 0.25) ** 2)
    return x, y


class TestWorkbenchStackedPages(unittest.TestCase):
    FILES = ["data/fake_a.tif", "data/fake_b.tif"]

    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.resize(1000, 760)
        self.w.show()
        QApplication.processEvents()
        _prime_1d(self.w, self.FILES, stub=_curves)
        self.assertTrue(_wait_until(
            lambda: all(f"1D|{p}" in self.w.plot_docks
                        for p in self.FILES), timeout_ms=10000))
        self.subs = [d for d in self.w.plot_docks.values()
                     if isinstance(d, QMdiSubWindow)]
        self.subs[0].showMaximized()
        for _ in range(10):
            QApplication.processEvents()
            time.sleep(0.01)

    def tearDown(self):
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def _snap(self):
        out = {"win": (self.w.width(), self.w.height()),
               "mdi": (self.w.mdi.width(), self.w.mdi.height()),
               "panels": []}
        for d in self.subs:
            c = gui_state._content(d)
            cv = c.canvas
            out["panels"].append((
                d.geometry().getRect(), d.isMaximized(),
                (cv.width(), cv.height()),
                tuple(round(float(v), 3)
                      for v in c.figure.get_size_inches()),
                tuple(round(float(v), 4)
                      for v in c.axes_1d.get_position().bounds)))
        return out

    def test_enter_exit_switches_page_without_touching_panels(self):
        before = self._snap()
        for name, attr in (("精修", "refine_btn"),
                           ("物相", "phase_btn"),
                           ("序列批处理", "insitu_btn")):
            btn = getattr(self.w, attr)
            btn.click()
            QApplication.processEvents()
            page = getattr(self.w, {
                "refine_btn": "refine_dock",
                "phase_btn": "phase_dock",
                "insitu_btn": "insitu_dock"}[attr])
            self.assertIs(self.w.center_stack.currentWidget(), page, name)
            # 堆叠页激活 → 分析页隐藏，底层 MDI 几何/画布不要变
            self.assertTrue(self.w._center_workspace_page.isHidden(), name)
            after_enter = self._snap()
            self.assertEqual(after_enter, before, f"进入{name}改了底层面板")
            self.assertTrue(page.isMaximized())
            self.assertGreater(page._title_label.width(), 0,
                               f"{name}页标题栏应有标题文字")
            # 放大镜悬浮条上应有统一铅笔图标的「跳转画图」
            editor = getattr(self.w, {
                "refine_btn": "refine_editor",
                "phase_btn": "phase_editor",
                "insitu_btn": "insitu_editor"}[attr])
            draw_btn = getattr(editor, "draw_btn", None)
            if draw_btn is None:
                draw_btn = (getattr(editor, "draw_btns", None) or [None])[0]
            self.assertIsNotNone(draw_btn, f"{name}缺少悬浮条画图按钮")
            self.assertEqual(draw_btn.icon().cacheKey(),
                             theme.nav_icon("draw").cacheKey())
            panels = [gui_state._content(d).canvas for d in self.subs]
            mocks = [mock.patch.object(c, "draw") for c in panels]
            started = [m.start() for m in mocks]
            try:
                btn.click()
            finally:
                for m in mocks:
                    m.stop()
            self.assertFalse(any(m.called for m in started),
                             f"退出{name}不该同步重画底层图")
            QApplication.processEvents()
            self.assertEqual(self.w.center_stack.currentIndex(), 0)
            self.assertFalse(self.w._center_workspace_page.isHidden(), name)
            self.assertEqual(self._snap(), before, f"退出{name}后图变形")

    def test_draw_entry_icons_are_unified_pencil(self):
        def sig(icon):
            img = icon.pixmap(16, 16).toImage()
            return (img.width(), img.height(), bytes(img.constBits()))
        exp = sig(theme.nav_icon("draw"))
        self.assertTrue(self.w.draw_btn.icon().isNull(),
                        "顶部工具栏 [画图] 不带小铅笔图标")
        dock = self.subs[0]
        tb = dock.widget().toolbar
        self.assertEqual(sig(tb._actions["plot_workbench"].icon()), exp,
                         "图面板标题栏 [画图] 应使用统一小铅笔")
        self.w.refine_btn.click()
        QApplication.processEvents()
        ed = self.w.refine_editor
        self.assertEqual(sig(ed.appearance_btn.icon()), exp)
        self.assertEqual(sig(ed.draw_btn.icon()), exp)
        self.w.refine_btn.click()
        QApplication.processEvents()

    def test_workbench_card_corners_are_square_without_dark_triangles(self):
        """工作台纸面卡片用直角 + 单层细边，不再出现圆角黑三角/白边。"""
        self.w.refine_btn.click()
        QApplication.processEvents()
        dock = self.w.refine_dock
        self.assertIn("border-radius: 0", dock._card.styleSheet())
        self.assertEqual(tuple(dock._card._card_rim._radii),
                         (0.0, 0.0, 0.0, 0.0))
        for dock_attr in ("file_dock", "param_dock", "log_dock"):
            bar = getattr(self.w, dock_attr).titleBarWidget()
            self.assertEqual(tuple(bar._radii), (0.0, 0.0, 0.0, 0.0))

    def test_close_button_on_page_exits_mode(self):
        btn = self.w.refine_btn
        btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._refine_active)
        self.w.refine_dock._close_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._refine_active)
        self.assertEqual(self.w.center_stack.currentIndex(), 0)
        self.assertFalse(self.w.refine_dock.isVisible())


if __name__ == "__main__":
    unittest.main()
