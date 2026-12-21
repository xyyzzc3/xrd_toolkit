"""GUI 配置选择器的单元测试（unittest，环境无 pytest）。

不弹真实窗口：QT_QPA_PLATFORM=offscreen 让 Qt 在内存里画（不显示），
create_window() 与事件循环分离，测试里只建窗口、不进 app.exec()。
验证：
  - 下拉框条目 = config.py CONFIGS 的全部 key，默认选中 DEFAULT_CONFIG；
  - 启动即把默认条目的标定几何填进参数坞（距离 1595.8 mm 等）；
  - 切换条目触发参数同步 + window.config 更新（含 beam_center）。

运行：python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QPushButton

from xrd_toolkit.config import CONFIGS, DEFAULT_CONFIG, entry_display
from xrd_toolkit.gui.app import create_window
from xrd_toolkit.gui import preset_ops as gui_preset_ops
from xrd_toolkit.gui.panel_state import set_geometry

from xrd_toolkit.gui import watchdog as gui_watchdog

# 看门狗的现场文件默认落在仓库 outputs/；测试改到临时目录（见 test_gui_integration_core 同款说明）
gui_watchdog.OUT_DIR = Path(tempfile.mkdtemp(prefix="xrd_hang_cfg_"))

# QApplication 是进程级单例：模块加载时建一次，所有测试共用
_app = QApplication.instance() or QApplication([])


class TestConfigSelector(unittest.TestCase):
    """下拉框内容与默认选中（不修改注册表，只读检查）。"""

    def test_entries_match_registry(self):
        """几何选择器现在住在方案管理页：条目 = CONFIGS。"""
        w = create_window()
        try:
            dlg = gui_preset_ops.PresetManagerDialog(w)
            combo = dlg.geom_combo
            self.assertEqual(combo.count(), len(CONFIGS))
            keys = [combo.itemData(i) for i in range(combo.count())]
            self.assertEqual(set(keys), set(CONFIGS))
            dlg.close()
        finally:
            w.close()

    def test_default_selected(self):
        """2026-12-16：新用户默认实验室内置方案 = cu_lab_1d。"""
        w = create_window()
        try:
            self.assertEqual(w.config_name, "cu_lab_1d")
        finally:
            w.close()

    def test_startup_applies_default_geometry(self):
        """启动即应用默认条目：window.config = 该条目的完整几何。

        2026-09-26 起参数坞里那三行只读字段（像素/波长/距离）撤了，
        读数改走坞顶"几何配置"那一行的悬停提示——测试跟着看提示文本。
        """
        w = create_window()
        try:
            geom = CONFIGS["cu_lab_1d"]["geometry"]
            self.assertEqual(w.config, CONFIGS["cu_lab_1d"])
            tip = w.geom_row.toolTip()
            self.assertIn(f"{geom['dist_m'] * 1e3:.2f} mm", tip)
            self.assertIn(f"{geom['wavelength_m'] * 1e10:.4f}", tip)
            self.assertIn(f"{geom['pixel_size_m'] * 1e6:.1f}", tip)
        finally:
            w.close()


class TestConfigSwitch(unittest.TestCase):
    """切换条目：信号触发 _apply_config，参数与 window.config 同步。

    用临时假条目测切换路径（注册表在测试进程内加一条，不写回文件；
    测完恢复原状，避免影响同进程的其他测试）。
    """

    FAKE_KEY = "_test_fake_config"

    def setUp(self):
        self._saved = CONFIGS.get(self.FAKE_KEY, None)
        CONFIGS[self.FAKE_KEY] = {
            "label": "测试条目",
            "geometry": dict(pixel_size_m=150e-6, wavelength_m=0.15e-10,
                             dist_m=1.2),
            "beam_center": (100.0, 100.0),
        }

    def tearDown(self):
        if self._saved is None:
            CONFIGS.pop(self.FAKE_KEY, None)
        else:
            CONFIGS[self.FAKE_KEY] = self._saved

    def test_dock_combo_switches_geometry(self):
        """坞顶下拉（2026-11-17 回到外面）选中 = 立即换当前会话几何。"""
        from xrd_toolkit.gui.param_dock.pages import _on_dock_geometry
        w = create_window()
        try:
            idx = w.geom_combo.findData(self.FAKE_KEY)
            self.assertGreaterEqual(idx, 0)
            w.geom_combo.setCurrentIndex(idx)
            _on_dock_geometry(w)
            self.assertEqual(w.config_name, self.FAKE_KEY)
            self.assertEqual(w.config, CONFIGS[self.FAKE_KEY])
        finally:
            w.close()

    def test_switch_applies_new_geometry(self):
        w = create_window()
        try:
            # 偏离提示要有"方案"作参照：先显式应用内置示例
            from xrd_toolkit import presets
            gui_preset_ops.apply_preset(w, presets.DEFAULT_PRESET_NAME, persist=False)
            # 唯一入口 = set_geometry(key)：状态写 window.config，灰字跟着换。
            set_geometry(w, self.FAKE_KEY)
            self.assertEqual(w.config_name, self.FAKE_KEY)
            self.assertEqual(w.config, CONFIGS[self.FAKE_KEY])
            tip = w.geom_row.toolTip()
            self.assertIn("1200.00 mm", tip)
            self.assertIn("0.1500", tip)
            self.assertIn("150.0", tip)
            self.assertEqual(w.config["beam_center"], (100.0, 100.0))
            self.assertEqual(w.geom_combo.currentData(), self.FAKE_KEY,
                             "坞顶下拉应变成新几何")
            self.assertIn("未写进项目配置", w.geom_label.text(),
                          "它不在方案里，要带偏离提示")
            # 方案管理页的几何下拉：文字 = key_备注，完整 label 在悬停提示
            dlg = gui_preset_ops.PresetManagerDialog(w)
            combo = dlg.geom_combo
            idx = combo.findData(self.FAKE_KEY)
            self.assertGreaterEqual(idx, 0)
            self.assertEqual(
                combo.itemText(idx),
                entry_display(self.FAKE_KEY, CONFIGS[self.FAKE_KEY]))
            self.assertEqual(
                combo.itemData(idx, Qt.ToolTipRole),
                CONFIGS[self.FAKE_KEY]["label"])
            dlg.close()
        finally:
            w.close()


class TestImageParams(unittest.TestCase):
    """图像参数组：只看图不参与计算的那几个控件。"""

    def test_auto_contrast_default_and_locks_boxes(self):
        w = create_window()
        try:
            # 默认自动对比度开 → 两个输入框置灰（对应 CLI 不给
            # --vmin/--vmax 时的自动分位数行为）
            self.assertTrue(w.params["自动对比度"].isChecked())
            self.assertFalse(w.params["对比度下限"].isEnabled())
            self.assertFalse(w.params["对比度上限"].isEnabled())
            # 取消勾选 → 输入框放开，可手填
            w.params["自动对比度"].setChecked(False)
            self.assertTrue(w.params["对比度下限"].isEnabled())
            self.assertTrue(w.params["对比度上限"].isEnabled())
            # 重新勾回 → 再次置灰
            w.params["自动对比度"].setChecked(True)
            self.assertFalse(w.params["对比度下限"].isEnabled())
        finally:
            w.close()

    def test_profile_angle_default_horizontal(self):
        w = create_window()
        try:
            # 默认 0° = 水平剖面线（view_diffraction --angle 默认值）
            self.assertEqual(w.params["剖面角度 (°)"].value(), 0.0)
            w.params["剖面角度 (°)"].setValue(90.0)   # 输入范围不报错
            self.assertEqual(w.params["剖面角度 (°)"].value(), 90.0)
        finally:
            w.close()


class TestResetButtons(unittest.TestCase):
    """两个参数组各自的 [恢复默认]：只复位参数，不触发计算。"""

    def test_reset_data_params(self):
        w = create_window()
        try:
            cfg = w.config["geometry"]
            w.params["2θ 下限 (°)"].setValue(10.0)
            w.params["输出点数"].setValue(5000)
            w.findChild(QPushButton, "reset_data_btn").click()
            # 区间/点数回到当前场景默认（实验室 1D：5–90° / 3000 点）
            self.assertEqual(w.params["2θ 下限 (°)"].value(), 5.0)
            self.assertEqual(w.params["2θ 上限 (°)"].value(), 90.0)
            self.assertEqual(w.params["输出点数"].value(), 3000)
            self.assertIn(f"{cfg['dist_m'] * 1e3:.2f} mm",
                          w.geom_row.toolTip())
            self.assertIn("数据参数已恢复当前场景默认",
                          w.log_text.toPlainText())
        finally:
            w.close()

    def test_reset_image_params(self):
        w = create_window()
        try:
            w.params["自动对比度"].setChecked(False)
            w.params["对比度下限"].setValue(500.0)
            w.params["剖面角度 (°)"].setValue(45.0)
            w.findChild(QPushButton, "reset_image_btn").click()
            self.assertTrue(w.params["自动对比度"].isChecked())
            self.assertEqual(w.params["对比度下限"].value(), 1.0)
            self.assertEqual(w.params["对比度上限"].value(), 100000.0)
            self.assertEqual(w.params["剖面角度 (°)"].value(), 0.0)
            # 自动对比度回到开 → 两个输入框重新置灰
            self.assertFalse(w.params["对比度下限"].isEnabled())
            self.assertIn("图像参数已恢复默认", w.log_text.toPlainText())
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
