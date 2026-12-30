"""面板布局：中央绘图区、平铺/排列、总缩放、弹出收回。

2026-10-21 从 panels.py 原样搬出（只改结构，不动逻辑）。
panels 再导出，plot_panels 与 app 照旧经 gui_panels 取用。
"""
from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QPainterPath, QRegion,
                            QResizeEvent)
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMdiArea,
    QMdiSubWindow, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from xrd_toolkit.gui.panel_state import _content, _log
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.panel_container import (
    _FloatedWindow, _PlotSubWindow, _apply_panel_chrome, _close_all_panels,
    _copy_panel_attrs)
from xrd_toolkit.gui.panel_widgets import _CoordReadout
from xrd_toolkit.gui.welcome_card import (
    WelcomeCard, WelcomeCardFilter, WelcomeReopenButton, dismiss_welcome,
    show_welcome, sync_welcome)


class _CenterStack(QStackedWidget):
    """中央两页堆叠：尺寸提示只看当前页。

    默认 QStackedWidget 的 sizeHint/minimumSizeHint 会取**所有页**的最大值；
    画图工作台页隐藏时也会把主窗口最小宽度顶大，退出后窗口/底层 MDI
    被一起撑宽（图就“变形”了）。这里只按当前页算。
    """

    def sizeHint(self):                              # noqa: N802
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self):                       # noqa: N802
        cur = self.currentWidget()
        return (cur.minimumSizeHint() if cur is not None
                else super().minimumSizeHint())


class _RoundedMdiArea(QMdiArea):
    """圆角工作区画布：用圆角遮罩裁掉四角，配合外层卡片边框。"""

    def __init__(self, *args, radius: float = 7.0, **kwargs):
        super().__init__(*args, **kwargs)
        self._mask_radius = radius

    def resizeEvent(self, event):                     # noqa: N802
        super().resizeEvent(event)
        self._update_round_mask()

    def showEvent(self, event):                       # noqa: N802
        super().showEvent(event)
        self._update_round_mask()

    def _update_round_mask(self) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h),
                            self._mask_radius, self._mask_radius)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))


