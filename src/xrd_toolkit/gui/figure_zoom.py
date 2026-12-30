"""统一图表导航：放大镜（框选/滚轮缩放）+ 复原默认视野。

2026-12-23 用户拍板「有图的地方都有放大镜 + 复原，一套操作风格、一套图标」：
  * 放大镜是开关：点亮 = 左键拖框选放大、滚轮以光标为中心缩放（每格 10%）；
    熄灭 = 各图原本的主操作（工作台/普通图左键平移、掩膜画笔、校准选点）。
  * 复原 = 回到最近一次重画/图外观设定的默认视野；只改坐标范围、不碰数据。
  * 平移统一支持：中键拖，或 Alt/Shift + 左键拖（普通面板熄灭时左键拖平移保留）。
  * 多子图：只作用于鼠标所在坐标轴；当前 x 范围相同的其他子图同步 x；
    y 只动当前子图。峰窗跟踪 (d) 这类 x 不是帧号的子图不会被误同步。
  * 重画保留：工作台重画后由 after_redraw() 捕获新的默认“家”并回放用户视野；
    换数据时调用 clear_view() 清掉，复原按钮回默认视野。
  * 图标/按钮样式统一走 theme.nav_icon() / theme.style_nav_button()。

本模块只服务工作台/W-H 预览等新接入画布；普通图面板、校准、掩膜沿用各自
成熟的手势实现，只统一图标与平移规则（避免动了稳定测试覆盖的路径）。
"""
from __future__ import annotations

from matplotlib.patches import Rectangle
from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QPushButton, QToolButton, QWidget)

from xrd_toolkit.gui import theme

BOX_MIN_PX = 6.0
ZOOM_STEP = 1.1

ZOOM_TOOLTIP = ("<b>点亮</b> = 左键拖 = 框选放大、滚轮 = 以光标为中心缩放；"
                "<b>熄灭</b> = 恢复普通操作（左键平移/滚动等）；"
                "中键或 ⌥/Shift + 左键拖 = 平移")
RESET_TOOLTIP = "复原默认视野（回到最初或图外观设定的范围；只动视野，不动设置）"
DRAW_TOOLTIP = "在画图工作台编辑这张图（改外观/标注，并从那里导出）"


def make_zoom_button(text: str = "放大镜", *, parent=None,
                     tooltip: str | None = None) -> QPushButton:
    btn = QPushButton(text, parent)
    btn.setCheckable(True)
    btn.setToolTip(tooltip or ZOOM_TOOLTIP)
    theme.style_nav_button(btn, "zoom")
    return btn


def make_reset_button(text: str = "复原", *, parent=None,
                      tooltip: str | None = None) -> QPushButton:
    btn = QPushButton(text, parent)
    btn.setToolTip(tooltip or RESET_TOOLTIP)
    theme.style_nav_button(btn, "reset")
    return btn


def make_icon_nav_button(kind: str, *, parent=None,
                         tooltip: str | None = None,
                         checkable: bool | None = None,
                         size: int = 28) -> QToolButton:
    """紧凑 icon-only 导航按钮（贴着图的悬浮角标/窄角落用）。"""
    if kind not in ("zoom", "reset", "draw"):
        raise ValueError(f"未知导航按钮类型：{kind!r}")
    btn = QToolButton(parent)
    btn.setCheckable(bool(kind == "zoom") if checkable is None else checkable)
    btn.setAutoRaise(True)
    btn.setFixedSize(int(size), int(size))
    # 图标字号统一：不管按钮容器多大，放大镜/复原/画图都画成同尺寸小图标
    btn.setIconSize(QSize(theme.NAV_ICON_PX, theme.NAV_ICON_PX))
    default_tip = {"zoom": ZOOM_TOOLTIP, "reset": RESET_TOOLTIP,
                   "draw": DRAW_TOOLTIP}.get(kind, "")
    btn.setToolTip(tooltip or default_tip)
    btn.setAccessibleName({"zoom": "放大镜", "reset": "复原",
                           "draw": "画图工作台"}.get(kind, kind))
    theme.style_nav_button(btn, kind)
    theme.style(
        btn,
        lambda t: (
            "QToolButton { border: none; border-radius: 5px;"
            " background: transparent; padding: 2px; }"
            "QToolButton:hover {"
            f" background: {theme.css_rgba(t['ACCENT'], 0.13)}; }}"
            "QToolButton:pressed {"
            f" background: {theme.css_rgba(t['ACCENT'], 0.22)}; }}"
            "QToolButton:checked {"
            f" background: {t['ACCENT_SOFT']};"
            f" border: 1px solid {theme.css_rgba(t['ACCENT'], 0.35)}; }}"))
    return btn


