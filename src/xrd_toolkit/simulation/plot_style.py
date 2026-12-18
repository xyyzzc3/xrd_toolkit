"""统一的 matplotlib 视觉参数（2026-11-27 / 2026-12-18）。

按用户 2026-12-18 的要求（参考 PyCharm 夜间看图仍是白底）：
**图表在屏幕上和导出时都保持论文白底**，不再随日间/夜间/照片派生配色
染色；深色和照片配色只作用于界面窗口、面板、对话框和参数区。
rcParams 只在这里设置一次；`apply_display_theme` / `set_display_mode`
保留为兼容接口（无操作），`savefig_paper` 保证保存的图强制白底。
"""
from __future__ import annotations

from cycler import cycler
from matplotlib import rcParams

# 与 GUI 主题同一套冷色：深蓝、琥珀、青绿、紫、砖红、灰（论文/日间）
SERIES_COLORS = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
                 "#c0392b", "#16a085", "#7f8c8d", "#d35400")

_display_mode = "light"


def apply_plot_style() -> None:
    """论文白底基线（屏上与导出共用）。"""
    rcParams.update({
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "savefig.edgecolor": "white",
        "axes.edgecolor": "#5b6773",
        "axes.linewidth": 0.8,
        "axes.titlesize": 10,
        "figure.titlesize": 11,
        "grid.color": "#d9e0e8",
        "grid.alpha": 0.7,
        "axes.prop_cycle": cycler(color=list(SERIES_COLORS)),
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
