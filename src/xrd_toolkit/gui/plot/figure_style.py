"""图的统一样式档案（画图工作台 P1，2026-12-27）。

画图工作台第一阶段只把原「外观」字段散存在面板快照/坐标轴里；这一层
把画布尺寸、字体、坐标轴刻度/范围、曲线线型/线宽/颜色/标记、图例、色标
标签收成一份 per-figure 的样式字典挂在 `dock.figure_style`（弹出/收回随
`_PANEL_ATTRS` 搬家）。绘制函数在画完数据后调用 `apply_plot_style` 套用；
工作台改样式时即时套到当前坐标轴，导出/预览按样式里的目标画布尺寸临时
缩放 figure（不改变屏幕画布尺寸）。

默认样式是空/跟随：没动过工作台样式的图，`apply_plot_style` 直接返回，
不改变任何旧行为。
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy

from xrd_toolkit.gui.plot.canvas import _data_lines

# 页面预设（宽度 cm；高度按当前 figure 宽高比推算，自定义可手动填）
PAGE_PRESETS = {
    "single": ("单栏 8.5 cm", 8.5),
    "double": ("双栏 17 cm", 17.0),
}
PAGE_UNIT_CM = 2.54          # 1 inch = 2.54 cm

LEGEND_LOCS = {
    "best": "自动（best）",
    "upper right": "右上",
    "upper left": "左上",
    "lower right": "右下",
    "lower left": "左下",
    "center right": "右侧居中",
}

LINE_STYLES = {
    "default": "默认",
    "-": "实线",
    "--": "虚线",
    ":": "点线",
    "-.": "点划线",
}
MARKERS = {
    "default": "默认",
    "none": "无",
    "o": "圆点",
    "s": "方块",
    "^": "上三角",
    "v": "下三角",
    "D": "菱形",
    "x": "叉号",
}


def default_style() -> dict:
    """返回全新一份默认样式（不要共享可变对象）。"""
    return {
        "page_preset": "window",     # window / single / double / custom
        "page_w_cm": None,
        "page_h_cm": None,
        "font_family": "",           # "" = 默认字体（沿用 rcParams）
        "title_size": 0.0,           # 0 = 默认
        "label_size": 0.0,
        "tick_size": 0.0,
        "legend_size": 0.0,
        "xlim": None,                # None = 自动/沿用数据窗口；[lo, hi] = 固定
        "ylim": None,
        "tick_direction": "default",  # default / out / in
        "minor_ticks": "default",     # default / on / off
        "grid": "default",            # default / on / off
        "spine_width": 0.0,
        "spine_top": False,         # 四边轴线显隐（顶刊风默认只留左/下）
        "spine_right": False,
        "spine_left": True,
        "spine_bottom": True,
        "series_bulk": {"lw": 0.0, "ls": "default", "marker": "default"},
        "series": {},                # base_label -> {color/lw/ls/marker/label}
        "legend_show": "auto",       # auto / on / off
        "legend_loc": "best",
        "legend_frame": False,       # 顶刊风默认无框图例
        "colorbar_label": None,      # None = 没改过；"" = 清空
        "ref_lines": [],             # [{"orientation": "v"/"h", "value",
                                     #   "label": "", "color": "", "ls": "--",
                                     #   "lw": 0.9}, ...]
        "texts": [],                 # [{"x", "y", "text", "color", "size"}, ...]
        "spans": [],                 # [{"orientation": "v"/"h", "lo", "hi",
                                     #   "color", "alpha"}, ...]
        "peak_label_mode": "off",    # off / theta / d / both（1D 峰位标注）
        "peak_label_overrides": {},  # 峰位 key（2θ 三位小数）→ {text, show}
        "hkl_labels": None,          # [{"x","label","show","phase"}]；None=自动
        "inset": None,               # 放大插图：{show,x0,x1,y0,y1,auto_y,pos,w,h}

        "top_d_axis": False,         # 1D 顶部 d 值副轴（Å）
        "x_ticks": None,             # 手填主刻度位置（数字列表）；None=自动
        "y_ticks": None,
        "x_tick_labels": None,       # 对应刻度文字（列表）；None/数量不符=默认数字
        "y_tick_labels": None,
        "colorbar_ticks": None,
        "colorbar_tick_labels": None,
        "arrows": [],                # [{"x0","y0","x1","y1","text","color"}]
        "boxes": [],                 # [{"x","y","w","h","text","color"}]
        # 文字类手工拖拽位置（点偏移 / 图例锚点 / 数据坐标）
        "title_offset": None,        # [dx_pt, dy_pt]
        "xlabel_offset": None,
        "ylabel_offset": None,
        "legend_anchor": None,       # [figure_fraction_x, figure_fraction_y]
        # 文字方向（度；None=默认朝向）：0 正常、180 反转、90/270 竖排
        "title_rotation": None,
        "xlabel_rotation": None,
        "ylabel_rotation": None,
        "peak_label_rotation": None,  # None=90（竖向）
        "hkl_label_rotation": None,   # None=90（竖向）
    }


def get_style(dock) -> dict:
    """取面板的样式档案（缺字段补默认值；不存在就建一份默认的）。"""
    style = getattr(dock, "figure_style", None)
    if not isinstance(style, dict):
        style = default_style()
        dock.figure_style = style
        return style
    base = default_style()
    for key, value in base.items():
        if key not in style or style[key] is None and key not in (
                "page_w_cm", "page_h_cm", "xlim", "ylim", "colorbar_label"):
            style[key] = value
    # 嵌套字典补齐（防旧样式缺键）
    bulk = style.get("series_bulk")
    if not isinstance(bulk, dict):
        bulk = base["series_bulk"]
        style["series_bulk"] = bulk
    else:
        for k, v in base["series_bulk"].items():
            bulk.setdefault(k, v)
    if not isinstance(style.get("series"), dict):
        style["series"] = {}
    return style


def style_is_default(style) -> bool:
    """当前样式是否完全等于默认（没改过任何项）。"""
    base = default_style()
    if not isinstance(style, dict):
        return True
    for key, value in base.items():
        if style.get(key) != value:
            return False
    return True


def reset_style(dock) -> None:
    """恢复默认样式（直接清掉属性，绘制函数就当没改过）。"""
    if hasattr(dock, "figure_style"):
        try:
            delattr(dock, "figure_style")
        except Exception:                          # noqa: BLE001
            pass


def page_size_inches(dock):
    """样式里显式指定的画布尺寸（英寸）；None = 跟随当前窗口画布。"""
    style = getattr(dock, "figure_style", None)
    if not isinstance(style, dict):
        return None
    w = style.get("page_w_cm")
    h = style.get("page_h_cm")
    try:
        w = float(w)
        h = float(h)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return w / PAGE_UNIT_CM, h / PAGE_UNIT_CM


def page_size_note(dock) -> str:
    """导出弹窗里显示的尺寸说明；没设过目标尺寸返回空串。"""
    size = page_size_inches(dock)
    if size is None:
        return ""
    return f"{size[0] * PAGE_UNIT_CM:.1f} × {size[1] * PAGE_UNIT_CM:.1f} cm"


def _set_fig_inches(fig, w: float, h: float) -> None:
    try:
        fig.set_size_inches(w, h, forward=False)
    except TypeError:                              # 老 matplotlib 无 forward
        fig.set_size_inches(w, h)


@contextmanager
def page_size_context(fig, dock):
    """预览/导出时按样式目标尺寸临时缩放 figure，退出时恢复。

    屏幕上的 Qt 画布尺寸与 figure 尺寸绑在一起；直接改会跳窗口。
    这里 forward=False 只改 figure 的英寸尺寸，savefig 用它出目标尺寸。
    """
    size = page_size_inches(dock) if dock is not None else None
    if size is None or fig is None:
        yield
        return
    old = tuple(fig.get_size_inches())
    try:
        _set_fig_inches(fig, size[0], size[1])
        yield
    finally:
        _set_fig_inches(fig, old[0], old[1])


def line_base_label(line, index: int = 0) -> str:
    """曲线的稳定身份（第一次套样式前的原始 label）。"""
    base = getattr(line, "_xrd_base_label", None)
    if base is None:
        base = str(line.get_label() or "")
        if base.startswith("_"):
            base = f"line:{index}"
        try:
            line._xrd_base_label = base
        except Exception:                          # noqa: BLE001
            pass
    return base


def clear_style_artists(dock) -> None:
    """移除样式档案画上的参考线/文字标注（重画/即时套用前调用）。"""
    fig = None
    try:
        from xrd_toolkit.gui.panel_state import _content
        fig = getattr(_content(dock), "figure", None)
    except Exception:                              # noqa: BLE001
        fig = None
    arts = list(getattr(dock, "_style_ann_artists", ()) or [])
    if fig is not None:
        arts += list(getattr(fig, "_xrd_style_ann_artists", ()) or [])
    seen = set()
    for art in arts:
        if id(art) in seen:
            continue
        seen.add(id(art))
        try:
            art.remove()
        except Exception:                          # noqa: BLE001
            pass
    dock._style_ann_artists = []
    if fig is not None:
        try:
            fig._xrd_style_ann_artists = []
        except Exception:                          # noqa: BLE001
            pass


def restore_base_line_props(ax) -> None:
    """把样式改过的曲线属性还原到样式套用前的基线（工作台恢复默认用）。"""
    for i, line in enumerate(_data_lines(ax)):
        if not hasattr(line, "_xrd_base_lw"):
            continue
        try:
            line.set_linewidth(line._xrd_base_lw)
            line.set_linestyle(line._xrd_base_ls)
            line.set_marker(line._xrd_base_marker)
            line.set_color(line._xrd_base_color)
            if getattr(line, "_xrd_base_text", None) is not None:
                line.set_label(line._xrd_base_text)
        except Exception:                          # noqa: BLE001
            pass


def _safe_font_size(value):
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _apply_fonts(ax, style: dict) -> None:
    family = str(style.get("font_family") or "")
    if family:
        fig = ax.figure
        for a in getattr(fig, "axes", ()):
            for text in (a.title, a.xaxis.label, a.yaxis.label, *a.texts):
                try:
                    text.set_fontfamily(family)
                except Exception:                  # noqa: BLE001
                    pass
            for tick in (a.get_xticklabels() + a.get_yticklabels()):
                try:
                    tick.set_fontfamily(family)
                except Exception:                  # noqa: BLE001
                    pass
            leg = a.get_legend()
            if leg is not None:
                for text in leg.get_texts():
                    try:
                        text.set_fontfamily(family)
                    except Exception:              # noqa: BLE001
                        pass
    title_size = _safe_font_size(style.get("title_size"))
    label_size = _safe_font_size(style.get("label_size"))
    tick_size = _safe_font_size(style.get("tick_size"))
    legend_size = _safe_font_size(style.get("legend_size"))
    if title_size is not None:
        ax.title.set_fontsize(title_size)
    if label_size is not None:
        ax.xaxis.label.set_fontsize(label_size)
        ax.yaxis.label.set_fontsize(label_size)
    if tick_size is not None:
        for tick in (ax.get_xticklabels() + ax.get_yticklabels()):
            tick.set_fontsize(tick_size)
    leg = ax.get_legend()
    if leg is not None and legend_size is not None:
        for text in leg.get_texts():
            text.set_fontsize(legend_size)


def _norm_rotation(value, default: float = 0.0) -> float:
    """把文字方向归一化到 0–360°；无效值回退到默认朝向。"""
    if value is None:
        return float(default) % 360.0
    try:
        return float(value) % 360.0
    except (TypeError, ValueError):
        return float(default) % 360.0


def _apply_text_offset(artist, offset, fig) -> None:
    """给标题/轴标签套手工点偏移（拖拽后位置可随重画保留）。"""
    if artist is None:
        return
    try:
        base = getattr(artist, "_xrd_base_transform", None)
        if base is None:
            base = artist.get_transform()
            artist._xrd_base_transform = base
        dx = dy = 0.0
        if isinstance(offset, (list, tuple)) and len(offset) == 2:
            try:
                dx, dy = float(offset[0]), float(offset[1])
            except (TypeError, ValueError):
                dx = dy = 0.0
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            artist.set_transform(base)
            return
        from matplotlib.transforms import offset_copy
        artist.set_transform(offset_copy(base, fig=fig, x=dx, y=dy,
                                         units="points"))
    except Exception:                              # noqa: BLE001
        pass


def apply_plot_style(window, dock, ax=None) -> bool:
    """把 dock.figure_style 套到当前坐标轴；返回是否真的改了东西。

    在每次绘制函数画完数据后调用（重画不丢样式）；画图工作台改控件时
    也直接调它做即时预览。只动显示层，不碰数据/快照参数。
    """
    style = getattr(dock, "figure_style", None)
    if not isinstance(style, dict):
        return False
    from xrd_toolkit.gui.panel_state import _AUX_GID_PREFIX, _content
    content = _content(dock)
    fig = getattr(content, "figure", None)
    if ax is None:
        for attr in ("axes_1d", "axes_2d", "axes_profile",
                     "axes_waterfall", "axes_heat"):
            ax = getattr(content, attr, None)
            if ax is not None:
                break
    if ax is None or fig is None:
        return False
    view = str(getattr(dock, "panel_key", "") or "").split("|", 1)[0]
    prev_limits = getattr(window, "_setting_limits", False)
    if window is not None:
        window._setting_limits = True
    clear_style_artists(dock)
    try:
        # 1) 坐标轴范围 / 刻度 / 网格 / 轴线粗细
        xr = style.get("xlim")
        if isinstance(xr, (list, tuple)) and len(xr) == 2:
            try:
                lo, hi = float(xr[0]), float(xr[1])
                if lo < hi:
                    ax.set_xlim(lo, hi)
            except (TypeError, ValueError):
                pass
        yr = style.get("ylim")
        if isinstance(yr, (list, tuple)) and len(yr) == 2:
            try:
                lo, hi = float(yr[0]), float(yr[1])
                if lo < hi:
                    if ax.get_yscale() == "log":
                        lo = max(lo, 1e-12)
                    if lo < hi:
                        ax.set_ylim(lo, hi)
            except (TypeError, ValueError):
                pass
        td = str(style.get("tick_direction") or "default")
        if td in ("in", "out"):
            ax.tick_params(axis="both", which="both", direction=td)
        mt = style.get("minor_ticks", "default")
        if mt is True or mt == "on":
            ax.minorticks_on()
        elif mt is False or mt == "off":
            ax.minorticks_off()
        grid = str(style.get("grid") or "default")
        if grid == "on":
            ax.grid(True, axis="both", color="#e8ecf1", linewidth=0.6,
                    linestyle="-", alpha=0.9)
            ax.set_axisbelow(True)
        elif grid == "off":
            ax.grid(False)
        sw = _safe_font_size(style.get("spine_width"))
        if sw is not None:
            for spine in ax.spines.values():
                spine.set_linewidth(sw)
        for side in ("left", "right", "top", "bottom"):
            try:
                ax.spines[side].set_visible(
                    bool(style.get(f"spine_{side}", True)))
            except Exception:                      # noqa: BLE001
                pass
        # 手填刻度位置 / 刻度文字（用户：图上所有数字都要可编辑）
        for axis_name, set_ticks, set_labels in (
                ("x", ax.set_xticks, ax.set_xticklabels),
                ("y", ax.set_yticks, ax.set_yticklabels)):
            vals = style.get(f"{axis_name}_ticks")
            good = []
            if isinstance(vals, (list, tuple)):
                for v in vals:
                    try:
                        fv = float(v)
                    except (TypeError, ValueError):
                        continue
                    if fv == fv:
                        good.append(fv)
            if good:
                try:
                    set_ticks(good)
                    labels = style.get(f"{axis_name}_tick_labels")
                    if (isinstance(labels, (list, tuple))
                            and len(labels) == len(good)):
                        set_labels([str(x) for x in labels])
                except Exception:                  # noqa: BLE001
                    pass

        # 2) 曲线样式（只对曲线类视图；2D/热图没有数据曲线）
        if view in ("1D", "对比", "剖面", "瀑布"):
            bulk = style.get("series_bulk") or {}
            overrides = style.get("series") or {}
            lines = _data_lines(ax)
            for i, ln in enumerate(lines):
                base = line_base_label(ln, i)
                if not hasattr(ln, "_xrd_base_lw"):
                    ln._xrd_base_lw = ln.get_linewidth()
                    ln._xrd_base_ls = ln.get_linestyle()
                    ln._xrd_base_marker = ln.get_marker()
                    ln._xrd_base_color = ln.get_color()
                    ln._xrd_base_text = base
                ov = overrides.get(base) if isinstance(
                    overrides, dict) else None
                if not isinstance(ov, dict):
                    ov = {}
                lw = ov.get("lw") if ov.get("lw") is not None else bulk.get("lw")
                ls = ov.get("ls") if ov.get("ls") not in (None, "default") \
                    else bulk.get("ls")
                mk = ov.get("marker") if ov.get("marker") not in (
                    None, "default") else bulk.get("marker")
                if isinstance(lw, (int, float)) and float(lw) > 0:
                    ln.set_linewidth(float(lw))
                else:
                    ln.set_linewidth(ln._xrd_base_lw)
                if ls and ls != "default":
                    ln.set_linestyle(ls)
                else:
                    ln.set_linestyle(ln._xrd_base_ls)
                if mk and mk != "default":
                    ln.set_marker("" if mk == "none" else mk)
                else:
                    ln.set_marker(ln._xrd_base_marker)
                color = ov.get("color") if isinstance(ov, dict) else ""
                if color:
                    try:
                        ln.set_color(str(color))
                    except Exception:              # noqa: BLE001
                        pass
                else:
                    try:
                        ln.set_color(ln._xrd_base_color)
                    except Exception:              # noqa: BLE001
                        pass
                label = ov.get("label") if isinstance(ov, dict) else ""
                if label:
                    ln.set_label(str(label))
                elif getattr(ln, "_xrd_base_text", None) is not None:
                    ln.set_label(ln._xrd_base_text)

        # 3) 图例：显示/隐藏/位置/边框（字号在字体段统一套）
        leg = ax.get_legend()
        legend_show = str(style.get("legend_show") or "auto")
        if legend_show == "off":
            if leg is not None:
                leg.remove()
                leg = None
        elif legend_show == "on" and leg is None:
            lines = _data_lines(ax)
            labels = []
            for i, ln in enumerate(lines):
                base = line_base_label(ln, i)
                if not base or base.startswith("line:"):
                    base = f"Curve {i + 1}"
                labels.append(base)
            if labels:
                leg = ax.legend(labels=labels)
        if leg is not None:
            loc = str(style.get("legend_loc") or "best")
            if loc in LEGEND_LOCS:
                try:
                    leg.set_loc(loc)
                except Exception:                  # noqa: BLE001
                    pass
            try:
                leg.set_frame_on(bool(style.get("legend_frame", False)))
            except Exception:                      # noqa: BLE001
                pass
            anchor = style.get("legend_anchor")
            if (isinstance(anchor, (list, tuple)) and len(anchor) == 2):
                try:
                    leg.set_loc("upper left")
                    leg.set_bbox_to_anchor(
                        (float(anchor[0]), float(anchor[1])),
                        transform=fig.transFigure)
                except Exception:                  # noqa: BLE001
                    pass
            # 自定义显示名已套到线上：同步进现有图例文字。图例条目与
            # 数据曲线同序时按序号映射（对比图例用的是剥前缀后的短名，
            # 不能直接拿长 label 去比）；不匹配时再退回 handle 标签匹配。
            overrides = style.get("series") or {}
            try:
                labels_now = [ln.get_label() for ln in _data_lines(ax)]
                texts = leg.get_texts()
                base_texts = getattr(leg, "_xrd_base_texts", None)
                if base_texts is None or len(base_texts) != len(texts):
                    base_texts = [t.get_text() for t in texts]
                    try:
                        leg._xrd_base_texts = base_texts
                    except Exception:              # noqa: BLE001
                        pass
                lines = _data_lines(ax)
                if len(lines) == len(texts):
                    for i, text in enumerate(texts):
                        base = line_base_label(lines[i], i)
                        ov = (overrides.get(base)
                              if isinstance(overrides, dict) else None)
                        custom = (str(ov.get("label"))
                                  if isinstance(ov, dict) and ov.get("label")
                                  else "")
                        text.set_text(custom or base_texts[i])
                elif isinstance(overrides, dict) and overrides:
                    for i, (ln, text) in enumerate(zip(lines, texts)):
                        ov = overrides.get(line_base_label(ln, i))
                        if isinstance(ov, dict) and ov.get("label"):
                            text.set_text(str(ov["label"]))
            except Exception:                      # noqa: BLE001
                pass

        # 4) 字体 / 字号（最后套，避免刻度/图例重建覆盖）
        _apply_fonts(ax, style)
        # 文字方向：标题/轴标签（None=原图默认：标题与 X 标签 0°、Y 标签 90°）
        try:
            for _artist, _key, _default in (
                    (ax.title, "title_rotation", 0.0),
                    (ax.xaxis.label, "xlabel_rotation", 0.0),
                    (ax.yaxis.label, "ylabel_rotation", 90.0)):
                if _artist is not None:
                    _rot = _norm_rotation(style.get(_key), _default)
                    _artist.set_rotation(_rot)
                    if _artist is ax.yaxis.label:
                        # 竖排反向 270° 时改用 top 对齐，仍落在刻度外侧不压刻度
                        _artist.set_verticalalignment(
                            "top" if abs(_rot - 270.0) < 1e-6 else "bottom")
        except Exception:                          # noqa: BLE001
            pass
        for _ok, _artist in (("title_offset", ax.title),
                             ("xlabel_offset", ax.xaxis.label),
                             ("ylabel_offset", ax.yaxis.label)):
            _apply_text_offset(_artist, style.get(_ok), fig)

        # 5) 色标标签 / 色标刻度（2D / 热图；文字为空时清空）
        cb_label = style.get("colorbar_label")
        cb_ticks = style.get("colorbar_ticks")
        cb_tick_labels = style.get("colorbar_tick_labels")
        for attr in ("_colorbar_2d", "_heat_colorbar"):
            cb = getattr(dock, attr, None)
            if cb is None:
                continue
            if cb_label is not None:
                try:
                    cb.set_label(str(cb_label))
                except Exception:                  # noqa: BLE001
                    pass
            if isinstance(cb_ticks, (list, tuple)) and cb_ticks:
                vals = []
                for v in cb_ticks:
                    try:
                        fv = float(v)
                    except (TypeError, ValueError):
                        continue
                    if fv == fv:
                        vals.append(fv)
                if vals:
                    try:
                        cb.set_ticks(vals)
                        if (isinstance(cb_tick_labels, (list, tuple))
                                and len(cb_tick_labels) == len(vals)):
                            cb.set_ticklabels(
                                [str(x) for x in cb_tick_labels])
                    except Exception:              # noqa: BLE001
                        pass
            label_size = _safe_font_size(style.get("label_size"))
            tick_size = _safe_font_size(style.get("tick_size"))
            if label_size is not None:
                try:
                    cb.ax.yaxis.label.set_fontsize(label_size)
                    cb.ax.xaxis.label.set_fontsize(label_size)
                except Exception:                  # noqa: BLE001
                    pass
            if tick_size is not None:
                for tick in (cb.ax.get_xticklabels()
                             + cb.ax.get_yticklabels()):
                    try:
                        tick.set_fontsize(tick_size)
                    except Exception:              # noqa: BLE001
                        pass
            family = str(style.get("font_family") or "")
            if family:
                for text in (cb.ax.yaxis.label, cb.ax.xaxis.label):
                    try:
                        text.set_fontfamily(family)
                    except Exception:              # noqa: BLE001
                        pass

        # 6) 阴影区间 / 参考线 / 文字 / 1D 峰位标注（样式档案的附加图元；
        #    挂 aux gid 不参与数据线快照/悬停/自动量程；重画先清再画）
        ann = []
        family = str(style.get("font_family") or "")
        # 6a-pre) 1D 顶部 d 值副轴（2θ ↔ d 通过当前几何波长换算）
        if view == "1D" and bool(style.get("top_d_axis", False)):
            wavelength_m = None
            try:
                from xrd_toolkit.gui.state.processing import _collect_geometry
                wavelength_m = float(
                    (_collect_geometry(window) or {}).get("wavelength_m"))
            except Exception:                      # noqa: BLE001
                try:
                    wavelength_m = float(window.config["geometry"][
                        "wavelength_m"])
                except Exception:                  # noqa: BLE001
                    wavelength_m = None
            if wavelength_m and wavelength_m > 0:
                lam_a = float(wavelength_m) * 1e10

                def _tth_to_d(tth, _lam=lam_a):
                    import numpy as _np
                    arr = _np.asarray(tth, dtype=float)
                    with _np.errstate(divide="ignore", invalid="ignore"):
                        return _lam / (2.0 * _np.sin(_np.radians(arr / 2.0)))

                def _d_to_tth(d, _lam=lam_a):
                    import numpy as _np
                    arr = _np.asarray(d, dtype=float)
                    ratio = _np.clip(_lam / (2.0 * _np.where(arr == 0,
                                                             _np.nan, arr)),
                                     -1.0, 1.0)
                    with _np.errstate(invalid="ignore"):
                        out = 2.0 * _np.degrees(_np.arcsin(ratio))
                    return _np.nan_to_num(out, nan=0.0)

                try:
                    sec = ax.secondary_xaxis(
                        "top", functions=(_tth_to_d, _d_to_tth))
                    try:
                        sec.set_gid(_AUX_GID_PREFIX + "style_top_d")
                    except Exception:              # noqa: BLE001
                        pass
                    label_size = _safe_font_size(style.get("label_size"))
                    tick_size = _safe_font_size(style.get("tick_size"))
                    sec.set_xlabel("d (Å)", fontsize=label_size or 8.0)
                    sec.tick_params(labelsize=tick_size or 7.0)
                    if family:
                        sec.xaxis.label.set_fontfamily(family)
                        for tick in (sec.get_xticklabels()
                                     + sec.get_yticklabels()):
                            try:
                                tick.set_fontfamily(family)
                            except Exception:      # noqa: BLE001
                                pass
                    ann.append(sec)
                except Exception:                  # noqa: BLE001
                    pass
        # 6a-0) 放大插图（1D/对比/剖面/瀑布：主轴里嵌局部放大区）
        inset = style.get("inset")
        if (view in ("1D", "对比", "剖面", "瀑布")
                and isinstance(inset, dict) and inset.get("show")):
            try:
                import numpy as _np
                from matplotlib.patches import Rectangle as _Rect
                ix0 = float(inset.get("x0"))
                ix1 = float(inset.get("x1"))
                if ix0 > ix1:
                    ix0, ix1 = ix1, ix0
                if ix1 <= ix0:
                    raise ValueError("bad inset x range")
                main_lines = []
                for _ln in _data_lines(ax):
                    xd = _np.asarray(_ln.get_xdata(), dtype=float)
                    yd = _np.asarray(_ln.get_ydata(), dtype=float)
                    if xd.size < 2 or yd.size != xd.size:
                        continue
                    mask = (_np.isfinite(xd) & _np.isfinite(yd)
                            & (xd >= ix0) & (xd <= ix1))
                    if mask.any():
                        main_lines.append((_ln, xd, yd, mask))
                if main_lines:
                    auto_y = bool(inset.get("auto_y", True))
                    iy0 = iy1 = None
                    if not auto_y:
                        try:
                            iy0 = float(inset.get("y0"))
                            iy1 = float(inset.get("y1"))
                            if iy0 > iy1:
                                iy0, iy1 = iy1, iy0
                            if iy1 <= iy0:
                                iy0 = iy1 = None
                        except (TypeError, ValueError):
                            iy0 = iy1 = None
                    if iy0 is None or iy1 is None:
                        ys = _np.concatenate(
                            [yd[mask] for _ln, _xd, yd, mask in main_lines])
                        if ys.size:
                            iy0, iy1 = float(ys.min()), float(ys.max())
                            pad = 0.06 * max(iy1 - iy0, 1e-9)
                            iy0 -= pad
                            iy1 += pad
                        else:
                            iy0, iy1 = ax.get_ylim()
                    pw = max(0.12, min(0.6, float(inset.get("w") or 0.32)))
                    ph = max(0.12, min(0.6, float(inset.get("h") or 0.32)))
                    pos = str(inset.get("pos") or "upper right")
                    mg = 0.045
                    if pos == "upper left":
                        jx, jy = mg, 1.0 - ph - mg
                    elif pos == "lower left":
                        jx, jy = mg, mg
                    elif pos == "lower right":
                        jx, jy = 1.0 - pw - mg, mg
                    else:
                        jx, jy = 1.0 - pw - mg, 1.0 - ph - mg
                    ins = ax.inset_axes([jx, jy, pw, ph])
                    for ln, xd, yd, mask in main_lines:
                        try:
                            ins.plot(
                                xd[mask], yd[mask],
                                color=ln.get_color(),
                                lw=max(0.8, float(ln.get_linewidth()) * 0.75),
                                ls=ln.get_linestyle())
                        except Exception:          # noqa: BLE001
                            continue
                    ins.set_xlim(ix0, ix1)
                    ins.set_ylim(iy0, iy1)
                    try:
                        ins.set_facecolor("white")
                    except Exception:              # noqa: BLE001
                        pass
                    try:
                        tick_base = (_safe_font_size(style.get("tick_size"))
                                     or 8.0)
                        ins.tick_params(labelsize=max(5.5, tick_base * 0.72),
                                        length=2.2, pad=1.5, width=0.6)
                        for sp in ins.spines.values():
                            sp.set_linewidth(0.8)
                        ins.grid(True, alpha=0.18, linestyle=":")
                        ins.set_gid(_AUX_GID_PREFIX + "style_inset_axes")
                    except Exception:              # noqa: BLE001
                        pass
                    try:
                        ins.set_zorder(12)
                    except Exception:              # noqa: BLE001
                        pass
                    ann.append(ins)
                    try:
                        rpen = str(style.get("inset")
                                   and inset.get("color") or "#1f2937")
                        rect = ax.add_patch(_Rect(
                            (ix0, iy0), ix1 - ix0, iy1 - iy0,
                            fill=False, edgecolor=rpen, lw=0.9,
                            zorder=9.5,
                            gid=_AUX_GID_PREFIX + "style_inset_rect"))
                        ann.append(rect)
                    except Exception:              # noqa: BLE001
                        pass
            except Exception:                      # noqa: BLE001
                pass
        # 6a) 阴影区间（画在最底层）
        for span_idx, item in enumerate(style.get("spans") or []):
            if not isinstance(item, dict):
                continue
            try:
                lo = float(item.get("lo"))
                hi = float(item.get("hi"))
            except (TypeError, ValueError):
                continue
            if lo > hi:
                lo, hi = hi, lo
            if hi <= lo:
                continue
            color = str(item.get("color") or "#3b82f6")
            try:
                alpha = float(item.get("alpha") if item.get("alpha")
                              is not None else 0.16)
            except (TypeError, ValueError):
                alpha = 0.16
            alpha = max(0.02, min(0.9, alpha))
            try:
                if str(item.get("orientation") or "v") == "h":
                    patch = ax.axhspan(lo, hi, facecolor=color, alpha=alpha,
                                       lw=0, zorder=0.4,
                                       gid=_AUX_GID_PREFIX + "style_span")
                else:
                    patch = ax.axvspan(lo, hi, facecolor=color, alpha=alpha,
                                       lw=0, zorder=0.4,
                                       gid=_AUX_GID_PREFIX + "style_span")
                try:
                    patch._xrd_edit = ("span", span_idx)
                except Exception:                  # noqa: BLE001
                    pass
                ann.append(patch)
            except Exception:                      # noqa: BLE001
                continue
        # 6b) 1D 峰位标注（2θ / d 值；使用 1D 寻峰参数，不要求先开显示峰位）
        peak_mode = str(style.get("peak_label_mode") or "off")
        if view == "1D" and peak_mode in ("theta", "d", "both"):
            # 原有「显示峰位」的标签统一藏掉，避免两套标签叠在一起
            try:
                for t in ax.texts:
                    if str(t.get_gid() or "") == (
                            _AUX_GID_PREFIX + "peak_label"):
                        t.set_visible(False)
            except Exception:                      # noqa: BLE001
                pass
            peaks = []
            try:
                from xrd_toolkit.gui.peak_view import detect_peaks_for_dock
                peaks = list(getattr(dock, "detected_peaks", None) or [])
                if not peaks:
                    peaks = detect_peaks_for_dock(window, dock, force=True)
            except Exception:                      # noqa: BLE001
                peaks = []
            wavelength_m = None
            try:
                from xrd_toolkit.gui.state.processing import _collect_geometry
                wavelength_m = float(
                    (_collect_geometry(window) or {}).get("wavelength_m"))
            except Exception:                      # noqa: BLE001
                try:
                    wavelength_m = float(window.config["geometry"][
                        "wavelength_m"])
                except Exception:                  # noqa: BLE001
                    wavelength_m = None
            curve_x = curve_y = None
            try:
                dlines = [ln for ln in _data_lines(ax)
                          if len(ln.get_xdata()) > 1]
                if dlines:
                    cx = [float(v) for v in dlines[0].get_xdata()]
                    cy = [float(v) for v in dlines[0].get_ydata()]
                    xs, ys = [], []
                    for xv, yv in zip(cx, cy):
                        if xv == xv and yv == yv:
                            xs.append(xv)
                            ys.append(yv)
                    if xs:
                        curve_x, curve_y = xs, ys
            except Exception:                      # noqa: BLE001
                curve_x = curve_y = None
            size = _safe_font_size(style.get("tick_size")) or 8.0
            color = "#b45309"
            overrides = style.get("peak_label_overrides") or {}
            for peak in peaks:
                try:
                    theta = float(peak.center)
                except Exception:                  # noqa: BLE001
                    continue
                d_val = None
                if wavelength_m and wavelength_m > 0:
                    import math
                    s_theta = math.sin(math.radians(theta / 2.0))
                    if s_theta > 0:
                        d_val = wavelength_m * 1e10 / (2.0 * s_theta)
                if peak_mode == "theta":
                    label = f"{theta:.2f}°"
                elif peak_mode == "d":
                    if d_val is None:
                        continue
                    label = f"{d_val:.3f} Å"
                else:
                    if d_val is None:
                        label = f"{theta:.2f}°"
                    else:
                        label = f"{theta:.2f}°\n{d_val:.3f} Å"
                pkey = f"{theta:.3f}"
                ov = (overrides.get(pkey)
                      if isinstance(overrides, dict) else None)
                px, py = theta, None
                if isinstance(ov, dict):
                    if ov.get("show") is False:
                        continue
                    custom = str(ov.get("text") or "")
                    if custom.strip():
                        label = custom
                    pos = ov.get("pos")
                    if isinstance(pos, (list, tuple)) and len(pos) == 2:
                        try:
                            px = float(pos[0])
                        except (TypeError, ValueError):
                            px = theta
                y_val = None
                if curve_x and curve_y:
                    try:
                        import numpy as _np
                        y_val = float(_np.interp(theta, curve_x, curve_y))
                    except Exception:              # noqa: BLE001
                        y_val = None
                if y_val is None:
                    try:
                        y_val = float(getattr(peak, "height", 0.0) or 0.0)
                    except Exception:              # noqa: BLE001
                        y_val = 0.0
                py = y_val
                if isinstance(ov, dict):
                    pos = ov.get("pos")
                    if isinstance(pos, (list, tuple)) and len(pos) == 2:
                        try:
                            py = float(pos[1])
                        except (TypeError, ValueError):
                            py = y_val
                try:
                    txt = ax.text(
                        px, py, label,
                        rotation=_norm_rotation(
                            style.get("peak_label_rotation"), 90.0),
                        fontsize=size, color=color, ha="center",
                        va="bottom", clip_on=True, zorder=8,
                        gid=_AUX_GID_PREFIX + "style_peak_label")
                    if family:
                        txt.set_fontfamily(family)
                    try:
                        txt._xrd_edit = ("peak", pkey)
                    except Exception:              # noqa: BLE001
                        pass
                    ann.append(txt)
                except Exception:                  # noqa: BLE001
                    continue
        # 6b2) 晶面指数（hkl）标注：自动来自精修/物相，用户可改文字/显隐
        hkl_items = style.get("hkl_labels")
        if view == "1D" and isinstance(hkl_items, (list, tuple)) and hkl_items:
            cx = cy = None
            try:
                dlines = [ln for ln in _data_lines(ax)
                          if len(ln.get_xdata()) > 1]
                if dlines:
                    cx = [float(v) for v in dlines[0].get_xdata()]
                    cy = [float(v) for v in dlines[0].get_ydata()]
            except Exception:                      # noqa: BLE001
                cx = cy = None
            hsize = _safe_font_size(style.get("tick_size")) or 8.0
            hcolor = "#1f5fa8"
            for hkl_idx, hitem in enumerate(hkl_items):
                if not isinstance(hitem, dict):
                    continue
                if hitem.get("show") is False:
                    continue
                htext = str(hitem.get("label") or "").strip()
                if not htext:
                    continue
                try:
                    hx = float(hitem.get("x"))
                except (TypeError, ValueError):
                    continue
                hy = None
                if cx and cy:
                    try:
                        import numpy as _np
                        hy = float(_np.interp(hx, cx, cy))
                    except Exception:              # noqa: BLE001
                        hy = None
                if hy is None:
                    try:
                        hy = float(ax.get_ylim()[1]) * 0.92
                    except Exception:              # noqa: BLE001
                        continue
                hpos = hitem.get("pos")
                if isinstance(hpos, (list, tuple)) and len(hpos) == 2:
                    try:
                        hx, hy = float(hpos[0]), float(hpos[1])
                    except (TypeError, ValueError):
                        pass
                try:
                    txt = ax.text(
                        hx, hy, htext,
                        rotation=_norm_rotation(
                            style.get("hkl_label_rotation"), 90.0),
                        fontsize=hsize, color=hcolor,
                        ha="center", va="bottom", clip_on=True,
                        zorder=8.1,
                        gid=_AUX_GID_PREFIX + "style_hkl_label")
                    if family:
                        txt.set_fontfamily(family)
                    try:
                        txt._xrd_edit = ("hkl_label", hkl_idx)
                    except Exception:              # noqa: BLE001
                        pass
                    ann.append(txt)
                except Exception:                  # noqa: BLE001
                    continue
        # 6c) 参考线与文字标注
        for ref_idx, item in enumerate(style.get("ref_lines") or []):
            if not isinstance(item, dict):
                continue
            try:
                value = float(item.get("value"))
            except (TypeError, ValueError):
                continue
            orient = str(item.get("orientation") or "v")
            color = str(item.get("color") or "#6b7280")
            ls = str(item.get("ls") or "--")
            try:
                lw = float(item.get("lw") or 0.9)
            except (TypeError, ValueError):
                lw = 0.9
            label = str(item.get("label") or "").strip()
            try:
                if orient == "h":
                    line = ax.axhline(value, color=color, ls=ls, lw=lw,
                                      zorder=1.8,
                                      gid=_AUX_GID_PREFIX + "style_ref")
                    try:
                        line._xrd_edit = ("ref_line", ref_idx)
                    except Exception:              # noqa: BLE001
                        pass
                    if label:
                        txt = ax.text(
                            0.995, value, label,
                            transform=ax.get_yaxis_transform(), ha="right",
                            va="bottom", fontsize=7.5, color=color, zorder=7,
                            rotation=_norm_rotation(item.get("rot"), 0.0),
                            gid=_AUX_GID_PREFIX + "style_ref_text")
                        if family:
                            txt.set_fontfamily(family)
                        try:
                            txt._xrd_edit = ("ref", ref_idx)
                        except Exception:              # noqa: BLE001
                            pass
                        ann.append(txt)
                else:
                    line = ax.axvline(value, color=color, ls=ls, lw=lw,
                                      zorder=1.8,
                                      gid=_AUX_GID_PREFIX + "style_ref")
                    try:
                        line._xrd_edit = ("ref_line", ref_idx)
                    except Exception:              # noqa: BLE001
                        pass
                    if label:
                        txt = ax.text(
                            value, 0.985, label,
                            transform=ax.get_xaxis_transform(),
                            rotation=_norm_rotation(item.get("rot"), 90.0),
                            ha="right", va="top", fontsize=7.5, color=color,
                            zorder=7,
                            gid=_AUX_GID_PREFIX + "style_ref_text")
                        if family:
                            txt.set_fontfamily(family)
                        try:
                            txt._xrd_edit = ("ref", ref_idx)
                        except Exception:              # noqa: BLE001
                            pass
                        ann.append(txt)
                try:
                    line.set_label("_nolegend_")
                except Exception:                  # noqa: BLE001
                    pass
                ann.append(line)
            except Exception:                      # noqa: BLE001
                continue
        for text_idx, item in enumerate(style.get("texts") or []):
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            try:
                x = float(item.get("x"))
                y = float(item.get("y"))
            except (TypeError, ValueError):
                continue
            color = str(item.get("color") or "#1c2733")
            try:
                size = float(item.get("size") or 10.0)
            except (TypeError, ValueError):
                size = 10.0
            try:
                txt = ax.text(
                    x, y, text, color=color, fontsize=size,
                    ha=str(item.get("ha") or "left"),
                    va=str(item.get("va") or "bottom"),
                    rotation=_norm_rotation(item.get("rot"), 0.0),
                    zorder=12, gid=_AUX_GID_PREFIX + "style_text")
                if family:
                    txt.set_fontfamily(family)
                try:
                    txt._xrd_edit = ("text", text_idx)
                except Exception:                  # noqa: BLE001
                    pass
                ann.append(txt)
            except Exception:                      # noqa: BLE001
                continue
        # 6d) 箭头标注（可带文字；数据坐标 x0,y0 → x1,y1）
        for arrow_idx, item in enumerate(style.get("arrows") or []):
            if not isinstance(item, dict):
                continue
            try:
                x0 = float(item.get("x0"))
                y0 = float(item.get("y0"))
                x1 = float(item.get("x1"))
                y1 = float(item.get("y1"))
            except (TypeError, ValueError):
                continue
            color = str(item.get("color") or "#1f2937")
            try:
                arrow = ax.annotate(
                    "", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="->", color=color, lw=1.2,
                                    shrinkA=0, shrinkB=0),
                    zorder=11, gid=_AUX_GID_PREFIX + "style_arrow")
                try:
                    arrow._xrd_edit = ("arrow_geom", arrow_idx)
                except Exception:                  # noqa: BLE001
                    pass
                ann.append(arrow)
            except Exception:                      # noqa: BLE001
                continue
            maybe = str(item.get("text") or "").strip()
            if maybe:
                try:
                    size = _safe_font_size(style.get("label_size")) or 9.0
                    txt = ax.text(
                        x1, y1, maybe, color=color, fontsize=size,
                        ha=str(item.get("ha") or "left"),
                        va=str(item.get("va") or "bottom"),
                        rotation=_norm_rotation(item.get("rot"), 0.0),
                        zorder=12, gid=_AUX_GID_PREFIX + "style_arrow_text")
                    if family:
                        txt.set_fontfamily(family)
                    try:
                        txt._xrd_edit = ("arrow", arrow_idx)
                    except Exception:              # noqa: BLE001
                        pass
                    ann.append(txt)
                except Exception:                  # noqa: BLE001
                    pass
        # 6e) 矩形框标注（空心框，可带文字）
        try:
            from matplotlib.patches import Rectangle
        except Exception:                          # noqa: BLE001
            Rectangle = None
        if Rectangle is not None:
            for box_idx, item in enumerate(style.get("boxes") or []):
                if not isinstance(item, dict):
                    continue
                try:
                    bx = float(item.get("x"))
                    by = float(item.get("y"))
                    bw = float(item.get("w"))
                    bh = float(item.get("h"))
                except (TypeError, ValueError):
                    continue
                if bw == 0 or bh == 0:
                    continue
                x0, x1 = (bx, bx + bw) if bw > 0 else (bx + bw, bx)
                y0, y1 = (by, by + bh) if bh > 0 else (by + bh, by)
                color = str(item.get("color") or "#1f2937")
                try:
                    rect = Rectangle((x0, y0), x1 - x0, y1 - y0,
                                     fill=False, edgecolor=color,
                                     linewidth=1.2, zorder=11,
                                     gid=_AUX_GID_PREFIX + "style_box")
                    try:
                        rect._xrd_edit = ("box_geom", box_idx)
                    except Exception:              # noqa: BLE001
                        pass
                    ax.add_patch(rect)
                    ann.append(rect)
                except Exception:                  # noqa: BLE001
                    continue
                text = str(item.get("text") or "").strip()
                if text:
                    try:
                        size = _safe_font_size(
                            style.get("label_size")) or 9.0
                        txt = ax.text(
                            x0, y1, " " + text, color=color, fontsize=size,
                            ha=str(item.get("ha") or "left"),
                            va=str(item.get("va") or "bottom"),
                            rotation=_norm_rotation(item.get("rot"), 0.0),
                            zorder=12, gid=_AUX_GID_PREFIX + "style_box_text")
                        if family:
                            txt.set_fontfamily(family)
                        try:
                            txt._xrd_edit = ("box", box_idx)
                        except Exception:          # noqa: BLE001
                            pass
                        ann.append(txt)
                    except Exception:              # noqa: BLE001
                        pass
        dock._style_ann_artists = ann
        try:
            fig._xrd_style_ann_artists = list(ann)
        except Exception:                          # noqa: BLE001
            pass
        return True
    finally:
        if window is not None:
            window._setting_limits = prev_limits

class _FigureStyleHost:
    """把外部工作台 Figure 包装成 apply_plot_style 能接受的最小宿主。"""

    def __init__(self, fig, ax, style, view: str = "1D"):
        from types import SimpleNamespace
        self.figure_style = style
        self.panel_key = str(view or "1D")
        self._style_ann_artists = list(
            getattr(fig, "_xrd_style_ann_artists", []) or [])
        self.content = SimpleNamespace(figure=fig, axes_1d=ax)
        self.figure_saved = False


def apply_style_to_figure(fig, ax, style, view: str = "1D",
                          window=None) -> bool:
    """把样式档案套到外部工作台（精修/物相/原位等）的 Figure 上。"""
    if fig is None or ax is None or not isinstance(style, dict):
        return False
    host = _FigureStyleHost(fig, ax, style, view)
    ok = apply_plot_style(window, host, ax=ax)
    try:
        fig._xrd_style_ann_artists = list(
            getattr(host, "_style_ann_artists", []) or [])
    except Exception:                              # noqa: BLE001
        pass
    return ok

