"""外部 1D 曲线读取（2026-12-02，2026-12-03 加仪器格式）。

两列文本是 XRD 软件之间最通用的交换格式：导出的一列 2θ、一列强度，
前面可能有 `#` 说明块，分隔符可能是空格 / 逗号 / 制表符 / 分号。
GSAS 的 `.xye` 会多一列误差，这里只取前两列（误差暂不参与拟合）。

仪器格式：
  * Bruker `.uxd`：头之后两列 2θ/强度；
  * Rigaku `.ras`：`*RAS_INT_START…*RAS_INT_END` 之间 2θ/强度(/sigma)；
  * Rigaku `.asc`：`*START/*STEP/*COUNT` 头 + 强度数据块（自动重建 2θ）。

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


def _finish(rows):
    """统一收尾：排序、去掉非有限点、检查有效点数。"""
    arr = np.asarray(rows, dtype=float)
    if arr.ndim != 2 or arr.shape[0] < 20:
        raise ValueError("有效数据行少于 20 行（要两列：2θ, 强度）")
    arr = arr[np.isfinite(arr).all(axis=1)]
    arr = arr[np.argsort(arr[:, 0])]
    if arr.shape[0] < 20:
        raise ValueError("有效数据行少于 20 行（要两列：2θ, 强度）")
    return arr[:, 0].copy(), arr[:, 1].copy()


def _read_lines(path):
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        return fh.readlines()


def _load_columns(path):
    """通用两列/三列文本：跳过注释/表头，取前两列。"""
    rows = []
    for line in _read_lines(path):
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
    return _finish(rows)


def _load_uxd(path):
    """Bruker .uxd：`_...` 头之后是两列 2θ/强度。"""
    rows = []
    for line in _read_lines(path):
        parts = re.split(r"[,\s;]+", line.strip())
        if len(parts) < 2:
            continue
        try:
            rows.append((float(parts[0]), float(parts[1])))
        except ValueError:
            continue
    return _finish(rows)


def _load_ras(path):
    """Rigaku .ras：只读 *RAS_INT_START / *RAS_INT_END 之间的数据。"""
    lines = _read_lines(path)
    start = end = None
    for i, line in enumerate(lines):
        upper = line.strip().upper()
        if upper.startswith("*RAS_INT_START"):
            start = i + 1
        elif upper.startswith("*RAS_INT_END") and start is not None:
            end = i
            break
    if start is None:
        return _load_columns(path)
    rows = []
    for line in lines[start:end]:
        parts = re.split(r"[,\s;]+", line.strip())
        if len(parts) < 2:
            continue
        try:
            rows.append((float(parts[0]), float(parts[1])))
        except ValueError:
            continue
    return _finish(rows)


def _asc_header_float(lines, key):
    prefix = "*" + key.upper()
    for line in lines:
        s = line.strip()
        if not s.upper().startswith(prefix):
            continue
        if "=" not in s:
            continue
        token = s.split("=", 1)[1].strip().split()[0]
        try:
            return float(token)
        except ValueError:
            return None
    return None


def _load_asc(path):
    """Rigaku .asc：*START/*STEP/*COUNT 头 + 每行 4 个强度的数据块。"""
    lines = _read_lines(path)
    start = _asc_header_float(lines, "START")
    step = _asc_header_float(lines, "STEP")
    count = _asc_header_float(lines, "COUNT")
    if start is None or step is None:
        return _load_columns(path)
    data_start = None
    for i, line in enumerate(lines):
        if line.strip().upper().startswith("*COUNT"):
            data_start = i + 1
            break
    if data_start is None:
        data_start = 0
    values = []
    for line in lines[data_start:]:
        s = line.strip()
        if not s:
            continue
        if s.startswith("*"):
            if s.upper().startswith(("*END", "*EOF")):
                break
            continue
        for token in re.split(r"[,\s;]+", s):
            if not token:
                continue
            try:
                values.append(float(token))
            except ValueError:
                continue
    if count is not None:
        values = values[:int(round(count))]
    n = len(values)
    if n < 20:
        raise ValueError("Rigaku .asc 数据点少于 20（检查 *COUNT 数据块）")
    tth = start + step * np.arange(n, dtype=float)
    rows = list(zip(tth, values))
    return _finish(rows)


def load_curve_file(path) -> tuple:
    """读 1D 曲线，返回 (tth, intensity)；支持通用两列 + 三种仪器格式。

    * 通用 .txt/.csv/.dat/.xy/.chi/.xye：两列/三列文本；
    * Bruker `.uxd`：头之后两列 2θ/强度；
    * Rigaku `.ras`：*RAS_INT_START…*RAS_INT_END 之间的 2θ/强度(/sigma)；
    * Rigaku `.asc`：*START/*STEP/*COUNT 头 + 强度数据块。

    读不动 / 有效点太少 → ValueError（人话，GUI 直接显示）。
    """
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".uxd":
        return _load_uxd(p)
    if suffix == ".ras":
        return _load_ras(p)
    if suffix == ".asc":
        return _load_asc(p)
    return _load_columns(p)
