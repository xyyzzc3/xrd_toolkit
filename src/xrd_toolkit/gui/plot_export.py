"""导出：1D 数据（txt/chi + 全部数据总表）+ 图片（PNG/TIF/PDF/SVG）。

从 app.py 与 plot_views.py 拆出来（纯搬迁）：这一块是"把算好的东西
写出去"——只读面板缓存（dock.last_tth / last_intensity）与处理设置
（背景扣除 / 平滑 / 裁剪），不改任何计算状态。数据源统一走
_checked_1d_results：勾选文件的 1D 曲线（没算过的会提示先出图），
处理链按需求叠加（导出原始还是处理后的由弹窗决定；设置开着但实际
没做成的照实写 Raw，见该函数）。

目录结构与文件格式（2026-10-02 定，2026-10-23 加自定义名；规范见
docs/UI_COPY.zh-CN.md「导出文件规范」）：单个数据集 = 光一个文件；
两个及以上 = 一个以导出名命名的文件夹（里面 `名称_全部数据.csv` +
txt/ 子目录）。导出名默认 = 数据类型-样品-时间，弹窗里可自定义；
旧格式 `导出_时间戳_{内容标签}/` 只在没给名字时兜底。写文件的格式与
写法全部在 services/export（唯一出处，CLI 共用）；本模块只管交互
（弹窗、勾选、网格不一致的三选）与目录布局。
"""
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSpinBox,
    QVBoxLayout, QWidget)

from xrd_toolkit import paths
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui import dialog_style, theme
from xrd_toolkit.gui.panel_state import (_content, _log, _proc_curve,
                                            _proc_settings)
from xrd_toolkit.services import export as data_export
from xrd_toolkit.services import masked2d, process, stage_cache


# 「去画图继续编辑」的返回哨兵：调用方见到它就知道弹窗已转去工作台，
# 不再继续选文件名/保存（也不用假装是“取消”）。
GO_EDIT = object()


def _ask_save_options(window: QMainWindow, *, on_edit=None,
                      size_note: str = ""):
    """保存图片选项弹窗：分辨率 dpi + 格式（PNG/TIF/PDF/SVG）。

    返回 {"dpi": int, "fmt": "png"|"tif"|"pdf"|"svg"} / None / GO_EDIT。
    None = 取消（整个保存流程中止，不继续弹文件名框）；GO_EDIT = 用户点了
    左下角 [去画图继续编辑]（若提供 on_edit 回调，已调用它）。fmt 既是
    currentData 也是扩展名，文件名框的过滤器与自动补后缀都从它来。
    默认 = **PDF（矢量，论文格式）**，2026-11-17 用户："所有导出的图
    默认都是论文格式"；位图仍默认 300 dpi（印刷起步值），图大了再往上加。
    PDF/SVG 是矢量图：曲线和文字不糊、能再编辑，dpi 只影响图里内嵌的
    位图（如 2D 衍射图）；PDF 字体按 TrueType 嵌入（见 app.py 的
    pdf.fonttype=42），投稿系统不会因为 Type 3 字体退稿。
    """
    dlg = QDialog(window)
    dialog_style.prepare_dialog(dlg, title="保存图片选项", modal=True,
                                min_width=340)
    lay = QFormLayout(dlg)
    dpi_spin = QSpinBox()
    dpi_spin.setObjectName("save_dpi_spin")
    dpi_spin.setRange(72, 1200)
    dpi_spin.setValue(300)
    dpi_spin.setToolTip("位图（PNG/TIF）的分辨率；PDF/SVG 只影响"
                        "内嵌位图，矢量部分不受影响")
    lay.addRow("分辨率 (dpi)", dpi_spin)
    fmt_combo = QComboBox()
    fmt_combo.setObjectName("save_fmt_combo")
    fmt_combo.addItem("PNG（通用，文件小）", "png")
    fmt_combo.addItem("TIF（无损，期刊常收）", "tif")
    fmt_combo.addItem("PDF（矢量，论文默认）", "pdf")
    fmt_combo.addItem("SVG（矢量，可进 Illustrator/Inkscape 再改）", "svg")
    fmt_combo.setCurrentIndex(2)          # 论文格式：矢量 PDF（2026-11-17）
    lay.addRow("格式", fmt_combo)
    if size_note:
        size_lbl = QLabel(str(size_note))
        size_lbl.setObjectName("save_size_note")
        lay.addRow("输出尺寸", size_lbl)
    tr_chk = QCheckBox("透明背景（适合 PNG / TIF 叠进 PPT / 海报）")
    tr_chk.setObjectName("save_transparent_chk")
    tr_chk.setChecked(False)
    tr_chk.setToolTip("默认论文白底；勾选后导出为透明背景（PNG/TIF 最常用，"
                      "PDF/SVG 也支持透明）")
    lay.addRow("背景", tr_chk)
    dlg._go_edit = False
    extras = ()
    if callable(on_edit):
        edit_btn = QPushButton("去画图继续编辑")
        edit_btn.setObjectName("save_go_edit_btn")
        edit_btn.setToolTip("不在这里保存：打开画图工作台，继续修改外观后再导出")
        theme.style_nav_button(edit_btn, "draw")
        edit_btn.setAutoDefault(False)
        edit_btn.setDefault(False)

        def _choose_edit():
            dlg._go_edit = True
            dlg.accept()

        edit_btn.clicked.connect(_choose_edit)
        extras = (edit_btn,)
    ok, _cancel = dialog_style.footer(dlg, lay, accept_text="确定",
                                      cancel_text="取消", extra_buttons=extras)
    ok.setObjectName("save_opt_ok_btn")
    if dlg.exec() != QDialog.Accepted:
        return None
    if getattr(dlg, "_go_edit", False):
        if callable(on_edit):
            on_edit()
        return GO_EDIT
    out = {"dpi": dpi_spin.value(), "fmt": fmt_combo.currentData()}
    if tr_chk.isChecked():
        out["transparent"] = True
    return out