class CanvasNavOverlay(QWidget):
    """贴着画布右上角悬浮的小工具条：放大镜 + 复原（可选 + 画图）。

    不参与父布局、不占行高，也不改变画布大小/图区；按钮图标与普通面板
    一致，背景用主题令牌半透明小胶囊保证日/夜间都看得清。画布 resize
    时自动重新贴到右上角。
    """

    def __init__(self, canvas, *, align: str = "top-right",
                 margin: int = 2, button_size: int = 22, parent=None,
                 on_draw=None, draw_tooltip: str | None = None):
        super().__init__(canvas if parent is None else parent)
        self.canvas = canvas
        self._align = str(align)
        self._margin = int(margin)
        self.setObjectName("canvasNavOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.zoom_btn = make_icon_nav_button(
            "zoom", parent=self, size=button_size)
        self.home_btn = make_icon_nav_button(
            "reset", parent=self, size=button_size)
        self.zoom_btn.setObjectName("canvas_zoom_btn")
        self.home_btn.setObjectName("canvas_reset_btn")
        lay.addWidget(self.zoom_btn)
        lay.addWidget(self.home_btn)
        self.draw_btn = None
        if callable(on_draw):
            self.draw_btn = make_icon_nav_button(
                "draw", parent=self, size=button_size,
                tooltip=draw_tooltip or DRAW_TOOLTIP)
            self.draw_btn.setObjectName("canvas_draw_btn")
            self.draw_btn.clicked.connect(on_draw)
            lay.addWidget(self.draw_btn)
        theme.style(
            self,
            lambda t: (
                "QWidget#canvasNavOverlay {"
                f" background: {theme.css_rgba(t['SURFACE'], 0.88)};"
                f" border: 1px solid {theme.css_rgba(t['BORDER_STRONG'], 0.55)};"
                " border-radius: 6px; }"))
        canvas.installEventFilter(self)
        self.adjustSize()
        self._reposition()
        self.show()

    def _reposition(self) -> None:
        try:
            self.adjustSize()
            w = max(0, int(self.canvas.width()))
            h = max(0, int(self.canvas.height()))
            x = (w - self.width() - self._margin
                 if self._align.endswith("right") else self._margin)
            y = (self._margin if self._align.startswith("top")
                 else h - self.height() - self._margin)
            self.move(max(0, x), max(0, y))
            self.raise_()
        except RuntimeError:
            return

    def eventFilter(self, obj, event):
        if obj is self.canvas and event.type() in (
                QEvent.Type.Resize, QEvent.Type.Show):
            self._reposition()
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._reposition()


def attach_canvas_nav(canvas, controller, *, align: str = "top-right",
                      margin: int = 2, button_size: int = 22,
                      on_reset=None, on_draw=None, draw_tooltip=None):
    """在画布右上角贴一个悬浮放大镜/复原（可选画图）条，并接上控制器。"""
    overlay = CanvasNavOverlay(
        canvas, align=align, margin=margin, button_size=button_size,
        on_draw=on_draw, draw_tooltip=draw_tooltip)
    overlay.zoom_btn.toggled.connect(controller.set_enabled)
    if on_reset is None:
        overlay.home_btn.clicked.connect(controller.reset_view)
    else:
        overlay.home_btn.clicked.connect(lambda *_a: on_reset())
    canvas._nav_overlay = overlay
    return overlay


