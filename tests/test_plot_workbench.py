"""画图工作台（2026-12-27 第一阶段）。

用户拍板：
  * 图面板的「外观…」入口统一成跳转到画图工作台；
  * 导出入口保留，导出弹窗里加「去画图继续编辑」；
  * 工作台里选图、改外观（即时生效）、恢复默认、导出；
  * 非破坏性编辑，退出后图保持修改后的样子。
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
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QDialog, QPushButton)

from tests import _gui_integration_support as _support  # noqa: E402
from tests._gui_integration_support import (  # noqa: E402
    _prime_1d, _wait_until, create_window)
from xrd_toolkit.gui import panel_state as gui_state  # noqa: E402
from xrd_toolkit.gui import plot_compare as gui_plot_compare  # noqa: E402
from xrd_toolkit.gui import plot_export  # noqa: E402


def setUpModule():
    _support.setUpModule()


def _curves(path_str, geom, npt):
    x = np.linspace(0.5, 8.5, 240)
    base = 1.0 if path_str.endswith("fake_a.tif") else (
        2.0 if path_str.endswith("fake_b.tif") else 3.0)
    y = 10.0 + base * 150.0 * np.exp(
        -0.5 * ((x - (2.0 + base * 0.7)) / 0.25) ** 2)
    return x, y


class TestPlotWorkbench(unittest.TestCase):
    FILES = ["data/fake_a.tif", "data/fake_b.tif", "data/fake_c.tif"]

    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.resize(1400, 880)
        self.w.show()
        QApplication.processEvents()
        _prime_1d(self.w, self.FILES, stub=_curves)
        self.w.compare_btn.click()
        self.w.heat_btn.click()
        ok = _wait_until(
            lambda: any(k.startswith("对比") for k in self.w.plot_docks)
            and any(k.startswith("热图")
                    and getattr(d, "heat_data", None) is not None
                    for k, d in self.w.plot_docks.items()), timeout_ms=10000)
        self.assertTrue(ok, "对比/热图没算完")
        QApplication.processEvents()
        self.editor = None

    def tearDown(self):
        if self.editor is not None:
            for attr in ("_apply_timer", "_preview_timer"):
                timer = getattr(self.editor, attr, None)
                if timer is not None and timer.isActive():
                    timer.stop()
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def _open_editor(self, select_key=None):
        self.w.open_draw_workbench(select_key)
        QApplication.processEvents()
        self.editor = self.w.draw_editor
        self.assertTrue(self.w._draw_active)
        self.assertTrue(self.w.draw_btn.isChecked())
        return self.editor

    def _select(self, key):
        if self.editor is None:
            self._open_editor(key)
            return
        self.editor.refresh_documents(select_key=key)
        QApplication.processEvents()

    def test_toolbar_and_panel_entries_open_workbench(self):
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        content = gui_state._content(self.w.plot_docks[key])
        self.assertNotIn("edit_parameters", content.toolbar._actions)
        self.assertIn("plot_workbench", content.toolbar._actions)
        self.assertIn("save_figure", content.toolbar._actions)
        # 图面板按钮 → 工作台并选中这张图
        content.toolbar._actions["plot_workbench"].trigger()
        QApplication.processEvents()
        ed = self.w.draw_editor
        self.editor = ed
        self.assertTrue(self.w._draw_active)
        self.assertEqual(ed._current_key, key)
        self.assertEqual(len(ed._doc_items), len(self.w.plot_docks))
        groups = [ed.list.topLevelItem(i).text(0)
                  for i in range(ed.list.topLevelItemCount())]
        self.assertTrue(any("生成图" in g for g in groups),
                        "列表应有「生成图」分组标题")
        self.assertTrue(any(k.startswith("对比") for k, _ in ed._docs))
        # 返回分析 → 退出、按钮复位、原图仍在
        ed.return_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._draw_active)
        self.assertFalse(self.w.draw_btn.isChecked())
        self.assertEqual(self.w.draw_btn.text(), "画图")
        self.assertIn(key, self.w.plot_docks)
        # 顶部 [画图] 入口也能进
        self.w.draw_btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._draw_active)
        self.assertIn(key, self.w.plot_docks)

    def test_heatmap_replay_companion_1d_is_editable_in_workbench(self):
        """热图回放右侧的伴随 1D 作为独立可编辑条目进入画图工作台。"""
        hkey = next(k for k in self.w.plot_docks if k.startswith("热图"))
        ed = self._open_editor(hkey)
        self.assertFalse(any("heatcurve" in k for k in ed._external),
                         "普通热图模式没有伴随 1D 条目")
        ed.return_btn.click()
        QApplication.processEvents()
        combo = self.w.params["热图模式"]
        combo.setCurrentIndex(combo.findData("replay"))
        QApplication.processEvents()
        gui_plot_compare._heat_select_row(self.w, hkey, 1)
        QApplication.processEvents()
        ed = self._open_editor(hkey)
        curve_keys = [k for k in ed._external if "heatcurve" in k]
        self.assertEqual(len(curve_keys), 1, "回放模式应出现伴随 1D 条目")
        ckey = curve_keys[0]
        self.assertIn("伴随 1D", ed._external[ckey]["title"])
        ed._select_key(ckey)
        QApplication.processEvents()
        host = ed._current_dock()
        cax = gui_state._content(host).axes_1d
        row = self.w.plot_docks[hkey].heat_rows[1]
        np.testing.assert_allclose(cax.lines[0].get_ydata(), row[2])
        self.assertIn("series_lw", ed._fields,
                      "伴随 1D 应有普通 1D 的曲线样式可改")
        ed._fields["title"].setText("Edited companion 1D")
        ed._fields["xlabel"].setText("Two theta")
        ed._apply_axis_fields()
        QApplication.processEvents()
        self.assertEqual(cax.get_title(), "Edited companion 1D")
        self.assertEqual(cax.get_xlabel(), "Two theta")
        # 只改画图副本，源热图面板里的伴随轴不变
        src_ax = gui_state._content(
            self.w.plot_docks[hkey]).axes_heat_curve
        self.assertNotEqual(src_ax.get_title(), "Edited companion 1D")
        # 切回普通热图后条目消失
        ed.return_btn.click()
        QApplication.processEvents()
        combo.setCurrentIndex(combo.findData("normal"))
        QApplication.processEvents()
        ed = self._open_editor(hkey)
        self.assertFalse(any("heatcurve" in k for k in ed._external))

    def test_title_axis_margins_apply_and_survive_redraw(self):
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        ed = self._open_editor(key)
        dock = self.w.plot_docks[key]
        host = ed._current_dock()
        content = gui_state._content(host)
        ax = content.axes_1d
        ed._fields["title"].setText("我的标题")
        ed._fields["xlabel"].setText("角度")
        ed._fields["ylabel"].setText("计数")
        idx = ed._fields["scale"].findData("log")
        ed._fields["scale"].setCurrentIndex(idx)
        ed._fields["left"].setValue(0.2)
        ed._apply_axis_fields()
        QApplication.processEvents()
        self.assertEqual(ax.get_title(), "我的标题")
        self.assertEqual(ax.get_xlabel(), "角度")
        self.assertEqual(ax.get_ylabel(), "计数")
        self.assertEqual(ax.get_yscale(), "log")
        self.assertAlmostEqual(content.figure.subplotpars.left, 0.2,
                               places=3)
        # 改配色触发重画：标题/边距/刻度不被重画冲掉
        fam = ed._fields.get("family")
        fam.setCurrentIndex(fam.findData("浅色淡粉紫"))
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertEqual(ax.get_title(), "我的标题")
        self.assertEqual(ax.get_yscale(), "log")
        self.assertAlmostEqual(
            content.figure.subplotpars.left, 0.2, places=3)
        self.assertEqual(ax.lines[0].get_color(), "#C7B8E6")
        self.assertEqual(
            host.snapshot.get("渐变色系"), "浅色淡粉紫")
        # 源面板保持原样（画图是独立副本）
        src_ax = gui_state._content(dock).axes_1d
        self.assertNotEqual(src_ax.get_title(), "我的标题")
        self.assertEqual(src_ax.get_yscale(), "linear")
        # 预览有图
        ed._render_preview()
        self.assertIsNotNone(ed.preview._pix)
        self.assertFalse(ed.preview._pix.isNull())
        # 恢复默认：标题/配色回默认
        ed._reset_current()
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertIn("full azimuthal", ax.get_title())
        self.assertEqual(host.snapshot.get("渐变色系"), "蓝")
        self.assertEqual(ax.lines[0].get_color(), "#2a78d6")
        # 源面板仍未被改写
        self.assertEqual(
            gui_state._content(dock).axes_1d.get_yscale(), "linear")

    def test_compare_and_heatmap_appearance_controls(self):
        ed = self._open_editor()
        ckey = next(k for k in self.w.plot_docks if k.startswith("对比"))
        self._select(ckey)
        dock = self.w.plot_docks[ckey]
        host = ed._current_dock()
        fam = ed._fields["family"]
        fam.setCurrentIndex(fam.findData("浅色淡粉紫"))
        QApplication.processEvents()
        self.assertEqual(host.snapshot.get("渐变色系"), "浅色淡粉紫")
        ax = gui_state._content(host).axes_1d
        colors = [ln.get_color() for ln in ax.lines]
        self.assertIn("#C7B8E6", colors)
        # 堆叠显示 checkbox
        checks = ed.findChildren(QCheckBox)
        stack_chk = next(c for c in checks if c.text() == "堆叠显示")
        stack_chk.setChecked(True)
        QApplication.processEvents()
        self.assertTrue(host.snapshot.get("对比堆叠"))
        self.assertFalse(dock.params_snapshot.get("对比堆叠"))
        checks = ed.findChildren(QCheckBox)
        names_chk = next(c for c in checks if c.text() == "显示数据名")
        names_chk.setChecked(True)
        QApplication.processEvents()
        self.assertTrue(host.snapshot.get("显示数据名"))
        self.assertFalse(dock.params_snapshot.get("显示数据名"))
        # 热图：换色图 = 浅色淡粉紫连续色图
        hkey = next(k for k in self.w.plot_docks if k.startswith("热图"))
        self._select(hkey)
        hdock = self.w.plot_docks[hkey]
        hhost = ed._current_dock()
        cmap = ed._fields["heat_cmap"]
        cmap.setCurrentIndex(cmap.findData("浅色淡粉紫"))
        QApplication.processEvents()
        self.assertEqual(hhost.snapshot.get("热图色图"), "浅色淡粉紫")
        hax = gui_state._content(hhost).axes_heat
        self.assertEqual(hax.images[0].get_cmap().name, "soft_pink_purple")
        checks = ed.findChildren(QCheckBox)
        names = next(c for c in checks if c.text() == "显示行名")
        names.setChecked(True)
        QApplication.processEvents()
        self.assertTrue(hhost.snapshot.get("热图显示数据名"))
        self.assertFalse((hdock.params_snapshot or {}).get("热图显示数据名"))

    def test_exit_restores_mdi_without_touching_panels_or_redrawing(self):
        """方案 C：画图工作台是中央堆叠页，进出不应改 MDI 面板尺寸/画布。"""
        import time
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        other = [k for k in self.w.plot_docks if k.startswith("1D")
                 and k != key][0]
        big = self.w.plot_docks[key]
        small = self.w.plot_docks[other]
        big.showMaximized()
        QApplication.processEvents()
        time.sleep(0.05)
        QApplication.processEvents()

        def _snap(dock):
            content = gui_state._content(dock)
            canvas = content.canvas
            ax = content.axes_1d
            return dict(x=dock.x(), y=dock.y(), w=dock.width(),
                        h=dock.height(), maxz=dock.isMaximized(),
                        canvas=(canvas.width(), canvas.height()),
                        fig=tuple(round(float(v), 4)
                                  for v in content.figure.get_size_inches()),
                        axes=tuple(round(float(v), 4)
                                   for v in ax.get_position().bounds),
                        xlim=tuple(round(float(v), 4) for v in ax.get_xlim()))

        before_big, before_small = _snap(big), _snap(small)
        before_win = (self.w.width(), self.w.height())
        from xrd_toolkit.gui import app as app_mod
        ed = self._open_editor(key)
        # 进入工作台：只切堆叠页，MDI 子窗口与画布原封不动
        self.assertEqual(self.w.center_stack.currentIndex(), 1)
        self.assertIs(self.w.center_stack.currentWidget(), self.w.draw_dock)
        self.assertNotIn(self.w.draw_dock, self.w.mdi.subWindowList())
        self.assertEqual(_snap(big), before_big, "进入画图工作台改了底层面板")
        self.assertEqual(_snap(small), before_small)
        # 旧的几何恢复/全量刷新已删除；退出也不同步重画底层图
        self.assertFalse(hasattr(app_mod, "_restore_workspace_after_workbench"))
        self.assertFalse(hasattr(app_mod, "_refresh_plot_after_workbench"))
        big_content = gui_state._content(big)
        with mock.patch.object(big_content.canvas, "draw") as draw_mock:
            ed.return_btn.click()
        self.assertFalse(draw_mock.called, "退出画图工作台不应同步重画底层图")
        QApplication.processEvents()
        self.assertEqual(self.w.center_stack.currentIndex(), 0)
        self.assertFalse(self.w._draw_active)
        self.assertEqual(_snap(big), before_big, "退出画图工作台后最大化图变形")
        self.assertEqual(_snap(small), before_small)
        self.assertEqual((self.w.width(), self.w.height()), before_win,
                         "退出后主窗口尺寸被撑大/缩小")
        self.assertFalse(self.w._bottom_strip.isHidden())
        self.assertFalse(self.w.draw_dock.isVisible())

    def test_hidden_workspace_card_not_painted_as_ghost_shadow(self):
        """画图堆叠页在前台时，隐藏的分析页卡片不该在主窗口上画残影阴影。"""
        self.w.resize(1450, 880)
        self.w.show()
        QApplication.processEvents()
        self.assertIn(self.w._workspace_card, self.w._card_shadow_targets())
        ed = self._open_editor()
        self.assertFalse(self.w._workspace_card.isVisible())
        targets = self.w._card_shadow_targets()
        self.assertNotIn(self.w._workspace_card, targets,
                         "隐藏页的卡片仍被当成阴影目标 → 主窗口露出竖线残影")
        ed.return_btn.click()
        QApplication.processEvents()
        self.assertIn(self.w._workspace_card, self.w._card_shadow_targets())

    def test_narrow_window_does_not_grow_when_opening_workbench(self):
        """窄窗口进画图工作台不能被长标题/提示词的最小宽度硬撑宽。"""
        self.w.resize(1000, 760)
        self.w.show()
        QApplication.processEvents()
        before = (self.w.width(), self.w.height())
        ed = self._open_editor()
        self.assertEqual((self.w.width(), self.w.height()), before)
        ed.return_btn.click()
        QApplication.processEvents()
        self.assertEqual((self.w.width(), self.w.height()), before)

    def test_closing_all_panels_in_workbench_shows_empty_state(self):
        """工作台开着时关掉全部图：空态能显示，且排除键被清掉。"""
        from xrd_toolkit.gui import panels as gui_panels
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        ed = self._open_editor(key)
        ed._fields["title_size"].setValue(14.0)
        QApplication.processEvents()
        self.assertIn(key, self.w._workbench_modified_panel_keys)
        for k in list(self.w.plot_docks):
            gui_panels._close_panel(self.w, k, quiet=True)
        QApplication.processEvents()
        ed.refresh_documents()
        QApplication.processEvents()
        self.assertEqual(ed._docs, [])
        self.assertNotIn(key, self.w._workbench_modified_panel_keys)
        # 空态提示文字确实画出来了（旧版 QGraphicsSimpleTextItem 无
        # setTextWidth 会直接抛 AttributeError）
        self.assertIsNotNone(ed.preview._text_item)
        self.assertIn("还没有可以修改的图", ed.preview._text_item.toPlainText())

    def test_workbench_snapshot_edit_keeps_source_saved_flag(self):
        """工作台改配色触发源面板临时重画后，源面板的「已保存」记号不变。"""
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        dock = self.w.plot_docks[key]
        dock.figure_saved = True
        ed = self._open_editor(key)
        fam = ed._fields["family"]
        fam.setCurrentIndex(fam.findData("浅色淡粉紫"))
        QApplication.processEvents()
        self.assertTrue(dock.figure_saved,
                        "工作台临时重画把源面板标成了未保存")

    def test_export_dialog_has_go_edit_button(self):
        called = []

        def fake_exec(dlg):
            from xrd_toolkit.gui import theme
            btn = dlg.findChild(QPushButton, "save_go_edit_btn")
            self.assertIsNotNone(btn, "导出弹窗应有 去画图继续编辑")
            self.assertEqual(btn.icon().cacheKey(),
                             theme.nav_icon("draw").cacheKey(),
                             "去画图继续编辑也要用统一小铅笔")
            btn.click()
            return dlg.result()

        with mock.patch.object(QDialog, "exec", fake_exec):
            res = plot_export._ask_save_options(
                self.w, on_edit=lambda: called.append(True))
        self.assertIs(res, plot_export.GO_EDIT)
        self.assertEqual(called, [True])
        # 没给 on_edit 时不显示该按钮（老调用点不受影响）
        def fake_exec_cancel(dlg):
            self.assertIsNone(dlg.findChild(QPushButton,
                                            "save_go_edit_btn"))
            return QDialog.Rejected

        with mock.patch.object(QDialog, "exec", fake_exec_cancel):
            self.assertIsNone(plot_export._ask_save_options(self.w))

    def test_external_workbench_figure_can_be_edited(self):
        """精修/物相/原位等外部工作台图也能在画图工作台里改外观。"""
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        fig = Figure(figsize=(4, 3))
        ax = fig.add_subplot(111)
        ax.plot([0, 1], [1, 2])
        ax.set_title("旧标题")
        opts = {}

        def apply(o):
            opts.clear()
            opts.update(o or {})
            ax.set_title(o.get("title") or "默认标题")
            ax.set_xlabel(o.get("xlabel") or "")
            ax.set_ylabel(o.get("ylabel") or "")
            if o.get("xmin") is not None or o.get("xmax") is not None:
                cur = ax.get_xlim()
                ax.set_xlim(cur[0] if o.get("xmin") is None else o["xmin"],
                            cur[1] if o.get("xmax") is None else o["xmax"])
            ax.set_yscale("log" if o.get("ylog") else "linear")
            ax.grid(bool(o.get("grid")), alpha=0.2, linestyle=":")

        open_external_figure(
            self.w, "external:test", "测试外部图", lambda: fig,
            lambda: dict(opts), apply, view_label="测试工作台图")
        QApplication.processEvents()
        ed = self.w.draw_editor
        self.editor = ed
        self.assertTrue(self.w._draw_active)
        self.assertEqual(ed._current_key, "external:test")
        self.assertEqual(ed._fields["title"].text(), "旧标题")
        orig_xlim = ax.get_xlim()
        ed._fields["title"].setText("新标题")
        ed._fields["xlabel"].setText("2θ (°)")
        ed._apply_axis_fields()
        QApplication.processEvents()
        ed._fields["x_auto"].setChecked(False)
        ed._fields["x_lo"].setValue(0.0)
        ed._fields["x_hi"].setValue(5.0)
        grid = ed._fields["grid_mode"]
        grid.setCurrentIndex(grid.findData("on"))
        QApplication.processEvents()
        host = ed._current_dock()
        hax = host.content.axes_1d
        self.assertEqual(hax.get_title(), "新标题")
        self.assertEqual(hax.get_xlabel(), "2θ (°)")
        self.assertEqual(hax.get_xlim()[1], 5.0)
        self.assertEqual(host.figure_style.get("grid"), "on")
        # 单向副本：源 Figure 与宿主 opts 都不被画图改写
        self.assertEqual(ax.get_title(), "旧标题")
        self.assertEqual(ax.get_xlim(), orig_xlim)
        self.assertEqual(opts, {})
        ed._render_preview()
        self.assertIsNotNone(ed.preview._pix)
        ed.return_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._draw_active)

    def test_panel_save_go_edit_opens_workbench(self):
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        content = gui_state._content(self.w.plot_docks[key])

        def fake_exec(dlg):
            btn = dlg.findChild(QPushButton, "save_go_edit_btn")
            btn.click()
            return dlg.result()

        with mock.patch.object(QDialog, "exec", fake_exec):
            content.toolbar.save_figure()
        QApplication.processEvents()
        self.editor = self.w.draw_editor
        self.assertTrue(self.w._draw_active)
        self.assertEqual(self.editor._current_key, key)
        self.assertFalse(self.w.plot_docks[key].figure_saved)


if __name__ == "__main__":
    unittest.main()
