"""Customize 自绘轴属性对话框（替换 mpl 自带子图配置器）。

mpl 自带的 Qt 图选项编辑器是英文技术术语（Left/Bottom/hspace/
wspace/Export values），hspace/wspace 对单图无用、字段还挤——
自绘版只留单图面板真正用得上的：标题 / X 轴标签 / Y 轴标签 /
纵轴刻度（线性/对数）/ 图边距（左/下/右/上）。表单标签左对齐
（macOS 风格默认把表单整块水平居中，真机探针实测后显式设左）、
按节分组、[恢复默认][取消][应用] 按钮行。

"用户改的归用户"保护记账：这里改的标题/轴标签/刻度/曲线样式，
重画一律不覆盖——见 plot_views 的 _snapshot_canvas /
_apply_text_guards / _settle_scale。边距改过 = 摘掉 tight
layout 引擎（fig.set_layout_engine(None)），否则每次 draw
引擎都把用户边距算回去。
"""
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QLineEdit, QMainWindow, QPushButton,
    QScrollArea, QVBoxLayout, QWidget)

from xrd_toolkit.gui import dialog_style
from xrd_toolkit.gui.panel_state import (
    PLOT_CMAP_CHOICES, _content, _DISPLAY_DEFAULTS, _family_label,
    _GRADIENT_FAMILY_ORDER, _log, _normalize_palette, _panel_param,
    _set_widget_value)

# 各视图画布上坐标轴的属性名（plot_views 的 builder 按视图挂其一）
_AXES_ATTRS = ("axes_1d", "axes_2d", "axes_profile", "axes_waterfall",
               "axes_heat")

# 各视图的默认外观（Customize [恢复默认] 与 plot_views 的
# _apply_text_guards 共用；未知视图 = 1D 积分图默认）
_VIEW_DEFAULTS = {
    "2D": ("{display}: diffraction image", "Horizontal (px)",
           "Vertical (px)"),
    "剖面": ("{display}: line profile", "Distance from center (px)",
             "Intensity (a.u.)"),
    "瀑布": ("{display}: 36-sector waterfall", "2θ (°)",
             "Azimuthal sector (χ)"),
    "热图": ("{display}: intensity heatmap", "2θ (°)", "Sample"),
}


def _clean_panel_title(view: str, display: str) -> str:
    """把窗口标题改成图内英文标题（图内文字一律英文/已够短）。"""
    text = str(display or "").strip()
    if view == "对比":
        if text.startswith("对比_"):
            text = text[3:]
        m = re.search(r"等\s*(\d+)\s*个文件", text)
        if m:
            return f"XRD comparison · {int(m.group(1))} patterns"
        text = (text.replace("_与_", " vs ")
                .replace("（", " (")
                .replace("）", ")")
                .replace("原始 ", "raw ")
                .replace("处理后 ", "processed ")
                .replace("处理产物", "processed")
                .replace("1D 产物", "1D products")
                .replace(" ｜ ", " | "))
        return f"XRD comparison · {text}" if text else "XRD comparison"
    if view == "热图":
        if text.startswith("热图_"):
            text = text[3:]
        text = text.replace(" 个文件", " files")
        return f"Intensity heatmap · {text}" if text else "Intensity heatmap"
    return ""


def _default_texts(view: str, display: str) -> tuple:
    """该视图的默认 (标题, x 轴标签, y 轴标签)。"""
    title, xlabel, ylabel = _VIEW_DEFAULTS.get(view, (
        "{display}: full azimuthal integration", "2θ (°)",
        "Intensity (a.u.)"))
    if view in ("对比", "热图"):
        cleaned = _clean_panel_title(view, display)
        if cleaned:
            return cleaned, xlabel, ylabel
    return title.format(display=display), xlabel, ylabel


