"""掩膜工作台（2026-10-27；2026-10-30 改为嵌入主窗口）。

2026-11-14 用户：改成和校准一样的格局——中央 MDI 子窗口只放 2D 图
（+ 下方 1D 预览）和视野/保存按钮；画掩膜、自动检测、掩膜文件、
生成范围等**调整控件全部搬进参数坞新增的「掩膜」页**。进入掩膜时
参数坞自动露出并拉宽到不缩小中央 2D 图的宽度（最多 380 px，见
panel_layout._widen_param_dock_for_task），日志坞继续收起；工作台
底部保留消息行和状态行（看图时的反馈）。

流程（对应 Week 9 任务一）：
  1. 打开编辑器：自动载入文件栏勾选的第一张原始图；参数坞「掩膜」
     页顶部的「图像」下拉可以换图（与文件栏双击互为镜像）；文件栏
     保留（勾选 = 批量范围）；
  2. 手动画：画笔、橡皮、矩形；或点 [孤立坏点（局部）]。
     [整环离群（实验性）] 与 GSAS-II 的自动斑点掩膜（spot mask）同一思路，
     真实环可能被误标，只作参考（见 services/mask.py）；
  3. [保存掩膜工程…] 写 .mask.npz（mask + 来源分层 + 元数据，可再打开
     继续改）；[打开掩膜…] 读回来（也能读 .npy/.edf）；[导出通用掩膜…]
     另存 .npy/.edf 给外部工具（只有遮/不遮，不含来源）；
  4. [预览效果]：只画掩膜前/后的 1D，不建产物；
     [生成掩膜 2D]：按范围（当前图像 / 勾选的 N 个文件）在 stage cache
     写 manifest（原始图 + mask），文件栏出现「掩膜后的 2D」条目。

视图：点亮 [放大镜] = 滚轮以光标为中心缩放 + 左键拖 = 框选放大；
熄灭 = 左键画掩膜；中键（或 ⌥/Shift + 左键）拖动平移；
[复位视图]（Home 键同效）回全图。
mask 永远是全分辨率；只有**显示**按视图降采样（块内取最大，来源数组按
优先级取），所以缩到全图时孤立坏点也不会被平均掉。底图与 overlay 只画
视野内的那块，overlay 每 16 ms 合并一次并 blit，绘制时不会整屏重画。

像素约定：mask[y, x] = True 表示该像素被遮掉；与
`services.mask`、`services.integrator` 一致。mask 必须与图像同形。
"""
import time
from collections import OrderedDict
from functools import partial
from pathlib import Path

import numpy as np
from scipy import ndimage
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.colors import LogNorm
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
    QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QMdiSubWindow, QScrollArea, QSizePolicy,
    QSpinBox, QVBoxLayout, QWidget)

from xrd_toolkit import __version__
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.files.open_figures import set_workbench_open
from xrd_toolkit.gui.figure_layout import compact_margins
from xrd_toolkit.gui.image_utils import downsample_max
from xrd_toolkit.gui.panel_state import _collect_geometry, _log
from xrd_toolkit.gui.tasks import BackgroundTask, user_error_text
from xrd_toolkit.gui import dialog_style, theme
from xrd_toolkit.gui.figure_zoom import CanvasNavOverlay
from xrd_toolkit.gui.theme import TEXT, section_header, set_role
from xrd_toolkit.paths import OUTPUTS_DIR
from xrd_toolkit.services.data_loader import load_diffraction_image
from xrd_toolkit.services.hot_pixels import mask_hot_pixels, mask_suspicion
from xrd_toolkit.services.integrator import integrate_1d
from xrd_toolkit.services import mask_params, masked2d
from xrd_toolkit.services.mask import (
    RECIPE_SUFFIX, beamstop_mask, combine_masks, is_recipe, load_mask,
    load_recipe, mask_stats, radial_outlier_mask, saturation_mask,
    save_mask, save_recipe)


# overlay 三种来源的配色：都避开 magma 的橙黄主色带，叠在亮斑上也能分辨。
COLOR_MANUAL = (229, 57, 53)    # 红：画笔/矩形
COLOR_HOT = (0, 229, 255)       # 青：自动坏点（局部）
COLOR_RADIAL = (118, 255, 3)    # 绿：径向 nσ（实验性）
COLOR_SATURATION = (255, 0, 255)   # 品红：饱和像素
COLOR_BEAMSTOP = (255, 152, 0)     # 橙：直射光斑/束挡（参数化）
MASK_ALPHA = 115                # ≈ 0.45

SRC_MANUAL = 3                  # mask 来源标记（只影响显示，不参与产物）
SRC_HOT = 2                     # 数值越大越优先：降采样取 max 时手动盖住自动
SRC_RADIAL = 1
SRC_SATURATION = 4
SRC_BEAMSTOP = 5
SRC_MAX = SRC_BEAMSTOP

MIN_VIEW_SPAN = 8.0             # 最多放大到 8×8 图像像素
MAX_DS = 8                      # 显示降采样上限

# 掩膜画布白边（100 dpi 设计像素；compact_margins 会按 figure dpi 等比
# 放大，Retina 上是 2×）。预览的 ylabel 曾经贴到画布左缘（x=0），原先
# 留 50；2026-12-01 用户："counts / 2θ 看不完全"——根因是 Retina 上
# 边距按设备像素算被减半（已在 compact_margins 修），这里再把左边距
# 加到 72、标签放大到 9pt、底边 44→50，给轴标签留足空间；hspace 随
# 画布算。见 figure_layout.compact_margins / 2026-11-16 用户"图再大一点"。
_MASK_MARGINS = {"left_px": 72, "right_px": 6, "bottom_px": 50,
                 "top_px": 8, "hspace": 0.08}

# 来源值 → RGBA 的查表（0 = 没遮，全透明）；降采样后一次 gather 上色
_MASK_LUT = np.zeros((256, 4), dtype=np.uint8)
_MASK_LUT[SRC_MANUAL] = (*COLOR_MANUAL, MASK_ALPHA)
_MASK_LUT[SRC_HOT] = (*COLOR_HOT, MASK_ALPHA)
_MASK_LUT[SRC_RADIAL] = (*COLOR_RADIAL, MASK_ALPHA)
_MASK_LUT[SRC_SATURATION] = (*COLOR_SATURATION, MASK_ALPHA)
_MASK_LUT[SRC_BEAMSTOP] = (*COLOR_BEAMSTOP, MASK_ALPHA)


def _radial_worker(image, center, n_sigma):
    """后台线程跑径向 nσ；放在模块级，避免闭包在 QThread 里的生命周期坑。"""
    return radial_outlier_mask(image, center, n_sigma=n_sigma)


def _preview_worker(image, mask, geom, npt, unmasked):
    """后台算 1D 预览：无 mask 曲线可复用，只重算带 mask 的那条。"""
    if unmasked is None:
        t0, y0 = integrate_1d(image, npt=npt, **geom)
    else:
        t0, y0 = unmasked
    if mask is None or not mask.any():
        return t0, y0, None, None
    _t1, y1 = integrate_1d(image, npt=npt, mask=mask, **geom)
    return t0, y0, t0, y1


