"""界面精致化小件（2026-12-18 分界线阶段 2）：悬停小圆点把手 + 轻阴影。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter,
                           QPainterPath, QPen, QRegion)
from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect, QSizePolicy, QSplitter, QSplitterHandle,
    QWidget)

from xrd_toolkit.gui import theme


def _corner_path(rect: QRectF, tl: float, tr: float, br: float,
                 bl: float) -> QPainterPath:
    """按四角半径构造圆角矩形路径（支持单角圆、其余直角）。"""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    p = QPainterPath()
    p.moveTo(x + tl, y)
    p.lineTo(x + w - tr, y)
    if tr > 0:
        p.arcTo(QRectF(x + w - 2 * tr, y, 2 * tr, 2 * tr), 90.0, -90.0)
    p.lineTo(x + w, y + h - br)
    if br > 0:
        p.arcTo(QRectF(x + w - 2 * br, y + h - 2 * br,
                       2 * br, 2 * br), 0.0, -90.0)
    p.lineTo(x + bl, y + h)
    if bl > 0:
        p.arcTo(QRectF(x, y + h - 2 * bl, 2 * bl, 2 * bl),
                270.0, -90.0)
    p.lineTo(x, y + tl)
    if tl > 0:
        p.arcTo(QRectF(x, y, 2 * tl, 2 * tl), 180.0, -90.0)
    p.closeSubpath()
    return p


def _rounded_region(rect, radius: float) -> QRegion:
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    return QRegion(path.toFillPolygon().toPolygon())


def _mix(c1: QColor, c2: QColor, frac: float) -> QColor:
    f = max(0.0, min(1.0, float(frac)))
    return QColor(int(round(c1.red() * (1 - f) + c2.red() * f)),
                  int(round(c1.green() * (1 - f) + c2.green() * f)),
                  int(round(c1.blue() * (1 - f) + c2.blue() * f)))


def rim_colors(tokens=None, *, emphasis: bool = False):
    """双层玻璃边颜色：暗外线 + 亮内线（按日/夜调浓度）。

    emphasis=True 是侧栏 dock 专用：外线往正文色方向混一点、提高不透明度，
    内高光更亮，让文件/参数/日志三栏的轮廓在浅色/夜间/照片下都一眼可见。
    """
    t = tokens or theme.tokens()
    dark = theme.effective_mode() == "dark"
    base = QColor(t["BORDER_STRONG"])
    hi = QColor(255, 255, 255)
    if emphasis:
        outer = _mix(base, QColor(t["TEXT"]), 0.22 if dark else 0.20)
        outer.setAlpha(248 if dark else 242)
        hi.setAlpha(50 if dark else 230)
    else:
        outer = base
        outer.setAlpha(235 if dark else 220)
        hi.setAlpha(36 if dark else 190)
    return outer, hi, t


def paint_card_rim(painter: QPainter, rect: QRectF, *,
                   radii=(8.0, 8.0, 8.0, 8.0),
                   sides=("top", "right", "bottom", "left"),
                   active: bool = False,
                   emphasis: bool = False) -> None:
    """画卡片轮廓：1px 外线 + 内缩 1px 的渐隐高光线（可加焦点强调色）。"""
    outer, hi, t = rim_colors(emphasis=emphasis)
    if active:
        outer = QColor(t["ACCENT"])
        outer.setAlpha(235)
    tl, tr, br, bl = radii
    inner_rect = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
    full = len(sides) == 4
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if full:
        painter.setPen(QPen(outer, 1.0))
        painter.drawPath(_corner_path(inner_rect, tl, tr, br, bl))
        in_rect = inner_rect.adjusted(1.0, 1.0, -1.0, -1.0)
        in_tl = max(0.0, tl - 1.0)
        in_tr = max(0.0, tr - 1.0)
        in_br = max(0.0, br - 1.0)
        in_bl = max(0.0, bl - 1.0)
        grad = QLinearGradient(inner_rect.topLeft(),
                               inner_rect.bottomRight())
        strong = QColor(hi)
        weak = QColor(hi)
        weak.setAlpha(max(0, int(strong.alpha() * 0.22)))
        mid = QColor(hi)
        mid.setAlpha(max(0, int(strong.alpha() * 0.6)))
        grad.setColorAt(0.0, strong)
        grad.setColorAt(0.45, mid)
        grad.setColorAt(1.0, weak)
        painter.setPen(QPen(QBrush(grad), 1.0))
        painter.drawPath(_corner_path(in_rect, in_tl, in_tr, in_br, in_bl))
    else:
        # 只画指定边（日志坞上下边用；四角必须是直角）
        x1, y1 = inner_rect.left(), inner_rect.top()
        x2, y2 = inner_rect.right(), inner_rect.bottom()
        ix1, iy1 = inner_rect.left() + 1.0, inner_rect.top() + 1.0
        ix2, iy2 = inner_rect.right() - 1.0, inner_rect.bottom() - 1.0
        segs = []
        if "top" in sides:
            segs.append(((x1, y1), (x2, y1), (ix1, iy1), (ix2, iy1)))
        if "bottom" in sides:
            segs.append(((x1, y2), (x2, y2), (ix1, iy2), (ix2, iy2)))
        if "left" in sides:
            segs.append(((x1, y1), (x1, y2), (ix1, iy1), (ix1, iy2)))
        if "right" in sides:
            segs.append(((x2, y1), (x2, y2), (ix2, iy1), (ix2, iy2)))
        strong = QColor(hi)
        weak = QColor(hi)
        weak.setAlpha(max(0, int(strong.alpha() * 0.25)))
        for (ox1, oy1), (ox2, oy2), (hx1, hy1), (hx2, hy2) in segs:
            painter.setPen(QPen(outer, 1.0))
            painter.drawLine(QPointF(ox1, oy1), QPointF(ox2, oy2))
            grad = QLinearGradient(QPointF(hx1, hy1), QPointF(hx2, hy2))
            grad.setColorAt(0.0, strong)
            grad.setColorAt(1.0, weak)
            painter.setPen(QPen(QBrush(grad), 1.0))
            painter.drawLine(QPointF(hx1, hy1), QPointF(hx2, hy2))
    painter.restore()


class CardRimOverlay(QWidget):
    """透明覆盖层：跟着卡片尺寸走，在卡片最上面画双层玻璃边。"""

    def __init__(self, parent, *, radii=(8.0, 8.0, 8.0, 8.0),
                 sides=("top", "right", "bottom", "left"),
                 mask_radius: float | None = None,
                 emphasis: bool = False):
        super().__init__(parent)
        self._radii = tuple(float(r) for r in radii)
        self._sides = tuple(sides)
        self._active = False
        self._mask_radius = mask_radius
        self._emphasis = bool(emphasis)
        self.setObjectName("cardRimOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                         True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        parent.installEventFilter(self)
        self._sync()

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self.update()

    def _sync(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        try:
            self.setGeometry(parent.rect())
            if self._mask_radius is not None:
                parent.setMask(_rounded_region(parent.rect(),
                                               self._mask_radius))
            self.raise_()
        except RuntimeError:
            pass

    def eventFilter(self, obj, event):                # noqa: N802
        try:
            if obj is self.parentWidget() and event.type() in (
                    QEvent.Type.Resize, QEvent.Type.Show,
                    QEvent.Type.LayoutRequest, QEvent.Type.ChildAdded):
                self._sync()
        except RuntimeError:
            pass
        return False

    def paintEvent(self, event):                      # noqa: N802
        painter = QPainter(self)
        try:
            paint_card_rim(painter, QRectF(self.rect()),
                           radii=self._radii, sides=self._sides,
                           active=self._active,
                           emphasis=self._emphasis)
        finally:
            painter.end()

    def _on_theme_changed(self):
        self.update()


def install_card_rim(widget, *, radius: float = 8.0, radii=None,
                     sides=("top", "right", "bottom", "left"),
                     mask: bool = False,
                     emphasis: bool = False) -> CardRimOverlay:
    """给卡片挂上双层玻璃边覆盖层（可选圆角遮罩裁掉方角）。"""
    if radii is None:
        radii = (radius, radius, radius, radius)
    overlay = CardRimOverlay(
        widget, radii=radii, sides=sides,
        mask_radius=radius if mask else None, emphasis=emphasis)
    widget._card_rim = overlay
    return overlay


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
