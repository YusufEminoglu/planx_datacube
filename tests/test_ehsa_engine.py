# -*- coding: utf-8 -*-
"""Regression tests for the EHSA engine 1.5 (core/ehsa_engine.py).

The parity fixture ``fixtures/ehsa_parity_ref.json.gz`` holds three fixed
cubes (Chicago crime counts at H3 r7 and r8, yearly; GHSL built-up surface,
Egypt, H3 r5, 5-yearly) with ring-1 neighbour lists, and the classes, Gi*
z-scores, Mann-Kendall statistics, permutation classes and bootstrap counts
that an external reference engine (``ehsa_core.py`` and its bootstrap
samplers) produced on them.  ``ehsa_parity_alpha.json.gz``
adds the classes at alpha 0.01, 0.05 and 0.10 from the same reference.  The
engine must reproduce every class exactly.

The reference shares its rule code with this engine, so the parity shows that
the port is faithful; it is not an independent validation of the method.  The
``datacube_legacy`` expectations call the plugin's own 1.4 classifier.

The independent check is ``ehsa_arcgis_pro.npz``: the outputs of ArcGIS Pro 3.5
Emerging Hot Spot Analysis on 16 cubes (Chicago crime counts and GHSL built-up
surface, 49,290 locations).  The ``esri_pro`` rule table must give Pro's
pattern in every location and Pro's 90 % significance bins in every bin.

Runs headless (numpy only, no QGIS).
"""
from __future__ import annotations

import gzip
import json
import os
import sys

import numpy as np
import pytest

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJ))

from planx_datacube.core import ehsa_engine as E  # noqa: E402
from planx_datacube.core import statistics_ehsa as legacy  # noqa: E402

FIXTURE = os.path.join(PROJ, "tests", "fixtures", "ehsa_parity_ref.json.gz")
FIXTURE_ALPHA = os.path.join(PROJ, "tests", "fixtures", "ehsa_parity_alpha.json.gz")
FIXTURE_PRO = os.path.join(PROJ, "tests", "fixtures", "ehsa_arcgis_pro.npz")


@pytest.fixture(scope="module")
def cases():
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as fh:
        return json.load(fh)["cases"]


def _prep(case):
    X = np.array(case["X"], float)
    adj = [[(j, 1.0) for j in nb] for nb in case["neighbours"]]
    idx, w = E.padded_weights(adj, X.shape[1])
    return X, idx, w


SPECS = {
    "datacube_legacy": dict(rule_table="datacube_legacy"),
    "pro_default": dict(rule_table="esri_pro"),
    "pro_slice": dict(rule_table="esri_pro", window="slice"),
    "pro_k0": dict(rule_table="esri_pro", k_time=0),
    "pro_k2": dict(rule_table="esri_pro", k_time=2),
    "pro_nofdr": dict(rule_table="esri_pro", fdr=False),
    "103_default": dict(rule_table="esri_103"),
    "sfdep_rules_default": dict(rule_table="sfdep_0.2.5"),
}


# ---------------------------------------------------------------- parity
@pytest.mark.parametrize("case_key", ["chicago_r7_yr", "chicago_r8_yr", "ghsl_EGY_r5_5y"])
@pytest.mark.parametrize("spec", sorted(SPECS))
def test_rule_table_parity(cases, case_key, spec):
    case = cases[case_key]
    X, idx, w = _prep(case)
    res = E.run_ehsa(X, idx=idx, w=w, **SPECS[spec])
    exp = np.array(case["expected"][spec])
    assert np.array_equal(res.codes, exp), f"{case_key}/{spec}: {(res.codes != exp).sum()} differ"


@pytest.fixture(scope="module")
def alpha_cases():
    with gzip.open(FIXTURE_ALPHA, "rt", encoding="utf-8") as fh:
        return json.load(fh)["cases"]


ALPHA_SPECS = {
    "datacube_legacy": dict(rule_table="datacube_legacy"),
    "pro_default": dict(rule_table="esri_pro"),
    "pro_slice": dict(rule_table="esri_pro", window="slice"),
    "pro_nofdr": dict(rule_table="esri_pro", fdr=False),
    "pro_k2": dict(rule_table="esri_pro", k_time=2),
    "103_default": dict(rule_table="esri_103"),
    "sfdep_rules_default": dict(rule_table="sfdep_0.2.5"),
}


