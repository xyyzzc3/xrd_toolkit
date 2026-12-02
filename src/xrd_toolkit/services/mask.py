"""2D 探测器掩膜：文件读写、手动/自动合并、径向坏点检测。

掩膜必须在**图像加载之后、方位角积分之前**生效：被掩膜的像素完全不
参与 2θ 平均。它挡的是几何/探测器问题，不是样品信号：

- beamstop 及其支撑臂的遮挡区；
- 拼接探测器的模块间隙；
- 坏像素/热像素簇（响应异常高，或死像素响应为 0）；
- 探测器最外圈信噪比差的边缘；
- 明显的寄生散射斑点/固定环（固定环也可能是真实环，需人工判断）。

约定：**True = 被遮掉（坏像素）**。多个来源合并用**并集**（`|`）：
手动遮掉的、局部坏点检测抓到的、整环离群抓到的，任何一方认定坏就
不进积分。若误用交集（`&`），只被一边标出的坏点会漏掉。

自动检测只是补充，不能替代手动掩膜：beamstop/模块缝不是"异常亮
像素"，径向统计抓不到；而真实衍射环（尤其强织构/大晶粒）可能被
整环离群误判，需要人工擦除。
"""
import json
import math
import time
from pathlib import Path

import numpy as np

# 支持的掩膜文件后缀。`.npy` 简单、无损；`.edf` 是衍射领域通用格式，
# pyFAI-drawmask 等工具也能直接读写。
MASK_SUFFIXES = (".npy", ".edf")

# 掩膜文件（.mask.npz）：掩膜 + 来源分层 + 元数据（2026-10-30）。通用掩膜
# （.npy/.edf）只存 bool 数组，读回来分不清哪块是手动画的、哪块是自动检测
# 的；.mask.npz 把这些一起存下（2026-11-11 起界面统一叫「掩膜文件」）。
RECIPE_SUFFIX = ".mask.npz"
RECIPE_FORMAT = "xrd-toolkit-mask-recipe"
RECIPE_VERSION = 1


def _as_bool_mask(mask, *, name="mask"):
    """转成 2D bool 数组；True = 被遮掉。"""
    arr = np.asarray(mask)
    if arr.ndim != 2:
        raise ValueError(f"{name} 必须是 2D 数组（现在是 {arr.ndim}D）")
    return arr.astype(bool, copy=False)


def save_mask(path, mask) -> Path:
    """保存掩膜为 `.npy` 或 `.edf`；返回实际写入的路径。"""
    p = Path(path)
    arr = _as_bool_mask(mask)
    suffix = p.suffix.lower()
    if suffix not in MASK_SUFFIXES:
        raise ValueError(
            f"掩膜只支持 {MASK_SUFFIXES}，收到 {p.suffix!r}")
    if suffix == ".npy":
        np.save(str(p), arr)
    else:
        import fabio
        # EDF 用 uint8 0/1 存；fabio 的 EdfImage 会补最小头。
        fabio.edfimage.EdfImage(data=arr.astype(np.uint8)).write(str(p))
    return p


def load_mask(path) -> np.ndarray:
    """读取掩膜，返回 bool 数组（True = 被遮掉）。

    三种后缀都认（2026-11-17 起）：
      * `.mask.npz` 掩膜工程 —— 取出里面的 bool 掩膜（来源分层/元数据不用）；
      * `.npy` / `.edf` 通用掩膜 —— 只有遮/不遮。
    原位工作台/通用原位对话框与掩膜工作台统一走这一个口：应用内以工程
    为准，通用掩膜留给外部软件。只接受掩膜后缀：任意 fabio 能读的图片
    （比如选错了 .tif）会被当成"非零像素 = 遮掉"，几乎整张图变 mask——
    必须在这里拦住。
    """
    p = Path(path)
    if is_recipe(p):
        mask, _source, _meta = load_recipe(p)
        return mask
    suffix = p.suffix.lower()
    if suffix not in MASK_SUFFIXES:
        raise ValueError(
            f"掩膜只支持 {MASK_SUFFIXES + (RECIPE_SUFFIX,)}，"
            f"收到 {p.suffix!r}（不是图像文件）")
    if suffix == ".npy":
        arr = np.load(str(p), allow_pickle=False)
    else:
        import fabio
        arr = fabio.open(str(p)).data
    return _as_bool_mask(arr, name=str(p))


