"""单帧数据体检（2026-12-02）：积分/精修前先看这一帧是不是"坏数据"。

只做便宜、确定的统计，不判物理模型：
  * 饱和像素比例（>= 探测器上限，默认 16-bit 的 65535）；
  * 全零/死像素比例；
  * 总计数、最大值、被掩膜比例。

输出列名固定为 `qc_*`，批处理 CSV 与 `fit_summary.txt` 直接读。
`qc_flag` 只做粗分类：
  * `no_beam`   —— 有效区一个计数都没有（没束流/空帧）；
  * `saturated` —— 饱和像素超过 `sat_warn_frac`（默认 0.2%）；
  * `mostly_zero` —— 零值像素超过 `zero_warn_frac`（默认 95%）；
  * `ok`        —— 以上都不是。

**只标记，不自动丢帧**：阈值是经验值，直接跳过会悄悄改变分析口径。
"""
from __future__ import annotations

import numpy as np


def frame_quality(image, mask=None, *, saturation=65535.0,
                  sat_warn_frac=0.002, zero_warn_frac=0.95) -> dict:
    """返回 dict：qc_total / qc_max / qc_sat_frac / qc_zero_frac /
    qc_masked_frac / qc_flag。

    mask=True 的像素（beamstop/坏点）不计入统计；全部被遮时按
    no_beam 处理，不拿 0 去除。
    """
    img = np.asarray(image, dtype=float)
    if img.ndim != 2:
        raise ValueError("帧体检需要 2D 图像")
    n_total = int(img.size)
    valid = np.ones(img.shape, dtype=bool)
    if mask is not None:
        m = np.asarray(mask, dtype=bool)
        if m.shape == img.shape:
            valid = ~m
    n_valid = int(valid.sum())
    masked_frac = (1.0 - n_valid / n_total) if n_total else 0.0
    if n_valid == 0:
        return {"qc_total": 0.0, "qc_max": 0.0, "qc_sat_frac": 1.0,
                "qc_zero_frac": 1.0, "qc_masked_frac": masked_frac,
                "qc_flag": "no_beam"}
    vals = img[valid]
    finite = vals[np.isfinite(vals)]
    if finite.size == 0:
        return {"qc_total": 0.0, "qc_max": 0.0, "qc_sat_frac": 1.0,
                "qc_zero_frac": 1.0, "qc_masked_frac": masked_frac,
                "qc_flag": "no_beam"}
    total = float(finite.sum())
    peak = float(finite.max())
    sat = float(np.mean(finite >= float(saturation))) if saturation > 0 else 0.0
    zero = float(np.mean(finite <= 0.0))
    if peak <= 0.0 or total <= 0.0:
        flag = "no_beam"
    elif sat > float(sat_warn_frac):
        flag = "saturated"
    elif zero > float(zero_warn_frac):
        flag = "mostly_zero"
    else:
        flag = "ok"
    return {"qc_total": total, "qc_max": peak,
            "qc_sat_frac": sat, "qc_zero_frac": zero,
            "qc_masked_frac": masked_frac, "qc_flag": flag}
