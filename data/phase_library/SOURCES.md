# 内置精选相库来源（2026-12-18 核对）

这套相库随软件包发布，供物相工作台的 `[内置相库]` 使用：常见无机物、
电池材料、集流体/基片与少量标样，共 41 张 CIF。它**不是**完整晶体学
数据库——用户自己的相库仍可用 `[选目录…]` 指向任意 CIF 目录。

## 来自 Crystallography Open Database（COD，10 张，CC0）

数据来源：<https://www.crystallography.net/cod/>（COD 数据置于公有领域，
以 CC0 1.0 发布；请引用每个条目对应的原始文献，文献信息在各 CIF 文件头）。
文件名尾号即 COD ID：

| 文件 | COD ID | 原始文献（文件头） |
|---|---|---|
| `Al2O3_corundum.cif` | 1000032 | Lutterotti, L. et al. (1990), J. Appl. Crystallogr. |
| `CaO_1011095.cif` | 1011095 | Natta, G. et al. (1929), Gazz. Chim. Ital. |
| `LaB6.cif` | 1000055 | Zavalij, P. 等（COD 1000055）；晶胞改用 NIST SRM 660c 室温值 a = 4.156826 Å（见文件头说明） |
| `Li2CO3.cif` | 9008283 | Effenberger, H. et al. (1979), Z. Kristallogr. |
| `LiFePO4_olivine.cif` | 4001845 | Losey & Rakovan (2013)；按 P1 展开 |
| `LiMn0.6Fe0.4PO4_olivine.cif` | 9004883 | Losey & Rakovan (2004), Can. Mineral.；改成分、按 P1 展开 |
| `LiMnPO4_olivine.cif` | 9011037 | COD 9011037；按 P1 展开 |
| `MgO_1000053.cif` | 1000053 | Sasaki, S. et al. (1979) |
| `Mn0.6Fe0.4PO4_heterosite.cif` | 9000260 | Eventoff, W. et al. (1972), Am. Mineral. 57, 45–51；Mn/Fe 占位改成分 |
| `Si_diamond.cif` | 9008565 | Wyckoff, R. W. G. (1963), Crystal Structures |

## 来自 MIT 许可仓库的参考 CIF（2 张）

| 文件 | 来源 | 许可 |
|---|---|---|
| `FePO4.cif` | <https://github.com/materialsproject/pymatgen-test-files>（`cif/FePO4.cif`，由 pymatgen 生成） | MIT License © 2026 Materialyze.AI |
| `Li3PO4.cif` | <https://github.com/learningmatter-mit/AtomisticSkills>（`skills/mat-xrd-calculator/examples/Li3PO4/Li3PO4.cif`，由 pymatgen 生成） | MIT License © 2026 Bowen Deng |

## 用标准原型生成的结构（29 张，本项目原创，MIT）

以下文件不是实验 CIF，而是用 pymatgen 按标准空间群、Wyckoff 位置和
常用晶胞参数生成的原型结构：

`Ag_fcc`、`Al_fcc`、`Au_fcc`、`CaF2_fluorite`、`CeO2_fluorite`、
`Cu2O_cuprite`、`Cu_fcc`、`Fe2O3_hematite`、`Fe3O4_magnetite`、
`FeS2_pyrite`、`Fe_bcc`、`Graphite`、`KCl`、`LiCoO2_layered`、`LiF`、
`LiMn2O4_spinel`、`LiNiO2_layered`、`Mg_hcp`、`MnO_rocksalt`、`MoS2`、
`NaCl`、`NiO_rocksalt`、`Ni_fcc`、`SnO2_cassiterite`、`TiO2_anatase`、
`TiO2_rutile`、`Ti_hcp`、`ZnO_wurtzite`、`Zn_hcp`
（均带 `.cif` 后缀）

用途是**峰位筛选**：晶胞参数取常用实验值，原子坐标取标准原型；它们
足以判断“这张谱里有没有这个相”，但不能当作精修用的实验结构（要定量/
精修请换真实的实验 CIF）。

## 许可与引用

- COD 数据：公有领域 / CC0 1.0；请引用上表及各 CIF 头部所列原始文献。
- pymatgen-test-files：MIT（© 2026 Materialyze.AI）；AtomisticSkills：MIT
  （© 2026 Bowen Deng）。版权与许可声明随 `THIRD_PARTY_NOTICES.txt` 分发。
- 原创原型结构与本文件：随 XRD Toolkit（MIT 许可）发布。

## 维护

- 新增条目：优先放真实 CIF，并在上表登记来源/ID；不要保留不存在的条目。
- 删除条目：确认没有预设或测试直接引用文件名。
- 生成脚本没有随包保留；需要重建时按上面的原型/空间群与晶胞参数
  用 pymatgen `Structure.from_spacegroup` + `CifWriter` 重新生成。