def is_recipe(path) -> bool:
    """这个路径是不是 .mask.npz 掩膜文件（按后缀判断）。"""
    return str(path).lower().endswith(RECIPE_SUFFIX)


def recipe_path(path) -> Path:
    """补上掩膜文件后缀：`x.npy` → `x.mask.npz`（已经是就不动）。"""
    p = Path(path)
    if is_recipe(p):
        return p
    return p.parent / (p.stem + RECIPE_SUFFIX)


def save_recipe(path, mask, *, source=None, meta=None) -> Path:
    """保存掩膜文件：bool 数组 + 来源分层 + 元数据。

    参数：
        path    目标路径；不以 `.mask.npz` 结尾时自动补上
        mask    2D bool 数组（True = 被遮掉）
        source  可选的 uint8 数组，与 mask 同形；数值由调用方定义
                （GUI 里 1=整环离群、2=孤立坏点、3=手动、4=饱和、
                5=直射光斑/束挡），0 = 未遮
        meta    dict，写进这份掩膜文件的元数据（来源图、自动参数等）
    """
    p = recipe_path(path)
    arr = _as_bool_mask(mask)
    src = None
    if source is not None:
        src = np.asarray(source)
        if src.shape != arr.shape:
            raise ValueError(
                f"来源分层 {src.shape} 与掩膜 {arr.shape} 不一致")
        src = src.astype(np.uint8, copy=False)
    info = {"format": RECIPE_FORMAT, "version": RECIPE_VERSION,
            "shape": [int(x) for x in arr.shape], "created": time.time()}
    if meta:
        # 允许调用方补充字段，但不许改写格式/形状/版本
        info.update({k: v for k, v in dict(meta).items()
                     if k not in ("format", "version", "shape")})
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"mask": np.packbits(arr),
               "meta": np.array(json.dumps(info, ensure_ascii=False))}
    if src is not None:
        payload["source"] = src
    np.savez_compressed(p, **payload)
    return p


def load_recipe(path) -> tuple:
    """读掩膜文件 → (mask, source 或 None, meta dict)。

    旧文件/手工做的 npz 没有 `source` 时返回 None，由调用方按"全手动"
    处理；形状以元数据里的 `shape` 为准（packbits 本身不带形状）。
    """
    p = Path(path)
    if not is_recipe(p):
        raise ValueError(f"不是掩膜文件（应为 .mask.npz）：{p}")
    with np.load(p, allow_pickle=False) as z:
        if "mask" not in z or "meta" not in z:
            raise ValueError(f"掩膜文件缺少 mask/meta：{p}")
        packed = np.asarray(z["mask"], dtype=np.uint8)
        meta = json.loads(str(z["meta"].item()))
        src = np.asarray(z["source"]) if "source" in z else None
    shape = tuple(int(x) for x in meta.get("shape") or ())
    if len(shape) != 2 or min(shape) <= 0:
        raise ValueError(f"掩膜文件缺少有效形状：{p}")
    mask = np.unpackbits(packed)[:shape[0] * shape[1]].astype(bool)
    if mask.size != shape[0] * shape[1]:
        raise ValueError(f"掩膜文件内容不完整：{p}")
    mask = mask.reshape(shape)
    if src is not None:
        if src.shape != mask.shape:
            raise ValueError(
                f"掩膜文件的来源分层 {src.shape} 与掩膜 {mask.shape} 不一致")
        src = src.astype(np.uint8, copy=False)
    return mask, src, meta


def combine_masks(*masks) -> np.ndarray:
    """多个掩膜取并集（任一来源标坏 = 遮掉）；所有形状必须一致。"""
    out = None
    for m in masks:
        if m is None:
            continue
        arr = _as_bool_mask(m)
        if out is None:
            out = arr.copy()
        elif arr.shape != out.shape:
            raise ValueError(
                f"掩膜形状不一致：{out.shape} vs {arr.shape}")
        else:
            out |= arr
    if out is None:
        raise ValueError("至少需要一张掩膜")
    return out


