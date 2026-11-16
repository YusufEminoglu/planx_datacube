# -*- coding: utf-8 -*-
"""Emerging Hot Spot Analysis — Processing algorithm (engine 1.5)."""
from __future__ import annotations

from contextlib import suppress

import numpy as np
from qgis.core import (
    Qgis, QgsFeature, QgsFeatureSink, QgsField, QgsFields, QgsGeometry,
    QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException,
    QgsProcessingParameterBoolean, QgsProcessingParameterDefinition,
    QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField, QgsProcessingParameterNumber,
    QgsProcessingParameterEnum,
    QgsProcessingLayerPostProcessorInterface,
)
from qgis.PyQt.QtCore import QVariant

from ..core.statistics_ehsa import mann_kendall_test, EHSA_LABELS
from ..core import ehsa_engine as eng
from ..core.spatial_weights import build_weights, neighbour_counts
from ..core.panel import read_panel, centroid_xy
from ._help_mixin import DataCubeHelpMixin

if hasattr(Qgis, "ProcessingParameterFlag"):
    _FLAG_ADVANCED = Qgis.ProcessingParameterFlag.Advanced
else:  # QGIS < 3.36
    _FLAG_ADVANCED = QgsProcessingParameterDefinition.Flag.FlagAdvanced

# QGIS takes a borrowed pointer to a post-processor; keep the Python objects alive.
_KEEP_ALIVE: list = []

EHSA_COLORS = {
    0: "#e8e8e8", 1: "#ffcccc", 2: "#ff9999", 3: "#ff3333", 4: "#cc0000",
    5: "#ff6666", 6: "#ffb2b2", 7: "#ff80df", 8: "#d966ff",
    9: "#cce6ff", 10: "#99ccff", 11: "#3399ff", 12: "#0066cc",
    13: "#66b2ff", 14: "#b2d8ff", 15: "#33cccc", 16: "#99e6e6",
}


class EHSASymbologyPostProcessor(QgsProcessingLayerPostProcessorInterface):
    """Apply the 17-class symbology and record the rule table in layer metadata."""

    def __init__(self, rule_table: str = "", spec_tag: str = ""):
        super().__init__()
        self.rule_table = rule_table
        self.spec_tag = spec_tag

    def postProcessLayer(self, layer, context, feedback) -> None:
        if not layer:
            return

        from qgis.PyQt.QtGui import QColor
        from qgis.core import QgsCategorizedSymbolRenderer, QgsRendererCategory, QgsSymbol

        categories = []
        for code, label in EHSA_LABELS.items():
            symbol = QgsSymbol.defaultSymbol(layer.geometryType())
            if symbol:
                symbol.setColor(QColor(EHSA_COLORS.get(code, "#e8e8e8")))
                if layer.geometryType() == 2:
                    for idx in range(symbol.symbolLayerCount()):
                        sl = symbol.symbolLayer(idx)
                        if hasattr(sl, 'setStrokeColor'):
                            sl.setStrokeColor(QColor(255, 255, 255, 140))
                        if hasattr(sl, 'setStrokeWidth'):
                            sl.setStrokeWidth(0.2)
                categories.append(QgsRendererCategory(str(code), symbol, label))

        layer.setRenderer(QgsCategorizedSymbolRenderer("ehsa_code", categories))
        if self.rule_table:
            with suppress(Exception):
                layer.setCustomProperty("planx_datacube/ehsa_rule_table", self.rule_table)
                layer.setCustomProperty("planx_datacube/ehsa_spec", self.spec_tag)
                md = layer.metadata()
                md.setAbstract(
                    (md.abstract() + "\n" if md.abstract() else "")
                    + f"Emerging Hot Spot Analysis, DataCube Lab engine {eng.ENGINE_VERSION}. "
                    + f"Rule table: {self.rule_table} "
                    + f"({eng.RULE_TABLE_DESCRIPTIONS.get(self.rule_table, '')}). "
                    + f"Specification: {self.spec_tag}")
                kw = dict(md.keywords())
                kw["ehsa_rule_table"] = [self.rule_table]
                md.setKeywords(kw)
                layer.setMetadata(md)
        layer.triggerRepaint()


