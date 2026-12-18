# 盐类/蒸发盐候选相库（`salt-phases` v1.1，2026-12-18）

这套 CIF 给物相工作台的 `[选目录…]` / `[相库…]` 使用：NaCl、KCl、常见
Mg/Ca 氯化物、硫酸盐、碳酸盐与少量水合物，共 24 张 CIF。它**不是**
完整数据库，也不绑定某个具体样品或工艺流程；用户自己的 CIF 仍可直接
放进这个目录或另选目录。

## 用途与边界

本库用于**峰位筛选**：用晶胞和空间群算出理论峰位，判断“这张谱里有没有
这个相”。水合盐会随温度/湿度脱水变相，CIF 里的水合数与样品不一定一致；
不要拿本库做定量、Rietveld 或最终晶胞精修，除非换成与样品条件匹配的
实验 CIF。

## 数据来源

- **原 20 张 AMCSD 来源条目已全部替换为 COD 记录**，另有石膏
  `Gypsum_CaSO4_2H2O.cif`（COD 9013164，Comodi et al. 2008）；以下
  21 张均来自 **Crystallography Open Database (COD)**
  （<https://www.crystallography.net/cod/>，公有领域 / CC0 1.0），
  COD 编号与原始文献见下表（完整文献与 DOI 保留在 CIF 头部）：

| 文件 | COD ID | 原始文献（COD 记录） |
|---|---|---|
| `Anhydrite_0_Anhydrite_298.00_1.01_.cif` | 9016737 | Lager, G. A. (1984), American Mineralogist — A crystallographic study of the low-temperature dehydration products of gypsum CaSO4*2H2O: hemihydrate CaSO… |
| `Antarcticite_0_Antarcticite_298.00_1.01_.cif` | 1001770 | Leclaire, A (1977), Acta Crystallographica B (24,1968-38,1982) — Le dichlorure et le dibromure de calcium hexahydrates |
| `Bischofite_0_Bischofite_298.00_1.01_.cif` | 9011352 | Agron, P. A. (1985), Acta Crystallographica, Section C — Magnesium dichloride hexahydrate, MgCl2*6H2O, by neutron diffraction |
| `Brucite_0_Brucite_298.00_4000.00_.cif` | 9001586 | Parise, J. B. (1994), American Mineralogist — Pressure-induced H bonding: Neutron diffraction study of brucite, Mg(OD)2, to 9.3 GPa P = 0.4 GPa |
| `Calcite_0_Calcite_298.00_1.01_.cif` | 9000095 | Graf, D. L. (1961), American Mineralogist — Crystallographic tables for the rhombohedral carbonates |
| `Carnallite_0_Carnallite_298.00_1.01_.cif` | 9000983 | Schlemper, E. O. (1985), American Mineralogist — Refinement of the structure of carnallite, Mg(H2O)6KCl3 |
| `Hexahydrite_0_Hexahydrite_298.00_1.01_.cif` | 9007476 | Zalkin, A. (1964), Acta Crystallographica — The crystal structure and hydrogen bonding of magnesium sulfate hexahydrate |
| `Huntite_0_Huntite_298.00_1.01_.cif` | 1000052 | Dollase, W A (1986), American Mineralogist — Crystal structure refinement of Huntite Ca Mg~3~ (C O~3~)~4~ with X-ray powder data |
| `Hydrohalite_0_Hydrohalite_298.00_1.01_.cif` | 9011148 | Klewe, B. (1974), Acta Crystallographica, Section B — The crystal structure of sodium chloride dihydrate |
| `Ice_H2O.cif` | 1008748 | Peterson, S W (1957), Acta Crystallographica (1,1948-23,1967) — A Single-Crystal Neutron Diffraction Study of Heavy Ice |
| `Kieserite_0_Kieserite_298.00_1.01_.cif` | 9017854 | Talla, D. (2019), American Mineralogist — Investigation of the kieserite-szomolnokite solid-solution series, (Mg,Fe)SO4*H2O, with relevance to Mars:… |
| `Magnesite_0_Magnesite_298.00_1.01_.cif` | 9000096 | Graf, D. L. (1961), American Mineralogist — Crystallographic tables for the rhombohedral carbonates |
| `Mirabilite_0_Mirabilite_298.00_1.01_.cif` | 1527250 | Cocco, G. (1962), Atti Accad. Naz. Lincei — La struttura della mirabilite |
| `Nahcolite_0_Nahcolite_298.00_1.01_.cif` | 9011048 | Sass, R. L. (1962), Acta Crystallographica — The crystal structure of sodium bicarbonate |
| `Natrite_0_Natrite_120.00_1.01_.cif` | 9016618 | Arakcheeva, A. (2010), American Mineralogist — The incommensurately modulated structures of natural natrite at 120 and 293 K from synchrotron X-ray data T… |
| `Sylvite_0_Sylvite_298.15_0.00_.cif` | 9003112 | Walker, D. (2004), American Mineralogist — Halite-sylvite thermoelasticity Sample: msl515031, T = 25 C, P = 0.0 kbar, cell volume = 248.61 ang**3 |
| `Thenardite_0_Thenardite_298.00_1.01_.cif` | 9004092 | Hawthorne, F. C. (1975), The Canadian Mineralogist — Anhydrous sulphates. I: Refinement of the crystal structure of celestite with an appendix on the structure… |
| `Trona_0_Trona_298.00_1.01_.cif` | 9007656 | Choi, C. S. (1982), Acta Crystallographica, Section B — Neutron diffraction study of sodium sesquicarbonate dihydrate Note: H3 disordered model, this is the prefer… |
| `Vanthoffite_0_Vanthoffite_298.00_1.01_.cif` | 9007484 | Fischer, W. (1964), Acta Crystallographica — Ueber die struktur des vanthoffits |
| `Vaterite_0_Vaterite_298.00_1.01_.cif` | 9013565 | Wang, J. (2009), American Mineralogist — Structure and carbonate orientation of vaterite (CaCO3) Note: Coordinates corrected by Wang, Sept, 2009 |
| `Gypsum_CaSO4_2H2O.cif` | 9013164 | Comodi, P. et al. (2008), American Mineralogist 93, 1530–1537 |

## 其他来源（非 COD）

- `Halite_NaCl.cif`：内置精选相库 `NaCl.cif` 的副本（XRD Toolkit 用
  pymatgen 标准原型生成，MIT）。
- `Epsomite_MgSO4_7H2O.cif`：手工生成的峰位模板（不是实验 CIF）：坐标
  取自 MINCRYST（Fortes et al. 2006, Eur. J. Mineral. 18, 449–462，
  2 K 中子衍射，D₂O 按 O 处理），晶胞取 Baur (1964) 室温值
  a=11.868, b=11.996, c=6.857 Å，P2₁2₁2₁；只保留 Mg/S/O，**没有 H**。
  只用于峰位筛选，不能当精修结构。
- `Meridianiite_MgSO4_11H2O.cif`：手工生成的峰位模板：坐标取自 MINCRYST
  （Fortes, Wood & Knight 2008, Phys. Chem. Minerals，4.2 K 中子粉末，
  D₂O 按 O 处理），三斜 P-1，a=6.7275, b=6.7814, c=17.318 Å，
  α=88.21°, β=89.45°, γ=62.61°；只保留 Mg/S/O，只用于低温/高湿条件下
  MgSO₄·11H₂O 的峰位筛选，不能当精修结构。

## 许可

COD 数据为公有领域 / CC0 1.0，使用时请引用原始文献；手工模板与整理
说明随 XRD Toolkit（MIT 许可）发布。逐文件引用见上表与 CIF 头部。
