#!/usr/bin/env python3
"""混合相峰位认相：扣主相后对剩余峰再筛（通用，2026-12-03）。

用法：
    python scripts/screen_residual_phases.py curve.txt \
        --library data/phase_library --main-phase NaCl --zero 0.185

流程全部在 `xrd_toolkit.services.residual_phase_id`：
  1. 稳健基线 + kσ 寻峰，按目标靶材合并 Kα2 肩；
  2. 用主相 CIF 扣掉它匹配的观测峰（固定晶胞，零位可自动估计）；
  3. 对剩余峰再筛相，给每个候选"最强 8 条理论线命中几条"
     （strong_hits；比未加权 coverage 更抗噪声）；
  4. 对候选做峰位晶胞精修（只验证，不作为最终晶胞）；
  5. 写报告 + CSV。物相工作台的 [扣主相再筛] 用同一套逻辑。

这是给"认相"用的通用工具：候选相必须自己解释足够多的**强**观测峰，
匹配 1–2 根只能算疑似；报告同时列出未解释峰，方便人工判断。
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

from xrd_toolkit import config, paths                  # noqa: E402
from xrd_toolkit.services.curve_loader import load_curve_file  # noqa: E402
from xrd_toolkit.services.residual_phase_id import (   # noqa: E402
    DEFAULT_MIN_DISTANCE, DEFAULT_MIN_FRACTION, DEFAULT_SIGMA,
    run_residual_screen)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("curve", type=Path, help="两列文本：2θ, 强度")
    ap.add_argument("--library", type=Path, default=None,
                    help="相库目录（默认 = 内置精选相库）")
    ap.add_argument("--main-phase", required=True,
                    help="主相文件名关键字（必填，避免任何材料专用默认）")
    ap.add_argument("--main-scale", type=float, default=1.0)
    ap.add_argument("--target", choices=sorted(config.ANODES), default="Cu",
                    help="实验室靶材（默认 Cu）；Kα1/Kα2 按它算")
    ap.add_argument("--wavelength", type=float, default=None,
                    help="手动 Kα1 波长（Å）；给了就不再按 --target 合并 Kα2")
    ap.add_argument("--zero", type=float, default=None,
                    help="2θ 零位；省略 = 用选中主相自动估计")
    ap.add_argument("--tolerance", type=float, default=0.12)
    ap.add_argument("--sigma", type=float, default=DEFAULT_SIGMA)
    ap.add_argument("--min-fraction", type=float,
                    default=DEFAULT_MIN_FRACTION)
    ap.add_argument("--min-distance", type=float,
                    default=DEFAULT_MIN_DISTANCE)
    ap.add_argument("--tmin", type=float, default=0.0,
                    help="忽略该 2θ 以下的峰（默认 0 = 全用）")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--output-dir", type=Path, default=None)
    args = ap.parse_args()

    lib = Path(args.library) if args.library else paths.phase_library_dir()
    if not lib.is_dir():
        print(f"相库目录不存在：{lib}")
        return 1
    matches = sorted(lib.glob(f"*{args.main_phase}*"))
    if not matches:
        print(f"相库里没有主相 {args.main_phase!r} 的 CIF")
        return 1
    main_path = matches[0]

    tth, intensity = load_curve_file(args.curve)
    if args.wavelength is not None:
        wavelength = float(args.wavelength)
        kalpha2_lam = None
    else:
        wav = config.ANODES[args.target]
        wavelength = float(wav["kalpha1_a"])
        kalpha2_lam = (float(wav["kalpha1_a"]), float(wav["kalpha2_a"]))
    try:
        result = run_residual_screen(
            tth, intensity, lib, main_path, wavelength=wavelength,
            kalpha2_lam=kalpha2_lam,
            zero=args.zero, tol=float(args.tolerance),
            sigma_n=float(args.sigma),
            min_fraction=float(args.min_fraction),
            min_distance=float(args.min_distance),
            tmin=float(args.tmin), main_scale=float(args.main_scale),
            top=int(args.top))
    except (ValueError, OSError) as err:
        print(f"扣主相再筛失败：{err}")
        return 1

    out_dir = (Path(args.output_dir) if args.output_dir else
               paths.default_outputs_dir()
               / f"residual_phase_id_{datetime.now():%Y%m%d-%H%M%S}")
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / "phase_id_report.txt"
    csv_path = out_dir / "phase_id_candidates.csv"
    report.write_text(result.report() + "\n", encoding="utf-8")

    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["stage", "rank", "phase", "score", "coverage",
                     "purity", "strong_hits", "strong_total", "scale",
                     "system", "a", "b", "c", "alpha", "beta", "gamma",
                     "rms_deg", "matches"])
        wr.writerow([
            "main", 0, result.main_name,
            "", "", "", "", "", f"{result.main_scale:.6f}",
            "", "", "", "", "", "", "", "", len(result.main_matched)])
        for rank, cand in enumerate(result.candidates, start=1):
            cell = cand.cell
            cell_dict = cell.cell if cell is not None else {}
            wr.writerow([
                "residual", rank, cand.name,
                f"{cand.match.score:.6f}",
                f"{cand.match.coverage:.6f}",
                f"{cand.match.purity:.6f}",
                cand.strong_hits, cand.strong_total,
                f"{cand.match.scale:.6f}",
                cell.system if cell is not None else "",
                f"{cell_dict.get('a', ''):.6f}" if cell is not None else "",
                f"{cell_dict.get('b', ''):.6f}" if cell is not None else "",
                f"{cell_dict.get('c', ''):.6f}" if cell is not None else "",
                f"{cell_dict.get('alpha', ''):.4f}" if cell is not None else "",
                f"{cell_dict.get('beta', ''):.4f}" if cell is not None else "",
                f"{cell_dict.get('gamma', ''):.4f}" if cell is not None else "",
                f"{cell.rms_deg:.6f}" if cell is not None else "",
                len(cell.matches) if cell is not None else 0])

    print(result.report())
    print(f"\n报告：{report}")
    print(f"CSV：{csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
