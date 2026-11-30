import hashlib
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
SCRIPT = ROOT / ".opencode" / "skills" / "leakage-audit" / "scripts" / "leakage_audit.py"

spec = importlib.util.spec_from_file_location("leakage_audit", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def make_handover(tmp: Path):
    rng = np.random.default_rng(11)
    n_train, n_test = 60, 20
    n = n_train + n_test
    obesity = np.tile([0, 1], n // 2)
    df = pd.DataFrame({
        "id": np.arange(1, n + 1),
        "x": rng.normal(0, 1, n).round(3),
        "z": rng.normal(5, 2, n).round(3),
        "obesity": obesity,
        "split": ["train"] * n_train + ["test"] * n_test,
    })
    test = df[df["split"] == "test"].drop(columns=["split"]).copy()
    data_path = tmp / "model_dataset.csv"
    test_path = tmp / "test_set.csv"
    df.to_csv(data_path, index=False)
    test.to_csv(test_path, index=False)
    contract = {
        "target": "obesity",
        "id_column": "id",
        "features": ["x", "z"],
        "split": {
            "n_train": n_train,
            "n_test": n_test,
            "test_events": int((test["obesity"] == 1).sum()),
        },
        "data_sha256": {
            "model_dataset": hashlib.sha256(data_path.read_bytes()).hexdigest(),
            "test_set": hashlib.sha256(test_path.read_bytes()).hexdigest(),
        },
    }
    return contract, df, test, data_path, test_path


def errors(result):
    return [c for c in result["checks"] if c["status"] == "error"]


def warnings(result):
    return [c for c in result["checks"] if c["status"] == "warning"]


class LeakageAuditTests(unittest.TestCase):
    def test_clean_handover_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertEqual(result["summary"]["errors"], 0, errors(result))
            self.assertEqual(result["summary"]["rows"], 80)
            self.assertEqual(result["summary"]["test_rows"], 20)

    def test_target_in_features_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract["features"].append("obesity")
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "target_in_features" for c in errors(result)))

    def test_id_in_features_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract["features"].append("id")
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "id_in_features" for c in errors(result)))

    def test_duplicate_ids_are_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            df.loc[1, "id"] = df.loc[0, "id"]
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "duplicate_ids_dataset" for c in errors(result)))

    def test_extra_test_id_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            extra = test.iloc[[0]].copy()
            extra["id"] = 999
            test = pd.concat([test, extra], ignore_index=True)
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "test_subset" for c in errors(result)))

    def test_train_test_overlap_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            duplicate = df.iloc[[0]].copy()
            duplicate["split"] = "test"
            df = pd.concat([df, duplicate], ignore_index=True)
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "train_test_overlap" for c in errors(result)))

    def test_hash_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract["data_sha256"]["model_dataset"] = "deadbeef"
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "hash_model_dataset" for c in errors(result)))

    def test_split_count_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract["split"]["n_train"] = 999
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "contract_n_train" for c in errors(result)))

    def test_test_events_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract["split"]["test_events"] = 999
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "contract_test_events" for c in errors(result)))

    def test_strong_single_feature_is_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            df["leak"] = df["obesity"] * 1.0 + np.linspace(0, 0.001, len(df))
            contract["features"].append("leak")
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "univariate_auc" for c in warnings(result)))
            self.assertEqual(result["summary"]["errors"], 0)

    def test_missing_feature_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract["features"].append("not_there")
            result = mod.audit(contract, df, test, data_path, test_path)
            self.assertTrue(any(c["id"] == "features_present" for c in errors(result)))

    def test_cli_writes_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            contract, df, test, data_path, test_path = make_handover(tmp)
            contract_path = tmp / "contract.json"
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            out = tmp / "review"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--contract", str(contract_path),
                 "--dataset", str(data_path), "--test-set", str(test_path),
                 "--out", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((out / "leakage.json").exists())
            self.assertTrue((out / "leakage.md").exists())

    def test_hab01_example_passes(self):
        contract_path = ROOT / "works" / "w1-hab" / "handover" / "contract.json"
        dataset_path = ROOT / "works" / "w1-hab" / "handover" / "model_dataset.csv"
        test_path = ROOT / "works" / "w1-hab" / "handover" / "test_set.csv"
        if not contract_path.exists() or not dataset_path.exists():
            self.skipTest("HAB-01 handover not present")
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        result = mod.audit(contract, pd.read_csv(dataset_path), pd.read_csv(test_path),
                           dataset_path, test_path)
        self.assertEqual(result["summary"]["errors"], 0, errors(result))

    # --- v2 regressions -----------------------------------------------------

    def test_train_row_inside_test_set_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            contract, df, test, dp, tp = make_handover(Path(d))
            bad = test.copy()
            bad.iloc[0] = df[df["split"] == "train"].drop(columns=["split"]).iloc[0].values
            result = mod.audit(contract, df, bad, dp, tp)
            ids = {c["id"] for c in errors(result)}
            self.assertIn("test_set_is_test_split", ids)

    def test_changed_test_values_are_error(self):
        with tempfile.TemporaryDirectory() as d:
            contract, df, test, dp, tp = make_handover(Path(d))
            bad = test.copy()
            bad.loc[bad.index[0], "x"] = bad.loc[bad.index[0], "x"] + 1.0
            result = mod.audit(contract, df, bad, dp, tp)
            self.assertIn("test_rows_identical", {c["id"] for c in errors(result)})

    def test_crlf_checkout_still_matches_hash(self):
        with tempfile.TemporaryDirectory() as d:
            contract, df, test, dp, tp = make_handover(Path(d))
            CR, LF = bytes([13]), bytes([10])
            raw = dp.read_bytes().replace(CR + LF, LF)
            dp.write_bytes(raw.replace(LF, CR + LF))
            contract["data_sha256"]["model_dataset"] = hashlib.sha256(raw).hexdigest()
            result = mod.audit(contract, df, test, dp, tp)
            hashes = [c for c in result["checks"] if c["id"] == "hash_model_dataset"]
            self.assertEqual(hashes[0]["status"], "ok")
            self.assertIn("CRLF", hashes[0]["evidence"])

    def _model(self, df, fit_rows):
        from sklearn.compose import ColumnTransformer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler

        pipe = Pipeline([
            ("pre", ColumnTransformer([("num", StandardScaler(), ["x", "z"])])),
            ("lr", LogisticRegression()),
        ])
        pipe.named_steps["pre"].fit(df.loc[fit_rows, ["x", "z"]])
        return pipe

    def test_scaler_fitted_on_train_is_ok(self):
        with tempfile.TemporaryDirectory() as d:
            contract, df, test, dp, tp = make_handover(Path(d))
            model = self._model(df, df["split"] == "train")
            result = mod.audit(contract, df, test, dp, tp, model=model)
            checks = [c for c in result["checks"] if c["id"].startswith("scaler_fit")]
            self.assertEqual(checks[0]["status"], "ok")

    def test_scaler_fitted_on_all_rows_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            contract, df, test, dp, tp = make_handover(Path(d))
            model = self._model(df, df.index == df.index)
            result = mod.audit(contract, df, test, dp, tp, model=model)
            self.assertTrue(any(c["id"].startswith("scaler_fit") for c in errors(result)))


if __name__ == "__main__":
    unittest.main()
