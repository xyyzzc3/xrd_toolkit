"""统一弹窗规范测试（2026-12-20）。

覆盖 `gui/dialog_style.py` 的按钮顺序/主次/默认行为、QDialogButtonBox
中文化、上次目录记忆，以及静态守卫（所有 QDialogButtonBox 都走统一
样式、错误提示不再直接 str(err)）。
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QPushButton, QVBoxLayout)

from xrd_toolkit.gui import dialog_style, ui_state

GUI_DIR = Path(__file__).resolve().parents[1] / "src" / "xrd_toolkit" / "gui"


def _app():
    return QApplication.instance() or QApplication([])


class TestDialogHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def test_footer_order_roles_and_default_behavior(self):
        dlg = QDialog()
        lay = QVBoxLayout(dlg)
        extra = QPushButton("恢复默认")
        accepted = []
        rejected = []
        dlg.accepted.connect(lambda: accepted.append(True))
        dlg.rejected.connect(lambda: rejected.append(True))
        ok, cancel = dialog_style.footer(
            dlg, lay, accept_text="应用", cancel_text="取消",
            extra_buttons=(extra,))
        row = lay.itemAt(0).layout()
        self.assertIsInstance(row, QHBoxLayout)
        widgets = [row.itemAt(i).widget() for i in range(row.count())
                   if row.itemAt(i).widget() is not None]
        self.assertEqual([w.text() for w in widgets],
                         ["恢复默认", "取消", "应用"])
        # 拉伸项夹在左侧次要动作和右侧按钮组之间
        self.assertTrue(row.itemAt(1).spacerItem() is not None)
        self.assertEqual(ok.property("role"), "primary")
        self.assertTrue(ok.isDefault())
        self.assertTrue(ok.autoDefault())
        self.assertFalse(cancel.isDefault())
        self.assertFalse(cancel.autoDefault())
        cancel.click()
        self.assertEqual(rejected, [True])
        self.assertEqual(accepted, [])
        ok.click()
        self.assertEqual(accepted, [True])

    def test_footer_accept_enabled_and_none_buttons(self):
        dlg = QDialog()
        lay = QVBoxLayout(dlg)
        ok, cancel = dialog_style.footer(
            dlg, lay, accept_text="导出", cancel_text=None,
            accept_enabled=False)
        self.assertIsNotNone(ok)
        self.assertIsNone(cancel)
        self.assertFalse(ok.isEnabled())

    def test_footer_in_form_layout(self):
        dlg = QDialog()
        form = QFormLayout(dlg)
        ok, cancel = dialog_style.footer(dlg, form, accept_text="确定",
                                         cancel_text="取消")
        self.assertIsNotNone(ok)
        self.assertIsNotNone(cancel)
        self.assertEqual(ok.text(), "确定")
        self.assertEqual(cancel.text(), "取消")
        self.assertEqual(form.rowCount(), 1)

    def test_close_footer(self):
        dlg = QDialog()
        lay = QVBoxLayout(dlg)
        save = QPushButton("保存报告…")
        close = dialog_style.close_footer(dlg, lay, extra_buttons=(save,))
        self.assertEqual(close.text(), "关闭")
        self.assertTrue(close.isDefault())
        self.assertTrue(close.autoDefault())
        row = lay.itemAt(0).layout()
        widgets = [row.itemAt(i).widget() for i in range(row.count())
                   if row.itemAt(i).widget() is not None]
        self.assertEqual([w.text() for w in widgets], ["保存报告…", "关闭"])

    def test_style_button_box_translates_and_roles(self):
        dlg = QDialog()
        lay = QVBoxLayout(dlg)
        box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dlg)
        lay.addWidget(box)
        dialog_style.style_button_box(box, accept_text="保存",
                                      cancel_text="取消")
        dlg.show()
        _app().processEvents()
        ok = box.button(QDialogButtonBox.Ok)
        cancel = box.button(QDialogButtonBox.Cancel)
        self.assertEqual(ok.text(), "保存")
        self.assertEqual(cancel.text(), "取消")
        self.assertEqual(ok.property("role"), "primary")
        self.assertTrue(ok.isDefault())
        self.assertTrue(ok.autoDefault())
        self.assertFalse(cancel.isDefault())
        self.assertFalse(cancel.autoDefault())
        # 统一顺序：[拉伸][取消][保存]，不跟随平台默认的 OK 在左
        row = box.layout()
        order = [row.itemAt(i).widget().text() for i in range(row.count())
                 if row.itemAt(i).widget() is not None]
        self.assertEqual(order, ["取消", "保存"])
        self.assertIsNotNone(row.itemAt(0).spacerItem())
        self.assertLess(cancel.geometry().x(), ok.geometry().x())
        dlg.close()

    def test_style_button_box_close_only(self):
        dlg = QDialog()
        lay = QVBoxLayout(dlg)
        box = QDialogButtonBox(QDialogButtonBox.Close, parent=dlg)
        lay.addWidget(box)
        dialog_style.style_button_box(box)
        dlg.show()
        _app().processEvents()
        close = box.button(QDialogButtonBox.Close)
        self.assertEqual(close.text(), "关闭")
        self.assertTrue(close.isDefault())
        self.assertTrue(close.autoDefault())
        row = box.layout()
        order = [row.itemAt(i).widget().text() for i in range(row.count())
                 if row.itemAt(i).widget() is not None]
        self.assertEqual(order, ["关闭"])
        dlg.close()

    def test_prepare_dialog_title_modal_min_width_and_hint(self):
        dlg = QDialog()
        dialog_style.prepare_dialog(dlg, title="测试弹窗", modal=True,
                                    min_width=360)
        self.assertEqual(dlg.windowTitle(), "测试弹窗")
        self.assertTrue(dlg.isModal())
        self.assertGreaterEqual(dlg.minimumWidth(), 360)
        hint = dialog_style.hint_label("说明文字")
        self.assertTrue(hint.wordWrap())
        self.assertEqual(hint.text(), "说明文字")
        dlg.setModal(False)
        dialog_style.prepare_dialog(dlg, modal=False)
        self.assertFalse(dlg.isModal())

    def test_prepare_before_layout_does_not_shrink_dialog(self):
        """先 prepare 再搭布局：内容不会被锁在 100×30 小窗里裁掉。"""
        from PySide6.QtWidgets import QLabel, QVBoxLayout
        dlg = QDialog()
        dialog_style.prepare_dialog(dlg, title="布局后置", modal=True,
                                    min_width=320)
        lay = QVBoxLayout(dlg)
        label = QLabel("这是一段需要完整显示的说明文字，" * 3)
        label.setWordWrap(True)
        lay.addWidget(label)
        dialog_style.close_footer(dlg, lay)
        dlg.show()
        _app().processEvents()
        _app().processEvents()
        try:
            self.assertGreaterEqual(dlg.width(), 320)
            self.assertGreater(dlg.height(), 80)
            self.assertGreaterEqual(label.height(),
                                    label.heightForWidth(label.width()))
        finally:
            dlg.close()
            dlg.deleteLater()


class TestDialogDirectoryMemory(unittest.TestCase):
    def test_last_dir_fallback_and_remember_file_parent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "ui_state.json"
            fallback = root / "fallback"
            fallback.mkdir()
            sub = root / "chosen"
            sub.mkdir()
            with mock.patch.object(ui_state, "STATE_PATH", state):
                self.assertEqual(dialog_style.last_dir("save_figure",
                                                       fallback), fallback)
                target = sub / "图.pdf"
                dialog_style.remember_dir("save_figure", target)
                self.assertEqual(dialog_style.last_dir("save_figure",
                                                       fallback), sub)
                saved = ui_state.load_state()
                self.assertEqual(saved["dialog_dirs"]["save_figure"],
                                 str(sub))
                # 目录被删掉后退回默认，不把用户困在不存在的路径
                sub.rmdir()
                self.assertEqual(dialog_style.last_dir("save_figure",
                                                       fallback), fallback)

    def test_remember_dir_accepts_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "ui_state.json"
            chosen = root / "out"
            chosen.mkdir()
            with mock.patch.object(ui_state, "STATE_PATH", state):
                dialog_style.remember_dir("export_1d", chosen)
                self.assertEqual(dialog_style.last_dir("export_1d"),
                                 chosen)

    def test_clean_state_keeps_only_string_dialog_dirs(self):
        raw = {"dialog_dirs": {"good": "/tmp", "bad": 3, "": "/tmp"}}
        cleaned = ui_state._clean_state(raw)
        self.assertEqual(cleaned["dialog_dirs"], {"good": "/tmp"})
        self.assertIn("dialog_dirs", ui_state._empty_state())


class TestDialogStaticGuards(unittest.TestCase):
    def test_every_dialog_button_box_is_restyled(self):
        """所有 QDialogButtonBox 构造后都调用 style_button_box（不露英文）。"""
        files = list(GUI_DIR.rglob("*.py"))
        for path in files:
            lines = path.read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if "QDialogButtonBox(" not in line:
                    continue
                if line.strip().startswith(("from ", "import ")):
                    continue
                window = "\n".join(lines[index:index + 12])
                self.assertIn(
                    "style_button_box", window,
                    f"{path.relative_to(GUI_DIR)}:{index + 1} "
                    "QDialogButtonBox 没有走 dialog_style.style_button_box")

    def test_no_raw_str_err_in_message_boxes(self):
        for path in GUI_DIR.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for index, line in enumerate(text.splitlines()):
                if "QMessageBox." not in line:
                    continue
                if "str(err)" in line and "user_error_text" not in line:
                    self.fail(
                        f"{path.relative_to(GUI_DIR)}:{index + 1} "
                        "错误提示直接用了 str(err)，应走 user_error_text")


if __name__ == "__main__":
    unittest.main()
