"""外部 1D 文本曲线读取（2026-12-02）。

两列文本是 XRD 软件之间最通用的交换格式：导出的一列 2θ、一列强度，
前面可能有 `#` 说明块，分隔符可能是空格 / 逗号 / 制表符 / 分号。
GSAS 的 `.xye` 会多一列误差，这里只取前两列（误差暂不参与拟合）。

解析口径与物相页原来的 `_load_text_curve` 一致，额外接受三列：
  * 跳过空行与 `#` 注释行；
  * 非数字行（CSV 表头等）跳过；
  * 少于 20 个有效点视为坏文件；
  * 按 2θ 升序排好再返回（画图 / 寻峰都假定升序）。
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np


def load_curve_file(path) -> tuple:
    """读两列（或三列）文本曲线，返回 (tth, intensity) 两个 float 数组。

    读不动 / 有效点太少 → ValueError（人话，GUI 直接显示）。
    """
    rows = []
    p = Path(path)
    with open(p, encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = re.split(r"[,\s;]+", line)
            if len(parts) < 2:
                continue
            try:
                rows.append((float(parts[0]), float(parts[1])))
            except ValueError:
                continue                      # 表头 / 单位行 / 坏行
    if len(rows) < 20:
        raise ValueError("有效数据行少于 20 行（要两列：2θ, 强度）")
    arr = np.asarray(rows, dtype=float)
    arr = arr[np.argsort(arr[:, 0])]
    return arr[:, 0].copy(), arr[:, 1].copy()
