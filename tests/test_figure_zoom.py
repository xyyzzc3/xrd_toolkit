"""统一图表放大镜/复原控制器与图标测试（2026-12-23）。"""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import numpy as np  # noqa: E402
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # noqa: E402
from matplotlib.backend_bases import MouseEvent  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from xrd_toolkit.gui import theme  # noqa: E402
from xrd_toolkit.gui.figure_zoom import (  # noqa: E402
    FigureZoomController, make_icon_nav_button, make_reset_button,
    make_zoom_button)
from xrd_toolkit.gui.plot import interaction as plot_interaction  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _canvas(two_axes=False):
    fig = Figure(figsize=(4, 3), dpi=100)
    if two_axes:
        ax = fig.add_subplot(211)
        ax2 = fig.add_subplot(212, sharex=ax)
        ax.plot([0, 10], [0, 100])
        ax2.plot([0, 10], [5, 50])
        ax2.set_ylim(0, 60)
    else:
        ax = fig.add_subplot(111)
        ax.plot([1, 2, 3, 4], [10, 100, 50, 20])
        ax2 = None
    canvas = FigureCanvasQTAgg(fig)
    canvas.resize(400, 300)
    canvas.draw()
    return fig, canvas, ax, ax2


def _fire(canvas, name, x, y, **kw):
    canvas.callbacks.process(name, MouseEvent(name, canvas, x, y, **kw))


class TestUnifiedNavIcons(unittest.TestCase):
    def test_icons_and_buttons_are_available(self):
        for kind in ("zoom", "reset", "draw"):
            icon = theme.nav_icon(kind)
            self.assertFalse(icon.isNull())
            self.assertTrue(icon.pixmap(16, 16).width() > 0)
        z = make_zoom_button()
        h = make_reset_button()
        self.assertTrue(z.isCheckable())
        self.assertFalse(z.icon().isNull())
        self.assertFalse(h.icon().isNull())
        self.assertEqual(h.text(), "复原")
        # 所有按钮（带文字/悬浮图标）图标尺寸统一为同一个小尺寸
        self.assertEqual(theme.NAV_ICON_PX, 14)
        for btn in (z, h, make_icon_nav_button("zoom"),
                    make_icon_nav_button("reset"),
                    make_icon_nav_button("draw")):
            self.assertEqual((btn.iconSize().width(),
                              btn.iconSize().height()), (14, 14))
        d = make_icon_nav_button("draw")
        self.assertFalse(d.isCheckable())
        self.assertIn("画图工作台", d.toolTip())

    def test_nav_overlay_optional_draw_button_uses_same_icon(self):
        from PySide6.QtWidgets import QWidget
        from xrd_toolkit.gui.figure_zoom import CanvasNavOverlay
        canvas = QWidget()
        canvas.resize(300, 200)
        called = []
        overlay = CanvasNavOverlay(canvas, on_draw=lambda: called.append(1))
        self.assertIsNotNone(overlay.draw_btn)
        self.assertEqual(overlay.draw_btn.objectName(), "canvas_draw_btn")
        self.assertFalse(overlay.draw_btn.icon().isNull())
        self.assertEqual((overlay.draw_btn.iconSize().width(),
                          overlay.draw_btn.iconSize().height()), (14, 14))
        overlay.draw_btn.click()
        self.assertEqual(called, [1])
        overlay2 = CanvasNavOverlay(canvas)
        self.assertIsNone(overlay2.draw_btn)

    def test_unknown_icon_raises(self):
        with self.assertRaises(ValueError):
            theme.nav_icon("nope")


