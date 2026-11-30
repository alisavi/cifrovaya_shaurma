---
name: leakage-audit
description: Audits a model handover for target/ID leakage, train/test overlap, contract hash/split mismatches and suspiciously strong single features. Writes review/leakage.json + Markdown and fails on hard errors.
version: 1
---

# Leakage audit

## When to use

After a train/test split or when reviewing a handover, before trusting model
metrics. It answers: **is the target or test data accidentally available to the
model?**

## Inputs

- `handover/contract.json` — target, features, split, hashes.
- `handover/model_dataset.csv` — rows with `split` (train/test).
- `handover/test_set.csv` — frozen test set.
- Optional `--id SEQN`, `--target obesity`, `--auc-threshold 0.95`.

## Checks

Hard errors:

- target appears in `features`;
- ID column appears in `features`;
- duplicate IDs;
- test IDs are not a subset of the model dataset;
- train/test ID overlap;
- contract hash for model dataset or test set does not match the file;
- contract `n_train` / `n_test` disagree with the split.

Warnings:

- a numeric feature has univariate AUC ≥ 0.95 or ≤ 0.05 vs target (possible
  proxy/leakage);
- feature names look target-like (`bmi`, `weight`, target name);
- test-set event count differs from contract.

## Command

```bash
python .opencode/skills/leakage-audit/scripts/leakage_audit.py \
  --contract works/w1-hab/handover/contract.json \
  --dataset works/w1-hab/handover/model_dataset.csv \
  --test-set works/w1-hab/handover/test_set.csv \
  --out works/w1-hab/review
```

## Output

`review/leakage.json` + `review/leakage.md`; exit `1` on any hard error.
The JSON records `summary`, `files` and one `checks` entry per rule with
`status`, `evidence` and optional `detail`.

## Tests

```bash
python -m unittest discover -s .opencode/skills/leakage-audit/tests
```

## Anti-patterns

- “The model has high AUC, so the split must be fine.”
- Fitting a scaler/imputer on train+test.
- Using a target-derived column as a predictor.
- Reusing test rows for model selection.

## CHANGELOG

- v1 (2026-11-30): extracted from HAB-01 ML-A/ML-B contract tests.