@pytest.mark.parametrize("alpha", ["0.01", "0.05", "0.10"])
@pytest.mark.parametrize("case_key", ["chicago_r7_yr", "chicago_r8_yr", "ghsl_EGY_r5_5y"])
@pytest.mark.parametrize("spec", sorted(ALPHA_SPECS))
def test_rule_table_parity_other_alpha(cases, alpha_cases, case_key, spec, alpha):
    """The Mann-Kendall trend test runs at the Gi* alpha, as in the reference."""
    X, idx, w = _prep(cases[case_key])
    res = E.run_ehsa(X, idx=idx, w=w, alpha=float(alpha), **ALPHA_SPECS[spec])
    exp = np.array(alpha_cases[case_key][alpha][spec])
    assert np.array_equal(res.codes, exp),         f"{case_key}/{spec}/alpha={alpha}: {(res.codes != exp).sum()} differ"


@pytest.mark.parametrize("case_key", ["chicago_r7_yr", "chicago_r8_yr", "ghsl_EGY_r5_5y"])
def test_gi_star_and_mk_on_z_series(cases, case_key):
    case = cases[case_key]
    X, idx, w = _prep(case)
    res = E.run_ehsa(X, idx=idx, w=w, rule_table="esri_pro")
    assert np.allclose(res.z, np.array(case["expected"]["z_pro_default"]), atol=1e-12)
    assert np.array_equal(res.mk_S, np.array(case["expected"]["mk_S_pro_default"]))
    assert np.allclose(res.mk_p, np.array(case["expected"]["mk_p_pro_default"]), atol=1e-12)


def test_legacy_table_equals_v14_classifier(cases):
    """datacube_legacy must stay identical to classify_ehsa_pattern on per-slice Gi*."""
    case = cases["chicago_r7_yr"]
    X, idx, w = _prep(case)
    adj = [[(j, 1.0) for j in nb] + [(i, 1.0)] for i, nb in enumerate(case["neighbours"])]
    z_by_t = [legacy.getis_ord_gi_star_matrix(list(row), adj) for row in X]
    old = legacy.classify_ehsa_pattern(z_by_t, 0.05)
    res = E.run_ehsa(X, idx=idx, w=w, rule_table="datacube_legacy")
    assert res.codes.tolist() == old


def test_permutation_parity(cases):
    case = cases["chicago_r7_yr"]
    pm = case["perm"]
    X, idx, w = _prep(case)
    res = E.run_ehsa(X, idx=idx, w=w, rule_table="sfdep_0.2.5", inference="permutation",
                     window="slice", fdr=False, alpha=pm["threshold"], k_time=1,
                     nsim=pm["nsim"], seed=pm["seed"])
    assert np.array_equal(res.codes, np.array(pm["codes"]))
    # pseudo p-values agree except where exact ties are counted on both sides
    diff = np.abs(res.p - np.array(pm["p_sim"]))
    assert diff.max() <= 2.0 / (pm["nsim"] + 1) + 1e-12
    assert (diff > 0).mean() < 0.05


@pytest.mark.parametrize("case_key", ["chicago_r7_yr", "ghsl_EGY_r5_5y"])
def test_bootstrap_parity(cases, case_key):
    case = cases[case_key]
    bt = case["boot"]
    X, idx, w = _prep(case)
    ref = E.run_ehsa(X, idx=idx, w=w, rule_table="esri_pro")
    pr = E.class_probabilities(
        X, ref.codes, lambda Xs: E.run_ehsa(Xs, idx=idx, w=w, rule_table="esri_pro").codes,
        B=bt["B"], method=bt["method"], seed=bt["seed"])
    assert pr.param == pytest.approx(bt["param"], rel=0, abs=0)
    assert np.array_equal(np.rint(pr.P * bt["B"]).astype(int), np.array(bt["counts"]))


# ---------------------------------------------------------------- unit behaviour
def test_rule_tables_and_default():
    assert E.RULE_TABLES == ("esri_pro", "esri_103", "sfdep_0.2.5", "datacube_legacy")
    assert E.DEFAULT_RULE_TABLE == "esri_pro"
    with pytest.raises(ValueError):
        E.run_ehsa(np.ones((4, 3)), [[], [], []], rule_table="arcgis")


def test_spec_tag_carries_table_and_options():
    X = np.arange(30, dtype=float).reshape(5, 6)
    adj = [[(j, 1.0) for j in (i - 1, i + 1) if 0 <= j < 6] for i in range(6)]
    res = E.run_ehsa(X, adj, rule_table="esri_103", k_time=2, window="slice", fdr=False)
    assert res.tag.startswith("esri_103;k=2;window=slice;fdr=none;alpha=0.1;inference=normal")
    assert res.tag.endswith(f"engine={E.ENGINE_VERSION}")
    perm = E.run_ehsa(X, adj, rule_table="sfdep_0.2.5", inference="permutation", nsim=19, seed=3)
    assert "nsim=19" in perm.tag and "seed=3" in perm.tag
    assert "nbh=" not in res.tag


