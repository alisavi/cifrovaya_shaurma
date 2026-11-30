# CLAUDE.md — handover for HAB-01 / w1-hab

**Read this before changing anything.** It is the current handover for the
“Habits & Health” practicum project.

- Repo root: the directory containing this file.
- Active work directory: `works/w1-hab/`.
- Last verified project-state commit: `0bb8813`.
- This handover file was committed after that; `origin/main` and
  `origin/ml-b/final-integration` are synced to the handover commit.
- Working tree: clean at handover time.

The project is an observational analysis of associations between four habit
blocks and obesity. **Never present results as causal.**

---

## 1. What the project is

**HAB-01 “Привычки и здоровье”.** Four habit blocks:

1. Nutrition
2. Sleep
3. Stress
4. Physical activity

Primary outcome: **obesity = measured BMI ≥ 30 kg/m²**.

Primary cohort: **NHANES 2017–2018 (cycle J)**, complete-case model sample
`n = 3 984`.

External checks:

- **BRFSS 2024** — replication (stress, activity, self-reported BMI).
- **AI4FoodDB** — external secondary check (DASS-21, sleep, IPAQ,
  anthropometry); `n = 100` cleaned, `95` in the model.
- **NHANES 2021–2023 (cycle L)** is documented in the root passport, but the
  actual model uses cycle J. Do not silently mix the cycles.

Dataset details, licences and sha256 are in:

- `works/w1-hab/data/PASSPORT.md` — working model/cycle J passport.
- `PASSPORT.md` — team/AI4FoodDB/NHANES-L passport.
- `works/w1-hab/spec.md` — working contract.
- root `spec.md` — team KT-1 decision (NHANES 2017–2018 primary, AI4 external).

Raw data is **not** committed. `works/w1-hab/out/brfss_subset.csv` is a large
ignored cache. Do not commit raw data or caches.

---

## 2. Current results (verified from `out/metrics.json`)

### Sample and model

| Metric | Value |
|---|---:|
| raw rows | 9 254 |
| after cleaning | 4 120 |
| model complete-case | **3 984** |
| events | **1 726** |
| prevalence | **43.3%** |
| test ROC AUC | **0.6674** |
| AUC 95% CI | **0.6323–0.6991** |
| CV AUC | **0.6610 ± 0.0340** |
| baseline AUC | 0.500 |
| F1 @ 0.5 | **0.518** |
| calibration slope / ECE | **0.927 / 0.0241** |
| duplicates `SEQN` | 0 |

### Block permutation importance (ΔAUC, 95% CI)

| Block | ΔAUC | 95% CI |
|---|---:|---:|
| Nutrition | **0.0413** | 0.0219–0.0603 |
| Sleep | **0.0202** | 0.0066–0.0336 |
| Activity | **0.0162** | 0.0041–0.0270 |
| Stress | **0.0014** | −0.0033–0.0059 |
| Control | 0.0611 | 0.0375–0.0843 |

Nutrition is the point leader, but CIs overlap with sleep/activity. **Do not
declare a stable block ranking.**

### Key factors (canonical `out/factors.csv`; OR per 1 SD / level)

| Factor | OR | 95% CI | Direction |
|---|---:|---:|---|
| Potassium (vegetables/fruit proxy) | **0.663** | 0.568–0.751 | negative |
| Fibre | 0.891 | 0.781–1.004 | unclear |
| Protein | **1.376** | 1.185–1.618 | positive |
| Calories | 0.779 | 0.529–1.140 | unclear |
| Sleep duration | 0.989 | 0.915–1.071 | unclear |
| No sleep-disorder diagnosis vs diagnosis | **0.708** | 0.583–0.849 | negative |
| PHQ-9 stress proxy | 1.090 | 0.998–1.192 | unclear |
| MVPA | 0.964 | 0.890–1.048 | unclear |
| Sedentary time | **1.219** | 1.122–1.330 | positive |

Canonical CI is **train-only** (`n = 2 988`); the full-sample ML-A CI is
sensitivity only. See `handover/MLB_SUMMARY.md`.