def _build_center(window: QMainWindow) -> None:
    """中央绘图区 = QMdiArea：每张图一个子窗口，各拖各的互不牵连。

    旧方案用停靠分栏（内层 QMainWindow + QDockWidget）：图与图
    共用分栏把手，拽一张必然牵动邻居——这就是"图总是连在一起"
    的根源，参数上无解，换成子窗口才治本。底部细条放模式提示
    （左）+ 横排/竖排按钮（右，替代旧内层状态栏）。
    """
    mdi = _RoundedMdiArea()
    mdi.setObjectName("plot_area")
    # 滚动条策略必须显式设（默认策略下溢出区域的滚动条不出现，
    # 探针验证）；平铺只摆位置不缩放，放不下就靠滚动条看
    mdi.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    mdi.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    # 底色必须走 setBackground：QSS 的 QMdiArea { background } 只刷外框，
    # viewport 仍画 Fusion 的 #9f9f9f（2026-11-28 离屏取样确认）。
    mdi.setBackground(QBrush(QColor(theme.tokens()["MDI_BG"])))
    window.mdi = mdi
    # 空态欢迎卡：viewport 的子控件（不是 MDI 子窗口），随子窗口增删
    # 显示/隐藏，见 gui/welcome_card.py。
    window.welcome_card = WelcomeCard(mdi.viewport())
    window.welcome_card.hide()
    close_btn = getattr(window.welcome_card, "close_button", None)
    if close_btn is not None:
        close_btn.clicked.connect(lambda: dismiss_welcome(window))
    window.welcome_reopen_btn = WelcomeReopenButton(mdi.viewport())
    window.welcome_reopen_btn.hide()
    window.welcome_reopen_btn.clicked.connect(lambda: show_welcome(window))
    window._welcome_filter = WelcomeCardFilter(window)
    mdi.viewport().installEventFilter(window._welcome_filter)
    # Ctrl+滚轮 = 总缩放（Excel 习惯）：过滤器装在视口上管灰底/
    # 标题栏上的 Ctrl+滚轮，普通滚轮穿透给 QMdiArea 自己滚动；
    # 光标在图上方的那条路在 _wheel_zoom 的 mpl 层拦截
    mdi.viewport().installEventFilter(_AreaZoomFilter(window))
    window.plot_docks = {}
    # 当前面板布局方向（横排/竖排按钮设定）："row" = 一行 /
    # "column" = 一列
    window._layout_orient = "row"
    # 面板代数：每次（重新）开面板 +1；后台任务回调核对代数——
    # 面板关过重开后，旧代迟到结果不会串进新图（对比面板的
    # compare_gen 归零漏洞由它补上）
    window._panel_epoch = {}
    # 总缩放（50%–200%，每格 10%）：Ctrl+滚轮 / 底部 − + 按钮驱动，
    # 绘图区所有子窗口围绕视口中心整体同比缩放（像 Excel 缩放
    # 工作表）；弹出去的独立窗口不参与
    window._area_zoom = 1.0

    window.mode_label = QLabel("分析模式")   # 默认：分析工作台
    window.mode_label.setAlignment(Qt.AlignCenter)
    theme.style(
        window.mode_label,
        "color: {SECTION_TEXT}; font-weight: 600; padding: 0 2px;")

    arrange_box = QWidget()
    row = QHBoxLayout(arrange_box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    window.arrange_buttons = {}   # 登记按钮（测试与后续接线用）
    for name in ("横排", "竖排"):
        btn = QPushButton(name)
        btn.setFlat(True)      # 扁平样式，像 Excel 角上的小按钮
        row.addWidget(btn)
        window.arrange_buttons[name] = btn
        btn.clicked.connect(
            lambda checked=False, n=name: _arrange(window, n))
    # [全关]：一键关掉所有图面板（用户 2026-09-26："打开的子窗口全部关闭"）
    btn_close_all = QPushButton("全部关闭")
    btn_close_all.setObjectName("close_all_panels")
    btn_close_all.setFlat(True)
    btn_close_all.setToolTip("关闭所有图面板与弹出的独立窗口。"
                             "未保存的图片不会另行提示；"
                             "关闭后日志里会列出没存过盘的图")
    btn_close_all.clicked.connect(lambda: _close_all_panels(window))
    window.close_all_btn = btn_close_all
    # 注意：**不再加进 arrange_box**——2026-10-07 起钉在横带最右端
    # （见下面 srow 的排布），离 [横排]/[竖排] 拉开距离防手滑

    # 总缩放控件（Excel 式 − 100% +）：放在横排/竖排右边
    zoom_box = QWidget()
    zrow = QHBoxLayout(zoom_box)
    zrow.setContentsMargins(0, 0, 0, 0)
    zrow.setSpacing(2)
    window.zoom_label = QLabel("100%")
    window.zoom_label.setMinimumWidth(40)
    window.zoom_label.setAlignment(Qt.AlignCenter)
    theme.style(
        window.zoom_label,
        "color: {TEXT}; font-weight: 600; padding: 0 2px;")
    window.zoom_buttons = {}   # 登记按钮（测试用）
    for name in ("−", "+"):
        btn = QPushButton(name)
        btn.setFlat(True)
        window.zoom_buttons[name] = btn
        factor = 1.0 / 1.1 if name == "−" else 1.1
        btn.clicked.connect(
            lambda checked=False, f=factor:
            _apply_area_zoom(window, window._area_zoom * f))
    zrow.addWidget(window.zoom_buttons["−"])
    zrow.addWidget(window.zoom_label)
    zrow.addWidget(window.zoom_buttons["+"])

    # 实时坐标读数（2026-10-07 从状态行搬来）：看图时眼睛往下扫一点就到
    # （原来在窗口最底部的状态行里，太远）。固定宽度 + 中部省略：悬停读数
    # 长短变化不会把右边的按钮挤着左右跳（完整文字在悬停提示里）。
    # 统一用应用字体族（Arial + 中文回退），不再按平台换成
    # Menlo/Consolas，保证 Windows 与 macOS 观感一致。
    window.coord_label = _CoordReadout()
    window.coord_label.setObjectName("coord_label")
    window.coord_label.setFrameShape(QFrame.Shape.StyledPanel)
    # 2026-12-19：读数格不再用 Fusion 的硬边框白框——改成与分析条同款
    # 的轻玻璃底 + 6px 圆角、无边框，空态灰字和正文层次也按主题令牌走。
    theme.style(
        window.coord_label,
        lambda t: (
            "QLabel#coord_label {"
            " font-family: Arial, 'Microsoft YaHei UI', 'Microsoft YaHei',"
            " 'PingFang SC', 'Hiragino Sans GB', sans-serif;"
            " padding: 2px 8px;"
            f" background: {theme.css_rgba(t['SURFACE'], 0.42)};"
            f" color: {t['TEXT']};"
            " border: none; border-radius: 6px;"
            " }"
            "QLabel#coord_label[coord_placeholder=\"true\"] {"
            f" color: {t['MUTED']};"
            " }"))

    strip = QWidget()
    strip.setObjectName("bottom_strip")
    # 横带与日志坞之间补一条划分线（2026-12-01 用户：这一栏没有线）。
    # MDI 那一侧已经有 QMdiArea 的边框，所以只画底边，避免双线。
    strip.setAttribute(Qt.WA_StyledBackground, True)
    theme.style(
        strip,
        lambda t: (
            "QWidget#bottom_strip {"
            # 和侧栏/日志同一档玻璃深度；外框交给 CardRimOverlay（与
            # 中央工作区同款中性双层边），不再用自己一套淡描边
            f" background: {theme.css_rgba(t['BG'], 0.66)};"
            " border: none; border-radius: 8px;"
            " }"
            # 2026-12-16 窗口化：按钮默认最小宽 80 px 会把中央最小宽顶到 577，
            # 参数栏一开窗口最小宽 1153（1024 屏直接超屏）；这里压紧
            # padding/min-width，横带最小宽 577→约 227，且保留与 [全部关闭]
            # 的防手滑间距。
            # 2026-12-19：条内按钮统一成无框文字钮 + 淡强调 hover，和
            # 坐标读数/模式文字同一套颜色层次（不跳出来）。
            "QWidget#bottom_strip QPushButton {"
            " padding: 1px 5px; min-width: 0px;"
            " background: transparent; border: none; border-radius: 5px;"
            f" color: {t['SECTION_TEXT']};"
            " }"
            "QWidget#bottom_strip QPushButton:hover {"
            f" background: {theme.css_rgba(t['ACCENT'], 0.13)};"
            f" color: {t['TEXT']};"
            " }"
            "QWidget#bottom_strip QPushButton:pressed {"
            f" background: {theme.css_rgba(t['ACCENT'], 0.22)};"
            " }"
            "QWidget#bottom_strip QPushButton:disabled {"
            f" color: {t['MUTED']};"
            " }"))
    srow = QHBoxLayout(strip)
    srow.setContentsMargins(6, 2, 6, 2)
    srow.setSpacing(4)
    # 从左到右（用户 2026-10-07 定的排法）：模式提示 | 坐标读数（吃剩余宽）|
    # 横排/竖排 | 缩放 −100%+ | 最右：全部关闭
    # （2026-10-10：原来的"空白 + 固定 230 读数格"改成读数格占 stretch
    # ——读数多长都能显示全，见 _CoordReadout 的说明）
    srow.addWidget(window.mode_label)
    srow.addWidget(window.coord_label, 1)
    srow.addWidget(arrange_box)
    srow.addWidget(zoom_box)
    srow.addSpacing(8)   # 与缩放拉开一点：全关是"破坏性"按钮，别贴着
    srow.addWidget(btn_close_all)

    center = QWidget()
    center.setObjectName("centerRoot")
    lay = QVBoxLayout(center)
    # 2026-12-18 阶段 2：工作区内缩圆角画布（四周留白，卡片细描边）。
    # 2026-12-19：底栏横条改为与绘图区/日志坞同宽，四角都圆角 8px
    # 呈完整圆角条状；底部保留 4px 内边距（与上方卡片间距一致，总间距
    # 10px），和日志坞顶边分开，避免圆角/边框在日志左右上角造成缺口或
    # 遮挡观感。画布卡片仍 6px 内缩。
    lay.setContentsMargins(0, 6, 0, 4)
    lay.setSpacing(4)
    card_holder = QWidget()
    card_holder.setObjectName("centerCardHolder")
    holder_lay = QVBoxLayout(card_holder)
    holder_lay.setContentsMargins(6, 0, 6, 0)
    holder_lay.setSpacing(0)
    card = QFrame()
    card.setObjectName("workspaceCard")
    card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    theme.style(
        card, "QFrame#workspaceCard { background: transparent; border: none; }")
    cl = QVBoxLayout(card)
    cl.setContentsMargins(1, 1, 1, 1)
    cl.setSpacing(0)
    cl.addWidget(mdi)
    holder_lay.addWidget(card)
    lay.addWidget(card_holder, 1)
    lay.addWidget(strip)
    window._workspace_card = card
    window._bottom_strip = strip
    # C 方案（2026-12-30）：中央区改成两页堆叠——
    # 第 0 页 = 现有 MDI 分析工作区；第 1 页（用时才创建）= 画图工作台。
    # 进出画图工作台只切换当前页，MDI/子窗口/画布尺寸完全不动，
    # 既不会把底下的图挤变形，也不用退出时逐个强制重画。
    window._center_workspace_page = center
    window.center_stack = _CenterStack()
    window.center_stack.setObjectName("centerStack")
    window.center_stack.addWidget(center)
    window.setCentralWidget(window.center_stack)
    sync_welcome(window)


def _set_bottom_strip_visible(window: QMainWindow, visible: bool) -> None:
    """分析页底部横带的显隐（2026-11-05）。

    进五种工作台（校准 / 掩膜 / 物相 / 精修 / 原位）时整条隐藏：
    坐标读数没有曲线可悬停，横排/缩放/全部关闭也只对普通图面板有
    意义，留着只是占位（2026-11-03 记下的底栏占位问题）。退出工作
    台回到分析页时恢复。测试里用 isHidden() 判定——窗口本身没
    show() 时 isVisible() 也是 False，会把"隐藏"和"没显示"混在一起。
    """
    strip = getattr(window, "_bottom_strip", None)
    if strip is not None:
        strip.setVisible(bool(visible))


def _apply_area_zoom(window: QMainWindow, new: float) -> None:
    """总缩放：绘图区所有子窗口围绕视口中心整体同比缩放（50%–200%）。

    像 Excel 缩放工作表：所有图一起变大变小、相对位置不变，每张
    图自己的比例记忆（_canvas_pref）是缩放无关值（见
    _on_canvas_resized），总缩放不碰它。只动 MDI 里的子窗口——
    弹出去的独立窗口各管各的（与平铺同理）。先滚动归零再动手：
    QMdiArea 在滚动状态下会把滚动偏移混进子窗口 move 坐标
    （平铺踩过的同一个坑，见 _tile_panels）。面板 _settling 举
    旗：程序性尺寸变化不记成"用户拖过"。
    """
    new = min(2.0, max(0.5, new))
    if abs(new - window._area_zoom) < 1e-9:
        return
    mdi = window.mdi
    mdi.horizontalScrollBar().setValue(0)
    mdi.verticalScrollBar().setValue(0)
    QApplication.processEvents()
    subs = [d for d in window.plot_docks.values()
            if isinstance(d, QMdiSubWindow)]
    k = new / window._area_zoom
    cx = mdi.viewport().width() / 2   # 滚动已归零：锚点 = 视口中心
    cy = mdi.viewport().height() / 2
    for d in subs:
        d._settling = True
        d.move(round(cx + (d.x() - cx) * k), round(cy + (d.y() - cy) * k))
        d.resize(max(60, round(d.width() * k)),
                 max(40, round(d.height() * k)))
    window._area_zoom = new
    _settle(window)
    for d in subs:
        canvas = getattr(_content(d), "canvas", None)
        if canvas is not None:
            d._last_canvas = (canvas.width(), canvas.height())
        d._settling = False
    window.zoom_label.setText(f"{round(new * 100)}%")
    _log(window, f"总缩放 {round(new * 100)}%")

class _AreaZoomFilter(QObject):
    """装在 QMdiArea 视口上的事件过滤器：Ctrl+滚轮 = 总缩放。

    普通滚轮不管（穿透给 QMdiArea 自己滚动看图）；Ctrl+滚轮吃下
    、每格 10%（Excel 的 Ctrl+滚轮缩放工作表习惯）。管灰底/标题
    栏上的 Ctrl+滚轮；光标在图上方的那条路在 _wheel_zoom 的
    mpl 层拦截（画布把滚轮事件吃进 mpl 事件，到不了这里）。
    """

    def __init__(self, window: QMainWindow):
        super().__init__(window.mdi.viewport())   # 以视口为父：不被 GC
        self._window = window

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Wheel
                and event.modifiers() & Qt.ControlModifier):
            delta = event.angleDelta().y()
            if delta == 0:
                return True   # Ctrl+横向滚轮：吃掉，别误触缩放
            factor = 1.1 if delta > 0 else 1.0 / 1.1
            _apply_area_zoom(self._window,
                             self._window._area_zoom * factor)
            return True
        return False

