"""热图点击行显示伴随 1D 曲线 + 自动回放（2026-12-27）。

用户拍板：
  * 删除旧的「点击热图行切换对比面板曲线」；
  * 伴随 1D 曲线放热图右侧；
  * 默认选中第 0 行；慢 1.0s / 中 0.5s / 快 0.25s（默认中）；
  * 播到末行停止，末行再点从第 0 行重播；
  * 播放控件在热图面板标题栏下方；行顺序 origin=lower 从下往上扫。
"""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _gui_integration_support as _support  # noqa: E402
from tests._gui_integration_support import (  # noqa: E402
    _prime_1d, _wait_until, create_window)
from xrd_toolkit.gui import panel_state as gui_state  # noqa: E402
from xrd_toolkit.gui import plot_compare as gui_plot_compare  # noqa: E402


def setUpModule():
    _support.setUpModule()


def _curves(path_str, geom, npt):
    x = np.linspace(0.5, 8.5, 120)
    base = 1.0 if path_str.endswith("fake_a.tif") else (
        2.0 if path_str.endswith("fake_b.tif") else 3.0)
    y = 10.0 + base * 150.0 * np.exp(
        -0.5 * ((x - (2.0 + base * 0.7)) / 0.25) ** 2)
    return x, y


class TestHeatmapReplay(unittest.TestCase):
    FILES = ["data/fake_a.tif", "data/fake_b.tif", "data/fake_c.tif"]

    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()
        _prime_1d(self.w, self.FILES, stub=_curves)
        self.w.heat_btn.click()
        ok = _wait_until(
            lambda: any(
                k.startswith("热图")
                and getattr(d, "heat_data", None) is not None
                for k, d in self.w.plot_docks.items()), timeout_ms=10000)
        self.assertTrue(ok, "热图没算完")
        QApplication.processEvents()
        self.key = next(k for k in self.w.plot_docks
                        if k.startswith("热图"))
        self.dock = self.w.plot_docks[self.key]
        self.content = gui_state._content(self.dock)

    def tearDown(self):
        timer = getattr(
            getattr(self.content, "heat_controls", None), "_heat_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def _enter_replay(self):
        combo = self.w.params["热图模式"]
        combo.setCurrentIndex(combo.findData("replay"))
        QApplication.processEvents()
        self.assertTrue(hasattr(self.content, "axes_heat_curve"),
                        "切到回放模式后应重建出右侧伴随 1D 轴")

    def _event(self, ax, row, x=80, y=120, dx=0, dy=0):
        return (SimpleNamespace(inaxes=ax, button=1, xdata=1.0,
                                ydata=float(row), x=x, y=y),
                SimpleNamespace(inaxes=ax, button=1, xdata=1.0,
                                ydata=float(row), x=x + dx, y=y + dy))

    def test_default_is_standalone_heatmap(self):
        combo = self.w.params["热图模式"]
        self.assertEqual(combo.currentData(), "normal")
        self.assertFalse(hasattr(self.content, "axes_heat_curve"))
        self.assertEqual(len(self.content.figure.axes), 2,
                         "普通热图 = 热图轴 + 颜色条")
        self.assertFalse(self.content.heat_controls.isVisible())
        self.assertFalse(getattr(self.dock, "_heat_sel_artists", None))
        # 普通热图里点行不显示伴随曲线/不选中（保持原来的单图用法）
        ax = self.content.axes_heat
        p, r = self._event(ax, 1)
        gui_plot_compare._heat_row_press(self.w, self.key, p)
        gui_plot_compare._heat_row_release(self.w, self.key, r)
        QApplication.processEvents()
        self.assertEqual(self.dock.heat_selected, 0)
        self.assertNotIn("热图选中：第 2/3 行", self.w.log_text.toPlainText())

    def test_switch_normal_replay_and_back(self):
        self.assertEqual(len(self.content.figure.axes), 2)
        self._enter_replay()
        self.assertEqual(len(self.content.figure.axes), 3,
                         "热图轴 + 伴随 1D 轴 + 颜色条")
        self.assertTrue(self.content.heat_controls.isVisible())
        cax = self.content.axes_heat_curve
        self.assertEqual(len(cax.lines), 1)
        self.assertIn("1/3", cax.get_title())
        self.assertTrue(getattr(self.dock, "_heat_sel_artists", None))
        # 切回普通热图：恢复单张全宽、隐藏播放条、停播放、去掉高亮
        self.content.heat_controls.heat_play_btn.click()
        QApplication.processEvents()
        timer = self.content.heat_controls._heat_timer
        self.assertTrue(timer.isActive())
        combo = self.w.params["热图模式"]
        combo.setCurrentIndex(combo.findData("normal"))
        QApplication.processEvents()
        self.assertFalse(timer.isActive(), "切回普通热图应停止播放")
        self.assertFalse(self.content.heat_controls.isVisible())
        self.assertFalse(hasattr(self.content, "axes_heat_curve"))
        self.assertEqual(len(self.content.figure.axes), 2)
        self.assertFalse(getattr(self.dock, "_heat_sel_artists", None))
        # 数据仍在；再切回回放模式可继续用
        self.assertIsNotNone(self.dock.heat_data)
        self._enter_replay()
        self.assertTrue(self.content.heat_controls.isVisible())
        self.assertTrue(self.content.axes_heat_curve.lines)

    def test_defaults_companion_axis_and_controls(self):
        self._enter_replay()
        self.assertTrue(hasattr(self.content, "axes_heat_curve"))
        self.assertEqual(len(self.content.figure.axes), 3,
                         "热图轴 + 伴随 1D 轴 + 颜色条")
        self.assertEqual(self.dock.heat_selected, 0, "默认选中第 0 行")
        self.assertEqual(len(self.dock.heat_rows), 3)
        cax = self.content.axes_heat_curve
        self.assertEqual(len(cax.lines), 1)
        stem, tth, y = self.dock.heat_rows[0]
        np.testing.assert_allclose(cax.lines[0].get_ydata(), y)
        self.assertIn(stem, cax.get_title())
        self.assertIn("1/3", cax.get_title())
        controls = self.content.heat_controls
        self.assertEqual(controls.heat_counter_label.text(), "行 1/3")
        self.assertEqual(controls.heat_play_btn.text(), "▶ 播放")
        self.assertEqual(controls.heat_speed_combo.currentData(), 500)
        self.assertFalse(controls.heat_prev_btn.isEnabled())
        self.assertTrue(controls.heat_next_btn.isEnabled())
        # 选中行高亮存在
        self.assertTrue(getattr(self.dock, "_heat_sel_artists", None))
        # 两图横轴相同：等宽等高（2θ 对齐）
        self.content.canvas.draw()
        hp = self.content.axes_heat.get_position()
        cp = cax.get_position()
        self.assertAlmostEqual(hp.width, cp.width, places=5)
        self.assertAlmostEqual(hp.height, cp.height, places=5)
        self.assertAlmostEqual(hp.y0, cp.y0, places=5)
        # 横轴范围双向同步
        self.content.axes_heat.set_xlim(2.0, 4.0)
        QApplication.processEvents()
        self.assertAlmostEqual(cax.get_xlim()[0], 2.0, places=4)
        self.assertAlmostEqual(cax.get_xlim()[1], 4.0, places=4)
        cax.set_xlim(3.0, 6.0)
        QApplication.processEvents()
        self.assertAlmostEqual(self.content.axes_heat.get_xlim()[0], 3.0,
                               places=4)
        self.assertAlmostEqual(self.content.axes_heat.get_xlim()[1], 6.0,
                               places=4)

    def test_companion_axis_does_not_float_when_row_changes(self):
        """换行/播放时伴随 1D 坐标轴与热图坐标轴位置保持固定，不随刻度浮动。"""
        self._enter_replay()
        self.content.canvas.draw()
        cax = self.content.axes_heat_curve
        h_ax = self.content.axes_heat
        base_curve = tuple(cax.get_position().bounds)
        base_heat = tuple(h_ax.get_position().bounds)
        base_ylim = tuple(cax.get_ylim())
        base_xlim = tuple(cax.get_xlim())
        # 人为把一行放大 1e6 倍，强制 y 刻度位数大改（旧 tight_layout 会
        # 因边距重算导致坐标轴左右浮动；逐行 autoscale 会让 y 轴数字跳动）
        stem, tth, y = self.dock.heat_rows[1]
        self.dock.heat_rows[1] = (stem, tth, y * 1e6)
        for row in (1, 2, 0, 1):
            gui_plot_compare._heat_select_row(self.w, self.key, row)
            QApplication.processEvents()
            self.content.canvas.draw()
            cp = tuple(cax.get_position().bounds)
            hp = tuple(h_ax.get_position().bounds)
            for got, exp, label in ((cp, base_curve, "伴随 1D 轴"),
                                    (hp, base_heat, "热图轴")):
                for g, e in zip(got, exp):
                    self.assertAlmostEqual(g, e, places=6,
                                           msg=f"{label}位置不应浮动")
            self.assertEqual(tuple(cax.get_ylim()), base_ylim,
                             "回放/换行不应改变伴随 1D 的 y 轴范围（刻度不能跳）")
            self.assertEqual(tuple(cax.get_xlim()), base_xlim,
                             "回放/换行不应改变伴随 1D 的 x 轴范围")

    def test_click_row_selects_curve_and_drag_does_not(self):
        self._enter_replay()
        ax = self.content.axes_heat
        p, r = self._event(ax, 1)
        gui_plot_compare._heat_row_press(self.w, self.key, p)
        gui_plot_compare._heat_row_release(self.w, self.key, r)
        QApplication.processEvents()
        self.assertEqual(self.dock.heat_selected, 1)
        cax = self.content.axes_heat_curve
        np.testing.assert_allclose(
            cax.lines[0].get_ydata(), self.dock.heat_rows[1][2])
        self.assertIn("2/3", cax.get_title())
        self.assertEqual(
            self.content.heat_controls.heat_counter_label.text(), "行 2/3")
        self.assertIn("热图选中：第 2/3 行", self.w.log_text.toPlainText())
        # 拖动超过 5px 算平移，不改变选中行
        p2, r2 = self._event(ax, 2, x=80, y=120, dx=20, dy=20)
        gui_plot_compare._heat_row_press(self.w, self.key, p2)
        gui_plot_compare._heat_row_release(self.w, self.key, r2)
        self.assertEqual(self.dock.heat_selected, 1)
        # 点在伴随 1D 轴上不算热图行点击
        cax = self.content.axes_heat_curve
        p3, r3 = self._event(cax, 2)
        gui_plot_compare._heat_row_press(self.w, self.key, p3)
        gui_plot_compare._heat_row_release(self.w, self.key, r3)
        self.assertEqual(self.dock.heat_selected, 1)

    def test_old_compare_toggle_is_removed(self):
        self._enter_replay()
        # 有对比面板时，点击热图行只改选中行，不再动 compare_hidden
        self.w.compare_btn.click()
        self.assertTrue(_wait_until(
            lambda: any(k.startswith("对比") for k in self.w.plot_docks)))
        ax = self.content.axes_heat
        p, r = self._event(ax, 1)
        gui_plot_compare._heat_row_press(self.w, self.key, p)
        gui_plot_compare._heat_row_release(self.w, self.key, r)
        QApplication.processEvents()
        for k, d in self.w.plot_docks.items():
            if k.startswith("对比"):
                self.assertFalse(getattr(d, "compare_hidden", set()))
        self.assertNotIn("对比面板隐藏该曲线", self.w.log_text.toPlainText())

    def test_playback_speed_pause_end_and_replay(self):
        self._enter_replay()
        controls = self.content.heat_controls
        timer = controls._heat_timer
        # 中速 0.5s
        controls.heat_play_btn.click()
        QApplication.processEvents()
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.interval(), 500)
        self.assertEqual(controls.heat_play_btn.text(), "⏸ 暂停")
        # 中 -> 快 间隔 250
        controls.heat_speed_combo.setCurrentIndex(2)
        QApplication.processEvents()
        self.assertEqual(timer.interval(), 250)
        # 暂停
        controls.heat_play_btn.click()
        QApplication.processEvents()
        self.assertFalse(timer.isActive())
        self.assertEqual(controls.heat_play_btn.text(), "▶ 播放")
        # 手动下一行/上一行
        controls.heat_next_btn.click()
        QApplication.processEvents()
        self.assertEqual(self.dock.heat_selected, 1)
        controls.heat_prev_btn.click()
        QApplication.processEvents()
        self.assertEqual(self.dock.heat_selected, 0)
        # 从 0 开始手动 tick 到末行：第 1 次到 1，第 2 次到 2 并自动停
        controls.heat_play_btn.click()
        QApplication.processEvents()
        self.assertTrue(timer.isActive())
        gui_plot_compare._heat_play_tick(self.w, self.key)
        self.assertEqual(self.dock.heat_selected, 1)
        self.assertTrue(timer.isActive())
        gui_plot_compare._heat_play_tick(self.w, self.key)
        self.assertEqual(self.dock.heat_selected, 2)
        self.assertFalse(timer.isActive(), "播到末行应自动停止")
        self.assertEqual(controls.heat_play_btn.text(), "▶ 播放")
        # 末行再点播放 → 立刻回到第 0 行并开始
        controls.heat_play_btn.click()
        QApplication.processEvents()
        self.assertEqual(self.dock.heat_selected, 0, "末行再点从第 0 行重播")
        self.assertTrue(timer.isActive())
        timer.stop()

    def test_redraw_keeps_selection_and_rebuild_resets(self):
        self._enter_replay()
        controls = self.content.heat_controls
        gui_plot_compare._heat_select_row(self.w, self.key, 1)
        QApplication.processEvents()
        # 改色图重画：选中行、伴随曲线、高亮保留
        combo = self.w.params["热图色图"]
        combo.setCurrentIndex(combo.findData("viridis"))
        QApplication.processEvents()
        self.assertEqual(self.dock.heat_selected, 1)
        cax = self.content.axes_heat_curve
        np.testing.assert_allclose(
            cax.lines[0].get_ydata(), self.dock.heat_rows[1][2])
        self.assertTrue(getattr(self.dock, "_heat_sel_artists", None))
        # 播放中重新出热图：停止播放并重置到第 0 行
        controls.heat_play_btn.click()
        QApplication.processEvents()
        self.w.heat_btn.click()
        QApplication.processEvents()
        self.assertFalse(controls._heat_timer.isActive())
        self.assertEqual(self.dock.heat_selected, 0)
        self.assertEqual(controls.heat_counter_label.text(), "行 1/3")



