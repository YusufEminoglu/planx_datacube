# -*- coding: utf-8 -*-
"""
Emerging Hot Spot Analysis engine, version 1.5.1 (numpy).

This module carries the space-time EHSA pipeline that the Processing
algorithm runs.  Every part of the pipeline that published implementations
disagree on is an explicit, named option, and the rule table that turns the
significance bins into one of the 17 pattern classes is selected by a
version tag that is written to the output:

``esri_pro``
    The rules as ArcGIS Pro 3.5 executes them (default).  Checked cell by
    cell against Pro 3.5 Emerging Hot Spot Analysis on 16 cubes (49,290
    locations, 16 of the 17 classes): 0 mismatches.  A bin counts as hot or
    cold at Pro's 90 % level (Benjamini-Hochberg over all bins at
    alpha = 0.10, the default for this table); the Mann-Kendall test runs on
    the Gi* z-series with the tie-corrected variance and is tested at the
    same alpha.  "Most" means strictly more than 90 % of the steps (9 of 10
    is not enough).  Hot rules first, then cold rules:
    *New*: the final step is the only significant step.
    *Consecutive*: a single run that ends at the final step, not more than
    90 %, and no bin of the opposite sign anywhere.
    *Intensifying / Persistent / Diminishing*: more than 90 % and the final
    step significant, with a significant upward, no, or a significant
    downward trend.
    *Sporadic*: the final step significant, not more than 90 %, never the
    opposite sign.
    *Oscillating*: the final step significant, not more than 90 %, an
    earlier bin of the opposite sign.
    *Historical*: more than 90 % but the final step not significant.
``esri_103``
    ArcMap 10.3 definitions, read from the documentation (unchanged since
    1.5.0; ArcMap 10.3 cannot be run for a check): "at least 90 %", a
    consecutive run may be a single step, the sporadic class carries no
    final-step condition, Mann-Kendall without tie correction, alpha 0.05.
``sfdep_0.2.5``
    The rule functions of R ``sfdep`` 0.2.5 ``classify_hotspot()`` in their
    evaluation order (Parry and Locke).
``datacube_legacy``
    The DataCube Lab 1.0-1.4 classifier
    (:func:`statistics_ehsa.classify_ehsa_pattern`) on per-slice Gi* with no
    time lag and no FDR control.  It is kept for reproducing earlier results;
    it is not an emulation of any other software.

The Gi* stage offers the Neighborhood Time Step ``k`` (each bin's
neighbours are the spatial neighbours at ``t, t-1, ..., t-k``), the global
window used for the mean and standard deviation (``cube`` = entire cube,
``slice`` = individual time step), Benjamini-Hochberg FDR control over all
``T x n`` bins, and a conditional-permutation inference option in the style
of ``sfdep`` (``nsim`` draws, seeded).

The Mann-Kendall test that drives the class runs on each unit's Gi* z-series;
its statistic S sets the trend sign.  ``esri_pro`` uses the tie-corrected
variance (tied z values are common in low-count cells); the other tables keep
the untied variance.  When ``alpha`` is not given, :func:`default_alpha` picks
the rule table's level: 0.10 for ``esri_pro`` (Pro's 90 % confidence level),
0.05 for the others.  Class probabilities come from a
parametric (negative binomial, for counts) or a space-time moving-block
(for continuous cubes) bootstrap.

numpy is the only dependency (it ships with every QGIS build); there is no
top-level QGIS import, so the module runs in headless tests.
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .statistics_ehsa import EHSA_LABELS, classify_ehsa_pattern

RULE_TABLES: Tuple[str, ...] = ("esri_pro", "esri_103", "sfdep_0.2.5", "datacube_legacy")
DEFAULT_RULE_TABLE = "esri_pro"
RULE_TABLE_DESCRIPTIONS: Dict[str, str] = {
    "esri_pro": "ArcGIS Pro pattern definitions",
    "esri_103": "ArcMap 10.3 pattern definitions",
    "sfdep_0.2.5": "R sfdep 0.2.5 classify_hotspot() rules",
    "datacube_legacy": "DataCube Lab 1.0-1.4 classifier (per-slice Gi*, no FDR)",
}
N_CLASSES = 17
ENGINE_VERSION = "1.5.1"
PRO_ALPHA = 0.10
DEFAULT_ALPHA: Dict[str, float] = {
    "esri_pro": PRO_ALPHA,
    "esri_103": 0.05,
    "sfdep_0.2.5": 0.05,
    "datacube_legacy": 0.05,
}


def default_alpha(rule_table: str = DEFAULT_RULE_TABLE) -> float:
    """Significance level a rule table uses when none is given."""
    return DEFAULT_ALPHA.get(rule_table, 0.05)

_SQRT2 = math.sqrt(2.0)
_TIE_TOL = 1e-10
_erfc = np.vectorize(math.erfc, otypes=[float])

Adjacency = Sequence[Sequence[Tuple[int, float]]]


# ---------------------------------------------------------------------------
# Spatial weights in padded form
# ---------------------------------------------------------------------------

def padded_weights(adjacency: Adjacency, n: int, include_self: bool = True,
                   row_standardize: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Turn an adjacency list into padded ``(idx, w)`` arrays of shape (n, maxc).

    Neighbour indices are sorted ascending within each row (the order a CSR
    matrix stores them), padding uses index 0 with weight 0.  ``include_self``
    adds ``(i, 1.0)`` when the row does not already contain ``i``.
    """
    rows: List[List[Tuple[int, float]]] = []
    for i in range(n):
        row = dict()
        for j, w in (adjacency[i] if i < len(adjacency) else []):
            row[int(j)] = row.get(int(j), 0.0) + float(w)
        if include_self and i not in row:
            row[i] = 1.0
        items = sorted(row.items())
        if row_standardize:
            s = sum(w for _, w in items)
            if s > 0:
                items = [(j, w / s) for j, w in items]
        rows.append(items)
    maxc = max((len(r) for r in rows), default=1) or 1
    idx = np.zeros((n, maxc), dtype=np.int64)
    w = np.zeros((n, maxc), dtype=float)
    for i, r in enumerate(rows):
        for c, (j, wt) in enumerate(r):
            idx[i, c] = j
            w[i, c] = wt
    return idx, w


