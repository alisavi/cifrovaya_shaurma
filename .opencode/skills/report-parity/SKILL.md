---
name: report-parity
description: Use after every rerun to prove all documents show the current numbers: canonical facts from metrics.json/factors.csv must appear (numeric boundaries) in reports, READMEs, notebook; old values from a git ref (stale_from) or a stale list must be gone. Writes review/parity.{json,md}; exit 1 on missing or stale numbers.
version: 2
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
  - `stale_from` (optional): `{"git_ref": "0bb8813", "severity": "error",
    "context_chars": 60}` — resolve every fact **at that git ref** and flag its
    old value wherever it still appears **right after the fact's own label**
    (`context` regex on the fact, e.g. `"PHQ"`, `"test[^0-9]{0,20}AUC"`).
    Facts without `context` are skipped: a bare old number (0.667, 1.090)
    recurs by coincidence. This replaces most of the hand-written
    `stale_values` list after a rerun.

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
3. Search every file in `required_in` for at least one variant **with numeric
   boundaries** (0.654 is not found inside 0.6541; 4082 not inside 40820).
   Non-breaking and thin spaces count as spaces.
4. Search for configured `stale_values`, using numeric boundaries so `1.09`
   does not match `1.092`.
5. If `stale_from` is set, derive stale values from the git ref (step 4 applies).
6. Optionally enforce `guarded` patterns against an allow-list.
7. Write `parity.json` and `parity.md`; exit `1` on errors.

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

- v2.1 (2026-11-30): `stale_from` — stale values derived from a git ref and
  bound to each fact's label; first trial without labels gave 7/7 coincidental
  hits, with labels 0 false hits and the old line in the test is caught.

- v2 (2026-11-30): numeric boundaries for facts, not only stale values. Found by
  probe; on HAB-01 it showed the notebook never displayed the block ΔAUC
  (0.038 / 0.061 were matching unrelated numbers) — the notebook now shows it.

- v1 (2026-11-30): extracted from the HAB-01 post-audit consistency pass.