class TestHeatmapPendingReplayMode(unittest.TestCase):
    """出热图前先在参数坞选回放模式 → 第一张热图直接按回放布局画出。"""

    FILES = ["data/fake_a.tif", "data/fake_b.tif", "data/fake_c.tif"]

    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()
        _prime_1d(self.w, self.FILES, stub=_curves)
        combo = self.w.params["热图模式"]
        combo.setCurrentIndex(combo.findData("replay"))
        QApplication.processEvents()
        self.w.heat_btn.click()
        ok = _wait_until(
            lambda: any(
                k.startswith("热图")
                and getattr(d, "heat_data", None) is not None
                for k, d in self.w.plot_docks.items()), timeout_ms=10000)
        self.assertTrue(ok, "热图没算完")
        QApplication.processEvents()
        self.key = next(k for k in self.w.plot_docks
                        if k.startswith("热图"))
        self.dock = self.w.plot_docks[self.key]
        self.content = gui_state._content(self.dock)

    def tearDown(self):
        timer = getattr(
            getattr(self.content, "heat_controls", None), "_heat_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def test_first_heatmap_uses_selected_replay_mode(self):
        self.assertEqual(self.w.params["热图模式"].currentData(), "replay")
        self.assertTrue(hasattr(self.content, "axes_heat_curve"))
        self.assertEqual(len(self.content.figure.axes), 3)
        self.assertTrue(self.content.heat_controls.isVisible())
        cax = self.content.axes_heat_curve
        self.assertEqual(len(cax.lines), 1)
        self.assertIn("1/3", cax.get_title())
        self.content.canvas.draw()
        hp = self.content.axes_heat.get_position()
        cp = cax.get_position()
        self.assertAlmostEqual(hp.width, cp.width, places=5)
        self.assertAlmostEqual(hp.height, cp.height, places=5)

if __name__ == "__main__":
    unittest.main()