def test_spec_tag_records_neighbourhood_before_engine():
    spec = dict(rule_table="esri_pro", k_time=1, window="cube", fdr=True, alpha=0.05,
                inference="normal", nbh="knn8")
    assert E.spec_tag(spec).endswith(f";nbh=knn8;engine={E.ENGINE_VERSION}")
    legacy = E.spec_tag(dict(rule_table="datacube_legacy", alpha=0.05, nbh="band_auto"))
    assert legacy == f"datacube_legacy;alpha=0.05;nbh=band_auto;engine={E.ENGINE_VERSION}"


def _bins(rows):
    return np.array(rows, int).reshape(-1, 1)


def test_esri_new_vs_consecutive_by_version():
    b = _bins([0, 0, 0, 0, 0, 0, 0, 0, 1, 1])
    S = np.array([0.0])
    p = np.array([1.0])
    assert E.classify_esri(b, S, p, "pro")[0] == 2
    b1 = _bins([0] * 9 + [1])
    assert E.classify_esri(b1, S, p, "pro")[0] == 1
    assert E.classify_esri(b1, S, p, "103")[0] == 1


def test_esri_sporadic_needs_final_step_in_pro_only():
    b = _bins([1, 0, 1, 0, 0, 1, 0, 0, 0, 0])
    S = np.array([0.0])
    p = np.array([1.0])
    assert E.classify_esri(b, S, p, "pro")[0] == 0
    assert E.classify_esri(b, S, p, "103")[0] == 6


def test_esri_trend_classes_follow_mk_sign():
    b = _bins([1] * 10)
    assert E.classify_esri(b, np.array([30.0]), np.array([0.001]), "pro")[0] == 3
    assert E.classify_esri(b, np.array([-30.0]), np.array([0.001]), "pro")[0] == 5
    assert E.classify_esri(b, np.array([5.0]), np.array([0.5]), "pro")[0] == 4
    bc = _bins([-1] * 10)
    assert E.classify_esri(bc, np.array([-30.0]), np.array([0.001]), "pro")[0] == 11
    # esri_103 shares the executed rules: 9 of 10 not final is sporadic (no final condition)
    hist = _bins([1] * 9 + [0])
    assert E.classify_esri(hist, np.array([0.0]), np.array([1.0]), "103")[0] == 6
    assert E.classify_esri(_bins([1] * 11 + [0]), np.array([0.0]), np.array([1.0]), "103")[0] == 8


# ---------------------------------------------------------------- esri_pro as Pro executes it
def test_pro_ninety_percent_is_not_most():
    S0, p1 = np.array([0.0]), np.array([1.0])
    # 9 of 10 hot steps: not "most"; not final -> no pattern, not historical or persistent
    assert E.classify_esri(_bins([1] * 9 + [0]), S0, p1, "pro")[0] == 0
    # 9 of 10 as one final run -> consecutive; split -> sporadic
    assert E.classify_esri(_bins([0] + [1] * 9), np.array([30.0]), np.array([0.001]), "pro")[0] == 2
    assert E.classify_esri(_bins([1, 0] + [1] * 8), np.array([30.0]), np.array([0.001]), "pro")[0] == 6
    # 11 of 12 is more than 90 %
    assert E.classify_esri(_bins([0] + [1] * 11), np.array([30.0]), np.array([0.001]), "pro")[0] == 3
    assert E.classify_esri(_bins([1] * 11 + [0]), S0, p1, "pro")[0] == 8


def test_pro_persistent_needs_final_step():
    b = _bins([1] * 19 + [0])          # 95 %, final step not significant
    assert E.classify_esri(b, np.array([0.0]), np.array([1.0]), "pro")[0] == 8
    assert E.classify_esri(_bins([1] * 20), np.array([0.0]), np.array([1.0]), "pro")[0] == 4


