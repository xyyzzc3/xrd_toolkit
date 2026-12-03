"""CIF 相说明（2026-12-04）。

给相库预览和候选表做“防呆”：同名/近似名的 CIF 很容易看混，例如
Ti3AlC2（MAX 相）和 Ti3C2Al（Al 端基 MXene 模板）。这里统一给出
化学式、晶胞参数、Cu Kα1 下第一根强峰/最强峰位置，帮助用户确认
自己选的到底是哪个结构。

只读结构信息，不参与打分；解析失败返回 error，不抛异常。
"""
from __future__ import annotations

from pathlib import Path

from xrd_toolkit.simulation import load_structure
from xrd_toolkit.simulation import phase_search as ps
from xrd_toolkit.simulation.cell_refine import crystal_system

_CACHE = {}


def describe_cif(path, *, wavelength_a=1.5406, tmin=5.0, tmax=90.0):
    """返回 CIF 的 formula / lattice / first_strong_tth / strongest_tth。"""
    p = Path(path)
    try:
        stat = p.stat()
        key = (str(p.resolve()), stat.st_mtime_ns, float(wavelength_a),
               float(tmin), float(tmax))
    except OSError as err:
        return {"error": str(err)}
    if key in _CACHE:
        return dict(_CACHE[key])
    try:
        structure = load_structure(str(p))
        formula = structure.composition.reduced_formula
        lattice = structure.lattice
        d0, inten = ps.reflection_data(
            structure, float(wavelength_a), float(tmin), float(tmax))
        keep = inten >= 0.05
        d0, inten = d0[keep], inten[keep]
        if d0.size:
            tth, _ = ps.scaled_positions(
                d0, inten, float(wavelength_a), 1.0, 0.0)
            first = float(min(tth))
            strongest = float(tth[int(abs(inten).argmax())])
        else:
            first = strongest = float("nan")
        info = {
            "formula": str(formula),
            "system": crystal_system(lattice),
            "a": float(lattice.a),
            "b": float(lattice.b),
            "c": float(lattice.c),
            "first_strong_tth": first,
            "strongest_tth": strongest,
        }
    except Exception as err:                     # noqa: BLE001
        info = {"error": str(err)}
    _CACHE[key] = dict(info)
    return info


def format_cif_info(info) -> str:
    """一行短说明；解析失败时返回空串。"""
    if not info or info.get("error"):
        return ""
    return (f"{info['formula']} · {info['system']} · "
            f"a={info['a']:.3f} Å c={info['c']:.3f} Å · "
            f"第一强峰 {info['first_strong_tth']:.2f}° / "
            f"最强峰 {info['strongest_tth']:.2f}°（Cu Kα1）")
