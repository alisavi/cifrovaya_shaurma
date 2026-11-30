# -*- coding: utf-8 -*-
"""Tests for the analysis extras: PCA, meta-analysis, clusters, cache, metrics."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import analysis as A
from clusters import CLUSTER_FEATURES, run_clusters
from eda import NUMERIC, pca_analysis
from meta import fisher_meta
from survey import design_cov_logit, weighted_prevalence


class ExtrasTest(unittest.TestCase):
    def test_pca_shapes_and_variance(self):
        rng = np.random.default_rng(0)
        df = pd.DataFrame({c: rng.normal(size=200) for c in NUMERIC})
        df["log_kcal"] = df["log_kcal"] + df["log_prot"]
        pca = pca_analysis(df)
        self.assertEqual(pca["n"], 200)
        self.assertGreater(len(pca["explained"]), 1)
        self.assertLessEqual(pca["cumulative"][-1], 1.0 + 1e-9)
        self.assertTrue(np.all(np.diff(pca["cumulative"]) >= -1e-9))
        self.assertEqual(set(pca["loadings"]), set(NUMERIC))

    def test_fisher_meta_homogeneous(self):
        rows = [
            {"dataset": "A", "r": 0.2, "n": 1000},
            {"dataset": "B", "r": 0.2, "n": 1000},
            {"dataset": "C", "r": 0.2, "n": 1000},
        ]
        out = fisher_meta(rows)
        self.assertAlmostEqual(out["fixed"]["r"], 0.2, places=3)
        self.assertAlmostEqual(out["random"]["r"], 0.2, places=3)
        self.assertLess(out["i2"], 1.0)
        self.assertEqual(len(out["rows"]), 3)

    def test_clusters_sizes_and_labels(self):
        rng = np.random.default_rng(1)
        df = pd.DataFrame({c: rng.normal(size=300) for c in CLUSTER_FEATURES})
        df["SLQ050"] = rng.integers(0, 2, size=300)
        df["obesity"] = rng.integers(0, 2, size=300)
        df["RIDAGEYR"] = rng.integers(20, 80, size=300)
        out = run_clusters(df, k=3)
        self.assertEqual(sum(out["summary"]["sizes"].values()), 300)
        self.assertEqual(len(out["summary"]["labels"]), 3)
        self.assertEqual(set(out["summary"]["silhouette_by_k"]), {2, 3, 4, 5, 6})
        self.assertEqual(out["coords"].shape[0], 300)
        st = out["summary"]["stability"]
        self.assertIn("ari_seed_mean", st)
        self.assertTrue(0 <= st["ari_seed_min"] <= 1)
        self.assertTrue(0 <= st["ari_subsample_min"] <= 1)

    def test_bh_q_values(self):
        from eda import mann_whitney_table

        rng = np.random.default_rng(3)
        df = pd.DataFrame({c: rng.normal(size=120) for c in NUMERIC})
        df["obesity"] = rng.integers(0, 2, size=120)
        df.loc[df["obesity"] == 1, "log_pota"] -= 0.8
        rows = mann_whitney_table(df)
        self.assertTrue(rows)
        self.assertTrue(all("q" in r for r in rows))
        self.assertTrue(all(r["q"] >= r["p"] - 1e-12 for r in rows))

    def test_weighted_prevalence_design(self):
        y = np.array([0, 1, 0, 1, 1, 1, 0, 1], dtype=float)
        w = np.array([1, 2, 1, 2, 1, 3, 1, 1], dtype=float)
        strata = np.array([1, 1, 1, 1, 2, 2, 2, 2])
        psu = np.array([1, 1, 2, 2, 1, 1, 2, 2])
        out = weighted_prevalence(y, w, strata, psu)
        self.assertAlmostEqual(out["estimate"], np.average(y, weights=w), places=6)
        self.assertLessEqual(out["ci_low"], out["estimate"])
        self.assertGreaterEqual(out["ci_high"], out["estimate"])
        self.assertGreaterEqual(out["df"], 1)

    def test_design_cov_shape(self):
        rng = np.random.default_rng(2)
        X = np.column_stack([np.ones(80), rng.normal(size=80)])
        y = rng.integers(0, 2, size=80).astype(float)
        p = rng.uniform(0.1, 0.9, size=80)
        w = rng.uniform(1, 5, size=80)
        strata = np.repeat([1, 2], 40)
        psu = np.tile(np.repeat([1, 2], 20), 2)
        cov, df = design_cov_logit(X, y, p, w, strata, psu)
        self.assertEqual(cov.shape, (2, 2))
        self.assertGreaterEqual(df, 1)

    def test_cache_freshness(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "source.bin"
            cache = root / "cache.csv"
            meta = root / "cache.meta.json"
            source.write_bytes(b"abc")
            cache.write_text("a,b\n1,2\n", encoding="utf-8")
            meta.write_text(
                json.dumps(
                    {
                        "source_size": source.stat().st_size,
                        "source_mtime": int(source.stat().st_mtime),
                        "cache_size": cache.stat().st_size,
                    }
                ),
                encoding="utf-8",
            )
            self.assertTrue(A.cache_is_fresh(cache, source, meta))
            source.write_bytes(b"abcd")
            self.assertFalse(A.cache_is_fresh(cache, source, meta))

    def test_auc_ci_and_calibration(self):
        y = np.array([0] * 50 + [1] * 50)
        p = np.linspace(0.05, 0.95, 100)
        ci = A.auc_ci(y, p, n_boot=50)
        self.assertEqual(len(ci), 2)
        self.assertLessEqual(ci[0], ci[1])
        cal = A.calibration_stats(y, p)
        self.assertEqual(set(cal), {"slope", "intercept", "ece", "curve"})
        self.assertGreaterEqual(cal["ece"], 0)
        self.assertEqual(len(cal["curve"]["prob_true"]), len(cal["curve"]["prob_pred"]))

    # --- audit regressions -------------------------------------------------

    def test_activity_minutes_special_codes_are_missing(self):
        paq = pd.DataFrame(
            {
                "F": [1, 2, 1, 1, 7, 9],
                "D": [3, np.nan, 99, 2, np.nan, np.nan],
                "M": [30, np.nan, 30, 9999, np.nan, np.nan],
            }
        )
        out = A.activity_minutes(paq, "F", "D", "M")
        self.assertEqual(out.iloc[0], 90.0)  # yes, 3 days x 30 min
        self.assertEqual(out.iloc[1], 0.0)  # "no" -> 0 minutes
        self.assertTrue(out.iloc[2:].isna().all())  # 99 days, 9999 min, 7/9 flag

    def test_weighted_prevalence_domain_keeps_all_psus(self):
        rng = np.random.default_rng(1)
        n = 600
        strata = np.repeat(np.arange(3), n // 3)
        psu = np.tile(np.repeat([1, 2], n // 6), 3)
        y = rng.integers(0, 2, n).astype(float)
        w = rng.uniform(0.5, 2, n)
        domain = rng.random(n) < 0.5
        dom = weighted_prevalence(y, w, strata, psu, domain=domain)
        expected = np.sum(w[domain] * y[domain]) / np.sum(w[domain])
        self.assertAlmostEqual(dom["estimate"], expected)
        self.assertEqual(dom["df"], 3)  # 6 PSU - 3 strata, from the full design
        self.assertEqual(dom["n"], int(domain.sum()))

    def test_meta_random_ci_hksj_not_narrower_than_dl(self):
        rows = [
            {"dataset": "A", "r": -0.13, "n": 50000},
            {"dataset": "B", "r": -0.05, "n": 3900},
            {"dataset": "C", "r": -0.02, "n": 95},
        ]
        out = fisher_meta(rows)
        hk = out["random"]["ci_high"] - out["random"]["ci_low"]
        dl = out["random_dl_z"]["ci_high"] - out["random_dl_z"]["ci_low"]
        self.assertGreaterEqual(hk, dl - 1e-12)
        self.assertTrue(out["descriptive_only"])

    def test_permutation_bootstrap_ci_wider_than_shuffle_only(self):
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from ml_a.pipeline import EncodedPermutation, build_preprocessor

        rng = np.random.default_rng(3)
        X = pd.DataFrame({"a": rng.normal(size=400), "b": rng.normal(size=400)})
        y = (X["a"] + rng.normal(size=400) > 0).astype(int).to_numpy()
        pipe = Pipeline(
            [("pre", build_preprocessor(["a", "b"], [])), ("lr", LogisticRegression(penalty=None))]
        ).fit(X, y)
        perm = EncodedPermutation(pipe, X, y)
        _, lo0, hi0 = perm.drop([0], 200, np.random.default_rng(0))
        _, lo1, hi1 = perm.drop([0], 200, np.random.default_rng(0), bootstrap=True)
        self.assertGreater(hi1 - lo1, hi0 - lo0)


if __name__ == "__main__":
    unittest.main()
