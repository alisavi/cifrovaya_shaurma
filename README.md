# HAB-01 · Привычки и здоровье

Наблюдательное исследование связи четырёх блоков привычек — **питание, сон,
стресс, физическая активность** — с ожирением (ИМТ ≥ 30).

> Это анализ **ассоциаций**, а не причинности. Все выводы — гипотезы для
> дальнейшей проверки.

## Коротко

| Параметр | Значение |
|---|---|---|
| Основная выборка | NHANES 2017–2018, **n = 4 082** |
| События | **1 769** (43,3%) |
| Test ROC AUC | **0,654** (95% CI 0,620–0,684) |
| CV ROC AUC | 0,675 ± 0,039 |
| Сильнейший блок (точечно) | питание: ΔAUC **0,038** (0,013–0,061) |
| Стресс | ΔAUC 0,004; CI включает 0 — вклад блока неотличим от нуля |
| Когорты | 4 описательные группы; ожирение 39–55%; ARI 0,99/0,91 |
| Проверка | checker **1.0000**, blockers **0** |

Питание точечно лидирует, но парная bootstrap-разность ΔAUC с сном и
активностью включает 0, поэтому **ранг блоков не объявляется** (H1 не
подтверждена). CI ΔAUC — bootstrap строк test + permutation.
H2 (PHQ-9) формально подтверждена, но хрупко: OR 1,092 (1,004–1,199).
H3 не подтверждена: связь активности с ожирением воспроизводится только в
BRFSS. Подробные числа и интервалы —
в [отчёте](works/w1-hab/report/report.html) и
[`out/metrics.json`](works/w1-hab/out/metrics.json).

## Что где лежит

```
works/w1-hab/
  analysis.py            основной конвейер: очистка → модель → отчёты
  eda.py                 описательные статистики, корреляции, тесты, PCA
  clusters.py            k-means, PCA-карта, профили и устойчивость когорт
  meta.py                Fisher-z мета-анализ
  survey.py              Taylor linearization для страт/PSU
  notebook.ipynb         45 ячеек: паспорт → очистка → модель → EDA → кластеры
  ml_a/                  контракт, Pipeline, тесты, handover
  ml_b/                  bootstrap, устойчивость, KT-3
  handover/              модель, test set, contract, CARD
  data/PASSPORT.md       источники, лицензии, единицы, sha256
  out/                   metrics.json, factors.csv, figures/, notebook_run.json
  report/                яркий и инженерный HTML-отчёты
  review/                checker и LLM-ревью
  tests/                 тесты PCA, мета, кластеров, survey, кэша
```

Основное описание проекта — [`works/w1-hab/README.md`](works/w1-hab/README.md).
Контракт целей и данных — [`works/w1-hab/spec.md`](works/w1-hab/spec.md) и
корневой [`spec.md`](spec.md). Паспорт команды — [`PASSPORT.md`](PASSPORT.md).

## Отчёты и notebook

- [Яркий отчёт](works/w1-hab/report/report.html) — для защиты.
- [Инженерный отчёт](works/w1-hab/report/report_engineer.html) — для проверки.
- [Notebook](works/w1-hab/notebook.ipynb) — 45 выполненных ячеек с
  комментариями «зачем», TOC/anchors, сохранёнными рисунками.
- [Выход checker](works/w1-hab/review/report.json) — статусы по рубрике.

## Запуск

```bash
pip install -r requirements.txt
cd works/w1-hab
python data/fetch.py          # скачать NHANES 2017–2018, BRFSS 2024, AI4FoodDB
python analysis.py            # очистка → baseline → логит → permutation → отчёты
```

Проверки:

```bash
python -m unittest discover -s ml_a/tests
python -m unittest discover -s ml_b/tests
python -m unittest discover -s tests
python handover/verify.py
python ../../shared/checker.py
```

Полный прогон `analysis.py` занимает около 1–2 минут; 1 000 bootstrap и
1 000 permutation-повторов включены. Флаг `W1_HAB_FAST=1` сокращает тяжёлые
блоки для быстрой проверки.

## Данные

| Массив | Роль | Лицензия |
|---|---|---|
| [NHANES 2017–2018](https://wwwn.cdc.gov/nchs/nhanes/continuousnhanes/default.aspx?BeginYear=2017) | основная модель | public domain |
| [BRFSS 2024](https://www.cdc.gov/brfss/annual_data/annual_2024.html) | репликация | public domain |
| [AI4FoodDB](https://github.com/AI4Food/AI4FoodDB) | внешняя проверка | CC BY-NC-ND 4.0 |

Три массива независимы и не соединяются по участникам. Raw-данные не
коммитятся; скачивание и sha256 — в
[`works/w1-hab/data/PASSPORT.md`](works/w1-hab/data/PASSPORT.md).
Для NHANES 2021–2023 (cycle L) есть отдельный
[`data/fetch_nhanes_l.py`](data/fetch_nhanes_l.py).

## Команда

- **Алиса Викторова** — данные, паспорт, очистка AI4FoodDB.
- **Шайбал Экрам** — ML-A: модель, отчёты, интеграция.
- **Павел Комов** — ML-B: bootstrap, устойчивость, KT-3.
- **LLM-агенты** — `executor` (паспорт → очистка → ML → отчёт) и
  `checker` (рубрика, evidence, gap). Промпты:
  [`.opencode/skills/executor/SKILL.md`](.opencode/skills/executor/SKILL.md),
  [`.opencode/skills/checker/SKILL.md`](.opencode/skills/checker/SKILL.md).

## Audit-скиллы

Четыре переносимых skill с детерминированными скриптами и тестами. Они только
проверяют и пишут отчёт, ничего не заполняют и не удаляют.

| Skill | Что проверяет | Выход |
|---|---|---|
| [`data-quality-audit`](.opencode/skills/data-quality-audit/SKILL.md) | схема, ID, target, коды пропусков, диапазоны, выбросы, n и сверка с `metrics.json` | `review/data_quality.json` |
| [`leakage-audit`](.opencode/skills/leakage-audit/SKILL.md) | target/ID в признаках, train/test overlap, хеши и split контракта, сильные одиночные признаки | `review/leakage.json` |
| [`claims-guard`](.opencode/skills/claims-guard/SKILL.md) | причинные формулировки и единый verdict для H1/H2/H3 | `review/claims.json` |
| [`report-parity`](.opencode/skills/report-parity/SKILL.md) | канонические числа из `metrics.json`/`factors.csv` во всех отчётах и stale-значения | `review/parity.json` |

Бандл: [`bundles/audit.bundle.json`](bundles/audit.bundle.json). Запуск и
примеры конфигов — в `SKILL.md` каждого скилла.

## Ограничения

- Наблюдательные данные: конфаундеры и обратная причинность не исключены.
- NHANES: один 24-часовой дневник, самоотчёт о сне, PHQ-9 — прокси стресса.
- BRFSS: self-report; в публичном файле `_PSU` уникален, поэтому
  кластер-робастная дисперсия ограничена.
- AI4FoodDB: n=100 cleaned / 95 в модели; результат разведочный.
- Перенос на другие популяции не проверен.