def test_pro_consecutive_and_sporadic_need_no_opposite_bin():
    S0, p1 = np.array([0.0]), np.array([1.0])
    assert E.classify_esri(_bins([-1, 0, 0, 0, 0, 0, 0, 0, 1, 1]), S0, p1, "pro")[0] == 7
    assert E.classify_esri(_bins([0, 0, 0, 0, 0, 0, 0, 0, 1, 1]), S0, p1, "pro")[0] == 2
    # New ignores earlier bins of the opposite sign
    assert E.classify_esri(_bins([-1, -1, 0, 0, 0, 0, 0, 0, 0, 1]), S0, p1, "pro")[0] == 1
    # cold side mirrors the hot side
    assert E.classify_esri(_bins([1, 0, 0, 0, 0, 0, 0, 0, -1, -1]), S0, p1, "pro")[0] == 15


def test_mk_tie_correction():
    Z = np.array([[1.0], [1.0], [2.0], [2.0], [2.0], [3.0], [0.5], [4.0]])
    S, z0, p0, _ = E.mann_kendall_matrix(Z)
    S1, z1, p1, _ = E.mann_kendall_matrix(Z, ties=True)
    T = 8
    var = T * (T - 1) * (2 * T + 5) / 18.0 - (2 * 1 * 9 + 3 * 2 * 11) / 18.0
    assert S1[0] == S[0]
    assert z1[0] == pytest.approx((S[0] - 1) / np.sqrt(var), abs=1e-12)
    assert abs(z1[0]) > abs(z0[0]) and p1[0] < p0[0]
    # no ties: identical to the untied variance
    Zc = np.array([[0.0], [1.0], [0.5], [2.0], [3.0], [2.5], [4.0]])
    assert np.allclose(E.mann_kendall_matrix(Zc)[1], E.mann_kendall_matrix(Zc, ties=True)[1])


def test_default_alpha_per_rule_table():
    assert E.default_alpha("esri_pro") == 0.10
    assert E.default_alpha("esri_103") == 0.10
    for rt in ("sfdep_0.2.5", "datacube_legacy"):
        assert E.default_alpha(rt) == 0.05
    X = np.arange(30, dtype=float).reshape(5, 6)
    adj = [[(j, 1.0) for j in (i - 1, i + 1) if 0 <= j < 6] for i in range(6)]
    assert ";alpha=0.1;" in E.run_ehsa(X, adj).tag
    assert ";alpha=0.05;" in E.run_ehsa(X, adj, rule_table="sfdep_0.2.5").tag
    assert E.run_ehsa(X, adj, rule_table="datacube_legacy").spec["alpha"] == 0.05
    base = dict(rule_table="esri_pro", alpha=None, k_time=1, window="cube", fdr=True,
                inference="normal", nsim=999, seed=0)
    names = [s[0] for s in E.single_change_specs(base, ["alpha_0.01", "alpha_0.10"])]
    assert names == ["alpha=0.01"]


@pytest.mark.parametrize("case_key", ["chicago_r7_yr", "chicago_r8_yr", "ghsl_EGY_r5_5y"])
def test_esri_103_parity_with_reference(cases, case_key):
    """esri_103 equals the reference engine's 10.3 table (ehsa_core.run_esri(version='103')):
    alpha 0.10, tie-corrected MK, executed rules with the 10.3 sporadic rule."""
    X, idx, w = _prep(cases[case_key])
    res = E.run_ehsa(X, idx=idx, w=w, rule_table="esri_103")
    assert res.spec["alpha"] == 0.10
    S, _, p, _ = E.mann_kendall_matrix(res.z, ties=True)
    assert np.array_equal(res.mk_p, p)
    exp = np.array(cases[case_key]["expected"]["103_default"])
    assert np.array_equal(res.codes, exp), f"{case_key}: {(res.codes != exp).sum()} differ"


@pytest.fixture(scope="module")
def pro_runs():
    A = np.load(FIXTURE_PRO)
    keys = sorted({k.split("/")[0] for k in A.files})
    return A, keys


def test_arcgis_pro_fixture_covers_all_runs(pro_runs):
    A, keys = pro_runs
    assert len(keys) == 16
    n = sum(A[f"{k}/pattern"].size for k in keys)
    assert n == 49290
    classes = set()
    for k in keys:
        classes |= set(A[f"{k}/pattern"].tolist())
    assert len(classes - {0}) == 15            # 16 of the 17 classes, No Pattern included