def _open_customize_dialog(window: QMainWindow, key: str) -> None:
    """Customize 按钮：自绘轴属性对话框（替换 mpl 自带子图配置器）。

    内容 = 标题 / X 轴标签 / Y 轴标签 / 纵轴刻度（线性/对数）/
    图边距（左/下/右/上）——单图面板真正用得上的字段。mpl 自带
    的是英文技术术语（Left/Bottom/hspace/wspace/Export values），
    hspace/wspace 对单图无用，字段还挤；自绘版：表单标签左对齐、
    按节分组、[恢复默认][取消][应用] 按钮行（应用 = 生效并关闭，
    与"用户改的归用户"保护记账配套，见 _snapshot_canvas）。

    边距改动的坑：面板画布建在 tight_layout=True 的 Figure 上，
    布局引擎每次 draw 都会把 subplots_adjust 的边距算回去——应用
    时先把布局引擎摘掉（set_layout_engine(None)），边距由用户接管，
    不再被程序重排。标题/轴标签/刻度改了重画不覆盖：_apply_text_guards
    /_settle_scale 会认出"用户改过"（重画前快照与默认基准不符 =
    用户为准）。
    """
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    content = _content(dock)
    # 各视图画布属性名不同（axes_1d/axes_2d/…），统一按注册表取
    # 第一个挂上的坐标轴
    ax = next((getattr(content, name) for name in _AXES_ATTRS
               if hasattr(content, name)), None)
    fig = getattr(content, "figure", None)
    if ax is None or fig is None:
        return   # 占位面板还没有图
    dlg = _build_customize_dialog(window, dock, ax, fig)
    if dlg.exec() != QDialog.Accepted:
        return   # 取消：图保持原样
    _apply_customize(window, dock, ax, fig, dlg)


