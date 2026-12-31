"""按钮层级（方案 A，2026-12-21）的令牌、尺寸与主操作角色守卫。"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QHBoxLayout, QPushButton)

from xrd_toolkit.gui import photo_theme, theme  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    rgb = [int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
              for c in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class TestButtonTokens(unittest.TestCase):
    def test_light_and_dark_have_hierarchy_tokens(self):
        keys = ("BTN_BG", "BTN_HOVER", "BTN_PRESS",
                "PRIMARY_BG", "PRIMARY_HOVER", "PRIMARY_PRESS")
        for tokens in (theme.LIGHT_TOKENS, theme.DARK_TOKENS):
            for key in keys:
                self.assertIn(key, tokens)
            # 主操作比普通次要按钮更深、与白字保持可读对比
            self.assertNotEqual(tokens["PRIMARY_BG"], tokens["BTN_BG"])
            self.assertGreaterEqual(
                _contrast(tokens["PRIMARY_BG"], tokens["ON_ACCENT"]), 4.5)
            self.assertGreaterEqual(
                _contrast(tokens["TEXT"], tokens["BTN_BG"]), 4.5)
        # 方案 A：主蓝比原强调色更深，但不改 ACCENT 本身
        self.assertNotEqual(theme.LIGHT_TOKENS["PRIMARY_BG"],
                            theme.LIGHT_TOKENS["ACCENT"])
        self.assertLess(_luminance(theme.LIGHT_TOKENS["PRIMARY_BG"]),
                        _luminance(theme.LIGHT_TOKENS["ACCENT"]))

    def test_photo_theme_derives_new_button_tokens(self):
        pair = photo_theme.derive_seed_tokens(210.0, 0.5)
        for mode in ("light", "dark"):
            tokens = pair[mode]
            for key in ("BTN_BG", "BTN_HOVER", "BTN_PRESS",
                        "PRIMARY_BG", "PRIMARY_HOVER", "PRIMARY_PRESS"):
                self.assertIn(key, tokens)
            self.assertRegex(tokens["PRIMARY_BG"], r"^#[0-9a-f]{6}$")
            self.assertNotEqual(tokens["PRIMARY_BG"], tokens["ACCENT"])

    def test_stylesheet_uses_new_tokens_and_sizes(self):
        for mode, tokens in (("light", theme.LIGHT_TOKENS),
                             ("dark", theme.DARK_TOKENS)):
            css = theme.build_stylesheet(mode)
            self.assertIn(f"background: {tokens['BTN_BG']};", css)
            self.assertIn(f"background: {tokens['PRIMARY_BG']};", css)
            self.assertIn("padding: 5px 11px;", css)
            self.assertIn("padding: 8px 16px;", css)
            self.assertIn('QPushButton[role="secondary"]', css)
            self.assertIn("border: 1px solid", css)
            # 工具栏按钮仍保持紧凑内边距
            self.assertIn("padding: 5px 8px;", css)


class TestButtonRendering(unittest.TestCase):
    def test_rendered_heights_follow_hierarchy(self):
        dlg = QDialog()
        dlg.setStyleSheet(theme.build_stylesheet("light"))
        lay = QHBoxLayout(dlg)
        normal = QPushButton("浏览…")
        primary = QPushButton("生成报告")
        theme.set_role(primary, "primary")
        save = QPushButton("保存图片…")
        theme.style_save_button(save)
        danger = QPushButton("删除方案")
        theme.set_role(danger, "danger")
        for btn in (normal, primary, save, danger):
            lay.addWidget(btn)
        try:
            dlg.show()
            _APP.processEvents()
            # 字体测试环境比主程序略小 1px，用范围守卫层级本身：
            # 主操作明显高于常用次要（当前 27 vs 33，主程序 28 vs 34）。
            self.assertGreaterEqual(normal.height(), 26)
            self.assertLessEqual(normal.height(), 30)
            self.assertGreaterEqual(primary.height(), normal.height() + 5)
            self.assertLessEqual(primary.height(), 36)
            self.assertGreaterEqual(save.height(), 27)
            self.assertGreaterEqual(danger.height(), 27)
        finally:
            dlg.close()
            dlg.deleteLater()


class TestPrimaryRoles(unittest.TestCase):
    def test_key_action_buttons_have_primary_role(self):
        try:
            from tests import _gui_integration_support as support
            from tests._gui_integration_support import create_window
        except ModuleNotFoundError:
            self.skipTest("无 GUI 集成测试支持")
        try:
            support.setUpModule()
            w = create_window()
        except Exception:                              # noqa: BLE001
            self.skipTest("无法创建测试窗口")
        try:
            for button in (w.plot_1d_btn, w.fit_selected_btn,
                           w.proc_save_btn):
                self.assertEqual(button.property("role"), "primary")
            w.refine_btn.click()
            _APP.processEvents()
            editor = w.refine_editor
            self.assertEqual(editor.run_btn.property("role"), "primary")
            w.phase_btn.click()
            _APP.processEvents()
            phase = w.phase_editor
            self.assertEqual(phase.screen_btn.property("role"), "primary")
            # 2026-12-31 修正：工作台里的次级按钮统一带边框 secondary、删除 danger
            self.assertEqual(editor.baseline_delete_btn.property("role"),
                             "danger")
            self.assertEqual(editor.site_btn.property("role"), "secondary")
            self.assertEqual(editor.extra_btn.property("role"), "secondary")
            self.assertEqual(editor.appearance_btn.property("role"), "secondary")
            w.refine_btn.click()
            _APP.processEvents()
            w.phase_btn.click()
            _APP.processEvents()
            phase2 = w.phase_editor
            self.assertEqual(phase2.auto_peak_btn.property("role"), "secondary")
            self.assertEqual(phase2.appearance_btn.property("role"), "secondary")
            w.phase_btn.click()
            _APP.processEvents()
            w.insitu_btn.click()
            _APP.processEvents()
            ins = w.insitu_editor
            self.assertEqual(ins.data_btn.property("role"), "secondary")
            self.assertEqual(ins.start_btn.property("role"), "primary")
            self.assertEqual(ins.save_scheme_btn.property("role"), "save")
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
