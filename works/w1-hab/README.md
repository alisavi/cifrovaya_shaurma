# w1-hab — Привычки и здоровье

Наблюдательный анализ связи четырёх блоков привычек — **питание, сон, стресс,
физическая активность** — с ожирением (ИМТ ≥ 30). Для каждого фактора:
направление, сила (OR на 1 SD или уровень против референса) и 95% CI.

> Это анализ **ассоциаций**, а не причинности. Все выводы в отчёте —
> гипотезы для дальнейшей проверки.

## Данные

| Массив | Роль | Что даёт | Лицензия |
|---|---|---|---|
| NHANES 2017–2018 | основная модель | измеренные ИМТ/давление/пульс, 24-ч дневник питания, сон, PHQ-9, активность | public domain |
| BRFSS 2024 | репликация | стресс, активность, самоотчётный ИМТ; n = 50 000 | public domain |
| AI4FoodDB | внешняя проверка | DASS-21, сон, IPAQ; cleaned n = 100, в модели n = 95 | CC BY-NC-ND 4.0 |

Ссылки, единицы, невозможные значения и sha256 — в
[`data/PASSPORT.md`](data/PASSPORT.md). Три массива независимы и не
соединяются по участникам.

> В задании MIPT-11 `report.json` — это выход checker:
> [`review/report.json`](review/report.json).

> Командный корневой `PASSPORT.md` описывает AI4FoodDB baseline V0
> (n≈100). Рабочая модель ML-A построена на NHANES 2017–2018 (n=4 082);
> согласование меток и порогов — в [`spec.md`](spec.md), раздел КТ-1.
> AI4FoodDB остаётся внешней проверкой.

## Главные результаты

- Модель: n = 4 082, ожирение у 43,3%, test ROC AUC = 0,654 (0,620–0,684),
  CV AUC = 0,675. Логистическая регрессия без штрафа (`penalty=None`).
- Вклад блоков (Δ ROC AUC, 95% CI = bootstrap строк test + permutation):
  питание 0,038 (0,013–0,061), сон 0,018 (−0,003–0,035), активность 0,012
  (−0,004–0,028), стресс 0,004 (−0,003–0,010). Точечно лидирует питание, но
  парная разность со сном и активностью включает 0 — **H1 не подтверждена**,
  ранг между блоками не объявляется. Блоки разного размера (7 признаков у
  питания, 1 у стресса).
- Калий (прокси овощей/фруктов) OR 0,68 (0,59–0,80); калории 0,63
  (0,44–0,94); белок 1,34 (1,14–1,60); сидячее время 1,25 (1,15–1,36).
  Канонические OR/CI — train-only (n = 3 061), test исключён. Нутриенты
  взаимно скорректированы (VIF калорий 22): OR белка — «больше белка при тех
  же калориях, жирах и углеводах», OR калорий не интерпретируется.
- Стресс (PHQ-9): OR 1,092 (1,004–1,199) в NHANES — **H2 формально
  подтверждена, но хрупко**: нижняя граница почти 1, permutation-вклад блока
  неотличим от нуля; в BRFSS 1,29 (1,22–1,36).
- Активность: MVPA в NHANES OR 0,99 (0,91–1,07), IPAQ в AI4FoodDB 0,96
  (0,61–1,49); CI исключает 1 только в BRFSS (0,55) — **H3 не подтверждена**.
- BRFSS: AUC in-sample 0,614, CV 0,612; AI4FoodDB: CV AUC 0,400 (хуже
  случайного), n = 95 — результат разведочный.
- Традиционный анализ (доли, χ², простые OR) и счёт из четырёх флагов —
  в разделе «Традиционный способ» обоих отчётов.
- EDA: описательные статистики, boxplot по статусу ожирения, Spearman-матрица,
  Mann–Whitney U, Kruskal–Wallis, ANOVA и χ²/Cramér's V — в разделе EDA и
  `out/metrics.json` (`eda`, `traditional`, `clusters`, `harmonisation`,
  `meta_analysis`).
- Кластерный анализ: k-means (k=4) выделяет четыре описательные когорты
  привычек; на PCA-скаттере показаны области кластеров, доля ожирения —
  от 39% до 55%. Устойчивость: ARI 0,99 по seed'ам и 0,91 по 80%-подвыборкам
  (мин 0,82). Это разведочные когорты, не причинные типы.
- EDA p-значения сырые; q — Benjamini–Hochberg FDR внутри каждой таблицы.
- Калибровка модели: ECE 0,036, slope 0,82; кривая — в отчёте.
- Survey-веса: доля ожирения в NHANES 43,3% → 43,6% с `WTDRD1` (вес 24-ч
  дневника; domain-анализ в полном дизайне NHANES);
  в BRFSS 34,6% → 34,0% с `_LLCPWT`; OR с весами — чувствительность,
  SE design-based (Taylor, страты/PSU, t-CI); в BRFSS _PSU уникален, кластер-робастность ограничена.