class TestFigureZoomController(unittest.TestCase):
    def setUp(self):
        self.fig, self.canvas, self.ax, _ = _canvas()
        self.ctrl = FigureZoomController(self.canvas, pan_when_off=True)
        self.ctrl.after_redraw()
        self.home = (tuple(self.ax.get_xlim()), tuple(self.ax.get_ylim()))

    def test_wheel_zoom_only_when_enabled_and_keeps_pivot(self):
        x = 2.5
        y = 60.0
        px, py = self.ax.transData.transform((x, y))
        ev = MouseEvent("scroll_event", self.canvas, px, py,
                        step=1, button="up")
        _fire(self.canvas, "scroll_event", px, py, step=1, button="up")
        self.assertEqual((tuple(self.ax.get_xlim()), tuple(self.ax.get_ylim())),
                         self.home, "熄灭时滚轮不应缩放")
        self.ctrl.set_enabled(True)
        self.canvas.callbacks.process("scroll_event", ev)
        xlo, xhi = self.ax.get_xlim()
        ylo, yhi = self.ax.get_ylim()
        self.assertLess(xhi - xlo, self.home[0][1] - self.home[0][0])
        self.assertLess(yhi - ylo, self.home[1][1] - self.home[1][0])
        # 光标点钉在原位置：它在窗口里的相对位置不变
        x0, x1 = self.home[0]
        y0, y1 = self.home[1]
        self.assertAlmostEqual((x - xlo) / (xhi - xlo), (x - x0) / (x1 - x0),
                               places=6)
        self.assertAlmostEqual((y - ylo) / (yhi - ylo), (y - y0) / (y1 - y0),
                               places=6)

    def test_box_zoom_and_reset(self):
        self.ctrl.set_enabled(True)
        p0 = self.ax.transData.transform((2.0, 40.0))
        p1 = self.ax.transData.transform((3.0, 80.0))
        _fire(self.canvas, "button_press_event", p0[0], p0[1], button=1)
        _fire(self.canvas, "motion_notify_event", p1[0], p1[1])
        _fire(self.canvas, "button_release_event", p1[0], p1[1], button=1)
        xlo, xhi = self.ax.get_xlim()
        ylo, yhi = self.ax.get_ylim()
        self.assertAlmostEqual(xlo, 2.0, delta=0.1)
        self.assertAlmostEqual(xhi, 3.0, delta=0.1)
        self.assertAlmostEqual(ylo, 40.0, delta=1.0)
        self.assertAlmostEqual(yhi, 80.0, delta=1.0)
        self.assertTrue(self.ctrl.reset_view())
        self.assertEqual((tuple(self.ax.get_xlim()), tuple(self.ax.get_ylim())),
                         self.home)

    def test_tiny_drag_is_not_zoom(self):
        self.ctrl.set_enabled(True)
        p0 = self.ax.transData.transform((2.0, 40.0))
        _fire(self.canvas, "button_press_event", p0[0], p0[1], button=1)
        _fire(self.canvas, "button_release_event", p0[0] + 2, p0[1] + 1,
              button=1)
        self.assertEqual((tuple(self.ax.get_xlim()), tuple(self.ax.get_ylim())),
                         self.home)

    def test_redraw_persistence_and_clear_view(self):
        self.ctrl.set_enabled(1)
        p0 = self.ax.transData.transform((2.0, 40.0))
        p1 = self.ax.transData.transform((3.0, 80.0))
        _fire(self.canvas, "button_press_event", p0[0], p0[1], button=1)
        _fire(self.canvas, "button_release_event", p1[0], p1[1], button=1)
        zoomed = (tuple(self.ax.get_xlim()), tuple(self.ax.get_ylim()))
        # 模拟工作台重画：fig.clear + 重建同布局的轴
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        ax.plot([1, 2, 3, 4], [10, 100, 50, 20])
        self.ctrl.after_redraw()
        self.assertEqual((tuple(ax.get_xlim()), tuple(ax.get_ylim())), zoomed)
        self.ctrl.clear_view()
        self.assertFalse(self.ctrl.reset_view(), "clear_view 后尚未重画，无家可复")
        # clear 后下一次重画不再回放手势视野
        self.fig.clear()
        ax2 = self.fig.add_subplot(111)
        ax2.plot([1, 2, 3, 4], [10, 100, 50, 20])
        self.ctrl.after_redraw()
        self.assertNotEqual(tuple(ax2.get_xlim()), zoomed[0])

    def test_shared_x_axes_sync_and_y_only_active(self):
        fig, canvas, ax, ax2 = _canvas(two_axes=True)
        ctrl = FigureZoomController(canvas, pan_when_off=True)
        ctrl.after_redraw()
        y2_home = tuple(ax2.get_ylim())
        ctrl.set_enabled(True)
        p0 = ax.transData.transform((2.0, 40.0))
        p1 = ax.transData.transform((4.0, 80.0))
        _fire(canvas, "button_press_event", p0[0], p0[1], button=1)
        _fire(canvas, "button_release_event", p1[0], p1[1], button=1)
        self.assertEqual(tuple(ax.get_xlim()), tuple(ax2.get_xlim()),
                         "共享 x 的子图应同步 x")
        self.assertNotEqual(tuple(ax.get_ylim()), tuple(ax2.get_ylim()))
        self.assertEqual(tuple(ax2.get_ylim()), y2_home, "y 只动当前子图")

    def test_pan_with_middle_button_and_reset(self):
        x_before = tuple(self.ax.get_xlim())
        y_before = tuple(self.ax.get_ylim())
        p0 = self.ax.transData.transform((3.0, 50.0))
        p1 = (p0[0] + 40.0, p0[1] + 20.0)
        _fire(self.canvas, "button_press_event", p0[0], p0[1], button=2)
        _fire(self.canvas, "motion_notify_event", p1[0], p1[1])
        _fire(self.canvas, "button_release_event", p1[0], p1[1], button=2)
        self.assertNotEqual(tuple(self.ax.get_xlim()), x_before)
        self.assertNotEqual(tuple(self.ax.get_ylim()), y_before)
        self.ctrl.reset_view()
        self.assertEqual((tuple(self.ax.get_xlim()), tuple(self.ax.get_ylim())),
                         self.home)

    def test_log_y_wheel_never_freezes(self):
        self.ax.set_yscale("log")
        self.ax.set_ylim(1, 1000)
        self.ctrl.after_redraw()
        self.ctrl.set_enabled(True)
        px, py = self.ax.transData.transform((2.0, 50.0))
        for _ in range(6):
            _fire(self.canvas, "scroll_event", px, py,
                  step=1, button="up")
            ylo, yhi = self.ax.get_ylim()
            self.assertGreater(ylo, 0.0)
            self.assertLess(ylo, yhi)


