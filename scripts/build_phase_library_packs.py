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
VERSION = "1.1"

# 内置精选相库逐文件来源（与 data/phase_library/SOURCES.md 保持一致）
COD_IDS = {
    "Al2O3_corundum.cif": "1000032", "CaO_1011095.cif": "1011095",
    "LaB6.cif": "1000055", "Li2CO3.cif": "9008283",
    "LiFePO4_olivine.cif": "4001845",
    "LiMn0.6Fe0.4PO4_olivine.cif": "9004883",
    "LiMnPO4_olivine.cif": "9011037", "MgO_1000053.cif": "1000053",
    "Mn0.6Fe0.4PO4_heterosite.cif": "9000260",
    "Si_diamond.cif": "9008565",
}
MIT_REPOS = {
    "FePO4.cif": "pymatgen-test-files (MIT © 2026 Materialyze.AI)",
    "Li3PO4.cif": "AtomisticSkills (MIT © 2026 Bowen Deng)",
}


def _file_source(name, generated):
    if name in generated:
        if name.startswith(("Ti3C2", "Ti3AlC2")):
            return "XRD Toolkit Ti₃C₂Tₓ/Ti₃AlC₂ 峰位模板（本项目原创，MIT）"
        return "XRD Toolkit 标准原型（pymatgen 生成，本项目原创，MIT）"
    if name in COD_IDS:
        return "COD %s（CC0 1.0；引用见 CIF 头部原始文献）" % COD_IDS[name]
    if name in MIT_REPOS:
        return MIT_REPOS[name]
    return "XRD Toolkit 标准原型（pymatgen 生成，本项目原创，MIT）"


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


def _mxene_template(c_angstrom, term="O"):
    """Ti3C2Tx 峰位模板（2026-12-02）。

    不是实验结构，也不是严格的 P63/mmc 晶体模型：用同一 in-plane 位置的
    Ti/C/O(F) 层、两个对称半层构造，只保证 (00l) 与 (100)/(110) 的峰位；
    组成简化为 TiCO，**只用于峰位筛相**，不能做定量/精修。c 变体覆盖
    Cu Kα 下 (002) 约 5–9° 的层间距范围。

    `term="Al"` 是用户特别要求的 Al 端基计算模型（Ti3C2Al 类），不是
    标准 MXene 端基，也不是实验结构。
    """
    lat = Lattice.hexagonal(3.05, float(c_angstrom))
    species, coords = [], []
    for base, sign in ((0.0, 1.0), (0.5, -1.0)):
        species.append("Ti")
        coords.append([0.0, 0.0, base - sign * 0.02])
        species.append("C")
        coords.append([0.0, 0.0, base])
        if term == "Al":
            species.append("Al")
            coords.append([0.0, 0.0, base + sign * 0.03])
        else:
            species.append("O" if term in ("O", "OH") else "F")
            coords.append([0.0, 0.0, base + sign * 0.02])
        if term == "OH":
            species.append("H")
            coords.append([0.0, 0.0, base + sign * 0.05])
    return Structure(lat, species, coords)


def _ti3alc2_template():
    """Ti3AlC2 MAX 相标准结构（2026-12-04）。

    P6₃/mmc、a=3.075 Å、c=18.578 Å；Wyckoff：Ti 2a + Ti 4f(z=0.128)、
    Al 2b(1/4)、C 4f(z=0.064)。这是标准 MAX 相结构，用于和
    PDF 52-0875 对照；本库仍只把它用于**峰位筛相**，不做定量/精修。
    """
    lat = Lattice.hexagonal(3.075, 18.578)
    return Structure.from_spacegroup(
        "P63/mmc", lat, ["Ti", "Ti", "Al", "C"],
        [[0, 0, 0], [1 / 3, 2 / 3, 0.128],
         [0, 0, 0.25], [1 / 3, 2 / 3, 0.064]])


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
    **{f"Ti3C2Tx_c{c}.cif": (lambda c=c: _mxene_template(c, "O"))
       for c in (20, 22, 25, 28, 30, 32, 35)},
    "Ti3C2Tx_OH_c25.cif": lambda: _mxene_template(25, "OH"),
    "Ti3C2Tx_F_c25.cif": lambda: _mxene_template(25, "F"),
    "Ti3C2Al_template_c25.cif": lambda: _mxene_template(25, "Al"),
    "Ti3AlC2_template.cif": _ti3alc2_template,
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
    {
        "id": "mxene-2d",
        "name": "MXene / Ti₃C₂Tₓ",
        "materials": ["MXene", "二维材料", "Ti3C2Tx"],
        "description": "Ti₃C₂Tₓ 峰位模板：c=20–35 Å 覆盖 (002) 层间距变化；"
                       "O/OH/F 端基，另含 Ti₃C₂Al 计算模型和 Ti₃AlC₂ MAX "
                       "相模板。仅峰位筛相，不代表真实层间水/端基比例，"
                       "不能定量或精修。",
        "files": ("Ti3C2Tx_c20.cif", "Ti3C2Tx_c22.cif",
                  "Ti3C2Tx_c25.cif", "Ti3C2Tx_c28.cif",
                  "Ti3C2Tx_c30.cif", "Ti3C2Tx_c32.cif",
                  "Ti3C2Tx_c35.cif", "Ti3C2Tx_OH_c25.cif",
                  "Ti3C2Tx_F_c25.cif", "Ti3C2Al_template_c25.cif",
                  "Ti3AlC2_template.cif"),
    },
)


