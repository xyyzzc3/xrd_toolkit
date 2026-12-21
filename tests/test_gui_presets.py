"""几何管理与旧项目方案迁移（2026-12-21 C 方案）。

项目配置中间层已拆掉：主界面只留「几何」+ [管理几何…]；各页设置各管
各的；旧版 presets_user.json / 内置示例只通过 [导入旧项目方案…] 一次性
分发到各页设置。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:  # 直接运行本文件
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

from xrd_toolkit import config as config_mod, presets  # noqa: E402
from xrd_toolkit.config import CONFIGS  # noqa: E402
from xrd_toolkit.gui import preset_ops  # noqa: E402


def setUpModule():
    _support.setUpModule()
    # 本文件测新用户默认实验室几何；通用集成夹具默认从同步辐射起步。
    _support.gui_app.STARTUP_GEOMETRY = "cu_lab_1d"


class _Base(unittest.TestCase):
    def setUp(self):
        self._old_presets_path = presets.USER_PRESETS_PATH
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        presets.USER_PRESETS_PATH = self.tmp / "presets_user.json"
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()

    def tearDown(self):
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        presets.USER_PRESETS_PATH = self._old_presets_path
        self._tmp.cleanup()


class TestGeometryManager(_Base):
    def test_project_config_ui_is_gone(self):
        self.assertEqual(self.w.geom_manage_btn.text(), "管理几何…")
        self.assertIs(self.w.geom_manage_btn.parentWidget(), self.w.geom_row)
        for gone in ("preset", "preset_name", "preset_combo", "preset_row",
                     "preset_menu_btn", "geom_label"):
            self.assertFalse(hasattr(self.w, gone),
                             f"项目配置相关界面/状态应已删除：{gone}")
        self.assertEqual(self.w.config_name, "cu_lab_1d")
        self.assertEqual(self.w.scene, presets.SCENE_LAB_1D)

    def test_manager_lists_geometries_and_uses_selected(self):
        dlg = preset_ops.GeometryManagerDialog(self.w)
        try:
            combo = dlg.geom_combo
            self.assertEqual(combo.count(), len(CONFIGS))
            keys = [combo.itemData(i) for i in range(combo.count())]
            self.assertEqual(set(keys), set(CONFIGS))
            self.assertEqual(combo.currentData(), "cu_lab_1d")
            idx = combo.findData("lmfp1_lab6")
            self.assertGreaterEqual(idx, 0)
            combo.setCurrentIndex(idx)
            self.assertEqual(
                combo.itemData(idx, Qt.ToolTipRole),
                CONFIGS["lmfp1_lab6"]["label"])
            dlg._use_selected()
        finally:
            dlg.close()
        self.assertEqual(self.w.config_name, "lmfp1_lab6")
        self.assertEqual(self.w.scene, presets.SCENE_SYNCHROTRON_2D)

    def test_manager_buttons_are_geometry_only(self):
        dlg = preset_ops.GeometryManagerDialog(self.w)
        try:
            self.assertEqual(dlg.geom_load_btn.text(), "加载 .poni…")
            self.assertEqual(dlg.geom_save_btn.text(), "保存 .poni…")
            self.assertEqual(dlg.legacy_btn.text(), "导入旧项目方案…")
            for gone in ("scene_combo", "lib_edit", "second_combo",
                         "insitu_dir_edit", "elements_required_edit"):
                self.assertFalse(hasattr(dlg, gone),
                                 f"项目配置编辑项应已删除：{gone}")
        finally:
            dlg.close()

    def test_delete_selected_noncurrent_keeps_current_selection(self):
        """管理页删掉下拉里选中的非当前条目后，下拉回到当前几何。"""
        from xrd_toolkit.gui.panel_state import set_geometry
        set_geometry(self.w, "lmfp1_lab6")
        config_mod.CONFIGS["_tmp_del"] = {
            "label": "临时删除", "geometry": {
                "pixel_size_m": 1e-4, "wavelength_m": 1.5e-10,
                "dist_m": 1.0}, "beam_center": (10.0, 10.0)}
        dlg = preset_ops.GeometryManagerDialog(self.w)
        try:
            idx = dlg.geom_combo.findData("_tmp_del")
            self.assertGreaterEqual(idx, 0)
            dlg.geom_combo.setCurrentIndex(idx)
            self.assertTrue(dlg.geom_del_btn.isEnabled())
            self.assertIn("用户条目", dlg.geom_del_btn.toolTip())
            with mock.patch.object(
                    preset_ops, "_delete_config",
                    side_effect=lambda window, key=None:
                    config_mod.CONFIGS.pop(key, None)):
                dlg._delete_geometry()
            self.assertEqual(self.w.config_name, "lmfp1_lab6")
            self.assertEqual(dlg.geom_combo.currentData(), "lmfp1_lab6")
        finally:
            dlg.close()
            config_mod.CONFIGS.pop("_tmp_del", None)

    def test_import_poni_in_manager_adds_without_switching(self):
        dlg = preset_ops.GeometryManagerDialog(self.w)
        try:
            with mock.patch.object(
                    config_mod, "save_user_config",
                    return_value=True) as save:
                # 直接调 config_ops._import_poni 需要真 pyFAI 文件；这里验证
                # 管理者刷新路径：refresh_geometry_combo 能选到新条目
                config_mod.CONFIGS["_tmp_import"] = {
                    "label": "临时几何", "geometry": {
                        "pixel_size_m": 1e-4, "wavelength_m": 1.5e-10,
                        "dist_m": 1.0}, "beam_center": (10.0, 10.0)}
                try:
                    dlg.refresh_geometry_combo("_tmp_import")
                    self.assertEqual(dlg.geom_combo.currentData(),
                                     "_tmp_import")
                    self.assertEqual(self.w.config_name, "cu_lab_1d",
                                     "管理页选条目不应偷改当前几何")
                finally:
                    config_mod.CONFIGS.pop("_tmp_import", None)
            save.assert_not_called()
        finally:
            dlg.close()


class TestLegacyImport(_Base):
    def _make_old_preset(self):
        lib = self.tmp / "old_lib"
        lib.mkdir()
        frames = self.tmp / "old_frames"
        frames.mkdir()
        presets.save_user_preset("旧项目", {
            "geometry": "lmfp1_lab6",
            "second_phase_cif": "Al_metal.cif",
            "phase_library": str(lib),
            "sample_elements_required": "Li Fe P O",
            "sample_elements_possible": "Al",
            "insitu_dir": str(frames),
            "insitu_mask_name": "",
            "refine_recipe": {
                "free": {"cell": True, "micro": True, "b": True},
                "intensity_poly": 2, "fixed_instrument": False,
                "bg_mode": "auto", "b_iso": 0.5,
            },
        })
        return lib, frames

    def test_apply_preset_distributes_to_existing_pages(self):
        lib, frames = self._make_old_preset()
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.w.insitu_btn.click()
        QApplication.processEvents()
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertTrue(preset_ops.apply_preset(
            self.w, "旧项目", persist=False))
        self.assertEqual(self.w.config_name, "lmfp1_lab6")
        phase = self.w.phase_editor
        self.assertEqual(phase.lib_dir, lib)
        self.assertIn("Li", phase.elements_edit.text())
        self.assertIn("Al", phase.elements_possible_edit.text())
        self.assertEqual(phase._second_phase_cif(), "Al_metal.cif")
        insitu = self.w.insitu_editor
        self.assertTrue(insitu._data_dir_set)
        self.assertEqual(insitu.data_dir, frames)
        refine = self.w.refine_editor
        self.assertEqual(refine.lib_dir, lib)
        self.assertTrue(refine.chk_cell.isChecked())
        self.assertTrue(refine.chk_micro.isChecked())
        self.assertTrue(refine.chk_b.isChecked())
        self.assertTrue(refine.chk_intensity_poly.isChecked())
        self.assertAlmostEqual(refine._recipe_b_iso, 0.5)
        self.assertFalse(hasattr(self.w, "preset"))

    def test_pending_legacy_defaults_apply_on_first_open(self):
        lib, frames = self._make_old_preset()
        self.assertTrue(preset_ops.apply_preset(
            self.w, "旧项目", persist=False))
        self.w.phase_btn.click()
        QApplication.processEvents()
        phase = self.w.phase_editor
        self.assertEqual(phase.lib_dir, lib)
        self.assertEqual(phase._second_phase_cif(), "Al_metal.cif")
        self.w.insitu_btn.click()
        QApplication.processEvents()
        insitu = self.w.insitu_editor
        self.assertTrue(insitu._data_dir_set)
        self.assertEqual(insitu.data_dir, frames)
        self.w.refine_btn.click()
        QApplication.processEvents()
        refine = self.w.refine_editor
        self.assertEqual(refine.lib_dir, lib)
        self.assertTrue(refine.chk_intensity_poly.isChecked())
        self.assertAlmostEqual(refine._recipe_b_iso, 0.5)

    def test_apply_unknown_preset_is_rejected(self):
        """未知旧方案名不能退回内置实验室方案并假装导入成功。"""
        self.assertFalse(preset_ops.apply_preset(
            self.w, "不存在的旧方案", persist=False))
        self.assertEqual(self.w.config_name, "cu_lab_1d")
        self.assertNotIn("旧项目方案", self.w.log_text.toPlainText())

    def test_legacy_processing_fallback_files_are_unique(self):
        """没有编辑对象时旧处理设置落成 JSON：不同中文名不能互相覆盖。"""
        from xrd_toolkit import paths
        outdir = self.tmp / "legacy_outputs"
        old_out = paths.OUTPUTS_DIR
        paths.OUTPUTS_DIR = outdir
        try:
            proc = {
                "mode": "auto", "window_deg": 0.2,
                "anchor_method": "pchip", "clip": False, "anchors": [],
                "smooth_deg": 0.1, "smooth_method": "savgol",
                "smooth_order": 3, "cut_ranges": [],
            }
            for name in ("旧方案甲", "旧方案乙"):
                presets.save_user_preset(name, {
                    "geometry": "cu_lab_1d", "processing": proc})
            self.assertFalse(getattr(self.w, "plot_docks", {}))
            self.assertTrue(preset_ops.apply_preset(
                self.w, "旧方案甲", persist=False))
            self.assertTrue(preset_ops.apply_preset(
                self.w, "旧方案乙", persist=False))
            files = sorted(outdir.glob("legacy_processing_*.json"))
            self.assertEqual(len(files), 2,
                             "不同旧方案的处理设置不应共用一个文件名")
            self.assertNotEqual(files[0].name, files[1].name)
            saved = getattr(self.w, "_processing_recipe_path", None)
            self.assertIsNotNone(saved)
            self.assertEqual(Path(saved).parent, outdir)
            self.assertIn(Path(saved).name,
                          self.w.proc_recipe_lbl.text())
        finally:
            paths.OUTPUTS_DIR = old_out

    def test_manager_combo_follows_legacy_import_geometry(self):
        """旧方案导入切换几何后，管理窗口下拉同步到当前几何。"""
        self._make_old_preset()
        dlg = preset_ops.GeometryManagerDialog(self.w)
        try:
            with mock.patch.object(
                    preset_ops.QInputDialog, "getItem",
                    return_value=("旧项目", True)), \
                    mock.patch.object(preset_ops.QMessageBox,
                                      "information"):
                preset_ops.import_legacy_preset_dialog(
                    self.w, parent=dlg)
            self.assertEqual(self.w.config_name, "lmfp1_lab6")
            self.assertEqual(dlg.geom_combo.currentData(),
                             "lmfp1_lab6")
        finally:
            dlg.close()

    def test_import_dialog_dispatches_apply_preset(self):
        self._make_old_preset()
        with mock.patch.object(
                preset_ops.QInputDialog, "getItem",
                return_value=("旧项目", True)), \
                mock.patch.object(preset_ops.QMessageBox, "information"), \
                mock.patch.object(preset_ops, "apply_preset",
                                  return_value=True) as applied:
            preset_ops.import_legacy_preset_dialog(self.w)
        applied.assert_called_once_with(self.w, "旧项目", persist=False)


if __name__ == "__main__":
    unittest.main()
