"""空工作区的欢迎卡（2026-11-28 视觉第五轮）。

只在绘图区**没有任何子窗口**时显示：静态卡片，不新增按钮或交互。
第一印象从「一块空的浅灰画布」变成「三步上手」。

实现上它是 MDI viewport 的子控件，不是 MDI 子窗口——否则会进
subWindowList、被平铺/弹出/关闭影响，也会被测试当成一张图。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget)

from xrd_toolkit import __version__
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.polish import add_soft_shadow


class WelcomeCard(QWidget):
    """空态欢迎卡：软件名、版本、三步和一句数据去向。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("welcomeCard")
        self._frosted = True
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(520)
        # 背景/圆角边框由 paintEvent 画（有照片时是毛玻璃，无照片时纯色）
        theme.style(
            self,
            "QWidget#welcomeCard {{ background: transparent; border: none; }}"
            "QLabel {{ background: transparent; border: none; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        title = QLabel("XRD Toolkit")
        theme.style(
            title, "color: {TEXT}; font-size: 18pt; font-weight: 600;")
        head.addWidget(title)
        head.addStretch(1)
        version = QLabel(f"v{__version__}")
        theme.style(
            version, "color: {MUTED}; font-size: 9pt; padding-top: 7px;")
        head.addWidget(version, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)

        subtitle = QLabel("粉末衍射数据处理与 Rietveld 分析")
        theme.style(subtitle, "color: {MUTED}; font-size: 10pt;")
        lay.addWidget(subtitle)

        lay.addSpacing(14)
        rule = QFrame()
        rule.setFixedHeight(1)
        theme.style(
            rule, "background: {BORDER_STRONG}; border: none;")
        lay.addWidget(rule)
        lay.addSpacing(14)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        steps = (
            ("打开数据", "文件栏 [打开…] 或拖入 1D 曲线 / 2D 图像"),
            ("选对几何", "默认方案「实验室 1D · Cu Kα」用 Cu 靶；"
                        "同步辐射在顶部「方案」切换"),
            ("开始分析", "普通 1D 直接 [物相] / [精修]；"
                        "2D 先 [校准] → [掩膜] → [1D]"),
        )
        for index, (step_title, step_hint) in enumerate(steps):
            badge = QLabel(str(index + 1))
            badge.setFixedSize(22, 22)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            theme.style(
                badge,
                "background: {ACCENT_SOFT}; color: {ACCENT_TEXT};"
                " border-radius: 11px; font-weight: 600;"
                " font-size: 9pt;")
            grid.addWidget(badge, index, 0,
                           Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setContentsMargins(0, 0, 0, 0)
            text.setSpacing(1)
            name = QLabel(step_title)
            theme.style(name, "color: {TEXT}; font-weight: 600;")
            text.addWidget(name)
            hint = QLabel(step_hint)
            hint.setWordWrap(True)
            theme.style(hint, "color: {MUTED}; font-size: 9pt;")
            text.addWidget(hint)
            grid.addLayout(text, index, 1)
        lay.addLayout(grid)

        lay.addSpacing(14)
        one_d = QLabel(
            "普通 1D（txt/uxd/asc/ras）：默认方案已选 Cu Kα；换靶材/同步"
            "辐射时在顶部「方案」或「几何」选 Cu/Co/Mo/Cr/Fe/Ni/Ag 对应条目"
            " → [物相] 直接筛相；没有标样时 [校准] 可用已知相 CIF 内标或"
            "手动 zero。")
        one_d.setWordWrap(True)
        theme.style(one_d, "color: {MUTED}; font-size: 8.8pt;")
        lay.addWidget(one_d)
        warn = QLabel(
            "*_lab_1d 是 1D 占位几何，不要用它积分 2D；2D 必须先拿标样图标定。")
        warn.setWordWrap(True)
        theme.style(warn, "color: {ACCENT_TEXT}; font-size: 8.5pt;")
        lay.addWidget(warn)

        lay.addSpacing(14)
        note = QLabel("所有数据只在本机处理 · 按 [帮助] 查看完整说明")
        theme.style(note, "color: {MUTED}; font-size: 8.5pt;")
        lay.addWidget(note)

        add_soft_shadow(self, blur=18, dy=3, alpha_light=38,
                        alpha_dark=72)
        self.adjustSize()


    def paintEvent(self, event):                      # noqa: N802
        painter = QPainter(self)
        try:
            painter.setRenderHint(
                QPainter.RenderHint.Antialiasing, True)
            tokens = theme.tokens()
            rect = QRectF(self.rect())
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                                10, 10)
            painted = False
            try:
                win = self.window()
                bd = getattr(win, "_photo_backdrop", None) \
                    if win is not None else None
                if bd is not None and getattr(bd, "active", False):
                    painted = bd.paint_frosted_widget(
                        painter, self, rect,
                        tint_hex=tokens["SURFACE"], tint_alpha=0.78,
                        radius=10.0)
            except RuntimeError:
                painted = False
            if not painted:
                painter.fillPath(path, QColor(tokens["SURFACE"]))
            painter.setPen(QPen(QColor(tokens["BORDER_STRONG"]), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        finally:
            painter.end()

    def _on_theme_changed(self):
        self.update()


def sync_welcome(window) -> None:
    """按 MDI 子窗口数量显示/定位欢迎卡。"""
    card = getattr(window, "welcome_card", None)
    mdi = getattr(window, "mdi", None)
    if card is None or mdi is None:
        return
    if mdi.subWindowList():
        card.hide()
        return
    card.adjustSize()
    area = mdi.viewport().rect()
    x = area.x() + max(0, (area.width() - card.width()) // 2)
    y = area.y() + max(0, (area.height() - card.height()) // 2)
    card.move(x, y)
    card.show()
    card.raise_()


class WelcomeCardFilter(QObject):
    """监听 viewport 的尺寸和子窗口增删，同步欢迎卡。"""

    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.ChildAdded,
                            QEvent.Type.ChildRemoved):
            # 子窗口增删事件先于 subWindowList 更新送达；等事件循环
            # 走完再查列表，否则会按旧状态显示/隐藏（2026-11-28 实测）。
            QTimer.singleShot(0, self._sync_later)
        elif event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            sync_welcome(self.window)
        return False

    def _sync_later(self):
        try:
            sync_welcome(self.window)
        except RuntimeError:
            pass          # 窗口在定时器排队期间被销毁
