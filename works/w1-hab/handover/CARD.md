# ML-A → ML-B handover

**Задача:** HAB-01, тема «Привычки и здоровье».
**Владелец:** ML-A (Шайбал Экрам). **Получатель:** ML-B (Павел Комов).
**Дата:** 2026-11-30 04:10 UTC.

## Что передаётся

| Артефакт | Что внутри |
|---|---|
| `model.joblib` | обученный `Pipeline`: `StandardScaler` + `OneHotEncoder` + `LogisticRegression` |
| `model_dataset.csv` | полная модельная выборка, колонка `split` = train/test |
| `test_set.csv` | только test, для permutation importance |
| `contract.json` | seed, метрика, target, признаки, блоки, хеши, метрики |
| `metrics.json` | краткая карточка метрик |
| `kt3_consistency.md` | сверка направлений ML и «Традиционного способа» |

## Контракт

- Seed: **42**, split: **3061 train / 1021 test**,
  stratify по target, test_size = 0.25.
- Target: **obesity** — BMI >= 30 kg/m2 (measured height and weight).
- Метрика: **roc_auc**; baseline AUC = 0.500.
- Признаки: 18; блоки: питание, сон, стресс, активность, контроль.
- Модель: логистическая регрессия без штрафа (`penalty=None`, OR не сжаты), `max_iter=2000`, `random_state=42`.

## Метрики (test)

| Метрика | Baseline | Logit |
|---|---:|---:|
| ROC AUC | 0.500 | 0.654 |
| PR AUC | 0.433 | 0.571 |
| Accuracy | 0.567 | 0.620 |
| Balanced accuracy | 0.500 | 0.602 |
| Brier | 0.245 | 0.228 |

CV ROC AUC (5-fold, train): **0.675 ± 0.039**.

## Хеши данных

| Файл | sha256 |
|---|---|
| `model_dataset.csv` | `b8a66fddfbc573d85102283621e19cfa371b15cafbea9cdbf4226e5e5b140878` |
| `test_set.csv` | `6673d1402d59f16afc30d3bde5ec94edb0bae0b627b717282d9c7efe343d0766` |

## KT-3: ML vs «Традиционный способ»

- **Питание: клетчатка**: направление согласуется, но ML CI включает 1 (ML OR 0.91, CI 0.81–1.02).
- **Сон**: направление согласуется, но ML CI включает 1 (ML OR 0.97, CI 0.91–1.04).
- **Стресс**: согласуется по направлению (ML OR 1.09, CI 1.01–1.18).
- **Активность**: согласуется по направлению (ML OR 1.22, CI 1.14–1.31).

Подробная таблица — `kt3_consistency.md`. Традиционный OR не поправлен на
конфаундеры; ML-OR — с контролем. Это ассоциации, не причинность.

## Как воспроизвести

```bash
cd works/w1-hab
python analysis.py                 # полный конвейер + handover
python -m unittest discover -s ml_a/tests -v
python handover/verify.py
python handover/importance.py --repeats 1000
```

`handover/importance.py` читает `model.joblib`, `test_set.csv` и `contract.json`,
пишет `handover/importance.csv` и `handover/importance_blocks.csv`.

## Что не входит в handover

- Bootstrap-CI и устойчивость (seed’ы, подвыборки) — зона ML-B.
- Отчёт и «Традиционный способ» — зона аналитика.
- Причинность не заявляется: только ассоциации и гипотезы.

## Ограничения

- Complete-case: 4082 из 9254 строк исходного файла
  (см. `out/metrics.json` и паспорт) — выборка смещена к полным наблюдениям.
- Один 24-ч дневник питания, самоотчёт о сне, PHQ-9 — прокси стресса.
- Абсолютные потребления нутриентов могут отражать размер тела и недоучёт.
