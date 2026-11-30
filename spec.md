# spec.md — HAB-01, КТ-1 (рабочая версия, 2026-11-29)

> **Статус.** Документ фиксирует **одно** согласованное решение по данным и
> протоколу. Предыдущая версия от 2026-11-26 объявляла AI4FoodDB primary и
> 70/30; это не подтверждено ML-A/ML-B и не соответствует фактической модели.
> Ниже — исправленная версия. История изменения — в конце файла.

## 1. Решение по primary cohort

| Роль | Массив | n | Почему |
|---|---|---:|---|
| **Primary** | **NHANES 2017–2018 (cycle J)** | **4 082** | все четыре блока измерены на человеке; измеренные ИМТ, АД, пульс; 24-ч дневник питания |
| Replication | BRFSS 2024 | 457 670 | большой независимый срез; самоотчёт; нет сна и макронутриентов |
| External secondary | AI4FoodDB (DS1/DS2/DS6–DS9) | 100 | малая интервенционная выборка; DASS-21, Oviedo, IPAQ; только проверка направлений |

Три массива **нельзя соединить по участникам**: нет общего идентификатора.
Сравнение факторов идёт внутри NHANES; BRFSS и AI4FoodDB проверяют
устойчивость направлений.

**Почему не AI4FoodDB primary.** n=100, интервенционная выборка с избыточной
массой тела, 50 % ожирения, признаки блоков доступны на разных визитах и
частично только 50 участникам. Этого недостаточно для устойчивого ранжирования
факторов и 95 % CI. AI4FoodDB остаётся внешней проверкой и учебным примером
очистки/заморозки.

## 2. Целевые переменные (КТ-1)

| Метка | Роль | Определение | Данные | Порог |
|---|---|---|---|---|
| `obesity` (`y_obesity`) | **primary** | ИМТ ≥ 30 кг/м² | NHANES — измеренный; BRFSS — самоотчёт | 30 |
| `hypertension` (`y_hypertension`) | secondary | САД ≥130 или ДАД ≥80 или приём гипотензивных | NHANES | 130/80 |
| `hypertension_140_90` | sensitivity | САД ≥140 или ДАД ≥90 или приём гипотензивных | NHANES | 140/90 |
| `high_pulse_80` (`y_high_hr`) | secondary | пульс ≥80 уд/мин | NHANES | 80 |
| `high_pulse` | sensitivity | пульс >90 уд/мин | NHANES | 90 |
| `sleep_disorder` (`y_sleep_disturbance`) | secondary | когда-либо диагностировано нарушение сна (`SLQ050=1`) | NHANES | диагноз |
| `sleep_disturbance_ai4` | external secondary | DS2 insomnia или somnolence | AI4FoodDB DS2 (n=100) | любой симптом |

**AI4FoodDB baseline V0 (n≈100):** ожирение 50.0 %, гипертензия 54.5 %,
пульс ≥80 20.2 %, insomnia/somnolence 31.0 %. Эти цифры относятся **только**
к AI4FoodDB и не переносятся на NHANES.

## 3. Четыре блока признаков — NHANES primary

| Блок | Колонки | Смысл |
|---|---|---|
| Питание | `log_kcal`, `log_prot`, `log_fat`, `log_carb`, `log_fiber`, `log_pota`, `log_water` | энергия, макронутриенты, клетчатка, калий (прокси овощей/фруктов), вода |
| Сон | `SLD012`, `SLQ120`, `SLQ050` | длительность, восстановление, диагноз нарушения сна |
| Стресс | `phq_mean` | средний балл доступных пунктов PHQ-9 (0–3), прокси дистресса |
| Активность | `log_mvpa`, `sed` | MVPA (мин/нед), сидячее время (мин/день) |
| Контроль | `RIDAGEYR`, `RIAGENDR`, `RIDRETH1`, `DMDEDUC2`, `SMQ020` | возраст, пол, раса, образование, курение |

ИМТ (`BMXBMI`) — target, не признак. Точное соответствие колонок —
`works/w1-hab/out/feature_map.json`.

## 4. AI4FoodDB — external secondary (не primary)

Блоки AI4FoodDB описаны для внешней проверки; они **не** участвуют в основной
модели и не определяют ранжирование факторов.

| Блок | Primary (DS2, 100 участников) | Secondary (подвыборка) |
|---|---|---|
| Питание | water_ml, daily_meals, appetite, alcohol, fermented_perc, distilled_perc, meals_weekdays_out/home, meals_weekend_out/home | DS3/FoodNExtDB: число приёмов, доли category и cooking_style (25 участников) |
| Сон | sleep_weekdays, sleep_weekend, insomnia, somnolence | DS8 Oviedo: insomnia_score, somnolence_score, total_score (50 участников) |
| Стресс | stress, anxiety, depression (бинарные) | DS9 DASS-21: stress/anxiety/depression/total score (50 участников) |
| Активность | exercise (ordinal) | DS7 IPAQ: total_met, categorical_score, vigorous/moderate/walking MET (50 участников) |