def _sources_text(pack, generated_names):
    if pack["id"] == "mxene-2d":
        origin = ("本库全部由 XRD Toolkit 按 **峰位模板**生成：Ti₃C₂Tₓ "
                  "c=20–35 Å 覆盖不同层间距，O/OH/F 端基；另含用户要求的 "
                  "Ti₃C₂Al 计算模型（Al 端基，非标准/非实验）和 Ti₃AlC₂ "
                  "MAX 相模板（MXene 前驱/残留）。它不是实验结构，"
                  "端基比例/层间水/堆垛无序都没有建模，**只用于峰位筛相，"
                  "不能用于定量或精修**。")
    else:
        origin = ("来源：XRD Toolkit 内置精选相库（COD / 仓库参考 CIF / "
                  "pymatgen 标准原型）。详细来源见软件内 "
                  "`data/phase_library/SOURCES.md`。")
    lines = [
        f"# {pack['name']}（扩展相库）",
        "",
        origin,
        "",
    ]
    if generated_names:
        if pack["id"] == "mxene-2d":
            intro = ("以下文件是 Ti₃C₂Tₓ 峰位模板（不是实验 CIF，也不是"
                     "完整空间群模型）：只保证 (002)/(004) 与 (100)/(110) "
                     "峰位，用于峰位筛相，不要拿它做定量/精修：")
        else:
            intro = ("以下文件不是实验 CIF，而是按标准空间群/常用晶胞参数"
                     "生成的原型结构，只用于峰位筛相，不要拿它做定量/精修：")
        lines += [
            "## 本次新增的原型结构",
            "",
            intro,
            "",
        ]
        lines += [f"- `{name}`" for name in sorted(generated_names)]
        lines += [""]
    lines += [
        "## 逐文件来源",
        "",
        "| 文件 | 来源与许可 |",
        "|---|---|",
    ]
    for name in pack["files"]:
        lines.append("| `%s` | %s |" % (
            name, _file_source(name, set(generated_names))))
    lines += [
        "",
        "## 许可与引用",
        "",
        "- **COD**（Crystallography Open Database，https://www.crystallography.net/cod/）：",
        "  数据置于公有领域，以 CC0 1.0 发布；请引用各 CIF 头部对应的原始文献。",
        "- **MIT 仓库参考 CIF**：pymatgen-test-files（MIT © 2026 Materialyze.AI）、",
        "  AtomisticSkills（MIT © 2026 Bowen Deng）；声明随 THIRD_PARTY_NOTICES.txt 分发。",
        "- **本项目原创原型/峰位模板**：随 XRD Toolkit（MIT 许可）发布，只用于峰位筛相。",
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
        "license": "COD CC0 1.0 / pymatgen prototypes (MIT); see SOURCES.md",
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
                "license": "COD CC0 1.0 / pymatgen prototypes (MIT); see SOURCES.md",
                "cif_count": len(pack["files"]),
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "url": zip_path.name,
            })
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    # 保留 index.json 里由 publish_phase_library.py 发布的其它扩展库（如
    # salt-phases / mineral-phases），只替换本脚本负责的 5 个方向库。
    existing_path = OUT / "index.json"
    kept = []
    if existing_path.is_file():
        try:
            old = json.loads(existing_path.read_text(encoding="utf-8"))
            built_ids = {e["id"] for e in entries}
            kept = [e for e in old.get("libraries", [])
                    if isinstance(e, dict) and e.get("id") not in built_ids]
        except (OSError, ValueError):
            kept = []
    manifest = {"version": 1, "updated": "2026-12-18",
                "libraries": entries + kept}
    (OUT / "index.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    for entry in entries:
        print(f"{entry['id']}: {entry['cif_count']} CIF, "
              f"{entry['size'] / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
