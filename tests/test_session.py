"""工作区续接：session.json 存/读/恢复（2026-12-02）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from xrd_toolkit.gui import sources as gui_sources  # noqa: E402
from xrd_toolkit.gui import session  # noqa: E402
from xrd_toolkit.gui.app import create_window  # noqa: E402

_app = QApplication.instance() or QApplication([])


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])


def _write_curve(path):
    x = np.linspace(2.0, 8.0, 120)
    y = 100.0 + 10.0 * np.sin(x)
    np.savetxt(path, np.column_stack([x, y]),
               header="2theta intensity", comments="# ")


class TestSession(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self._old_session = os.environ.get("XRD_SESSION")
        os.environ["XRD_SESSION"] = str(self.dir / "session.json")
        self.a = self.dir / "a.tif"
        self.a.write_bytes(b"0" * 32)
        self.curve = self.dir / "curve.txt"
        _write_curve(self.curve)

    def tearDown(self):
        if self._old_session is None:
            os.environ.pop("XRD_SESSION", None)
        else:
            os.environ["XRD_SESSION"] = self._old_session
        self._td.cleanup()

    def test_save_restore_files_checks_page_and_params(self):
        w = create_window()
        try:
            w.add_files([str(self.a), str(self.curve)], skip_duplicates=True)
            for src in gui_sources.all_sources(w):
                self.assertEqual(src.item.checkState(0), Qt.Unchecked)
                src.item.setCheckState(0, Qt.Checked)
            w.params["输出点数"].setValue(1234)
            w.cut_list = [(2.0, 3.0)]
            w.bg_anchors = {str(self.a): [(2.5, 10.0)]}
            w.entrance_buttons["处理"].click()
            path = session.save_session(w)
            self.assertTrue(path.is_file())
        finally:
            w.close()
        data = session.load_session()
        self.assertIsNotNone(data)
        self.assertEqual(len(data["files"]), 2)
        self.assertEqual(data["page"], "处理")

        w2 = create_window()
        try:
            summary = session.restore_session(w2, data)
            self.assertEqual(summary["files"], 2)
            self.assertEqual(summary["checked"], 2)
            self.assertEqual(w2.params["输出点数"].value(), 1234)
            self.assertEqual(w2.cut_list, [(2.0, 3.0)])
            self.assertEqual(w2.bg_anchors[str(self.a)], [(2.5, 10.0)])
            self.assertEqual(w2._last_entrance, "处理")
            kinds = {s.kind for s in gui_sources.all_sources(w2)}
            self.assertIn(gui_sources.RAW, kinds)
            self.assertIn(gui_sources.CURVE, kinds)
        finally:
            w2.close()

    def test_missing_file_is_skipped(self):
        w = create_window()
        try:
            w.add_files([str(self.a)], skip_duplicates=True)
            w.file_list.item(0).setCheckState(0, Qt.Checked)
            session.save_session(w)
        finally:
            w.close()
        self.a.unlink()
        data = session.load_session()
        w2 = create_window()
        try:
            summary = session.restore_session(w2, data)
            self.assertEqual(summary["files"], 0)
            self.assertEqual(summary["missing"], 1)
        finally:
            w2.close()

    def test_close_writes_only_when_enabled(self):
        Path(os.environ["XRD_SESSION"]).unlink(missing_ok=True)
        w = create_window()
        try:
            w.add_files([str(self.a)], skip_duplicates=True)
            w.close()
        finally:
            _APP.processEvents()
        self.assertIsNone(session.load_session(),
                          "create_window 默认不应写用户 session")
        w = create_window()
        try:
            w._session_enabled = True
            w.add_files([str(self.a)], skip_duplicates=True)
            w.close()
        finally:
            _APP.processEvents()
        self.assertIsNotNone(session.load_session())

    def test_startup_dialog_skipped_without_session(self):
        """没有 session 不弹启动对话框（项目配置入口已删除）。"""
        Path(os.environ["XRD_SESSION"]).unlink(missing_ok=True)
        w = create_window()
        try:
            with mock.patch.object(session.QMessageBox, "exec") as box_exec:
                session.offer_resume(w)
            box_exec.assert_not_called()
        finally:
            w.close()

    def test_corrupt_session_returns_none(self):
        Path(os.environ["XRD_SESSION"]).write_text("{oops", encoding="utf-8")
        self.assertIsNone(session.load_session())

    def test_curve_panel_is_reopened(self):
        w = create_window()
        try:
            w.add_files([str(self.curve)], skip_duplicates=True)
            src = gui_sources.all_sources(w)[0]
            key = w.open_view_source(src, "1D")
            w.plot_docks[key].figure_saved = True
            session.save_session(w)
        finally:
            w.close()
        data = session.load_session()
        self.assertEqual(len(data["panels"]), 1)
        w2 = create_window()
        try:
            summary = session.restore_session(w2, data)
            self.assertEqual(summary["panels"], 1)
            self.assertTrue(w2.plot_docks)
            dock = next(iter(w2.plot_docks.values()))
            dock.figure_saved = True
        finally:
            w2.close()


    def test_phase_workbench_results_are_restored(self):
        """v2：物相候选表 + 观测峰随 session 恢复，不重跑筛相。"""
        from xrd_toolkit.gui.phase_workbench import PhaseRow
        w = create_window()
        try:
            w.add_files([str(self.curve)], skip_duplicates=True)
            w.phase_btn.click()
            QApplication.processEvents()
            editor = w.phase_editor
            editor.manual_peaks_edit.setText("2.5, 3.5")
            idx = editor.second_combo.findData("Al_fcc.cif")
            self.assertGreaterEqual(idx, 0)
            editor.second_combo.setCurrentIndex(idx)
            editor._last_wavelength = 0.1223
            row = PhaseRow(
                path=ROOT / "data" / "phase_library" / "LaB6.cif",
                score=1.0, scale=1.0, coverage=0.8, purity=0.7,
                tth=np.array([2.0, 3.0]), intensity=np.array([1.0, 0.5]),
                raw_score=0.8)
            editor._on_screen_done(np.array([2.0, 3.0]), [row], 0.01, [])
            session.save_session(w)
        finally:
            w.hide()
            w.close()
            _APP.processEvents()
        data = session.load_session()
        self.assertEqual(data["open_workbench"], "phase")
        self.assertEqual(data["phase_state"]["second_phase_cif"],
                         "Al_fcc.cif")
        w2 = create_window()
        try:
            summary = session.restore_session(w2, data)
            self.assertEqual(summary["workbench"], "phase")
            self.assertIsNotNone(w2.phase_editor)
            self.assertEqual(len(w2.phase_editor.rows), 1)
            self.assertEqual(w2.phase_editor.table.rowCount(), 1)
            self.assertEqual(w2.phase_editor.rows[0].path.name, "LaB6.cif")
            self.assertEqual(w2.phase_editor.manual_peaks_edit.text(),
                             "2.5, 3.5")
            self.assertEqual(w2.phase_editor._second_phase_cif(),
                             "Al_fcc.cif")
            self.assertAlmostEqual(w2.phase_editor._last_wavelength, 0.1223)
        finally:
            w2.hide()
            w2.close()
            _APP.processEvents()

    def test_refine_workbench_result_is_restored(self):
        """v2：完整 FitResult（曲线 + 参数表）随 session 恢复。"""
        from xrd_toolkit.simulation.fit import FitResult
        w = create_window()
        try:
            w.add_files([str(self.curve)], skip_duplicates=True)
            w.refine_btn.click()
            QApplication.processEvents()
            editor = w.refine_editor
            tth = np.linspace(2.0, 8.0, 50)
            y = np.linspace(100.0, 50.0, 50)
            result = FitResult(
                params={"a": 4.15}, stderr={"a": 0.01}, rwp=5.0, rp=4.0,
                chi2=1.0, reduced_chi2=1.0, n_obs=50, n_params=1,
                success=True, message="ok", tth=tth, y_obs=y,
                y_calc=y * 0.99, residual=y - y * 0.99,
                background=np.full_like(y, 10.0), scale=1.0,
                initial={"a": 4.0}, phase_label="LaB6")
            custom_lib = self.dir / "custom_lib"
            custom_lib.mkdir()
            import shutil
            shutil.copy(ROOT / "data" / "phase_library" / "LaB6.cif",
                        custom_lib / "LaB6.cif")
            editor.lib_dir = custom_lib
            editor.refresh_cifs()
            editor._recipe_b_iso = 0.75
            editor.result = result
            editor._fit_meta = {"processed": False, "wavelength": 1.5406,
                                "cif": "", "free": ["a"]}
            editor._fit_result_note = ""
            editor._extra_options = {
                "/tmp/second_phase.cif": {"refine_cell": True,
                                          "free": ["size_um"]}}
            editor._fill_params(result)
            from xrd_toolkit.gui.refine_history import make_history_entry
            editor._restore_history([
                make_history_entry(result, editor._fit_meta,
                                   timestamp=1766200000.0, entry_id="h1"),
                make_history_entry(result, editor._fit_meta,
                                   timestamp=1766200100.0, entry_id="h2"),
            ])
            session.save_session(w)
        finally:
            w.hide()
            w.close()
            _APP.processEvents()
        data = session.load_session()
        self.assertEqual(data["open_workbench"], "refine")
        self.assertEqual(data["refine_state"]["lib_dir"],
                         str(custom_lib))
        w2 = create_window()
        try:
            summary = session.restore_session(w2, data)
            self.assertEqual(summary["workbench"], "refine")
            self.assertEqual(w2.refine_editor.lib_dir, custom_lib)
            self.assertEqual(w2.refine_editor.cif_combo.count(), 1)
            self.assertAlmostEqual(w2.refine_editor._recipe_b_iso, 0.75)
            self.assertIsNotNone(w2.refine_editor.result)
            self.assertAlmostEqual(w2.refine_editor.result.rwp, 5.0)
            self.assertEqual(w2.refine_editor.param_table.rowCount(), 1)
            self.assertEqual(
                w2.refine_editor._extra_options,
                {"/tmp/second_phase.cif": {"refine_cell": True,
                                           "free": ["size_um"]}})
            # 历次记录随 session 恢复；恢复结果显示不是新精修，不重复追加。
            self.assertEqual(
                [entry["id"] for entry in w2.refine_editor._history],
                ["h1", "h2"])
            self.assertTrue(w2.refine_editor.history_btn.isEnabled())
            dialog = w2.refine_editor._make_history_dialog()
            try:
                self.assertEqual(dialog.history_table.rowCount(), 2)
                self.assertEqual(dialog.combo_a.currentData(), 0)
                self.assertEqual(dialog.combo_b.currentData(), 1)
            finally:
                dialog.close()
        finally:
            w2.hide()
            w2.close()
            _APP.processEvents()

    def test_insitu_results_are_restored(self):
        """v2：批处理 PhaseSet + 逐帧行 + 表格随 session 恢复。"""
        from types import SimpleNamespace
        from xrd_toolkit.simulation.phase_set import generic_phase_set
        pset = generic_phase_set(
            [str(ROOT / "data" / "phase_library" / "LaB6.cif")],
            name="测试批处理")
        pset.views.presence_threshold = 0.3
        rows = [{"frame": 1, "file": "f1.tif", "status": "ok",
                 "usable": True, "rwp": 2.0}]
        with tempfile.TemporaryDirectory() as tmp:
            frame = Path(tmp) / "frame_1.tif"
            frame.write_bytes(b"x")
            w = create_window()
            try:
                w.insitu_btn.click()
                QApplication.processEvents()
                editor = w.insitu_editor
                editor.batch = SimpleNamespace(
                    phase_set=pset, rows=list(rows), instrument={"w": 1.0})
                editor._scheme_name = pset.name
                editor._scheme_views = pset.views
                editor._scheme_instrument = pset.instrument
                editor._batch_meta = {"data_dir": "", "source": "checked"}
                editor.frames = [frame]
                editor._use_checked = True
                editor._checked_frames = [frame]
                editor._data_dir_set = False
                session.save_session(w)
            finally:
                w.hide()
                w.close()
                _APP.processEvents()
            data = session.load_session()
            self.assertEqual(data["open_workbench"], "insitu")
            # 模拟旧 session：只有 4 份视图外观
            data["insitu_state"]["appearances"] = [{}, {}, {}, {}]
            w2 = create_window()
            try:
                summary = session.restore_session(w2, data)
                self.assertEqual(summary["workbench"], "insitu")
                editor = w2.insitu_editor
                self.assertEqual(len(editor.batch.rows), 1)
                self.assertEqual(editor.table.rowCount(), 1)
                # 勾选帧来源在恢复后仍保留帧，不被目录刷新清空
                self.assertTrue(editor._use_checked)
                self.assertEqual([p.name for p in editor.frames],
                                 ["frame_1.tif"])
                self.assertIn("文件栏勾选", editor.data_label.text())
                # 旧 session 的 4 份外观补到 5 份
                self.assertEqual(len(editor._appearances), 5)
                # 方案里的存在阈值恢复后同步到左栏控件
                self.assertAlmostEqual(
                    editor.presence_threshold.value(), 30.0)
                # 结构页恢复后已经画过，切过去不再 IndexError
                editor.view_tabs.setCurrentIndex(4)
                QApplication.processEvents()
                self.assertTrue(len(editor.structure_fig.axes) >= 1)
            finally:
                w2.hide()
                w2.close()
                _APP.processEvents()


if __name__ == "__main__":
    unittest.main()
