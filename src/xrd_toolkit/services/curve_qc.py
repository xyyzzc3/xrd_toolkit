"""1D 曲线体检：找“孤立尖峰/疑似未掩膜坏点”（2026-12-02）。

热像素/坏点在 1D 积分后通常表现为 1–3 个采样点的尖峰：比左右邻点高很多，
但不像真实布拉格峰那样有连续展宽。这里只做**提示**，不改数据、不自动遮；
真正遮罩仍在掩膜工作台完成。算法刻意保守，避免把窄而真实的峰标成坏点。
"""
from __future__ import annotations

import numpy as np


def find_isolated_spikes(tth, intensity, *, max_cluster=3,
                         neighbor_ratio=2.5, sigma_k=8.0):
    """返回 (positions, clusters)。

    positions : 被判定为孤立尖峰的 2θ 数组
    clusters  : [(lo, hi, peak_2theta, peak_value), ...] 便于显示摘要
    """
    tth = np.asarray(tth, dtype=float)
    y = np.asarray(intensity, dtype=float)
    good = np.isfinite(tth) & np.isfinite(y)
    if np.count_nonzero(good) < 12:
        return np.array([]), []
    tth, y = tth[good], y[good]
    if y.size < 12:
        return np.array([]), []
    # 噪声尺度：一阶差分的 MAD（对孤立尖峰不敏感）
    diff = np.diff(y)
    med = float(np.median(diff))
    sigma = 1.4826 * float(np.median(np.abs(diff - med))) or 1.0
    flags = np.zeros(y.size, dtype=bool)
    # 用 i±2 作参考：坏点常是 1–3 个相邻像素，若只看紧邻会被“同伴”
    # 抬高；真实峰在 ±2 点处仍明显高于底，不会被误报。
    for i in range(2, y.size - 2):
        neigh = max(abs(y[i - 2]), abs(y[i + 2]), 1.0)
        jump = y[i] - max(y[i - 2], y[i + 2])
        if (y[i] > 0 and y[i] / neigh >= neighbor_ratio
                and jump >= sigma_k * sigma):
            flags[i] = True
    positions = []
    clusters = []
    i = 0
    while i < y.size:
        if not flags[i]:
            i += 1
            continue
        j = i
        while j + 1 < y.size and flags[j + 1]:
            j += 1
        if j - i + 1 <= max_cluster:
            k = i + int(np.argmax(y[i:j + 1]))
            peak_val = float(y[k])
            # 窄而真实的布拉格峰（FWHM 只有 3~4 个采样点）在峰顶也会
            # 满足 ±2 点比值判据：两侧 i-1 / j+1 仍有明显肩部、且高于
            # 更外侧的 i-2 / j+2；孤立坏点/热像素的两侧紧邻会直接掉回
            # 本底（实测海水 NaCl 31.94° 窄峰曾被误报）。
            has_shoulders = False
            if i > 0 and j + 1 < y.size:
                left, left_out = float(y[i - 1]), float(y[max(0, i - 2)])
                right, right_out = float(y[j + 1]), float(y[min(y.size - 1, j + 2)])
                has_shoulders = (
                    left >= 0.22 * peak_val and right >= 0.22 * peak_val
                    and left > left_out and right > right_out)
            if not has_shoulders:
                positions.append(tth[i:j + 1])
                clusters.append((float(tth[i]), float(tth[j]),
                                 float(tth[k]), peak_val))
        i = j + 1
    if not positions:
        return np.array([]), []
    return np.concatenate(positions), clusters
