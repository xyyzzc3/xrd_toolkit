"""界面精致化小件（2026-12-18 分界线阶段 2）：悬停小圆点把手 + 轻阴影。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient,
                           QPainter, QPainterPath, QPen, QRegion)
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QApplication, QGraphicsDropShadowEffect,
    QHBoxLayout, QLabel, QMdiSubWindow, QProxyStyle, QSizePolicy, QSplitter,
    QSplitterHandle, QStyle, QStyleFactory, QWidget)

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
    else:
        outer = base
        outer.setAlpha(235 if dark else 220)
    # 2026-12-31 用户："各个区角落有白边"——去掉内圈近白高光线，只保留
    # 1px 外轮廓分界线，角落不再出现一圈亮白边。
    hi.setAlpha(0)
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


# ── 2026-12-19：标题栏/图标按钮统一轻风格 ──────────────────────────
def paint_chrome_icon(painter: QPainter, rect, kind: str, color: QColor,
                      size: float | None = None) -> None:
    """在 rect 中心画窗口/标题栏小图标：min/max/restore/close/float。"""
    r = QRectF(rect)
    s = float(size if size is not None else min(r.width(), r.height()) * 0.58)
    if s <= 1.0:
        return
    cx, cy = r.center().x(), r.center().y()
    h = s / 2.0
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 1.55)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "min":
        painter.drawLine(QPointF(cx - h, cy + h * 0.15),
                         QPointF(cx + h, cy + h * 0.15))
    elif kind == "max":
        painter.drawRoundedRect(QRectF(cx - h * 0.92, cy - h * 0.92,
                                       h * 1.84, h * 1.84), 1.2, 1.2)
    elif kind == "restore":
        painter.drawRoundedRect(QRectF(cx - h * 0.55, cy - h * 0.95,
                                       h * 1.5, h * 1.5), 1.1, 1.1)
        path = QPainterPath()
        path.moveTo(cx - h * 0.95, cy - h * 0.35)
        path.lineTo(cx - h * 0.95, cy + h * 0.95)
        path.lineTo(cx + h * 0.35, cy + h * 0.95)
        painter.drawPath(path)
    elif kind == "close":
        painter.drawLine(QPointF(cx - h * 0.8, cy - h * 0.8),
                         QPointF(cx + h * 0.8, cy + h * 0.8))
        painter.drawLine(QPointF(cx + h * 0.8, cy - h * 0.8),
                         QPointF(cx - h * 0.8, cy + h * 0.8))
    elif kind == "float":
        painter.drawRoundedRect(QRectF(cx - h * 0.95, cy - h * 0.15,
                                       h * 1.1, h * 1.1), 1.1, 1.1)
        painter.drawLine(QPointF(cx - h * 0.15, cy + h * 0.15),
                         QPointF(cx + h * 0.95, cy - h * 0.95))
        painter.drawLine(QPointF(cx + h * 0.35, cy - h * 0.95),
                         QPointF(cx + h * 0.95, cy - h * 0.95))
        painter.drawLine(QPointF(cx + h * 0.95, cy - h * 0.95),
                         QPointF(cx + h * 0.95, cy - h * 0.35))
    painter.restore()


class ChromeButton(QAbstractButton):
    """标题栏上的小图标按钮：无边框圆角，悬停淡强调/淡危险反馈。"""

    def __init__(self, kind: str, *, size: int = 18, tooltip: str = "",
                 parent=None):
        super().__init__(parent)
        self._kind = kind
        self._size = int(size)
        self.setFixedSize(self._size, self._size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tooltip:
            self.setToolTip(tooltip)

    def enterEvent(self, event):                      # noqa: N802
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):                      # noqa: N802
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):                      # noqa: N802
        t = theme.tokens()
        hovered = self.underMouse() or self.isDown()
        if hovered:
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5,
                                                             -0.5, -0.5),
                                5.0, 5.0)
            if self._kind == "close":
                bg = QColor(t["DANGER_SOFT"])
                icon = QColor(t["DANGER_TEXT"])
            else:
                bg = QColor(t["ACCENT"])
                bg.setAlpha(56 if self.isDown() else 35)
                icon = QColor(t["ACCENT_TEXT"])
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.fillPath(path, bg)
            finally:
                painter.end()
        else:
            icon = QColor(t["MUTED"])
        painter = QPainter(self)
        try:
            paint_chrome_icon(painter, self.rect(), self._kind, icon)
        finally:
            painter.end()

    def _on_theme_changed(self):
        self.update()


class DockTitleBar(QWidget):
    """QDockWidget 的自定义标题栏：主题玻璃底 + 统一浮动/关闭图标钮。"""

    def __init__(self, dock, title: str, *, radii=(0.0, 8.0, 0.0, 0.0)):
        super().__init__(dock)
        self._dock = dock
        self._radii = tuple(float(r) for r in radii)
        self.setObjectName("dockTitleBar")
        self.setFixedHeight(24)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 4, 2)
        lay.setSpacing(2)
        self._label = QLabel(title, self)
        self._label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        theme.style(
            self._label,
            "color: {SECTION_TEXT}; font-weight: 600; font-size: 12px;"
            " background: transparent; border: none;")
        lay.addWidget(self._label, 1)
        self.float_btn = ChromeButton(
            "float", size=18, tooltip="浮动 / 重新停靠", parent=self)
        self.close_btn = ChromeButton(
            "close", size=18, tooltip="关闭面板（可从顶部开关重新打开）",
            parent=self)
        lay.addWidget(self.float_btn, 0)
        lay.addWidget(self.close_btn, 0)
        self.float_btn.clicked.connect(self._toggle_float)
        self.close_btn.clicked.connect(dock.close)
        dock.windowTitleChanged.connect(self._set_title)
        try:
            dock.topLevelChanged.connect(lambda _fl: self.update())
        except Exception:                              # noqa: BLE001
            pass

    def _set_title(self, title: str) -> None:
        self._label.setText(title)

    def _toggle_float(self) -> None:
        self._dock.setFloating(not self._dock.isFloating())

    def paintEvent(self, event):                      # noqa: N802
        tokens = theme.tokens()
        rect = QRectF(self.rect())
        tl, tr, br, bl = self._radii
        path = _corner_path(rect, tl, tr, br, bl)
        win = self.window()
        bd = getattr(win, "_photo_backdrop", None)             if win is not None else None
        painted = False
        if bd is not None and getattr(bd, "active", False):
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setClipPath(path)
                painted = bd.paint_frosted_widget(
                    painter, self, rect, tint_hex=tokens["BG"],
                    tint_alpha=0.66, radius=0.0)
            except RuntimeError:
                painted = False
            finally:
                painter.end()
        if not painted:
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.fillPath(path, QColor(tokens["BG"]))
            except RuntimeError:
                pass
            finally:
                painter.end()

    def _on_theme_changed(self):
        self.update()


def install_dock_titlebars(window) -> None:
    """给文件/参数/日志三个侧栏换成统一的轻风格标题栏。"""
    # 所有停靠区都做直角卡片：圆角处原本会露出深色壁纸形成“黑角”，
    # 和白边描线一起去掉（2026-12-31）。
    specs = (
        ("file_dock", (0.0, 0.0, 0.0, 0.0), "文件"),
        ("param_dock", (0.0, 0.0, 0.0, 0.0), "参数"),
        ("log_dock", (0.0, 0.0, 0.0, 0.0), "日志"),
    )
    for attr, radii, title in specs:
        dock = getattr(window, attr, None)
        if dock is None or getattr(dock, "_xrd_custom_titlebar", None):
            continue
        bar = DockTitleBar(dock, dock.windowTitle() or title, radii=radii)
        dock.setTitleBarWidget(bar)
        dock._xrd_custom_titlebar = bar


def _flag_value(flag) -> int:
    value = getattr(flag, "value", flag)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _flag_on(flags, single) -> bool:
    return bool(_flag_value(flags) & _flag_value(single))


class WindowTitleStyle(QProxyStyle):
    """QMdiSubWindow 原生标题栏改画：主题底 + 统一圆角图标钮（最小化/最大化还原/关闭）。"""

    TITLE_H = 32

    def __init__(self):
        super().__init__(QStyleFactory.create("Fusion"))

    def pixelMetric(self, pm, opt=None, w=None):       # noqa: N802
        if (pm == QStyle.PixelMetric.PM_TitleBarHeight
                and isinstance(w, QMdiSubWindow)):
            return self.TITLE_H
        return self.baseStyle().pixelMetric(pm, opt, w)

    def sizeFromContents(self, ct, opt, contentsSize, w=None):  # noqa: N802
        sz = self.baseStyle().sizeFromContents(ct, opt, contentsSize, w)
        if isinstance(w, QAbstractSpinBox):
            # 数字框高度在不同平台 dpi 下会差 2px；统一成固定高度，
            # 让 Windows / macOS 的工具栏、参数行高度一致。
            # 外层 QStyleSheetStyle 还会补 6px（边框/内边距），这里给 20。
            sz.setHeight(20)
        return sz

    def _button_rects(self, opt):
        r = opt.rect
        bw, bh, gap, rm = 24, 24, 2, 8
        top = r.y() + (r.height() - bh) // 2
        close = QRect(r.x() + r.width() - rm - bw, top, bw, bh)
        mid = QRect(close.x() - gap - bw, top, bw, bh)
        mn = QRect(mid.x() - gap - bw, top, bw, bh)
        return mn, mid, close

    def subControlRect(self, cc, opt, sc, w=None):     # noqa: N802
        if (cc == QStyle.ComplexControl.CC_TitleBar
                and isinstance(w, QMdiSubWindow)):
            mn, mid, close = self._button_rects(opt)
            if sc == QStyle.SubControl.SC_TitleBarMinButton:
                return mn
            if sc == QStyle.SubControl.SC_TitleBarMaxButton:
                return QRect(0, 0, 0, 0) if w.isMaximized() else mid
            if sc == QStyle.SubControl.SC_TitleBarNormalButton:
                return mid if w.isMaximized() else QRect(0, 0, 0, 0)
            if sc == QStyle.SubControl.SC_TitleBarCloseButton:
                return close
            if sc == QStyle.SubControl.SC_TitleBarSysMenu:
                return QRect(0, 0, 0, 0)
            if sc == QStyle.SubControl.SC_TitleBarLabel:
                r = opt.rect
                left = r.x() + 12
                right = mn.x() - 6
                return QRect(left, r.y(), max(0, right - left), r.height())
        return self.baseStyle().subControlRect(cc, opt, sc, w)

    def drawComplexControl(self, cc, opt, painter, w=None):  # noqa: N802
        if (cc == QStyle.ComplexControl.CC_TitleBar
                and isinstance(w, QMdiSubWindow)):
            self._draw_title(opt, painter, w)
            return
        return self.baseStyle().drawComplexControl(cc, opt, painter, w)

    def _draw_title(self, opt, painter, w) -> None:
        t = theme.tokens()
        r = QRectF(opt.rect)
        active = _flag_on(opt.state, QStyle.StateFlag.State_Active)
        hovered = _flag_on(opt.state, QStyle.StateFlag.State_MouseOver)
        sunken = _flag_on(opt.state, QStyle.StateFlag.State_Sunken)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(r, QColor(t["SURFACE_ALT"]))
        try:
            theme.paint_hairline_h(
                painter, r.left(), r.right(), r.bottom() - 0.5,
                t["BORDER_STRONG"], 0.55)
        except Exception:                              # noqa: BLE001
            pass
        font = QFont(w.font())
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(t["TEXT"] if active else t["MUTED"]))
        label = self.subControlRect(
            QStyle.ComplexControl.CC_TitleBar, opt,
            QStyle.SubControl.SC_TitleBarLabel, w)
        fm = painter.fontMetrics()
        title = fm.elidedText(opt.text or "",
                              Qt.TextElideMode.ElideRight,
                              max(0, label.width()))
        painter.drawText(QRectF(label),
                         Qt.AlignmentFlag.AlignCenter, title)
        mn, mid, close = self._button_rects(opt)
        mid_kind = "restore" if w.isMaximized() else "max"
        active_sc = opt.activeSubControls
        specs = (
            (mn, QStyle.SubControl.SC_TitleBarMinButton, "min"),
            (mid, (QStyle.SubControl.SC_TitleBarMaxButton
                   if not w.isMaximized()
                   else QStyle.SubControl.SC_TitleBarNormalButton),
             mid_kind),
            (close, QStyle.SubControl.SC_TitleBarCloseButton, "close"),
        )
        for rect, sc, kind in specs:
            hov = _flag_on(active_sc, sc)
            if hov:
                bg = QPainterPath()
                bg.addRoundedRect(QRectF(rect).adjusted(1.0, 1.0, -1.0, -1.0),
                                  5.0, 5.0)
                if kind == "close":
                    fill = QColor(t["DANGER_SOFT"])
                    icon = QColor(t["DANGER_TEXT"])
                else:
                    fill = QColor(t["ACCENT"])
                    fill.setAlpha(56 if sunken else 35)
                    icon = QColor(t["ACCENT_TEXT"])
                painter.setPen(Qt.PenStyle.NoPen)
                painter.fillPath(bg, fill)
            else:
                icon = QColor(t["MUTED"])
            paint_chrome_icon(painter, rect, kind, icon)
        painter.restore()


def ensure_window_title_style(app=None) -> None:
    """给 QApplication 装上 WindowTitleStyle（只装一次；保留 Fusion 行为）。"""
    app = app or QApplication.instance()
    if app is None:
        return
    try:
        if app.property("_xrd_window_title_style_installed"):
            return
        app.setStyle(WindowTitleStyle())
        app.setProperty("_xrd_window_title_style_installed", True)
    except Exception:                                  # noqa: BLE001
        pass