class RunEHSAAlgorithm(DataCubeHelpMixin, QgsProcessingAlgorithm):
    INPUT = "INPUT"
    ID_FIELD = "ID_FIELD"
    TIME_FIELD = "TIME_FIELD"
    VALUE_FIELD = "VALUE_FIELD"
    P_THRESHOLD = "P_THRESHOLD"
    SPATIAL_REL = "SPATIAL_REL"
    DISTANCE = "DISTANCE"
    N_NEIGHBORS = "N_NEIGHBORS"
    RULE_TABLE = "RULE_TABLE"
    TIME_STEP = "NEIGHBORHOOD_TIME_STEP"
    GLOBAL_WINDOW = "GLOBAL_WINDOW"
    FDR = "FDR"
    INFERENCE = "INFERENCE"
    NSIM = "NSIM"
    SEED = "SEED"
    PROBABILITY = "PROBABILITY"
    BOOT_METHOD = "BOOTSTRAP_METHOD"
    N_BOOT = "N_BOOTSTRAP"
    BLOCK_LENGTH = "BLOCK_LENGTH"
    STABILITY = "STABILITY_SPECS"
    OUTPUT = "OUTPUT"

    SPATIAL_MODES = [
        ("No spatial weighting (global z-score)", "none"),
        ("Fixed distance band", "distance_band"),
        ("K nearest neighbours", "knn"),
    ]
    RULE_OPTIONS = [
        ("ArcGIS Pro definitions (esri_pro)", "esri_pro"),
        ("ArcMap 10.3 definitions (esri_103)", "esri_103"),
        ("R sfdep 0.2.5 rules (sfdep_0.2.5)", "sfdep_0.2.5"),
        ("DataCube Lab 1.4 classifier (datacube_legacy)", "datacube_legacy"),
    ]
    WINDOW_OPTIONS = [("Entire cube", "cube"), ("Individual time step", "slice")]
    INFERENCE_OPTIONS = [("Normal theory", "normal"), ("Conditional permutation", "permutation")]
    BOOT_OPTIONS = [
        ("Automatic (negative binomial for counts, moving block otherwise)", "auto"),
        ("Negative binomial (counts)", "nb"),
        ("Space-time moving block (continuous)", "block"),
    ]

    def name(self) -> str:
        return "emerging_hot_spot_analysis"

    def displayName(self) -> str:
        return "Emerging Hot Spot Analysis (EHSA)"

    def group(self) -> str:
        return "Spatiotemporal Analysis"

    def groupId(self) -> str:
        return "spatiotemporal_analysis"

    def createInstance(self):
        return RunEHSAAlgorithm()

    def shortHelpString(self) -> str:
        return (
            "Classify each location of a space-time panel into one of 17 emerging hot spot "
            "patterns from space-time Getis-Ord Gi* bins and the Mann-Kendall trend of each "
            "location's Gi* z-series.\n\n"
            "Rule table: implementations disagree on the pattern definitions, so the table is "
            "a named, versioned choice and its tag is written to every output row (rule_table, "
            "ehsa_spec) and to the layer metadata. esri_pro (default) applies the rules as "
            "ArcGIS Pro 3.5 executes them, checked cell by cell against Pro (0 mismatches on "
            "16 cubes): bins at Pro's 90 % level (alpha 0.10, FDR over all bins), tie-corrected "
            "Mann-Kendall on the Gi* z-series, 'most' = strictly more than 90 % of the steps, "
            "and intensifying, persistent and diminishing need a significant final step. "
            "esri_103 the same engine with the ArcMap 10.3 sporadic rule (no final-step "
            "condition); sfdep_0.2.5 the rules of R sfdep "
            "0.2.5; datacube_legacy reproduces DataCube Lab 1.4 (per-slice Gi*, no FDR).\n\n"
            "Significance level: leave it empty to use the rule table's default (0.10 for "
            "esri_pro and esri_103, Pro's 90 % confidence level; 0.05 for the other tables). The bins and "
            "the Mann-Kendall trend are tested at this level.\n\n"
            "Neighborhood Time Step k: each bin's neighbours are the spatial neighbours at "
            "t, t-1, ..., t-k. Global window: the mean and standard deviation of the entire "
            "cube or of each time step. FDR: Benjamini-Hochberg control over all bins. "
            "Inference: normal theory or conditional permutation (nsim draws, seeded; use at "
            "least 999, because with few draws the seed alone changes classes).\n\n"
            "Class probabilities (optional): bootstrap replicates of the cube (negative "
            "binomial for counts, space-time moving block for continuous values) give each "
            "location a 17-class probability vector, the modal class, P(modal), the probability "
            "of the reported class and the normalised entropy. The stability flag is 1 when the "
            "reported class survives every chosen single change of the specification. By "
            "default the changes are a series one step shorter and the other neighbourhood "
            "type; the other rule tables and the alpha changes are opt-in, because switching "
            "the rule table alone relabels a large share of cells and would set the flag to 0 "
            "almost everywhere.\n\n"
            "Mann-Kendall fields: mk_gi_* describe the Gi* z-series that drives the class; "
            "mk_raw_* describe the raw value series. mk_tau, mk_p_value and mk_slope keep "
            "their 1.4 meaning (raw series) as deprecated aliases of mk_raw_*.\n\n"
            "Compatibility: a call that sets none of the 1.5 parameters (a script, model or "
            "history entry written for DataCube Lab 1.4) runs the datacube_legacy rule table "
            "and reproduces 1.4 results, with a warning. Set the rule table explicitly to use "
            "the 1.5 engine."
        )

    def _adv(self, param):
        param.setFlags(param.flags() | _FLAG_ADVANCED)
        return param

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, "Input panel data layer", [QgsProcessing.SourceType.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterField(
            self.ID_FIELD, "Location ID field", parentLayerParameterName=self.INPUT))
        self.addParameter(QgsProcessingParameterField(
            self.TIME_FIELD, "Time step field (numeric)", parentLayerParameterName=self.INPUT,
            type=QgsProcessingParameterField.DataType.Numeric))
        self.addParameter(QgsProcessingParameterField(
            self.VALUE_FIELD, "Value field", parentLayerParameterName=self.INPUT,
            type=QgsProcessingParameterField.DataType.Numeric))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_THRESHOLD,
            "Significance level (alpha; empty = rule table default: 0.10 esri, 0.05 others)",
            type=QgsProcessingParameterNumber.Type.Double,
            defaultValue=None, minValue=0.001, maxValue=0.2, optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.SPATIAL_REL, "Spatial relationship (Gi* neighbourhood)",
            options=[m[0] for m in self.SPATIAL_MODES], defaultValue=1))
        self.addParameter(QgsProcessingParameterNumber(
            self.DISTANCE, "Distance band (map units; 0 = auto)",
            type=QgsProcessingParameterNumber.Type.Double,
            defaultValue=0.0, minValue=0.0, optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.N_NEIGHBORS, "Number of neighbours (KNN)",
            type=QgsProcessingParameterNumber.Type.Integer,
            defaultValue=8, minValue=1, maxValue=100, optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.RULE_TABLE, "Pattern rule table",
            options=[m[0] for m in self.RULE_OPTIONS], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.TIME_STEP, "Neighborhood Time Step (k: neighbours at t ... t-k)",
            type=QgsProcessingParameterNumber.Type.Integer,
            defaultValue=1, minValue=0, maxValue=20))
        self.addParameter(QgsProcessingParameterEnum(
            self.GLOBAL_WINDOW, "Global window for Gi* mean and variance",
            options=[m[0] for m in self.WINDOW_OPTIONS], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.FDR, "Apply Benjamini-Hochberg FDR correction over all bins", defaultValue=True))
        self.addParameter(self._adv(QgsProcessingParameterEnum(
            self.INFERENCE, "Gi* inference",
            options=[m[0] for m in self.INFERENCE_OPTIONS], defaultValue=0)))
        self.addParameter(self._adv(QgsProcessingParameterNumber(
            self.NSIM, "Permutations (nsim)",
            type=QgsProcessingParameterNumber.Type.Integer,
            defaultValue=999, minValue=19, maxValue=99999)))
        self.addParameter(self._adv(QgsProcessingParameterNumber(
            self.SEED, "Random seed (permutation and bootstrap)",
            type=QgsProcessingParameterNumber.Type.Integer,
            defaultValue=20261115, minValue=0)))
        self.addParameter(QgsProcessingParameterBoolean(
            self.PROBABILITY, "Compute class probabilities (bootstrap)", defaultValue=False))
        self.addParameter(self._adv(QgsProcessingParameterEnum(
            self.BOOT_METHOD, "Bootstrap",
            options=[m[0] for m in self.BOOT_OPTIONS], defaultValue=0)))
        self.addParameter(self._adv(QgsProcessingParameterNumber(
            self.N_BOOT, "Bootstrap replicates",
            type=QgsProcessingParameterNumber.Type.Integer,
            defaultValue=100, minValue=10, maxValue=10000)))
        self.addParameter(self._adv(QgsProcessingParameterNumber(
            self.BLOCK_LENGTH, "Moving-block length (time steps)",
            type=QgsProcessingParameterNumber.Type.Integer,
            defaultValue=2, minValue=1, maxValue=50)))
        self.addParameter(self._adv(QgsProcessingParameterEnum(
            self.STABILITY, "Stability flag: single changes to test",
            options=[c[1] for c in eng.STABILITY_CHOICES], allowMultiple=True,
            defaultValue=[7, 8], optional=True)))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, "EHSA classified output"))

    # Parameters introduced in 1.5. A call that sets none of them was written for 1.4.
    NEW_IN_15 = (RULE_TABLE, TIME_STEP, GLOBAL_WINDOW, FDR, INFERENCE, NSIM, SEED, PROBABILITY,
                 BOOT_METHOD, N_BOOT, BLOCK_LENGTH, STABILITY)

    # ------------------------------------------------------------------
    def _weights(self, coords, mode, n_neighbors, distance, n):
        if mode == "none" or coords is None:
            return eng.padded_weights([[] for _ in range(n)], n, include_self=True), None
        adj = build_weights(coords, mode=mode, k=n_neighbors, distance=distance,
                            include_self=False, row_standardize=False)
        return eng.padded_weights(adj, n, include_self=True), adj

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        id_field = self.parameterAsString(parameters, self.ID_FIELD, context)
        time_field = self.parameterAsString(parameters, self.TIME_FIELD, context)
        value_field = self.parameterAsString(parameters, self.VALUE_FIELD, context)
        alpha_raw = parameters.get(self.P_THRESHOLD)
        alpha = (None if alpha_raw is None or alpha_raw == ""
                 else self.parameterAsDouble(parameters, self.P_THRESHOLD, context))
        spatial_mode = self.SPATIAL_MODES[
            self.parameterAsEnum(parameters, self.SPATIAL_REL, context)][1]
        distance = self.parameterAsDouble(parameters, self.DISTANCE, context)
        n_neighbors = self.parameterAsInt(parameters, self.N_NEIGHBORS, context)
        rule_table = self.RULE_OPTIONS[self.parameterAsEnum(parameters, self.RULE_TABLE, context)][1]
        legacy_call = not any(key in parameters for key in self.NEW_IN_15)
        if legacy_call:
            rule_table = "datacube_legacy"
            feedback.pushWarning(
                "This call sets none of the DataCube Lab 1.5 EHSA parameters, so it was written "
                "for version 1.4: it runs the datacube_legacy rule table, which reproduces the "
                "1.4 classes. The 1.5 default is esri_pro (space-time Gi*, FDR, ArcGIS Pro "
                "definitions); set RULE_TABLE explicitly to use it.")
        elif self.RULE_TABLE not in parameters:
            feedback.pushWarning(
                "RULE_TABLE is not set; using the 1.5 default esri_pro. DataCube Lab 1.4 used a "
                "different classifier (datacube_legacy), so classes differ from 1.4 results.")
        k_time = self.parameterAsInt(parameters, self.TIME_STEP, context)
        window = self.WINDOW_OPTIONS[self.parameterAsEnum(parameters, self.GLOBAL_WINDOW, context)][1]
        fdr = self.parameterAsBool(parameters, self.FDR, context)
        inference = self.INFERENCE_OPTIONS[
            self.parameterAsEnum(parameters, self.INFERENCE, context)][1]
        nsim = self.parameterAsInt(parameters, self.NSIM, context)
        seed = self.parameterAsInt(parameters, self.SEED, context)
        want_prob = self.parameterAsBool(parameters, self.PROBABILITY, context)
        boot_method = self.BOOT_OPTIONS[self.parameterAsEnum(parameters, self.BOOT_METHOD, context)][1]
        n_boot = self.parameterAsInt(parameters, self.N_BOOT, context)
        block_len = self.parameterAsInt(parameters, self.BLOCK_LENGTH, context)
        stab_idx = self.parameterAsEnums(parameters, self.STABILITY, context) or []
        stab_choices = [eng.STABILITY_CHOICES[i][0] for i in stab_idx
                        if 0 <= i < len(eng.STABILITY_CHOICES)]

        panel = read_panel(source, id_field, time_field, value_field)
        locs = panel.locations
        times = panel.times
        loc_geom = panel.loc_geom

        if len(times) < 3:
            raise QgsProcessingException(f"Need >= 3 time steps (got {len(times)}).")
        if len(locs) < 2:
            raise QgsProcessingException("Need >= 2 spatial units.")
        n = len(locs)
        feedback.pushInfo(f"EHSA: {n} locations x {len(times)} steps")

        X = np.array([[panel.loc_times.get(loc, {}).get(t, 0.0) for loc in locs] for t in times],
                     dtype=float)

        coords = None
        if spatial_mode != "none":
            coords = []
            missing = 0
            for loc in locs:
                xy = centroid_xy(loc_geom.get(loc))
                if xy is None:
                    missing += 1
                    coords.append((0.0, 0.0))
                else:
                    coords.append(xy)
            if missing:
                feedback.pushWarning(
                    f"{missing} location(s) lack geometry; falling back to a "
                    "global z-score (no spatial weighting).")
                spatial_mode = "none"
                coords = None
        (idx, w), adj = self._weights(coords, spatial_mode, n_neighbors, distance, n)
        if adj is not None:
            avg_nb = sum(neighbour_counts(adj)) / float(n)
            if spatial_mode == "distance_band":
                band_str = "auto" if distance <= 0 else f"{distance:.4g}"
                feedback.pushInfo(f"Gi* spatial weights: fixed distance band ({band_str}); "
                                  f"avg neighbours/location: {avg_nb:.1f}")
            else:
                feedback.pushInfo(f"Gi* spatial weights: {n_neighbors} nearest neighbours; "
                                  f"avg neighbours/location: {avg_nb:.1f}")

        if rule_table == "datacube_legacy":
            feedback.pushInfo("Rule table datacube_legacy reproduces DataCube Lab 1.4: per-slice "
                              "Gi*, no time lag, no FDR; time step, window, FDR and inference "
                              "options do not apply.")
        if inference == "permutation" and rule_table != "datacube_legacy":
            if nsim < 999:
                feedback.pushWarning(
                    f"nsim = {nsim} < 999: with few permutations the random seed alone changes "
                    "a noticeable share of classes. Use nsim >= 999 for reported results.")
            feedback.pushInfo(f"Conditional permutation: nsim = {nsim}, seed = {seed}")

        run_kw = dict(rule_table=rule_table, alpha=alpha, k_time=k_time, window=window, fdr=fdr,
                      inference=inference, nsim=nsim, seed=seed)
        res = eng.run_ehsa(X, idx=idx, w=w, **run_kw)
        alpha = float(res.spec["alpha"])
        if spatial_mode == "knn":
            res.spec["nbh"] = f"knn{n_neighbors}"
        elif spatial_mode == "distance_band":
            res.spec["nbh"] = "band_auto" if distance <= 0 else f"band{distance:.6g}"
        else:
            res.spec["nbh"] = "none"
        tag = res.tag
        feedback.pushInfo(f"Rule table: {rule_table} ({eng.RULE_TABLE_DESCRIPTIONS[rule_table]})")
        feedback.pushInfo(f"Specification: {tag}")
        feedback.setProgress(20)

        def _progress(b, B):
            if feedback.isCanceled():
                raise QgsProcessingException("Canceled by the user.")
            feedback.setProgress(20 + int(50 * b / B))

        if self.STABILITY in parameters and stab_choices and not want_prob:
            feedback.pushWarning("The stability flag is computed only together with class "
                                 "probabilities; the chosen stability options are ignored.")

        prob = None
        if want_prob:
            if inference == "permutation":
                feedback.pushWarning(
                    "Bootstrap with permutation inference runs nsim permutations for every "
                    "replicate; this can take a long time.")
            rng = np.random.default_rng(seed)
            prob = eng.class_probabilities(
                X, res.codes,
                lambda Xs: eng.run_ehsa(Xs, idx=idx, w=w, **run_kw).codes,
                B=n_boot, method=boot_method, block_length=block_len, rng=rng,
                progress=_progress)
            par = (f"theta = {prob.param:.4g}" if prob.method == "nb"
                   else f"block length = {prob.param}")
            feedback.pushInfo(f"Bootstrap: {prob.method}, B = {prob.B}, {par}")

        stable = None
        n_alt = 0
        if want_prob and stab_choices:
            alts = []
            for name, kw, drop, nb in eng.single_change_specs(run_kw, stab_choices):
                if feedback.isCanceled():
                    break
                Xa = X[1:] if drop else X
                if Xa.shape[0] < 3:
                    continue
                ia, wa = idx, w
                if nb:
                    if coords is None:
                        continue
                    alt_mode = "knn" if spatial_mode == "distance_band" else "distance_band"
                    (ia, wa), _ = self._weights(coords, alt_mode, n_neighbors, distance, n)
                alts.append(eng.run_ehsa(Xa, idx=ia, w=wa, **kw).codes)
                feedback.pushInfo(f"  stability spec: {name}")
            stable, n_alt = eng.stability_flag(res.codes, alts)
        feedback.setProgress(80)

        out_fields = QgsFields()
        out_fields.append(QgsField("location_id", QVariant.String))
        out_fields.append(QgsField("ehsa_code", QVariant.Int))
        out_fields.append(QgsField("ehsa_label", QVariant.String))
        out_fields.append(QgsField("rule_table", QVariant.String))
        out_fields.append(QgsField("ehsa_spec", QVariant.String))
        out_fields.append(QgsField("n_hot_bins", QVariant.Int))
        out_fields.append(QgsField("n_cold_bins", QVariant.Int))
        out_fields.append(QgsField("final_z", QVariant.Double))
        out_fields.append(QgsField("mk_gi_s", QVariant.Double))
        out_fields.append(QgsField("mk_gi_z", QVariant.Double))
        out_fields.append(QgsField("mk_gi_tau", QVariant.Double))
        out_fields.append(QgsField("mk_gi_p_value", QVariant.Double))
        out_fields.append(QgsField("mk_gi_slope", QVariant.Double))
        out_fields.append(QgsField("mk_gi_trend", QVariant.Int))
        out_fields.append(QgsField("mk_raw_tau", QVariant.Double))
        out_fields.append(QgsField("mk_raw_p_value", QVariant.Double))
        out_fields.append(QgsField("mk_raw_slope", QVariant.Double))
        # Deprecated aliases with their 1.4 meaning (raw value series), kept so that
        # models and scripts reading them keep working; use mk_raw_* instead.
        out_fields.append(QgsField("mk_tau", QVariant.Double))
        out_fields.append(QgsField("mk_p_value", QVariant.Double))
        out_fields.append(QgsField("mk_slope", QVariant.Double))
        if prob is not None:
            for c in range(eng.N_CLASSES):
                out_fields.append(QgsField(f"p_c{c:02d}", QVariant.Double))
            out_fields.append(QgsField("modal_code", QVariant.Int))
            out_fields.append(QgsField("modal_label", QVariant.String))
            out_fields.append(QgsField("p_modal", QVariant.Double))
            out_fields.append(QgsField("p_label", QVariant.Double))
            out_fields.append(QgsField("entropy_norm", QVariant.Double))
            out_fields.append(QgsField("bootstrap", QVariant.String))
            if stable is not None:
                out_fields.append(QgsField("stable", QVariant.Int))
                out_fields.append(QgsField("n_specs", QVariant.Int))

        (sink, dest_id) = self.parameterAsSink(
            parameters, self.OUTPUT, context,
            out_fields, source.wkbType(), source.sourceCrs(),
        )
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, self.OUTPUT))

        n_hot = res.n_hot
        n_cold = res.n_cold
        for i, loc in enumerate(locs):
            if feedback.isCanceled():
                break
            code = int(res.codes[i])
            tau_r, p_r, slope_r = mann_kendall_test(list(X[:, i]))
            s_val = float(res.mk_S[i])
            trend = (1 if s_val > 0 else -1 if s_val < 0 else 0) if res.mk_p[i] < alpha else 0
            attrs = [
                loc, code, EHSA_LABELS.get(code, "Unknown"), rule_table, tag,
                int(n_hot[i]), int(n_cold[i]), round(float(res.z[-1, i]), 6),
                s_val, round(float(res.mk_z[i]), 6), round(float(res.mk_tau[i]), 6),
                round(float(res.mk_p[i]), 6), round(float(res.mk_slope[i]), 6), trend,
                round(tau_r, 6), round(p_r, 6), round(slope_r, 6),
                round(tau_r, 6), round(p_r, 6), round(slope_r, 6),
            ]
            if prob is not None:
                attrs.extend(round(float(v), 6) for v in prob.P[i])
                mc = int(prob.modal[i])
                attrs.extend([mc, EHSA_LABELS.get(mc, "Unknown"),
                              round(float(prob.p_modal[i]), 6), round(float(prob.p_label[i]), 6),
                              round(float(prob.entropy[i]), 6), f"{prob.method};B={prob.B}"])
                if stable is not None:
                    attrs.extend([int(stable[i]), int(n_alt)])
            feat = QgsFeature(out_fields)
            feat.setGeometry(loc_geom.get(loc, QgsGeometry()))
            feat.setAttributes(attrs)
            sink.addFeature(feat, QgsFeatureSink.Flag.FastInsert)
            feedback.setProgress(80 + int(20 * i / n))

        counts = {}
        for c in res.codes:
            counts[int(c)] = counts.get(int(c), 0) + 1
        feedback.pushInfo("\nEHSA Classified Patterns Summary:")
        for code, count in sorted(counts.items(), key=lambda x: x[1], reverse=True):
            feedback.pushInfo(f"  - {EHSA_LABELS.get(code, 'Unknown')}: {count} locations "
                              f"({(count / n) * 100:.1f}%)")
        if prob is not None:
            lab = res.codes != 0
            if lab.any():
                feedback.pushInfo(f"Median P(reported class) among labelled locations: "
                                  f"{float(np.median(prob.p_label[lab])):.3f}")
            if stable is not None:
                feedback.pushInfo(f"Stable over {n_alt} single changes: "
                                  f"{int(stable.sum())} of {n} locations")
        feedback.pushInfo("")

        try:
            pp = EHSASymbologyPostProcessor(rule_table, tag)
            if context.willLoadLayerOnCompletion(dest_id):
                context.layerToLoadOnCompletionDetails(dest_id).setPostProcessor(pp)
                _KEEP_ALIVE.append(pp)
            elif context.willLoadLayerOnCompletion(self.OUTPUT):
                context.layerToLoadOnCompletionDetails(self.OUTPUT).setPostProcessor(pp)
                _KEEP_ALIVE.append(pp)
        except Exception as exc:
            feedback.pushWarning(f"Could not apply automatic EHSA symbology: {exc}")

        feedback.pushInfo(f"EHSA complete: {n} locations classified.")
        return {self.OUTPUT: dest_id}