def _build_customize_dialog(window: QMainWindow, dock, ax, fig) -> QDialog:
    """搭 Customize 对话框并预填当前轴状态（供 _open_customize_dialog
    与测试复用：测试可直改 _fields 再走 _apply_customize）。"""
    dlg = QDialog(window)
    dialog_style.prepare_dialog(dlg, title=f"外观：{dock.panel_display}",
                                modal=True, min_width=460)
    root = QVBoxLayout(dlg)
    # 内容区套滚动区（2026-10-08 用户："有时包含图例，但是会看不全，添加
    # 滚动轮"）：原起因是对比面板的「逐曲线颜色」是每曲线一行、勾 81 条
    # 就是 81 行，对话框撑出屏幕连 [应用] 都点不到。2026-10-13 逐曲线
    # 色块退休（改成「渐变色系」单选），滚动区**留着兜底**——小屏幕上
    # 内容仍然可能高过视口。滚动区高度按屏幕可用高度封顶；按钮行钉在
    # 滚动区**外面**，永远够得着。
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    body = QWidget()
    body_lay = QVBoxLayout(body)
    body_lay.setContentsMargins(0, 0, 2, 0)
    scroll.setWidget(body)
    screen = window.screen()
    if screen is not None:
        scroll.setMaximumHeight(
            int(screen.availableGeometry().height() * 0.7))
    root.addWidget(scroll, 1)
    # 表单统一左对齐（用户点名要的）：macOS 风格默认把表单内容
    # 整块水平居中（真机探针实测 formAlignment = AlignHCenter），
    # 标签/输入框全停在对话框中间——formAlignment 显式设左，标签
    # 列和输入框整块贴左；标签文本自身也设左对齐
    label_align = Qt.AlignLeft | Qt.AlignVCenter
    form_align = Qt.AlignLeft | Qt.AlignTop

    text_box = QGroupBox("标题与轴标签")
    text_form = QFormLayout(text_box)
    text_form.setLabelAlignment(label_align)
    text_form.setFormAlignment(form_align)
    title = QLineEdit(ax.get_title())
    title.setMinimumWidth(240)   # 标题输入框加长（列宽跟随变宽）
    xlabel = QLineEdit(ax.get_xlabel())
    ylabel = QLineEdit(ax.get_ylabel())
    text_form.addRow("标题", title)
    text_form.addRow("X 轴标签", xlabel)
    text_form.addRow("Y 轴标签", ylabel)
    body_lay.addWidget(text_box)

    scale_box = QGroupBox("纵轴刻度")
    scale_form = QFormLayout(scale_box)
    scale_form.setLabelAlignment(label_align)
    scale_form.setFormAlignment(form_align)
    scale = QComboBox()
    scale.addItem("线性", "linear")
    scale.addItem("对数", "log")
    cur_scale = ax.get_yscale()
    idx = scale.findData(cur_scale)
    scale.setCurrentIndex(idx if idx >= 0 else 0)
    scale_form.addRow("刻度", scale)
    body_lay.addWidget(scale_box)

    # 2D 色图（只对 2D 面板出现）：用户 2026-09-27"二维图颜色，customize里"
    cmap = None
    if dock.panel_key.split("|", 1)[0] == "2D":
        cmap_box = QGroupBox("色图")
        cmap_form = QFormLayout(cmap_box)
        cmap_form.setLabelAlignment(label_align)
        cmap_form.setFormAlignment(form_align)
        cmap = QComboBox()
        for data in PLOT_CMAP_CHOICES:
            cmap.addItem(data, data)
        cur = _normalize_palette(
            _panel_param(window, dock, "2D 色图", "magma"))
        idx = cmap.findData(cur)
        cmap.setCurrentIndex(idx if idx >= 0 else 0)
        cmap_form.addRow("色图", cmap)
        body_lay.addWidget(cmap_box)

    margin_box = QGroupBox("图边距")
    margin_form = QFormLayout(margin_box)
    margin_form.setLabelAlignment(label_align)
    margin_form.setFormAlignment(form_align)

    def _spin(value):
        s = QDoubleSpinBox()
        s.setRange(0.0, 1.0)   # 边距 = 占图宽的分数；tight layout 会算出
        # 0.96 这类大值，上限设 1 才装得下
        s.setDecimals(3)
        s.setSingleStep(0.005)
        s.setKeyboardTracking(False)
        s.setValue(value)
        return s

    sp = fig.subplotpars
    fields = {
        "left": _spin(sp.left), "bottom": _spin(sp.bottom),
        "right": _spin(sp.right), "top": _spin(sp.top),
    }
    margin_form.addRow("左边距", fields["left"])
    margin_form.addRow("下边距", fields["bottom"])
    margin_form.addRow("右边距", fields["right"])
    margin_form.addRow("上边距", fields["top"])
    body_lay.addWidget(margin_box)

    # 对比面板专属：渐变色系（2026-10-13 用户："对比图的颜色改为一种
    # 颜色的渐变过程，用户在 customize 里面可以自行选择……只留渐变顺序，
    # 颜色这种选项"——原来这里"逐条换色"，用户反馈"不是每个数据都能改
    # 颜色，非常无效"，整段换成色系单选；参数坞那个下拉是同一参数，
    # 两处改的是同一件事）。暂存进 dlg._fields，点 [应用] 才写回 dock
    # （取消 = 图保持原样，与其余字段同规矩）。
    view = dock.panel_key.split("|", 1)[0]
    family = None
    scale_note = None
    scale_pos = None
    if view == "对比" and getattr(dock, "compare_files", None):
        color_box = QGroupBox("渐变色系")
        color_form = QFormLayout(color_box)
        color_form.setLabelAlignment(label_align)
        color_form.setFormAlignment(form_align)
        family = QComboBox()
        family.setObjectName("gradient_family_combo")
        for name in _GRADIENT_FAMILY_ORDER:
            family.addItem(_family_label(name), name)
        cur = _normalize_palette(
            _panel_param(window, dock, "渐变色系", "蓝"))
        idx = family.findData(cur)
        family.setCurrentIndex(idx if idx >= 0 else 0)
        family.setToolTip("对比曲线按文件名尾号渐变：单色系由深到浅（编号"
                          "最小的最深、最大的最浅）；彩虹是顺序色（深紫→黄），"
                          "不循环；经典色是色盲友好的八色固定配色；固定浅色"
                          "色板含 浅色淡粉紫 / 柔雾六色 / 冰蓝薄荷 / 浅蓝柔粉 /"
                          " 晴空淡紫 多套可选；超过色数在柔和浅/深档位间轮换")
        color_form.addRow("色系", family)
        # 色标说明（2026-10-15 用户："自行更改描述方式"，紧跟着"现在的
        # 描述也不准确"——顺序口径当天晚些裁定为"文件名尾号"）：
        # 色标旁那行小字的文字，按图记进快照（同标题的机制），点
        # [应用] 才写回；清空 = 不画这行字（两端短名保留）。
        note = QLineEdit()
        note.setObjectName("color_scale_note_edit")
        note.setText(_panel_param(window, dock, "色标说明",
                                  _DISPLAY_DEFAULTS["色标说明"]))
        note.setToolTip("画在色标旁边的那行说明文字；清空 = 不画这行"
                        "（两端的短名保留）")
        color_form.addRow("色标说明", note)
        scale_note = note
        # 色标位置（2026-10-16 用户："实现色标仅保留横向以及可以选择
        # 放在图的哪个角落"——同日的横竖二选在发版前退休，固定横版；
        # 默认角当天再由用户改为"右上"，列表也按默认角打头放：
        # 上一行右→左、下一行右→左）。
        corner = QComboBox()
        corner.setObjectName("color_scale_pos_combo")
        for label, value in (("右上（默认）", "右上"), ("左上", "左上"),
                             ("右下", "右下"), ("左下", "左下")):
            corner.addItem(label, value)
        cur_pos = _panel_param(window, dock, "色标位置",
                               _DISPLAY_DEFAULTS["色标位置"])
        pidx = corner.findData(cur_pos)
        corner.setCurrentIndex(pidx if pidx >= 0 else 0)
        corner.setToolTip("色标卡片放在图的哪个角落（固定横版）；"
                          "默认右上")
        color_form.addRow("色标位置", corner)
        scale_pos = corner
        body_lay.addWidget(color_box)

    reset = QPushButton("恢复默认")
    reset.clicked.connect(lambda: _reset_customize_fields(dock, dlg._fields))
    dialog_style.footer(dlg, root, accept_text="应用", cancel_text="取消",
                        extra_buttons=(reset,))

    dlg._fields = {"title": title, "xlabel": xlabel, "ylabel": ylabel,
                   "scale": scale, **fields}
    if cmap is not None:
        dlg._fields["cmap"] = cmap
    if family is not None:
        dlg._fields["family"] = family
    if scale_note is not None:
        dlg._fields["scale_note"] = scale_note
    if scale_pos is not None:
        dlg._fields["scale_pos"] = scale_pos
    return dlg


