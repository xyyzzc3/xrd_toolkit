"""界面精致化小件（2026-12-18 分界线阶段 2）：悬停小圆点把手 + 轻阴影。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect, QSplitter, QSplitterHandle)

from xrd_toolkit.gui import theme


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
