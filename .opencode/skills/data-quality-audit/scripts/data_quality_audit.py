#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Deterministic data-quality audit for a modelling table."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

DEFAULT_CODES = [7, 9, 77, 99, 777, 999, 7777, 9999]


def load_rules(path: Path | None) -> dict[str, Any]:
    rules: dict[str, Any] = {
        "id_column": None,
        "target": None,
        "missing_codes": DEFAULT_CODES,
        "code_columns": {},
        "required_columns": [],
        "ranges": {},
        "hard_ranges": {},
        "max_missing_pct": 40.0,
        "outlier_iqr": 3.0,
    }
    if path:
        rules.update(json.loads(path.read_text(encoding="utf-8")))
    return rules


def _check(checks: list[dict], cid: str, status: str, evidence: str, detail: Any = None):
    item = {"id": cid, "status": status, "evidence": evidence}
    if detail is not None:
        item["detail"] = detail
    checks.append(item)


def _code_hits(df: pd.DataFrame, rules: dict) -> dict[str, int]:
    """Find sentinel-like codes without flagging legitimate values.

    Explicit ``code_columns`` wins.  Otherwise use a conservative heuristic:
    a code is suspicious only when it sits far outside the bulk of the column
    (beyond q99 / q01 and 3 IQR).  This keeps age 77 and sleep 7-9 from being
    reported as missing codes while still catching 7777 minutes and 9 on a
    0-4 scale.
    """
    codes = set(rules.get("missing_codes") or [])
    if not codes:
        return {}

    explicit = rules.get("code_columns") or {}
    if isinstance(explicit, list):
        explicit = {c: None for c in explicit}

    hits: dict[str, int] = {}
    numeric = df.select_dtypes(include=[np.number])
    for col in numeric.columns:
        s = numeric[col].dropna()
        if s.empty:
            continue
        allowed = explicit.get(str(col), "auto") if explicit else "auto"
        if allowed is None:
            allowed = list(codes)
        if allowed == "auto":
            allowed = sorted(codes)
        n = int(s.isin(allowed).sum())
        if not n:
            continue
        if str(col) in explicit:
            hits[str(col)] = n
            continue
        q01, q25, q75, q99 = s.quantile([0.01, 0.25, 0.75, 0.99])
        iqr = q75 - q25
        if iqr <= 0:
            continue
        high = max(q99, q75 + 3 * iqr)
        low = min(q01, q25 - 3 * iqr)
        suspicious = int(((s.isin(allowed)) & ((s > high) | (s < low))).sum())
        if suspicious:
            hits[str(col)] = suspicious
    return hits


