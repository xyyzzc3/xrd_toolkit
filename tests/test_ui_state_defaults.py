"""窗口模式 + 场景默认（2026-12-16）。

覆盖：
  * 初始窗口尺寸按屏幕可用区留边（离屏测试保持 1200×800）；
  * ui_state.json 读写/损坏回退/窗口几何与 splitter 持久化；
  * 场景和方案结合：默认实验室内置方案（Cu Kα、5–90°、Kα2 开）、
    切同步辐射方案回 1–8°/Kα2 关、物相默认容差/位移 k 随之变化；
  * 记住上次选择（按场景）；
  * 窄窗口工作台自动收文件栏、侧栏可收起、退出恢复；
  * 4 个候选状态文件损坏不拖垮启动（由 load_state 保证）。
"""
import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

from PySide6.QtWidgets import QApplication  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

from xrd_toolkit import presets  # noqa: E402
from xrd_toolkit.gui import preset_ops, ui_defaults, ui_state  # noqa: E402


def setUpModule():
    _support.setUpModule()


class TestUiStatePure(unittest.TestCase):
    def test_initial_window_size(self):
        self.assertEqual(ui_state.initial_window_size(1366, 728),
                         (1200, 648))
        self.assertEqual(ui_state.initial_window_size(1440, 860),
                         (1200, 780))
        self.assertEqual(ui_state.initial_window_size(1920, 1040),
                         (1200, 800))
        self.assertEqual(ui_state.initial_window_size(1024, 728),
                         (960, 648))
        # 离屏测试/旧口径：1200×800
        self.assertEqual(ui_state.initial_window_size(800, 800,
                                                      legacy=True),
                         (1200, 800))

    def test_state_roundtrip_and_corrupt_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ui_state.json"
            ui_state.save_state({
                "window": {"file_w": 280, "geometry": "abc"},
                "scenes": {"lab_1d": {"拟合Kα2": True}},
            }, path)
            state = ui_state.load_state(path)
            self.assertEqual(state["window"]["file_w"], 280)
            self.assertEqual(state["scenes"]["lab_1d"]["拟合Kα2"], True)
            ui_state.save_scene_memory("synchrotron_2d",
                                       {"2θ 下限 (°)": 1.0}, path)
            self.assertEqual(
                ui_state.scene_memory("synchrotron_2d", path),
                {"2θ 下限 (°)": 1.0})
            ui_state.clear_scene_memory("synchrotron_2d", path)
            self.assertEqual(ui_state.scene_memory("synchrotron_2d", path),
                             {})
            path.write_text("{bad json", encoding="utf-8")
            self.assertEqual(ui_state.load_state(path)["scenes"], {})
            self.assertEqual(ui_state.load_state(path)["window"], {})