def _tile_panels(window: QMainWindow, subs, orient: str) -> None:
    """平铺 = 纯摆位置：按类型分层，图保持各自大小，绝不缩放。

    缩放数学题整个退役：旧实现为了"贴满视口"要算统一系数、量壳、
    防压扁——用户拍板"宁可滚动也不压扁"后这些全部不需要（与用户
    讨论定稿：默认图永远 500×300、拖过的图永远保持拖成比例，
    平铺根本不碰尺寸，"拖过 = 永远按拖成比例"从此不需要任何
    保护代码，_layouting 旗标也随之退役）。

    摆图前先把滚动归零：QMdiArea 在滚动状态下会把滚动偏移混进
    子窗口 move 坐标（探针实证：横滚 628 时再排列，桌面多出
    628px 灰区、图整体向右下漂移，每排一次漂一次）——归零后
    坐标精确落在 (4,4) 起步，排完视图自然从左上角开始展示。
    平铺不碰总缩放（各管各的）。

    分组：按面板键第一段（2D/剖面/1D/瀑布/对比各算一类），类型
    顺序 = 开图先后（plot_docks 的键序）。横排 = 每类一行（顶
    对齐，行内从左往右）；竖排 = 每类一列（左对齐，列内从上往
    下）。行比视口宽 / 层总高比视口高 → QMdiArea 滚动条兜底
    （两向 AsNeeded 策略本来就开着）。
    """
    if not subs:
        return
    window.mdi.horizontalScrollBar().setValue(0)
    window.mdi.verticalScrollBar().setValue(0)
    QApplication.processEvents()
    groups = {}
    for d in subs:
        groups.setdefault(d.panel_key.split("|", 1)[0], []).append(d)
    if orient == "column":
        # 竖排：每类一列，列内从上往下
        x = 4
        for row in groups.values():
            col_w = max(d.width() for d in row)
            y = 4
            for d in row:
                d.move(x, y)
                y += d.height() + 8
            x += col_w + 8
    else:
        # 横排：每类一行，行内从左往右
        y = 4
        for row in groups.values():
            x = 4
            row_h = max(d.height() for d in row)
            for d in row:
                d.move(x, y)
                x += d.width() + 8
            y += row_h + 8
    _log(window, f"已{'竖排' if orient == 'column' else '横排'}"
                 f" {len(subs)} 个面板（按类型分组排布，保持各自大小）")

