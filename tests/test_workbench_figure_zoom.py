"""工作台统一放大镜/复原接入测试（物相 / 精修 / 序列批处理）。"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from matplotlib.backend_bases import MouseEvent  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from tests import _gui_integration_support as _support  # noqa: E402
from tests._gui_integration_support import create_window  # noqa: E402


def setUpModule():
    _support.setUpModule()


class TestWorkbenchFigureZoom(unittest.TestCase):
    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()

    def tearDown(self):
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def test_phase_workbench_zoom_and_reset(self):
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        # 控件放在已有几何行里，画布仍直接占满上方 splitter（不另起一行压扁图）
        right = editor.main_split.widget(0)
        self.assertIs(right.widget(0), editor.canvas)
        self.assertIs(editor._nav.parentWidget(), editor.canvas)
        self.assertIs(editor.canvas._nav_overlay, editor._nav)
        self.assertIsInstance(editor.zoom_btn, QToolButton)
        self.assertEqual(editor.zoom_btn.iconSize().width(), 14)
        self.assertEqual(editor.home_btn.iconSize().height(), 14)
        self.assertIsNotNone(editor.home_btn)
        self.assertFalse(editor.zoom_btn.icon().isNull())
        self.assertFalse(editor.home_btn.icon().isNull())
        # 画一条简单曲线走真实 _draw 路径
        tth = np.linspace(10.0, 80.0, 600)
        y = 100.0 + 500.0 * np.exp(-0.5 * ((tth - 40.0) / 2.0) ** 2)
        editor._zoom.clear_view()
        editor.curve = (tth, y)
        editor._draw(editor.curve, [])
        editor.canvas.draw()
        ax = editor.fig.axes[0]
        home = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
        editor.zoom_btn.click()
        self.assertTrue(editor._zoom.enabled)
        px, py = ax.transData.transform((40.0, 600.0))
        editor.canvas.callbacks.process("scroll_event", MouseEvent(
            "scroll_event", editor.canvas, px, py, step=1, button="up"))
        zoomed = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
        self.assertNotEqual(zoomed, home)
        # 重画保留手势视野
        editor._draw(editor.curve, [])
        ax = editor.fig.axes[0]
        self.assertAlmostEqual(ax.get_xlim()[0], zoomed[0][0], places=5)
        self.assertAlmostEqual(ax.get_xlim()[1], zoomed[0][1], places=5)
        editor.home_btn.click()
        ax = editor.fig.axes[0]
        self.assertAlmostEqual(ax.get_xlim()[0], home[0][0], places=5)
        self.assertAlmostEqual(ax.get_xlim()[1], home[0][1], places=5)

    def test_refine_workbench_zoom_controls(self):
        self.w.refine_btn.click()
        QApplication.processEvents()
        editor = self.w.refine_editor
        self.assertIsNotNone(editor.zoom_btn)
        self.assertIsNotNone(editor.home_btn)
        self.assertIn("局部放大窗", editor.zoom_combo.itemText(0))
        editor.zoom_btn.click()
        self.assertTrue(editor._zoom.enabled)
        editor.zoom_btn.click()
        self.assertFalse(editor._zoom.enabled)
        editor.home_btn.click()          # 没画图时也不应报错

    def test_insitu_shared_controls_per_tab_state(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        self.assertEqual(len(editor._zooms), 5)
        self.assertEqual(len(editor._navs), 5)
        # 缩放悬浮条仍贴在每张图画布右上角；标签栏角落只放「侧栏」
        # 开关（2026-12-31），不是缩放控件。
        self.assertIs(editor.view_tabs.cornerWidget(
            Qt.Corner.TopRightCorner), editor.side_toggle)
        self.assertIs(editor._navs[0].parentWidget(), editor.canvas)
        self.assertIs(editor.canvas._nav_overlay, editor._navs[0])
        self.assertIsInstance(editor.zoom_btns[0], QToolButton)
        self.assertEqual(editor.zoom_btns[0].iconSize().width(), 14)
        self.assertEqual(editor.home_btns[0].iconSize().width(), 14)
        self.assertEqual(editor.zoom_btns[0].objectName(),
                         "insitu_zoom_btn_0")
        editor.zoom_btns[0].click()
        self.assertTrue(editor._zooms[0].enabled)
        editor.view_tabs.setCurrentIndex(1)
        QApplication.processEvents()
        self.assertFalse(editor.zoom_btns[1].isChecked(),
                         "第二个标签页自己的按钮应保持熄灭")
        editor.zoom_btns[1].click()
        self.assertTrue(editor._zooms[1].enabled)
        editor.view_tabs.setCurrentIndex(0)
        QApplication.processEvents()
        self.assertTrue(editor.zoom_btns[0].isChecked(),
                        "切回已点亮的标签页，该页按钮应仍亮起")
        editor.home_btns[0].click()


if __name__ == "__main__":
    unittest.main()
