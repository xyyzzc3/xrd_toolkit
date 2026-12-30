"""物相工作台的窗口级测试（2026-10-30）。

覆盖：
  1. [物相] 进出与四种工作台互斥；
  2. 真筛相链路：合成 LaB₆ 曲线 → [开始筛相] → 候选表/理论峰位叠加；
  3. [送去精修] 把曲线与 CIF 预选进精修工作台。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

import numpy as np  # noqa: E402
from PySide6.QtCore import QItemSelectionModel  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QPushButton  # noqa: E402
from unittest import mock  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:  # 直接运行本文件
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.simulation import b_iso_from_cif, load_structure  # noqa: E402
from xrd_toolkit.simulation.gsas_profile import (  # noqa: E402
    simulate_pattern_gsas)

LAB6_CIF = ROOT / "data" / "structures" / "LaB6_NIST660c.cif"
PANEL_PATH = "data/fake_phase.tif"


def setUpModule():
    _support.setUpModule()


def _synth(path, geom, npt):
    structure = load_structure(str(LAB6_CIF))
    b_iso = b_iso_from_cif(str(LAB6_CIF)) or None
    lam = float(geom["wavelength_m"]) * 1e10
    # 默认实验室内置方案（Cu Kα）用 5–90°；同步辐射保持 1–8°
    rng = (5.0, 90.0) if lam >= 1.0 else (1.0, 8.0)
    tth, y, _peaks, _hex = simulate_pattern_gsas(
        structure, wavelength=lam,
        two_theta_range=rng, step_deg=0.005, b_iso=b_iso,
        normalize=False)
    return tth, y + 50.0


class TestPhaseWorkbench(unittest.TestCase):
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

    def test_new_workbench_elements_start_empty(self):
        """新打开物相不预填元素；相库/元素/第二相都是本页自己的设置。"""
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertEqual(editor.elements_edit.text(), "")
        self.assertEqual(editor.elements_possible_edit.text(), "")
        from xrd_toolkit import paths
        self.assertEqual(editor.lib_dir, paths.phase_library_dir())
        self.assertEqual(editor.second_combo.currentData(), "")
        self.assertEqual(editor._second_phase_cif(), "")

    def test_second_phase_is_local_control(self):
        """第二相 CIF 改为物相页本地下拉：选中才排除，取消即恢复。"""
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        idx = editor.second_combo.findData("Al_fcc.cif")
        self.assertGreaterEqual(idx, 0)
        editor.second_combo.setCurrentIndex(idx)
        QApplication.processEvents()
        self.assertEqual(editor._second_phase_cif(), "Al_fcc.cif")
        self.assertIn("第二相 Al_fcc.cif 排除", editor.lib_label.text())
        editor.second_combo.setCurrentIndex(0)
        QApplication.processEvents()
        self.assertEqual(editor._second_phase_cif(), "")
        self.assertNotIn("第二相", editor.lib_label.text())

    def test_manual_peaks_clear_when_curve_changes(self):
        """换曲线后不能把上一条谱的手动峰位带过去。"""
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        editor.manual_peaks_edit.setText("31.9, 45.7, 56.7")
        editor._on_curve_changed(clear=True)
        self.assertEqual(editor.manual_peaks_edit.text(), "")

    def test_side_panel_is_on_the_right_and_width_stays_fixed(self):
        """候选/说明文字变长时，右侧竖栏不应被撑宽。"""
        from PySide6.QtWidgets import QScrollArea, QSplitter
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        scroll = editor.findChild(QScrollArea)
        split = editor.findChild(QSplitter)
        self.assertIs(split.widget(1), scroll)
        self.assertGreater(split.sizes()[0], split.sizes()[1])
        before = scroll.width()
        editor.best_label.setText("最佳候选：" + "很长的相名" * 30)
        editor.phase_info.setText("当前相：" + "很长的说明" * 30)
        QApplication.processEvents()
        editor.layout().activate()
        QApplication.processEvents()
        self.assertEqual(scroll.width(), before)

    def test_library_name_stays_next_to_buttons(self):
        """相库名称与三个按钮同一紧凑组，不再隔着一大片空白。"""
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        editor.lib_label.setText("非常长的相库名称" * 20)
        QApplication.processEvents()
        editor.layout().activate()
        QApplication.processEvents()
        gap = (editor.lib_btn.geometry().left()
               - editor.lib_label.geometry().right())
        self.assertLessEqual(gap, 8, "相库名称到第一个按钮的间距过大")
        self.assertLessEqual(editor.lib_label.width(), 240)

    def test_geometry_dropdown_opens_down_from_top(self):
        """几何下拉第一次打开应在下方，且能看到最上面的 Cu 条目。"""
        from PySide6.QtCore import QPoint
        self.w.phase_btn.click()
        QApplication.processEvents()
        combo = self.w.phase_editor.geometry_combo
        combo.showPopup()
        QApplication.processEvents()
        popup = combo.view().window()
        bottom = combo.mapToGlobal(QPoint(0, combo.height())).y()
        top = popup.mapToGlobal(QPoint(0, 0)).y()
        self.assertGreaterEqual(top, bottom)
        self.assertEqual(combo.view().verticalScrollBar().value(), 0)
        combo.hidePopup()

    def test_phase_appearance_updates_inside_draw_workbench(self):
        """画图工作台改「物相图外观」要真的改画图副本，源图不动。"""
        from xrd_toolkit.gui import panel_state as gui_state
        from xrd_toolkit.gui import phase_workbench as gp
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        row = gp.PhaseRow(
            ROOT / "data" / "phase_library" / "LaB6.cif",
            1.0, 1.0, 1.0, 1.0,
            np.asarray([10.0, 20.0, 30.0]),
            np.asarray([1.0, 0.8, 0.6]))
        editor.curve = (np.linspace(5, 90, 200), np.ones(200) * 10)
        editor.rows = [row]
        editor._last_wavelength = 1.5406
        editor._selected_rows = lambda: [row]
        editor._draw_selected()
        QApplication.processEvents()
        src_line = editor.fig.axes[0].lines[0]
        src_lw, src_color = src_line.get_linewidth(), src_line.get_color()
        self.w.open_draw_workbench("external:phase")
        QApplication.processEvents()
        ed = self.w.draw_editor
        self.assertEqual(ed._current_key, "external:phase")
        host = ed._current_dock()
        ed._fields["phase_obs_lw"].setValue(4.0)
        cb = ed._fields["phase_obs_color"]
        idx = cb.findData("#c0392b")
        self.assertGreaterEqual(idx, 0)
        cb.setCurrentIndex(idx)
        QApplication.processEvents()
        hax = gui_state._content(host).axes_1d
        obs = next(ln for ln in hax.lines if ln.get_label() == "Observed")
        self.assertAlmostEqual(obs.get_linewidth(), 4.0, places=2)
        self.assertEqual(obs.get_color(), "#c0392b")
        from xrd_toolkit.gui.plot import figure_style as fs
        self.assertAlmostEqual(fs.get_style(host)["phase"]["obs_lw"],
                               4.0, places=2)
        # 源工作台图保持原样
        self.assertEqual(src_line.get_linewidth(), src_lw)
        self.assertEqual(src_line.get_color(), src_color)

    def test_auto_find_does_not_refine_automatically(self):
        """自动找峰只填峰/点亮精修按钮，不能替用户直接精修。"""
        from xrd_toolkit.gui import phase_workbench as gp
        from xrd_toolkit.services.phase_verify import AutoPeakResult
        import numpy as np
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        row = gp.PhaseRow(
            ROOT / "data" / "phase_library" / "LaB6.cif",
            1.0, 1.0, 1.0, 1.0,
            np.asarray([10.0, 20.0, 30.0]),
            np.asarray([1.0, 1.0, 1.0]))
        editor.rows = [row]
        editor.table.setRowCount(1)
        editor.table.setItem(0, 0, gp.QTableWidgetItem("LaB6"))
        editor.table.selectRow(0)
        editor.curve = (np.linspace(5, 90, 100), np.ones(100))
        editor._last_wavelength = 1.5406
        fake = AutoPeakResult(
            found=[(10.0, 10.0, 0), (20.0, 20.0, 1),
                   (30.0, 30.0, 2)],
            missing=[],
            peaks=np.asarray([10.0, 20.0, 30.0]),
            min_zero=3, min_k=4)
        with mock.patch.object(
                gp, "auto_peaks_for_candidate", return_value=fake), \
                mock.patch.object(editor, "_refine_selected_cell") as refine:
            editor._auto_peaks_selected()
            QApplication.processEvents()
            refine.assert_not_called()
            self.assertTrue(editor.cell_btn.isEnabled())
        dlg = getattr(editor, "_auto_peak_dialog", None)
        if dlg is not None:
            dlg.close()

    def _open_panel(self):
        with mock.patch.object(gui_plot_spawn, "_compute_integration",
                               side_effect=_synth):
            add_checked(self.w, [PANEL_PATH])
            _open_view(self.w, "1D")
            ok = _wait_until(
                lambda: f"1D|{PANEL_PATH}" in self.w.plot_docks
                and getattr(self.w.plot_docks[f"1D|{PANEL_PATH}"],
                            "last_tth", None) is not None,
                timeout_ms=20000)
        self.assertTrue(ok, "1D 图没算完")

    def test_exit_restores_plot_layout(self):
        """退出物相后 1D 面板几何按进入前还原（2026-11-18）。"""
        self._open_panel()
        dock = self.w.plot_docks[f"1D|{PANEL_PATH}"]
        dock.showNormal()
        dock.setGeometry(20, 30, 480, 320)
        QApplication.processEvents()
        rect = dock.geometry().getRect()
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.assertEqual(dock.geometry().getRect(), rect,
                         "退出物相后 1D 面板几何没还原")

    def _screen(self):
        self._open_panel()
        self.w.phase_btn.click()
        QApplication.processEvents()
        # 新工作台默认不预填样品元素（2026-12-02）；这两行保留为
        # 防回归：即使未来又引入预填，这批通用筛相用例仍按"不筛"跑。
        self.w.phase_editor.elements_edit.clear()
        self.w.phase_editor.elements_possible_edit.clear()
        self.w.phase_editor.screen_btn.click()
        self.assertTrue(self.w.phase_editor.screen_bar.isVisible(),
                        "筛相开始后应显示进度条")
        ok = _wait_until(lambda: len(self.w.phase_editor.rows) > 0,
                         timeout_ms=120000)
        self.assertTrue(ok, "筛相没有在 120 秒内完成")
        self.assertFalse(self.w.phase_editor.screen_bar.isVisible(),
                         "筛相完成后进度条应收起")

    def test_enter_exit_and_mutual_exclusion(self):
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._phase_active)
        self.assertEqual(self.w.phase_btn.text(), "退出物相")
        self.assertEqual(self.w.mode_label.text(), "物相模式")
        self.assertTrue(self.w.phase_dock.isVisible())
        self.assertFalse(self.w.param_dock.isVisible())
        self.assertFalse(self.w.log_dock.isVisible())
        self.assertTrue(self.w._center_workspace_page.isHidden(), "工作台里分析页（含底部横带）应隐藏")

        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._phase_active, "精修应把物相退掉")
        self.assertTrue(self.w._refine_active)
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._bottom_strip.isHidden(),
                        "无图面板时空工作区不显示底部横带")

        self.w.phase_btn.click()
        QApplication.processEvents()
        self.w.mask_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._phase_active, "掩膜应把物相退掉")
        self.assertTrue(self.w._mask_active)
        self.w.mask_btn.click()
        QApplication.processEvents()

        self.w.phase_btn.click()
        QApplication.processEvents()
        with mock.patch.object(gui_app, "_calib_has_target",
                               return_value=True):
            self.w.calib_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._phase_active, "校准应把物相退掉")
        self.assertTrue(self.w.calib_btn.isChecked())
        self.w.calib_btn.click()
        QApplication.processEvents()

        self.w.phase_btn.click()
        QApplication.processEvents()
        self.w.entrance_buttons["1D"].click()
        QApplication.processEvents()
        self.assertFalse(self.w._phase_active, "点分析入口应退出物相")

    def test_screen_ranks_lab6_and_draws_sticks(self):
        self._screen()
        editor = self.w.phase_editor
        self.assertGreater(len(editor.rows), 0)
        self.assertTrue(editor.rows[0].path.name.startswith("LaB6"),
                        editor.rows[0].path.name)
        self.assertEqual(editor.table.rowCount(), len(editor.rows))
        self.assertEqual(editor.table.currentRow(), 0)
        self.assertIn("LaB6", editor.best_label.text())
        # 2026-12-19：候选表新增绝对分列；最佳摘要改放彩色悬停提示，
        # 左侧标签只留紧凑相名。
        self.assertEqual(editor.table.columnCount(), 8)
        self.assertIn("绝对分", editor.table.horizontalHeaderItem(2).text())
        self.assertIn("0.20", editor.table.horizontalHeaderItem(2).toolTip())
        self.assertEqual(editor.table.item(0, 2).text(),
                         f"{editor.rows[0].raw_score:.3f}")
        self.assertNotIn("相对分", editor.best_label.text())
        self.assertNotIn("绝对分", editor.best_label.text())
        tip = editor.best_label.toolTip()
        self.assertIn("相对分", tip)
        self.assertIn("绝对分", tip)
        self.assertNotIn("<span", tip, "tooltip 应为纯文本，不套彩色 HTML")
        self.assertIn("相对分", editor.table.item(0, 1).toolTip())
        self.assertIn("绝对分", editor.table.item(0, 2).toolTip())
        # 带颜色的警示标签本身也带最佳匹配摘要提示
        self.assertIn("相对分", editor.quality_hint.toolTip())
        self.assertIn("绝对分", editor.quality_hint.toolTip())
        self.assertTrue(editor.fig.axes[0].collections,
                        "选中候选相后应画出理论峰位")
        self.assertTrue(editor.send_btn.isEnabled())
        # 2026-11-17：图内文字一律英文（论文标准）
        import re
        texts = []
        for ax in editor.fig.axes:
            texts += [ax.get_title(), ax.get_xlabel(), ax.get_ylabel()]
            texts += [t.get_text() for t in ax.texts]
            legend = ax.get_legend()
            if legend is not None:
                texts += [t.get_text() for t in legend.get_texts()]
        offenders = [t for t in texts if re.search(r"[一-鿿]", t)]
        self.assertEqual(offenders, [], "物相图里不应出现中文")

    def test_candidate_name_cell_shows_full_name_on_hover(self):
        """候选表的相名被列宽截断时，悬停显示完整 CIF 文件名。

        2026-12-03 用户："相的名字太长会显示不全，添加鼠标悬停显示
        全名"——列宽按窗口等分，长名字只能省略；tooltip 里放完整
        `path.name`（带 .cif，表里显示的是 stem）。
        """
        self._screen()
        editor = self.w.phase_editor
        self.assertGreater(len(editor.rows), 0)
        for i, row in enumerate(editor.rows):
            item = editor.table.item(i, 0)
            self.assertIsNotNone(item)
            self.assertEqual(item.toolTip(), row.path.name,
                             "相名悬停应显示完整文件名")

    def test_candidate_note_cell_shows_full_note_on_hover(self):
        """备注列被截断时，悬停显示完整备注；最佳行也不能被摘要覆盖。"""
        from xrd_toolkit.gui import phase_workbench as gp
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        long_note = "峰位与第一名接近，需化学/晶胞区分；同时含少量杂相峰，建议核对元素表与第二相"
        second_note = "含未选元素，只能作为疑似；请补充样品元素后再筛一次"
        row0 = gp.PhaseRow(
            ROOT / "data" / "phase_library" / "LaB6.cif",
            1.0, 0.9, 0.5, 0.5,
            np.asarray([10.0]), np.asarray([1.0]), raw_score=0.5,
            note=long_note)
        row1 = gp.PhaseRow(
            ROOT / "data" / "phase_library" / "Al_fcc.cif",
            0.5, 0.4, 0.5, 0.5,
            np.asarray([11.0]), np.asarray([0.8]), raw_score=0.4,
            note=second_note)
        editor._on_screen_done(np.asarray([10.0]), [row0, row1], 0.0, [])
        QApplication.processEvents()
        self.assertEqual(editor.table.item(0, 7).toolTip(), long_note)
        self.assertEqual(editor.table.item(1, 7).toolTip(), second_note)
        editor._refresh_candidate_tooltips()
        self.assertEqual(editor.table.item(0, 7).toolTip(), long_note)
        self.assertEqual(editor.table.item(1, 7).toolTip(), second_note)
        # 摘要仍保留在其它列/最佳标签的悬停里
        self.assertIn("最佳匹配", editor.table.item(0, 1).toolTip())
        self.assertIn("最佳匹配", editor.best_label.toolTip())

    def test_default_library_is_builtin(self):
        from xrd_toolkit import paths
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.assertEqual(self.w.phase_editor.lib_dir,
                         paths.phase_library_dir())

    def test_batch_worker_returns_top_phase(self):
        from xrd_toolkit.gui.phase_workbench import _batch_screen_worker
        tth, y = _synth(None, {"wavelength_m": 0.1223e-10}, 0)
        rows = _batch_screen_worker(
            [("synthetic LaB6", tth, y)],
            str(ROOT / "data" / "structures"), "", 0.1223, 0.04,
            5.0, 0.008, 0.0)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["phase"].startswith("LaB6"), rows)
        self.assertEqual(rows[0]["error"], "")

    def test_manual_peak_text_parsing(self):
        from xrd_toolkit.gui.phase_workbench import _parse_peak_text
        got = _parse_peak_text("14.5, 20.5；23.2  31.9")
        self.assertEqual(list(got), [14.5, 20.5, 23.2, 31.9])
        self.assertEqual(len(_parse_peak_text("")), 0)

    def test_confidence_note_flags_low_coverage(self):
        """相对分 1.000 但 coverage 很低时必须明确警告（MXENE 场景）。"""
        from types import SimpleNamespace
        from xrd_toolkit.gui.phase_workbench import _confidence_note
        low = SimpleNamespace(coverage=0.08, purity=0.9)
        self.assertIn("低覆盖", _confidence_note(low))
        self.assertEqual(_confidence_note(
            SimpleNamespace(coverage=0.5, purity=0.5)), "")

    def test_absolute_score_warning_thresholds(self):
        from types import SimpleNamespace
        from xrd_toolkit.gui.phase_workbench import (
            _abs_score_tone, _confidence_alert, _confidence_note)
        self.assertEqual(_abs_score_tone(0.05), "danger")
        self.assertEqual(_abs_score_tone(0.15), "warn")
        self.assertEqual(_abs_score_tone(0.30), "")
        warn = SimpleNamespace(coverage=0.5, purity=0.5, raw_score=0.15)
        note, tone = _confidence_alert(warn)
        self.assertIn("绝对分偏低", note)
        self.assertEqual(tone, "warn")
        danger = SimpleNamespace(coverage=0.5, purity=0.5, raw_score=0.05)
        note, tone = _confidence_alert(danger)
        self.assertIn("绝对分很低", note)
        self.assertEqual(tone, "danger")
        # 现有的低覆盖 / 低纯度警告继续保留
        self.assertIn("低覆盖", _confidence_note(
            SimpleNamespace(coverage=0.08, purity=0.9)))
        self.assertIn("低纯度", _confidence_note(
            SimpleNamespace(coverage=0.5, purity=0.05)))
        # 极高/正常分不报
        self.assertEqual(_confidence_alert(
            SimpleNamespace(coverage=0.8, purity=0.5, raw_score=0.5)),
            ("", ""))

    def test_low_absolute_warning_text_has_summary_tooltip(self):
        """绝对分过低：带颜色警示出现；悬停该警示可看最佳匹配摘要。"""
        from xrd_toolkit.gui import phase_workbench as gp
        from xrd_toolkit.gui import theme
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        row = gp.PhaseRow(
            ROOT / "data" / "phase_library" / "LaB6.cif",
            1.0, 1.0, 0.5, 0.5,
            np.asarray([10.0]), np.asarray([1.0]), raw_score=0.05)
        editor._on_screen_done(np.asarray([10.0]), [row], 0.0, [])
        QApplication.processEvents()
        self.assertFalse(editor.quality_hint.isHidden())
        self.assertIn("绝对分很低", editor.quality_hint.text())
        tokens = theme.tokens()
        self.assertIn(tokens["DANGER_TEXT"],
                      editor.quality_hint.styleSheet())
        self.assertEqual(
            editor.table.item(0, 2).foreground().color().name().lower(),
            tokens["DANGER_TEXT"].lower())
        tip = editor.quality_hint.toolTip()
        self.assertIn("最佳匹配", tip)
        self.assertIn("相对分", tip)
        self.assertIn("绝对分", tip)
        self.assertNotIn("<span", tip)
        # 黄色档（0.08–0.20）：warn 色、警示词为“偏低”
        row_warn = gp.PhaseRow(
            ROOT / "data" / "phase_library" / "LaB6.cif",
            1.0, 1.0, 0.5, 0.5,
            np.asarray([10.0]), np.asarray([1.0]), raw_score=0.15)
        editor._on_screen_done(np.asarray([10.0]), [row_warn], 0.0, [])
        QApplication.processEvents()
        self.assertFalse(editor.quality_hint.isHidden())
        self.assertIn("绝对分偏低", editor.quality_hint.text())
        self.assertIn(tokens["WARN"], editor.quality_hint.styleSheet())
        self.assertEqual(
            editor.table.item(0, 2).foreground().color().name().lower(),
            tokens["WARN"].lower())

    def test_wavelength_note_reflects_current_geometry(self):
        """物相页常显 λ（普通 1D 不校准，但必须选对波长）。"""
        from xrd_toolkit.gui.panel_state import set_geometry
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertIn("λ =", editor.wavelength_label.text())
        # 短 λ + 高角范围 → 橙色“确认几何”提示（普通 Cu 数据常见坑）
        editor.curve = (np.linspace(5.0, 90.0, 100), np.ones(100))
        set_geometry(self.w, "lmfp1_lab6")
        editor._refresh_wavelength_note()
        self.assertIn("确认", editor.wavelength_label.text())
        set_geometry(self.w, "cu_lab_1d")
        editor.refresh_curves()
        self.assertIn("1.5406", editor.wavelength_label.text())
        self.assertIn("cu_lab_1d", editor.wavelength_label.text())
        self.assertNotIn("确认", editor.wavelength_label.text())

    def test_library_hint_only_for_generic_builtin(self):
        """内置通用库提示专业方向库；切到专业库后隐藏。"""
        from xrd_toolkit import paths
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        editor.lib_dir = paths.phase_library_dir()
        editor._refresh_lib_label()
        self.assertTrue(editor.lib_hint.isVisible())
        editor.lib_dir = ROOT / "data" / "mxene_2d"
        editor._refresh_lib_label()
        self.assertFalse(editor.lib_hint.isVisible())

    def test_tolerance_and_displacement_defaults_follow_geometry(self):
        """实验室靶材默认容差 0.10、自动修 k；同步辐射 0.04/关闭。"""
        from xrd_toolkit.gui.panel_state import set_geometry
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        set_geometry(self.w, "lmfp1_lab6")
        editor._refresh_wavelength_note()
        self.assertAlmostEqual(editor.tolerance.value(), 0.04, places=3)
        self.assertFalse(editor.refine_k_chk.isEnabled())
        set_geometry(self.w, "cu_lab_1d")
        editor._refresh_wavelength_note()
        self.assertAlmostEqual(editor.tolerance.value(), 0.10, places=3)
        self.assertTrue(editor.refine_k_chk.isEnabled())
        self.assertTrue(editor.refine_k_chk.isChecked())
        # 同类型几何切换不重置用户手改的容差
        editor.tolerance.setValue(0.07)
        set_geometry(self.w, "co_lab_1d")
        editor._refresh_wavelength_note()
        self.assertAlmostEqual(editor.tolerance.value(), 0.07, places=3)
        # 跨几何类型（场景变化）才清掉手改旗标、回到新默认
        set_geometry(self.w, "lmfp1_lab6")
        editor._refresh_wavelength_note()
        self.assertAlmostEqual(editor.tolerance.value(), 0.04, places=3)

    def test_geometry_combo_in_workbench_switches_lambda(self):
        """物相工作台自带几何下拉：不用退出工作台就能切 Cu 靶 λ。"""
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertEqual(str(editor.geometry_combo.currentData()),
                         str(self.w.config_name))
        idx = editor.geometry_combo.findData("cu_lab_1d")
        self.assertGreaterEqual(idx, 0)
        editor.geometry_combo.setCurrentIndex(idx)
        QApplication.processEvents()
        self.assertEqual(self.w.config_name, "cu_lab_1d")
        self.assertIn("1.5406", editor.wavelength_label.text())
        self.assertEqual(editor.table.rowCount(), 0,
                         "换几何后旧候选应清空")

    def test_residual_screen_button_shows_report(self):
        """扣主相再筛：选中主相后按钮可用，报告对话框弹出。"""
        from xrd_toolkit.gui import phase_workbench as gui_phase
        from xrd_toolkit.services.residual_phase_id import (
            ResidualScreenResult)
        self._screen()
        editor = self.w.phase_editor
        self.assertTrue(editor.residual_btn.isEnabled())
        self.assertTrue(_wait_until(lambda: editor._task is None,
                                    timeout_ms=10000))
        dummy = ResidualScreenResult(
            main_name="LaB6", main_scale=1.0, zero=0.0,
            peaks=np.array([21.0, 30.0, 40.0]),
            heights=np.array([1.0, 2.0, 3.0]),
            main_matched=[(21.0, 21.0)],
            residual=np.array([30.0, 40.0]),
            candidates=[], unexplained=np.array([30.0, 40.0]),
            sigma=1.0, library=str(editor.lib_dir))
        with mock.patch.object(gui_phase, "_residual_worker",
                               return_value=dummy):
            editor.residual_btn.click()
            ok = _wait_until(
                lambda: getattr(editor, "_residual_dialog", None) is not None
                and editor._residual_dialog.isVisible(), timeout_ms=10000)
        self.assertTrue(ok, "扣主相再筛报告没有弹出")
        text = editor._residual_dialog.findChild(
            QPlainTextEdit).toPlainText()
        self.assertIn("扣主相再筛", text)
        self.assertIn("主相", text)
        self.assertTrue(editor.residual_label.isVisible())
        self.assertIn("结论", editor.residual_label.text())
        editor._residual_dialog.close()
        QApplication.processEvents()

    def test_curve_list_includes_file_bar_products(self):
        """文件栏里的 1D 产物不打开面板也能选（2026-11-02）。"""
        import types

        from xrd_toolkit.gui import phase_workbench as gui_phase
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        source = types.SimpleNamespace(
            kind=gui_phase.gui_sources.ONED, display="fake_phase.tif",
            path=PANEL_PATH, key="deadbeef")
        bg_source = types.SimpleNamespace(
            kind=gui_phase.gui_sources.BG, display="fake_phase.tif",
            path=PANEL_PATH + "-bg", key="cafebabe")
        curve = (np.linspace(1.0, 8.0, 500), np.ones(500))
        key = f"product:{gui_phase.gui_sources.source_id(source)}"
        bg_key = f"product:{gui_phase.gui_sources.source_id(bg_source)}"
        with mock.patch.object(gui_phase.gui_sources, "all_sources",
                               return_value=[source, bg_source]), \
                mock.patch.object(gui_phase.gui_sources, "load_product",
                                  return_value=curve):
            editor.refresh_curves()
            keys = [editor.curve_combo.itemData(i)
                    for i in range(editor.curve_combo.count())]
            self.assertIn(key, keys)
            self.assertIn(bg_key, keys, "处理产物也要能选")
            self.assertTrue(editor.select_source(bg_source),
                            "双击路由应能选中处理产物")
            self.assertEqual(editor.curve_combo.currentData(), bg_key)
            editor.curve_combo.setCurrentIndex(
                editor.curve_combo.findData(key))
            self.assertIsNotNone(editor._selected_curve())

    def test_export_without_screening_explains_why(self):
        """没筛相点导出要给提示，不能没反应（2026-11-02）。"""
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertTrue(editor.export_btn.isEnabled())
        editor.export_btn.click()
        QApplication.processEvents()
        self.assertIn("先点 [开始筛相]", editor.status.text())

    def test_workbench_figure_appearance_is_reapplied(self):
        self._open_panel()
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertTrue(editor.appearance_btn.isEnabled(),
                        "有曲线时应能改图外观")
        editor._appearance = {
            "title": "Custom phase", "xlabel": "Q (1/A)",
            "ylabel": "Counts", "grid": True,
            "xmin": 2.0, "xmax": 5.0,
        }
        editor._draw(editor.curve, [])
        ax = editor.fig.axes[0]
        self.assertEqual(ax.get_title(), "Custom phase")
        self.assertEqual(ax.get_xlabel(), "Q (1/A)")
        self.assertEqual(ax.get_ylabel(), "Counts")
        self.assertEqual(ax.get_xlim(), (2.0, 5.0))

    def test_save_figure_requires_result_and_uses_shared_options(self):
        """2026-11-11：筛相图也要能存（PNG/TIF/PDF/SVG）。"""
        from xrd_toolkit.gui import plot_export as gui_plot_export
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        editor._save_figure()
        self.assertIn("还没有筛相结果", editor.status.text())
        editor.rows = [object()]
        with mock.patch.object(gui_plot_export,
                               "save_figure_with_options",
                               return_value=Path("/tmp/phase.png")) as save:
            editor._save_figure()
        self.assertEqual(save.call_count, 1)
        self.assertIn("已保存 phase.png", editor.status.text())

    def test_curve_shows_on_open(self):
        """进入物相工作台就该看到选中的 1D 曲线（2026-11-02）。"""
        self._open_panel()
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertIsNotNone(editor.curve)
        self.assertGreater(len(editor.fig.axes[0].lines), 0)
        # 隐藏再显示（切走再回来）：showEvent 要补画，不能变空白
        self.w.phase_dock.hide()
        QApplication.processEvents()
        self.w.phase_dock.show()
        QApplication.processEvents()
        self.assertGreater(len(editor.fig.axes[0].lines), 0)

    def test_refine_cell_dialog(self):
        self._screen()
        editor = self.w.phase_editor
        self.assertTrue(editor.cell_btn.isEnabled())
        self.assertEqual(editor.cell_btn.text(), "峰位精修晶胞")
        editor.cell_btn.click()
        QApplication.processEvents()
        dlg = getattr(editor, "_cell_dialog", None)
        self.assertIsNotNone(dlg)
        self.assertTrue(dlg.isVisible())
        text = dlg.findChild(QPlainTextEdit).toPlainText()
        self.assertIn("不写回 CIF", text)
        self.assertIn("cell refinement", text)
        self.assertIn("cubic", text)
        # 2026-11-14：精修晶胞要接到叠加图上（只改显示，不改 CIF/候选）
        self.assertIn("叠加图已按", text)
        row = editor.rows[0]
        self.assertIsNotNone(row.refined_tth,
                             "精修后该相应改用精修晶胞的理论峰位")
        legend = editor.fig.axes[0].get_legend()
        labels = [t.get_text() for t in legend.get_texts()]
        self.assertTrue(any("refined cell" in s for s in labels), labels)
        from xrd_toolkit.gui import phase_workbench as gui_phase
        save = next(b for b in dlg.findChildren(QPushButton)
                    if b.text() == "保存报告…")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cell_refine.txt"
            with mock.patch.object(gui_phase.QFileDialog,
                                   "getSaveFileName",
                                   return_value=(str(path), "")):
                save.click()
            self.assertTrue(path.is_file())
            self.assertIn("cell refinement",
                          path.read_text(encoding="utf-8"))
        dlg.close()
        QApplication.processEvents()

    def test_multi_select_draws_all_selected_phases(self):
        self._screen()
        editor = self.w.phase_editor
        self.assertEqual(editor.table.currentRow(), 0)
        model = editor.table.selectionModel()
        idx = editor.table.model().index(1, 0)
        model.select(idx, QItemSelectionModel.Select
                     | QItemSelectionModel.Rows)
        QApplication.processEvents()
        self.assertGreaterEqual(len(editor.fig.axes[0].collections), 2,
                                "选两个相应画出两组理论峰位")
        legend = editor.fig.axes[0].get_legend()
        self.assertIsNotNone(legend)
        texts = [text.get_text() for text in legend.get_texts()]
        self.assertGreaterEqual(
            sum("Bragg" in text for text in texts), 2)

    def test_load_text_curve_and_screen(self):
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        tth, y = _synth("", self.w.config["geometry"], 3000)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "curve.txt"
            np.savetxt(path, np.column_stack([tth, y]),
                       header="2theta intensity", comments="# ")
            self.assertTrue(editor.load_curve_file(path))
            self.assertEqual(editor.curve_combo.currentData(),
                             f"file:{path}")
            editor.elements_edit.clear()   # 合成 LaB6 不属于 LMFP 元素表
            editor.elements_possible_edit.clear()
            editor.screen_btn.click()
            ok = _wait_until(lambda: len(editor.rows) > 0,
                             timeout_ms=120000)
            self.assertTrue(ok, "文件曲线筛相没有完成")
            self.assertTrue(editor.rows[0].path.name.startswith("LaB6"),
                            editor.rows[0].path.name)

    def test_copy_candidate_table(self):
        self._screen()
        editor = self.w.phase_editor
        n = editor._copy_table(False)
        self.assertEqual(n, len(editor.rows))
        # 界面显示相对分：第一名固定 1.000，绝对分保留在 raw_score
        self.assertAlmostEqual(editor.rows[0].score, 1.0)
        self.assertGreater(editor.rows[0].raw_score, 0.0)
        self.assertIn("筛相完成", editor.status.text())
        self.assertIn("化学约束未启用", editor.chem_hint.text())
        text = QApplication.clipboard().text()
        self.assertIn("score", text)
        self.assertIn("LaB6", text)

    def test_export_results_writes_csv(self):
        self._screen()
        editor = self.w.phase_editor
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "screen.csv"
            editor._export_results(path)
            text = path.read_text(encoding="utf-8-sig")
        self.assertIn("phase,score", text)
        self.assertIn("LaB6", text)

    def test_export_falls_back_to_default_outputs(self):
        """保存位置不可写时回退到默认输出目录（2026-11-02）。"""
        self._screen()
        editor = self.w.phase_editor
        from xrd_toolkit.gui import phase_workbench as gui_phase
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            blocker = root / "blocker"
            blocker.write_text("not a folder", encoding="utf-8")
            bad = blocker / "screen.csv"       # parent 是文件，mkdir 会失败
            fallback = root / "fallback"
            with mock.patch.object(gui_phase.paths, "default_outputs_dir",
                                   return_value=fallback):
                editor._export_results(str(bad))
            files = list(fallback.glob("phase_screen_*.csv"))
            self.assertTrue(files, editor.status.text())
            self.assertIn("已导出", editor.status.text())

    def test_export_button_opens_save_dialog_with_outputs_default(self):
        """导出候选 CSV：弹保存对话框，默认在 outputs，可自选位置。"""
        self._screen()
        editor = self.w.phase_editor
        from xrd_toolkit.gui import phase_workbench as gui_phase
        self.assertEqual(editor.export_btn.text(), "导出候选 CSV…")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fallback = root / "outputs"
            chosen = root / "my_choice"
            seen = {}

            def fake_save(_parent, title, default, filters, **kwargs):
                seen.update(title=title, default=default,
                            filters=filters, kwargs=kwargs)
                return (str(chosen), "CSV (*.csv)")

            with mock.patch.object(gui_phase.paths, "default_outputs_dir",
                                   return_value=fallback), \
                    mock.patch.object(gui_phase.QFileDialog,
                                      "getSaveFileName",
                                      side_effect=fake_save):
                editor.export_btn.click()
                QApplication.processEvents()
            # 说明：点的是候选表按键，不是真的写 default
            default_path = Path(seen["default"])
            self.assertEqual(default_path.parent, fallback)
            self.assertTrue(default_path.name.startswith("phase_screen_"))
            self.assertTrue(default_path.name.endswith(".csv"))
            self.assertIn("CSV", seen["filters"])
            self.assertEqual(seen["kwargs"].get("options"),
                             gui_phase.QFileDialog.DontUseNativeDialog)
            # 用户选择的非默认位置生成了文件（无后缀自动补 .csv）
            actual = root / "my_choice.csv"
            self.assertTrue(actual.is_file(), editor.status.text())
            text = actual.read_text(encoding="utf-8-sig")
            self.assertIn("phase,score", text)
            self.assertIn("LaB6", text)
            self.assertIn("my_choice", editor.status.text())
            # 取消保存：不写文件、状态提示
            with mock.patch.object(gui_phase.paths, "default_outputs_dir",
                                   return_value=fallback), \
                    mock.patch.object(gui_phase.QFileDialog,
                                      "getSaveFileName",
                                      return_value=("", "")):
                editor.export_btn.click()
                QApplication.processEvents()
            self.assertIn("已取消", editor.status.text())
            self.assertEqual(list(fallback.glob("*.csv")), [])

    def test_ebadf_error_is_explained(self):
        import errno

        from xrd_toolkit.gui.tasks import user_error_text
        msg = user_error_text(OSError(errno.EBADF, "Bad file descriptor"))
        self.assertIn("保存位置", msg)

    def test_send_to_refine_preselects_curve_and_cif(self):
        self._screen()
        editor = self.w.phase_editor
        chosen = editor.rows[0].path
        editor.send_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._phase_active)
        self.assertTrue(self.w._refine_active)
        self.assertEqual(self.w.refine_editor.curve_combo.currentData(),
                         f"1D|{PANEL_PATH}")
        self.assertEqual(self.w.refine_editor.cif_combo.currentData(),
                         str(chosen))
        self.assertEqual(self.w.refine_editor._extra_phase_paths, [],
                         "单相 [送去精修] 不应带入其他相")

    def test_multi_send_dialog_defaults_and_validation(self):
        """多相确认框：主相只在已选中，其他相默认全勾、可取消。"""
        from types import SimpleNamespace
        from PySide6.QtCore import Qt
        from xrd_toolkit.gui.phase_workbench import _MultiSendDialog
        rows = [
            SimpleNamespace(path=LAB6_CIF, score=1.0, raw_score=0.85,
                            note=""),
            SimpleNamespace(path=ROOT / "data" / "phase_library" / "Al_fcc.cif",
                            score=0.6, raw_score=0.5, note="可能衬底"),
            SimpleNamespace(
                path=ROOT / "data" / "phase_library" / "LiFePO4_olivine.cif",
                score=0.4, raw_score=0.3, note=""),
        ]
        dlg = _MultiSendDialog(rows, current_row=rows[0])
        try:
            self.assertEqual(dlg.main_combo.count(), 3)
            self.assertIs(dlg.main_row(), rows[0])
            self.assertEqual(dlg.extra_table.rowCount(), 2)
            self.assertEqual([row.path for row in dlg.extra_rows()],
                             [rows[1].path, rows[2].path])
            self.assertEqual(dlg.extra_table.item(0, 1).text(), "0.600")
            self.assertEqual(dlg.extra_table.item(0, 2).text(), "0.500")
            self.assertEqual(dlg.extra_table.item(0, 3).text(), "可能衬底")
            self.assertTrue(dlg.ok_button.isEnabled())
            # 改主相后列表里只留其余选中行，仍默认全勾
            dlg.main_combo.setCurrentIndex(1)
            self.assertIs(dlg.main_row(), rows[1])
            self.assertEqual([row.path for row in dlg.extra_rows()],
                             [rows[0].path, rows[2].path])
            # 全不勾时禁止送入并提示
            for r in range(dlg.extra_table.rowCount()):
                dlg.extra_table.item(r, 0).setCheckState(Qt.Unchecked)
            self.assertFalse(dlg.ok_button.isEnabled())
            self.assertIn("至少勾选一个", dlg.note_label.text())
            # 再勾一个即可
            dlg.extra_table.item(0, 0).setCheckState(Qt.Checked)
            self.assertTrue(dlg.ok_button.isEnabled())
            self.assertEqual([row.path for row in dlg.extra_rows()],
                             [rows[0].path])
            self.assertIn("送入精修", dlg.note_label.text())
        finally:
            dlg.close()
        # 任意行对象/任意路径格式（缺 score/raw_score/note 也能显示）
        bare = [
            SimpleNamespace(path=str(ROOT / "tmp-a.cif")),
            SimpleNamespace(path=str(ROOT / "sub" / ".." / "tmp-b.cif")),
        ]
        dlg2 = _MultiSendDialog(bare, current_row=SimpleNamespace(
            path=ROOT / "tmp-a.cif"))
        try:
            self.assertIs(dlg2.main_row(), bare[0])
            self.assertEqual(dlg2.extra_table.item(0, 1).text(), "0.000")
            self.assertEqual(dlg2.extra_table.item(0, 2).text(), "0.000")
            self.assertEqual(dlg2.extra_table.item(0, 3).text(), "")
            self.assertTrue(dlg2.ok_button.isEnabled())
        finally:
            dlg2.close()
        dlg3 = _MultiSendDialog(rows, current_row=rows[0],
                                default_lebail=False)
        try:
            self.assertIn("结构因子", dlg3.note_label.text())
            self.assertIn("结构因子", dlg3.hint_label.text())
        finally:
            dlg3.close()
        QApplication.processEvents()

    def test_multi_send_accepts_arbitrary_paths_and_formats(self):
        """任意临时相库/CIF 名/空格/路径格式（..、字符串）都能带入精修。"""
        from types import SimpleNamespace
        from PySide6.QtWidgets import QTableWidgetItem
        from xrd_toolkit.gui import phase_workbench as gui_phase
        from xrd_toolkit.gui.refine_workbench import _path_identity
        self._open_panel()
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        with tempfile.TemporaryDirectory(prefix="xrd any phase ") as folder:
            root = Path(folder)
            (root / "sub").mkdir()
            main_file = root / "alpha main.cif"
            extra1 = root / "beta_extra one.cif"
            extra2 = root / "beta_extra two.cif"
            for path in (main_file, extra1, extra2):
                path.write_text("data_placeholder\n", encoding="utf-8")
            alias_main = root / "sub" / ".." / "alpha main.cif"
            alias_extra2 = str(root / "sub" / ".." / "beta_extra two.cif")
            fake_rows = [
                SimpleNamespace(path=str(alias_main), score=1.0,
                                raw_score=0.9, note=""),
                SimpleNamespace(path=extra1, score=0.5, raw_score=0.4,
                                note="任意备注"),
                SimpleNamespace(path=alias_extra2, score=0.3, raw_score=0.2,
                                note=""),
            ]
            editor.rows = fake_rows
            editor.table.setRowCount(len(fake_rows))
            for i, row in enumerate(fake_rows):
                editor.table.setItem(i, 0, QTableWidgetItem(Path(row.path).stem))
            editor.table.setCurrentCell(0, 0)
            editor.table.selectRow(0)
            model = editor.table.selectionModel()
            idx = editor.table.model().index(1, 0)
            model.select(idx, QItemSelectionModel.Select
                         | QItemSelectionModel.Rows)
            QApplication.processEvents()
            editor._set_send_enabled(True)
            with mock.patch.object(gui_phase._MultiSendDialog, "exec",
                                   return_value=gui_phase.QDialog.Accepted):
                editor.multi_send_btn.click()
            QApplication.processEvents()
            refine = self.w.refine_editor
            self.assertIsNotNone(refine)
            self.assertEqual(
                _path_identity(refine.cif_combo.currentData()),
                _path_identity(main_file))
            # 主相在结构下拉里只出现一次（不同路径写法归一成同一份）
            same_main = [
                i for i in range(refine.cif_combo.count())
                if _path_identity(refine.cif_combo.itemData(i))
                == _path_identity(main_file)]
            self.assertEqual(len(same_main), 1)
            self.assertEqual(len(refine._extra_phase_paths), 1)
            self.assertEqual(
                _path_identity(refine._extra_phase_paths[0]),
                _path_identity(extra1))
            self.assertEqual(refine.extra_list.item(0).text(),
                             "beta_extra one")
            self.assertIn("beta_extra one", refine.status.text())

    def test_multi_send_to_refine_adds_extra_phases(self):
        """多选主相+其他相：确认后主相进精修，其他相追加并保留已有。"""
        from types import SimpleNamespace
        from PySide6.QtWidgets import QTableWidgetItem
        from xrd_toolkit.gui import phase_workbench as gui_phase
        self._open_panel()
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        self.assertFalse(editor.multi_send_btn.isEnabled())
        main_cif = LAB6_CIF
        extra_cif = ROOT / "data" / "phase_library" / "Al_fcc.cif"
        extra_cif2 = ROOT / "data" / "phase_library" / "LiFePO4_olivine.cif"
        fake_rows = [
            SimpleNamespace(path=main_cif, score=1.0, raw_score=0.85,
                            note=""),
            SimpleNamespace(path=extra_cif, score=0.6, raw_score=0.5,
                            note="可能衬底"),
            SimpleNamespace(path=extra_cif2, score=0.4, raw_score=0.3,
                            note=""),
        ]
        editor.rows = fake_rows
        editor.table.setRowCount(len(fake_rows))
        for i, row in enumerate(fake_rows):
            editor.table.setItem(i, 0, QTableWidgetItem(row.path.stem))
        editor.table.setCurrentCell(0, 0)
        editor.table.selectRow(0)
        model = editor.table.selectionModel()
        idx = editor.table.model().index(1, 0)
        model.select(idx, QItemSelectionModel.Select
                     | QItemSelectionModel.Rows)
        QApplication.processEvents()
        editor._set_send_enabled(True)
        self.assertEqual(len(editor._selected_rows()), 2)
        with mock.patch.object(gui_phase._MultiSendDialog, "exec",
                               return_value=gui_phase.QDialog.Accepted):
            editor.multi_send_btn.click()
        QApplication.processEvents()
        refine = self.w.refine_editor
        self.assertIsNotNone(refine)
        self.assertFalse(self.w._phase_active)
        self.assertTrue(self.w._refine_active)
        self.assertEqual(refine.curve_combo.currentData(),
                         f"1D|{PANEL_PATH}")
        self.assertEqual(refine.cif_combo.currentData(), str(main_cif))
        self.assertEqual(refine._extra_phase_paths, [Path(extra_cif)])
        self.assertEqual(refine.extra_list.count(), 1)
        self.assertIn("多相 1", refine.extra_btn.text())
        self.assertTrue(refine.chk_extra_lebail.isChecked())
        self.assertIn("已带入其他相", refine.status.text())
        self.assertIn(extra_cif.stem, refine.status.text())
        # 再次带入：已有其他相保留，重复跳过，新相追加
        editor._enter_refine_with(fake_rows[0], [fake_rows[1], fake_rows[2]])
        self.assertEqual(refine._extra_phase_paths,
                         [Path(extra_cif), Path(extra_cif2)])
        self.assertIn("跳过", refine.status.text())
        self.assertIn(extra_cif.stem, refine.status.text())
        # 主相与额外相路径相同时跳过，不加入
        editor._enter_refine_with(fake_rows[0], [fake_rows[0]])
        self.assertEqual(refine._extra_phase_paths,
                         [Path(extra_cif), Path(extra_cif2)])
        self.assertIn("与主相相同", refine.status.text())
        # 确认框文案跟随精修工作台当前默认强度设置
        refine.chk_extra_lebail.setChecked(False)
        dlg = editor._make_multi_send_dialog(fake_rows, fake_rows[0])
        try:
            self.assertIn("结构因子", dlg.note_label.text())
        finally:
            dlg.close()


class TestScreenNearMissReport(unittest.TestCase):
    """元素表漏 Mn 时，被删的 Mn 相近相要带回来并照样打分（2026-11-16）。"""

    @staticmethod
    def _worker(elements):
        from xrd_toolkit.gui.phase_workbench import _screen_worker
        tth, y = _synth(PANEL_PATH, {"wavelength_m": 1.223e-11}, 3000)
        return _screen_worker(
            tth, y, ROOT / "data" / "structures", elements,
            0.1223, 0.04, 5.0, 0.008)

    def test_missing_mn_reports_scored_near_misses(self):
        obs, rows, _zero, near = self._worker("Li Fe P O")
        self.assertGreaterEqual(obs.size, 3)
        self.assertTrue(rows)
        by_name = {r.name: r for r in near}
        self.assertIn("LiMn0.6Fe0.4PO4_olivine", by_name,
                      "漏写 Mn 时 LMFP 相必须进相近相")
        self.assertIn("Mn0.6Fe0.4PO4_heterosite", by_name)
        self.assertEqual(by_name["LiMn0.6Fe0.4PO4_olivine"].extra, ("Mn",))
        self.assertTrue(all(r.score > 0 for r in near))

    def test_full_elements_have_no_near_misses(self):
        _obs, rows, _zero, near = self._worker("Li Mn Fe P O Al")
        self.assertTrue(rows)
        self.assertEqual(near, [])


class TestElementNotes(unittest.TestCase):
    """两态元素只影响标注，不影响资格（2026-11-17）。"""

    def test_note_rules(self):
        from xrd_toolkit.gui.phase_workbench import _element_note
        self.assertEqual(_element_note({"Fe", "P", "O"}, {"Fe", "P"}, set()),
                         "")
        self.assertEqual(
            _element_note({"Al"}, {"Li", "Fe"}, {"Al"}),
            "可能为衬底/杂质")
        self.assertEqual(
            _element_note({"Al", "Fe", "P"}, {"Fe", "P"}, {"Al"}),
            "含 Al")

    def test_worker_tags_lab6_as_possible_substrate(self):
        tth, y = _synth(PANEL_PATH, {"wavelength_m": 1.223e-11}, 3000)
        from xrd_toolkit.gui.phase_workbench import _screen_worker
        _obs, rows, _zero, _near = _screen_worker(
            tth, y, ROOT / "data" / "structures", "",
            0.1223, 0.04, 5.0, 0.008,
            required="Li Fe P O", possible="Al")
        # 软化学约束会把不含 required 的 LaB6 降权，但必须保留并标注
        lab6 = [r for r in rows
                if r.path.name.startswith("LaB6")]
        self.assertTrue(lab6)
        self.assertEqual(lab6[0].note, "可能为衬底/杂质")
        self.assertAlmostEqual(lab6[0].chemistry_factor, 0.3)


if __name__ == "__main__":
    unittest.main()