def _resolution_note(options) -> str:
    """日志里的分辨率说明：位图写 dpi，矢量格式写「矢量」。"""
    if options["fmt"] in ("png", "tif"):
        return f"{options['dpi']} dpi"
    return "矢量"


def save_figure_with_options(window: QMainWindow, figure, stem: str,
                             *, title: str = "保存图片", default_dir=None,
                             on_edit=None, size_note: str = ""):
    """工作台里的单张画布：分辨率/格式弹窗 → 选文件名 → savefig。

    与图面板的 [保存图片…] 共用同一套格式（PNG/TIF/PDF/SVG）和默认
    300 dpi。工作台的画布不在 `plot_docks` 里，没有"已保存"记账，
    这里只把当前画面存对；返回保存路径（取消/失败/转去画图 = None）。
    `default_dir` = 文件名框的起始目录（如原位工作台的输出目录）；
    不给就用产物根目录。`on_edit` 提供时导出弹窗多一个
    [去画图继续编辑]（点了就调用它并中止保存）。
    """
    options = _ask_save_options(window, on_edit=on_edit,
                                size_note=size_note)
    if options is GO_EDIT or options is None:
        return None
    ext = options["fmt"]
    base = Path(default_dir) if default_dir is not None else paths.OUTPUTS_DIR
    start = dialog_style.last_dir("save_figure", base)
    default = str(start / f"{stem}.{ext}")
    name, _ = QFileDialog.getSaveFileName(
        window, title, default, f"{ext.upper()} 图片 (*.{ext})")
    if not name:
        return None
    dialog_style.remember_dir("save_figure", name)
    if not name.lower().endswith(f".{ext}"):
        name += f".{ext}"
    try:
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        from xrd_toolkit.simulation import plot_style
        extra = {"transparent": True} if options.get("transparent") else {}
        plot_style.savefig_paper(figure, name, dpi=options["dpi"], **extra)
    except OSError as err:
        _log(window, f"保存失败 {Path(name).name}（{err}）")
        return None
    _log(window, f"已保存 {Path(name).name}（{_resolution_note(options)}）")
    return Path(name)


