"""中央堆叠页容器：把中央工作台从 MDI 子窗口改成 QStackedWidget 页面。

方案 C（2026-12-30）先把画图工作台迁到堆叠页，随后掩膜 / 精修 / 物相 /
序列批处理也复用同一容器：进入只切页，底层 MDI 图子窗口的尺寸、最大化
状态和画布完全不动，退出不需要恢复几何/强制重画，也就不会卡顿或把图
拉变形。

2026-12-31 风格统一：画图工作台也改用这里的 WorkbenchPage（不再复制
一份外壳），标题栏/关闭按钮/纸面卡片材质只有一份实现。
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget)

from xrd_toolkit.gui import theme
from xrd_toolkit.gui.polish import ChromeButton, install_card_rim



class WorkbenchPage(QWidget):
    """带轻标题栏与关闭按钮的中央工作台页面（所有工作台共用）。"""

    def __init__(self, window, title: str, *, on_close=None,
                 panel_key: str = "", object_name: str = "",
                 close_tooltip: str = "退出工作台"):
        super().__init__()
        self._window = window
        self._title = str(title or "")
        self._on_close = on_close
        self.panel_key = str(panel_key or "")
        if object_name:
            self.setObjectName(str(object_name))
        root = QVBoxLayout(self)
        # 与中央分析页/日志坞同一档外间距：主窗口在中央列四周统一留 6px，
        # 页面内部不再重复加外边距。
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        holder = QWidget()
        holder.setObjectName("workbenchCardHolder")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        card = QFrame()
        card.setObjectName("workbenchWorkspaceCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 工作台 = 壁纸上的纸面卡片：不透明内容底（不是会把壁纸切开的
        # 透明洞），标题栏用同一档 SURFACE_ALT。
        theme.style(
            card,
            lambda t: (
                "QFrame#workbenchWorkspaceCard {"
                f" background: {t['SURFACE']};"
                f" border: 1px solid {t['BORDER']};"
                " border-radius: 8px; }"))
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
                " border-top-left-radius: 7px;"
                " border-top-right-radius: 7px;"
                " }"))
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(8, 0, 6, 0)
        hb.setSpacing(2)
        left_pad = QWidget(bar)
        left_pad.setFixedWidth(18)
        self._title_label = QLabel(self._title, bar)
        self._title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.style(
            self._title_label,
            lambda t: f"color: {t['TEXT']}; font-size: 12px;"
                      " font-weight: 600;")
        close_btn = ChromeButton("close", size=18, tooltip=close_tooltip,
                                 parent=bar)
        close_btn.setObjectName("workbenchPageCloseBtn")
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
