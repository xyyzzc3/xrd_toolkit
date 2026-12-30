"""画图工作台 P1：统一样式档案（画布/字体/轴/曲线/图例/色标/导出）。"""
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QDialog, QFileDialog, QLabel)
from matplotlib.figure import Figure  # noqa: E402

from tests import _gui_integration_support as _support  # noqa: E402
from tests._gui_integration_support import (  # noqa: E402
    _prime_1d, _wait_until, create_window)
from xrd_toolkit.gui import panel_state as gui_state  # noqa: E402
from xrd_toolkit.gui.panel_state import _AUX_GID_PREFIX  # noqa: E402
from xrd_toolkit.gui import plot_export as gui_plot_export  # noqa: E402
from xrd_toolkit.gui.plot import figure_style as fs  # noqa: E402
from xrd_toolkit.gui.plot import refresh as gui_plot_refresh  # noqa: E402


def setUpModule():
    _support.setUpModule()


def _curves(path_str, geom, npt):
    x = np.linspace(0.5, 8.5, 200)
    base = 1.0 if path_str.endswith("fake_a.tif") else (
        2.0 if path_str.endswith("fake_b.tif") else 3.0)
    y = 10.0 + base * 150.0 * np.exp(
        -0.5 * ((x - (2.0 + base * 0.7)) / 0.25) ** 2)
    return x, y