def _save_figures(window: QMainWindow) -> bool:
    """[保存] 按钮与关窗询问共用：弹窗勾选要保存的图 → 选分辨率/格式
    （_ask_save_options，整批共用一份）→ 逐个选文件名存图。

    返回 False = 流程被取消（关窗时应留在程序里），True = 完成。
    有画布（figure）的面板才参与；未接线视图的占位面板（若有）不参与。
    """
    panels = [d for d in window.plot_docks.values()
              if getattr(_content(d), "figure", None) is not None]
    if not panels:
        _log(window, "没有可保存的图")
        return True
    chosen = _choose_panels(window, panels)
    if chosen is None:
        _log(window, "已取消保存")
        return False
    if not chosen:
        _log(window, "未勾选任何要保存的图")
        return False
    # 导出弹窗里的「去画图继续编辑」：优先打开当前焦点图，否则第一张选中的
    edit_key = None
    opener = getattr(window, "open_draw_workbench", None)
    if callable(opener):
        focus = getattr(window, "focus_panel", None)
        keys = [k for k, d in window.plot_docks.items()
                if any(d is c for c in chosen)]
        if focus in keys:
            edit_key = focus
        elif keys:
            edit_key = keys[0]
    on_edit = (lambda k=edit_key, op=opener: op(k)) if edit_key else None
    from xrd_toolkit.gui.plot.figure_style import page_size_note
    notes = {n for n in (page_size_note(d) for d in chosen) if n}
    size_note = next(iter(notes)) if len(notes) == 1 else ""
    options = _ask_save_options(window, on_edit=on_edit,
                                size_note=size_note)
    if options is GO_EDIT:
        return False
    if options is None:
        _log(window, "已取消保存")
        return False
    ext = options["fmt"]
    saved, skipped = 0, 0
    for dock in chosen:
        start = dialog_style.last_dir("save_figure", paths.OUTPUTS_DIR)
        default = str(start / f"{dock.windowTitle()}.{ext}")
        name, _ = QFileDialog.getSaveFileName(
            window, f"保存 {dock.windowTitle()}", default,
            f"{ext.upper()} 图片 (*.{ext})")
        if not name:
            skipped += 1   # 这张图用户没存：不算"保存完成"
            _log(window, f"已跳过保存 {dock.windowTitle()}")
            continue
        dialog_style.remember_dir("save_figure", name)
        if not name.lower().endswith(f".{ext}"):
            name += f".{ext}"
        try:
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            from xrd_toolkit.simulation import plot_style
            from xrd_toolkit.gui.plot.figure_style import page_size_context
            extra = {"transparent": True} if options.get("transparent") else {}
            with page_size_context(_content(dock).figure, dock):
                plot_style.savefig_paper(_content(dock).figure, name,
                                         dpi=options["dpi"], **extra)
        except OSError as err:
            _log(window, f"保存失败 {dock.windowTitle()} → {name}（{err}）")
            skipped += 1
            continue
        dock.figure_saved = True
        saved += 1
        _log(window, f"已保存 {dock.windowTitle()} → {name}"
                     f"（{_resolution_note(options)}）")
    if saved:
        _log(window, f"保存完成：{saved} 张图（{_resolution_note(options)}）")
    return skipped == 0


def _choose_panels(window: QMainWindow, panels) -> list:
    """弹窗勾选要保存的面板（默认全勾）；确定 = 勾选列表（可为空），
    取消 = None（与"确定但一张没勾"区分开）。"""
    dlg = QDialog(window)
    dialog_style.prepare_dialog(dlg, title="保存哪些图", modal=True,
                                min_width=320)
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel("勾选要保存的图："))
    lst = QListWidget()
    for d in panels:
        it = QListWidgetItem(d.windowTitle())
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked)   # 默认全勾
        lst.addItem(it)
    lay.addWidget(lst)
    dialog_style.footer(dlg, lay, accept_text="确定", cancel_text="取消")
    if dlg.exec() != QDialog.Accepted:
        return None
    return [panels[i] for i in range(lst.count())
            if lst.item(i).checkState() == Qt.Checked]


def _mask_desc(path) -> str:
    """掩膜 2D 源的文件头溯源：ASCII，例如 `sha 1a2b3c4d, 6561 px`。"""
    if not masked2d.is_manifest(path):
        return ""
    try:
        meta = masked2d.meta_of(path)
    except Exception:                                  # noqa: BLE001
        return ""
    return (f"sha {str(meta.get('mask_hash') or '')[:8]}, "
            f"{int(meta.get('masked_pixels') or 0)} px")


