# Выходные артефакты и их схемы

## Файлы

| Файл | Что внутри | Кто пишет |
|---|---|---|
| `out/metrics.json` | sample, cleaning (steps, dtypes, missing_pct, outlier_rules с `missing_kept`), model, split, blocks (+ CI, парные разности, VIF), EDA, clusters, meta, survey, external checks, ML-B, freeze, versions | `analysis.py` |
| `out/factors.csv` | каноническая train-only таблица факторов (схема ниже) | `analysis.py` ← ML-B |
| `out/feature_map.json` | target + колонки → блоки | `analysis.py` |
| `out/harmonisation.csv` | сопоставимость NHANES / BRFSS / AI4 | `analysis.py` |
| `out/notebook_run.json` | версии, seed, n, метрики, рисунки | последний из `analysis.py` / notebook |
| `out/figures/*.png` | все рисунки отчёта и защиты | `analysis.py`, `make_presentation_figures.py` |
| `data/processed/nhanes_freeze.json` | KT-2: sha256 `handover/model_dataset.csv`, `test_set.csv` | `analysis.py` |
| `handover/` | model.joblib, model_dataset.csv, test_set.csv, contract.json, CARD.md, factors_mla_full.csv, KT-3 | `analysis.py`, `ml_b/run.py` |
| `report/report.html`, `report/report_engineer.html` | два отчёта | `analysis.py` |
| `notebook.ipynb` | 45 ячеек, TOC/anchors, «зачем» | выполнить после `analysis.py` |
| `review/report.json` | статусы рубрики | `shared/checker.py` |

## Схема `out/factors.csv`

| Колонка | Смысл |
|---|---|
| `factor` | человекочитаемое имя |
| `block` | питание / сон / стресс / активность / контроль |
| `feature`, `level` | исходная колонка; уровень для категорий |
| `n` | наблюдений, на которых посчитан CI (= train) |
| `coef_std` | стандартизованный коэффициент |
| `or_per_sd` | OR на 1 SD / уровень против референса |
| `ci_low`, `ci_high` | 95% bootstrap CI |
| `direction` | `positive` ⇔ ci_low > 1; `negative` ⇔ ci_high < 1; иначе `unclear` |
| `strength` | weak (<0.2) / moderate (≤0.5) / strong по \|coef\| |
| `perm_importance`, `perm_ci_low`, `perm_ci_high` | ΔAUC и CI (bootstrap test + перестановка) |
| `p_value` | по bootstrap SE |
| `ci_scope` | `train (n=…; test excluded)` |
| `n_boot` | число bootstrap |
| `sign_stability` | доля bootstrap с тем же знаком |
| `conclusion` | «CI > 1», «CI < 1» или «CI включает 1» |

## Обязательные секции обоих отчётов

1. обзор данных и визуализация;
2. проблема и цель;
3. гипотезы H1–H3 и критерии (с пометкой, если критерий менялся);
4. паспорт и очистка (n до/после по шагам, правила выбросов, пропуски);
5. блоки и методы;
6. baseline и модель (AUC с CI, калибровка);
7. факторы (OR, CI, direction, strength, conclusion) + оговорка о взаимной
   коррекции нутриентов (VIF);
8. **«Традиционный способ»** — доли, χ², простые OR, счёт флагов;
9. внешние проверки и мета-анализ (описательно);
10. ограничения;
11. выводы-гипотезы и **вердикты H1–H3, вычисленные из чисел**.
