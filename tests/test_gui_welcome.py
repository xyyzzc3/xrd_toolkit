"""空态欢迎卡 + 参数坞折叠说明（2026-11-28 视觉第五轮）。

欢迎卡是 MDI viewport 的普通子控件，不是子窗口：
  - 没有子窗口时显示并居中；
  - 开一张图/工作台后隐藏；
  - 全部关掉后再出现。
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QLabel, QMenu, QPushButton, QToolButton, QWidget)

from tests import _gui_integration_support as _support  # noqa: E402


def setUpModule():
    _support.setUpModule()


class TestWelcomeCard(unittest.TestCase):
    def setUp(self):
        self.w = _support.create_window()
        self.w.resize(1600, 1000)
        self.w.show()
        self._settle()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        QApplication.processEvents()

    def _settle(self):
        # 子窗口增删的同步是 singleShot(0) 投递的，多转两圈
        for _ in range(3):
            QApplication.processEvents()

    def test_card_tracks_subwindow_count(self):
        card = self.w.welcome_card
        self.assertIsNotNone(card)
        self.assertFalse(card.isHidden())
        self.assertFalse(self.w.mdi.subWindowList())

        sub = self.w.mdi.addSubWindow(QWidget())
        sub.resize(200, 150)
        sub.show()
        self._settle()
        self.assertTrue(card.isHidden(),
                        "有子窗口时欢迎卡应隐藏")

        sub.close()
        sub.deleteLater()
        self._settle()
        self.assertFalse(card.isHidden(),
                         "关掉全部子窗口后欢迎卡应回来")
        self.assertFalse(self.w.mdi.subWindowList())

    def test_stacked_workbench_page_does_not_block_welcome(self):
        """工作台住中央堆叠页：进工作台藏分析页，退出回分析页欢迎卡还在。"""
        self.w.mask_btn.click()
        self._settle()
        self.assertIs(self.w.center_stack.currentWidget(), self.w.mask_dock)
        self.assertEqual(self.w.mdi.subWindowList(), [],
                         "工作台不再占用 MDI 图子窗口")
        self.assertTrue(self.w._center_workspace_page.isHidden())
        self.assertFalse(self.w.welcome_card.isVisible(),
                         "进入掩膜工作台后欢迎页不可见")
        self.w.mask_btn.click()
        self._settle()
        self.assertFalse(self.w._center_workspace_page.isHidden())
        self.assertTrue(self.w.welcome_card.isVisible(),
                        "回到分析页后欢迎页应回来")
        # 有真正显示着的图面板时，欢迎页仍要隐藏
        sub = self.w.mdi.addSubWindow(QWidget())
        sub.resize(200, 150)
        sub.show()
        self._settle()
        self.assertTrue(self.w.welcome_card.isHidden())
        sub.close()
        sub.deleteLater()
        self._settle()
        self.assertFalse(self.w.welcome_card.isHidden())

    def test_close_button_hides_and_entries_reopen_welcome(self):
        from xrd_toolkit.gui.polish import ChromeButton
        card = self.w.welcome_card
        close_btn = card.findChild(ChromeButton, "welcomeCloseBtn")
        self.assertIsNotNone(close_btn, "欢迎卡右上角应有统一关闭图标按钮")
        close_btn.click()
        self._settle()
        self.assertTrue(card.isHidden(), "点 × 后欢迎卡应隐藏")
        # 不在壁纸中央常驻 [显示欢迎页] 文字按钮
        self.assertFalse(hasattr(self.w, "welcome_reopen_btn"))
        centered = [b for b in self.w.mdi.viewport().findChildren(QPushButton)
                    if b.text() == "显示欢迎页"]
        self.assertEqual(centered, [])
        # 空工作区右键菜单可以重新显示欢迎页（不弹真实菜单，直接测菜单项）
        from xrd_toolkit.gui.panel_layout import _empty_workspace_menu
        self.assertEqual(self.w.mdi.viewport().contextMenuPolicy(),
                         Qt.ContextMenuPolicy.CustomContextMenu)
        menu = _empty_workspace_menu(self.w)
        acts = list(menu.actions())
        self.assertEqual([a.text() for a in acts], ["显示欢迎页"])
        acts[0].trigger()
        self._settle()
        self.assertFalse(card.isHidden(), "右键 [显示欢迎页] 应恢复卡片")
        # 帮助菜单里也有同一个入口
        close_btn.click()
        self._settle()
        self.assertTrue(card.isHidden())
        self.assertIn("welcome", self.w.menu_actions)
        self.w.menu_actions["welcome"].trigger()
        self._settle()
        self.assertFalse(card.isHidden(),
                         "[帮助 → 显示欢迎页] 应恢复卡片")

    def test_dismissed_welcome_stays_hidden_across_plot_windows(self):
        self.w.welcome_card.close_button.click()
        self._settle()
        sub = self.w.mdi.addSubWindow(QWidget())
        sub.resize(200, 150)
        sub.show()
        self._settle()
        self.assertTrue(self.w.welcome_card.isHidden())
        sub.close()
        sub.deleteLater()
        self._settle()
        self.assertTrue(self.w.welcome_card.isHidden(),
                        "手动关掉后不再自动弹回欢迎页")
        self.assertFalse(hasattr(self.w, "welcome_reopen_btn"))

    def test_closed_state_persists_across_restart(self):
        from xrd_toolkit.gui import ui_state
        old_path = ui_state.STATE_PATH
        tmpdir = Path(tempfile.mkdtemp(prefix="xrd_welcome_state_"))
        ui_state.STATE_PATH = tmpdir / "ui_state.json"
        w2 = None
        try:
            self.w._session_enabled = True
            self.w.welcome_card.close_button.click()
            self._settle()
            self.w._session_enabled = False
            saved = ui_state.load_state()["window"]
            self.assertTrue(saved.get("welcome_hidden"),
                            "关闭欢迎页应写进 window 状态")
            w2 = _support.create_window()
            w2.resize(1200, 800)
            w2.show()
            self._settle()
            self.assertTrue(w2._welcome_dismissed)
            self.assertTrue(w2.welcome_card.isHidden(),
                            "重启后欢迎页保持关闭")
            self.assertFalse(hasattr(w2, "welcome_reopen_btn"))
            w2._session_enabled = True
            w2.menu_actions["welcome"].trigger()
            self._settle()
            w2._session_enabled = False
            self.assertFalse(
                ui_state.load_state()["window"].get("welcome_hidden",
                                                     False))
        finally:
            if w2 is not None:
                w2.hide()
                w2.close()
                w2.deleteLater()
                QApplication.processEvents()
            ui_state.STATE_PATH = old_path
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_compact_steps_and_action_buttons(self):
        card = self.w.welcome_card
        text = "\n".join(lb.text() for lb in card.findChildren(QLabel))
        self.assertIn("拖入数据", text)
        self.assertIn("几何", text)
        self.assertIn("Cu Kα", text)
        self.assertIn("物相", text)
        self.assertIn("校准", text)
        # 长注意事项收进使用说明，不再堆在欢迎页上
        self.assertNotIn("不要用它积分 2D", text)
        self.assertNotIn("手动 zero", text)
        open_btn = card.findChild(QPushButton, "welcomeOpenBtn")
        guide_btn = card.findChild(QPushButton, "welcomeGuideBtn")
        self.assertIsNotNone(open_btn)
        self.assertEqual(open_btn.text(), "打开数据…")
        self.assertIsNotNone(guide_btn)
        self.assertEqual(guide_btn.text(), "打开使用说明")
        self.assertTrue(guide_btn.isVisible())
        self.assertGreaterEqual(guide_btn.minimumHeight(), 32)
        self.assertIn("F1", guide_btn.toolTip())
        text = "\n".join(lb.text() for lb in card.findChildren(QLabel))
        self.assertIn("F1", text)
        self.assertIn("[帮助]", text)
        self.assertIn("《使用说明》", text)
        self.assertIn("所有数据只在本机处理", text)

    def test_welcome_buttons_trigger_open_dialog_and_manual(self):
        from unittest import mock
        from xrd_toolkit.gui import app as gui_app
        from xrd_toolkit.gui.files import build as files_build
        with mock.patch.object(
                files_build.QFileDialog, "getOpenFileNames",
                return_value=([], "")) as opened:
            self.w.welcome_card.open_button.click()
            self._settle()
            self.assertTrue(opened.called,
                            "[打开数据…] 应打开文件选择框")
        with mock.patch.object(
                gui_app.QDesktopServices, "openUrl") as uri_opened:
            self.w.welcome_card.guide_button.click()
            self._settle()
            self.assertTrue(uri_opened.called,
                            "[打开使用说明] 应打开使用说明")

    def test_long_page_hint_is_collapsed_by_default(self):
        toggle = self.w.findChild(QToolButton, "paramHintToggle")
        self.assertIsNotNone(toggle, "1D 页的「说明」按钮没建出来")
        self.assertEqual(toggle.text(), "说明")
        label = next((lb for lb in self.w.findChildren(QLabel)
                      if "2θ 范围与点数在参数面板顶部" in lb.text()), None)
        self.assertIsNotNone(label)
        self.assertTrue(label.isHidden(), "长说明默认应收起")

        toggle.click()
        self._settle()
        self.assertFalse(label.isHidden(), "点开后说明应显示")


if __name__ == "__main__":
    unittest.main()