def _checked_1d_results(window: QMainWindow, want_bg: bool = False,
                        quiet: bool = False, sources=None) -> list:
    """收集勾选文件的 1D 积分结果，每条 7 元：

        (曲线名, tth, intensity, 处理链, 数据类别, 几何配置, mask 溯源)

    只认已经算好的 1D 面板缓存（last_tth / last_intensity），按文件
    列表顺序返回；勾选里没算过的文件跳过并记日志（提示先点 [1D]
    出图）。重复文件改名加入的条目按显示名找各自面板。

    want_bg=True 时跑整条处理链（背景 → 平滑 → 裁剪，锚点按文件路径取，
    与画图共用同一个 _proc_curve——导出与屏幕同一个口径）；全关时原样
    返回。第 4 项是链的一句话描述、第 5/6 项是文件头要写的类别与几何
    配置名——文件自己说清它是怎么来的（规范见 docs/UI_COPY.zh-CN.md）。
    判定"处理过没有"按链**实际做了的事**：真做了才叫"处理产物"、名字才带
    `_处理产物` 尾缀；没做成的（三项全关，或背景开着但没生效——「手动
    锚点」没点锚点、「空扫相减」没选空扫图）照实写 Raw + chain: none，
    并在日志里说一声——标成 Processed 是谎报。
    quiet=True 不记日志：导出要拿数量去填弹窗标题，之后再正式收一遍，
    两遍都记就会把"跳过 X"打两次。
    sources 给定一组来源（右键"导出这一条/这一组"那条路）时只处理这一组，
    不看勾选状态——右键导出不该悄悄改动用户的对号。
    """
    checked = (gui_sources.checked_sources(window) if sources is None
               else list(sources))
    if not checked:
        if not quiet:
            _log(window, "未勾选任何项")
        return []
    out = []
    for src in checked:
        path = str(src.path)
        display = src.display
        if not gui_sources.is_rawlike(src.kind):
            # 产物条目：直接导出那一份产物（已经是算好/扣好的曲线）
            got = gui_sources.load_product(src)
            if got is None:
                if not quiet:
                    _log(window, f"跳过 {display}：无法读取产物（文件可能已被删除）")
                continue
            # 名字带阶段后缀：同一张图的原始结果与处理结果各存一份，
            # 不重名、不互相覆盖（导出文件名 = 这个名字）
            tail = gui_sources.KIND_TAIL.get(src.kind, src.kind)
            meta = stage_cache.meta_by_key(src.kind, src.key)
            if src.kind == gui_sources.ONED:
                category = data_export.CATEGORY_ONED
            elif src.kind == gui_sources.CURVE:
                category = data_export.CATEGORY_RAW
            else:
                category = data_export.CATEGORY_PROCESSED
            out.append((f"{Path(path).stem}_{tail}", got[0], got[1],
                        meta.get("chain", ""), category, meta.get("config"),
                        _mask_desc(path)))
            continue
        for key in (f"1D|{path}", f"1D|{path}|{display}"):
            dock = window.plot_docks.get(key)
            if (dock is not None
                    and getattr(dock, "last_tth", None) is not None):
                tth, intensity = dock.last_tth, dock.last_intensity
                chain = ""
                category = data_export.CATEGORY_RAW
                stem = Path(path).stem
                # 几何配置名取这张图的参数快照（开图/重算时拍的），没有就省
                config = (getattr(dock, "params_snapshot", None) or {}).get(
                    "config")
                if want_bg:
                    settings = _proc_settings(window, dock, path)
                    mode = str(settings.get("mode") or "off")
                    tth, intensity, base = _proc_curve(window, dock, path, tth,
                                                       intensity)
                    # 判"真的处理了吗"看链**实际做了的事**，不看设置里写的
                    # 模式：「手动锚点」没点锚点、「空扫相减」没选空扫图时
                    # apply_chain 见 base=None 就原样返回——曲线一个点没动，
                    # 设置里模式却还开着（2026-10-03 实测：锚点 0 个时链描述
                    # 仍报 bg=anchor(n=0)）。拿设置当判据，没动过的数据会被
                    # 标成 Processed——谎报，用户会按那个名字当扣过的用。
                    # base=None = 背景那一步没发生 → 描述里按 off 写，
                    # 判定与文件头就都是照实的
                    bg_missing = base is None and mode != "off"
                    if base is None:
                        settings = {**settings, "mode": "off"}
                    chain = process.chain_desc(settings)
                    if not quiet and bg_missing:
                        why = {"anchor": "「手动锚点」模式但这条还没点锚点",
                               "blank": "「空扫相减」模式但还没选空扫图",
                               }.get(mode, "背景没有拟合出来")
                        _log(window, f"{display}：没扣背景（{why}），"
                                     + ("按原始值导出" if chain == "none"
                                        else "这条只做了平滑/裁剪"))
                    elif not quiet and chain == "none":
                        _log(window, f"{display}：三项都关着"
                                     f"（背景扣除/平滑/裁剪），按原始值导出")
                    if chain != "none":
                        # 链真的做了事才叫"处理产物"：上面的描述只写实际
                        # 发生的步骤，没做事就是 none——照实写 Raw + chain:
                        # none，名字也不加 _处理产物 尾缀
                        category = data_export.CATEGORY_PROCESSED
                        stem = (f"{stem}_"
                                f"{gui_sources.KIND_TAIL[gui_sources.BG]}")
                out.append((stem, tth, intensity, chain, category,
                            config, _mask_desc(path)))
                break
        else:   # for-else：两个键都没命中 = 这个文件还没有 1D 结果
            if not quiet:
                _log(window, f"跳过 {display}：还没有 1D 曲线"
                             f"（先点 [1D] 出图）")
    if not out and not quiet:
        _log(window, "没有可导出的 1D 曲线")
    return out