def _settle(window: QMainWindow) -> None:
    """消化排队中的 Qt 布局事件（_layouting 举着时处理函数会跳过）。"""
    for _ in range(5):
        QApplication.processEvents()

def _arrange(window: QMainWindow, mode: str) -> None:
    """一键重排主窗口内的面板：横排 = 每类一行 / 竖排 = 每类一列。

    纯摆位置、绝不缩放（默认图保持 500×300、拖过的保持拖成比例，
    放不下靠滚动条看——"宁可滚动也不压扁"）；只排主窗口内的子窗
    口，弹出去的独立窗口不碰。每次点击都重新确立布局（之前怎么
    摆的都归位），方向记在 _layout_orient 上。
    """
    subs = [d for d in window.plot_docks.values()
            if isinstance(d, QMdiSubWindow)]
    if not subs:
        _log(window, "没有打开的面板")
        return
    window._layout_orient = "column" if mode == "竖排" else "row"
    _tile_panels(window, subs, window._layout_orient)

def _toggle_pop_out(window: QMainWindow, key: str) -> None:
    """[弹出]/[收回]：面板内容搬到独立 OS 窗口，或搬回 MDI 子窗口。

    弹出（探针验证顺序）：先建浮动窗口、把内容改挂过去（addWidget
    自带改挂），再删旧子窗口——顺序反了内容会被连带销毁。状态经
    白名单 _copy_panel_attrs 搬家（vars() 整体拷会砸坏 PySide6
    信号）。壳尺寸（标题栏 + 边框）在弹出时量好记下；收回时按
    "内容尺寸 + 壳"×（当前总缩放 / 弹出时总缩放）恢复——内容的
    画布在弹出时已带当时的缩放，直接乘当前缩放会双重缩（探针
    实证：80% 弹出 100% 收回会落位 406 而不是 508）。
    收回：浮动壳用 deleteLater 而不是 close()——close() 会触发
    _close_panel 把面板登记抹掉；子窗口回到主窗口左上角。
    """
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    content = _content(dock)
    btn = getattr(content, "popout_btn", None)
    if isinstance(dock, QMdiSubWindow):
        # ── 弹出：MDI 子窗口 → 顶层窗口 ──
        dock._settling = True
        cw, ch = content.width(), content.height()
        floated = _FloatedWindow(window, key)
        floated.content = content      # 先挂内容：标题同步（_sync_bar_tooltip）
        floated.setWindowTitle(dock.windowTitle())   # 才找得到自绘栏

        box = QVBoxLayout(floated)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(content)   # 先改挂内容，再删旧子窗口
        floated._shell = (dock.width() - cw, dock.height() - ch)
        floated._pop_zoom = window._area_zoom   # 收回时折算用（见 docstring）
        floated._object_name = dock.objectName()
        _copy_panel_attrs(dock, floated)
        window.plot_docks[key] = floated
        if dock in window.mdi.subWindowList():
            window.mdi.removeSubWindow(dock)
        dock.deleteLater()
        floated.resize(cw, ch)
        floated.show()
        _settle(window)
        canvas = getattr(content, "canvas", None)
        if canvas is not None:
            floated._last_canvas = (canvas.width(), canvas.height())
        floated._settling = False
        if btn is not None:
            btn.setText("收回")
        _log(window, f"已弹出面板：{floated.windowTitle()}")
    else:
        # ── 收回：顶层窗口 → MDI 子窗口 ──
        floated = dock
        floated._settling = True
        cw, ch = content.width(), content.height()
        ew, eh = getattr(floated, "_shell", (0, 0))
        sub = _PlotSubWindow(window, key)
        sub.setObjectName(getattr(floated, "_object_name", "plot_1D"))
        window.mdi.addSubWindow(sub)
        sub.setWidget(content)   # 先改挂内容，再删旧壳（同弹出）
        sub.setWindowTitle(floated.windowTitle())
        _apply_panel_chrome(sub, content)   # 收回：壳换回自绘标题栏
        _copy_panel_attrs(floated, sub)
        window.plot_docks[key] = sub
        floated.deleteLater()   # 不用 close()：close 会触发 _close_panel 抹掉登记
        z = window._area_zoom
        k = z / getattr(floated, "_pop_zoom", 1.0)   # 内容带弹出时缩放，折算回当前
        sub.resize(max(round((cw + ew) * k), 60),   # 按当前总缩放落位：
                   max(round((ch + eh) * k), 40))   # 和周围的图大小一致
        sub.move(round(16 * z), round(16 * z))
        sub.show()
        _settle(window)
        canvas = getattr(content, "canvas", None)
        if canvas is not None:
            sub._last_canvas = (canvas.width(), canvas.height())
        sub._settling = False
        if btn is not None:
            btn.setText("弹出")
        _log(window, f"已收回面板：{sub.windowTitle()}")