@pytest.mark.parametrize("run", [
    "chicago_r7_half-s4-24__cube_k1", "chicago_r7_yr-s0-10__cube_k1", "chicago_r7_yr__cube_k1",
    "chicago_r8_half-s0-10__cube_k1", "chicago_r8_half-s0-20__cube_k1",
    "chicago_r8_half-s14-24__cube_k1", "chicago_r8_half-s4-24__cube_k1",
    "chicago_r8_half-s7-17__cube_k1", "chicago_r8_half__cube_k1", "chicago_r8_yr-s2-12__cube_k1",
    "chicago_r8_yr__cube_k1", "chicago_r8_yr__cube_k2", "chicago_r8_yr__slice_k1",
    "ghsl_EGY_r6_5y__cube_k1", "ghsl_ESP_r6_5y__cube_k1", "ghsl_TUR_r6_5y__cube_k1"])
def test_esri_pro_matches_arcgis_pro(pro_runs, run):
    """esri_pro at its defaults reproduces ArcGIS Pro 3.5 EHSA: 0 pattern mismatches."""
    A, _ = pro_runs

    def g(f):
        return A[f"{run}/{f}"]
    X = g("X")
    ip, ind = g("indptr"), g("indices")
    n = X.shape[1]
    adj = [[(int(j), 1.0) for j in ind[ip[i]:ip[i + 1]]] for i in range(n)]
    idx, w = E.padded_weights(adj, n)
    res = E.run_ehsa(X, idx=idx, w=w, rule_table="esri_pro", k_time=int(g("k")),
                     window=str(g("window")))
    assert res.spec["alpha"] == 0.10
    bins_mm = int((res.sig != (np.abs(g("hs_bin")) >= 1)).sum())
    assert bins_mm == 0, f"{run}: {bins_mm} significance bins differ from Pro"
    mm = int((res.codes != g("pattern")).sum())
    assert mm == 0, f"{run}: {mm} of {n} patterns differ from Pro"
    if run.startswith("chicago"):
        # tie-corrected MK of the Gi* z-series equals Pro's TREND_ZSCORE
        assert np.allclose(res.mk_z, g("trend_z"), atol=1e-6)


def test_mk_on_z_series_and_sign_from_s():
    Z = np.array([[0.0], [1.0], [0.5], [2.0], [3.0], [2.5], [4.0]])
    S, z, p, tau = E.mann_kendall_matrix(Z)
    assert S[0] == 17
    assert tau[0] == pytest.approx(17 / 21)
    assert z[0] > 0 and p[0] < 0.05


def test_bh_fdr_matches_hand_computation():
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205])
    sig = E.bh_fdr(p, 0.05)
    assert sig.tolist() == [True, True, False, False, False, False, False, False]


def test_window_and_time_step_change_z():
    rng = np.random.default_rng(1)
    X = rng.poisson(5, size=(8, 10)).astype(float)
    adj = [[(j, 1.0) for j in (i - 1, i + 1) if 0 <= j < 10] for i in range(10)]
    idx, w = E.padded_weights(adj, 10)
    zc = E.gi_star_spacetime(X, idx, w, 1, "cube")
    zs = E.gi_star_spacetime(X, idx, w, 1, "slice")
    z0 = E.gi_star_spacetime(X, idx, w, 0, "slice")
    assert not np.allclose(zc, zs)
    assert not np.allclose(zs, z0)
    assert np.allclose(z0, E.gi_star_slices(X, idx, w))


def test_permutation_time_lags_follow_k():
    """Permutation inference builds lags 1..k (sfdep spt_nb); observed z = normal-theory z."""
    rng = np.random.default_rng(7)
    X = rng.poisson(5, size=(9, 60)).astype(float)
    adj = [[(j, 1.0) for j in (i - 1, i + 1, i - 10, i + 10) if 0 <= j < 60] for i in range(60)]
    idx, w = E.padded_weights(adj, 60)
    wr = w / w.sum(axis=1, keepdims=True)
    for k in (0, 1, 2, 3):
        z_obs, p = E.permutation_gi(X, idx, wr, k_time=k, window="slice", nsim=19, seed=1)
        assert np.allclose(z_obs, E.gi_star_spacetime(X, idx, wr, k, "slice"), atol=1e-10)
        assert p.min() >= 1.0 / 20
    z1, _ = E.permutation_gi(X, idx, wr, k_time=1, window="slice", nsim=19, seed=1)
    z2, _ = E.permutation_gi(X, idx, wr, k_time=2, window="slice", nsim=19, seed=1)
    assert np.allclose(z1[:2], z2[:2]) and not np.allclose(z1[2:], z2[2:])
    res = E.run_ehsa(X, adj, rule_table="sfdep_0.2.5", inference="permutation", k_time=2,
                     window="slice", nsim=19, seed=1)
    assert ";k=2;" in res.tag and np.allclose(res.z, z2)


