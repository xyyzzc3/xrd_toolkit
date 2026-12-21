"""项目预设的窗口级测试（B1，2026-11-10）。

真实链路：create_window → 参数坞预设下拉 → 打开物相/原位工作台改目录 →
[保存…]（这里直接调 save_current_preset，跳过输入框）→ 切换预设，
检查几何/相库/原位目录/mask 都跟着走。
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

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:  # 直接运行本文件
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

from xrd_toolkit import paths, presets  # noqa: E402
from xrd_toolkit.config import CONFIGS  # noqa: E402
from xrd_toolkit.gui import preset_ops  # noqa: E402
from xrd_toolkit.gui.panel_state import set_geometry  # noqa: E402
from xrd_toolkit.gui.param_dock import helpers as dock_helpers  # noqa: E402
from xrd_toolkit.gui.state import processing as gui_processing  # noqa: E402
from xrd_toolkit.services.mask import save_recipe  # noqa: E402


def setUpModule():
    _support.setUpModule()


class TestPresetWindow(unittest.TestCase):
    def _choose_preset(self, name):
        action = self.w.preset_actions.get(name)
        self.assertIsNotNone(action, f"项目配置菜单缺少 {name}")
        action.trigger()
        for _ in range(3):
            QApplication.processEvents()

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

    def test_default_lab_preset_selected_at_startup(self):
        """2026-12-16：启动默认选内置实验室内置方案（Cu Kα）。"""
        self.assertEqual(self.w.preset_name, presets.LAB_PRESET_NAME)
        self.assertEqual(self.w.config_name, "cu_lab_1d")
        self.assertEqual(self.w.scene, presets.SCENE_LAB_1D)
        self.assertGreaterEqual(len(self.w.preset_actions), 1)
        self.assertIn(presets.LAB_PRESET_NAME, self.w.preset_actions)
        self.assertTrue(
            self.w.preset_actions[presets.LAB_PRESET_NAME].isChecked())
        self.assertIn(presets.DEFAULT_PRESET_NAME, self.w.preset_actions)
        self.assertEqual(self.w.preset_menu_btn.text(), "项目配置 ▾")
        self.assertIn(presets.LAB_PRESET_NAME,
                      self.w.preset_menu_btn.toolTip())

    def test_create_window_does_not_migrate_legacy_recipes(self):
        """迁移只在 main() 跑：测试/脚本调 create_window 不许改用户文件。"""
        recipe_store.save("旧设置", {"mode": "auto"})
        self.addCleanup(recipe_store.delete, "旧设置")
        path = self.tmp / "presets_user.json"
        self.assertFalse(path.exists(), "前提：预设文件还不存在")
        w = create_window()
        try:
            self.assertFalse(path.exists(),
                             "create_window 不该写 presets_user.json")
            self.assertNotIn("旧设置", presets.preset_names())
        finally:
            w.close()

    def test_save_and_switch_user_preset_updates_workbenches(self):
        frames = self.tmp / "frames"
        frames.mkdir()
        library = self.tmp / "library"
        library.mkdir()

        self.w.insitu_btn.click()
        QApplication.processEvents()
        insitu = self.w.insitu_editor
        insitu.data_dir = frames
        insitu._data_dir_set = True
        insitu.mask_path = None
        insitu._refresh_data_label()

        self.w.phase_btn.click()
        QApplication.processEvents()
        phase = self.w.phase_editor
        phase.lib_dir = library
        phase._refresh_lib_label()

        self.assertTrue(preset_ops.save_current_preset(self.w, "测试项目"))
        self.assertEqual(self.w.preset_name, "测试项目")
        self.assertEqual(insitu.data_dir, frames)
        self.assertEqual(phase.lib_dir, library)
        self.assertIn("测试项目", self.w.preset_actions)

        # 切回内置：几何/相库/原位目录都回默认
        self.assertTrue(preset_ops.apply_preset(
            self.w, presets.DEFAULT_PRESET_NAME))
        self.assertEqual(self.w.preset_name, presets.DEFAULT_PRESET_NAME)
        self.assertEqual(phase.lib_dir, paths.phase_library_dir())
        self.assertNotEqual(insitu.data_dir, frames)

        # 再切回用户预设
        self.assertTrue(preset_ops.apply_preset(self.w, "测试项目"))
        self.assertEqual(insitu.data_dir, frames)
        self.assertEqual(phase.lib_dir, library)

    def test_active_preset_restored_in_new_window(self):
        presets.save_user_preset("启动项目", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": str(self.tmp / "frames"),
            "insitu_mask_name": "", "phase_library": "",
        })
        presets.set_active_preset("启动项目")
        w2 = create_window()
        try:
            self.assertEqual(w2.preset_name, "启动项目")
            self.assertEqual(w2.preset["insitu_dir"], str(self.tmp / "frames"))
            w2.insitu_btn.click()
            QApplication.processEvents()
            self.assertEqual(w2.insitu_editor.data_dir,
                             self.tmp / "frames")
        finally:
            w2.hide()
            w2.close()
            QApplication.processEvents()

    def test_busy_workbench_blocks_switch(self):
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        editor._task = object()
        try:
            with mock.patch.object(preset_ops.QMessageBox,
                                   "information") as info:
                self.assertFalse(preset_ops.apply_preset(
                    self.w, presets.DEFAULT_PRESET_NAME))
                info.assert_called_once()
        finally:
            editor._task = None

    def test_menu_switch_applies_preset(self):
        presets.save_user_preset("下拉项目", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": str(self.tmp / "frames"),
            "insitu_mask_name": "", "phase_library": "",
        })
        preset_ops.refresh_preset_combo(self.w)   # 仍选中内置默认
        self.assertIn("下拉项目", self.w.preset_actions)
        self._choose_preset("下拉项目")            # 菜单换用户项目配置
        self.assertEqual(self.w.preset_name, "下拉项目")
        self._choose_preset(presets.DEFAULT_PRESET_NAME)  # 再切回内置
        self.assertEqual(self.w.preset_name, presets.DEFAULT_PRESET_NAME)

    def test_save_current_with_second_phase_override(self):
        values = preset_ops.current_preset_values(self.w)
        # 诚实快照：没打开过工作台/没有第二相控件 → 留空，不借默认值
        self.assertEqual(values["insitu_dir"], "")
        self.assertEqual(values["phase_library"], "")
        self.assertEqual(values["second_phase_cif"], "")
        self.assertIsNone(values["processing"])
        self.assertEqual(values["mask_recipe"], "")
        values["second_phase_cif"] = "Si_9008565.cif"
        self.assertTrue(preset_ops.save_current_preset(
            self.w, "带第二相", values=values))
        self.assertEqual(self.w.preset["second_phase_cif"],
                         "Si_9008565.cif")
        self.assertEqual(
            presets.get_preset("带第二相")["second_phase_cif"],
            "Si_9008565.cif")

    def test_save_current_carries_processing_settings_only_on_apply(self):
        """项目配置保存处理设置；切换只显示，点 [套用当前项目配置] 才改控件。"""
        _prime_1d(self.w, ["data/fake_a.tif"])
        settings = {
            "mode": "anchor", "window_deg": 2.0,
            "anchor_method": "pchip", "clip": False,
            "anchors": [(3.0, 1.0), (4.0, 1.0)],
            "smooth_deg": 0.15, "smooth_method": "boxcar",
            "smooth_order": 3, "cut_ranges": [],
        }
        with mock.patch.object(gui_processing, "_proc_settings",
                               return_value=settings):
            self.assertTrue(preset_ops.save_current_preset(
                self.w, "带处理"))
        saved = presets.get_preset("带处理")
        self.assertEqual(saved["processing"]["mode"], "anchor")
        self.assertEqual(saved["processing"]["smooth_deg"], 0.15)
        self.assertNotIn("created", saved["processing"])
        # 只显示：处理页标签写明当前预设的设置，但控件没被改
        self.assertIn("当前项目配置「带处理」", self.w.preset_proc_lbl.text())
        self.assertNotEqual(
            self.w.params["背景扣除模式"].currentData(), "anchor")
        # 显式点 [套用当前项目配置] 才生效
        dock_helpers._apply_preset_processing(self.w)
        self.assertEqual(
            self.w.params["背景扣除模式"].currentData(), "anchor")

    def test_processing_recipe_is_dropped_when_all_off(self):
        """三项全关 = 没有配方可存，预设里保持未设置。"""
        _prime_1d(self.w, ["data/fake_a.tif"])
        settings = {"mode": "off", "window_deg": 0.0,
                    "anchor_method": "pchip", "clip": False, "anchors": [],
                    "smooth_deg": 0.0, "smooth_method": "boxcar",
                    "smooth_order": 3, "cut_ranges": []}
        with mock.patch.object(gui_processing, "_proc_settings",
                               return_value=settings):
            self.assertTrue(preset_ops.save_current_preset(
                self.w, "无配方"))
        self.assertIsNone(presets.get_preset("无配方")["processing"])

    def test_preset_mask_recipe_fallback(self):
        """预设只引用 .mask.npz；该图没自己的配方时用它兜底。"""
        mask = np.zeros((8, 8), dtype=bool)
        mask[0, :] = True
        recipe_path = self.tmp / "lmfp.mask.npz"
        save_recipe(recipe_path, mask,
                    meta={"source_image": "some_other_frame.tif"})
        presets.save_user_preset("带掩膜", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
            "mask_recipe": str(recipe_path),
        })
        self.assertTrue(preset_ops.apply_preset(self.w, "带掩膜"))
        self.w.mask_btn.click()          # 打开掩膜工作台（创建时接住预设）
        QApplication.processEvents()
        editor = self.w.mask_editor
        self.assertIsNotNone(editor)
        self.assertEqual(editor.preset_mask_recipe, recipe_path)
        # 模拟载入一张同形状、但没有自己配方的图 → 预设配方兜底
        editor.chk_preview.setChecked(False)
        editor.image = np.zeros((8, 8))
        editor.image_path = Path("unrelated.tif")
        editor.apply_preset(self.w.preset)
        self.assertEqual(editor.mask_path, recipe_path)
        self.assertTrue(np.array_equal(editor.mask, mask))

    def test_empty_insitu_dir_stays_unset(self):
        """预设没写帧目录时，原位工作台显示未设置，不落回 LMFP 默认。"""
        presets.save_user_preset("无目录", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
        })
        self.assertTrue(preset_ops.apply_preset(self.w, "无目录"))
        self.w.insitu_btn.click()
        QApplication.processEvents()
        editor = self.w.insitu_editor
        self.assertFalse(editor._data_dir_set)
        self.assertEqual(editor.frames, [])
        self.assertEqual(editor.data_label.text(), "（未选择帧目录）")

    def test_manager_marks_builtin_read_only(self):
        dialog = preset_ops.PresetManagerDialog(self.w)
        try:
            self.assertGreaterEqual(dialog.list.count(), 1)
            dialog.list.setCurrentRow(0)
            self.assertFalse(dialog.delete_btn.isEnabled())
            self.assertFalse(dialog.update_btn.isEnabled())
        finally:
            dialog.close()

    def test_geometry_drift_shows_current_item_and_recovers(self):
        """手动换了几何 → 灰字标「未写进项目配置」→ 点回项目配置可恢复。"""
        self.assertTrue(preset_ops.apply_preset(
            self.w, presets.DEFAULT_PRESET_NAME))
        CONFIGS["_test_drift_config"] = {
            "label": "漂移测试",
            "geometry": dict(pixel_size_m=150e-6, wavelength_m=0.15e-10,
                             dist_m=1.2),
            "beam_center": (100.0, 100.0),
        }
        self.addCleanup(CONFIGS.pop, "_test_drift_config", None)
        set_geometry(self.w, "_test_drift_config")
        QApplication.processEvents()

        self.assertEqual(self.w.config_name, "_test_drift_config")
        self.assertEqual(self.w.preset_name, presets.DEFAULT_PRESET_NAME)
        self.assertIn("未写进项目配置", self.w.geom_label.text())
        self.assertIn(preset_ops.CURRENT_PRESET_TEXT,
                      self.w.preset_menu_btn.toolTip())

        # 管理弹窗：列表里直接是真实方案（虚拟行已删）；几何下拉显示
        # 方案里存的那条（不是当前偏离的），内置方案只读。
        dialog = preset_ops.PresetManagerDialog(self.w)
        try:
            self.assertGreaterEqual(dialog.list.count(), 1)
            def_names = [
                dialog.list.item(i).data(Qt.UserRole)
                for i in range(dialog.list.count())]
            self.assertIn(presets.DEFAULT_PRESET_NAME, def_names)
            self.assertIn(presets.LAB_PRESET_NAME, def_names)
            self.assertEqual(dialog.geom_combo.currentData(), "lmfp1_lab6")
            self.assertFalse(dialog.save_scheme_btn.isEnabled())
            self.assertFalse(dialog.geom_combo.isEnabled())
        finally:
            dialog.close()

        self._choose_preset(presets.DEFAULT_PRESET_NAME)   # 点回真实配置
        self.assertEqual(self.w.config_name, "lmfp1_lab6")
        self.assertIn(presets.DEFAULT_PRESET_NAME,
                      self.w.preset_menu_btn.toolTip())
        self.assertNotIn(preset_ops.CURRENT_PRESET_TEXT,
                         self.w.preset_menu_btn.toolTip())
        self.assertNotIn("未写进项目配置", self.w.geom_label.text())

    def test_hint_geometry_outside_preset(self):
        self.assertTrue(preset_ops.apply_preset(
            self.w, presets.DEFAULT_PRESET_NAME))
        self.w.config_name = "_not_in_preset"
        with mock.patch.object(preset_ops, "_log") as log:
            self.assertTrue(preset_ops.hint_geometry_outside_preset(self.w))
        self.assertIn("内置项目配置不可改", log.call_args.args[1])

        presets.save_user_preset("用户项目", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
        })
        preset_ops.apply_preset(self.w, "用户项目")
        self.w.config_name = "_not_in_preset"
        with mock.patch.object(preset_ops, "_log") as log:
            self.assertTrue(preset_ops.hint_geometry_outside_preset(self.w))
        self.assertIn("用当前设置更新", log.call_args.args[1])

        self.w.config_name = "lmfp1_lab6"
        self.assertFalse(preset_ops.hint_geometry_outside_preset(self.w))

    def test_manager_save_scheme_applies_geometry(self):
        """管理页改几何 → [保存方案] → 写盘 + 活动方案立即生效（A）。"""
        CONFIGS["_test_scheme_geom"] = {
            "label": "方案几何测试",
            "geometry": dict(pixel_size_m=200e-6, wavelength_m=1.2e-11,
                             dist_m=1.3),
            "beam_center": (100.0, 100.0),
        }
        self.addCleanup(CONFIGS.pop, "_test_scheme_geom", None)
        presets.save_user_preset("方案A", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
        })
        self.addCleanup(presets.remove_user_preset, "方案A")
        preset_ops.apply_preset(self.w, "方案A")

        dialog = preset_ops.PresetManagerDialog(self.w)
        try:
            for i in range(dialog.list.count()):
                if dialog.list.item(i).data(Qt.UserRole) == "方案A":
                    dialog.list.setCurrentRow(i)
                    break
            idx = dialog.geom_combo.findData("_test_scheme_geom")
            self.assertGreaterEqual(idx, 0)
            dialog.geom_combo.setCurrentIndex(idx)
            dialog.save_scheme_btn.click()
        finally:
            dialog.close()

        self.assertEqual(presets.get_preset("方案A")["geometry"],
                         "_test_scheme_geom")
        self.assertEqual(self.w.config_name, "_test_scheme_geom",
                         "活动方案保存后应立即用新几何")

    def test_manager_can_keep_geometry_unset(self):
        """几何可以留「（未设置）」：保存后应用时保持当前几何。"""
        presets.save_user_preset("空几何", {
            "geometry": "", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
        })
        self.addCleanup(presets.remove_user_preset, "空几何")
        dialog = preset_ops.PresetManagerDialog(self.w)
        try:
            for i in range(dialog.list.count()):
                if dialog.list.item(i).data(Qt.UserRole) == "空几何":
                    dialog.list.setCurrentRow(i)
                    break
            self.assertEqual(dialog.geom_combo.currentData(), "")
            dialog.save_scheme_btn.click()
        finally:
            dialog.close()
        self.assertEqual(presets.get_preset("空几何")["geometry"], "")
        self.assertEqual(self.w.config_name, "cu_lab_1d",
                         "应用空几何方案不应改当前几何")

    def test_manager_edits_all_fields(self):
        """2026-11-17：管理页八项都能手动选，[保存方案] 一次写入。"""
        presets.save_user_preset("全字段", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
        })
        self.addCleanup(presets.remove_user_preset, "全字段")
        dialog = preset_ops.PresetManagerDialog(self.w)
        try:
            for i in range(dialog.list.count()):
                if dialog.list.item(i).data(Qt.UserRole) == "全字段":
                    dialog.list.setCurrentRow(i)
                    break
            dialog.second_combo.setCurrentText("Al_metal.cif")
            dialog.insitu_dir_edit.setText("~/frames2")
            dialog.insitu_mask_edit.setText("m.mask.npz")
            dialog.mask_recipe_edit.setText("~/masks/m.mask.npz")
            dialog.elements_required_edit.setText("Li Fe P O")
            dialog.elements_possible_edit.setText("Al")
            dialog.save_scheme_btn.click()
        finally:
            dialog.close()
        saved = presets.get_preset("全字段")
        self.assertEqual(saved["second_phase_cif"], "Al_metal.cif")
        self.assertEqual(saved["insitu_dir"], "~/frames2")
        self.assertEqual(saved["insitu_mask_name"], "m.mask.npz")
        self.assertEqual(saved["mask_recipe"], "~/masks/m.mask.npz")
        self.assertEqual(saved["sample_elements_required"], "Li O P Fe",
                         "保存时按原子序数排好")
        self.assertEqual(saved["sample_elements_possible"], "Al")

    def test_manager_update_uses_current_values(self):
        presets.save_user_preset("可更新", {
            "geometry": "lmfp1_lab6", "second_phase_cif": "Al_metal.cif",
            "insitu_dir": str(self.tmp / "old"), "insitu_mask_name": "",
            "phase_library": "",
        })
        preset_ops.apply_preset(self.w, "可更新")

        library = self.tmp / "newlib"
        library.mkdir()
        frames = self.tmp / "newframes"
        frames.mkdir()
        self.w.phase_btn.click()
        QApplication.processEvents()
        self.w.phase_editor.lib_dir = library
        self.w.insitu_btn.click()
        QApplication.processEvents()
        self.w.insitu_editor.data_dir = frames
        self.w.insitu_editor.mask_path = None

        dialog = preset_ops.PresetManagerDialog(self.w)
        try:
            row = next(i for i in range(dialog.list.count())
                       if dialog.list.item(i).data(Qt.UserRole) == "可更新")
            dialog.list.setCurrentRow(row)
            self.assertTrue(dialog.update_btn.isEnabled())
            with mock.patch.object(
                    preset_ops.QMessageBox, "question",
                    return_value=preset_ops.QMessageBox.Yes):
                dialog._update()
        finally:
            dialog.close()

        updated = presets.get_preset("可更新")
        self.assertEqual(updated["phase_library"], str(library))
        self.assertEqual(updated["insitu_dir"], str(frames))
        self.assertEqual(updated["second_phase_cif"], "Al_metal.cif")


if __name__ == "__main__":
    unittest.main()