# ══ 工作台子窗口最大化（2026-11-12 用户口径）══════════════════
def _maximize_subwindow(dock) -> None:
    """进入工作台时把它的中央子窗口铺满绘图区。

    2026-11-11 的初版最大化的主窗口，用户 2026-11-12 纠正：要的是
    **工作区的子窗口**（如校准的那张 2D 图）最大化，主窗口大小由用户
    自己掌握。子窗口只是 QMdiSubWindow：showMaximized 让它在 MDI 里
    铺满，原生最大化按钮仍然可用；退出工作台时子窗口只是 hide（状态
    保留），再进来仍是最大化。
    """
    if dock is None:
        return
    if not dock.isMaximized():
        dock.showMaximized()


def _show_workbench_window(dock) -> None:
    """工作台子上屏：关更新 → 显示/最大化 → 同步画一帧 → 开更新。

    2026-11-18（用户："点精修会先出一瞬间的空白，占满整个工作台"）：
    新建的大画布工作台先 show 再 maximize 时，系统会先合成一帧白底，
    matplotlib 的首次绘制（实测 ~120 ms）排在它后面，于是整块空白一闪。
    这里在隐藏状态先关更新，布局定型后让工作台自己同步画（工作台可选
    提供 `render_now()`），最后一次性重绘——白帧不提交给系统。交互时
    的 `draw_idle` 不受影响。
    """
    if dock is None:
        return
    if dock.isVisible():
        dock.show()
        dock.raise_()
        _maximize_subwindow(dock)
        return
    dock.setUpdatesEnabled(False)
    try:
        dock.show()
        dock.raise_()
        _maximize_subwindow(dock)
        widget = dock.widget()
        if widget is not None:
            widget.ensurePolished()
            layout = widget.layout()
            if layout is not None:
                layout.activate()
            render = getattr(widget, "render_now", None)
            if callable(render):
                render()
    finally:
        dock.setUpdatesEnabled(True)
    dock.repaint()


