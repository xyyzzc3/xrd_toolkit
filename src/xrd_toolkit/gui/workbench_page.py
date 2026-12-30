"""中央堆叠页容器：把中央工作台从 MDI 子窗口改成 QStackedWidget 页面。

方案 C（2026-12-30）先把画图工作台迁到堆叠页，随后掩膜 / 精修 / 物相 /
序列批处理也复用同一容器：进入只切页，底层 MDI 图子窗口的尺寸、最大化
状态和画布完全不动，退出不需要恢复几何/强制重画，也就不会卡顿或把图
拉变形。
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from xrd_toolkit.gui import theme


class WorkbenchPage(QWidget):
    """带轻标题栏与关闭按钮的中央工作台页面（与画图工作台 DrawPage 同款）。"""

    def __init__(self, window, title: str, *, on_close=None,
                 panel_key: str = "", object_name: str = ""):
        super().__init__()
        self._window = window
        self._title = str(title or "")
        self._on_close = on_close
        self.panel_key = str(panel_key or "")
        self._editor = None
        if object_name:
            self.setObjectName(str(object_name))
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 4)
        root.setSpacing(4)
        holder = QWidget()
        holder.setObjectName("workbenchCardHolder")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(6, 0, 6, 0)
        hl.setSpacing(0)
        card = QFrame()
        card.setObjectName("workbenchWorkspaceCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        theme.style(
            card,
            "QFrame#workbenchWorkspaceCard { background: transparent;"
            " border: none; }")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(1, 1, 1, 1)
        cl.setSpacing(0)
        bar = QWidget(card)
        bar.setObjectName("workbenchPageTitleBar")
        bar.setFixedHeight(30)
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        theme.style(
            bar,
            lambda t: (
                "QWidget#workbenchPageTitleBar {"
                f" background: {t['SURFACE_ALT']};"
                f" border-bottom: 1px solid {t['BORDER']};"
                " }"))
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(8, 0, 6, 0)
        hb.setSpacing(2)
        left_pad = QWidget(bar)
        left_pad.setFixedWidth(22)
        self._title_label = QLabel(self._title, bar)
        self._title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.style(
            self._title_label,
            lambda t: f"color: {t['TEXT']}; font-size: 13px;"
                      " font-weight: 600;")
        close_btn = QPushButton("×", bar)
        close_btn.setObjectName("workbenchPageCloseBtn")
        close_btn.setFixedSize(22, 22)
        close_btn.setFlat(True)
        close_btn.setToolTip("退出工作台")
        theme.style(
            close_btn,
            lambda t: (
                "QPushButton#workbenchPageCloseBtn { border: none;"
                " border-radius: 4px;"
                f" color: {t['SECTION_TEXT']}; font-size: 15px;"
                " padding: 0; }"
                "QPushButton#workbenchPageCloseBtn:hover {"
                f" background: {theme.css_rgba(t['ACCENT'], 0.13)};"
                f" color: {t['TEXT']}; }}"))
        close_btn.clicked.connect(self._close_clicked)
        hb.addWidget(left_pad)
        hb.addStretch(1)
        hb.addWidget(self._title_label)
        hb.addStretch(1)
        hb.addWidget(close_btn)
        cl.addWidget(bar)
        hl.addWidget(card)
        root.addWidget(holder, 1)
        self._card = card
        self._card_layout = cl
        self._close_btn = close_btn
        try:
            from xrd_toolkit.gui.polish import install_card_rim
            install_card_rim(card, radius=8.0, emphasis=False)
        except Exception:                          # noqa: BLE001
            pass

    # 与旧 QMdiSubWindow 外壳保持的最小兼容接口
    def setWidget(self, widget):                   # noqa: N802
        self._editor = widget
        self._card_layout.addWidget(widget, 1)

    def widget(self):
        return self._editor

    def windowTitle(self):                         # noqa: N802
        return self._title

    def setWindowTitle(self, title):               # noqa: N802
        self._title = str(title or "")
        try:
            self._title_label.setText(self._title)
        except RuntimeError:
            pass

    def isMaximized(self):                         # noqa: N802
        """堆叠页本来就铺满中央工作区，保留旧接口供测试/调用兼容。"""
        return True

    def minimumSizeHint(self):                     # noqa: N802
        # 页面内容的最小宽度不能把主窗口撑大（与画图页同一原则）。
        return QSize(0, 0)

    def _close_clicked(self):
        window = self._window
        if getattr(window, "_closing", False):
            return
        cb = self._on_close
        if callable(cb):
            try:
                cb()
                return
            except Exception:                      # noqa: BLE001
                pass
        self.hide()

    def closeEvent(self, event):                   # noqa: N802
        self._close_clicked()
        event.ignore()
