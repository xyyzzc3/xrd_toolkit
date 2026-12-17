"""外观设置对话框（2026-12-17）：主题切换（跟随系统 / 日间 / 夜间）。

工具栏独立 [外观] 按钮打开；切换即时生效并写进 ui_state.json 的
`theme` 一节（下次启动沿用）。背景照片（阶段 3）以后也挂在这里。
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout)

from xrd_toolkit.gui import theme

_THEME_LABELS = (
    ("跟随系统", "system"),
    ("日间", "light"),
    ("夜间", "dark"),
)


class AppearanceDialog(QDialog):
    """外观设置：主题（即时生效）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("外观")
        self.setObjectName("appearance_dialog")
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("appearance_theme_combo")
        for label, key in _THEME_LABELS:
            self.theme_combo.addItem(label, key)
        current = theme.preference()
        idx = self.theme_combo.findData(current)
        if idx >= 0:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        form.addRow("主题", self.theme_combo)
        root.addLayout(form)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        theme.hint(self.status)
        root.addWidget(self.status)
        self._refresh_status()

        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("appearance_close_btn")
        self.close_btn.clicked.connect(self.accept)
        row.addWidget(self.close_btn)
        root.addLayout(row)

    def _refresh_status(self) -> str:
        pref = theme.preference()
        mode = theme.effective_mode()
        mode_text = "夜间" if mode == "dark" else "日间"
        if pref == "system":
            text = f"当前：跟随系统 → {mode_text}（切换即时生效）"
        else:
            text = f"当前：{mode_text}（切换即时生效，选择会自动记住）"
        self.status.setText(text)
        return text

    def _on_theme_changed(self, _index: int) -> None:
        pref = self.theme_combo.currentData()
        theme.set_preference(pref, persist=True)
        self._refresh_status()


def _open_appearance_dialog(window) -> None:
    """工具栏 [外观] 入口：打开模态外观设置。"""
    dlg = AppearanceDialog(window)
    try:
        from xrd_toolkit.gui.ui_state import clamp_dialog_to_screen
        clamp_dialog_to_screen(dlg)
    except Exception:                                  # noqa: BLE001
        pass
    dlg.exec()