- PCA: PC1+PC2 объясняют 45% дисперсии; мета-анализ «активность–ИМТ»:
  fixed r = −0,13, random r = −0,08 (HKSJ CI −0,28…0,12), I² = 95% — общий
  эффект неоднороден; fixed-оценка на 92% определяется BRFSS. Мета-анализ
  описательный.
- Гармонизация: полностью сопоставим только исход «ожирение»; остальные блоки
  измерены разными шкалами, поэтому межмассивное сравнение косвенное.

## Два стиля отчёта

- [`report/report.html`](report/report.html) — яркая версия для защиты:
  вывод в заголовке, три крупных числа, графики, «сколько это стоит».
- [`report/report_engineer.html`](report/report_engineer.html) — инженерная
  версия для проверки: метаданные, sha256, β и 95% CI по каждому фактору,
  плотные таблицы.

Содержание и числа в них одинаковые; меняется только подача. Оба отчёта
содержат секцию «Традиционный способ» и оговорку «связь ≠ причинность».

## Что сдать (MIPT-11 / MIPT-12)

- `.opencode/skills/executor/SKILL.md` — промпт исполнителя.
- `.opencode/skills/checker/SKILL.md` — промпт проверки по рубрике.
- `notebook.ipynb` — 45 выполненные ячейки с комментариями «зачем».
- `review/report.json` — выход checker (в задании MIPT-11 — `report.json`).
- `report/report.html` — яркая версия.
- `report/report_engineer.html` — инженерная версия.
- `out/metrics.json`, `out/factors.csv`, `out/harmonisation.csv` — числа, факторы, гармонизация.
- `out/figures/`, `out/notebook_run.json` — сохранённые рисунки и метаданные прогона.
- `.opencode/opencode.json` — модель без ключей; ключи только в окружении.

## Запуск

```bash
pip install -r requirements.txt
python data/fetch.py      # скачать сырые данные (≈1.2 ГБ, пропускает уже скачанное)
python analysis.py        # очистка → baseline → логит → permutation → отчёты → checker
```

`analysis.py` на этой машине занимает ≈1,5 мин: 1 000 bootstrap-ресэмплов и
1 000 permutation-повторов. Результаты:

- `out/metrics.json` — выборка, очистка, метрики модели, вклады блоков,
  EDA и традиционные тесты, внешние проверки, время прогона;
- `out/factors.csv` — OR, 95% CI, направление, сила, permutation importance,
  p-value по каждому фактору;
- `out/feature_map.json` — соответствие блоков и колонок;
- `report/report.html` и `report/report_engineer.html` — два стиля отчёта;
- `data/processed/nhanes_freeze.json` — КТ-2: n, события, sha256 датасета;
- `review/report.json` — техническая проверка по
  `shared/rubric/practice-v1.json` (оценку ставит человек);
- `review/llm_report_review.md` — журнал LLM-ревью отчёта.

AI4FoodDB cleaned: `data/processed/ai4_clean.csv` — канонический
человекочитаемый файл; `ai4_clean.parquet` — бинарная копия (нужен `pyarrow`).
Оба файла **не хранятся в git**: AI4FoodDB распространяется по CC BY-NC-ND 4.0,
а «ND» запрещает публиковать производные данные. Файлы остаются локально;
sha256 для сверки — в корневом `PASSPORT.md`.

## ML-A: модель и handover

ML-A-часть вынесена в пакет [`ml_a/`](ml_a/README.md):

- `ml_a/config.py` — контракт: seed 42, split 75/25, ROC AUC, 18 признаков,
  четыре блока + контроль; сверяется с `out/feature_map.json`.
- `ml_a/pipeline.py` — preprocessing внутри Pipeline, один fit на train,
  permutation importance по закодированным признакам и целым блокам.
- `ml_a/tests/` — 8 контрактных тестов (split, утечка, importance, roundtrip).
- [`handover/`](handover/README.md) — модель, test set, contract, CARD и KT-3
  для ML-B.

```bash
python ml_a/run.py
python -m unittest discover -s ml_a/tests -v
python handover/importance.py --repeats 1000
```

Handover: `model.joblib`, `test_set.csv` (1 021 строка), `model_dataset.csv`
(4 082 строки + split), `contract.json`, `CARD.md`, `kt3_consistency.md`.

## ML-B: bootstrap и устойчивость

ML-B-часть вынесена в пакет [`ml_b/`](ml_b/README.md):

- `ml_b/bootstrap.py` — bootstrap-CI коэффициентов и OR **только на train**,
  preprocessing обучается на train; direction/strength/устойчивость знака.
- `ml_b/stability.py` — 10 альтернативных split’ов, 200 подвыборок 80% train,
  5-fold CV, ранжирование блоков permutation importance.