def radial_outlier_mask(image, center, *, n_sigma=5.0, bin_px=4.0,
                        min_count=8) -> np.ndarray:
    """按径向分箱找异常像素（True = 坏）。

    对每个到束心距离的环带，取强度的中位数与稳健标准差
    （1.4826×MAD），把偏离中位数超过 `n_sigma` 个标准差的像素标为
    坏点。可以同时抓"异常亮"（热像素）和"异常暗"（死像素）。
    MAD=0 的箱（绝大多数像素同值）直接跳过：没有正常散布就无法
    判离群，硬用普通 std 会在窄箱里把真实强环误标（见实现注释）。

    参数：
        image   2D 强度数组
        center  (行, 列)，**图像索引坐标**（与 GUI 的 beam_center 同一套）
        n_sigma 阈值（默认 5）
        bin_px  径向箱宽（像素，默认 4）；太窄会把真实环的方位起伏
                当坏点，太宽会稀释局部坏点
        min_count 每个箱至少多少像素才做统计（默认 8）

    已知边界：真实环若有强织构/大晶粒，同一环带内方位角起伏可能
    超过 5σ，会被误标。**2026-10-27 在真实 LMFP 帧上实测**：
    bin_px=4、n_sigma=5 会沿真实衍射环标出 ~18k px；所以它只作
    实验性补充，默认不用于生产（见 auto_mask），最终仍由人工 mask
    判断。
    """
    img = np.asarray(image, dtype=float)
    if img.ndim != 2:
        raise ValueError("整环离群检测需要 2D 图像")
    if img.size == 0:
        return np.zeros(img.shape, dtype=bool)
    row, col = float(center[0]), float(center[1])
    rows = np.arange(img.shape[0], dtype=float)[:, None]
    cols = np.arange(img.shape[1], dtype=float)[None, :]
    r = np.hypot(rows - row, cols - col)
    bins = np.floor(r / max(float(bin_px), 1e-6)).astype(np.int64)
    flat_img = img.ravel()
    flat_bin = bins.ravel()
    # 按箱号排序后逐箱统计：比"每个箱做一次布尔掩码"少扫几遍。
    order = np.argsort(flat_bin, kind="stable")
    sorted_bin = flat_bin[order]
    sorted_img = flat_img[order]
    edges = np.flatnonzero(np.diff(sorted_bin)) + 1
    starts = np.concatenate([[0], edges])
    stops = np.concatenate([edges, [sorted_bin.size]])
    flat_mask = np.zeros(flat_img.size, dtype=bool)
    for lo, hi in zip(starts, stops):
        vals = sorted_img[lo:hi]
        if vals.size < int(min_count):
            continue
        med = float(np.median(vals))
        mad = float(np.median(np.abs(vals - med)))
        sigma = 1.4826 * mad
        if not np.isfinite(sigma) or sigma <= 0.0:
            # 箱内绝大多数像素同值（MAD=0）：没有可用的"正常散布"，
            # 无法判断谁离群。**不要退回普通 std**——强环在窄径向箱
            # 里会让 std 很大，5σ 仍可能把真实环当坏点（实测合成环
            # 误标 5% 像素）。孤立热像素交给 hot_pixels 的局部检测。
            continue
        bad = np.abs(vals - med) > float(n_sigma) * sigma
        if np.any(bad):
            flat_mask[order[lo:hi]] = bad
    return flat_mask.reshape(img.shape)


def auto_mask(image, center, *, n_sigma=5.0, bin_px=4.0,
              include_hot=True, include_radial=False,
              hot_kwargs=None) -> dict:
    """自动掩膜：默认只跑**局部坏点检测**（生产路径）。

    整环离群（原“径向 nσ”）默认关闭：2026-10-27 在真实 LMFP 帧上实测，
    它会把真实衍射环的强弧段当离群点（18k px，红色沿环分布），直接用于
    生产会削掉真实信号。需要时显式 `include_radial=True`，并在 GUI 里
    预览后再决定。

    返回 dict，便于 GUI 分别勾选/查看：
        {"mask": 并集 bool 数组,
         "radial": 整环离群结果（未启用时全 False）,
         "hot": 局部坏点结果（未启用时全 False）}
    """
    img = np.asarray(image)
    if include_radial:
        radial = radial_outlier_mask(
            image, center, n_sigma=n_sigma, bin_px=bin_px)
    else:
        radial = np.zeros(img.shape, dtype=bool)
    if include_hot:
        from xrd_toolkit.services.hot_pixels import mask_hot_pixels
        _clean, hot, _info = mask_hot_pixels(image, **(hot_kwargs or {}))
    else:
        hot = np.zeros(img.shape, dtype=bool)
    return {"mask": combine_masks(radial, hot),
            "radial": radial, "hot": hot}


