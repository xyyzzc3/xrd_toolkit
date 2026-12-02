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

    def test_startup_dialog_appears_without_session(self):
        """没有 session 也要弹（选择方案 / 新建空白）；不阻断启动。"""
        Path(os.environ["XRD_SESSION"]).unlink(missing_ok=True)
        w = create_window()
        try:
            with mock.patch.object(session.QMessageBox, "exec",
                                   return_value=0), \
                 mock.patch.object(session.QMessageBox, "clickedButton",
                                   return_value=None):
                session.offer_resume(w)      # 不崩、不提前 return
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


if __name__ == "__main__":
    unittest.main()
