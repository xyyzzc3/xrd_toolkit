"""外部 1D 文本曲线（2026-12-02）。

覆盖四件事：
  * 解析器认注释 / CSV 表头 / 三列（xye）并按 2θ 排序；
  * 文件栏条目自动认成 `CURVE`，双击走 1D（不积分）；
  * `load_product` 直接读原文；
  * 处理产物记的 `base_key = curve:<路径>` 能按原文件重做。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtCore import Qt  # noqa: E402

from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.gui import sources as gui_sources  # noqa: E402
from xrd_toolkit.services.calibrants import calibrant_2theta  # noqa: E402
from xrd_toolkit.services import stage_cache  # noqa: E402
from xrd_toolkit.services.curve_loader import load_curve_file  # noqa: E402

_QT_APP = None


def setUpModule():
    global _QT_APP
    from PySide6.QtWidgets import QApplication
    _QT_APP = QApplication.instance() or QApplication([])
    stage_cache.CACHE_ROOT = Path(tempfile.mkdtemp(prefix="xrd_curve_test_"))


def _write_curve(path, n=120):
    x = np.linspace(3.0, 9.0, n)
    y = 500.0 + 20.0 * np.sin(x)
    np.savetxt(path, np.column_stack([x, y]),
               header="2theta intensity", comments="# ")
    return x, y


class TestCurveParser(unittest.TestCase):
    def test_reads_header_comments_and_three_columns(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.xye"
            x = np.linspace(3.0, 9.0, 60)
            y = 100.0 + x
            # GSAS 风格：x y sigma，第一行表头，中间夹注释
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# comment\n2theta intensity sigma\n")
                for xi, yi in zip(x[::-1], y[::-1]):   # 故意倒序
                    fh.write(f"{xi:.6f} {yi:.6f} 1.0\n")
            got_x, got_y = load_curve_file(path)
        self.assertEqual(got_x.size, 60)
        self.assertTrue(np.all(np.diff(got_x) > 0))
        self.assertAlmostEqual(float(got_y[0]), float(y[0]))

    def test_too_few_rows_raises(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.txt"
            path.write_text("1 2\n3 4\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_curve_file(path)


class TestCurveSource(unittest.TestCase):
    def test_source_detects_curve_and_reads_product(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            _write_curve(path)
            src = gui_sources.make_source(
                path, kind=gui_sources.CURVE,
                key=gui_sources.curve_key(path))
            self.assertEqual(src.kind, gui_sources.CURVE)
            self.assertEqual(gui_sources.source_id(src), gui_sources.curve_key(path))
            got = gui_sources.load_product(src)
            self.assertIsNotNone(got)
            self.assertEqual(got[0].size, 120)
            self.assertIn("外部 1D", gui_sources.describe_source(src))

    def test_set_item_source_auto_detects_text_file(self):
        from xrd_toolkit.gui.files.model import FileItem
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.csv"
            path.write_text("x,y\n" + "\n".join(
                f"{i},{i * 2}" for i in range(30)), encoding="utf-8")
            item = FileItem([path.name])
            gui_sources.set_item_source(item, path)
            src = gui_sources.source_of(item)
        self.assertEqual(src.kind, gui_sources.CURVE)
        self.assertEqual(src.key, gui_sources.curve_key(path))


class TestCurveInFileDock(unittest.TestCase):
    """drag-in → 文件栏 → 双击/打开 1D：不积分、直接画文本曲线。"""

    def setUp(self):
        from xrd_toolkit.gui.app import create_window
        self.w = create_window()
        self.w.show()
        _QT_APP.processEvents()

    def tearDown(self):
        for dock in getattr(self.w, "plot_docks", {}).values():
            dock.figure_saved = True      # 关窗别弹"图还没保存"
        self.w.close()
        _QT_APP.processEvents()

    def test_processing_external_curve_creates_product(self):
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            _write_curve(path)
            add_files(self.w, [str(path)])
            _QT_APP.processEvents()
            item = self.w.file_list.item(0)
            item.setCheckState(0, Qt.Checked)
            src = gui_sources.source_of(item)
            key = self.w.open_view_source(src, "1D")
            self.w.plot_docks[key].figure_saved = True
            self.w.params["平滑曲线"].setChecked(True)
            self.w.params["平滑窗口 (°)"].setValue(0.1)
            self.w.proc_batch_btn.click()
            _QT_APP.processEvents()
            log = self.w.log_text.toPlainText()
            self.assertIn("批量处理完成：1/1", log)
            kinds = {s.kind for s in gui_sources.all_sources(self.w)}
            self.assertIn(gui_sources.BG, kinds)
            for dock in self.w.plot_docks.values():
                dock.figure_saved = True

    def test_phase_entry_uses_checked_curve_not_first(self):
        """勾选外部 1D 后进物相，默认曲线应是勾选那条，不是第一条。"""
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            first = Path(td) / "first.txt"
            second = Path(td) / "second.txt"
            _write_curve(first)
            _write_curve(second)
            add_files(self.w, [str(first), str(second)], select=False)
            _QT_APP.processEvents()
            self.assertEqual(self.w.file_list.raw_group.childCount(), 2)
            self.w.file_list.raw_group.child(1).setCheckState(0, Qt.Checked)
            self.w.phase_btn.click()
            _QT_APP.processEvents()
            combo = self.w.phase_editor.curve_combo
            self.assertIn("second.txt", combo.currentText())
            self.assertNotEqual(combo.currentIndex(), 0)

    def test_text_file_opens_as_1d_panel(self):
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            _write_curve(path)
            add_files(self.w, [str(path)])
            _QT_APP.processEvents()
            item = self.w.file_list.item(0)
            src = gui_sources.source_of(item)
            self.assertEqual(src.kind, gui_sources.CURVE)
            key = getattr(self.w, "open_view_source")(src, "1D")
            _QT_APP.processEvents()
            dock = self.w.plot_docks[key]
            self.assertEqual(dock.last_tth.size, 120)
            self.assertEqual(src.key, gui_sources.curve_key(path))
            # 外部曲线的默认显示范围 = 它自己的 2θ，不被积分参数 1–8° 截断
            from xrd_toolkit.gui.panel_state import _content
            lo, hi = _content(dock).axes_1d.get_xlim()
            self.assertAlmostEqual(lo, 3.0, places=2)
            self.assertAlmostEqual(hi, 9.0, places=2)
            # 外部曲线不吃 2D 积分范围/点数/自动范围：这些控件置灰
            for key in ("2θ 下限 (°)", "2θ 上限 (°)", "输出点数",
                        "自动范围（2D）"):
                self.assertFalse(self.w.params[key].isEnabled(), key)
            self.assertFalse(self.w.auto_range_btn.isEnabled())
            # [重算这张图] 对曲线 = 重读原文件，不能拿 .txt 去当 2D 积分
            from PySide6.QtWidgets import QPushButton
            self.w.params["2θ 上限 (°)"].setValue(7.0)
            self.w.findChild(QPushButton, "apply_btn").click()
            _QT_APP.processEvents()
            self.assertIn("外部 1D 曲线按原文件重读",
                          self.w.log_text.toPlainText())
            self.assertEqual(dock.last_tth.size, 120)
            lo, hi = _content(dock).axes_1d.get_xlim()
            self.assertAlmostEqual(lo, 3.0, places=2)
            self.assertAlmostEqual(hi, 9.0, places=2)


class TestCalib1DRouter(unittest.TestCase):
    def setUp(self):
        from xrd_toolkit.gui.app import create_window
        self.w = create_window()
        self.w.show()
        _QT_APP.processEvents()

    def tearDown(self):
        for dock in getattr(self.w, "plot_docks", {}).values():
            dock.figure_saved = True
        self.w.close()
        _QT_APP.processEvents()

    def test_calib_button_opens_1d_dialog_for_curve(self):
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            _write_curve(path)
            add_files(self.w, [str(path)], select=True)
            _QT_APP.processEvents()
            self.assertTrue(gui_app._calib_target_is_1d(self.w))
            gui_app._on_calib_toggled(self.w, True)
            dlg = getattr(self.w, "_calib_1d_dialog", None)
            self.assertIsNotNone(dlg)
            self.assertTrue(dlg.isVisible())
            self.assertFalse(self.w.calib_btn.isChecked(),
                             "1D 对话框不是校准模式，按钮不应保持点亮")
            dlg.close()

    def test_geometry_combo_and_custom_wavelength(self):
        from xrd_toolkit.gui.calib_1d import Calib1DDialog
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            _write_curve(path)
            add_files(self.w, [str(path)], select=True)
            _QT_APP.processEvents()
            dlg = Calib1DDialog(self.w)
            idx = dlg.geometry_combo.findData("cu_lab_1d")
            self.assertGreaterEqual(idx, 0)
            dlg.geometry_combo.setCurrentIndex(idx)
            _QT_APP.processEvents()
            self.assertAlmostEqual(dlg.wavelength.value(), 1.5406, places=4)
            self.assertEqual(self.w.config_name, "cu_lab_1d")
            dlg.wavelength.setValue(1.5410)
            _QT_APP.processEvents()
            self.assertEqual(dlg.geometry_combo.currentData(), "__custom__")
            co = dlg.geometry_combo.findData("co_lab_1d")
            self.assertGreaterEqual(co, 0)
            dlg.geometry_combo.setCurrentIndex(co)
            _QT_APP.processEvents()
            self.assertAlmostEqual(dlg.wavelength.value(), 1.78897,
                                   places=4)
            self.assertEqual(dlg._target_kalpha2(), (1.78897, 1.79285))
            dlg.close()

    def test_manual_zero_mode(self):
        from xrd_toolkit.gui.calib_1d import Calib1DDialog
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            _write_curve(path)
            add_files(self.w, [str(path)], select=True)
            _QT_APP.processEvents()
            dlg = Calib1DDialog(self.w)
            dlg.mode_combo.setCurrentIndex(
                dlg.mode_combo.findData("manual"))
            dlg.manual_zero.setValue(0.12)
            dlg.manual_k.setValue(0.0)
            dlg._fit()
            self.assertIsNotNone(dlg.result)
            self.assertEqual(dlg.result.method, "manual")
            self.assertAlmostEqual(dlg.result.zero_deg, 0.12)
            dlg.close()

    def test_fit_standard_recovers_zero_and_displacement(self):
        from xrd_toolkit.gui.calib_1d import Calib1DDialog
        from xrd_toolkit.gui.files.importing import add_files
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "lab6_std.txt"
            x = np.arange(5.0, 90.0, 0.02)
            theo = calibrant_2theta("LaB6", 1.5406e-10)
            theo = theo[(theo >= 10) & (theo <= 80)]
            y = np.full_like(x, 50.0)
            for t in theo:
                tt = t + 0.12 + 0.03 * np.cos(np.radians(t) / 2.0)
                y += 500 * np.exp(-np.log(2.0)
                                  * ((x - tt) / 0.05) ** 2)
            np.savetxt(path, np.column_stack([x, y]),
                       header="2theta intensity", comments="# ")
            add_files(self.w, [str(path)], select=True)
            _QT_APP.processEvents()
            dlg = Calib1DDialog(self.w)
            dlg._fit()
            self.assertIsNotNone(dlg.result)
            self.assertAlmostEqual(dlg.result.zero_deg, 0.12, delta=0.02)
            self.assertAlmostEqual(dlg.result.displacement_deg, 0.03,
                                   delta=0.02)
            dlg.close()


class TestDirectPhaseAction(unittest.TestCase):
    def test_menu_offers_direct_phase_and_preselects_curve(self):
        from PySide6.QtWidgets import QMenu
        from xrd_toolkit.gui.app import create_window
        from xrd_toolkit.gui.files import menus as gui_menus
        from xrd_toolkit.gui.files.importing import add_files
        w = create_window()
        w.show()
        _QT_APP.processEvents()
        try:
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "curve.txt"
                _write_curve(path)
                add_files(w, [str(path)])
                _QT_APP.processEvents()
                item = w.file_list.raw_group.child(0)
                menu = QMenu(w)
                actions = gui_menus._entry_menu_actions(menu, w, item)
                self.assertTrue(any("直接筛相" in a.text()
                                    for a in actions))
                gui_menus._open_phase_for_source(
                    w, gui_sources.source_of(item))
                data = str(w.phase_editor.curve_combo.currentData())
                self.assertIn("curve:", data)
        finally:
            for dock in getattr(w, "plot_docks", {}).values():
                dock.figure_saved = True
            w.close()
            _QT_APP.processEvents()


class TestCurveProcessingBloodline(unittest.TestCase):
    def test_proc_product_redoes_from_curve_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "curve.txt"
            x, y = _write_curve(path)
            key = gui_sources.curve_key(path)
            settings = {"mode": "off", "window_deg": 0.2,
                        "anchor_method": "pchip", "clip": False,
                        "anchors": [], "smooth_deg": 0.0,
                        "smooth_method": "boxcar", "smooth_order": 3,
                        "cut_ranges": []}
            produced = stage_cache.store_proc_by_key(
                key, x, y, settings=settings, source=path.name)
            got = stage_cache.load_proc_source(Path(produced).stem)
        self.assertNotIn("why", got)
        self.assertEqual(got["from"], "外部 1D 曲线")
        self.assertEqual(got["base"], key)
        self.assertEqual(got["tth"].size, x.size)


if __name__ == "__main__":
    unittest.main()
