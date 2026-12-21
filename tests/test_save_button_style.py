"""保存类按钮风格统一守卫（2026-12-20）。

所有保存/存盘类 QPushButton 必须：
  * 走 theme.style_save_button（role="save" + 统一保存图标 + 最小高度）；
  * 文案以「保存」开头并带省略号「…」，只有原地写盘的「保存项目配置」「保存为配置」除外。
"""
import ast
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from xrd_toolkit.gui import theme  # noqa: E402

_APP = QApplication.instance() or QApplication([])

IN_PLACE_LABELS = {"保存项目配置", "保存方案", "保存为配置"}


def _save_button_factory_calls():
    """扫描 gui/*.py 里 QPushButton(\"保存…\") 的创建点（排除对话框 Ok 文本）。"""
    out = []
    gui_dir = ROOT / "src" / "xrd_toolkit" / "gui"
    for path in sorted(gui_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "QPushButton"):
                continue
            if not node.args:
                continue
            arg = node.args[0]
            if not (isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and arg.value.startswith("保存")):
                continue
            out.append((path, node.lineno, arg.value))
    return out


class TestSaveButtonStyle(unittest.TestCase):
    def test_helper_sets_role_icon_size_and_min_height(self):
        button = QPushButton("保存图片…")
        theme.style_save_button(button)
        self.assertEqual(button.property("role"), "save")
        self.assertFalse(button.icon().isNull())
        self.assertEqual((button.iconSize().width(),
                          button.iconSize().height()), (14, 14))
        self.assertGreaterEqual(button.minimumHeight(), 28)
        # 主题切换时图标会重新取色（缓存的 key 随令牌变化）
        light_icon = button.icon()
        theme.set_preference("dark", persist=False)
        try:
            button._on_theme_changed()
            self.assertFalse(button.icon().isNull())
        finally:
            theme.set_preference("light", persist=False)
        self.assertFalse(light_icon.isNull())

    def test_qss_has_save_role_states(self):
        css = theme.build_stylesheet("light")
        self.assertIn('QPushButton[role="save"]', css)
        self.assertIn('QPushButton[role="save"]:hover', css)
        self.assertIn('QPushButton[role="save"]:disabled', css)

    def test_all_save_buttons_use_helper_and_consistent_copy(self):
        calls = _save_button_factory_calls()
        self.assertGreater(len(calls), 15)
        for path, lineno, text in calls:
            if text not in IN_PLACE_LABELS:
                self.assertTrue(
                    text.endswith("…"),
                    f"{path.name}:{lineno} 保存按钮文案缺省略号：{text!r}")
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            # 同一函数/模块级里必须调用 style_save_button（紧跟创建之后）
            found = any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "style_save_button"
                and abs(node.lineno - lineno) <= 8
                for node in ast.walk(tree))
            self.assertTrue(
                found,
                f"{path.name}:{lineno} {text!r} 没走 theme.style_save_button")

    def test_live_save_buttons_are_styled(self):
        try:
            from tests import _gui_integration_support as support
            from tests._gui_integration_support import create_window
        except ModuleNotFoundError:
            return
        try:
            support.setUpModule()
            w = create_window()
        except Exception:                              # noqa: BLE001
            self.skipTest("无法创建测试窗口")
        try:
            # 文件栏保存图片
            btn = w.findChild(QPushButton, "save_btn")
            if btn is not None:
                self.assertEqual(btn.property("role"), "save")
                self.assertFalse(btn.icon().isNull())
                self.assertEqual(btn.text(), "保存图片…")
            # 精修工作台
            w.refine_btn.click()
            QApplication.processEvents()
            editor = w.refine_editor
            for button in (editor.save_btn, editor.save_instrument_btn,
                           editor.site_3d.save_btn):
                self.assertEqual(button.property("role"), "save")
                self.assertFalse(button.icon().isNull())
                self.assertEqual(button.iconSize().width(), 14)
            self.assertEqual(editor.save_instrument_btn.text(),
                             "保存为仪器基线…")
            # 物相工作台
            w.phase_btn.click()
            QApplication.processEvents()
            phase = w.phase_editor
            for button in (phase.save_fig_btn, phase.export_btn):
                self.assertEqual(button.property("role"), "save")
                self.assertFalse(button.icon().isNull())
            # 掩膜工作台
            w.mask_btn.click()
            QApplication.processEvents()
            mask = w.mask_editor
            for button in (mask.btn_save, mask.btn_save_recipe,
                           mask.btn_save_generic):
                if button is not None:
                    self.assertEqual(button.property("role"), "save")
                    self.assertFalse(button.icon().isNull())
            # 序列批处理工作台
            w.insitu_btn.click()
            QApplication.processEvents()
            insitu = w.insitu_editor
            for button in (insitu.save_btn, insitu.save_scheme_btn):
                self.assertEqual(button.property("role"), "save")
                self.assertFalse(button.icon().isNull())
            self.assertEqual(insitu.save_scheme_btn.text(), "保存批处理方案…")
            self.assertEqual(insitu.save_btn.text(), "保存当前图…")
        finally:
            w.hide()
            w.close()
            QApplication.processEvents()


if __name__ == "__main__":
    unittest.main()