### Clusters (k = 4, descriptive)

| Cohort | n | Obesity |
|---|---:|---:|
| Low stress + good sleep | 1 407 | 39% |
| High nutrient intake | 1 057 | 40% |
| Low intake | 763 | 43% |
| High stress + sedentary | 757 | **56%** |

Stability: **ARI 0.982** across 10 seeds (min 0.964), **0.903** across 10 × 80%
subsamples (min 0.771). `silhouette = 0.117`; cohort boundaries are exploratory.
Names are assigned by profile, not by KMeans label index.

### Meta-analysis of activity–BMI

| Model | r | 95% CI |
|---|---:|---:|
| Fixed effects | **−0.120** | −0.129–−0.112 |
| Random effects (DL) | **−0.076** | −0.165–+0.013 |

`Q p < 0.001`, **I² = 94.7%**. Direction is consistent but heterogeneity is
high; pooled estimate is not a single population effect. See `meta.py`.

### Survey-weighted sensitivity

- NHANES: `WTMEC2YR`, strata `SDMVSTRA`, PSU `SDMVPSU`; design-based Taylor
  variance, t-CI with `df = 15`.
- Obesity: **43.3% → 43.7%** (95% CI 39.4–47.9).
- BRFSS: `_LLCPWT`, `_STSTR`, `_PSU`; **34.6% → 34.0%**.
- **Important caveat:** in public BRFSS 2024 `_PSU` is the annual sequence
  number (unique per record), so BRFSS cannot be cluster-robust; the report
  states this explicitly.
- Implementation: `survey.py`; do not replace with model-based SEs.

### Hypotheses / conclusions

- **H1** — nutrition has larger permutation contribution than sleep/stress/
  activity; criterion: non-overlapping 95% CI. **Not confirmed** — CIs overlap.
- **H2** — PHQ-9 positively associated with obesity; criterion OR > 1 and CI
  excludes 1. **Not confirmed** — OR 1.09 (1.00–1.19), CI includes 1.
- **H3** — activity direction replicates in BRFSS/AI4. **Partially confirmed** —
  point OR < 1 in all three, but CI excludes 1 only in BRFSS.

All results are associations/hypotheses, not causal effects. Keep the wording:
“связан”, “ассоциация”, “гипотеза”, never “вызывает/влияет/приводит к”.

---

## 3. Repository map

```
README.md                     current project entry point
PASSPORT.md                   team/data passport (AI4FoodDB + NHANES L)
spec.md                       team KT-1 decision
CLAUDE.md                     this handover

works/w1-hab/
  README.md                   detailed working README
  spec.md                     working contract (NHANES J primary)
  analysis.py                 main pipeline; regenerates reports/artifacts
  eda.py                      descriptives, tests, PCA, BH-FDR
  clusters.py                 KMeans, PCA map, cohort profiles/stability
  meta.py                     Fisher-z fixed/random meta-analysis
  survey.py                   Taylor linearization for strata/PSU
  make_presentation_figures.py defense charts (slide versions)
  notebook.ipynb              45 executed cells; TOC/anchors; “why” comments
  requirements.txt
  data/
    PASSPORT.md               sources, licences, units, sha256
    fetch.py                  NHANES J / BRFSS / AI4 download
    fetch.sh
    processed/nhanes_freeze.json  KT-2 freeze
  ml_a/                       ML-A contract, pipeline, tests, handover
  ml_b/                       ML-B bootstrap, stability, KT-3
  handover/                   model.joblib, test_set.csv, contract, CARD
  out/
    metrics.json              all current numbers
    factors.csv               canonical factor table
    feature_map.json
    harmonisation.csv
    notebook_run.json
    figures/*.png             report and defense figures
    brfss_subset.csv          ignored 18.8 MB cache
  report/
    report.html               bright report
    report_engineer.html      engineering report
  review/
    report.json               checker output
    llm_report_review.md      LLM review + token notes
  tests/test_extras.py        PCA, meta, clusters, survey, cache, AUC CI
```

