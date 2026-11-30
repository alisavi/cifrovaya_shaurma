import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / ".opencode" / "skills" / "report-parity" / "scripts" / "report_parity.py"


def make_project(tmp: Path):
    metrics = {
        "sample": {"n_model": 4082},
        "model": {"logistic": {"roc_auc": 0.654260349}},
    }
    (tmp / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    pd.DataFrame([{
        "feature": "phq_mean",
        "or_per_sd": 1.092198,
        "ci_low": 1.003576,
        "ci_high": 1.198864,
    }]).to_csv(tmp / "factors.csv", index=False)
    (tmp / "report.md").write_text(
        "n = 4 082; test AUC 0.654 (0.620–0.684); "
        "PHQ-9 1.092 (1.004–1.199).",
        encoding="utf-8",
    )
    return metrics


def base_config():
    return {
        "facts": [
            {
                "id": "n_model",
                "source": {"file": "metrics.json", "path": "sample.n_model"},
                "kind": "int",
                "required_in": ["report.md"],
            },
            {
                "id": "test_auc",
                "source": {"file": "metrics.json", "path": "model.logistic.roc_auc"},
                "kind": "float",
                "decimals": 3,
                "required_in": ["report.md"],
            },
            {
                "id": "phq_or",
                "source": {
                    "file": "factors.csv",
                    "where": {"feature": "phq_mean"},
                    "column": "or_per_sd",
                },
                "kind": "float",
                "decimals": 3,
                "required_in": ["report.md"],
            },
        ]
    }


def run_parity(tmp: Path, config: dict):
    cfg = tmp / "config.json"
    cfg.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    out = tmp / "review"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp), "--config", str(cfg), "--out", str(out)],
        capture_output=True, text=True,
    )
    payload = json.loads((out / "parity.json").read_text(encoding="utf-8")) if (out / "parity.json").exists() else None
    return proc, payload


