# -*- coding: utf-8 -*-
"""Refresh the esri_pro expectations of ``ehsa_parity_ref.json.gz`` (engine 1.5.1).

Repository-only (``tests/fixtures`` is excluded from the plugin zip).  The cubes,
neighbour lists, the ``datacube_legacy``, ``esri_103`` and ``sfdep_0.2.5``
expectations and the permutation case stay as they are; this script checks that
the reference engine still reproduces them.  It rewrites what the 1.5.1 change
to ``esri_pro`` affects: the classes of every esri_pro variant (Pro's executed
rules, alpha 0.10, tie-corrected Mann-Kendall), the Mann-Kendall p-values of
the default variant, and the bootstrap class counts.

The reference engine (``ehsa_core.py``) and the bootstrap samplers
(``17_remedy_v2.py``) are not part of this repository.  Give the directory
that holds both as the first argument or in ``EHSA_REFERENCE_DIR``; run with
an interpreter that has numpy, scipy and pandas:

    python tests/fixtures/make_ref_fixture.py <directory with ehsa_core.py>
"""
from __future__ import annotations

import ast
import gzip
import importlib
import json
import os
import pathlib
import sys

import numpy as np
import scipy.sparse as sp
from scipy.stats import norm

HERE = pathlib.Path(__file__).resolve().parent
DEST = HERE / "ehsa_parity_ref.json.gz"

PRO_VARIANTS = [
    ("pro_default", dict()),
    ("pro_slice", dict(window="slice")),
    ("pro_k0", dict(k_time=0)),
    ("pro_nofdr", dict(fdr=False)),
    ("pro_k2", dict(k_time=2)),
]


def csr(neighbours):
    n = len(neighbours)
    rows = [i for i, nb in enumerate(neighbours) for _ in nb]
    cols = [j for nb in neighbours for j in nb]
    return sp.csr_matrix((np.ones(len(cols)), (rows, cols)), shape=(n, n))


def samplers(ref_dir, rng):
    """trend_fit / nb_sampler / block_sampler from 17_remedy_v2.py, rng injected."""
    tree = ast.parse((ref_dir / "17_remedy_v2.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef)
            and n.name in ("trend_fit", "nb_sampler", "block_sampler")]
    ns = {"np": np, "rng": rng}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "17_remedy_v2.py", "exec"), ns)
    return ns


def main(argv=None):
    argv = sys.argv if argv is None else argv
    ref = argv[1] if len(argv) > 1 else os.environ.get("EHSA_REFERENCE_DIR", "")
    ref_dir = pathlib.Path(ref).expanduser().resolve() if ref else None
    if ref_dir is None or not (ref_dir / "ehsa_core.py").is_file():
        raise SystemExit("Give the directory that holds ehsa_core.py as the first argument "
                         "or in the EHSA_REFERENCE_DIR environment variable.")
    sys.path.insert(0, str(ref_dir))
    sys.dont_write_bytecode = True
    E = importlib.import_module("ehsa_core")

    with gzip.open(DEST, "rt", encoding="utf-8") as fh:
        doc = json.load(fh)
    for key, case in doc["cases"].items():
        X = np.array(case["X"], float)
        W = csr(case["neighbours"])
        exp = case["expected"]
        # unchanged tables: the reference must still reproduce them
        same = {"datacube_legacy": E.run_datacube(X, W)[0],
                "103_default": E.run_esri_v0(X, W, version="103")[0]}
        Z = E.run_esri(X, W, version="pro")[1]
        sig = E.bh_fdr(2 * (1 - norm.cdf(np.abs(Z))), 0.05)
        S0, _, p0 = E.mann_kendall(Z)
        tau = S0 / (Z.shape[0] * (Z.shape[0] - 1) / 2.0)
        same["sfdep_rules_default"] = E.sfdep_rules(Z, sig, tau, p0, 0.05)
        for name, codes in same.items():
            if codes.tolist() != exp[name]:
                raise SystemExit(f"{key}/{name}: reference no longer reproduces the fixture")
        # esri_pro (1.5.1)
        for name, kw in PRO_VARIANTS:
            codes, Zv = E.run_esri(X, W, version="pro", **kw)
            exp[name] = codes.tolist()
            if name == "pro_default":
                St, _, pt = E.mann_kendall(Zv, ties=True)
                if St.tolist() != exp["mk_S_pro_default"]:
                    raise SystemExit(f"{key}: Mann-Kendall S changed")
                exp["z_pro_default"] = Zv.tolist()
                exp["mk_p_pro_default"] = pt.tolist()
        if "boot" in case:
            bt = case["boot"]
            rng = np.random.default_rng(bt["seed"])
            ns = samplers(ref_dir, rng)
            draw, par = ns["nb_sampler"](X) if bt["method"] == "nb" else ns["block_sampler"](X)
            if float(par) != bt["param"]:
                raise SystemExit(f"{key}: bootstrap sampler parameter changed")
            counts = np.zeros((X.shape[1], 17), int)
            for _ in range(bt["B"]):
                Xs = draw()
                counts[np.arange(X.shape[1]), E.run_esri(Xs, W, "pro")[0]] += 1
            bt["counts"] = counts.tolist()
        print(key, "ok", flush=True)
    doc["source"] = "ehsa_core.py (esri_pro as executed by ArcGIS Pro 3.5) + 17_remedy_v2.py"
    with gzip.GzipFile(DEST, "wb", mtime=0) as gz:
        gz.write(json.dumps(doc).encode("utf-8"))
    print(f"wrote {DEST} ({DEST.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