class TestWorkbenchStyle(unittest.TestCase):
    FILES = ["data/fake_a.tif", "data/fake_b.tif", "data/fake_c.tif"]

    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        self.w = create_window()
        self.w.resize(1450, 880)
        self.w.show()
        QApplication.processEvents()
        _prime_1d(self.w, self.FILES, stub=_curves)
        self.assertTrue(_wait_until(
            lambda: all(f"1D|{p}" in self.w.plot_docks
                        for p in self.FILES), timeout_ms=10000))
        QApplication.processEvents()

    def tearDown(self):
        if getattr(self.w, "draw_editor", None) is not None:
            for attr in ("_apply_timer", "_preview_timer"):
                timer = getattr(self.w.draw_editor, attr, None)
                if timer is not None and timer.isActive():
                    timer.stop()
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def _open(self, key=None):
        key = key or next(k for k in self.w.plot_docks if k.startswith("1D"))
        self.w.open_draw_workbench(key)
        QApplication.processEvents()
        return self.w.draw_editor, self.w.plot_docks[key], key

    def _open_compare_heat(self):
        self.w.compare_btn.click()
        self.w.heat_btn.click()
        ok = _wait_until(
            lambda: any(k.startswith("对比") for k in self.w.plot_docks)
            and any(k.startswith("热图")
                    and getattr(d, "heat_data", None) is not None
                    for k, d in self.w.plot_docks.items()), timeout_ms=10000)
        self.assertTrue(ok)
        QApplication.processEvents()

    def _host(self, ed, dock):
        for k, v in self.w.plot_docks.items():
            if v is dock:
                h = ed._host_for_key(k)
                if h is not None:
                    return h
        return ed._current_dock()

    def _host_key(self, ed, key):
        h = ed._host_for_key(key)
        return h if h is not None else ed._current_dock()

    def test_canvas_page_size_fonts_preview_and_panel_export(self):
        ed, dock, key = self._open()
        host = ed._current_dock()
        content = gui_state._content(host)
        fig = content.figure
        ax = content.axes_1d
        # 自定义画布尺寸（4×3 英寸），预览按目标尺寸渲染且不改屏幕 figure 尺寸
        preset = ed._fields["page_preset"]
        preset.setCurrentIndex(preset.findData("custom"))
        QApplication.processEvents()
        unit = ed._fields["page_unit"]
        unit.setCurrentIndex(unit.findData("in"))
        QApplication.processEvents()
        self.assertIn("in", ed._fields["page_w"].suffix())
        ed._fields["page_w"].setValue(4.0)
        ed._fields["page_h"].setValue(3.0)
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["page_preset"], "custom")
        self.assertAlmostEqual(fs.page_size_inches(host)[0], 4.0, places=3)
        self.assertAlmostEqual(fs.page_size_inches(host)[1], 3.0, places=3)
        before_inches = tuple(round(float(v), 3)
                              for v in fig.get_size_inches())
        ed._render_preview()
        self.assertIsNotNone(ed.preview._pix)
        self.assertEqual(ed.preview._pix.width(), 4 * 180)
        self.assertEqual(ed.preview._pix.height(), 3 * 180)
        self.assertEqual(tuple(round(float(v), 3)
                               for v in fig.get_size_inches()),
                         before_inches, "预览不能改屏幕画布尺寸")
        # 实际导出（面板保存）也用目标尺寸，并在保存后恢复
        seen = {}

        def fake_save(figure, name, dpi=300, **kw):
            seen["inches"] = tuple(float(v)
                                   for v in figure.get_size_inches())
            seen["dpi"] = dpi
            Path(name).write_bytes(b"")

        from xrd_toolkit.simulation import plot_style
        from xrd_toolkit.gui.plot import panel_build
        # 画图副本按目标画布尺寸渲染（导出也走副本）；源面板保存仍是原尺寸
        with fs.page_size_context(fig, host):
            self.assertAlmostEqual(float(fig.get_size_inches()[0]),
                                   4.0, places=3)
            self.assertAlmostEqual(float(fig.get_size_inches()[1]),
                                   3.0, places=3)
        self.assertEqual(tuple(round(float(v), 3)
                               for v in fig.get_size_inches()),
                         before_inches, "预览不能改屏幕画布尺寸")
        # 剪贴板复制按 200dpi + 目标尺寸
        ed._copy_current()
        pm = QApplication.clipboard().pixmap()
        self.assertEqual((pm.width(), pm.height()), (800, 600))
        # 源图面板单独保存仍用源画布尺寸（画图不回写源）
        from xrd_toolkit.simulation import plot_style
        from xrd_toolkit.gui.plot import panel_build
        fake_seen = {}
        def fake_save_src(figure, name, dpi=300, **kw):
            fake_seen["inches"] = tuple(float(v)
                                        for v in figure.get_size_inches())
            fake_seen["dpi"] = dpi
            Path(name).write_bytes(b"")
        with mock.patch.object(plot_style, "savefig_paper",
                               side_effect=fake_save_src), \
             mock.patch.object(panel_build, "_ask_save_options",
                               return_value={"dpi": 300, "fmt": "png"}), \
             mock.patch.object(QFileDialog, "getSaveFileName",
                               return_value=("/tmp/wb_style_out", "PNG")):
            panel_build._save_panel(self.w, key)
        self.assertEqual(fake_seen["dpi"], 300)
        self.assertNotAlmostEqual(fake_seen["inches"][0], 4.0, places=2)
        # 字体族 + 各字号
        fam = ed._fields["font_family"]
        fam.setCurrentIndex(fam.findData("DejaVu Sans"))
        ed._fields["title_size"].setValue(14.0)
        ed._fields["label_size"].setValue(12.0)
        ed._fields["tick_size"].setValue(9.0)
        ed._fields["legend_size"].setValue(8.0)
        QApplication.processEvents()
        self.assertEqual(ax.title.get_fontsize(), 14.0)
        self.assertEqual(ax.xaxis.label.get_fontsize(), 12.0)
        self.assertEqual(ax.get_xticklabels()[0].get_fontsize(), 9.0)
        self.assertEqual(str(ax.title.get_fontfamily()[0]), "DejaVu Sans")
        # 重画/重建副本后保留
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertEqual(ax.title.get_fontsize(), 14.0)
        self.assertEqual(str(ax.title.get_fontfamily()[0]), "DejaVu Sans")
        # 恢复默认
        ed._reset_current()
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertNotEqual(ax.title.get_fontsize(), 14.0)
        self.assertEqual(fs.get_style(host)["page_preset"], "window")

    def test_axes_range_ticks_grid_spine_and_reset(self):
        ed, dock, key = self._open()
        host = ed._current_dock()
        ax = gui_state._content(host).axes_1d
        ed._fields["x_auto"].setChecked(False)
        ed._fields["x_lo"].setValue(2.0)
        ed._fields["x_hi"].setValue(5.0)
        ed._fields["y_auto"].setChecked(False)
        ed._fields["y_lo"].setValue(-10.0)
        ed._fields["y_hi"].setValue(100.0)
        td = ed._fields["tick_direction"]
        td.setCurrentIndex(td.findData("in"))
        mt = ed._fields["minor_ticks"]
        mt.setCurrentIndex(mt.findData("on"))
        gr = ed._fields["grid_mode"]
        gr.setCurrentIndex(gr.findData("on"))
        ed._fields["spine_width"].setValue(1.5)
        QApplication.processEvents()
        self.assertAlmostEqual(ax.get_xlim()[0], 2.0, places=3)
        self.assertAlmostEqual(ax.get_xlim()[1], 5.0, places=3)
        self.assertAlmostEqual(ax.get_ylim()[0], -10.0, places=3)
        self.assertAlmostEqual(ax.get_ylim()[1], 100.0, places=3)
        self.assertEqual(ax.xaxis.get_major_ticks()[0].tick1line.get_markersize()
                         > 0, True)
        self.assertTrue(any(t.get_visible() for t in ax.get_xgridlines()))
        self.assertAlmostEqual(ax.spines["left"].get_linewidth(), 1.5)
        # 重建副本后保留
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertAlmostEqual(ax.get_xlim()[0], 2.0, places=3)
        self.assertAlmostEqual(ax.spines["left"].get_linewidth(), 1.5)
        # 取消自动的 X 范围再勾回自动 → 回到数据窗口
        ed._fields["x_auto"].setChecked(True)
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertNotAlmostEqual(ax.get_xlim()[0], 2.0, places=3)
        # 恢复默认
        ed._reset_current()
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertNotAlmostEqual(ax.get_ylim()[1], 100.0, places=3)
        self.assertEqual(fs.get_style(host)["xlim"], None)

    def test_series_bulk_and_single_overrides_legend(self):
        self._open_compare_heat()
        key = "对比"
        ed, dock, _ = self._open(key)
        host = ed._current_dock()
        ax = gui_state._content(host).axes_1d
        ed._fields["series_lw"].setValue(1.5)
        QApplication.processEvents()
        self.assertTrue(all(abs(ln.get_linewidth() - 1.5) < 1e-6
                            for ln in ax.lines))
        # 默认全部曲线统一设置；取消勾选后可单条改
        all_chk = ed._fields["series_all"]
        self.assertTrue(all_chk.isChecked())
        self.assertFalse(ed._fields["series_target"].isEnabled())
        target0 = ed._fields["series_target"]
        self.assertNotIn("__all__", [target0.itemData(i)
                                    for i in range(target0.count())],
                         "全部曲线应独立成常显复选框，不再藏在长下拉里")
        self.assertEqual(target0.count(), len(ax.lines))
        all_chk.setChecked(False)
        QApplication.processEvents()
        # 单条：颜色 + 线型 + 标记 + 图例名
        target = ed._fields["series_target"]
        target.setCurrentIndex(1)             # 第 2 条曲线
        QApplication.processEvents()
        ed._set_series_color("#00aa00")
        ed._fields["series_label"].setText("My Sample")
        ed._fields["series_label"].editingFinished.emit()
        ls = ed._fields["series_ls"]
        ls.setCurrentIndex(ls.findData("--"))
        mk = ed._fields["series_marker"]
        mk.setCurrentIndex(mk.findData("o"))
        QApplication.processEvents()
        self.assertEqual(ax.lines[1].get_color(), "#00aa00")
        self.assertEqual(ax.lines[1].get_label(), "My Sample")
        self.assertEqual(ax.lines[1].get_linestyle(), "--")
        self.assertEqual(ax.lines[1].get_marker(), "o")
        # 图例：显示 + 位置 + 无边框
        show = ed._fields["legend_show"]
        show.setCurrentIndex(show.findData("on"))
        loc = ed._fields["legend_loc"]
        loc.setCurrentIndex(loc.findData("upper left"))
        ed._fields["legend_frame"].setChecked(False)
        QApplication.processEvents()
        leg = ax.get_legend()
        self.assertIsNotNone(leg)
        self.assertFalse(leg.get_frame_on())
        # 重画（改色系）后都还在
        fam = ed._fields["family"]
        fam.setCurrentIndex(fam.findData("浅色淡粉紫"))
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertEqual(ax.lines[1].get_color(), "#00aa00")
        self.assertEqual(ax.lines[1].get_label(), "My Sample")
        self.assertEqual(ax.lines[1].get_linestyle(), "--")
        self.assertTrue(all(abs(ln.get_linewidth() - 1.5) < 1e-6
                            for ln in ax.lines))
        leg = ax.get_legend()
        self.assertIsNotNone(leg)
        self.assertFalse(leg.get_frame_on())
        # 图例隐藏
        show = ed._fields["legend_show"]
        show.setCurrentIndex(show.findData("off"))
        QApplication.processEvents()
        self.assertIsNone(gui_state._content(host).axes_1d.get_legend())
        # 恢复默认
        ed._reset_current()
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertTrue(all(abs(ln.get_linewidth() - 1.15) < 1e-6
                            for ln in ax.lines))

    def test_colorbar_label_copy_and_export_size_note(self):
        self._open_compare_heat()
        hkey = "热图"
        ed, dock, _ = self._open(hkey)
        edit = ed._fields["colorbar_label"]
        edit.setText("Counts")
        edit.editingFinished.emit()
        QApplication.processEvents()
        cb = getattr(self._host(ed, dock), "_heat_colorbar", None)
        self.assertIsNotNone(cb)
        self.assertEqual(cb.ax.get_ylabel(), "Counts")
        ed._rebuild_work_host(self._host(ed, dock))
        self.assertEqual(self._host(ed, dock)._heat_colorbar.ax.get_ylabel(), "Counts")
        # 点击图上色标标题 → 自动切到 样式 页并高亮色标标题输入框
        ed._render_preview()
        QApplication.processEvents()
        _regs = ed._collect_text_regions(self._host(ed, dock))
        cb_reg = next(r for r in _regs if r["kind"] == "colorbar_label")
        ed.props_tabs.setCurrentIndex(0)
        self.assertTrue(self._click_preview_region(ed, cb_reg))
        self.assertEqual(ed.props_tabs.currentIndex(), 1)
        self.assertIn("border", ed._fields["colorbar_label"].styleSheet())
        ed._cancel_inline_edit()
        ed._clear_prop_highlight()
        # 页面尺寸 + 导出弹窗尺寸说明
        preset = ed._fields["page_preset"]
        preset.setCurrentIndex(preset.findData("custom"))
        QApplication.processEvents()
        ed._fields["page_w"].setValue(10.0)
        ed._fields["page_h"].setValue(8.0)
        QApplication.processEvents()
        seen = {}

        def fake_exec(dlg):
            lbl = dlg.findChild(QLabel, "save_size_note")
            seen["size"] = lbl.text() if lbl is not None else None
            return QDialog.Rejected

        with mock.patch.object(QDialog, "exec", fake_exec):
            ed._export_current()
        self.assertEqual(seen["size"], "10.0 × 8.0 cm")
        # 复制到剪贴板
        ed._copy_current()
        QApplication.processEvents()
        self.assertEqual(ed.status_label.text(), "已复制当前图到剪贴板")
        self.assertFalse(QApplication.clipboard().pixmap().isNull())
        # 恢复默认清掉色标标题
        ed._reset_current()
        QApplication.processEvents()
        cb = getattr(self._host(ed, dock), "_heat_colorbar", None)
        self.assertIsNotNone(cb)
        self.assertEqual(cb.ax.get_ylabel(), "")


    def test_transparent_option_and_batch_export(self):
        from PySide6.QtWidgets import QCheckBox
        # 导出弹窗新增透明背景（默认关，返回 dict 不多 key；勾选才带）
        seen = {}

        def fake_exec(dlg):
            chk = dlg.findChild(QCheckBox, "save_transparent_chk")
            self.assertIsNotNone(chk)
            chk.setChecked(True)
            seen["checked"] = chk.isChecked()
            return QDialog.Accepted

        with mock.patch.object(QDialog, "exec", fake_exec):
            opts = gui_plot_export._ask_save_options(self.w)
        self.assertTrue(seen["checked"])
        self.assertTrue(opts.get("transparent"))
        self.assertEqual(opts["fmt"], "pdf")
        # 批量导出到文件夹
        ed, dock, key = self._open()
        tmp = tempfile.mkdtemp(prefix="wb_batch_")
        written = []

        def fake_save(fig, path, dpi=300, **kw):
            written.append((Path(path).name, kw))
            Path(path).write_bytes(b"x")

        from xrd_toolkit.simulation import plot_style
        with mock.patch.object(
                gui_plot_export, "_ask_save_options",
                return_value={"dpi": 150, "fmt": "png"}), \
             mock.patch.object(QFileDialog, "getExistingDirectory",
                               return_value=tmp), \
             mock.patch.object(plot_style, "savefig_paper",
                               side_effect=fake_save):
            ed._batch_export()
        self.assertEqual(len(written), len(ed._docs))
        self.assertTrue(all(name.endswith(".png") for name, _ in written))
        self.assertIn("批量导出完成", ed.status_label.text())
        self.assertTrue(all((Path(tmp) / n).exists() for n, _ in written))


    def test_reference_lines_text_annotations_and_reset(self):
        ed, dock, key = self._open()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        ed.add_ref_line("v", 2.5, "LiF (200)")
        ed.add_ref_line("h", 120.0)
        ed.add_text_annotation(3.0, 200.0, "Peak A")
        QApplication.processEvents()
        refs = [ln for ln in ax.lines
                if str(ln.get_gid() or "").startswith(
                    _AUX_GID_PREFIX + "style_ref")]
        self.assertEqual(len(refs), 2)
        tex = [t for t in ax.texts if t.get_text() == "Peak A"]
        self.assertEqual(len(tex), 1)
        self.assertEqual(ed._fields["ref_list"].count(), 2)
        self.assertEqual(ed._fields["text_list"].count(), 1)
        # 重画后还在
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([ln for ln in ax.lines
                              if str(ln.get_gid() or "").startswith(
                                  _AUX_GID_PREFIX + "style_ref")]), 2)
        self.assertTrue(any(t.get_text() == "Peak A" for t in ax.texts))
        # 删除一条
        ed.remove_ref_line(0)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([ln for ln in ax.lines
                              if str(ln.get_gid() or "").startswith(
                                  _AUX_GID_PREFIX + "style_ref")]), 1)
        # 恢复默认：参考线/文字都清掉
        ed._reset_current()
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([ln for ln in ax.lines
                              if str(ln.get_gid() or "").startswith(
                                  _AUX_GID_PREFIX + "style_ref")]), 0)
        self.assertFalse(any(t.get_text() == "Peak A" for t in ax.texts))

    def test_style_template_save_apply_delete(self):
        from xrd_toolkit.gui import ui_state
        tmp = Path(tempfile.mkdtemp(prefix="wb_tpl_")) / "ui_state.json"
        with mock.patch.object(ui_state, "STATE_PATH", tmp):
            ed, dock, key = self._open()
            ed._fields["title_size"].setValue(15.0)
            ed._fields["series_lw"].setValue(1.8)
            ed.add_ref_line("v", 2.8, "Template line")
            QApplication.processEvents()
            self.assertTrue(ed._save_template("期刊样式A"))
            self.assertIn("期刊样式A", ed._plot_templates())
            # 改乱后套用模板
            ed._reset_current()
            QApplication.processEvents()
            self.assertNotEqual(
                gui_state._content(self._host(ed, dock)).axes_1d.title.get_fontsize(), 15.0)
            self.assertTrue(ed._apply_template("期刊样式A"))
            QApplication.processEvents()
            ax = gui_state._content(self._host(ed, dock)).axes_1d
            self.assertEqual(ax.title.get_fontsize(), 15.0)
            data_lines = [ln for ln in ax.lines
                          if not str(ln.get_gid() or "").startswith(
                              _AUX_GID_PREFIX + "style_ref")]
            self.assertTrue(data_lines)
            self.assertTrue(all(abs(ln.get_linewidth() - 1.8) < 1e-6
                                for ln in data_lines))
            self.assertEqual(len(fs.get_style(self._host(ed, dock))["ref_lines"]), 1)
            # 删除模板
            self.assertTrue(ed._delete_template("期刊样式A"))
            self.assertNotIn("期刊样式A", ed._plot_templates())

    def test_preview_zoom_and_reset_view(self):
        ed, dock, key = self._open()
        ed._render_preview()
        pv = ed.preview
        pv.reset_view()
        base = pv.transform().m11()
        pv.scale(1.5, 1.5)
        pv._fit_mode = False
        self.assertNotAlmostEqual(pv.transform().m11(), base, places=5)
        pv.reset_view()
        self.assertAlmostEqual(pv.transform().m11(), base, places=5)
        self.assertTrue(pv._fit_mode)


    def test_property_tabs_undo_redo_and_preview_buttons(self):
        ed, dock, key = self._open()
        tabs = [ed.props_tabs.tabText(i)
                for i in range(ed.props_tabs.count())]
        self.assertEqual(tabs, ["基本", "样式", "标注", "模板"])
        # 改字体字号 → 记录历史；撤销/重做按钮生效
        self.assertFalse(ed.undo_btn.isEnabled())
        ed._fields["title_size"].setValue(16.0)
        QApplication.processEvents()
        self.assertEqual(gui_state._content(self._host(ed, dock)).axes_1d.title.get_fontsize(),
                         16.0)
        self.assertTrue(ed.undo_btn.isEnabled())
        ed.undo_btn.click()
        QApplication.processEvents()
        self.assertNotEqual(
            gui_state._content(self._host(ed, dock)).axes_1d.title.get_fontsize(), 16.0)
        self.assertTrue(ed.redo_btn.isEnabled())
        ed.redo_btn.click()
        QApplication.processEvents()
        self.assertEqual(gui_state._content(self._host(ed, dock)).axes_1d.title.get_fontsize(),
                         16.0)
        # 标注添加也可撤销
        ed.add_ref_line("v", 2.2, "undo me")
        QApplication.processEvents()
        self.assertEqual(len(fs.get_style(self._host(ed, dock))["ref_lines"]), 1)
        ed._undo_style()
        QApplication.processEvents()
        self.assertEqual(len(fs.get_style(self._host(ed, dock))["ref_lines"]), 0)
        # 预览按钮：放大/缩小/适应
        ed._render_preview()
        pv = ed.preview
        pv.reset_view()
        base = pv.transform().m11()
        ed.preview_zoom_in_btn.click()
        QApplication.processEvents()
        self.assertGreater(pv.transform().m11(), base * 1.05)
        ed.preview_fit_btn.click()
        QApplication.processEvents()
        self.assertAlmostEqual(pv.transform().m11(), base, places=5)
        # 属性页切换后重建仍保留当前页
        ed.props_tabs.setCurrentIndex(2)
        ed._save_template("T1")
        ed._apply_template("T1")
        QApplication.processEvents()
        self.assertEqual(ed.props_tabs.currentIndex(), 2)

    def test_external_figure_uses_unified_property_tabs(self):
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        fig = Figure(figsize=(4, 3))
        ax = fig.add_subplot(111)
        ax.plot([0, 1], [1, 2], label="curve")
        ax.legend()
        opts = {}
        open_external_figure(
            self.w, "external:tabs", "外部图", lambda: fig,
            lambda: dict(opts), lambda o: opts.update(o or {}))
        QApplication.processEvents()
        ed = self.w.draw_editor
        # 外部转入图也用统一四页样式面板（基本/样式/标注/模板）
        self.assertEqual(ed.props_tabs.count(), 4)
        self.assertEqual([ed.props_tabs.tabText(i) for i in range(4)],
                         ["基本", "样式", "标注", "模板"])
        self.assertIn("title", ed._fields)
        self.assertIn("series_target", ed._fields)
        self.assertIn("ref_list", ed._fields)
        self.assertFalse(ed.undo_btn.isEnabled())
        groups = [ed.list.topLevelItem(i).text(0)
                  for i in range(ed.list.topLevelItemCount())]
        self.assertTrue(groups[0].startswith("转入图"),
                        "转入图分组应排在最前")
        self.assertTrue(groups[1].startswith("生成图"))
        self.assertIsNotNone(ed._find_item("external:tabs"))


    def test_peak_labels_and_shaded_spans(self):
        ed, dock, key = self._open()
        # 峰位标注：2θ + d 值（自动用 1D 寻峰参数，不要求先开显示峰位）
        mode = ed._fields["peak_label_mode"]
        mode.setCurrentIndex(mode.findData("both"))
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        labels = [t for t in ax.texts
                  if str(t.get_gid() or "").endswith("style_peak_label")]
        self.assertGreaterEqual(len(labels), 1, "应标出至少一根峰")
        self.assertTrue(any("°" in t.get_text() and "Å" in t.get_text()
                            for t in labels))
        # 重画后仍在
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(any(str(t.get_gid() or "").endswith(
            "style_peak_label") for t in ax.texts))
        # 阴影区间
        ed.add_span("v", 2.0, 3.0, color="#3b82f6", alpha=0.2)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        spans = [p for p in ax.patches
                 if str(p.get_gid() or "").endswith("style_span")]
        self.assertEqual(len(spans), 1)
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([p for p in ax.patches
                              if str(p.get_gid() or "").endswith(
                                  "style_span")]), 1)
        # 删除一块
        ed.remove_span(0)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([p for p in ax.patches
                              if str(p.get_gid() or "").endswith(
                                  "style_span")]), 0)
        # 恢复默认：峰位标注也清掉
        ed._reset_current()
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(any(str(t.get_gid() or "").endswith(
            "style_peak_label") for t in ax.texts))
        self.assertEqual(fs.get_style(self._host(ed, dock))["peak_label_mode"], "off")


    def test_imported_1d_strips_peak_fit_overlay_and_makes_peak_labels_editable(self):
        """WH 拟合过的 1D 转入画图：不带烘死的拟合线和峰位字，改可编辑标注。"""
        from xrd_toolkit.gui import fit_view
        from xrd_toolkit.gui.peak_view import detect_peaks_for_dock
        key = next(k for k in self.w.plot_docks if k.startswith("1D|"))
        dock = self.w.plot_docks[key]
        self.w.focus_panel = key
        dock.params_snapshot = dict(dock.params_snapshot or {},
                                    **{"显示峰位": True})
        tth, y = fit_view._current_curve(self.w, dock)
        peaks = detect_peaks_for_dock(self.w, dock, force=True)
        self.assertTrue(peaks)
        center = float(peaks[0].center)
        entries, failures = fit_view.fit_series(
            tth, y, [center], half_window=0.4)
        self.assertEqual(failures, [])
        self.assertEqual(len(entries), 1)
        dock.fit_results = entries
        dock.fit_sig = fit_view._curve_sig(tth, y)
        fit_view.fill_fit_table(self.w, dock, select_center=center)
        gui_plot_refresh._draw_1d(
            self.w, dock, dock.last_tth, dock.last_intensity)
        QApplication.processEvents()
        src_ax = gui_state._content(dock).axes_1d
        self.assertTrue(any(str(ln.get_gid() or "").endswith("fit_curve")
                            for ln in src_ax.lines))
        self.assertTrue(any(str(t.get_gid() or "").endswith("peak_label")
                            for t in src_ax.texts))
        # 转入画图
        self.w.open_draw_workbench(key)
        QApplication.processEvents()
        ed = self.w.draw_editor
        host = self._host(ed, dock)
        hax = gui_state._content(host).axes_1d
        self.assertFalse(any(str(ln.get_gid() or "").endswith("fit_curve")
                             for ln in hax.lines),
                         "画图副本不应带源面板的峰形拟合虚线")
        self.assertFalse(any(str(t.get_gid() or "") ==
                             _AUX_GID_PREFIX + "peak_label"
                             for t in hax.texts),
                         "源面板烘死的峰位数字应已移除")
        self.assertEqual(fs.get_style(host)["peak_label_mode"], "theta")
        labels = [t for t in hax.texts
                  if str(t.get_gid() or "").endswith("style_peak_label")]
        self.assertTrue(labels)
        self.assertTrue(all(getattr(t, "_xrd_edit", None)
                            and t._xrd_edit[0] == "peak" for t in labels))
        regions = [r for r in ed._collect_text_regions(host)
                   if r.get("kind") == "peak_label"]
        self.assertTrue(regions, "峰位标签应可点选编辑")
        # 标注列表取消勾选 → 该峰标签消失
        plist = ed._fields["peak_label_list"]
        self.assertGreaterEqual(plist.count(), 1)
        before = len(labels)
        item = plist.item(0)
        item.setCheckState(Qt.CheckState.Unchecked)
        QApplication.processEvents()
        hax = gui_state._content(host).axes_1d
        after = [t for t in hax.texts
                 if str(t.get_gid() or "").endswith("style_peak_label")]
        self.assertEqual(len(after), before - 1)
        # 改文字走 override，源面板仍保留自己的拟合与标注
        key0 = item.data(Qt.ItemDataRole.UserRole)
        ed._apply_preview_edit(
            host, {"kind": "peak_label", "peak_key": key0}, "2.71°")
        QApplication.processEvents()
        self.assertEqual(
            fs.get_style(host)["peak_label_overrides"][key0]["text"],
            "2.71°")
        self.assertTrue(any(str(ln.get_gid() or "").endswith("fit_curve")
                            for ln in src_ax.lines))
        self.assertTrue(any(str(t.get_gid() or "").endswith("peak_label")
                            for t in src_ax.texts))
        # 曲线样式只调数据曲线：线宽/线型/颜色即时生效
        ed._fields["series_all"].setChecked(False)
        ed._fields["series_target"].setCurrentIndex(0)
        QApplication.processEvents()
        ed._fields["series_lw"].setValue(2.5)
        ls = ed._fields["series_ls"]
        ls.setCurrentIndex(ls.findData("--"))
        ed._set_series_color("#00aa00")
        QApplication.processEvents()
        hax = gui_state._content(host).axes_1d
        data_line = next(ln for ln in hax.lines
                         if not str(ln.get_gid() or ""))
        self.assertAlmostEqual(data_line.get_linewidth(), 2.5)
        self.assertEqual(data_line.get_linestyle(), "--")
        self.assertEqual(data_line.get_color(), "#00aa00")

    def test_multiple_fixed_light_palettes_selectable(self):
        from xrd_toolkit.gui.plot import colors as c
        ed, dock, key = self._open()
        host = ed._current_dock()
        fam = ed._fields["family"]
        names = [fam.itemData(i) for i in range(fam.count())]
        for name in c._FIXED_PALETTE_ORDER:
            self.assertIn(name, names, "固定浅色色板应各自出现在下拉里")
        for name, first in (("柔雾六色", "#D88C9A"),
                            ("冰蓝薄荷", "#337BAC"),
                            ("浅蓝柔粉", "#6D8BC3"),
                            ("晴空淡紫", "#A7B8F3")):
            fam.setCurrentIndex(fam.findData(name))
            QApplication.processEvents()
            ax = gui_state._content(host).axes_1d
            self.assertEqual(ax.lines[0].get_color(), first, name)
            self.assertEqual(host.snapshot.get("渐变色系"), name)

    def test_batch_edit_same_type_and_block_mixed_types(self):
        # setUp 已有 3 张 1D 图；再开对比/热图，验证只能同类型批量
        self._open_compare_heat()
        key = f"1D|{self.FILES[0]}"
        ed, dock, _ = self._open(key)
        ed._select_all_same_type()
        QApplication.processEvents()
        self.assertEqual(len(ed._valid_selection_keys), 3)
        self.assertIn("批量编辑：3 张同类图", ed.batch_label.text())
        # 中心区同时显示 3 张批量图（而不是只显示一张）
        self.assertIs(ed.preview_stack.currentWidget(), ed.batch_scroll)
        self.assertEqual(len(ed._batch_tiles), 3)
        self.assertTrue(all(pv._pix is not None and not pv._pix.isNull()
                            for _t, pv, _l in ed._batch_tiles.values()))
        self.assertIn("批量编辑 · 3 张 1D 图", ed.preview_title.text())
        # 改字号：3 张 1D 一起变
        ed._fields["title_size"].setValue(13.0)
        QApplication.processEvents()
        for f in self.FILES:
            d = self._host_key(ed, f"1D|{f}")
            self.assertEqual(fs.get_style(d)["title_size"], 13.0)
            ax = gui_state._content(d).axes_1d
            self.assertEqual(ax.title.get_fontsize(), 13.0)
        # 撤销/重做也覆盖整批
        ed.undo_btn.click()
        QApplication.processEvents()
        for f in self.FILES:
            d = self._host_key(ed, f"1D|{f}")
            self.assertEqual(fs.get_style(d)["title_size"], 0.0)
        ed.redo_btn.click()
        QApplication.processEvents()
        for f in self.FILES:
            d = self._host_key(ed, f"1D|{f}")
            self.assertEqual(fs.get_style(d)["title_size"], 13.0)
        # 显示参数（色系）也批量写快照
        fam = ed._fields["family"]
        fam.setCurrentIndex(fam.findData("浅色淡粉紫"))
        QApplication.processEvents()
        for f in self.FILES:
            d = self._host_key(ed, f"1D|{f}")
            self.assertEqual(d.params_snapshot.get("渐变色系"), "浅色淡粉紫")
            ax = gui_state._content(d).axes_1d
            self.assertEqual(ax.lines[0].get_color(), "#C7B8E6")
        # 不同类型不能一起选：试图加选热图会被拒绝并退回原选择
        heat_item = ed._find_item("热图")
        self.assertIsNotNone(heat_item)
        before = list(ed._valid_selection_keys)
        heat_item.setSelected(True)
        QApplication.processEvents()
        self.assertEqual(list(ed._valid_selection_keys), before)
        self.assertEqual(set(ed._selected_keys()), set(before))
        self.assertIn("同类型", ed.status_label.text())
        # 仅当前：取消批量，恢复单图
        ed.select_only_btn.click()
        QApplication.processEvents()
        self.assertEqual(ed._valid_selection_keys, [key])
        self.assertEqual(ed.batch_label.text(), "")
        self.assertIs(ed.preview_stack.currentWidget(), ed.preview)
        self.assertEqual(ed._batch_tiles, {})


    def test_top_d_axis_toggle_and_persist(self):
        ed, dock, key = self._open()
        self.assertIn("top_d_axis", ed._fields)
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(any(a.get_xlabel() == "d (Å)"
                             for a in getattr(ax, "child_axes", [])))
        ed._fields["top_d_axis"].setChecked(True)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        d_axes = [a for a in getattr(ax, "child_axes", [])
                  if a.get_xlabel() == "d (Å)"]
        self.assertEqual(len(d_axes), 1)
        # 重画后保留
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([a for a in getattr(ax, "child_axes", [])
                              if a.get_xlabel() == "d (Å)"]), 1)
        # 关掉后移除
        ed._fields["top_d_axis"].setChecked(False)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(any(a.get_xlabel() == "d (Å)"
                             for a in getattr(ax, "child_axes", [])))


    def test_custom_ticks_labels_and_editable_annotations(self):
        ed, dock, key = self._open()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        ed._fields["x_ticks"].setText("2, 4, 6")
        ed._fields["x_ticks"].editingFinished.emit()
        ed._fields["x_tick_labels"].setText("low, mid, high")
        ed._fields["x_tick_labels"].editingFinished.emit()
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(list(ax.get_xticks()), [2.0, 4.0, 6.0])
        self.assertEqual([t.get_text() for t in ax.get_xticklabels()][:3],
                         ["low", "mid", "high"])
        ed._fields["y_ticks"].setText("100, 200")
        ed._fields["y_ticks"].editingFinished.emit()
        QApplication.processEvents()
        self.assertEqual(list(gui_state._content(self._host(ed, dock)).axes_1d.get_yticks()),
                         [100.0, 200.0])
        # 清空刻度 → 回自动刻度
        ed._fields["x_ticks"].setText("")
        ed._fields["x_ticks"].editingFinished.emit()
        ed._fields["x_tick_labels"].setText("")
        ed._fields["x_tick_labels"].editingFinished.emit()
        QApplication.processEvents()
        self.assertNotEqual(
            list(gui_state._content(self._host(ed, dock)).axes_1d.get_xticks()), [2.0, 4.0, 6.0])

        # 参考线 / 文字 / 阴影 / 箭头：添加后可选中改数值和文字
        ed.add_ref_line("v", 2.5, "old label")
        ed.add_text_annotation(3.0, 200.0, "old text")
        ed.add_span("v", 2.0, 3.0)
        ed.add_arrow(2.0, 100.0, 4.0, 300.0, "arrow A")
        QApplication.processEvents()
        ed._fields["ref_list"].setCurrentRow(0)
        QApplication.processEvents()
        self.assertEqual(ed._fields["ref_label"].text(), "old label")
        ed._fields["ref_value"].setValue(3.5)
        ed._fields["ref_label"].setText("new label")
        ed._update_ref_line_from_fields()
        st = fs.get_style(self._host(ed, dock))
        self.assertEqual(st["ref_lines"][0]["value"], 3.5)
        self.assertEqual(st["ref_lines"][0]["label"], "new label")
        ed._fields["text_list"].setCurrentRow(0)
        QApplication.processEvents()
        ed._fields["text_text"].setText("new text")
        ed._update_text_from_fields()
        self.assertEqual(fs.get_style(self._host(ed, dock))["texts"][0]["text"], "new text")
        ed._fields["span_list"].setCurrentRow(0)
        QApplication.processEvents()
        ed._fields["span_hi"].setValue(4.0)
        ed._update_span_from_fields()
        self.assertEqual(fs.get_style(self._host(ed, dock))["spans"][0]["hi"], 4.0)
        ed._fields["arrow_list"].setCurrentRow(0)
        QApplication.processEvents()
        ed._fields["arrow_text"].setText("arrow B")
        ed._update_arrow_from_fields()
        st = fs.get_style(self._host(ed, dock))
        self.assertEqual(st["arrows"][0]["text"], "arrow B")
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(any(str(getattr(t, "get_gid", lambda: "")() or "")
                            .endswith("style_arrow_text")
                            and t.get_text() == "arrow B"
                            for t in ax.texts))

    def test_peak_label_text_edit_and_hide(self):
        ed, dock, key = self._open()
        mode = ed._fields["peak_label_mode"]
        mode.setCurrentIndex(mode.findData("both"))
        QApplication.processEvents()
        plist = ed._fields["peak_label_list"]
        self.assertGreaterEqual(plist.count(), 1)
        item = plist.item(0)
        item.setText("Custom 001")
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(any(t.get_text() == "Custom 001" for t in ax.texts))
        item.setCheckState(Qt.CheckState.Unchecked)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(any(t.get_text() == "Custom 001" for t in ax.texts))
        # 重画后保留自定义文字/隐藏状态
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(any(t.get_text() == "Custom 001" for t in ax.texts))
        item.setCheckState(Qt.CheckState.Checked)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(any(t.get_text() == "Custom 001" for t in ax.texts))


    def test_axis_labels_and_ticks_click_edit_and_focus_params(self):
        """X/Y 轴标签与刻度都能点：弹就地输入框 + 右侧切到对应参数。"""
        ed, dock, key = self._open()
        host = ed._current_dock()
        ed._render_preview()
        QApplication.processEvents()
        cases = [
            ("xlabel", "axis_text", "xlabel", "xlabel"),
            ("ylabel", "axis_text", "ylabel", "ylabel"),
            ("xtick", "xtick", None, "x_tick_labels"),
            ("ytick", "ytick", None, "y_tick_labels"),
        ]
        for name, kind, which, field in cases:
            ed._cancel_inline_edit()
            ed._clear_prop_highlight()
            ed.props_tabs.setCurrentIndex(3)
            ed._render_preview()
            QApplication.processEvents()
            regs = ed._collect_text_regions(host)
            r = next(x for x in regs
                     if x.get("kind") == kind
                     and (which is None or x.get("which") == which))
            pix = ed.preview._pix
            x0, y0, x1, y1 = r["bbox"]
            scene = QPointF((x0 + x1) / 2 * pix.width(),
                            (1 - (y0 + y1) / 2) * pix.height())
            vp = ed.preview.mapFromScene(scene)
            QTest.mouseClick(ed.preview.viewport(),
                             Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, vp)
            QApplication.processEvents()
            self.assertTrue(ed._inline_active, f"{name} 应能就地编辑")
            self.assertEqual(ed.props_tabs.currentIndex(), 0, name)
            self.assertIn("border", ed._fields[field].styleSheet(), name)
            # 切页/滚动完成后再确认目标参数进入可视区域
            QTest.qWait(30)
            sa = ed._prop_scroll_area(ed._fields[field])
            if sa is not None:
                vp_rect = sa.viewport().rect()
                top_left = ed._fields[field].mapTo(sa.viewport(),
                                                   QPoint(0, 0))
                self.assertGreaterEqual(top_left.y(), -4, name)
                self.assertLessEqual(
                    top_left.y() + ed._fields[field].height(),
                    vp_rect.height() + 4, name)

    def test_click_text_on_preview_opens_inline_edit(self):
        ed, dock, key = self._open()
        ed._render_preview()
        QApplication.processEvents()
        # 真实鼠标点标题：打开就地输入框，回车应用
        regions = ed._collect_text_regions(self._host(ed, dock))
        title = next(r for r in regions
                     if r["kind"] == "axis_text" and r.get("which") == "title")
        pix = ed.preview._pix
        x0, y0, x1, y1 = title["bbox"]
        sx = (x0 + x1) / 2 * pix.width()
        sy = (1 - (y0 + y1) / 2) * pix.height()
        vp_pt = ed.preview.mapFromScene(QPointF(sx, sy))
        QTest.mouseClick(ed.preview.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, vp_pt)
        QApplication.processEvents()
        self.assertTrue(ed._inline_active, "点标题应打开就地输入框")
        self.assertEqual(ed._inline_edit.text(),
                         gui_state._content(self._host(ed, dock)).axes_1d.get_title())
        ed._inline_edit.setText("点击改标题")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        self.assertFalse(ed._inline_active)
        self.assertEqual(gui_state._content(self._host(ed, dock)).axes_1d.get_title(),
                         "点击改标题")
        # 点文字标注并改内容
        ed.add_text_annotation(3.0, 120.0, "旧注释")
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(self._host(ed, dock))
        note = next(r for r in regions if r["kind"] == "text")
        x0, y0, x1, y1 = note["bbox"]
        pix = ed.preview._pix
        scene_pt = QPointF((x0 + x1) / 2 * pix.width(),
                           (1 - (y0 + y1) / 2) * pix.height())
        self.assertTrue(ed._on_preview_click(scene_pt, ed.preview))
        self.assertTrue(ed._inline_active)
        ed._inline_edit.setText("新注释")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(self._host(ed, dock))["texts"][0]["text"], "新注释")
        # 点 X 刻度文字 → 写入自定义刻度文字
        ed._render_preview()
        regions = ed._collect_text_regions(self._host(ed, dock))
        tick = next(r for r in regions if r["kind"] == "xtick")
        x0, y0, x1, y1 = tick["bbox"]
        pix = ed.preview._pix
        scene_pt = QPointF((x0 + x1) / 2 * pix.width(),
                           (1 - (y0 + y1) / 2) * pix.height())
        self.assertTrue(ed._on_preview_click(scene_pt, ed.preview))
        ed._inline_edit.setText("T1")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertIn("T1", [t.get_text() for t in ax.get_xticklabels()])
        # 点图例文字 → 改曲线显示名
        leg_chk = ed._fields["legend_show"]
        leg_chk.setCurrentIndex(leg_chk.findData("on"))
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(self._host(ed, dock))
        leg = next(r for r in regions if r["kind"] == "legend_label")
        x0, y0, x1, y1 = leg["bbox"]
        pix = ed.preview._pix
        scene_pt = QPointF((x0 + x1) / 2 * pix.width(),
                           (1 - (y0 + y1) / 2) * pix.height())
        self.assertTrue(ed._on_preview_click(scene_pt, ed.preview))
        ed._inline_edit.setText("My Curve")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertIn("My Curve",
                      [t.get_text() for t in ax.get_legend().get_texts()])
        # 点峰位标签 → 改自定义峰名
        mode = ed._fields["peak_label_mode"]
        mode.setCurrentIndex(mode.findData("both"))
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(self._host(ed, dock))
        pk = next(r for r in regions if r["kind"] == "peak_label")
        x0, y0, x1, y1 = pk["bbox"]
        pix = ed.preview._pix
        scene_pt = QPointF((x0 + x1) / 2 * pix.width(),
                           (1 - (y0 + y1) / 2) * pix.height())
        self.assertTrue(ed._on_preview_click(scene_pt, ed.preview))
        ed._inline_edit.setText("PeakX")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(any(t.get_text() == "PeakX" for t in ax.texts))


    def test_boxes_and_click_geometry_edit(self):
        ed, dock, key = self._open()
        ed.add_ref_line("v", 6.5, "ref")
        ed.add_span("v", 1.2, 1.8)
        ed.add_arrow(2.0, 40.0, 4.0, 130.0, "A")
        ed.add_box(4.8, 40.0, 1.5, 60.0, "Box", "#c0392b")
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(len([p for p in ax.patches
                              if str(p.get_gid() or "").endswith("style_box")]), 1)
        self.assertEqual(len(fs.get_style(self._host(ed, dock))["boxes"]), 1)
        ed._render_preview()
        QApplication.processEvents()
        regions = ed._collect_text_regions(self._host(ed, dock))

        def _click(region, u=None, v=None):
            pix = ed.preview._pix
            if "segment" in region:
                a, b = region["segment"]
                u = (a[0] + b[0]) / 2
                v = (a[1] + b[1]) / 2
            elif "rect" in region:
                x0, y0, x1, y1 = region["rect"]
                u, v = x0, (y0 + y1) / 2
            else:
                x0, y0, x1, y1 = region["bbox"]
                u, v = (x0 + x1) / 2, (y0 + y1) / 2
            return ed._on_preview_click(
                QPointF(u * pix.width(), (1 - v) * pix.height()), ed.preview)

        # 点参考线改数值
        ref_line = next(r for r in regions if r["kind"] == "ref_line")
        self.assertTrue(_click(ref_line))
        self.assertEqual(ed._inline_edit.text(), "6.5")
        ed._inline_edit.setText("6.8")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(self._host(ed, dock))["ref_lines"][0]["value"], 6.8)
        # 点箭头改坐标
        ed._render_preview(); QApplication.processEvents()
        regions = ed._collect_text_regions(self._host(ed, dock))
        arrow = next(r for r in regions if r["kind"] == "arrow_geom")
        self.assertTrue(_click(arrow))
        ed._inline_edit.setText("2.2, 45, 4.2, 125")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        a0 = fs.get_style(self._host(ed, dock))["arrows"][0]
        self.assertEqual((a0["x0"], a0["y0"], a0["x1"], a0["y1"]),
                         (2.2, 45.0, 4.2, 125.0))
        # 点阴影边界改区间
        ed._render_preview(); QApplication.processEvents()
        regions = ed._collect_text_regions(self._host(ed, dock))
        span = next(r for r in regions if r["kind"] == "span_geom")
        self.assertTrue(_click(span))
        ed._inline_edit.setText("1.3, 1.9")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        sp = fs.get_style(self._host(ed, dock))["spans"][0]
        self.assertEqual((sp["lo"], sp["hi"]), (1.3, 1.9))
        # 点矩形框边改位置/尺寸
        ed._render_preview(); QApplication.processEvents()
        regions = ed._collect_text_regions(self._host(ed, dock))
        box_edge = next(r for r in regions if r["kind"] == "box_geom")
        self.assertTrue(_click(box_edge))
        ed._inline_edit.setText("4.6, 35, 1.8, 55")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        bx = fs.get_style(self._host(ed, dock))["boxes"][0]
        self.assertEqual((bx["x"], bx["y"], bx["w"], bx["h"]),
                         (4.6, 35.0, 1.8, 55.0))
        # 点矩形框文字改文字
        ed._render_preview(); QApplication.processEvents()
        regions = ed._collect_text_regions(self._host(ed, dock))
        box_txt = next(r for r in regions if r["kind"] == "box")
        self.assertTrue(_click(box_txt))
        ed._inline_edit.setText("New box")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(self._host(ed, dock))["boxes"][0]["text"], "New box")


    def test_batch_tile_click_edits_only_that_figure(self):
        ed, dock, key = self._open()
        ed._select_all_same_type()
        QApplication.processEvents()
        self.assertEqual(len(ed._batch_tiles), 3)
        keys = list(self.w.plot_docks.keys())
        target_key = keys[1]
        target_dock = self.w.plot_docks[target_key]
        tile = ed._batch_tiles[target_key]
        pv = tile[1]
        regions = ed._collect_text_regions(self._host_key(ed, target_key))
        title = next(r for r in regions
                     if r["kind"] == "axis_text" and r.get("which") == "title")
        pix = pv._pix
        x0, y0, x1, y1 = title["bbox"]
        scene = QPointF((x0 + x1) / 2 * pix.width(),
                        (1 - (y0 + y1) / 2) * pix.height())
        self.assertTrue(ed._on_batch_tile_click(scene, pv, target_key))
        self.assertTrue(ed._inline_active)
        ed._inline_edit.setText("Only this tile")
        ed._inline_edit.returnPressed.emit()
        QApplication.processEvents()
        self.assertEqual(
            gui_state._content(self._host_key(ed, target_key)).axes_1d.get_title(),
            "Only this tile")
        self.assertNotEqual(
            gui_state._content(self._host_key(ed, key)).axes_1d.get_title(),
            "Only this tile")
        # 仍停留在批量选择/批量网格
        self.assertIs(ed.preview_stack.currentWidget(), ed.batch_scroll)
        self.assertEqual(len(ed._valid_selection_keys), 3)


    def test_select_then_drag_handles_move_annotations(self):
        ed, dock, key = self._open()
        ed.add_text_annotation(3.0, 120.0, "Drag me")
        ed.add_arrow(2.0, 40.0, 4.0, 130.0, "Arr")
        ed.add_box(4.8, 40.0, 1.5, 60.0, "Box")
        QApplication.processEvents()
        ed._render_preview()
        QApplication.processEvents()
        pix = ed.preview._pix

        def _sel_click(region):
            if "bbox" in region:
                x0, y0, x1, y1 = region["bbox"]
                u, v = (x0 + x1) / 2, (y0 + y1) / 2
            elif "segment" in region:
                a, b = region["segment"]
                u, v = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            else:
                x0, y0, x1, y1 = region["rect"]
                u, v = x0, (y0 + y1) / 2
            return QPointF(u * pix.width(), (1 - v) * pix.height())

        # 先单击文字选中（打开输入框后取消），再拖已选中的元素
        regions = ed._collect_text_regions(self._host(ed, dock))
        note = next(r for r in regions if r["kind"] == "text")
        start = _sel_click(note)
        dest = QPointF(start.x() + 45, start.y() + 25)
        self.assertTrue(ed._on_preview_click(start, ed.preview))
        ed._cancel_inline_edit()
        self.assertIsNotNone(ed._selected_edit)
        self.assertTrue(ed.preview._overlay_items)
        old = dict(fs.get_style(self._host(ed, dock))["texts"][0])
        self.assertTrue(ed._on_preview_drag_start(start, ed.preview))
        ed._on_preview_drag_move(dest, ed.preview)
        ed._on_preview_drag_end(dest, ed.preview)
        QApplication.processEvents()
        new = fs.get_style(self._host(ed, dock))["texts"][0]
        self.assertGreater(new["x"], old["x"])
        self.assertLess(new["y"], old["y"])
        self.assertEqual(new["text"], "Drag me")
        # 箭头：选中后拖端点手柄只动该端点
        ed._render_preview(); QApplication.processEvents()
        pix = ed.preview._pix
        regions = ed._collect_text_regions(self._host(ed, dock))
        arrow = next(r for r in regions if r["kind"] == "arrow_geom")
        astart = _sel_click(arrow)
        self.assertTrue(ed._on_preview_click(astart, ed.preview))
        ed._cancel_inline_edit()
        a, b = arrow["segment"]
        p0_scene = QPointF(a[0] * pix.width(), (1 - a[1]) * pix.height())
        p0_dest = QPointF(p0_scene.x() + 30, p0_scene.y() - 20)
        old_arr = dict(fs.get_style(self._host(ed, dock))["arrows"][0])
        self.assertTrue(ed._on_preview_drag_start(p0_scene, ed.preview))
        ed._on_preview_drag_move(p0_dest, ed.preview)
        ed._on_preview_drag_end(p0_dest, ed.preview)
        QApplication.processEvents()
        new_arr = fs.get_style(self._host(ed, dock))["arrows"][0]
        self.assertNotEqual(new_arr["x0"], old_arr["x0"])
        self.assertEqual(new_arr["x1"], old_arr["x1"])
        self.assertEqual(new_arr["y1"], old_arr["y1"])
        # 矩形框：拖角点改大小
        ed._render_preview(); QApplication.processEvents()
        pix = ed.preview._pix
        regions = ed._collect_text_regions(self._host(ed, dock))
        boxr = next(r for r in regions if r["kind"] == "box_geom")
        bstart = _sel_click(boxr)
        self.assertTrue(ed._on_preview_click(bstart, ed.preview))
        ed._cancel_inline_edit()
        x0, y0, x1, y1 = boxr["rect"]
        corner_scene = QPointF(x1 * pix.width(), (1 - y1) * pix.height())
        corner_dest = QPointF(corner_scene.x() + 25,
                              corner_scene.y() - 25)
        old_box = dict(fs.get_style(self._host(ed, dock))["boxes"][0])
        self.assertTrue(ed._on_preview_drag_start(corner_scene, ed.preview))
        ed._on_preview_drag_move(corner_dest, ed.preview)
        ed._on_preview_drag_end(corner_dest, ed.preview)
        QApplication.processEvents()
        new_box = fs.get_style(self._host(ed, dock))["boxes"][0]
        self.assertGreater(new_box["w"], old_box["w"])
        self.assertGreater(new_box["h"], old_box["h"])


    def test_hkl_labels_auto_from_refine_and_editable(self):
        from types import SimpleNamespace
        # 构造一个“精修结果”挂在 refine_editor 上（只为 hkl 数据源）
        key = next(k for k in self.w.plot_docks if k.startswith("1D"))
        dock0 = self.w.plot_docks[key]
        xlim = gui_state._content(dock0).axes_1d.get_xlim()
        mid = (xlim[0] + xlim[1]) / 2
        fake_result = SimpleNamespace(
            peak_tth=np.array([mid, mid + 0.5], dtype=float),
            peak_hkl=np.array([[1, 0, 0], [0, 1, 1]], dtype=float),
            peak_intensities=np.array([100.0, 50.0]),
            peak_table_intensities=np.array([100.0, 50.0]),
            extra_peak_tth={}, extra_peak_hkl={},
            phase_label="TestPhase",
        )
        self.w.refine_editor = SimpleNamespace(
            result=fake_result, _fit_meta={"curve_key": key})
        ed, dock, key = self._open()
        style = fs.get_style(self._host(ed, dock))
        self.assertEqual(len(style["hkl_labels"]), 2)
        self.assertEqual(style["hkl_labels"][0]["label"], "(100)")
        self.assertEqual(style["hkl_labels"][0]["phase"], "TestPhase")
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        hkl_texts = [t for t in ax.texts
                     if str(t.get_gid() or "").endswith("style_hkl_label")]
        self.assertGreaterEqual(len(hkl_texts), 2)
        # 列表改文字 → 图上跟着变
        lst = ed._fields["hkl_list"]
        lst.item(0).setText("(200)")
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(any(t.get_text() == "(200)" for t in ax.texts
                            if str(t.get_gid() or "").endswith(
                                "style_hkl_label")))
        # 手动添加/更新/删除
        ed.add_hkl_label(mid + 1.0, "(111)")
        self.assertEqual(len(fs.get_style(self._host(ed, dock))["hkl_labels"]), 3)
        ed.update_hkl_label(2, mid + 1.2, "(222)")
        self.assertEqual(fs.get_style(self._host(ed, dock))["hkl_labels"][2]["label"], "(222)")
        self.assertEqual(fs.get_style(self._host(ed, dock))["hkl_labels"][2]["x"], mid + 1.2)
        ed.remove_hkl_label(2)
        self.assertEqual(len(fs.get_style(self._host(ed, dock))["hkl_labels"]), 2)
        # 取消勾选隐藏
        lst = ed._fields["hkl_list"]
        lst.item(1).setCheckState(Qt.CheckState.Unchecked)
        QApplication.processEvents()
        self.assertFalse(fs.get_style(self._host(ed, dock))["hkl_labels"][1]["show"])
        # 从数据源刷新恢复两条
        ed._refresh_hkl_from_source()
        self.assertEqual(len(fs.get_style(self._host(ed, dock))["hkl_labels"]), 2)


    def test_zoom_inset_style_and_persistence(self):
        ed, dock, key = self._open()
        chk = ed._fields["inset_show"]
        chk.setChecked(True)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        ins_axes = [a for a in ax.child_axes]
        self.assertGreaterEqual(len(ins_axes), 1, "应出现放大插图子坐标轴")
        rects = [p for p in ax.patches
                 if str(p.get_gid() or "").endswith("style_inset_rect")]
        self.assertEqual(len(rects), 1)
        ed._fields["inset_x0"].setValue(2.0)
        ed._fields["inset_x1"].setValue(3.2)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        ins = ax.child_axes[-1]
        self.assertAlmostEqual(ins.get_xlim()[0], 2.0, places=3)
        self.assertAlmostEqual(ins.get_xlim()[1], 3.2, places=3)
        # 重画后仍在
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertGreaterEqual(len(ax.child_axes), 1)
        self.assertTrue(any(str(p.get_gid() or "").endswith("style_inset_rect")
                            for p in ax.patches))
        # 关闭后移除
        chk.setChecked(False)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertEqual(
            len([p for p in ax.patches
                 if str(p.get_gid() or "").endswith("style_inset_rect")]), 0)


    def test_collage_builds_multi_panel_figure(self):
        ed, dock, key = self._open()
        keys = [k for k in self.w.plot_docks if k.startswith("1D")][:2]
        fig = ed._build_collage_figure(keys, 2, True, 0.10, img_dpi=80)
        self.assertIsNotNone(fig)
        self.assertGreaterEqual(len(fig.axes), 2)
        labels = []
        for ax in fig.axes[:2]:
            self.assertTrue(ax.images, "每个子图应嵌入一张渲染图")
            labels.extend(t.get_text() for t in ax.texts)
        self.assertIn("(a)", labels)
        self.assertIn("(b)", labels)
        # 打开拼图对话框 → 预览画布创建，关闭
        ed._open_collage_dialog()
        QApplication.processEvents()
        dlg = ed._collage_dialog
        self.assertIsNotNone(dlg)
        self.assertIsNotNone(ed._collage_state["canvas"])
        dlg.reject()
        QApplication.processEvents()


    def test_imported_refine_appearance_rebuilds_copy(self):
        """「精修图外观」改颜色/线宽要真的改画图副本，源精修图不动。"""
        from types import SimpleNamespace
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.refine_workbench import RefineWorkbench
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        from xrd_toolkit.simulation.plots import draw_fit

        class FakeRefine:
            _draw = RefineWorkbench._draw
            _draw_observed = RefineWorkbench._draw_observed
            _apply_fit_style = RefineWorkbench._apply_fit_style
            _zoom_for = RefineWorkbench._zoom_for
            _fit_hkl_text = staticmethod(RefineWorkbench._fit_hkl_text)

            def render_copy_for_workbench(self, style):
                return RefineWorkbench.render_copy_for_workbench(self, style)

            def __init__(self):
                self.fig = Figure(figsize=(5, 4))
                self._appearance = {}
                self.result = SimpleNamespace(
                    tth=np.linspace(1, 8, 80),
                    y_obs=np.ones(80) * 10, y_calc=np.ones(80) * 10,
                    background=np.ones(80) * 1, residual=np.zeros(80),
                    rwp=2.0, rp=1.5, phase_label="Main",
                    peak_tth=np.array([2.0, 5.0]),
                    peak_hkl=np.array([[1, 0, 0], [2, 0, 0]]),
                    extra_peak_tth={}, extra_peak_hkl={})
                draw_fit(self.fig, self.result, "Main")
                self.zoom_combo = SimpleNamespace(currentData=lambda: "off")
                self.resid_combo = SimpleNamespace(currentData=lambda: 1.0)
                self.yscale_combo = SimpleNamespace(
                    currentData=lambda: "linear")

        fake = FakeRefine()
        src_calc = next(ln for ln in fake.fig.axes[0].lines
                        if ln.get_label() == "Calculated")
        src_lw = src_calc.get_linewidth()
        open_external_figure(
            self.w, "external:refine", "精修图",
            lambda: fake.fig, lambda: dict(fake._appearance),
            lambda o: fake._appearance.update(o or {}),
            render_copy=lambda style: fake.render_copy_for_workbench(style))
        QApplication.processEvents()
        ed = self.w.draw_editor
        ed.refresh_documents(select_key="external:refine")
        QApplication.processEvents()
        self.assertIn("fit_calc_lw", ed._fields)
        host = ed._current_dock()
        ed._fields["fit_calc_lw"].setValue(2.4)
        cb = ed._fields["fit_calc_color"]
        idx = cb.findData("#1baf7a")
        self.assertGreaterEqual(idx, 0)
        cb.setCurrentIndex(idx)
        QApplication.processEvents()
        hax = gui_state._content(host).axes_1d
        calc = next(ln for ln in hax.lines if ln.get_label() == "Calculated")
        self.assertAlmostEqual(calc.get_linewidth(), 2.4, places=2)
        self.assertEqual(calc.get_color(), "#1baf7a")
        # 源精修图不变
        self.assertAlmostEqual(src_calc.get_linewidth(), src_lw, places=2)

    def test_external_full_style_persists_and_undoes(self):
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        from xrd_toolkit.gui.figure_appearance import apply_figure_appearance
        fig = Figure(figsize=(4, 3))
        ax = fig.add_subplot(111)
        ax.plot([0, 1], [0, 2], label="curve")
        ax.legend()
        opts = {}

        def apply(o):
            opts.clear()
            opts.update(o or {})
            apply_figure_appearance(fig, opts)

        open_external_figure(
            self.w, "external:full", "外部全样式图", lambda: fig,
            lambda: dict(opts), apply)
        QApplication.processEvents()
        ed = self.w.draw_editor
        grid = ed._fields["grid_mode"]
        grid.setCurrentIndex(grid.findData("on"))
        QApplication.processEvents()
        # 画图副本改样式；不回写外部图的 opts / 原图
        self.assertEqual(
            fs.get_style(ed._current_dock())["grid"], "on")
        self.assertNotEqual(opts.get("figure_style", {}).get("grid"), "on")
        # 基本页标题也只在副本上改
        ed._fields["title"].setText("Only Work Copy")
        ed._apply_axis_fields()
        QApplication.processEvents()
        self.assertEqual(ed._current_dock().content.axes_1d.get_title(),
                         "Only Work Copy")
        self.assertEqual(ax.get_title(), "")
        self.assertNotIn("title", opts)
        ed.add_text_annotation(0.3, 1.0, "Ext note")
        QApplication.processEvents()
        self.assertEqual(
            len(fs.get_style(ed._current_dock())["texts"]), 1)
        self.assertTrue(any(str(t.get_gid() or "").endswith("style_text")
                            for t in ed._current_dock().content.axes_1d.texts))
        self.assertFalse(any(str(t.get_gid() or "").endswith("style_text")
                             for t in ax.texts))
        # 原图按自己的外观重画不影响副本，也不重复叠加标注
        apply(opts)
        self.assertEqual(
            len([t for t in ed._current_dock().content.axes_1d.texts
                 if str(t.get_gid() or "").endswith("style_text")]), 1)
        self.assertEqual(
            len([t for t in ax.texts
                 if str(t.get_gid() or "").endswith("style_text")]), 0)
        # 撤销上一步标注修改
        ed.undo_btn.click()
        QApplication.processEvents()
        self.assertEqual(
            len(fs.get_style(ed._current_dock())["texts"]), 0)
        # 再次从同一工作台登记同一张图：画图副本修改不丢
        open_external_figure(
            self.w, "external:full", "外部全样式图", lambda: fig,
            lambda: dict(opts), apply)
        QApplication.processEvents()
        ed = self.w.draw_editor
        host = ed._current_dock()
        self.assertEqual(fs.get_style(host)["grid"], "on")
        self.assertEqual(len(fs.get_style(host)["texts"]), 0)
        self.assertEqual(opts, {})
        # 恢复默认清空副本样式
        ed.reset_btn.click()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(ed._current_dock())["grid"], "default")
        self.assertEqual(fs.get_style(ed._current_dock())["texts"], [])


    def test_saveable_calib_mask_wh_enter_workbench(self):
        from types import SimpleNamespace
        from matplotlib.figure import Figure
        ed, dock, key = self._open()

        def _fig():
            fig = Figure(figsize=(4, 3))
            ax = fig.add_subplot(111)
            ax.plot([0, 1], [0, 1])
            return fig

        # 校准图（不进 plot_docks，但有保存图片按钮）
        calib_fig = _fig()
        self.w.calib_dock = SimpleNamespace(
            content=SimpleNamespace(figure=calib_fig, axes_1d=None))
        self.w.calib_appearance = {}
        # 掩膜画布
        mask_fig = _fig()
        applied = {"mask": 0}

        def _mask_apply():
            applied["mask"] += 1

        self.w.mask_editor = SimpleNamespace(
            image=object(), fig=mask_fig, _figure_appearance={},
            _apply_figure_appearance=_mask_apply,
            canvas=SimpleNamespace(draw_idle=lambda: None))
        # W-H 预览弹窗
        wh_fig = _fig()
        self.w._wh_dialog = SimpleNamespace(
            _fig=wh_fig, _wh_appearance={})
        ed.refresh_documents()
        QApplication.processEvents()
        for k in ("external:calib", "external:mask", "external:wh"):
            self.assertIn(k, ed._external, f"{k} 应自动进入转入图")
            self.assertIsNotNone(ed._find_item(k))
        # 校准图也能用统一样式面板并加标注（只改画图副本）
        ed.refresh_documents(select_key="external:calib")
        QApplication.processEvents()
        self.assertEqual(ed.props_tabs.count(), 4)
        ed.add_text_annotation(0.3, 1.0, "Calib note")
        QApplication.processEvents()
        self.assertEqual(
            len(fs.get_style(ed._current_dock())["texts"]), 1)
        self.assertFalse(any(t.get_text() == "Calib note"
                             for t in calib_fig.axes[0].texts))
        # 掩膜图样式只改画图副本，不回写掩膜画布
        ed.refresh_documents(select_key="external:mask")
        QApplication.processEvents()
        ed.add_box(0.1, 0.1, 0.3, 0.3, "Mask box")
        QApplication.processEvents()
        self.assertEqual(applied["mask"], 0)
        self.assertEqual(
            len(fs.get_style(ed._current_dock())["boxes"]), 1)
        # W-H 图样式面板可应用到副本，原弹窗图不动
        ed.refresh_documents(select_key="external:wh")
        QApplication.processEvents()
        ed.add_text_annotation(0.5, 0.5, "WH note")
        QApplication.processEvents()
        self.assertEqual(
            len(fs.get_style(ed._current_dock())["texts"]), 1)
        self.assertTrue(any(t.get_text() == "WH note"
                            for t in ed._current_dock().content.axes_1d.texts))
        self.assertFalse(any(t.get_text() == "WH note"
                             for t in wh_fig.axes[0].texts))


    def test_phase_and_fit_style_groups(self):
        from pathlib import Path as _Path
        from types import SimpleNamespace
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import open_external_figure

        # 物相图：专用参考棒线样式控件
        pfig = Figure(figsize=(4, 3))
        pax = pfig.add_subplot(111)
        pax.plot([1, 2, 3], [1, 2, 1])
        row = SimpleNamespace(
            path=_Path("/tmp/TestPhase.cif"), refined_tth=None,
            score=0.95, coverage=0.9, purity=0.9, scale=1.0,
            zero_deg=0.0, tth=np.array([1.5, 2.5]),
            intensity=np.array([1.0, 0.6]))
        from PySide6.QtWidgets import QComboBox
        pcombo = QComboBox()
        pcombo.addItem("Sample A", "1D|a")
        pcombo.addItem("Sample B", "1D|b")
        pcombo.setCurrentIndex(0)
        self.w.phase_editor = SimpleNamespace(
            rows=[row], _selected_rows=lambda: [row], curve_combo=pcombo)
        popts = {}
        open_external_figure(
            self.w, "external:phase", "物相筛选图", lambda: pfig,
            lambda: dict(popts), lambda o: popts.update(o or {}))
        QApplication.processEvents()
        ed = self.w.draw_editor
        self.assertIn("phase_obs_lw", ed._fields)
        ed._fields["phase_obs_lw"].setValue(2.2)
        ed._fields["phase_stick_h"].setValue(0.75)
        ed._fields["phase_show_hkl"].setChecked(True)
        QApplication.processEvents()
        pc = fs.get_style(ed._current_dock())["phase"]
        self.assertAlmostEqual(pc["obs_lw"], 2.2, places=2)
        self.assertAlmostEqual(pc["stick_height"], 0.75, places=2)
        self.assertTrue(pc["show_hkl"])
        # 各相显示列表：取消勾选 + 改标签 + 改颜色
        plist = ed._fields["phase_list"]
        self.assertEqual(plist.count(), 1)
        plist.item(0).setText("LMFP (PDF 01)")
        plist.item(0).setCheckState(Qt.CheckState.Unchecked)
        QApplication.processEvents()
        key = str(row.path)
        entry = fs.get_style(ed._current_dock())["phase"]["phases"][key]
        self.assertEqual(entry["label"], "LMFP (PDF 01)")
        self.assertFalse(entry["show"])
        # 堆叠模式 + 堆叠样品列表（勾选、双击改样品标注）
        mode = ed._fields["phase_mode"]
        mode.setCurrentIndex(mode.findData("stack"))
        QApplication.processEvents()
        self.assertEqual(fs.get_style(ed._current_dock())["phase"]["mode"],
                         "stack")
        slist = ed._fields["phase_stack_list"]
        self.assertEqual(slist.count(), 2)
        slist.item(1).setCheckState(Qt.CheckState.Checked)
        slist.item(1).setText("222")
        QApplication.processEvents()
        pc2 = fs.get_style(ed._current_dock())["phase"]
        self.assertEqual(list(pc2["stack_keys"]), ["1D|a", "1D|b"])
        self.assertEqual(pc2["stack_labels"]["1D|b"], "222")

        # 精修图：专用控件 + 实际画图样式/ hkl 标注
        rfig = Figure(figsize=(4, 3))
        rax = rfig.add_subplot(111)
        rax.plot([1, 2], [1, 2])
        ropts = {}
        open_external_figure(
            self.w, "external:refine", "精修图", lambda: rfig,
            lambda: dict(ropts), lambda o: ropts.update(o or {}))
        QApplication.processEvents()
        self.assertIn("fit_obs_color", ed._fields)
        ed._fields["fit_calc_lw"].setValue(2.0)
        ed._fields["fit_show_hkl"].setChecked(True)
        QApplication.processEvents()
        fcfg = fs.get_style(ed._current_dock())["fit"]
        self.assertAlmostEqual(fcfg["calc_lw"], 2.0, places=2)
        self.assertTrue(fcfg["show_hkl"])

        # _apply_fit_style 真正改主图颜色、差值颜色并写 Bragg hkl 标签
        from xrd_toolkit.gui.refine_workbench import RefineWorkbench
        from xrd_toolkit.simulation.plots import draw_fit
        res = SimpleNamespace(
            tth=np.linspace(1, 8, 80),
            y_obs=np.ones(80) * 10, y_calc=np.ones(80) * 10,
            background=np.ones(80) * 1, residual=np.zeros(80),
            rwp=2.0, rp=1.5, phase_label="Main",
            peak_tth=np.array([2.0, 5.0]),
            peak_hkl=np.array([[1, 0, 0], [2, 0, 0]]),
            extra_peak_tth={"Al": np.array([4.0])},
            extra_peak_hkl={"Al": np.array([[1, 1, 1]])})
        ff = Figure(figsize=(5, 4))
        draw_fit(ff, res, "Main")
        fake_self = SimpleNamespace(
            fig=ff, _appearance={"figure_style": {"fit": {
                "obs_color": "#ff0000", "calc_color": "#00aa00",
                "calc_lw": 2.4, "diff_color": "#aa00aa",
                "show_hkl": True, "hkl_font": 8.0}}})
        RefineWorkbench._apply_fit_style(fake_self, res)
        main_lines = {ln.get_label(): ln for ln in ff.axes[0].get_lines()}
        self.assertEqual(main_lines["Calculated"].get_color(), "#00aa00")
        self.assertAlmostEqual(main_lines["Calculated"].get_linewidth(),
                               2.4, places=2)
        self.assertEqual(ff.axes[1].get_lines()[1].get_color(), "#aa00aa")
        guides = [ln for ln in ff.axes[0].get_lines()
                  if str(ln.get_gid() or "") == "fit_range_guide"]
        self.assertEqual(len(guides), 2)
        leg = ff.axes[0].get_legend()
        self.assertIsNotNone(leg)
        leg_texts = [t.get_text() for t in leg.get_texts()]
        self.assertIn("Difference", leg_texts)
        self.assertIn("Main", leg_texts)
        hkl_texts = [t.get_text() for t in ff.axes[2].texts]
        self.assertIn("(100)", hkl_texts)
        self.assertIn("(200)", hkl_texts)
        self.assertIn("(111)", hkl_texts)

    def test_insitu_batch_views_selectable_and_editable(self):
        from types import SimpleNamespace
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import PlotWorkbench
        ed, dock, key = self._open()
        figs = []
        for i in range(5):
            fig = Figure(figsize=(4, 3))
            fig.add_subplot(111).plot([0, 1], [i, i + 1])
            figs.append(fig)
        calls = {"n": 0}

        def _redraw():
            calls["n"] += 1

        fake = SimpleNamespace(
            fig=figs[0], summary_fig=figs[1], fit_fig=figs[2],
            mi_fig=figs[3], structure_fig=figs[4],
            _appearances=[{} for _ in range(5)],
            view_tabs=SimpleNamespace(tabText=lambda i: f"视图{i}"),
            _draw_trends=_redraw, _draw_summary=_redraw, _draw_fit=_redraw,
            _draw_model_independent=_redraw, _draw_structure=_redraw,
            _set_status=lambda _s: None)
        self.w.insitu_editor = fake
        ed.refresh_documents()
        QApplication.processEvents()
        keys = [f"external:insitu:{i}" for i in range(5)]
        for k in keys:
            self.assertIn(k, ed._external)
            self.assertIsNotNone(ed._find_item(k))
        # 逐个可选，且改样式会触发对应批量视图重画
        for k in keys:
            ed.refresh_documents(select_key=k)
            QApplication.processEvents()
            self.assertEqual(ed._current_key, k)
            self.assertEqual(ed.props_tabs.count(), 4)
        ed.refresh_documents(select_key="external:insitu:2")
        QApplication.processEvents()
        ed.add_text_annotation(0.5, 0.5, "Batch view note")
        QApplication.processEvents()
        # 原位批处理视图不因画图工作台编辑而被回写重画
        self.assertEqual(calls["n"], 0)
        self.assertEqual(
            len(fs.get_style(ed._current_dock())["texts"]), 1)
        self.assertFalse(any(t.get_text() == "Batch view note"
                             for t in figs[2].axes[0].texts))


    def test_spine_visibility_and_builtin_publication_templates(self):
        ed, dock, key = self._open()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        # 顶刊风默认只留左/下边框：上/右默认隐藏
        self.assertFalse(ax.spines["top"].get_visible())
        self.assertFalse(ax.spines["right"].get_visible())
        ed._fields["spine_top"].setChecked(True)
        ed._fields["spine_right"].setChecked(True)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertTrue(ax.spines["top"].get_visible())
        self.assertTrue(ax.spines["right"].get_visible())
        self.assertTrue(fs.get_style(self._host(ed, dock))["spine_top"])
        # 再关掉上/右框：重画后保持隐藏
        ed._fields["spine_top"].setChecked(False)
        ed._fields["spine_right"].setChecked(False)
        QApplication.processEvents()
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(ax.spines["top"].get_visible())
        self.assertFalse(ax.spines["right"].get_visible())
        self.assertFalse(fs.get_style(self._host(ed, dock))["spine_top"])
        ed._rebuild_work_host(self._host(ed, dock))
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(ax.spines["top"].get_visible())
        # 内置简洁无框风格：无上/右框、无网格、朝外刻度、Arial 8pt
        combo = ed._fields["template_combo"]
        nat = combo.findData("内置 · 简洁无框风格")
        self.assertGreaterEqual(nat, 0)
        self.assertTrue(ed._apply_template("内置 · 简洁无框风格"))
        QApplication.processEvents()
        st = fs.get_style(self._host(ed, dock))
        self.assertEqual(st["font_family"], "Arial")
        self.assertEqual(st["tick_direction"], "out")
        self.assertEqual(st["grid"], "off")
        self.assertFalse(st["spine_top"])
        self.assertFalse(st["legend_frame"])
        ax = gui_state._content(self._host(ed, dock)).axes_1d
        self.assertFalse(ax.spines["top"].get_visible())
        # 内置经典方框风格：四边框、朝内刻度
        self.assertTrue(ed._apply_template("内置 · 经典方框风格"))
        QApplication.processEvents()
        st = fs.get_style(self._host(ed, dock))
        self.assertEqual(st["tick_direction"], "in")
        self.assertTrue(st["spine_top"])
        self.assertTrue(gui_state._content(self._host(ed, dock)).axes_1d.spines["top"].get_visible())
        # 内置模板不可删除
        self.assertFalse(ed._delete_template("内置 · 简洁无框风格"))


    def test_builtin_template_combo_defaults_and_not_blank(self):
        ed, dock, key = self._open()
        combo = ed._fields["template_combo"]
        self.assertGreater(combo.count(), 0)
        self.assertEqual(combo.currentIndex(), 0)
        self.assertTrue(combo.currentText().startswith("内置 · "))
        self.assertTrue(ed._fields["template_apply_btn"].isEnabled())
        self.assertFalse(ed._fields["template_del_btn"].isEnabled())
        # 切到另一个内置模板：仍不可删除，也不是分隔符空项
        idx = combo.findData("内置 · 经典方框风格")
        self.assertGreaterEqual(idx, 0)
        combo.setCurrentIndex(idx)
        QApplication.processEvents()
        self.assertEqual(combo.currentText(), "内置 · 经典方框风格")
        self.assertFalse(ed._fields["template_del_btn"].isEnabled())


    def test_panel_toolbar_entry_goes_to_transferred_group(self):
        ed, dock, key = self._open()
        # 模拟从 1D 面板标题栏小工具栏点 [画图工作台]
        content = gui_state._content(dock)
        content.toolbar._actions["plot_workbench"].trigger()
        QApplication.processEvents()
        self.assertIn(key, ed._transferred_panel_keys)
        item = ed._find_item(key)
        self.assertIsNotNone(item)
        self.assertTrue(item.parent().text(0).startswith("转入图"))
        self.assertEqual(ed._doc_groups.get(key), "sent")
        # 列表里只出现一次，且数量与图总数一致
        self.assertEqual(len(ed._doc_items), len(self.w.plot_docks))

    def test_preview_high_dpi_and_wheel_step_is_small(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        ed, dock, key = self._open()
        ed._render_preview()
        QApplication.processEvents()
        self.assertIsNotNone(ed.preview._pix)
        w0 = ed.preview._pix.width()
        # 顶部放大/缩小/适应不再被固定高度裁切
        for btn in (ed.preview_zoom_in_btn, ed.preview_zoom_out_btn,
                    ed.preview_fit_btn):
            self.assertGreaterEqual(btn.height(), btn.sizeHint().height() - 1)
        before = ed.preview.transform().m11()
        ev = QWheelEvent(
            QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
            QPoint(0, 120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False)
        ed.preview.wheelEvent(ev)
        QApplication.processEvents()
        after = ed.preview.transform().m11()
        self.assertAlmostEqual(after / before, 1.05, places=2)
        # 放大后重绘时自动提高预览渲染 dpi（清晰度不再马赛克）
        ed.preview._fit_mode = False
        ed.preview.scale(2.0, 2.0)
        ed._render_preview()
        QApplication.processEvents()
        self.assertGreater(ed.preview._pix.width(), w0)

    def test_refine_and_phase_use_dedicated_controls_only(self):
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        from PySide6.QtGui import QColor
        fig = Figure(figsize=(4, 3))
        ax = fig.add_subplot(111)
        ax.plot([0, 1], [0, 1])
        opts = {}
        open_external_figure(
            self.w, "external:phase", "物相筛选图", lambda: fig,
            lambda: dict(opts), lambda o: opts.update(o or {}))
        QApplication.processEvents()
        ed = self.w.draw_editor
        self.assertNotIn("series_target", ed._fields,
                         "物相专用图不应再有通用曲线样式（避免冲突）")
        # 手机般的浅/深预设 + 自定义颜色入口
        combo = ed._fields["phase_obs_color"]
        self.assertGreaterEqual(combo.count(), 20)
        self.assertGreaterEqual(combo.findData("__custom__"), 0)
        self.assertGreaterEqual(combo.findData("#6b9bd6"), 0)  # 浅蓝
        with mock.patch("xrd_toolkit.gui.plot_workbench.QColorDialog.getColor",
                        return_value=QColor("#123456")):
            combo.setCurrentIndex(combo.findData("__custom__"))
        QApplication.processEvents()
        self.assertEqual(fs.get_style(ed._current_dock())["phase"]
                         ["obs_color"], "#123456")
        # 精修图：无通用曲线样式、无通用峰顶 hkl 组
        rfig = Figure(figsize=(4, 3))
        rax = rfig.add_subplot(111)
        rax.plot([0, 1], [0, 1])
        ropts = {}
        open_external_figure(
            self.w, "external:refine", "精修图", lambda: rfig,
            lambda: dict(ropts), lambda o: ropts.update(o or {}))
        QApplication.processEvents()
        self.assertNotIn("series_target", ed._fields)
        self.assertNotIn("hkl_list", ed._fields)
        self.assertIsNone(fs.get_style(ed._current_dock())["hkl_labels"])
        self.assertIn("fit_calc_color", ed._fields)

    def test_phase_curve_drag_adjusts_stack_offset(self):
        from matplotlib.figure import Figure
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        fig = Figure(figsize=(4, 3))
        ax = fig.add_subplot(111)
        ln, = ax.plot([1.0, 2.0, 3.0], [0.0, 1.0, 0.0])
        ln._xrd_phase_curve = "1D|a"
        ax.set_xlim(1.0, 3.0)
        ax.set_ylim(-0.2, 1.2)
        opts = {}
        open_external_figure(
            self.w, "external:phase", "物相筛选图", lambda: fig,
            lambda: dict(opts), lambda o: opts.update(o or {}))
        QApplication.processEvents()
        ed = self.w.draw_editor
        ed._render_preview()
        QApplication.processEvents()
        dock = ed._current_dock()
        regions = ed._collect_text_regions(self._host(ed, dock))
        reg = next(r for r in regions if r["kind"] == "phase_curve")
        pix = ed.preview._pix
        u, v = reg["polyline"][1]
        p0 = QPointF(u * pix.width(), (1 - v) * pix.height())
        self.assertTrue(ed._on_preview_click(p0, ed.preview))
        self.assertFalse(ed._inline_active)
        self.assertEqual(ed.props_tabs.currentIndex(), 1)
        self.assertIn("border", ed._fields["phase_mode"].styleSheet())
        p1 = QPointF(p0.x(), p0.y() - 40)
        self.assertTrue(ed._on_preview_drag_start(p0, ed.preview))
        ed._on_preview_drag_move(p1, ed.preview)
        ed._on_preview_drag_end(p1, ed.preview)
        QApplication.processEvents()
        offs = fs.get_style(self._host(ed, dock))["phase"]["stack_offsets"]
        self.assertGreater(offs.get("1D|a", 0.0), 0.0)

    def _click_and_drag_region(self, ed, region, dx, dy):
        """单击选中 region 再拖动 (dx, dy) 场景像素。"""
        pix = ed.preview._pix
        x0, y0, x1, y1 = region["bbox"]
        sx = (x0 + x1) / 2.0 * pix.width()
        sy = (1.0 - (y0 + y1) / 2.0) * pix.height()
        start = QPointF(sx, sy)
        dest = QPointF(sx + dx, sy + dy)
        self.assertTrue(ed._on_preview_click(start, ed.preview))
        if ed._inline_active:
            ed._cancel_inline_edit()
        self.assertIsNotNone(ed._selected_edit)
        self.assertTrue(ed._on_preview_drag_start(start, ed.preview))
        ed._on_preview_drag_move(dest, ed.preview)
        ed._on_preview_drag_end(dest, ed.preview)
        QApplication.processEvents()

    def test_text_drag_title_axes_legend_peak_and_hkl(self):
        ed, dock, key = self._open()
        src_style = deepcopy(getattr(dock, "figure_style", None) or {})
        # 标题：类 PPT 拖动 → 写入点偏移，重建后保留，源图不动
        ed._render_preview()
        regions = ed._collect_text_regions(ed._current_dock())
        title = next(r for r in regions
                     if r["kind"] == "axis_text"
                     and r.get("which") == "title")
        self._click_and_drag_region(ed, title, 36, 24)
        host = self._host(ed, dock)
        off = fs.get_style(host)["title_offset"]
        self.assertIsNotNone(off)
        self.assertGreater(off[0], 0)
        self.assertLess(off[1], 0)
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["title_offset"], off)
        ax = gui_state._content(host).axes_1d
        self.assertTrue(hasattr(ax.title, "_xrd_base_transform"))
        self.assertIsNot(ax.title.get_transform(),
                          ax.title._xrd_base_transform)
        self.assertNotIn("title_offset",
                         (getattr(dock, "figure_style", None) or {}))
        # Y 轴标签拖动
        ed._render_preview()
        regions = ed._collect_text_regions(host)
        ylab = next(r for r in regions
                    if r["kind"] == "axis_text"
                    and r.get("which") == "ylabel")
        self._click_and_drag_region(ed, ylab, -30, 0)
        self.assertIsNotNone(fs.get_style(host)["ylabel_offset"])
        # 图例：打开图例后拖动 → legend_anchor
        show = ed._fields["legend_show"]
        show.setCurrentIndex(show.findData("on"))
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(host)
        leg = next(r for r in regions if r["kind"] == "legend_label")
        before_anchor = leg.get("legend_anchor")
        self.assertIsNotNone(before_anchor)
        self._click_and_drag_region(ed, leg, -28, 20)
        anchor = fs.get_style(host)["legend_anchor"]
        self.assertIsNotNone(anchor)
        self.assertLess(anchor[0], before_anchor[0])
        self.assertLess(anchor[1], before_anchor[1])
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["legend_anchor"], anchor)
        ax = gui_state._content(host).axes_1d
        leg2 = ax.get_legend()
        self.assertIsNotNone(leg2)
        self.assertTrue(leg2.get_texts()[0].get_text())
        # 峰位标签：拖动 → pos 覆盖；改文字不丢位置
        mode = ed._fields["peak_label_mode"]
        mode.setCurrentIndex(mode.findData("both"))
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(host)
        pk = next(r for r in regions if r["kind"] == "peak_label")
        pkey = pk["peak_key"]
        self._click_and_drag_region(ed, pk, 22, -16)
        host = self._host(ed, dock)
        ov = fs.get_style(host)["peak_label_overrides"][pkey]
        self.assertIn("pos", ov)
        self.assertEqual(ov["pos"], fs.get_style(host)[
            "peak_label_overrides"][pkey]["pos"])
        pos_after_drag = list(ov["pos"])
        plist = ed._fields["peak_label_list"]
        for i in range(plist.count()):
            if plist.item(i).data(Qt.ItemDataRole.UserRole) == pkey:
                plist.item(i).setText("Dragged peak")
                break
        QApplication.processEvents()
        self.assertEqual(
            list(fs.get_style(host)["peak_label_overrides"][pkey]["pos"]),
            pos_after_drag, "改峰位标签文字不应把拖过的位置冲掉")
        # 晶面指数：拖动 → pos 覆盖
        ax = gui_state._content(host).axes_1d
        xlim = ax.get_xlim()
        mid = (xlim[0] + xlim[1]) / 2.0
        ed.add_hkl_label(mid, "(111)")
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(host)
        hk = next(r for r in regions if r["kind"] == "hkl_label")
        self._click_and_drag_region(ed, hk, 26, -18)
        host = self._host(ed, dock)
        hkl_items = fs.get_style(host)["hkl_labels"]
        self.assertIn("pos", hkl_items[-1])
        # 重建副本后峰位/晶面标注仍在拖到的位置
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        st = fs.get_style(host)
        ax = gui_state._content(host).axes_1d
        pk_txt = next(t for t in ax.texts
                      if getattr(t, "_xrd_edit", None) == ("peak", pkey))
        self.assertEqual(
            tuple(round(float(v), 6) for v in pk_txt.get_position()),
            tuple(round(float(v), 6)
                  for v in st["peak_label_overrides"][pkey]["pos"]))
        hk_idx = len(st["hkl_labels"]) - 1
        hk_txt = next(t for t in ax.texts
                      if getattr(t, "_xrd_edit", None)
                      == ("hkl_label", hk_idx))
        self.assertEqual(
            tuple(round(float(v), 6) for v in hk_txt.get_position()),
            tuple(round(float(v), 6)
                  for v in st["hkl_labels"][hk_idx]["pos"]))
        # 源图样式完全未被污染
        self.assertEqual(getattr(dock, "figure_style", None) or {},
                         src_style)

    def test_workbench_edit_excludes_panel_from_analysis_inputs(self):
        from types import SimpleNamespace
        from xrd_toolkit.gui.phase_workbench import PhaseWorkbench
        from xrd_toolkit.gui.refine_workbench import RefineWorkbench
        ed, dock, key = self._open()
        # 先确认未改时可被物相/精修选中
        phase = PhaseWorkbench(self.w)
        refine = RefineWorkbench(self.w)
        phase.refresh_curves()
        refine.refresh_curves()
        data_phase = lambda: [phase.curve_combo.itemData(
            i) for i in range(phase.curve_combo.count())]
        data_ref = lambda: [refine.curve_combo.itemData(
            i) for i in range(refine.curve_combo.count())]
        self.assertIn(key, data_phase())
        self.assertIn(key, data_ref())
        # 在画图工作台改一个显示样式 → 该图不再进入分析输入
        ed._fields["title_size"].setValue(14.0)
        QApplication.processEvents()
        self.assertIn(key, self.w._workbench_modified_panel_keys)
        phase.refresh_curves()
        refine.refresh_curves()
        self.assertNotIn(key, data_phase())
        self.assertNotIn(key, data_ref())
        # 其他未改动的 1D 图仍在列表里
        other = [k for k in self.w.plot_docks if k.startswith("1D")
                 and k != key]
        self.assertTrue(any(k in data_phase() for k in other))
        self.assertTrue(any(k in data_ref() for k in other))
        for obj in (phase, refine):
            try:
                obj.deleteLater()
            except Exception:
                pass

    def _click_preview_region(self, ed, region):
        pix = ed.preview._pix
        if "bbox" in region:
            x0, y0, x1, y1 = region["bbox"]
            sx = (x0 + x1) / 2.0 * pix.width()
            sy = (1.0 - (y0 + y1) / 2.0) * pix.height()
        elif "polyline" in region:
            pts = region["polyline"]
            u, v = pts[len(pts) // 2]
            sx = u * pix.width()
            sy = (1.0 - v) * pix.height()
        elif "segment" in region:
            a, b = region["segment"]
            sx = (a[0] + b[0]) / 2.0 * pix.width()
            sy = (1.0 - (a[1] + b[1]) / 2.0) * pix.height()
        else:
            x0, y0, x1, y1 = region["rect"]
            sx = x0 * pix.width()
            sy = (1.0 - (y0 + y1) / 2.0) * pix.height()
        return ed._on_preview_click(QPointF(sx, sy), ed.preview)

    def test_ppt_style_direct_drag_legend_box_and_box_interior(self):
        """不用先点选，按住图例框/矩形框就能直接拖（像 PPT）。"""
        ed, dock, key = self._open()
        host = ed._current_dock()
        show = ed._fields["legend_show"]
        show.setCurrentIndex(show.findData("on"))
        QApplication.processEvents()
        ed._render_preview()
        QApplication.processEvents()
        regions = ed._collect_text_regions(host)
        lb = next(r for r in regions if r["kind"] == "legend_box")
        self.assertIsNotNone(lb.get("legend_anchor"))
        before_anchor = list(lb["legend_anchor"])
        # 选图例框内、避开文字 bbox 的空白边距点
        label_boxes = [r["bbox"] for r in regions
                       if r["kind"] == "legend_label"]
        x0, y0, x1, y1 = lb["bbox"]
        cand = None
        for u, v in ((x0 + 0.004, y1 - 0.004),
                     (x1 - 0.004, y0 + 0.004),
                     (x0 + 0.004, (y0 + y1) / 2),
                     ((x0 + x1) / 2, y1 - 0.004)):
            if not any(b[0] <= u <= b[2] and b[1] <= v <= b[3]
                       for b in label_boxes):
                cand = (u, v)
                break
        self.assertIsNotNone(cand, "图例框内应有可拖的空白边距")
        pix = ed.preview._pix
        start = QPointF(cand[0] * pix.width(),
                        (1 - cand[1]) * pix.height())
        dest = QPointF(start.x() - 30, start.y() + 20)
        ed._selected_edit = None
        self.assertTrue(ed._on_preview_drag_start(start, ed.preview),
                        "按在图例框空白处应直接开始拖动")
        ed._on_preview_drag_move(dest, ed.preview)
        ed._on_preview_drag_end(dest, ed.preview)
        QApplication.processEvents()
        anchor = fs.get_style(host)["legend_anchor"]
        self.assertIsNotNone(anchor)
        self.assertNotEqual(anchor, before_anchor)
        self.assertLess(anchor[0], before_anchor[0])
        self.assertLess(anchor[1], before_anchor[1])
        # 矩形框：直接按住框内（不先选中）拖动整体
        ed.add_box(2.0, 40.0, 1.5, 60.0, "Box drag")
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(host)
        br = next(r for r in regions if r["kind"] == "box_geom")
        bx0, by0, bx1, by1 = br["rect"]
        pix = ed.preview._pix
        start = QPointF((bx0 + bx1) / 2 * pix.width(),
                        (1 - (by0 + by1) / 2) * pix.height())
        dest = QPointF(start.x() + 26, start.y() - 18)
        old = dict(fs.get_style(host)["boxes"][0])
        ed._selected_edit = None
        self.assertTrue(ed._on_preview_drag_start(start, ed.preview))
        ed._on_preview_drag_move(dest, ed.preview)
        ed._on_preview_drag_end(dest, ed.preview)
        QApplication.processEvents()
        new = fs.get_style(host)["boxes"][0]
        self.assertGreater(float(new["x"]), float(old["x"]))
        self.assertGreater(float(new["y"]), float(old["y"]))
        # 真鼠标按下→移动→松手也能直接拖标题（不弹就地输入框）
        ed.add_text_annotation(3.0, 120.0, "DragMe")
        QApplication.processEvents()
        ed._render_preview()
        regions = ed._collect_text_regions(host)
        note = next(r for r in regions if r["kind"] == "text")
        x0, y0, x1, y1 = note["bbox"]
        pix = ed.preview._pix
        p0 = ed.preview.mapFromScene(QPointF(
            (x0 + x1) / 2 * pix.width(),
            (1 - (y0 + y1) / 2) * pix.height()))
        p1 = p0 + QPoint(28, -16)
        ed._selected_edit = None
        QTest.mousePress(ed.preview.viewport(),
                         Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, p0)
        QTest.mouseMove(ed.preview.viewport(), p1)
        QTest.mouseRelease(ed.preview.viewport(),
                           Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, p1)
        QApplication.processEvents()
        self.assertFalse(ed._inline_active,
                         "拖过阈值应直接移动，不弹就地输入框")
        moved = fs.get_style(host)["texts"][-1]
        self.assertGreater(float(moved["x"]), 3.0)

    def test_preview_click_focuses_matching_property_control(self):
        ed, dock, key = self._open()
        host = ed._current_dock()
        self.assertEqual(ed.props_tabs.count(), 4)
        ed._render_preview()
        QApplication.processEvents()

        def region_of(kind, **meta):
            for r in ed._collect_text_regions(host):
                if r.get("kind") != kind:
                    continue
                if all(r.get(k) == v for k, v in meta.items()):
                    return r
            self.fail(f"找不到区域：{kind} {meta}")

        # 标题 → 基本页，标题输入框高亮，且不抢走就地编辑框焦点
        title = region_of("axis_text", which="title")
        self.assertTrue(self._click_preview_region(ed, title))
        self.assertEqual(ed.props_tabs.currentIndex(), 0)
        self.assertIn("border", ed._fields["title"].styleSheet())
        self.assertIn("border", ed._prop_group_box(
            ed._fields["title"]).styleSheet())
        self.assertTrue(ed._inline_active)
        ed._cancel_inline_edit()
        ed._clear_prop_highlight()
        self.assertEqual(ed._fields["title"].styleSheet(), "")

        # Y 轴标签 → 基本页，Y 轴标签输入框
        ed.props_tabs.setCurrentIndex(2)
        ylab = region_of("axis_text", which="ylabel")
        self.assertTrue(self._click_preview_region(ed, ylab))
        self.assertEqual(ed.props_tabs.currentIndex(), 0)
        self.assertIn("border", ed._fields["ylabel"].styleSheet())
        ed._cancel_inline_edit()

        # X 刻度文字 → 基本页，X 刻度文字输入框
        ed.props_tabs.setCurrentIndex(2)
        xt = region_of("xtick")
        self.assertTrue(self._click_preview_region(ed, xt))
        self.assertEqual(ed.props_tabs.currentIndex(), 0)
        self.assertIn("border", ed._fields["x_tick_labels"].styleSheet())
        ed._cancel_inline_edit()

        # 图例文字 → 样式页，曲线显示名高亮并选中该曲线
        show = ed._fields["legend_show"]
        show.setCurrentIndex(show.findData("on"))
        QApplication.processEvents()
        ed._render_preview()
        QApplication.processEvents()
        leg = region_of("legend_label")
        ed.props_tabs.setCurrentIndex(0)
        self.assertTrue(self._click_preview_region(ed, leg))
        self.assertEqual(ed.props_tabs.currentIndex(), 1)
        self.assertEqual(ed._fields["series_target"].currentData(),
                         leg["legend_base"])
        self.assertIn("border", ed._fields["series_label"].styleSheet())
        ed._cancel_inline_edit()
        show.setCurrentIndex(show.findData("off"))
        QApplication.processEvents()

        # 曲线本体 → 样式页，曲线「应用到」下拉选中该条并高亮
        ed._render_preview()
        QApplication.processEvents()
        curve = region_of("series")
        ed.props_tabs.setCurrentIndex(0)
        self.assertTrue(self._click_preview_region(ed, curve))
        self.assertFalse(ed._inline_active)
        self.assertEqual(ed.props_tabs.currentIndex(), 1)
        self.assertEqual(ed._fields["series_target"].currentData(),
                         curve["series_base"])
        self.assertIn("border",
                      ed._fields["series_target"].styleSheet())
        self.assertIn("已选中曲线", ed.status_label.text())

        # 图内文字 / 参考线 / 阴影 / 箭头 / 矩形框 / 峰位 / hkl → 标注页
        ax = gui_state._content(host).axes_1d
        xlo, xhi = ax.get_xlim()
        ylo, yhi = ax.get_ylim()
        xw = float(xhi - xlo)
        yh = float(yhi - ylo)
        ed.add_ref_line("v", xlo + 0.86 * xw, "RefDir")
        ed.add_span("v", xlo + 0.89 * xw, xlo + 0.96 * xw)
        ed.add_text_annotation(xlo + 0.06 * xw, ylo + 0.72 * yh,
                               "ClickText")
        ed.add_arrow(xlo + 0.20 * xw, ylo + 0.18 * yh,
                     xlo + 0.34 * xw, ylo + 0.48 * yh, "ArrowTxt")
        ed.add_box(xlo + 0.54 * xw, ylo + 0.55 * yh, 0.10 * xw,
                   0.24 * yh, "BoxTxt")
        mode = ed._fields["peak_label_mode"]
        mode.setCurrentIndex(mode.findData("both"))
        QApplication.processEvents()
        ed.add_hkl_label(xlo + 0.55 * xw, "(111)")
        QApplication.processEvents()
        ed._render_preview()
        QApplication.processEvents()

        def expect_annotation(region, list_key, row, field_key):
            ed.props_tabs.setCurrentIndex(0)
            self.assertTrue(self._click_preview_region(ed, region))
            self.assertEqual(ed.props_tabs.currentIndex(), 2)
            self.assertEqual(ed._fields[list_key].currentRow(), row)
            self.assertIn("border", ed._fields[field_key].styleSheet())
            if ed._inline_active:
                ed._cancel_inline_edit()

        expect_annotation(region_of("text"), "text_list", 0, "text_text")
        expect_annotation(region_of("ref"), "ref_list", 0, "ref_label")
        expect_annotation(region_of("arrow"), "arrow_list", 0, "arrow_text")
        expect_annotation(region_of("box"), "box_list", 0, "box_text")
        expect_annotation(region_of("span_geom"), "span_list", 0,
                          "span_lo")
        # 峰位标签：选中列表对应峰（按 peak_key）并高亮列表
        ed.props_tabs.setCurrentIndex(0)
        pk = region_of("peak_label")
        self.assertTrue(self._click_preview_region(ed, pk))
        self.assertEqual(ed.props_tabs.currentIndex(), 2)
        plist = ed._fields["peak_label_list"]
        self.assertEqual(
            plist.item(plist.currentRow()).data(Qt.ItemDataRole.UserRole),
            pk["peak_key"])
        self.assertIn("border", plist.styleSheet())
        # hkl 标签：选中列表第 0 行并高亮
        ed.props_tabs.setCurrentIndex(0)
        hk = region_of("hkl_label")
        self.assertTrue(self._click_preview_region(ed, hk))
        self.assertEqual(ed.props_tabs.currentIndex(), 2)
        self.assertEqual(ed._fields["hkl_list"].currentRow(), 0)
        self.assertIn("border", ed._fields["hkl_list"].styleSheet())
        ed._cancel_inline_edit()
        # 点空白清除高亮
        self.assertFalse(ed._on_preview_click(
            QPointF(2, 2), ed.preview))
        self.assertEqual(ed._fields["hkl_list"].styleSheet(), "")
        self.assertEqual(ed._prop_group_box(
            ed._fields["hkl_list"]).styleSheet(), "")

    def test_text_direction_flip_and_rotation_persists(self):
        ed, dock, key = self._open()
        host = ed._current_dock()
        src_style = deepcopy(getattr(dock, "figure_style", None) or {})
        # ── 图内文字：反转按钮 0°→180°，下拉改竖排 90°，再反向 270°
        ed.add_text_annotation(3.0, 120.0, "Dir me")
        QApplication.processEvents()
        ed._fields["text_list"].setCurrentRow(0)
        QApplication.processEvents()
        self.assertEqual(ed._fields["text_dir"].currentData(), 0)
        ed._fields["text_flip_btn"].click()
        QApplication.processEvents()
        host = self._host(ed, dock)
        st = fs.get_style(host)
        self.assertEqual(st["texts"][0]["rot"], 180)
        ax = gui_state._content(host).axes_1d
        txt = next(t for t in ax.texts
                   if getattr(t, "_xrd_edit", None) == ("text", 0))
        self.assertAlmostEqual(float(txt.get_rotation()), 180.0)
        combo = ed._fields["text_dir"]
        combo.setCurrentIndex(combo.findData(90))
        QApplication.processEvents()
        st = fs.get_style(host)
        self.assertEqual(st["texts"][0]["rot"], 90)
        ed._fields["text_flip_btn"].click()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["texts"][0]["rot"], 270)
        # 改文字内容（更新选中）不丢方向；重建副本后仍是 270°
        ed._fields["text_text"].setText("Dir changed")
        ed._update_text_from_fields()
        QApplication.processEvents()
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        st = fs.get_style(host)
        self.assertEqual(st["texts"][0]["rot"], 270)
        ax = gui_state._content(host).axes_1d
        txt = next(t for t in ax.texts
                   if getattr(t, "_xrd_edit", None) == ("text", 0))
        self.assertAlmostEqual(float(txt.get_rotation()), 270.0)
        self.assertEqual(txt.get_text(), "Dir changed")
        # 旋转后的文字仍可点击/选中
        regions = ed._collect_text_regions(host)
        self.assertTrue(any(r["kind"] == "text" for r in regions))
        # ── 参考线标签 / 箭头文字 / 矩形框文字
        ed.add_ref_line("v", 2.5, "RefDir")
        ed.add_arrow(2.0, 40.0, 4.0, 130.0, "ArrowDir")
        ed.add_box(4.8, 40.0, 1.5, 60.0, "BoxDir")
        QApplication.processEvents()
        ed._fields["ref_list"].setCurrentRow(0)
        QApplication.processEvents()
        self.assertEqual(ed._fields["ref_dir"].currentData(), 90)
        ed._fields["ref_flip_btn"].click()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["ref_lines"][0]["rot"], 270)
        ed._fields["arrow_list"].setCurrentRow(0)
        QApplication.processEvents()
        self.assertEqual(ed._fields["arrow_dir"].currentData(), 0)
        ed._fields["arrow_flip_btn"].click()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["arrows"][0]["rot"], 180)
        ed._fields["box_list"].setCurrentRow(0)
        QApplication.processEvents()
        ed._fields["box_flip_btn"].click()
        QApplication.processEvents()
        self.assertEqual(fs.get_style(host)["boxes"][0]["rot"], 180)
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        ref_t = [t for t in ax.texts if str(t.get_gid() or "").endswith(
            "style_ref_text")][0]
        arr_t = [t for t in ax.texts if str(t.get_gid() or "").endswith(
            "style_arrow_text")][0]
        box_t = [t for t in ax.texts if str(t.get_gid() or "").endswith(
            "style_box_text")][0]
        self.assertAlmostEqual(float(ref_t.get_rotation()), 270.0)
        self.assertAlmostEqual(float(arr_t.get_rotation()), 180.0)
        self.assertAlmostEqual(float(box_t.get_rotation()), 180.0)
        # ── 峰位 / hkl 标注方向（默认 90°，反转 → 270°）
        mode = ed._fields["peak_label_mode"]
        mode.setCurrentIndex(mode.findData("both"))
        ed.add_hkl_label(
            sum(gui_state._content(host).axes_1d.get_xlim()) / 2.0,
            "(111)")
        QApplication.processEvents()
        ed._fields["peak_flip_btn"].click()
        QApplication.processEvents()
        ed._fields["hkl_flip_btn"].click()
        QApplication.processEvents()
        st = fs.get_style(host)
        self.assertEqual(st["peak_label_rotation"], 270)
        self.assertEqual(st["hkl_label_rotation"], 270)
        ax = gui_state._content(host).axes_1d
        pk_t = [t for t in ax.texts if str(t.get_gid() or "").endswith(
            "style_peak_label")][0]
        hk_t = [t for t in ax.texts if str(t.get_gid() or "").endswith(
            "style_hkl_label")][0]
        self.assertAlmostEqual(float(pk_t.get_rotation()), 270.0)
        self.assertAlmostEqual(float(hk_t.get_rotation()), 270.0)
        # ── 标题 / 轴标签 反转按钮
        ed._fields["title_rot_btn"].click()
        ed._fields["xlabel_rot_btn"].click()
        ed._fields["ylabel_rot_btn"].click()
        QApplication.processEvents()
        st = fs.get_style(host)
        self.assertEqual(st["title_rotation"], 180)
        self.assertEqual(st["xlabel_rotation"], 180)
        self.assertEqual(st["ylabel_rotation"], 270)
        ax = gui_state._content(host).axes_1d
        self.assertAlmostEqual(float(ax.title.get_rotation()), 180.0)
        self.assertAlmostEqual(float(ax.xaxis.label.get_rotation()), 180.0)
        self.assertAlmostEqual(float(ax.yaxis.label.get_rotation()), 270.0)
        ed._rebuild_work_host(host)
        QApplication.processEvents()
        ax = gui_state._content(host).axes_1d
        self.assertAlmostEqual(float(ax.title.get_rotation()), 180.0)
        self.assertAlmostEqual(float(ax.yaxis.label.get_rotation()), 270.0)
        self.assertEqual(ax.yaxis.label.get_verticalalignment(), "top")
        # 源图样式未被污染
        self.assertEqual(getattr(dock, "figure_style", None) or {},
                         src_style)
        # 恢复默认：方向、标注全部清掉，轴标签回到默认 0°/90°
        ed._reset_current()
        QApplication.processEvents()
        host = self._host(ed, dock)
        st = fs.get_style(host)
        self.assertIsNone(st["title_rotation"])
        self.assertIsNone(st["ylabel_rotation"])
        self.assertIsNone(st["peak_label_rotation"])
        self.assertEqual(st["texts"], [])
        ax = gui_state._content(host).axes_1d
        self.assertAlmostEqual(float(ax.title.get_rotation()), 0.0)
        self.assertAlmostEqual(float(ax.yaxis.label.get_rotation()), 90.0)

    def test_refine_library_button_opens_structure_picker(self):
        from PySide6.QtWidgets import QListWidget
        self.w.refine_btn.click()
        QApplication.processEvents()
        ed = self.w.refine_editor
        self.assertIsNotNone(ed)
        chosen = {}
        orig_index = ed.cif_combo.currentIndex()
        if ed.cif_combo.count() > 1:
            target = 1 if orig_index != 1 else 0
        else:
            target = 0

        def fake_exec(dlg):
            lst = dlg.findChild(QListWidget)
            self.assertIsNotNone(lst)
            lst.setCurrentRow(target)
            chosen["n"] = lst.count()
            return QDialog.Accepted
        with mock.patch("xrd_toolkit.gui.refine_workbench.QDialog.exec",
                        new=fake_exec):
            ed._use_bundled_library()
        QApplication.processEvents()
        self.assertGreater(chosen.get("n", 0), 0)
        self.assertEqual(ed.cif_combo.currentIndex(), target)
        self.assertIn("已选择结构",
                      ed.status.text() if hasattr(ed, "status") else "")
        try:
            self.w.refine_btn.click()
            QApplication.processEvents()
        except Exception:
            pass


if __name__ == "__main__":
    unittest.main()
