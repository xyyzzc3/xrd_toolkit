"""原位工作台的窗口级测试（2026-10-30）。

真拟合每帧要数秒，这里只测 GUI 的编排：用假 batch 逐帧返回结果，
验证表/趋势图/CSV/摘要都按帧推进；另测进出与五种工作台互斥。
引擎本身的纯函数测试在 `tests/test_fit_insitu.py`。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

from PySide6.QtWidgets import QApplication  # noqa: E402
from unittest import mock  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:  # 直接运行本文件
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

import xrd_toolkit.gui.insitu_workbench as insitu_gui  # noqa: E402
from xrd_toolkit.gui import app as gui_app  # noqa: E402


def setUpModule():
    _support.setUpModule()


def _fake_row(i):
    return {
        "frame": i, "file": f"frame_{i:03d}.tif", "status": "ok",
        "usable": True, "rwp": 2.0 + i * 0.1, "rp": 1.5,
        "f_rich": 0.9 - i * 0.05, "f_poor": 0.1 + i * 0.05,
        "f_rich_esd": 0.01,
        "wt_rich": 90.0 - i * 5.0, "wt_poor": 10.0 + i * 5.0,
        "wt_Al": 45.0,
        "rich_a": 10.35, "rich_b": 6.02, "rich_c": 4.70,
        "rich_a_esd": 0.001, "rich_b_esd": 0.001, "rich_c_esd": 0.001,
        "poor_a": 10.17, "poor_b": 5.82, "poor_c": 4.78,
        "poor_a_esd": 0.01, "poor_b_esd": 0.01, "poor_c_esd": 0.01,
        "al_a": 4.061, "al_ref": 25.0,
        "t_load_s": 0.1, "t_integrate_s": 0.2, "t_bg_s": 0.0,
        "t_fit_s": 1.0, "t_total_s": 1.3,
    }


def _fake_result(i):
    """够 draw_fit / 模型无关检查用的鸭子类型 FitResult。"""
    tth = np.linspace(1.0, 8.0, 500)
    base = 100.0 + 5.0 * (tth - 1.0)
    y = base.copy()
    rich_amp = 220.0 * (1.0 - 0.15 * i)
    poor_amp = 40.0 + 30.0 * i
    for amp, center, width in ((rich_amp, 1.355, 0.014),
                               (poor_amp, 1.430, 0.014),
                               (300.0, 3.0, 0.02)):
        y += amp * np.exp(-0.5 * ((tth - center) / width) ** 2)
    y_calc = y * 0.98
    return SimpleNamespace(
        tth=tth, y_obs=y, y_calc=y_calc, background=base,
        residual=y - y_calc, rwp=2.0 + 0.1 * i, rp=1.5,
        peak_tth=np.array([1.355, 1.430, 3.0]),
        extra_peak_tth={"LMFP_poor": np.array([1.430, 3.2]),
                        "Al": np.array([2.0, 4.0])},
        phase_label="LMFP_rich",
        report=lambda: f"frame {i} report",
    )


class _FakeBatch:
    def __init__(self):
        self.rows = []
        self.fitted = []
        self.mask = None

    def fit_frame(self, path):
        i = len(self.rows) + 1
        row = _fake_row(i)
        row["file"] = Path(path).name
        self.rows.append(row)
        self.fitted.append((i, Path(path), _fake_result(i),
                            row["f_rich"], row["status"]))
        return row


class TestInSituWorkbench(unittest.TestCase):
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

    def test_use_checked_files_as_frames(self):
        """文件栏勾选的原始图可以当帧序列（2026-11-11）。"""
        files = _tmp_files(3, prefix="insitu_")
        add_checked(self.w, [str(p) for p in files])
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        editor.checked_btn.click()
        QApplication.processEvents()
        self.assertTrue(editor._use_checked)
        self.assertEqual([p.name for p in editor.frames],
                         sorted(p.name for p in files))
        self.assertIn("文件栏勾选", editor.data_label.text())
        # 换回文件夹会把勾选来源清掉（不混着用）
        with mock.patch.object(
                insitu_gui.QFileDialog, "getExistingDirectory",
                return_value=str(files[0].parent)):
            editor._choose_data()
        QApplication.processEvents()
        self.assertFalse(editor._use_checked)

    def test_checked_frames_order_and_limit_match_folder_mode(self):
        """两种帧来源的排序/帧数上限一致（2026-12-21）。

        目录扫描按尾部帧号（frame_2 在 frame_10 前）并支持所有原始图像
        格式；勾选帧以前按字典序且改上限不重算，顺序/帧数会和目录模式
        不一样，种子链和结构图结果就跟着漂。
        """
        with tempfile.TemporaryDirectory(prefix="xrd_insitu_order_") as tmp:
            folder = Path(tmp)
            names = ["frame_10.tif", "frame_2.tif", "frame_1.tif",
                     "frame_11.tiff"]
            files = []
            for name in names:
                path = folder / name
                path.write_bytes(b"x")
                files.append(path)
            add_checked(self.w, [str(p) for p in files])
            self.w.insitu_btn.click()
            QApplication.processEvents()
            editor = self.w.insitu_editor
            editor.checked_btn.click()
            QApplication.processEvents()
            expected = ["frame_1.tif", "frame_2.tif", "frame_10.tif",
                        "frame_11.tiff"]
            self.assertEqual([p.name for p in editor.frames], expected)
            editor.limit.setValue(2)
            QApplication.processEvents()
            self.assertEqual([p.name for p in editor.frames],
                             expected[:2])
            self.assertEqual(editor.data_label.text(), "文件栏勾选（2 帧）")
            # 同一批文件走「选文件夹」：顺序和帧数必须完全相同
            editor.limit.setValue(0)
            with mock.patch.object(
                    insitu_gui.QFileDialog, "getExistingDirectory",
                    return_value=str(folder)):
                editor._choose_data()
            QApplication.processEvents()
            self.assertFalse(editor._use_checked)
            self.assertEqual([p.name for p in editor.frames], expected)

    def test_enter_exit_and_mutual_exclusion(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._insitu_active)
        self.assertEqual(self.w.insitu_btn.text(), "退出序列批处理")
        self.assertEqual(self.w.mode_label.text(), "序列批处理模式")
        self.assertTrue(self.w.insitu_dock.isVisible())
        self.assertTrue(self.w.insitu_dock.isMaximized(),
                        "进工作台应把工作区子窗口铺满（2026-11-12）")
        self.assertFalse(self.w.isMaximized(), "主窗口不应被最大化")
        self.assertFalse(self.w.param_dock.isVisible())
        self.assertFalse(self.w.log_dock.isVisible())
        self.assertTrue(self.w._center_workspace_page.isHidden(), "工作台里分析页（含底部横带）应隐藏")

        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._insitu_active, "精修应把序列批处理退掉")
        self.assertTrue(self.w._refine_active)
        self.assertTrue(self.w.refine_dock.isMaximized())
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._bottom_strip.isHidden(),
                        "没有打开图面板时底部横带不显示（不占壁纸）")
        sub = self.w.mdi.addSubWindow(QWidget())
        sub.resize(200, 150)
        sub.show()
        QApplication.processEvents()
        self.assertFalse(self.w._bottom_strip.isHidden(),
                         "打开图面板后底部横带才出现")
        sub.close()
        sub.deleteLater()
        QApplication.processEvents()
        self.assertTrue(self.w._bottom_strip.isHidden())

        self.w.insitu_btn.click()
        QApplication.processEvents()
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._insitu_active, "物相应把序列批处理退掉")
        self.assertTrue(self.w._phase_active)
        self.assertTrue(self.w.phase_dock.isMaximized())
        self.w.phase_btn.click()
        QApplication.processEvents()

        self.w.insitu_btn.click()
        QApplication.processEvents()
        self.w.mask_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._insitu_active, "掩膜应把序列批处理退掉")
        self.assertTrue(self.w._mask_active)
        self.assertTrue(self.w.mask_dock.isMaximized())
        self.w.mask_btn.click()
        QApplication.processEvents()

        self.w.insitu_btn.click()
        QApplication.processEvents()
        with mock.patch.object(gui_app, "_calib_has_target",
                               return_value=True):
            self.w.calib_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._insitu_active, "校准应把序列批处理退掉")
        self.assertTrue(self.w.calib_btn.isChecked())
        self.w.calib_btn.click()
        QApplication.processEvents()

        self.w.insitu_btn.click()
        QApplication.processEvents()
        self.w.entrance_buttons["1D"].click()
        QApplication.processEvents()
        self.assertFalse(self.w._insitu_active, "点分析入口应退出序列批处理")

    def test_run_chains_frames_and_writes_csv(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            data = folder / "data"
            data.mkdir()
            for i in (1, 2, 3):
                (data / f"frame_{i:03d}.tif").write_bytes(b"")
            self._apply_lmfp(editor)
            editor.data_dir = data
            editor._data_dir_set = True
            editor.outdir = folder / "out"
            editor.limit.setValue(3)
            editor._refresh_data_label()
            self.assertEqual(len(editor.frames), 3)

            with mock.patch.object(insitu_gui, "_prepare_worker",
                                   lambda *a, **k: _FakeBatch()):
                editor.start_btn.click()
                # 2026-11-17：帧进度条 = 总帧数已知的 k/n
                self.assertTrue(editor.frame_progress.isVisible())
                self.assertEqual(editor.frame_progress.maximum(), 3)
                ok = _wait_until(
                    lambda: editor.start_btn.isEnabled()
                    and editor.table.rowCount() == 3, timeout_ms=10000)
            self.assertTrue(ok, "批量没有在 10 秒内完成")
            self.assertFalse(editor.frame_progress.isVisible(),
                             "批完进度条应收起来")
            self.assertIn("完成", editor.status.text())
            self.assertEqual(len(editor.batch.rows), 3)
            self.assertEqual(editor._batch_meta["data_dir"], str(data))
            csv_text = (folder / "out" / "insitu_fit.csv").read_text(
                encoding="utf-8")
            self.assertEqual(len(csv_text.splitlines()), 4)
            self.assertTrue(
                (folder / "out" / "fit_summary.txt").is_file())
            self.assertGreaterEqual(len(editor.fig.axes), 2)

    def test_result_table_file_name_shows_full_name_on_hover(self):
        """序列批处理结果表：「文件」列悬停显示完整文件名（2026-12-03）。

        用户："批处理的文件名也会显示不全"——结果表列多、窗口窄时
        「文件」列会被省略号截断；tooltip 放完整文件名。
        """
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            self._run_fake_batch(editor, Path(folder))
            col = editor._table_keys.index("file")
            self.assertEqual(editor.table.rowCount(), 3)
            for i in range(editor.table.rowCount()):
                item = editor.table.item(i, col)
                self.assertIsNotNone(item)
                self.assertEqual(item.toolTip(), editor.batch.rows[i]["file"],
                                 "文件列悬停应显示完整文件名")

    def _apply_lmfp(self, editor):
        """默认是通用空相表（2026-11-18）：跑批前先选 LMFP 预设。"""
        combo = editor.preset_combo
        combo.setCurrentIndex(combo.findData("lmfp"))
        combo.activated.emit(combo.currentIndex())
        QApplication.processEvents()

    def _run_fake_batch(self, editor, folder):
        data = folder / "data"
        data.mkdir()
        for i in (1, 2, 3):
            (data / f"frame_{i:03d}.tif").write_bytes(b"")
        self._apply_lmfp(editor)
        editor.data_dir = data
        editor._data_dir_set = True
        editor.outdir = folder / "out"
        editor.limit.setValue(3)
        editor._refresh_data_label()
        with mock.patch.object(insitu_gui, "_prepare_worker",
                               lambda *a, **k: _FakeBatch()):
            editor.start_btn.click()
            ok = _wait_until(
                lambda: editor.start_btn.isEnabled()
                and editor.table.rowCount() == 3, timeout_ms=10000)
        self.assertTrue(ok, "批量没有在 10 秒内完成")

    def test_instrument_parameters_are_shown(self):
        """仪器参数（zero/U/V/W/X/Y）看得见（2026-11-18）。"""
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        editor.batch = SimpleNamespace(
            instrument={"zero": 0.0017, "u": 81.34, "v": -2.28,
                        "w": 0.494, "x": 0.168, "y": 0.24},
            phase_set=None, rows=[])
        editor._refresh_instrument_label()
        text = editor.instrument_params_label.text()
        for name in ("zero", "u", "v", "w", "x", "y"):
            self.assertIn(name, text)
        self.assertIn("81.34", text)

    def test_phase_table_columns_have_room(self):
        """相表列放得下控件文字：'结构因子'四个字不再被裁（2026-11-18）。"""
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        self._apply_lmfp(editor)
        table = editor.phase_table
        self.assertGreaterEqual(table.columnWidth(3), 110,
                                "强度列放不下「结构因子」")
        combo = table.cellWidget(0, 3)
        self.assertGreaterEqual(table.columnWidth(3),
                                combo.sizeHint().width(),
                                "强度下拉被列宽裁掉")

    def test_rename_changes_figure_legend(self):
        """改名要真的改到图上（2026-11-18 用户："Li rich 这些怎么改"）。"""
        from xrd_toolkit.gui import insitu_phase_table as pt

        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            self._run_fake_batch(editor, Path(folder))
            # 默认不画顶部图例；这个测试专门查改名 -> 图例
            editor._scheme_views.show_legend = True
            editor._draw_summary()
            editor.phase_table.setCurrentCell(0, 1)

            class _Dlg:
                def __init__(self, *args, **kwargs):
                    pass

                def exec(self):
                    return pt.QDialog.Accepted

                def values(self):
                    return ("富锂相", "Li-rich custom")

            with mock.patch.object(pt, "_NamesDialog", _Dlg):
                editor._rename_phase()
            QApplication.processEvents()
            texts = []
            for ax in editor.summary_fig.axes:
                legend = ax.get_legend()
                if legend is not None:
                    texts += [t.get_text() for t in legend.get_texts()]
            for legend in editor.summary_fig.legends:
                texts += [t.get_text() for t in legend.get_texts()]
            self.assertTrue(any("Li-rich custom" in text for text in texts),
                            f"图例没跟着改名：{texts}")

    def test_switching_scheme_pauses_a_running_batch(self):
        """跑批中切方案 = 暂停（2026-11-18 用户："切就暂停"）。

        旧行为：方案切换把 self.batch 清成 None，在途帧的回调回来找
        batch.fit_frame 抛 AttributeError，界面卡在"停止亮着、开始灰着、
        进度条不动"。现在切换前先暂停：按钮恢复、进度收起，在途帧结果
        丢弃，不往新相表里塞旧方案的行。
        """
        import time as _time

        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            data = folder / "data"
            data.mkdir()
            for i in (1, 2, 3):
                (data / f"frame_{i:03d}.tif").write_bytes(b"")
            self._apply_lmfp(editor)
            editor.data_dir = data
            editor._data_dir_set = True
            editor.outdir = folder / "out"
            editor.limit.setValue(3)
            editor._refresh_data_label()

            class _SlowBatch(_FakeBatch):
                def fit_frame(self, path):
                    _time.sleep(0.3)
                    return super().fit_frame(path)

            with mock.patch.object(insitu_gui, "_prepare_worker",
                                   lambda *a, **k: _SlowBatch()):
                editor.start_btn.click()
                self.assertTrue(_wait_until(
                    lambda: editor.batch is not None
                    and editor._task is not None
                    and not editor.start_btn.isEnabled(),
                    timeout_ms=5000), "批次没开始跑")
                combo = editor.preset_combo
                combo.setCurrentIndex(combo.findData("generic"))
                combo.activated.emit(combo.currentIndex())
                QApplication.processEvents()
            self.assertTrue(editor.start_btn.isEnabled(), "暂停后应能再开始")
            self.assertFalse(editor.stop_btn.isEnabled())
            self.assertFalse(editor.frame_progress.isVisible())
            self.assertEqual(editor.phase_table.rowCount(), 0)
            self.assertIn("批处理设置：通用", editor.status.text())
            # 等在途那一帧算完：回调已丢弃，不能把行塞进新相表
            for _ in range(20):
                QApplication.processEvents()
                _time.sleep(0.05)
            self.assertEqual(editor.table.rowCount(), 0,
                             "暂停前的在途帧不应写入新方案的结果表")

    def test_four_views_and_single_frame_fit(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            self._run_fake_batch(editor, folder)
            self.assertEqual(editor.view_tabs.count(), 5)
            # 4 面板 + 底部相存在条带（2026-12-12）
            self.assertEqual(len(editor.fig.axes), 5)

            editor.view_tabs.setCurrentIndex(1)
            QApplication.processEvents()
            # 4 面板 + 存在条带 + 参考相 wt% 小面板
            self.assertEqual(len(editor.summary_fig.axes), 6)

            editor.view_tabs.setCurrentIndex(3)
            QApplication.processEvents()
            # 3 个 panel + twinx 的右轴
            self.assertEqual(len(editor.mi_fig.axes), 4)

            editor.view_tabs.setCurrentIndex(4)
            QApplication.processEvents()
            # Δa / Δc / ΔV / V/Z 四个小面板
            self.assertEqual(len(editor.structure_fig.axes), 4)
            labels = {ax.get_label() for ax in editor.structure_fig.axes}
            self.assertIn("structure-vz", labels)
            vz = next(ax for ax in editor.structure_fig.axes
                      if ax.get_label() == "structure-vz")
            self.assertIn("V/Z", vz.get_ylabel())
            from matplotlib.container import ErrorbarContainer
            self.assertTrue(any(isinstance(item, ErrorbarContainer)
                                for item in vz.containers),
                            "V/Z 面板应画误差棒（2026-12-21）")

            editor.table.cellDoubleClicked.emit(0, 0)
            QApplication.processEvents()
            self.assertEqual(editor.view_tabs.currentIndex(), 2)
            self.assertIs(editor.view_tabs.currentWidget(),
                          editor.view_scrolls[2])
            self.assertIs(editor.fit_canvas.parentWidget(),
                          editor.view_scrolls[2].viewport())
            self.assertEqual(len(editor.fit_fig.axes), 3)
            self.assertTrue(editor.copy_report_btn.isEnabled())
            editor._copy_fit_report()
            self.assertIn("frame 1 report",
                          QApplication.clipboard().text())

            out = folder / "fit.png"
            # 2026-11-11 起保存走与面板共用的选项弹窗（plot_export 里
            # 的 QFileDialog 才是真正弹框的那个）
            from xrd_toolkit.gui import plot_export as gui_plot_export
            with mock.patch.object(gui_plot_export, "_ask_save_options",
                                   return_value={"dpi": 300, "fmt": "png"}), \
                 mock.patch.object(gui_plot_export.QFileDialog,
                                   "getSaveFileName",
                                   return_value=(str(out), "PNG (*.png)")):
                editor.save_btn.click()
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 1000)

    def test_fraction_mode_combo_switches_wt_and_f(self):
        """分数口径下拉：LMFP 预设默认 wt%，可切回 f，图和方案都跟着走。"""
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            self._run_fake_batch(editor, Path(folder))
            self.assertEqual(editor.fraction_mode.currentData(), "wt")
            self.assertEqual(editor.fig.axes[0].get_ylim(), (0.0, 100.0))
            editor.fraction_mode.setCurrentIndex(
                editor.fraction_mode.findData("f"))
            QApplication.processEvents()
            self.assertFalse(editor._scheme_views.show_wt)
            self.assertFalse(editor._phase_set().views.show_wt)
            self.assertEqual(editor.fig.axes[0].get_ylim(), (0.0, 1.0))
            self.assertEqual(editor.summary_fig.axes[0].get_ylim(),
                             (-0.02, 1.02))
            editor.fraction_mode.setCurrentIndex(
                editor.fraction_mode.findData("wt"))
            QApplication.processEvents()
            self.assertTrue(editor._phase_set().views.show_wt)
            self.assertEqual(editor.fig.axes[0].get_ylim(), (0.0, 100.0))

    def test_display_options_apply_to_figures(self):
        """「显示…」写回方案并重画：图层、隐藏相、结构面板。"""
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            self._run_fake_batch(editor, Path(folder))
            editor._apply_display_values({
                "flags": {"show_presence": False, "show_qc": True,
                          "show_reference": True, "show_rp": True,
                          "show_status": True, "show_shade": True,
                          "show_cif_marks": True, "show_legend": True},
                "hidden": ["poor"],
                "panels": ["vol", "vz"],
            })
            self.assertFalse(editor._scheme_views.show_presence)
            self.assertTrue(editor._scheme_views.show_rp)
            self.assertEqual(editor._scheme_views.hidden_phases, ("poor",))
            self.assertEqual(editor._scheme_views.structure_panels,
                             ("vol", "vz"))
            self.assertEqual(len(editor.fig.axes), 4)   # 条带已关
            self.assertEqual(len(editor.structure_fig.axes), 2)
            labels = [line.get_label()
                      for line in editor.summary_fig.axes[3].lines]
            self.assertIn("Rp", labels)

    def test_presence_threshold_control_updates_views_and_plot(self):
        """左栏「存在阈值」可调：写回方案/当前批次并重画条带（2026-12-21）。"""
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            self._run_fake_batch(editor, Path(folder))
            self.assertAlmostEqual(editor.presence_threshold.value(), 20.0)
            editor.presence_threshold.setValue(25.0)
            QApplication.processEvents()
            self.assertAlmostEqual(
                editor._scheme_views.presence_threshold, 0.25)
            self.assertAlmostEqual(
                editor._phase_set().views.presence_threshold, 0.25)
            strip = next(ax for ax in editor.summary_fig.axes
                         if ax.get_label() == "phase-presence")
            self.assertIn("≥ 25%", strip.get_title(loc="left"))
            self.assertIn("25%", editor.status.text())

    def test_top_cards_equal_width_and_fill_row(self):
        """宽窗下三张顶部卡片等宽均分整行（2026-12-31）。"""
        from PySide6.QtWidgets import QWidget
        self.w.resize(1500, 950)
        self.w.show()
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        top = editor.findChild(QWidget, "insitu_top_bar")
        lay = top.layout()
        self.assertEqual(lay.count(), 3)
        widths = []
        rights = []
        for i in range(lay.count()):
            g = lay.itemAt(i).widget()
            widths.append(g.width())
            rights.append(g.x() + g.width())
        self.assertLessEqual(max(widths) - min(widths), 2,
                             f"三张卡片应等宽：{widths}")
        self.assertGreaterEqual(max(rights), top.width() - 12,
                                "三张卡片应铺满整行")

    def test_top_bar_wraps_instead_of_squeezing(self):
        """窄窗口顶部按组换行，不压扁按钮、不相互遮挡（2026-12-21）。"""
        from PySide6.QtWidgets import QPushButton, QWidget
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        self.w.resize(960, 760)
        for _ in range(5):
            QApplication.processEvents()
        top = editor.findChild(QWidget, "insitu_top_bar")
        self.assertIsNotNone(top)
        lay = top.layout()
        rects = []
        for i in range(lay.count()):
            group = lay.itemAt(i).widget()
            rects.append(group.geometry())
            for btn in group.findChildren(QPushButton):
                self.assertGreaterEqual(
                    btn.width(), btn.sizeHint().width(),
                    f"{btn.text()} 被压扁")
                right = (btn.mapTo(group, btn.rect().topLeft()).x()
                         + btn.width())
                self.assertLessEqual(right, group.width() + 1)
        self.assertGreaterEqual(len({r.y() for r in rects}), 2,
                                "窄窗口顶部控件应换行")
        for i, a in enumerate(rects):
            self.assertLessEqual(a.right(), top.width() + 1)
            self.assertLessEqual(a.bottom(), top.height() + 1)
            for b in rects[i + 1:]:
                self.assertFalse(a.intersects(b))

    def test_mask_card_and_sidebar_toggle_are_separated(self):
        """掩膜独立成卡；侧栏按钮放到视图标签栏右上角，不再混在掩膜里。"""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel, QWidget
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        top = editor.findChild(QWidget, "insitu_top_bar")
        self.assertIsNotNone(top)
        self.assertIs(
            editor.view_tabs.cornerWidget(Qt.Corner.TopRightCorner),
            editor.side_toggle)
        self.assertFalse(top.isAncestorOf(editor.side_toggle),
                         "侧栏按钮不应在顶部卡片里")
        self.assertTrue(top.isAncestorOf(editor.mask_btn))
        self.assertTrue(top.isAncestorOf(editor.mask_label))
        texts = [lb.text() for lb in top.findChildren(QLabel)]
        self.assertIn("掩膜", texts)
        self.assertNotIn("掩膜与视图", texts)

    def test_view_canvases_are_scrollable_with_minimum_size(self):
        """画布有可读最小尺寸，窗口不够大时滚动而不叠字（2026-12-21）。"""
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        self.assertEqual(len(editor.view_scrolls), 5)
        for area, canvas in zip(
                editor.view_scrolls,
                (editor.canvas, editor.summary_canvas, editor.fit_canvas,
                 editor.mi_canvas, editor.structure_canvas)):
            self.assertIs(area.widget(), canvas)
            self.assertGreaterEqual(canvas.minimumWidth(), 620)
            self.assertGreaterEqual(canvas.minimumHeight(), 320)
        self.assertIs(editor.view_tabs.currentWidget(),
                      editor.view_scrolls[0])

    def test_display_dialog_presets(self):
        from xrd_toolkit.gui.insitu_workbench import _DisplayDialog
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        self._apply_lmfp(editor)
        dialog = _DisplayDialog(editor, editor._scheme_views,
                                editor._phase_set().phases)
        dialog._apply_preset(True)
        values = dialog.values()
        self.assertTrue(all(values["flags"].values()))
        dialog._apply_preset(False)
        values = dialog.values()
        self.assertFalse(values["flags"]["show_rp"])
        self.assertFalse(values["flags"]["show_status"])
        self.assertTrue(values["flags"]["show_presence"])

    def test_workbench_appearance_is_reapplied(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        editor._appearances[0] = {"title": "Custom in-situ",
                                  "xlabel": "Q", "grid": True}
        editor._draw_trends()
        ax = editor.fig.axes[0]
        self.assertEqual(ax.get_title(), "Custom in-situ")
        self.assertEqual(ax.get_xlabel(), "Q")
        self.assertEqual(ax.get_yscale(), "linear")

    def test_top_row_labels_are_not_covered(self):
        """长数据路径不能把右上角的 mask 灰字压到按钮底下（2026-11-03）。"""
        self.w.resize(1600, 1000)
        self.w.show()
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        editor.data_label.setText(
            "/Users/bryan/Data/XRD/lmfpdata（81 帧）")
        editor.mask_label.setText("掩膜：lmfp1_lab6_mask.npy")
        QApplication.processEvents()
        self.assertGreaterEqual(editor.mask_label.width(), 150)
        self.assertLessEqual(editor.data_label.width(), 420)
        self.assertFalse(
            editor.mask_label.geometry().intersects(
                editor.mask_btn.geometry()),
            "掩膜灰字不能被『选掩膜…』按钮遮住")
        self.assertFalse(
            editor.mask_label.geometry().intersects(
                editor.mask_clear_btn.geometry()),
            "mask 灰字不能被『清除』按钮遮住")

    def test_frame_without_fit_shows_message(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            self._run_fake_batch(editor, folder)
            editor.batch.fitted.clear()
            editor.table.cellDoubleClicked.emit(0, 0)
            QApplication.processEvents()
            self.assertIn("没有拟合结果", editor.status.text())
            self.assertFalse(editor.copy_report_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