Skills:

- `.opencode/skills/executor/SKILL.md`
- `.opencode/skills/checker/SKILL.md`
- `bundles/education.bundle.json`
- `shared/rubric/practice-v1.json`
- `shared/checker.py`

The checker output is `works/w1-hab/review/report.json` (the task sometimes
calls it `report.json`).

---

## 4. How to run and verify

From repo root:

```bash
pip install -r requirements.txt
cd works/w1-hab
python data/fetch.py          # NHANES J + BRFSS + AI4; skips existing
python analysis.py            # full pipeline + reports + checker
```

`analysis.py` takes about 1–2 minutes (1 000 bootstrap + 1 000 permutation).
Set `W1_HAB_FAST=1` to reduce the heavy loops for a quick check.

Verification:

```bash
python -m unittest discover -s ml_a/tests
python -m unittest discover -s ml_b/tests
python -m unittest discover -s tests
python handover/verify.py
python ../../shared/checker.py
```

Current expected status:

- checker `weighted_compliance=1.0000`, blockers `0`, status `ok`
- ML-A **8/8**
- ML-B **12/12**
- extras **8/8**
- handover **OK** (`n=996`, events=432, AUC=0.6674)
- notebook **45 cells, 0 errors**

Defense charts:

```bash
python make_presentation_figures.py
```

This writes/refreshes `out/figures/model_auc_slide.png`,
`blocks_importance_slide.png`, `cluster_obesity*.png`,
`meta_summary*.png` from `out/metrics.json`.

---

## 5. Important implementation notes

### `analysis.py`

- Loads NHANES J, BRFSS 2024 and AI4FoodDB.
- Cleans; complete-case for the model. **No mean/median imputation.**
- `fit_primary`: 75/25 stratified split, logistic regression pipeline,
  5-fold CV, bootstrap 1 000, permutation importance 1 000.
- Adds AUC CI, F1, calibration slope/ECE, survey-weighted sensitivity.
- Adds EDA (descriptives, tests, BH-FDR, PCA).
- Adds clusters and meta-analysis.
- Writes `out/metrics.json`, `out/factors.csv`, `out/harmonisation.csv`,
  `out/notebook_run.json`, `out/figures/`, both reports and passport.
- Calls `shared/checker.py` at the end; it rewrites `review/report.json`.

### Data / caching

- `prepare_brfss()` caches to `out/brfss_subset.csv` and checks
  `out/brfss_subset.meta.json` (size/mtime) plus required columns.
- Raw data is gitignored. Do not commit `data/raw`, `brfss_subset.csv`,
  or other large caches.
- `data/fetch_nhanes_l.py` (repo root) downloads/verifies NHANES 2021–2023
  cycle L files; the model does not use them.

### Canonical vs sensitivity

- `out/factors.csv` is the public canonical table: **train-only CI**
  (`n=2988`), `ci_scope`, `n_boot`, `sign_stability`, `conclusion`.
- `handover/factors_mlb.csv` is ML-B’s raw table; the canonical table is
  what reports should use.
- Full-sample ML-A CI must not be presented as the main CI.

### Windows / encoding gotchas

- Console is cp1252: set `$env:PYTHONIOENCODING='utf-8'` before Python that
  prints Cyrillic.
- PowerShell strips quotes/backticks inside `python -c "..."`; for nontrivial
  code, write a temporary `.py` file or use a literal here-string
  `@' ... '@`.
- `git` writes progress to stderr; PowerShell may show it as red “error” even
  when exit code is 0.
- Notebook execution needs `nbclient`/`nbformat` (installed in the current
  environment, not part of the runtime requirements).
- PowerPoint COM can lock the PPTX; kill `POWERPNT` before replacing it.

### Report / notebook consistency

- Reports are generated from `out/metrics.json` and `out/factors.csv`; do not
  hand-edit numbers in HTML.
- Notebook reads `out/metrics.json`; run `analysis.py` before executing it.
- `analysis.py` and the notebook both write `out/notebook_run.json`; the last
  writer wins. If you need notebook provenance, run/execute notebook last.
