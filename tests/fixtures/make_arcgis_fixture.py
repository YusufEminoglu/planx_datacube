# -*- coding: utf-8 -*-
"""Build ``ehsa_arcgis_pro.npz``: ArcGIS Pro 3.5 Emerging Hot Spot Analysis outputs.

Repository-only (``tests/fixtures`` is excluded from the plugin zip).  The 16
verification runs come from the P1 study (``pilot/arcgis_pro``): Chicago crime
counts at H3 r7/r8 (yearly, half-yearly, eight time windows with T = 10 or 20,
the individual-time-step window and k = 2) and GHSL built-up surface at H3 r6
(Türkiye, Egypt, Spain; 5-yearly).  Pro ran Create Space Time Cube From
Defined Locations and Emerging Hot Spot Analysis with CONTIGUITY_EDGES_CORNERS
(= H3 ring 1), so the neighbour lists here are H3 ring-1 lists in Pro's
location order.

Stored per run (key prefix ``<cube>__<run>/``): the cube values ``X`` (T, n)
as Pro read them, the ring-1 neighbours in CSR form (``indptr``, ``indices``),
``k`` and ``window``, Pro's PATTERN as DataCube Lab codes (``pattern``), Pro's
confidence bins (``hs_bin``, -3..3) and Pro's Mann-Kendall z of the Gi*
z-series (``trend_z``).

The P1 study scripts are not part of this repository.  Give the P1 project
directory (the one with ``scripts/31_arcgis_compare.py``) as the first argument
or in ``P1_EHSA_DIR``; run with an interpreter that has numpy, scipy, pandas,
pyarrow and h3.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent


def main(argv=None):
    argv = sys.argv if argv is None else argv
    ref = argv[1] if len(argv) > 1 else os.environ.get("P1_EHSA_DIR", "")
    root = pathlib.Path(ref).expanduser().resolve() if ref else None
    script = root / "scripts" / "31_arcgis_compare.py" if root else None
    if script is None or not script.is_file():
        raise SystemExit("Give the P1 project directory as the first argument or in P1_EHSA_DIR.")
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("cmp31", script)
    C = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(C)
    S = C.S

    arrays = {}
    for cube, run, k, win in C.CASES:
        u, X = C.load_cube(cube)
        W = S.weights(u, "ring1").tocsr()
        W.sort_indices()
        P = C.load_pro(cube, run)
        assert (P["loc"] == np.arange(len(u))).all()
        assert np.allclose(P["X"], X, rtol=0, atol=1e-9), cube
        key = f"{cube}__{run}"
        arrays[f"{key}/X"] = np.asarray(P["X"], float)
        arrays[f"{key}/indptr"] = W.indptr.astype(np.int32)
        arrays[f"{key}/indices"] = W.indices.astype(np.int32)
        arrays[f"{key}/k"] = np.array(k, np.int8)
        arrays[f"{key}/window"] = np.array(win)
        arrays[f"{key}/pattern"] = np.asarray(P["pattern"], np.int8)
        arrays[f"{key}/hs_bin"] = np.asarray(P["b"], np.int8)
        arrays[f"{key}/trend_z"] = np.asarray(P["tz"], float)
        print(key, X.shape, flush=True)
    dest = HERE / "ehsa_arcgis_pro.npz"
    np.savez_compressed(dest, **arrays)
    print(f"wrote {dest} ({dest.stat().st_size} bytes, {len(C.CASES)} runs)")


if __name__ == "__main__":
    main()
