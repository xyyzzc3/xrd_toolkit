"""界面精致化小件（2026-12-18 分界线阶段 2）：悬停小圆点把手 + 轻阴影。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect, QSizePolicy, QSplitter, QSplitterHandle,
    QWidget)

from xrd_toolkit.gui import theme


class ToolbarSeparator(QWidget):
    """主工具栏分组竖线：一根上下渐隐的 1px 发丝线（毛玻璃上也画得出）。

    阶段 1 曾改成 8px 纯留白，用户反馈顶部几个分区分不清了；这里用
    「11px 留白 + 中间一根渐隐竖线」代替整条硬竖线，和底边发丝线同款。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("toolbarSeparator")
        self.setFixedWidth(11)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Preferred)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                         True)

    def sizeHint(self):                               # noqa: N802
        return QSize(11, 24)

    def paintEvent(self, event):                      # noqa: N802
        h = self.height()
        if h <= 2:
            return
        base = QColor(theme.tokens()["BORDER_STRONG"])
        y1 = 6.0
        y2 = max(y1 + 1.0, h - 6.0)
        x = self.width() / 2.0
        grad = QLinearGradient(x, y1, x, y2)
        clear = QColor(base)
        clear.setAlpha(0)
        side = QColor(base)
        side.setAlpha(150)
        mid = QColor(base)
        mid.setAlpha(225)
        grad.setColorAt(0.0, clear)
        grad.setColorAt(0.22, side)
        grad.setColorAt(0.5, mid)
        grad.setColorAt(0.78, side)
        grad.setColorAt(1.0, clear)
        painter = QPainter(self)
        try:
            painter.setRenderHint(
                QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(grad, 1.0))
            painter.drawLine(QPointF(x, y1), QPointF(x, y2))
        finally:
            painter.end()

    def _on_theme_changed(self):
        self.update()


class GlassSplitterHandle(QSplitterHandle):
    """QSplitter 把手：平时不抢眼，鼠标悬停时显示三颗小圆点。"""

    def enterEvent(self, event):                      # noqa: N802
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):                      # noqa: N802
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):                      # noqa: N802
        super().paintEvent(event)
        if not self.underMouse():
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(
                QPainter.RenderHint.Antialiasing, True)
            color = QColor(theme.tokens()["ACCENT_TEXT"])
            color.setAlpha(210)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            cx = self.width() / 2.0
            cy = self.height() / 2.0
            if self.orientation() == Qt.Orientation.Horizontal:
                for dy in (-6.0, 0.0, 6.0):
                    painter.drawEllipse(QPointF(cx, cy + dy), 1.4, 1.4)
            else:
                for dx in (-6.0, 0.0, 6.0):
                    painter.drawEllipse(QPointF(cx + dx, cy), 1.4, 1.4)
        finally:
            painter.end()


class GlassSplitter(QSplitter):
    """用自定义把手（悬停三圆点）的 QSplitter。"""

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setHandleWidth(max(4, self.handleWidth()))

    def createHandle(self):                           # noqa: N802
        return GlassSplitterHandle(self.orientation(), self)


def add_soft_shadow(widget, *, blur: int = 14, dy: int = 2,
                    alpha_light: int = 40, alpha_dark: int = 85):
    """给卡片加很淡的柔和阴影；颜色随日/夜切换自动更新。"""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(float(blur))
    effect.setOffset(0.0, float(dy))

    def _apply():
        dark = theme.effective_mode() == "dark"
        effect.setColor(QColor(0, 0, 0,
                               alpha_dark if dark else alpha_light))

    widget.setGraphicsEffect(effect)
    previous = getattr(widget, "_on_theme_changed", None)

    def _hook():
        _apply()
        if callable(previous):
            try:
                previous()
            except Exception:                          # noqa: BLE001
                pass

    widget._on_theme_changed = _hook
    _apply()
    return effect
