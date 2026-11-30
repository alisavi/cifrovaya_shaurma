import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / ".opencode" / "skills" / "data-quality-audit" / "scripts" / "data_quality_audit.py"

spec = importlib.util.spec_from_file_location("data_quality_audit", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def clean_df(n=60):
    rng = np.random.default_rng(7)
    return pd.DataFrame({
        "id": np.arange(1, n + 1),
        "target": np.tile([0, 1], n // 2),
        "x": rng.normal(50, 8, n).round(2),
        "y": rng.normal(10, 2, n).round(2),
    })


def rules(**overrides):
    base = {
        "id_column": "id",
        "target": "target",
        "required_columns": ["id", "target"],
        "missing_codes": [7, 9, 77, 99],
        "code_columns": {},
        "ranges": {"x": [0, 100], "target": [0, 1]},
        "max_missing_pct": 40.0,
        "outlier_iqr": 3.0,
    }
    base.update(overrides)
    return base


def errors(result):
    return [c for c in result["checks"] if c["status"] == "error"]


def warnings(result):
    return [c for c in result["checks"] if c["status"] == "warning"]


class DataQualityAuditTests(unittest.TestCase):
    def test_clean_table_is_ok(self):
        result = mod.audit(clean_df(), rules())
        self.assertEqual(result["summary"]["errors"], 0)
        self.assertEqual(result["rows"], 60)
        self.assertEqual(result["n_columns"], 4)

    def test_duplicate_id_is_error(self):
        df = clean_df()
        df.loc[1, "id"] = df.loc[0, "id"]
        result = mod.audit(df, rules())
        self.assertTrue(any(c["id"] == "duplicate_id" for c in errors(result)))

    def test_missing_target_column_is_error(self):
        result = mod.audit(clean_df().drop(columns=["target"]), rules())
        self.assertTrue(any(c["id"] == "target_missing" for c in errors(result)))

    def test_constant_target_is_error(self):
        df = clean_df()
        df["target"] = 1
        result = mod.audit(df, rules())
        self.assertTrue(any(c["id"] == "target_constant" for c in errors(result)))

    def test_explicit_missing_code_is_warning(self):
        df = clean_df()
        df.loc[0, "x"] = 9
        result = mod.audit(df, rules(code_columns={"x": [7, 9]}))
        self.assertTrue(any(c["id"] == "missing_codes" for c in warnings(result)))
        self.assertEqual(result["summary"]["errors"], 0)

    def test_range_violation_is_warning(self):
        df = clean_df()
        df.loc[0, "x"] = 200
        result = mod.audit(df, rules())
        self.assertTrue(any(c["id"] == "ranges" for c in warnings(result)))

    def test_metrics_mismatch_is_error(self):
        result = mod.audit(clean_df(), rules(), {"sample": {"n_model": 999, "events": 1}})
        ids = {c["id"] for c in errors(result)}
        self.assertIn("metrics_n_model", ids)
        self.assertIn("metrics_events", ids)

    def test_required_column_is_error(self):
        result = mod.audit(clean_df(), rules(required_columns=["id", "missing_col"]))
        self.assertTrue(any(c["id"] == "required_columns" for c in errors(result)))

    def test_cli_writes_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            data = tmp / "data.csv"
            cfg = tmp / "rules.json"
            clean_df().to_csv(data, index=False)
            cfg.write_text(json.dumps(rules()), encoding="utf-8")
            out = tmp / "review"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--input", str(data),
                 "--rules", str(cfg), "--out", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((out / "data_quality.json").exists())
            self.assertTrue((out / "data_quality.md").exists())
            payload = json.loads((out / "data_quality.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["summary"]["status"], "ok")

    def test_hab01_example_passes(self):
        dataset = ROOT / "works" / "w1-hab" / "handover" / "model_dataset.csv"
        if not dataset.exists():
            self.skipTest("HAB-01 dataset not present")
        result = mod.audit(
            pd.read_csv(dataset),
            mod.load_rules(ROOT / ".opencode" / "skills" / "data-quality-audit" / "examples" / "hab01_model_rules.json"),
            json.loads((ROOT / "works" / "w1-hab" / "out" / "metrics.json").read_text(encoding="utf-8")),
        )
        self.assertEqual(result["summary"]["errors"], 0, errors(result))
        self.assertEqual(result["rows"], 4082)

    # --- v2 regressions -----------------------------------------------------

    def test_hard_range_violation_is_error(self):
        df = clean_df()
        df.loc[0, "y"] = 140286.0  # e.g. 99 days x 9999 minutes leaked into a total
        result = mod.audit(df, rules(hard_ranges={"y": [0, 20160]}))
        self.assertEqual(result["summary"]["status"], "error")
        hard = [c for c in result["checks"] if c["id"] == "hard_ranges"][0]
        self.assertEqual(hard["status"], "error")
        self.assertEqual(hard["detail"]["y"]["max"], 140286.0)

    def test_soft_range_stays_warning(self):
        df = clean_df()
        df.loc[0, "x"] = 150.0
        result = mod.audit(df, rules())
        self.assertEqual(result["summary"]["errors"], 0)

    def test_duplicates_compared_with_model_sample(self):
        df = clean_df()
        metrics = {"sample": {"duplicates": 3, "duplicates_model": 0}}
        result = mod.audit(df, rules(), metrics)
        dup = [c for c in result["checks"] if c["id"] == "metrics_duplicates"][0]
        self.assertEqual(dup["status"], "ok")
        self.assertIn("duplicates_model", dup["evidence"])

    def test_pre_audit_activity_bug_fails_hab01_rules(self):
        rules_path = ROOT / ".opencode/skills/data-quality-audit/examples/hab01_model_rules.json"
        hab = json.loads(rules_path.read_text(encoding="utf-8"))
        df = pd.DataFrame({
            "SEQN": [1, 2, 3], "obesity": [0, 1, 0],
            "log_mvpa": [np.log1p(300), np.log1p(140286), np.log1p(0)],
        })
        hab["required_columns"] = ["SEQN", "obesity"]
        hab["hard_ranges"] = {"log_mvpa": hab["hard_ranges"]["log_mvpa"]}
        result = mod.audit(df, hab)
        self.assertEqual(result["summary"]["status"], "error")


if __name__ == "__main__":
    unittest.main()
