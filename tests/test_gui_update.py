"""更新入口与对话框的窗口级测试（2026-12-07）。"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from xrd_toolkit.gui.app import create_window  # noqa: E402
from xrd_toolkit.gui import update_dialog  # noqa: E402
from xrd_toolkit.services import updates  # noqa: E402

_app = QApplication.instance() or QApplication([])


class TestUpdateUi(unittest.TestCase):
    def test_menu_action_present(self):
        w = create_window()
        try:
            self.assertIn("update", w.menu_actions)
            self.assertEqual(w.menu_actions["update"].text(), "检查更新…")
        finally:
            w.close()
            _app.processEvents()

    def test_dialog_without_platform_asset(self):
        w = create_window()
        try:
            info = updates.UpdateInfo(
                current="0.2.5", latest="9.9.9", available=True,
                notes="demo notes", released="2026-12-07", asset=None)
            dlg = update_dialog.UpdateDialog(w, info)
            try:
                self.assertFalse(dlg.btn_download.isEnabled())
                self.assertIn("当前平台没有自动下载包",
                              dlg.detail.text())
                self.assertIn("demo notes", dlg.notes.toPlainText())
                texts = " ".join(child.text()
                                  for child in dlg.findChildren(QLabel))
                self.assertIn("9.9.9", texts)
            finally:
                dlg.close()
        finally:
            w.close()
            _app.processEvents()

    def test_install_hint_mentions_user_data(self):
        text = update_dialog._install_hint("/tmp/update.zip")
        self.assertIn("update.zip", text)
        self.assertIn("用户数据", text)


if __name__ == "__main__":
    unittest.main()
