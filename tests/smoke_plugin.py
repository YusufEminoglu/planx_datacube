# -*- coding: utf-8 -*-
"""QGIS smoke test for PlanX DataCube Lab.

Run with the QGIS Python launcher from the plugins root::

    python-qgis -m planx_datacube.tests.smoke_plugin

The test loads the Processing provider, asserts that every advertised
algorithm is registered, and runs one real analysis on a tiny synthetic
panel.  It exits non-zero and prints FAIL when anything is missing.
"""
from __future__ import annotations

import os
import sys

os.environ.pop("QT_QPA_PLATFORM", None)

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsVectorLayer,
)

EXPECTED = [
    "create_data_cube",
    "space_time_cube",
    "emerging_hot_spot_analysis",
    "local_morans_i",
    "temporal_trend",
    "temporal_anomaly",
    "time_series_forecast",
    "forecast_backtest",
]


def main() -> int:
    app = QgsApplication([], False)
    app.initQgis()
    try:
        plugin_path = os.path.join(QgsApplication.prefixPath(), "python", "plugins")
        if os.path.isdir(plugin_path):
            sys.path.insert(0, plugin_path)
        import processing  # noqa: F401
        from processing.core.Processing import Processing

        Processing.initialize()
        from planx_datacube.processing.datacube_provider import DataCubeProvider

        provider = DataCubeProvider()
        # In a headless QGIS the registry does not always trigger a lazy
        # provider load, so load the algorithm list explicitly before adding.
        provider.load()
        if QgsApplication.processingRegistry().addProvider(provider):
            print("provider registered")
        provider.load()

        registry = QgsApplication.processingRegistry()
        missing = []
        for name in EXPECTED:
            alg = registry.algorithmById(f"planx_datacube:{name}")
            # Touching name() forces the lazy provider proxy to resolve; a
            # bare algorithmById() can return a placeholder in headless QGIS.
            if alg is None or not alg.name():
                missing.append(name)
        if missing:
            print("FAIL missing algorithms: " + ", ".join(missing))
            return 1
        layer = QgsVectorLayer(
            "Point?crs=EPSG:3857&field=cell_id:integer"
            "&field=time_step:integer&field=value:double",
            "smoke_panel",
            "memory",
        )
        layer_provider = layer.dataProvider()
        features = []
        for cell in range(4):
            for step in range(3):
                feat = QgsFeature(layer.fields())
                feat.setGeometry(QgsGeometry.fromPointXY(
                    QgsPointXY(cell * 10.0, 0.0)))
                feat.setAttributes([cell, step, 1.0 + cell + step])
                features.append(feat)
        layer_provider.addFeatures(features)
        layer.updateExtents()
        QgsProject.instance().addMapLayer(layer)

        result = processing.run(
            "planx_datacube:emerging_hot_spot_analysis",
            {
                "INPUT": layer,
                "ID_FIELD": "cell_id",
                "TIME_FIELD": "time_step",
                "VALUE_FIELD": "value",
                "OUTPUT": "TEMPORARY_OUTPUT",
            },
        )
        output = result.get("OUTPUT")
        if output is None or not output.isValid():
            print("FAIL EHSA did not produce a valid layer")
            return 1
        if output.featureCount() != 4:
            print(f"FAIL EHSA produced {output.featureCount()} rows, expected 4")
            return 1

        names = output.fields().names()
        for field in ("rule_table", "ehsa_spec", "mk_gi_s", "mk_raw_tau",
                      "mk_tau", "mk_p_value", "mk_slope"):
            if field not in names:
                print(f"FAIL EHSA output lacks {field}")
                return 1
        first = next(output.getFeatures())
        # A call with only the 1.4 parameters keeps the 1.4 classifier.
        if first["rule_table"] != "datacube_legacy":
            print(f"FAIL 1.4-style call ran {first['rule_table']!r}, expected 'datacube_legacy'")
            return 1
        # The spec tag names the neighbourhood (default: distance band, auto distance).
        if ";nbh=band_auto;" not in first["ehsa_spec"]:
            print(f"FAIL spec tag {first['ehsa_spec']!r} does not record the neighbourhood")
            return 1
        # Default stability set: series one step shorter + other neighbourhood type.
        ehsa_alg = registry.algorithmById("planx_datacube:emerging_hot_spot_analysis")
        stab_default = ehsa_alg.parameterDefinition("STABILITY_SPECS").defaultValue()
        if list(stab_default or []) != [7, 8]:
            print(f"FAIL default STABILITY_SPECS is {stab_default!r}, expected [7, 8]")
            return 1
        # Deprecated aliases keep their 1.4 meaning (raw value series).
        if (first["mk_tau"], first["mk_p_value"], first["mk_slope"]) != (
                first["mk_raw_tau"], first["mk_raw_p_value"], first["mk_raw_slope"]):
            print("FAIL mk_tau / mk_p_value / mk_slope are not aliases of mk_raw_*")
            return 1

        modern = processing.run(
            "planx_datacube:emerging_hot_spot_analysis",
            {
                "INPUT": layer,
                "ID_FIELD": "cell_id",
                "TIME_FIELD": "time_step",
                "VALUE_FIELD": "value",
                "NEIGHBORHOOD_TIME_STEP": 1,
                "OUTPUT": "TEMPORARY_OUTPUT",
            },
        ).get("OUTPUT")
        mf = next(modern.getFeatures())
        if mf["rule_table"] != "esri_pro":
            print(f"FAIL 1.5 default rule table is {mf['rule_table']!r}, expected 'esri_pro'")
            return 1
        # Empty significance level = rule-table default: 0.10 for esri_pro, 0.05 otherwise.
        if ehsa_alg.parameterDefinition("P_THRESHOLD").defaultValue() is not None:
            print("FAIL P_THRESHOLD has a fixed default; expected the rule-table default")
            return 1
        if ";alpha=0.1;" not in mf["ehsa_spec"] or ";alpha=0.05" not in first["ehsa_spec"]:
            print(f"FAIL default alpha: esri_pro {mf['ehsa_spec']!r}, legacy {first['ehsa_spec']!r}")
            return 1
        explicit = processing.run(
            "planx_datacube:emerging_hot_spot_analysis",
            {
                "INPUT": layer,
                "ID_FIELD": "cell_id",
                "TIME_FIELD": "time_step",
                "VALUE_FIELD": "value",
                "P_THRESHOLD": 0.05,
                "RULE_TABLE": 0,
                "OUTPUT": "TEMPORARY_OUTPUT",
            },
        ).get("OUTPUT")
        ef = next(explicit.getFeatures())
        if ";alpha=0.05;" not in ef["ehsa_spec"]:
            print(f"FAIL explicit alpha not used: {ef['ehsa_spec']!r}")
            return 1

        prob = processing.run(
            "planx_datacube:emerging_hot_spot_analysis",
            {
                "INPUT": layer,
                "ID_FIELD": "cell_id",
                "TIME_FIELD": "time_step",
                "VALUE_FIELD": "value",
                "RULE_TABLE": 2,
                "INFERENCE": 1,
                "NSIM": 99,
                "NEIGHBORHOOD_TIME_STEP": 2,
                "PROBABILITY": True,
                "N_BOOTSTRAP": 10,
                "STABILITY_SPECS": [0, 3, 7],
                "OUTPUT": "TEMPORARY_OUTPUT",
            },
        ).get("OUTPUT")
        if prob is None or not prob.isValid() or prob.featureCount() != 4:
            print("FAIL EHSA with class probabilities did not produce 4 rows")
            return 1
        pnames = prob.fields().names()
        for field in ("p_c00", "p_c16", "modal_code", "p_modal", "p_label",
                      "entropy_norm", "stable", "n_specs"):
            if field not in pnames:
                print(f"FAIL probability output lacks {field}")
                return 1
        pf = next(prob.getFeatures())
        total = sum(pf[f"p_c{c:02d}"] for c in range(17))
        if abs(total - 1.0) > 1e-6 or pf["rule_table"] != "sfdep_0.2.5":
            print(f"FAIL probability row sums to {total}, table {pf['rule_table']!r}")
            return 1
        if (";k=2;" not in pf["ehsa_spec"] or "inference=permutation" not in pf["ehsa_spec"]
                or ";alpha=0.05;" not in pf["ehsa_spec"]):
            print(f"FAIL permutation spec tag {pf['ehsa_spec']!r} does not record k=2")
            return 1

        print(f"PASS 8 algorithms registered; EHSA produced {output.featureCount()} rows; "
              f"probability run wrote {len(pnames)} fields")
        return 0
    finally:
        app.exitQgis()


if __name__ == "__main__":
    sys.exit(main())
