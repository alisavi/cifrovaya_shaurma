---
name: report-parity
description: Checks that canonical numbers from metrics.json, factors.csv and the handover contract appear in every required report, README, notebook and handover file, and that configured stale values are gone. Writes review/parity.json + Markdown and fails on missing or stale numbers.
version: 1
---

# Report parity

## When to use

After rerunning a model, when the same result must stay consistent across a
bright report, an engineering report, a notebook, READMEs and handover files.
It answers: **do all documents show the current numbers, or did some keep the
previous run?**

## Inputs

- `--root` — repository root (paths in the config are relative to it).
- `--config` — JSON with:
  - `facts`: `id`, `source`, `kind`, `decimals`, `required_in`;
  - `stale_values`: `value`, optional `reason`, `files`, `context`;
  - `guarded`: optional regex `pattern`, `allowed` values, `files`.

Example: `examples/hab01_parity.json`.

### Fact sources

```json
{"file": "out/metrics.json", "path": "model.logistic.roc_auc"}
{"file": "out/factors.csv", "where": {"feature": "phq_mean"}, "column": "or_per_sd"}
{"literal": 4.082}
```

Values are derived from the source, not typed into the config. Integer facts
get `4082`, `4,082` and `4 082` variants; float facts get comma and dot forms
at the configured precision and one extra decimal.

## Procedure

1. Resolve every fact from JSON/CSV.
2. Generate its display variants.
3. Search every file in `required_in` for at least one variant.
4. Search for configured `stale_values`, using numeric boundaries so `1.09`
   does not match `1.092`.
5. Optionally enforce `guarded` patterns against an allow-list.
6. Write `parity.json` and `parity.md`; exit `1` on errors.

## Hard errors

- a fact cannot be resolved from its source;
- a required file is missing;
- a fact is absent from a required file;
- a stale value is found;
- a guarded pattern returns a value outside `allowed`.

`--warn-only` makes the run non-blocking.

## Command

```bash
python .opencode/skills/report-parity/scripts/report_parity.py \
  --root . \
  --config .opencode/skills/report-parity/examples/hab01_parity.json \
  --out works/w1-hab/review
```

## Output

`review/parity.json`:

```json
{
  "skill": "report-parity",
  "summary": {"status": "ok", "errors": 0, "facts": 15},
  "facts": [
    {"id": "phq_or", "expected": 1.0922, "status": "ok", "missing_in": []}
  ],
  "stale_hits": [],
  "guarded": []
}
```

## Tests

```bash
python -m unittest discover -s .opencode/skills/report-parity/tests
```

## Anti-patterns

- Copying numbers into the config by hand; resolve them from `metrics.json`.
- Checking only the bright report and ignoring the notebook/handover.
- Using a substring like `1.09` without a numeric boundary.
- Treating a rerun as done before all artifacts are regenerated.
- Ignoring a stale-number hit because “the new number is also present”.

## CHANGELOG

- v1 (2026-11-30): extracted from the HAB-01 post-audit consistency pass.