def _default_export_name(results) -> str:
    """按 数据类型-样品-时间 生成默认名（结果为空时返回空串）。"""
    if not results:
        return ""
    samples = [r[0] for r in results]
    return data_export.default_export_name(
        samples, data_export.category_tag(results))


def _export_base_name(window: QMainWindow, results, fields) -> str:
    """弹窗里的自定义名 → 清洗后的基名；留空/清空后用默认四段名。"""
    text = str(fields.get("name") or "").strip()
    if text:
        clean = data_export.safe_filename(text, fallback="")
        if clean:
            if clean != text:
                _log(window, f"名称里的非法字符已替换：{text} → {clean}")
            return clean
        _log(window, "名称清理后为空，改用自动名")
    base = _default_export_name(results)
    if base:
        _log(window, f"导出名：{base}")
    return base


def _build_export_dialog(window: QMainWindow, n_results: int, results=None):
    """导出设置弹窗：输出目录 + 名称 + 后缀（.txt/.chi）+ 全部数据总表开关。

    输出目录默认是项目根 outputs 的**完整绝对路径**（2026-10-02 起；
    以前是字面的 "outputs"，跟着进程工作目录跑，会写进意想不到的地方
    ——用户机器上就这么攒出过第二个 outputs）。单个数据集只出曲线文件，
    总表复选框禁用并说明原因。

    返回 dict（"dir"=Path / "suffix" / "csv"）或 None（取消）。测试
    可以 mock 本函数直接给 dict，也可以 patch QDialog.exec 走真实
    控件。"""
    dlg = QDialog(window)
    dialog_style.prepare_dialog(
        dlg, title=f"导出 1D 数据（{n_results} 个文件）", modal=True,
        min_width=440)
    lay = QFormLayout(dlg)
    dir_edit = QLineEdit(str(dialog_style.last_dir("export_1d",
                                                   paths.OUTPUTS_DIR)))
    dir_edit.setObjectName("export_dir_edit")
    browse = QPushButton("浏览…")
    browse.setObjectName("export_browse_btn")

    def pick_dir():
        folder = QFileDialog.getExistingDirectory(
            window, "选择输出目录", dir_edit.text())
        if folder:
            dir_edit.setText(folder)

    browse.clicked.connect(pick_dir)
    row = QWidget()
    row_lay = QHBoxLayout(row)
    row_lay.setContentsMargins(0, 0, 0, 0)
    row_lay.addWidget(dir_edit, 1)
    row_lay.addWidget(browse)
    lay.addRow("输出目录", row)

    # 名称（2026-10-23）：留空 = 数据类型-样品-时间；填了就用填的
    default_name = _default_export_name(results)
    name_edit = QLineEdit()
    name_edit.setObjectName("export_name_edit")
    name_edit.setPlaceholderText(default_name or "留空 = 自动命名")
    preview = QLabel()
    preview.setObjectName("export_name_preview")
    preview.setWordWrap(True)
    theme.hint(preview)

    def sync_name_preview(*_args):
        text = name_edit.text().strip()
        if not text:
            preview.setText(f"留空 = {default_name}" if default_name
                            else "留空 = 按导出内容自动命名")
            return
        clean = data_export.safe_filename(text, fallback="")
        if not clean:
            preview.setText("名称清理后为空，将改用自动名"
                            + (f"：{default_name}" if default_name else ""))
        elif clean != text:
            preview.setText(f"导出名：{clean}（非法字符已替换）")
        else:
            preview.setText(f"导出名：{clean}")

    name_edit.textChanged.connect(sync_name_preview)
    sync_name_preview()
    lay.addRow("名称", name_edit)
    lay.addRow("", preview)

    suffix_combo = QComboBox()
    suffix_combo.setObjectName("export_suffix_combo")
    suffix_combo.addItem(".txt（两列文本）", ".txt")
    suffix_combo.addItem(".chi（与 txt 同格式）", ".chi")
    lay.addRow("文件后缀", suffix_combo)
    csv_check = QCheckBox(f"同时生成全部数据总表（{data_export.CSV_NAME}）")
    csv_check.setObjectName("export_csv_check")
    csv_check.setChecked(True)   # 默认顺手出一张大集合
    if n_results == 1:
        # 单个数据集就光一个曲线文件（用户 2026-10-02 定）；禁用而不是
        # 藏起来——看得见才知道"为什么没有总表"
        csv_check.setChecked(False)
        csv_check.setEnabled(False)
        csv_check.setToolTip("单个数据集只导出曲线文件（txt / chi）；"
                             "两个及以上才生成全部数据总表")
    lay.addRow("", csv_check)
    # 处理链的成果要能带走：默认关 = 导原始曲线（数据出口不该被显示
    # 参数悄悄改变——这是显示层的约定）。名字必须写全三项：链跑的是
    # 背景 + 平滑 + 裁剪，只写"扣背景"会让开着平滑的人把平滑过的文件
    # 当没处理过的原始分辨率用（2026-10-03 讨论定）
    bg_check = QCheckBox("导出处理后的曲线（背景/平滑/裁剪）")
    bg_check.setObjectName("export_bg_check")
    bg_check.setChecked(False)
    bg_check.setToolTip("按「处理」页当前设置（背景扣除/平滑/裁剪）导出"
                        "处理后的曲线；只作用于勾选的「原始数据」，"
                        "「1D 产物」「处理产物」条目原样导出。不勾选则"
                        "导出原始积分结果。扣完可能出现负值（噪声地板），"
                        "这是正常的")
    lay.addRow("", bg_check)
    ok, _cancel = dialog_style.footer(dlg, lay, accept_text="导出",
                                      cancel_text="取消")
    ok.setObjectName("export_ok_btn")
    if dlg.exec() != QDialog.Accepted:
        return None
    chosen_dir = Path(dir_edit.text().strip() or str(paths.OUTPUTS_DIR))
    dialog_style.remember_dir("export_1d", chosen_dir)
    return {"dir": chosen_dir, "suffix": suffix_combo.currentData(),
            "csv": csv_check.isChecked(), "bg": bg_check.isChecked(),
            "name": name_edit.text().strip(), "default_name": default_name}