class TestNormalPanelPanGesture(unittest.TestCase):
    def test_middle_button_pan_works_even_with_magnifier_on(self):
        fig, canvas, ax, _ = _canvas()
        dock = SimpleNamespace()
        # 模拟放大镜点亮的面板：中键优先走平移，不抢成框选
        dock_content = SimpleNamespace(toolbar=SimpleNamespace(
            _actions={"zoom": SimpleNamespace(isChecked=lambda: True)}))
        key = "1D|fake"
        win = SimpleNamespace(plot_docks={key: dock})
        orig_content = plot_interaction._content
        plot_interaction._content = lambda d: dock_content
        try:
            before = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
            px, py = ax.transData.transform((2.0, 50.0))
            plot_interaction._pan_press(win, key, SimpleNamespace(
                inaxes=ax, button=2, x=px, y=py))
            plot_interaction._pan_motion(win, key, SimpleNamespace(
                inaxes=ax, button=None, x=px + 30.0, y=py + 10.0))
            plot_interaction._pan_release(win, key, SimpleNamespace(
                inaxes=ax, button=2, x=px + 30.0, y=py + 10.0))
            self.assertNotEqual(tuple(ax.get_xlim()), before[0])
            self.assertIsNone(getattr(dock, "_box_start", None),
                              "中键平移不应起框选")
        finally:
            plot_interaction._content = orig_content


if __name__ == "__main__":
    unittest.main()
