---
name: leakage-audit
description: Use before trusting any test metric or when receiving a model handover: target/ID in features, train/test overlap, frozen test set == test split row for row, contract hashes and split sizes (CRLF-tolerant), scaler fitted on train only, suspiciously strong single features. Writes review/leakage.{json,md}; exit 1 on hard errors.
version: 2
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
- Optional `--model handover/model.joblib` (default: `model.joblib` next to
  the contract) for the scaler-fit check.

## Checks

Hard errors:

- target appears in `features`;
- ID column appears in `features`;
- duplicate IDs;
- test IDs are not a subset of the model dataset;
- `test_set` IDs differ from the dataset's `split == "test"` IDs (a train
  row inside the frozen test set, or a test row missing from it);
- a frozen test row differs from the same row in the dataset;
- the fitted scaler's `mean_` equals the mean of **all** rows instead of the
  train rows (preprocessing fitted on train+test; needs `--model`);
- train/test ID overlap;
- contract hash for model dataset or test set does not match the file
  (a match after CRLF→LF normalisation is accepted and labelled, because
  `git core.autocrlf` rewrites CSVs on Windows checkouts);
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

- v2 (2026-11-30): test set must equal the dataset's test split row for row;
  CRLF-tolerant hashes; scaler fitted on train vs all rows. Found by probe:
  a train row swapped into `test_set.csv` passed v1.

- v1 (2026-11-30): extracted from HAB-01 ML-A/ML-B contract tests.
