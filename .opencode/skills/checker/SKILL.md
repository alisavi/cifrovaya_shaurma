---
name: checker
description: Проверяет работу w1-hab по рубрике shared/rubric/practice-v1.json и пишет review/report.json со статусами ok / partial / missing, evidence-цитатами и gap; v5: автоматические проверки корректности в shared/checker.py + процедура ручной проверки M1–M7 в review/manual_review.md. Оценку не выставляет.
version: 5
---

# Checker: проверка по рубрике

## Входы

- `shared/rubric/practice-v1.json` — критерии, веса, обязательные артефакты.
- `works/w1-hab/` — проверяемая работа.
- `works/w1-hab/spec.md` — вопрос, данные и границы.
- `works/w1-hab/out/metrics.json` и `out/factors.csv` — числа для сверки.
- `works/w1-hab/report/report.html` — отчёт.

## Порядок проверки

1. Прочитай рубрику. Если её нет — blocker `rubric_missing`; не придумывай
   критерии.
2. Запусти `python shared/run_audits.py` (четыре аудит-скилла), затем
   `python shared/checker.py` (из корня репозитория; `--root PATH`
   — для проверки другой копии). Он пишет `review/report.json` со статусами,
   evidence и gap по каждому критерию.
3. Прочитай каждый `gap` и `blockers`; не смягчай и не скрывай их.
4. Предупреждения аудитов, которые человек принял, записываются в
   `review/decisions.json` (skill, check, decision, reason, **by**, date);
   сам ты решение не принимаешь — только предлагаешь его в `gap`.
5. Выполни ручные пробы M1–M7 (ниже) и запиши результат в
   `review/manual_review.md`; перезапусти `checker.py`, чтобы счётчик
   `manual_review` обновился.
6. Ничего в работе не исправляй и не выставляй оценку — её ставит человек.

## Два уровня проверки

1. **Автоматически — `python shared/checker.py`** (v5). Это источник
   статусов в `review/report.json`. Запускай его первым; не переписывай его
   статусы вручную.
2. **Вручную — ты (агент-ревьюер).** Только то, что код проверить не может
   (список ниже); находки добавляй как `gap`/комментарий, а не меняй статус
   автоматической проверки молча.

## Что проверяет `checker.py` v5 (по критериям)

| Критерий | Автоматические проверки |
|---|---|
| passport | URL/DOI и лицензия (с цитатой); есть sha256; **все** хеши из `data/PASSPORT.md` совпадают с файлами в `data/raw` (если сырых данных нет — `partial`) |
| structure | `spec.md` (вопрос, данные, метод, границы); каталоги; `fetch.py`/`fetch.sh`; заявленные доп. артефакты (harmonisation, notebook_run, freeze, notebook, LLM-ревью, рисунки) — иначе `partial` |
| features | 4 блока в `out/feature_map.json`; target определён; **ИМТ/цель не в признаках** (`contract.json` + feature map) |
| cleaning | `dtypes` записаны; `missing_pct`; дубликаты зафиксированы и 0 в модели; правила выбросов; **каждое правило пишет `missing_kept`** (пропуски не удаляются как выбросы); нет mean/median imputation; **цепочка n по шагам сходится** и заканчивается на `n_model`; **max MVPA ≤ 20 160 мин/нед** (коды 77/99, 7777/9999 не попали в минуты) |
| modeling | baseline AUC = 0.5; test AUC + CI + CV; **train/test по `SEQN` не пересекаются** и совпадают с `metrics.split`; permutation importance с CI; seed |
| factors | direction и strength в каждой строке; CI заполнен и содержит OR; **direction согласован с CI** (`positive` ⇔ ci_low > 1, `negative` ⇔ ci_high < 1); `ci_scope` = train и `n` = `split.n_train` |
| report | HTML открывается; «Традиционный способ»; **в тексте есть n, события, AUC, ΔAUC каждого блока привычек и OR ключевых факторов** из metrics/factors; **вердикты H1–H3**; нет `NaN/None/null` |
| causality | **основы** «вызыва-», «влия(ет/ние…)», «приводит к», «causes» во всех отчётах, двух README и markdown notebook (отрицания «не/нельзя/без» допускаются); ассоциации/гипотезы; ≥3 ограничения (конфаундеры, обратная причинность, самоотчёт, complete-case) |
| все критерии | результаты аудитов из `review/*.json`: data quality → cleaning, leakage → modeling, claims → causality, parity → report; ошибка аудита → `missing`, аудит старше `metrics.json` → `partial` |
| reproducibility | seed; ≥3 версии библиотек; скрипт загрузки; **KT-2 freeze: sha256 handover совпадает** (CRLF нормализуется) |