- `handover/CARD.md`, `handover/contract.json` and `review/report.json` contain
  timestamps/hashes that change on full runs; expected git noise.

---

## 6. Known caveats and current limitations

1. **Observational design.** No causality; confounding and reverse causality
   remain possible.
2. **Self-report / measurement error.** NHANES sleep/diet self-report; one
   24-h recall; PHQ-9 is a distress proxy, not a stress scale.
3. **BRFSS PSU limitation.** Public `_PSU` is the annual sequence number, so
   design-based variance is stratified at record level, not cluster-robust.
   This is explicitly stated in reports/passport; do not overclaim.
4. **AI4FoodDB** is small (`n=100` cleaned / 95 model) and interventional;
   external only, not primary.
5. **No population weighting in the main model.** Survey weights are a
   sensitivity analysis, not the primary estimate.
6. **Block ranking** is not declared: CIs overlap; nutrition is only the
   point leader.
7. **EDA p-values** are exploratory; `q` is BH-FDR within each table. Do not
   turn them into confirmatory claims.
8. **`shared/data/w1-hab/sleep_health.csv` is not used.** This project uses
   NHANES; the substitution is documented in
   `shared/data/w1-hab/README.md` and root `spec.md`.

---

## 7. Presentation status

The presentation is **not in the repository** (removed by request). It lives
outside the repo at:

```
C:\Users\SHAIBAL\Downloads\HAB01_presentation\
  Привычки_и_здоровье_защита.pptx
  Привычки_и_здоровье_защита.pdf
```

It is 9 slides based on the official MIPT / Цифровая кафедра template.
Slides 5, 7, 8 were updated with defense charts:

- slide 5: AUC dot/CI (baseline 0.500 vs logistic 0.667, CI 0.632–0.699)
- slide 7: dot-and-whisker ΔAUC for the four habits; control only in footnote
- slide 8: cohort obesity bars + meta-analysis forest (includes Fixed/Random)

If you need to update the deck:

- The PPTX is the deliverable; charts are embedded.
- Regenerate source figures with `python make_presentation_figures.py`, then
  replace the embedded images in the PPTX using `python-pptx` or PowerPoint.
- Do not re-add `presentation/` to the repo unless the user asks; it was
  deliberately removed (commit `141bcc4`).
- The `.pdf` is exported from PowerPoint; regenerate after PPTX changes.

---

## 8. What is already done / what not to redo

- Passport, source links, licences, sha256; raw data fetch scripts.
- Complete cleaning log with n before/after, duplicates, outliers, no mean
  imputation.
- Baseline → logistic regression → permutation importance; train/test leakage
  checks; bootstrap CIs.
- Canonical train-only factor table; ML-B stability and KT-3.
- EDA, BH-FDR q-values, PCA, clusters + stability, meta-analysis.
- AUC CI, F1, calibration, design-based survey sensitivity.
- Two reports, notebook, checker, skills, bundle.
- Root README and detailed work README.
- All tests and checker currently pass.

Do **not** “simplify” by:

- replacing complete-case with mean imputation;
- using test data for model fitting;
- removing the causality caveats;
- removing survey caveats;
- declaring a block ranking despite overlapping CIs;
- re-adding the presentation to git without explicit request.

---

## 9. Useful exact commands

```bash
# from repo root
git status --short
git log --oneline -5
python shared/checker.py

# from works/w1-hab
$env:PYTHONIOENCODING='utf-8'
python analysis.py
python -m unittest discover -s tests
python handover/verify.py
python make_presentation_figures.py
```

If you need to inspect a number, prefer:

- `out/metrics.json` — all aggregates and model/EDA/cluster/meta/survey results
- `out/factors.csv` — factor-level OR/CI/direction/conclusion
- `out/harmonisation.csv` — cross-dataset comparability
- `handover/MLB_SUMMARY.md` — ML-B stability/KT-3
- `review/report.json` — checker evidence/gaps
- `review/llm_report_review.md` — LLM review and token/cost notes
