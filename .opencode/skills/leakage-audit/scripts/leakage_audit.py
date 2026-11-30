#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Deterministic leakage audit for a frozen model handover."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_lf(path: Path) -> str:
    """sha256 with CRLF normalised to LF (git core.autocrlf rewrites CSVs on Windows)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def read_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in {".parquet", ".pq"}:
        return pd.read_parquet(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def normalise_id(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series) and not series.isna().any():
        try:
            return series.astype("int64").astype(str)
        except (ValueError, OverflowError):
            pass
    return series.astype(str)


def add(checks: list[dict], cid: str, status: str, evidence: str, detail: Any = None) -> None:
    item = {"id": cid, "status": status, "evidence": evidence}
    if detail is not None:
        item["detail"] = detail
    checks.append(item)


def _fitted_scalers(obj, columns=None):
    """Yield (scaler, column names) for StandardScaler-like steps in a fitted model."""
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import Pipeline

    if isinstance(obj, Pipeline):
        for _, step in obj.steps:
            yield from _fitted_scalers(step, columns)
    elif isinstance(obj, ColumnTransformer):
        for _, trans, cols in getattr(obj, "transformers_", []):
            if isinstance(cols, (list, tuple)) and all(isinstance(c, str) for c in cols):
                yield from _fitted_scalers(trans, list(cols))
    elif hasattr(obj, "mean_") and columns is not None and len(columns) == len(obj.mean_):
        yield obj, columns


def scaler_checks(model, dataset: pd.DataFrame):
    """Was preprocessing fitted on train rows only?

    Compare each fitted scaler's ``mean_`` with the column means of the train
    rows and of all rows. Matching train -> ok; matching all rows (and not
    train) -> preprocessing saw the test set.
    """
    split = dataset["split"].astype(str).str.lower().str.strip()
    out = []
    for i, (scaler, cols) in enumerate(_fitted_scalers(model)):
        missing = [c for c in cols if c not in dataset.columns]
        if missing:
            out.append((f"scaler_fit_{i}", "warning", f"scaler columns missing from dataset: {missing}", None))
            continue
        num = dataset[cols].apply(pd.to_numeric, errors="coerce")
        m_train = num[split == "train"].mean().to_numpy()
        m_all = num.mean().to_numpy()
        fitted = np.asarray(scaler.mean_, dtype=float)
        d_train = float(np.max(np.abs(fitted - m_train)))
        d_all = float(np.max(np.abs(fitted - m_all)))
        if np.allclose(fitted, m_train, rtol=1e-6, atol=1e-9):
            out.append((f"scaler_fit_{i}", "ok", f"scaler mean_ == train means ({len(cols)} columns)", None))
        elif np.allclose(fitted, m_all, rtol=1e-6, atol=1e-9):
            out.append((f"scaler_fit_{i}", "error",
                        "scaler mean_ == mean of ALL rows: preprocessing was fitted on train+test",
                        {"max_diff_train": d_train, "max_diff_all": d_all}))
        else:
            out.append((f"scaler_fit_{i}", "warning",
                        "scaler mean_ matches neither train nor all rows (different data/filters?)",
                        {"max_diff_train": d_train, "max_diff_all": d_all}))
    if not out:
        out.append(("scaler_fit", "warning", "no fitted scaler with named columns found in model", None))
    return out


def resolve_paths(contract_path: Path, args) -> tuple[Path, Path | None]:
    base = contract_path.parent
    dataset = args.dataset or base / "model_dataset.csv"
    test_set = args.test_set or base / "test_set.csv"
    return dataset, (test_set if test_set.exists() else None)


def audit(contract: dict, dataset: pd.DataFrame, test_set: pd.DataFrame | None,
          dataset_path: Path, test_set_path: Path | None,
          id_col: str | None = None, target: str | None = None,
          auc_threshold: float = 0.95, model: Any = None) -> dict:
    checks: list[dict] = []
    errors = 0
    warnings = 0

    def rec(cid, status, evidence, detail=None):
        nonlocal errors, warnings
        add(checks, cid, status, evidence, detail)
        if status == "error":
            errors += 1
        elif status == "warning":
            warnings += 1

    target = target or contract.get("target")
    features = list(contract.get("features") or [])
    id_col = id_col or contract.get("id_column")
    if not id_col:
        for candidate in ("SEQN", "id", "ID", "subject_id", "patient_id"):
            if candidate in dataset.columns:
                id_col = candidate
                break

    rec("contract_target", "ok" if target else "error", f"target={target!r}")

    if target and target in features:
        rec("target_in_features", "error", f"{target!r} is listed as a feature")
    elif target:
        rec("target_in_features", "ok", f"{target!r} not in features")

    if id_col and id_col in features:
        rec("id_in_features", "error", f"{id_col!r} is listed as a feature")
    elif id_col:
        rec("id_in_features", "ok", f"{id_col!r} not in features")

    missing_features = [f for f in features if f not in dataset.columns]
    rec("features_present", "error" if missing_features else "ok",
        f"missing={missing_features}" if missing_features else f"{len(features)} features present")

    if target and target not in dataset.columns:
        rec("target_present", "error", f"{target!r} missing from dataset")
    elif target:
        s = dataset[target]
        rec("target_present", "ok", f"{target!r} present")
        rec("target_missing", "error" if int(s.isna().sum()) else "ok", f"{int(s.isna().sum())} missing")
        rec("target_constant", "error" if int(s.nunique(dropna=True)) < 2 else "ok",
            f"{int(s.nunique(dropna=True))} unique")

    # Duplicates and train/test separation.
    train_ids = test_ids = None
    split_counts: dict[str, int] = {}
    if id_col and id_col in dataset.columns:
        ids = normalise_id(dataset[id_col])
        dup = int(ids.duplicated().sum())
        rec("duplicate_ids_dataset", "error" if dup else "ok", f"{dup} duplicates on {id_col!r}")
        if "split" in dataset.columns:
            split = dataset["split"].astype(str).str.lower().str.strip()
            unknown = sorted(set(split) - {"train", "test", "validation", "val"})
            rec("split_values", "warning" if unknown else "ok",
                f"unknown split values: {unknown}" if unknown else "train/test only")
            split_counts = split.value_counts().to_dict()
            train_ids = set(ids[split == "train"])
            test_ids = set(ids[split == "test"])
            overlap = train_ids & test_ids
            rec("train_test_overlap", "error" if overlap else "ok",
                f"{len(overlap)} shared ids" if overlap else "no shared ids")
        else:
            rec("split_column", "warning", "dataset has no split column; train/test separation cannot be verified")

    if test_set is not None and id_col and id_col in test_set.columns:
        tids = normalise_id(test_set[id_col])
        dup = int(tids.duplicated().sum())
        rec("duplicate_ids_test", "error" if dup else "ok", f"{dup} duplicates on {id_col!r}")
        if id_col in dataset.columns:
            dids = set(normalise_id(dataset[id_col]))
            extra = set(tids) - dids
            rec("test_subset", "error" if extra else "ok",
                f"{len(extra)} test ids absent from dataset" if extra else "all test ids in dataset")
            if test_ids is not None:
                leaked = set(tids) & (train_ids or set())
                not_frozen = test_ids - set(tids)
                rec("test_set_is_test_split", "error" if leaked or not_frozen else "ok",
                    (f"{len(leaked)} TRAIN ids inside test_set; "
                     f"{len(not_frozen)} split=='test' ids missing from test_set")
                    if leaked or not_frozen else "test_set ids == dataset split=='test' ids",
                    {"train_ids_in_test_set": sorted(leaked)[:20],
                     "missing_test_ids": sorted(not_frozen)[:20]} if leaked or not_frozen else None)
                # identical values for every shared column
                cols = [c for c in test_set.columns if c in dataset.columns and c not in {id_col, "split"}]
                if cols:
                    left = test_set.assign(_id=tids.values).set_index("_id")[cols]
                    right = dataset.assign(_id=normalise_id(dataset[id_col]).values).set_index("_id")[cols]
                    common = left.index.intersection(right.index)
                    a, b = left.loc[common].sort_index(), right.loc[common].sort_index()
                    diff = ~((a == b) | (a.isna() & b.isna()) |
                             np.isclose(a.apply(pd.to_numeric, errors="coerce"),
                                        b.apply(pd.to_numeric, errors="coerce"), equal_nan=False))
                    bad_rows = int(diff.any(axis=1).sum())
                    rec("test_rows_identical", "error" if bad_rows else "ok",
                        f"{bad_rows} test rows differ from the dataset" if bad_rows
                        else f"{len(common)} rows identical on {len(cols)} columns")
        if "split" in test_set.columns:
            bad = sorted(set(test_set["split"].astype(str).str.lower()) - {"test"})
            rec("test_split_label", "warning" if bad else "ok",
                f"unexpected split labels in test set: {bad}" if bad else "test label only")

    # Contract split counts and events.
    split = contract.get("split") or {}
    if split.get("n_train") is not None and split_counts:
        rec("contract_n_train", "ok" if int(split["n_train"]) == int(split_counts.get("train", -1)) else "error",
            f"contract={split['n_train']}, dataset={split_counts.get('train')}")
    if split.get("n_test") is not None and split_counts:
        rec("contract_n_test", "ok" if int(split["n_test"]) == int(split_counts.get("test", -1)) else "error",
            f"contract={split['n_test']}, dataset={split_counts.get('test')}")
    if split.get("n_test") is not None and test_set is not None:
        rec("test_rows", "ok" if int(split["n_test"]) == len(test_set) else "error",
            f"contract={split['n_test']}, test_set={len(test_set)}")
    if split.get("n_train") is not None and split.get("n_test") is not None and split_counts:
        total = int(split["n_train"]) + int(split["n_test"])
        rec("split_total", "ok" if total == len(dataset) else "error",
            f"contract={total}, dataset={len(dataset)}")
    if split.get("test_events") is not None and test_set is not None and target in test_set.columns:
        events = int((test_set[target] == 1).sum())
        rec("contract_test_events", "ok" if int(split["test_events"]) == events else "error",
            f"contract={split['test_events']}, test_set={events}")

    # Hashes declared by the contract.
    hashes = contract.get("data_sha256") or {}
    hash_targets = {
        "model_dataset": dataset_path,
        "dataset": dataset_path,
        "data": dataset_path,
        "test_set": test_set_path,
        "test": test_set_path,
    }
    for key, expected in hashes.items():
        path = hash_targets.get(str(key))
        if path is None:
            candidate = dataset_path.parent / str(key)
            path = candidate if candidate.exists() else None
        if path is None or not path.exists():
            rec(f"hash_{key}", "warning", "file for declared hash not found")
            continue
        actual = sha256_file(path)
        actual_lf = sha256_lf(path)
        if actual == expected:
            verdict, note = "ok", "match"
        elif actual_lf == expected:
            verdict, note = "ok", "match after CRLF->LF normalisation (git autocrlf checkout)"
        else:
            verdict, note = "error", "MISMATCH"
        rec(f"hash_{key}", verdict, f"{path.name}: {note}",
            {"expected": expected, "actual": actual, "actual_lf": actual_lf})

    # Weak-feature scan on train rows only.
    if target in dataset.columns:
        train = dataset
        if "split" in dataset.columns:
            train = dataset[dataset["split"].astype(str).str.lower().str.strip() == "train"]
        y = train[target]
        if y.nunique(dropna=True) == 2:
            strong = []
            for feature in features:
                if feature not in train.columns or feature == target:
                    continue
                if not pd.api.types.is_numeric_dtype(train[feature]):
                    continue
                sub = train[[feature, target]].dropna()
                if sub[feature].nunique() < 2 or len(sub) < 30:
                    continue
                auc = float(roc_auc_score(sub[target], sub[feature]))
                strength = max(auc, 1.0 - auc)
                if strength >= auc_threshold:
                    strong.append({"feature": feature, "auc": round(auc, 4), "strength": round(strength, 4)})
            rec("univariate_auc", "warning" if strong else "ok",
                f"suspicious single features: {strong}" if strong else f"none >= {auc_threshold}",
                strong or None)

    suspicious_names = [
        f for f in features
        if target and target.lower() in str(f).lower()
        or str(f).lower() in {"bmi", "weight", "height", "waist", "obesity"}
    ]
    rec("suspicious_feature_names", "warning" if suspicious_names else "ok",
        f"target-like names: {suspicious_names}" if suspicious_names else "none")

    # Exact duplicate feature rows across train/test can indicate a broken split.
    if "split" in dataset.columns and features:
        cols = [f for f in features if f in dataset.columns]
        if cols:
            tr = dataset[dataset["split"].astype(str).str.lower().str.strip() == "train"][cols]
            te = dataset[dataset["split"].astype(str).str.lower().str.strip() == "test"][cols]
            overlap_rows = int(pd.merge(tr.drop_duplicates(), te.drop_duplicates(), how="inner").shape[0])
            rec("duplicate_feature_rows", "warning" if overlap_rows else "ok",
                f"{overlap_rows} identical feature rows in train and test" if overlap_rows else "none")

    if model is not None and "split" in dataset.columns:
        for cid, status_, evidence, detail in scaler_checks(model, dataset):
            rec(cid, status_, evidence, detail)

    status = "error" if errors else "warning" if warnings else "ok"
    return {
        "skill": "leakage-audit",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": {
            "dataset": str(dataset_path),
            "test_set": str(test_set_path) if test_set_path else None,
        },
        "summary": {
            "status": status,
            "errors": errors,
            "warnings": warnings,
            "rows": int(len(dataset)),
            "test_rows": int(len(test_set)) if test_set is not None else None,
            "features": len(features),
            "target": target,
            "id_column": id_col,
        },
        "checks": checks,
    }


def write_markdown(result: dict, path: Path) -> None:
    s = result["summary"]
    lines = [
        "# Leakage audit",
        "",
        f"- status: **{s['status']}**",
        f"- errors: **{s['errors']}**, warnings: **{s['warnings']}**",
        f"- rows: **{s['rows']}**, test rows: **{s['test_rows']}**, features: **{s['features']}**",
        "",
        "| Check | Status | Evidence |",
        "|---|---|---|",
    ]
    for c in result["checks"]:
        lines.append(f"| {c['id']} | {c['status']} | {str(c['evidence']).replace('|', '/')} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract", required=True, type=Path)
    ap.add_argument("--dataset", type=Path)
    ap.add_argument("--test-set", type=Path, dest="test_set")
    ap.add_argument("--id", dest="id_col")
    ap.add_argument("--target")
    ap.add_argument("--auc-threshold", type=float, default=0.95)
    ap.add_argument("--model", type=Path, help="fitted model (joblib); default: <contract dir>/model.joblib if present")
    ap.add_argument("--out", type=Path, default=Path("review"))
    args = ap.parse_args()

    if not args.contract.exists():
        print(f"contract not found: {args.contract}", file=sys.stderr)
        return 2
    contract = json.loads(args.contract.read_text(encoding="utf-8"))
    dataset_path, test_set_path = resolve_paths(args.contract, args)
    if not dataset_path.exists():
        print(f"dataset not found: {dataset_path}", file=sys.stderr)
        return 2
    dataset = read_table(dataset_path)
    test_set = read_table(test_set_path) if test_set_path else None
    model_path = args.model or args.contract.parent / "model.joblib"
    model = None
    if model_path.exists():
        import joblib

        model = joblib.load(model_path)
    result = audit(contract, dataset, test_set, dataset_path, test_set_path,
                   id_col=args.id_col, target=args.target, auc_threshold=args.auc_threshold,
                   model=model)
    result["files"]["model"] = str(model_path) if model is not None else None
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "leakage.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(result, args.out / "leakage.md")
    print(f"leakage-audit: {result['summary']['status']} "
          f"(errors={result['summary']['errors']}, warnings={result['summary']['warnings']})")
    return 1 if result["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