def _close(a, b, tol: float = 1e-9) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def _same_xlim(a, b) -> bool:
    return _close(float(a[0]), float(b[0])) and _close(float(a[1]), float(b[1]))


def _axis_key(ax, index: int, used: set) -> str:
    """轴的稳定键：优先显式 label（结构视图用），否则按位置 idx。"""
    label = str(ax.get_label() or "")
    if label and not label.startswith("_") and label != "<Axes: >":
        key = f"label:{label}"
        if key not in used:
            used.add(key)
            return key
    key = f"idx:{index}"
    while key in used:
        key += "'"
    used.add(key)
    return key


def _keys_for(fig) -> list:
    used = set()
    return [_axis_key(ax, i, used) for i, ax in enumerate(fig.axes)]


class FigureZoomController(QObject):
    """挂在一个 FigureCanvas 上的放大镜/复原控制器。"""

    def __init__(self, canvas, *, pan_when_off: bool = True,
                 on_change=None, parent=None):
        super().__init__(parent if parent is not None else canvas)
        self.canvas = canvas
        self.figure = canvas.figure
        self.pan_when_off = bool(pan_when_off)
        self.on_change = on_change
        self._enabled = False
        self._drag_mode = None
        # 框选
        self._box_start = None
        self._box_ax = None
        self._box_shared = []
        self._box_patch = None
        self._box_bg = None
        # 平移
        self._pan_start = None
        self._pan_ax = None
        self._pan_limits = None
        self._pan_shared = []
        self._pan_moved = False
        # 视野：key -> (xlim, ylim)；home 为最近重画的默认视野
        self._view: dict = {}
        self._home: dict = {}
        canvas.mpl_connect("button_press_event", self._on_press)
        canvas.mpl_connect("motion_notify_event", self._on_motion)
        canvas.mpl_connect("button_release_event", self._on_release)
        canvas.mpl_connect("scroll_event", self._on_scroll)

    # ── 公共接口 ──────────────────────────────────────────────
    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, on: bool) -> None:
        on = bool(on)
        if on == self._enabled:
            return
        self._enabled = on
        self._cancel_drag(redraw=True)

    def clear_view(self) -> None:
        """换数据/重跑时清掉手势视野（下一次 after_redraw 重新记默认家）。"""
        self._cancel_drag(redraw=False)
        self._view = {}
        self._home = {}

    reset_for_new_data = clear_view

    def after_redraw(self) -> None:
        """画完一张新图后调用：记录当前默认视野为“家”，再回放用户缩放。"""
        axes = list(self.figure.axes)
        keys = _keys_for(self.figure)
        home = {}
        for key, ax in zip(keys, axes):
            try:
                home[key] = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
            except Exception:                          # noqa: BLE001
                continue
        self._home = home
        if self._view:
            self._apply_map(self._view, axes, keys)
            if callable(self.on_change):
                try:
                    self.on_change()
                except Exception:                      # noqa: BLE001
                    pass

    def apply_to_figure(self, fig) -> None:
        """把当前手势视野套到同布局的新 Figure（原位高分辨率保存用）。"""
        if not self._view:
            return
        axes = list(fig.axes)
        keys = _keys_for(fig)
        self._apply_map(self._view, axes, keys)

    def reset_view(self) -> bool:
        """复原：清掉手势缩放并回到默认家视野。"""
        self._cancel_drag(redraw=False)
        if not self._home:
            return False
        self._view = {}
        axes = list(self.figure.axes)
        keys = _keys_for(self.figure)
        self._apply_map(self._home, axes, keys)
        self.canvas.draw_idle()
        if callable(self.on_change):
            try:
                self.on_change()
            except Exception:                          # noqa: BLE001
                pass
        return True

    # ── 视野存取 ──────────────────────────────────────────────
    def _apply_map(self, mapping: dict, axes=None, keys=None) -> None:
        axes = list(self.figure.axes) if axes is None else axes
        keys = _keys_for(self.figure) if keys is None else keys
        for key, ax in zip(keys, axes):
            item = mapping.get(key)
            if not item:
                continue
            xlim, ylim = item
            try:
                ax.set_xlim(xlim)
                ax.set_ylim(ylim)
            except Exception:                          # noqa: BLE001
                continue

    def _store_current(self) -> None:
        axes = list(self.figure.axes)
        keys = _keys_for(self.figure)
        view = {}
        for key, ax in zip(keys, axes):
            try:
                view[key] = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
            except Exception:                          # noqa: BLE001
                continue
        self._view = view
        if callable(self.on_change):
            try:
                self.on_change()
            except Exception:                          # noqa: BLE001
                pass

    def _shared_x_axes(self, ax) -> list:
        target = ax.get_xlim()
        return [a for a in self.figure.axes
                if a is ax or _same_xlim(a.get_xlim(), target)]

    @staticmethod
    def _set_x_sorted(ax, lo: float, hi: float) -> None:
        if lo > hi:
            lo, hi = hi, lo
        if ax.xaxis_inverted():
            ax.set_xlim(hi, lo)
        else:
            ax.set_xlim(lo, hi)

    @staticmethod
    def _set_y_sorted(ax, lo: float, hi: float) -> None:
        if lo > hi:
            lo, hi = hi, lo
        if ax.yaxis_inverted():
            ax.set_ylim(hi, lo)
        else:
            ax.set_ylim(lo, hi)

    @staticmethod
    def _scaled_pair(ax, axis: str, pivot: float, factor: float):
        """按比例缩放一对上下限（返回升序 lo, hi），对数轴乘性缩放。"""
        limits = ax.get_xlim() if axis == "x" else ax.get_ylim()
        inverted = limits[0] > limits[1]
        lo, hi = (limits[1], limits[0]) if inverted else limits
        lo, hi = float(lo), float(hi)
        log = (ax.get_xscale() if axis == "x" else ax.get_yscale()) == "log"
        if log and lo > 0 and hi > 0 and pivot > 0:
            nlo = pivot * (lo / pivot) ** factor
            nhi = pivot * (hi / pivot) ** factor
        else:
            nlo = pivot - (pivot - lo) * factor
            nhi = pivot + (hi - pivot) * factor
        if log:
            if nlo <= 0:
                nlo = max(nhi * 1e-12, 1e-300) if nhi > 0 else 1e-300
            if nhi <= 0:
                nhi = max(nlo * 1e12, 1e-299)
        return float(nlo), float(nhi)

    # ── 框选视觉 ──────────────────────────────────────────────
    def _draw_box(self, ax, x0: float, y0: float, x1: float, y1: float) -> None:
        inv = ax.transAxes.inverted()
        (u0, v0), (u1, v1) = inv.transform([(x0, y0), (x1, y1)])
        left, bottom = min(u0, u1), min(v0, v1)
        if self._box_patch is None or self._box_patch.axes is not ax:
            if self._box_patch is not None:
                try:
                    self._box_patch.remove()
                except Exception:                      # noqa: BLE001
                    pass
            self._box_patch = Rectangle(
                (left, bottom), abs(u1 - u0), abs(v1 - v0),
                transform=ax.transAxes, facecolor="none",
                edgecolor="#2a78d6", linewidth=1.0, linestyle="--",
                zorder=20)
            ax.add_patch(self._box_patch)
        else:
            self._box_patch.set_bounds(
                left, bottom, abs(u1 - u0), abs(v1 - v0))
        if self._box_bg is not None:
            try:
                self.canvas.restore_region(self._box_bg)
                ax.draw_artist(self._box_patch)
                self.canvas.blit(self.figure.bbox)
                return
            except Exception:                          # noqa: BLE001
                self._box_bg = None
        self.canvas.draw_idle()

    def _cancel_drag(self, *, redraw: bool) -> None:
        removed = False
        if self._box_patch is not None:
            try:
                self._box_patch.remove()
                removed = True
            except Exception:                          # noqa: BLE001
                pass
        self._drag_mode = None
        self._box_start = None
        self._box_ax = None
        self._box_shared = []
        self._box_patch = None
        self._box_bg = None
        self._pan_start = None
        self._pan_ax = None
        self._pan_limits = None
        self._pan_shared = []
        self._pan_moved = False
        if redraw and removed:
            self.canvas.draw_idle()

    # ── 手势 ──────────────────────────────────────────────────
    @staticmethod
    def _is_pan_gesture(event) -> bool:
        """中键，或 Alt/Shift + 左键（Mac 触控板没有中键）。"""
        button = getattr(event, "button", None)
        if button == 2:
            return True
        if button != 1:
            return False
        if getattr(event, "key", None) in ("alt", "shift"):
            return True
        gui = getattr(event, "guiEvent", None)
        mods = getattr(gui, "modifiers", None)
        if callable(mods):
            try:
                mods = mods()
            except Exception:                          # noqa: BLE001
                mods = None
        if mods is not None:
            try:
                if mods & (Qt.AltModifier | Qt.ShiftModifier):
                    return True
            except Exception:                          # noqa: BLE001
                pass
        return False

    def _on_press(self, event) -> None:
        ax = getattr(event, "inaxes", None)
        if ax is None or not any(a is ax for a in self.figure.axes):
            return
        if self._is_pan_gesture(event):
            self._start_pan(event, ax)
            return
        if getattr(event, "button", None) != 1:
            return
        if self._enabled:
            self._drag_mode = "box"
            self._box_start = (float(event.x), float(event.y))
            self._box_ax = ax
            self._box_shared = self._shared_x_axes(ax)
            self._box_bg = None
            try:
                self._box_bg = self.canvas.copy_from_bbox(self.figure.bbox)
            except Exception:                          # noqa: BLE001
                self._box_bg = None
            self._box_patch = None
            self._draw_box(ax, event.x, event.y, event.x, event.y)
            return
        if self.pan_when_off:
            self._start_pan(event, ax)

    def _start_pan(self, event, ax) -> None:
        self._cancel_drag(redraw=True)
        self._drag_mode = "pan"
        self._pan_start = (float(event.x), float(event.y))
        self._pan_ax = ax
        self._pan_limits = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
        self._pan_shared = self._shared_x_axes(ax)
        self._pan_moved = False

    def _on_motion(self, event) -> None:
        if self._drag_mode == "box":
            if self._box_ax is None or event.x is None or event.y is None:
                return
            self._draw_box(self._box_ax, self._box_start[0],
                           self._box_start[1], event.x, event.y)
            return
        if self._drag_mode == "pan":
            if (self._pan_ax is None or self._pan_start is None
                    or self._pan_limits is None or event.x is None
                    or event.y is None):
                return
            ax = self._pan_ax
            (x0, x1), (y0, y1) = self._pan_limits
            dx = float(event.x) - self._pan_start[0]
            dy = float(event.y) - self._pan_start[1]
            if dx == 0 and dy == 0:
                return
            try:
                inv = ax.transData.inverted()
                p0 = ax.transData.transform((x0, y0))
                p1 = ax.transData.transform((x1, y1))
                nx0, ny0 = inv.transform((p0[0] - dx, p0[1] - dy))
                nx1, ny1 = inv.transform((p1[0] - dx, p1[1] - dy))
            except Exception:                          # noqa: BLE001
                return
            ax.set_xlim(nx0, nx1)
            ax.set_ylim(ny0, ny1)
            self._pan_moved = True
            for other in self._pan_shared:
                if other is not ax:
                    try:
                        other.set_xlim(nx0, nx1)
                    except Exception:                  # noqa: BLE001
                        pass
            self._store_current()
            self.canvas.draw_idle()

    def _on_release(self, event) -> None:
        mode = self._drag_mode
        if mode == "box":
            start = self._box_start
            ax = self._box_ax
            shared = list(self._box_shared)
            patch = self._box_patch
            self._drag_mode = None
            self._box_start = None
            self._box_ax = None
            self._box_shared = []
            self._box_patch = None
            self._box_bg = None
            if patch is not None:
                try:
                    patch.remove()
                except Exception:                      # noqa: BLE001
                    pass
            if ax is None or start is None or event.x is None or event.y is None:
                self.canvas.draw_idle()
                return
            if (abs(float(event.x) - start[0]) >= BOX_MIN_PX
                    and abs(float(event.y) - start[1]) >= BOX_MIN_PX):
                try:
                    inv = ax.transData.inverted()
                    (cx0, cy0), (cx1, cy1) = inv.transform(
                        [start, (float(event.x), float(event.y))])
                except Exception:                      # noqa: BLE001
                    cx0 = cx1 = cy0 = cy1 = None
                if cx0 is not None:
                    xlo, xhi = sorted((float(cx0), float(cx1)))
                    ylo, yhi = sorted((float(cy0), float(cy1)))
                    if ax.get_xscale() == "log" and xlo <= 0:
                        xlo = xhi / 1e6 if xhi > 0 else None
                    if ax.get_yscale() == "log" and ylo <= 0:
                        ylo = yhi / 1e6 if yhi > 0 else None
                    if xlo is not None:
                        self._set_x_sorted(ax, xlo, xhi)
                        for other in shared:
                            if other is not ax:
                                try:
                                    self._set_x_sorted(other, xlo, xhi)
                                except Exception:          # noqa: BLE001
                                    pass
                    if ylo is not None:
                        self._set_y_sorted(ax, ylo, yhi)
                    self._store_current()
            self.canvas.draw_idle()
            return
        if mode == "pan":
            moved = bool(self._pan_moved)
            self._drag_mode = None
            self._pan_start = None
            self._pan_ax = None
            self._pan_limits = None
            self._pan_shared = []
            self._pan_moved = False
            if moved:
                self._store_current()

    def _on_scroll(self, event) -> None:
        if not self._enabled:
            return                                  # 熄灭：滚轮归原用途（滚动等）
        ax = getattr(event, "inaxes", None)
        if ax is None or not any(a is ax for a in self.figure.axes):
            return
        if event.xdata is None or event.ydata is None:
            return
        button = getattr(event, "button", None)
        if button not in ("up", "down"):
            step = float(getattr(event, "step", 0) or 0)
            if not step:
                return
            button = "up" if step > 0 else "down"
        factor = 1.0 / ZOOM_STEP if button == "up" else ZOOM_STEP
        x = float(event.xdata)
        y = float(event.ydata)
        shared = self._shared_x_axes(ax)
        xlo, xhi = self._scaled_pair(ax, "x", x, factor)
        if xlo is not None:
            self._set_x_sorted(ax, xlo, xhi)
            for other in shared:
                if other is not ax:
                    try:
                        self._set_x_sorted(other, xlo, xhi)
                    except Exception:                  # noqa: BLE001
                        pass
        ylo, yhi = self._scaled_pair(ax, "y", y, factor)
        if ylo is not None:
            self._set_y_sorted(ax, ylo, yhi)
        self._store_current()
        self.canvas.draw_idle()
        gui = getattr(event, "guiEvent", None)
        if gui is not None:
            try:
                gui.accept()
            except Exception:                          # noqa: BLE001
                pass
