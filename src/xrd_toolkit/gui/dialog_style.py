"""统一弹窗外观与操作习惯（2026-12-20）。

约定（所有新弹窗都走这里，旧弹窗逐步对齐）：

  * 标题：短语、不加句号；说明文字用 theme.hint() 灰字并自动换行。
  * 底部按钮：左「取消」右「主操作」（主操作 primary 角色 + 默认按钮，
    回车触发；取消不抢默认；Esc 等同取消/关闭）。只有关闭动作时
    右对齐一个「关闭」。
  * 模态：需要用户做决定的确认/设置框用模态 exec()；可边看边用的
    参考窗口（报告/结构参数/显示选项面板）用非模态 show()，显式
    setModal(False)。
  * 文件框：同类文件共用上次目录（ui_state.json 的 dialog_dirs），
    传入的默认目录只作为第一次的起点。
  * 错误：QMessageBox.critical + "<动作>失败" 标题 + user_error_text。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QPushButton)

from xrd_toolkit import paths
from xrd_toolkit.gui import theme, ui_state

OK = "确定"
CANCEL = "取消"
APPLY = "应用"
CLOSE = "关闭"

def prepare_dialog(dialog, *, title=None, modal=None, min_width=None,
                   clamp=True):
    """标题 / 模态 / 最小宽度 / 夹到屏幕内：弹窗统一的入口。"""
    if title is not None:
        dialog.setWindowTitle(str(title))
    if modal is not None:
        dialog.setModal(bool(modal))
    if min_width is not None:
        dialog.setMinimumWidth(int(min_width))
    if clamp:
        lay = dialog.layout()
        if lay is None or lay.isEmpty():
            # 很多旧弹窗在搭布局之前就调用这里；当场夹屏会把窗口先缩成
            # 100×30，后面再加内容就被裁。等事件循环跑起来、布局搭好后
            # 再按内容 sizeHint 定尺寸并夹屏。
            from PySide6.QtCore import QTimer

            def _fit_later():
                try:
                    if dialog.layout() is not None:
                        dialog.adjustSize()
                    ui_state.clamp_dialog_to_screen(dialog)
                except RuntimeError:
                    pass

            QTimer.singleShot(0, _fit_later)
        else:
            ui_state.clamp_dialog_to_screen(dialog)
    return dialog


def hint_label(text) -> QLabel:
    """统一灰字说明：自动换行 + theme.hint。"""
    label = QLabel(str(text))
    label.setWordWrap(True)
    theme.hint(label)
    return label


def footer(dialog, layout, *, accept_text=OK, cancel_text=CANCEL,
           primary=True, accept_enabled=True, on_accept=None,
           on_reject=None, extra_buttons=()):
    """底部按钮行：[次要动作…] 拉伸 [取消] [主操作]（主操作在最右）。

    extra_buttons 是已创建好的 QPushButton（如「全选」「恢复默认」），
    会排在左侧。返回 (accept_btn, cancel_btn)；不需要的按钮传 None。
    """
    row = QHBoxLayout()
    for button in extra_buttons or ():
        row.addWidget(button)
    row.addStretch(1)
    cancel_btn = None
    accept_btn = None
    if cancel_text:
        cancel_btn = QPushButton(str(cancel_text))
        cancel_btn.setDefault(False)
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(on_reject or dialog.reject)
        row.addWidget(cancel_btn)
    if accept_text:
        accept_btn = QPushButton(str(accept_text))
        if primary:
            theme.set_role(accept_btn, "primary")
        accept_btn.setDefault(True)
        accept_btn.setAutoDefault(True)
        accept_btn.setEnabled(bool(accept_enabled))
        accept_btn.clicked.connect(on_accept or dialog.accept)
        row.addWidget(accept_btn)
    _add_row(layout, row)
    return accept_btn, cancel_btn


def close_footer(dialog, layout, *, text=CLOSE, on_close=None,
                 extra_buttons=()):
    """只有关闭动作的弹窗：左侧可选动作，右侧「关闭」（默认按钮/Esc）。"""
    row = QHBoxLayout()
    for button in extra_buttons or ():
        row.addWidget(button)
    row.addStretch(1)
    close_btn = QPushButton(str(text))
    close_btn.setDefault(True)
    close_btn.setAutoDefault(True)
    close_btn.clicked.connect(on_close or dialog.accept)
    row.addWidget(close_btn)
    _add_row(layout, row)
    return close_btn


def _add_row(layout, row: QHBoxLayout) -> None:
    if isinstance(layout, QFormLayout):
        layout.addRow(row)
    else:
        layout.addLayout(row)


def style_button_box(box: QDialogButtonBox, *, accept_text=OK,
                     cancel_text=CANCEL, close_text=CLOSE, primary=True):
    """统一已有的 QDialogButtonBox：中文文案 + primary + 默认/Esc 行为。

    必须显式写中文文案——没装 Qt 中文翻译时（离屏测试/精简环境）
    QDialogButtonBox 默认显示英文 Cancel/Close。
    需在 box 加入对话框布局**之后**调用：QDialogButtonBox 在重新
    parent/Polish 时会按平台默认重排按钮，提前重排会被覆盖。
    """
    ok = box.button(QDialogButtonBox.StandardButton.Ok)
    if ok is not None:
        ok.setText(str(accept_text))
        if primary:
            theme.set_role(ok, "primary")
        ok.setDefault(True)
        ok.setAutoDefault(True)
    cancel = box.button(QDialogButtonBox.StandardButton.Cancel)
    if cancel is not None:
        cancel.setText(str(cancel_text))
        cancel.setDefault(False)
        cancel.setAutoDefault(False)
    close = box.button(QDialogButtonBox.StandardButton.Close)
    if close is not None:
        close.setText(str(close_text))
        close.setDefault(True)
        close.setAutoDefault(True)
    # 平台默认布局把主按钮放左边（macOS 等），统一重排成
    # [拉伸][取消/关闭][主操作]（或只有关闭时 [拉伸][关闭]）。
    layout = box.layout()
    if isinstance(layout, QHBoxLayout) and layout.count():
        while layout.count():
            layout.takeAt(0)
        layout.addStretch(1)
        if cancel is not None:
            layout.addWidget(cancel)
        if close is not None:
            layout.addWidget(close)
        if ok is not None:
            layout.addWidget(ok)
    return box


# ── 文件框上次目录 ──────────────────────────────────────────

def last_dir(key: str, fallback=None) -> Path:
    """同类文件对话框的上次目录；没有记录时用 fallback/产物目录。"""
    base = None
    if fallback is not None:
        candidate = Path(str(fallback)).expanduser()
        if candidate.is_dir():
            base = candidate
        elif candidate.suffix:
            # 传进来的是文件路径：取它所在的文件夹
            if candidate.parent.is_dir():
                base = candidate.parent
        else:
            # 目录即使还没建也照原样作为起点（例如 outputs/reports）
            base = candidate
    if base is None:
        base = paths.default_outputs_dir()
    return ui_state.dialog_dir(key, base)


def remember_dir(key: str, path) -> None:
    """记住用户刚选的文件/目录所在文件夹（失败静默，不打断保存）。"""
    raw = str(path or "").strip()
    if not raw:
        return
    p = Path(raw).expanduser()
    try:
        folder = p if p.is_dir() else p.parent
        if folder.is_dir():
            ui_state.remember_dialog_dir(key, folder)
    except OSError:
        pass
