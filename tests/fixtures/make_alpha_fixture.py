# -*- coding: utf-8 -*-
"""Build ``ehsa_parity_alpha.json.gz``: parity expectations at alpha 0.01, 0.05 and 0.10.

Repository-only (``tests/fixtures`` is excluded from the plugin zip).  It reuses
the cubes and ring-1 neighbour lists of ``ehsa_parity_ref.json.gz`` and asks the
external reference engine (``ehsa_core.py``) for the classes at the three
significance levels the stability flag uses.  Before writing, it checks that the
reference reproduces the expectations already stored in the main fixture at each
rule table's default alpha (0.10 for esri_pro, 0.05 for the others), so both
files come from the same reference.  ``esri_103`` keeps the 1.5.0 reading
(``run_esri_v0``); ``esri_pro`` follows the rules ArcGIS Pro 3.5 executes.

The reference engine is not part of this repository.  Give the directory that
holds ``ehsa_core.py`` as the first argument or in the ``EHSA_REFERENCE_DIR``
environment variable, and run with an interpreter that has numpy, scipy and
pandas:

    python tests/fixtures/make_alpha_fixture.py <directory with ehsa_core.py>
"""
from __future__ import annotations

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
E = None  # the reference engine module, set by load_reference()


def load_reference(argv):
    """Import ``ehsa_core`` from the directory named on the command line or in
    ``EHSA_REFERENCE_DIR``."""
    global E
    ref = argv[1] if len(argv) > 1 else os.environ.get("EHSA_REFERENCE_DIR", "")
    ref_dir = pathlib.Path(ref).expanduser().resolve() if ref else None
    if ref_dir is None or not (ref_dir / "ehsa_core.py").is_file():
        raise SystemExit("Give the directory that holds ehsa_core.py as the first argument "
                         "or in the EHSA_REFERENCE_DIR environment variable.")
    sys.path.insert(0, str(ref_dir))
    sys.dont_write_bytecode = True
    E = importlib.import_module("ehsa_core")


ALPHAS = (0.01, 0.05, 0.10)
VARIANTS = [
    ("pro_default", dict(version="pro")),
    ("pro_slice", dict(version="pro", window="slice")),
    ("pro_nofdr", dict(version="pro", fdr=False)),
    ("pro_k2", dict(version="pro", k_time=2)),
]


def csr(neighbours):
    n = len(neighbours)
    rows = [i for i, nb in enumerate(neighbours) for _ in nb]
    cols = [j for nb in neighbours for j in nb]
    return sp.csr_matrix((np.ones(len(cols)), (rows, cols)), shape=(n, n))


def reference(X, W, alpha):
    out = {"datacube_legacy": E.run_datacube(X, W, alpha=alpha)[0].tolist()}
    out["103_default"] = E.run_esri_v0(X, W, version="103", alpha=alpha)[0].tolist()
    for name, kw in VARIANTS:
        codes, Z = E.run_esri(X, W, alpha=alpha, **kw)
        out[name] = codes.tolist()
        if name == "pro_default":
            p = 2 * (1 - norm.cdf(np.abs(Z)))
            sig = E.bh_fdr(p, alpha)
            S, _, mkp = E.mann_kendall(Z)
            tau = S / (Z.shape[0] * (Z.shape[0] - 1) / 2.0)
            out["sfdep_rules_default"] = E.sfdep_rules(Z, sig, tau, mkp, alpha).tolist()
    return out


def main(argv=None):
    load_reference(sys.argv if argv is None else argv)
    with gzip.open(HERE / "ehsa_parity_ref.json.gz", "rt", encoding="utf-8") as fh:
        cases = json.load(fh)["cases"]
    out = {}
    for key, case in cases.items():
        X = np.array(case["X"], float)
        W = csr(case["neighbours"])
        out[key] = {f"{a:.2f}": reference(X, W, a) for a in ALPHAS}
        for name in out[key]["0.05"]:
            codes = out[key]["0.10" if name.startswith("pro_") else "0.05"][name]
            if codes != case["expected"][name]:
                raise SystemExit(f"{key}/{name}: reference no longer reproduces the main fixture")
    dest = HERE / "ehsa_parity_alpha.json.gz"
    with gzip.GzipFile(dest, "wb", mtime=0) as gz:
        gz.write(json.dumps({"source": "ehsa_core.py",
                             "alphas": list(ALPHAS), "cases": out}, sort_keys=True).encode("utf-8"))
    print(f"wrote {dest} ({dest.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
