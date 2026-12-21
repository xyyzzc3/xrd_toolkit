"""空工作区的欢迎页（2026-12-18 方向 A：极简可操作空态）。

只在绘图区**没有任何子窗口**时显示；不是 MDI 子窗口而是 viewport 的
子控件。纯色主题直接居中排版，照片/渐变主题只在文字背后垫一小块很淡
的毛玻璃，不再用大卡片挡住画布。右上角 × 可关闭（空工作区留
[显示欢迎页] 入口），关闭状态可跨重启记住。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
    QWidget)

from xrd_toolkit import __version__
from xrd_toolkit.gui import theme


class WelcomeCard(QWidget):
    """极简欢迎页：标题 + [打开数据…] + 三条一行式步骤 + 手册入口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("welcomeCard")
        self._frosted = True
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(540)
        theme.style(
            self,
            "QWidget#welcomeCard {{ background: transparent; border: none; }}"
            "QLabel {{ background: transparent; border: none; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 18, 26, 18)
        lay.setSpacing(0)

        # 顶行：版本 + 右上角 ×
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        top.addStretch(1)
        version = QLabel(f"v{__version__}")
        theme.style(version, "color: {MUTED}; font-size: 9pt;")
        top.addWidget(version, 0, Qt.AlignmentFlag.AlignVCenter)
        close_btn = QPushButton("×")
        close_btn.setObjectName("welcomeCloseBtn")
        close_btn.setFixedSize(22, 22)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip(
            "关闭欢迎页（可在 帮助 → 显示欢迎页 或空工作区的"
            " [显示欢迎页] 重新打开）")
        theme.style(
            close_btn,
            lambda t: (
                "QPushButton#welcomeCloseBtn {"
                f" color: {t['MUTED']}; background: transparent;"
                " border: none; border-radius: 11px;"
                " font-size: 13pt; padding: 0px; }"
                "QPushButton#welcomeCloseBtn:hover {"
                f" background: {theme.css_rgba(t['ACCENT'], 0.16)};"
                f" color: {t['TEXT']}; }}"))
        top.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.close_button = close_btn
        lay.addLayout(top)

        title = QLabel("XRD Toolkit")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        theme.style(
            title, "color: {TEXT}; font-size: 22pt; font-weight: 600;")
        lay.addWidget(title)

        subtitle = QLabel("粉末衍射数据处理与 Rietveld 分析")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        theme.style(subtitle, "color: {MUTED}; font-size: 10.5pt;")
        lay.addWidget(subtitle)

        lay.addSpacing(14)
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.addStretch(1)
        open_btn = QPushButton("打开数据…")
        open_btn.setObjectName("welcomeOpenBtn")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setToolTip("选择要分析的 1D 曲线 / 2D 衍射图像（可多选）")
        theme.style(
            open_btn,
            lambda t: (
                "QPushButton#welcomeOpenBtn {"
                f" background: {t['PRIMARY_BG']}; color: #ffffff;"
                f" border: 1px solid {t['PRIMARY_BG']};"
                " border-radius: 8px; padding: 8px 22px;"
                " font-weight: 600; font-size: 10pt; }"
                "QPushButton#welcomeOpenBtn:hover {"
                f" background: {t['PRIMARY_HOVER']};"
                f" border-color: {t['PRIMARY_HOVER']}; }}"
                "QPushButton#welcomeOpenBtn:pressed {"
                f" background: {t['PRIMARY_PRESS']}; }}"))
        btn_row.addWidget(open_btn)
        btn_row.addStretch(1)
        self.open_button = open_btn
        lay.addLayout(btn_row)
        lay.addSpacing(5)

        drag_hint = QLabel("或把 1D 曲线 / 2D 图像直接拖进窗口")
        drag_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        theme.style(drag_hint, "color: {MUTED}; font-size: 9pt;")
        lay.addWidget(drag_hint)

        lay.addSpacing(16)
        steps_wrap = QWidget()
        steps_wrap.setObjectName("welcomeSteps")
        grid = QGridLayout(steps_wrap)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        steps = (
            "拖入数据：1D 曲线 / 2D 图像，或点上方 [打开数据…]",
            "选几何：顶部「方案」选 Cu Kα 或同步辐射",
            "开始分析：1D 点 [物相]/[精修]；2D 先"
            " [校准]→[掩膜]→[1D]",
        )
        for index, text_line in enumerate(steps):
            badge = QLabel(str(index + 1))
            badge.setFixedSize(18, 18)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            theme.style(
                badge,
                "background: {ACCENT_SOFT}; color: {ACCENT_TEXT};"
                " border-radius: 9px; font-weight: 600;"
                " font-size: 8.5pt;")
            grid.addWidget(badge, index, 0,
                           Qt.AlignmentFlag.AlignVCenter)
            line = QLabel(text_line)
            theme.style(line, "color: {TEXT}; font-size: 9pt;")
            grid.addWidget(line, index, 1,
                           Qt.AlignmentFlag.AlignVCenter)
        steps_row = QHBoxLayout()
        steps_row.setContentsMargins(0, 0, 0, 0)
        steps_row.addStretch(1)
        steps_row.addWidget(steps_wrap)
        steps_row.addStretch(1)
        lay.addLayout(steps_row)

        lay.addSpacing(16)
        guide_row = QHBoxLayout()
        guide_row.setContentsMargins(0, 0, 0, 0)
        guide_row.setSpacing(8)
        guide_row.addStretch(1)
        guide_btn = QPushButton("打开使用说明")
        guide_btn.setObjectName("welcomeGuideBtn")
        guide_btn.setMinimumHeight(32)
        guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        guide_btn.setToolTip(
            "打开随包《使用说明》（也可按 F1，或点顶部 [帮助] → 使用说明）")
        theme.style(
            guide_btn,
            lambda t: (
                "QPushButton#welcomeGuideBtn {"
                f" background: {t['ACCENT_SOFT']};"
                f" color: {t['ACCENT_TEXT']};"
                f" border: 1px solid {t['ACCENT']};"
                " border-radius: 8px; padding: 6px 18px;"
                " font-weight: 600; font-size: 9.5pt; }"
                "QPushButton#welcomeGuideBtn:hover {"
                f" background: {theme.css_rgba(t['ACCENT'], 0.26)};"
                f" border-color: {t['ACCENT_HOVER']};"
                f" color: {t['TEXT']}; }}"
                "QPushButton#welcomeGuideBtn:pressed {"
                f" background: {theme.css_rgba(t['ACCENT'], 0.36)}; }}"))
        guide_row.addWidget(guide_btn)
        f1_hint = QLabel("或按 F1")
        theme.style(f1_hint, "color: {MUTED}; font-size: 8.5pt;")
        guide_row.addWidget(f1_hint)
        guide_row.addStretch(1)
        self.guide_button = guide_btn
        lay.addLayout(guide_row)
        lay.addSpacing(6)

        guide_hint = QLabel(
            "完整图文步骤、快捷键与常见问题见《使用说明》；"
            "也可从顶部 [帮助] → 使用说明打开。")
        guide_hint.setWordWrap(True)
        guide_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        theme.hint(guide_hint)
        lay.addWidget(guide_hint)

        lay.addSpacing(10)
        note = QLabel("所有数据只在本机处理")
        note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        theme.style(note, "color: {MUTED}; font-size: 8.5pt;")
        lay.addWidget(note)

        self.adjustSize()

    def paintEvent(self, event):                      # noqa: N802
        """纯色主题透明；照片/渐变主题只在内容背后垫一块很淡的毛玻璃。"""
        win = self.window()
        bd = getattr(win, "_photo_backdrop", None)             if win is not None else None
        if bd is None or not getattr(bd, "active", False):
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(
                QPainter.RenderHint.Antialiasing, True)
            tokens = theme.tokens()
            rect = QRectF(self.rect())
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                                16, 16)
            if bd.paint_frosted_widget(
                    painter, self, rect,
                    tint_hex=tokens["SURFACE"], tint_alpha=0.58,
                    radius=16.0):
                rim = QColor(tokens["BORDER_STRONG"])
                rim.setAlpha(76)
                painter.setPen(QPen(rim, 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
        except RuntimeError:
            pass
        finally:
            painter.end()

    def _on_theme_changed(self):
        self.update()


class WelcomeReopenButton(QPushButton):
    """欢迎页关掉后空工作区中央的小入口：[显示欢迎页]。"""

    def __init__(self, parent=None):
        super().__init__("显示欢迎页", parent)
        self.setObjectName("welcomeReopenBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("重新显示欢迎页（也可在 [帮助] 菜单里打开）")
        theme.style(
            self,
            lambda t: (
                "QPushButton#welcomeReopenBtn {"
                f" background: {theme.css_rgba(t['SURFACE'], 0.90)};"
                f" color: {t['ACCENT_TEXT']};"
                " border: 1px solid"
                f" {theme.css_rgba(t['BORDER_STRONG'], 0.65)};"
                " border-radius: 12px; padding: 5px 14px;"
                " font-size: 9.5pt; }"
                "QPushButton#welcomeReopenBtn:hover {"
                f" background: {theme.css_rgba(t['ACCENT_SOFT'], 0.96)};"
                f" border-color: {t['ACCENT']}; }}"))


def _persist_welcome_state(window) -> None:
    """真实主入口会话里即时记住欢迎页开关（测试/脚本不碰磁盘）。"""
    if not getattr(window, "_session_enabled", False):
        return
    try:
        from xrd_toolkit.gui import ui_state
        ui_state.update_section("window", {
            "welcome_hidden": bool(
                getattr(window, "_welcome_dismissed", False))})
    except Exception:                                  # noqa: BLE001
        pass


def dismiss_welcome(window) -> None:
    """点欢迎卡右上角 ×：隐藏欢迎页，空工作区留 [显示欢迎页] 入口。"""
    window._welcome_dismissed = True
    _persist_welcome_state(window)
    sync_welcome(window)


def visible_subwindows(mdi) -> list:
    """MDI 里真正显示着的子窗口（忽略只为保留状态而 hide 的工作台容器）。

    物相 / 精修 / 掩膜 / 序列批处理的工作台子窗口退出时只 hide，仍留在
    `subWindowList()` 里；欢迎页判断"空工作区"必须只看没被隐藏的
    （2026-12-21 用户：退出掩膜后欢迎页不显示）。
    """
    if mdi is None:
        return []
    return [sub for sub in mdi.subWindowList() if not sub.isHidden()]


def show_welcome(window) -> None:
    """重新显示欢迎页（帮助菜单 / 空工作区入口）。"""
    window._welcome_dismissed = False
    _persist_welcome_state(window)
    sync_welcome(window)


def sync_welcome(window) -> None:
    """按 MDI 子窗口数量 + 是否手动关闭来显示/定位欢迎卡或重开入口。"""
    card = getattr(window, "welcome_card", None)
    reopen = getattr(window, "welcome_reopen_btn", None)
    mdi = getattr(window, "mdi", None)
    if card is None or mdi is None:
        return
    has_windows = bool(visible_subwindows(mdi))
    dismissed = bool(getattr(window, "_welcome_dismissed", False))
    if has_windows or dismissed:
        card.hide()
    else:
        card.adjustSize()
        area = mdi.viewport().rect()
        x = area.x() + max(0, (area.width() - card.width()) // 2)
        y = area.y() + max(0, (area.height() - card.height()) // 2)
        card.move(x, y)
        card.show()
        card.raise_()
    if reopen is not None:
        if not has_windows and dismissed:
            reopen.adjustSize()
            area = mdi.viewport().rect()
            x = area.x() + max(0, (area.width() - reopen.width()) // 2)
            y = area.y() + max(0, (area.height() - reopen.height()) // 2)
            reopen.move(x, y)
            reopen.show()
            reopen.raise_()
        else:
            reopen.hide()


class WelcomeCardFilter(QObject):
    """监听 viewport 的尺寸、子窗口增删与显隐，同步欢迎卡。"""

    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype in (QEvent.Type.ChildAdded, QEvent.Type.ChildRemoved):
            # 子窗口增删事件先于 subWindowList 更新送达；等事件循环
            # 走完再查列表，否则会按旧状态显示/隐藏（2026-11-28 实测）。
            # 新子窗口也挂上过滤器：工作台退出只 hide 不 remove，
            # 必须靠它的 Hide 事件把欢迎卡叫回来（2026-12-21）。
            child = getattr(event, "child", lambda: None)()
            if child is not None:
                try:
                    child.installEventFilter(self)
                except (AttributeError, RuntimeError):
                    pass
            QTimer.singleShot(0, self._sync_later)
        elif etype in (QEvent.Type.Hide, QEvent.Type.Show):
            # 子窗口隐藏/显示（非增删）也要重新判断；延迟到事件结束。
            mdi = getattr(self.window, "mdi", None)
            if mdi is not None and obj in mdi.subWindowList():
                QTimer.singleShot(0, self._sync_later)
            elif etype == QEvent.Type.Show:
                sync_welcome(self.window)
        elif etype == QEvent.Type.Resize:
            sync_welcome(self.window)
        return False

    def _sync_later(self):
        try:
            sync_welcome(self.window)
        except RuntimeError:
            pass          # 窗口在定时器排队期间被销毁
