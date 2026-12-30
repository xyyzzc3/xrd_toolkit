"""画图工作台（第一阶段）：选图 → 改外观 → 导出。

用户 2026-12-27 拍板：
  * 所有图面板的「外观…」入口统一成跳转到画图工作台；
  * 导出入口保留，导出弹窗里增加「去画图继续编辑」；
  * 工作台里左侧选图、中间预览、右侧改外观，修改即时生效；
  * 画图独立副本：所有修改只写副本，不回写源图/工作台原图；退出再进保留。

第一阶段覆盖分析区的图面板（1D / 2D / 剖面 / 瀑布 / 对比 / 热图），
把原「外观…」对话框里的能力全部搬进来，并补上对比/热图/2D/瀑布里
纯外观的显示项（配色、堆叠、色图、对比度、行距等）。

P1（2026-12-27）已加统一样式档案（plot/figure_style.py）：目标画布尺寸、
字体与字号、X/Y 范围/刻度方向/次刻度/网格/轴线粗细、曲线批量或单条
线宽/线型/标记/颜色/图例名、图例显示/位置/边框、色标标题，以及复制
剪贴板、批量导出和导出弹窗的透明背景选项。标注/参考线/模板/撤销重做
等仍在后续阶段。
"""
from __future__ import annotations

import io
import re
from copy import deepcopy
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor, QKeySequence, QPainter, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox,
    QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
    QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout, QGroupBox,
    QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
    QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget)

from xrd_toolkit import paths
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.customize import _default_texts
from xrd_toolkit.gui.spin_widgets import DefaultDoubleSpinBox
from xrd_toolkit.gui.plot.canvas import _data_lines
from xrd_toolkit.gui.plot.figure_style import (
    LEGEND_LOCS, LINE_STYLES, MARKERS, PAGE_PRESETS, PAGE_UNIT_CM,
    apply_plot_style, clear_style_artists, default_style, get_style,
    line_base_label, page_size_context, page_size_inches, page_size_note,
    reset_style, restore_base_line_props)
from xrd_toolkit.gui.panel_state import (
    PLOT_CMAP_CHOICES, _DISPLAY_DEFAULTS, _GRADIENT_FAMILY_ORDER,
    _AUX_GID_PREFIX, _auto_y_range, _content, _family_label, _heat_shown,
    _log, _normalize_palette, _panel_param)

_PUBLICATION_TEMPLATES = {
    "内置 · 简洁无框风格": {
        "font_family": "Arial", "title_size": 10.5, "label_size": 9.5,
        "tick_size": 8.5, "legend_size": 8.5,
        "tick_direction": "out", "minor_ticks": False, "grid": "off",
        "spine_width": 0.8, "spine_top": False, "spine_right": False,
        "spine_left": True, "spine_bottom": True, "legend_frame": False,
        "series_bulk": {"lw": 1.25, "ls": "default", "marker": "default"},
    },
    "内置 · 经典方框风格": {
        "font_family": "Helvetica", "title_size": 10.5,
        "label_size": 9.5, "tick_size": 8.5, "legend_size": 8.5,
        "tick_direction": "in", "minor_ticks": False, "grid": "off",
        "spine_width": 0.8, "spine_top": True, "spine_right": True,
        "spine_left": True, "spine_bottom": True, "legend_frame": False,
        "series_bulk": {"lw": 1.25, "ls": "default", "marker": "default"},
    },
    "内置 · 细线留白风格": {
        "font_family": "Arial", "title_size": 10.5, "label_size": 9.5,
        "tick_size": 8.5, "legend_size": 8.5,
        "tick_direction": "out", "minor_ticks": False, "grid": "off",
        "spine_width": 0.75, "spine_top": False, "spine_right": False,
        "spine_left": True, "spine_bottom": True, "legend_frame": False,
        "series_bulk": {"lw": 1.0, "ls": "default", "marker": "default"},
    },
}

_AXES_ATTRS = ("axes_1d", "axes_2d", "axes_profile", "axes_waterfall",
               "axes_heat")
_VIEW_NAMES = {"1D": "1D 积分曲线", "2D": "2D 衍射图", "剖面": "强度剖面",
               "瀑布": "扇区瀑布", "对比": "多曲线对比", "热图": "强度热图"}

# 各视图可重置的显示参数（恢复默认时写回快照）
_RESET_KEYS = {
    "对比": ("渐变色系", "色标说明", "色标位置", "对比堆叠", "手动行距",
             "行距倍数", "显示数据名", "色标"),
    "热图": ("热图色图", "热图归一化", "热图对数", "热图自动范围",
             "热图下限", "热图上限", "热图显示数据名"),
    "2D": ("2D 色图", "自动对比度", "对比度下限", "对比度上限", "显示束心"),
    "1D": ("渐变色系",),
    "剖面": ("渐变色系",),
    "瀑布": ("瀑布手动行距", "瀑布行距倍数"),
}


def _first_axes(content):
    for name in _AXES_ATTRS:
        ax = getattr(content, name, None)
        if ax is not None:
            return ax
    return None


# 文字方向预设：正常横排 / 反转 180° / 竖排 90° / 竖排反向 270°
_DIRECTION_PRESETS = (
    ("正常（0°）", 0),
    ("反转（180°）", 180),
    ("竖排（90°）", 90),
    ("竖排反向（270°）", 270),
)


def _norm_rot(value, default: float = 0.0) -> float:
    """文字方向归一化到 0–360°。"""
    if value is None:
        return float(default) % 360.0
    try:
        return float(value) % 360.0
    except (TypeError, ValueError):
        return float(default) % 360.0


def _clean_rot(value, default: float = 0.0):
    """存进样式档案的角度（整数尽量存 int，方便与预设匹配）。"""
    deg = _norm_rot(value, default)
    if abs(deg - round(deg)) < 1e-6:
        return int(round(deg)) % 360
    return round(deg, 6)


class _FigureTree(QTreeWidget):
    """画图工作台的图列表（类比文件坞的树形风格，2026-12-27 用户要求）。

    顶层两个分组：已转入图（优先显示）、已生成图；子项单选/多选都在这棵
    树上。组节点只当折叠标题（不参与多选），子项支持 Ctrl/⌘、Shift 多选。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setIndentation(12)
        self.setRootIsDecorated(True)
        self.setAnimated(True)
        self.setMinimumSize(120, 160)
        theme.style(
            self,
            lambda t: (
                "QTreeWidget#draw_figure_list {"
                f" background: {t['SURFACE']};"
                f" border: 1px solid {t['BORDER']};"
                " border-radius: 6px;"
                f" color: {t['TEXT']}; }}"
                "QTreeWidget#draw_figure_list::item { padding: 2px 2px; }"
                "QTreeWidget#draw_figure_list::item:selected {"
                f" background: {t['SELECT']}; color: {t['SELECT_TEXT']}; }}"))

    def minimumSizeHint(self):                       # noqa: N802
        return QSize(100, 160)


class _FigurePreview(QGraphicsView):
    """白底图画布预览：滚轮缩放 / 左键拖动平移 / 双击复位（2026-12-27 P2）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("figurePreview")
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._pix = None
        self._item = None
        self._text_item = None
        self._fit_mode = True
        self.on_view_changed = None
        self.on_click = None
        self.on_probe = None
        self.on_drag_start = None
        self.on_drag_move = None
        self.on_drag_end = None
        self._dragging = False
        self._pending_press = None
        self._overlay_items = []
        self._click_consumed = False
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 220)
        self.setToolTip(
            "滚轮缩放 · 左键拖动平移 · 双击恢复适应窗口\n"
            "点文字 / 坐标轴 / 刻度直接改；按住文字 / 图例 / 标注框可直接拖动")
        self.viewport().setAutoFillBackground(False)
        theme.style(
            self,
            lambda t: (
                "QGraphicsView#figurePreview {"
                f" background: {t['SURFACE_ALT']};"
                f" border: 1px solid {t['BORDER']};"
                " border-radius: 8px; }"))

    def set_pixmap(self, pix: QPixmap) -> None:
        self._pix = pix
        self._text_item = None
        self._scene.clear()
        self._overlay_items = []
        self._item = self._scene.addPixmap(pix)
        self._scene.setSceneRect(pix.rect())
        if self._fit_mode:
            self._fit()

    def clear_selection_overlay(self) -> None:
        for it in self._overlay_items:
            try:
                self._scene.removeItem(it)
            except Exception:                  # noqa: BLE001
                pass
        self._overlay_items = []

    def set_selection_overlay(self, bbox=None, handles=()) -> None:
        """选中元素时画虚线框和拖拽小方块（场景坐标 = 图像像素）。"""
        self.clear_selection_overlay()
        if self._pix is None or bbox is None:
            return
        x0, y0, x1, y1 = [float(v) for v in bbox]
        pen = QPen(QColor(theme.tokens()["ACCENT"]))
        pen.setWidthF(1.4)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        rect = QGraphicsRectItem(x0, y0, max(1.0, x1 - x0),
                                 max(1.0, y1 - y0))
        rect.setPen(pen)
        rect.setBrush(QColor(0, 0, 0, 0))
        rect.setZValue(10)
        self._scene.addItem(rect)
        self._overlay_items.append(rect)
        hpen = QPen(QColor(theme.tokens()["ACCENT"]))
        hpen.setWidthF(1.2)
        hpen.setCosmetic(True)
        half = 4.5
        for hx, hy in handles:
            h = QGraphicsRectItem(float(hx) - half, float(hy) - half,
                                  half * 2, half * 2)
            h.setPen(hpen)
            h.setBrush(QColor("#ffffff"))
            h.setZValue(11)
            self._scene.addItem(h)
            self._overlay_items.append(h)

    def move_selection_overlay(self, dx: float, dy: float) -> None:
        for it in self._overlay_items:
            try:
                it.moveBy(float(dx), float(dy))
            except Exception:                  # noqa: BLE001
                pass

    def clear(self, text: str = "") -> None:
        self._pix = None
        self._item = None
        self._scene.clear()
        self._text_item = None
        if text:
            # QGraphicsSimpleTextItem 没有 setTextWidth（会抛 AttributeError，
            # 关掉最后一张图时工作台空态直接崩）；用可换行的 QGraphicsTextItem。
            item = self._scene.addText(text)
            item.setDefaultTextColor(QColor(theme.tokens()["MUTED"]))
            item.setTextWidth(420)
            self._text_item = item
            rect = item.sceneBoundingRect()
            self._scene.setSceneRect(rect.adjusted(-20, -20, 20, 20))
            self._fit_mode = True
            self._fit()

    def reset_view(self) -> None:
        self._fit_mode = True
        self._fit()

    def resizeEvent(self, event):                    # noqa: N802
        super().resizeEvent(event)
        if self._fit_mode and (self._item is not None
                               or self._text_item is not None):
            self._fit()

    def zoom_by(self, factor: float) -> None:
        if self._pix is None or self._pix.isNull():
            return
        self.scale(float(factor), float(factor))
        self._fit_mode = False
        if callable(self.on_view_changed):
            try:
                self.on_view_changed()
            except Exception:                      # noqa: BLE001
                pass

    def wheelEvent(self, event):                     # noqa: N802
        if self._pix is None or self._pix.isNull():
            return
        dy = event.angleDelta().y()
        if dy == 0:
            return
        factor = 1.05 ** (float(dy) / 120.0)
        factor = max(0.75, min(1.33, factor))
        if 0.999 <= factor <= 1.001:
            return
        self.zoom_by(factor)
        event.accept()

    def mousePressEvent(self, event):                # noqa: N802
        """左键按下先记候选：松手未拖 = 点击编辑；拖过阈值 = 直接拖动。

        2026-12-30 用户要"像 PPT 一样直接拖动"：以前必须先点一次选中、
        再按住拖，第一次点击还会弹出就地输入框挡住拖动。现在按下时探一下
        是否命中图元（on_probe），命中就先不出输入框；拖动超过系统阈值直接
        进拖拽；没拖就在松手时按点击处理（就地编辑 + 右侧跳转）。
        """
        self._click_consumed = False
        if event.button() == Qt.MouseButton.LeftButton:
            try:
                scene_pt = self.mapToScene(event.position().toPoint())
            except Exception:                      # noqa: BLE001
                scene_pt = None
            if scene_pt is not None:
                interactive = False
                if callable(self.on_probe):
                    try:
                        interactive = bool(self.on_probe(scene_pt, self))
                    except Exception:              # noqa: BLE001
                        interactive = False
                self._pending_press = (
                    QPointF(scene_pt), event.position().toPoint(), interactive)
                if interactive:
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):                 # noqa: N802
        if self._dragging and callable(self.on_drag_move):
            try:
                scene_pt = self.mapToScene(event.position().toPoint())
                self.on_drag_move(scene_pt, self)
            except Exception:                      # noqa: BLE001
                pass
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        pending = self._pending_press
        if pending is not None:
            try:
                scene_pt = self.mapToScene(event.position().toPoint())
            except Exception:                      # noqa: BLE001
                scene_pt = None
            orig_scene, orig_view, interactive = pending
            moved = (event.position().toPoint() - orig_view
                     ).manhattanLength() >= QApplication.startDragDistance()
            if scene_pt is not None and moved:
                if interactive:
                    self._pending_press = None
                    started = False
                    if callable(self.on_drag_start):
                        try:
                            started = bool(self.on_drag_start(
                                QPointF(orig_scene), self))
                        except Exception:          # noqa: BLE001
                            started = False
                    if started:
                        self._dragging = True
                        self._click_consumed = True
                        self.viewport().setCursor(
                            Qt.CursorShape.ClosedHandCursor)
                        if callable(self.on_drag_move):
                            try:
                                self.on_drag_move(scene_pt, self)
                            except Exception:      # noqa: BLE001
                                pass
                        event.accept()
                        return
                    # 命中但不可拖（例如点击曲线本体）→ 结束候选，不触发点击
                    event.accept()
                    return
                # 空白处拖动：交给 QGraphicsView 平移
                self._pending_press = None
        super().mouseMoveEvent(event)
        # 悬停在可点/可拖的文字、图例、标注框、曲线上时给手形提示
        if not self._dragging and self._pending_press is None \
                and callable(self.on_probe):
            try:
                hit = bool(self.on_probe(
                    self.mapToScene(event.position().toPoint()), self))
            except Exception:                      # noqa: BLE001
                hit = False
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if hit
                else Qt.CursorShape.OpenHandCursor)

    def leaveEvent(self, event):                     # noqa: N802
        try:
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        except Exception:                          # noqa: BLE001
            pass
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):              # noqa: N802
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            if callable(self.on_drag_end):
                try:
                    scene_pt = self.mapToScene(event.position().toPoint())
                    self.on_drag_end(scene_pt, self)
                except Exception:                  # noqa: BLE001
                    pass
            event.accept()
            return
        pending = self._pending_press
        self._pending_press = None
        if pending is not None and event.button() == Qt.MouseButton.LeftButton:
            orig_scene, orig_view, interactive = pending
            try:
                moved = (event.position().toPoint() - orig_view
                         ).manhattanLength() >= QApplication.startDragDistance()
            except Exception:                      # noqa: BLE001
                moved = False
            consumed = False
            if not moved and callable(self.on_click):
                try:
                    consumed = bool(self.on_click(QPointF(orig_scene), self))
                except Exception:                  # noqa: BLE001
                    consumed = False
            self._click_consumed = bool(consumed)
            if interactive:
                event.accept()
                return
            # 空白处按下时 super 已经接手平移，这里必须把 release 还给它
            super().mouseReleaseEvent(event)
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):          # noqa: N802
        if getattr(self, "_click_consumed", False):
            event.accept()
            return
        if self._pix is not None and not self._pix.isNull():
            self.reset_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _fit(self) -> None:
        if self._pix is None and self._text_item is None:
            return
        self.resetTransform()
        rect = self._scene.sceneRect()
        if rect.isValid() and rect.width() > 0 and rect.height() > 0:
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)