class TestSceneDefaultsWindow(unittest.TestCase):
    def setUp(self):
        self._old_path = ui_state.STATE_PATH
        self._old_presets_path = presets.USER_PRESETS_PATH
        self._tmp = tempfile.TemporaryDirectory()
        ui_state.STATE_PATH = Path(self._tmp.name) / "ui_state.json"
        # 本模块专门测“新默认 = 实验室方案”；测试夹具的默认路径是
        # 临时空文件（无 active 记录 → 回到默认实验室内置方案）。
        presets.USER_PRESETS_PATH = Path(self._tmp.name) / "presets_user.json"
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()

    def tearDown(self):
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        ui_state.STATE_PATH = self._old_path
        presets.USER_PRESETS_PATH = self._old_presets_path
        self._tmp.cleanup()

    def test_default_lab_scheme_and_scene_defaults(self):
        w = self.w
        self.assertEqual(w.preset_name, presets.LAB_PRESET_NAME)
        self.assertEqual(w.config_name, "cu_lab_1d")
        self.assertEqual(w.scene, presets.SCENE_LAB_1D)
        self.assertEqual(w.params["2θ 下限 (°)"].value(), 5.0)
        self.assertEqual(w.params["2θ 上限 (°)"].value(), 90.0)
        self.assertEqual(w.params["输出点数"].value(), 3000)
        self.assertTrue(w.params["拟合Kα2"].isChecked())
        self.assertEqual(w.params["背景扣除模式"].currentData(), "off")
        self.assertFalse(w.params["平滑曲线"].isChecked())
        # 物相默认跟随实验室几何：容差 0.10、位移 k 可勾
        w.phase_btn.click()
        QApplication.processEvents()
        editor = w.phase_editor
        self.assertAlmostEqual(editor.tolerance.value(), 0.10, places=3)
        self.assertTrue(editor.refine_k_chk.isEnabled())
        self.assertTrue(editor.refine_k_chk.isChecked())

    def test_switching_scheme_switches_scene_defaults(self):
        w = self.w
        self.assertTrue(preset_ops.apply_preset(
            w, presets.DEFAULT_PRESET_NAME, persist=False))
        QApplication.processEvents()
        self.assertEqual(w.scene, presets.SCENE_SYNCHROTRON_2D)
        self.assertEqual(w.config_name, "lmfp1_lab6")
        self.assertEqual(w.params["2θ 下限 (°)"].value(), 1.0)
        self.assertEqual(w.params["2θ 上限 (°)"].value(), 8.0)
        self.assertFalse(w.params["拟合Kα2"].isChecked())
        self.assertTrue(preset_ops.apply_preset(
            w, presets.LAB_PRESET_NAME, persist=False))
        QApplication.processEvents()
        self.assertEqual(w.config_name, "cu_lab_1d")
        self.assertEqual(w.params["2θ 下限 (°)"].value(), 5.0)
        self.assertTrue(w.params["拟合Kα2"].isChecked())

    def test_remember_last_scene_choices(self):
        w = self.w
        w.params["背景扣除模式"].setCurrentIndex(
            w.params["背景扣除模式"].findData("auto"))
        w.params["平滑曲线"].setChecked(True)
        w.params["拟合半窗 (°)"].setValue(0.2)
        w._session_enabled = True
        ui_defaults.save_current_scene(w)
        w._session_enabled = False
        stored = ui_state.scene_memory(presets.SCENE_LAB_1D)
        self.assertEqual(stored.get("背景扣除模式"), "auto")
        self.assertEqual(stored.get("平滑曲线"), True)
        self.assertAlmostEqual(stored.get("拟合半窗 (°)"), 0.2)
        # 新窗口读回该场景记忆
        w2 = create_window()
        try:
            self.assertEqual(
                w2.params["背景扣除模式"].currentData(), "auto")
            self.assertTrue(w2.params["平滑曲线"].isChecked())
            self.assertAlmostEqual(w2.params["拟合半窗 (°)"].value(), 0.2)
        finally:
            w2.close()
        # 恢复默认设置会清掉记忆
        ui_defaults.reset_scene_defaults(w)
        self.assertEqual(ui_state.scene_memory(presets.SCENE_LAB_1D), {})
        self.assertEqual(w.params["背景扣除模式"].currentData(), "off")
        self.assertFalse(w.params["平滑曲线"].isChecked())

    def test_narrow_workbench_hides_file_dock_and_sidebar_toggles(self):
        w = self.w
        w.resize(1100, 700)
        QApplication.processEvents()
        w.phase_btn.click()
        QApplication.processEvents()
        editor = w.phase_editor
        self.assertFalse(w.file_dock.isVisible(),
                         "窄窗口进物相应自动收起文件栏")
        self.assertEqual(editor.minimumSizeHint().width() <= 900, True)
        self.assertTrue(editor.left_scroll.isVisible())
        editor.side_toggle.click()
        QApplication.processEvents()
        self.assertFalse(editor.left_scroll.isVisible())
        self.assertTrue(editor._side_collapsed)
        editor.side_toggle.click()
        QApplication.processEvents()
        self.assertTrue(editor.left_scroll.isVisible())
        w.phase_btn.click()
        QApplication.processEvents()
        self.assertTrue(w.file_dock.isVisible(),
                        "退出工作台后文件栏应恢复")

    def test_window_state_saves_splitters_and_docks(self):
        w = self.w
        w.phase_btn.click()
        QApplication.processEvents()
        editor = w.phase_editor
        editor.side_toggle.click()
        QApplication.processEvents()
        data = ui_state.capture_window_state(w)
        self.assertIn("geometry", data)
        self.assertIn("file_w", data)
        self.assertIn("splitters", data)
        self.assertTrue(data.get("side_collapsed", {}).get("phase"))
        # 另开新编辑器可恢复折叠状态
        editor.side_toggle.click()
        QApplication.processEvents()
        ui_state.update_section("window", data, merge=False)
        self.assertTrue(ui_state.restore_workbench_splitter(editor,
                                                            "phase"))
        ui_state.restore_workbench_layout(editor, "phase")
        self.assertFalse(editor.left_scroll.isVisible())

    def test_preset_manager_has_scene_selector(self):
        dlg = preset_ops.PresetManagerDialog(self.w)
        try:
            self.assertEqual(dlg.scene_combo.count(), 2)
            self.assertEqual(dlg.scene_combo.currentData(),
                             presets.SCENE_LAB_1D)
            # 第二个内置方案（LMFP 三相）显示为同步辐射场景
            for i in range(dlg.list.count()):
                if dlg.list.item(i).data(
                        __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.UserRole
                ) == presets.DEFAULT_PRESET_NAME:
                    dlg.list.setCurrentRow(i)
                    break
            QApplication.processEvents()
            self.assertEqual(dlg.scene_combo.currentData(),
                             presets.SCENE_SYNCHROTRON_2D)
        finally:
            dlg.close()

    def test_dialog_clamp_fits_screen(self):
        from PySide6.QtWidgets import QDialog
        dlg = QDialog()
        dlg.setMinimumSize(900, 800)
        ui_state.clamp_dialog_to_screen(dlg)
        avail = QApplication.primaryScreen().availableGeometry()
        self.assertLessEqual(dlg.width(), int(avail.width() * 0.94) + 1)
        self.assertLessEqual(dlg.height(), int(avail.height() * 0.90) + 1)
        dlg.close()

    def test_mask_scope_defaults_to_checked_when_available(self):
        """掩膜生成范围默认「勾选的原始图」；一个都没勾时回退当前图像。"""
        w = self.w
        w.mask_btn.click()
        QApplication.processEvents()
        # 没有任何勾选 → 回退当前图像（与 prefer_checked_image 规则一致）
        self.assertEqual(w.mask_editor.scope_combo.currentData(), "current")
        checked = [w.mask_editor.scope_combo.itemData(i)
                   for i in range(w.mask_editor.scope_combo.count())]
        self.assertEqual(checked[0], "checked")


if __name__ == "__main__":
    unittest.main()
