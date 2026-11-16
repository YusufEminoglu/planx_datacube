<div align="center">

<img src="icons/icon.png" width="96" alt="PlanX DataCube Lab icon"/>

# PlanX DataCube Lab

**Spatiotemporal data cubes for QGIS — CF-style netCDF cubes, Emerging Hot Spot Analysis, time-series forecasting and an interactive 3D voxel preview.**

[![QGIS](https://img.shields.io/badge/QGIS-3.34%2B-93b023?logo=qgis&logoColor=white)](https://plugins.qgis.org/plugins/planx_datacube/)
[![Documentation](https://img.shields.io/badge/📖_Reference_Manual-13a0a0)](https://geophilo.com/planx_datacube/)
[![Version](https://img.shields.io/github/v/tag/YusufEminoglu/planx_datacube?label=version&color=blue)](https://gitlab.com/geophilo1/planx_datacube/releases)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-orange)](LICENSE)
[![QGIS Plugin Hub](https://img.shields.io/badge/QGIS%20Hub-install-589632?logo=qgis&logoColor=white)](https://plugins.qgis.org/plugins/planx_datacube/)

</div>

---

## 📖 Documentation

**[Comprehensive Academic Reference Manual](https://geophilo.com/planx_datacube/)** — complete documentation of every feature, parameter, and workflow, including an illustrated Quick Start that walks through the Workbench, an analysis, a forecast and netCDF reload with real QGIS screenshots. Hosted on Web Documentation.


## Why DataCube Lab?

QGIS handles space well and time poorly. DataCube Lab closes that gap with a complete, inspectable space–time pipeline: aggregate events into a fishnet panel, build an (X×Y×T×V) cube from vector or raster time series, explore it in an integrated heatmap / voxel / series workbench, classify how hot spots evolve, forecast each cell, and export CF-style netCDF for downstream science. Optional Python packages (`netCDF4`, `statsmodels`, `scikit-learn`) unlock netCDF I/O and advanced forecasters; every analysis has a dependency-free fallback.

## ✨ Features

- **Cube Builder** — vector/raster → multi-dimensional (X×Y×T×V) data cube with optional netCDF4/Zarr export.
- **Space-Time Cube Aggregation** — bin point events into a fishnet × time-step panel (count / sum / mean / max / min); the one-click front door to every analysis tool below, with optional netCDF cube output.
- **Cube Workbench** — build a panel and cube in one action, then inspect a cells × time heatmap, an animated isometric 3D voxel stack and a per-cell time series; the same action can write a CF-style netCDF file.
- **Emerging Hot Spot Analysis** — space-time Getis-Ord Gi* (Neighborhood Time Step, entire-cube or per-step window, Benjamini-Hochberg FDR, normal or permutation inference) + Mann-Kendall trend of the Gi* z-series → 17 pattern classes under a named, versioned rule table (`esri_pro`, `esri_103`, `sfdep_0.2.5`, `datacube_legacy`), with optional bootstrap class probabilities and a stability flag; auto-styled.
- **Local Outlier Analysis (Local Moran's I)** — Anselin LISA cluster/outlier map (High-High, Low-Low, High-Low, Low-High) with a deterministic conditional-permutation significance test.
- **Temporal Trend Analysis** — Mann-Kendall + Theil-Sen slope per location → Increasing / Decreasing / No-trend.
- **Temporal Anomaly Detection** — robust median/MAD (or classic) z-score flags anomalous time steps per location.
- **Forecasting Studio** — ARIMA, Random Forest and Exponential Smoothing per-cell prediction with an auto-fallback chain.
- **Forecast Backtest** — hold-out MAE / RMSE / MAPE per method picks the most trustworthy forecaster before you project forward.
- **Interactive 3D Voxel Preview** — a dependency-free isometric voxel stack inside the Cube Workbench, with a time slider and playback. It works in every supported QGIS version and needs no native voxel-layer API.

## 🚀 Installation

**From the QGIS Plugin Hub (recommended):** `Plugins → Manage and Install Plugins…` → search for **"PlanX DataCube"** → *Install*.

**From a release zip:** download the latest zip from [Releases](https://gitlab.com/geophilo1/planx_datacube/releases) → `Plugins → Install from ZIP`.

Requires QGIS 3.34 or newer (Python 3.9+). Optional extras unlock advanced features:

```bash
pip install netCDF4 statsmodels scikit-learn
```

## 📖 Quick start

1. Install and activate the plugin — tools appear under **Processing Toolbox → PlanX DataCube Lab**.
2. Run **Space-Time Cube Aggregation** on a point/event layer (with a numeric time field) to produce a long-format panel: one row per grid cell per time step.
3. Feed that panel (ID = `cell_id`, Time = `time_step`, Value = `value`) into **Emerging Hot Spot Analysis**, **Local Outlier Analysis**, **Temporal Trend** or **Temporal Anomaly Detection**.
4. Use **Forecast Backtest** to find the best method, then **Time-Series Forecast** to project the series forward.
5. Open the **Cube Workbench** from the plugin dialog to build the panel and netCDF cube together, then scrub time through the heatmap, 3D voxel preview and per-cell series.

All analysis tools share the same panel contract, so any layer with *location id*, *numeric time* and *value* fields works directly — the Space-Time Cube is just the easiest way to create one.

## ⚙️ EHSA rule tables and options

Published EHSA implementations disagree on what *new*, *consecutive* or *sporadic* means, and on the space-time Gi* behind them, so the same cube can receive a different class in different software. DataCube Lab makes each of those choices a named option and writes the choice into every output row (`rule_table`, `ehsa_spec`) and into the layer metadata.

| Rule table | Definitions |
|---|---|
| `esri_pro` (default) | the rules as ArcGIS Pro 3.5 executes them, checked against Pro on 16 cubes (49,290 locations, 0 mismatches): bins at Pro's 90 % level (α = 0.10, FDR over all bins); tie-corrected Mann-Kendall on the Gi* z-series; *new* = the final step is the only significant step; *consecutive* = a single final run, not more than 90 %, no opposite-sign bin; *intensifying / persistent / diminishing* = more than 90 % significant steps and a significant final step; *sporadic* = final step significant, no opposite-sign bin; *oscillating* = final step significant and an earlier opposite-sign bin; *historical* = more than 90 % but not the final step |
| `esri_103` | ArcMap 10.3: the `esri_pro` engine (α = 0.10, tie-corrected Mann-Kendall, the executed rules), except that sporadic has no final-step condition |
| `sfdep_0.2.5` | the rule functions of R sfdep 0.2.5 `classify_hotspot()`, in their order |
| `datacube_legacy` | the DataCube Lab 1.0–1.4 classifier on per-slice Gi* without FDR, kept to reproduce earlier results; a call that sets none of the 1.5 parameters (a 1.4 script or model) runs this table, with a warning |

| Option | Choices (default first) |
|---|---|
| Significance level α | empty = rule-table default (0.10 for `esri_pro` and `esri_103`, 0.05 for the others); any value 0.001 … 0.2. Bins and the Mann-Kendall trend are tested at α |
| Neighborhood Time Step *k* | 1 (neighbours at *t* and *t−1*); 0 … 20 |
| Global window | entire cube; individual time step |
| FDR | Benjamini-Hochberg over all *T × n* bins; off |
| Inference | normal theory; conditional permutation (`nsim`, seed; a warning below 999; lags 1 … *k* as in sfdep's `spt_nb`) |
| Class probabilities | off; bootstrap with *B* replicates (negative binomial for counts, space-time moving block for continuous cubes) |
| Stability flag | 1 when the class survives every chosen single change (other rule tables, *k* ± 1, window, FDR, α = 0.01 or 0.10, series one step shorter, other neighbourhood); default: series one step shorter and other neighbourhood |

Output fields: `ehsa_code`, `ehsa_label`, `rule_table`, `ehsa_spec`, `n_hot_bins`, `n_cold_bins`, `final_z`; the Mann-Kendall test of the Gi* z-series that drives the class (`mk_gi_s`, `mk_gi_z`, `mk_gi_tau`, `mk_gi_p_value`, `mk_gi_slope`, `mk_gi_trend`, the sign taken from S, tested at α); the Mann-Kendall test of the raw series (`mk_raw_tau`, `mk_raw_p_value`, `mk_raw_slope`; `mk_tau`, `mk_p_value`, `mk_slope` are deprecated 1.4 aliases of these); with probabilities, `p_c00` … `p_c16`, `modal_code`, `modal_label`, `p_modal`, `p_label` (probability of the reported class), `entropy_norm`, `bootstrap`, `stable`, `n_specs`.

## ⚙️ EHSA pattern classes

<details>
<summary>All 17 classes (click to expand)</summary>

| # | Pattern | # | Pattern |
|---|---------|---|---------|
| 0 | Not Significant (no pattern) | 9 | New Cold Spot |
| 1 | New Hot Spot | 10 | Consecutive Cold Spot |
| 2 | Consecutive Hot Spot | 11 | Intensifying Cold Spot |
| 3 | Intensifying Hot Spot | 12 | Persistent Cold Spot |
| 4 | Persistent Hot Spot | 13 | Diminishing Cold Spot |
| 5 | Diminishing Hot Spot | 14 | Sporadic Cold Spot |
| 6 | Sporadic Hot Spot | 15 | Oscillating Cold Spot |
| 7 | Oscillating Hot Spot | 16 | Historical Cold Spot |
| 8 | Historical Hot Spot | | |

</details>

Full version history: [CHANGELOG.md](CHANGELOG.md)

## 🧩 Part of the PlanX ecosystem

This plugin is one of 15 open-source QGIS plugins for urban planning by the same author:

| Planning & analysis | CAD & production | 3D & visualization |
|---|---|---|
| [PlanX](https://gitlab.com/geophilo1/planx_datacube) — spatial-planning suite | [PlanX CAD Toolset](https://gitlab.com/geophilo1/planx_datacube) — drafting-grade CAD | [PlanX 3D City](https://gitlab.com/geophilo1/planx_datacube) — Three.js city viewer |
| [GeoStats Lab](https://gitlab.com/geophilo1/planx_datacube) — spatial statistics | [EasyFillet](https://gitlab.com/geophilo1/planx_datacube) — tangent-arc fillet | [3D OSM Model](https://gitlab.com/geophilo1/planx_datacube) — OSM → 3D city in browser |
| [Suitability Lab](https://gitlab.com/geophilo1/planx_datacube) — raster MCDA | [Settlement Toolset](https://gitlab.com/geophilo1/planx_datacube) — 9-stage settlement plans | [OSM Quick 3D](https://gitlab.com/geophilo1/planx_datacube) — OSM → native QGIS 3D |
| [DataCube Lab](https://gitlab.com/geophilo1/planx_datacube) — spatiotemporal cubes | [UIP Toolset](https://gitlab.com/geophilo1/planx_datacube) — Turkish master-plan automation | [Urban Procedural 3D](https://gitlab.com/geophilo1/planx_datacube) — parametric zoning lab |
| [Urban Resilience](https://gitlab.com/geophilo1/planx_datacube) — 28 resilience tools | [ParcelFlux](https://gitlab.com/geophilo1/planx_datacube) — parcel subdivision | [CartoLab](https://gitlab.com/geophilo1/planx_datacube) — publication cartography |

## 📜 License & author

GPL-3.0-or-later © [Yusuf Eminoğlu](https://github.com/YusufEminoglu) — bug reports and feature requests welcome in [Issues](https://gitlab.com/geophilo1/planx_datacube/-/issues).
