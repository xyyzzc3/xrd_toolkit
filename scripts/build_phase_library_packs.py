#!/usr/bin/env python3
"""构建可下载的扩展相库（2026-12-02）。

把 `data/phase_library` 里已有的精选 CIF 按材料方向分组，另加几张按标准
原型生成的结构（NCM / 钠电类似物 / Li2S），打包成 zip，写到
`docs/phase_libraries/`（GitHub Pages 直接提供下载），并生成
`index.json` manifest（含 SHA256）。

生成的原型只用于**峰位筛相**——晶胞/原子位置是常用原型值，不是精修用
的实验结构；每个 zip 里都带 SOURCES.md 说明来源与边界。

跑法：
    python scripts/build_phase_library_packs.py
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pymatgen.core import Element, Lattice, Structure          # noqa: E402
from pymatgen.io.cif import CifWriter                           # noqa: E402

from xrd_toolkit.simulation import load_structure               # noqa: E402

LIB = ROOT / "data" / "phase_library"
OUT = ROOT / "docs" / "phase_libraries"
VERSION = "1.0"


def _layered(alkali, tm, *, a=2.87, c=14.2):
    lat = Lattice.hexagonal(a, c)
    struct = Structure.from_spacegroup(
        "R-3m", lat, [alkali, tm, "O"],
        [[0, 0, 0.5], [0, 0, 0], [0, 0, 0.24]])
    return struct


def _disordered_layered(alkali, species, *, a=2.87, c=14.2):
    struct = _layered(alkali, species[0], a=a, c=c)
    for site in struct:
        if species[0] in site.species:
            site.species = dict(species[1])
    return struct


def _na_olivine(src_name):
    struct = load_structure(str(LIB / src_name))
    struct.replace_species({Element("Li"): Element("Na")})
    return struct


def _li2s():
    return Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(5.72), ["Li", "S"],
        [[0.25, 0.25, 0.25], [0, 0, 0]])


GENERATED = {
    "NCM111_layered.cif": lambda: _disordered_layered(
        "Li", ("Ni", {Element("Ni"): 1 / 3, Element("Co"): 1 / 3,
                      Element("Mn"): 1 / 3})),
    "NCM811_layered.cif": lambda: _disordered_layered(
        "Li", ("Ni", {Element("Ni"): 0.8, Element("Co"): 0.1,
                      Element("Mn"): 0.1})),
    "NCA_layered.cif": lambda: _disordered_layered(
        "Li", ("Ni", {Element("Ni"): 0.8, Element("Co"): 0.15,
                      Element("Al"): 0.05})),
    "NaFePO4_olivine.cif": lambda: _na_olivine("LiFePO4_olivine.cif"),
    "NaMnPO4_olivine.cif": lambda: _na_olivine("LiMnPO4_olivine.cif"),
    "NaCoO2_layered.cif": lambda: _layered("Na", "Co"),
    "NaMnO2_layered.cif": lambda: _layered("Na", "Mn"),
    "Li2S_antifluorite.cif": _li2s,
}

PACKS = (
    {
        "id": "battery-cathodes",
        "name": "锂电正极",
        "materials": ["锂离子电池", "钠离子电池", "正极"],
        "description": "层状 / 橄榄石 / 尖晶石正极与钠电类似物；"
                       "NCM 与钠电为原型结构，仅供筛相",
        "files": ("LiFePO4_olivine.cif", "LiMnPO4_olivine.cif",
                  "LiMn0.6Fe0.4PO4_olivine.cif",
                  "Mn0.6Fe0.4PO4_heterosite.cif", "FePO4.cif",
                  "LiCoO2_layered.cif", "LiNiO2_layered.cif",
                  "LiMn2O4_spinel.cif", "NCM111_layered.cif",
                  "NCM811_layered.cif", "NCA_layered.cif",
                  "NaFePO4_olivine.cif", "NaMnPO4_olivine.cif",
                  "NaCoO2_layered.cif", "NaMnO2_layered.cif"),
    },
    {
        "id": "battery-anodes-electrolytes",
        "name": "负极与电解质",
        "materials": ["锂离子电池", "负极", "电解质"],
        "description": "石墨/硅负极、锂盐与电解质常见晶相；Li2S 为原型结构",
        "files": ("Graphite.cif", "Si_diamond.cif", "Li2CO3.cif",
                  "Li3PO4.cif", "LiF.cif", "Li2S_antifluorite.cif",
                  "TiO2_anatase.cif"),
    },
    {
        "id": "metals-collectors",
        "name": "金属与集流体",
        "materials": ["集流体", "金属", "标样"],
        "description": "常见金属集流体、基片与 LaB₆ 标样",
        "files": ("Al_fcc.cif", "Cu_fcc.cif", "Ni_fcc.cif",
                  "Ag_fcc.cif", "Au_fcc.cif", "Fe_bcc.cif",
                  "Ti_hcp.cif", "Zn_hcp.cif", "Mg_hcp.cif",
                  "LaB6.cif"),
    },
    {
        "id": "oxides-ceramics",
        "name": "氧化物与陶瓷",
        "materials": ["氧化物", "催化", "陶瓷"],
        "description": "常见氧化物、硫化物与陶瓷相，适合做杂质/载体/催化初筛",
        "files": ("Al2O3_corundum.cif", "CeO2_fluorite.cif",
                  "TiO2_rutile.cif", "TiO2_anatase.cif",
                  "ZnO_wurtzite.cif", "Fe2O3_hematite.cif",
                  "Fe3O4_magnetite.cif", "NiO_rocksalt.cif",
                  "MnO_rocksalt.cif", "MgO_1000053.cif",
                  "CaO_1011095.cif", "SnO2_cassiterite.cif",
                  "Cu2O_cuprite.cif", "MoS2.cif", "FeS2_pyrite.cif"),
    },
)


def _sources_text(pack, generated_names):
    lines = [
        f"# {pack['name']}（扩展相库）",
        "",
        "来源：XRD Toolkit 内置精选相库（COD / 仓库参考 CIF / pymatgen "
        "标准原型）。详细来源见软件内 `data/phase_library/SOURCES.md`。",
        "",
    ]
    if generated_names:
        lines += [
            "## 本次新增的原型结构",
            "",
            "以下文件不是实验 CIF，而是按标准空间群/常用晶胞参数生成的"
            "原型结构，只用于峰位筛相，不要拿它做定量/精修：",
            "",
        ]
        lines += [f"- `{name}`" for name in sorted(generated_names)]
        lines += [""]
    lines += [
        "## 许可",
        "",
        "COD 数据为开放获取，使用时请按 COD 要求引用原始文献；"
        "pymatgen 生成的原型结构可自由使用。",
    ]
    return "\n".join(lines) + "\n"


def build_pack(pack, staging_root: Path) -> Path:
    name = pack["id"]
    folder = staging_root / name
    folder.mkdir(parents=True)
    generated = []
    for filename in pack["files"]:
        if filename in GENERATED:
            struct = GENERATED[filename]()
            CifWriter(struct, symprec=None).write_file(str(folder / filename))
            generated.append(filename)
        else:
            shutil.copy2(LIB / filename, folder / filename)
    for cif in sorted(folder.glob("*.cif")):
        load_structure(str(cif))          # 构建时就验一遍能读
    info = {
        "id": name,
        "name": pack["name"],
        "description": pack["description"],
        "materials": list(pack["materials"]),
        "version": VERSION,
        "license": "COD / pymatgen prototypes; see SOURCES.md",
        "cif_count": len(list(folder.glob("*.cif"))),
    }
    (folder / "library.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    (folder / "SOURCES.md").write_text(
        _sources_text(pack, generated), encoding="utf-8")
    target = OUT / f"{name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.iterdir()):
            zf.write(path, arcname=path.name)
    return target


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="xrd_packs_"))
    entries = []
    try:
        for pack in PACKS:
            zip_path = build_pack(pack, staging)
            data = zip_path.read_bytes()
            entries.append({
                "id": pack["id"],
                "name": pack["name"],
                "description": pack["description"],
                "materials": list(pack["materials"]),
                "version": VERSION,
                "license": "COD / pymatgen prototypes; see SOURCES.md",
                "cif_count": len(pack["files"]),
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "url": zip_path.name,
            })
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    manifest = {"version": 1, "updated": "2026-12-02",
                "libraries": entries}
    (OUT / "index.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    for entry in entries:
        print(f"{entry['id']}: {entry['cif_count']} CIF, "
              f"{entry['size'] / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
