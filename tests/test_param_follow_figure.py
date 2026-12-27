"""参数栏「跟随当前图」（2026-12-27 方案 A）。

点中 / 打开图面板时，参数坞自动翻到该图类型对应的页：
  1D → 1D 页；2D / 剖面 / 瀑布 → 原图 页；对比 / 热图 → 对比 页。
顶部入口仍可临时手动切页；聚焦行的「跟随当前图」取消勾选可固定当前页。
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _gui_integration_support as _support  # noqa: E402
from tests._gui_integration_support import (  # noqa: E402
    _open_view, _prime_1d, _wait_until, create_window)
from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.gui import panel_state as gui_state  # noqa: E402
from xrd_toolkit.gui.plot import workers as gui_plot_workers  # noqa: E402


def setUpModule():
    _support.setUpModule()


def _curves(path_str, geom, npt):
    x = np.linspace(0.5, 8.5, 120)
    base = 1.0 if path_str.endswith("fake_a.tif") else 2.0
    y = 10.0 + base * 150.0 * np.exp(
        -0.5 * ((x - (2.0 + base * 0.7)) / 0.25) ** 2)
    return x, y


class TestParamPageFollow(unittest.TestCase):
    FILES = ["data/fake_a.tif", "data/fake_b.tif"]

    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.resize(1400, 880)
        self.w.show()
        QApplication.processEvents()
        _prime_1d(self.w, self.FILES, stub=_curves)
        self.assertTrue(_wait_until(
            lambda: all(f"1D|{p}" in self.w.plot_docks
                        for p in self.FILES), timeout_ms=10000))
        QApplication.processEvents()

    def tearDown(self):
        self.w.hide()
        with mock.patch.object(gui_app, "_confirm_close",
                               return_value="discard"):
            self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def _open_compare_and_heat(self):
        self.w.compare_btn.click()
        self.w.heat_btn.click()
        ok = _wait_until(
            lambda: any(k.startswith("对比") for k in self.w.plot_docks)
            and any(k.startswith("热图")
                    and getattr(d, "heat_data", None) is not None
                    for k, d in self.w.plot_docks.items()), timeout_ms=10000)
        self.assertTrue(ok)
        QApplication.processEvents()

    def test_focus_follows_view_type_and_syncs_highlight(self):
        w = self.w
        self.assertEqual(gui_app._VIEW_PARAM_PAGE, {
            "1D": "1D", "2D": "原图", "剖面": "原图", "瀑布": "原图",
            "对比": "对比", "热图": "对比"})
        # 刚出完 1D：参数页已悄悄跟到 1D（参数坞默认收起，不抢高亮）
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])
        self._open_compare_and_heat()
        # 热图是最后焦点 → 对比页（热图参数与对比同页）
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["对比"])
        # 参数坞露出来后点 1D 面板 → 自动翻到 1D 页 + 入口高亮
        w.entrance_buttons["对比"].click()
        QApplication.processEvents()
        self.assertTrue(w.param_dock.isVisible())
        key_1d = f"1D|{self.FILES[0]}"
        gui_state._set_focus(
            w, key_1d, w.plot_docks[key_1d].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])
        self.assertTrue(w.entrance_buttons["1D"].isChecked())
        self.assertEqual(w.entrance_buttons["1D"].text(), "退出 1D")
        for name, btn in w.entrance_buttons.items():
            if name != "1D":
                self.assertFalse(btn.isChecked(), name)
        # 点热图 → 自动回对比页
        gui_state._set_focus(w, "热图", w.plot_docks["热图"].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["对比"])
        self.assertTrue(w.entrance_buttons["对比"].isChecked())
        # 2D → 原图页
        with mock.patch.object(gui_plot_workers, "load_diffraction_image",
                               return_value=np.ones((64, 64)) * 5.0):
            _open_view(w, "2D")
            self.assertTrue(_wait_until(
                lambda: any(k.startswith("2D")
                            and getattr(d, "last_image", None) is not None
                            for k, d in w.plot_docks.items()),
                timeout_ms=10000))
        QApplication.processEvents()
        key_2d = next(k for k in w.plot_docks if k.startswith("2D"))
        gui_state._set_focus(
            w, key_2d, w.plot_docks[key_2d].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["原图"])
        self.assertTrue(w.entrance_buttons["原图"].isChecked())

    def test_same_panel_click_switches_back_to_its_page(self):
        w = self.w
        key = f"1D|{self.FILES[0]}"
        gui_state._set_focus(w, key, w.plot_docks[key].windowTitle())
        w.entrance_buttons["对比"].click()     # 手动切到对比页
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["对比"])
        self.assertTrue(w.entrance_buttons["对比"].isChecked())
        # 再点同一张 1D 面板（_set_focus 同键早退）也要跟随回 1D 页
        canvas = gui_state._content(w.plot_docks[key]).canvas
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(80, 80))
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])
        self.assertTrue(w.entrance_buttons["1D"].isChecked())
        self.assertEqual(w.entrance_buttons["1D"].text(), "退出 1D")

    def test_show_param_toggle_aligns_page_to_focus(self):
        """参数坞收起时焦点已悄悄跟随；点 [参数] 展开后页与入口高亮对齐。"""
        w = self.w
        self._open_compare_and_heat()
        key_1d = f"1D|{self.FILES[0]}"
        gui_state._set_focus(
            w, key_1d, w.plot_docks[key_1d].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])
        self.assertFalse(w.param_dock.isVisible())
        w.panel_toggles["参数"].click()       # 手动展开参数坞
        QApplication.processEvents()
        self.assertTrue(w.param_dock.isVisible())
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])
        self.assertTrue(w.entrance_buttons["1D"].isChecked())
        # 焦点换到热图，再收起/展开：跟到对比页
        gui_state._set_focus(w, "热图", w.plot_docks["热图"].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["对比"])
        self.assertTrue(w.entrance_buttons["对比"].isChecked())

    def test_follow_toggle_pins_and_resumes(self):
        w = self.w
        key_a = f"1D|{self.FILES[0]}"
        key_b = f"1D|{self.FILES[1]}"
        w.entrance_buttons["1D"].click()
        QApplication.processEvents()
        w.entrance_buttons["对比"].click()     # 手动切到对比页
        QApplication.processEvents()
        self.assertTrue(w.follow_figure_chk.isChecked())
        # 取消跟随：点图不自动跳页
        w.follow_figure_chk.setChecked(False)
        QApplication.processEvents()
        gui_state._set_focus(
            w, key_a, w.plot_docks[key_a].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["对比"])
        self.assertTrue(w.entrance_buttons["对比"].isChecked())
        # 勾回跟随：立刻对齐当前焦点图（1D 页）
        w.follow_figure_chk.setChecked(True)
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])
        self.assertTrue(w.entrance_buttons["1D"].isChecked())
        # 再点另一张 1D：保持跟随
        gui_state._set_focus(
            w, key_b, w.plot_docks[key_b].windowTitle())
        QApplication.processEvents()
        self.assertEqual(w.param_stack.currentIndex(),
                         w.PARAM_PAGES["1D"])


if __name__ == "__main__":
    unittest.main()
