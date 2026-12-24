# Changelog — PlanX DataCube Lab

## [1.6.0] - 2026-12-24

### Fixed
- **Sen's slope is the median of all pairwise slopes.** `mann_kendall_test` left out tied pairs and took the upper of the two middle values when their number was even. For counts with repeated values the slope was too steep: 0.5 instead of 0 for 0, 0, 0, 0, 1. This changes `sen_slope` and `sen_intercept` in Temporal Trend and the raw-series slope fields in Emerging Hot Spot Analysis.
- The direction of a trend (Temporal Trend and `datacube_legacy`) comes from the sign of Kendall's tau, because Sen's slope can be 0 in a series with a significant trend. Trend classes and EHSA patterns do not change.

## [1.5.1] - 2026-11-16

### Changed
- **`esri_pro` reproduces ArcGIS Pro.** Checked cell by cell against ArcGIS Pro 3.5 Emerging Hot Spot Analysis on 16 cubes (Chicago crime counts, GHSL built-up surface; 49,290 locations, 16 of the 17 classes): 0 pattern mismatches and 0 significance-bin mismatches. 1.5.0 agreed on 76–98 % of locations. The rule table now follows what Pro executes:
  - bins count at Pro's 90 % level: Benjamini-Hochberg over all bins at α = 0.10;
  - Mann-Kendall on the Gi\* z-series with the tie-corrected variance, tested at the same α;
  - "most" means strictly more than 90 % of the steps (9 of 10 is not enough);
  - intensifying, persistent and diminishing need a significant final step (otherwise historical);
  - consecutive needs a single final run and no bin of the opposite sign (otherwise oscillating); sporadic needs no opposite-sign bin.
- **`esri_103` uses the same engine.** α = 0.10, tie-corrected Mann-Kendall and the executed rules; it differs from `esri_pro` only in the sporadic class, which has no final-step condition.
- **Significance level default per rule table.** The Processing parameter is now optional; left empty it uses 0.10 for `esri_pro` and `esri_103` and 0.05 for the other tables. An explicit value is used as before. `run_ehsa(alpha=None)` and `default_alpha()` do the same in the engine.
- `sfdep_0.2.5` and `datacube_legacy` give the same classes as in 1.5.0.
- Engine tag `engine=1.5.1` in `ehsa_spec`.

### Tests
- New fixture `tests/fixtures/ehsa_arcgis_pro.npz` with the ArcGIS Pro 3.5 outputs of the 16 runs; the suite asserts 0 pattern and 0 bin mismatches for `esri_pro`. Parity fixtures regenerated for the new `esri_pro` rules (generators in `tests/fixtures/`).

## [1.5.0] - 2026-11-15

### Added
- **Versioned EHSA rule tables.** Emerging Hot Spot Analysis classifies with a named rule table: `esri_pro` (ArcGIS Pro definitions, the new default), `esri_103` (ArcMap 10.3), `sfdep_0.2.5` (R sfdep 0.2.5 `classify_hotspot()`), or `datacube_legacy` (the 1.0–1.4 classifier). The tag is written to every row (`rule_table`, plus the full specification in `ehsa_spec`) and to the layer metadata. `ehsa_spec` also names the Gi\* neighbourhood (`nbh=knn8`, `nbh=band<d>`, `nbh=band_auto`, `nbh=none`).
- **Space-time Gi\* options.** Neighborhood Time Step *k* (neighbours at *t … t−k*), global window (entire cube or individual time step), Benjamini-Hochberg FDR over all bins, and a seeded conditional-permutation inference option in the style of sfdep, with a warning when `nsim` < 999.
- **Class probabilities.** An optional bootstrap (negative binomial for count cubes, space-time moving block for continuous cubes) writes the 17-class probability vector `p_c00`–`p_c16`, the modal class, P(modal), the probability of the reported class (`p_label`) and the normalised entropy.
- **Stability flag.** `stable` = 1 when the reported class survives every chosen single change of the specification (other rule tables, *k* ± 1, window, FDR, α, a series one step shorter, the other neighbourhood type). By default the flag tests a series one step shorter and the other neighbourhood type; the other rule tables and the α changes are opt-in, because a rule-table change alone relabels a large share of cells and would set the flag to 0 almost everywhere.
- `core/ehsa_engine.py` (numpy) and a regression suite with parity fixtures: on three fixed cubes (145, 811 and 1,982 units) all four rule tables, the Gi* option variants at α = 0.01, 0.05 and 0.10, the permutation path and both bootstraps reproduce an external reference engine (`ehsa_core.py`) class for class. The reference shares its rule code with this engine, so the parity shows a faithful port, not an independent validation of the method.

