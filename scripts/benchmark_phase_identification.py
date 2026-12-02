#!/usr/bin/env python3
"""真实帧物相筛选回归（2026-12-03，手工跑，不进 CI）。

用仓库 data/ 下的真实 LMFP 帧（本地数据，.gitignore 忽略）走和生产
一致的路径：热像素掩膜 → 1D 积分 → 寻峰 → 整库筛相。输出每帧前几名
和预期主相，用来盯住以下回归：

  * LMFP 帧必须排第一（required = Li Mn Fe P O）；
  * 未加化学约束时允许标准/衬底相参与，但加约束后主相不能被 FePO4
    或简单立方相压掉；
  * 结果里同时给峰位分、化学因子、相对分，便于看“为什么第一”。

不把真实 tif 放进仓库；CI 里没有 data/LMFP_*.tif 时本脚本只做说明
并退出 0，真正的回归由 tests/test_analyze.py 的合成/真实峰列表覆盖。

用法：
    python scripts/benchmark_phase_identification.py
    python scripts/benchmark_phase_identification.py --required "Li Mn Fe P O"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from xrd_toolkit import config                         # noqa: E402
from xrd_toolkit.simulation import phase_search as ps  # noqa: E402


DEFAULT_IMAGES = (
    ROOT / "data" / "LMFP_1_atten0-00029.tif",
    ROOT / "data" / "LMFP_1_atten0-00031.tif",
)
DEFAULT_LIB = ROOT / "data" / "phase_library"
GEOM_NAME = "lmfp1_lab6"
EXPECTED = "LiMn0.6Fe0.4PO4_olivine.cif"


def _relative(matches):
    if not matches:
        return []
    top = max(float(m.score) for m in matches) or 1.0
    return [(m, float(m.score) / top) for m in matches]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--images", nargs="*", type=Path,
                    default=list(DEFAULT_IMAGES))
    ap.add_argument("--lib", type=Path, default=DEFAULT_LIB)
    ap.add_argument("--required", default="Li Mn Fe P O")
    ap.add_argument("--top", type=int, default=5)
    args = ap.parse_args()

    images = [p for p in args.images if p.is_file()]
    if not images:
        print("没有 data/LMFP_*.tif（本地数据被 .gitignore 忽略）；"
              "跳过真实帧回归。")
        return 0

    try:
        import fit_lmfp as fl
    except ImportError as err:
        print(f"无法导入 scripts/fit_lmfp.py：{err}")
        return 1

    geom = config.get_config(GEOM_NAME)["geometry"]
    required = args.required.strip()
    failed = 0
    for path in images:
        print(f"\n=== {path.name} ===")
        t, y = fl.load_1d(path, geom, hot_mask=True)
        obs = ps.observed_peaks(t, y)
        matches = ps.screen_phases(
            obs, args.lib, geom["wavelength_m"] * 1e10,
            float(t.min()), float(t.max()), 0.0,
            skip_names=(), required=required)
        rows = _relative(matches)
        if not rows:
            print("没有候选相")
            failed += 1
            continue
        for i, (match, rel) in enumerate(rows[:args.top], start=1):
            print(f"  {i}. {match.path.name:34s} "
                  f"相对 {rel:.3f}  峰位 {match.peak_score:.3f}  "
                  f"化学 {match.chemistry_factor:.2f}  "
                  f"cov {match.coverage:.2f} / pur {match.purity:.2f}")
        if rows[0][0].path.name != EXPECTED:
            failed += 1
            print(f"  FAIL: 预期 {EXPECTED} 第一")
    print(f"\n真实帧：{len(images)} 张，失败 {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
