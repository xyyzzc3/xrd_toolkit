"""单文件视图 compute workers：1D/2D/剖面/瀑布的纯计算（后台线程跑）。

2026-10-21 从 plot_views.py 原样搬出（只改结构，不动逻辑）。
plot_views 再导出，测试与探针照旧经 gui_plot_views 取用。
"""
from xrd_toolkit.core.processor import line_profile
from xrd_toolkit.services.data_loader import load_diffraction_image
from xrd_toolkit.services.integrator import integrate_1d, integrate_sectors


# ══ 文件 → 1D 闭环：选文件 → 后台积分 → 1D 面板出图 ══════════
def _compute_integration(path_str: str, geom: dict, npt: int,
                         mask=None) -> tuple:
    """后台线程里运行的纯计算：读图 →（按需掩膜）→ 全角度积分。

    不碰任何界面控件；异常由 tasks.BackgroundTask 转成 error 信号
    送回主线程。mask 为 None = 不遮；否则 True = 被遮掉。
    geom 里的内部键 `_auto_range` 由 [自动范围（2D）] 传入：按探测器
    几何估算物理覆盖范围；只对宽角几何（上限 >20°）生效，窄角同步
    辐射仍保留预设的 1–8°，避免改变旧口径。
    """
    geom = dict(geom)
    auto_range = bool(geom.pop("_auto_range", False))
    image = load_diffraction_image(path_str)
    if auto_range:
        from xrd_toolkit.services.integrator import geometry_tth_range
        lo, hi = geometry_tth_range(
            image.shape, geom["pixel_size_m"], geom["wavelength_m"],
            geom["dist_m"], geom["poni1_m"], geom["poni2_m"],
            geom.get("rot1_deg", 0.0), geom.get("rot2_deg", 0.0))
        if hi > 20.0 and hi > lo:
            geom = dict(geom)
            geom["tth_min_deg"] = max(0.5, lo)
            geom["tth_max_deg"] = min(180.0, hi)
    tth, intensity = integrate_1d(image, npt=npt, mask=mask, **geom)
    return tth, intensity

def _compute_image(path_str: str):
    """后台线程里运行的纯计算：读衍射图（2D 视图只要原图）。

    不碰任何界面控件；异常由 tasks.BackgroundTask 转成 error 信号
    送回主线程。
    """
    return load_diffraction_image(path_str)

def _compute_profile(path_str: str, center, angle_deg: float) -> tuple:
    """后台线程里运行的纯计算：读图 → 过束心的线剖面。

    center = (行, 列)（配置条目的 beam_center），angle_deg = 剖面
    线与水平方向的夹角；返回 (t, 强度)，t = 到束心的带符号距离。
    """
    image = load_diffraction_image(path_str)
    return line_profile(image, center, angle_deg)

def _compute_waterfall(path_str: str, geom: dict, npt: int,
                       mask=None) -> tuple:
    """后台线程里运行的纯计算：读图 → 36 扇区分区积分。

    与 CLI sector_waterfall 同引擎（默认 36 扇区）。geom 只取
    integrate_sectors 认识的几何键（2θ 范围参数是 integrate_1d
    的，扇区积分走全范围）。mask 为 None = 不遮；True = 被遮掉。
    """
    image = load_diffraction_image(path_str)
    return integrate_sectors(
        image, n_sectors=36, npt=npt, mask=mask,
        pixel_size_m=geom["pixel_size_m"],
        wavelength_m=geom["wavelength_m"],
        dist_m=geom["dist_m"],
        poni1_m=geom["poni1_m"],
        poni2_m=geom["poni2_m"],
        rot1_deg=geom["rot1_deg"],
        rot2_deg=geom["rot2_deg"])

