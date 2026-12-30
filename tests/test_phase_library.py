"""内置精选相库（2026-11-11 用户第 10 条）。

随包的 data/phase_library 要能直接给物相/精修工作台用：
  * 目录里有几十张 CIF，全部能被引擎读进来；
  * 来源/许可说明随库；
  * 物相与精修工作台的 [内置相库] 按钮切过去。
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtWidgets import QApplication  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:  # 直接运行本文件
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

from xrd_toolkit import paths  # noqa: E402
from xrd_toolkit.simulation import load_structure  # noqa: E402


def setUpModule():
    _support.setUpModule()


class TestBundledLibrary(unittest.TestCase):
    def test_all_cifs_load(self):
        lib = paths.phase_library_dir()
        self.assertTrue(lib.is_dir(), lib)
        self.assertTrue((lib / "SOURCES.md").is_file())
        cifs = sorted(lib.glob("*.cif"))
        self.assertGreaterEqual(len(cifs), 30, "精选库至少要有几十张相")
        self.assertEqual(len(cifs), len({p.name for p in cifs}))
        names = {p.name for p in cifs}
        for expected in ("LaB6.cif", "LiFePO4_olivine.cif",
                         "Al_fcc.cif", "Si_diamond.cif"):
            self.assertIn(expected, names)
        self.assertNotIn("Ti3AlC2.cif", names,
                         "MAX 相属于专业库，不应放在通用内置库")
        for path in cifs:
            structure = load_structure(str(path))
            self.assertGreater(len(structure), 0, path.name)


class TestTi3AlC2Reference(unittest.TestCase):
    def test_standard_cif_has_pdf52_0875_strong_lines(self):
        from xrd_toolkit.simulation import phase_search as ps
        cif = ROOT / "data" / "mxene_2d" / "Ti3AlC2_template.cif"
        structure = load_structure(str(cif))
        d0, inten = ps.reflection_data(structure, 1.5406, 5, 90)
        keep = inten >= 0.05
        d0, inten = d0[keep], inten[keep]
        tt, _ = ps.scaled_positions(d0, inten, 1.5406, 1.0, 0.0)
        order = np.argsort(-inten)
        strongest = float(tt[order[0]])
        first = float(np.min(tt))
        self.assertAlmostEqual(first, 9.51, delta=0.10)
        self.assertAlmostEqual(strongest, 38.95, delta=0.15)


class TestPhaseInfoGuard(unittest.TestCase):
    def test_similar_mxene_names_are_disambiguated(self):
        from xrd_toolkit.services.phase_info import describe_cif
        mx = ROOT / "data" / "mxene_2d"
        alc = describe_cif(mx / "Ti3AlC2_template.cif")
        al_term = describe_cif(mx / "Ti3C2Al_template_c25.cif")
        self.assertIn("Ti3AlC2", alc["formula"])
        self.assertAlmostEqual(alc["c"], 18.578, places=3)
        self.assertIn("TiAlC", al_term["formula"])
        self.assertAlmostEqual(al_term["c"], 25.0, places=3)
        self.assertGreater(abs(alc["first_strong_tth"]
                               - al_term["first_strong_tth"]), 1.0)


class TestBundledLibraryButtons(unittest.TestCase):
    def setUp(self):
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()

    def tearDown(self):
        self.w.hide()
        self.w.close()
        QApplication.processEvents()

    def test_phase_workbench_switches_to_bundled_library(self):
        self.w.phase_btn.click()
        QApplication.processEvents()
        editor = self.w.phase_editor
        editor.bundled_lib_btn.click()
        QApplication.processEvents()
        self.assertEqual(editor.lib_dir, paths.phase_library_dir())
        self.assertIn("phase_library", editor.lib_label.text())
        self.assertIn("内置精选相库", editor.status.text())

    def test_refine_workbench_switches_to_bundled_library(self):
        self.w.refine_btn.click()
        QApplication.processEvents()
        editor = self.w.refine_editor
        # 2026-12-22 起 [内置相库] 会直接弹结构选择框；离屏测试必须拦掉模态框
        with mock.patch.object(editor, "_choose_structure_dialog") as choose:
            editor.bundled_lib_btn.click()
            QApplication.processEvents()
        choose.assert_called_once()
        self.assertEqual(editor.lib_dir, paths.phase_library_dir())
        self.assertIn("内置精选相库", editor.status.text())
        # 结构下拉里应有库里的 CIF（按文件名排序，LaB6 只是其中之一）
        names = {editor.cif_combo.itemText(i)
                 for i in range(editor.cif_combo.count())}
        self.assertIn("LaB6", names)


class TestLibraryContents(unittest.TestCase):
    def test_preview_lists_cifs_and_filters(self):
        from xrd_toolkit.gui.phase_library import PhaseLibraryDialog
        with mock.patch.object(PhaseLibraryDialog, "_fetch_remote",
                               lambda self: None):
            dlg = PhaseLibraryDialog(current=paths.phase_library_dir())
            try:
                dlg.table.selectRow(0)
                QApplication.processEvents()
                self.assertIn("LaB6.cif", dlg.preview.toPlainText())
                dlg.filter_edit.setText("LiFePO4")
                QApplication.processEvents()
                text = dlg.preview.toPlainText()
                self.assertIn("LiFePO4", text)
                self.assertNotIn("LaB6.cif", text)
            finally:
                dlg.close()

    def test_newer_remote_mineral_library_offers_update(self):
        """已装旧版矿物库时，随包/在线 manifest 的新版本要显示可更新。"""
        from xrd_toolkit.gui.phase_library import PhaseLibraryDialog
        from xrd_toolkit.services import phase_libraries as libs
        fake_installed = [{
            "id": "mineral-phases", "name": "矿物 / 造岩矿物",
            "version": "0.9", "cif_count": 60,
            "materials": ["矿物"], "path": "/tmp/fake-mineral-lib",
        }]
        with mock.patch.object(libs, "installed_libraries",
                               return_value=fake_installed), \
                mock.patch.object(PhaseLibraryDialog, "_fetch_remote",
                                  lambda self: None):
            dlg = PhaseLibraryDialog(current=paths.phase_library_dir())
            try:
                rows = [r for r, info in dlg._rows.items()
                        if info.get("update")]
                self.assertTrue(rows, "应有可更新的矿物库行")
                dlg.table.selectRow(rows[0])
                QApplication.processEvents()
                self.assertEqual(dlg.btn_download.text(), "更新相库")
                self.assertTrue(dlg.btn_download.isEnabled())
            finally:
                dlg.close()


class TestExternalSources(unittest.TestCase):
    """外部晶体库入口（2026-12-15）：只给链接与说明，不代下、不打包数据。"""

    def test_sources_are_https_and_cover_three_databases(self):
        from xrd_toolkit.services import phase_libraries as libs
        urls = {src["url"] for src in libs.EXTERNAL_SOURCES}
        self.assertEqual(urls, {
            "https://www.crystallography.net/cod/",
            "https://www.rruff.net/amcsd/",
            "https://materialsproject.org/",
        })
        for src in libs.EXTERNAL_SOURCES:
            self.assertTrue(src["name"])
            self.assertTrue(src["note"])
        notes = " ".join(src["note"] for src in libs.EXTERNAL_SOURCES)
        # 知识产权提示：许可与引用要说清楚
        self.assertIn("CC0", notes)
        self.assertIn("CC BY 4.0", notes)

    def test_external_dialog_opens_sources_in_browser(self):
        from xrd_toolkit.gui import phase_library as gui
        dlg = gui.ExternalSourcesDialog()
        try:
            self.assertEqual(set(dlg.link_buttons), {
                src["url"] for src in gui.libs.EXTERNAL_SOURCES})
            self.assertIn("不代下载", gui.ExternalSourcesDialog.USAGE)
            self.assertIn("ICSD", gui.ExternalSourcesDialog.USAGE)
            with mock.patch.object(gui, "open_external_source") as opened:
                for url, btn in dlg.link_buttons.items():
                    btn.click()
                    QApplication.processEvents()
                    opened.assert_called_with(url)
        finally:
            dlg.close()

    def test_library_dialog_has_external_entry(self):
        from xrd_toolkit.gui import phase_library as gui
        with mock.patch.object(gui.PhaseLibraryDialog, "_fetch_remote",
                               lambda self: None):
            dlg = gui.PhaseLibraryDialog(current=paths.phase_library_dir())
            try:
                self.assertEqual(dlg.btn_external.text(), "外部晶体库…")
                self.assertTrue(any("[外部晶体库…]" in label.text()
                                    for label in dlg.findChildren(gui.QLabel)))
                with mock.patch.object(gui.ExternalSourcesDialog, "exec",
                                       return_value=0) as run:
                    dlg.btn_external.click()
                    QApplication.processEvents()
                    run.assert_called_once()
            finally:
                dlg.close()
