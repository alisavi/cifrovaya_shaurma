---
name: claims-guard
description: Scans reports, notebooks and handovers for non-negated causal wording and checks a hypothesis ledger (H1/H2/H3) against configured verdicts. Writes review/claims.json + Markdown and fails on causal claims or verdict mismatches.
version: 1
---

# Claims guard

## When to use

Before submitting an observational study, or after changing conclusions.
It answers two questions:

1. Does any text claim **causation** instead of association?
2. Does every stated hypothesis have **one explicit verdict** in the places
   where it matters?

## Inputs

- `--root` — project directory to scan.
- `--config` — optional JSON with `text_globs`, `causal_patterns`,
  `negation_cues` and `hypotheses`.
- Defaults cover English and Russian causal verbs.

Example: `examples/hab01_claims.json`.

## Procedure

1. Collect Markdown, HTML, notebook and text files matching `text_globs`.
2. Strip HTML tags and notebook JSON; ignore base64 outputs.
3. Split text into sentences and search causal patterns.
4. Treat a match as **negated** when a negation cue sits immediately before
   it (`не`, `no`, `not`, `а не`, `rather than`, `instead of`, …).
5. For each hypothesis, find sentences containing its ID and classify the
   verdict by the first matching pattern in `priority`.
6. Compare with `expected` and `required_in`.
7. Write `claims.json` and `claims.md`; exit `1` on errors.

## Hard errors

- non-negated causal wording (`вызывает`, `влияет`, `приводит к`,
  `causes`, `leads to`, `results in`, `increases risk`, `effect of`);
- hypothesis verdict differs from `expected`;
- verdict absent from a file listed in `required_in`;
- conflicting verdicts for the same hypothesis (unless `allow_multiple`).

Missing verdicts without `expected` are warnings. `--warn-only` makes the
run non-blocking.

## Command

```bash
python .opencode/skills/claims-guard/scripts/claims_guard.py \
  --root works/w1-hab \
  --config .opencode/skills/claims-guard/examples/hab01_claims.json \
  --out works/w1-hab/review
```

## Output

`review/claims.json`:

```json
{
  "skill": "claims-guard",
  "summary": {"status": "ok", "causal_claims": 0, "hypotheses_checked": 3},
  "causal_claims": [],
  "negated_mentions": [{"sentence": "…не вызывает…"}],
  "hypotheses": [
    {"id": "H2", "expected": "fragile", "found": "fragile", "status": "ok"}
  ]
}
```

## Tests

```bash
python -m unittest discover -s .opencode/skills/claims-guard/tests
```

## Anti-patterns

- Whitelisting a file instead of fixing the sentence.
- Treating “OR > 1” as proof of a causal effect.
- Keeping two verdicts (“confirmed” and “not confirmed”) in different files.
- Allowing a hypothesis to disappear from the report after a model rerun.

## CHANGELOG

- v1 (2026-11-30): extracted from HAB-01 hypothesis wording and audit.
