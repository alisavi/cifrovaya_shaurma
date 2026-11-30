# w1-hab — Привычки и здоровье

## Вопрос

Связаны ли характеристики **питания, сна, стресса и физической активности** с
бинарным исходом здоровья, и насколько эти связи устойчивы? Для каждого фактора
нужны направление, сила и 95% доверительный интервал.

Причинность не устанавливается: данные наблюдательные.

## Данные

| Параметр | Значение |
|---|---|
| Источник | NHANES 2017–2018 (основная), BRFSS 2024 и AI4FoodDB (внешние проверки); ссылки в `data/PASSPORT.md` |
| Лицензия | NHANES/BRFSS — public domain; AI4FoodDB — CC BY-NC-ND 4.0 |
| Целостность | sha256 в `data/PASSPORT.md`, сверяется с файлом |
| Файлы | `data/raw/` |
| Загрузка | `python data/fetch.py` или `data/fetch.sh <url> [filename]` |
| Единица наблюдения | человек (NHANES, BRFSS, AI4FoodDB); независимые выборки |
| Целевая переменная | **ожирение**: ИМТ ≥ 30 кг/м² (NHANES — измеренный; BRFSS — самоотчёт) |

Паспорт заполнен, хеши сверены; анализ воспроизводится через `python analysis.py`.

## КТ-1: контракт целей и передачи

### 1. Метки, роли и пороги

| Метка | Роль | Определение | Данные | Порог |
|---|---|---|---|---|
| `obesity` | **primary** | ИМТ ≥ 30 кг/м² | NHANES (измеренный); BRFSS — внешняя проверка | 30 |
| `hypertension` | secondary | САД ≥130 или ДАД ≥80 или приём гипотензивных | NHANES | 130/80 |
| `hypertension_140_90` | sensitivity | САД ≥140 или ДАД ≥90 или приём гипотензивных | NHANES | 140/90 |
| `high_pulse_80` | secondary | пульс ≥80 уд/мин | NHANES | 80 |
| `high_pulse` | sensitivity | пульс >90 уд/мин | NHANES | 90 |
| `sleep_disorder` | secondary | диагностированное нарушение сна (`SLQ050=1`) | NHANES | диагноз |
| `sleep_disturbance_ai4` | external secondary | DS2 insomnia или somnolence | AI4FoodDB DS2 (n=100) | любой симптом |

**Решение:** primary — только `obesity`; гипертензия 130/80 и пульс ≥80 —
secondary; 140/90 и пульс >90 — sensitivity. `DS2 insomnia/somnolence` и
Oviedo — внешний secondary AI4FoodDB, **не primary**. Цифры 50 / 54.5 / 20.2 /
31% — это AI4FoodDB baseline V0 (DS1/DS6/DS2, n=99–100), они воспроизводятся
и записаны в корневом `PASSPORT.md`; к NHANES они не относятся.

**Два паспорта:** корневой `PASSPORT.md` (команда; AI4FoodDB V0, NHANES
2021–2023) — источник меток, порогов и лицензий; рабочий
`works/w1-hab/data/PASSPORT.md` (NHANES 2017–2018) — фактическая модель ML-A.
Корневой `spec.md` фиксирует **NHANES 2017–2018 primary**, AI4FoodDB —
**external secondary** (n=100, только проверка направлений). Разница циклов
NHANES — известное ограничение, а не скрытая подмена данных.

### 2. Четыре блока признаков

| Блок | Колонки | Смысл |
|---|---|---|
| Питание | `log_kcal`, `log_prot`, `log_fat`, `log_carb`, `log_fiber`, `log_pota`, `log_water` | энергия, макронутриенты, клетчатка, калий, вода |
| Сон | `SLD012`, `SLQ120`, `SLQ050` | длительность, восстановление, диагноз нарушения сна |
| Стресс | `phq_mean` | средний балл PHQ-9, прокси эмоционального дистресса |
| Активность | `log_mvpa`, `sed` | MVPA, сидячее время |
| Контроль | `RIDAGEYR`, `RIAGENDR`, `RIDRETH1`, `DMDEDUC2`, `SMQ020` | возраст, пол, раса, образование, курение |

ИМТ (`BMXBMI`) — target, не признак. Точное соответствие — `out/feature_map.json`.

### 3. Паспорт ML-A

| Параметр | Значение |
|---|---|
| Seed | 42 |
| Split | 75/25, stratify, 3 061 train / 1 021 test |
| Метрика | ROC AUC |
| Target | `obesity` (ИМТ ≥ 30) |
| Модель | логистическая регрессия без штрафа (`penalty=None`, OR не сжаты), `max_iter=2000` |
| Preprocessing | `StandardScaler` + `OneHotEncoder(drop="first")` внутри Pipeline |
| Важность | permutation importance на test, 1 000 повторов; отдельно признаки и блоки |
| Выход | `out/metrics.json`, `out/factors.csv`, `handover/` |

### 4. Паспорт ML-B

| Вход | Что делает | Выход |
|---|---|---|
| `handover/model.joblib` | не переобучает на test | — |
| `handover/test_set.csv` | permutation importance и проверка | метрики |
| `handover/model_dataset.csv` | bootstrap-CI по train/full | `out/factors.csv` |
| `handover/contract.json` | seed, split, features, blocks, hashes | — |