def _reset_customize_fields(dock, fields) -> None:
    """[恢复默认]：各字段回到该面板视图的默认外观（1D/对比 = 积分
    图，2D/剖面/瀑布 = 各自默认；只改对话框里的值，点 [应用]
    才生效）。"""
    view = dock.panel_key.split("|", 1)[0]
    title, xlabel, ylabel = _default_texts(view, dock.panel_display)
    fields["title"].setText(title)
    fields["xlabel"].setText(xlabel)
    fields["ylabel"].setText(ylabel)
    fields["scale"].setCurrentIndex(fields["scale"].findData("linear"))
    for name, value in (("left", 0.125), ("bottom", 0.11),
                        ("right", 0.9), ("top", 0.88)):
        fields[name].setValue(value)
    if "scale_note" in fields:      # 对比面板才有（色标说明）
        fields["scale_note"].setText(_DISPLAY_DEFAULTS["色标说明"])
    if "scale_pos" in fields:       # 对比面板才有（色标位置）
        idx = fields["scale_pos"].findData(_DISPLAY_DEFAULTS["色标位置"])
        if idx >= 0:
            fields["scale_pos"].setCurrentIndex(idx)


def _apply_customize(window: QMainWindow, dock, ax, fig, dlg) -> None:
    """把对话框字段写进轴 + 画布重画（[应用] 或测试直调）。

    刻度换了自动纵轴就按新刻度重算（手动纵轴不动，由用户管）；
    边距应用前先把 tight layout 引擎摘掉，否则 draw 时布局引擎
    会把用户边距算回去（见 _open_customize_dialog 的 docstring）。
    """
    f = dlg._fields
    ax.set_title(f["title"].text())
    ax.set_xlabel(f["xlabel"].text())
    ax.set_ylabel(f["ylabel"].text())
    scale = f["scale"].currentData()
    if scale != ax.get_yscale():
        ax.set_yscale(scale)
        if _panel_param(window, dock, "纵轴自动", True):
            ax.relim()
            ax.autoscale_view(scaley=True)
    fig.set_layout_engine(None)   # 边距由用户接管：tight layout 退场
    fig.subplots_adjust(left=f["left"].value(), bottom=f["bottom"].value(),
                        right=f["right"].value(), top=f["top"].value())
    cmap = f.get("cmap")
    if cmap is not None and cmap.currentData() != _panel_param(
            window, dock, "2D 色图", "magma"):
        # 2D 色图：写进**面板快照**（每张图各记各的）再整幅重画。
        # 惰性导入防模块环（plot_views 反向 import 本模块）
        dock.params_snapshot["2D 色图"] = cmap.currentData()
        from xrd_toolkit.gui.plot_views import _draw_2d
        image = getattr(dock, "last_image", None)
        if image is not None:
            _draw_2d(window, dock, image)
    fam_box = f.get("family")
    note_edit = f.get("scale_note")
    pos_box = f.get("scale_pos")
    if fam_box is not None or note_edit is not None or pos_box is not None:
        # 渐变色系 + 色标说明 + 色标位置：点 [应用] 才写进**面板快照**
        # （每张图各记各的），任一变了整图重画一次（_redraw_compare 自带
        # 重画与记账；惰性导入防模块环——plot_views 反向 import 本模块）。
        # 色标说明空串 = 不画那行字（两端短名保留），照写。
        changed = False
        if fam_box is not None:
            fam = fam_box.currentData()
            if fam and fam != _panel_param(window, dock, "渐变色系", "蓝"):
                dock.params_snapshot["渐变色系"] = fam
                changed = True
                # 顺手把参数坞那把下拉刷成新值（编辑对象就是它时）——控件
                # 显示什么 = 图用什么，别让下拉留着旧色系误导人。色系
                # 2026-10-14 起不参与控件采集（见 _display_snapshot 的
                # 说明），这只是展示；挂回放旗标，免触发
                # _refresh_compare_family 重入
                if window.plot_docks.get(
                        getattr(window, "focus_panel", None)) is dock:
                    pbox = window.params.get("渐变色系")
                    if pbox is not None:
                        prev_rep = getattr(window, "_param_replaying", False)
                        window._param_replaying = True
                        try:
                            _set_widget_value(pbox, fam)
                        finally:
                            window._param_replaying = prev_rep
        if note_edit is not None:
            note = note_edit.text().strip()
            if note != _panel_param(window, dock, "色标说明",
                                    _DISPLAY_DEFAULTS["色标说明"]):
                dock.params_snapshot["色标说明"] = note
                changed = True
        if pos_box is not None:
            corner_val = pos_box.currentData()
            if corner_val and corner_val != _panel_param(
                    window, dock, "色标位置", _DISPLAY_DEFAULTS["色标位置"]):
                dock.params_snapshot["色标位置"] = corner_val
                changed = True
        if changed:
            from xrd_toolkit.gui.plot_compare import _redraw_compare
            _redraw_compare(window, dock.panel_key)
    _content(dock).draw()
    _log(window, f"已应用外观设置：{dock.windowTitle()}")
