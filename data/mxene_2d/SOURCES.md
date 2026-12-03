# MXene / MAX + 常见杂相库（`mxene-2d` v1.1，2026-12-03）

本库是原 `mxene-2d`（11 张 MXene/MAX 峰位模板）与常见杂相的合并版，
用于 AL/MXENE 这类数据的 [扣主相再筛]。**全部只保证峰位，不保证
强度/占位/端基，不能定量或精修。**

## MXene/MAX 峰位模板（11 张）

`Ti3AlC2_template.cif`、`Ti3C2Al_template_c25.cif`、
`Ti3C2Tx_{F,OH}_c25.cif`、`Ti3C2Tx_c{20,22,25,28,30,32,35}.cif`。
其中 `Ti3AlC2_template.cif` 已换成标准 P6₃/mmc Ti₃AlC₂ 结构
（a=3.075 Å、c=18.578 Å；Ti 2a+4f、Al 2b、C 4f）的 P1 展开 CIF，
不再用旧的模板；其余 Ti₃C₂Tₓ 仍是峰位模板。原始来源见
`~/XRD_Toolkit/phase_libraries/mxene-2d/SOURCES.md`（COD/pymatgen
原型，仅峰位模板）。

## 内置精选相库复制的常见杂相（6 张）

`Al_fcc.cif`、`Al2O3_corundum.cif`、`TiO2_rutile.cif`、
`TiO2_anatase.cif`、`Ti_hcp.cif`、`Graphite.cif`；
来源见 `data/phase_library/SOURCES.md`。

## 用标准原型生成的杂相（3 张）

用 pymatgen `Structure.from_spacegroup` + `CifWriter` 生成，仅用于峰位：

| 文件 | 结构 | 晶胞 |
|---|---|---|
| `TiC_rocksalt.cif` | 岩盐 TiC | a=4.327 Å |
| `TiN_rocksalt.cif` | 岩盐 TiN | a=4.24 Å |
| `TiB2.cif` | AlB₂ 型 TiB₂，P6/mmm | a=3.030 Å, c=3.230 Å |

这些是常见原型，不是实验 CIF；真实样品的晶胞/占位会不同。
