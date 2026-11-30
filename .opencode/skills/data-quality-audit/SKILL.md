---
name: data-quality-audit
description: Use before modelling or after any cleaning change to gate a modelling table: schema, duplicate IDs, target, special codes, plausibility ranges (warnings) and physical hard ranges (errors), n/events vs metrics.json. Deterministic CLI; writes review/data_quality.{json,md}; exit 1 on hard errors. Reports only — never imputes or deletes.
version: 2
---

# Data quality audit

## When to use

Before modelling, or after a cleaning change, when you need a **repeatable
quality gate** rather than a visual inspection. Works on any tabular dataset
with an optional ID and binary/numeric target.

## Inputs

- CSV/TSV/Parquet table.
- Optional JSON rules: `id_column`, `target`, `missing_codes`,
  `code_columns`, `required_columns`, `ranges` (plausibility → warning),
  `hard_ranges` (physically impossible → **error**), `max_missing_pct`,
  `outlier_iqr`.
- Optional `out/metrics.json` for cross-checking `n_model`, `events`,
  `duplicates`.

Example rules: `examples/hab01_model_rules.json`.

## Procedure

1. Load the table and rules.
2. Check shape, required columns, ID duplicates.
3. Check target presence, missingness, balance and valid values.
4. Count missing values and suspicious missing codes.
5. Check configured physical/plausibility ranges.
6. Flag IQR outliers (warning, not automatic deletion).
7. Cross-check `metrics.json` if supplied.
8. Write `data_quality.json` and `data_quality.md`.
9. Exit `1` if any hard error; `0` otherwise.

## Hard errors

- input unreadable / required column missing;
- duplicate ID values;
- target missing entirely or constant;
- a value outside `hard_ranges` (e.g. activity > 20 160 min/week = a special
  code that leaked into arithmetic);
- `n_model` / `events` / duplicates disagree with `metrics.json`
  (`duplicates_model` is preferred: compare the model table with the model
  sample, not with the raw file).

`ranges`, missing codes and outliers are **warnings**: they need a
human decision, not silent deletion. `code_columns` makes sentinel detection
explicit; without it the script uses a conservative q01/q99 + 3 IQR heuristic
so that age 77 and sleep 7–9 are not misreported as codes.

## Command

```bash
python .opencode/skills/data-quality-audit/scripts/data_quality_audit.py \
  --input works/w1-hab/handover/model_dataset.csv \
  --rules .opencode/skills/data-quality-audit/examples/hab01_model_rules.json \
  --metrics works/w1-hab/out/metrics.json \
  --out works/w1-hab/review
```

## Output

`review/data_quality.json`:

```json
{
  "skill": "data-quality-audit",
  "rows": 4082,
  "n_columns": 21,
  "summary": {"status": "ok", "errors": 0, "warnings": 0},
  "checks": [{"id": "duplicate_id", "status": "ok", "evidence": "0"}],
  "column_stats": {"obesity": {"dtype": "float64", "missing": 0, "unique": 2}}
}
```

`review/data_quality.md` — human-readable table.

## Tests

```bash
python -m unittest discover -s .opencode/skills/data-quality-audit/tests
```

## Anti-patterns

- Do not treat this as permission to impute; it only reports.
- Do not delete outliers automatically.
- Do not use a non-unique column as `id_column`.
- Do not ignore a warning without recording the decision.

## CHANGELOG

- v2 (2026-11-30): `hard_ranges` as errors (HAB-01: log_mvpa ≤ log1p(20 160));
  duplicates compared with `duplicates_model`. Found by probe: the pre-audit
  table with MVPA = 140 286 min/week passed v1 with one IQR warning.
  Note: sentinel detection cannot see codes inside log-transformed columns —
  use `hard_ranges` on the transformed scale.

- v1 (2026-11-30): first version, extracted from HAB-01 cleaning audit.