def _write_export(target: Path, tth, intensity, chain: str = "", *,
                  category: str = None, config: str = None,
                  now=None, mask: str = "") -> int:
    """写一条两列 1D 曲线（窄口；格式与写法全在 services/export）。

    保留这个名字：GUI 内部、测试与探针都从这条口走。类别没给就按链
    推断（none → Raw，否则 Processed）——只传链的老调用方也能工作。
    裁剪过的点不写行（写出去就是字面 nan，别的软件读不了），头里用
    cut 行写明删了多少点（用户 2026-09-25 定的"都存文件"）。
    """
    if category is None:
        category = (data_export.CATEGORY_RAW
                    if not chain or chain == "none"
                    else data_export.CATEGORY_PROCESSED)
    return data_export.write_curve(target, tth, intensity, category=category,
                                   chain=chain or "none", config=config,
                                   now=now, mask=mask)


def _ask_csv_range(window: QMainWindow) -> str:
    """2θ 网格不一致时问用户 CSV 怎么出；返回 "intersect"/"skip"/"cancel"。

    窗口从未显示过（测试等非交互场景）不弹框，直接按"跳过范围不同
    的文件"处理，免得模态对话框把测试挂死；真实使用中窗口显示过，
    正常弹框。
    """
    if not window.isVisible():
        return "skip"
    box = QMessageBox(window)
    box.setWindowTitle("2θ 网格不一致")
    box.setText("这批文件的 2θ 网格不一致，请选择全部数据总表的生成方式：")
    b_common = box.addButton("取公共交集（重插值）", QMessageBox.AcceptRole)
    b_skip = box.addButton("跳过 2θ 网格不同的文件", QMessageBox.RejectRole)
    box.addButton("取消", QMessageBox.DestructiveRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked is b_common:
        return "intersect"
    if clicked is b_skip:
        return "skip"
    return "cancel"


def _write_csv_summary(window: QMainWindow, results,
                       target_dir: Path, filename: str = None) -> None:
    """把一批 1D 结果汇总成一张全部数据总表（第一列 2θ，其后每文件一列强度）。

    所有结果的 2θ 网格一致（同 npt 同范围）时直接按列拼；网格不一致时
    弹窗问用户（取公共交集重插值 / 跳过范围不同的文件 / 取消）。重插值
    = 公共区间内按最大点数均匀取样，原数据 np.interp 上去。

    写盘交给 services/export.write_csv（唯一格式出处）：每列一行来源
    明细、BOM、空单元格——裁剪过的点在表里**留空**，不写 0（0 会被
    当成真实强度参与后面的计算，空白才是"这里没有数据"的诚实表示）。
    """
    results = [data_export.normalize_row(r) for r in results]
    grids = [r[1] for r in results]
    ref = grids[0]
    same_grid = all(len(g) == len(ref) and np.allclose(g, ref, atol=1e-9)
                    for g in grids[1:])
    if not same_grid:
        choice = _ask_csv_range(window)
        if choice == "cancel":
            _log(window, "已取消全部数据总表")
            return
        if choice == "intersect":
            lo = max(g.min() for g in grids)
            hi = min(g.max() for g in grids)
            npt = max(len(g) for g in grids)
            common = np.linspace(lo, hi, npt)
            results = [(stem, common, np.interp(common, tth, intensity),
                        chain, category, config, mask)
                       for stem, tth, intensity, chain, category, config,
                       mask in results]
            _log(window, f"全部数据总表取公共交集 2θ {lo:.3f}–{hi:.3f}°"
                         f"（重插值到 {npt} 点）")
        else:   # "skip"：只保留与第一个文件同网格的
            kept = [r for r in results
                    if len(r[1]) == len(ref) and np.allclose(r[1], ref,
                                                             atol=1e-9)]
            if not kept:
                _log(window, "全部数据总表已取消：没有 2θ 网格一致的文件")
                return
            _log(window, f"全部数据总表跳过 {len(results) - len(kept)} 个"
                         f" 2θ 网格不同的文件")
            results = kept
    target = Path(target_dir) / (filename or data_export.CSV_NAME)
    try:
        data_export.write_csv(target, results)
    except OSError as err:
        _log(window, f"全部数据总表写入失败（{err}）")
        return
    cut_cols = [r[0] for r in results if not np.isfinite(
        np.asarray(r[2], dtype=float)).all()]
    _log(window, f"已生成全部数据总表（{len(results)} 列） → {target}"
                 + (f"（{len(cut_cols)} 列有裁剪区，空单元格表示无数据）"
                    if cut_cols else ""))


def _run_export(window: QMainWindow, sources=None) -> None:
    """[导出数据]：勾选文件（或指定的一组来源）的 1D 结果批量写文件。

    目录结构（2026-10-02 定，2026-10-23 加自定义名；规范见
    docs/UI_COPY.zh-CN.md）：单个数据集 = 光一个文件；两个及以上 = 一个
    以导出名命名的文件夹（里面 `名称_全部数据.csv` + txt/ 子目录）。
    导出名默认 = 数据类型-样品-时间，弹窗里可自定义。**任何一份
    已存在的曲线文件都不覆盖**——同名就顺延 _2 并把新名字记进日志（同一条
    曲线两套参数各导一次，两份都要在）。文件格式与 CLI 同源
    （services/export 唯一出处）；右键"导出这一条/这一组"走 sources
    那条路，同一套布局。单个文件写盘失败只记日志、不中断批处理；
    没算过 1D 的文件跳过并提示先点 [1D] 出图。
    """
    # 先数一遍（确定"扣不扣背景"要等弹窗，但弹窗标题要个数量）——这一遍
    # 静默：否则"跳过 X：还没有 1D 结果"会在下面第二遍里再打一次
    preview = _checked_1d_results(window, quiet=True, sources=sources)
    n = len(preview)
    if not n:
        # 让跳过/空结果的原因照常记进日志
        _checked_1d_results(window, sources=sources)
        return
    fields = _build_export_dialog(window, n, preview)
    if fields is None:
        _log(window, "已取消导出")
        return
    want_bg = bool(fields.get("bg"))
    results = _checked_1d_results(window, want_bg=want_bg, sources=sources)
    if not results:
        return
    if want_bg:
        # 不报具体模式：处理是**按面板快照**算的（每张图各记各的），
        # 而此处读到的控件值只反映当前编辑对象
        _log(window, "导出：按各面板自己的处理设置（背景/平滑/裁剪）")
    outdir, suffix = fields["dir"], fields["suffix"]
    base_name = _export_base_name(window, results, fields)
    if len(results) == 1 and base_name.lower().endswith(suffix.lower()):
        base_name = base_name[:-len(suffix)]      # 用户自己带了后缀
    if not base_name:
        base_name = _default_export_name(results) or "export"
    started = time.perf_counter()
    if len(results) == 1:
        # 单个数据集：光一个文件，不包文件夹
        txt_dir = target_dir = outdir
        landing = outdir / f"{base_name}{suffix}"
    else:
        # 文件夹名 = 自定义名或四段默认名（旧格式只在无名字时兜底）
        target_dir = data_export.batch_dir(outdir, name=base_name)
        txt_dir = target_dir / data_export.TXT_DIR_NAME
        landing = target_dir
    _log(window, f"开始导出：{len(results)} 个文件 → {landing}")
    ok = dropped = 0
    for stem, tth, intensity, chain, category, config, mask in results:
        # 单条导出用导出名；批量里每条保留自己的曲线名（否则同名相撞）
        name = base_name if len(results) == 1 else stem
        target = data_export.unique_path(txt_dir / f"{name}{suffix}")
        if target.name != f"{name}{suffix}":
            # 不覆盖已有文件：同一条曲线用两套参数各导一次时，两份都要留下
            _log(window, f"{stem}{suffix} 已存在，这一份存为 {target.name}")
        if not np.isfinite(np.asarray(intensity, dtype=float)).all():
            dropped += 1
        try:
            _write_export(target, tth, intensity, chain, category=category,
                          config=config, mask=mask)
        except OSError as err:
            _log(window, f"导出失败 {stem}（{err}）")
            continue
        ok += 1
        _log(window, f"已导出 {stem} → {target}")
    if dropped:
        _log(window, f"提示：{dropped} 个文件的裁剪区间没有写进文件"
                     f"（文件头注明删了多少点），空值行不写入文件")
    if ok:
        _log(window, f"导出完成：{ok} 个文件，用时 "
                     f"{time.perf_counter() - started:.1f} 秒 → {landing}")
    # 单个数据集不出总表（用户 2026-10-02 定；弹窗里也禁用并说明了）
    if fields.get("csv") and len(results) > 1:
        _write_csv_summary(window, results, target_dir,
                           filename=data_export.summary_filename(base_name))
