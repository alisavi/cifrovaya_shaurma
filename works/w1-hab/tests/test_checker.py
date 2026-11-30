# -*- coding: utf-8 -*-
"""Tests for shared/checker.py v4: correctness checks, not only presence."""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("checker", ROOT / "shared" / "checker.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class CheckerTest(unittest.TestCase):
    def test_causal_stems_found_and_negations_allowed(self):
        self.assertTrue(checker.causal_hits("Сон влияет на ожирение."))
        self.assertTrue(checker.causal_hits("Влияние стресса велико."))
        self.assertTrue(checker.causal_hits("Diet causes obesity."))
        self.assertFalse(checker.causal_hits("Это не влияет на вывод."))
        self.assertFalse(checker.causal_hits("Связь ≠ причина; нельзя сказать, что вызывает."))
        self.assertFalse(checker.causal_hits("Сон связан с ожирением."))

    def test_number_forms(self):
        self.assertIn("4 082", checker.int_forms(4082))
        self.assertIn("4082", checker.int_forms(4082))
        self.assertIn("0,654", checker.num_forms(0.6543, 3))

    def test_repository_passes_and_reports_evidence(self):
        self.assertEqual(checker.main.__name__, "main")
        import subprocess, sys

        res = subprocess.run(
            [sys.executable, str(ROOT / "shared" / "checker.py"), "--root", str(ROOT)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((ROOT / "works" / "w1-hab" / "review" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["checker_version"], 4)
        checks = {c["check"] for crit in report["criteria"] for c in crit["checks"]}
        for name in [
            "коды отказа не попали в минуты активности",
            "пропуски не считаются выбросами",
            "ИМТ/цель не входит в признаки",
            "train/test не пересекаются и совпадают с split",
            "direction согласован с CI (неинформативные не выданы за значимые)",
            "канонический CI — train-only",
            "явные вердикты H1–H3",
        ]:
            self.assertIn(name, checks)


if __name__ == "__main__":
    unittest.main()