ML-B принимает: β, OR, 95% bootstrap CI, направление, силу; проверяет
устойчивость по seed’ам/подвыборкам и сверяет ранжирование с
`handover/kt3_consistency.md`. Если 95% CI пересекаются — ранг не объявляется.

### 5. Формат передачи ML-A → ML-B

| Артефакт | Формат | Содержание |
|---|---|---|
| `handover/model.joblib` | joblib / sklearn Pipeline | обученная модель (только train) |
| `handover/test_set.csv` | CSV, UTF-8 | 1 021 строка: `SEQN`, признаки, target |
| `handover/model_dataset.csv` | CSV, UTF-8 | 4 082 строки + колонка `split` |
| `handover/contract.json` | JSON | seed, метрика, target, признаки, блоки, split, sha256, версии |
| `handover/CARD.md` | Markdown | человекочитаемая карточка |
| `handover/importance.py` | Python CLI | permutation importance на test |
| `handover/verify.py` | Python | проверка модели, test set и contract |

Проверка: `python handover/verify.py` → `handover OK`; `python handover/importance.py --repeats 1000`.

## Блоки признаков

Состав блоков зафиксирован в КТ-1 выше; точное соответствие колонок —
`out/feature_map.json`.

## Метод

1. Проверка паспорта и хешей.
2. Сбор четырёх блоков, явное определение target.
3. Очистка: типы, пропуски, дубликаты, выбросы. **Средним не заполняем**;
   для модели — complete-case, категории кодируются one-hot (неизвестные
   уровни в тесте игнорируются).
4. Baseline (доля положительного класса) → логистическая регрессия
   (стандартизация, one-hot, stratify, фиксированный seed).
5. Permutation importance на test, 1000 перестановок; bootstrap 1000 для
   коэффициентов и 95% CI. Для AUC — bootstrap 95% CI; F1 и калибровка
   (slope, ECE) — в `out/metrics.json`.
6. `out/metrics.json`, `out/factors.csv`, `report/report.html`,
   `report/report_engineer.html`.
7. EDA: описательные статистики, boxplot, корреляционная матрица; традиционные
   тесты — Mann–Whitney U, Kruskal–Wallis, ANOVA, χ²; p — сырые,
   q — Benjamini–Hochberg FDR внутри таблицы.
8. PCA: scree, накопленная дисперсия, нагрузки PC1/PC2; корреляции.
9. Кластерный анализ: k-means по привычкам, PCA-скаттер с областями когорт,
   профили и доля ожирения по когортам; устойчивость — ARI по seed'ам и
   подвыборкам (описательно, не причинно).
10. Гармонизация массивов: таблица сопоставимости NHANES/BRFSS/AI4FoodDB.
11. Мета-анализ: Fisher-z, fixed/random effects, Q, I², τ² для связи
    «активность–ИМТ».
11.1. Survey-веса: чувствительность к `WTDRD1` (NHANES, domain-анализ) и `_LLCPWT`
    (BRFSS); SE design-based (Taylor, страты/PSU, t-CI); в BRFSS _PSU уникален, кластер-робастность ограничена.
12. КТ-2: заморозка `data/processed/nhanes_freeze.json` (n, события, sha256).
13. Проверка checker по `shared/rubric/practice-v1.json`.

## Границы

- Наблюдательные данные: ассоциации, не причины.
- Самоотчёт подвержен смещению; возможны конфаундеры и обратная причинность.
- Пропуски и отбор участников ограничивают обобщение.
- Результат — гипотезы для дальнейших исследований, а не рекомендации.

## Артефакты

```
works/w1-hab/
  spec.md
  analysis.py
  eda.py                     EDA, PCA и традиционные тесты
  clusters.py                k-means, PCA-карта, профили когорт
  meta.py                    Fisher-z мета-анализ
  survey.py                  Taylor linearization для страт/PSU
  make_presentation_figures.py  компактные графики для защиты
  tests/                     extras: PCA, meta, clusters, survey, cache, AUC CI
  notebook.ipynb
  requirements.txt
  ml_a/                      контракт, Pipeline, тесты, handover
  handover/                  модель, test set, contract, CARD, KT-3
  data/{PASSPORT.md,fetch.py,fetch.sh,raw/}
  out/{metrics.json,factors.csv,feature_map.json,harmonisation.csv,notebook_run.json,figures/}
  report/{report.html,report_engineer.html}
  review/{report.json,llm_report_review.md}
```

## Готово, когда

- паспорт полон, sha256 совпадает;
- все четыре блока размечены, очистка описана с n до/после;
- EDA: описательные статистики, boxplot, корреляции; традиционные тесты
  (Mann–Whitney, Kruskal–Wallis, ANOVA, χ²);
- PCA: scree, накопленная дисперсия, нагрузки; гармонизация массивов;
- кластерный анализ: когорты, PCA-скаттер с областями, профили и доля ожирения;
- мета-анализ: Fisher-z, fixed/random, Q, I²;
- AUC с 95% CI, F1 и калибровка модели;
- КТ-2: датасет заморожен, sha256 зафиксирован;
- baseline и модель сравнены, у факторов есть направление/сила/95% CI;
- отчёт содержит секцию «Традиционный способ»;
- отчёт собран в двух стилях — яркий и инженерный;
- выводы сформулированы как гипотезы;
- checker записал `review/report.json` (оценку ставит человек).
