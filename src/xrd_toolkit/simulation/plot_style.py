"""统一的 matplotlib 视觉参数（2026-11-27 / 2026-12-18 / 2026-12-30）。

按用户 2026-12-18 的要求（参考 PyCharm 夜间看图仍是白底）：
**图表在屏幕上和导出时都保持论文白底**，不再随日间/夜间/照片派生配色
染色；深色和照片配色只作用于界面窗口、面板、对话框和参数区。

2026-12-30：整体按顶刊论文图风格收口——
  * 字体 Arial / Helvetica + 本平台中文字体回退；
  * 细而克制的深灰轴线、朝外刻度、默认去掉上/右边框与网格；
  * 统一字号（刻度 8.5 / 轴标签 9.5 / 标题 10.5 / 图例 8.5）；
  * 图例无边框、线条略加粗（1.25 pt）、图例/色标/边距统一；
  * PDF/PS 用 TrueType 嵌入字体（投稿系统不再拒收 Type 3）。
rcParams 只在这里设置一次；`apply_display_theme` / `set_display_mode`
保留为兼容接口（无操作），`savefig_paper` 保证保存的图强制白底。
"""
from __future__ import annotations

import sys

from cycler import cycler
from matplotlib import rcParams

# 与 GUI 主题同一套冷色：深蓝、琥珀、青绿、紫、砖红、灰（论文/日间）
SERIES_COLORS = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
                 "#c0392b", "#16a085", "#7f8c8d", "#d35400")

# 顶刊风公共色板（文字/轴线/网格；曲线仍走各视图自己的渐变色系）
INK = "#1f2937"          # 主文字（比纯黑柔和）
AXIS = "#333d48"         # 轴线/刻度
MUTED = "#6b7280"        # 次要文字
GRID = "#e8ecf1"         # 浅网格（只有显式打开时用）

_display_mode = "light"


def _font_family() -> list:
    """Arial 优先；按平台补中文字体回退，避免中文标题变方框。"""
    if sys.platform == "darwin":
        cjk = ["PingFang SC", "Hiragino Sans GB", "Arial Unicode MS"]
    else:
        cjk = ["Microsoft YaHei", "SimHei"]
    return ["Arial", "Helvetica", "DejaVu Sans"] + cjk


def apply_plot_style() -> None:
    """论文白底 + 顶刊视觉基线（屏上与导出共用）。"""
    rcParams.update({
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "savefig.edgecolor": "white",
        "image.interpolation": "nearest",
        # 字体：西文 Arial/Helvetica，中文走平台回退
        "font.family": _font_family(),
        "font.size": 9.0,
        "axes.unicode_minus": False,
        "mathtext.fontset": "dejavusans",
        # 轴线与刻度
        "axes.edgecolor": AXIS,
        "axes.linewidth": 0.8,
        "axes.labelcolor": INK,
        "axes.labelsize": 9.5,
        "axes.labelpad": 4.0,
        "axes.titlesize": 10.5,
        "axes.titleweight": "normal",
        "axes.titlepad": 8.0,
        "axes.axisbelow": True,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": AXIS,
        "ytick.color": AXIS,
        "xtick.labelcolor": INK,
        "ytick.labelcolor": INK,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "xtick.minor.width": 0.6,
        "ytick.minor.width": 0.6,
        "xtick.major.size": 3.2,
        "ytick.major.size": 3.2,
        "xtick.minor.size": 1.8,
        "ytick.minor.size": 1.8,
        "xtick.major.pad": 3.5,
        "ytick.major.pad": 3.5,
        "xtick.top": False,
        "ytick.right": False,
        "xtick.minor.visible": False,
        "ytick.minor.visible": False,
        # 线条与标记
        "lines.linewidth": 1.25,
        "lines.markersize": 4.0,
        "lines.solid_capstyle": "round",
        "lines.solid_joinstyle": "round",
        "lines.antialiased": True,
        "patch.linewidth": 0.8,
        # 图例（无边框、紧凑）
        "legend.fontsize": 8.5,
        "legend.frameon": False,
        "legend.framealpha": 1.0,
        "legend.edgecolor": "none",
        "legend.facecolor": "white",
        "legend.handlelength": 1.8,
        "legend.handletextpad": 0.5,
        "legend.labelspacing": 0.32,
        "legend.borderpad": 0.3,
        "legend.columnspacing": 1.2,
        "legend.borderaxespad": 0.6,
        # 网格默认关（只有显式打开时才画淡灰实线）
        "grid.color": GRID,
        "grid.alpha": 0.9,
        "grid.linewidth": 0.6,
        "grid.linestyle": "-",
        "axes.grid": False,
        "axes.prop_cycle": cycler(color=list(SERIES_COLORS)),
        # 论文导出：TrueType 嵌字体；SVG 留可编辑文字
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
    })


def display_mode() -> str:
    """兼容旧调用：记录当前界面明暗，但不影响图表配色。"""
    return _display_mode


def set_display_mode(mode: str | None) -> None:
    """兼容旧调用：只记录界面明暗，不再重染图表（始终白底）。"""
    global _display_mode
    _display_mode = "dark" if mode == "dark" else "light"


def install_display_hooks() -> None:
    """兼容旧调用：图表不再做显示染色，无需包装画布绘制。"""
    return None