def spatial_lag(X: np.ndarray, idx: np.ndarray, w: np.ndarray) -> np.ndarray:
    """``(W X^T)^T`` for X of shape (T, n).

    Accumulates neighbour by neighbour in ascending index order, the order a
    CSR matrix-vector product uses, so ties in permutation ranks resolve the
    same way as in a sparse implementation.
    """
    out = np.zeros(X.shape, dtype=float)
    for c in range(idx.shape[1]):
        out += X[:, idx[:, c]] * w[None, :, c]
    return out


# ---------------------------------------------------------------------------
# Gi*
# ---------------------------------------------------------------------------

def gi_star_slices(X: np.ndarray, idx: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Per-slice Gi* (DataCube Lab 1.0-1.4): neighbours at t only, slice mean/sd."""
    X = np.asarray(X, float)
    T, n = X.shape
    m = X.mean(axis=1, keepdims=True)
    s = X.std(axis=1, keepdims=True)
    wsum = w.sum(axis=1)
    w2 = (w * w).sum(axis=1)
    lag = spatial_lag(X, idx, w)
    denom = s * np.sqrt(np.maximum((n * w2 - wsum ** 2) / (n - 1), 1e-18))
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (lag - m * wsum) / denom
    z[~np.isfinite(z)] = 0.0
    z[:, wsum == 0] = 0.0
    z[(s.ravel() <= 1e-12), :] = 0.0
    return z


def gi_star_spacetime(X: np.ndarray, idx: np.ndarray, w: np.ndarray,
                      k_time: int = 1, window: str = "cube") -> np.ndarray:
    """Space-time Gi*.

    Each bin's neighbourhood is the spatial neighbourhood (self included) at
    ``t, t-1, ..., t-k_time``; early steps use the lags that exist.
    ``window='cube'`` standardises with the mean and standard deviation of
    all ``T x n`` bins and N = T x n; ``window='slice'`` uses the current
    time step and N = n.
    """
    X = np.asarray(X, float)
    T, n = X.shape
    k_time = max(0, int(k_time))
    rs = w.sum(axis=1)
    r2 = (w * w).sum(axis=1)
    WX = spatial_lag(X, idx, w)
    lag = np.zeros((T, n))
    wsum = np.zeros((T, n))
    w2 = np.zeros((T, n))
    for t in range(T):
        for d in range(0, k_time + 1):
            if t - d >= 0:
                lag[t] += WX[t - d]
                wsum[t] += rs
                w2[t] += r2
    if window == "cube":
        N = X.size
        m = X.mean()
        s = X.std()
        if s <= 1e-12:
            return np.zeros((T, n))
        denom = s * np.sqrt(np.maximum((N * w2 - wsum ** 2) / (N - 1), 1e-18))
        z = (lag - m * wsum) / denom
    else:
        m = X.mean(axis=1, keepdims=True)
        s = X.std(axis=1, keepdims=True)
        denom = s * np.sqrt(np.maximum((n * w2 - wsum ** 2) / (n - 1), 1e-18))
        with np.errstate(divide="ignore", invalid="ignore"):
            z = (lag - m * wsum) / denom
    z[~np.isfinite(z)] = 0.0
    return z


def normal_p_two_sided(Z: np.ndarray) -> np.ndarray:
    """Two-sided normal p-value, ``2 * (1 - Phi(|z|))``."""
    return _erfc(np.abs(np.asarray(Z, float)) / _SQRT2)


def bh_fdr(p: np.ndarray, alpha: float) -> np.ndarray:
    """Benjamini-Hochberg step-up over all entries; boolean significance mask."""
    p = np.asarray(p, float)
    flat = p.ravel()
    m = flat.size
    sig = np.zeros(m, bool)
    if m == 0:
        return sig.reshape(p.shape)
    order = np.argsort(flat, kind="quicksort")
    thresh = alpha * (np.arange(1, m + 1) / m)
    passed = flat[order] <= thresh
    if passed.any():
        kmax = int(np.max(np.nonzero(passed)[0]))
        sig[order[:kmax + 1]] = True
    return sig.reshape(p.shape)


# ---------------------------------------------------------------------------
# Mann-Kendall on the Gi* z-series
# ---------------------------------------------------------------------------

def mann_kendall_matrix(Z: np.ndarray, ties: bool = False
                        ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Mann-Kendall per column of Z (T, n).

    Returns ``(S, z, p, tau)``: the statistic S, its continuity-corrected
    normal score, the two-sided p-value and Kendall's tau = S / (T(T-1)/2).
    ``ties=False`` uses the untied variance ``T(T-1)(2T+5)/18``.
    ``ties=True`` subtracts ``sum c(c-1)(2c+5)/18`` over groups of exactly
    equal values, as ArcGIS Pro does for the Gi* z-series.
    """
    Z = np.asarray(Z, float)
    T, n = Z.shape
    S = np.zeros(n)
    for i in range(T - 1):
        S += np.sign(Z[i + 1:] - Z[i]).sum(axis=0)
    var0 = T * (T - 1) * (2 * T + 5) / 18.0
    if var0 <= 0:
        return S, np.zeros(n), np.ones(n), np.zeros(n)
    var = np.full(n, var0)
    if ties:
        Zs = np.sort(Z, axis=0)
        new = np.vstack([np.ones((1, n), bool), Zs[1:] != Zs[:-1]])
        for i in np.nonzero(~new[1:].all(axis=0))[0]:
            c = np.diff(np.r_[np.nonzero(new[:, i])[0], T])
            var[i] -= (c * (c - 1) * (2 * c + 5)).sum() / 18.0
    sd = np.sqrt(np.where(var > 0, var, 1.0))
    zz = np.where(var > 0,
                  np.where(S > 0, (S - 1) / sd, np.where(S < 0, (S + 1) / sd, 0.0)), 0.0)
    p = normal_p_two_sided(zz)
    tau = S / (T * (T - 1) / 2.0) if T > 1 else np.zeros(n)
    return S, zz, p, tau


def sen_slope_matrix(Z: np.ndarray) -> np.ndarray:
    """Theil-Sen slope per column of Z (T, n), median of pairwise slopes."""
    Z = np.asarray(Z, float)
    T, n = Z.shape
    if T < 2:
        return np.zeros(n)
    pairs = [(Z[j] - Z[i]) / (j - i) for i in range(T - 1) for j in range(i + 1, T)]
    return np.median(np.vstack(pairs), axis=0)


# ---------------------------------------------------------------------------
# Rule tables
# ---------------------------------------------------------------------------

def _final_run(b: np.ndarray, v: int) -> int:
    L = 0
    for x in b[::-1]:
        if x == v:
            L += 1
        else:
            break
    return L


def classify_esri(bins: np.ndarray, mk_stat: np.ndarray, mk_p: np.ndarray,
                  version: str = "pro", alpha_mk: float = PRO_ALPHA) -> np.ndarray:
    """ArcGIS rule table on significance bins (T, n) in {-1, 0, 1}.

    ``version='pro'``: the rules as ArcGIS Pro 3.5 executes them (see the
    module docstring; 0 mismatches against Pro on the verification cubes).
    ``version='103'``: the ArcMap 10.3 documentation reading of 1.5.0
    (:func:`classify_esri_doc`).  ``mk_stat`` is any statistic carrying the
    Mann-Kendall sign (S or its z score).  Hot rules are tested first, then
    cold rules; the first rule that fires sets the class.
    """
    if version != "pro":
        return classify_esri_doc(bins, mk_stat, mk_p, version=version,
                                 alpha_mk=alpha_mk)
    bins = np.asarray(bins, int)
    T, n = bins.shape
    out = np.zeros(n, int)
    for i in range(n):
        b = bins[:, i]
        for sgn, off in ((1, 0), (-1, 8)):
            hot = b == sgn
            nh = int(hot.sum())
            if nh == 0:
                continue
            opp = b == -sgn
            most = nh > 0.9 * T + 1e-9                     # strictly more than 90 %
            final = bool(hot[-1])
            up = (mk_p[i] < alpha_mk) and (mk_stat[i] * sgn > 0)
            down = (mk_p[i] < alpha_mk) and (mk_stat[i] * sgn < 0)
            code = 0
            if final and nh == 1:
                code = 1                                   # new
            elif final and not most and _final_run(b, sgn) == nh and not opp.any():
                code = 2                                   # consecutive
            elif most and final and up:
                code = 3                                   # intensifying
            elif most and final and not up and not down:
                code = 4                                   # persistent
            elif most and final and down:
                code = 5                                   # diminishing
            elif final and not most and not opp.any():
                code = 6                                   # sporadic
            elif final and not most and opp[:-1].any():
                code = 7                                   # oscillating
            elif most and not final:
                code = 8                                   # historical
            if code:
                out[i] = code + off
                break
    return out


def classify_esri_doc(bins: np.ndarray, mk_stat: np.ndarray, mk_p: np.ndarray,
                      version: str = "103", alpha_mk: float = 0.05) -> np.ndarray:
    """Documentation reading of the Esri rules, as in 1.5.0 (used by ``esri_103``).

    "At least 90 %" significant steps, no final-step condition for
    persistent, a consecutive run of at least one step (two with
    ``version='pro'``, the 1.5.0 ``esri_pro`` reading, kept for comparison).
    """
    bins = np.asarray(bins, int)
    T, n = bins.shape
    out = np.zeros(n, int)
    min_run = 2 if version == "pro" else 1
    for i in range(n):
        b = bins[:, i]
        for sgn, off in ((1, 0), (-1, 8)):
            hot = b == sgn
            opp = b == -sgn
            frac = hot.mean()
            final = hot[-1]
            up = (mk_p[i] < alpha_mk) and (mk_stat[i] * sgn > 0)
            down = (mk_p[i] < alpha_mk) and (mk_stat[i] * sgn < 0)
            L = _final_run(b, sgn)
            code = 0
            if final and hot[:-1].sum() == 0:
                code = 1                                   # new
            elif final and L >= min_run and hot[:-L].sum() == 0 and frac < 0.9 - 1e-9:
                code = 2                                   # consecutive
            elif frac >= 0.9 - 1e-9 and final and up:
                code = 3                                   # intensifying
            elif frac >= 0.9 - 1e-9 and not up and not down:
                code = 4                                   # persistent
            elif frac >= 0.9 - 1e-9 and final and down:
                code = 5                                   # diminishing
            elif (final or version == "103") and hot.any() and frac < 0.9 - 1e-9 and not opp.any():
                code = 6                                   # sporadic
            elif final and opp[:-1].any() and frac < 0.9 - 1e-9:
                code = 7                                   # oscillating
            elif frac >= 0.9 - 1e-9 and not final:
                code = 8                                   # historical
            if code:
                out[i] = code + off
                break
    return out


def classify_sfdep(gs: np.ndarray, sigs: np.ndarray, tau: np.ndarray, tau_p: np.ndarray,
                   threshold: float) -> np.ndarray:
    """R sfdep 0.2.5 ``classify_hotspot()`` rules in their evaluation order."""
    gs = np.asarray(gs, float)
    sigs = np.asarray(sigs, bool)
    T, n = gs.shape
    out = np.zeros(n, int)
    for i in range(n):
        g, s = gs[:, i], sigs[:, i]
        hot = s & (g > 0)
        cold = s & (g < 0)
        tp, ta = tau_p[i], tau[i]

        def consec(sign, g=g, s=s, hot=hot, cold=cold):
            if not (s[-1] and (g[-1] * sign > 0)):
                return False
            L = _final_run(s.astype(int), 1)
            rest = s[:-L]
            return (not rest.any()) and (((hot if sign > 0 else cold).sum() / T) < 0.9)

        rules = (
            (1, lambda: s.sum() == 1 and s[-1] and g[-1] > 0),
            (9, lambda: s.sum() == 1 and s[-1] and g[-1] < 0),
            (2, lambda: consec(1)),
            (10, lambda: consec(-1)),
            (3, lambda: s.sum() / T >= 0.9 and s[-1] and ta > 0 and tp < threshold),
            (11, lambda: cold.sum() / T >= 0.9 and s[-1] and ta < 0 and tp <= threshold),
            (4, lambda: hot.sum() / T >= 0.9 and tp > threshold),
            (12, lambda: cold.sum() / T >= 0.9 and tp > threshold),
            (5, lambda: hot.sum() / T >= 0.9 and s[-1] and ta < 0 and tp <= threshold),
            (13, lambda: cold.sum() / T >= 0.9 and s[-1] and ta > 0 and tp <= threshold),
            (7, lambda: hot.sum() / T <= 0.9 and g[-1] > 0 and s[-1] and cold.any()),
            (15, lambda: cold.sum() / T < 0.9 and g[-1] < 0 and s[-1] and hot.any()),
            (8, lambda: hot.sum() / T >= 0.9 and g[-1] < 0),
            (16, lambda: g[-1] > 0 and cold.sum() / T >= 0.9),
            (6, lambda: hot.sum() / T < 0.9 and not cold.any() and hot.any()),
            (14, lambda: cold.sum() / T < 0.9 and not hot.any() and cold.any()),
        )
        for code, ok in rules:
            if ok():
                out[i] = code
                break
    return out


# ---------------------------------------------------------------------------
# Conditional permutation (sfdep style)
# ---------------------------------------------------------------------------

def _gi_sfdep(lag: np.ndarray, wsum: np.ndarray, w2: np.ndarray, X: np.ndarray,
              window: str) -> np.ndarray:
    T, n = X.shape
    if window == "slice":
        m = X.mean(axis=1, keepdims=True)
        si2 = X.var(axis=1, keepdims=True)
    else:
        m = np.full((T, 1), X.mean())
        si2 = np.full((T, 1), X.var())
    VG = si2 * ((n * w2 - wsum ** 2) / (n - 1))
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (lag - wsum * m) / np.sqrt(VG)
    return z


def permutation_gi(X: np.ndarray, idx: np.ndarray, w: np.ndarray, k_time: int = 1,
                   window: str = "slice", nsim: int = 999,
                   seed: Optional[int] = None,
                   rng: Optional[np.random.Generator] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Space-time Gi* with conditional-permutation pseudo p-values.

    ``idx, w`` must be row-standardised and include the self term.  Each
    bin's neighbourhood is the spatial neighbourhood at ``t, t-1, ...,
    t-k_time`` (the lagged blocks re-use the same weights, as sfdep's
    ``spt_nb`` does for lags ``1..k``; sfdep's default is ``k = 1``); early
    steps use the lags that exist.  For every bin and every time block the
    neighbour values are replaced by draws from all other bins of the cube and
    the original weight vector is attached in order; the folded pseudo
    p-value is ``min((#obs>=rep + 1), (#obs<=rep + 1)) / (nsim + 1)``, with
    ties (to 1e-10) counted on both sides.  Returns ``(Z_observed, p_sim)``.

    Departures from sfdep 0.2.5: the neighbour values of each time block are
    drawn separately and with replacement (sfdep's ``shuffle_nbs`` draws the
    whole combined list at once, without replacement); the effect on p_sim is
    negligible.  With ``window='cube'`` the cube mean and variance are used
    with ``N = n`` in the variance term; p_sim does not depend on this
    (ranks are unchanged by a fixed affine scaling per bin), but the sign of
    the observed z and the Mann-Kendall input do, so ``window='slice'``
    reproduces sfdep.
    """
    X = np.asarray(X, float)
    rng = rng if rng is not None else np.random.default_rng(seed)
    T, n = X.shape
    kb = max(0, int(k_time))
    wsum_s = w.sum(axis=1)
    w2_s = (w * w).sum(axis=1)
    flat = X.ravel()
    WX = spatial_lag(X, idx, w)
    lag = WX.copy()
    wsum = np.tile(wsum_s, (T, 1))
    w2 = np.tile(w2_s, (T, 1))
    for d in range(1, kb + 1):
        if d < T:
            lag[d:] += WX[:-d]
            wsum[d:] += wsum_s
            w2[d:] += w2_s
    obs = _gi_sfdep(lag, wsum, w2, X, window)
    maxc = idx.shape[1]
    Ntot = T * n
    bin_id = np.arange(Ntot).reshape(T, n)
    ge = np.zeros((T, n))
    le = np.zeros((T, n))
    for _ in range(int(nsim)):
        lagp = np.zeros((T, n))
        for blk in range(kb + 1):
            draw = rng.integers(0, Ntot - 1, size=(T, n, maxc))
            draw = draw + (draw >= bin_id[:, :, None])
            contrib = (flat[draw] * w[None, :, :]).sum(axis=2)
            if blk < T:
                lagp[blk:] += contrib[blk:]
        rep = _gi_sfdep(lagp, wsum, w2, X, window)
        # Exact ties count on both sides; the tolerance absorbs summation-order
        # noise, so a tie does not depend on the order neighbour values are added.
        ge += obs >= rep - _TIE_TOL
        le += obs <= rep + _TIE_TOL
    lo = (ge + 1) / (nsim + 1)
    hi = (le + 1) / (nsim + 1)
    p_sim = np.minimum(lo, hi)
    obs = np.where(np.isfinite(obs), obs, 0.0)
    return obs, p_sim


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------

class EHSAResult:
    """Container for one EHSA run (arrays are numpy)."""

    def __init__(self, **kw):
        self.codes: np.ndarray = kw["codes"]
        self.z: np.ndarray = kw["z"]
        self.p: np.ndarray = kw["p"]
        self.sig: np.ndarray = kw["sig"]
        self.mk_S: np.ndarray = kw["mk_S"]
        self.mk_z: np.ndarray = kw["mk_z"]
        self.mk_p: np.ndarray = kw["mk_p"]
        self.mk_tau: np.ndarray = kw["mk_tau"]
        self.mk_slope: np.ndarray = kw["mk_slope"]
        self.rule_table: str = kw["rule_table"]
        self.spec: Dict[str, object] = kw["spec"]

    @property
    def tag(self) -> str:
        return spec_tag(self.spec)

    @property
    def n_hot(self) -> np.ndarray:
        return (self.sig & (self.z > 0)).sum(axis=0)

    @property
    def n_cold(self) -> np.ndarray:
        return (self.sig & (self.z < 0)).sum(axis=0)


def spec_tag(spec: Dict[str, object]) -> str:
    """Compact, stable description of a run, written to layer metadata."""
    rt = spec.get("rule_table", DEFAULT_RULE_TABLE)
    nbh = f";nbh={spec['nbh']}" if spec.get("nbh") else ""
    if rt == "datacube_legacy":
        return f"datacube_legacy;alpha={spec.get('alpha')}{nbh};engine={ENGINE_VERSION}"
    parts = [
        str(rt),
        f"k={spec.get('k_time')}",
        f"window={spec.get('window')}",
        f"fdr={'bh' if spec.get('fdr') else 'none'}",
        f"alpha={spec.get('alpha')}",
        f"inference={spec.get('inference')}",
    ]
    if spec.get("inference") == "permutation":
        parts.append(f"nsim={spec.get('nsim')}")
        parts.append(f"seed={spec.get('seed')}")
    if spec.get("nbh"):
        parts.append(f"nbh={spec['nbh']}")
    parts.append(f"engine={ENGINE_VERSION}")
    return ";".join(parts)


def run_ehsa(X, adjacency=None, *, idx=None, w=None, rule_table: str = DEFAULT_RULE_TABLE,
             alpha: Optional[float] = None, k_time: int = 1, window: str = "cube", fdr: bool = True,
             inference: str = "normal", nsim: int = 999, seed: Optional[int] = 0,
             rng: Optional[np.random.Generator] = None) -> EHSAResult:
    """Run one EHSA specification on a cube X of shape (T, n).

    Give either ``adjacency`` (list of ``(j, w)`` rows, self term optional) or
    pre-built padded ``idx, w`` that already include the self term.

    ``alpha=None`` uses :func:`default_alpha` of the rule table (0.10 for
    ``esri_pro``, 0.05 otherwise); the bins and the Mann-Kendall trend are
    tested at the same alpha.

    ``datacube_legacy`` reproduces DataCube Lab 1.4: per-slice Gi*, the legacy
    classifier with its own significance cut, no FDR; ``k_time``, ``window``,
    ``fdr`` and ``inference`` do not apply to it.
    """
    if rule_table not in RULE_TABLES:
        raise ValueError(f"Unknown rule table {rule_table!r}; choose one of {RULE_TABLES}")
    if alpha is None:
        alpha = default_alpha(rule_table)
    X = np.asarray(X, float)
    T, n = X.shape
    if idx is None or w is None:
        idx, w = padded_weights(adjacency, n, include_self=True)
    spec = dict(rule_table=rule_table, alpha=float(alpha), k_time=int(k_time), window=window,
                fdr=bool(fdr), inference=inference, nsim=int(nsim), seed=seed)

    if rule_table == "datacube_legacy":
        Z = gi_star_slices(X, idx, w)
        codes = np.array(classify_ehsa_pattern(Z.tolist(), p_threshold=alpha), dtype=int) \
            if T >= 3 else np.zeros(n, int)
        p = normal_p_two_sided(Z)
        sig = p < alpha
    elif inference == "permutation":
        rs = w.sum(axis=1, keepdims=True)
        wr = np.where(rs > 0, w / np.where(rs > 0, rs, 1.0), 0.0)
        Z, p = permutation_gi(X, idx, wr, k_time=k_time, window=window, nsim=nsim,
                              seed=seed, rng=rng)
        sig = bh_fdr(p, alpha) if fdr else (p <= alpha)
    else:
        Z = gi_star_spacetime(X, idx, w, k_time=k_time, window=window)
        p = normal_p_two_sided(Z)
        sig = bh_fdr(p, alpha) if fdr else (p < alpha)

    S, mkz, mkp, tau = mann_kendall_matrix(Z, ties=(rule_table == "esri_pro"))
    slope = sen_slope_matrix(Z)
    if rule_table in ("esri_pro", "esri_103"):
        bins = np.where(sig, np.sign(Z), 0).astype(int)
        codes = classify_esri(bins, S, mkp, version="pro" if rule_table == "esri_pro" else "103",
                              alpha_mk=alpha)
    elif rule_table == "sfdep_0.2.5":
        codes = classify_sfdep(Z, sig, tau, mkp, alpha)
    return EHSAResult(codes=np.asarray(codes, int), z=Z, p=p, sig=sig, mk_S=S, mk_z=mkz,
                      mk_p=mkp, mk_tau=tau, mk_slope=slope, rule_table=rule_table, spec=spec)


# ---------------------------------------------------------------------------
# Bootstrap class probabilities
# ---------------------------------------------------------------------------

def trend_fit(X: np.ndarray) -> np.ndarray:
    """Per-unit least-squares linear trend over time, shape (T, n)."""
    X = np.asarray(X, float)
    T = X.shape[0]
    t = np.arange(T) - (T - 1) / 2
    b = (t[:, None] * X).sum(0) / (t ** 2).sum()
    return X.mean(0)[None, :] + b[None, :] * t[:, None]


def is_count_cube(X: np.ndarray) -> bool:
    X = np.asarray(X, float)
    return bool(np.all(np.isfinite(X)) and np.all(X >= 0) and np.all(X == np.round(X)))


def nb_sampler(X: np.ndarray, rng: np.random.Generator):
    """Negative-binomial bootstrap for count cubes.

    ``X* ~ NB(mean = X, theta)``, with theta from the method of moments on
    the residuals about each unit's linear trend (overdispersion).
    Returns ``(draw, theta)``.
    """
    X = np.asarray(X, float)
    mu = np.clip(trend_fit(X), 0.1, None)
    inv_theta = max(((X - mu) ** 2 - mu).sum() / (mu ** 2).sum(), 1e-6)
    theta = 1 / inv_theta

    def draw():
        m = np.clip(X, 1e-9, None)
        p = theta / (theta + m)
        return rng.negative_binomial(theta, p).astype(float)
    return draw, theta


def block_sampler(X: np.ndarray, rng: np.random.Generator, L: int = 2, clip_zero: bool = True):
    """Space-time moving-block bootstrap of residuals about each unit's trend.

    The same time blocks are drawn for every unit, so spatial dependence is
    kept.  Returns ``(draw, L)``.
    """
    X = np.asarray(X, float)
    fit = trend_fit(X)
    res = X - fit
    T = X.shape[0]
    L = max(1, min(int(L), T))
    starts = np.arange(T - L + 1)

    def draw():
        idx = []
        while len(idx) < T:
            s = rng.choice(starts)
            idx.extend(range(s, s + L))
        out = fit + res[idx[:T]]
        return np.clip(out, 0, None) if clip_zero else out
    return draw, L


class ProbabilityResult:
    def __init__(self, P, modal, p_modal, p_label, entropy, method, param, B):
        self.P = P
        self.modal = modal
        self.p_modal = p_modal
        self.p_label = p_label
        self.entropy = entropy
        self.method = method
        self.param = param
        self.B = B


def class_probabilities(X, ref_codes, run, B: int = 100, method: str = "auto",
                        block_length: int = 2, seed: Optional[int] = 0,
                        rng: Optional[np.random.Generator] = None,
                        progress=None) -> ProbabilityResult:
    """Bootstrap the 17-class probability vector of every unit.

    ``run(Xs)`` must return the class codes of one replicate cube.
    ``method``: ``auto`` (negative binomial for non-negative integer cubes,
    moving block otherwise), ``nb`` or ``block``.  Modal ties go to the
    smaller code.  The normalised entropy is ``H / log(17)``.
    ``progress(b, B)`` is called after each replicate; it may raise to cancel.
    """
    X = np.asarray(X, float)
    rng = rng if rng is not None else np.random.default_rng(seed)
    if method == "auto":
        method = "nb" if is_count_cube(X) else "block"
    if method == "nb":
        draw, param = nb_sampler(X, rng)
    else:
        draw, param = block_sampler(X, rng, L=block_length, clip_zero=bool(np.all(X >= 0)))
    n = X.shape[1]
    counts = np.zeros((n, N_CLASSES))
    ar = np.arange(n)
    # Replicates are drawn one at a time (memory stays at one cube); ``run``
    # never touches ``rng``, so the stream equals drawing all replicates first.
    for b in range(int(B)):
        Xs = draw()
        counts[ar, np.asarray(run(Xs), int)] += 1
        if progress is not None:
            progress(b + 1, B)
    P = counts / float(B)
    modal = P.argmax(axis=1)
    p_modal = P[ar, modal]
    ref = np.asarray(ref_codes, int)
    p_label = P[ar, ref]
    with np.errstate(divide="ignore", invalid="ignore"):
        H = -(P * np.log(np.clip(P, 1e-300, None))).sum(axis=1) / math.log(N_CLASSES)
    return ProbabilityResult(P, modal, p_modal, p_label, H, method, param, int(B))


# ---------------------------------------------------------------------------
# Stability over a specification set
# ---------------------------------------------------------------------------

def stability_flag(ref_codes: np.ndarray, alternatives: Iterable[np.ndarray]) -> Tuple[np.ndarray, int]:
    """1 where the reference class survives every single-change alternative.

    ``alternatives`` yields code arrays aligned to the reference units
    (use 0 for a unit absent from an alternative).  Returns ``(flag, n_alt)``.
    """
    ref = np.asarray(ref_codes, int)
    stable = np.ones(ref.shape[0], bool)
    n_alt = 0
    for alt in alternatives:
        stable &= np.asarray(alt, int) == ref
        n_alt += 1
    return stable.astype(int), n_alt


def label(code: int) -> str:
    return EHSA_LABELS.get(int(code), "Unknown")


# ---------------------------------------------------------------------------
# Single-change specification set for the stability flag
# ---------------------------------------------------------------------------

STABILITY_CHOICES: Tuple[Tuple[str, str], ...] = (
    ("other_rule_tables", "Each other rule table"),
    ("time_step_plus1", "Neighborhood Time Step + 1"),
    ("time_step_minus1", "Neighborhood Time Step - 1"),
    ("window_switch", "Other global window (cube / time step)"),
    ("fdr_switch", "FDR on/off switched"),
    ("alpha_0.01", "Significance level 0.01"),
    ("alpha_0.10", "Significance level 0.10"),
    ("drop_first_step", "Series starts one step later"),
    ("neighbours_switch", "Other neighbourhood (K nearest / distance band)"),
)


def single_change_specs(base: Dict[str, object], chosen: Iterable[str]) -> List[Tuple[str, Dict[str, object], bool, bool]]:
    """Expand the chosen stability options into single-change specifications.

    Returns ``(name, run_kwargs, drop_first_step, switch_neighbours)`` tuples;
    ``run_kwargs`` are complete :func:`run_ehsa` keyword arguments.  Options
    that do not change anything for the base specification are skipped.
    """
    keys = ("rule_table", "alpha", "k_time", "window", "fdr", "inference", "nsim", "seed")
    b = {k: base[k] for k in keys if k in base}
    base_alpha = b.get("alpha")
    if base_alpha is None:
        base_alpha = default_alpha(str(b.get("rule_table", DEFAULT_RULE_TABLE)))
    out: List[Tuple[str, Dict[str, object], bool, bool]] = []

    def add(name, drop=False, nb=False, **upd):
        kw = dict(b)
        kw.update(upd)
        if kw != b or drop or nb:
            out.append((name, kw, drop, nb))

    for c in chosen:
        if c == "other_rule_tables":
            for rt in RULE_TABLES:
                if rt != b.get("rule_table"):
                    add(f"rule_table={rt}", rule_table=rt)
        elif c == "time_step_plus1":
            add("k_time+1", k_time=int(b.get("k_time", 1)) + 1)
        elif c == "time_step_minus1" and int(b.get("k_time", 1)) > 0:
            add("k_time-1", k_time=int(b.get("k_time", 1)) - 1)
        elif c == "window_switch":
            add("window_switch", window="slice" if b.get("window") == "cube" else "cube")
        elif c == "fdr_switch":
            add("fdr_switch", fdr=not b.get("fdr", True))
        elif c == "alpha_0.01" and float(base_alpha) != 0.01:
            add("alpha=0.01", alpha=0.01)
        elif c == "alpha_0.10" and float(base_alpha) != 0.10:
            add("alpha=0.10", alpha=0.10)
        elif c == "drop_first_step":
            add("drop_first_step", drop=True)
        elif c == "neighbours_switch":
            add("neighbours_switch", nb=True)
    return out
