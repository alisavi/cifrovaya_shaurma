#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Run the four audit skills for HAB-01 in one go.

    python shared/run_audits.py            # from the repository root
    python shared/run_audits.py --only leakage-audit claims-guard

Writes works/w1-hab/review/{data_quality,leakage,claims,parity}.{json,md}.
shared/checker.py then folds these results into the rubric
(data quality -> cleaning, leakage -> modeling, claims -> causality,
parity -> report). Exit code 1 if any audit reports a hard error.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SK = ROOT / ".opencode" / "skills"
WORK = ROOT / "works" / "w1-hab"
REVIEW = WORK / "review"

AUDITS = {
    "data-quality-audit": [
        SK / "data-quality-audit/scripts/data_quality_audit.py",
        "--input", WORK / "handover/model_dataset.csv",
        "--rules", SK / "data-quality-audit/examples/hab01_model_rules.json",
        "--metrics", WORK / "out/metrics.json",
        "--out", REVIEW,
    ],
    "leakage-audit": [
        SK / "leakage-audit/scripts/leakage_audit.py",
        "--contract", WORK / "handover/contract.json",
        "--dataset", WORK / "handover/model_dataset.csv",
        "--test-set", WORK / "handover/test_set.csv",
        "--model", WORK / "handover/model.joblib",
        "--out", REVIEW,
    ],
    "claims-guard": [
        SK / "claims-guard/scripts/claims_guard.py",
        "--root", WORK,
        "--config", SK / "claims-guard/examples/hab01_claims.json",
        "--out", REVIEW,
    ],
    "report-parity": [
        SK / "report-parity/scripts/report_parity.py",
        "--root", ROOT,
        "--config", SK / "report-parity/examples/hab01_parity.json",
        "--out", REVIEW,
    ],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=sorted(AUDITS), help="run a subset")
    args = ap.parse_args()
    failed = []
    for name in args.only or AUDITS:
        cmd = [sys.executable, *map(str, AUDITS[name])]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        line = (proc.stdout.strip().splitlines() or [proc.stderr.strip()])[-1]
        print(f"{name:20s} exit={proc.returncode}  {line}")
        if proc.returncode != 0:
            failed.append(name)
            if proc.stderr.strip():
                print("   " + proc.stderr.strip().splitlines()[-1])
    print("audits:", "FAILED " + ", ".join(failed) if failed else "all passed (warnings may need a decision)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