**Ограничения AI4FoodDB:** DS3 не содержит ккал/Б/Ж/У в граммах — только
изображения и метки; без внешней таблицы состава (BEDCA) макронутриенты не
вычислить. DS7/DS8/DS9 на baseline доступны только 50 участникам (group 2).
`fermented_perc`/`distilled_perc` — 35 % NaN (непьющие).

## 5. Протокол ML-A → ML-B

| Параметр | Значение |
|---|---|
| Seed | 42 |
| Split | 75/25, stratify, 3 061 train / 1 021 test |
| Метрика | ROC AUC (дополнительно PR AUC, Brier, log loss) |
| Модель | логистическая регрессия без штрафа (`penalty=None`, OR не сжаты), `max_iter=2000` |
| Preprocessing | `StandardScaler` (числа) + `OneHotEncoder(drop="first")` (категории) внутри Pipeline; fit только на train |
| Пропуски | **complete-case**, без заполнения средним/медианой |
| Важность | permutation importance на test, 1 000 повторов; отдельно признаки и **joint block permutation** (перемешивается весь блок) |
| CI | bootstrap 1 000 ресэмплов; канонические OR/CI — **train-only** (n=3 061), test исключён |
| Устойчивость | ML-B: 20 seed’ов, 200 подвыборок 80 %, 5-fold CV, сравнение ранжирования |
| Выход | `out/metrics.json`, `out/factors.csv`, `handover/`, `report/report.html`, `report/report_engineer.html` |

**Важно:** «среднее permutation importance по признакам блока» и joint block
permutation — разные величины. В проекте используется **joint block
permutation**; цифры из старой версии spec (среднее по признакам) не
сопоставимы с текущими.

## 6. КТ-2: заморозка данных

| Артефакт | Что фиксирует |
|---|---|
| `works/w1-hab/handover/model_dataset.csv` | 4 082 строки, 18 признаков + `obesity` + `split` |
| `works/w1-hab/handover/test_set.csv` | 1 021 строка, 442 события |
| `works/w1-hab/handover/contract.json` | seed, split, признаки, блоки, sha256, версии |
| `works/w1-hab/data/processed/nhanes_freeze.json` | дата, n, события, sha256 датасета, seed |
| `data/processed/ai4_clean.csv` | AI4FoodDB cleaned, 100 × 105 (локально; не в git — лицензия ND запрещает распространять производные данные) |
| `data/processed/manifest.json` | AI4 shape, target rates, полный sha256, дата |

Заморозка выполнена 2026-11-29. После заморозки датасет не редактируется:
любое изменение — новая версия с новым хешем.

## 7. Очистка (кратко)

- Типы: `SEQN` → int; категории — коды с расшифровкой; числовые — float.
- Пропуски: коды 7/9 → NaN; **complete-case** для модели; n до/после — в
  `out/metrics.json` и отчёте.
- Дубликаты: по `SEQN` нет; BRFSS — один респондент на строку.
- Выбросы: физически невозможные значения исключены по правилам (ИМТ 10–70,
  САД 60–250, ДАД 30–150, пульс 30–200, сон 0–16 ч, калории 400–6000).
- Средним/медианой **не заполняем**.

## 8. Границы и причинность

- Наблюдательные данные: только ассоциации, не причинные эффекты.
- Возможны конфаундеры, обратная причинность, ошибка самоотчёта.
- NHANES: один 24-ч recall, самоотчёт о сне, PHQ-9 — прокси, не шкала стресса.
- BRFSS и AI4FoodDB — независимые выборки, не соединяются с NHANES.
- Результат — гипотезы для дальнейших исследований, не рекомендации.

## 9. Артефакты и проверка

```
data/
  fetch_nhanes_l.py      загрузка + проверка sha256 NHANES 2021-2023
  processed/             AI4FoodDB cleaned + manifest
works/w1-hab/
  spec.md
  analysis.py            основной конвейер
  eda.py                 EDA + традиционные тесты
  notebook.ipynb
  requirements.txt
  ml_a/                  контракт, Pipeline, тесты, handover
  ml_b/                  CI, stability, интеграция
  handover/              модель, test set, contract, CARD, KT-3
  data/{PASSPORT.md,fetch.py,fetch.sh,raw/,processed/}
  out/{metrics.json,factors.csv,feature_map.json}
  report/{report.html,report_engineer.html}
  review/{report.json,llm_report_review.md}
```

Проверка: `python data/fetch_nhanes_l.py --check` →
`python analysis.py` → `python handover/verify.py` →
`python -m unittest discover -s ml_a/tests` → `python -m unittest discover -s ml_b/tests`
→ `python shared/checker.py`.

## 10. История изменения

| Дата | Что изменилось |
|---|---|
| 2026-11-19 | начальная структура проекта |
| 2026-11-26 | добавлен AI4FoodDB cleaned + manifest; root spec ошибочно объявил AI4 primary и 70/30 |
| 2026-11-29 | исправлено: NHANES 2017–2018 primary, 75/25, complete-case, joint block permutation; AI4 — external secondary; добавлены KT-2 freeze и EDA/традиционные тесты |