class MaskWorkbench(QWidget):
    """掩膜中央子窗口的内容（由主窗口装进 MDI 子窗口，2026-10-30）。

    2026-11-14 起与校准同格局：这里只放**图**（2D + 1D 预览 + 视野
    按钮 + 状态行）；调整控件住在参数坞「掩膜」页（self.param_page，
    首次创建时挂进主窗口 param_stack）。退出/关闭只隐藏子窗口，掩膜
    状态留着，下次再点 [掩膜] 继续。
    """

    TOOL_BRUSH = "brush"
    TOOL_ERASER = "eraser"
    TOOL_RECT = "rect"
    TOOL_ELLIPSE = "ellipse"
    TOOL_LASSO = "lasso"
    TOOL_NAMES = {TOOL_BRUSH: "画笔", TOOL_ERASER: "橡皮",
                  TOOL_RECT: "矩形", TOOL_ELLIPSE: "椭圆",
                  TOOL_LASSO: "套索"}

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("mask_workbench")

        self.image = None
        self.image_path = None
        self.mask = None
        self._source = None          # uint8：每个掩膜像素的来源（只影响配色）
        self.mask_path = None
        # 从旧项目方案迁移过来的掩膜工程：只作兜底（该图自己的掩膜优先）
        self._fallback_mask_recipe = None
        self._fallback_mask_geometry = ""
        self._undo = []
        self._tool = self.TOOL_BRUSH
        self._drawing = False
        self._last = None
        self._rect_start = None
        self._rect_patch = None
        self._lasso_points = None       # 套索：拖动经过的像素坐标
        self._base_artist = None
        self._overlay_artist = None
        self._overlay_ds = None
        self._norm = None
        self._auto_task = None
        self._figure_appearance = {}   # 画图工作台统一样式外观
        # 自动检测新增的像素（[查看改动] 用它定位；重复点按依次看各处）
        self._last_added = None
        self._locate_labels = None
        self._locate_order = []
        self._locate_idx = 0
        self._locate_patch = None
        # 1D 实时预览：防抖 + 后台积分 + 无 mask 曲线缓存
        self._preview_task = None
        self._preview_epoch = 0
        self._preview_cache = None
        # 每张图各记一份 mask（换图按图载入；最近 4 张，防 81 帧吃内存）
        self._mask_cache = OrderedDict()
        # 已经生成过产物的 (原图路径, mask 哈希)：用来把按钮标成"已生成"
        self._generated = set()
        self._generating = False       # 批量生成中：防止 processEvents 重入
        self._image_combo_sig = None
        # 放大镜点亮时的框选放大
        self._zooming = False
        self._zoom_start = None
        # 显示缓存：底图/overlay 降采样 + blitting；mask 仍是全分辨率
        self._disp_ds = 0
        self._disp_box = None        # 显示窗口 (r0, r1, c0, c1)，按 ds 对齐
        self._bg = None
        self._panning = False
        self._pan_start = None
        self._layers = {}
        self._overlay_timer = QTimer(self)
        self._overlay_timer.setSingleShot(True)
        self._overlay_timer.setInterval(16)
        self._overlay_timer.timeout.connect(self._flush_overlay)
        self._view_timer = QTimer(self)
        self._view_timer.setSingleShot(True)
        self._view_timer.setInterval(33)
        self._view_timer.timeout.connect(self._redraw_all)
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(200)
        self._status_timer.timeout.connect(self._update_status)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(250)
        self._preview_timer.timeout.connect(self._refresh_preview)

        self._build()
        # 调整控件全部在参数坞「掩膜」页（2026-11-14）：懒创建、只在
        # 第一次打开掩膜工作台时挂进主窗口的页面栈
        self.param_page = self._build_param_page()
        self._install_param_page()
        self._wire_checked_count()
        self._load_hot_params()
        for btn in (self.findChildren(QPushButton)
                    + self.param_page.findChildren(QPushButton)):
            btn.setAutoDefault(False)
        # Home = 复位视野（与主窗口 app.py 同一套：绑在窗口上、WindowShortcut，
        # 焦点在数值框里时 QAbstractSpinBox 会拦下 Home 当前的光标键——两个
        # 笔刷/σ 输入框里按 Home 不会突然把图缩回去）
        self.home_sc = QShortcut(QKeySequence(Qt.Key_Home), self)
        self.home_sc.setContext(Qt.WindowShortcut)
        self.home_sc.activated.connect(self._reset_view)
        # 只有进入掩膜模式时由主窗口打开：平时它和主窗口的 Home 同键，
        # 两个 WindowShortcut 同时启用会被 Qt 判成歧义、两条都不触发
        self.home_sc.setEnabled(False)
        self._update_status()

    def showEvent(self, event):
        """每次显示：刷新图像下拉；还没有当前图就自动载入第一张原始图。"""
        super().showEvent(event)
        self._refresh_image_combo()
        self._load_hot_params()      # 几何可能换过：按当前配置取参数
        if self.image_path is None:
            # 2026-11-12 用户：进入工作台要跟随文件栏勾选，不是默认第一张。
            checked = gui_sources.first_checked_source(
                self.main, (gui_sources.RAW,))
            if checked is not None:
                self.load_image(Path(checked.path))
            elif self.image_combo.count():
                first = self.image_combo.itemData(0)
                if first:
                    self.load_image(Path(first))
        # 2026-11-14 用户：生成范围默认 = 文件栏勾选的原始图
        self._prefer_checked_scope()

    # ── 界面 ────────────────────────────────────────────────────────
    def _build(self):
        """中央子窗口：顶部视野行 + 2D 画布（含 1D 预览）+ 底部状态行。

        2026-11-14 用户：掩膜改成和校准一样的格局——中间只放图，所有
        调整控件搬进参数坞「掩膜」页（见 _build_param_page）；视野操作
        和 [保存图片…] 留在图旁边，和校准面板顶栏同一姿势。
        """
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 2, 4, 2)
        root.setSpacing(2)

        # ── 顶部：保存图片（放大镜/复原改成贴图的悬浮角标，见画布下方）──
        top = QHBoxLayout()
        top.addStretch(1)
        self.btn_save = QPushButton("保存图片…")
        theme.style_save_button(self.btn_save)
        self.btn_save.setToolTip(
            "把当前掩膜画布（2D + 1D 预览）存成 PNG/TIF/PDF/SVG")
        self.btn_save.clicked.connect(self._save_figure)
        top.addWidget(self.btn_save)
        root.addLayout(top)

        self.fig = Figure(figsize=(10, 7.4))
        # 2D 是主画布：预览只留一条（2026-11-11 用户："让 2D 图大一些"）。
        # hspace 不在这里写死：留给 compact_margins 随画布尺寸调（显式给
        # 了 hspace 的 GridSpec 不再跟 subplots_adjust 走，2026-11-16 实测）。
        gs = self.fig.add_gridspec(2, 1, height_ratios=[4.8, 1.0])
        self.ax_img = self.fig.add_subplot(gs[0])
        self.ax_prev = self.fig.add_subplot(gs[1])
        compact_margins(self.fig, **_MASK_MARGINS)
        self.ax_img.set_axis_off()
        self.ax_prev.set_xlabel("2θ (°)", fontsize=8)
        self.ax_prev.set_ylabel("counts", fontsize=9, color=TEXT)
        self.ax_prev.tick_params(labelsize=8)
        self.ax_prev.grid(alpha=0.25, linestyle=":")
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setFocusPolicy(Qt.StrongFocus)
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_release_event", self._on_release)
        self.canvas.mpl_connect("scroll_event", self._on_scroll)
        self.canvas.mpl_connect("resize_event", self._on_resize)
        self.canvas.mpl_connect("draw_event", self._on_draw)
        self.canvas.mpl_connect("key_press_event", self._on_canvas_key)
        root.addWidget(self.canvas, stretch=1)
        nav = CanvasNavOverlay(self.canvas)
        self.btn_home = nav.home_btn
        self.btn_zoom = nav.zoom_btn
        self.btn_home.setObjectName("mask_home_btn")
        self.btn_zoom.setObjectName("mask_zoom_btn")
        self.btn_home.setToolTip("复原 2D 视图（Home 键同效）")
        self.btn_zoom.setToolTip(
            "点亮 = 滚轮以光标为中心缩放、左键拖 = 框选放大；"
            "熄灭 = 左键画掩膜；中键或 ⌥/Shift + 左键平移")
        self.btn_home.clicked.connect(self._reset_view)
        self.btn_zoom.toggled.connect(self._on_zoom_toggled)

        # ── 底部：状态 + 图例 + 消息（与图一起看，不放参数栏）──────
        status_row = QHBoxLayout()
        self.lbl_status = QLabel("未载入图像：从参数栏「图像」下拉选一张原始图")
        self.lbl_status.setWordWrap(True)
        status_row.addWidget(self.lbl_status, stretch=1)
        self.lbl_legend = QLabel(
            '<span style="color:#e53935">■</span> 手动 '
            '<span style="color:#00e5ff">■</span> 孤立坏点 '
            '<span style="color:#76ff03">■</span> 整环离群 '
            '<span style="color:#ff00ff">■</span> 饱和 '
            '<span style="color:#ff9800">■</span> 束挡')
        self.lbl_legend.setToolTip(
            "红色 = 画笔/矩形；青色 = 孤立坏点（局部）；绿色 = 整环离群"
            "（实验性）；品红 = 饱和像素；橙色 = 直射光斑/束挡。"
            "橡皮擦掉的就是没遮。")
        status_row.addWidget(self.lbl_legend)
        root.addLayout(status_row)
        self.lbl_hint = QLabel("")
        theme.hint(self.lbl_hint)
        self.lbl_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_hint.setWordWrap(True)
        root.addWidget(self.lbl_hint)

    def _build_param_page(self):
        """参数坞「掩膜」页：调整控件全部住这里（2026-11-14）。

        按 275–380 px 排：工具/按钮两列、下拉允许压窄（长文件名省略），
        进工作台时参数坞按"不缩小中央 2D 图"的余量拉宽到最多 380 px
        （见 panel_layout._widen_param_dock_for_task）。
        """
        page = QWidget()
        page.setObjectName("mask_param_page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)

        # ── 图像：文件栏全部原始数据的镜像（双击 = 换图）───────────
        # 2026-11-28：QGroupBox → 和工作台/参数坞同一套 section_header
        # （细线 + 深色标题），组框自带的边框与拉伸空白一并去掉。
        box.addWidget(section_header("图像", first=True))
        self.image_combo = QComboBox()
        self.image_combo.setObjectName("mask_image_combo")
        self.image_combo.setMinimumWidth(120)
        # 水平 Ignored：长文件名不把参数坞撑宽；垂直 Fixed：别被页面
        # 的剩余高度拉成一个大方块（2026-11-14 截图抓到的）
        self.image_combo.setSizePolicy(QSizePolicy.Ignored,
                                       QSizePolicy.Fixed)
        self.image_combo.setToolTip("文件栏里的全部原始数据；切换图像无需关闭工作台")
        self.image_combo.activated.connect(self._on_image_combo)
        box.addWidget(self.image_combo)

        # ── 掩膜文件：工程（可再改） vs 通用掩膜（给外部软件）────
        box.addWidget(section_header("掩膜文件"))
        files_host = QWidget()
        grid = QGridLayout(files_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(3)
        self.btn_load = QPushButton("打开掩膜…")
        self.btn_load.setToolTip(
            "读回<b>掩膜工程</b>（.mask.npz，含来源分层与元数据，可继续改）"
            "或<b>通用掩膜</b>（.npy/.edf，只有遮/不遮）")
        self.btn_load.clicked.connect(self._import_mask)
        grid.addWidget(self.btn_load, 0, 0)
        self.btn_save_recipe = QPushButton("保存掩膜工程…")
        theme.style_save_button(self.btn_save_recipe)
        self.btn_save_recipe.setToolTip(
            "保存 .mask.npz <b>掩膜工程</b>：掩膜、来源分层和参数一起存，"
            "以后可 [打开掩膜…] 继续改；给外部软件用请选 [导出通用掩膜…]")
        self.btn_save_recipe.clicked.connect(self._save_recipe)
        grid.addWidget(self.btn_save_recipe, 0, 1)
        self.btn_save_generic = QPushButton("导出通用掩膜…")
        theme.style_save_button(self.btn_save_generic)
        self.btn_save_generic.setToolTip(
            "另存 .npy/.edf，给 pyFAI-drawmask 等外部工具用"
            "（不含来源分层）")
        self.btn_save_generic.clicked.connect(self._export_generic)
        grid.addWidget(self.btn_save_generic, 1, 0, 1, 2)
        box.addWidget(files_host)

        # ── 绘制：工具两列 + 笔刷 + 撤销/清空 ──────────────────────
        box.addWidget(section_header("绘制"))
        draw_host = QWidget()
        grid = QGridLayout(draw_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(3)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_buttons = {}
        tools = (("画笔", self.TOOL_BRUSH), ("橡皮", self.TOOL_ERASER),
                 ("矩形", self.TOOL_RECT), ("椭圆", self.TOOL_ELLIPSE),
                 ("套索", self.TOOL_LASSO))
        for i, (text, tool) in enumerate(tools):
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setToolTip({
                self.TOOL_BRUSH: "自由涂抹；笔刷大小在下面",
                self.TOOL_ERASER: "擦掉画过的掩膜",
                self.TOOL_RECT: "按住拖一个矩形",
                self.TOOL_ELLIPSE: "按住拖一个椭圆",
                self.TOOL_LASSO: "沿轮廓拖动，松开后围住的区域被遮",
            }[tool])
            btn.clicked.connect(lambda _checked=False, t=tool:
                                self._set_tool(t))
            self.tool_group.addButton(btn)
            self.tool_buttons[tool] = btn
            grid.addWidget(btn, i // 2, i % 2)
        self.tool_buttons[self.TOOL_BRUSH].setChecked(True)
        grid.addWidget(QLabel("笔刷"), 3, 0)
        self.brush = QSpinBox()
        self.brush.setRange(1, 201)
        self.brush.setValue(11)
        self.brush.setSuffix(" px")
        grid.addWidget(self.brush, 3, 1)
        self.btn_undo = QPushButton("撤销")
        self.btn_undo.clicked.connect(self._undo_last)
        grid.addWidget(self.btn_undo, 4, 0)
        self.btn_clear = QPushButton("清空")
        self.btn_clear.setToolTip("清空编辑器里的当前掩膜（已生成的 "
                                  "掩膜 2D 产物不受影响）")
        self.btn_clear.clicked.connect(self._clear)
        grid.addWidget(self.btn_clear, 4, 1)
        box.addWidget(draw_host)

        # ── 自动检测 ───────────────────────────────────────────────
        box.addWidget(section_header("自动检测"))
        detect_host = QWidget()
        gl = QVBoxLayout(detect_host)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(3)
        self.btn_hot = QPushButton("孤立坏点（局部，推荐）")
        self.btn_hot.setToolTip(
            "15×15 局部中值 + 小连通域：只抓孤立亮团/坏点簇，"
            "不碰真实衍射环（生产路径）")
        self.btn_hot.clicked.connect(self._auto_hot)
        gl.addWidget(self.btn_hot)
        self.btn_radial = QPushButton("整环离群（实验性，勿遮真实环）")
        self.btn_radial.setToolTip(
            "按径向环带找离群像素（与 GSAS-II 的自动斑点掩膜（spot mask）同一思路）；"
            "真实衍射环的强弧段/织构（如强织构基片）会被误标，只作参考")
        self.btn_radial.clicked.connect(self._auto_radial)
        gl.addWidget(self.btn_radial)
        row_sat = QHBoxLayout()
        lbl_sat = QLabel("饱和阈值")
        lbl_sat.setToolTip(
            "探测器计数上限（常见 16-bit = 65535）。达到/超过这个值的像素"
            "按饱和遮掉；不同探测器请按实际读数上限填。")
        row_sat.addWidget(lbl_sat, 1)
        self.sat_threshold = QDoubleSpinBox()
        self.sat_threshold.setRange(1.0, 1e12)
        self.sat_threshold.setDecimals(0)
        self.sat_threshold.setValue(65535.0)
        self.sat_threshold.setSuffix(" counts")
        self.sat_threshold.setToolTip(lbl_sat.toolTip())
        row_sat.addWidget(self.sat_threshold)
        gl.addLayout(row_sat)
        self.btn_sat = QPushButton("饱和像素（按阈值）")
        self.btn_sat.setToolTip(
            "把强度 >= 阈值的像素标成饱和（品红）；用于探测器过曝/计数上限。"
            "只标记，不判断这些像素是不是真实强峰。")
        self.btn_sat.clicked.connect(self._auto_saturation)
        gl.addWidget(self.btn_sat)
        self.btn_beamstop = QPushButton("直射光斑/束挡…")
        self.btn_beamstop.setToolTip(
            "以束心为圆心绘制圆形挡板 + 可选支撑臂（参数化候选，不依赖"
            "图像识别）；半径/臂长/臂宽按仪器参数填写，应用后可撤销并调整。")
        self.btn_beamstop.clicked.connect(self._auto_beamstop)
        gl.addWidget(self.btn_beamstop)
        row = QHBoxLayout()
        self.n_sigma_label = QLabel("nσ（仅整环离群）")
        self.n_sigma_label.setToolTip(
            "整环离群的阈值：稳健 σ 的倍数。数值越小越敏感（标记越多）；"
            "孤立坏点检测不使用此值")
        row.addWidget(self.n_sigma_label, 1)
        self.n_sigma = QDoubleSpinBox()
        self.n_sigma.setRange(1.0, 20.0)
        self.n_sigma.setSingleStep(0.5)
        self.n_sigma.setValue(5.0)
        self.n_sigma.setToolTip(
            "整环离群阈值（稳健 σ 倍数）：数值越小越敏感；"
            "孤立坏点检测不使用此值")
        row.addWidget(self.n_sigma)
        gl.addLayout(row)
        self.btn_locate = QPushButton("查看改动")
        self.btn_locate.setToolTip(
            "缩放到上一次自动检测新增的像素；重复点按依次看各处")
        self.btn_locate.setEnabled(False)
        self.btn_locate.clicked.connect(self._locate_changes)
        gl.addWidget(self.btn_locate)
        box.addWidget(detect_host)

        # ── 高级：孤立坏点的检测参数（默认收起）───────────────────
        self.btn_adv = QPushButton("高级（孤立坏点参数）")
        self.btn_adv.setCheckable(True)
        self.btn_adv.setToolTip(
            "中值窗口 / 亮斑倍数 / 面积上限 / 峰值下限 / 扩张 px；"
            "默认值按当前几何配置调过")
        box.addWidget(self.btn_adv)
        self.adv_panel = QWidget()
        adv = QFormLayout(self.adv_panel)
        adv.setContentsMargins(2, 0, 2, 0)
        adv.setSpacing(3)
        self.adv_window = QSpinBox()
        self.adv_window.setRange(3, 51)
        self.adv_window.setSingleStep(2)
        self.adv_window.setValue(15)
        self.adv_window.setToolTip("局部中值窗口（奇数，px）；越大越只看大尺度背景")
        self.adv_ratio = QDoubleSpinBox()
        self.adv_ratio.setRange(1.0, 50.0)
        self.adv_ratio.setDecimals(1)
        self.adv_ratio.setSingleStep(0.5)
        self.adv_ratio.setValue(8.0)
        self.adv_ratio.setSuffix(" ×")
        self.adv_ratio.setToolTip("比局部中值亮多少倍才算候选；越小越激进")
        self.adv_max_area = QSpinBox()
        self.adv_max_area.setRange(10, 100000)
        self.adv_max_area.setSingleStep(50)
        self.adv_max_area.setValue(300)
        self.adv_max_area.setSuffix(" px")
        self.adv_max_area.setToolTip("连通域面积上限；超过视为真实环/亮区，不动")
        self.adv_min_peak = QDoubleSpinBox()
        self.adv_min_peak.setRange(0.0, 1.0e7)
        self.adv_min_peak.setDecimals(0)
        self.adv_min_peak.setValue(20000.0)
        self.adv_min_peak.setSuffix(" counts")
        self.adv_min_peak.setToolTip("候选连通域的峰值下限")
        self.adv_grow = QSpinBox()
        self.adv_grow.setRange(0, 10)
        self.adv_grow.setValue(3)
        self.adv_grow.setSuffix(" px")
        self.adv_grow.setToolTip(
            "检测到芯后向外扩几圈（只吃比背景亮的光晕）；0 = 只遮芯")
        for text, widget in (("窗口", self.adv_window),
                             ("亮斑倍数", self.adv_ratio),
                             ("面积上限", self.adv_max_area),
                             ("峰值下限", self.adv_min_peak),
                             ("扩张", self.adv_grow)):
            adv.addRow(text, widget)
        self.btn_hot_defaults = QPushButton("恢复默认")
        self.btn_hot_defaults.setObjectName("hot_defaults_btn")
        self.btn_hot_defaults.setToolTip(
            "把孤立坏点/整环离群参数恢复成默认值（按当前几何配置记住）")
        self.btn_hot_defaults.clicked.connect(self._reset_hot_params)
        adv.addRow(self.btn_hot_defaults)
        self.adv_panel.setVisible(False)
        self.btn_adv.toggled.connect(self.adv_panel.setVisible)
        box.addWidget(self.adv_panel)
        # 参数按几何配置记忆：动一下就写盘（值很小，不必防抖）
        self._loading_hot = False
        for widget in (self.adv_window, self.adv_ratio, self.adv_max_area,
                       self.adv_min_peak, self.adv_grow, self.n_sigma):
            widget.valueChanged.connect(lambda *_: self._save_hot_params())
        # 多余高度留在页面底部：不加这条，滚动区会把每组都拉高，
        # 组里控件之间出现大片空白（2026-11-14 截图抓到的）
        box.addStretch(1)

        scroll.setWidget(body)
        lay.addWidget(scroll, 1)

        # ── 固定页底：预览 + 生成范围/按钮（不随滚动走）───────────
        foot = QWidget()
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(3)
        prev_row = QHBoxLayout()
        self.chk_preview = QCheckBox("实时预览")
        self.chk_preview.setChecked(True)
        self.chk_preview.setToolTip(
            "改动结束后自动重算下方 1D 预览（大图可关掉、手动点 [预览效果]）")
        self.chk_preview.toggled.connect(
            lambda on: self._schedule_preview() if on
            else self._preview_timer.stop())
        prev_row.addWidget(self.chk_preview, 1)
        self.btn_preview = QPushButton("预览效果")
        self.btn_preview.setToolTip(
            "立即重算掩膜前/后的 1D 对比；实时预览开着时会自动更新")
        self.btn_preview.clicked.connect(self._preview_effect)
        prev_row.addWidget(self.btn_preview)
        fl.addLayout(prev_row)
        fl.addWidget(QLabel("生成范围"))
        self.scope_combo = QComboBox()
        # 2026-11-14 用户：默认 = 文件栏勾选的原始图（勾选=批量的统一
        # 选择模型）；一个都没勾才回到「当前图像」
        self.scope_combo.addItem("勾选的原始图", "checked")
        self.scope_combo.addItem("当前图像", "current")
        self.scope_combo.addItem("所有原始图", "all")
        self.scope_combo.addItem("选择文件…", "choose")
        self.scope_combo.setCurrentIndex(
            self.scope_combo.findData("checked"))
        self.scope_combo.setToolTip(
            "生成掩膜 2D 的范围：勾选的原始图（文件栏打对号的，默认）/ "
            "当前图像 / 所有原始图 / 自己挑一个清单；"
            "换当前图像可以在文件栏里双击")
        self._scope_paths = []
        self._scope_prev_index = self.scope_combo.currentIndex()
        self.scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        fl.addWidget(self.scope_combo)
        self.btn_apply = QPushButton("生成掩膜 2D")
        set_role(self.btn_apply, "primary")
        self.btn_apply.setToolTip(
            "为选定范围生成「掩膜后的 2D」产物（原始像素 + 掩膜）")
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self._generate_current)
        fl.addWidget(self.btn_apply)
        lay.addWidget(foot)
        return page

    def _install_param_page(self):
        """把掩膜页挂进主窗口的参数栈（首次创建掩膜工作台时）。

        校准页住在栈的第 0 页；掩膜页同样是一页，只是**懒创建**——
        掩膜工作台第一次打开时才建，不拖慢启动。
        """
        stack = getattr(self.main, "param_stack", None)
        pages = getattr(self.main, "PARAM_PAGES", None)
        if stack is None or pages is None:
            return
        idx = pages.get("掩膜")
        if (idx is None or idx >= stack.count()
                or stack.widget(idx) is not self.param_page):
            stack.addWidget(self.param_page)
            pages["掩膜"] = stack.count() - 1
        self.main.mask_param_page = self.param_page

    # ── 工具/状态 ───────────────────────────────────────────────────
    def _set_tool(self, tool):
        self._tool = tool
        # 选画笔 = 要画画：放大镜自动熄灭（主面板里放大镜也是临时模式）
        if self.btn_zoom.isChecked():
            self.btn_zoom.setChecked(False)
        self._update_status()

    def _on_zoom_toggled(self, on):
        """放大镜与主面板同语义：点亮 = 缩放/框选，熄灭 = 正常操作。"""
        if on and self._drawing:
            self._cancel_current()
        for btn in self.tool_buttons.values():
            btn.setEnabled(not on)
        self.brush.setEnabled(not on)
        self.canvas.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self._say("掩膜放大镜：开（滚轮缩放、左键框选放大）"
             if on else "掩膜放大镜：关（左键画掩膜）")
        self._update_status()

    def _say(self, text):
        """工作台消息：显示在底部消息行，同时写主日志留档。

        日志坞在掩膜模式里是收起的，工作台必须自己看得见结果
        （自动检测抓了多少、掩膜文件存到哪、生成失败为什么）。
        """
        _log(self.main, text)
        self.lbl_hint.setText(text)

    def _update_status(self):
        self._status_timer.stop()
        if self.image is None or self.mask is None:
            text = "未载入图像：从上方「图像」下拉选一张原始图"
        else:
            st = mask_stats(self.mask)
            h, w = self.image.shape
            text = (f"{Path(self.image_path).name}  {h}×{w} px  |  "
                    f"掩膜 {st['masked_pixels']} px "
                    f"({st['fraction'] * 100:.2f}%)  |  "
                    f"{self.TOOL_NAMES.get(self._tool, self._tool)}")
            zoom = self._zoom_factor()
            if zoom > 1.05:
                text += f"  |  缩放 {zoom:.1f}×"
            if self.btn_zoom.isChecked():
                text += "  |  放大镜开：左键框选放大"
            if self.mask_path is not None:
                text += f"  |  {Path(self.mask_path).name}"
        self.lbl_status.setText(text)
        self._update_generate_state()

    def _raw_paths(self):
        try:
            return [s.path for s in gui_sources.all_sources(self.main)
                    if s.kind == gui_sources.RAW]
        except Exception:                              # noqa: BLE001
            return []

    def _checked_raw_paths(self):
        """文件栏里打了对号的原始图（按树上的先后顺序）。"""
        try:
            return [s.path for s in gui_sources.checked_sources(self.main)
                    if s.kind == gui_sources.RAW]
        except Exception:                              # noqa: BLE001
            return []

    def _prefer_checked_scope(self):
        """进工作台时把生成范围默认成「勾选的原始图」。

        2026-11-14 用户："默认选勾选的"——勾选是唯一的批量选择表达；
        一个都没勾才回到「当前图像」。只改下拉的选中项，不动用户之后
        手动选的其它范围（每次重新进入工作台按当下勾选重算一次）。
        """
        if not hasattr(self, "scope_combo"):
            return
        data = "checked" if self._checked_raw_paths() else "current"
        idx = self.scope_combo.findData(data)
        if idx >= 0:
            self.scope_combo.setCurrentIndex(idx)

    def _target_paths(self):
        """当前生成范围要写哪些原始图。"""
        data = self.scope_combo.currentData()
        if data == "checked":
            return self._checked_raw_paths()
        if data == "all":
            return self._raw_paths()
        if data == "selected":
            return list(self._scope_paths)
        return [str(self.image_path)] if self.image_path is not None else []

    def _on_scope_changed(self, _index):
        """选「选择文件…」→ 弹清单；取消就退回上一项。"""
        if self.scope_combo.currentData() != "choose":
            self._scope_prev_index = self.scope_combo.currentIndex()
            self._update_generate_state()
            return
        chosen = self._choose_scope_paths()
        if not chosen:
            self.scope_combo.blockSignals(True)
            self.scope_combo.setCurrentIndex(self._scope_prev_index)
            self.scope_combo.blockSignals(False)
            self._update_generate_state()
            return
        self._scope_paths = chosen
        text = f"选择的 {len(chosen)} 个文件"
        idx = self.scope_combo.findData("selected")
        if idx < 0:
            self.scope_combo.insertItem(
                self.scope_combo.count() - 1, text, "selected")
            idx = self.scope_combo.findData("selected")
        else:
            self.scope_combo.setItemText(idx, text)
        self.scope_combo.blockSignals(True)
        self.scope_combo.setCurrentIndex(idx)
        self.scope_combo.blockSignals(False)
        self._scope_prev_index = idx
        self._update_generate_state()

    def _choose_scope_paths(self):
        """工作台内勾选要应用掩膜的文件（不再依赖文件栏）。"""
        sources = [s for s in gui_sources.all_sources(self.main)
                   if s.kind == gui_sources.RAW]
        if not sources:
            self._say("掩膜：文件栏里没有原始数据可选")
            return []
        prev = {str(Path(p).expanduser().resolve())
                for p in self._scope_paths}
        dialog = QDialog(self)
        dialog_style.prepare_dialog(dialog, title="选择要应用掩膜的文件",
                                    modal=True)
        lay = QVBoxLayout(dialog)
        lay.addWidget(QLabel("勾选要生成「掩膜后的 2D」的原始文件："))
        listw = QListWidget(dialog)
        for src in sources:
            item = QListWidgetItem(src.display or Path(src.path).name)
            item.setData(Qt.UserRole, src.path)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(
                Qt.Checked
                if str(Path(src.path).expanduser().resolve()) in prev
                else Qt.Unchecked)
            listw.addItem(item)
        lay.addWidget(listw, 1)
        btn_all = QPushButton("全选")
        btn_none = QPushButton("全不选")
        btn_all.clicked.connect(
            lambda: [listw.item(i).setCheckState(Qt.Checked)
                     for i in range(listw.count())])
        btn_none.clicked.connect(
            lambda: [listw.item(i).setCheckState(Qt.Unchecked)
                     for i in range(listw.count())])
        dialog_style.footer(dialog, lay, accept_text="确定",
                            cancel_text="取消",
                            extra_buttons=(btn_all, btn_none))
        if dialog.exec() != QDialog.Accepted:
            return []
        return [listw.item(i).data(Qt.UserRole)
                for i in range(listw.count())
                if listw.item(i).checkState() == Qt.Checked]

    def _update_generate_state(self):
        """空 mask / 没有目标 / 刚生成过同样的 mask → 按钮置灰。"""
        if not hasattr(self, "btn_apply"):
            return
        targets = self._target_paths()
        has_mask = self.mask is not None and bool(self.mask.any())
        mh = masked2d.mask_hash(self.mask) if self.mask is not None else ""
        done = (has_mask and bool(targets) and all(
            (str(Path(p).expanduser().resolve()), mh) in self._generated
            for p in targets))
        if done:
            self.btn_apply.setEnabled(False)
            self.btn_apply.setText("已生成（无改动）")
        else:
            self.btn_apply.setEnabled(has_mask and bool(targets))
            self.btn_apply.setText("生成掩膜 2D")

    def _set_last_added(self, added):
        """记下自动检测新增的像素，[查看改动] 才有地方可去。"""
        self._clear_locate_patch()
        self._last_added = (None if added is None or not added.any()
                            else np.asarray(added, dtype=bool).copy())
        self._locate_labels = None
        self._locate_order = []
        self._locate_idx = 0
        self.btn_locate.setEnabled(self._last_added is not None)

    def _locate_changes(self):
        """缩放到上一次自动检测新增的像素；重复点按依次看各处。"""
        if self._last_added is None:
            self._say("掩膜：没有可定位的自动检测改动")
            return
        if not self._locate_order:
            labels, n = ndimage.label(self._last_added,
                                      structure=np.ones((3, 3)))
            if n == 0:
                return
            sizes = ndimage.sum(self._last_added, labels,
                                np.arange(1, n + 1))
            self._locate_labels = labels
            self._locate_order = [int(i)
                                  for i in np.argsort(sizes)[::-1] + 1]
            self._locate_idx = 0
        n = len(self._locate_order)
        k = self._locate_idx % n
        self._locate_idx = (k + 1) % n
        ys, xs = np.where(self._locate_labels == self._locate_order[k])
        if ys.size == 0:
            return
        r0, r1 = int(ys.min()), int(ys.max())
        c0, c1 = int(xs.min()), int(xs.max())
        cy = (r0 + r1) / 2.0
        cx = (c0 + c1) / 2.0
        # 固定 96×96 的上下文（不再按改动大小加 pad：1×1 热像素会被
        # 放大到极限、周围全看不见）。改动本身用红框标住。
        self._zoom_to_box(cy - 48, cy + 48, cx - 48, cx + 48)
        self._clear_locate_patch()
        self._locate_patch = Rectangle(
            (c0 - 0.5, r0 - 0.5), max(c1 - c0 + 1, 1),
            max(r1 - r0 + 1, 1), fill=False, edgecolor="#ff1744",
            lw=1.6, zorder=8)
        self.ax_img.add_patch(self._locate_patch)
        self.canvas.draw_idle()
        self._say(f"掩膜改动：第 {k + 1}/{n} 处"
                       f"（中心 行 {int(cy)}, 列 {int(cx)}；{int(ys.size)} px）")

    def _clear_locate_patch(self):
        """去掉 [查看改动] 留下的红框（换图/新检测/清空时）。"""
        if self._locate_patch is not None:
            try:
                self._locate_patch.remove()
            except Exception:                          # noqa: BLE001
                pass
            self._locate_patch = None

    def _zoom_factor(self):
        """当前视图相对完整视野的放大倍数（1.0 = 没放大）。"""
        if self.image is None:
            return 1.0
        x0, x1 = self.ax_img.get_xlim()
        span = abs(float(x1) - float(x0))
        if span <= 0:
            return 1.0
        return float(self.image.shape[1]) / span

    def _update_status_later(self):
        """拖动画笔/平移时用：最多 ~5 次/秒刷状态行（mask_stats 不必每个
        鼠标事件都数一遍）。"""
        self._status_timer.start()

    def _ensure_source(self):
        """保证来源数组和 mask 同形；老状态/外部直接写 mask 时兜底成"手动"。"""
        if self.mask is None:
            return None
        if self._source is None or self._source.shape != self.mask.shape:
            self._source = np.where(self.mask, SRC_MANUAL, 0).astype(np.uint8)
        return self._source

    def _push_undo(self):
        if self.mask is not None:
            src = self._ensure_source()
            self._undo.append((self.mask.copy(), src.copy()))
            if len(self._undo) > 12:
                self._undo.pop(0)

    def _undo_last(self):
        if not self._undo:
            self._say("掩膜：没有可撤销的操作")
            return
        self.mask, self._source = self._undo.pop()
        self._update_overlay()
        self._update_status()
        self._schedule_preview()

    # ── 图像与 mask 显示 ────────────────────────────────────────────
    def _raw_sources(self):
        return [s for s in gui_sources.all_sources(self.main)
                if s.kind == gui_sources.RAW]

    def _refresh_image_combo(self):
        """把文件栏里的全部原始数据搬进下拉框；换图不重开窗口。"""
        raw = self._raw_sources()
        paths = tuple(s.path for s in raw)
        sig = (paths, str(self.image_path))
        extra = (self.image_path is not None
                 and str(self.image_path) not in paths)
        if sig == self._image_combo_sig:
            self._select_combo_for_image()
            return
        self._image_combo_sig = sig
        blocked = self.image_combo.blockSignals(True)
        self.image_combo.clear()
        for s in raw:
            self.image_combo.addItem(s.display or Path(s.path).name, s.path)
        if extra:
            # 手工 load_image 的图不在文件栏：留一个只读条目，
            # 状态行和下拉框才不至对不上
            self.image_combo.insertItem(
                0, f"{Path(self.image_path).name}（不在文件栏）",
                str(self.image_path))
        self.image_combo.blockSignals(blocked)
        self._select_combo_for_image()

    def _select_combo_for_image(self):
        idx = (-1 if self.image_path is None
               else self.image_combo.findData(str(self.image_path)))
        self.image_combo.setCurrentIndex(idx)

    def _on_image_combo(self, index):
        if index < 0:
            return
        path = self.image_combo.itemData(index)
        if not path or (self.image_path is not None
                        and Path(path) == Path(self.image_path)):
            return
        self.load_image(Path(path))

    def prefer_checked_image(self):
        """进入掩膜：文件栏勾选的第一张原始图优先（2026-11-12 用户口径）。

        第一次进入时 showEvent 已按勾选载入；这个入口负责"工作台已经
        有当前图、但用户后来勾了另一张再进来"的情况。没有勾选就保持
        现状，不覆盖双击/下拉选的当前图。
        """
        src = gui_sources.first_checked_source(
            self.main, (gui_sources.RAW,))
        if src is None:
            return False
        path = Path(src.path)
        if self.image_path is not None and Path(self.image_path) == path:
            return False
        self.load_image(path)
        if self.image_path is not None and Path(self.image_path) == path:
            _log(self.main, f"掩膜：用文件栏勾选的第 1 张原始图 {src.display}")
            return True
        return False

    def _stash_mask(self):
        """把当前图的 mask 记进内存缓存（换图前调用，最近 4 张）。"""
        if self.image_path is None or self.mask is None:
            return
        key = str(Path(self.image_path).expanduser().resolve())
        self._mask_cache[key] = (
            self.mask.copy(),
            None if self._source is None else self._source.copy(),
            self.mask_path)
        self._mask_cache.move_to_end(key)
        while len(self._mask_cache) > 4:
            self._mask_cache.popitem(last=False)

    def _mask_for_image(self, path, shape):
        """按图取掩膜：本会话缓存 → 已保存掩膜文件 → 该图的掩膜 2D。"""
        key = str(Path(path).expanduser().resolve())
        cached = self._mask_cache.get(key)
        if cached is not None and cached[0].shape == tuple(shape):
            self._mask_cache.move_to_end(key)
            mask, source, mask_path = cached
            return (mask.copy(),
                    None if source is None else source.copy(),
                    mask_path)
        hit = self._recipe_for_image(path, shape)
        if hit is not None:
            return hit
        return self._manifest_for_image(path, shape)

    def _recipe_for_image(self, path, shape):
        folder = Path(OUTPUTS_DIR) / "masks"
        if not folder.is_dir():
            return None
        hits = []
        for p in folder.glob(f"*{RECIPE_SUFFIX}"):
            try:
                mask, source, meta = load_recipe(p)
            except Exception:                          # noqa: BLE001
                continue
            if mask.shape != tuple(shape):
                continue
            if str(meta.get("source_image") or "") != Path(path).name:
                continue
            hits.append((p.stat().st_mtime, mask, source, p))
        if not hits:
            return None
        hits.sort(key=lambda item: item[0], reverse=True)
        _mtime, mask, source, p = hits[0]
        return mask, source, p

    def _manifest_for_image(self, path, shape):
        target = str(Path(path).expanduser().resolve())
        hits = []
        for meta in masked2d.list_products():
            if str(Path(meta.get("raw_path") or "").resolve()) != target:
                continue
            if list(map(int, meta.get("shape") or [])) != list(map(int, shape)):
                continue
            hits.append(meta)
        if not hits:
            return None
        meta = max(hits, key=lambda m: float(m.get("created") or 0.0))
        _raw, mask, _meta = masked2d.load_manifest(meta["path"])
        source = np.where(mask, SRC_MANUAL, 0).astype(np.uint8)
        mask_path = (Path(meta["mask_path"])
                     if meta.get("mask_path") else None)
        return mask, source, mask_path

    # ── 旧项目方案迁移来的掩膜工程（只作兜底）────────────────────
    def apply_legacy_mask_recipe(self, preset):
        """记住从旧项目方案导入的掩膜工程；当前图兼容时载入。

        掩膜工程本身是自己的工作台文件；导进来的旧值只作兜底，
        该图自己的掩膜/本会话缓存优先。
        """
        self._load_hot_params()
        preset = preset or {}
        raw = str(preset.get("mask_recipe") or "").strip()
        geom = str(preset.get("geometry") or "")
        current = str(getattr(self.main, "config_name", "") or "")
        self._fallback_mask_geometry = geom
        self._fallback_mask_recipe = None
        if not raw or not geom or current != geom:
            return
        from xrd_toolkit.presets import resolve_mask_ref
        path = resolve_mask_ref(raw)
        if not path.is_file():
            self._say(f"旧方案的掩膜工程不存在：{path}")
            return
        if not is_recipe(path):
            self._say(f"旧方案的掩膜工程不是 .mask.npz：{path}")
            return
        self._fallback_mask_recipe = path
        if self.image is not None and self._apply_recipe_file(path):
            self._say(f"已载入旧方案的掩膜工程：{path.name}")

    def _fallback_recipe_for_image(self, shape):
        """该图没有自己的掩膜工程时，用旧方案导进来的掩膜工程兜底。"""
        path = self._fallback_mask_recipe
        if path is None or not path.is_file():
            return None
        if (self._fallback_mask_geometry
                and str(getattr(self.main, "config_name", "") or "")
                != self._fallback_mask_geometry):
            return None
        try:
            mask, source, _meta = load_recipe(path)
        except Exception:                              # noqa: BLE001
            return None
        if mask.shape != tuple(shape):
            return None
        return mask, source, path

    def _set_mask(self, mask, source, path):
        """把一份掩膜装进编辑器（导入掩膜文件/预设兜底共用）。

        形状由调用方先验；这里只负责状态与界面同步。
        """
        self.mask = np.array(mask, dtype=bool, copy=True)
        if source is None:
            self._source = np.where(self.mask, SRC_MANUAL, 0).astype(np.uint8)
        else:
            self._source = np.asarray(source, dtype=np.uint8).copy()
            self._source[~self.mask] = 0
            self._source[self._source > SRC_MAX] = SRC_MANUAL
        self.mask_path = Path(path) if path is not None else None
        self._undo.clear()
        self._set_last_added(None)
        self._update_overlay()
        self._update_status()
        self._schedule_preview()

    def _apply_recipe_file(self, path):
        """读一份 .mask.npz 装进当前图；读失败/形状不符只记日志。"""
        if self.image is None:
            return False
        try:
            mask, source, _meta = load_recipe(path)
        except Exception as err:                       # noqa: BLE001
            self._say(f"掩膜文件读取失败：{Path(path).name}（{err}）")
            return False
        if mask.shape != self.image.shape:
            self._say(f"掩膜文件 {Path(path).name} 形状 {mask.shape} 与当前图 "
                      f"{self.image.shape} 不一致，未载入")
            return False
        self._set_mask(mask, source, path)
        return True

    def load_image(self, path):
        try:
            img = load_diffraction_image(str(path))
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "读取失败", user_error_text(err))
            return
        if img.ndim != 2:
            QMessageBox.critical(self, "读取失败", "不是 2D 图像")
            return
        self._stash_mask()                  # 换图前：把当前图的 mask 记下来
        if np.ma.isMaskedArray(img):
            # 从掩膜 2D 产物打开：解析到原始图，并把它的掩膜载入编辑器
            raw_path, mask0, _meta = masked2d.load_manifest(path)
            self.image = np.asarray(np.ma.getdata(img))
            self.image_path = Path(raw_path)
            self.mask = np.array(mask0, dtype=bool, copy=True)
            self.mask_path = None
            # 整张 mask 被换掉：来源无从得知，统一按“手动”（红）显示
            self._source = np.where(self.mask, SRC_MANUAL, 0).astype(np.uint8)
        else:
            self.image = img
            self.image_path = Path(path)
            loaded = self._mask_for_image(Path(path), img.shape)
            if loaded is not None:
                self.mask, self._source, self.mask_path = loaded
            else:
                fallback_hit = self._fallback_recipe_for_image(img.shape)
                if fallback_hit is not None:
                    self.mask, self._source, self.mask_path = fallback_hit
                else:
                    self.mask = np.zeros(img.shape, dtype=bool)
                    self._source = np.zeros(img.shape, dtype=np.uint8)
                    self.mask_path = None
        self._ensure_source()
        self._undo.clear()
        self._set_last_added(None)
        self._refresh_image_combo()
        self._draw_image()
        self._preview_cache = None
        self._refresh_preview()      # 一开始就显示无 mask 的 1D
        self._update_status()
        # 文件栏蓝点 = 这张图开着（掩膜画布就是当前图；2026-11-12）
        set_workbench_open(self.main, str(path))
        self._say(f"掩膜编辑器：载入 {self.image_path.name}"
                       f"（{img.shape[0]}×{img.shape[1]} px）")
        if (self._fallback_mask_recipe is not None
                and self.mask_path == self._fallback_mask_recipe):
            self._say(f"掩膜：用旧方案导入的掩膜工程兜底（{self.mask_path.name}）")

    def _display_ds(self):
        """显示降采样倍数：屏幕上 1 px 不必对应多于 ~1 个图像块。"""
        if self.image is None:
            return 1
        try:
            ax_px = float(self.ax_img.get_window_extent().width)
        except Exception:                              # noqa: BLE001
            ax_px = 0.0
        if not np.isfinite(ax_px) or ax_px < 50.0:
            ax_px = max(1.0, float(self.fig.get_size_inches()[0]
                                   * self.fig.dpi))
        x0, x1 = self.ax_img.get_xlim()
        vis = abs(float(x1) - float(x0))
        ds = int(np.ceil(vis / (ax_px * 1.25)))
        return int(min(max(ds, 1), MAX_DS))

    def _display_box(self, ds):
        """当前视图对应的显示窗口 (r0, r1, c0, c1)：按 ds 对齐、外扩 10%。

        只画看得见的那块——matplotlib 的绘制成本按**数据像素数**算，
        整张 2048² 每帧要 600 ms，裁到视野后几十毫秒。
        """
        h, w = self.image.shape
        x0, x1 = self.ax_img.get_xlim()
        y0, y1 = self.ax_img.get_ylim()

        def snap(lo, hi, n):
            pad = max(0.0, (hi - lo) * 0.1)
            a = int(np.floor((lo - pad + 0.5) / ds) * ds)
            b = int(np.ceil((hi + pad + 0.5) / ds) * ds)
            a = max(0, min(a, n - 1))
            b = max(a + 1, min(b, n))
            return a, b

        c0, c1 = snap(x0, x1, w)
        r0, r1 = snap(y0, y1, h)
        return r0, r1, c0, c1

    def _rebuild_base(self):
        """按当前视图重建底图；降采样倍数和显示窗口都没变就不动 artist。"""
        if self.image is None:
            return
        ds = self._display_ds()
        box = self._display_box(ds)
        if (self._base_artist is not None and ds == self._disp_ds
                and box == self._disp_box):
            return
        r0, r1, c0, c1 = box
        disp = downsample_max(self.image[r0:r1, c0:c1], ds)
        hh, ww = disp.shape
        # 显示块 != 图像像素：extent 要乘回 ds，块心才落在原像素中心
        extent = (-0.5 + c0, -0.5 + c0 + ww * ds,
                  -0.5 + r0, -0.5 + r0 + hh * ds)
        if self._base_artist is None:
            self._base_artist = self.ax_img.imshow(
                disp, cmap="magma", norm=self._norm, extent=extent,
                origin="lower", interpolation="nearest", aspect="equal",
                zorder=1)
        else:
            self._base_artist.set_data(disp)
            self._base_artist.set_extent(extent)
        self._disp_ds = ds
        self._disp_box = box
        self._overlay_ds = None          # 块大小变了，overlay 要跟着重建
        self._apply_figure_appearance()

    def _draw_image(self):
        self.ax_img.clear()
        self.ax_img.set_axis_off()
        img = self.image
        lo, hi = np.percentile(img, [1.0, 99.9])
        vmin = max(1.0, float(lo))
        vmax = max(float(hi), vmin * 10.0)
        self._norm = LogNorm(vmin=vmin, vmax=vmax)
        h, w = img.shape
        self.ax_img.set_xlim(-0.5, w - 0.5)
        self.ax_img.set_ylim(-0.5, h - 0.5)
        self.ax_img.set_aspect("equal")
        self._base_artist = None
        self._overlay_artist = None
        self._overlay_ds = None
        self._layers = {}
        self._disp_ds = 0
        self._disp_box = None
        self._bg = None
        self._rebuild_base()
        self._sync_overlay()
        self.ax_prev.clear()
        self.ax_prev.set_xlabel("2θ (°)", fontsize=8)
        self.ax_prev.set_ylabel("counts", fontsize=9, color=TEXT)
        self.ax_prev.tick_params(labelsize=8)
        self.ax_prev.grid(alpha=0.25, linestyle=":")
        self.ax_prev.text(
            0.5, 0.5, "1D preview appears after loading an image; "
                      "red curve = with mask",
            transform=self.ax_prev.transAxes, ha="center", va="center",
            color="0.45", fontsize=9)
        self.canvas.draw_idle()

    def _overlay_rgba(self, ds):
        """mask → 显示尺寸 RGBA（按来源上色，只做看得见的那块）。"""
        src = self._ensure_source()
        box = self._disp_box
        if box is None:                       # 还没画过图：整张
            r0, r1, c0, c1 = 0, self.image.shape[0], 0, self.image.shape[1]
        else:
            r0, r1, c0, c1 = box
        sub = src[r0:r1, c0:c1]
        bad = self.mask[r0:r1, c0:c1] & (sub == 0)
        if bad.any():                         # 外部直接写 mask 的兜底：按手动算
            sub = sub.copy()
            sub[bad] = SRC_MANUAL
        small = downsample_max(sub, ds)
        # np.take 比 LUT[small] 快一倍（2048²：10 ms vs 22 ms）
        rgba = np.take(_MASK_LUT, small, axis=0)
        hh, ww = rgba.shape[:2]
        return rgba, (-0.5 + c0, -0.5 + c0 + ww * ds,
                      -0.5 + r0, -0.5 + r0 + hh * ds)

    def _sync_overlay(self):
        """把当前掩膜压成 RGBA 挂到图上（不调度重绘）。"""
        if (self.image is None or self.mask is None
                or self._base_artist is None):
            return
        rgba, extent = self._overlay_rgba(self._disp_ds)
        if self._overlay_artist is None or self._overlay_ds != self._disp_ds:
            if self._overlay_artist is not None:
                try:
                    self._overlay_artist.remove()
                except Exception:                      # noqa: BLE001
                    pass
            self._overlay_artist = self.ax_img.imshow(
                rgba, extent=extent, origin="lower",
                interpolation="nearest", aspect="equal", zorder=5)
            self._overlay_ds = self._disp_ds
            self._layers["overlay"] = self._overlay_artist
            self._bg = None          # 新 artist 必须先进入一次完整绘制
        else:
            self._overlay_artist.set_data(rgba)
            self._overlay_artist.set_extent(extent)

    def _update_overlay(self):
        if self.mask is None or self.image is None:
            return
        self._sync_overlay()
        self._overlay_timer.start()

    def _on_draw(self, event):
        # 任何完整绘制之后，缓冲区里就带上了 overlay；背景要重新抓
        self._bg = None

    def _ensure_bg(self):
        """抓一帧**不含 overlay / 矩形预览**的背景。

        blit 必须基于它：restore_region 把旧 overlay 也还原了，只画新的
        会留下擦不掉的旧色块（橡皮擦过的区域尤其明显）。
        """
        if self._bg is not None or self._overlay_artist is None:
            return
        art = self._overlay_artist
        rect = self._rect_patch
        art.set_visible(False)
        if rect is not None:
            rect.set_visible(False)
        try:
            self.canvas.draw()
            self._bg = self.canvas.copy_from_bbox(self.ax_img.bbox)
        except Exception:                              # noqa: BLE001
            self._bg = None
        finally:
            art.set_visible(True)
            if rect is not None:
                rect.set_visible(True)

    def _flush_overlay(self):
        """16 ms 合并一次：只重画 overlay（+ 矩形预览），不整屏重画。"""
        if self.image is None or self._overlay_artist is None:
            return
        self._ensure_bg()
        if self._bg is None:
            self.canvas.draw_idle()
            return
        try:
            self.canvas.restore_region(self._bg)
            for artist in self._layers.values():
                if artist is not None and artist.axes is not None:
                    self.ax_img.draw_artist(artist)
            if (self._rect_patch is not None
                    and self._rect_patch.axes is not None):
                self.ax_img.draw_artist(self._rect_patch)
            self.canvas.blit(self.ax_img.bbox)
        except Exception:                              # noqa: BLE001
            # blit 失败（窗口最小化/后端不支持）：退回整帧重画，别让异常
            # 落进 Qt 槽里
            self._bg = None
            self.canvas.draw_idle()

    def _apply_figure_appearance(self):
        try:
            from xrd_toolkit.gui.figure_appearance import apply_figure_appearance
            apply_figure_appearance(self.fig,
                                    getattr(self, "_figure_appearance", {})
                                    or {})
        except Exception:                          # noqa: BLE001
            pass

    def _redraw_all(self):
        """视图变了（缩放/平移/窗口大小）：重建底图 + 完整重画。"""
        if self.image is None:
            return
        self._rebuild_base()
        self._sync_overlay()
        self.canvas.draw_idle()

    # ── 缩放/平移 ───────────────────────────────────────────────────
    @staticmethod
    def _centered(center, span, lo, hi):
        """把跨度为 span 的窗口放在 center 上，并夹在 [lo, hi] 里。"""
        if span >= (hi - lo):
            mid = (lo + hi) / 2.0
            return mid - span / 2.0, mid + span / 2.0
        center = min(max(center, lo + span / 2.0), hi - span / 2.0)
        return center - span / 2.0, center + span / 2.0

    def _zoom_about(self, cx, cy, factor):
        """以 (cx, cy) 为中心缩放 factor 倍；x/y 同一比例，像素保持正方。"""
        x0, x1 = self.ax_img.get_xlim()
        y0, y1 = self.ax_img.get_ylim()
        h, w = self.image.shape
        sx0, sy0 = float(x1 - x0), float(y1 - y0)
        sx = min(max(sx0 * factor, MIN_VIEW_SPAN), float(w))
        sy = min(max(sy0 * factor, MIN_VIEW_SPAN), float(h))
        f = min(sx / sx0, sy / sy0)
        sx, sy = sx0 * f, sy0 * f
        x0, x1 = self._centered(cx, sx, -0.5, w - 0.5)
        y0, y1 = self._centered(cy, sy, -0.5, h - 0.5)
        self.ax_img.set_xlim(x0, x1)
        self.ax_img.set_ylim(y0, y1)
        self._bg = None
        self._view_timer.start()
        self._update_status_later()        # 状态行带缩放倍数

    def _zoom_to_box(self, r0, r1, c0, c1):
        """框选放大：把 (r0, r1, c0, c1) 放进视野（像素坐标，含端点）。"""
        if self.image is None:
            return
        h, w = self.image.shape
        r0, r1 = sorted((int(r0), int(r1)))
        c0, c1 = sorted((int(c0), int(c1)))
        side = max(float(r1 - r0 + 1), float(c1 - c0 + 1), MIN_VIEW_SPAN)
        cx = (c0 + c1) / 2.0
        cy = (r0 + r1) / 2.0
        x0, x1 = self._centered(cx, side, -0.5, w - 0.5)
        y0, y1 = self._centered(cy, side, -0.5, h - 0.5)
        self.ax_img.set_xlim(x0, x1)
        self.ax_img.set_ylim(y0, y1)
        self._bg = None
        self._view_timer.start()
        self._update_status_later()

    def _reset_view(self):
        if self.image is None:
            return
        h, w = self.image.shape
        self.ax_img.set_xlim(-0.5, w - 0.5)
        self.ax_img.set_ylim(-0.5, h - 0.5)
        self._bg = None
        self._redraw_all()
        self._update_status()

    def _on_scroll(self, event):
        # 与主面板一致：放大镜点亮时滚轮才缩放（熄灭时左键是画笔，
        # 滚轮也不该把视野弄乱）
        if (not self.btn_zoom.isChecked() or self.image is None
                or event.inaxes is not self.ax_img
                or event.xdata is None or event.ydata is None):
            return
        button = event.button
        if button is None:                 # 有的后端只给 step 不给 button
            step = float(getattr(event, "step", 0) or 0)
            if not step:
                return
            button = "up" if step > 0 else "down"
        if button not in ("up", "down"):
            return
        # 每格 10%——与 plot_panels._wheel_zoom / 校准页同一口径：
        # 触摸板两指一滑是连续好多小事件，大百分比连乘几下就飞了
        self._zoom_about(float(event.xdata), float(event.ydata),
                         1.0 / 1.1 if button == "up" else 1.1)

    def _is_pan_gesture(self, event):
        """中键；或 ⌥/Shift + 左键（Mac 触控板没有中键）。"""
        if event.button == 2:
            return True
        if event.button != 1:
            return False
        if event.key in ("alt", "shift"):
            return True
        gui = getattr(event, "guiEvent", None)
        mods = getattr(gui, "modifiers", None)
        if callable(mods):
            try:
                return bool(mods() & (Qt.AltModifier | Qt.ShiftModifier))
            except Exception:                          # noqa: BLE001
                return False
        return False

    def _pan_move(self, event):
        x0p, y0p, xlim0, ylim0 = self._pan_start
        bw = max(1.0, float(self.ax_img.bbox.width))
        bh = max(1.0, float(self.ax_img.bbox.height))
        span_x = float(xlim0[1] - xlim0[0])
        span_y = float(ylim0[1] - ylim0[0])
        cx = (xlim0[0] + xlim0[1]) / 2.0 - (event.x - x0p) * span_x / bw
        cy = (ylim0[0] + ylim0[1]) / 2.0 - (event.y - y0p) * span_y / bh
        h, w = self.image.shape
        x0, x1 = self._centered(cx, span_x, -0.5, w - 0.5)
        y0, y1 = self._centered(cy, span_y, -0.5, h - 0.5)
        self.ax_img.set_xlim(x0, x1)
        self.ax_img.set_ylim(y0, y1)
        self._bg = None
        self._view_timer.start()
        self._update_status_later()

    def _on_resize(self, event):
        self._bg = None
        # 画布尺寸变了 → 按新的像素尺寸重算白边（窗口小时别裁标签，
        # 窗口大时别留一圈白边）。视野由 _view_timer 单独保。
        compact_margins(self.fig, **_MASK_MARGINS)
        if self.image is not None:
            self._view_timer.start()

    def keyPressEvent(self, event):
        """Esc：先取消正在拖的笔画/矩形，再按才退出掩膜模式。

        用户 2026-10-28 报的"画着画着弹回主界面"：拖矩形时按 Esc 想取消，
        整个编辑器直接藏了。现在第一下只取消当前笔画；第二下才退出
        掩膜模式（回到分析工作台，掩膜状态保留）。焦点在画布上时
        mpl 会把 Esc 吃掉、这里收不到，所以画布另接一条
        （_on_canvas_key）。
        """
        if event.key() == Qt.Key_Escape:
            if not self._cancel_current():
                self._exit_to_analysis()
            event.accept()
            return
        super().keyPressEvent(event)

    def _exit_to_analysis(self):
        """退出掩膜模式（由主窗口的 [掩膜] 开关统一收尾）。"""
        btn = getattr(self.main, "mask_btn", None)
        if btn is not None:
            btn.setChecked(False)
        else:                           # 单测里没有主窗口按钮时兜底
            self.hide()

    def _on_canvas_key(self, event):
        # Home 走 QShortcut（见 __init__）：mpl 的 SPECIAL_KEYS 里没有它，
        # 焦点在画布上时 key_press_event 根本不会发
        if getattr(event, "key", None) != "escape":
            return
        if not self._cancel_current():
            self._exit_to_analysis()

    def _cancel_current(self):
        """取消正在进行的笔画/矩形/框选/平移；没有进行中的操作返回 False。"""
        if self._cancel_stroke():
            return True
        if self._cancel_zoom_box():
            return True
        if self._panning:
            self._panning = False
            self._pan_start = None
            self.canvas.setCursor(
                Qt.CrossCursor if self.btn_zoom.isChecked()
                else Qt.ArrowCursor)
            self._redraw_all()
            return True
        return False

    def _cancel_stroke(self):
        """丢掉正在拖的笔画/矩形（回到按下前的状态）；没在拖返回 False。"""
        if not self._drawing:
            return False
        if self._undo:                 # 按下时压的那一快照
            self.mask, self._source = self._undo.pop()
        if self._rect_patch is not None:
            try:
                self._rect_patch.remove()
            except Exception:                      # noqa: BLE001
                pass
            self._rect_patch = None
        self._drawing = False
        self._last = None
        self._rect_start = None
        self._lasso_points = None
        self._update_overlay()
        self._update_status()
        return True

    def _cancel_zoom_box(self):
        """丢掉正在拖的框选放大框；没在框选返回 False。"""
        if not self._zooming:
            return False
        if self._rect_patch is not None:
            try:
                self._rect_patch.remove()
            except Exception:                      # noqa: BLE001
                pass
            self._rect_patch = None
        self._zooming = False
        self._zoom_start = None
        self._update_overlay()
        return True

    # ── 鼠标绘制 ────────────────────────────────────────────────────
    def _pixel(self, event):
        if event.xdata is None or event.ydata is None:
            return None
        col = int(round(float(event.xdata)))
        row = int(round(float(event.ydata)))
        h, w = self.image.shape
        if 0 <= row < h and 0 <= col < w:
            return row, col
        return None

    def _stamp(self, row, col, value):
        hw = max(0, int(self.brush.value()) // 2)
        h, w = self.mask.shape
        r0, r1 = max(0, row - hw), min(h, row + hw + 1)
        c0, c1 = max(0, col - hw), min(w, col + hw + 1)
        if r0 < r1 and c0 < c1:
            self.mask[r0:r1, c0:c1] = value
            self._ensure_source()[r0:r1, c0:c1] = (SRC_MANUAL if value else 0)

    def _paint_segment(self, a, b, value):
        dr, dc = b[0] - a[0], b[1] - a[1]
        n = max(abs(dr), abs(dc), 1)
        for t in np.linspace(0.0, 1.0, n + 1):
            self._stamp(int(round(a[0] + dr * t)),
                        int(round(a[1] + dc * t)), value)

    def _fill_rect(self, a, b, value):
        r0, r1 = sorted((a[0], b[0]))
        c0, c1 = sorted((a[1], b[1]))
        h, w = self.mask.shape
        r0, r1 = max(0, r0), min(h, r1 + 1)
        c0, c1 = max(0, c0), min(w, c1 + 1)
        self.mask[r0:r1, c0:c1] = value
        self._ensure_source()[r0:r1, c0:c1] = (SRC_MANUAL if value else 0)

    def _fill_ellipse(self, a, b, value):
        """把外接矩形内的椭圆区域填上（椭圆 = 束心/光斑最常用的形状）。"""
        r0, r1 = sorted((a[0], b[0]))
        c0, c1 = sorted((a[1], b[1]))
        h, w = self.mask.shape
        r0, r1 = max(0, r0), min(h - 1, r1)
        c0, c1 = max(0, c0), min(w - 1, c1)
        if r1 < r0 or c1 < c0:
            return
        cy, cx = (r0 + r1) / 2.0, (c0 + c1) / 2.0
        ry, rx = max((r1 - r0) / 2.0, 0.5), max((c1 - c0) / 2.0, 0.5)
        rr = np.arange(r0, r1 + 1, dtype=float)[:, None]
        cc = np.arange(c0, c1 + 1, dtype=float)[None, :]
        inside = ((rr - cy) / ry) ** 2 + ((cc - cx) / rx) ** 2 <= 1.0
        self.mask[r0:r1 + 1, c0:c1 + 1] |= inside
        src = self._ensure_source()[r0:r1 + 1, c0:c1 + 1]
        src[inside] = SRC_MANUAL
        if not value:
            self.mask[r0:r1 + 1, c0:c1 + 1] &= ~inside

    def _fill_polygon(self, points, value=True):
        """套索/多边形：按顶点围成的区域填上。"""
        if points is None or len(points) < 3:
            return
        from matplotlib.path import Path as MplPath
        rc = np.asarray(points, dtype=float)
        h, w = self.mask.shape
        r0 = max(0, int(np.floor(rc[:, 0].min())))
        r1 = min(h - 1, int(np.ceil(rc[:, 0].max())))
        c0 = max(0, int(np.floor(rc[:, 1].min())))
        c1 = min(w - 1, int(np.ceil(rc[:, 1].max())))
        if r1 < r0 or c1 < c0:
            return
        rr, cc = np.mgrid[r0:r1 + 1, c0:c1 + 1]
        inside = MplPath(np.column_stack([rc[:, 1], rc[:, 0]])).contains_points(
            np.column_stack([cc.ravel(), rr.ravel()])).reshape(rr.shape)
        self.mask[r0:r1 + 1, c0:c1 + 1] |= inside
        src = self._ensure_source()[r0:r1 + 1, c0:c1 + 1]
        src[inside] = SRC_MANUAL
        if not value:
            self.mask[r0:r1 + 1, c0:c1 + 1] &= ~inside

    def _on_press(self, event):
        if (self.image is None or self.mask is None
                or event.inaxes is not self.ax_img):
            return
        if self._is_pan_gesture(event):
            self._panning = True
            self._pan_start = (event.x, event.y,
                               self.ax_img.get_xlim(),
                               self.ax_img.get_ylim())
            self.canvas.setCursor(Qt.ClosedHandCursor)
            return
        if event.button == 1 and self.btn_zoom.isChecked():
            # 放大镜点亮：左键 = 框选放大（此时画笔按钮是灰的）
            rc = self._pixel(event)
            if rc is None:
                return
            self._zooming = True
            self._zoom_start = rc
            self._rect_patch = Rectangle(
                (rc[1] - 0.5, rc[0] - 0.5), 1, 1, fill=False,
                edgecolor="white", lw=1.0, linestyle="--", zorder=6)
            self.ax_img.add_patch(self._rect_patch)
            self._overlay_timer.start()
            return
        if event.button != 1:
            return
        rc = self._pixel(event)
        if rc is None:
            return
        self._push_undo()
        self._drawing = True
        self._last = rc
        if self._tool in (self.TOOL_BRUSH, self.TOOL_ERASER):
            self._paint_segment(rc, rc, self._tool == self.TOOL_BRUSH)
            self._update_overlay()
            self._update_status()
        else:
            self._rect_start = rc
            if self._tool == self.TOOL_LASSO:
                self._lasso_points = [rc]
            else:
                r0, r1 = sorted((rc[0], rc[0]))
                c0, c1 = sorted((rc[1], rc[1]))
                self._rect_patch = Rectangle(
                    (c0 - 0.5, r0 - 0.5), max(c1 - c0 + 1, 1),
                    max(r1 - r0 + 1, 1), fill=False, edgecolor="yellow",
                    lw=1.2, zorder=6)
                self.ax_img.add_patch(self._rect_patch)
                self._overlay_timer.start()

    def _on_motion(self, event):
        if self._panning and self._pan_start is not None:
            self._pan_move(event)
            return
        if self._zooming and self._rect_patch is not None:
            rc = self._pixel(event)
            if rc is None:
                return
            r0, r1 = sorted((self._zoom_start[0], rc[0]))
            c0, c1 = sorted((self._zoom_start[1], rc[1]))
            self._rect_patch.set_xy((c0 - 0.5, r0 - 0.5))
            self._rect_patch.set_width(max(c1 - c0 + 1, 1))
            self._rect_patch.set_height(max(r1 - r0 + 1, 1))
            self._overlay_timer.start()
            return
        if not self._drawing or self.image is None:
            return
        rc = self._pixel(event)
        if rc is None:
            return
        if self._tool in (self.TOOL_BRUSH, self.TOOL_ERASER):
            self._paint_segment(self._last, rc,
                                self._tool == self.TOOL_BRUSH)
            self._last = rc
            self._update_overlay()
            self._update_status_later()
        elif self._tool == self.TOOL_LASSO and self._lasso_points is not None:
            self._lasso_points.append(rc)
            self._update_status_later()
        elif self._rect_patch is not None and self._rect_start is not None:
            r0, r1 = sorted((self._rect_start[0], rc[0]))
            c0, c1 = sorted((self._rect_start[1], rc[1]))
            self._rect_patch.set_xy((c0 - 0.5, r0 - 0.5))
            self._rect_patch.set_width(max(c1 - c0 + 1, 1))
            self._rect_patch.set_height(max(r1 - r0 + 1, 1))
            self._overlay_timer.start()

    def _on_release(self, event):
        if self._panning:
            self._panning = False
            self._pan_start = None
            self.canvas.setCursor(
                Qt.CrossCursor if self.btn_zoom.isChecked()
                else Qt.ArrowCursor)
            self._redraw_all()
            return
        if self._zooming:
            start = self._zoom_start
            rc = self._pixel(event) or start
            self._zooming = False
            self._zoom_start = None
            if self._rect_patch is not None:
                try:
                    self._rect_patch.remove()
                except Exception:                  # noqa: BLE001
                    pass
                self._rect_patch = None
            # 太小的框当误触，不当放大
            if (start is not None and rc is not None
                    and max(abs(rc[0] - start[0]),
                            abs(rc[1] - start[1])) + 1 >= 4):
                self._zoom_to_box(start[0], rc[0], start[1], rc[1])
            self._update_overlay()
            self._update_status()
            return
        if not self._drawing:
            return
        if (self._tool in (self.TOOL_RECT, self.TOOL_ELLIPSE)
                and self._rect_start is not None):
            rc = self._pixel(event) or self._rect_start
            if self._tool == self.TOOL_RECT:
                self._fill_rect(self._rect_start, rc, True)
            else:
                self._fill_ellipse(self._rect_start, rc, True)
            if self._rect_patch is not None:
                try:
                    self._rect_patch.remove()
                except Exception:                      # noqa: BLE001
                    pass
                self._rect_patch = None
            self._update_overlay()
        elif self._tool == self.TOOL_LASSO and self._lasso_points is not None:
            rc = self._pixel(event)
            if rc is not None:
                self._lasso_points.append(rc)
            self._fill_polygon(self._lasso_points, True)
            self._lasso_points = None
            self._update_overlay()
        self._drawing = False
        self._last = None
        self._rect_start = None
        self._update_status()          # 收笔/松手：状态行立刻对齐（不等节流）
        self._schedule_preview()       # 改完了：防抖后自动更新 1D

    # ── 自动检测 ────────────────────────────────────────────────────
    def _auto_busy(self, busy: bool) -> None:
        for btn in (self.btn_hot, self.btn_radial,
                    getattr(self, "btn_sat", None),
                    getattr(self, "btn_beamstop", None)):
            if btn is not None:
                btn.setEnabled(not busy)

    def _start_auto(self, label, fn, args, on_ok) -> None:
        """自动检测放后台（2048² 上实测 0.7–2.3 s，不能卡界面）。"""
        if self._auto_task is not None or self.image is None:
            return
        self._auto_busy(True)
        self.lbl_status.setText(f"{label}检测中…")

        def done(result):
            self._auto_task = None
            self._auto_busy(False)
            self._update_status()
            on_ok(result)

        def error(msg):
            self._auto_task = None
            self._auto_busy(False)
            self._update_status()
            QMessageBox.critical(self, f"{label}失败", msg)
            self._say(f"掩膜{label}失败：{msg}")

        self._auto_task = BackgroundTask(
            fn, *args, on_done=done, on_error=error)
        self._auto_task.start()

    def _auto_hot(self):
        if self.image is None:
            return
        image = self.image.copy()      # 后台只读快照，避免边跑边改

        def apply(result):
            _clean, hot, info = result
            if hot.shape != self.mask.shape:
                self._say("掩膜孤立坏点：图像已换，结果丢弃")
                return
            suspicious, why = mask_suspicion(info, hot.shape)
            if suspicious:
                ans = QMessageBox.question(
                    self, "孤立坏点：结果异常",
                    f"{why}\n\n"
                    "建议先取消并改用样品帧的掩膜工程：在样品帧上"
                    "[保存掩膜工程…]，再在此帧上 [打开掩膜…]，以共享探测器"
                    "固定坏点坐标；或使用手动画笔仅遮罩坏点。\n\n"
                    "是否仍应用本次结果？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    self._say("掩膜孤立坏点：已取消（标出的像素太多，"
                              "疑似真实衍射斑点）")
                    return
            self._push_undo()
            new = hot & ~self.mask          # 只给新标出的上色，别覆盖手动
            self.mask = combine_masks(self.mask, hot)
            self._ensure_source()[new] = SRC_HOT
            self._set_last_added(new)
            self._update_overlay()
            self._update_status()
            self._schedule_preview()
            hint = (f"（青色；扩张 {info.get('grown_pixels', 0)} px；"
                    "点击 [查看改动] 定位）" if new.any()
                    else "（没有新增像素）")
            self._say(f"掩膜孤立坏点："
                           f"{info.get('masked_components', '?')} 团 / "
                           f"{info.get('masked_pixels', int(hot.sum()))} px"
                           f"{hint}")

        fn = partial(
            mask_hot_pixels,
            window=int(self.adv_window.value()),
            ratio=float(self.adv_ratio.value()),
            max_area=int(self.adv_max_area.value()),
            min_peak=float(self.adv_min_peak.value()),
            grow_px=int(self.adv_grow.value()))
        self._start_auto("孤立坏点", fn, (image,), apply)

    def _auto_radial(self):
        if self.image is None:
            return
        ans = QMessageBox.question(
            self, "整环离群（实验性）",
            "该方法按径向环带检测离群像素（与 GSAS-II 的自动斑点掩膜（spot mask）\n"
            "思路相同）；真实衍射环的强弧段/织构（如强织构基片）会被误标\n"
            "（当前数据实测约 18k px）。\n\n"
            "请勿用于遮挡真实衍射峰；运行后请用 [查看改动] 和 1D 预览逐处确认，\n"
            "误标可用 [撤销] 或橡皮擦除。是否继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        center = tuple(getattr(self.main, "config", {}).get(
            "beam_center", (self.image.shape[0] / 2.0,
                            self.image.shape[1] / 2.0)))
        image = self.image.copy()
        nsig = float(self.n_sigma.value())

        def apply(radial):
            if radial.shape != self.mask.shape:
                self._say("掩膜整环离群：图像已换，结果丢弃")
                return
            self._push_undo()
            new = radial & ~self.mask
            self.mask = combine_masks(self.mask, radial)
            self._ensure_source()[new] = SRC_RADIAL
            self._set_last_added(new)
            self._update_overlay()
            self._update_status()
            self._schedule_preview()
            hint = ("（nσ={:g}；绿色；点 [查看改动] 定位）".format(nsig)
                    if new.any()
                    else "（没有新增像素）")
            self._say(f"掩膜整环离群（实验性）：{int(radial.sum())} px"
                      f"{hint}")

        self._start_auto("整环离群", _radial_worker, (image, center, nsig),
                         apply)

    def _apply_auto_layer(self, label, layer, source, detail=""):
        """把一层自动结果并进当前掩膜（撤销/配色/预览走同一套）。"""
        if self.image is None or self.mask is None:
            return
        layer = np.asarray(layer, dtype=bool)
        if layer.shape != self.mask.shape:
            self._say(f"掩膜{label}：图像已换，结果丢弃")
            return
        self._push_undo()
        new = layer & ~self.mask
        self.mask = combine_masks(self.mask, layer)
        self._ensure_source()[new] = source
        self._set_last_added(new)
        self._update_overlay()
        self._update_status()
        self._schedule_preview()
        extra = f"；{detail}" if detail else ""
        self._say(f"掩膜{label}：{int(layer.sum())} px（新增 "
                  f"{int(new.sum())} px{extra}；点 [查看改动] 定位）")

    def _auto_saturation(self):
        if self.image is None:
            return
        threshold = float(self.sat_threshold.value())
        layer = saturation_mask(self.image, threshold)
        self._apply_auto_layer(
            "饱和像素", layer, SRC_SATURATION,
            f"阈值 {threshold:g} counts")

    def _auto_beamstop(self):
        if self.image is None:
            return
        shape = self.image.shape
        center = tuple(getattr(self.main, "config", {}).get(
            "beam_center", (shape[0] / 2.0, shape[1] / 2.0)))
        dlg = QDialog(self)
        dialog_style.prepare_dialog(
            dlg, title="直射光斑/束挡（参数化候选）", modal=True)
        form = QFormLayout(dlg)
        form.addRow("束心（行, 列）",
                    QLabel(f"{float(center[0]):.1f}, {float(center[1]):.1f}"))
        radius = QDoubleSpinBox()
        radius.setRange(0.0, float(max(shape)))
        radius.setDecimals(1)
        radius.setValue(25.0)
        radius.setSuffix(" px")
        radius.setToolTip("圆形挡板半径；0 = 只画支撑臂（如果填了臂）")
        form.addRow("挡板半径", radius)
        direction = QComboBox()
        for text, value in (("无（只遮圆盘）", None), ("向左", "left"),
                            ("向右", "right"), ("向上", "up"),
                            ("向下", "down"),
                            ("向左下", "down-left"),
                            ("向右下", "down-right"),
                            ("向左上", "up-left"),
                            ("向右上", "up-right"),
                            ("自定义角度…", "custom")):
            direction.addItem(text, value)
        form.addRow("支撑臂方向", direction)
        arm_angle = QDoubleSpinBox()
        arm_angle.setRange(0.0, 360.0)
        arm_angle.setDecimals(1)
        arm_angle.setValue(45.0)
        arm_angle.setSuffix(" °")
        arm_angle.setToolTip("0° = 右，90° = 下（屏幕坐标顺时针）；"
                             "只有选「自定义角度…」时生效")
        form.addRow("支撑臂角度", arm_angle)
        arm_len = QDoubleSpinBox()
        arm_len.setRange(0.0, float(max(shape)))
        arm_len.setDecimals(1)
        arm_len.setValue(150.0)
        arm_len.setSuffix(" px")
        form.addRow("支撑臂长度", arm_len)
        arm_wid = QDoubleSpinBox()
        arm_wid.setRange(0.0, float(max(shape)))
        arm_wid.setDecimals(1)
        arm_wid.setValue(12.0)
        arm_wid.setSuffix(" px")
        form.addRow("支撑臂宽度", arm_wid)

        def sync_arm(*_args):
            data = direction.currentData()
            on = data is not None
            arm_len.setEnabled(on)
            arm_wid.setEnabled(on)
            arm_angle.setEnabled(data == "custom")
        direction.currentIndexChanged.connect(sync_arm)
        sync_arm()

        dialog_style.footer(dlg, form, accept_text="应用",
                            cancel_text="取消")
        if dlg.exec() != QDialog.Accepted:
            return
        custom = direction.currentData() == "custom"
        layer = beamstop_mask(
            shape, center, float(radius.value()),
            arm_direction=(None if custom else direction.currentData()),
            arm_length_px=float(arm_len.value()),
            arm_width_px=float(arm_wid.value()),
            arm_angle_deg=(float(arm_angle.value()) if custom else None))
        detail = f"半径 {radius.value():g} px"
        if direction.currentData() is not None:
            arm_text = (f"{arm_angle.value():g}°" if custom
                        else direction.currentText())
            detail += (f"；臂 {arm_text} "
                       f"{arm_len.value():g}×{arm_wid.value():g} px")
        self._apply_auto_layer("直射光斑/束挡", layer, SRC_BEAMSTOP, detail)

    # ── 掩膜文件 / 通用掩膜 / 生成 ─────────────────────────────────
    def _default_mask_path(self):
        d = Path(OUTPUTS_DIR) / "masks"
        d.mkdir(parents=True, exist_ok=True)
        name = getattr(self.main, "config_name", "mask") or "mask"
        return d / f"{name}_mask{RECIPE_SUFFIX}"

    def _default_generic_path(self):
        p = self._default_mask_path()
        return p.with_name(p.name[:-len(RECIPE_SUFFIX)] + ".npy")

    def _recipe_meta(self):
        return {
            "source_image": (Path(self.image_path).name
                             if self.image_path is not None else ""),
            "image_shape": ([int(x) for x in self.image.shape]
                            if self.image is not None else []),
            "config": getattr(self.main, "config_name", "") or "",
            "beam_center": [float(x) for x in (
                getattr(self.main, "config", {}).get("beam_center", ())
                or ())],
            "app_version": __version__,
        }

    def _save_recipe(self):
        if self.mask is None or not self.mask.any():
            self._say("掩膜为空：没有可保存的掩膜工程")
            return
        default = self._default_mask_path()
        start = dialog_style.last_dir("mask_file", default.parent) / default.name
        path, _ = QFileDialog.getSaveFileName(
            self, "保存掩膜工程", str(start),
            f"掩膜工程 (*{RECIPE_SUFFIX})")
        if not path:
            return
        dialog_style.remember_dir("mask_file", path)
        try:
            p = save_recipe(Path(path), self.mask,
                            source=self._ensure_source(),
                            meta=self._recipe_meta())
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "导出失败", user_error_text(err))
            return
        self.mask_path = p
        self._update_status()
        self._say(f"掩膜工程已保存：{p}"
                       "（含来源分层；点 [生成掩膜 2D] 才会建产物）")

    def _export_generic(self):
        if self.mask is None or not self.mask.any():
            self._say("掩膜为空：没有可导出的掩膜")
            return
        default = self._default_generic_path()
        start = dialog_style.last_dir("mask_file", default.parent) / default.name
        path, _ = QFileDialog.getSaveFileName(
            self, "导出通用掩膜", str(start),
            "通用掩膜 (*.npy *.edf)")
        if not path:
            return
        dialog_style.remember_dir("mask_file", path)
        p = Path(path)
        if p.suffix.lower() not in (".npy", ".edf"):
            p = p.with_suffix(".npy")
        try:
            save_mask(p, self.mask)
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "导出失败", user_error_text(err))
            return
        self._say(f"通用掩膜已导出：{p}"
                       "（只有掩膜，没有来源分层）")

    def _import_mask(self):
        if self.image is None:
            QMessageBox.information(
                self, "先载入图像",
                "掩膜的形状要与积分图像一致；先从上方「图像」下拉选一张原始图。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "打开掩膜工程或通用掩膜",
            str(dialog_style.last_dir("mask_file",
                                      self._default_mask_path().parent)),
            f"掩膜工程 (*{RECIPE_SUFFIX});;通用掩膜 (*.npy *.edf)")
        if not path:
            return
        dialog_style.remember_dir("mask_file", path)
        p = Path(path)
        try:
            if is_recipe(p):
                mask, src, _meta = load_recipe(p)
            else:
                mask, src = load_mask(p), None
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "导入失败", user_error_text(err))
            return
        if mask.shape != self.image.shape:
            QMessageBox.critical(
                self, "形状不一致",
                f"掩膜 {mask.shape} 与图像 {self.image.shape} 不一致")
            return
        self._set_mask(mask, src, p)
        if is_recipe(p):
            self._say(f"掩膜工程已打开：{p}"
                           "（来源分层已恢复；点 [生成掩膜 2D] 才会建产物）")
        else:
            self._say(f"通用掩膜已导入：{p}"
                           "（没有来源信息，统一按手动显示）")

    def _refresh_groups(self) -> None:
        cb = getattr(self.main, "refresh_groups", None)
        if callable(cb):
            cb()

    def _wire_checked_count(self) -> None:
        """文件栏条目变化：更新生成范围计数和图像下拉。"""
        fl = getattr(self.main, "file_list", None)
        if fl is not None:
            fl.itemChanged.connect(self._refresh_scope_items)
        self._refresh_scope_items()

    def _refresh_scope_items(self, *_args) -> None:
        n = len(self._raw_paths())
        checked = len(self._checked_raw_paths())
        if hasattr(self, "scope_combo"):
            idx = self.scope_combo.findData("all")
            if idx >= 0:
                self.scope_combo.setItemText(idx, f"所有原始图（{n}）")
            idx = self.scope_combo.findData("checked")
            if idx >= 0:
                self.scope_combo.setItemText(
                    idx, f"勾选的原始图（{checked}）")
        self._refresh_image_combo()
        self._update_generate_state()

    # ── 检测参数按几何配置记忆（2026-11-11）──────────────────────
    def _hot_widgets(self):
        return {"window": self.adv_window, "ratio": self.adv_ratio,
                "max_area": self.adv_max_area, "min_peak": self.adv_min_peak,
                "grow": self.adv_grow, "n_sigma": self.n_sigma}

    def _load_hot_params(self):
        """按当前几何配置把参数填回控件；没存过就是默认值。"""
        params = mask_params.load(getattr(self.main, "config_name", ""))
        self._loading_hot = True
        try:
            for key, widget in self._hot_widgets().items():
                widget.setValue(params[key])
        finally:
            self._loading_hot = False

    def _save_hot_params(self):
        if getattr(self, "_loading_hot", False):
            return
        params = {key: widget.value()
                  for key, widget in self._hot_widgets().items()}
        try:
            mask_params.save(getattr(self.main, "config_name", ""), params)
        except OSError:
            pass                    # 记不住不影响本次检测

    def _reset_hot_params(self):
        self._loading_hot = True
        try:
            for key, widget in self._hot_widgets().items():
                widget.setValue(mask_params.DEFAULTS[key])
        finally:
            self._loading_hot = False
        self._save_hot_params()
        self._say("掩膜检测参数：已恢复默认")

    def _create_masked2d(self, paths, *, label):
        made = []
        mh = masked2d.mask_hash(self.mask)
        for p in paths:
            made.append(masked2d.create(p, self.mask, label=label,
                                        mask_path=self.mask_path))
            self._generated.add(
                (str(Path(p).expanduser().resolve()), mh))
        return made

    def _uncheck_raw(self, paths):
        """新产物出现 → 取消对应原始数据的勾选（既有规矩，2026-10-01）。

        只动**用到的原始数据**，不动刚生成的掩膜 2D；批量时失败的文件
        保持勾选，方便直接重试。
        """
        wanted = {str(Path(p).expanduser().resolve()) for p in paths}
        for source in gui_sources.all_sources(self.main):
            if source.kind != gui_sources.RAW:
                continue
            if str(Path(source.path).expanduser().resolve()) in wanted:
                source.item.setCheckState(Qt.Unchecked)
        QApplication.processEvents()

    def _apply_to_main(self):
        """为当前图像生成一条掩膜后的 2D（原图 + 掩膜 manifest）。"""
        if self.mask is None or self.image_path is None:
            return
        if not np.any(self.mask):
            self._say("掩膜为空：没有生成掩膜后的 2D")
            self.main.status_text.setText("掩膜为空：未生成产物")
            return
        label = self.mask_path.name if self.mask_path else "未保存掩膜工程"
        try:
            self._create_masked2d([self.image_path], label=label)
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "生成失败", user_error_text(err))
            self._say(f"掩膜 2D 生成失败：{err}")
            return
        self._uncheck_raw([self.image_path])
        st = mask_stats(self.mask)
        self.main.status_text.setText(
            f"掩膜后的 2D 已生成：{st['masked_pixels']} px")
        self._say(f"掩膜后的 2D 已生成：{Path(self.image_path).name}"
                       f"（{st['masked_pixels']} px，"
                       f"{st['fraction'] * 100:.2f}%，掩膜 {label}）"
                       "——在文件栏「掩膜后的 2D」里选它，再点 [1D]")
        self._update_status()
        self._refresh_groups()

    def _apply_to_paths(self, paths):
        """把当前掩膜生成到指定的一组原始数据上（工作台内选择的范围）。"""
        if self.mask is None or self.image_path is None:
            return
        if not np.any(self.mask):
            self._say("掩膜为空：没有生成掩膜后的 2D")
            return
        paths = [Path(p) for p in paths]
        if not paths:
            self._say("没有可应用的文件：先在范围里选文件")
            return
        label = self.mask_path.name if self.mask_path else "未保存掩膜工程"
        made = 0
        made_paths = []
        # 批量生成：状态栏给 k/n（2026-11-17 用户："81 张只写日志，
        # 不知道到哪了"）。逐张 processEvents，窗口不闷死；重入由
        # _generate_current 的 _generating 护栏挡住。
        from xrd_toolkit.gui.plot.spawn import _progress_hide, _progress_show
        show_bar = len(paths) > 1
        if show_bar:
            _progress_show(self.main, len(paths), 0, label="掩膜 2D")
        try:
            for i, path in enumerate(paths, start=1):
                try:
                    self._create_masked2d([path], label=label)
                    made += 1
                    made_paths.append(path)
                except Exception as err:               # noqa: BLE001
                    self._say(f"掩膜 2D 生成失败：{path.name}——{err}")
                if show_bar:
                    _progress_show(self.main, len(paths), i,
                                   label="掩膜 2D")
                    QApplication.processEvents()
        finally:
            if show_bar:
                _progress_hide(self.main)
        if made_paths:
            self._uncheck_raw(made_paths)
            idx = self.scope_combo.findData("current")
            if idx >= 0:
                # 批量生成完回到当前图像，按钮才能显示「已生成（无改动）」
                self.scope_combo.setCurrentIndex(idx)
        st = mask_stats(self.mask)
        self.main.status_text.setText(
            f"掩膜后的 2D 已生成 {made} 条")
        self._say(f"掩膜后的 2D：{made}/{len(paths)} 个文件"
                       f"（{st['masked_pixels']} px，掩膜 {label}）"
                       "——在文件栏「掩膜后的 2D」里选它们再点 [1D]")
        self._update_status()
        self._refresh_groups()

    def _clear(self):
        if self.mask is None:
            return
        self._push_undo()
        self.mask[:] = False
        self._ensure_source()[:] = 0
        self.mask_path = None
        self._set_last_added(None)
        self._update_overlay()
        self._update_status()
        self._schedule_preview()

    def _save_figure(self):
        """存当前掩膜画布（主图 + 预览），与面板 [保存图片…] 同一套格式。"""
        if getattr(self, "image", None) is None:
            self._say("还没有载入图像")
            return
        from xrd_toolkit.gui.plot_export import save_figure_with_options
        stamp = time.strftime("%Y%m%d-%H%M%S")
        saved = save_figure_with_options(
            self.main, self.fig, f"mask_{stamp}", title="保存掩膜图")
        if saved is not None:
            self._say(f"已保存 {saved.name}")

    def _generate_current(self):
        """[生成掩膜 2D]：按下拉框范围（当前图像 / 勾选的 N 个文件）建产物。"""
        if self.image is None or self.mask is None:
            self._say("掩膜：先载入一张图像")
            return
        if not np.any(self.mask):
            self._say("掩膜为空：没有生成掩膜后的 2D")
            if hasattr(self.main, "status_text"):
                self.main.status_text.setText("掩膜为空：未生成产物")
            return
        if getattr(self, "_generating", False):
            self._say("正在生成掩膜 2D，当前批次完成后再试")
            return
        self._generating = True
        try:
            if self.scope_combo.currentData() == "current":
                self._apply_to_main()
            else:
                self._apply_to_paths(self._target_paths())
        finally:
            self._generating = False
            self._update_generate_state()

    def _preview_effect(self):
        """[预览效果]：立即重算掩膜前/后的 1D（不建产物）。"""
        if self.image is None or self.mask is None:
            return
        self._refresh_preview()

    def _schedule_preview(self):
        """改动结束后防抖 250 ms 再算；实时预览关着就什么都不做。"""
        chk = getattr(self, "chk_preview", None)
        if chk is None or not chk.isChecked():
            return
        if self.image is None or self.mask is None:
            return
        self._preview_epoch += 1      # 旧任务的结果立即作废，别闪回旧曲线
        self._preview_timer.start()

    def _refresh_preview(self):
        """后台算 1D 预览：缓存无 mask 曲线，只重算带 mask 的那条。"""
        if self.image is None or self.mask is None:
            return
        geom = _collect_geometry(self.main)
        npt = int(self.main.params["输出点数"].value())
        key = (id(self.image), tuple(sorted(geom.items())), npt)
        cache = self._preview_cache
        unmasked = ((cache[1], cache[2])
                    if cache is not None and cache[0] == key else None)
        epoch = self._preview_epoch + 1
        self._preview_epoch = epoch
        mask = self.mask.copy()
        task = None

        def done(result):
            try:
                self.main._tasks.remove(task)
            except ValueError:
                pass
            if self._preview_task is task:
                self._preview_task = None
            if epoch != self._preview_epoch:
                return
            t0, y0, t1, y1 = result
            self._preview_cache = (key, t0, y0)
            self._draw_preview(t0, y0, t1, y1)

        def error(message):
            try:
                self.main._tasks.remove(task)
            except ValueError:
                pass
            if self._preview_task is task:
                self._preview_task = None
            if epoch == self._preview_epoch:
                self._say(f"1D 预览失败：{message}")

        task = BackgroundTask(
            _preview_worker, self.image, mask, geom, npt, unmasked,
            on_done=done, on_error=error)
        self._preview_task = task
        self.main._tasks.append(task)
        task.start()

    def _draw_preview(self, t0, y0, t1, y1):
        """下方 1D 预览：无 mask 灰线；有 mask 时叠红线。"""
        ax = self.ax_prev
        ax.clear()
        ax.plot(t0, y0, lw=0.8, color="0.45", label="no mask")
        if t1 is not None:
            ax.plot(t1, y1, lw=0.9, color="tab:red", label="with mask")
        else:
            ax.text(0.5, 0.5,
                    "empty mask: draw/detect to add the red comparison",
                    transform=ax.transAxes, ha="center", va="center",
                    fontsize=9, color="#888888")
        ax.set_xlabel("2θ (°)", fontsize=8)
        ax.set_ylabel("counts", fontsize=9, color=TEXT)
        ax.tick_params(labelsize=8)
        ax.grid(alpha=0.25, linestyle=":")
        if t1 is not None:
            ax.legend(fontsize=8, loc="best")
        self._apply_figure_appearance()
        self.canvas.draw_idle()


class _MaskSubWindow(QMdiSubWindow):
    """掩膜工作台的中央子窗口（2026-10-30）。

    2026-11-14 起这里只装图（MaskWorkbench = 画布 + 状态行）；调整
    控件在参数坞「掩膜」页。× 关闭 = 退出掩膜模式（参数坞/日志坞恢复），
    但**不销毁内容**：mask、撤销栈和掩膜文件路径都留着，下次点 [掩膜]
    原样继续。子窗口只是 hide，真正的销毁随主窗口一起走。
    """

    def __init__(self, window):
        super().__init__()
        self._window = window
        self.panel_key = "Mask|workbench"

    def closeEvent(self, event):
        window = self._window
        if (not getattr(window, "_closing", False)
                and getattr(window, "mask_btn", None) is not None
                and window.mask_btn.isChecked()):
            window.mask_btn.setChecked(False)   # toggled → 退出掩膜模式
        event.ignore()
        self.hide()