def test_stability_time_step_alternative_changes_permutation_run():
    rng = np.random.default_rng(8)
    X = rng.poisson(5, size=(8, 12)).astype(float)
    adj = [[(j, 1.0) for j in (i - 1, i + 1) if 0 <= j < 12] for i in range(12)]
    base = dict(rule_table="sfdep_0.2.5", alpha=0.05, k_time=1, window="slice", fdr=False,
                inference="permutation", nsim=19, seed=3)
    (name, kw, _, _), = E.single_change_specs(base, ["time_step_plus1"])
    a = E.run_ehsa(X, adj, **base)
    b = E.run_ehsa(X, adj, **kw)
    assert name == "k_time+1" and not np.allclose(a.z, b.z)


def test_bootstrap_progress_can_cancel():
    rng = np.random.default_rng(9)
    X = rng.poisson(5, size=(6, 10)).astype(float)
    adj = [[(j, 1.0) for j in (i - 1, i + 1) if 0 <= j < 10] for i in range(10)]
    ref = E.run_ehsa(X, adj)
    seen = []

    def progress(b, B):
        seen.append(b)
        if b == 3:
            raise RuntimeError("cancel")
    with pytest.raises(RuntimeError):
        E.class_probabilities(X, ref.codes, lambda Xs: E.run_ehsa(Xs, adj).codes, B=50,
                              seed=1, progress=progress)
    assert seen == [1, 2, 3]


def test_permutation_is_seeded():
    rng = np.random.default_rng(2)
    X = rng.poisson(4, size=(6, 12)).astype(float)
    adj = [[(j, 1.0) for j in (i - 1, i + 1) if 0 <= j < 12] for i in range(12)]
    a = E.run_ehsa(X, adj, rule_table="sfdep_0.2.5", inference="permutation", nsim=49, seed=5)
    b = E.run_ehsa(X, adj, rule_table="sfdep_0.2.5", inference="permutation", nsim=49, seed=5)
    assert np.array_equal(a.p, b.p)
    assert a.p.min() >= 1.0 / 50


def test_probability_outputs_are_consistent():
    rng = np.random.default_rng(3)
    X = rng.poisson(6, size=(10, 25)).astype(float)
    X[:, :5] += np.arange(10)[:, None] * 3
    adj = [[(j, 1.0) for j in (i - 1, i + 1, i - 5, i + 5) if 0 <= j < 25] for i in range(25)]
    idx, w = E.padded_weights(adj, 25)
    ref = E.run_ehsa(X, idx=idx, w=w)
    pr = E.class_probabilities(X, ref.codes, lambda Xs: E.run_ehsa(Xs, idx=idx, w=w).codes,
                               B=20, seed=4)
    assert pr.method == "nb"
    assert pr.P.shape == (25, 17)
    assert np.allclose(pr.P.sum(axis=1), 1.0)
    assert np.all(pr.p_modal >= pr.p_label - 1e-12)
    assert np.all((pr.entropy >= -1e-12) & (pr.entropy <= 1 + 1e-12))
    assert np.array_equal(pr.modal, pr.P.argmax(axis=1))
    cont = E.class_probabilities(X + 0.5, ref.codes, lambda Xs: E.run_ehsa(Xs, idx=idx, w=w).codes,
                                 B=10, seed=4)
    assert cont.method == "block" and cont.param == 2


def test_stability_flag_and_single_change_specs():
    base = dict(rule_table="esri_pro", alpha=0.05, k_time=1, window="cube", fdr=True,
                inference="normal", nsim=999, seed=0)
    specs = E.single_change_specs(base, ["other_rule_tables", "time_step_minus1", "window_switch",
                                         "fdr_switch", "alpha_0.10", "drop_first_step"])
    names = [s[0] for s in specs]
    assert names == ["rule_table=esri_103", "rule_table=sfdep_0.2.5", "rule_table=datacube_legacy",
                     "k_time-1", "window_switch", "fdr_switch", "alpha=0.10", "drop_first_step"]
    assert all(sum(kw[k] != base[k] for k in base) <= 1 for _, kw, _, _ in specs)
    flag, n = E.stability_flag(np.array([1, 2, 0]), [np.array([1, 2, 0]), np.array([1, 3, 0])])
    assert flag.tolist() == [1, 0, 1] and n == 2


def test_docstring_no_longer_claims_esri_compatibility():
    assert "ESRI-compatible" not in (legacy.__doc__ or "")
    assert "ESRI-compatible" not in (legacy.classify_ehsa_pattern.__doc__ or "")