def _snapshot_plot_layout(window) -> dict:
    """进入工作台前记下每个 1D/2D 子窗口的几何与最大化状态（2026-11-18）。

    最大化工作台会抢 Qt 的"最大化槽位"，把原本最大化的图还原、把其它
    子窗口的几何交给 Qt 自己记；退出后不一定回得去。这里自己记一份，
    退出时按它还原（窗口层面），内容层面再由 `_refresh_plot_after_workbench`
    收口。
    """
    layout = {}
    for key, dock in list(getattr(window, "plot_docks", {}).items()):
        if isinstance(dock, QMdiSubWindow):
            layout[key] = (dock.geometry().getRect(), dock.isMaximized())
    return layout


def _restore_plot_layout(window, layout) -> None:
    """按进入工作台前的快照还原子窗口几何与最大化状态。"""
    if not layout:
        return
    for key, (rect, maximized) in layout.items():
        dock = getattr(window, "plot_docks", {}).get(key)
        if not isinstance(dock, QMdiSubWindow):
            continue
        if maximized:
            dock.showMaximized()
        else:
            dock.showNormal()
            dock.setGeometry(*rect)


def _refresh_plot_after_workbench(dock) -> None:
    """工作台退出后，让面板按当前尺寸重排、重算 DPI 并同步重画一次。

    2026-11-18（用户："关掉精修工作台后 1D 图整体放大，子窗口大小没变"）：
    面板被最大化工作台遮住期间，matplotlib 画布缓存的像素比或图形尺寸
    可能停在隐藏前的值——Retina 上会按旧缓冲放大绘制。这里依次：
    布局定型 → 刷新缓存 DPR（变化时它自己会触发 resize）→ 合成一次
    resize（重算 figure 的英寸尺寸）→ 同步 draw。不依赖具体哪一步落后，
    隐藏/显示的各种路径都能收口。
    """
    content = _content(dock)
    if content is None:
        return
    layout = content.layout()
    if layout is not None:
        layout.activate()
    canvas = getattr(content, "canvas", None)
    if canvas is None:
        return
    update = getattr(canvas, "_update_pixel_ratio", None)
    if callable(update):
        try:
            update()
        except RuntimeError:
            return
    try:
        canvas.resizeEvent(QResizeEvent(canvas.size(), canvas.size()))
    except Exception:                              # noqa: BLE001
        pass
    try:
        canvas.draw()
    except Exception:                              # noqa: BLE001
        try:
            canvas.draw_idle()
        except Exception:                          # noqa: BLE001
            pass