def apply_display_theme(fig, mode: str | None = None, *,
                        paper: bool = False) -> None:
    """兼容旧调用：图表屏上始终是论文白底，不做任何颜色变换。"""
    return None


def savefig_paper(fig, *args, **kwargs):
    """导出用：强制白底（界面夜间/照片配色不影响保存的图片）。"""
    kwargs.setdefault("facecolor", "white")
    kwargs.setdefault("edgecolor", "white")
    return fig.savefig(*args, **kwargs)


# ══ 顶刊风排版小工具（各绘图入口最后统一调用）══════════════════════
def polish_axes(ax, *, grid: bool = False, boxed: bool = False,
                grid_axis: str = "both", title_size=None,
                label_size=None, tick_size=None,
                spine_width: float = 0.8):
    """统一坐标轴外观：细轴线、朝外刻度、默认无上/右边框与网格。"""
    if ax is None:
        return ax
    try:
        for side in ("top", "right", "left", "bottom"):
            if side in ax.spines:
                sp = ax.spines[side]
                sp.set_visible(bool(boxed) or side not in ("top", "right"))
                sp.set_linewidth(float(spine_width))
                sp.set_color(AXIS)
    except Exception:                              # noqa: BLE001
        pass
    try:
        ax.tick_params(axis="both", which="major", direction="out",
                       length=3.2, width=0.8, colors=AXIS,
                       labelcolor=INK, top=False, right=False,
                       labelsize=(float(tick_size) if tick_size
                                  is not None else 8.5))
        ax.tick_params(axis="both", which="minor", direction="out",
                       length=1.8, width=0.6, colors=AXIS)
    except Exception:                              # noqa: BLE001
        pass
    try:
        if grid:
            ax.grid(True, axis=grid_axis, color=GRID, linewidth=0.6,
                    linestyle="-", alpha=0.9)
            ax.set_axisbelow(True)
        else:
            ax.grid(False)
    except Exception:                              # noqa: BLE001
        pass
    try:
        if title_size is not None:
            ax.title.set_fontsize(float(title_size))
        if label_size is not None:
            ax.xaxis.label.set_fontsize(float(label_size))
            ax.yaxis.label.set_fontsize(float(label_size))
    except Exception:                              # noqa: BLE001
        pass
    return ax


def polish_legend(leg, *, fontsize=None, frame: bool = False):
    """统一图例：默认无边框、字号一致。"""
    if leg is None:
        return leg
    try:
        leg.set_frame_on(bool(frame))
    except Exception:                              # noqa: BLE001
        pass
    if fontsize is not None:
        try:
            for text in leg.get_texts():
                text.set_fontsize(float(fontsize))
            title = leg.get_title()
            if title is not None and title.get_text():
                title.set_fontsize(float(fontsize))
        except Exception:                          # noqa: BLE001
            pass
    return leg


def polish_colorbar(cb, *, tick_size=None, label_size=None,
                    spine_width: float = 0.6):
    """统一色标：细边框、小刻度、字号跟随正文。"""
    if cb is None:
        return cb
    try:
        outline = getattr(cb, "outline", None)
        if outline is not None:
            outline.set_linewidth(float(spine_width))
            outline.set_edgecolor(AXIS)
    except Exception:                              # noqa: BLE001
        pass
    try:
        cb.ax.tick_params(labelsize=(float(tick_size) if tick_size
                                     is not None else 8.0),
                          width=0.7, length=2.4, colors=AXIS,
                          labelcolor=INK)
    except Exception:                              # noqa: BLE001
        pass
    if label_size is not None:
        try:
            for lab in (cb.ax.yaxis.label, cb.ax.xaxis.label):
                lab.set_fontsize(float(label_size))
        except Exception:                          # noqa: BLE001
            pass
    return cb


def polish_figure(fig, *, axes=None, grid: bool = False, boxed: bool = False,
                  title_size: float | None = 10.0,
                  label_size: float | None = 9.2,
                  tick_size: float | None = 8.3,
                  legend_size: float | None = 8.2,
                  suptitle_size: float | None = 11.5):
    """批量把一张多子图 Figure 的坐标轴/图例统一到顶刊风格。"""
    if fig is None:
        return fig
    ax_list = list(axes if axes is not None else getattr(fig, "axes", []))
    for ax in ax_list:
        try:
            if ax.get_label() == "<colorbar>":
                continue
        except Exception:                          # noqa: BLE001
            pass
        polish_axes(ax, grid=grid, boxed=boxed, title_size=title_size,
                    label_size=label_size, tick_size=tick_size)
        try:
            polish_legend(ax.get_legend(), fontsize=legend_size, frame=False)
        except Exception:                          # noqa: BLE001
            pass
    try:
        for leg in list(getattr(fig, "legends", []) or []):
            polish_legend(leg, fontsize=legend_size, frame=False)
    except Exception:                              # noqa: BLE001
        pass
    try:
        if getattr(fig, "_suptitle", None) is not None:
            fig._suptitle.set_fontsize(float(suptitle_size))
    except Exception:                              # noqa: BLE001
        pass
    return fig


# 导入即套用一次：GUI / CLI / 测试里直接建 Figure 也有统一基线
apply_plot_style()