class _InlineLineEdit(QLineEdit):
    """预览区就地编辑框：Enter/失焦提交，Esc 取消。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_cancel = None

    def keyPressEvent(self, event):                  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            cb = self.on_cancel
            self.on_cancel = None
            if callable(cb):
                cb()
            else:
                self.hide()
            event.accept()
            return
        super().keyPressEvent(event)


_WORK_AXES_ATTRS = ("axes_1d", "axes_2d", "axes_profile",
                    "axes_waterfall", "axes_heat")


class _ColorbarCopy:
    """在副本 Figure 上模拟 Colorbar 的 label/ticks 操作。"""

    def __init__(self, ax, orientation: str = "vertical"):
        self.ax = ax
        self.orientation = "horizontal" if orientation == "horizontal" else "vertical"

    def set_label(self, text):
        if self.orientation == "horizontal":
            self.ax.xaxis.label.set_text(str(text))
        else:
            self.ax.yaxis.label.set_text(str(text))

    def set_ticks(self, ticks):
        if self.orientation == "horizontal":
            self.ax.set_xticks(list(ticks))
        else:
            self.ax.set_yticks(list(ticks))

    def set_ticklabels(self, labels):
        if self.orientation == "horizontal":
            self.ax.set_xticklabels([str(x) for x in labels])
        else:
            self.ax.set_yticklabels([str(x) for x in labels])


def _strip_analysis_overlays(base_figure, axes_indices) -> None:
    """从画图副本里拿掉 1D 源面板的交互分析叠层。

    2026-12-30 用户：WH 里拟合过一根峰后转入画图，选中那根峰的紫红虚线
    拟合曲线还在图上；寻峰「显示峰位」的橙色 2θ 数字也被烘进底图，既不在
    「峰位标注」列表里可删，也点不中改不了。画图工作台的峰位标注由样式
    档案统一重画（可编辑/可隐藏），拟合叠层不属于成图数据——克隆时去掉，
    只保留原始数据曲线与背景辅助线。
    """
    if not axes_indices:
        return
    fit_gids = {
        _AUX_GID_PREFIX + "fit_curve",
        _AUX_GID_PREFIX + "peak_marker",
    }
    label_gid = _AUX_GID_PREFIX + "peak_label"
    remove_gids = set(fit_gids) | {label_gid}
    for idx in set(axes_indices.values()):
        if not (0 <= int(idx) < len(base_figure.axes)):
            continue
        ax = base_figure.axes[int(idx)]
        # 深拷贝 Figure 后 Artist.remove() 的 _remove_method 还绑在原图的
        # 列表上（ValueError: x not in list），直接从副本的 _children 过滤。
        kept = []
        for child in list(getattr(ax, "_children", [])):
            try:
                gid = str(child.get_gid() or "")
            except Exception:                      # noqa: BLE001
                gid = ""
            if gid in remove_gids:
                continue
            kept.append(child)
        try:
            ax._children = kept
        except Exception:                          # noqa: BLE001
            pass


def _clone_figure_bundle(source_dock, source_content):
    """深拷贝源 Figure，并记下 axes/colorbar 在副本里的对应下标。"""
    src_fig = getattr(source_content, "figure", None)
    if src_fig is None:
        return None, {}, {}
    base = deepcopy(src_fig)
    src_axes = list(getattr(src_fig, "axes", ()) or ())
    axes_idx = {}
    for attr in _WORK_AXES_ATTRS:
        ax = getattr(source_content, attr, None)
        if ax is not None and ax in src_axes:
            idx = src_axes.index(ax)
            if idx < len(base.axes):
                axes_idx[attr] = idx
    if not axes_idx and base.axes:
        axes_idx["axes_1d"] = 0
    cb_info = {}
    for attr in ("_colorbar_2d", "_heat_colorbar"):
        cb = getattr(source_dock, attr, None) if source_dock is not None else None
        if cb is None:
            continue
        cax = getattr(cb, "ax", None)
        if cax in src_axes:
            cb_info[attr] = (src_axes.index(cax),
                             str(getattr(cb, "orientation", "vertical")))
    return base, axes_idx, cb_info


class _ExternalStyleProxy:
    """精修/物相/原位等外部工作台图的画图独立副本（不回写宿主）。"""

    def __init__(self, window, key: str, ext: dict):
        from types import SimpleNamespace
        self.window = window
        self.key = str(key)
        self.ext = ext
        self.panel_key = str(ext.get("view") or "1D")
        self._style_ann_artists = []
        self.figure_saved = False
        self.params_snapshot = {}
        self.text_state = {}
        self.modified = False
        self.base_figure = None
        self.figure = None
        self._content_ns = SimpleNamespace(figure=None, axes_1d=None)
        self._axes_indices = {}
        self._cb_indices = {}
        self._colorbar_2d = None
        self._heat_colorbar = None
        self.refresh_base()
        self.rebuild()

    @property
    def figure_style(self):
        style = self.ext.get("style")
        if not isinstance(style, dict):
            style = deepcopy(default_style())
            self.ext["style"] = style
        return style

    @figure_style.setter
    def figure_style(self, value):
        self.ext["style"] = value

    def refresh_base(self):
        """从宿主当前 Figure 取一份快照副本（工作台不直接改宿主）。"""
        fig = None
        try:
            fig = self.ext["figure_getter"]()
        except Exception:                          # noqa: BLE001
            fig = None
        if fig is None:
            return
        self.base_figure = deepcopy(fig)
        self._axes_indices = {"axes_1d": 0} if self.base_figure.axes else {}
        self._cb_indices = {}

    def rebuild(self):
        from types import SimpleNamespace
        # 2026-12-30：物相/精修等转入图有专用渲染器时，用当前样式档案在
        # 独立 Figure 上重画一份底图，专用外观控件（物相棒线/精修曲线颜色
        # 等）才会真正跟着画图工作台里的修改走；源图不动。
        render = self.ext.get("render_copy")
        if callable(render):
            try:
                fresh = render(deepcopy(self.figure_style))
                if fresh is not None:
                    self.base_figure = deepcopy(fresh)
                    self._axes_indices = (
                        {"axes_1d": 0} if self.base_figure.axes else {})
                    self._cb_indices = {}
            except Exception:                      # noqa: BLE001
                pass
        if self.base_figure is None:
            self.figure = None
            self._content_ns = SimpleNamespace(figure=None, axes_1d=None)
            return
        self.figure = deepcopy(self.base_figure)
        ns = SimpleNamespace(figure=self.figure)
        for attr in _WORK_AXES_ATTRS:
            idx = self._axes_indices.get(attr)
            setattr(ns, attr,
                    self.figure.axes[idx]
                    if idx is not None and idx < len(self.figure.axes)
                    else None)
        self._content_ns = ns
        self._colorbar_2d = None
        self._heat_colorbar = None
        self._style_ann_artists = []
        try:
            apply_plot_style(self.window, self)
        except Exception:                          # noqa: BLE001
            pass
        self.apply_text_state()

    def apply_text_state(self):
        ns = self._content_ns
        ax = getattr(ns, "axes_1d", None)
        fig = self.figure
        if ax is None or fig is None:
            return
        ts = self.text_state or {}
        try:
            if "title" in ts:
                ax.set_title(ts["title"])
            if "xlabel" in ts:
                ax.set_xlabel(ts["xlabel"])
            if "ylabel" in ts:
                ax.set_ylabel(ts["ylabel"])
            scale = ts.get("scale")
            if scale and scale != ax.get_yscale():
                ax.set_yscale(scale)
                if _panel_param(self.window, self, "纵轴自动", True):
                    try:
                        ax.relim()
                        ax.autoscale_view(scaley=True)
                    except Exception:              # noqa: BLE001
                        pass
            margins = ts.get("margins")
            if isinstance(margins, (list, tuple)) and len(margins) == 4:
                left, bottom, right, top = (float(v) for v in margins)
                if left < right and bottom < top:
                    fig.set_layout_engine(None)
                    fig.subplots_adjust(left=left, bottom=bottom,
                                        right=right, top=top)
        except Exception:                          # noqa: BLE001
            pass

    @property
    def content(self):
        return self._content_ns

    def windowTitle(self) -> str:
        return str(self.ext.get("title") or self.key)

    @property
    def panel_display(self) -> str:
        return str(self.ext.get("title") or self.key)


class _WorkPanelHost:
    """普通图面板的画图独立副本（深度拷贝 Figure，不改原始面板）。"""

    def __init__(self, window, key: str, dock):
        self.window = window
        self.key = str(key)
        self.dock = dock
        self.panel_key = str(getattr(dock, "panel_key", key))
        orig_style = getattr(dock, "figure_style", None)
        self._style = (deepcopy(orig_style) if isinstance(orig_style, dict)
                       else deepcopy(default_style()))
        self.snapshot = deepcopy(getattr(dock, "params_snapshot", None) or {})
        self.text_state = {}
        self.modified = False
        self._style_ann_artists = []
        self.figure_saved = False
        self.detected_peaks = None
        self.base_figure = None
        self.figure = None
        self._content_ns = None
        self._axes_indices = {}
        self._cb_indices = {}
        self._colorbar_2d = None
        self._heat_colorbar = None
        # 源面板开着「显示峰位」时，转入画图保留峰位标注但改由样式档案画
        # （可点选编辑/拖动/在列表取消隐藏）；否则烘在底图里的橙字去不掉。
        try:
            if str(self.panel_key).startswith("1D|"):
                mode = str(self._style.get("peak_label_mode") or "off")
                if (mode not in ("theta", "d", "both")
                        and _panel_param(window, dock, "显示峰位", False)):
                    self._style["peak_label_mode"] = "theta"
        except Exception:                          # noqa: BLE001
            pass
        self.refresh_base()
        self.rebuild()

    @property
    def figure_style(self):
        return self._style

    @figure_style.setter
    def figure_style(self, value):
        self._style = value

    def refresh_base(self, *, force: bool = False):
        """重新从源面板取基础图（只在显示参数变化时临时借源重画并立刻还原）。"""
        dock = self.dock
        if dock is None:
            return
        content = _content(dock)
        src_fig = getattr(content, "figure", None)
        if src_fig is None:
            return
        orig_snap = deepcopy(getattr(dock, "params_snapshot", None))
        orig_saved = getattr(dock, "figure_saved", None)
        need_redraw = force or (self.snapshot != (orig_snap or {}))
        if not need_redraw:
            base, idx, cbi = _clone_figure_bundle(dock, content)
            _strip_analysis_overlays(base, idx)
            self.base_figure = base
            self._axes_indices = idx
            self._cb_indices = cbi
            return
        # 临时把工作快照借给源面板重画 → 拷贝 → 还原源快照并重画回原样
        from xrd_toolkit.gui.plot.refresh import _redraw_panel
        guard_names = ("_title_ours", "_title_display", "_xlabel_ours",
                       "_ylabel_ours", "_yscale_ours", "_yscale_param")
        saved_guards = {}
        missing = []
        for name in guard_names:
            if hasattr(dock, name):
                saved_guards[name] = deepcopy(getattr(dock, name))
            else:
                missing.append(name)
        try:
            try:
                dock.params_snapshot = deepcopy(self.snapshot)
                _redraw_panel(self.window, self.key)
                new_content = _content(dock)
                new_fig = getattr(new_content, "figure", None)
                if new_fig is not None:
                    base, idx, cbi = _clone_figure_bundle(
                        dock, new_content)
                    _strip_analysis_overlays(base, idx)
                    self.base_figure = base
                    self._axes_indices = idx
                    self._cb_indices = cbi
            except Exception:                      # noqa: BLE001
                pass
        finally:
            dock.params_snapshot = orig_snap
            try:
                _redraw_panel(self.window, self.key)
            except Exception:                      # noqa: BLE001
                pass
            for name in guard_names:
                try:
                    if name in saved_guards:
                        setattr(dock, name, saved_guards[name])
                    elif name in missing and hasattr(dock, name):
                        delattr(dock, name)
                except Exception:                  # noqa: BLE001
                    pass
            # 临时借源面板重画只是为了克隆工作副本；重画回原样后把「已保存」
            # 记号也还回去，别让源面板凭空变成未保存/关窗弹确认。
            try:
                if orig_saved is not None:
                    dock.figure_saved = orig_saved
            except Exception:                      # noqa: BLE001
                pass

    def rebuild(self):
        from types import SimpleNamespace
        if self.base_figure is None:
            self.figure = None
            self._content_ns = SimpleNamespace(figure=None, axes_1d=None)
            return
        self.figure = deepcopy(self.base_figure)
        ns = SimpleNamespace(figure=self.figure)
        for attr in _WORK_AXES_ATTRS:
            idx = self._axes_indices.get(attr)
            setattr(ns, attr,
                    self.figure.axes[idx]
                    if idx is not None and idx < len(self.figure.axes)
                    else None)
        self._content_ns = ns
        self._colorbar_2d = None
        self._heat_colorbar = None
        for attr, (idx, orient) in (self._cb_indices or {}).items():
            if idx < len(self.figure.axes):
                setattr(self, attr,
                        _ColorbarCopy(self.figure.axes[idx], orient))
        self._style_ann_artists = []
        # 峰位/晶面标注需要源面板已算出的峰（只读源数据）
        self.detected_peaks = getattr(self.dock, "detected_peaks", None)
        try:
            style = self.figure_style
            if (str(self.panel_key).startswith("1D|")
                    and str(style.get("peak_label_mode") or "off")
                    in ("theta", "d", "both")
                    and not self.detected_peaks):
                from xrd_toolkit.gui.peak_view import detect_peaks_for_dock
                self.detected_peaks = detect_peaks_for_dock(
                    self.window, self.dock, force=True)
        except Exception:                          # noqa: BLE001
            pass
        try:
            apply_plot_style(self.window, self)
        except Exception:                          # noqa: BLE001
            pass
        self.apply_text_state()

    def apply_text_state(self):
        ax = None
        if self._content_ns is not None:
            ax = getattr(self._content_ns, "axes_1d", None)
        fig = self.figure
        if ax is None or fig is None:
            return
        ts = self.text_state or {}
        try:
            if "title" in ts:
                ax.set_title(ts["title"])
            if "xlabel" in ts:
                ax.set_xlabel(ts["xlabel"])
            if "ylabel" in ts:
                ax.set_ylabel(ts["ylabel"])
            scale = ts.get("scale")
            if scale and scale != ax.get_yscale():
                ax.set_yscale(scale)
                view = str(self.panel_key or "").split("|", 1)[0]
                if (view in ("1D", "对比", "剖面")
                        and _panel_param(self.window, self, "纵轴自动", True)):
                    try:
                        ax.relim()
                        ax.autoscale_view(scaley=True)
                    except Exception:              # noqa: BLE001
                        pass
            margins = ts.get("margins")
            if isinstance(margins, (list, tuple)) and len(margins) == 4:
                left, bottom, right, top = (float(v) for v in margins)
                if left < right and bottom < top:
                    fig.set_layout_engine(None)
                    fig.subplots_adjust(left=left, bottom=bottom,
                                        right=right, top=top)
        except Exception:                          # noqa: BLE001
            pass

    @property
    def content(self):
        return self._content_ns

    @property
    def params_snapshot(self):
        return self.snapshot

    @params_snapshot.setter
    def params_snapshot(self, value):
        self.snapshot = dict(value or {})

    @property
    def panel_file(self):
        return getattr(self.dock, "panel_file", None)

    @property
    def last_tth(self):
        return getattr(self.dock, "last_tth", None)

    @property
    def last_intensity(self):
        return getattr(self.dock, "last_intensity", None)

    def windowTitle(self) -> str:
        return str(self.dock.windowTitle()
                   or getattr(self.dock, "panel_display", self.key))

    @property
    def panel_display(self) -> str:
        return str(getattr(self.dock, "panel_display", self.key))


class _ColorCombo(QComboBox):
    """颜色下拉：带常用深浅预设，末尾「自定义颜色…」可任意取色。"""

    def __init__(self, current, default: str, colors):
        super().__init__()
        self._last = str(current or default or "#333333")
        for label, hx in colors:
            self.addItem(f"{label}  {hx}", hx)
        self.addItem("自定义颜色…", "__custom__")
        val = self._last
        idx = self.findData(val)
        if idx < 0:
            custom_idx = self.findData("__custom__")
            self.insertItem(custom_idx, val.upper(), val)
            idx = custom_idx
        self.setCurrentIndex(idx if idx >= 0 else 0)
        self.currentIndexChanged.connect(self._on_changed)

    def color(self) -> str:
        data = self.currentData()
        return str(data or self._last)

    def _on_changed(self, _index):                 # noqa: N802
        if self.currentData() != "__custom__":
            self._last = self.color()
            return
        col = QColorDialog.getColor(
            QColor(self._last or "#333333"), self.window(), "选择颜色")
        if col.isValid():
            hx = col.name()
            idx = self.findData(hx)
            if idx < 0:
                custom_idx = self.findData("__custom__")
                self.insertItem(custom_idx, hx.upper(), hx)
                idx = custom_idx
            self.blockSignals(True)
            self.setCurrentIndex(idx)
            self.blockSignals(False)
            self._last = hx
        else:
            self.blockSignals(True)
            idx = self.findData(self._last)
            self.setCurrentIndex(idx if idx >= 0 else 0)
            self.blockSignals(False)


class PlotWorkbench(QWidget):
    """画图工作台主内容。"""

    def __init__(self, window: QMainWindow):
        super().__init__()
        self.window = window
        self._current_key = None
        self._syncing = False
        self._fields = {}
        self._docs = []
        self._external = {}
        self._series_lines = []
        self._page_unit = "cm"
        self._valid_selection_keys = []
        self._doc_types = {}
        self._doc_groups = {}
        self._doc_items = {}
        self._transferred_panel_keys = set()
        self._work_hosts = {}
        if not hasattr(self.window, "_workbench_modified_panel_keys"):
            self.window._workbench_modified_panel_keys = set()
        self._batch_keys = []
        self._batch_tiles = {}
        self._inline_edit = None
        self._inline_cb = None
        self._inline_active = False
        self._inline_host = None
        self._selected_edit = None
        self._drag_state = None
        self._style_undo = []
        self._style_redo = []
        self._style_baseline = None
        self._prop_highlighted = []
        self._prop_highlight_timer = QTimer(self)
        self._prop_highlight_timer.setSingleShot(True)
        self._prop_highlight_timer.timeout.connect(
            self._clear_prop_highlight)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._render_preview)
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.timeout.connect(self._apply_axis_fields)
        self._build_ui()

    # ── UI ────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(6)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # 左：图列表
        left = QWidget()
        left.setMinimumWidth(210)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 4, 0)
        left_lay.setSpacing(4)
        cap = QLabel("图列表")
        theme.style(cap, lambda t: f"color: {t['SECTION_TEXT']};"
                                   " font-weight: 600;")
        left_lay.addWidget(cap)
        hint = QLabel("转入图：从精修 / 物相 / 序列批处理或面板工具栏 [画图] "
                      "转入的图（优先）；生成图：当前会话已生成的图面板。"
                      "按住 Ctrl/⌘ 或 Shift 可多选同类型图批量修改，"
                      "不同类型不能同时选择。")
        hint.setWordWrap(True)
        theme.hint(hint)
        left_lay.addWidget(hint)
        self.list = _FigureTree()
        self.list.setObjectName("draw_figure_list")
        self.list.setToolTip("点选要修改的图；多选同类型图可批量修改样式")
        self.list.itemSelectionChanged.connect(self._on_selection_changed)
        left_lay.addWidget(self.list, 1)
        self.batch_label = QLabel("")
        theme.style(self.batch_label,
                    lambda t: f"color: {t['ACCENT_TEXT']}; font-weight: 600;")
        self.batch_label.setWordWrap(True)
        left_lay.addWidget(self.batch_label)
        sel_row = QHBoxLayout()
        sel_row.setContentsMargins(0, 0, 0, 0)
        sel_row.setSpacing(4)
        self.select_same_btn = QPushButton("全选同类型")
        self.select_same_btn.setObjectName("draw_select_same_btn")
        self.select_same_btn.setToolTip(
            "把列表里和当前图同类型的图全部选中，方便统一改样式")
        self.select_same_btn.clicked.connect(self._select_all_same_type)
        self.select_only_btn = QPushButton("仅当前")
        self.select_only_btn.setObjectName("draw_select_only_btn")
        self.select_only_btn.setToolTip("取消多选，只保留当前图")
        self.select_only_btn.clicked.connect(self._select_only_current)
        sel_row.addWidget(self.select_same_btn)
        sel_row.addWidget(self.select_only_btn)
        left_lay.addLayout(sel_row)
        split.addWidget(left)

        # 中：预览
        center = QWidget()
        c_lay = QVBoxLayout(center)
        c_lay.setContentsMargins(4, 0, 4, 0)
        c_lay.setSpacing(4)
        self.preview_title = QLabel("画图工作台")
        theme.style(self.preview_title,
                    lambda t: f"color: {t['TEXT']}; font-size: 15px;"
                              " font-weight: 600;")
        # 长文件名/长提示词不参与最小宽度：否则窗口 < ~1230px 时，
        # 切到画图工作台会把主窗口硬撑宽（退出后图被拉变形）。
        for lbl in (self.preview_title,):
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored,
                              QSizePolicy.Policy.Preferred)
            lbl.setMinimumWidth(0)
        self.preview_sub = QLabel("")
        self.preview_sub.setWordWrap(True)
        self.preview_sub.setSizePolicy(QSizePolicy.Policy.Ignored,
                                       QSizePolicy.Policy.Preferred)
        self.preview_sub.setMinimumWidth(0)
        theme.hint(self.preview_sub)
        c_lay.addWidget(self.preview_title)
        phead = QHBoxLayout()
        phead.setContentsMargins(0, 0, 0, 0)
        phead.setSpacing(4)
        phead.addWidget(self.preview_sub, 1)
        self.preview_zoom_in_btn = QPushButton("放大")
        self.preview_zoom_out_btn = QPushButton("缩小")
        self.preview_fit_btn = QPushButton("适应")
        for btn, tip in (
                (self.preview_zoom_in_btn, "放大预览（也可在预览区滚轮上滚）"),
                (self.preview_zoom_out_btn, "缩小预览（也可在预览区滚轮下滚）"),
                (self.preview_fit_btn, "恢复适合窗口（也可双击预览区）")):
            btn.setObjectName("draw_preview_nav_btn")
            btn.setToolTip(tip)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            phead.addWidget(btn)
        c_lay.addLayout(phead)
        self.preview = _FigurePreview()
        self.preview.setObjectName("preview")
        self.preview.on_click = (
            lambda scene_pt, pv: self._on_preview_click(scene_pt, pv))
        self.preview.on_probe = (
            lambda scene_pt, pv: self._on_preview_probe(scene_pt, pv))
        self.preview.on_view_changed = self._schedule_preview
        self.preview.on_drag_start = (
            lambda scene_pt, pv: self._on_preview_drag_start(scene_pt, pv))
        self.preview.on_drag_move = (
            lambda scene_pt, pv: self._on_preview_drag_move(scene_pt, pv))
        self.preview.on_drag_end = (
            lambda scene_pt, pv: self._on_preview_drag_end(scene_pt, pv))
        self.preview_zoom_in_btn.clicked.connect(
            lambda: self._preview_zoom_all(1.2))
        self.preview_zoom_out_btn.clicked.connect(
            lambda: self._preview_zoom_all(1 / 1.2))
        self.preview_fit_btn.clicked.connect(self._preview_fit_all)
        self.preview_stack = QStackedWidget()
        self.preview_stack.setObjectName("draw_preview_stack")
        self.preview_stack.addWidget(self.preview)
        self.batch_scroll = QScrollArea()
        self.batch_scroll.setWidgetResizable(True)
        self.batch_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.batch_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.batch_host = QWidget()
        self.batch_grid = QGridLayout(self.batch_host)
        self.batch_grid.setContentsMargins(4, 4, 4, 4)
        self.batch_grid.setSpacing(8)
        self.batch_scroll.setWidget(self.batch_host)
        self.preview_stack.addWidget(self.batch_scroll)
        c_lay.addWidget(self.preview_stack, 1)
        split.addWidget(center)

        # 右：属性
        right = QWidget()
        right.setMinimumWidth(310)
        right.setMaximumWidth(400)
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(4, 0, 0, 0)
        r_lay.setSpacing(4)
        rcap = QLabel("图外观")
        theme.style(rcap, lambda t: f"color: {t['SECTION_TEXT']};"
                                    " font-weight: 600;")
        r_lay.addWidget(rcap)
        # 属性分四页（按常见属性面板思路）：基本 / 样式 / 标注 / 模板。
        # 不把所有控件堆在一列长滚动里；每页内部各自滚动。
        self.props_tabs = QTabWidget()
        self.props_tabs.setObjectName("draw_prop_tabs")
        self.props_tabs.setDocumentMode(True)
        r_lay.addWidget(self.props_tabs, 1)
        split.addWidget(right)

        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([230, 760, 340])
        root.addWidget(split, 1)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.undo_btn = QPushButton("撤销")
        self.undo_btn.setObjectName("draw_undo_btn")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._undo_style)
        self.redo_btn = QPushButton("重做")
        self.redo_btn.setObjectName("draw_redo_btn")
        self.redo_btn.setEnabled(False)
        self.redo_btn.clicked.connect(self._redo_style)
        undo_txt = QKeySequence(QKeySequence.StandardKey.Undo).toString(
            QKeySequence.SequenceFormat.NativeText)
        redo_txt = QKeySequence(QKeySequence.StandardKey.Redo).toString(
            QKeySequence.SequenceFormat.NativeText)
        self.undo_btn.setToolTip(f"撤销上一步外观修改（{undo_txt}）")
        self.redo_btn.setToolTip(f"重做被撤销的外观修改（{redo_txt}）")
        self.reset_btn = QPushButton("恢复默认")
        self.reset_btn.setObjectName("draw_reset_btn")
        self.reset_btn.setToolTip("把这幅图的标题/轴/边距和外观显示项恢复默认")
        self.reset_btn.clicked.connect(self._reset_current)
        self.status_label = QLabel("")
        theme.hint(self.status_label)
        self.collage_btn = QPushButton("拼图…")
        self.collage_btn.setObjectName("draw_collage_btn")
        self.collage_btn.setToolTip("把选中的多张图拼成一个多子图版面并导出")
        self.collage_btn.clicked.connect(self._open_collage_dialog)
        self.batch_btn = QPushButton("批量导出…")
        self.batch_btn.setObjectName("draw_batch_btn")
        self.batch_btn.setToolTip("把当前列表里的图按同一格式/DPI 一次导出到文件夹")
        self.batch_btn.clicked.connect(self._batch_export)
        self.copy_btn = QPushButton("复制到剪贴板")
        self.copy_btn.setObjectName("draw_copy_btn")
        self.copy_btn.setToolTip("把当前图按 200 dpi 复制成图片，可直接粘贴到文档/PPT")
        self.copy_btn.clicked.connect(self._copy_current)
        self.export_btn = QPushButton("导出图片…")
        self.export_btn.setObjectName("draw_export_btn")
        theme.style_save_button(self.export_btn)
        self.export_btn.setToolTip("导出当前图（PNG/TIF/PDF/SVG）")
        self.export_btn.clicked.connect(self._export_current)
        self.return_btn = QPushButton("返回分析")
        self.return_btn.setObjectName("draw_return_btn")
        self.return_btn.setToolTip("退出画图工作台，回到分析界面")
        self.return_btn.clicked.connect(self._exit_workbench)
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.redo_btn)
        bar.addWidget(self.reset_btn)
        bar.addWidget(self.status_label, 1)
        bar.addWidget(self.collage_btn)
        bar.addWidget(self.batch_btn)
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.export_btn)
        bar.addWidget(self.return_btn)
        root.addLayout(bar)

        # 标准撤销/重做快捷键（只在焦点在工作台里时生效，不影响分析界面）
        for seq, slot in ((QKeySequence.StandardKey.Undo, self._undo_style),
                          (QKeySequence.StandardKey.Redo, self._redo_style)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)
            if not hasattr(self, "_style_shortcuts"):
                self._style_shortcuts = []
            self._style_shortcuts.append(sc)

    # ── 文档列表与选择 ────────────────────────────────────────────
    def _doc_type(self, key: str):
        """同一类型才允许批量改：面板按视图类型；转过来的外部图按源区分。"""
        if key in self._doc_types:
            return self._doc_types[key]
        if key in self._external:
            return f"external:{key}"
        return str(key).split("|", 1)[0] if key in self.window.plot_docks else None

    def _find_item(self, key: str):
        return getattr(self, "_doc_items", {}).get(key)

    def _restore_selection(self, keys) -> None:
        want = set(keys or [])
        self.list.blockSignals(True)
        self.list.clearSelection()
        chosen = None
        for key, it in self._doc_items.items():
            if key in want:
                if key == self._current_key:
                    chosen = it
                elif chosen is None:
                    chosen = it
        if chosen is not None:
            # setCurrentItem 会改选中项：先设当前项，再把整批 wanted 选上
            self.list.setCurrentItem(chosen)
        for key, it in self._doc_items.items():
            if key in want:
                it.setSelected(True)
        self.list.blockSignals(False)

    def _discover_external_documents(self) -> None:
        """把已存在的精修/物相/原位工作台图自动收进「自己转过来的」组。

        「所有生成过的图都能在画图里找到」：用户不用先到精修/物相/原位
        点一次 [画图工作台…]；只要那个工作台已经开过并有内容，就自动
        注册成可选的转入图。全部包 try/except：工作台结构变化不影响主流程。
        """
        def _has_content(fig) -> bool:
            if fig is None:
                return False
            try:
                for ax in fig.axes:
                    if (len(getattr(ax, "lines", ())) > 0
                            or len(getattr(ax, "images", ())) > 0
                            or len(getattr(ax, "patches", ())) > 0
                            or len(getattr(ax, "collections", ())) > 0):
                        return True
            except Exception:                      # noqa: BLE001
                return False
            return False

        # 精修图
        try:
            ed = getattr(self.window, "refine_editor", None)
            if (ed is not None and "external:refine" not in self._external
                    and _has_content(getattr(ed, "fig", None))):
                def _apply_refine(opts, e=ed):
                    e._appearance = dict(opts or {})
                    mode = "log" if opts.get("ylog") else "linear"
                    combo = getattr(e, "yscale_combo", None)
                    if combo is not None:
                        idx = combo.findData(mode)
                        combo.blockSignals(True)
                        combo.setCurrentIndex(max(0, idx))
                        combo.blockSignals(False)
                    try:
                        if getattr(e, "result", None) is not None:
                            e._draw(e.result)
                        else:
                            e._draw_observed()
                    except Exception:              # noqa: BLE001
                        pass
                    status = getattr(e, "_set_status", None)
                    if callable(status):
                        status("图外观已应用（导出也用这套外观）")

                self.register_external(
                    "external:refine", "精修图",
                    lambda e=ed: getattr(e, "fig", None),
                    lambda e=ed: dict(getattr(e, "_appearance", {}) or {}),
                    _apply_refine, "精修工作台图",
                    render_copy=lambda style, e=ed: (
                        e.render_copy_for_workbench(style)))

                def _apply_weight(opts, e=ed):
                    e._weight_appearance = dict(opts or {})
                    try:
                        e._fill_summary(getattr(e, "result", None))
                    except Exception:              # noqa: BLE001
                        pass
                    status = getattr(e, "_set_status", None)
                    if callable(status):
                        status("相分数条外观已应用")

                if _has_content(getattr(ed, "weight_fig", None)):
                    self.register_external(
                        "external:refine:weight", "精修图 · 相分数",
                        lambda e=ed: getattr(e, "weight_fig", None),
                        lambda e=ed: dict(
                            getattr(e, "_weight_appearance", {}) or {}),
                        _apply_weight, "精修工作台图")
        except Exception:                          # noqa: BLE001
            pass

        # 物相筛选图
        try:
            ed = getattr(self.window, "phase_editor", None)
            if (ed is not None and "external:phase" not in self._external
                    and getattr(ed, "curve", None) is not None
                    and _has_content(getattr(ed, "fig", None))):
                def _apply_phase(opts, e=ed):
                    e._appearance = dict(opts or {})
                    try:
                        e._draw_selected()
                    except Exception:              # noqa: BLE001
                        pass
                    status = getattr(e, "_set_status", None)
                    if callable(status):
                        status("图外观已应用（导出也用这套外观）")

                self.register_external(
                    "external:phase", "物相筛选图",
                    lambda e=ed: getattr(e, "fig", None),
                    lambda e=ed: dict(getattr(e, "_appearance", {}) or {}),
                    _apply_phase, "物相工作台图",
                    render_copy=lambda style, e=ed: (
                        e.render_copy_for_workbench(style)))
        except Exception:                          # noqa: BLE001
            pass

        # 序列批处理五个视图
        try:
            ed = getattr(self.window, "insitu_editor", None)
            if ed is not None:
                attrs = ("fig", "summary_fig", "fit_fig", "mi_fig",
                         "structure_fig")
                redraws = ("_draw_trends", "_draw_summary", "_draw_fit",
                           "_draw_model_independent", "_draw_structure")
                fallback = ("趋势", "汇总", "单帧拟合", "峰强跟踪", "结构")
                tabs = getattr(ed, "view_tabs", None)
                apps = getattr(ed, "_appearances", None)
                for i, attr in enumerate(attrs):
                    key = f"external:insitu:{i}"
                    fig = getattr(ed, attr, None)
                    if key in self._external or not _has_content(fig):
                        continue
                    try:
                        tab = tabs.tabText(i) if tabs is not None else ""
                    except Exception:              # noqa: BLE001
                        tab = ""
                    title = f"序列批处理 · {tab or fallback[i]}"

                    def _fig(e=ed, a=attr):
                        return getattr(e, a, None)

                    def _get_opts(e=ed, idx=i):
                        all_apps = getattr(e, "_appearances", None) or []
                        try:
                            return dict(all_apps[idx] or {})
                        except Exception:          # noqa: BLE001
                            return {}

                    def _apply(opts, e=ed, idx=i):
                        all_apps = getattr(e, "_appearances", None)
                        if all_apps is not None and 0 <= idx < len(all_apps):
                            all_apps[idx] = dict(opts or {})
                        fn = getattr(e, redraws[idx], None)
                        if callable(fn):
                            try:
                                fn()
                            except Exception:      # noqa: BLE001
                                pass
                        status = getattr(e, "_set_status", None)
                        if callable(status):
                            status("图外观已应用（导出当前图也用这套外观）")

                    self.register_external(
                        key, title, _fig, _get_opts, _apply,
                        "序列批处理工作台图")
        except Exception:                          # noqa: BLE001
            pass

        # 校准面板图（带 [保存图片…]，不进 plot_docks）
        try:
            calib_dock = getattr(self.window, "calib_dock", None)
            fig = (getattr(_content(calib_dock), "figure", None)
                   if calib_dock is not None else None)
            if fig is None:
                # 进入画图会先退出校准并关闭面板（关闭即遗忘）；用退出前
                # 留下的独立快照，保证从校准图铅笔/顶部[画图]进来有图可编。
                fig = getattr(self.window, "_calib_draw_fig", None)
            if fig is not None and "external:calib" not in self._external:
                if _has_content(fig):
                    def _apply_calib(opts, w=self.window):
                        w.calib_appearance = dict(opts or {})
                        try:
                            from xrd_toolkit.gui.calib_panel_draw import (
                                _redraw_calib)
                            _redraw_calib(w)
                        except Exception:          # noqa: BLE001
                            pass
                        status = getattr(w, "status_text", None)
                        if status is not None and hasattr(status, "setText"):
                            try:
                                status.setText("校准图外观已应用")
                            except Exception:      # noqa: BLE001
                                pass

                    def _calib_fig(w=self.window):
                        cd = getattr(w, "calib_dock", None)
                        if cd is not None:
                            live = getattr(_content(cd), "figure", None)
                            if live is not None:
                                return live
                        return getattr(w, "_calib_draw_fig", None)

                    def _calib_opts(w=self.window):
                        apps = getattr(w, "calib_appearance", None)
                        if isinstance(apps, dict) and apps:
                            return dict(apps)
                        snap = getattr(w, "_calib_draw_appearance", None)
                        return dict(snap or {})

                    self.register_external(
                        "external:calib", "校准图",
                        _calib_fig, _calib_opts,
                        _apply_calib, "校准面板图")
                    self._external["external:calib"]["view"] = "2D"
        except Exception:                          # noqa: BLE001
            pass

        # 掩膜画布图（带 [保存图片…]）
        try:
            med = getattr(self.window, "mask_editor", None)
            if (med is not None and "external:mask" not in self._external
                    and getattr(med, "image", None) is not None):
                fig = getattr(med, "fig", None)
                if _has_content(fig):
                    def _apply_mask(opts, e=med):
                        e._figure_appearance = dict(opts or {})
                        e._apply_figure_appearance()
                        try:
                            e.canvas.draw_idle()
                        except Exception:      # noqa: BLE001
                            pass

                    self.register_external(
                        "external:mask", "掩膜图",
                        lambda e=med: getattr(e, "fig", None),
                        lambda e=med: dict(
                            getattr(e, "_figure_appearance", {}) or {}),
                        _apply_mask, "掩膜画布图")
                    self._external["external:mask"]["view"] = "2D"
        except Exception:                          # noqa: BLE001
            pass

        # W-H 预览弹窗图（带 [保存图片…]）
        try:
            dlg = getattr(self.window, "_wh_dialog", None)
            if (dlg is not None and "external:wh" not in self._external
                    and _has_content(getattr(dlg, "_fig", None))):
                def _apply_wh(opts, d=dlg):
                    d._wh_appearance = dict(opts or {})
                    try:
                        from xrd_toolkit.gui.figure_appearance import (
                            apply_figure_appearance)
                        fig = getattr(d, "_fig", None)
                        if fig is not None:
                            apply_figure_appearance(fig, d._wh_appearance)
                            fig.canvas.draw_idle()
                    except Exception:          # noqa: BLE001
                        pass

                self.register_external(
                    "external:wh", "W-H 图",
                    lambda d=dlg: getattr(d, "_fig", None),
                    lambda d=dlg: dict(
                        getattr(d, "_wh_appearance", {}) or {}),
                    _apply_wh, "W-H 预览图")
        except Exception:                          # noqa: BLE001
            pass

    def refresh_documents(self, select_key: str | None = None,
                          transfer_key: str | None = None) -> None:
        if transfer_key and transfer_key in self.window.plot_docks:
            self._transferred_panel_keys.add(str(transfer_key))
        self._transferred_panel_keys &= set(self.window.plot_docks)
        self._discover_external_documents()
        # 清理已关闭图的工作副本；未修改过的副本跟随源图刷新
        valid_keys = set(self.window.plot_docks) | set(self._external)
        for hkey, host in list(self._work_hosts.items()):
            if hkey not in valid_keys:
                self._work_hosts.pop(hkey, None)
                try:
                    self.window._workbench_modified_panel_keys.discard(hkey)
                except Exception:                  # noqa: BLE001
                    pass
                continue
            if not getattr(host, "modified", False):
                try:
                    host.refresh_base()
                    host.rebuild()
                except Exception:                  # noqa: BLE001
                    pass
        panel_docs, sent_panel_docs, external_docs = [], [], []
        self._doc_types = {}
        self._doc_groups = {}
        for key, dock in list(self.window.plot_docks.items()):
            if dock is None:
                continue
            content = _content(dock)
            if content is None or getattr(content, "figure", None) is None:
                continue
            title = (dock.windowTitle() or getattr(dock, "panel_display", "")
                     or key)
            if str(key) in self._transferred_panel_keys:
                sent_panel_docs.append((key, str(title)))
                self._doc_groups[key] = "sent"
            else:
                panel_docs.append((key, str(title)))
                self._doc_groups[key] = "default"
            self._doc_types[key] = str(key).split("|", 1)[0]
        for key, doc in self._external.items():
            external_docs.append((key, str(doc.get("title") or key)))
            self._doc_types[key] = f"external:{key}"
            self._doc_groups[key] = "sent"
        # 转入图优先排在上面，生成图在下面
        docs = external_docs + sent_panel_docs + panel_docs
        self._docs = docs
        target = select_key or self._current_key
        keys = [k for k, _ in docs]
        if target not in keys:
            target = getattr(self.window, "focus_panel", None)
        if target not in keys and keys:
            target = keys[0]
        self._syncing = True
        self.list.blockSignals(True)
        self.list.clear()
        self._doc_items = {}
        group_color = QColor(theme.tokens()["SECTION_TEXT"])

        def _group(title: str, count: int, tip: str):
            node = QTreeWidgetItem([f"{title} ({count})"])
            node.setFlags(Qt.ItemFlag.ItemIsEnabled)
            node.setData(0, Qt.ItemDataRole.UserRole, None)
            font = node.font(0)
            font.setBold(True)
            node.setFont(0, font)
            node.setForeground(0, group_color)
            node.setToolTip(0, tip)
            self.list.addTopLevelItem(node)
            return node

        def _item(parent, key: str, title: str) -> None:
            it = QTreeWidgetItem([title])
            it.setData(0, Qt.ItemDataRole.UserRole, key)
            if self._doc_groups.get(key) == "sent":
                if key in self.window.plot_docks:
                    it.setToolTip(0, f"转入图（面板工具栏） · {key}")
                else:
                    it.setToolTip(0, f"转入图（其他工作台） · {key}")
            else:
                it.setToolTip(
                    0, f"生成图（当前会话） · 类型："
                       f"{self._doc_types.get(key, '')} · {key}")
            parent.addChild(it)
            self._doc_items[key] = it

        ext_group = _group(
            "转入图", len(external_docs) + len(sent_panel_docs),
            "从精修 / 物相 / 序列批处理或面板工具栏 [画图] 转入的图（优先显示）")
        gen_group = _group(
            "生成图", len(panel_docs),
            "当前会话已生成的图面板")
        for key, title in external_docs:
            _item(ext_group, key, title)
        for key, title in sent_panel_docs:
            _item(ext_group, key, title)
        for key, title in panel_docs:
            _item(gen_group, key, title)
        self.list.expandAll()
        self.list.blockSignals(False)
        self._syncing = False
        if target in keys:
            self._valid_selection_keys = [target]
            self._restore_selection([target])
            self._select_key(target)
        else:
            self._current_key = None
            self._valid_selection_keys = []
            self._show_empty_state()
        self._update_batch_label()
        self._update_buttons()

    def _selected_keys(self):
        keys = []
        for it in self.list.selectedItems():
            key = it.data(0, Qt.ItemDataRole.UserRole)
            if key and key not in keys:
                keys.append(str(key))
        return keys

    def _on_selection_changed(self) -> None:
        if self._syncing:
            return
        keys = self._selected_keys()
        if not keys:
            return
        types = {self._doc_type(k) for k in keys}
        if len(types) > 1:
            # 不同类型不能一起批量改：退回上一次合法的同类选择
            self._restore_selection(self._valid_selection_keys)
            self.status_label.setText(
                "批量修改只能同时选同类型的图（不同类型不能一起改）")
            return
        self._valid_selection_keys = list(keys)
        cur = self.list.currentItem()
        cur_key = (cur.data(0, Qt.ItemDataRole.UserRole)
                   if cur is not None else None)
        primary = cur_key if cur_key in keys else keys[0]
        if primary != self._current_key:
            self._select_key(primary)
        else:
            self._update_batch_label()
            self._render_preview()

    def _select_all_same_type(self) -> None:
        key = self._current_key
        if key is None:
            return
        typ = self._doc_type(key)
        keys = [k for k, _ in self._docs if self._doc_type(k) == typ]
        if typ is None or not keys:
            return
        self._valid_selection_keys = keys
        self._restore_selection(keys)
        self._update_batch_label()
        self._render_preview()
        self.status_label.setText(
            f"已选中 {len(keys)} 张同类型图（{typ}），可批量修改样式")

    def _select_only_current(self) -> None:
        if self._current_key is None:
            return
        self._valid_selection_keys = [self._current_key]
        self._restore_selection([self._current_key])
        self._update_batch_label()
        self._render_preview()

    def _update_batch_label(self) -> None:
        keys = [k for k in getattr(self, "_valid_selection_keys", ())
                if k in self._doc_types]
        if len(keys) > 1:
            typ = self._doc_type(keys[0])
            self.batch_label.setText(
                f"批量编辑：{len(keys)} 张同类图（{typ}）——改动会同时应用")
            self.batch_label.setToolTip(
                "当前多选的图都是同一类型；右侧样式/显示改动会同步到全部选中图")
            self.preview_title.setText(f"批量编辑 · {len(keys)} 张 {typ} 图")
            self.preview_sub.setText(
                "中间同时显示全部选中的图；右侧改动会同步应用到它们"
                "（可滚轮缩放/拖动，上方按钮同步缩放）")
        else:
            self.batch_label.setText("")
            ext = self._current_external()
            if ext is not None:
                self.preview_title.setText(
                    str(ext.get("title") or self._current_key or ""))
                self.preview_sub.setText(
                    f"{ext.get('view_label', '工作台图')} · "
                    "右侧修改即时生效；仅改画图副本")
            else:
                dock = self._current_dock()
                if dock is not None and self._current_key is not None:
                    view = str(self._current_key).split("|", 1)[0]
                    title = (dock.windowTitle()
                             or getattr(dock, "panel_display", "")
                             or self._current_key)
                    self.preview_title.setText(str(title))
                    self.preview_sub.setText(
                        f"{_VIEW_NAMES.get(view, view)} · 右侧修改即时生效；"
                        "仅改画图副本、不回写源图 · 预览可滚轮缩放/拖动/双击复位")
        only_btn = getattr(self, "select_only_btn", None)
        if only_btn is not None:
            only_btn.setEnabled(len(keys) > 1)
        same_btn = getattr(self, "select_same_btn", None)
        if same_btn is not None:
            same_btn.setEnabled(self._current_key is not None)

    def _batch_pairs(self):
        """当前参与编辑的面板（多选同类型时按选择；外部图不参与批量）。"""
        keys = [k for k in getattr(self, "_valid_selection_keys", ())
                if k in self.window.plot_docks]
        if len(keys) <= 1:
            dock = self._current_dock()
            return [(self._current_key, dock)] if dock is not None else []
        types = {self._doc_type(k) for k in keys}
        if len(types) > 1:
            dock = self._current_dock()
            return [(self._current_key, dock)] if dock is not None else []
        # 当前编辑对象排第一，其余按列表顺序
        cur = self._current_key
        ordered = ([cur] if cur in keys else []) + [k for k in keys
                                                     if k != cur]
        out = []
        for k in ordered:
            if self.window.plot_docks.get(k) is None:
                continue
            host = self._work_host(k)
            if host is not None:
                out.append((k, host))
        return out

    def _update_buttons(self) -> None:
        ok = self._current_key is not None and (
            self.window.plot_docks.get(self._current_key) is not None
            or self._current_key in self._external)
        self.reset_btn.setEnabled(ok)
        self.batch_btn.setEnabled(bool(self._docs))
        self.collage_btn.setEnabled(bool(self._docs))
        self.copy_btn.setEnabled(ok)
        self.export_btn.setEnabled(ok)
        self.return_btn.setEnabled(True)
        self._update_history_buttons()
        self._update_batch_label()

    def _show_empty_state(self) -> None:
        self._cancel_inline_edit()
        # 刚改完样式排队的预览重绘要停掉：否则空态文案会被稍后的
        # _render_preview（当前无图）覆写成「这张图还没有可预览的画布」。
        for attr in ("_preview_timer", "_apply_timer"):
            timer = getattr(self, attr, None)
            if timer is not None:
                timer.stop()
        self._style_undo = []
        self._style_redo = []
        self._style_baseline = None
        self._valid_selection_keys = []
        self._clear_property_widget()
        self.preview_title.setText("画图工作台")
        self.preview_sub.setText("还没有打开的图")
        self.preview.clear(
            "还没有可以修改的图。\n\n"
            "先在分析界面出图（1D / 2D / 剖面 / 瀑布 / 对比 / 热图），\n"
            "再回到画图工作台选图、修改和导出。")
        self.status_label.setText("")

    def _current_dock(self):
        if self._current_key is None:
            return None
        return self._work_host(self._current_key)

    def _host_for_key(self, key):
        if key is None:
            return None
        return self._work_host(key)

    def _work_host(self, key):
        """取得该图的画图独立副本宿主（懒创建；不改动源图）。"""
        if key is None:
            return None
        key = str(key)
        if key in self.window.plot_docks:
            src = self.window.plot_docks.get(key)
            if src is None:
                return None
            host = self._work_hosts.get(key)
            if host is None or isinstance(host, _ExternalStyleProxy):
                host = _WorkPanelHost(self.window, key, src)
                self._work_hosts[key] = host
            return host
        host = self._hosts_external(key)
        if host is not None:
            self._work_hosts[key] = host
        return host

    def _hosts_external(self, key):
        ext = self._external.get(key)
        if ext is None:
            return None
        proxy = ext.get("_proxy")
        if proxy is None:
            proxy = _ExternalStyleProxy(self.window, key, ext)
            ext["_proxy"] = proxy
        return proxy

    def _external_proxy(self, key):
        return self._hosts_external(key)

    def _mark_modified(self, host) -> None:
        """记录该图画图副本已被修改 → 源面板不再进入分析输入。"""
        if host is None:
            return
        try:
            host.modified = True
        except Exception:                          # noqa: BLE001
            pass
        key = getattr(host, "key", None)
        if key is not None and key in self.window.plot_docks:
            try:
                self.window._workbench_modified_panel_keys.add(key)
            except Exception:                      # noqa: BLE001
                pass

    def _rebuild_work_host(self, host) -> None:
        if host is None:
            return
        try:
            host.rebuild()
        except Exception:                          # noqa: BLE001
            pass
        self._mark_modified(host)

    def _current_external(self):
        if self._current_key is None:
            return None
        return self._external.get(self._current_key)

    def _current_figure(self):
        dock = self._current_dock()
        if dock is None:
            return None
        return getattr(_content(dock), "figure", None)

    def register_external(self, key: str, title: str,
                          figure_getter, get_opts, apply_opts,
                          view_label: str = "工作台图",
                          render_copy=None) -> None:
        """登记一张外部工作台图（精修/物相/原位等）供画图工作台编辑。

        外部图在画图工作台里只编辑独立副本：读取初始外观后不再调用
        apply_opts 回写宿主（精修/物相/原位等原图保持原样）。
        """
        key_s = str(key)
        existing = self._external.get(key_s)
        if existing is not None:
            # 同一张转入图再次登记：保留画图副本里已经改过的样式/标注，
            # 只更新回调与标题，避免再次点 [画图工作台…] 时丢失编辑。
            existing["title"] = str(title)
            existing["figure_getter"] = figure_getter
            existing["get_opts"] = get_opts
            existing["apply_opts"] = apply_opts
            existing["view_label"] = str(view_label)
            if render_copy is not None:
                existing["render_copy"] = render_copy
            return
        try:
            init_opts = dict(get_opts() or {})
        except Exception:                          # noqa: BLE001
            init_opts = {}
        init_style = init_opts.get("figure_style")
        style = (deepcopy(init_style) if isinstance(init_style, dict)
                 else deepcopy(default_style()))
        overrides = {}
        for ok in ("title", "xlabel", "ylabel", "ylog", "grid"):
            if ok in init_opts:
                overrides[ok] = init_opts[ok]
        self._external[key_s] = {
            "title": str(title), "figure_getter": figure_getter,
            "get_opts": get_opts, "apply_opts": apply_opts,
            "view_label": str(view_label), "style": style,
            "overrides": overrides,
            "margins": init_opts.get("margins"),
            "view": "1D",
        }
        if render_copy is not None:
            self._external[key_s]["render_copy"] = render_copy

    def _get_current_axes_and_fig(self):
        dock = self._current_dock()
        if dock is None:
            return None, None
        content = _content(dock)
        return _first_axes(content), getattr(content, "figure", None)

    def _select_key(self, key: str) -> None:
        self._cancel_inline_edit()
        self._selected_edit = None
        self._drag_state = None
        self.preview.clear_selection_overlay()
        self._apply_timer.stop()
        self._preview_timer.stop()
        self._current_key = key
        self._style_undo = []
        self._style_redo = []
        self._style_baseline = None
        ext = self._external.get(key)
        if ext is not None:
            host = self._work_host(key)
            if host is None:
                self._show_empty_state()
                return
            if not getattr(host, "modified", False):
                try:
                    host.refresh_base()
                    host.rebuild()
                except Exception:                  # noqa: BLE001
                    pass
            self.preview_title.setText(str(ext.get("title") or key))
            self.preview_sub.setText(
                f"{ext.get('view_label', '工作台图')} · 右侧修改即时生效；"
                "仅改画图副本、不回写源图 · 预览可滚轮缩放/拖动/双击复位")
            self.preview.reset_view()
            self._style_baseline = deepcopy(get_style(host))
            self._build_properties(host, key)
            self._render_preview()
            self.status_label.setText("")
            self._update_buttons()
            return
        dock = self._work_host(key)
        if dock is None:
            self._show_empty_state()
            return
        view = key.split("|", 1)[0]
        title = dock.windowTitle() or getattr(dock, "panel_display", key)
        self.preview_title.setText(str(title))
        self.preview_sub.setText(
            f"{_VIEW_NAMES.get(view, view)} · 右侧修改即时生效；"
            "仅改画图副本、不回写源图 · 预览可滚轮缩放/拖动/双击复位")
        self.preview.reset_view()
        self._style_baseline = deepcopy(get_style(dock))
        self._build_properties(dock, key)
        self._render_preview()
        self.status_label.setText("")
        self._update_buttons()

    # ── 属性面板 ──────────────────────────────────────────────────
    def _clear_property_widget(self) -> None:
        try:
            self._clear_prop_highlight()
        except Exception:                          # noqa: BLE001
            pass
        while self.props_tabs.count():
            w = self.props_tabs.widget(0)
            self.props_tabs.removeTab(0)
            if w is not None:
                w.deleteLater()
        self._fields = {}

    def _new_prop_tab(self, title: str, tooltip: str = ""):
        """新建一个属性页（可滚动）并返回页内竖排布局。"""
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(4, 6, 4, 4)
        lay.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(host)
        idx = self.props_tabs.addTab(scroll, title)
        if tooltip:
            self.props_tabs.setTabToolTip(idx, tooltip)
        return lay

    # ── 文字方向 / 反转（标题、轴标签、标注文字框、峰位/hkl）────────
    @staticmethod
    def _row_with_button(edit, btn):
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(edit, 1)
        lay.addWidget(btn)
        return row

    def _set_direction_combo(self, combo, value, default: float = 0.0) -> None:
        deg = _norm_rot(value, default)
        deg_val = _clean_rot(deg, default)
        idx = combo.findData(deg_val)
        if idx < 0:
            for i in range(combo.count()):
                try:
                    if abs(float(combo.itemData(i)) - deg) < 1e-6:
                        idx = i
                        break
                except (TypeError, ValueError):
                    continue
        if idx < 0:
            combo.addItem(f"自定义（{deg:g}°）", deg_val)
            idx = combo.count() - 1
        combo.blockSignals(True)
        combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    @staticmethod
    def _direction_deg(combo, default: float = 0.0) -> float:
        if combo is None:
            return _norm_rot(default, default)
        return _norm_rot(combo.currentData(), default)

    def _axis_direction_button(self, kind: str, label: str,
                               default: float):
        dock = self._current_dock()
        style = get_style(dock) if dock is not None else {}
        key = f"{kind}_rotation"
        val = style.get(key)
        checked = (val is not None and abs(
            _norm_rot(val, default) - ((default + 180.0) % 360.0)) < 1e-6)
        btn = QPushButton("反转方向")
        btn.setObjectName(f"draw_{kind}_rot_btn")
        btn.setCheckable(True)
        btn.setChecked(bool(checked))
        btn.setToolTip(f"把{label}旋转 180°，再点一次恢复原方向")
        btn.toggled.connect(
            lambda on, k=kind, d=default:
            self._on_axis_text_rotation_toggled(k, d, on))
        return btn

    def _on_axis_text_rotation_toggled(self, kind: str, default: float,
                                       checked: bool) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        key = f"{kind}_rotation"
        labels = {"title": "标题", "xlabel": "X 轴标签",
                  "ylabel": "Y 轴标签"}
        deg = _clean_rot((default + 180.0) % 360.0 if checked else default,
                         default)
        get_style(dock)[key] = deg
        self._apply_style()
        name = labels.get(kind, "文字")
        self.status_label.setText(
            (f"已反转{name}方向" if checked else f"已恢复{name}方向")
            + f"（{deg:g}°）")

    def _annotation_direction_widget(self, kind: str, value=0.0,
                                     default: float = 0.0):
        combo = QComboBox()
        combo.setObjectName(f"draw_{kind}_dir")
        for label, deg in _DIRECTION_PRESETS:
            combo.addItem(label, deg)
        combo.setToolTip("文字方向：正常横排 / 反转 180° / 竖排 90° / "
                         "竖排反向 270°；选中列表项时立即生效")
        self._set_direction_combo(combo, value, default)
        btn = QPushButton("反转方向")
        btn.setObjectName(f"draw_{kind}_flip")
        btn.setToolTip("把当前文字旋转 180°：横排读向反转，竖排上下读向互换")
        combo.currentIndexChanged.connect(
            lambda _i, k=kind: self._apply_annotation_dir(k))
        btn.clicked.connect(
            lambda _c=False, k=kind: self._flip_annotation_dir(k))
        return combo, btn, self._row_with_button(combo, btn)

    def _flip_annotation_dir(self, kind: str) -> None:
        if self._syncing:
            return
        combo = self._fields.get(f"{kind}_dir")
        if combo is None:
            return
        cur = self._direction_deg(combo, 0.0)
        self._set_direction_combo(combo, cur + 180.0, 0.0)
        self._apply_annotation_dir(kind)

    def set_annotation_rotation(self, kind: str, index: int, rot) -> None:
        """设置某条标注文字的朝向（度）；只改画图副本。"""
        keys = {"text": "texts", "ref": "ref_lines",
                "arrow": "arrows", "box": "boxes"}
        style_key = keys.get(kind)
        if style_key is None:
            return
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        items = list(style.get(style_key) or [])
        if not (0 <= int(index) < len(items)):
            return
        item = items[int(index)]
        if not isinstance(item, dict):
            return
        new = dict(item)
        new["rot"] = _clean_rot(rot)
        items[int(index)] = new
        style[style_key] = items
        self._apply_style()

    def _apply_annotation_dir(self, kind: str) -> None:
        if self._syncing:
            return
        f = self._fields
        combo = f.get(f"{kind}_dir")
        if combo is None:
            return
        rot = self._direction_deg(combo, 0.0)
        listw = f.get(f"{kind}_list")
        row = listw.currentRow() if listw is not None else -1
        labels = {"text": "文字标注", "ref": "参考线标签",
                  "arrow": "箭头文字", "box": "矩形框文字"}
        if row >= 0:
            self.set_annotation_rotation(kind, row, rot)
            self.status_label.setText(
                f"已更新{labels.get(kind, '文字')}方向：{combo.currentText()}")
        else:
            self.status_label.setText(
                f"新{labels.get(kind, '文字')}方向：{combo.currentText()}")

    def _global_direction_widget(self, style_key: str, obj_name: str,
                                 value, default: float = 90.0):
        combo = QComboBox()
        combo.setObjectName(obj_name + "_dir")
        for label, deg in _DIRECTION_PRESETS:
            combo.addItem(label, deg)
        combo.setToolTip("文字方向：正常横排 / 反转 180° / 竖排 90° / "
                         "竖排反向 270°")
        self._set_direction_combo(combo, value, default)
        btn = QPushButton("反转方向")
        btn.setObjectName(obj_name + "_flip")
        btn.setToolTip("把标注旋转 180°：竖排上下读向互换，横排读向反转")

        def _changed(*_args):
            if self._syncing:
                return
            dock = self._current_dock()
            if dock is None:
                return
            rot = _clean_rot(combo.currentData(), default)
            get_style(dock)[style_key] = rot
            self._apply_style()
            self.status_label.setText(
                f"已更新文字方向：{combo.currentText()}")

        def _flip(*_args):
            if self._syncing:
                return
            cur = self._direction_deg(combo, default)
            self._set_direction_combo(combo, cur + 180.0, default)
            _changed()

        combo.currentIndexChanged.connect(_changed)
        btn.clicked.connect(_flip)
        return combo, btn, self._row_with_button(combo, btn)

    def _build_properties(self, dock, key: str) -> None:
        content = _content(dock)
        ax = _first_axes(content)
        fig = getattr(content, "figure", None)
        if ax is None or fig is None:
            self._clear_property_widget()
            return
        is_ext = key in self._external
        if is_ext:
            view = str(getattr(dock, "panel_key", "1D")
                       or "1D").split("|", 1)[0]
        else:
            view = key.split("|", 1)[0]
        prev_tab = (self.props_tabs.currentIndex()
                    if self.props_tabs.count() else 0)
        self._clear_property_widget()
        self._syncing = True
        try:
            self._fields = {}
            self._series_lines = []
            # 四个属性页（常见属性面板思路）：不做一列长滚动
            lay = self._new_prop_tab(
                "基本", "画布尺寸、字体、标题、坐标轴范围与刻度")
            style_lay = self._new_prop_tab(
                "样式", "曲线样式、图例、色标与当前图类型的外观")
            annot_lay = self._new_prop_tab(
                "标注", "参考线（竖线/横线）和文字标注")
            tpl_lay = self._new_prop_tab(
                "模板", "样式模板：保存当前样式、套用到别的图、删除")

            # 画布尺寸 / 字体（统一样式档案 P1）
            self._build_canvas_font_group(lay, dock, ax, fig)

            # 通用：标题/轴标签/纵轴刻度/边距（原「外观…」对话框内容）
            box = QGroupBox("标题与坐标轴")
            form = QFormLayout(box)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                                   | Qt.AlignmentFlag.AlignVCenter)
            title = QLineEdit(ax.get_title())
            xlabel = QLineEdit(ax.get_xlabel())
            ylabel = QLineEdit(ax.get_ylabel())
            for edit in (title, xlabel, ylabel):
                edit.setCursorPosition(0)
            title_rot_btn = self._axis_direction_button(
                "title", "标题", 0.0)
            xlabel_rot_btn = self._axis_direction_button(
                "xlabel", "X 轴标签", 0.0)
            ylabel_rot_btn = self._axis_direction_button(
                "ylabel", "Y 轴标签", 90.0)
            form.addRow("标题", self._row_with_button(title, title_rot_btn))
            form.addRow("X 轴标签",
                        self._row_with_button(xlabel, xlabel_rot_btn))
            form.addRow("Y 轴标签",
                        self._row_with_button(ylabel, ylabel_rot_btn))
            scale = QComboBox()
            scale.addItem("线性", "linear")
            scale.addItem("对数", "log")
            idx = scale.findData(ax.get_yscale())
            scale.setCurrentIndex(idx if idx >= 0 else 0)
            form.addRow("纵轴刻度", scale)

            def _margin_spin(value):
                spin = QDoubleSpinBox()
                spin.setRange(0.0, 1.0)
                spin.setDecimals(3)
                spin.setSingleStep(0.005)
                spin.setKeyboardTracking(False)
                spin.setValue(float(value))
                return spin

            sp = fig.subplotpars
            margins = {
                "left": _margin_spin(sp.left),
                "bottom": _margin_spin(sp.bottom),
                "right": _margin_spin(sp.right),
                "top": _margin_spin(sp.top),
            }
            form.addRow("左边距", margins["left"])
            form.addRow("下边距", margins["bottom"])
            form.addRow("右边距", margins["right"])
            form.addRow("上边距", margins["top"])
            lay.addWidget(box)
            self._fields.update({
                "title": title, "xlabel": xlabel, "ylabel": ylabel,
                "title_rot_btn": title_rot_btn,
                "xlabel_rot_btn": xlabel_rot_btn,
                "ylabel_rot_btn": ylabel_rot_btn,
                "scale": scale, **margins, "view": view})

            # 坐标轴范围 / 刻度 / 网格 / 线宽（统一样式档案 P1）
            self._build_axes_style_group(lay, dock, ax)
            tip = QLabel("修改即时生效，只写进画图副本、不改源图；"
                         "导出图片请用下方 [导出图片…]。")
            tip.setWordWrap(True)
            theme.hint(tip)
            lay.addWidget(tip)

            # 样式页：先按视图类型放专属外观，再放曲线/图例/色标
            if not is_ext:
                if view == "对比":
                    self._build_compare_group(style_lay, dock)
                elif view == "热图":
                    self._build_heatmap_group(style_lay, dock)
                elif view == "2D":
                    self._build_2d_group(style_lay, dock)
                elif view in ("1D", "剖面"):
                    self._build_family_group(style_lay, dock, "曲线配色")
                elif view == "瀑布":
                    self._build_waterfall_group(style_lay, dock)
            if is_ext and key == "external:phase":
                self._build_phase_group(style_lay, dock)
            if is_ext and key == "external:refine":
                get_style(dock)["hkl_labels"] = None
                self._build_fit_group(style_lay, dock)
            dedicated = is_ext and key in ("external:phase", "external:refine")
            if view in ("1D", "对比", "剖面", "瀑布"):
                if not dedicated:
                    self._build_series_group(style_lay, dock, ax)
                self._build_legend_group(style_lay, dock, ax)
                self._build_inset_group(style_lay, dock, ax)
            if view in ("2D", "热图") and not is_ext:
                self._build_colorbar_group(style_lay, dock)

            # 标注页 / 模板页
            self._build_annotations_groups(annot_lay, dock, ax)
            if view == "1D" and not is_ext:
                self._build_peak_label_group(annot_lay, dock)
            if view == "1D" and not is_ext:
                self._build_hkl_group(annot_lay, dock)
            self._build_span_group(annot_lay, dock, ax)
            self._build_arrow_group(annot_lay, dock, ax)
            self._build_box_group(annot_lay, dock, ax)
            self._build_template_group(tpl_lay, dock)

            for page_lay in (lay, style_lay, annot_lay, tpl_lay):
                page_lay.addStretch(1)
            self.props_tabs.setCurrentIndex(
                min(max(prev_tab, 0), max(0, self.props_tabs.count() - 1)))
        finally:
            self._syncing = False

        # 接线放在填值之后（避免初始化时触发重画/预览）
        title.textChanged.connect(self._schedule_text_apply)
        xlabel.textChanged.connect(self._schedule_text_apply)
        ylabel.textChanged.connect(self._schedule_text_apply)
        title.editingFinished.connect(self._apply_axis_fields)
        xlabel.editingFinished.connect(self._apply_axis_fields)
        ylabel.editingFinished.connect(self._apply_axis_fields)
        scale.currentIndexChanged.connect(
            lambda _i: self._apply_axis_fields())
        for spin in margins.values():
            spin.valueChanged.connect(lambda _v: self._apply_axis_fields())

    # ── 点击图上元素 → 参数栏自动切到对应页/可改区域并高亮 ────────────
    def _clear_prop_highlight(self) -> None:
        """撤掉上一次的控件高亮，恢复原来样式。"""
        try:
            self._prop_highlight_timer.stop()
        except Exception:                          # noqa: BLE001
            pass
        for widget, orig in list(getattr(self, "_prop_highlighted", [])):
            try:
                widget.setStyleSheet(orig)
            except Exception:                      # noqa: BLE001
                pass
        self._prop_highlighted = []

    @staticmethod
    def _prop_highlight_qss(widget, *, strong: bool = True) -> str:
        """给控件做一个醒目的临时边框（不改全局 QSS）。"""
        tokens = theme.tokens()
        accent = tokens.get("ACCENT", "#1d5496")
        soft = tokens.get("ACCENT_SOFT", "#dce8f7")
        cls = None
        for base_name, cls_type in (
                ("QGroupBox", QGroupBox), ("QListWidget", QListWidget),
                ("QComboBox", QComboBox), ("QDoubleSpinBox", QDoubleSpinBox),
                ("QSpinBox", QSpinBox), ("QLineEdit", QLineEdit),
                ("QCheckBox", QCheckBox), ("QPushButton", QPushButton)):
            if isinstance(widget, cls_type):
                cls = base_name
                break
        if cls is None:
            return ""
        if cls == "QGroupBox":
            return (f"QGroupBox {{ border: 2px solid {accent};"
                    " border-radius: 5px; }")
        if cls in ("QLineEdit", "QComboBox", "QListWidget", "QSpinBox",
                   "QDoubleSpinBox"):
            bg = f" background-color: {soft};" if strong else ""
            return (f"{cls} {{ border: 2px solid {accent};"
                    f" border-radius: 4px;{bg} }}")
        return f"{cls} {{ border: 2px solid {accent}; border-radius: 4px; }}"

    def _prop_group_box(self, widget):
        """从控件往上找它所在的 QGroupBox（用于整块高亮）。"""
        p = widget.parentWidget() if widget is not None else None
        while p is not None:
            if isinstance(p, QGroupBox):
                return p
            p = p.parentWidget()
        return None

    @staticmethod
    def _prop_scroll_area(widget):
        from PySide6.QtWidgets import QScrollArea
        p = widget
        while p is not None:
            if isinstance(p, QScrollArea):
                return p
            p = p.parentWidget()
        return None

    def _apply_prop_highlight(self, widget, *, scroll_target=None,
                              group=None) -> None:
        """高亮目标控件（以及所在分组），滚动到可见位置并定时消退。"""
        self._clear_prop_highlight()
        if widget is None:
            return
        targets = []
        if group is None:
            group = self._prop_group_box(widget)
        if group is not None:
            targets.append((group, False))
        targets.append((widget, True))
        for w, strong in targets:
            if w is None or isinstance(w, QGroupBox) and w is group:
                # 分组只描边、不填底色，避免整块发蓝
                qss = self._prop_highlight_qss(w, strong=False)
            else:
                qss = self._prop_highlight_qss(w, strong=strong)
            if not qss:
                continue
            try:
                orig = w.styleSheet()
                w.setStyleSheet((orig + "\n" if orig else "") + qss)
                self._prop_highlighted.append((w, orig))
            except Exception:                      # noqa: BLE001
                pass
        scroll = self._prop_scroll_area(scroll_target or widget)
        if scroll is None:
            scroll = self._prop_scroll_area(widget)
        if scroll is not None:
            target = scroll_target or widget
            try:
                scroll.ensureWidgetVisible(target, 24, 40)
            except Exception:                      # noqa: BLE001
                pass
            # 切页后布局可能还没算完：下一轮事件循环再滚一次，确保被点中的
            # 参数真的滚到视野里（用户"没有显示跳转参数"）。
            def _scroll_later(sa=scroll, tw=target):
                try:
                    sa.ensureWidgetVisible(tw, 24, 40)
                except RuntimeError:
                    pass
            QTimer.singleShot(0, _scroll_later)
        if self._prop_highlighted:
            self._prop_highlight_timer.start(2400)

    def _select_list_row(self, key: str, index=None, *, data_key=None):
        """选中标注列表里的对应行（可按行号或 UserRole 匹配）。"""
        lw = self._fields.get(key)
        if lw is None:
            return None
        row = -1
        try:
            if data_key is not None:
                for i in range(lw.count()):
                    it = lw.item(i)
                    if it is not None and str(
                            it.data(Qt.ItemDataRole.UserRole)) == str(
                                data_key):
                        row = i
                        break
            elif index is not None:
                row = int(index)
            if 0 <= row < lw.count() and lw.currentRow() != row:
                lw.setCurrentRow(row)
        except Exception:                          # noqa: BLE001
            pass
        return lw

    def _focus_property_for_hit(self, hit, *, select: bool = True) -> None:
        """点击图上某个元素后，把右侧参数栏切到该元素对应的页并高亮控件。"""
        if not isinstance(hit, dict):
            return
        try:
            if self.props_tabs.count() <= 0:
                return
        except Exception:                          # noqa: BLE001
            return
        f = self._fields
        kind = str(hit.get("kind") or "")
        tab = None
        target = None
        scroll_target = None
        group = None

        def field(*names):
            for name in names:
                w = f.get(name)
                if w is not None:
                    return w
            return None

        if kind == "axis_text":
            which = str(hit.get("which") or "")
            if which in ("title", "xlabel", "ylabel"):
                tab = 0
                target = field(which, f"{which}_rot_btn")
        elif kind in ("xtick", "ytick"):
            tab = 0
            axis = "x" if kind == "xtick" else "y"
            target = field(f"{axis}_tick_labels", f"{axis}_ticks",
                           "x_tick_labels", "x_ticks")
        elif kind == "legend_label":
            tab = 1
            base = hit.get("legend_base")
            combo = f.get("series_target")
            if select and combo is not None and base:
                self._select_series_target(base)
            target = field("series_label", "series_target", "legend_loc")
            scroll_target = combo if combo is not None else target
        elif kind == "legend_box":
            tab = 1
            target = field("legend_loc", "legend_show",
                           "legend_frame", "series_label")
            scroll_target = target
        elif kind == "colorbar_label":
            tab = 1
            target = field("colorbar_label")
        elif kind == "scale_note":
            tab = 1
            target = field("scale_note", "colorbar_label")
        elif kind == "text":
            tab = 2
            target = field("text_text", "text_list")
            if select:
                scroll_target = self._select_list_row(
                    "text_list", hit.get("index"))
        elif kind in ("ref", "ref_line"):
            tab = 2
            if select:
                scroll_target = self._select_list_row(
                    "ref_list", hit.get("index"))
            target = field("ref_label" if kind == "ref" else "ref_value",
                           "ref_label", "ref_value")
        elif kind == "span_geom":
            tab = 2
            if select:
                scroll_target = self._select_list_row(
                    "span_list", hit.get("index"))
            target = field("span_lo", "span_hi", "span_list")
        elif kind in ("arrow", "arrow_geom"):
            tab = 2
            if select:
                scroll_target = self._select_list_row(
                    "arrow_list", hit.get("index"))
            target = field("arrow_text" if kind == "arrow" else "arrow_x0",
                           "arrow_text", "arrow_x0")
        elif kind in ("box", "box_geom"):
            tab = 2
            if select:
                scroll_target = self._select_list_row(
                    "box_list", hit.get("index"))
            target = field("box_text" if kind == "box" else "box_x",
                           "box_text", "box_x")
        elif kind == "peak_label":
            tab = 2
            pkey = str(hit.get("peak_key") or "")
            if select:
                scroll_target = self._select_list_row(
                    "peak_label_list", data_key=pkey)
            target = field("peak_label_list", "peak_label_mode")
        elif kind == "hkl_label":
            tab = 2
            if select:
                scroll_target = self._select_list_row(
                    "hkl_list", hit.get("index"))
            target = field("hkl_list", "hkl_text")
        elif kind == "phase_curve":
            tab = 1
            target = field("phase_mode", "phase_stack_step",
                           "phase_obs_lw", "series_target")
        elif kind == "series":
            tab = 1
            base = hit.get("series_base")
            combo = f.get("series_target")
            if combo is not None:
                if select and base:
                    self._select_series_target(base)
                target = combo
            else:
                # 物相/精修等专用图没有通用曲线组 → 高亮对应外观控件
                base_l = str(base or "").lower()
                if "phase_mode" in f:
                    target = field("phase_obs_lw", "phase_obs_color",
                                   "phase_mode")
                elif "fit_calc_lw" in f:
                    if "obs" in base_l:
                        target = field("fit_obs_color", "fit_obs_ms")
                    elif "diff" in base_l or "resid" in base_l:
                        target = field("fit_diff_color", "fit_diff_lw")
                    elif "bg" in base_l or "back" in base_l:
                        target = field("fit_bg_color", "fit_bg_lw")
                    else:
                        target = field("fit_calc_lw", "fit_calc_color")
                else:
                    target = field("legend_loc", "legend_show")
            scroll_target = target if scroll_target is None else scroll_target
        else:
            return

        if tab is None or target is None:
            if tab is not None:
                try:
                    self.props_tabs.setCurrentIndex(
                        max(0, min(tab, self.props_tabs.count() - 1)))
                except Exception:                  # noqa: BLE001
                    pass
            return
        try:
            self.props_tabs.setCurrentIndex(
                max(0, min(tab, self.props_tabs.count() - 1)))
        except Exception:                          # noqa: BLE001
            return
        self._apply_prop_highlight(
            target, scroll_target=scroll_target or target, group=group)

    # ── 撤销 / 重做（样式档案快照，支持同类型批量，2026-12-27）──
    def _update_history_buttons(self) -> None:
        undo = getattr(self, "undo_btn", None)
        redo = getattr(self, "redo_btn", None)
        if undo is not None:
            undo.setEnabled(bool(self._style_undo))
        if redo is not None:
            redo.setEnabled(bool(self._style_redo))

    def _record_and_propagate_change(self, dock):
        """主图样式刚改完：记批量撤销快照，并把改了哪些字段同步到同批图。

        返回变更的字段名列表；历史条目是 [(key, 旧样式), ...]，所以一次
        批量修改在撤销时会把所有选中图一起恢复。
        """
        if self._style_baseline is None:
            self._style_baseline = deepcopy(get_style(dock))
            return []
        old_primary = self._style_baseline
        new_primary = deepcopy(get_style(dock))
        changed = [k for k in new_primary
                   if new_primary.get(k) != old_primary.get(k)]
        if not changed:
            return []
        pairs = self._batch_pairs()
        if not pairs:
            pairs = [(self._current_key, dock)]
        primary_key = self._current_key
        entry = []
        for key, td in pairs:
            # 主图此刻已经被控件改成 new_primary 了：它的“旧状态”得用
            # 基线（old_primary），其他同批图还没同步，直接取当前。
            if key == primary_key or td is dock:
                entry.append((key, deepcopy(old_primary)))
            else:
                entry.append((key, deepcopy(get_style(td))))
        self._style_undo.append(entry)
        self._style_redo.clear()
        self._style_baseline = deepcopy(new_primary)
        self._update_history_buttons()
        for key, td in pairs:
            if key == primary_key or td is dock:
                continue
            st = get_style(td)
            for k in changed:
                st[k] = deepcopy(new_primary.get(k))
            td.figure_saved = False
        return changed

    def _redraw_other_batch(self, pairs) -> None:
        for key, host in pairs:
            if key == self._current_key or host is None:
                continue
            self._rebuild_work_host(host)

    def _restore_history_entry(self, entry) -> None:
        for key, state in entry:
            host = self._host_for_key(key)
            if host is None:
                continue
            clear_style_artists(host)
            host.figure_style = deepcopy(state)
            get_style(host)
            host.figure_saved = False
            self._rebuild_work_host(host)
        primary = self._host_for_key(self._current_key)
        if primary is not None:
            self._style_baseline = deepcopy(get_style(primary))
            self._build_properties(primary, self._current_key)
            self._render_preview()
            self.status_label.setText("已应用外观修改")

    def _undo_style(self) -> None:
        if not self._style_undo:
            return
        entry = self._style_undo.pop()
        redo_entry = []
        for key, _state in entry:
            dock = self._host_for_key(key)
            if dock is not None:
                redo_entry.append((key, deepcopy(get_style(dock))))
        if redo_entry:
            self._style_redo.append(redo_entry)
        self._restore_history_entry(entry)
        self._update_history_buttons()
        n = len(entry)
        self.status_label.setText(
            f"已撤销上一步外观修改（{n} 张图）" if n > 1
            else "已撤销上一步外观修改")

    def _redo_style(self) -> None:
        if not self._style_redo:
            return
        entry = self._style_redo.pop()
        undo_entry = []
        for key, _state in entry:
            dock = self._host_for_key(key)
            if dock is not None:
                undo_entry.append((key, deepcopy(get_style(dock))))
        if undo_entry:
            self._style_undo.append(undo_entry)
        self._restore_history_entry(entry)
        self._update_history_buttons()
        n = len(entry)
        self.status_label.setText(
            f"已重做外观修改（{n} 张图）" if n > 1
            else "已重做外观修改")

    # ── 统一样式档案（P1：画布/字体/轴刻度/曲线/图例/色标）───────
    def _apply_style(self) -> None:
        """把当前面板（批量时含同类型选中图）的样式即时套到坐标轴。"""
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        pairs = self._batch_pairs()
        self._record_and_propagate_change(dock)
        try:
            prev = getattr(self.window, "_setting_limits", False)
            self.window._setting_limits = True
            try:
                if (getattr(dock, "ext", None) is not None
                        and hasattr(dock, "rebuild")):
                    # 外部工作台图（物相/精修等）：重建会按当前样式重画
                    # 独立底图并套统一样式，专用外观控件也会生效。
                    dock.rebuild()
                else:
                    apply_plot_style(self.window, dock)
            finally:
                self.window._setting_limits = prev
            dock.figure_saved = False
            self._mark_modified(dock)
            self._redraw_other_batch(pairs)
            self.status_label.setText(
                f"已应用到 {len(pairs)} 张同类图的外观" if len(pairs) > 1
                else "已应用外观修改")
            self._schedule_preview()
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"外观修改失败：{err}")

    def _redraw_style_default(self) -> None:
        """把某组样式恢复成“默认”时重画（主图 + 同批同类型图）。"""
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        pairs = self._batch_pairs()
        self._record_and_propagate_change(dock)
        self._redraw_current()
        self._redraw_other_batch(pairs)
        self._mark_modified(dock)
        dock.figure_saved = False
        self.status_label.setText(
            f"已应用到 {len(pairs)} 张同类图的外观" if len(pairs) > 1
            else "已应用外观修改")
        self._schedule_preview()

    def _to_disp_cm(self, cm: float) -> float:
        return cm / PAGE_UNIT_CM if self._page_unit == "in" else cm

    def _from_disp_cm(self, value: float) -> float:
        return value * PAGE_UNIT_CM if self._page_unit == "in" else value

    def _page_suffix(self) -> str:
        return " in" if self._page_unit == "in" else " cm"

    def _build_canvas_font_group(self, lay, dock, ax, fig) -> None:
        style = get_style(dock)
        box = QGroupBox("画布与字体")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        page = QComboBox()
        page.setObjectName("draw_page_preset")
        page.addItem("跟随当前画布", "window")
        for key, (label, _w) in PAGE_PRESETS.items():
            page.addItem(label, key)
        page.addItem("自定义", "custom")
        cur = style.get("page_preset", "window")
        idx = page.findData(cur)
        page.setCurrentIndex(idx if idx >= 0 else 0)
        page.setToolTip("导出/预览的目标画布尺寸；屏幕分析用的面板画布大小不变。"
                        "单栏/双栏宽度按当前画布宽高比推算高度")
        unit = QComboBox()
        unit.addItem("厘米 (cm)", "cm")
        unit.addItem("英寸 (in)", "in")
        uidx = unit.findData(self._page_unit)
        unit.setCurrentIndex(uidx if uidx >= 0 else 0)
        base_w, base_h = fig.get_size_inches()
        base_w_cm = float(base_w) * PAGE_UNIT_CM
        base_h_cm = float(base_h) * PAGE_UNIT_CM
        w_cm = style.get("page_w_cm") or base_w_cm
        h_cm = style.get("page_h_cm") or base_h_cm
        width_spin = QDoubleSpinBox()
        height_spin = QDoubleSpinBox()
        for spin, val in ((width_spin, w_cm), (height_spin, h_cm)):
            spin.setRange(0.2, 200.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.5)
            spin.setKeyboardTracking(False)
            spin.setSuffix(self._page_suffix())
            spin.setValue(float(self._to_disp_cm(float(val))))
        editable = cur == "custom"
        width_spin.setEnabled(editable)
        height_spin.setEnabled(editable)
        form.addRow("尺寸预设", page)
        form.addRow("宽度", width_spin)
        form.addRow("高度", height_spin)
        form.addRow("单位", unit)

        family = QComboBox()
        family.setObjectName("draw_font_family")
        family.addItem("默认字体", "")
        for fam in ("DejaVu Sans", "Arial", "Times New Roman", "Helvetica",
                    "PingFang SC", "Microsoft YaHei"):
            family.addItem(fam, fam)
        fidx = family.findData(str(style.get("font_family") or ""))
        family.setCurrentIndex(fidx if fidx >= 0 else 0)
        form.addRow("字体", family)

        size_fields = {}
        for key, label in (("title_size", "标题字号"),
                           ("label_size", "轴标签字号"),
                           ("tick_size", "刻度字号"),
                           ("legend_size", "图例字号")):
            spin = DefaultDoubleSpinBox()
            spin.setRange(0.0, 48.0)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setKeyboardTracking(False)
            spin.setSuffix(" pt")
            spin.setValue(float(style.get(key) or 0.0))
            spin.setToolTip("0 / 默认 = 保持当前图原本的字号")
            form.addRow(label, spin)
            size_fields[key] = spin
        lay.addWidget(box)
        self._fields.update({
            "page_preset": page, "page_w": width_spin, "page_h": height_spin,
            "page_unit": unit, "font_family": family, **size_fields})
        page.currentIndexChanged.connect(
            lambda _i: self._on_page_preset_changed())
        unit.currentIndexChanged.connect(
            lambda _i: self._on_page_unit_changed())
        width_spin.valueChanged.connect(
            lambda _v: self._on_page_size_changed())
        height_spin.valueChanged.connect(
            lambda _v: self._on_page_size_changed())
        family.currentIndexChanged.connect(
            lambda _i: self._on_font_family_changed())
        for key, spin in size_fields.items():
            spin.valueChanged.connect(
                lambda v, k=key: self._on_font_size_changed(k, v))

    def _on_page_preset_changed(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        f = self._fields
        combo = f.get("page_preset")
        if combo is None:
            return
        preset = combo.currentData() or "window"
        style = get_style(dock)
        style["page_preset"] = preset
        fig = self._current_figure()
        if preset == "window":
            style["page_w_cm"] = None
            style["page_h_cm"] = None
        elif preset in PAGE_PRESETS:
            w_cm = float(PAGE_PRESETS[preset][1])
            aspect = 0.6
            if fig is not None:
                try:
                    bw, bh = fig.get_size_inches()
                    if float(bw) > 0:
                        aspect = float(bh) / float(bw)
                except Exception:                  # noqa: BLE001
                    aspect = 0.6
            style["page_w_cm"] = round(w_cm, 3)
            style["page_h_cm"] = round(w_cm * aspect, 3)
        else:
            # 自定义：还没设过就取当前画布尺寸做起点
            if not style.get("page_w_cm") or not style.get("page_h_cm"):
                if fig is not None:
                    bw, bh = fig.get_size_inches()
                    style["page_w_cm"] = round(float(bw) * PAGE_UNIT_CM, 3)
                    style["page_h_cm"] = round(float(bh) * PAGE_UNIT_CM, 3)
                else:
                    style["page_w_cm"], style["page_h_cm"] = 12.7, 7.62
        self._syncing = True
        try:
            editable = preset == "custom"
            f["page_w"].setEnabled(editable)
            f["page_h"].setEnabled(editable)
            w_cm = style.get("page_w_cm")
            h_cm = style.get("page_h_cm")
            if w_cm and h_cm:
                f["page_w"].setValue(self._to_disp_cm(float(w_cm)))
                f["page_h"].setValue(self._to_disp_cm(float(h_cm)))
        finally:
            self._syncing = False
        self._apply_style()

    def _on_page_unit_changed(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "page_w" not in f or "page_unit" not in f:
            return
        old_unit = self._page_unit
        w_val = float(f["page_w"].value())
        h_val = float(f["page_h"].value())
        w_cm = w_val * PAGE_UNIT_CM if old_unit == "in" else w_val
        h_cm = h_val * PAGE_UNIT_CM if old_unit == "in" else h_val
        self._page_unit = f["page_unit"].currentData() or "cm"
        self._syncing = True
        try:
            suffix = self._page_suffix()
            f["page_w"].setSuffix(suffix)
            f["page_h"].setSuffix(suffix)
            f["page_w"].setValue(self._to_disp_cm(w_cm))
            f["page_h"].setValue(self._to_disp_cm(h_cm))
        finally:
            self._syncing = False

    def _on_page_size_changed(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "page_preset" not in f:
            return
        if f["page_preset"].currentData() != "custom":
            return
        w_cm = self._from_disp_cm(float(f["page_w"].value()))
        h_cm = self._from_disp_cm(float(f["page_h"].value()))
        style = get_style(dock)
        style["page_preset"] = "custom"
        style["page_w_cm"] = round(w_cm, 3)
        style["page_h_cm"] = round(h_cm, 3)
        self._apply_style()

    def _on_font_family_changed(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "font_family" not in f:
            return
        val = str(f["font_family"].currentData() or "")
        get_style(dock)["font_family"] = val
        if val:
            self._apply_style()
        else:
            self._redraw_style_default()

    def _on_font_size_changed(self, key: str, value: float) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        v = float(value or 0.0)
        get_style(dock)[key] = v
        if v > 0:
            self._apply_style()
        else:
            self._redraw_style_default()

    def _build_axes_style_group(self, lay, dock, ax) -> None:
        style = get_style(dock)
        box = QGroupBox("坐标轴范围与刻度")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        for axis, label, cur_lim in (("x", "X 范围", ax.get_xlim()),
                                     ("y", "Y 范围", ax.get_ylim())):
            fixed = style.get(f"{axis}lim")
            auto = QCheckBox("自动")
            auto.setObjectName(f"draw_{axis}_auto")
            auto.setChecked(fixed is None)
            spin_lo = QDoubleSpinBox()
            spin_hi = QDoubleSpinBox()
            for spin in (spin_lo, spin_hi):
                spin.setRange(-1e9, 1e9)
                spin.setDecimals(3)
                spin.setKeyboardTracking(False)
                spin.setSingleStep(0.1)
                spin.setMinimumWidth(58)
                spin.setMaximumWidth(84)
            vals = fixed if (isinstance(fixed, (list, tuple))
                             and len(fixed) == 2) else cur_lim
            try:
                spin_lo.setValue(float(vals[0]))
                spin_hi.setValue(float(vals[1]))
            except (TypeError, ValueError, IndexError):
                pass
            spin_lo.setEnabled(fixed is not None)
            spin_hi.setEnabled(fixed is not None)
            row = QWidget()
            r_lay = QHBoxLayout(row)
            r_lay.setContentsMargins(0, 0, 0, 0)
            r_lay.setSpacing(3)
            r_lay.addWidget(auto)
            r_lay.addWidget(spin_lo, 1)
            r_lay.addWidget(QLabel("–"))
            r_lay.addWidget(spin_hi, 1)
            form.addRow(label, row)
            self._fields[f"{axis}_auto"] = auto
            self._fields[f"{axis}_lo"] = spin_lo
            self._fields[f"{axis}_hi"] = spin_hi
            auto.toggled.connect(
                lambda on, a=axis: self._on_axis_auto_toggled(a, on))
            spin_lo.valueChanged.connect(
                lambda _v, a=axis: self._on_axis_range_changed(a))
            spin_hi.valueChanged.connect(
                lambda _v, a=axis: self._on_axis_range_changed(a))

        tick_dir = QComboBox()
        tick_dir.addItem("默认", "default")
        tick_dir.addItem("朝外", "out")
        tick_dir.addItem("朝内", "in")
        tidx = tick_dir.findData(style.get("tick_direction", "default"))
        tick_dir.setCurrentIndex(tidx if tidx >= 0 else 0)
        form.addRow("刻度方向", tick_dir)
        minor = QComboBox()
        minor.addItem("默认", "default")
        minor.addItem("显示", "on")
        minor.addItem("隐藏", "off")
        midx = minor.findData(str(style.get("minor_ticks", "default")))
        minor.setCurrentIndex(midx if midx >= 0 else 0)
        form.addRow("次刻度", minor)
        grid = QComboBox()
        grid.addItem("默认", "default")
        grid.addItem("显示", "on")
        grid.addItem("隐藏", "off")
        gidx = grid.findData(str(style.get("grid", "default")))
        grid.setCurrentIndex(gidx if gidx >= 0 else 0)
        form.addRow("网格", grid)
        spine = DefaultDoubleSpinBox()
        spine.setRange(0.0, 5.0)
        spine.setDecimals(2)
        spine.setSingleStep(0.1)
        spine.setKeyboardTracking(False)
        spine.setValue(float(style.get("spine_width") or 0.0))
        form.addRow("轴线粗细", spine)
        spine_checks = {}
        sp_row = QWidget()
        sp_lay = QHBoxLayout(sp_row)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        sp_lay.setSpacing(6)
        for side, label in (("top", "上"), ("right", "右"),
                            ("left", "左"), ("bottom", "下")):
            chk = QCheckBox(label)
            chk.setObjectName(f"draw_spine_{side}")
            chk.setChecked(bool(style.get(f"spine_{side}", True)))
            chk.setToolTip(f"显示/隐藏{label}边坐标轴")
            sp_lay.addWidget(chk)
            spine_checks[side] = chk
        sp_lay.addStretch(1)
        form.addRow("显示边框", sp_row)
        d_chk = None
        if str(getattr(dock, "panel_key", "") or "").startswith("1D|"):
            d_chk = QCheckBox("顶部显示 d 值副轴（Å）")
            d_chk.setObjectName("draw_top_d_axis")
            d_chk.setChecked(bool(style.get("top_d_axis", False)))
            d_chk.setToolTip("在 1D 图顶部加一条 d 值刻度轴（用当前几何的波长"
                             "由 2θ 换算，Cu Kα 等常用）")
            form.addRow(d_chk)
        lay.addWidget(box)
        self._fields.update({"tick_direction": tick_dir, "minor_ticks": minor,
                             "grid_mode": grid, "spine_width": spine})
        for side, chk in spine_checks.items():
            self._fields[f"spine_{side}"] = chk
            chk.toggled.connect(
                lambda on, k=f"spine_{side}": self._on_style_combo(k, bool(on)))
        if d_chk is not None:
            self._fields["top_d_axis"] = d_chk
            d_chk.toggled.connect(
                lambda on: self._on_style_combo("top_d_axis", bool(on)))
        # 手填刻度位置 / 刻度文字（所有数字/文字都可改）
        tick_edits = {}
        for key, label, ph in (
                ("x_ticks", "X 刻度", "自动；可填 2, 4, 6, 8"),
                ("x_tick_labels", "X 刻度文字", "留空=用数字；如 20, 40, 60"),
                ("y_ticks", "Y 刻度", "自动；可填 100, 200, 300"),
                ("y_tick_labels", "Y 刻度文字", "留空=用数字；可填自定义文字")):
            ed = QLineEdit()
            vals = style.get(key)
            if isinstance(vals, (list, tuple)):
                ed.setText(", ".join(str(v) for v in vals))
            ed.setPlaceholderText(ph)
            ed.setToolTip("填逗号分隔的数字/文字；留空 = 自动刻度")
            form.addRow(label, ed)
            tick_edits[key] = ed
        self._fields.update(tick_edits)
        for edit in tick_edits.values():
            edit.editingFinished.connect(self._apply_tick_fields)
        tick_dir.currentIndexChanged.connect(
            lambda _i, c=tick_dir: self._on_style_combo(
                "tick_direction", c.currentData()))
        minor.currentIndexChanged.connect(
            lambda _i, c=minor: self._on_style_combo(
                "minor_ticks", c.currentData()))
        grid.currentIndexChanged.connect(
            lambda _i, c=grid: self._on_style_combo(
                "grid", c.currentData()))
        spine.valueChanged.connect(
            lambda v: self._on_style_combo("spine_width", float(v or 0.0)))

    def _on_axis_auto_toggled(self, axis: str, auto: bool) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or f"{axis}_lo" not in f:
            return
        style = get_style(dock)
        f[f"{axis}_lo"].setEnabled(not auto)
        f[f"{axis}_hi"].setEnabled(not auto)
        if auto:
            style[f"{axis}lim"] = None
            self._redraw_style_default()
            return
        lo = float(f[f"{axis}_lo"].value())
        hi = float(f[f"{axis}_hi"].value())
        if hi <= lo:
            hi = lo + 1.0
            self._syncing = True
            try:
                f[f"{axis}_hi"].setValue(hi)
            finally:
                self._syncing = False
        style[f"{axis}lim"] = [lo, hi]
        self._apply_style()

    def _on_axis_range_changed(self, axis: str) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or f"{axis}_lo" not in f:
            return
        if f[f"{axis}_auto"].isChecked():
            return
        lo = float(f[f"{axis}_lo"].value())
        hi = float(f[f"{axis}_hi"].value())
        if hi <= lo:
            self.status_label.setText("范围无效：上限需大于下限")
            return
        get_style(dock)[f"{axis}lim"] = [lo, hi]
        self._apply_style()

    def _on_style_combo(self, key: str, value) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        get_style(dock)[key] = value
        if key == "legend_loc":
            get_style(dock).pop("legend_anchor", None)
        needs_redraw = (
            (key == "tick_direction" and value == "default")
            or (key == "minor_ticks" and value == "default")
            or (key == "grid" and value == "default")
            or (key == "legend_show" and value == "auto")
            or (key == "peak_label_mode")
            or (key == "spine_width" and float(value or 0.0) <= 0.0))
        if needs_redraw:
            self._redraw_style_default()
        else:
            self._apply_style()

    @staticmethod
    def _parse_ticks(text: str, *, numeric: bool = True):
        """逗号/中文逗号/分号/空白分隔的刻度输入 → list 或 None。"""
        raw = str(text or "").strip()
        if not raw:
            return None
        parts = [p.strip() for p in re.split(r"[,，;；]+", raw) if p.strip()]
        if not parts:
            return None
        if not numeric:
            return parts
        out = []
        for p in parts:
            try:
                v = float(p)
            except ValueError:
                continue
            if v == v:
                out.append(v)
        return out or None

    def _apply_tick_fields(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "x_ticks" not in f:
            return
        st = get_style(dock)
        st["x_ticks"] = self._parse_ticks(f["x_ticks"].text())
        st["x_tick_labels"] = self._parse_ticks(
            f["x_tick_labels"].text(), numeric=False)
        st["y_ticks"] = self._parse_ticks(f["y_ticks"].text())
        st["y_tick_labels"] = self._parse_ticks(
            f["y_tick_labels"].text(), numeric=False)
        self._redraw_style_default()

    def _apply_colorbar_tick_fields(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "colorbar_ticks" not in f:
            return
        st = get_style(dock)
        st["colorbar_ticks"] = self._parse_ticks(f["colorbar_ticks"].text())
        st["colorbar_tick_labels"] = self._parse_ticks(
            f["colorbar_tick_labels"].text(), numeric=False)
        self._redraw_style_default()

    def _build_series_group(self, lay, dock, ax) -> None:
        lines = _data_lines(ax)
        if not lines:
            return
        style = get_style(dock)
        box = QGroupBox("曲线样式")
        box.setToolTip("只作用于数据曲线：颜色、线宽、线型、标记点、图例名；"
                       "背景/拟合辅助线不参与")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        target = QComboBox()
        target.setObjectName("draw_series_target")
        # 曲线名可能很长：按最短内容宽度算，别把右侧 340 px 的
        # 属性面板撑宽（否则滚动区会横向偏移、左边标签被裁掉）
        target.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        target.setMinimumContentsLength(8)
        target.setSizePolicy(QSizePolicy.Policy.Ignored,
                             QSizePolicy.Policy.Fixed)
        self._series_lines = []
        for i, line in enumerate(lines):
            base = line_base_label(line, i)
            disp = f"曲线 {i + 1}" if base.startswith("line:") else base
            self._series_lines.append((base, disp))
            short = disp if len(disp) <= 34 else disp[:31] + "…"
            target.addItem(f"{i + 1}. {short}", base)
        # 2026-12-30 用户："对比堆叠图曲线样式选不中所有的线，只能一条一条
        # 改"——之前「全部曲线」混在几十条曲线下拉的顶部，点了某条线后
        # 下拉展开到当前项，要翻很久才找得到。改成单独一个常显复选框。
        all_chk = QCheckBox("全部曲线（统一设置）")
        all_chk.setObjectName("draw_series_all")
        all_chk.setChecked(True)
        all_chk.setToolTip(
            "勾选 = 一次修改所有数据曲线的线宽/线型/标记点；"
            "取消勾选后在右侧选具体某一条（可单独改颜色/显示名）")
        apply_row = QWidget()
        ar_lay = QHBoxLayout(apply_row)
        ar_lay.setContentsMargins(0, 0, 0, 0)
        ar_lay.setSpacing(4)
        ar_lay.addWidget(all_chk)
        ar_lay.addWidget(target, 1)
        form.addRow("应用到", apply_row)

        color_btn = QPushButton("按配色")
        color_btn.setToolTip("单条曲线的自定义颜色；选「全部曲线」时批量不改颜色")
        reset_color_btn = QPushButton("恢复配色")
        reset_color_btn.setToolTip("清除这条曲线的自定义颜色，跟随整体配色方案")
        color_row = QWidget()
        color_lay = QHBoxLayout(color_row)
        color_lay.setContentsMargins(0, 0, 0, 0)
        color_lay.setSpacing(4)
        color_lay.addWidget(color_btn, 1)
        color_lay.addWidget(reset_color_btn)
        form.addRow("颜色", color_row)
        label_edit = QLineEdit()
        label_edit.setPlaceholderText("留空 = 默认显示名（单条曲线可改图例名）")
        label_edit.setToolTip("自定义曲线在图例/悬停里的显示名；只对选中的单条曲线生效")
        form.addRow("显示名", label_edit)
        lw_spin = DefaultDoubleSpinBox()
        lw_spin.setRange(0.0, 10.0)
        lw_spin.setDecimals(2)
        lw_spin.setSingleStep(0.1)
        lw_spin.setKeyboardTracking(False)
        lw_spin.setSuffix(" pt")
        lw_spin.setToolTip("只作用于数据曲线；默认 = 1.25 pt")
        form.addRow("线宽", lw_spin)
        ls_combo = QComboBox()
        ls_combo.setToolTip("只作用于数据曲线；默认 = 实线")
        for key, label in LINE_STYLES.items():
            ls_combo.addItem(label, key)
        form.addRow("线型", ls_combo)
        marker_combo = QComboBox()
        marker_combo.setToolTip("只作用于数据曲线；默认 = 无标记")
        for key, label in MARKERS.items():
            marker_combo.addItem(label, key)
        form.addRow("标记点", marker_combo)
        lay.addWidget(box)
        self._fields.update({
            "series_target": target, "series_all": all_chk,
            "series_color_btn": color_btn,
            "series_label": label_edit, "series_lw": lw_spin,
            "series_ls": ls_combo, "series_marker": marker_combo})
        self._load_series_fields()
        all_chk.toggled.connect(self._on_series_all_toggled)
        target.currentIndexChanged.connect(
            lambda _i: self._load_series_fields())
        color_btn.clicked.connect(self._choose_series_color)
        reset_color_btn.clicked.connect(self._clear_series_color)
        label_edit.editingFinished.connect(self._on_series_label_edited)
        lw_spin.valueChanged.connect(
            lambda v: self._on_series_control_changed("lw", float(v or 0.0)))
        ls_combo.currentIndexChanged.connect(
            lambda _i, c=ls_combo: self._on_series_control_changed(
                "ls", c.currentData()))
        marker_combo.currentIndexChanged.connect(
            lambda _i, c=marker_combo: self._on_series_control_changed(
                "marker", c.currentData()))

    def _series_target_key(self):
        f = self._fields
        chk = f.get("series_all")
        if chk is None or chk.isChecked():
            return "__all__"
        combo = f.get("series_target")
        return combo.currentData() if combo is not None else "__all__"

    def _on_series_all_toggled(self, _checked: bool) -> None:
        if self._syncing:
            return
        self._load_series_fields()

    def _select_series_target(self, base: str | None) -> None:
        """点图例/曲线时：切到单条模式并选中对应曲线。"""
        if not base:
            return
        f = self._fields
        combo = f.get("series_target")
        chk = f.get("series_all")
        if combo is None:
            return
        idx = combo.findData(base)
        if idx < 0:
            return
        self._syncing = True
        try:
            if chk is not None:
                chk.setChecked(False)
            combo.setCurrentIndex(idx)
        finally:
            self._syncing = False
        self._load_series_fields()

    def _load_series_fields(self) -> None:
        f = self._fields
        dock = self._current_dock()
        if dock is None or "series_target" not in f:
            return
        style = get_style(dock)
        all_chk = f.get("series_all")
        all_mode = all_chk is None or all_chk.isChecked()
        target = "__all__" if all_mode else (
            f["series_target"].currentData() or "__all__")
        self._syncing = True
        try:
            if "series_target" in f and f["series_target"] is not None:
                f["series_target"].setEnabled(not all_mode)
            if all_mode:
                src = style.get("series_bulk") or {}
                f["series_color_btn"].setEnabled(False)
                f["series_color_btn"].setText("批量不改颜色")
                f["series_label"].setEnabled(False)
                f["series_label"].setText("")
            else:
                src = (style.get("series") or {}).get(target) or {}
                f["series_color_btn"].setEnabled(True)
                color = str(src.get("color") or "")
                f["series_color_btn"].setText(color.upper() if color
                                               else "按配色")
                f["series_label"].setEnabled(True)
                f["series_label"].setText(str(src.get("label") or ""))
                f["series_label"].setCursorPosition(0)
            f["series_lw"].setValue(float(src.get("lw") or 0.0))
            idx = f["series_ls"].findData(src.get("ls", "default"))
            f["series_ls"].setCurrentIndex(idx if idx >= 0 else 0)
            idx = f["series_marker"].findData(src.get("marker", "default"))
            f["series_marker"].setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._syncing = False

    def _on_series_control_changed(self, key: str, value) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "series_target" not in f:
            return
        target = self._series_target_key()
        style = get_style(dock)
        if target == "__all__":
            if key not in ("lw", "ls", "marker"):
                return
            bulk = style.setdefault("series_bulk", default_style()[
                "series_bulk"])
            bulk[key] = value
        else:
            series = style.setdefault("series", {})
            entry = dict(series.get(target) or {})
            if value in (0, 0.0, "", "default", None):
                entry.pop(key, None)
            else:
                entry[key] = value
            if entry:
                series[target] = entry
            else:
                series.pop(target, None)
        self._apply_style()

    def _set_series_color(self, color: str | None) -> None:
        """设置/清除当前选中曲线的自定义颜色（测试与取色按钮共用）。"""
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "series_target" not in f:
            return
        target = self._series_target_key()
        if target == "__all__":
            return
        style = get_style(dock)
        series = style.setdefault("series", {})
        entry = dict(series.get(target) or {})
        if color:
            entry["color"] = str(color)
        else:
            entry.pop("color", None)
        if entry:
            series[target] = entry
        else:
            series.pop(target, None)
        self._syncing = True
        try:
            f["series_color_btn"].setText(str(color).upper() if color
                                           else "按配色")
        finally:
            self._syncing = False
        self._apply_style()

    def _choose_series_color(self) -> None:
        f = self._fields
        dock = self._current_dock()
        if dock is None or f.get("series_color_btn") is None:
            return
        target = self._series_target_key()
        if target == "__all__":
            return
        cur = (get_style(dock).get("series") or {}).get(target, {}).get(
            "color") or "#1f5fa8"
        color = QColorDialog.getColor(QColor(cur), self, "选择曲线颜色")
        if color.isValid():
            self._set_series_color(color.name())

    def _clear_series_color(self) -> None:
        self._set_series_color(None)

    def _on_series_label_edited(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "series_label" not in f:
            return
        text = f["series_label"].text().strip()
        self._on_series_control_changed("label", text)

    def _build_legend_group(self, lay, dock, ax) -> None:
        style = get_style(dock)
        box = QGroupBox("图例")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        show = QComboBox()
        show.addItem("自动（沿用当前图规则）", "auto")
        show.addItem("显示", "on")
        show.addItem("隐藏", "off")
        idx = show.findData(style.get("legend_show", "auto"))
        show.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("显示", show)
        loc = QComboBox()
        for key, label in LEGEND_LOCS.items():
            loc.addItem(label, key)
        idx = loc.findData(style.get("legend_loc", "best"))
        loc.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("位置", loc)
        frame = QCheckBox("显示边框")
        frame.setChecked(bool(style.get("legend_frame", False)))
        form.addRow(frame)
        lay.addWidget(box)
        self._fields.update({"legend_show": show, "legend_loc": loc,
                             "legend_frame": frame})
        show.currentIndexChanged.connect(
            lambda _i, c=show: self._on_style_combo(
                "legend_show", c.currentData()))
        loc.currentIndexChanged.connect(
            lambda _i, c=loc: self._on_style_combo(
                "legend_loc", c.currentData()))
        frame.toggled.connect(
            lambda on: self._on_style_combo("legend_frame", bool(on)))

    def _build_colorbar_group(self, lay, dock) -> None:
        style = get_style(dock)
        box = QGroupBox("色标")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        edit = QLineEdit()
        cur = style.get("colorbar_label")
        edit.setText("" if cur is None else str(cur))
        edit.setCursorPosition(0)
        edit.setPlaceholderText("色标标题（清空 = 不显示标题）")
        form.addRow("标题", edit)
        cb_ticks = QLineEdit()
        vals = style.get("colorbar_ticks")
        if isinstance(vals, (list, tuple)):
            cb_ticks.setText(", ".join(str(v) for v in vals))
        cb_ticks.setPlaceholderText("自动；可填 0, 100, 200")
        cb_ticks.setToolTip("色标上的刻度数字（逗号分隔）；留空 = 自动")
        form.addRow("刻度", cb_ticks)
        cb_labels = QLineEdit()
        vals = style.get("colorbar_tick_labels")
        if isinstance(vals, (list, tuple)):
            cb_labels.setText(", ".join(str(v) for v in vals))
        cb_labels.setPlaceholderText("留空=用数值；可填自定义文字")
        form.addRow("刻度文字", cb_labels)
        lay.addWidget(box)
        self._fields["colorbar_label"] = edit
        self._fields["colorbar_ticks"] = cb_ticks
        self._fields["colorbar_tick_labels"] = cb_labels
        cb_ticks.editingFinished.connect(self._apply_colorbar_tick_fields)
        cb_labels.editingFinished.connect(self._apply_colorbar_tick_fields)

        def _edited():
            if self._syncing:
                return
            d = self._current_dock()
            if d is None:
                return
            get_style(d)["colorbar_label"] = edit.text()
            self._apply_style()

        edit.editingFinished.connect(_edited)
        edit.returnPressed.connect(_edited)

    # ── P2：参考线 / 文字标注 / 样式模板 ─────────────────────────
    _STYLE_COLORS = (
        ("深灰", "#333333"), ("灰", "#6b7280"), ("浅灰", "#9aa4ae"),
        ("黑", "#111111"),
        ("深蓝", "#17457d"), ("蓝", "#1f5fa8"), ("浅蓝", "#6b9bd6"),
        ("深红", "#a93226"), ("红", "#c0392b"), ("浅红", "#e88b84"),
        ("深橙", "#b5651d"), ("橙", "#e08a1e"), ("浅橙", "#f0b35a"),
        ("深青", "#1f7a70"), ("青", "#2a9d8f"), ("浅青", "#6cc5b8"),
        ("深紫", "#5b3a8a"), ("紫", "#8e5aa8"), ("浅紫", "#b893d4"),
        ("深绿", "#157f59"), ("绿", "#1baf7a"), ("浅绿", "#6bd0a8"),
    )

    def _color_combo(self, current, default: str):
        return _ColorCombo(current, default, self._STYLE_COLORS)

    def _phase_style_cfg(self, dock) -> dict:
        style = get_style(dock)
        cfg = style.get("phase")
        if not isinstance(cfg, dict):
            cfg = {}
            style["phase"] = cfg
        return cfg

    def _phase_rows_for_ui(self):
        pe = getattr(self.window, "phase_editor", None)
        if pe is None:
            return []
        try:
            rows = list(pe._selected_rows() or [])
        except Exception:                          # noqa: BLE001
            rows = []
        if not rows:
            try:
                rows = list(getattr(pe, "rows", None) or [])[:1]
            except Exception:                      # noqa: BLE001
                rows = []
        return rows

    @staticmethod
    def _phase_default_label(row) -> str:
        if getattr(row, "refined_tth", None) is not None:
            return f"{row.path.stem} Bragg (refined cell)"
        return f"{row.path.stem} Bragg positions"

    def _build_phase_group(self, lay, dock) -> None:
        style = get_style(dock)
        cfg = style.get("phase") if isinstance(style.get("phase"), dict) \
            else {}
        box = QGroupBox("物相图外观（参考棒线样式）")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        hint = QLabel("观测曲线 + 各相参考棒线；可改颜色、高度、偏移，"
                      "并可给强峰标晶面指数 (hkl)。")
        hint.setWordWrap(True)
        theme.hint(hint)
        form.addRow(hint)

        def _spin(lo, hi, dec, step, dflt):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(step)
            sp.setKeyboardTracking(False)
            try:
                sp.setValue(float(cfg.get(dflt[0]) if cfg.get(dflt[0])
                                  is not None else dflt[1]))
            except (TypeError, ValueError):
                sp.setValue(float(dflt[1]))
            return sp

        obs_color = self._color_combo(cfg.get("obs_color"), "#333333")
        obs_lw = _spin(0.2, 6.0, 2, 0.1, ("obs_lw", 1.25))
        stick_h = _spin(0.05, 1.2, 2, 0.05, ("stick_height", 0.55))
        stick_off = _spin(-1.0, 1.0, 2, 0.05, ("stick_offset", 0.0))
        stick_lw = _spin(0.2, 6.0, 2, 0.1, ("stick_lw", 1.15))
        stick_a = _spin(0.1, 1.0, 2, 0.05, ("stick_alpha", 0.88))
        show_hkl = QCheckBox("标晶面指数 (hkl)（带竖直引得线）")
        show_hkl.setChecked(bool(cfg.get("show_hkl", False)))
        hkl_gap = _spin(0.02, 1.0, 2, 0.01, ("hkl_gap", 0.10))
        hkl_font = _spin(4.0, 14.0, 1, 0.5, ("hkl_font", 7.0))
        mode = QComboBox()
        mode.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        mode.setMinimumContentsLength(8)
        mode.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Fixed)
        mode.addItem("叠加参考棒线（单条曲线）", "overlay")
        mode.addItem("上下堆叠样品曲线（参考图样式）", "stack")
        midx = mode.findData(str(cfg.get("mode") or "overlay"))
        mode.setCurrentIndex(midx if midx >= 0 else 0)
        stack_step = _spin(0.5, 3.5, 2, 0.1, ("stack_step", 1.0))
        form.addRow("显示方式", mode)
        form.addRow("堆叠行距", stack_step)
        form.addRow("观测线颜色", obs_color)
        form.addRow("观测线线宽", obs_lw)
        form.addRow("棒线高度（占单行）", stick_h)
        form.addRow("棒线整体偏移", stick_off)
        form.addRow("棒线线宽", stick_lw)
        form.addRow("棒线透明度", stick_a)
        form.addRow(show_hkl)
        form.addRow("hkl 强度阈值（相对）", hkl_gap)
        form.addRow("hkl 字号", hkl_font)
        lay.addWidget(box)
        self._fields.update({
            "phase_mode": mode, "phase_stack_step": stack_step,
            "phase_obs_color": obs_color, "phase_obs_lw": obs_lw,
            "phase_stick_h": stick_h, "phase_stick_off": stick_off,
            "phase_stick_lw": stick_lw, "phase_stick_alpha": stick_a,
            "phase_show_hkl": show_hkl, "phase_hkl_gap": hkl_gap,
            "phase_hkl_font": hkl_font})
        for w in (obs_color, obs_lw, stick_h, stick_off, stick_lw,
                  stick_a, show_hkl, hkl_gap, hkl_font, stack_step):
            if isinstance(w, QComboBox):
                w.currentIndexChanged.connect(
                    lambda _i: self._on_phase_style_changed())
            elif isinstance(w, QCheckBox):
                w.toggled.connect(
                    lambda _on: self._on_phase_style_changed())
            else:
                w.valueChanged.connect(
                    lambda _v: self._on_phase_style_changed())
        mode.currentIndexChanged.connect(
            lambda _i: self._on_phase_style_changed())

        # 堆叠样品曲线：勾选要堆叠的曲线、双击改样品标注（顺序=从上到下）
        pe = getattr(self.window, "phase_editor", None)
        combo = getattr(pe, "curve_combo", None)
        s_items = []
        if combo is not None:
            try:
                for i in range(combo.count()):
                    s_items.append((combo.itemData(i), combo.itemText(i)))
            except Exception:                      # noqa: BLE001
                s_items = []
        if s_items:
            sb = QGroupBox("堆叠样品曲线（列表顺序 = 从上到下）")
            sv = QVBoxLayout(sb)
            sh = QLabel("勾选要出现在堆叠图里的 1D 曲线；双击文字可改样品标注"
                        "（如 111 / 222 / 样品名）。")
            sh.setWordWrap(True)
            theme.hint(sh)
            sv.addWidget(sh)
            slist = QListWidget()
            slist.setObjectName("draw_phase_stack_list")
            slist.setMaximumHeight(120)
            slist.setToolTip("勾选要堆叠的曲线；双击改样品标注")
            sv.addWidget(slist)
            lay.addWidget(sb)
            self._fields["phase_stack_list"] = slist
            cfg_keys = cfg.get("stack_keys") if isinstance(
                cfg.get("stack_keys"), list) else None
            cfg_labels = cfg.get("stack_labels") if isinstance(
                cfg.get("stack_labels"), dict) else {}
            try:
                cur_key = combo.currentData()
            except Exception:                      # noqa: BLE001
                cur_key = None
            self._syncing = True
            try:
                for key, title in s_items:
                    lab = str(cfg_labels.get(str(key)) or title)
                    it = QListWidgetItem(lab)
                    it.setFlags(it.flags()
                                | Qt.ItemFlag.ItemIsEditable
                                | Qt.ItemFlag.ItemIsUserCheckable)
                    if cfg_keys is None:
                        checked = (key == cur_key)
                    else:
                        checked = key in cfg_keys
                    it.setCheckState(Qt.CheckState.Checked if checked
                                     else Qt.CheckState.Unchecked)
                    it.setData(Qt.ItemDataRole.UserRole, key)
                    it.setToolTip(title)
                    slist.addItem(it)
            finally:
                self._syncing = False
            slist.itemChanged.connect(self._on_phase_stack_list_changed)

        # 各相标签 / 颜色 / 显示 / 偏移
        rows = self._phase_rows_for_ui()
        if not rows:
            return
        box2 = QGroupBox("各相显示（标签 / 颜色 / 偏移）")
        v2 = QVBoxLayout(box2)
        plist = QListWidget()
        plist.setObjectName("draw_phase_list")
        plist.setMaximumHeight(118)
        plist.setToolTip("双击改相标签；取消勾选隐藏这一相")
        v2.addWidget(plist)
        form2 = QFormLayout()
        rlabel = QLineEdit()
        rlabel.setPlaceholderText("这一相在图例里的名称")
        rcolor = self._color_combo("", "#1f5fa8")
        roff = QDoubleSpinBox()
        roff.setRange(-1.0, 1.0)
        roff.setDecimals(2)
        roff.setSingleStep(0.05)
        roff.setKeyboardTracking(False)
        form2.addRow("图例标签", rlabel)
        form2.addRow("颜色", rcolor)
        form2.addRow("单独偏移", roff)
        v2.addLayout(form2)
        upd = QPushButton("更新选中相")
        v2.addWidget(upd)
        lay.addWidget(box2)
        self._fields.update({"phase_list": plist,
                             "phase_row_label": rlabel,
                             "phase_row_color": rcolor,
                             "phase_row_offset": roff})
        phases_cfg = cfg.get("phases") if isinstance(cfg.get("phases"),
                                                       dict) else {}
        palette = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
                   "#c0392b", "#16a085", "#7f8c8d", "#d35400")
        self._syncing = True
        try:
            for i, row in enumerate(rows):
                key = str(row.path)
                pc = phases_cfg.get(key) if isinstance(
                    phases_cfg.get(key), dict) else {}
                label = str(pc.get("label")
                            or self._phase_default_label(row))
                it = QListWidgetItem(label)
                it.setFlags(it.flags()
                            | Qt.ItemFlag.ItemIsEditable
                            | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked
                                 if pc.get("show") is not False
                                 else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, key)
                it.setData(Qt.ItemDataRole.UserRole + 1,
                           palette[i % len(palette)])
                it.setToolTip(str(row.path))
                plist.addItem(it)
        finally:
            self._syncing = False
        plist.itemChanged.connect(self._on_phase_list_changed)
        plist.itemSelectionChanged.connect(self._load_phase_row_fields)
        upd.clicked.connect(self._update_phase_row_fields)

    def _on_phase_style_changed(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "phase_obs_color" not in f:
            return
        cfg = self._phase_style_cfg(dock)
        cfg.update({
            "mode": f["phase_mode"].currentData() or "overlay",
            "stack_step": float(f["phase_stack_step"].value()),
            "obs_color": f["phase_obs_color"].currentData() or "#333333",
            "obs_lw": float(f["phase_obs_lw"].value()),
            "stick_height": float(f["phase_stick_h"].value()),
            "stick_offset": float(f["phase_stick_off"].value()),
            "stick_lw": float(f["phase_stick_lw"].value()),
            "stick_alpha": float(f["phase_stick_alpha"].value()),
            "show_hkl": bool(f["phase_show_hkl"].isChecked()),
            "hkl_gap": float(f["phase_hkl_gap"].value()),
            "hkl_font": float(f["phase_hkl_font"].value()),
        })
        self._apply_style()

    def _on_phase_stack_list_changed(self, _item=None) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        listw = f.get("phase_stack_list")
        if dock is None or listw is None:
            return
        cfg = self._phase_style_cfg(dock)
        keys = []
        labels = {}
        for i in range(listw.count()):
            it = listw.item(i)
            key = it.data(Qt.ItemDataRole.UserRole)
            labels[str(key)] = it.text().strip()
            if it.checkState() == Qt.CheckState.Checked:
                keys.append(key)
        cfg["stack_keys"] = keys
        cfg["stack_labels"] = labels
        self._apply_style()

    def _on_phase_list_changed(self, item) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        key = item.data(Qt.ItemDataRole.UserRole)
        if dock is None or not key:
            return
        cfg = self._phase_style_cfg(dock)
        phases = dict(cfg.get("phases") or {})
        entry = dict(phases.get(key) or {})
        entry["label"] = item.text().strip()
        entry["show"] = item.checkState() == Qt.CheckState.Checked
        phases[key] = entry
        cfg["phases"] = phases
        self._apply_style()

    def _load_phase_row_fields(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "phase_list" not in f:
            return
        it = f["phase_list"].currentItem()
        if it is None:
            return
        key = it.data(Qt.ItemDataRole.UserRole)
        cfg = self._phase_style_cfg(dock)
        phases = cfg.get("phases") if isinstance(cfg.get("phases"), dict) \
            else {}
        pc = phases.get(key) if isinstance(phases.get(key), dict) else {}
        self._syncing = True
        try:
            f["phase_row_label"].setText(it.text())
            default_color = str(it.data(Qt.ItemDataRole.UserRole + 1)
                                or "#1f5fa8")
            val = str(pc.get("color") or default_color)
            combo = f["phase_row_color"]
            idx = combo.findData(val)
            if idx < 0:
                combo.addItem(val.upper(), val)
                idx = combo.count() - 1
            combo.setCurrentIndex(idx)
            try:
                f["phase_row_offset"].setValue(float(pc.get("offset") or 0.0))
            except (TypeError, ValueError):
                f["phase_row_offset"].setValue(0.0)
        finally:
            self._syncing = False

    def _update_phase_row_fields(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "phase_list" not in f:
            return
        it = f["phase_list"].currentItem()
        if it is None:
            self.status_label.setText("先在列表里选中一个相")
            return
        key = it.data(Qt.ItemDataRole.UserRole)
        if not key:
            return
        cfg = self._phase_style_cfg(dock)
        phases = dict(cfg.get("phases") or {})
        entry = dict(phases.get(key) or {})
        entry["label"] = f["phase_row_label"].text().strip()
        entry["color"] = f["phase_row_color"].currentData() or ""
        entry["offset"] = float(f["phase_row_offset"].value())
        phases[key] = entry
        cfg["phases"] = phases
        self._syncing = True
        try:
            if entry["label"]:
                it.setText(entry["label"])
        finally:
            self._syncing = False
        self._apply_style()
        self.status_label.setText("已更新这一相的显示")

    def _build_fit_group(self, lay, dock) -> None:
        style = get_style(dock)
        cfg = style.get("fit") if isinstance(style.get("fit"), dict) else {}
        box = QGroupBox("精修图外观（出版风格）")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        hint = QLabel("观测/计算/背景/差值曲线颜色与线宽；可开启布拉格行 "
                      "hkl 晶面指数标注。")
        hint.setWordWrap(True)
        theme.hint(hint)
        form.addRow(hint)

        def _spin(lo, hi, dec, step, key, dflt):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(step)
            sp.setKeyboardTracking(False)
            try:
                sp.setValue(float(cfg.get(key) if cfg.get(key) is not None
                                  else dflt))
            except (TypeError, ValueError):
                sp.setValue(float(dflt))
            return sp

        obs_c = self._color_combo(cfg.get("obs_color"), "#1f2933")
        obs_ms = _spin(0.5, 8.0, 2, 0.1, "obs_ms", 2.6)
        obs_a = _spin(0.1, 1.0, 2, 0.05, "obs_alpha", 0.78)
        calc_c = self._color_combo(cfg.get("calc_color"), "#1f5fa8")
        calc_lw = _spin(0.3, 6.0, 2, 0.1, "calc_lw", 1.45)
        bg_c = self._color_combo(cfg.get("bg_color"), "#2a9d8f")
        bg_lw = _spin(0.2, 6.0, 2, 0.1, "bg_lw", 1.0)
        diff_c = self._color_combo(cfg.get("diff_color"), "#4c6c9a")
        diff_lw = _spin(0.2, 6.0, 2, 0.1, "diff_lw", 1.0)
        bragg_lw = _spin(0.2, 6.0, 2, 0.1, "bragg_lw", 1.0)
        show_hkl = QCheckBox("布拉格行标晶面指数 (hkl)")
        show_hkl.setChecked(bool(cfg.get("show_hkl", False)))
        hkl_font = _spin(4.0, 14.0, 1, 0.5, "hkl_font", 7.0)
        range_guides = QCheckBox("两端数据范围虚线")
        range_guides.setChecked(bool(cfg.get("range_guides", True)))
        form.addRow("观测点颜色", obs_c)
        form.addRow("观测点大小", obs_ms)
        form.addRow("观测点透明度", obs_a)
        form.addRow("计算线颜色", calc_c)
        form.addRow("计算线线宽", calc_lw)
        form.addRow("背景线颜色", bg_c)
        form.addRow("背景线线宽", bg_lw)
        form.addRow("差值线颜色", diff_c)
        form.addRow("差值线线宽", diff_lw)
        form.addRow("Bragg 刻度线宽", bragg_lw)
        form.addRow(show_hkl)
        form.addRow("hkl 字号", hkl_font)
        form.addRow(range_guides)
        lay.addWidget(box)
        self._fields.update({
            "fit_obs_color": obs_c, "fit_obs_ms": obs_ms,
            "fit_obs_alpha": obs_a, "fit_calc_color": calc_c,
            "fit_calc_lw": calc_lw, "fit_bg_color": bg_c,
            "fit_bg_lw": bg_lw, "fit_diff_color": diff_c,
            "fit_diff_lw": diff_lw, "fit_bragg_lw": bragg_lw,
            "fit_show_hkl": show_hkl, "fit_hkl_font": hkl_font,
            "fit_range_guides": range_guides})
        for w in (obs_c, obs_ms, obs_a, calc_c, calc_lw, bg_c, bg_lw,
                  diff_c, diff_lw, bragg_lw, show_hkl, hkl_font,
                  range_guides):
            if isinstance(w, QComboBox):
                w.currentIndexChanged.connect(
                    lambda _i: self._on_fit_style_changed())
            elif isinstance(w, QCheckBox):
                w.toggled.connect(
                    lambda _on: self._on_fit_style_changed())
            else:
                w.valueChanged.connect(
                    lambda _v: self._on_fit_style_changed())

    def _on_fit_style_changed(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "fit_obs_color" not in f:
            return
        style = get_style(dock)
        cfg = style.get("fit")
        if not isinstance(cfg, dict):
            cfg = {}
            style["fit"] = cfg
        cfg.update({
            "obs_color": f["fit_obs_color"].currentData() or "#333333",
            "obs_ms": float(f["fit_obs_ms"].value()),
            "obs_alpha": float(f["fit_obs_alpha"].value()),
            "calc_color": f["fit_calc_color"].currentData() or "#1f5fa8",
            "calc_lw": float(f["fit_calc_lw"].value()),
            "bg_color": f["fit_bg_color"].currentData() or "#d0544e",
            "bg_lw": float(f["fit_bg_lw"].value()),
            "diff_color": f["fit_diff_color"].currentData() or "#1f5fa8",
            "diff_lw": float(f["fit_diff_lw"].value()),
            "bragg_lw": float(f["fit_bragg_lw"].value()),
            "show_hkl": bool(f["fit_show_hkl"].isChecked()),
            "hkl_font": float(f["fit_hkl_font"].value()),
            "range_guides": bool(f["fit_range_guides"].isChecked()),
        })
        self._apply_style()

    def _default_inset_config(self, dock, ax) -> dict:
        try:
            xlo, xhi = ax.get_xlim()
            ylo, yhi = ax.get_ylim()
            xlo, xhi = float(min(xlo, xhi)), float(max(xlo, xhi))
            ylo, yhi = float(ylo), float(yhi)
        except Exception:                          # noqa: BLE001
            xlo, xhi, ylo, yhi = 0.0, 1.0, 0.0, 1.0
        pkx = (xlo + xhi) / 2.0
        try:
            best_y = None
            for ln in _data_lines(ax):
                xd = np.asarray(ln.get_xdata(), dtype=float)
                yd = np.asarray(ln.get_ydata(), dtype=float)
                if xd.size == 0 or yd.size != xd.size:
                    continue
                good = np.isfinite(xd) & np.isfinite(yd)
                if not np.any(good):
                    continue
                idx = int(np.argmax(yd[good]))
                yv = float(yd[good][idx])
                if best_y is None or yv > best_y:
                    best_y = yv
                    pkx = float(xd[good][idx])
        except Exception:                          # noqa: BLE001
            pass
        span = abs(xhi - xlo) or 1.0
        half = max(0.04 * span, 0.05)
        x0 = max(xlo, min(xhi, pkx - half))
        x1 = min(xhi, max(xlo, pkx + half))
        if x1 <= x0:
            x0, x1 = xlo, xhi
        return {"show": True, "x0": x0, "x1": x1, "y0": ylo, "y1": yhi,
                "auto_y": True, "pos": "upper right", "w": 0.32, "h": 0.32}

    def _build_inset_group(self, lay, dock, ax) -> None:
        style = get_style(dock)
        cfg = style.get("inset")
        if not isinstance(cfg, dict):
            cfg = {}
        defaults = self._default_inset_config(dock, ax)
        show = bool(cfg.get("show", False))
        box = QGroupBox("放大插图")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        chk = QCheckBox("启用放大插图（1D/曲线）")
        chk.setObjectName("draw_inset_show")
        chk.setChecked(show)
        form.addRow(chk)
        spin_vals = {}
        for key, label, dflt in (
                ("inset_x0", "X 下限", cfg.get("x0", defaults["x0"])),
                ("inset_x1", "X 上限", cfg.get("x1", defaults["x1"])),
                ("inset_y0", "Y 下限", cfg.get("y0", defaults["y0"])),
                ("inset_y1", "Y 上限", cfg.get("y1", defaults["y1"]))):
            sp = QDoubleSpinBox()
            sp.setRange(-1e9, 1e9)
            sp.setDecimals(4)
            sp.setSingleStep(0.05)
            sp.setKeyboardTracking(False)
            try:
                sp.setValue(float(dflt))
            except (TypeError, ValueError):
                pass
            form.addRow(label, sp)
            spin_vals[key] = sp
        auto_y = QCheckBox("Y 范围自动（按选中 X 内曲线）")
        auto_y.setChecked(bool(cfg.get("auto_y", True)))
        form.addRow(auto_y)
        pos = QComboBox()
        for label, value in (("右上", "upper right"), ("左上", "upper left"),
                             ("右下", "lower right"),
                             ("左下", "lower left")):
            pos.addItem(label, value)
        pidx = pos.findData(str(cfg.get("pos") or "upper right"))
        pos.setCurrentIndex(pidx if pidx >= 0 else 0)
        form.addRow("位置", pos)
        w_spin = QDoubleSpinBox()
        h_spin = QDoubleSpinBox()
        for sp, key in ((w_spin, "w"), (h_spin, "h")):
            sp.setRange(0.12, 0.60)
            sp.setDecimals(2)
            sp.setSingleStep(0.02)
            sp.setKeyboardTracking(False)
            try:
                sp.setValue(float(cfg.get(key) or 0.32))
            except (TypeError, ValueError):
                sp.setValue(0.32)
            form.addRow("宽度占比" if key == "w" else "高度占比", sp)
        v.addLayout(form)
        lay.addWidget(box)
        self._fields.update({
            "inset_show": chk, "inset_auto_y": auto_y,
            "inset_pos": pos, "inset_w": w_spin, "inset_h": h_spin,
            **spin_vals})
        self._set_inset_fields_enabled(show, auto_y.isChecked())

        def _changed(*_args):
            self._on_inset_field_changed()

        chk.toggled.connect(_changed)
        auto_y.toggled.connect(_changed)
        pos.currentIndexChanged.connect(_changed)
        for sp in (w_spin, h_spin, *spin_vals.values()):
            sp.valueChanged.connect(_changed)

    def _set_inset_fields_enabled(self, show: bool, auto_y: bool) -> None:
        f = self._fields
        for key in ("inset_pos", "inset_w", "inset_h",
                    "inset_x0", "inset_x1", "inset_auto_y"):
            w = f.get(key)
            if w is not None:
                w.setEnabled(bool(show))
        for key in ("inset_y0", "inset_y1"):
            w = f.get(key)
            if w is not None:
                w.setEnabled(bool(show) and not bool(auto_y))

    def _on_inset_field_changed(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        f = self._fields
        if dock is None or "inset_show" not in f:
            return
        show = bool(f["inset_show"].isChecked())
        auto_y = bool(f["inset_auto_y"].isChecked())
        self._set_inset_fields_enabled(show, auto_y)
        style = get_style(dock)
        cfg = dict(style.get("inset") or {})
        cfg["show"] = show
        cfg["x0"] = float(f["inset_x0"].value())
        cfg["x1"] = float(f["inset_x1"].value())
        cfg["auto_y"] = auto_y
        cfg["y0"] = float(f["inset_y0"].value())
        cfg["y1"] = float(f["inset_y1"].value())
        cfg["pos"] = f["inset_pos"].currentData() or "upper right"
        cfg["w"] = float(f["inset_w"].value())
        cfg["h"] = float(f["inset_h"].value())
        style["inset"] = cfg
        self._apply_style()

    def _build_annotations_groups(self, lay, dock, ax) -> None:
        style = get_style(dock)
        try:
            xlo, xhi = ax.get_xlim()
            ylo, yhi = ax.get_ylim()
            xc, yc = (float(xlo) + float(xhi)) / 2.0, (
                float(ylo) + float(yhi)) / 2.0
        except Exception:                          # noqa: BLE001
            xc = yc = 0.0

        # 参考线
        box = QGroupBox("参考线")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        orient = QComboBox()
        orient.addItem("竖线（X 值）", "v")
        orient.addItem("横线（Y 值）", "h")
        value = QDoubleSpinBox()
        value.setRange(-1e9, 1e9)
        value.setDecimals(3)
        value.setSingleStep(0.1)
        value.setKeyboardTracking(False)
        value.setValue(xc)
        label = QLineEdit()
        label.setPlaceholderText("可选：如 LiF (200) / PDF #12")
        ref_dir, ref_flip_btn, ref_dir_row = (
            self._annotation_direction_widget("ref", 90, 90))
        form.addRow("方向", orient)
        form.addRow("数值", value)
        form.addRow("标签", label)
        form.addRow("标签方向", ref_dir_row)
        v.addLayout(form)

        def _orient_changed():
            if self._syncing:
                return
            d = self._current_dock()
            if d is None:
                return
            # 换方向（竖/横）时标签方向回到该方向的默认朝向
            is_h = orient.currentData() == "h"
            self._set_direction_combo(ref_dir, 0 if is_h else 90, 0)
            try:
                a = _first_axes(_content(d))
                if a is None:
                    return
                lo, hi = (a.get_ylim() if orient.currentData() == "h"
                          else a.get_xlim())
                value.setValue((float(lo) + float(hi)) / 2.0)
            except Exception:                      # noqa: BLE001
                pass

        orient.currentIndexChanged.connect(lambda _i: _orient_changed())
        add_row = QHBoxLayout()
        add_btn = QPushButton("添加")
        upd_btn = QPushButton("更新选中")
        del_btn = QPushButton("删除选中")
        add_row.addWidget(add_btn)
        add_row.addWidget(upd_btn)
        add_row.addWidget(del_btn)
        v.addLayout(add_row)
        ref_list = QListWidget()
        ref_list.setObjectName("draw_ref_list")
        ref_list.setMaximumHeight(96)
        v.addWidget(ref_list)
        ref_list.itemSelectionChanged.connect(self._load_ref_fields_from_selection)
        lay.addWidget(box)

        # 文字标注
        box2 = QGroupBox("文字标注")
        v2 = QVBoxLayout(box2)
        form2 = QFormLayout()
        form2.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                                | Qt.AlignmentFlag.AlignVCenter)
        tx = QDoubleSpinBox()
        ty = QDoubleSpinBox()
        for spin, val in ((tx, xc), (ty, yc)):
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(3)
            spin.setSingleStep(0.1)
            spin.setKeyboardTracking(False)
            spin.setValue(val)
        ttext = QLineEdit()
        ttext.setPlaceholderText("要写进图里的文字")
        text_dir, text_flip_btn, text_dir_row = (
            self._annotation_direction_widget("text", 0, 0))
        form2.addRow("X", tx)
        form2.addRow("Y", ty)
        form2.addRow("文字", ttext)
        form2.addRow("文字方向", text_dir_row)
        v2.addLayout(form2)
        row2 = QHBoxLayout()
        add_t_btn = QPushButton("添加")
        upd_t_btn = QPushButton("更新选中")
        del_t_btn = QPushButton("删除选中")
        row2.addWidget(add_t_btn)
        row2.addWidget(upd_t_btn)
        row2.addWidget(del_t_btn)
        v2.addLayout(row2)
        text_list = QListWidget()
        text_list.setObjectName("draw_text_list")
        text_list.setMaximumHeight(96)
        v2.addWidget(text_list)
        text_list.itemSelectionChanged.connect(
            self._load_text_fields_from_selection)
        lay.addWidget(box2)

        self._fields.update({
            "ref_orient": orient, "ref_value": value, "ref_label": label,
            "ref_dir": ref_dir, "ref_flip_btn": ref_flip_btn,
            "ref_list": ref_list, "text_x": tx, "text_y": ty,
            "text_text": ttext, "text_dir": text_dir,
            "text_flip_btn": text_flip_btn, "text_list": text_list})
        add_btn.clicked.connect(self._add_ref_line_from_fields)
        upd_btn.clicked.connect(self._update_ref_line_from_fields)
        del_btn.clicked.connect(self._delete_ref_line)
        add_t_btn.clicked.connect(self._add_text_from_fields)
        upd_t_btn.clicked.connect(self._update_text_from_fields)
        del_t_btn.clicked.connect(self._delete_text)
        self._refresh_annotation_lists()

    def _refresh_annotation_lists(self) -> None:
        dock = self._current_dock()
        f = self._fields
        if dock is None or "ref_list" not in f:
            return
        style = get_style(dock)
        self._syncing = True
        try:
            rl = f["ref_list"]
            rl.clear()
            for item in style.get("ref_lines") or []:
                if not isinstance(item, dict):
                    continue
                orient = "h" if item.get("orientation") == "h" else "v"
                axis = "y" if orient == "h" else "x"
                lab = str(item.get("label") or "").strip()
                txt = f"{'横线' if orient == 'h' else '竖线'} {axis} = {item.get('value')}"
                if lab:
                    txt += f"  ·  {lab}"
                rl.addItem(txt)
            tl = f["text_list"]
            tl.clear()
            for item in style.get("texts") or []:
                if not isinstance(item, dict):
                    continue
                tl.addItem(f"({item.get('x')}, {item.get('y')})  "
                           f"{item.get('text', '')}")
            sl = f.get("span_list")
            if sl is not None:
                sl.clear()
                for item in style.get("spans") or []:
                    if not isinstance(item, dict):
                        continue
                    orient = "h" if item.get("orientation") == "h" else "v"
                    axis = "Y" if orient == "h" else "X"
                    sl.addItem(f"{axis} 区间 [{item.get('lo')}, "
                               f"{item.get('hi')}]")
            al = f.get("arrow_list")
            if al is not None:
                al.clear()
                for item in style.get("arrows") or []:
                    if not isinstance(item, dict):
                        continue
                    txt = (f"({item.get('x0')}, {item.get('y0')}) → "
                           f"({item.get('x1')}, {item.get('y1')})")
                    if str(item.get("text") or "").strip():
                        txt += f"  ·  {item['text']}"
                    al.addItem(txt)
            bl = f.get("box_list")
            if bl is not None:
                bl.clear()
                for item in style.get("boxes") or []:
                    if not isinstance(item, dict):
                        continue
                    txt = (f"x={item.get('x')}, y={item.get('y')}, "
                           f"w={item.get('w')}, h={item.get('h')}")
                    if str(item.get("text") or "").strip():
                        txt += f"  ·  {item['text']}"
                    bl.addItem(txt)
        finally:
            self._syncing = False

    def add_ref_line(self, orientation: str = "v", value=None,
                     label: str = "", rot=None) -> None:
        """添加一条参考线（测试与面板按钮共用）。"""
        dock = self._current_dock()
        if dock is None:
            return
        if value is None:
            ax = _first_axes(_content(dock))
            try:
                lo, hi = (ax.get_ylim() if orientation == "h"
                          else ax.get_xlim())
                value = (float(lo) + float(hi)) / 2.0
            except Exception:                      # noqa: BLE001
                value = 0.0
        try:
            val = float(value)
        except (TypeError, ValueError):
            self.status_label.setText("参考线数值无效")
            return
        style = get_style(dock)
        lines = list(style.get("ref_lines") or [])
        orient = "h" if orientation == "h" else "v"
        rot_v = _clean_rot(rot, 0 if orient == "h" else 90)
        lines.append({"orientation": orient, "value": val,
                      "label": str(label or "").strip(), "rot": rot_v})
        style["ref_lines"] = lines
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已添加参考线")

    def remove_ref_line(self, index: int) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        lines = list(style.get("ref_lines") or [])
        if 0 <= index < len(lines):
            lines.pop(index)
            style["ref_lines"] = lines
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已删除参考线")

    def _add_ref_line_from_fields(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "ref_orient" not in f:
            return
        orient = f["ref_orient"].currentData() or "v"
        self.add_ref_line(orient, f["ref_value"].value(),
                          f["ref_label"].text(),
                          rot=self._direction_deg(
                              f.get("ref_dir"), 0 if orient == "h" else 90))
        self._syncing = True
        try:
            f["ref_label"].setText("")
        finally:
            self._syncing = False

    def _delete_ref_line(self) -> None:
        f = self._fields
        if "ref_list" not in f:
            return
        row = f["ref_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一条参考线")
            return
        self.remove_ref_line(row)

    def _load_ref_fields_from_selection(self) -> None:
        if self._syncing:
            return
        f = self._fields
        dock = self._current_dock()
        if dock is None or "ref_list" not in f:
            return
        row = f["ref_list"].currentRow()
        lines = list(get_style(dock).get("ref_lines") or [])
        if not (0 <= row < len(lines)) or not isinstance(lines[row], dict):
            return
        item = lines[row]
        self._syncing = True
        try:
            idx = f["ref_orient"].findData(
                "h" if item.get("orientation") == "h" else "v")
            f["ref_orient"].setCurrentIndex(max(0, idx))
            try:
                f["ref_value"].setValue(float(item.get("value", 0.0)))
            except (TypeError, ValueError):
                pass
            f["ref_label"].setText(str(item.get("label") or ""))
            orient_v = "h" if item.get("orientation") == "h" else "v"
            self._set_direction_combo(
                f.get("ref_dir"), item.get("rot"),
                0 if orient_v == "h" else 90)
        finally:
            self._syncing = False

    def update_ref_line(self, index: int, orientation: str = "v",
                        value=None, label: str = "", rot=None) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        lines = list(style.get("ref_lines") or [])
        if not (0 <= index < len(lines)):
            return
        try:
            val = float(value)
        except (TypeError, ValueError):
            self.status_label.setText("参考线数值无效")
            return
        old = lines[index] if isinstance(lines[index], dict) else {}
        new = dict(old)
        orient = "h" if orientation == "h" else "v"
        old_orient = "h" if old.get("orientation") == "h" else "v"
        new.update({"orientation": orient, "value": val,
                    "label": str(label or "").strip()})
        if rot is not None:
            new["rot"] = _clean_rot(rot, 0 if orient == "h" else 90)
        elif old_orient != orient or "rot" not in new:
            new["rot"] = 0 if orient == "h" else 90
        lines[index] = new
        style["ref_lines"] = lines
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已更新参考线")

    def _update_ref_line_from_fields(self) -> None:
        f = self._fields
        if "ref_list" not in f:
            return
        row = f["ref_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一条参考线")
            return
        orient = f["ref_orient"].currentData() or "v"
        self.update_ref_line(
            row, orient, f["ref_value"].value(), f["ref_label"].text(),
            rot=self._direction_deg(
                f.get("ref_dir"), 0 if orient == "h" else 90))

    def _load_text_fields_from_selection(self) -> None:
        if self._syncing:
            return
        f = self._fields
        dock = self._current_dock()
        if dock is None or "text_list" not in f:
            return
        row = f["text_list"].currentRow()
        texts = list(get_style(dock).get("texts") or [])
        if not (0 <= row < len(texts)) or not isinstance(texts[row], dict):
            return
        item = texts[row]
        self._syncing = True
        try:
            try:
                f["text_x"].setValue(float(item.get("x", 0.0)))
                f["text_y"].setValue(float(item.get("y", 0.0)))
            except (TypeError, ValueError):
                pass
            f["text_text"].setText(str(item.get("text") or ""))
            self._set_direction_combo(
                f.get("text_dir"), item.get("rot"), 0)
        finally:
            self._syncing = False

    def update_text_annotation(self, index: int, x, y, text: str,
                               rot=None) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        content = str(text or "").strip()
        if not content:
            self.status_label.setText("文字内容不能为空")
            return
        try:
            xv, yv = float(x), float(y)
        except (TypeError, ValueError):
            self.status_label.setText("文字坐标无效")
            return
        style = get_style(dock)
        texts = list(style.get("texts") or [])
        if not (0 <= index < len(texts)):
            return
        old = texts[index] if isinstance(texts[index], dict) else {}
        new = dict(old)
        new.update({"x": xv, "y": yv, "text": content})
        if rot is not None:
            new["rot"] = _clean_rot(rot, 0)
        texts[index] = new
        style["texts"] = texts
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已更新文字标注")

    def _update_text_from_fields(self) -> None:
        f = self._fields
        if "text_list" not in f:
            return
        row = f["text_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一条文字")
            return
        self.update_text_annotation(
            row, f["text_x"].value(), f["text_y"].value(),
            f["text_text"].text(),
            rot=self._direction_deg(f.get("text_dir"), 0))

    def add_text_annotation(self, x, y, text: str, rot=None) -> None:
        """添加一条图内文字标注（数据坐标，可选文字方向 rot 度）。"""
        dock = self._current_dock()
        if dock is None:
            return
        content = str(text or "").strip()
        if not content:
            self.status_label.setText("文字内容不能为空")
            return
        try:
            xv, yv = float(x), float(y)
        except (TypeError, ValueError):
            self.status_label.setText("文字坐标无效")
            return
        style = get_style(dock)
        texts = list(style.get("texts") or [])
        texts.append({"x": xv, "y": yv, "text": content,
                      "rot": _clean_rot(rot if rot is not None else 0, 0)})
        style["texts"] = texts
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已添加文字标注")

    def remove_text_annotation(self, index: int) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        texts = list(style.get("texts") or [])
        if 0 <= index < len(texts):
            texts.pop(index)
            style["texts"] = texts
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已删除文字标注")

    def _add_text_from_fields(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "text_x" not in f:
            return
        self.add_text_annotation(
            f["text_x"].value(), f["text_y"].value(), f["text_text"].text(),
            rot=self._direction_deg(f.get("text_dir"), 0))
        self._syncing = True
        try:
            f["text_text"].setText("")
        finally:
            self._syncing = False

    def _delete_text(self) -> None:
        f = self._fields
        if "text_list" not in f:
            return
        row = f["text_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一条文字")
            return
        self.remove_text_annotation(row)

    def _build_peak_label_group(self, lay, dock) -> None:
        style = get_style(dock)
        box = QGroupBox("峰位标注（1D）")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        mode = QComboBox()
        mode.setObjectName("draw_peak_label_mode")
        mode.addItem("不显示", "off")
        mode.addItem("2θ（度）", "theta")
        mode.addItem("2θ + d 值", "both")
        mode.addItem("d 值（Å）", "d")
        cur = str(style.get("peak_label_mode") or "off")
        idx = mode.findData(cur)
        mode.setCurrentIndex(idx if idx >= 0 else 0)
        mode.setToolTip("用 1D 寻峰参数自动标峰；不需要先在参数面板勾选"
                        "「显示峰位」。与原有峰位标签互斥（二选一）")
        form.addRow("标注内容", mode)
        peak_dir, peak_flip_btn, peak_dir_row = (
            self._global_direction_widget(
                "peak_label_rotation", "draw_peak_label",
                style.get("peak_label_rotation"), 90.0))
        form.addRow("文字方向", peak_dir_row)
        hint = QLabel("自动使用当前 1D 寻峰参数；下方可双击改标签文字、"
                      "取消勾选隐藏单个峰。")
        hint.setWordWrap(True)
        theme.hint(hint)
        form.addRow(hint)
        v.addLayout(form)
        row = QHBoxLayout()
        refresh_btn = QPushButton("刷新峰列表")
        row.addWidget(refresh_btn)
        row.addStretch(1)
        v.addLayout(row)
        peak_list = QListWidget()
        peak_list.setObjectName("draw_peak_list")
        peak_list.setMaximumHeight(124)
        peak_list.setToolTip("双击文字可编辑；取消勾选=隐藏该峰标签")
        v.addWidget(peak_list)
        lay.addWidget(box)
        self._fields["peak_label_mode"] = mode
        self._fields["peak_label_list"] = peak_list
        self._fields["peak_dir"] = peak_dir
        self._fields["peak_flip_btn"] = peak_flip_btn
        mode.currentIndexChanged.connect(
            lambda _i, c=mode: self._on_peak_mode_changed(c))
        refresh_btn.clicked.connect(self._fill_peak_label_list)
        peak_list.itemChanged.connect(self._on_peak_item_changed)
        self._fill_peak_label_list()

    def _peak_wavelength(self):
        try:
            from xrd_toolkit.gui.state.processing import _collect_geometry
            return float(
                (_collect_geometry(self.window) or {}).get("wavelength_m"))
        except Exception:                          # noqa: BLE001
            try:
                return float(self.window.config["geometry"]["wavelength_m"])
            except Exception:                      # noqa: BLE001
                return None

    def _auto_peak_label(self, theta: float, d_val, mode: str) -> str:
        if mode == "theta":
            return f"{theta:.2f}°"
        if mode == "d":
            return f"{d_val:.3f} Å" if d_val is not None else f"{theta:.2f}°"
        if d_val is None:
            return f"{theta:.2f}°"
        return f"{theta:.2f}°\n{d_val:.3f} Å"

    def _fill_peak_label_list(self) -> None:
        dock = self._current_dock()
        f = self._fields
        listw = f.get("peak_label_list")
        if dock is None or listw is None:
            return
        peaks = []
        try:
            from xrd_toolkit.gui.peak_view import detect_peaks_for_dock
            peaks = list(getattr(dock, "detected_peaks", None) or [])
            if not peaks:
                peaks = detect_peaks_for_dock(self.window, dock, force=True)
        except Exception:                          # noqa: BLE001
            peaks = []
        wavelength = self._peak_wavelength()
        style = get_style(dock)
        mode = str(style.get("peak_label_mode") or "off")
        disp_mode = "both" if mode == "off" else mode
        overrides = style.get("peak_label_overrides") or {}
        self._syncing = True
        try:
            listw.clear()
            for peak in peaks:
                try:
                    theta = float(peak.center)
                except Exception:                  # noqa: BLE001
                    continue
                d_val = None
                if wavelength and wavelength > 0:
                    import math
                    s_theta = math.sin(math.radians(theta / 2.0))
                    if s_theta > 0:
                        d_val = wavelength * 1e10 / (2.0 * s_theta)
                auto = self._auto_peak_label(theta, d_val, disp_mode)
                key = f"{theta:.3f}"
                ov = overrides.get(key) if isinstance(overrides, dict) else None
                text = auto
                show = True
                if isinstance(ov, dict):
                    if str(ov.get("text") or "").strip():
                        text = str(ov["text"])
                    show = ov.get("show") is not False
                it = QListWidgetItem(text)
                it.setFlags(it.flags()
                            | Qt.ItemFlag.ItemIsEditable
                            | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if show
                                 else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, key)
                it.setToolTip("双击修改标签文字；取消勾选 = 隐藏该峰标签")
                listw.addItem(it)
        finally:
            self._syncing = False

    def _on_peak_mode_changed(self, combo) -> None:
        if self._syncing:
            return
        self._on_style_combo("peak_label_mode",
                             combo.currentData() if combo is not None
                             else "off")
        self._fill_peak_label_list()

    def _on_peak_item_changed(self, item) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return
        style = get_style(dock)
        overrides = dict(style.get("peak_label_overrides") or {})
        entry = dict(overrides.get(str(key)) or {})
        entry["text"] = item.text().strip()
        entry["show"] = item.checkState() == Qt.CheckState.Checked
        overrides[str(key)] = entry
        style["peak_label_overrides"] = overrides
        self._apply_style()
        self.status_label.setText("已更新峰位标签")

    @staticmethod
    def _format_hkl_label(hkl) -> str:
        try:
            vals = [int(round(float(v))) for v in list(hkl)[:3]]
        except Exception:                          # noqa: BLE001
            return ""
        if len(vals) < 3:
            return ""
        if any(v < 0 for v in vals) or any(abs(v) > 9 for v in vals):
            return "(" + " ".join(str(v) for v in vals) + ")"
        return "(" + "".join(str(v) for v in vals) + ")"

    def _selected_phase_rows_same_curve(self, dock):
        pe = getattr(self.window, "phase_editor", None)
        if pe is None:
            return []
        try:
            rows = pe._selected_rows()
        except Exception:                          # noqa: BLE001
            rows = list(getattr(pe, "rows", None) or [])[:1]
        if not rows:
            return []
        try:
            curve = getattr(pe, "curve", None)
            last = getattr(dock, "last_tth", None)
            if curve is not None and last is not None:
                c0 = np.asarray(curve[0], dtype=float)
                l0 = np.asarray(last, dtype=float)
                if c0.shape != l0.shape or not np.allclose(
                        c0, l0, rtol=1e-5, atol=1e-4, equal_nan=True):
                    return []
        except Exception:                          # noqa: BLE001
            return []
        return list(rows)

    def _hkl_source_items(self, dock, key: str):
        """从精修结果 / 物相筛选数据收集 (2θ, hkl)，默认自动带入。"""
        items = []
        xlo, xhi = None, None
        try:
            ax = _first_axes(_content(dock))
            xlo, xhi = ax.get_xlim()
            xlo, xhi = float(min(xlo, xhi)), float(max(xlo, xhi))
        except Exception:                          # noqa: BLE001
            xlo = xhi = None

        def _in_range(x):
            if xlo is None or xhi is None:
                return True
            span = max(xhi - xlo, 1e-9)
            return xlo - 0.02 * span <= x <= xhi + 0.02 * span

        # 1) 精修结果（对准当前 1D 面板；或外部精修图）
        try:
            ed = getattr(self.window, "refine_editor", None)
            result = getattr(ed, "result", None) if ed is not None else None
            if result is not None:
                meta = getattr(ed, "_fit_meta", None) or {}
                curve_key = meta.get("curve_key")
                if curve_key is None and ed is not None:
                    try:
                        curve_key = ed.curve_combo.currentData()
                    except Exception:              # noqa: BLE001
                        curve_key = None
                match = (key == "external:refine" or curve_key == key
                         or str(curve_key or "") == str(key))
                if match:
                    tth = getattr(result, "peak_tth", None)
                    hkls = getattr(result, "peak_hkl", None)
                    if tth is not None and hkls is not None:
                        inten = getattr(result, "peak_intensities", None)
                        if inten is None or len(inten) != len(hkls):
                            inten = getattr(result, "peak_table_intensities",
                                            None)
                        rows = []
                        for i, (t, h) in enumerate(zip(tth, hkls)):
                            try:
                                xv = float(t)
                            except (TypeError, ValueError):
                                continue
                            lab = self._format_hkl_label(h)
                            if not lab or not _in_range(xv):
                                continue
                            iv = (float(inten[i])
                                  if inten is not None and i < len(inten)
                                  else 0.0)
                            rows.append((iv, xv, lab))
                        if rows:
                            rows.sort(key=lambda r: -r[0])
                            top = rows[:30] if any(r[0] > 0 for r in rows) \
                                else rows[:30]
                            phase = str(getattr(result, "phase_label", "")
                                        or "Main")
                            for _iv, xv, lab in sorted(top,
                                                       key=lambda r: r[1]):
                                items.append({"x": xv, "label": lab,
                                              "show": True, "phase": phase})
                    for label, tarr in (getattr(result, "extra_peak_tth",
                                                None) or {}).items():
                        harr = (getattr(result, "extra_peak_hkl", None)
                                or {}).get(label)
                        if tarr is None or harr is None:
                            continue
                        if len(tarr) != len(harr):
                            continue
                        rows = []
                        for t, h in zip(tarr, harr):
                            try:
                                xv = float(t)
                            except (TypeError, ValueError):
                                continue
                            lab = self._format_hkl_label(h)
                            if lab and _in_range(xv):
                                rows.append((xv, lab))
                        for xv, lab in rows[:30]:
                            items.append({"x": xv, "label": lab,
                                          "show": True,
                                          "phase": str(label)})
        except Exception:                          # noqa: BLE001
            pass
        if items:
            return items

        # 2) 物相筛选工作台当前选中的候选相（曲线与当前 1D 面板一致时）
        try:
            rows = self._selected_phase_rows_same_curve(dock)
            if rows:
                from xrd_toolkit.simulation import load_structure
                from xrd_toolkit.simulation import core as sim_core
                pe = getattr(self.window, "phase_editor", None)
                lam = float(getattr(pe, "_last_wavelength", None)
                            or 1.5406)
                try:
                    curve = getattr(pe, "curve", None)
                    lo, hi = (float(np.nanmin(curve[0])),
                              float(np.nanmax(curve[0])))
                except Exception:                  # noqa: BLE001
                    lo, hi = 0.0, 180.0
                for row in rows[:4]:
                    try:
                        structure = load_structure(str(row.path))
                        hkl, d0, _t, inten = sim_core.reflection_table(
                            structure, wavelength=lam,
                            two_theta_range=(lo, hi), nmax=10)
                    except Exception:              # noqa: BLE001
                        continue
                    inten = np.asarray(inten, dtype=float)
                    d0 = np.asarray(d0, dtype=float)
                    if inten.size and np.max(inten) > 0:
                        inten = inten / np.max(inten)
                    scale = float(getattr(row, "scale", 1.0) or 1.0)
                    zero = float(getattr(row, "zero_deg", None) or 0.0)
                    sin_t = np.clip(0.5 * lam / (d0 * scale), 0.0, 1.0)
                    tth = 2.0 * np.degrees(np.arcsin(sin_t)) + zero
                    keep = (inten >= 0.02) & np.isfinite(tth)
                    cand = []
                    for h, tt, ii in zip(hkl[keep], tth[keep], inten[keep]):
                        if not _in_range(float(tt)):
                            continue
                        lab = self._format_hkl_label(h)
                        if lab:
                            cand.append((float(ii), float(tt), lab))
                    cand.sort(key=lambda r: -r[0])
                    phase = str(getattr(row.path, "stem", row.path))
                    for _iv, tt, lab in sorted(cand[:30],
                                               key=lambda r: r[1]):
                        items.append({"x": tt, "label": lab, "show": True,
                                      "phase": phase})
                if items:
                    return items
        except Exception:                          # noqa: BLE001
            pass
        return items

    def _build_hkl_group(self, lay, dock) -> None:
        style = get_style(dock)
        auto_now = not isinstance(style.get("hkl_labels"), list)
        if auto_now:
            items = self._hkl_source_items(dock, self._current_key)
            style["hkl_labels"] = items
            try:
                self._style_baseline = deepcopy(style)
            except Exception:                      # noqa: BLE001
                pass
        box = QGroupBox("晶面指数（hkl）")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        hint = QLabel("默认从精修 / 物相数据自动带入；可双击改文字、"
                      "取消勾选隐藏、手动增删。")
        hint.setWordWrap(True)
        theme.hint(hint)
        form.addRow(hint)
        hx = QDoubleSpinBox()
        hx.setRange(-1e9, 1e9)
        hx.setDecimals(4)
        hx.setSingleStep(0.05)
        hx.setKeyboardTracking(False)
        htext = QLineEdit()
        htext.setPlaceholderText("如 (200)")
        hkl_dir, hkl_flip_btn, hkl_dir_row = (
            self._global_direction_widget(
                "hkl_label_rotation", "draw_hkl",
                style.get("hkl_label_rotation"), 90.0))
        form.addRow("2θ", hx)
        form.addRow("文字", htext)
        form.addRow("文字方向", hkl_dir_row)
        v.addLayout(form)
        row = QHBoxLayout()
        add_btn = QPushButton("添加")
        upd_btn = QPushButton("更新选中")
        del_btn = QPushButton("删除选中")
        row.addWidget(add_btn)
        row.addWidget(upd_btn)
        row.addWidget(del_btn)
        v.addLayout(row)
        row2 = QHBoxLayout()
        ref_btn = QPushButton("从数据源刷新")
        row2.addWidget(ref_btn)
        row2.addStretch(1)
        v.addLayout(row2)
        hkl_list = QListWidget()
        hkl_list.setObjectName("draw_hkl_list")
        hkl_list.setMaximumHeight(124)
        hkl_list.setToolTip("双击改 hkl 文字；取消勾选隐藏该标注")
        v.addWidget(hkl_list)
        lay.addWidget(box)
        self._fields.update({"hkl_x": hx, "hkl_text": htext,
                             "hkl_list": hkl_list,
                             "hkl_dir": hkl_dir,
                             "hkl_flip_btn": hkl_flip_btn})
        add_btn.clicked.connect(self._add_hkl_from_fields)
        upd_btn.clicked.connect(self._update_hkl_from_fields)
        del_btn.clicked.connect(self._delete_hkl)
        ref_btn.clicked.connect(self._refresh_hkl_from_source)
        hkl_list.itemChanged.connect(self._on_hkl_item_changed)
        hkl_list.itemSelectionChanged.connect(
            self._load_hkl_fields_from_selection)
        self._fill_hkl_list()
        if auto_now and style.get("hkl_labels"):
            try:
                prev = getattr(self.window, "_setting_limits", False)
                self.window._setting_limits = True
                try:
                    apply_plot_style(self.window, dock)
                finally:
                    self.window._setting_limits = prev
            except Exception:                      # noqa: BLE001
                pass

    def _fill_hkl_list(self) -> None:
        dock = self._current_dock()
        f = self._fields
        listw = f.get("hkl_list")
        if dock is None or listw is None:
            return
        style = get_style(dock)
        self._syncing = True
        try:
            listw.clear()
            for i, item in enumerate(style.get("hkl_labels") or []):
                if not isinstance(item, dict):
                    continue
                text = str(item.get("label") or "")
                it = QListWidgetItem(text)
                it.setFlags(it.flags()
                            | Qt.ItemFlag.ItemIsEditable
                            | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked
                                 if item.get("show") is not False
                                 else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, i)
                ph = str(item.get("phase") or "")
                it.setToolTip(
                    f"2θ = {item.get('x')}"
                    + (f" · {ph}" if ph else ""))
                listw.addItem(it)
        finally:
            self._syncing = False

    def _on_hkl_item_changed(self, item) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        if idx is None:
            return
        style = get_style(dock)
        items = list(style.get("hkl_labels") or [])
        if not (0 <= int(idx) < len(items)):
            return
        entry = dict(items[int(idx)])
        entry["label"] = item.text().strip()
        entry["show"] = item.checkState() == Qt.CheckState.Checked
        items[int(idx)] = entry
        style["hkl_labels"] = items
        self._redraw_style_default()
        self.status_label.setText("已更新晶面指数")

    def _load_hkl_fields_from_selection(self) -> None:
        if self._syncing:
            return
        f = self._fields
        dock = self._current_dock()
        if dock is None or "hkl_list" not in f:
            return
        row = f["hkl_list"].currentRow()
        items = list(get_style(dock).get("hkl_labels") or [])
        if not (0 <= row < len(items)) or not isinstance(items[row], dict):
            return
        item = items[row]
        self._syncing = True
        try:
            try:
                f["hkl_x"].setValue(float(item.get("x", 0.0)))
            except (TypeError, ValueError):
                pass
            f["hkl_text"].setText(str(item.get("label") or ""))
        finally:
            self._syncing = False

    def add_hkl_label(self, x, label: str, phase: str = "手动") -> None:
        dock = self._current_dock()
        if dock is None:
            return
        try:
            xv = float(x)
        except (TypeError, ValueError):
            self.status_label.setText("hkl 峰位无效")
            return
        text = str(label or "").strip()
        if not text:
            self.status_label.setText("hkl 文字不能为空")
            return
        style = get_style(dock)
        items = list(style.get("hkl_labels") or [])
        items.append({"x": xv, "label": text, "show": True,
                      "phase": str(phase or "手动")})
        style["hkl_labels"] = items
        self._redraw_style_default()
        self._fill_hkl_list()
        self.status_label.setText("已添加晶面指数")

    def update_hkl_label(self, index: int, x, label: str) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        items = list(style.get("hkl_labels") or [])
        if not (0 <= index < len(items)):
            return
        try:
            xv = float(x)
        except (TypeError, ValueError):
            self.status_label.setText("hkl 峰位无效")
            return
        text = str(label or "").strip()
        entry = dict(items[index])
        entry["x"] = xv
        entry.pop("pos", None)
        entry["label"] = text
        entry["show"] = bool(text)
        items[index] = entry
        style["hkl_labels"] = items
        self._redraw_style_default()
        self._fill_hkl_list()
        self.status_label.setText("已更新晶面指数")

    def remove_hkl_label(self, index: int) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        items = list(style.get("hkl_labels") or [])
        if 0 <= index < len(items):
            items.pop(index)
            style["hkl_labels"] = items
            self._redraw_style_default()
            self._fill_hkl_list()
            self.status_label.setText("已删除晶面指数")

    def _add_hkl_from_fields(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "hkl_x" not in f:
            return
        self.add_hkl_label(f["hkl_x"].value(), f["hkl_text"].text())
        self._syncing = True
        try:
            f["hkl_text"].setText("")
        finally:
            self._syncing = False

    def _update_hkl_from_fields(self) -> None:
        f = self._fields
        if "hkl_list" not in f:
            return
        row = f["hkl_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一个 hkl 标注")
            return
        self.update_hkl_label(row, f["hkl_x"].value(), f["hkl_text"].text())

    def _delete_hkl(self) -> None:
        f = self._fields
        if "hkl_list" not in f:
            return
        row = f["hkl_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一个 hkl 标注")
            return
        self.remove_hkl_label(row)

    def _refresh_hkl_from_source(self) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        items = self._hkl_source_items(dock, self._current_key)
        style = get_style(dock)
        style["hkl_labels"] = items
        self._redraw_style_default()
        self._fill_hkl_list()
        self.status_label.setText(
            f"已从数据源刷新 hkl 标注（{len(items)} 条）" if items
            else "没有找到精修 / 物相 hkl 数据")

    def _build_span_group(self, lay, dock, ax) -> None:
        style = get_style(dock)
        box = QGroupBox("阴影区间")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        try:
            xlo, xhi = ax.get_xlim()
            ylo, yhi = ax.get_ylim()
        except Exception:                          # noqa: BLE001
            xlo, xhi, ylo, yhi = 0.0, 1.0, 0.0, 1.0
        orient = QComboBox()
        orient.addItem("竖条带（X 区间）", "v")
        orient.addItem("横条带（Y 区间）", "h")
        lo = QDoubleSpinBox()
        hi = QDoubleSpinBox()
        for spin in (lo, hi):
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(3)
            spin.setSingleStep(0.1)
            spin.setKeyboardTracking(False)
        lo.setValue(float(xlo) + 0.3 * (float(xhi) - float(xlo)))
        hi.setValue(float(xlo) + 0.7 * (float(xhi) - float(xlo)))
        color = QComboBox()
        for label, hx in (("淡蓝", "#3b82f6"), ("淡红", "#ef4444"),
                          ("淡绿", "#10b981"), ("淡紫", "#8b5cf6"),
                          ("灰", "#6b7280")):
            color.addItem(label, hx)
        alpha = QDoubleSpinBox()
        alpha.setRange(0.02, 0.9)
        alpha.setDecimals(2)
        alpha.setSingleStep(0.02)
        alpha.setKeyboardTracking(False)
        alpha.setValue(0.16)
        form.addRow("方向", orient)
        form.addRow("下限", lo)
        form.addRow("上限", hi)
        form.addRow("颜色", color)
        form.addRow("透明度", alpha)
        v.addLayout(form)

        def _orient_changed():
            try:
                a = _first_axes(_content(self._current_dock())) \
                    if self._current_dock() is not None else None
                if a is None:
                    return
                a_lo, a_hi = (a.get_ylim() if orient.currentData() == "h"
                              else a.get_xlim())
                self._syncing = True
                try:
                    lo.setValue(float(a_lo) + 0.3 * (float(a_hi) - float(a_lo)))
                    hi.setValue(float(a_lo) + 0.7 * (float(a_hi) - float(a_lo)))
                finally:
                    self._syncing = False
            except Exception:                      # noqa: BLE001
                pass

        orient.currentIndexChanged.connect(lambda _i: _orient_changed())
        row = QHBoxLayout()
        add_btn = QPushButton("添加")
        upd_btn = QPushButton("更新选中")
        del_btn = QPushButton("删除选中")
        row.addWidget(add_btn)
        row.addWidget(upd_btn)
        row.addWidget(del_btn)
        v.addLayout(row)
        span_list = QListWidget()
        span_list.setObjectName("draw_span_list")
        span_list.setMaximumHeight(88)
        v.addWidget(span_list)
        span_list.itemSelectionChanged.connect(
            self._load_span_fields_from_selection)
        lay.addWidget(box)
        self._fields.update({
            "span_orient": orient, "span_lo": lo, "span_hi": hi,
            "span_color": color, "span_alpha": alpha,
            "span_list": span_list})
        add_btn.clicked.connect(self._add_span_from_fields)
        upd_btn.clicked.connect(self._update_span_from_fields)
        del_btn.clicked.connect(self._delete_span)
        self._refresh_annotation_lists()

    def add_span(self, orientation: str = "v", lo=None, hi=None,
                 color: str = "#3b82f6", alpha: float = 0.16) -> None:
        """添加一块阴影区间（测试与面板按钮共用）。"""
        dock = self._current_dock()
        if dock is None:
            return
        if lo is None or hi is None:
            ax = _first_axes(_content(dock))
            try:
                a_lo, a_hi = (ax.get_ylim() if orientation == "h"
                              else ax.get_xlim())
                lo = float(a_lo) + 0.3 * (float(a_hi) - float(a_lo))
                hi = float(a_lo) + 0.7 * (float(a_hi) - float(a_lo))
            except Exception:                      # noqa: BLE001
                lo, hi = 0.0, 1.0
        try:
            lo_v, hi_v = float(lo), float(hi)
        except (TypeError, ValueError):
            self.status_label.setText("阴影区间数值无效")
            return
        if lo_v > hi_v:
            lo_v, hi_v = hi_v, lo_v
        if hi_v <= lo_v:
            self.status_label.setText("阴影区间无效：上限需大于下限")
            return
        try:
            alpha_v = max(0.02, min(0.9, float(alpha)))
        except (TypeError, ValueError):
            alpha_v = 0.16
        style = get_style(dock)
        spans = list(style.get("spans") or [])
        spans.append({"orientation": "h" if orientation == "h" else "v",
                      "lo": lo_v, "hi": hi_v,
                      "color": str(color or "#3b82f6"),
                      "alpha": alpha_v})
        style["spans"] = spans
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已添加阴影区间")

    def remove_span(self, index: int) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        spans = list(style.get("spans") or [])
        if 0 <= index < len(spans):
            spans.pop(index)
            style["spans"] = spans
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已删除阴影区间")

    def _add_span_from_fields(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "span_orient" not in f:
            return
        self.add_span(f["span_orient"].currentData() or "v",
                      f["span_lo"].value(), f["span_hi"].value(),
                      f["span_color"].currentData() or "#3b82f6",
                      f["span_alpha"].value())

    def _delete_span(self) -> None:
        f = self._fields
        if "span_list" not in f:
            return
        row = f["span_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一块阴影区间")
            return
        self.remove_span(row)

    def _load_span_fields_from_selection(self) -> None:
        if self._syncing:
            return
        f = self._fields
        dock = self._current_dock()
        if dock is None or "span_list" not in f:
            return
        row = f["span_list"].currentRow()
        spans = list(get_style(dock).get("spans") or [])
        if not (0 <= row < len(spans)) or not isinstance(spans[row], dict):
            return
        item = spans[row]
        self._syncing = True
        try:
            idx = f["span_orient"].findData(
                "h" if item.get("orientation") == "h" else "v")
            f["span_orient"].setCurrentIndex(max(0, idx))
            try:
                f["span_lo"].setValue(float(item.get("lo", 0.0)))
                f["span_hi"].setValue(float(item.get("hi", 1.0)))
                if item.get("alpha") is not None:
                    f["span_alpha"].setValue(float(item["alpha"]))
            except (TypeError, ValueError):
                pass
            cidx = f["span_color"].findData(str(item.get("color") or ""))
            if cidx >= 0:
                f["span_color"].setCurrentIndex(cidx)
        finally:
            self._syncing = False

    def update_span(self, index: int, orientation: str = "v", lo=None,
                    hi=None, color: str = "#3b82f6",
                    alpha: float = 0.16) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        spans = list(style.get("spans") or [])
        if not (0 <= index < len(spans)):
            return
        try:
            lo_v, hi_v = float(lo), float(hi)
        except (TypeError, ValueError):
            self.status_label.setText("阴影区间数值无效")
            return
        if lo_v > hi_v:
            lo_v, hi_v = hi_v, lo_v
        if hi_v <= lo_v:
            self.status_label.setText("阴影区间无效：上限需大于下限")
            return
        try:
            alpha_v = max(0.02, min(0.9, float(alpha)))
        except (TypeError, ValueError):
            alpha_v = 0.16
        old = spans[index] if isinstance(spans[index], dict) else {}
        new = dict(old)
        new.update({"orientation": "h" if orientation == "h" else "v",
                    "lo": lo_v, "hi": hi_v,
                    "color": str(color or "#3b82f6"), "alpha": alpha_v})
        spans[index] = new
        style["spans"] = spans
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已更新阴影区间")

    def _update_span_from_fields(self) -> None:
        f = self._fields
        if "span_list" not in f:
            return
        row = f["span_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一块阴影区间")
            return
        self.update_span(row, f["span_orient"].currentData() or "v",
                         f["span_lo"].value(), f["span_hi"].value(),
                         f["span_color"].currentData() or "#3b82f6",
                         f["span_alpha"].value())

    # ── 箭头标注 ──────────────────────────────────────────────────
    def _build_arrow_group(self, lay, dock, ax) -> None:
        try:
            xlo, xhi = ax.get_xlim()
            ylo, yhi = ax.get_ylim()
            x0 = float(xlo) + 0.35 * (float(xhi) - float(xlo))
            x1 = float(xlo) + 0.65 * (float(xhi) - float(xlo))
            y0 = float(ylo) + 0.45 * (float(yhi) - float(ylo))
            y1 = float(ylo) + 0.75 * (float(yhi) - float(ylo))
        except Exception:                          # noqa: BLE001
            x0, y0, x1, y1 = 0.35, 0.45, 0.65, 0.75
        box = QGroupBox("箭头标注")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        spins = {}
        for key, label, val in (("arrow_x0", "起点 X", x0),
                                ("arrow_y0", "起点 Y", y0),
                                ("arrow_x1", "终点 X", x1),
                                ("arrow_y1", "终点 Y", y1)):
            spin = QDoubleSpinBox()
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(3)
            spin.setSingleStep(0.1)
            spin.setKeyboardTracking(False)
            spin.setValue(float(val))
            form.addRow(label, spin)
            spins[key] = spin
        text = QLineEdit()
        text.setPlaceholderText("可选：箭头旁文字")
        color = QComboBox()
        for label, hx in (("深灰", "#1f2937"), ("红", "#c0392b"),
                          ("蓝", "#1f5fa8"), ("绿", "#2a9d8f"),
                          ("紫", "#7c3aed")):
            color.addItem(label, hx)
        arrow_dir, arrow_flip_btn, arrow_dir_row = (
            self._annotation_direction_widget("arrow", 0, 0))
        form.addRow("文字", text)
        form.addRow("文字方向", arrow_dir_row)
        form.addRow("颜色", color)
        v.addLayout(form)
        row = QHBoxLayout()
        add_btn = QPushButton("添加")
        upd_btn = QPushButton("更新选中")
        del_btn = QPushButton("删除选中")
        row.addWidget(add_btn)
        row.addWidget(upd_btn)
        row.addWidget(del_btn)
        v.addLayout(row)
        arrow_list = QListWidget()
        arrow_list.setObjectName("draw_arrow_list")
        arrow_list.setMaximumHeight(88)
        v.addWidget(arrow_list)
        lay.addWidget(box)
        self._fields.update(spins)
        self._fields.update({"arrow_text": text, "arrow_color": color,
                             "arrow_dir": arrow_dir,
                             "arrow_flip_btn": arrow_flip_btn,
                             "arrow_list": arrow_list})
        add_btn.clicked.connect(self._add_arrow_from_fields)
        upd_btn.clicked.connect(self._update_arrow_from_fields)
        del_btn.clicked.connect(self._delete_arrow)
        arrow_list.itemSelectionChanged.connect(
            self._load_arrow_fields_from_selection)
        self._refresh_annotation_lists()

    def add_arrow(self, x0, y0, x1, y1, text: str = "",
                  color: str = "#1f2937", rot=None) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        try:
            vals = [float(x0), float(y0), float(x1), float(y1)]
        except (TypeError, ValueError):
            self.status_label.setText("箭头坐标无效")
            return
        style = get_style(dock)
        arrows = list(style.get("arrows") or [])
        arrows.append({"x0": vals[0], "y0": vals[1],
                       "x1": vals[2], "y1": vals[3],
                       "text": str(text or "").strip(),
                       "color": str(color or "#1f2937"),
                       "rot": _clean_rot(rot if rot is not None else 0, 0)})
        style["arrows"] = arrows
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已添加箭头标注")

    def update_arrow(self, index: int, x0, y0, x1, y1, text: str = "",
                     color: str = "#1f2937", rot=None) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        arrows = list(style.get("arrows") or [])
        if not (0 <= index < len(arrows)):
            return
        try:
            vals = [float(x0), float(y0), float(x1), float(y1)]
        except (TypeError, ValueError):
            self.status_label.setText("箭头坐标无效")
            return
        old = arrows[index] if isinstance(arrows[index], dict) else {}
        new = dict(old)
        new.update({"x0": vals[0], "y0": vals[1],
                    "x1": vals[2], "y1": vals[3],
                    "text": str(text or "").strip(),
                    "color": str(color or "#1f2937")})
        if rot is not None:
            new["rot"] = _clean_rot(rot, 0)
        arrows[index] = new
        style["arrows"] = arrows
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已更新箭头标注")

    def remove_arrow(self, index: int) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        arrows = list(style.get("arrows") or [])
        if 0 <= index < len(arrows):
            arrows.pop(index)
            style["arrows"] = arrows
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已删除箭头标注")

    def _add_arrow_from_fields(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "arrow_x0" not in f:
            return
        self.add_arrow(f["arrow_x0"].value(), f["arrow_y0"].value(),
                       f["arrow_x1"].value(), f["arrow_y1"].value(),
                       f["arrow_text"].text(),
                       f["arrow_color"].currentData() or "#1f2937",
                       rot=self._direction_deg(f.get("arrow_dir"), 0))
        self._syncing = True
        try:
            f["arrow_text"].setText("")
        finally:
            self._syncing = False

    def _update_arrow_from_fields(self) -> None:
        f = self._fields
        if "arrow_list" not in f:
            return
        row = f["arrow_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一条箭头")
            return
        self.update_arrow(row, f["arrow_x0"].value(), f["arrow_y0"].value(),
                          f["arrow_x1"].value(), f["arrow_y1"].value(),
                          f["arrow_text"].text(),
                          f["arrow_color"].currentData() or "#1f2937",
                          rot=self._direction_deg(f.get("arrow_dir"), 0))

    def _delete_arrow(self) -> None:
        f = self._fields
        if "arrow_list" not in f:
            return
        row = f["arrow_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一条箭头")
            return
        self.remove_arrow(row)

    def _load_arrow_fields_from_selection(self) -> None:
        if self._syncing:
            return
        f = self._fields
        dock = self._current_dock()
        if dock is None or "arrow_list" not in f:
            return
        row = f["arrow_list"].currentRow()
        arrows = list(get_style(dock).get("arrows") or [])
        if not (0 <= row < len(arrows)) or not isinstance(arrows[row], dict):
            return
        item = arrows[row]
        self._syncing = True
        try:
            for key in ("x0", "y0", "x1", "y1"):
                try:
                    f[f"arrow_{key}"].setValue(float(item.get(key, 0.0)))
                except (TypeError, ValueError):
                    pass
            f["arrow_text"].setText(str(item.get("text") or ""))
            idx = f["arrow_color"].findData(str(item.get("color") or ""))
            if idx >= 0:
                f["arrow_color"].setCurrentIndex(idx)
            self._set_direction_combo(
                f.get("arrow_dir"), item.get("rot"), 0)
        finally:
            self._syncing = False

    # ── 矩形框标注 ────────────────────────────────────────────────
    def _build_box_group(self, lay, dock, ax) -> None:
        try:
            xlo, xhi = ax.get_xlim()
            ylo, yhi = ax.get_ylim()
            bx = float(xlo) + 0.25 * (float(xhi) - float(xlo))
            by = float(ylo) + 0.45 * (float(yhi) - float(ylo))
            bw = 0.20 * (float(xhi) - float(xlo))
            bh = 0.30 * (float(yhi) - float(ylo))
        except Exception:                          # noqa: BLE001
            bx, by, bw, bh = 1.0, 1.0, 1.0, 1.0
        box = QGroupBox("矩形框标注")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        spins = {}
        for key, label, val in (("box_x", "X", bx), ("box_y", "Y", by),
                                ("box_w", "宽", bw), ("box_h", "高", bh)):
            spin = QDoubleSpinBox()
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(3)
            spin.setSingleStep(0.1)
            spin.setKeyboardTracking(False)
            spin.setValue(float(val))
            form.addRow(label, spin)
            spins[key] = spin
        text = QLineEdit()
        text.setPlaceholderText("可选：框旁文字")
        color = QComboBox()
        for label, hx in (("深灰", "#1f2937"), ("红", "#c0392b"),
                          ("蓝", "#1f5fa8"), ("绿", "#2a9d8f"),
                          ("紫", "#7c3aed")):
            color.addItem(label, hx)
        box_dir, box_flip_btn, box_dir_row = (
            self._annotation_direction_widget("box", 0, 0))
        form.addRow("文字", text)
        form.addRow("文字方向", box_dir_row)
        form.addRow("颜色", color)
        v.addLayout(form)
        row = QHBoxLayout()
        add_btn = QPushButton("添加")
        upd_btn = QPushButton("更新选中")
        del_btn = QPushButton("删除选中")
        row.addWidget(add_btn)
        row.addWidget(upd_btn)
        row.addWidget(del_btn)
        v.addLayout(row)
        box_list = QListWidget()
        box_list.setObjectName("draw_box_list")
        box_list.setMaximumHeight(88)
        v.addWidget(box_list)
        lay.addWidget(box)
        self._fields.update(spins)
        self._fields.update({"box_text": text, "box_color": color,
                             "box_dir": box_dir,
                             "box_flip_btn": box_flip_btn,
                             "box_list": box_list})
        add_btn.clicked.connect(self._add_box_from_fields)
        upd_btn.clicked.connect(self._update_box_from_fields)
        del_btn.clicked.connect(self._delete_box)
        box_list.itemSelectionChanged.connect(
            self._load_box_fields_from_selection)
        self._refresh_annotation_lists()

    def add_box(self, x, y, w, h, text: str = "",
                color: str = "#1f2937", rot=None) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        try:
            vals = [float(x), float(y), float(w), float(h)]
        except (TypeError, ValueError):
            self.status_label.setText("矩形框坐标无效")
            return
        if vals[2] == 0 or vals[3] == 0:
            self.status_label.setText("矩形框宽/高不能为 0")
            return
        style = get_style(dock)
        boxes = list(style.get("boxes") or [])
        boxes.append({"x": vals[0], "y": vals[1],
                      "w": vals[2], "h": vals[3],
                      "text": str(text or "").strip(),
                      "color": str(color or "#1f2937"),
                      "rot": _clean_rot(rot if rot is not None else 0, 0)})
        style["boxes"] = boxes
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已添加矩形框标注")

    def update_box(self, index: int, x, y, w, h, text: str = "",
                   color: str = "#1f2937", rot=None) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        boxes = list(style.get("boxes") or [])
        if not (0 <= index < len(boxes)):
            return
        try:
            vals = [float(x), float(y), float(w), float(h)]
        except (TypeError, ValueError):
            self.status_label.setText("矩形框坐标无效")
            return
        if vals[2] == 0 or vals[3] == 0:
            self.status_label.setText("矩形框宽/高不能为 0")
            return
        old = boxes[index] if isinstance(boxes[index], dict) else {}
        new = dict(old)
        new.update({"x": vals[0], "y": vals[1],
                    "w": vals[2], "h": vals[3],
                    "text": str(text or "").strip(),
                    "color": str(color or "#1f2937")})
        if rot is not None:
            new["rot"] = _clean_rot(rot, 0)
        boxes[index] = new
        style["boxes"] = boxes
        self._apply_style()
        self._refresh_annotation_lists()
        self.status_label.setText("已更新矩形框标注")

    def remove_box(self, index: int) -> None:
        dock = self._current_dock()
        if dock is None:
            return
        style = get_style(dock)
        boxes = list(style.get("boxes") or [])
        if 0 <= index < len(boxes):
            boxes.pop(index)
            style["boxes"] = boxes
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已删除矩形框标注")

    def _add_box_from_fields(self) -> None:
        if self._syncing:
            return
        f = self._fields
        if "box_x" not in f:
            return
        self.add_box(f["box_x"].value(), f["box_y"].value(),
                     f["box_w"].value(), f["box_h"].value(),
                     f["box_text"].text(),
                     f["box_color"].currentData() or "#1f2937",
                     rot=self._direction_deg(f.get("box_dir"), 0))
        self._syncing = True
        try:
            f["box_text"].setText("")
        finally:
            self._syncing = False

    def _update_box_from_fields(self) -> None:
        f = self._fields
        if "box_list" not in f:
            return
        row = f["box_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一个矩形框")
            return
        self.update_box(row, f["box_x"].value(), f["box_y"].value(),
                        f["box_w"].value(), f["box_h"].value(),
                        f["box_text"].text(),
                        f["box_color"].currentData() or "#1f2937",
                        rot=self._direction_deg(f.get("box_dir"), 0))

    def _delete_box(self) -> None:
        f = self._fields
        if "box_list" not in f:
            return
        row = f["box_list"].currentRow()
        if row < 0:
            self.status_label.setText("先在列表里选中一个矩形框")
            return
        self.remove_box(row)

    def _load_box_fields_from_selection(self) -> None:
        if self._syncing:
            return
        f = self._fields
        dock = self._current_dock()
        if dock is None or "box_list" not in f:
            return
        row = f["box_list"].currentRow()
        boxes = list(get_style(dock).get("boxes") or [])
        if not (0 <= row < len(boxes)) or not isinstance(boxes[row], dict):
            return
        item = boxes[row]
        self._syncing = True
        try:
            for key in ("x", "y", "w", "h"):
                try:
                    f[f"box_{key}"].setValue(float(item.get(key, 0.0)))
                except (TypeError, ValueError):
                    pass
            f["box_text"].setText(str(item.get("text") or ""))
            idx = f["box_color"].findData(str(item.get("color") or ""))
            if idx >= 0:
                f["box_color"].setCurrentIndex(idx)
            self._set_direction_combo(
                f.get("box_dir"), item.get("rot"), 0)
        finally:
            self._syncing = False

    # ── 样式模板 ──────────────────────────────────────────────────
    def _build_template_group(self, lay, dock) -> None:
        box = QGroupBox("样式模板")
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        combo = QComboBox()
        combo.setObjectName("draw_template_combo")
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        form.addRow("模板", combo)
        v.addLayout(form)
        row = QHBoxLayout()
        apply_btn = QPushButton("套用")
        save_btn = QPushButton("存为模板…")
        del_btn = QPushButton("删除")
        row.addWidget(apply_btn)
        row.addWidget(save_btn)
        row.addWidget(del_btn)
        v.addLayout(row)
        lay.addWidget(box)
        self._fields.update({"template_combo": combo,
                             "template_apply_btn": apply_btn,
                             "template_del_btn": del_btn})
        apply_btn.clicked.connect(self._apply_template_from_combo)
        save_btn.clicked.connect(self._save_template_dialog)
        del_btn.clicked.connect(self._delete_template_from_combo)
        combo.currentIndexChanged.connect(
            lambda _i: self._update_template_buttons())
        self._refresh_template_combo()

    @staticmethod
    def _plot_templates() -> dict:
        from xrd_toolkit.gui import ui_state
        try:
            raw = ui_state.load_state().get("plot_templates") or {}
        except Exception:                          # noqa: BLE001
            return {}
        return {str(k): dict(v) for k, v in raw.items()
                if isinstance(v, dict)}

    def _refresh_template_combo(self) -> None:
        f = self._fields
        combo = f.get("template_combo")
        if combo is None:
            return
        cur = combo.currentData()
        templates = self._plot_templates()
        combo.blockSignals(True)
        combo.clear()
        for name in _PUBLICATION_TEMPLATES:
            combo.addItem(name, name)
        combo.insertSeparator(combo.count())
        if templates:
            for name in sorted(templates):
                combo.addItem(name, name)
        else:
            combo.addItem("（还没有保存的模板）", "")
        idx = combo.findData(cur) if cur else -1
        if idx < 0:
            combo.setCurrentIndex(0 if combo.count() else -1)
        else:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)
        self._update_template_buttons()

    def _update_template_buttons(self) -> None:
        """内置模板不可删除；没有用户模板时删除按钮禁用。"""
        f = self._fields
        combo = f.get("template_combo")
        if combo is None:
            return
        templates = self._plot_templates()
        cur = combo.currentData()
        btn = f.get("template_apply_btn")
        if btn is not None:
            btn.setEnabled(combo.currentIndex() >= 0 and bool(cur))
        del_btn = f.get("template_del_btn")
        if del_btn is not None:
            del_btn.setEnabled(bool(templates) and bool(cur)
                               and cur not in _PUBLICATION_TEMPLATES)

    def _save_template(self, name: str) -> bool:
        """把当前图的样式档案保存为命名模板（写入 ui_state）。"""
        name = str(name or "").strip()
        if not name:
            self.status_label.setText("模板名称不能为空")
            return False
        dock = self._current_dock()
        if dock is None:
            return False
        style = deepcopy(get_style(dock))
        from xrd_toolkit.gui import ui_state
        templates = self._plot_templates()
        templates[name] = style
        try:
            ui_state.update_section("plot_templates", templates, merge=False)
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"模板保存失败：{err}")
            return False
        self._refresh_template_combo()
        combo = self._fields.get("template_combo")
        if combo is not None:
            idx = combo.findData(name)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.status_label.setText(f"已保存样式模板：{name}")
        return True

    def _save_template_dialog(self) -> None:
        combo = self._fields.get("template_combo")
        default = (combo.currentData() if combo is not None else "") or "期刊样式"
        name, ok = QInputDialog.getText(self, "保存样式模板",
                                        "模板名称：", text=str(default))
        if ok and str(name).strip():
            self._save_template(str(name).strip())

    def _apply_template(self, name: str) -> bool:
        """把命名模板套到当前图（用户模板覆盖；内置出版风格只套外观项）。"""
        name = str(name)
        dock = self._current_dock()
        if dock is None:
            return False
        if name in _PUBLICATION_TEMPLATES:
            cur = deepcopy(get_style(dock))
            preset = deepcopy(_PUBLICATION_TEMPLATES[name])
            if isinstance(preset.get("series_bulk"), dict):
                bulk = dict(cur.get("series_bulk") or {})
                bulk.update(preset["series_bulk"])
                preset["series_bulk"] = bulk
            cur.update(preset)
            style = cur
        else:
            templates = self._plot_templates()
            style = templates.get(name)
            if not isinstance(style, dict):
                self.status_label.setText("找不到这个样式模板")
                return False
        clear_style_artists(dock)
        dock.figure_style = deepcopy(style)
        get_style(dock)          # 补齐新增字段的默认值
        self._apply_style()
        self._build_properties(dock, self._current_key)
        self._render_preview()
        self.status_label.setText(f"已套用样式模板：{name}")
        return True

    def _apply_template_from_combo(self) -> None:
        combo = self._fields.get("template_combo")
        name = combo.currentData() if combo is not None else ""
        if not name:
            self.status_label.setText("还没有可套用的模板")
            return
        self._apply_template(str(name))

    def _delete_template(self, name: str) -> bool:
        name = str(name or "").strip()
        if name in _PUBLICATION_TEMPLATES:
            self.status_label.setText("内置出版风格模板不能删除")
            return False
        templates = self._plot_templates()
        if name not in templates:
            return False
        templates.pop(name, None)
        from xrd_toolkit.gui import ui_state
        try:
            ui_state.update_section("plot_templates", templates, merge=False)
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"模板删除失败：{err}")
            return False
        self._refresh_template_combo()
        self.status_label.setText(f"已删除样式模板：{name}")
        return True

    def _delete_template_from_combo(self) -> None:
        combo = self._fields.get("template_combo")
        name = combo.currentData() if combo is not None else ""
        if not name:
            self.status_label.setText("还没有可删除的模板")
            return
        self._delete_template(str(name))

    def _family_combo(self, dock) -> QComboBox:
        combo = QComboBox()
        for name in _GRADIENT_FAMILY_ORDER:
            combo.addItem(_family_label(name), name)
        cur = _normalize_palette(
            _panel_param(self.window, dock, "渐变色系", "蓝"))
        idx = combo.findData(cur)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.setToolTip(
            "曲线配色；固定浅色色板含 浅色淡粉紫 / 柔雾六色 / 冰蓝薄荷 /"
            " 浅蓝柔粉 / 晴空淡紫 多套可选"
            "（超过色数在浅/深档位轮换，不会压成黑色）")
        return combo

    def _build_family_group(self, lay, dock, title: str) -> None:
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        combo = self._family_combo(dock)
        form.addRow("配色", combo)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo: self._write_snapshot(
                {"渐变色系": c.currentData()}))
        self._fields["family"] = combo
        lay.addWidget(box)

    def _build_compare_group(self, lay, dock) -> None:
        box = QGroupBox("对比图外观")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        family = self._family_combo(dock)
        form.addRow("渐变色系", family)
        note = QLineEdit(str(_panel_param(
            self.window, dock, "色标说明",
            _DISPLAY_DEFAULTS["色标说明"])))
        note.setCursorPosition(0)
        note.setPlaceholderText("留空 = 不画色标说明文字")
        form.addRow("色标说明", note)
        corner = QComboBox()
        for label, value in (("右上（默认）", "右上"), ("左上", "左上"),
                             ("右下", "右下"), ("左下", "左下")):
            corner.addItem(label, value)
        cur_corner = _panel_param(self.window, dock, "色标位置",
                                  _DISPLAY_DEFAULTS["色标位置"])
        idx = corner.findData(cur_corner)
        corner.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("色标位置", corner)
        stack = QCheckBox("堆叠显示")
        stack.setChecked(bool(_panel_param(self.window, dock, "对比堆叠", False)))
        form.addRow(stack)
        manual = QCheckBox("手动行距")
        manual.setChecked(bool(_panel_param(self.window, dock, "手动行距", False)))
        mult = QDoubleSpinBox()
        mult.setRange(0.1, 10.0)
        mult.setSingleStep(0.1)
        mult.setDecimals(2)
        mult.setKeyboardTracking(False)
        mult.setValue(float(_panel_param(self.window, dock, "行距倍数", 1.0)))
        mult.setEnabled(manual.isChecked())
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(4)
        row_lay.addWidget(manual, 1)
        row_lay.addWidget(QLabel("倍数"))
        row_lay.addWidget(mult)
        form.addRow(row)
        names = QCheckBox("显示数据名")
        names.setChecked(bool(_panel_param(self.window, dock, "显示数据名", False)))
        form.addRow(names)
        scale_chk = QCheckBox("显示色标")
        scale_chk.setChecked(bool(_panel_param(self.window, dock, "色标", False)))
        form.addRow(scale_chk)
        lay.addWidget(box)
        family.currentIndexChanged.connect(
            lambda _i, c=family: self._write_snapshot(
                {"渐变色系": c.currentData()}))
        note.editingFinished.connect(
            lambda e=note: self._write_snapshot({"色标说明": e.text().strip()}))
        corner.currentIndexChanged.connect(
            lambda _i, c=corner: self._write_snapshot(
                {"色标位置": c.currentData()}))
        stack.toggled.connect(
            lambda on: self._write_snapshot({"对比堆叠": bool(on)}))
        manual.toggled.connect(self._on_manual_row_toggled)
        mult.valueChanged.connect(
            lambda v: self._write_snapshot({"行距倍数": float(v)}))
        names.toggled.connect(
            lambda on: self._write_snapshot({"显示数据名": bool(on)}))
        scale_chk.toggled.connect(
            lambda on: self._write_snapshot({"色标": bool(on)}))
        self._fields.update({"family": family, "compare_manual": manual,
                             "compare_mult": mult, "scale_note": note})

    def _on_manual_row_toggled(self, checked: bool) -> None:
        mult = self._fields.get("compare_mult")
        if mult is not None:
            mult.setEnabled(bool(checked))
        self._write_snapshot({"手动行距": bool(checked)})

    def _build_heatmap_group(self, lay, dock) -> None:
        box = QGroupBox("热图外观")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        cmap = QComboBox()
        for data in PLOT_CMAP_CHOICES:
            cmap.addItem(data, data)
        cur = _normalize_palette(
            _panel_param(self.window, dock, "热图色图", "magma"))
        idx = cmap.findData(cur)
        cmap.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("色图", cmap)
        norm = QComboBox()
        norm.addItem("全图最强峰", "global")
        norm.addItem("不归一化", "off")
        cnorm = _panel_param(self.window, dock, "热图归一化", "off")
        nidx = norm.findData(cnorm)
        norm.setCurrentIndex(nidx if nidx >= 0 else 1)
        form.addRow("归一化", norm)
        log_chk = QCheckBox("对数强度")
        log_chk.setChecked(bool(_panel_param(self.window, dock, "热图对数", False)))
        form.addRow(log_chk)
        auto = QCheckBox("自动范围")
        auto.setChecked(bool(_panel_param(self.window, dock,
                                          "热图自动范围", True)))
        form.addRow(auto)
        vmin = QDoubleSpinBox()
        vmax = QDoubleSpinBox()
        for spin in (vmin, vmax):
            spin.setRange(0.0, 1e12)
            spin.setDecimals(3)
            spin.setKeyboardTracking(False)
        vmin.setValue(float(_panel_param(self.window, dock, "热图下限", 1.0)))
        vmax.setValue(float(_panel_param(self.window, dock, "热图上限",
                                         100000.0)))
        data = getattr(dock, "heat_data", None)
        if auto.isChecked() and data is not None:
            try:
                shown = _heat_shown(np.asarray(data[1], dtype=float),
                                    str(norm.currentData()))
                lo, hi = _auto_y_range(shown, log_chk.isChecked())
                vmin.setValue(float(lo))
                vmax.setValue(float(hi))
            except Exception:                      # noqa: BLE001
                pass
        vmin.setEnabled(not auto.isChecked())
        vmax.setEnabled(not auto.isChecked())
        form.addRow("下限", vmin)
        form.addRow("上限", vmax)
        names = QCheckBox("显示行名")
        names.setChecked(bool(_panel_param(self.window, dock,
                                           "热图显示数据名", False)))
        form.addRow(names)
        lay.addWidget(box)
        cmap.currentIndexChanged.connect(
            lambda _i, c=cmap: self._write_snapshot(
                {"热图色图": c.currentData()}))
        norm.currentIndexChanged.connect(
            lambda _i, c=norm: self._write_snapshot(
                {"热图归一化": c.currentData()}))
        log_chk.toggled.connect(
            lambda on: self._write_snapshot({"热图对数": bool(on)}))
        auto.toggled.connect(
            lambda on: self._on_heat_auto_toggled(on, vmin, vmax))
        vmin.valueChanged.connect(
            lambda v: self._write_heat_limits(vmin, vmax))
        vmax.valueChanged.connect(
            lambda v: self._write_heat_limits(vmin, vmax))
        names.toggled.connect(
            lambda on: self._write_snapshot({"热图显示数据名": bool(on)}))
        self._fields.update({"heat_cmap": cmap, "heat_norm": norm,
                             "heat_log": log_chk, "heat_auto": auto,
                             "heat_min": vmin, "heat_max": vmax})

    def _on_heat_auto_toggled(self, on: bool, vmin, vmax) -> None:
        vmin.setEnabled(not on)
        vmax.setEnabled(not on)
        values = {"热图自动范围": bool(on)}
        if not on:
            values["热图下限"] = float(vmin.value())
            values["热图上限"] = float(vmax.value())
        self._write_snapshot(values)

    def _write_heat_limits(self, vmin, vmax) -> None:
        if self._syncing:
            return
        auto = self._fields.get("heat_auto")
        if auto is not None and auto.isChecked():
            return
        self._write_snapshot({"热图自动范围": False,
                              "热图下限": float(vmin.value()),
                              "热图上限": float(vmax.value())})

    def _build_2d_group(self, lay, dock) -> None:
        box = QGroupBox("2D 外观")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        cmap = QComboBox()
        for data in PLOT_CMAP_CHOICES:
            cmap.addItem(data, data)
        cur = _normalize_palette(
            _panel_param(self.window, dock, "2D 色图", "magma"))
        idx = cmap.findData(cur)
        cmap.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("色图", cmap)
        auto = QCheckBox("自动对比度")
        auto.setChecked(bool(_panel_param(self.window, dock,
                                          "自动对比度", True)))
        form.addRow(auto)
        vmin = QDoubleSpinBox()
        vmax = QDoubleSpinBox()
        for spin in (vmin, vmax):
            spin.setRange(0.0, 1e12)
            spin.setDecimals(1)
            spin.setKeyboardTracking(False)
        vmin.setValue(float(_panel_param(self.window, dock,
                                         "对比度下限", 1.0)))
        vmax.setValue(float(_panel_param(self.window, dock,
                                         "对比度上限", 100000.0)))
        vmin.setEnabled(not auto.isChecked())
        vmax.setEnabled(not auto.isChecked())
        form.addRow("下限", vmin)
        form.addRow("上限", vmax)
        beam = QCheckBox("显示束心")
        beam.setChecked(bool(_panel_param(self.window, dock, "显示束心", False)))
        form.addRow(beam)
        lay.addWidget(box)
        cmap.currentIndexChanged.connect(
            lambda _i, c=cmap: self._write_snapshot(
                {"2D 色图": c.currentData()}))
        auto.toggled.connect(
            lambda on: self._on_2d_auto_toggled(on, vmin, vmax))
        vmin.valueChanged.connect(
            lambda v: self._write_2d_limits(vmin, vmax))
        vmax.valueChanged.connect(
            lambda v: self._write_2d_limits(vmin, vmax))
        beam.toggled.connect(
            lambda on: self._write_snapshot({"显示束心": bool(on)}))
        self._fields.update({"2d_cmap": cmap, "2d_auto": auto,
                             "2d_min": vmin, "2d_max": vmax})

    def _on_2d_auto_toggled(self, on: bool, vmin, vmax) -> None:
        vmin.setEnabled(not on)
        vmax.setEnabled(not on)
        values = {"自动对比度": bool(on)}
        if not on:
            values["对比度下限"] = float(vmin.value())
            values["对比度上限"] = float(vmax.value())
        self._write_snapshot(values)

    def _write_2d_limits(self, vmin, vmax) -> None:
        if self._syncing:
            return
        auto = self._fields.get("2d_auto")
        if auto is not None and auto.isChecked():
            return
        self._write_snapshot({"自动对比度": False,
                              "对比度下限": float(vmin.value()),
                              "对比度上限": float(vmax.value())})

    def _build_waterfall_group(self, lay, dock) -> None:
        box = QGroupBox("瀑布外观")
        form = QFormLayout(box)
        manual = QCheckBox("手动行距")
        manual.setChecked(bool(_panel_param(self.window, dock,
                                            "瀑布手动行距", False)))
        mult = QDoubleSpinBox()
        mult.setRange(0.1, 10.0)
        mult.setSingleStep(0.1)
        mult.setDecimals(2)
        mult.setKeyboardTracking(False)
        mult.setValue(float(_panel_param(self.window, dock,
                                         "瀑布行距倍数", 1.0)))
        mult.setEnabled(manual.isChecked())
        form.addRow(manual)
        form.addRow("行距倍数", mult)
        lay.addWidget(box)
        manual.toggled.connect(
            lambda on: self._on_waterfall_manual_toggled(on, mult))
        mult.valueChanged.connect(
            lambda v: self._write_snapshot({"瀑布行距倍数": float(v)}))
        self._fields.update({"wf_manual": manual, "wf_mult": mult})

    def _on_waterfall_manual_toggled(self, on: bool, mult) -> None:
        mult.setEnabled(bool(on))
        self._write_snapshot({"瀑布手动行距": bool(on)})

    # ── 应用修改 ──────────────────────────────────────────────────
    def _schedule_text_apply(self, *_args) -> None:
        if self._syncing:
            return
        self._apply_timer.start(220)

    def _apply_axis_fields(self) -> None:
        if self._syncing:
            return
        self._apply_timer.stop()
        dock = self._current_dock()
        if dock is None:
            return
        content = _content(dock)
        ax = _first_axes(content)
        fig = getattr(content, "figure", None)
        if ax is None or fig is None:
            return
        f = self._fields
        title = f.get("title")
        if title is None:
            return
        try:
            ax.set_title(title.text())
            ax.set_xlabel(f["xlabel"].text())
            ax.set_ylabel(f["ylabel"].text())
            scale_w = f.get("scale")
            if scale_w is not None:
                scale = scale_w.currentData()
                if scale != ax.get_yscale():
                    ax.set_yscale(scale)
                    view = f.get("view", "")
                    if (view in ("1D", "对比", "剖面")
                            and _panel_param(self.window, dock,
                                             "纵轴自动", True)):
                        try:
                            ax.relim()
                            ax.autoscale_view(scaley=True)
                        except Exception:          # noqa: BLE001
                            pass
            left = float(f["left"].value())
            bottom = float(f["bottom"].value())
            right = float(f["right"].value())
            top = float(f["top"].value())
            if left < right and bottom < top:
                fig.set_layout_engine(None)
                fig.subplots_adjust(left=left, bottom=bottom,
                                    right=right, top=top)
            ts = getattr(dock, "text_state", None)
            if not isinstance(ts, dict):
                ts = {}
                try:
                    dock.text_state = ts
                except Exception:                  # noqa: BLE001
                    pass
            ts["title"] = title.text()
            ts["xlabel"] = f["xlabel"].text()
            ts["ylabel"] = f["ylabel"].text()
            if scale_w is not None:
                ts["scale"] = scale_w.currentData()
            ts["margins"] = [left, bottom, right, top]
            self._mark_modified(dock)
            dock.figure_saved = False
            self.status_label.setText("已应用外观修改")
            self._schedule_preview()
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"外观修改失败：{err}")

    def _write_snapshot(self, values: dict) -> None:
        if self._syncing:
            return
        pairs = self._batch_pairs()
        if not pairs:
            return
        applied = 0
        for key, host in pairs:
            if not isinstance(host, _WorkPanelHost):
                continue
            host.snapshot = dict(host.snapshot or {})
            host.snapshot.update(values)
            host.refresh_base()
            self._rebuild_work_host(host)
            host.figure_saved = False
            applied += 1
        self.status_label.setText(
            f"已应用到 {len(pairs)} 张同类图的显示外观" if len(pairs) > 1
            else "已应用外观修改")
        if applied == 0 and len(pairs) == 1:
            self.status_label.setText("这张图没有可写的显示快照")
        self._schedule_preview()

    def _redraw_current(self) -> None:
        key = self._current_key
        if key is None:
            return
        host = self._work_host(key)
        if host is None:
            return
        self._rebuild_work_host(host)

    # ── 点击图上文字就地编辑（2026-12-27 用户要求）─────────────
    def _cancel_inline_edit(self) -> None:
        self._inline_active = False
        self._inline_cb = None
        edit = self._inline_edit
        if edit is not None:
            edit.hide()

    def _commit_inline_edit(self) -> None:
        if not self._inline_active:
            return
        edit = self._inline_edit
        text = edit.text() if edit is not None else ""
        cb = self._inline_cb
        self._inline_active = False
        self._inline_cb = None
        if edit is not None:
            edit.hide()
        if callable(cb):
            try:
                cb(text)
            except Exception as err:               # noqa: BLE001
                self.status_label.setText(f"修改文字失败：{err}")

    def _open_inline_edit(self, view_pos, current_text: str, callback,
                          preview=None) -> None:
        host = preview if preview is not None else self.preview
        self._cancel_inline_edit()
        vp = host.viewport()
        self._inline_host = host
        edit = self._inline_edit
        if edit is None or edit.parent() is not vp:
            if edit is not None:
                edit.deleteLater()
            edit = _InlineLineEdit(vp)
            edit.setObjectName("draw_inline_edit")
            edit.setPlaceholderText("回车应用 · Esc 取消")
            edit.returnPressed.connect(self._commit_inline_edit)
            edit.editingFinished.connect(self._commit_inline_edit)
            edit.on_cancel = self._cancel_inline_edit
            theme.style(
                edit,
                lambda t: f"QLineEdit#draw_inline_edit {{ background: {t['SURFACE']};"
                          f" color: {t['TEXT']}; border: 1px solid {t['ACCENT']};"
                          " border-radius: 5px; padding: 2px 6px; }")
            self._inline_edit = edit
        self._inline_cb = callback
        self._inline_active = True
        edit.blockSignals(True)
        edit.setText(str(current_text or ""))
        edit.blockSignals(False)
        width = max(170, min(420, 18 * len(str(current_text or "")) + 60))
        height = 26
        vw = max(1, vp.width())
        vh = max(1, vp.height())
        x = max(2, min(int(view_pos.x()) - 10, max(2, vw - width - 2)))
        y = max(2, min(int(view_pos.y()) - height // 2,
                       max(2, vh - height - 2)))
        edit.setGeometry(x, y, min(width, max(80, vw - 4)), height)
        edit.show()
        edit.raise_()
        edit.setFocus(Qt.FocusReason.OtherFocusReason)
        edit.selectAll()

    @staticmethod
    def _hit_label(hit) -> str:
        return {
            "axis_text": {"title": "标题", "xlabel": "X 轴标签",
                          "ylabel": "Y 轴标签"}.get(hit.get("which"), "文字"),
            "xtick": "X 刻度文字", "ytick": "Y 刻度文字",
            "legend_label": "图例文字", "legend_box": "图例框",
            "text": "文字标注",
            "ref": "参考线标签", "arrow": "箭头文字",
            "peak_label": "峰位标签", "colorbar_label": "色标标题",
            "scale_note": "色标说明", "ref_line": "参考线数值",
            "span_geom": "阴影区间", "arrow_geom": "箭头坐标",
            "box_geom": "矩形框位置", "box": "矩形框文字",
            "hkl_label": "晶面指数", "series": "曲线",
        }.get(hit.get("kind"), "文字")

    def _collect_text_regions(self, dock):
        """收集当前图上可点击编辑的文字/数字区域（图像分数坐标 0..1）。"""
        content = _content(dock)
        fig = getattr(content, "figure", None)
        ax = _first_axes(content)
        if fig is None or ax is None:
            return []
        style = get_style(dock)
        target = page_size_inches(dock)
        old_inches = tuple(fig.get_size_inches())
        regions = []
        try:
            if target is not None:
                try:
                    fig.set_size_inches(target[0], target[1], forward=False)
                except TypeError:
                    fig.set_size_inches(target[0], target[1])
            W = float(fig.bbox.width)
            H = float(fig.bbox.height)
            if W <= 0 or H <= 0:
                return []
            try:
                from matplotlib.backends.backend_agg import RendererAgg
                renderer = RendererAgg(max(1, int(round(W))),
                                       max(1, int(round(H))),
                                       float(fig.dpi))
            except Exception:                      # noqa: BLE001
                renderer = None
            if renderer is None:
                try:
                    renderer = fig.canvas.get_renderer()
                except Exception:                  # noqa: BLE001
                    return []

            def _add(artist, kind, text, **meta):
                txt = str(text or "").strip()
                if artist is None or not txt:
                    return
                try:
                    bb = artist.get_window_extent(renderer)
                except Exception:                  # noqa: BLE001
                    return
                if not (bb.width > 0 and bb.height > 0):
                    return
                x0 = max(0.0, float(bb.x0) / W)
                x1 = min(1.0, float(bb.x1) / W)
                y0 = max(0.0, float(bb.y0) / H)
                y1 = min(1.0, float(bb.y1) / H)
                if x1 <= x0 or y1 <= y0:
                    return
                item = {"bbox": (x0, y0, x1, y1), "kind": kind, "text": txt}
                item.update(meta)
                regions.append(item)

            _add(ax.title, "axis_text", ax.get_title(), which="title")
            _add(ax.xaxis.label, "axis_text", ax.get_xlabel(), which="xlabel")
            _add(ax.yaxis.label, "axis_text", ax.get_ylabel(), which="ylabel")
            for axis_name, get_ticks, get_labels in (
                    ("x", ax.get_xticks, ax.get_xticklabels),
                    ("y", ax.get_yticks, ax.get_yticklabels)):
                try:
                    ticks = list(get_ticks())
                    labels = list(get_labels())
                except Exception:                  # noqa: BLE001
                    continue
                if not ticks or not labels:
                    continue
                vals = []
                for v in ticks:
                    try:
                        vals.append(float(v))
                    except (TypeError, ValueError):
                        vals.append(float("nan"))
                texts = [str(lab.get_text()) for lab in labels]
                for idx, lab in enumerate(labels):
                    if idx >= len(vals):
                        break
                    txt = str(lab.get_text()).strip()
                    if not txt:
                        continue
                    _add(lab, f"{axis_name}tick", txt, tick_index=idx,
                         tick_value=vals[idx], ticks=vals, labels=texts)
            leg = ax.get_legend()
            if leg is not None:
                # legend 用 best 定位时要先画一次才拿到真实文字位置
                try:
                    leg.draw(renderer)
                except Exception:                  # noqa: BLE001
                    pass
                lines = _data_lines(ax)
                ltexts = list(leg.get_texts())
                leg_anchor = None
                leg_bbox = None
                try:
                    lb = leg.get_window_extent(renderer)
                    leg_anchor = (float(lb.x0) / W, float(lb.y1) / H)
                    lx0 = max(0.0, float(lb.x0) / W)
                    lx1 = min(1.0, float(lb.x1) / W)
                    ly0 = max(0.0, float(lb.y0) / H)
                    ly1 = min(1.0, float(lb.y1) / H)
                    if lx1 > lx0 and ly1 > ly0:
                        leg_bbox = (lx0, ly0, lx1, ly1)
                except Exception:                  # noqa: BLE001
                    leg_anchor = None
                if len(lines) == len(ltexts):
                    for idx, t in enumerate(ltexts):
                        _add(t, "legend_label", t.get_text(),
                             legend_base=line_base_label(lines[idx], idx),
                             legend_anchor=leg_anchor)
                # 2026-12-30 用户要"像 PPT 一样直接拖图例框"：整个图例矩形也
                # 注册成可命中区域（按在边框/空白处也能拖，不必须点中某个字）
                if leg_bbox is not None:
                    regions.append({
                        "kind": "legend_box", "bbox": leg_bbox,
                        "text": "图例", "legend_anchor": leg_anchor})
            _colorbar_drawn = False
            for attr in ("_colorbar_2d", "_heat_colorbar"):
                cb = getattr(dock, attr, None)
                if cb is None:
                    continue
                if not _colorbar_drawn:
                    # 深拷贝后的色标轴 transform 要重画一次才更新到当前画布尺寸
                    try:
                        fig.draw(renderer)
                    except Exception:              # noqa: BLE001
                        pass
                    _colorbar_drawn = True
                for lab in (cb.ax.yaxis.label, cb.ax.xaxis.label):
                    if str(lab.get_text()).strip():
                        _add(lab, "colorbar_label", lab.get_text())
                        break
            try:
                from xrd_toolkit.gui.plot.compare_helpers import COLOR_SCALE_TAG
                note = str(_panel_param(
                    self.window, dock, "色标说明",
                    _DISPLAY_DEFAULTS["色标说明"]) or "").strip()
                if note:
                    for t in ax.texts:
                        if (str(t.get_gid() or "") == COLOR_SCALE_TAG
                                and str(t.get_text()).strip() == note):
                            _add(t, "scale_note", note)
                            break
            except Exception:                      # noqa: BLE001
                pass
            for t in ax.texts:
                meta = getattr(t, "_xrd_edit", None)
                if not isinstance(meta, tuple) or not meta:
                    continue
                kind = meta[0]
                if kind == "peak":
                    _add(t, "peak_label", t.get_text(),
                         peak_key=str(meta[1]) if len(meta) > 1 else "")
                else:
                    _add(t, kind, t.get_text(),
                         index=meta[1] if len(meta) > 1 else 0)
            # 线/箭头/框/阴影边界也能点：就地改数值
            try:
                xlo, xhi = ax.get_xlim()
                ylo, yhi = ax.get_ylim()
            except Exception:                      # noqa: BLE001
                xlo = xhi = ylo = yhi = 0.0

            def _frac_pt(xv, yv):
                try:
                    px, py = ax.transData.transform((float(xv), float(yv)))
                    return float(px) / W, float(py) / H
                except Exception:                  # noqa: BLE001
                    return None

            def _add_seg(kind, idx, p0, p1, edit_text, label, **meta):
                if p0 is None or p1 is None:
                    return
                item = {"kind": kind, "index": idx, "segment": (p0, p1),
                        "tol": 0.014, "text": label,
                        "edit_text": edit_text}
                item.update(meta)
                regions.append(item)

            for ref_idx, item in enumerate(style.get("ref_lines") or []):
                if not isinstance(item, dict):
                    continue
                try:
                    val = float(item.get("value"))
                except (TypeError, ValueError):
                    continue
                if item.get("orientation") == "h":
                    p0 = _frac_pt(xlo, val)
                    p1 = _frac_pt(xhi, val)
                else:
                    p0 = _frac_pt(val, ylo)
                    p1 = _frac_pt(val, yhi)
                _add_seg("ref_line", ref_idx, p0, p1,
                         f"{val:g}", f"参考线 {val:g}")
            for arrow_idx, item in enumerate(style.get("arrows") or []):
                if not isinstance(item, dict):
                    continue
                try:
                    vals = [float(item.get(k))
                            for k in ("x0", "y0", "x1", "y1")]
                except (TypeError, ValueError):
                    continue
                _add_seg("arrow_geom", arrow_idx,
                         _frac_pt(vals[0], vals[1]),
                         _frac_pt(vals[2], vals[3]),
                         ", ".join(f"{v:g}" for v in vals), "箭头")
            for span_idx, item in enumerate(style.get("spans") or []):
                if not isinstance(item, dict):
                    continue
                try:
                    slo = float(item.get("lo"))
                    shi = float(item.get("hi"))
                except (TypeError, ValueError):
                    continue
                if slo > shi:
                    slo, shi = shi, slo
                edit_txt = f"{slo:g}, {shi:g}"
                lab = f"阴影区间 [{slo:g}, {shi:g}]"
                if item.get("orientation") == "h":
                    for val in (slo, shi):
                        _add_seg("span_geom", span_idx,
                                 _frac_pt(xlo, val), _frac_pt(xhi, val),
                                 edit_txt, lab, edge=val)
                else:
                    for val in (slo, shi):
                        _add_seg("span_geom", span_idx,
                                 _frac_pt(val, ylo), _frac_pt(val, yhi),
                                 edit_txt, lab, edge=val)
            for box_idx, item in enumerate(style.get("boxes") or []):
                if not isinstance(item, dict):
                    continue
                try:
                    bx, by, bw, bh = [float(item.get(k))
                                      for k in ("x", "y", "w", "h")]
                except (TypeError, ValueError):
                    continue
                x0, x1 = ((bx, bx + bw) if bw > 0
                          else (bx + bw, bx))
                y0, y1 = ((by, by + bh) if bh > 0
                          else (by + bh, by))
                pts = [_frac_pt(x0, y0), _frac_pt(x1, y0),
                       _frac_pt(x1, y1), _frac_pt(x0, y1)]
                if any(p is None for p in pts):
                    continue
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                regions.append({
                    "kind": "box_geom", "index": box_idx,
                    "rect": (min(xs), min(ys), max(xs), max(ys)),
                    "tol": 0.012, "text": "矩形框",
                    "edit_text": f"{bx:g}, {by:g}, {bw:g}, {bh:g}"})
            # 物相堆叠样品曲线：选中后可上下拖动整行
            try:
                for line in ax.lines:
                    pkey = getattr(line, "_xrd_phase_curve", None)
                    if pkey is None:
                        continue
                    xd = np.asarray(line.get_xdata(), dtype=float)
                    yd = np.asarray(line.get_ydata(), dtype=float)
                    if xd.size < 2 or yd.size != xd.size:
                        continue
                    good = np.isfinite(xd) & np.isfinite(yd)
                    if not np.any(good):
                        continue
                    xs_g = xd[good]
                    ys_g = yd[good]
                    step_i = max(1, len(xs_g) // 140)
                    pts = []
                    for k in range(0, len(xs_g), step_i):
                        pt = _frac_pt(xs_g[k], ys_g[k])
                        if pt is not None:
                            pts.append(pt)
                    if len(pts) >= 2:
                        regions.append({
                            "kind": "phase_curve",
                            "index": str(pkey),
                            "polyline": pts,
                            "tol": 0.022,
                            "text": f"样品曲线 {pkey}"})
            except Exception:                      # noqa: BLE001
                pass
            # 普通数据曲线：点曲线 → 右侧自动切到曲线样式并选中该条
            try:
                for i, line in enumerate(_data_lines(ax)):
                    if getattr(line, "_xrd_phase_curve", None) is not None:
                        continue
                    xd = np.asarray(line.get_xdata(), dtype=float)
                    yd = np.asarray(line.get_ydata(), dtype=float)
                    if xd.size < 2 or yd.size != xd.size:
                        continue
                    good = np.isfinite(xd) & np.isfinite(yd)
                    if not np.any(good):
                        continue
                    xs_g = xd[good]
                    ys_g = yd[good]
                    step_i = max(1, len(xs_g) // 140)
                    pts = []
                    for k in range(0, len(xs_g), step_i):
                        pt = _frac_pt(xs_g[k], ys_g[k])
                        if pt is not None:
                            pts.append(pt)
                    if len(pts) >= 2:
                        base = line_base_label(line, i)
                        disp = (f"曲线 {i + 1}" if base.startswith("line:")
                                else base)
                        regions.append({
                            "kind": "series", "index": i,
                            "series_base": base,
                            "series_label": disp,
                            "polyline": pts, "tol": 0.018,
                            "text": disp})
            except Exception:                      # noqa: BLE001
                pass
            return regions
        finally:
            if target is not None:
                try:
                    fig.set_size_inches(old_inches[0], old_inches[1],
                                        forward=False)
                except TypeError:
                    fig.set_size_inches(old_inches[0], old_inches[1])

    @classmethod
    def _polyline_dist(cls, u, v, pts) -> float:
        if not pts:
            return 1e9
        if len(pts) == 1:
            return ((u - pts[0][0]) ** 2 + (v - pts[0][1]) ** 2) ** 0.5
        return min(cls._seg_dist(u, v, pts[i], pts[i + 1])
                   for i in range(len(pts) - 1))

    @staticmethod
    def _seg_dist(u, v, a, b) -> float:
        ax_, ay_ = a
        bx_, by_ = b
        dx = bx_ - ax_
        dy = by_ - ay_
        if dx == 0 and dy == 0:
            return ((u - ax_) ** 2 + (v - ay_) ** 2) ** 0.5
        t = ((u - ax_) * dx + (v - ay_) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        return ((u - (ax_ + t * dx)) ** 2
                + (v - (ay_ + t * dy)) ** 2) ** 0.5

    @staticmethod
    def _parse_numbers(text: str, count: int):
        parts = [p for p in re.split(r"[,，;；\s]+",
                                     str(text or "").strip()) if p]
        if len(parts) != count:
            return None
        out = []
        for p in parts:
            try:
                v = float(p)
            except ValueError:
                return None
            if v != v:
                return None
            out.append(v)
        return out

    def _find_text_hit(self, dock, u: float, v: float):
        """给定图像分数坐标 u(0..1), v(0..1 自下而上)，返回命中的可编辑元素。"""
        scored = []
        for region in self._collect_text_regions(dock):
            score = None
            if "bbox" in region:
                x0, y0, x1, y1 = region["bbox"]
                pad = 0.006
                if (x0 - pad <= u <= x1 + pad
                        and y0 - pad <= v <= y1 + pad):
                    score = (0.0, max(1e-6, (x1 - x0) * (y1 - y0)))
            if score is None and "segment" in region:
                a, b = region["segment"]
                dist = self._seg_dist(u, v, a, b)
                if dist <= float(region.get("tol", 0.014)):
                    score = (1.0, dist)
            if score is None and "rect" in region:
                x0, y0, x1, y1 = region["rect"]
                tol = float(region.get("tol", 0.012))
                edges = (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                         ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0)))
                dist = min(self._seg_dist(u, v, a, b) for a, b in edges)
                if dist <= tol:
                    score = (2.0, dist)
                elif x0 <= u <= x1 and y0 <= v <= y1:
                    # PPT 式：矩形框内部也能按住整体拖动（边框/角优先调尺寸）
                    score = (2.5, 0.0)
            if score is None and "polyline" in region:
                dist = self._polyline_dist(u, v, region["polyline"])
                if dist <= float(region.get("tol", 0.022)):
                    score = (3.0, dist)
            if score is not None:
                scored.append((score, region))
        if not scored:
            return None
        return min(scored, key=lambda pair: pair[0])[1]

    @staticmethod
    def _scene_uv(scene_pt, preview):
        pix = preview._pix
        if pix is None or pix.isNull():
            return None
        w = float(pix.width())
        h = float(pix.height())
        if w <= 0 or h <= 0:
            return None
        sx, sy = float(scene_pt.x()), float(scene_pt.y())
        if not (0 <= sx <= w and 0 <= sy <= h):
            return None
        return sx / w, 1.0 - sy / h

    def _on_preview_probe(self, scene_pt, preview) -> bool:
        """按下探针：命中了可点/可拖的图元？只判命中，不打开输入框。"""
        if preview is not self.preview:
            return False
        dock = self._current_dock()
        if dock is None:
            return False
        uv = self._scene_uv(scene_pt, preview)
        if uv is None:
            return False
        return self._find_text_hit(dock, uv[0], uv[1]) is not None

    def _on_preview_click(self, scene_pt, preview) -> bool:
        """预览区单击：命中图上文字 → 就地输入框；没命中交给平移/复位。"""
        if preview is not self.preview:
            return False
        dock = self._current_dock()
        if dock is None:
            return False
        uv = self._scene_uv(scene_pt, preview)
        if uv is None:
            return False
        hit = self._find_text_hit(dock, uv[0], uv[1])
        if hit is None:
            self._clear_selected_edit()
            self._clear_prop_highlight()
            return False
        if hit.get("kind") == "series":
            # 普通数据曲线只负责把右侧切到曲线样式；不画拖拽框（不可拖）
            self._clear_selected_edit()
            self._focus_property_for_hit(hit)
            self.status_label.setText(
                "已选中曲线：右侧已切到曲线样式（颜色/线宽/线型/显示名）")
            return True
        if hit.get("kind") == "legend_box":
            # 图例框：点框（非文字）只选中并提示拖动，不弹文字输入
            self._select_edit(dock, hit)
            self._focus_property_for_hit(hit)
            self.status_label.setText(
                "已选中图例框：按住拖动可移动位置（点文字改图例名）")
            return True
        self._select_edit(dock, hit)
        self._focus_property_for_hit(hit)
        if hit.get("kind") == "phase_curve":
            self.status_label.setText(
                "已选中曲线：上下拖动可调整整行位置（点空白取消选中）")
            return True
        view_pos = preview.mapFromScene(scene_pt)
        self._open_inline_edit(
            view_pos, hit.get("edit_text", hit["text"]),
            lambda text, h=hit, d=dock: self._apply_preview_edit(d, h, text))
        self.status_label.setText(
            f"正在编辑：{self._hit_label(hit)}（回车应用 · Esc 取消）")
        return True

    @staticmethod
    def _hit_sig(hit):
        return (hit.get("kind"), hit.get("index"), hit.get("which"),
                hit.get("peak_key"), hit.get("legend_base"),
                hit.get("tick_index"), hit.get("tick_value"),
                hit.get("edge"))

    def _select_edit(self, dock, hit) -> None:
        self._selected_edit = {
            "dock_key": self._current_key,
            "sig": self._hit_sig(hit),
            "kind": hit.get("kind"),
        }
        self._refresh_selection_overlay()

    def _clear_selected_edit(self) -> None:
        self._selected_edit = None
        self.preview.clear_selection_overlay()

    def _selected_region(self, dock):
        sel = self._selected_edit
        if not sel or dock is None:
            return None
        if sel.get("dock_key") != self._current_key:
            return None
        sig = sel.get("sig")
        for region in self._collect_text_regions(dock):
            if self._hit_sig(region) == sig:
                return region
        return None

    @staticmethod
    def _region_overlay_geometry(region, pix):
        w = float(pix.width())
        h = float(pix.height())

        def pt(u, v):
            return u * w, (1.0 - v) * h

        if "bbox" in region:
            x0, y0, x1, y1 = region["bbox"]
            sx0, sy0 = pt(x0, y1)
            sx1, sy1 = pt(x1, y0)
            return ((sx0, sy0, sx1, sy1),
                    [(sx0, sy0), (sx1, sy0), (sx1, sy1), (sx0, sy1)])
        if "segment" in region:
            a, b = region["segment"]
            p0 = pt(a[0], a[1])
            p1 = pt(b[0], b[1])
            mid = ((p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0)
            bbox = (min(p0[0], p1[0]) - 3, min(p0[1], p1[1]) - 3,
                    max(p0[0], p1[0]) + 3, max(p0[1], p1[1]) + 3)
            return bbox, [p0, p1, mid]
        if "rect" in region:
            x0, y0, x1, y1 = region["rect"]
            sx0, sy0 = pt(x0, y1)
            sx1, sy1 = pt(x1, y0)
            return ((sx0, sy0, sx1, sy1),
                    [(sx0, sy0), (sx1, sy0), (sx1, sy1), (sx0, sy1)])
        if "polyline" in region and region["polyline"]:
            sc = [pt(u, v) for u, v in region["polyline"]]
            xs = [p[0] for p in sc]
            ys = [p[1] for p in sc]
            bbox = (min(xs) - 3, min(ys) - 3, max(xs) + 3, max(ys) + 3)
            handles = [sc[0], sc[len(sc) // 2], sc[-1]]
            return bbox, handles
        return None, []

    def _refresh_selection_overlay(self) -> None:
        preview = self.preview
        if not hasattr(preview, "set_selection_overlay"):
            return
        if self.preview_stack.currentWidget() is not self.preview:
            preview.clear_selection_overlay()
            return
        if self._selected_edit is None:
            preview.clear_selection_overlay()
            return
        dock = self._current_dock()
        pix = preview._pix
        if dock is None or pix is None or pix.isNull():
            preview.clear_selection_overlay()
            return
        region = self._selected_region(dock)
        if region is None:
            preview.clear_selection_overlay()
            return
        bbox, handles = self._region_overlay_geometry(region, pix)
        preview.set_selection_overlay(bbox, handles)

    def _data_to_frac(self, dock, x, y):
        content = _content(dock)
        fig = getattr(content, "figure", None)
        ax = _first_axes(content)
        if fig is None or ax is None:
            return None
        try:
            W = float(fig.bbox.width)
            H = float(fig.bbox.height)
            px, py = ax.transData.transform((float(x), float(y)))
            return float(px) / W, float(py) / H
        except Exception:                          # noqa: BLE001
            return None

    def _frac_to_data(self, dock, u, v):
        content = _content(dock)
        fig = getattr(content, "figure", None)
        ax = _first_axes(content)
        if fig is None or ax is None:
            return None
        try:
            W = float(fig.bbox.width)
            H = float(fig.bbox.height)
            x, y = ax.transData.inverted().transform(
                (float(u) * W, float(v) * H))
            return float(x), float(y)
        except Exception:                          # noqa: BLE001
            return None

    def _on_preview_drag_start(self, scene_pt, preview) -> bool:
        if preview is not self.preview:
            return False
        dock = self._current_dock()
        if dock is None:
            return False
        uv = self._scene_uv(scene_pt, preview)
        if uv is None:
            return False
        # PPT 式直接拖：按下点命中的图元就是拖拽对象（不必先点一次选中）
        hit = self._find_text_hit(dock, uv[0], uv[1])
        region = hit
        if region is None:
            sel = self._selected_edit
            if not sel or sel.get("dock_key") != self._current_key:
                return False
            region = self._selected_region(dock)
            if region is None:
                return False
        kind = region.get("kind")
        if kind == "box":
            # 矩形框文字：按住直接拖整个框（与框内部/边同一条路径）
            idx_box = region.get("index")
            box_reg = next(
                (r for r in self._collect_text_regions(dock)
                 if r.get("kind") == "box_geom"
                 and r.get("index") == idx_box), None)
            if box_reg is None:
                return False
            region = box_reg
            kind = "box_geom"
        if kind not in ("text", "ref_line", "span_geom",
                        "arrow_geom", "box_geom", "phase_curve",
                        "axis_text", "legend_label", "legend_box",
                        "peak_label", "hkl_label"):
            return False
        self._select_edit(dock, hit or region)
        self._cancel_inline_edit()
        u, v = uv
        style = get_style(dock)
        idx = region.get("index")
        state = None
        try:
            if kind == "axis_text":
                x0, y0, x1, y1 = region["bbox"]
                pad = 0.006
                if not (x0 - pad <= u <= x1 + pad
                        and y0 - pad <= v <= y1 + pad):
                    return False
                which = region.get("which")
                if which not in ("title", "xlabel", "ylabel"):
                    return False
                state = {"kind": kind, "which": which, "mode": "offset",
                         "start_uv": uv, "orig": {}}
            elif kind in ("legend_label", "legend_box"):
                x0, y0, x1, y1 = region["bbox"]
                pad = 0.006
                if not (x0 - pad <= u <= x1 + pad
                        and y0 - pad <= v <= y1 + pad):
                    return False
                lregs = [r for r in self._collect_text_regions(dock)
                         if r.get("kind") == "legend_label"]
                if not lregs and kind == "legend_label":
                    return False
                anchor = region.get("legend_anchor")
                if not (isinstance(anchor, (list, tuple))
                        and len(anchor) == 2):
                    if lregs:
                        lx0 = min(r["bbox"][0] for r in lregs)
                        ly1 = max(r["bbox"][3] for r in lregs)
                    else:
                        lx0, ly1 = x0, y1
                    anchor = (lx0, ly1)
                state = {"kind": "legend_label", "mode": "legend",
                         "start_uv": uv,
                         "anchor": (float(anchor[0]), float(anchor[1])),
                         "orig": {}}
            elif kind in ("peak_label", "hkl_label"):
                x0, y0, x1, y1 = region["bbox"]
                pad = 0.006
                if not (x0 - pad <= u <= x1 + pad
                        and y0 - pad <= v <= y1 + pad):
                    return False
                ax = _first_axes(_content(dock))
                if ax is None:
                    return False
                tag = (("peak", region.get("peak_key"))
                       if kind == "peak_label"
                       else ("hkl_label", region.get("index")))
                start_frac = None
                for t in ax.texts:
                    if getattr(t, "_xrd_edit", None) != tag:
                        continue
                    try:
                        tx, ty = t.get_position()
                        start_frac = self._data_to_frac(dock, tx, ty)
                    except Exception:              # noqa: BLE001
                        start_frac = None
                    break
                if start_frac is None:
                    return False
                state = {"kind": kind, "mode": "move", "start_uv": uv,
                         "start_frac": start_frac, "orig": {},
                         "peak_key": region.get("peak_key"),
                         "index": region.get("index")}
            elif kind == "text":
                x0, y0, x1, y1 = region["bbox"]
                pad = 0.006
                if not (x0 - pad <= u <= x1 + pad
                        and y0 - pad <= v <= y1 + pad):
                    return False
                items = list(style.get("texts") or [])
                if not (isinstance(idx, int) and 0 <= idx < len(items)):
                    return False
                item = dict(items[idx])
                f0 = self._data_to_frac(dock, item.get("x", 0),
                                        item.get("y", 0))
                if f0 is None:
                    return False
                state = {"kind": kind, "index": idx, "mode": "move",
                         "start_uv": uv, "start_frac": f0, "orig": item}
            elif kind == "ref_line":
                a, b = region["segment"]
                if self._seg_dist(u, v, a, b) > 0.02:
                    return False
                items = list(style.get("ref_lines") or [])
                if not (isinstance(idx, int) and 0 <= idx < len(items)):
                    return False
                item = dict(items[idx])
                mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
                state = {"kind": kind, "index": idx, "mode": "move",
                         "start_uv": uv, "start_frac": mid, "orig": item}
            elif kind == "span_geom":
                a, b = region["segment"]
                if self._seg_dist(u, v, a, b) > 0.02:
                    return False
                items = list(style.get("spans") or [])
                if not (isinstance(idx, int) and 0 <= idx < len(items)):
                    return False
                item = dict(items[idx])
                mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
                state = {"kind": kind, "index": idx, "mode": "edge",
                         "edge": region.get("edge"), "start_uv": uv,
                         "start_frac": mid, "orig": item}
            elif kind == "arrow_geom":
                a, b = region["segment"]
                d0 = ((u - a[0]) ** 2 + (v - a[1]) ** 2) ** 0.5
                d1 = ((u - b[0]) ** 2 + (v - b[1]) ** 2) ** 0.5
                if d0 <= 0.03:
                    mode, f0 = "end0", a
                elif d1 <= 0.03:
                    mode, f0 = "end1", b
                else:
                    if self._seg_dist(u, v, a, b) > 0.02:
                        return False
                    mode, f0 = "move", None
                items = list(style.get("arrows") or [])
                if not (isinstance(idx, int) and 0 <= idx < len(items)):
                    return False
                item = dict(items[idx])
                state = {"kind": kind, "index": idx, "mode": mode,
                         "start_uv": uv, "p0": a, "p1": b,
                         "start_frac": f0, "orig": item}
            elif kind == "phase_curve":
                pts = region.get("polyline") or []
                if self._polyline_dist(u, v, pts) > float(
                        region.get("tol", 0.022)) * 1.4:
                    return False
                pkey = str(region.get("index") or "")
                pcfg = style.get("phase") if isinstance(
                    style.get("phase"), dict) else {}
                offsets = pcfg.get("stack_offsets") if isinstance(
                    pcfg.get("stack_offsets"), dict) else {}
                try:
                    off0 = float(offsets.get(pkey) or 0.0)
                except (TypeError, ValueError):
                    off0 = 0.0
                try:
                    step_v = float(pcfg.get("stack_step") or 1.0)
                except (TypeError, ValueError):
                    step_v = 1.0
                data_pt = self._frac_to_data(dock, u, v)
                if data_pt is None:
                    return False
                state = {"kind": kind, "index": pkey, "mode": "vertical",
                         "start_uv": uv, "offset": off0,
                         "step": max(step_v, 1e-6),
                         "start_y": float(data_pt[1]), "orig": {}}
            elif kind == "box_geom":
                x0, y0, x1, y1 = region["rect"]
                corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                ds = [((u - cx) ** 2 + (v - cy) ** 2) ** 0.5
                      for cx, cy in corners]
                j = min(range(4), key=lambda i: ds[i])
                if ds[j] <= 0.03:
                    mode, ci, f0 = "corner", j, corners[j]
                else:
                    edges = (((x0, y0), (x1, y0)),
                             ((x1, y0), (x1, y1)),
                             ((x1, y1), (x0, y1)),
                             ((x0, y1), (x0, y0)))
                    d = min(self._seg_dist(u, v, ea, eb)
                            for ea, eb in edges)
                    if d > 0.02:
                        inside = (x0 <= u <= x1 and y0 <= v <= y1)
                        if not inside:
                            return False
                    mode, ci, f0 = "move", -1, None
                items = list(style.get("boxes") or [])
                if not (isinstance(idx, int) and 0 <= idx < len(items)):
                    return False
                item = dict(items[idx])
                state = {"kind": kind, "index": idx, "mode": mode,
                         "corner": ci, "start_uv": uv,
                         "corners": corners, "start_frac": f0,
                         "orig": item}
        except Exception:                          # noqa: BLE001
            return False
        if state is None:
            return False
        state["last_scene"] = (float(scene_pt.x()), float(scene_pt.y()))
        self._drag_state = state
        return True

    def _on_preview_drag_move(self, scene_pt, preview) -> None:
        st = self._drag_state
        if not st or preview is not self.preview:
            return
        lx, ly = st.get("last_scene",
                        (float(scene_pt.x()), float(scene_pt.y())))
        dx = float(scene_pt.x()) - lx
        dy = float(scene_pt.y()) - ly
        if dx or dy:
            preview.move_selection_overlay(dx, dy)
            st["last_scene"] = (float(scene_pt.x()), float(scene_pt.y()))

    def _on_preview_drag_end(self, scene_pt, preview) -> None:
        st = self._drag_state
        self._drag_state = None
        if not st or preview is not self.preview:
            return
        dock = self._current_dock()
        if dock is None:
            return
        uv = self._scene_uv(scene_pt, preview)
        if uv is None:
            self._refresh_selection_overlay()
            return
        su, sv = st["start_uv"]
        du = uv[0] - su
        dv = uv[1] - sv
        if abs(du) < 1e-4 and abs(dv) < 1e-4:
            self._refresh_selection_overlay()
            return
        kind = st["kind"]
        idx = st.get("index")
        item = st["orig"]
        style = get_style(dock)
        changed = False
        try:
            if kind == "axis_text":
                which = st.get("which")
                content = _content(dock)
                fig = getattr(content, "figure", None)
                if fig is None:
                    return
                w_in, h_in = fig.get_size_inches()
                dx_pts = du * float(w_in) * 72.0
                dy_pts = dv * float(h_in) * 72.0
                skey = {"title": "title_offset",
                        "xlabel": "xlabel_offset",
                        "ylabel": "ylabel_offset"}.get(which)
                if not skey:
                    return
                old_off = style.get(skey)
                ox = oy = 0.0
                if isinstance(old_off, (list, tuple)) and len(old_off) == 2:
                    try:
                        ox, oy = float(old_off[0]), float(old_off[1])
                    except (TypeError, ValueError):
                        ox = oy = 0.0
                style[skey] = [ox + dx_pts, oy + dy_pts]
                self._apply_style()
                changed = True
            elif kind == "legend_label":
                anchor = st.get("anchor") or (0.0, 1.0)
                style["legend_anchor"] = [float(anchor[0]) + du,
                                          float(anchor[1]) + dv]
                self._apply_style()
                changed = True
            elif kind == "peak_label":
                f0 = st.get("start_frac")
                if f0 is None:
                    return
                nd = self._frac_to_data(dock, f0[0] + du, f0[1] + dv)
                if nd is None:
                    return
                pkey = str(st.get("peak_key") or "")
                overrides = dict(style.get("peak_label_overrides") or {})
                entry = dict(overrides.get(pkey) or {})
                entry["pos"] = [nd[0], nd[1]]
                overrides[pkey] = entry
                style["peak_label_overrides"] = overrides
                self._apply_style()
                self._fill_peak_label_list()
                changed = True
            elif kind == "hkl_label":
                f0 = st.get("start_frac")
                if f0 is None:
                    return
                nd = self._frac_to_data(dock, f0[0] + du, f0[1] + dv)
                if nd is None:
                    return
                idx2 = st.get("index")
                if not isinstance(idx2, int):
                    return
                items = list(style.get("hkl_labels") or [])
                if not (0 <= idx2 < len(items)):
                    return
                item = dict(items[idx2])
                item["pos"] = [nd[0], nd[1]]
                items[idx2] = item
                style["hkl_labels"] = items
                self._apply_style()
                changed = True
            elif kind == "text":
                f0 = st["start_frac"]
                nd = self._frac_to_data(dock, f0[0] + du, f0[1] + dv)
                if nd is None:
                    return
                self.update_text_annotation(
                    idx, nd[0], nd[1], str(item.get("text") or ""))
                changed = True
            elif kind == "ref_line":
                orient = "h" if item.get("orientation") == "h" else "v"
                f0 = st["start_frac"]
                if orient == "h":
                    nd = self._frac_to_data(dock, f0[0], f0[1] + dv)
                    val = nd[1] if nd is not None else None
                else:
                    nd = self._frac_to_data(dock, f0[0] + du, f0[1])
                    val = nd[0] if nd is not None else None
                if val is None:
                    return
                self.update_ref_line(idx, orient, val,
                                     str(item.get("label") or ""))
                changed = True
            elif kind == "span_geom":
                orient = "h" if item.get("orientation") == "h" else "v"
                f0 = st["start_frac"]
                if orient == "h":
                    nd = self._frac_to_data(dock, f0[0], f0[1] + dv)
                    val = nd[1] if nd is not None else None
                else:
                    nd = self._frac_to_data(dock, f0[0] + du, f0[1])
                    val = nd[0] if nd is not None else None
                if val is None:
                    return
                lo = float(item.get("lo"))
                hi = float(item.get("hi"))
                if lo > hi:
                    lo, hi = hi, lo
                try:
                    edge = (float(st.get("edge"))
                            if st.get("edge") is not None else lo)
                except (TypeError, ValueError):
                    edge = lo
                if abs(edge - lo) <= abs(edge - hi):
                    lo = val
                else:
                    hi = val
                lo, hi = sorted((lo, hi))
                if hi <= lo:
                    return
                color = str(item.get("color") or "#3b82f6")
                try:
                    alpha = float(item.get("alpha")
                                  if item.get("alpha") is not None else 0.16)
                except (TypeError, ValueError):
                    alpha = 0.16
                self.update_span(idx, orient, lo, hi, color, alpha)
                # 选择保持在被拖动的那条边界上
                for rr in self._collect_text_regions(dock):
                    if (rr.get("kind") == "span_geom"
                            and rr.get("index") == idx
                            and rr.get("edge") is not None
                            and abs(float(rr.get("edge")) - val) < 1e-9):
                        self._selected_edit = {
                            "dock_key": self._current_key,
                            "sig": self._hit_sig(rr),
                            "kind": "span_geom"}
                        break
                changed = True
            elif kind == "arrow_geom":
                x0 = float(item.get("x0"))
                y0 = float(item.get("y0"))
                x1 = float(item.get("x1"))
                y1 = float(item.get("y1"))
                mode = st["mode"]
                if mode in ("end0", "end1"):
                    f0 = st["start_frac"]
                    nd = self._frac_to_data(dock, f0[0] + du, f0[1] + dv)
                    if nd is None:
                        return
                    if mode == "end0":
                        x0, y0 = nd
                    else:
                        x1, y1 = nd
                else:
                    p0, p1 = st["p0"], st["p1"]
                    n0 = self._frac_to_data(dock, p0[0] + du, p0[1] + dv)
                    n1 = self._frac_to_data(dock, p1[0] + du, p1[1] + dv)
                    if n0 is None or n1 is None:
                        return
                    x0, y0 = n0
                    x1, y1 = n1
                self.update_arrow(idx, x0, y0, x1, y1,
                                  str(item.get("text") or ""),
                                  str(item.get("color") or "#1f2937"))
                changed = True
            elif kind == "phase_curve":
                nd = self._frac_to_data(dock, uv[0], uv[1])
                if nd is None:
                    return
                delta_y = float(nd[1]) - float(st.get("start_y", 0.0))
                step_v = max(float(st.get("step", 1.0)), 1e-6)
                pkey = str(st.get("index") or "")
                pcfg = dict(style.get("phase") or {})
                offsets = dict(pcfg.get("stack_offsets") or {})
                offsets[pkey] = float(st.get("offset", 0.0)) + delta_y / step_v
                pcfg["stack_offsets"] = offsets
                style["phase"] = pcfg
                self._apply_style()
                changed = True
            elif kind == "box_geom":
                bx = float(item.get("x"))
                by = float(item.get("y"))
                bw = float(item.get("w"))
                bh = float(item.get("h"))
                x0, x1 = ((bx, bx + bw) if bw > 0
                          else (bx + bw, bx))
                y0, y1 = ((by, by + bh) if bh > 0
                          else (by + bh, by))
                mode = st["mode"]
                corners = st["corners"]
                if mode == "corner":
                    ci = int(st.get("corner", -1))
                    f0 = st["start_frac"]
                    nd = self._frac_to_data(dock, f0[0] + du,
                                            f0[1] + dv)
                    if nd is None:
                        return
                    nx, ny = nd
                    if ci == 0:
                        x0, y0 = nx, ny
                    elif ci == 1:
                        x1, y0 = nx, ny
                    elif ci == 2:
                        x1, y1 = nx, ny
                    elif ci == 3:
                        x0, y1 = nx, ny
                    else:
                        return
                else:
                    fx0, fy0 = corners[0]
                    fx1, fy1 = corners[2]
                    n0 = self._frac_to_data(dock, fx0 + du, fy0 + dv)
                    n1 = self._frac_to_data(dock, fx1 + du, fy1 + dv)
                    if n0 is None or n1 is None:
                        return
                    x0, x1 = sorted((n0[0], n1[0]))
                    y0, y1 = sorted((n0[1], n1[1]))
                xlo, xhi = sorted((x0, x1))
                ylo, yhi = sorted((y0, y1))
                nw = xhi - xlo
                nh = yhi - ylo
                if nw <= 0 or nh <= 0:
                    return
                self.update_box(idx, xlo, ylo, nw, nh,
                                str(item.get("text") or ""),
                                str(item.get("color") or "#1f2937"))
                changed = True
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"拖动修改失败：{err}")
            return
        if changed:
            self.status_label.setText("已拖动修改（仅当前图）")
            self._render_preview()

    def _on_batch_tile_click(self, scene_pt, preview, key) -> bool:
        """批量网格里点某张图的元素：只编辑这一张（不批量同步）。"""
        dock = self._work_host(key)
        if dock is None:
            return False
        uv = self._scene_uv(scene_pt, preview)
        if uv is None:
            return False
        hit = self._find_text_hit(dock, uv[0], uv[1])
        if hit is None:
            return False
        self._focus_property_for_hit(hit, select=False)
        if hit.get("kind") in ("series", "phase_curve"):
            self.status_label.setText(
                "已选中曲线：右侧已切到曲线样式（仅改这一张仍用就地编辑/"
                "单图面板）")
            return True
        view_pos = preview.mapFromScene(scene_pt)
        self._open_inline_edit(
            view_pos, hit.get("edit_text", hit["text"]),
            lambda text, h=hit, d=dock, k=key: self._apply_tile_edit(
                d, k, h, text),
            preview=preview)
        self.status_label.setText(
            f"正在编辑：{self._hit_label(hit)}（仅修改这一张；"
            "批量改请用右侧面板 · 回车应用 · Esc 取消）")
        return True

    def _apply_preview_edit(self, dock, hit, new_text: str) -> None:
        if dock is not self._current_dock():
            return
        kind = hit.get("kind")
        text = str(new_text or "")
        style = get_style(dock)
        if kind == "axis_text":
            which = hit.get("which")
            field = self._fields.get(which)
            if field is None:
                return
            self._syncing = True
            try:
                field.setText(text)
            finally:
                self._syncing = False
            self._apply_axis_fields()
            self.status_label.setText(f"已修改{self._hit_label(hit)}")
            return
        if kind in ("xtick", "ytick"):
            axis = "x" if kind == "xtick" else "y"
            ticks = list(hit.get("ticks") or [])
            labels = list(hit.get("labels") or [])
            idx = int(hit.get("tick_index", -1))
            if not (0 <= idx < len(ticks)) or idx >= len(labels):
                return
            labels[idx] = text
            style[f"{axis}_ticks"] = ticks
            style[f"{axis}_tick_labels"] = labels
            ft = self._fields.get(f"{axis}_ticks")
            fl = self._fields.get(f"{axis}_tick_labels")
            self._syncing = True
            try:
                if ft is not None:
                    ft.setText(", ".join(f"{float(v):g}" for v in ticks
                                         if v == v))
                if fl is not None:
                    fl.setText(", ".join(labels))
            finally:
                self._syncing = False
            self._redraw_style_default()
            self.status_label.setText(f"已修改 {axis.upper()} 刻度文字")
            return
        if kind == "legend_label":
            base = hit.get("legend_base")
            if not base:
                return
            series = style.setdefault("series", {})
            entry = dict(series.get(base) or {})
            clean = text.strip()
            if clean:
                entry["label"] = clean
            else:
                entry.pop("label", None)
            if entry:
                series[base] = entry
            else:
                series.pop(base, None)
            self._apply_style()
            self._load_series_fields()
            self.status_label.setText("已修改图例文字")
            return
        if kind == "text":
            idx = int(hit.get("index", -1))
            texts = list(style.get("texts") or [])
            if not (0 <= idx < len(texts)) or not text.strip():
                self.status_label.setText("文字不能为空")
                return
            item = texts[idx]
            self.update_text_annotation(idx, item.get("x", 0.0),
                                        item.get("y", 0.0), text)
            return
        if kind == "ref":
            idx = int(hit.get("index", -1))
            lines = list(style.get("ref_lines") or [])
            if not (0 <= idx < len(lines)):
                return
            item = lines[idx]
            self.update_ref_line(idx, item.get("orientation", "v"),
                                 item.get("value", 0.0), text)
            return
        if kind == "arrow":
            idx = int(hit.get("index", -1))
            arrows = list(style.get("arrows") or [])
            if not (0 <= idx < len(arrows)):
                return
            item = arrows[idx]
            self.update_arrow(idx, item.get("x0", 0.0),
                              item.get("y0", 0.0), item.get("x1", 0.0),
                              item.get("y1", 0.0), text,
                              item.get("color", "#1f2937"))
            return
        if kind == "peak_label":
            key = str(hit.get("peak_key") or "")
            if not key:
                return
            overrides = dict(style.get("peak_label_overrides") or {})
            entry = dict(overrides.get(key) or {})
            entry["text"] = text.strip()
            entry["show"] = True
            overrides[key] = entry
            style["peak_label_overrides"] = overrides
            self._apply_style()
            self._fill_peak_label_list()
            self.status_label.setText("已修改峰位标签")
            return
        if kind == "colorbar_label":
            style["colorbar_label"] = text
            field = self._fields.get("colorbar_label")
            if field is not None:
                self._syncing = True
                try:
                    field.setText(text)
                finally:
                    self._syncing = False
            self._apply_style()
            self.status_label.setText("已修改色标标题")
            return
        if kind == "ref_line":
            vals = self._parse_numbers(text, 1)
            idx = int(hit.get("index", -1))
            lines = list(style.get("ref_lines") or [])
            if vals is None or not (0 <= idx < len(lines)):
                self.status_label.setText("参考线数值无效")
                return
            item = dict(lines[idx])
            item["value"] = vals[0]
            lines[idx] = item
            style["ref_lines"] = lines
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已修改参考线数值")
            return
        if kind == "span_geom":
            vals = self._parse_numbers(text, 2)
            idx = int(hit.get("index", -1))
            spans = list(style.get("spans") or [])
            if vals is None or not (0 <= idx < len(spans)):
                self.status_label.setText("阴影区间格式：下限, 上限")
                return
            lo, hi = sorted(vals)
            if hi <= lo:
                self.status_label.setText("阴影区间无效：上限需大于下限")
                return
            item = dict(spans[idx])
            item["lo"] = lo
            item["hi"] = hi
            spans[idx] = item
            style["spans"] = spans
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已修改阴影区间")
            return
        if kind == "arrow_geom":
            vals = self._parse_numbers(text, 4)
            idx = int(hit.get("index", -1))
            arrows = list(style.get("arrows") or [])
            if vals is None or not (0 <= idx < len(arrows)):
                self.status_label.setText(
                    "箭头坐标格式：x0, y0, x1, y1")
                return
            item = dict(arrows[idx])
            item.update({"x0": vals[0], "y0": vals[1],
                         "x1": vals[2], "y1": vals[3]})
            arrows[idx] = item
            style["arrows"] = arrows
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已修改箭头坐标")
            return
        if kind == "box_geom":
            vals = self._parse_numbers(text, 4)
            idx = int(hit.get("index", -1))
            boxes = list(style.get("boxes") or [])
            if vals is None or not (0 <= idx < len(boxes)):
                self.status_label.setText(
                    "矩形框格式：x, y, 宽, 高")
                return
            if vals[2] == 0 or vals[3] == 0:
                self.status_label.setText("矩形框宽/高不能为 0")
                return
            item = dict(boxes[idx])
            item.update({"x": vals[0], "y": vals[1],
                         "w": vals[2], "h": vals[3]})
            boxes[idx] = item
            style["boxes"] = boxes
            self._apply_style()
            self._refresh_annotation_lists()
            self.status_label.setText("已修改矩形框位置")
            return
        if kind == "box":
            idx = int(hit.get("index", -1))
            boxes = list(style.get("boxes") or [])
            if not (0 <= idx < len(boxes)):
                return
            item = boxes[idx]
            self.update_box(idx, item.get("x", 0.0), item.get("y", 0.0),
                            item.get("w", 1.0), item.get("h", 1.0),
                            text, item.get("color", "#1f2937"))
            return
        if kind == "hkl_label":
            idx = int(hit.get("index", -1))
            items = list(style.get("hkl_labels") or [])
            if not (0 <= idx < len(items)):
                return
            item = dict(items[idx])
            item["label"] = text.strip()
            item["show"] = bool(text.strip())
            items[idx] = item
            style["hkl_labels"] = items
            self._apply_style()
            self._fill_hkl_list()
            self.status_label.setText("已修改晶面指数")
            return
        if kind == "scale_note":
            field = self._fields.get("scale_note")
            if field is not None:
                self._syncing = True
                try:
                    field.setText(text.strip())
                finally:
                    self._syncing = False
            self._write_snapshot({"色标说明": text.strip()})
            self.status_label.setText("已修改色标说明")

    def _apply_tile_edit(self, dock, key: str, hit, new_text: str) -> None:
        """批量网格里针对某一张图改文字/数字；只写这一张，不批量同步。"""
        if dock is None or self._work_host(key) is not dock:
            return
        kind = hit.get("kind")
        text = str(new_text or "")
        style = get_style(dock)
        old_style = deepcopy(style)
        changed_style = False
        redraw = True
        if kind == "axis_text":
            ax = _first_axes(_content(dock))
            if ax is None:
                return
            which = hit.get("which")
            if which == "title":
                ax.set_title(text)
            elif which == "xlabel":
                ax.set_xlabel(text)
            elif which == "ylabel":
                ax.set_ylabel(text)
            else:
                return
            ts = getattr(dock, "text_state", None)
            if isinstance(ts, dict):
                ts[which] = text
            changed_style = False
        elif kind in ("xtick", "ytick"):
            axis = "x" if kind == "xtick" else "y"
            ticks = list(hit.get("ticks") or [])
            labels = list(hit.get("labels") or [])
            idx = int(hit.get("tick_index", -1))
            if not (0 <= idx < len(ticks)) or idx >= len(labels):
                return
            labels[idx] = text
            style[f"{axis}_ticks"] = ticks
            style[f"{axis}_tick_labels"] = labels
            changed_style = True
        elif kind == "legend_label":
            base = hit.get("legend_base")
            if not base:
                return
            series = style.setdefault("series", {})
            entry = dict(series.get(base) or {})
            clean = text.strip()
            if clean:
                entry["label"] = clean
            else:
                entry.pop("label", None)
            if entry:
                series[base] = entry
            else:
                series.pop(base, None)
            changed_style = True
        elif kind == "text":
            idx = int(hit.get("index", -1))
            items = list(style.get("texts") or [])
            if not (0 <= idx < len(items)) or not text.strip():
                self.status_label.setText("文字不能为空")
                return
            item = dict(items[idx])
            item["text"] = text.strip()
            items[idx] = item
            style["texts"] = items
            changed_style = True
        elif kind == "ref":
            idx = int(hit.get("index", -1))
            items = list(style.get("ref_lines") or [])
            if not (0 <= idx < len(items)):
                return
            item = dict(items[idx])
            item["label"] = text.strip()
            items[idx] = item
            style["ref_lines"] = items
            changed_style = True
        elif kind == "arrow":
            idx = int(hit.get("index", -1))
            items = list(style.get("arrows") or [])
            if not (0 <= idx < len(items)):
                return
            item = dict(items[idx])
            item["text"] = text.strip()
            items[idx] = item
            style["arrows"] = items
            changed_style = True
        elif kind == "box":
            idx = int(hit.get("index", -1))
            items = list(style.get("boxes") or [])
            if not (0 <= idx < len(items)):
                return
            item = dict(items[idx])
            item["text"] = text.strip()
            items[idx] = item
            style["boxes"] = items
            changed_style = True
        elif kind == "peak_label":
            pkey = str(hit.get("peak_key") or "")
            if not pkey:
                return
            overrides = dict(style.get("peak_label_overrides") or {})
            entry = dict(overrides.get(pkey) or {})
            entry["text"] = text.strip()
            entry["show"] = True
            overrides[pkey] = entry
            style["peak_label_overrides"] = overrides
            changed_style = True
        elif kind == "colorbar_label":
            style["colorbar_label"] = text
            changed_style = True
        elif kind == "hkl_label":
            idx = int(hit.get("index", -1))
            items = list(style.get("hkl_labels") or [])
            if not (0 <= idx < len(items)):
                return
            item = dict(items[idx])
            item["label"] = text.strip()
            item["show"] = bool(text.strip())
            items[idx] = item
            style["hkl_labels"] = items
            changed_style = True
        elif kind == "scale_note":
            if isinstance(dock, _WorkPanelHost):
                snap = dict(dock.snapshot or {})
                snap["色标说明"] = text.strip()
                dock.snapshot = snap
                dock.refresh_base()
            else:
                return
        elif kind == "ref_line":
            vals = self._parse_numbers(text, 1)
            idx = int(hit.get("index", -1))
            items = list(style.get("ref_lines") or [])
            if vals is None or not (0 <= idx < len(items)):
                self.status_label.setText("参考线数值无效")
                return
            item = dict(items[idx])
            item["value"] = vals[0]
            items[idx] = item
            style["ref_lines"] = items
            changed_style = True
        elif kind == "span_geom":
            vals = self._parse_numbers(text, 2)
            idx = int(hit.get("index", -1))
            items = list(style.get("spans") or [])
            if vals is None or not (0 <= idx < len(items)):
                self.status_label.setText("阴影区间格式：下限, 上限")
                return
            lo, hi = sorted(vals)
            if hi <= lo:
                self.status_label.setText("阴影区间无效：上限需大于下限")
                return
            item = dict(items[idx])
            item["lo"], item["hi"] = lo, hi
            items[idx] = item
            style["spans"] = items
            changed_style = True
        elif kind == "arrow_geom":
            vals = self._parse_numbers(text, 4)
            idx = int(hit.get("index", -1))
            items = list(style.get("arrows") or [])
            if vals is None or not (0 <= idx < len(items)):
                self.status_label.setText("箭头坐标格式：x0, y0, x1, y1")
                return
            item = dict(items[idx])
            item.update({"x0": vals[0], "y0": vals[1],
                         "x1": vals[2], "y1": vals[3]})
            items[idx] = item
            style["arrows"] = items
            changed_style = True
        elif kind == "box_geom":
            vals = self._parse_numbers(text, 4)
            idx = int(hit.get("index", -1))
            items = list(style.get("boxes") or [])
            if vals is None or not (0 <= idx < len(items)):
                self.status_label.setText("矩形框格式：x, y, 宽, 高")
                return
            if vals[2] == 0 or vals[3] == 0:
                self.status_label.setText("矩形框宽/高不能为 0")
                return
            item = dict(items[idx])
            item.update({"x": vals[0], "y": vals[1],
                         "w": vals[2], "h": vals[3]})
            items[idx] = item
            style["boxes"] = items
            changed_style = True
        else:
            return
        dock.figure_saved = False
        if redraw:
            self._rebuild_work_host(dock)
        else:
            self._mark_modified(dock)
        if changed_style and old_style != get_style(dock):
            self._style_undo.append([(key, old_style)])
            self._style_redo.clear()
            if key == self._current_key:
                self._style_baseline = deepcopy(get_style(dock))
            self._update_history_buttons()
        self._render_preview()
        self.status_label.setText(
            f"已修改这张图的{self._hit_label(hit)}（仅此图；"
            "批量同步请用右侧面板）")

    def _schedule_preview(self) -> None:
        self._preview_timer.start(90)

    def _preview_targets(self):
        if self.preview_stack.currentWidget() is self.batch_scroll:
            return [pv for _tile, pv, _lbl in self._batch_tiles.values()]
        return [self.preview]

    def _preview_zoom_all(self, factor: float) -> None:
        for pv in self._preview_targets():
            pv.zoom_by(factor)

    def _preview_fit_all(self) -> None:
        for pv in self._preview_targets():
            pv.reset_view()

    @staticmethod
    def _figure_pixmap(fig, dock, dpi: int) -> QPixmap:
        buf = io.BytesIO()
        with page_size_context(fig, dock):
            fig.savefig(buf, format="png", dpi=dpi,
                        facecolor="white", edgecolor="white")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue(), "PNG")
        return pix

    def _clear_batch_tiles(self) -> None:
        while self.batch_grid.count():
            item = self.batch_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._batch_tiles = {}
        self._batch_keys = []

    def _sync_batch_tiles(self, pairs) -> None:
        keys = [k for k, _ in pairs]
        if keys == self._batch_keys and self._batch_tiles:
            return
        self._clear_batch_tiles()
        self._batch_keys = list(keys)
        n = len(pairs)
        cols = 2 if n <= 4 else 3
        for idx, (key, dock) in enumerate(pairs):
            tile = QWidget()
            tile.setObjectName("batchPreviewTile")
            v = QVBoxLayout(tile)
            v.setContentsMargins(2, 2, 2, 2)
            v.setSpacing(4)
            title = str(dock.windowTitle()
                        or getattr(dock, "panel_display", key))
            lbl = QLabel(title)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setToolTip(key)
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored,
                              QSizePolicy.Policy.Fixed)
            theme.style(
                lbl,
                lambda t: f"color: {t['TEXT']}; font-weight: 600;")
            pv = _FigurePreview()
            pv.setMinimumSize(260, 200)
            pv.on_click = (
                lambda pt, p=pv, k=key: self._on_batch_tile_click(
                    pt, p, k))
            v.addWidget(lbl)
            v.addWidget(pv, 1)
            row, col = divmod(idx, cols)
            self.batch_grid.addWidget(tile, row, col)
            self._batch_tiles[key] = (tile, pv, lbl)
        for c in range(cols):
            self.batch_grid.setColumnStretch(c, 1)
        rows = max(1, (n + cols - 1) // cols)
        for r in range(rows):
            self.batch_grid.setRowStretch(r, 1)

    def _render_batch_previews(self, pairs) -> None:
        """批量选择时中心区同时显示这几张同类型图（不是只显示一张）。"""
        self.preview.clear_selection_overlay()
        self._sync_batch_tiles(pairs)
        for key, dock in pairs:
            entry = self._batch_tiles.get(key)
            if entry is None:
                continue
            _tile, pv, _lbl = entry
            fig = getattr(_content(dock), "figure", None)
            if fig is None:
                pv.clear("这张图还没有可预览的画布")
                continue
            try:
                try:
                    dpr = max(1.0, float(pv.devicePixelRatioF()))
                except Exception:                  # noqa: BLE001
                    dpr = 1.0
                dpi = int(min(320, max(130, round(130 * dpr))))
                pix = self._figure_pixmap(fig, dock, dpi)
                if pix.isNull():
                    pv.clear("预览渲染失败")
                else:
                    pv.set_pixmap(pix)
            except Exception as err:               # noqa: BLE001
                pv.clear(f"预览渲染失败：{err}")
        self.preview_stack.setCurrentWidget(self.batch_scroll)

    def _render_preview(self) -> None:
        self._preview_timer.stop()
        if (not getattr(self, "_docs", None)
                and self._current_key is None
                and hasattr(self, "preview_title")):
            self._show_empty_state()
            return
        pairs = self._batch_pairs()
        if len(pairs) > 1 and self._current_external() is None:
            self._render_batch_previews(pairs)
            return
        self.preview_stack.setCurrentWidget(self.preview)
        self._clear_batch_tiles()
        fig = self._current_figure()
        if fig is None:
            self.preview.clear("这张图还没有可预览的画布")
            return
        dock = self._current_dock()
        preview = self.preview
        old_w = (float(preview._pix.width())
                 if preview._pix is not None and not preview._pix.isNull()
                 else 0.0)
        center_frac = None
        if old_w > 0 and not preview._fit_mode:
            try:
                vp = preview.viewport()
                cs = preview.mapToScene(vp.rect().center())
                rect = preview.sceneRect()
                if rect.width() > 0 and rect.height() > 0:
                    center_frac = (cs.x() / rect.width(),
                                   cs.y() / rect.height())
            except Exception:                      # noqa: BLE001
                center_frac = None
        try:
            dpr = max(1.0, float(preview.devicePixelRatioF()))
            zscale = 1.0
            if old_w > 0 and not preview._fit_mode:
                try:
                    zscale = max(1.0, float(preview.transform().m11()))
                except Exception:                  # noqa: BLE001
                    zscale = 1.0
            dpi = int(min(600, max(180, round(180 * dpr * zscale))))
            pix = self._figure_pixmap(fig, dock, dpi)
            if pix.isNull():
                preview.clear("预览渲染失败")
            else:
                preview.set_pixmap(pix)
                new_w = float(pix.width())
                if center_frac is not None and old_w > 0 and new_w > 0:
                    k = new_w / old_w
                    if abs(k - 1.0) > 1e-3:
                        preview.scale(1.0 / k, 1.0 / k)
                    rect = preview.sceneRect()
                    target = (QPointF(center_frac[0] * rect.width(),
                                      center_frac[1] * rect.height()))
                    preview.centerOn(target)
                self._refresh_selection_overlay()
        except Exception as err:                   # noqa: BLE001
            preview.clear(f"预览渲染失败：{err}")

    def render_now(self) -> None:
        """工作台堆叠页上屏时由 _show_workbench_page 调用：确保首帧有图。"""
        if self._current_key is not None:
            self._render_preview()

    # ── 恢复默认 / 导出 / 退出 ────────────────────────────────────
    def _reset_current(self) -> None:
        host = self._current_dock()
        if host is None:
            return
        key = self._current_key
        pairs = self._batch_pairs()
        if not pairs:
            pairs = [(key, host)]
        ext = self._current_external()
        if ext is not None:
            old = deepcopy(get_style(host))
            new_state = default_style()
            clear_style_artists(host)
            host.figure_style = deepcopy(new_state)
            try:
                host.text_state = {}
            except Exception:                      # noqa: BLE001
                pass
            if old != new_state:
                self._style_undo.append([(key, old)])
                self._style_redo.clear()
            self._style_baseline = deepcopy(new_state)
            self._rebuild_work_host(host)
            self._build_properties(host, key)
            self._render_preview()
            self._update_history_buttons()
            self.status_label.setText("已恢复默认外观")
            return
        content = _content(host)
        ax = _first_axes(content)
        fig = getattr(content, "figure", None)
        if ax is None or fig is None:
            return
        view = key.split("|", 1)[0]
        title, xlabel, ylabel = _default_texts(
            view, getattr(host, "panel_display", host.windowTitle()))
        f = self._fields
        self._syncing = True
        try:
            if "title" in f:
                f["title"].setText(title)
                f["xlabel"].setText(xlabel)
                f["ylabel"].setText(ylabel)
                idx = f["scale"].findData("linear")
                if idx >= 0:
                    f["scale"].setCurrentIndex(idx)
                for name, value in (("left", 0.125), ("bottom", 0.11),
                                    ("right", 0.9), ("top", 0.88)):
                    f[name].setValue(value)
        finally:
            self._syncing = False
        old_entry = [(k, deepcopy(get_style(d)))
                     for k, d in pairs if d is not None]
        new_state = default_style()
        if any(st != new_state for _k, st in old_entry):
            self._style_undo.append(old_entry)
            self._style_redo.clear()
        self._style_baseline = deepcopy(new_state)
        self._update_history_buttons()
        for k, d in pairs:
            if d is None:
                continue
            dv = k.split("|", 1)[0]
            if isinstance(d, _WorkPanelHost):
                snap = dict(d.snapshot or {})
                for name in _RESET_KEYS.get(dv, ()):
                    if name in _DISPLAY_DEFAULTS:
                        snap[name] = _DISPLAY_DEFAULTS[name]
                d.snapshot = snap
            clear_style_artists(d)
            d.figure_style = deepcopy(new_state)
            try:
                panel_display = getattr(d, "panel_display", k)
                t, xl, yl = _default_texts(dv, panel_display)
                d.text_state = {"title": t, "xlabel": xl, "ylabel": yl,
                                "scale": "linear",
                                "margins": [0.125, 0.11, 0.9, 0.88]}
            except Exception:                      # noqa: BLE001
                pass
            if isinstance(d, _WorkPanelHost):
                d.refresh_base()
            self._rebuild_work_host(d)
            d.figure_saved = False
        self._build_properties(host, key)
        self._render_preview()
        self.status_label.setText(
            f"已恢复默认外观（{len(pairs)} 张同类图）" if len(pairs) > 1
            else "已恢复默认外观")

    def _figure_and_host_for_key(self, key):
        host = self._work_host(key)
        if host is None:
            return None, None, str(key)
        fig = getattr(host, "figure", None)
        if fig is None:
            fig = getattr(_content(host), "figure", None)
        try:
            title = str(host.windowTitle()
                        or getattr(host, "panel_display", key))
        except Exception:                          # noqa: BLE001
            title = str(key)
        return fig, host, title

    def _build_collage_figure(self, keys, cols: int, labels: bool = True,
                              gap: float = 0.12, img_dpi: int = 220):
        """把多张图渲染成子图拼成一张新 Figure（跨类型可拼）。"""
        from matplotlib.figure import Figure
        import matplotlib.image as mpimg
        imgs = []
        for key in keys:
            fig, host, title = self._figure_and_host_for_key(key)
            if fig is None:
                continue
            try:
                buf = io.BytesIO()
                with page_size_context(fig, host):
                    fig.savefig(buf, format="png", dpi=int(img_dpi),
                                facecolor="white", edgecolor="white")
                arr = mpimg.imread(io.BytesIO(buf.getvalue()), format="png")
                imgs.append((key, arr, title))
            except Exception:                      # noqa: BLE001
                continue
        if not imgs:
            return None
        n = len(imgs)
        cols = max(1, min(int(cols or 1), n))
        rows = (n + cols - 1) // cols
        aspects = []
        for _key, arr, _title in imgs:
            try:
                aspects.append(arr.shape[0] / max(1, arr.shape[1]))
            except Exception:                      # noqa: BLE001
                pass
        aspect = (sum(aspects) / len(aspects)) if aspects else 0.65
        panel_w = 3.4
        panel_h = max(1.8, min(4.8, panel_w * aspect))
        gap_in = max(0.0, min(0.8, float(gap or 0.0)))
        fig_w = cols * panel_w + max(0, cols - 1) * gap_in + 0.25
        fig_h = rows * panel_h + max(0, rows - 1) * gap_in + 0.25
        comp = Figure(figsize=(fig_w, fig_h), dpi=120)
        gs = comp.add_gridspec(
            rows, cols, left=0.02, right=0.98, top=0.97, bottom=0.03,
            wspace=(gap_in / panel_w if cols > 1 else 0.0),
            hspace=(gap_in / panel_h if rows > 1 else 0.0))
        for i, (_key, arr, _title) in enumerate(imgs):
            r, c = divmod(i, cols)
            ax = comp.add_subplot(gs[r, c])
            ax.imshow(arr, aspect="auto")
            ax.set_axis_off()
            if labels:
                tag = f"({chr(ord('a') + i)})" if i < 26 else f"({i + 1})"
                try:
                    ax.text(
                        0.02, 0.98, tag, transform=ax.transAxes,
                        ha="left", va="top", fontsize=12,
                        fontweight="bold", color="#111111", zorder=5,
                        bbox=dict(facecolor="white", edgecolor="none",
                                  alpha=0.78, pad=1.0))
                except Exception:              # noqa: BLE001
                    pass
        return comp

    def _open_collage_dialog(self) -> None:
        if not self._docs:
            self._log_and_status("没有可拼图的图")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("多子图拼图")
        dlg.resize(1180, 760)
        root = QHBoxLayout(dlg)
        left = QVBoxLayout()
        left.addWidget(QLabel("选择要拼在一起的图（可跨类型）"))
        sel = QListWidget()
        sel.setObjectName("collage_doc_list")
        sel.setMinimumWidth(230)
        default_keys = set(self._valid_selection_keys or [])
        if len(default_keys) < 2:
            default_keys = {k for k, _ in self._docs}
        for key, title in self._docs:
            it = QListWidgetItem(title)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked
                             if key in default_keys
                             else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, key)
            sel.addItem(it)
        left.addWidget(sel, 1)
        form = QFormLayout()
        cols = QSpinBox()
        cols.setRange(1, 6)
        cols.setValue(2)
        form.addRow("列数", cols)
        gap = QDoubleSpinBox()
        gap.setRange(0.0, 0.8)
        gap.setDecimals(2)
        gap.setSingleStep(0.02)
        gap.setValue(0.12)
        form.addRow("间距（英寸）", gap)
        labels = QCheckBox("添加子图编号 (a)(b)(c)…")
        labels.setChecked(True)
        form.addRow(labels)
        left.addLayout(form)
        btns = QHBoxLayout()
        preview_btn = QPushButton("刷新预览")
        export_btn = QPushButton("导出拼图…")
        theme.style_save_button(export_btn)
        close_btn = QPushButton("关闭")
        btns.addWidget(preview_btn)
        btns.addWidget(export_btn)
        btns.addWidget(close_btn)
        left.addLayout(btns)
        preview_host = QWidget()
        preview_lay = QVBoxLayout(preview_host)
        preview_lay.setContentsMargins(0, 0, 0, 0)
        root.addLayout(left, 0)
        root.addWidget(preview_host, 1)
        state = {"canvas": None, "fig": None, "keys": []}

        def _checked_keys():
            out = []
            for i in range(sel.count()):
                it = sel.item(i)
                if it.checkState() == Qt.CheckState.Checked:
                    out.append(it.data(Qt.ItemDataRole.UserRole))
            return out

        def _build(img_dpi=200):
            keys = _checked_keys()
            state["keys"] = keys
            if not keys:
                self._log_and_status("拼图：至少勾选一张图")
                return None
            fig = self._build_collage_figure(
                keys, int(cols.value()), bool(labels.isChecked()),
                float(gap.value()), img_dpi=img_dpi)
            if fig is None:
                self._log_and_status("拼图失败：没有可用画布")
            return fig

        def _refresh():
            fig = _build(200)
            if fig is None:
                return
            old = state["canvas"]
            if old is not None:
                preview_lay.removeWidget(old)
                old.deleteLater()
            from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
            canvas = FigureCanvasQTAgg(fig)
            canvas.setMinimumSize(500, 380)
            preview_lay.addWidget(canvas, 1)
            try:
                canvas.draw_idle()
            except Exception:                      # noqa: BLE001
                pass
            state["canvas"] = canvas
            state["fig"] = fig

        def _export():
            from xrd_toolkit.gui.plot_export import GO_EDIT, _ask_save_options
            from xrd_toolkit.simulation import plot_style
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            # 先弹选项，再按目标 DPI 重新拼图，避免低分辨率放大
            opts = _ask_save_options(dlg)
            if opts is None or opts is GO_EDIT:
                return
            fmt = str(opts.get("fmt") or "png")
            try:
                dpi = max(120, int(opts.get("dpi") or 300))
            except (TypeError, ValueError):
                dpi = 300
            fig = _build(img_dpi=min(400, max(200, dpi)))
            if fig is None:
                return
            FigureCanvasAgg(fig)
            filters = {"png": "PNG 图片 (*.png)",
                       "tif": "TIFF 图片 (*.tif *.tiff)",
                       "pdf": "PDF (*.pdf)", "svg": "SVG (*.svg)"}
            path, _flt = QFileDialog.getSaveFileName(
                dlg, "导出拼图",
                str(paths.OUTPUTS_DIR / f"collage.{fmt}"),
                filters.get(fmt, "图片 (*)"))
            if not path:
                return
            if not str(path).lower().endswith("." + fmt):
                path = f"{path}.{fmt}"
            extra = {"transparent": True} if opts.get("transparent") else {}
            try:
                plot_style.savefig_paper(fig, path, dpi=dpi, **extra)
            except Exception as err:               # noqa: BLE001
                self._log_and_status(f"导出拼图失败：{err}")
                return
            self.status_label.setText(f"已导出拼图：{Path(path).name}")
            _log(self.window, f"已导出拼图：{path}")
            dlg.accept()

        preview_btn.clicked.connect(_refresh)
        export_btn.clicked.connect(_export)
        close_btn.clicked.connect(dlg.reject)
        state["sel"] = sel
        self._collage_state = state
        self._collage_dialog = dlg
        dlg.show()
        _refresh()

    def _export_current(self) -> None:
        ext = self._current_external()
        dock = self._current_dock()
        fig = self._current_figure()
        if fig is None:
            self._log_and_status("这张图还没有可导出的画布")
            return
        from xrd_toolkit.gui.plot_export import save_figure_with_options
        if ext is not None:
            stem = str(ext.get("title") or "figure")
        else:
            stem = str(dock.windowTitle()
                       or getattr(dock, "panel_display", "figure"))
        with page_size_context(fig, dock):
            saved = save_figure_with_options(
                self.window, fig, stem, title="导出图片",
                size_note=page_size_note(dock) if dock is not None else "",
                on_edit=lambda: self.status_label.setText("继续编辑当前图"))
        if saved is not None:
            if dock is not None:
                dock.figure_saved = True
            self.status_label.setText(f"已导出：{saved.name}")

    def _batch_export(self) -> None:
        """把工作台列表里的图（含转入图）按同一格式/DPI 一次导出。"""
        docs = []
        for k, _title in self._docs:
            fig, host, title = self._figure_and_host_for_key(k)
            if fig is None or host is None:
                continue
            docs.append((k, host, title))
        if not docs:
            self._log_and_status("没有可批量导出的图")
            return
        from xrd_toolkit.gui.plot_export import (
            GO_EDIT, _ask_save_options)
        from xrd_toolkit.simulation import plot_style
        notes = {n for n in (page_size_note(d) for _k, d, _t in docs) if n}
        size_note = next(iter(notes)) if len(notes) == 1 else ""
        options = _ask_save_options(self.window, size_note=size_note)
        if options is None or options is GO_EDIT:
            return
        folder = QFileDialog.getExistingDirectory(
            self.window, "选择批量导出文件夹", str(paths.OUTPUTS_DIR))
        if not folder:
            self.status_label.setText("已取消批量导出")
            return
        out_dir = Path(folder)
        ext = options["fmt"]
        extra = {"transparent": True} if options.get("transparent") else {}
        saved = failed = 0
        used = set()
        for key, dock, title in docs:
            fig = getattr(dock, "figure", None)
            if fig is None:
                try:
                    fig = getattr(_content(dock), "figure", None)
                except Exception:                  # noqa: BLE001
                    fig = None
            if fig is None:
                continue
            title = str(title or key)
            stem = re.sub(r'[\\/:*?"<>|]+', "_", title).strip() or "figure"
            name = out_dir / f"{stem}.{ext}"
            n = 2
            while name.exists() or str(name) in used:
                name = out_dir / f"{stem}_{n}.{ext}"
                n += 1
            used.add(str(name))
            try:
                with page_size_context(fig, dock):
                    plot_style.savefig_paper(fig, str(name),
                                             dpi=options["dpi"], **extra)
                dock.figure_saved = True
                saved += 1
            except Exception as err:               # noqa: BLE001
                failed += 1
                _log(self.window, f"批量导出失败：{title}（{err}）")
        tail = f"，失败 {failed} 张" if failed else ""
        msg = f"批量导出完成：{saved} 张 → {folder}{tail}（{options['fmt'].upper()}，{options['dpi']} dpi）"
        self.status_label.setText(msg)
        _log(self.window, msg)

    def _copy_current(self) -> None:
        """当前图按 200 dpi 复制到系统剪贴板（直接粘进 Word/PPT）。"""
        fig = self._current_figure()
        if fig is None:
            self._log_and_status("这张图还没有可复制的画布")
            return
        dock = self._current_dock()
        try:
            buf = io.BytesIO()
            with page_size_context(fig, dock):
                fig.savefig(buf, format="png", dpi=200,
                            facecolor="white", edgecolor="white")
            pix = QPixmap()
            pix.loadFromData(buf.getvalue(), "PNG")
            if pix.isNull():
                self._log_and_status("复制失败：图片渲染为空")
                return
            QApplication.clipboard().setPixmap(pix)
            self.status_label.setText("已复制当前图到剪贴板")
        except Exception as err:                   # noqa: BLE001
            self._log_and_status(f"复制失败：{err}")

    def _log_and_status(self, text: str) -> None:
        self.status_label.setText(text)
        _log(self.window, text)

    def _exit_workbench(self) -> None:
        closer = getattr(self.window, "exit_draw_workbench", None)
        if callable(closer):
            closer()
            return
        btn = getattr(self.window, "draw_btn", None)
        if btn is not None and btn.isChecked():
            btn.setChecked(False)
            return
        parent = self.parentWidget()
        if parent is not None:
            parent.hide()


def open_external_figure(window: QMainWindow, key: str, title: str,
                         figure_getter, get_opts, apply_opts,
                         view_label: str = "工作台图",
                         render_copy=None) -> None:
    """从精修/物相/原位等专业工作台跳转画图工作台编辑其当前图。

    编辑只落在画图副本上，不调用 apply_opts 回写源图；同 key 再次登记
    保留已做的画图修改。
    """
    ensure = getattr(window, "ensure_draw_editor", None)
    if callable(ensure):
        ensure()
    opener = getattr(window, "open_draw_workbench", None)
    if not callable(opener):
        return
    if getattr(window, "draw_editor", None) is None:
        opener(None)
    editor = getattr(window, "draw_editor", None)
    if editor is None:
        return
    editor.register_external(key, title, figure_getter, get_opts,
                             apply_opts, view_label, render_copy=render_copy)
    opener(key)


class DrawPage(QWidget):
    """画图工作台的中央页面（方案 C：QStackedWidget 第 2 页，不再进 MDI）。

    以前画图工作台是 QMdiSubWindow 并 showMaximized()：进入/退出会抢
    MDI 的最大化槽、把底层图子窗口改尺寸，再用伪造 resize + 全量同步
    draw 补救，结果退出既卡又把图拉变形。改成堆叠页后，进出只切页，
    底层 MDI、子窗口几何、最大化状态和画布一像素都不动。
    """

    def __init__(self, window):
        super().__init__()
        self._window = window
        self.panel_key = "Draw|workbench"
        self._editor = None
        self.setObjectName("drawWorkbenchPage")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 4)
        root.setSpacing(4)
        holder = QWidget()
        holder.setObjectName("drawCardHolder")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(6, 0, 6, 0)
        hl.setSpacing(0)
        card = QFrame()
        card.setObjectName("drawWorkspaceCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        theme.style(
            card,
            "QFrame#drawWorkspaceCard { background: transparent;"
            " border: none; }")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(1, 1, 1, 1)
        cl.setSpacing(0)
        # 轻标题栏：保持原来 MDI 子窗口「画图工作台 + ×」的观感
        bar = QWidget(card)
        bar.setObjectName("drawPageTitleBar")
        bar.setFixedHeight(30)
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        theme.style(
            bar,
            lambda t: (
                "QWidget#drawPageTitleBar {"
                f" background: {t['SURFACE_ALT']};"
                f" border-bottom: 1px solid {t['BORDER']};"
                " }"))
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(8, 0, 6, 0)
        hb.setSpacing(2)
        left_pad = QWidget(bar)
        left_pad.setFixedWidth(22)
        title = QLabel("画图工作台", bar)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.style(
            title,
            lambda t: f"color: {t['TEXT']}; font-size: 13px;"
                      " font-weight: 600;")
        close_btn = QPushButton("×", bar)
        close_btn.setObjectName("drawPageCloseBtn")
        close_btn.setFixedSize(22, 22)
        close_btn.setFlat(True)
        close_btn.setToolTip("退出画图工作台")
        theme.style(
            close_btn,
            lambda t: (
                "QPushButton#drawPageCloseBtn { border: none;"
                " border-radius: 4px;"
                f" color: {t['SECTION_TEXT']}; font-size: 15px;"
                " padding: 0; }"
                "QPushButton#drawPageCloseBtn:hover {"
                f" background: {theme.css_rgba(t['ACCENT'], 0.13)};"
                f" color: {t['TEXT']}; }}"))
        close_btn.clicked.connect(self._close_clicked)
        hb.addWidget(left_pad)
        hb.addStretch(1)
        hb.addWidget(title)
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

    def setWidget(self, widget):
        self._editor = widget
        self._card_layout.addWidget(widget, 1)

    def widget(self):
        return self._editor

    def _close_clicked(self):
        window = self._window
        if getattr(window, "_closing", False):
            return
        btn = getattr(window, "draw_btn", None)
        if btn is not None and btn.isChecked():
            btn.setChecked(False)
            return
        closer = getattr(window, "exit_draw_workbench", None)
        if callable(closer):
            closer()

    def closeEvent(self, event):                   # noqa: N802
        self._close_clicked()
        event.ignore()


# 兼容旧导入名（工作台本身不再使用 QMdiSubWindow）
DrawSubWindow = DrawPage