# ══ 校准 / 掩膜：参数坞按"不缩小中央 2D 图"拉宽（2026-11-14 用户口径）══
# 用户要的是：校准页和掩膜页在 281 px 下太挤，但拉宽不能把中间的 2D 图
# 挤小。2D 图按等比例画、居中，两侧本来就有空白——参数坞只吃这块空白，
# 吃完了就停。目标 380 px（旧版校准页自己想要的 ~371 附近），上限 420。
TASK_DOCK_WIDTH = 380      # 两个工作台里参数坞的舒适宽度
TASK_DOCK_MAX = 420        # 上限（用户拍板）
TASK_DOCK_MARGIN = 8       # 拉宽后给图的边缘留一点余量
TASK_DOCK_MIN_GAIN = 20    # 增量小于这个数就不动，免得白跳一下
TASK_PLOT_RESERVE_PX = 620  # 没有 2D 图可量时，给绘图区至少留这么宽


def _image_free_width(ax) -> float:
    """2D 图两侧的空白：参数坞还能吃多少像素而不缩小图。

    等比例（aspect equal）的图在轴框里居中，轴框比图宽时多出来的就是
    空白。轴框随画布宽度按 subplot 的 (right - left) 比例缩放，所以
    "能吃的坞宽 = 空白 / (right - left)"。量不出来（还没画完/没有图）
    就返回 0，调用方据此保持不动。
    """
    try:
        fig = ax.figure
        frac = float(fig.subplotpars.right - fig.subplotpars.left)
        alloc = float(ax.get_position(original=True).width * fig.bbox.width)
        shown = float(ax.get_window_extent().width)
    except Exception:                                  # noqa: BLE001
        return 0.0
    if frac <= 0.01 or alloc <= 0.0 or shown <= 1.0:
        return 0.0
    return max(0.0, (alloc - shown) / frac)