## Ручная проверка — процедура

`checker.py` переписывает `review/report.json` при каждом запуске, поэтому
ручные находки пиши в **`review/manual_review.md`** (его код не трогает, а
только считает открытые пункты в поле `manual_review` отчёта).

Для каждого пункта — короткая проба, путь и цитата/число:

| # | Что проверить | Проба |
|---|---|---|
| M1 | Критерии H1–H3 не ослаблены после результатов; знак при CI, включающем 1, не выдан за репликацию | сравни формулировки в `notebook.ipynb` (ячейка гипотез), `spec.md` и вердикты в `report.html` |
| M2 | Специальные коды только по кодбуку (BRFSS `MENTHLTH` 77/99, `_TOTINDA` 9; 7/9 не применены к `SLD012`) | `grep -n "MENTHLTH\|_TOTINDA\|clean_replace" works/w1-hab/analysis.py`; сверь с `executor/references/coding_rules.md` |
| M3 | Метки исхода NaN, а не 0, при пропущенном источнике | найди `astype(int)` / `astype(float)` на условиях в `analysis.py` |
| M4 | Survey: вес самой малой подвыборки (`WTDRD1` для диеты), domain-анализ | `metrics.json → survey_weighted.weight`, `n_design` > `n` |
| M5 | CI ΔAUC включает выборочную неопределённость test | `metrics.json → blocks_ci_method` |
| M6 | Оговорки к интерпретации: VIF нутриентов, размер блоков, мета-анализ описательный | поиск «VIF», «описатель» в `report.html` |
| M7 | Числа вне отчёта (README, notebook, дек) совпадают с `metrics.json` | grep старых значений n / AUC |

Формат `review/manual_review.md`:

```markdown
# Ручная проверка — <дата>
- [ ] M2: analysis.py:925 — `_TOTINDA == 9` кодируется как «неактивен»; должно быть NaN
- [x] M4: survey_weighted.weight = WTDRD1, n_design 9254 > n 4082
```

`- [ ]` — открытая находка, `- [x]` — проверено/закрыто. Каждая открытая
находка — с путём и цитатой. Статусы рубрики вручную не меняй.

## Выход: `review/report.json`

```json
{
  "rubric": "practice-v1",
  "checker_version": 4,
  "checked_at": "ISO-8601",
  "artifacts": {"works/w1-hab/out/metrics.json": "ok"},
  "criteria": [
    {
      "id": "cleaning",
      "status": "ok",
      "weight": 0.15,
      "evidence": ["n до/после сходится по шагам: 9254 → 4082 за 12 шагов"],
      "gap": [],
      "checks": [{"check": "…", "status": "ok", "evidence": "…"}],
      "blockers": []
    }
  ],
  "summary": {"weighted_compliance": 1.0, "blockers": 0, "status": "ok"},
  "blockers": [],
  "forbidden_issues": [],
  "manual_review": {"file": "review/manual_review.md", "open": 0, "closed": 7},
  "not_automated": ["…"],
  "note": "Оценку выставляет человек; здесь только соответствие рубрике."
}
```

`weighted_compliance = Σ weight × score(status)`, где `ok=1`,
`partial=0.5`, `missing=0`. Это не оценка за практику.

## Границы

- Не меняй `out/`, `report/`, `data/`, `notebook.ipynb`.
- Не запускай модель заново, если артефакты уже есть.
- Не скрывай blockers и не смягчай формулировки.
- Не сравнивай числа «на глаз»: бери их из JSON/CSV.

## CHANGELOG

- v5 (2026-11-30): процедура ручной проверки M1–M7 с пробами; ручные
  находки — в `review/manual_review.md` (не затираются checker.py); пример
  JSON приведён к фактическому формату v4.

- v4 (2026-11-30): документ приведён к коду `checker.py` v4 (раньше часть
  заявленных проверок в коде не выполнялась); разделены автоматические и
  ручные проверки.

- v3 (2026-11-30): проверка чисел отчёта против metrics/factors, train-only
  `ci_scope`, H1–H3, PAQ/BPXDI cleaning, новые артефакты (harmonisation,
  figures, notebook_run, freeze).
- v2 (2026-11-29): явные `gap` для partial/missing и цитата в evidence.
- v1 (2026-11-24): первый вариант проверки по `practice-v1.json`.