def audit(df: pd.DataFrame, rules: dict, metrics: dict | None = None) -> dict:
    checks: list[dict] = []
    errors = 0
    warnings = 0

    def add(cid, status, evidence, detail=None):
        nonlocal errors, warnings
        _check(checks, cid, status, evidence, detail)
        if status == "error":
            errors += 1
        elif status == "warning":
            warnings += 1

    rows, cols = df.shape
    add("shape", "ok", f"rows={rows}, columns={cols}")

    required = list(rules.get("required_columns") or [])
    missing_required = [c for c in required if c not in df.columns]
    add(
        "required_columns",
        "error" if missing_required else "ok",
        f"missing={missing_required}" if missing_required else "all present",
    )

    id_col = rules.get("id_column")
    duplicates = None
    if id_col:
        if id_col not in df.columns:
            add("duplicate_id", "error", f"id column {id_col!r} not found")
        else:
            duplicates = int(df[id_col].duplicated().sum())
            add("duplicate_id", "error" if duplicates else "ok", f"{duplicates} duplicates")
    else:
        add("duplicate_id", "warning", "id_column not configured")

    target = rules.get("target")
    target_events = None
    if target and target in df.columns:
        s = df[target]
        missing_target = int(s.isna().sum())
        unique = int(s.nunique(dropna=True))
        add("target_missing", "error" if missing_target == len(s) else "ok", f"{missing_target} missing")
        add("target_constant", "error" if unique < 2 else "ok", f"{unique} unique")
        if unique:
            vc = s.value_counts(dropna=True)
            target_events = int(vc.get(1, 0)) if 1 in vc.index else int(vc.iloc[0])
            add("target_balance", "ok", json.dumps({str(k): int(v) for k, v in vc.items()}))
    elif target:
        add("target_missing", "error", f"target column {target!r} not found")

    missing = df.isna().mean().mul(100).round(1)
    high = {str(k): float(v) for k, v in missing.items() if v > float(rules.get("max_missing_pct", 40))}
    add("missingness", "warning" if high else "ok", f"columns over threshold: {high}" if high else "none over threshold")

    code_hits = _code_hits(df, rules)
    add("missing_codes", "warning" if code_hits else "ok", f"code-like values: {code_hits}" if code_hits else "none")

    range_hits = {}
    for col, bounds in (rules.get("ranges") or {}).items():
        if col not in df.columns:
            range_hits[col] = "column missing"
            continue
        lo, hi = bounds
        bad = int(((df[col] < lo) | (df[col] > hi)).sum())
        if bad:
            range_hits[col] = bad
    add("ranges", "warning" if range_hits else "ok", f"out of configured ranges: {range_hits}" if range_hits else "all inside")

    # Hard (physical) limits: a value outside is impossible, so it is an error,
    # usually a special code that leaked into arithmetic (99 days x 9999 min).
    hard_hits, hard_detail = {}, {}
    for col, bounds in (rules.get("hard_ranges") or {}).items():
        if col not in df.columns:
            hard_hits[col] = "column missing"
            continue
        lo, hi = bounds
        s_ = pd.to_numeric(df[col], errors="coerce")
        mask = (s_ < lo) | (s_ > hi)
        bad = int(mask.sum())
        if bad:
            hard_hits[col] = bad
            hard_detail[col] = {"min": float(s_.min()), "max": float(s_.max()), "bounds": [lo, hi]}
    add("hard_ranges", "error" if hard_hits else "ok",
        f"physically impossible values: {hard_hits}" if hard_hits else
        f"all inside {len(rules.get('hard_ranges') or {})} physical limits",
        hard_detail or None)

    numeric = df.select_dtypes(include=[np.number])
    outliers = {}
    k = float(rules.get("outlier_iqr", 3.0))
    for c in numeric.columns:
        s = numeric[c].dropna()
        if len(s) < 20:
            continue
        q1, q3 = s.quantile([0.25, 0.75])
        iqr = q3 - q1
        if iqr <= 0:
            continue
        n = int(((s < q1 - k * iqr) | (s > q3 + k * iqr)).sum())
        if n:
            outliers[str(c)] = n
    add("iqr_outliers", "warning" if outliers else "ok", f"{sum(outliers.values())} points beyond {k}×IQR" if outliers else "none")

    if metrics:
        sample = metrics.get("sample", {})
        if "n_model" in sample:
            add("metrics_n_model", "ok" if int(sample["n_model"]) == rows else "error",
                f"metrics={sample['n_model']}, table={rows}")
        if "events" in sample and target_events is not None:
            add("metrics_events", "ok" if int(sample["events"]) == target_events else "error",
                f"metrics={sample['events']}, table={target_events}")
        # Compare like with like: the model table vs duplicates counted in the
        # model sample (``duplicates`` in HAB-01 is the raw NHANES file).
        dup_key = "duplicates_model" if "duplicates_model" in sample else "duplicates"
        if duplicates is not None and dup_key in sample:
            add("metrics_duplicates", "ok" if int(sample[dup_key]) == duplicates else "error",
                f"metrics.{dup_key}={sample[dup_key]}, table={duplicates}")

    status = "error" if errors else "warning" if warnings else "ok"
    return {
        "skill": "data-quality-audit",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rows": int(rows),
        "n_columns": int(cols),
        "summary": {"status": status, "errors": errors, "warnings": warnings},
        "checks": checks,
        "missing_pct": {str(k): float(v) for k, v in missing.items() if v},
        "column_stats": {
            str(c): {
                "dtype": str(df[c].dtype),
                "missing": int(df[c].isna().sum()),
                "unique": int(df[c].nunique(dropna=True)),
            }
            for c in df.columns
        },
    }


def write_markdown(result: dict, path: Path) -> None:
    lines = [
        "# Data quality audit",
        "",
        f"- rows: **{result['rows']}**",
        f"- columns: **{result['n_columns']}**",
        f"- status: **{result['summary']['status']}**",
        f"- errors: **{result['summary']['errors']}**, warnings: **{result['summary']['warnings']}**",
        "",
        "| Check | Status | Evidence |",
        "|---|---|---|",
    ]
    for c in result["checks"]:
        lines.append(f"| {c['id']} | {c['status']} | {str(c['evidence']).replace('|', '/')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--rules", type=Path)
    ap.add_argument("--metrics", type=Path)
    ap.add_argument("--out", type=Path, default=Path("review"))
    args = ap.parse_args()

    if not args.input.exists():
        print(f"input not found: {args.input}", file=sys.stderr)
        return 2
    if args.input.suffix.lower() in {".parquet", ".pq"}:
        df = pd.read_parquet(args.input)
    else:
        df = pd.read_csv(args.input, encoding="utf-8-sig")
    rules = load_rules(args.rules)
    metrics = json.loads(args.metrics.read_text(encoding="utf-8")) if args.metrics and args.metrics.exists() else None
    result = audit(df, rules, metrics)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "data_quality.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_markdown(result, args.out / "data_quality.md")
    print(f"data-quality-audit: {result['summary']['status']} "
          f"(errors={result['summary']['errors']}, warnings={result['summary']['warnings']})")
    return 1 if result["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