def _widen_param_dock_for_task(window, ax=None, *, comfort=TASK_DOCK_WIDTH,
                               cap=TASK_DOCK_MAX) -> int:
    """进入校准/掩膜：把参数坞拉宽到不缩中央 2D 图（用户 2026-11-14）。

    只吃 2D 图两侧的空白：空白有多少就拉多少，到舒适宽 380 px 为止；
    窄窗口下可能只拉得动几十像素，甚至不拉。没有 2D 图可量时（还没
    选标样/图）按"给绘图区留 TASK_PLOT_RESERVE_PX"折算。返回最终
    宽度；0 = 没动。退出时用 _restore_param_dock_width 还原。
    """
    dock = getattr(window, "param_dock", None)
    if dock is None:
        return 0
    # 先让布局把刚露出来的坞摆好：隐藏时 width() 是旧值，拿它当"进入前
    # 宽度"会把还原宽度记错（同 2026-11 旧版 _widen_dock_for_calib 的坑）
    lay = window.layout()
    if lay is not None:
        lay.activate()
    for _ in range(2):
        QApplication.processEvents()
    current = dock.width()
    if getattr(window, "_task_dock_w_before", None) is None:
        window._task_dock_w_before = current
    if ax is not None:
        free = _image_free_width(ax)
    else:
        file_dock = getattr(window, "file_dock", None)
        file_w = file_dock.width() if file_dock is not None else 0
        free = (min(comfort, window.width() - file_w
                    - TASK_PLOT_RESERVE_PX) - current)
    if free <= 0:
        return 0
    target = int(min(cap, max(current, min(comfort,
                                           current + free - TASK_DOCK_MARGIN))))
    if target - current < TASK_DOCK_MIN_GAIN:
        return 0
    if dock.isFloating():
        dock.resize(target, dock.height())
    else:
        window.resizeDocks([dock], [target], Qt.Horizontal)
    # 让这次 resizeDocks 的布局请求立刻落地：调用方（以及测试）随后读
    # dock.width() 时不必依赖下一轮事件循环，避免并行负载下的时序抖动。
    lay = window.layout()
    if lay is not None:
        lay.activate()
    QApplication.processEvents()
    if target < comfort:
        _log(window, f"参数栏拉宽到 {target} px（再宽会缩小中央图）")
    return target


def _restore_param_dock_width(window) -> None:
    """退出校准/掩膜：参数坞宽度还原到进入前那一条。

    要在坞还露着时调用：QDockWidget 隐藏后 resizeDocks 不生效
    （2026-11-14 实测），所以进出函数里都先还原宽度、再按意图收坞。
    """
    was = getattr(window, "_task_dock_w_before", None)
    window._task_dock_w_before = None
    dock = getattr(window, "param_dock", None)
    if was is None or was <= 0 or dock is None:
        return
    if dock.isFloating():
        dock.resize(was, dock.height())
    else:
        window.resizeDocks([dock], [was], Qt.Horizontal)