- `ml_b/data.py` — проверка контракта, хешей (включая CRLF-нормализацию) и
  отсутствия пересечения train/test по `SEQN`.
- `ml_b/run.py` — сводный прогон и запись артефактов.
- `ml_b/tests/` — 12 тестов на bootstrap, direction, устойчивость, хеши, график
  и человекочитаемые метки факторов.

```bash
python ml_b/run.py
python -m unittest discover -s ml_b/tests -v
python -m unittest discover -s tests -v   # PCA, meta, clusters, cache, AUC CI
```

Результаты: `handover/factors_mlb.csv`, `handover/stability.json`,
`handover/MLB_SUMMARY.md`, `report/importance_ci.svg`.

Важно: публичная `out/factors.csv` — **каноническая train-only таблица ML-B**
(bootstrap только по train, test исключён; колонка `ci_scope`). CI ML-A на
полной выборке — только чувствительность; расхождение разобрано в
`MLB_SUMMARY.md`.

## Audit-проверки

Четыре независимых skill лежат в `.opencode/skills/`; они пишут отчёты в
`review/` и не меняют данные или текст работы.

```bash
python ../../.opencode/skills/data-quality-audit/scripts/data_quality_audit.py \
  --input handover/model_dataset.csv \
  --rules ../../.opencode/skills/data-quality-audit/examples/hab01_model_rules.json \
  --metrics out/metrics.json --out review

python ../../.opencode/skills/leakage-audit/scripts/leakage_audit.py \
  --contract handover/contract.json --out review

python ../../.opencode/skills/claims-guard/scripts/claims_guard.py \
  --root . \
  --config ../../.opencode/skills/claims-guard/examples/hab01_claims.json \
  --out review

python ../../.opencode/skills/report-parity/scripts/report_parity.py \
  --root ../.. \
  --config ../../.opencode/skills/report-parity/examples/hab01_parity.json \
  --out review
```

## Структура

```
works/w1-hab/
  spec.md                    вопрос, данные, метод, границы
  analysis.py                весь конвейер и генерация двух отчётов
  eda.py                     описательные статистики, boxplot, корреляции, тесты
  clusters.py                k-means, PCA-карта и профили когорт
  make_presentation_figures.py  компактные графики для защиты
  notebook.ipynb             45 ячеек: паспорт → очистка → модель → факторы → EDA → PCA → кластеры → мета-анализ
  requirements.txt
  ml_a/                      ML-A: контракт, Pipeline, тесты, handover
  ml_b/                      ML-B: bootstrap, устойчивость, тесты
  handover/                  модель, test set, contract, CARD, KT-3, ML-B артефакты
  data/PASSPORT.md           источники, лицензии, единицы, sha256
  data/fetch.py              воспроизводимая загрузка
  data/processed/            КТ-2 freeze: nhanes_freeze.json
  out/                       итоговые артефакты
  report/report.html         яркая версия
  report/report_engineer.html инженерная версия
  report/importance_ci.svg   важность блоков с CI (ML-B)
  review/report.json         checker
  review/llm_report_review.md
```

## Ограничения

- Один 24-часовой дневник питания; самоотчёт о сне; PHQ-9 — прокси стресса,
  а не шкала стресса.
- Complete-case: 4 082 из 9 254 строк; выборка смещена к тем, у кого есть все
  измерения.
- Питание измерено с ошибкой; калории и вода отражают в том числе размер тела.
- Основные оценки без survey-весов (описательные, не популяционные);
  веса (`WTDRD1`, `_LLCPWT`) — только чувствительность.
- Причинность не устанавливается: возможны конфаундеры и обратная причинность.

## Чек-лист перед сдачей

- [x] Паспорт: ссылки, лицензии, единицы, диапазоны, sha256; хеши сверены.
- [x] Очистка: типы, пропуски, дубликаты, выбросы; средним не заполняем.
- [x] Baseline → логистическая регрессия → permutation importance.
- [x] Для факторов: направление, сила, 95% CI; неинформативные не выданы за значимые.
- [x] EDA, традиционные тесты, PCA, кластеры, мета-анализ.
- [x] Оба отчёта содержат «Традиционный способ» и оговорку о причинности.
- [x] `python analysis.py` запускается сверху вниз; notebook — 45 ячеек без ошибок.
- [x] Рисунки сохранены в `out/figures/`; `out/notebook_run.json` записан.
- [x] `out/metrics.json` и `out/factors.csv` согласованы с отчётами.
- [x] ML-A 8/8, ML-B 12/12, extras 8/8, handover OK, checker 1.0.
- [x] Ключи и персональные данные в репозиторий не попадают.

Полная проверка guide (`nb_guide.py check`) недоступна: инструмент не входит
в этот репозиторий. Структурные проверки (anchors, TOC, setup, пути, seed,
размеры ячеек, выводы) воспроизведены вручную.
