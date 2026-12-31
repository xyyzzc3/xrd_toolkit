# XRD Toolkit

![Python](https://img.shields.io/badge/Python-3.9+-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)
[![Version](https://img.shields.io/github/v/release/xyyzzc3/xrd_toolkit?color=blue)](https://github.com/xyyzzc3/xrd_toolkit/releases/latest)
![Status](https://img.shields.io/badge/Status-active_development-orange)

A modular Python toolkit for X-ray diffraction. It turns 2D detector images
into calibrated 1D powder patterns, or takes existing 1D powder patterns
directly, then analyses them — peak finding, profile fitting, phase
screening, Le Bail/Rietveld refinement, CIF simulation and generic
multi-phase sequence batches (in-situ, heating, synthesis). The same engine
drives a PySide6 desktop app and a set of CLI scripts.

[中文 README](docs/README.zh-CN.md) · [User manual (Chinese, illustrated)](docs/使用说明.html) ·
[Long-form notes](docs/NOTES.md) · [Changelog](CHANGELOG.md) ·
[Citation](CITATION.cff) · [Showcase](https://xyyzzc3.github.io/xrd_toolkit/)

<img src="showcase/gui/gui_insitu.png" width="100%" alt="Sequence batch workbench: phase table, compact result table and phase-fraction trends">

## What it does

- **Calibrated 2D → 1D** — geometry refinement against LaB₆ (default), CeO₂,
  Si and other built-in standards; off-centre beams, partial rings and
  36-sector azimuthal analysis. Each run reports ring-position deviation,
  complete-ring count and per-ring lattice dispersion.
- **Mask before integration** — paint/erase the beamstop, module gaps and
  hot pixels; auto-detect isolated defects; draw a parametric beamstop disk
  and arm from the beam centre; flag saturated pixels at the detector
  count limit; preview the 1D pattern before and after; save
  `.mask.npz` / `.npy` / `.edf` and a traceable Mask 2D product.
- **1D analysis** — empty-scan subtraction, rolling auto baseline with manual
  anchors, smoothing/cropping, robust peak finding, single-peak fits
  (Gaussian / Lorentzian / pseudo-Voigt / split-Pearson VII), Scherrer and
  Williamson–Hall analysis with an optional LaB₆ instrument baseline.
- **External 1D curves** — drop `.txt` / `.csv` / `.dat` / `.xy` / `.chi` /
  `.xye` straight into the file bar; they are treated as ready curves (no
  integration) and work with processing, compare/heatmap, phase screening
  and refinement.
- **Phase screening and cell refinement** — score observed peaks against a
  bundled 41-phase library or your own CIF folder, filter by the periodic
  table, overlay candidates, and refine the cell for all seven crystal systems
  plus the 2θ zero. **Extended phase libraries can be added/updated online
  inside the app**: open `[相库…]` → `[刷新列表]` in the phase workbench,
  then download a material pack (battery cathodes, anodes/electrolytes,
  metals/collectors, oxides/ceramics, and a Ti₃C₂Tₓ MXene peak-position
  template pack, incl. Ti₃AlC₂ and Ti₃C₂Al). Newly published packs appear as
  “downloadable / update available”; no app reinstall is needed. Offline zip
  install also works; user libraries live outside the app bundle.
- **Full-pattern fitting** — Thompson–Cox–Hastings pseudo-Voigt with
  Caglioti/Lorentzian widths, Le Bail or structural refinement, other phases
  (multi-phase), atom coordinates/occupancy, instrument baselines and
  crystalline wt%.
- **Sequence batch processing** — the batch page is a generic phase table
  (any CIF list, roles, structure-factor/Le Bail, fraction denominator);
  in-situ, heating and synthesis frame series all use the same page, and
  LMFP is a built-in scheme. Save/load schemes as JSON, choose background
  model/window and instrument source, and read a compact phase-wise result
  table. Four views: trends, summary, single-frame fit, peak-window tracker.
  Each frame also gets a cheap QC pass (saturation / zero / no-beam flags
  written to the CSV and summary; nothing is skipped automatically).
- **Report and presets** — one-click self-contained HTML report; named project
  presets bundle geometry, second phase, frame-sequence directory/mask, phase
  library and processing settings.
- **Resume last task** — closing the app saves the workspace (files, checks,
  page, parameters, anchors, open panels); on the next launch you can resume
  it or start from a saved scheme.
- **Desktop + CLI** — a PySide6 app over the same engine (calibration, mask,
  1D, processing/compare, phase/refine/sequence-batch workbenches, report),
  plus scripts for calibration, integration, simulation and fitting.

## Download & run

**Latest release** — self-contained apps built by GitHub Actions (links always
point to the newest release). To upgrade, close the old app and replace the
**whole app / whole folder** with the new download; user data lives in
`~/XRD_Toolkit` (macOS) or `Documents\XRD_Toolkit` (Windows), outside the app,
so presets and caches are preserved (do not merge old and new `_internal`).

| Your machine | Download |
|---|---|
| Windows 10/11 | [XRD-Toolkit-windows.zip](https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/XRD-Toolkit-windows.zip) |
| Mac, Apple Silicon (M1…M4) | [XRD-Toolkit-macos-apple-silicon.zip](https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/XRD-Toolkit-macos-apple-silicon.zip) |
| Mac, Intel | [XRD-Toolkit-macos-intel.zip](https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/XRD-Toolkit-macos-intel.zip) |

Unzip → double-click. The builds are unsigned, so the system blocks the first
launch once: Windows *More info → Run anyway*; macOS *right-click → Open*.
Step-by-step instructions (Chinese, illustrated): [使用说明](docs/使用说明.html)
(also shipped in the zip and under Help → 使用说明, F1). Requires macOS 13+ /
Windows 10+; about 100–150 MB download, 240–350 MB installed (platform-dependent).

## Quick start

1. **Open** — `[打开…]` → pick your `.tif` / `.edf` / `.cbf` / `.img` /
   `.sfrm` / `.mar3450` / `.mar2300` / `.mccd` images (a folder works too;
   external 1D text curves can be dragged in as well)
2. **Calibrate and mask (optional)** — calibrate on `[校准]` against the selected
   standard (LaB₆ by default) or import a pyFAI `.poni`; use `[掩膜]` to remove
   the beamstop shadow, module gaps and fixed hot pixels
3. **Plot** — check the files → `[1D]` → `[出图（勾选文件）]`
4. **Export** — `[导出数据]` → two-column txt / `.chi` / a combined CSV

The built-in geometry covers the first LMFP batch. Skip step 2 if your data
are already calibrated and clean. The interface is Chinese; figures and
exported data use English labels.

## Sequence batch workbench

The sequence batch page is generic by default: add any CIF list and set each phase's
role, cell/intensity model and whether it counts toward the sample fractions.
The LMFP three-phase scheme (Li-rich / Li-poor / Al reference) fills the same
page in place. Schemes save/load as JSON; each phase has its own B, size,
strain, initial cell, cell bounds and colour. The batch runs with two-start
robust fitting, seed re-locking and anomaly flags; 81 frames take about
3.5 minutes on the development machine. The report section draws its summary
and peak-window figures from the active scheme, and a cross-check
(`scripts/gsas2_insitu_crosscheck.py`) compares cells and fraction trends.
Details: [manual §11](docs/使用说明.html) and
[docs/NOTES.md](docs/NOTES.md) (`#lmfp-in-situ-three-phase-batch`).

## Gallery

<table>
  <tr>
    <td align="center" width="33%">
      <img src="showcase/gui/gui_calib.png" width="100%"><br>
      <sub>Calibration workbench — current geometry, comparison slots and engine metrics</sub>
    </td>
    <td align="center" width="33%">
      <img src="showcase/gui/gui_mask.png" width="100%"><br>
      <sub>Mask workbench — paint/auto-detect defects and preview the 1D pattern</sub>
    </td>
    <td align="center" width="33%">
      <img src="showcase/gui/gui_refine.png" width="100%"><br>
      <sub>Refinement workbench — full-pattern fit, instrument baseline and parameter table</sub>
    </td>
  </tr>
</table>

More screenshots, example fits and simulation figures:
[Showcase](https://xyyzzc3.github.io/xrd_toolkit/) · [`showcase/`](showcase/).

## Install from source

<details>
<summary>Requirements, commands and CLI examples</summary>

```bash
conda env create -f environment.yml    # once
conda activate XRD_Toolkit_Environment
pip install -e .                       # numpy / scipy / matplotlib / fabio / pyFAI / PySide6 / pymatgen
python -m xrd_toolkit.gui              # desktop app
```

```bash
# calibrate + integrate one image
python scripts/calibrate_integrate.py --file data/xxx.tif --wavelength 0.1223 --pixel 200 --dist0 1600
# integrate with an existing geometry, or run sector/waterfall analysis
python scripts/integrate_pattern.py --file data/xxx.tif
python scripts/sector_waterfall.py --file data/xxx.tif --n-sectors 36
# simulate a powder pattern from a CIF
python scripts/simulate_xrd.py data/structures/Si_9008565.cif outputs/sim_Si.png
# fit the LaB6 standard (Le Bail profile + Bragg ticks)
python scripts/simulate_study.py fit
```

Sample data are not in the repository — point `--file` at your own images.
Script outputs and cached products live under `outputs/` (gitignored); the
repository ships code, reference CIFs and standard-sample examples.
</details>

## Tests & repository layout

<details>
<summary>Test commands and source tree</summary>

```bash
python scripts/run_tests.py            # full suite, behind a watchdog
python scripts/run_tests.py --fast     # unit tests + static guards only
python scripts/run_tests.py --jobs 8   # split GUI suite across processes
python scripts/check_gui.py            # real-data GUI chain probe
```

Synthetic-image unit tests (no sample data needed) cover calibration and
integration, background estimators, staged-product caching and GUI wiring;
GUI integration tests use real canvas events.

```
src/xrd_toolkit/   core · services · simulation · gui
scripts/           analysis CLI + self-check tools
packaging/         PyInstaller spec, icons, constraints
tests/             unit + GUI integration tests
data/structures/   reference CIFs (tracked); data/*.tif are local samples
showcase/          curated figures used by the README, manual and site
docs/              manual, long-form notes, Chinese README
```
</details>

## Status

**v0.4.0** (2026-12-31) is the latest release, centered on the figure
workbench, publication-grade plots, wallpaper/UI polish and heatmap upgrades:

- **Figure workbench**: every in-app figure (1D/2D/profile/waterfall/compare/
  heatmap/phase/refine/insitu/W-H/calibration/mask) can be sent to a unified
  draw workbench with categorized figure tree, same-type batch editing, style
  templates, preview zoom, text/box/line/arrow/peak/hkl annotations, PPT-style
  dragging of text/legend/peak labels, text direction/reverse, inline text
  editing, click-to-focus property controls, undo/redo, collage and batch
  export to PNG/TIF/PDF/SVG. Edits stay on workbench copies and never write
  back to source figures. Five fixed light palettes replaced the old single
  pastel mix.
- **Heatmap & figure styling**: standalone heatmap with equal-size companion
  1D row profile, row highlight and playback controls (play/pause, prev/next,
  speed, row counter); optional replay mode. Publication-grade default plot
  styling (fonts, axes, ticks, line widths, legend, colorbar, English titles/
  units) and publication templates for phase/refine.
- **UI & wallpaper**: stacked central pages for all workbenches (no exit
  distortion/redraw), shared paper-card shell, unified buttons/close icons/
  square corners/seamless glass gutters, parameter dock follows the current
  figure page, Windows/macOS font metrics unified. Wallpaper now shows a crisp
  hero photo in the empty workspace, auto-softens behind open figures/
  workbenches, adds a blur slider and dark-photo initial tuning. The duplicate
  top Help menu bar and idle bottom strip are hidden; welcome page reopens via
  Help or empty-workspace right-click.
- **Feedback & docs**: Help → Feedback, website feedback form with attachments,
  privacy notes and GitHub issue entry; refreshed website/manual/notices.

Website, manual, release notes and third-party notices were refreshed.
Next: agent/MCP access and deeper structural options (ML-assisted phase/peak
classification remains deliberately last). Experimental validation is covered
by the synchrotron LaB₆ + LMFP work; laboratory-source and Si-standard data
remain a separate dataset task.

## Data, privacy & compliance

All computation happens **on your machine**: the app uploads nothing and
collects no telemetry. Network access only happens when you explicitly open
the phase-library manager to refresh/download a library, or click
**Help → Check for updates**. It is a scientific tool — verify critical
numbers before publication. Licensed MIT; third-party notices ship in the app
(Help → About) and in
[`packaging/THIRD_PARTY_NOTICES.txt`](packaging/THIRD_PARTY_NOTICES.txt).

Bundled and downloadable phase-library CIFs come from public sources: COD
(Crystallography Open Database, CC0 1.0 — cite the original articles for each
entry), pymatgen-test-files and AtomisticSkills (MIT), plus standard
prototypes/peak-position templates generated by this project. Per-file
provenance and citations are listed in each library's `SOURCES.md` and in
`THIRD_PARTY_NOTICES.txt`. External databases (AMCSD, Materials Project,
ICSD, …) are link-only entry points; their data are not bundled.

**Code signing policy:** [docs/CODE_SIGNING_POLICY.md](docs/CODE_SIGNING_POLICY.md)
— Windows builds are currently unsigned; the policy describes the intended
SignPath.io / SignPath Foundation process if a certificate becomes available.

## Author

BIAN Chenze — MSc in Physics with Data Modelling and Quantum Technologies,
City University of Hong Kong · [GitHub](https://github.com/xyyzzc3)

## License

[MIT](LICENSE)
