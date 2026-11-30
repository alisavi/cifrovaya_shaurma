import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / ".opencode" / "skills" / "claims-guard" / "scripts" / "claims_guard.py"

spec = importlib.util.spec_from_file_location("claims_guard", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def hyp(hid="H1", expected="not_confirmed", required=("report.md",), **extra):
    config = {
        "id": hid,
        "expected": expected,
        "required_in": list(required),
        "priority": ["not_confirmed", "fragile", "confirmed"],
        "patterns": {
            "not_confirmed": rf"{hid}[^.!?]{{0,160}}не\s+подтвержд",
            "fragile": rf"{hid}[^.!?]{{0,160}}хрупк",
            "confirmed": rf"{hid}[^.!?]{{0,160}}подтвержд",
        },
    }
    config.update(extra)
    return config


class ClaimsGuardTests(unittest.TestCase):
    def test_clean_text_has_no_claims(self):
        claims, negated = mod.scan_causal(
            {"report.md": "Питание связано с ожирением; это ассоциация."},
            mod.DEFAULT_CAUSAL, mod.DEFAULT_NEGATIONS,
        )
        self.assertEqual(claims, [])
        self.assertEqual(negated, [])

    def test_causal_verb_is_flagged(self):
        claims, _ = mod.scan_causal(
            {"report.md": "Диета вызывает ожирение."},
            mod.DEFAULT_CAUSAL, mod.DEFAULT_NEGATIONS,
        )
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["match"], "вызывает")

    def test_russian_negation_is_respected(self):
        claims, negated = mod.scan_causal(
            {"report.md": "Диета не вызывает ожирение."},
            mod.DEFAULT_CAUSAL, mod.DEFAULT_NEGATIONS,
        )
        self.assertEqual(claims, [])
        self.assertEqual(len(negated), 1)

    def test_english_negation_is_respected(self):
        claims, negated = mod.scan_causal(
            {"report.md": "We do not claim that diet causes obesity."},
            mod.DEFAULT_CAUSAL, mod.DEFAULT_NEGATIONS,
        )
        self.assertEqual(claims, [])
        self.assertEqual(len(negated), 1)

    def test_english_causal_verb_is_flagged(self):
        claims, _ = mod.scan_causal(
            {"report.md": "Diet leads to obesity."},
            mod.DEFAULT_CAUSAL, mod.DEFAULT_NEGATIONS,
        )
        self.assertEqual(len(claims), 1)

    def test_quoted_counterexample_is_negated(self):
        claims, negated = mod.scan_causal(
            {"report.md": "Кластеры отвечают на вопрос, а не «что вызывает ожирение»."},
            mod.DEFAULT_CAUSAL, mod.DEFAULT_NEGATIONS,
        )
        self.assertEqual(claims, [])
        self.assertEqual(len(negated), 1)

    def test_hypothesis_verdict_is_parsed(self):
        result = mod.scan_hypotheses(
            {"report.md": "H2 формально подтверждена, но хрупко."},
            [hyp("H2", "fragile")],
        )[0]
        self.assertEqual(result["found"], "fragile")
        self.assertEqual(result["status"], "ok")

    def test_expected_verdict_mismatch_is_error(self):
        result = mod.scan_hypotheses(
            {"report.md": "H1 не подтверждена."},
            [hyp("H1", "confirmed")],
        )[0]
        self.assertEqual(result["status"], "error")

    def test_missing_verdict_is_warning(self):
        result = mod.scan_hypotheses(
            {"report.md": "Ничего не сказано."},
            [hyp("H1", "not_confirmed", required=())],
        )[0]
        self.assertEqual(result["status"], "warning")
        self.assertIn("verdict not found", result["gap"])

    def test_missing_required_file_is_error(self):
        result = mod.scan_hypotheses(
            {"other.md": "H1 не подтверждена."},
            [hyp("H1", "not_confirmed", required=("report.md",))],
        )[0]
        self.assertEqual(result["status"], "error")
        self.assertTrue(any("required files" in g for g in result["gap"]))

    def test_conflicting_verdicts_are_error(self):
        result = mod.scan_hypotheses(
            {
                "a.md": "H2 подтверждена.",
                "b.md": "H2 не подтверждена.",
            },
            [hyp("H2", "confirmed", required=())],
        )[0]
        self.assertEqual(result["status"], "error")
        self.assertTrue(any("conflicting verdicts" in g for g in result["gap"]))

    def test_html_is_stripped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.html"
            path.write_text("<html><body><p>Диета вызывает ожирение.</p></body></html>", encoding="utf-8")
            extracted = mod.extract_text(path)
        self.assertIn("Диета вызывает ожирение", extracted)
        self.assertNotIn("<p>", extracted)

    def test_cli_writes_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "report.md").write_text("H1 не подтверждена. Это ассоциация.", encoding="utf-8")
            cfg = tmp / "config.json"
            cfg.write_text(json.dumps({
                "text_globs": ["*.md"],
                "hypotheses": [hyp("H1", "not_confirmed")],
            }, ensure_ascii=False), encoding="utf-8")
            out = tmp / "review"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--root", str(tmp), "--config", str(cfg), "--out", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((out / "claims.json").exists())
            self.assertTrue((out / "claims.md").exists())

    def test_hab01_example_passes(self):
        root = ROOT / "works" / "w1-hab"
        cfg = ROOT / ".opencode" / "skills" / "claims-guard" / "examples" / "hab01_claims.json"
        if not root.exists() or not cfg.exists():
            self.skipTest("HAB-01 project not present")
        config = json.loads(cfg.read_text(encoding="utf-8"))
        files = mod.collect_files(root, config["text_globs"], config.get("ignore_files", []))
        texts = {p.relative_to(root).as_posix(): mod.extract_text(p) for p in files}
        claims, _ = mod.scan_causal(texts, config["causal_patterns"], config["negation_cues"])
        hypotheses = mod.scan_hypotheses(texts, config["hypotheses"])
        self.assertEqual(claims, [])
        self.assertTrue(all(h["status"] == "ok" for h in hypotheses), hypotheses)


if __name__ == "__main__":
    unittest.main()
