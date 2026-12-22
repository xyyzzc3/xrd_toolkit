"""参数坞「1D」页：页面指路灰字、1D 显示参数、数据参数复位、出图按钮。

2026-10-22 从 builder.py 的 _build_param_dock 原样搬出（只改结构，不动逻辑）。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
    QSizePolicy, QSpinBox, QTableWidget, QTabWidget, QVBoxLayout)

from xrd_toolkit.gui.fit_view import (
    FIT_COLUMNS, clear_fit_results, copy_fit_table, delete_fit_rows,
    fit_selected_jointly, fit_selected_peaks, install_fit_view,
    selected_peak_rows)
from xrd_toolkit.gui.panel_state import _apply_auto_ylim, _log, set_geometry
from xrd_toolkit.gui.state.processing import _collect_geometry
from xrd_toolkit.services.integrator import geometry_tth_range
from xrd_toolkit.gui.panel_widgets import _WrappedLabel
from xrd_toolkit.gui.param_dock.widgets import (
    _toggle_section, add_caption, add_collapsible_hint, add_float,
    add_range, add_section_toggle)
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.polish import add_soft_shadow
from xrd_toolkit.gui.peak_view import (
    TABLE_COLUMNS, copy_peak_table, install_peak_view, zoom_to_peak)
from xrd_toolkit.gui.plot_views import (
    _apply_params, _plot_view, _refresh_1d_display)
from xrd_toolkit.gui.wh_view import (
    WH_INSTRUMENT_KEY, WH_SOURCE_CONSTANT, WH_SOURCE_KEY, WH_SOURCE_LAB6,
    copy_wh_result, dock_for_wh, refresh_wh, save_wh_plot, show_wh_dialog)


def build_1d_page(window, form_1d, btns_1d):
    # 标定几何那三行只读字段（像素尺寸/波长/分析用距离）撤了：它们的
    # 值改在坞顶"几何配置"那一行的悬停提示里看（用户 2026-09-26 定：
    # "只留能选的那一行，下面的灰色的变成鼠标长放显示"）。控件撤掉后
    # window.params 里不再有这三个键，快照也就不会再记它们——几何随
    # 快照回放一直是走 "config" 那条（见 _snapshot_params/_restore）。

    # 积分设置（2θ 范围 + 输出点数）搬去坞顶第三行：所有分析页共用，
    # 见 _build_param_dock 里 data_row 的说明（用户 2026-09-27）
    # 这一页因此只剩"出图"这件事——留一行可展开的说明（用户 2026-09-27
    # 让我按自己的想法收尾）：整页空白看着像没做完。2026-11-28 用户：
    # 4 行灰字太长，默认收起，点「说明」再看。
    add_collapsible_hint(
        form_1d,
        "2θ 范围与点数在参数面板顶部，改了按 [重算这张图]。外部 1D 文本"
        "曲线自带 2θ，顶部的范围/自动范围只对 2D 积分生效；物相/精修前"
        "在顶部「几何」选对应波长（普通 Cu 靶选 cu_lab_1d）。勾选超过 25 项"
        "只计算、不弹面板——结果都在文件栏「1D 产物」：双击看单张、右键"
        "整组打开")

    # ── 1D 显示（小节，2026-10-07 从「原图」页搬回本页）──
    # 它本来就是曲线图自己的显示参数，原图页改名后屋里只剩 2D/剖面/瀑布，
    # 这一节留在那儿名不对题（用户："搬回 1d"）。**同时改成即改即画**：
    # 原来要按 [应用显示设置]，而那个按钮住在「原图」页——搬过来就够不着
    # 了（这个应用反复在修的"够不着"病；对照 10-02 对比四参数、10-07 瀑布
    # 行距的同款处理）。作用域 = **编辑对象这一个面板**：显示参数每张图各
    # 记各的（10-02 起的规矩），不学 _refresh_compare 的"所有同类面板"——
    # 1D 面板可以同时开很多张，每张各有各的缩放/刻度。
    add_caption(form_1d, "1D 显示")
    log_y = QCheckBox("对数纵轴")
    log_y.setToolTip("对数刻度：强弱峰差几个数量级时弱峰也看得清（改完立刻重画）")
    window.params["对数纵轴"] = log_y
    form_1d.addRow(log_y)

    auto_y = QCheckBox("纵轴自动")
    auto_y.setChecked(True)
    auto_y.setToolTip("按曲线实际数值（含最高峰）自动确定纵轴区间")
    window.params["纵轴自动"] = auto_y
    form_1d.addRow(auto_y)

    add_range(window, form_1d, "纵轴下限", "纵轴上限", 0.0, 1e9, 1.0, 100000.0,
              label="纵轴范围", decimals=1,
              tooltip="取消自动后手填的纵轴区间（下限–上限）；改完立刻重画")

    def sync_ylim(checked):
        window.params["纵轴下限"].setEnabled(not checked)
        window.params["纵轴上限"].setEnabled(not checked)
        if checked:
            _apply_auto_ylim(window)   # 勾回自动：立刻按焦点图算并填回（同对比度套路）

    auto_y.toggled.connect(sync_ylim)
    sync_ylim(True)   # 初始状态：自动开 → 输入框置灰
    # 即改即画（先接 sync_ylim 再接它：连接按顺序触发，先填值后重画）
    log_y.toggled.connect(lambda _=False: _refresh_1d_display(window))
    auto_y.toggled.connect(lambda _=False: _refresh_1d_display(window))
    window.params["纵轴下限"].valueChanged.connect(
        lambda _v=0.0: _refresh_1d_display(window))
    window.params["纵轴上限"].valueChanged.connect(
        lambda _v=0.0: _refresh_1d_display(window))

    # 视图 2θ：只改“看图窗口”，不重算积分。默认跟随数据/积分范围；
    # 取消自动后可手填。跟顶部「2θ 范围」（积分范围）分开标注。
    auto_x = QCheckBox("视图 2θ 自动（只影响显示）")
    auto_x.setChecked(True)
    auto_x.setToolTip(
        "勾选 = 视图跟随数据/积分范围；取消后可手填视图窗口。"
        "这里只改显示，不重算积分；要改积分范围请用参数面板顶部那一行")
    window.params["1D 视图 2θ 自动"] = auto_x
    form_1d.addRow(auto_x)
    add_range(window, form_1d, "1D 视图 2θ 下限 (°)", "1D 视图 2θ 上限 (°)",
              0.0, 180.0, 1.0, 8.0, label="视图 2θ 范围", decimals=3,
              step=0.1,
              tooltip="只改显示窗口（不重算积分）；取消「视图 2θ 自动」后生效")
    xlo = window.params["1D 视图 2θ 下限 (°)"]
    xhi = window.params["1D 视图 2θ 上限 (°)"]

    def _write_view_range():
        dock = window.plot_docks.get(window.focus_panel)
        if dock is None:
            return
        if window.focus_panel.split("|", 1)[0] != "1D":
            return
        snap = dict(getattr(dock, "params_snapshot", None) or {})
        snap["1D 视图 2θ 下限 (°)"] = float(xlo.value())
        snap["1D 视图 2θ 上限 (°)"] = float(xhi.value())
        dock.params_snapshot = snap

    def sync_xlim(checked):
        xlo.setEnabled(not checked)
        xhi.setEnabled(not checked)
        if getattr(window, "_param_replaying", False):
            return
        dock = window.plot_docks.get(window.focus_panel)
        if checked and dock is not None:
            # 写 None 而不是删键：_panel_param 见到 None 才会真正回退到
            # 数据/积分范围；删键会让它从控件值兜底，把旧窗口又钉回去。
            snap = dict(getattr(dock, "params_snapshot", None) or {})
            snap["1D 视图 2θ 下限 (°)"] = None
            snap["1D 视图 2θ 上限 (°)"] = None
            dock.params_snapshot = snap
        elif not checked:
            _write_view_range()
        _refresh_1d_display(window)

    auto_x.toggled.connect(sync_xlim)
    sync_xlim(True)

    def _on_view_range_edited(_value=0.0):
        if auto_x.isChecked() or getattr(window, "_param_box_sync", False):
            return
        _write_view_range()
        _refresh_1d_display(window)

    xlo.valueChanged.connect(_on_view_range_edited)
    xhi.valueChanged.connect(_on_view_range_edited)

    # ── 数据与出图（2026-11-02 从页面底部搬上来）──
    # 操作习惯：勾文件 / 改 2θ → 出图 / 重算，都是"分析之前"的动作，
    # 放在 1D 显示之后、寻峰之前；页面底部不再有固定按钮栏（用户
    # 2026-11-02："留一个出图在 wh 不更奇怪吗"）。
    add_caption(form_1d, "数据与出图")
    # [恢复默认] + [应用] 并排：[恢复默认] 只把参数复位（几何回到
    # 当前配置条目、区间/点数回到初值），不计算；[应用] 才重算焦点视图
    def _scene_defaults():
        from xrd_toolkit.gui import ui_defaults
        from xrd_toolkit.presets import scene_defaults
        d = scene_defaults(ui_defaults.scene_of_window(window))
        return {
            "2θ 下限 (°)": float(d["angle_lo"]),
            "2θ 上限 (°)": float(d["angle_hi"]),
            "输出点数": int(d["points"]),
        }
    auto_range_chk = QCheckBox("自动范围（2D 宽角）")
    auto_range_chk.setChecked(True)
    auto_range_chk.setToolTip(
        "仅对 2D 图像积分生效：探测器覆盖上限 >20° 的宽角几何，积分前"
        "按几何自动选择 2θ 范围；窄角同步辐射（如 1–8°）保留预设"
        "范围；外部 1D 曲线自带 2θ，不适用此选项。可用下方 [2D 自动范围] "
        "手动填写一次。")
    window.params["自动范围（2D）"] = auto_range_chk
    # 和 2D 积分行并排贴在一起（见 builder 的 auto_range_row）：自动范围
    # 勾选后会覆盖手动 2θ，两者必须挨着才看得出是"二选一"。
    auto_row_lay = window.auto_range_row.layout()
    auto_row_lay.addWidget(auto_range_chk, 1)

    btn_auto_range = QPushButton("2D 自动范围")
    btn_auto_range.setObjectName("auto_range_btn")
    btn_auto_range.setToolTip(
        "只对 2D 图像积分：按当前几何和焦点 2D 图的探测器尺寸，估算"
        "物理可测的 2θ 范围；只填上下限，不自动重算。外部 1D 文本曲线"
        "本身已有范围，不需要。")
    window.auto_range_btn = btn_auto_range

    def auto_range():
        shape = None
        key = getattr(window, "focus_panel", None)
        dock = getattr(window, "plot_docks", {}).get(key)
        img = getattr(dock, "last_image", None)
        if img is None:
            for candidate in getattr(window, "plot_docks", {}).values():
                img = getattr(candidate, "last_image", None)
                if img is not None:
                    break
        if img is not None:
            shape = getattr(img, "shape", None)
        if shape is None or len(shape) < 2:
            _log(window, "自动范围：先打开一张 2D 图（或手动填 2θ 上下限）")
            return
        geom = _collect_geometry(window)
        lo, hi = geometry_tth_range(
            shape, geom["pixel_size_m"], geom["wavelength_m"],
            geom["dist_m"], geom["poni1_m"], geom["poni2_m"],
            geom["rot1_deg"], geom["rot2_deg"])
        if hi <= 0:
            _log(window, "自动范围：当前几何算不出有效 2θ 范围")
            return
        lo = max(0.5, lo)
        hi = min(180.0, hi)
        window.params["2θ 下限 (°)"].setValue(lo)
        window.params["2θ 上限 (°)"].setValue(hi)
        _log(window, f"自动范围：按当前几何填 2θ {lo:.2f}–{hi:.2f}°"
                     "（可手动改；改完点 [重算这张图]）")

    btn_auto_range.clicked.connect(auto_range)
    auto_row_lay.addWidget(btn_auto_range)
    btn_reset_data = QPushButton("恢复默认")
    btn_reset_data.setObjectName("reset_data_btn")
    btn_reset_data.setToolTip("把上面三项数据参数复位成初值（几何回到当前配置"
                              "条目）——<b>只复位，不计算</b>，要算再点右边的"
                              " [重算这张图]")
    # 名字按"对谁、算什么"写（用户 2026-09-27："1d 的应用和出图有点歧义"）：
    # 这个按钮只作用于**编辑对象**那一张（见 _apply_params），与下面那个
    # 对一批勾选文件出图的按钮是两件事
    btn_apply = QPushButton("重算这张图")
    btn_apply.setObjectName("apply_btn")
    btn_apply.setToolTip("按参数面板顶部的 2θ 范围 / 点数重新积分，"
                         "并重画<b>编辑对象</b>那张图（不是一批）")
    btn_apply.clicked.connect(lambda: _apply_params(window))

    def reset_data():
        set_geometry(window, window.config_name)
        for name, value in _scene_defaults().items():
            window.params[name].setValue(value)
        _log(window, "数据参数已恢复当前几何默认（未计算，点 [重算这张图] 生效）")

    btn_reset_data.clicked.connect(reset_data)

    btn_col = QHBoxLayout()
    btn_col.setSpacing(4)
    # 通栏：[恢复默认] / [重算这张图]（[2D 自动范围] 已搬到上方 2D 积分行）
    btn_col.addWidget(btn_reset_data, 1)
    btn_col.addWidget(btn_apply, 1)
    form_1d.addRow(btn_col)
    # 本页产出：对勾选文件出 1D 图（常用循环不用切到「原图」页）
    btn_plot_1d = QPushButton("出图（尚未勾选）")
    btn_plot_1d.setObjectName("plot_1d_btn")
    theme.set_role(btn_plot_1d, "primary")
    btn_plot_1d.setToolTip("对<b>文件栏里勾选</b>的条目出 1D 图（勾了多少项，"
                           "按钮上就写着多少）：勾原始文件 = 现场积分；"
                           "勾产物条目 = 直接读那一份，不重算")
    window.plot_1d_btn = btn_plot_1d   # 登记按钮（测试用）
    # 兼容别名（2026-10-07 类型行拆分）：view_buttons["1D"] 从此指向这颗
    # 按钮——1D 的出图入口就在「1D」页，其它视图名（对比/热图）同理见下。
    window.view_buttons["1D"] = btn_plot_1d
    btn_plot_1d.clicked.connect(lambda: _plot_view(window, "1D"))
    form_1d.addRow(btn_plot_1d)

    # ── 寻峰（2026-10-23；2026-10-24 去按钮、标签避让）──
    # 只是显示：按面板快照里的参数在画出来的曲线上找峰、画标记、填峰表。
    # 默认关——不在别人图上冒标记；参数改了立刻重画（同「1D 显示」）。
    peak_toggle = add_section_toggle(
        form_1d, "自动找峰（峰位）",
        "点开展开：找峰参数、峰位标记与峰表。默认收起，页面先显示"
        "曲线和显示参数；找峰是「看峰在哪」的第一步，后面才是峰形拟合。")
    peak_rows = []
    peak_rows.append(add_float(window, form_1d, "寻峰显著度", 0.5, 50.0, 5.0,
              decimals=1, suffix=" σ", label="显著度", step=0.1,
              tooltip="噪声的倍数：越高越只留明显的峰（默认 5σ；滚轮/箭头每格 0.1）"))
    peak_rows.append(add_float(window, form_1d, "寻峰最小峰距 (°)", 0.0, 1.0, 0.008,
              decimals=4, suffix=" °", label="最小峰距", step=0.001,
              tooltip="两根峰之间至少隔多少度；靠得太近只留较高的一根"
                      "（滚轮/箭头每格 0.001°）"))
    peak_rows.append(add_float(window, form_1d, "寻峰最小 FWHM (°)", 0.0, 1.0, 0.0,
              decimals=4, suffix=" °", label="最小 FWHM", step=0.001,
              tooltip="只保留不窄于它的峰；0 = 不过滤（噪声尖通常很窄；"
                      "滚轮/箭头每格 0.001°）"))
    spin_max = QSpinBox()
    spin_max.setRange(1, 100)
    spin_max.setValue(20)
    spin_max.setToolTip("最多列出多少根峰（按高度取最强的）")
    window.params["寻峰最多根数"] = spin_max
    form_1d.addRow("最多根数", spin_max)
    peak_rows.append(spin_max)

    show_peaks = QCheckBox("在图上标出峰位并列出峰表")
    show_peaks.setToolTip("在曲线上绘制峰位短线与 2θ 标签，并在下方列出峰表"
                          "（按当前面板参数；勾选后即执行找峰）")
    window.params["显示峰位"] = show_peaks
    form_1d.addRow(show_peaks)
    peak_rows.append(show_peaks)
    for name in ("寻峰显著度", "寻峰最小峰距 (°)", "寻峰最小 FWHM (°)",
                 "寻峰最多根数"):
        window.params[name].valueChanged.connect(
            lambda _v=0.0: _refresh_1d_display(window))

    def _set_peak_section(visible):
        _toggle_section(form_1d, peak_toggle, peak_rows, visible)
        if not visible and show_peaks.isChecked():
            show_peaks.setChecked(False)     # 收起 = 关掉标记与峰表

    peak_toggle.toggled.connect(_set_peak_section)
    _set_peak_section(False)
    window.peak_section_toggle = peak_toggle

    def toggle_peaks(checked):
        if checked and not str(window.focus_panel or "").startswith("1D|"):
            _log(window, "寻峰：先点开一张 1D 图（或双击文件栏的「1D 产物」）")
        _refresh_1d_display(window)
        if not checked:
            return
        dock = window.plot_docks.get(window.focus_panel)
        if dock is None:
            return
        n = len(getattr(dock, "detected_peaks", None) or [])
        shown = int(getattr(dock, "labeled_peaks", n))
        factor = window.params["寻峰显著度"].value()
        distance = window.params["寻峰最小峰距 (°)"].value()
        extra = ("" if shown >= n
                 else f"；图上标了 {shown} 个，其余放大后补全")
        _log(window, f"寻峰：{n} 根（显著度 ≥{factor:g}σ，"
                     f"最小间距 {distance:g}°{extra}）")

    show_peaks.toggled.connect(toggle_peaks)

    # 峰表与拟合结果共用一块标签页区域（2026-10-30）：两张表竖着叠会
    # 把参数页越拉越长，而看峰表选中行和看拟合结果很少需要同时进行。
    # 没有峰时整块隐藏（页面不留一块空表）。
    peak_box = QFrame()
    peak_box.setObjectName("peak_section")
    peak_box.setFrameShape(QFrame.NoFrame)
    # 卡片式分组：浅底 + 细边 + 圆角；不再用横线（用户 2026-11-03：
    # “双横线分割改好看一点”）。横线只留给 add_caption 的小节标题。
    theme.style(
        peak_box,
        lambda t: (
            "QFrame#peak_section {"
            f" background: {theme.css_rgba(t['CARD_BG'], 0.70)};"
            f" border: 1px solid {theme.css_rgba(t['BORDER_STRONG'], 0.55)};"
            " border-radius: 8px; }"))
    add_soft_shadow(peak_box, blur=12, dy=2, alpha_light=26,
                    alpha_dark=62)
    peak_lay = QVBoxLayout(peak_box)
    peak_lay.setContentsMargins(8, 8, 8, 8)
    peak_lay.setSpacing(6)
    peak_tabs = QTabWidget()
    peak_tabs.setObjectName("peak_tabs")
    peak_tabs.setDocumentMode(True)
    peak_tabs.setMaximumWidth(320)
    peak_tabs.setMinimumHeight(90)
    peak_tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
    peak_table = QTableWidget(0, len(TABLE_COLUMNS))
    peak_table.setHorizontalHeaderLabels(list(TABLE_COLUMNS))
    peak_table.verticalHeader().setVisible(False)
    peak_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    peak_table.setSelectionBehavior(QAbstractItemView.SelectRows)
    peak_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    peak_table.setAlternatingRowColors(True)
    peak_table.setShowGrid(False)
    peak_table.setFrameShape(QFrame.NoFrame)
    peak_table.setMinimumHeight(60)
    # 窄坞里不许把参数栏撑宽：表格默认的 sizeHint 会随列头要宽度，
    # 全屏时坞变宽它也跟着铺满（用户 2026-10-24："全屏后峰表还是过宽"）。
    # 卡在卡片/表格 320 px，坞更宽时靠左留白；高度在 fill 时按行数定。
    peak_table.setMinimumSize(0, 0)
    peak_table.setMaximumWidth(320)
    peak_table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
    peak_table.horizontalHeader().setMinimumSectionSize(30)
    peak_box.setMinimumWidth(0)
    peak_box.setMaximumWidth(320)
    peak_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
    peak_table.verticalHeader().setDefaultSectionSize(22)
    # 三列平均分宽度（用户 2026-10-24："峰表三列平均分宽度吧"）
    peak_table.horizontalHeader().setSectionResizeMode(
        QHeaderView.Stretch)
    peak_table.setSortingEnabled(True)
    peak_table.sortItems(0, Qt.AscendingOrder)

    def _peak_menu(pos):
        menu = QMenu(peak_table)
        act_fit = menu.addAction("拟合选中（逐根）")
        act_joint = menu.addAction("联合拟合选中（重叠峰）")
        menu.addSeparator()
        act_sel = menu.addAction("复制选中行")
        act_all = menu.addAction("复制全部")
        chosen = menu.exec(peak_table.viewport().mapToGlobal(pos))
        if chosen is act_fit:
            fit_selected_peaks(window)
            return
        if chosen is act_joint:
            fit_selected_jointly(window)
            return
        if chosen is act_sel:
            n = copy_peak_table(window, True)
        elif chosen is act_all:
            n = copy_peak_table(window, False)
        else:
            return
        _log(window, f"已复制峰表 {n} 行" if n else "峰表没有可复制的行")

    peak_table.setContextMenuPolicy(Qt.CustomContextMenu)
    peak_table.customContextMenuRequested.connect(_peak_menu)
    peak_tabs.addTab(peak_table, "峰表")

    # ── 峰形拟合（2026-10-30）：峰表给峰位，这里逐个拟合 ─────────
    fit_title = QLabel("峰形拟合（峰高 / 半高宽）")
    theme.style(fit_title, "color: {SECTION_TEXT}; font-weight: 600;")
    shape_combo = QComboBox()
    for text, key in (("伪 Voigt", "pseudovoigt"),
                      ("高斯", "gaussian"),
                      ("洛伦兹", "lorentzian"),
                      ("分裂 Pearson VII", "split_pearson7")):
        shape_combo.addItem(text, key)
    half_spin = QDoubleSpinBox()
    half_spin.setRange(0.02, 1.5)
    half_spin.setDecimals(3)
    half_spin.setSingleStep(0.01)
    half_spin.setValue(0.12)
    half_spin.setSuffix(" °")
    bg_combo = QComboBox()
    for text, key in (("线性", "linear"), ("无", "none"),
                      ("二次", "quadratic")):
        bg_combo.addItem(text, key)
    k2_chk = QCheckBox("Kα2 双线（实验室靶）")
    k2_chk.setToolTip(
        "实验室靶（Cu/Co/Mo/Cr/Fe/Ni/Ag）数据请勾选：按当前几何靶材的 "
        "Kα1/Kα2 间距叠加一个 Kα2 分量（比例 0.5），峰心/峰宽报告 Kα1；"
        "同步辐射或没有靶材信息的自定义 λ 请勿勾选。")
    all_chk = QCheckBox("叠加全部拟合")
    btn_select_all = QPushButton("全选")
    btn_select_all.setToolTip(
        "选中峰表里全部峰；再点 [拟合选中] = 原来的全部拟合")
    btn_fit_sel = QPushButton("拟合选中")
    theme.set_role(btn_fit_sel, "primary")
    btn_fit_sel.setToolTip(
        "对峰表里选中的峰逐根拟合（Ctrl/Cmd 多选；其余结果保留）")
    btn_clear_fit = QPushButton("清除")
    btn_clear_fit.setToolTip("清空这张图的全部拟合结果与 W-H")
    window.params["拟合线型"] = shape_combo
    window.params["拟合半窗 (°)"] = half_spin
    window.params["拟合背景"] = bg_combo
    window.params["拟合Kα2"] = k2_chk
    window.params["拟合全部叠加"] = all_chk

    fit_row1 = QHBoxLayout()
    fit_row1.setContentsMargins(0, 0, 0, 0)
    fit_row1.addWidget(QLabel("线型"))
    fit_row1.addWidget(shape_combo, 1)
    fit_row1.addWidget(QLabel("半窗"))
    fit_row1.addWidget(half_spin)
    fit_row2 = QHBoxLayout()
    fit_row2.setContentsMargins(0, 0, 0, 0)
    fit_row2.addWidget(QLabel("背景"))
    fit_row2.addWidget(bg_combo, 1)
    fit_row2.addWidget(k2_chk)
    fit_row2.addWidget(all_chk)
    fit_row3 = QHBoxLayout()
    fit_row3.setContentsMargins(0, 0, 0, 0)
    fit_row3.setSpacing(4)
    fit_row3.addWidget(btn_select_all, 1)
    fit_row3.addWidget(btn_fit_sel, 1)
    fit_row3.addWidget(btn_clear_fit, 1)

    fit_table = QTableWidget(0, len(FIT_COLUMNS))
    fit_table.setHorizontalHeaderLabels(list(FIT_COLUMNS))
    for col, tip in enumerate((
            "勾选：参与 W-H", "峰位 2θ（度）", "半高宽 FWHM（度）",
            "峰面积", "该峰的加权残差 Rwp（%）")):
        header_item = fit_table.horizontalHeaderItem(col)
        if header_item is not None:
            header_item.setToolTip(tip)
    fit_table.verticalHeader().setVisible(False)
    fit_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    fit_table.setSelectionBehavior(QAbstractItemView.SelectRows)
    fit_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    fit_table.setAlternatingRowColors(True)
    fit_table.setShowGrid(False)
    fit_table.setFrameShape(QFrame.NoFrame)
    fit_table.setMinimumHeight(50)
    fit_table.setMinimumSize(0, 0)
    fit_table.setMaximumWidth(320)
    fit_table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
    fit_table.horizontalHeader().setMinimumSectionSize(24)
    fit_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    fit_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
    fit_table.setColumnWidth(0, 36)
    fit_table.verticalHeader().setDefaultSectionSize(22)
    fit_table.setVisible(False)
    window.fit_table = fit_table
    window.select_all_peaks_btn = btn_select_all
    window.fit_selected_btn = btn_fit_sel
    window.clear_fit_btn = btn_clear_fit
    # 拟合结果住进第二个标签页：没有结果时标签置灰，有结果时自动切过去
    peak_tabs.addTab(fit_table, "拟合结果")
    peak_tabs.setTabEnabled(1, False)
    window.peak_tabs = peak_tabs

    def _fit_item_changed(item):
        if item.column() != 0:
            return
        entry = item.data(Qt.UserRole + 1)
        if entry is None:
            return
        entry.wh = item.checkState() == Qt.Checked
        refresh_wh(window, dock_for_wh(window))

    fit_table.itemChanged.connect(_fit_item_changed)

    peak_lay.addSpacing(8)
    peak_lay.addWidget(fit_title)
    peak_lay.addLayout(fit_row1)
    peak_lay.addLayout(fit_row2)
    peak_lay.addLayout(fit_row3)

    # ── Williamson–Hall（2026-10-30）：单峰拟合结果的数字块 ──
    # 跟着 fit_results 自动重算（见 wh_view.refresh_wh）。仪器展宽两种：
    # 常数 FWHM，或 [精修] 工作台存下的 LaB₆ 基线（按角度逐峰算，
    # 2026-10-31）；基线缺失/波长不符时自动退回常数并写明原因。
    # 2026-11-03：W-H 独立成常显卡片，不再被 peak_box 的“没峰就整块
    # 隐藏”带走；空态给三步引导，[去寻峰] 直接把用户带到第一步。
    wh_toggle = add_section_toggle(
        form_1d, "Williamson–Hall（晶粒尺寸 / 应变）",
        "点开展开：由已拟合的峰算晶粒尺寸 D 与微应变 ε。"
        "至少需要 3 根已拟合的峰。")
    wh_card = QFrame()
    wh_card.setObjectName("wh_section")
    theme.style(
        wh_card,
        lambda t: (
            "QFrame#wh_section {"
            f" background: {theme.css_rgba(t['CARD_BG'], 0.70)};"
            f" border: 1px solid {theme.css_rgba(t['BORDER_STRONG'], 0.55)};"
            " border-radius: 8px; }"))
    add_soft_shadow(wh_card, blur=12, dy=2, alpha_light=26,
                    alpha_dark=62)
    wh_lay = QVBoxLayout(wh_card)
    wh_lay.setContentsMargins(8, 8, 8, 8)
    wh_lay.setSpacing(5)
    wh_title = QLabel("Williamson–Hall")
    theme.style(wh_title, "color: {SECTION_TEXT}; font-weight: 600;")
    wh_instr = QDoubleSpinBox()
    wh_instr.setRange(0.0, 1.0)
    wh_instr.setDecimals(3)
    wh_instr.setSingleStep(0.005)
    wh_instr.setValue(0.0)
    wh_instr.setSuffix(" °")
    wh_instr.setToolTip("仪器展宽的常数近似；0 = 不扣。要按角度变化请用"
                        "命令行的 LaB₆ 标样")
    window.params[WH_INSTRUMENT_KEY] = wh_instr
    wh_source = QComboBox()
    wh_source.addItem("常数 FWHM", WH_SOURCE_CONSTANT)
    wh_source.addItem("标样基线", WH_SOURCE_LAB6)
    wh_source.setToolTip(
        "常数：所有峰扣同一个 FWHM；标样基线：用 [精修] 工作台保存的"
        " zero/U/V/W/X/Y 按角度逐峰算（与命令行 --instrument-from 同一套算法）")
    window.params[WH_SOURCE_KEY] = wh_source
    window.wh_source_combo = wh_source
    wh_row = QHBoxLayout()
    wh_row.setContentsMargins(0, 0, 0, 0)
    wh_row.setSpacing(4)
    wh_row.addWidget(QLabel("仪器"))
    wh_row.addWidget(wh_source, 1)
    wh_instr_row = QHBoxLayout()
    wh_instr_row.setContentsMargins(0, 0, 0, 0)
    wh_instr_row.setSpacing(4)
    wh_instr_row.addWidget(QLabel("常数 FWHM"))
    wh_instr_row.addWidget(wh_instr, 1)
    wh_d_label = QLabel("D = —")
    wh_e_label = QLabel("ε = —")
    wh_d_label.setStyleSheet("font-weight: 600;")
    wh_e_label.setStyleSheet("font-weight: 600;")
    wh_vals = QHBoxLayout()
    wh_vals.setContentsMargins(0, 0, 0, 0)
    wh_vals.addWidget(wh_d_label, 1)
    wh_vals.addWidget(wh_e_label, 1)
    # 2026-11-14：自动换行 + 按实际宽度撑高（长警告/仪器说明曾把最后一行裁掉）
    wh_scherrer = _WrappedLabel("Scherrer：—")
    wh_scherrer.setToolTip(
        "用一样的勾选峰和仪器宽度逐峰算 D = Kλ/(β cosθ)（K=0.9）；"
        "只统计有限值，范围与中位便于和 W-H 结果对照")
    theme.hint(wh_scherrer)
    wh_note = _WrappedLabel("再拟合几根峰（至少 3 根）")
    theme.hint(wh_note)
    wh_view = QPushButton("查看 W-H 图")
    wh_view.setEnabled(False)
    wh_view.setToolTip("在窗口里看 W-H 图（参与/排除的点、拟合线、R²）")
    wh_view.clicked.connect(
        lambda: show_wh_dialog(window, dock_for_wh(window)))
    wh_save = QPushButton("保存 W-H 图…")
    theme.style_save_button(wh_save)
    wh_save.setEnabled(False)
    wh_save.clicked.connect(
        lambda: save_wh_plot(window, dock_for_wh(window)))
    wh_guide = QPushButton("去寻峰")
    wh_guide.setToolTip(
        "① 去寻峰 → ② 在峰表里选峰 → ③ [拟合选中]（至少 3 根才能算 W-H）")

    def _go_find_peaks():
        if not str(window.focus_panel or "").startswith("1D|"):
            _log(window, "W-H：先点开一张 1D 图（或双击文件栏的「1D 产物」）")
            return
        if not peak_toggle.isChecked():
            peak_toggle.setChecked(True)     # 先把找峰小节展开
        if not show_peaks.isChecked():
            show_peaks.setChecked(True)      # 触发寻峰并建峰表
        QApplication.processEvents()
        scroll = getattr(form_1d, "_scroll", None)
        if scroll is not None:
            scroll.ensureWidgetVisible(peak_box)
        peak_table.setFocus()
        _log(window, "W-H：已显示峰表；选峰 → [拟合选中]（至少 3 根）")

    wh_guide.clicked.connect(_go_find_peaks)
    window.wh_d_label = wh_d_label
    window.wh_e_label = wh_e_label
    window.wh_scherrer_label = wh_scherrer
    window.wh_note_label = wh_note
    window.wh_view_btn = wh_view
    window.wh_save_btn = wh_save
    window.wh_guide_btn = wh_guide
    def _wh_instrument_changed(_v=0.0):
        # 仪器值按面板各记各的：先写回焦点面板的快照，再重算 W-H。
        # 只连 refresh_wh 的话，_panel_param 会一直读到开图时快照里的
        # 旧值（0），旋钮看起来没反应。
        if getattr(window, "_param_replaying", False) \
                or getattr(window, "_param_box_sync", False):
            return
        dock = dock_for_wh(window)
        if dock is not None and getattr(dock, "params_snapshot", None) is not None:
            dock.params_snapshot[WH_INSTRUMENT_KEY] = float(wh_instr.value())
        refresh_wh(window, dock)

    def _wh_source_changed(_index=0):
        if getattr(window, "_param_replaying", False) \
                or getattr(window, "_param_box_sync", False):
            return
        dock = dock_for_wh(window)
        if dock is not None and getattr(dock, "params_snapshot", None) is not None:
            dock.params_snapshot[WH_SOURCE_KEY] = wh_source.currentData()
        refresh_wh(window, dock)

    wh_instr.valueChanged.connect(_wh_instrument_changed)
    wh_source.currentIndexChanged.connect(_wh_source_changed)
    wh_lay.addWidget(wh_title)
    wh_lay.addLayout(wh_row)
    wh_lay.addLayout(wh_instr_row)
    wh_lay.addLayout(wh_vals)
    wh_lay.addWidget(wh_scherrer)
    wh_lay.addWidget(wh_note)
    wh_lay.addWidget(wh_guide)
    wh_btns = QHBoxLayout()
    wh_btns.setContentsMargins(0, 0, 0, 0)
    wh_btns.setSpacing(4)
    wh_btns.addWidget(wh_view, 1)
    wh_btns.addWidget(wh_save, 1)
    wh_lay.addLayout(wh_btns)
    form_1d.addRow(wh_card)

    def _set_wh_section(visible):
        _toggle_section(form_1d, wh_toggle, [wh_card], visible)

    wh_toggle.toggled.connect(_set_wh_section)
    _set_wh_section(False)
    window.wh_section_toggle = wh_toggle

    # 标签页放最后并吃掉剩余高度：拟合按钮留在上方，不会被表格挤到
    # 滚动区外面（2026-10-30 实测：先放表格时 [拟合全部] 要滚动才看得见）。
    peak_lay.addWidget(peak_tabs, 1)

    def _fit_settings_changed(*_):
        # 回放快照/程序回填不算用户改参数（同 _refresh_1d_display 的守卫）
        if getattr(window, "_param_replaying", False) \
                or getattr(window, "_param_box_sync", False):
            return
        clear_fit_results(window)
        _refresh_1d_display(window)

    shape_combo.currentIndexChanged.connect(_fit_settings_changed)
    half_spin.valueChanged.connect(_fit_settings_changed)
    bg_combo.currentIndexChanged.connect(_fit_settings_changed)
    all_chk.toggled.connect(lambda _=False: _refresh_1d_display(window))
    btn_select_all.clicked.connect(peak_table.selectAll)
    btn_fit_sel.clicked.connect(lambda: fit_selected_peaks(window))
    btn_clear_fit.clicked.connect(
        lambda: (clear_fit_results(window), _refresh_1d_display(window)))
    fit_table.itemSelectionChanged.connect(
        lambda: _refresh_1d_display(window))

    def _sync_fit_button():
        n = len(selected_peak_rows(window))
        btn_fit_sel.setEnabled(n > 0)
        btn_fit_sel.setToolTip(
            f"对选中的 {n} 根峰拟合" if n
            else "先在峰表里选一行（Ctrl/Cmd 多选）")

    peak_table.itemSelectionChanged.connect(_sync_fit_button)
    _sync_fit_button()

    def _fit_menu(pos):
        menu = QMenu(fit_table)
        act_del = menu.addAction("删除选中拟合")
        menu.addSeparator()
        act_sel = menu.addAction("复制选中行")
        act_all = menu.addAction("复制全部")
        menu.addSeparator()
        act_wh = menu.addAction("复制 W-H 结果")
        chosen = menu.exec(fit_table.viewport().mapToGlobal(pos))
        if chosen is act_del:
            delete_fit_rows(window)
            return
        if chosen is act_wh:
            copy_wh_result(window, dock_for_wh(window))
            return
        if chosen is act_sel:
            n = copy_fit_table(window, True)
        elif chosen is act_all:
            n = copy_fit_table(window, False)
        else:
            return
        _log(window, f"已复制拟合结果 {n} 行" if n
                     else "拟合结果没有可复制的行")

    fit_table.setContextMenuPolicy(Qt.CustomContextMenu)
    fit_table.customContextMenuRequested.connect(_fit_menu)
    peak_box.setVisible(False)
    window.peak_box = peak_box
    window.peak_table = peak_table
    # 峰表直接接在「寻峰并显示峰位」下面：表单结束就是它，不另起一层；
    # 放在滚动内容的竖直布局里（stretch=1），拿走页面剩下的高度。
    outer = getattr(form_1d, "_outer_layout", None)
    host = getattr(form_1d, "_host_widget", None)
    if outer is not None:
        outer.addWidget(peak_box, 1)
        def _update_peak_stretch(visible):
            if host is not None:
                outer.setStretch(outer.indexOf(host), 0 if visible else 1)
            idx = outer.indexOf(peak_box)
            if idx >= 0:
                outer.setStretch(idx, 1 if visible else 0)
        _update_peak_stretch(False)
        window._peak_table_stretch = _update_peak_stretch
    else:                              # 防御：旧布局退回表单行
        form_1d.addRow(peak_box)
    peak_table.cellDoubleClicked.connect(
        lambda row, _col: zoom_to_peak(window, row))
    install_peak_view(window)
    install_fit_view(window)      # 焦点切换时刷拟合结果表（接在峰表钩子后）

    # 页面底部固定栏留空：三个按钮已搬到「1D 显示」和「寻峰」之间
    # （2026-11-02 用户拍板；原固定栏设计见 make_page() 的说明）。