def saturation_mask(image, threshold) -> np.ndarray:
    """饱和像素：强度 >= threshold 的像素（True = 遮掉）。

    阈值由用户按探测器上限填（常见 16-bit = 65535）；不替用户猜，
    因为不同探测器的计数上限/增益不一样。threshold <= 0 时返回全 False。
    """
    img = np.asarray(image, dtype=float)
    if img.ndim != 2:
        raise ValueError("饱和检测需要 2D 图像")
    if float(threshold) <= 0:
        return np.zeros(img.shape, dtype=bool)
    return img >= float(threshold)


_ARM_VECTORS = {
    # (行方向, 列方向)。**方向名是掩膜工作台画面里的方向**：掩膜图用
    # origin="lower" 显示，数组行号越大越靠上，所以画面"向下"= 行号减小。
    "right": (0.0, 1.0), "left": (0.0, -1.0),
    "down": (-1.0, 0.0), "up": (1.0, 0.0),
    "down-right": (-1 / math.sqrt(2), 1 / math.sqrt(2)),
    "down-left": (-1 / math.sqrt(2), -1 / math.sqrt(2)),
    "up-right": (1 / math.sqrt(2), 1 / math.sqrt(2)),
    "up-left": (1 / math.sqrt(2), -1 / math.sqrt(2)),
}


def beamstop_mask(shape, center, radius_px, *, arm_direction=None,
                  arm_length_px=0.0, arm_width_px=0.0,
                  arm_angle_deg=None) -> np.ndarray:
    """按几何参数生成直射光斑/束挡候选（True = 遮掉）。

    参数：
        shape        图像形状 (行, 列)
        center       (行, 列)，图像索引坐标（与 config.beam_center 同一套）
        radius_px    圆形挡板半径（像素）
        arm_direction 支撑臂方向：None / "left" / "right" / "up" / "down" /
                     四个斜向（"down-right" 等）
        arm_length_px 支撑臂长度（从束心向外，像素）
        arm_width_px  支撑臂宽度（像素）
        arm_angle_deg 自定义角度（0°=右、90°=画面里的下，屏幕坐标顺时针）；
                     给了它时忽略 arm_direction

    这是**参数化**候选，不做图像识别：用户按自己仪器的束挡尺寸填数，
    效果确定、可批量复用。自动找圆盘/臂以后再做。
    """
    rows, cols = int(shape[0]), int(shape[1])
    if rows <= 0 or cols <= 0:
        raise ValueError("图像形状无效")
    row, col = float(center[0]), float(center[1])
    rr = np.arange(rows, dtype=float)[:, None] - row
    cc = np.arange(cols, dtype=float)[None, :] - col
    mask = np.hypot(rr, cc) <= max(float(radius_px), 0.0)
    length = float(arm_length_px or 0.0)
    width = float(arm_width_px or 0.0)
    vector = None
    if arm_angle_deg is not None:
        # 画面角度：0°=右、90°=下（顺时针）；换成数组行/列时行方向取负
        rad = math.radians(float(arm_angle_deg))
        vector = (-math.sin(rad), math.cos(rad))
    else:
        vector = _ARM_VECTORS.get(str(arm_direction or "").lower())
    if vector is not None and length > 0 and width > 0:
        vr, vc = vector
        along = rr * vr + cc * vc
        perp = -rr * vc + cc * vr
        arm = ((along >= 0) & (along <= length)
               & (np.abs(perp) <= width / 2.0))
        mask |= arm
    return mask


def mask_stats(mask) -> dict:
    """掩膜统计（日志/报告用）。"""
    arr = _as_bool_mask(mask)
    n = int(arr.sum())
    total = int(arr.size)
    return {"masked_pixels": n, "total_pixels": total,
            "fraction": (n / total if total else 0.0)}