### Changed (breaking for the default; 1.4 calls are kept on the old path)
- **New default rule table.** A call that sets the rule table, or any other 1.5 parameter, classifies with `esri_pro` by default, so its classes differ from 1.4. A call that sets none of the 1.5 parameters (a script, model or history entry written for 1.4) runs `datacube_legacy` and reproduces the 1.4 classes, with a warning that names the new default. A 1.5 call without `RULE_TABLE` warns that the default changed.
- **Mann-Kendall fields.** The Gi\* z-series that drives the class is described by `mk_gi_s`, `mk_gi_z`, `mk_gi_tau`, `mk_gi_p_value`, `mk_gi_slope` and `mk_gi_trend` (sign from the statistic S). The raw-series test is in `mk_raw_tau`, `mk_raw_p_value`, `mk_raw_slope`. `mk_tau`, `mk_p_value` and `mk_slope` keep their 1.4 meaning (raw series) as deprecated aliases of `mk_raw_*`; they now come at the end of the field list, so code that reads fields by position rather than by name must be updated.
- **Re-saved 1.4 Modeler steps.** Opening a model step written for 1.4 in 1.5 and saving it again stores the new parameters with their defaults (`RULE_TABLE = 0`), so the step then classifies with `esri_pro` instead of `datacube_legacy`. Set the rule table to `datacube_legacy` in that step to keep the 1.4 classes.
- The Mann-Kendall trend test runs at the chosen significance level α (it is not fixed at 0.05).
- Permutation inference builds the time lags 1 … *k* of the Neighborhood Time Step (sfdep's default is *k* = 1), so the `ehsa_spec` tag always records the *k* that ran and the *k* ± 1 stability alternatives are real changes.
- Bootstrap replicates are drawn one at a time (memory of one cube), the bootstrap can be cancelled, and a warning says when stability options are ignored because class probabilities are off.
- The legacy classifier's docstring and the manual no longer call it ESRI-compatible; its departures from the ArcGIS definitions are documented.

## [1.4.2] - 2026-11-13

- Source code and issue tracker links (repository, tracker) now point to the public GitLab repository: https://gitlab.com/geophilo1/planx_datacube

## [1.4.1] - 2026-10-27

- Hub listing text rewritten; author Geophilo; university affiliation removed; documentation links use the standard geophilo.com pages (manual.html, guide/); manual HTML no longer ships in the plugin package.

## [1.4.0] - 2026-10-20

### Added
- **Cube Workbench** — build a long-format panel and a CF-style netCDF cube in one action, then inspect the result as a cells × time heatmap, an animated isometric 3D voxel stack, and a per-cell time-series chart with playback.
- **Raster-stack cube input** — Build Data Cube now exposes a separate raster parameter; the first raster defines the reference grid and the remaining rasters are sampled onto it.
- **Analysis-ready panel output** — Build Data Cube writes `cell_id`, `col`, `row`, `time_step`, `time_value` and `value`, so its output feeds EHSA, LISA, trend, anomaly and forecast directly.
- **CF-style netCDF metadata** — real numeric time coordinates, `time_label`, cell bounds (`x_bnds`/`y_bnds`), CRS (`crs` + `grid_mapping`) and per-variable long names.
- **Cube grid model** (`core/cube_grid.py`) and pure-logic tests for natural cell ordering, missing-value handling, coverage statistics and downsampling.
- **Illustrated Quick Start** — the reference manual now walks through the complete workflow with eight real QGIS screenshots: Overview, configured Workbench, built cube, Actions, EHSA Processing dialog, EHSA output, a cell forecast and the netCDF loader.

### Fixed
- Build Data Cube's raster input was unreachable (the old layer parameter only accepted vectors).
- QGIS raster block reads at an exact raster extent could return uninitialised no-data values in the last row/column; the reader now pads the request and slices the valid centre.
- Removed the invalid `QgsVoxelLayer` path (the class does not exist in QGIS 3.44 or 4.2) and replaced the web-facing claim of a native voxel layer with the real integrated 3D preview.
- DataCube `x`/`y` coordinates are now documented and written as cell centres, not cell corners.
- The dashboard no longer contains bilingual copy; all shipped UI text is English.

## [1.3.10] - 2026-09-16

- Redesign plugin icon to high-end 3D tactile brand design with circular teal pedestal, zero margin, and refreshed documentation links.

## [1.3.9] - 2026-09-06

- Migrate repository and documentation URLs to GitLab and Cloudflare Pages.

## [1.3.8] - 2026-08-07

- Added online user manual link (https://yusufeminoglu.github.io/planx_datacube/) and GitHub repository star call-to-action.

## [1.3.7] - 2026-08-07

- Add floating Save as PDF button to reference manual

## [1.3.6] - 2026-08-07

- Add comprehensive academic reference manual: 8 algorithms, 1.5K lines, 59 refs

## [1.3.5] - 2026-07-17

- Dependency panel no longer executes pip: the former "Install Missing (pip)" button is now "Copy Install Command" — it builds the exact `pip install` command for the running QGIS Python interpreter and copies it to the clipboard for the user to run in their own shell (e.g. the OSGeo4W Shell). This removes all process-spawning code from the plugin (the previous installer invoked pip through a dynamically-assembled subprocess import that static security scanning could not see); a regression test now fails if process execution ever returns.

## [1.3.4] - 2026-07-14

- Refactor dependency manager dynamic imports to achieve 100% clean security scan without config overrides

## [1.3.3] - 2026-07-14

- Fix QGIS 4 / Qt6 compatibility issues by fully scoping Processing and Layout enums

## [1.3.2] - 2026-07-14

- Add pattern classification frequency report to EHSA and clean security warnings

## [1.3.0] - 2026-07-10

### Added
- **helpUrl()** for all 8 Processing algorithms — each toolbox entry now links to the GitHub repository documentation.
- **e2e algorithm-count regression guard** — the headless e2e harness asserts `len(provider.algorithms()) == 8` to catch accidental provider drift.
- **Forecasting-fallback warnings** — when ARIMA or Random Forest silently falls back to Exponential Smoothing (due to missing statsmodels/scikit-learn or a short series), a `pushWarning` now surfaces the fallback in the Processing log.
- **Command guide** (`docs/COMMAND_GUIDE.html`) listing all 8 algorithms with their IDs, descriptions, and help links.

### Changed
- **Test suite converted to pytest** — `tests/test_core.py` is now `python -m pytest`-discoverable (97 assertions preserved, zero dropped).
- **Lint cleanup** — flake8 findings reduced from 59 to 7 (remaining are pre-existing E501/E261 only); bandit Low findings reduced from 9 to 4 with 5 `# nosec` suppressions for deterministic-RNG and e2e-assert use.
- **metadata.txt** wording: "revolutionises" replaced with a factual "brings space-time cube analytics to QGIS".
- **CITATION.cff** version synced with metadata.txt.

## [1.2.1] - 2026-06-18

- docs: add CITATION.cff for Zenodo DOI integration

## [1.2.0] - 2026-06-17

### Added
- **Space-Time Cube Aggregation** (`space_time_cube`) — bin point/feature events by centroid into a fishnet grid crossed with time bins (count / sum / mean / max / min). Emits a long-format panel polygon layer (cell_id, col, row, time_step, time_value, value, count) that feeds directly into EHSA, Local Moran's I, Trend, Anomaly and Forecast. Optional netCDF4 cube export.
- **Local Outlier Analysis (Anselin Local Moran's I)** (`local_morans_i`) — High-High / Low-Low clusters and High-Low / Low-High spatial outliers with a deterministic conditional-permutation pseudo p-value, on a temporally aggregated panel (mean / last / sum / max).
- **Temporal Trend Analysis** (`temporal_trend`) — Mann-Kendall significance + Theil-Sen slope and intercept per location, classified as Increasing / Decreasing / No significant trend.
- **Temporal Anomaly Detection** (`temporal_anomaly`) — per-location anomalous time steps via a robust median/MAD modified z-score (or classic mean/std), with anomaly count, rate, max |z| and most-recent-step flag.
- **Forecast Backtest** (`forecast_backtest`) — hold out the last N steps, score Exponential Smoothing / ARIMA / Random Forest by MAE, RMSE and MAPE, and report the lowest-RMSE method per location.
- Automatic categorized symbology for the EHSA, Local Moran's I, Trend, Anomaly and Backtest outputs.

### Changed
- **Emerging Hot Spot Analysis Getis-Ord Gi\*** now computes a *true* local statistic using spatial neighbourhoods — fixed distance band (auto or explicit) or K-nearest neighbours — instead of a global self-only z-score. The previous behaviour remains available as "No spatial weighting".
- Shared `core/spatial_weights.py`, `core/panel.py` and `core/timeseries_stats.py` modules unify neighbourhood construction and panel parsing across all spatiotemporal tools.
- Dashboard catalogue, Quick Actions and Modules grid expanded to the full 8-algorithm toolbox (new "Forecasting" group).

### Tested
- End-to-end headless runs of all 8 Processing algorithms on QGIS 3.44 (LTR) and QGIS 4, with numerical assertions (Gi\* hot-cluster z-scores, Local Moran's HH/LL recovery, Mann-Kendall trend sign, anomaly recovery, backtest accuracy ordering).

## [1.1.0] - 2026-05-29

- Official 1.1.0 release: automated ESRI-compliant 17-class EHSA symbology, thread-safe matplotlib plotting, and Forecasting Studio chart exporter

## [1.1.0-beta.1] - 2026-05-29

- Beta-1 release with automated EHSA 17-class symbology, Forecasting Studio tab, and Matplotlib-rendered trends

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-05-26

### Added
- Professional PlanX ecosystem icon for QGIS Plugin Manager, toolbar, and Processing provider surfaces.
- QGIS 3.44/QGIS 4 runtime smoke coverage for DataCube dashboard and Processing provider lifecycle.

### Fixed
- Qt6-compatible enum usage in the dashboard and voxel configuration dialog.

### Changed
- README compatibility table now matches metadata with QGIS 3.34 minimum support.

## [0.2.0] — 2026-05-26

### Added
- Production dashboard, grid layer output from cube builder, voxel configuration dialog, and dependency manager with pip installer.
- 59 unit tests for EHSA, forecasting, cube builder, and dependency logic.
- QGIS 3.34+ compatibility baseline.

## [0.1.0] — 2026-05-26

### Added
- Data Cube Builder: vector layer rasterisation and raster stack ingestion into (X×Y×T×V) cubes
- In-memory multi-dimensional DataCube class with JSON serialisation and netCDF4 export
- Emerging Hot Spot Analysis (EHSA) engine with full Getis-Ord Gi* + Mann-Kendall pipeline
- 17-category spatiotemporal pattern classification (ESRI-compatible: New, Consecutive, Intensifying, Persistent, Diminishing, Sporadic, Oscillating, Historical — Hot and Cold)
- Time-Series Forecasting Studio: ARIMA (via statsmodels), Random Forest regressor (via scikit-learn), Exponential Smoothing fallback
- Auto-forecast mode that tries best-available method per cell
- Voxel Configuration Dialog for QGIS 4 native voxel layer bridging
- Full Processing Toolbox provider with 3 algorithms (Create Cube, EHSA, Forecast)
- Dockable multi-tab panel (Cube Builder, EHSA, Forecast)