class ReportParityTests(unittest.TestCase):
    def test_all_facts_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            proc, result = run_parity(tmp, base_config())
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(result["summary"]["status"], "ok")
            self.assertEqual(len(result["facts"]), 3)

    def test_missing_fact_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            (tmp / "report.md").write_text("n = 4 082", encoding="utf-8")
            proc, result = run_parity(tmp, base_config())
            self.assertEqual(proc.returncode, 1)
            missing = [f["id"] for f in result["facts"] if f["status"] == "error"]
            self.assertIn("phq_or", missing)

    def test_short_decimal_is_not_matched_by_longer_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            cfg = base_config()
            cfg["stale_values"] = [{"value": "1.09", "reason": "old H2"}]
            proc, result = run_parity(tmp, cfg)
            self.assertEqual(proc.returncode, 0, result["stale_hits"])
            self.assertEqual(result["stale_hits"], [])

    def test_full_stale_phrase_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            (tmp / "report.md").write_text(
                "n = 4 082; test AUC 0.654; PHQ-9 1.09 (1.00–1.20).",
                encoding="utf-8",
            )
            cfg = base_config()
            cfg["stale_values"] = [{"value": "1.09 (1.00–1.20)", "reason": "old H2"}]
            proc, result = run_parity(tmp, cfg)
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(result["stale_hits"])

    def test_base64_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            (tmp / "report.html").write_text(
                '<html><body><p>n = 4 082</p>'
                '<img src="data:image/png;base64,AAA3984BBB"></body></html>',
                encoding="utf-8",
            )
            cfg = {
                "facts": [{
                    "id": "n_model",
                    "source": {"file": "metrics.json", "path": "sample.n_model"},
                    "kind": "int",
                    "required_in": ["report.html"],
                }],
                "stale_values": [{"value": "3984", "reason": "old n"}],
            }
            proc, result = run_parity(tmp, cfg)
            self.assertEqual(proc.returncode, 0, result["stale_hits"])
            self.assertEqual(result["stale_hits"], [])

    def test_guarded_pattern_rejects_unexpected_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            (tmp / "report.md").write_text("n = 4 082; PHQ-9 1.09.", encoding="utf-8")
            cfg = base_config()
            cfg["guarded"] = [{
                "id": "phq_value",
                "pattern": r"PHQ-9\s+([0-9.,]+)",
                "allowed": ["1.092", "1,092"],
                "files": ["report.md"],
            }]
            proc, result = run_parity(tmp, cfg)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(result["guarded"][0]["status"], "error")

    def test_cli_writes_json_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            make_project(tmp)
            proc, result = run_parity(tmp, base_config())
            self.assertTrue((tmp / "review" / "parity.json").exists())
            self.assertTrue((tmp / "review" / "parity.md").exists())
            self.assertEqual(result["skill"], "report-parity")

    def test_hab01_example_passes(self):
        config = ROOT / ".opencode" / "skills" / "report-parity" / "examples" / "hab01_parity.json"
        if not config.exists() or not (ROOT / "works" / "w1-hab").exists():
            self.skipTest("HAB-01 project not present")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(ROOT), "--config", str(config), "--out", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads((out / "parity.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["summary"]["status"], "ok")

    # --- v2 regressions -----------------------------------------------------

    def test_fact_not_found_inside_longer_number(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "doc.md").write_text("Test AUC 0.6541; n = 40820.\n", encoding="utf-8")
            config = {"facts": [
                {"id": "auc", "source": {"literal": 0.654}, "kind": "float", "decimals": 3, "required_in": ["doc.md"]},
                {"id": "n", "source": {"literal": 4082}, "kind": "int", "required_in": ["doc.md"]},
            ]}
            proc, payload = run_parity(tmp, config)
            status = {f["id"]: f["status"] for f in payload["facts"]}
            self.assertEqual(status, {"auc": "error", "n": "error"})
            self.assertEqual(proc.returncode, 1)

    def test_nbsp_thousands_separator_is_found(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "doc.md").write_text("n = 4\u00a0082 участника\n", encoding="utf-8")
            config = {"facts": [{"id": "n", "source": {"literal": 4082}, "kind": "int", "required_in": ["doc.md"]}]}
            proc, payload = run_parity(tmp, config)
            self.assertEqual(payload["facts"][0]["status"], "ok", payload)

    def test_stale_from_git_ref_flags_old_value_next_to_its_label(self):
        import shutil
        if not shutil.which("git"):
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            git = lambda *a: subprocess.run(["git", "-C", str(tmp), *a], check=True, capture_output=True)
            git("init", "-q")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            (tmp / "metrics.json").write_text(json.dumps({"auc": 0.667}), encoding="utf-8")
            git("add", "metrics.json")
            git("commit", "-qm", "old run")
            (tmp / "metrics.json").write_text(json.dumps({"auc": 0.654}), encoding="utf-8")
            (tmp / "doc.md").write_text(
                "Test AUC 0.654 now. Old line: test AUC 0.667. CV 5-fold AUC 0.667 is a different number.",
                encoding="utf-8")
            config = {
                "facts": [{"id": "test_auc", "source": {"file": "metrics.json", "path": "auc"},
                           "kind": "float", "decimals": 3, "required_in": ["doc.md"],
                           "context": "test[^0-9]{0,20}AUC"}],
                "stale_from": {"git_ref": "HEAD", "severity": "error", "context_chars": 40},
            }
            proc, payload = run_parity(tmp, config)
            self.assertEqual(payload["stale_from"][0]["status"], "derived")
            self.assertEqual(len(payload["stale_hits"]), 1, payload["stale_hits"])
            self.assertIn("test AUC 0.667", payload["stale_hits"][0]["context"])
            self.assertEqual(proc.returncode, 1)

    def test_stale_from_skips_facts_without_context(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "doc.md").write_text("AUC 0.654", encoding="utf-8")
            config = {"facts": [{"id": "auc", "source": {"literal": 0.654}, "kind": "float",
                                 "decimals": 3, "required_in": ["doc.md"]}],
                      "stale_from": {"git_ref": "HEAD"}}
            proc, payload = run_parity(tmp, config)
            self.assertEqual(payload["stale_hits"], [])


if __name__ == "__main__":
    unittest.main()
