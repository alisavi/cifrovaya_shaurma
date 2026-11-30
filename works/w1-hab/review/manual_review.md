# Ручная проверка — 2026-11-30

Процедура: `.opencode/skills/checker/SKILL.md` → «Ручная проверка», пробы M1–M7.
`- [ ]` — открыто, `- [x]` — проверено/закрыто.

- [x] M1: критерии H1/H3 ужесточены после аудита и помечены в отчёте —
  report.html: «Исходный критерий «CI не пересекаются» заменён…», «Исходный
  критерий «совпадение знака» ужесточён…»; вердикты вычисляются из чисел
  (`analysis.py: hypothesis_verdicts`).
- [x] M2: специальные коды по кодбуку — `clean_replace` только для
  `DMDEDUC2`, `SMQ020`, `RIDRETH1`, `SLQ050`, `SLQ120` (не `SLD012`);
  BRFSS `MENTHLTH` 77/99 → NaN, `_TOTINDA` ∉ {1, 2} → NaN (analysis.py,
  `external_brfss`). Замечание: `RIDRETH1` кодов отказа не имеет — вызов
  безвреден.
- [x] M3: метки исхода при пропуске — NHANES и BRFSS уже NaN; **найдено и
  исправлено**: AI4FoodDB `obesity = (bmi >= 30).astype(int)` превращал
  пропуск ИМТ в «нет ожирения». Сейчас затронуто 0 из 95 строк модели, числа
  не меняются; исправлено на `.astype(float).where(bmi.notna())`.
- [x] M4: survey — `survey_weighted.weight = WTDRD1`, `n = 4082`,
  `n_design = 9254` (domain-анализ по полному дизайну).
- [x] M5: `metrics.json → blocks_ci_method`: «95% CI = percentile over
  bootstrap resamples of test rows, each permuted».
- [x] M6: оговорки — report.html: «VIF калорий на train = 22.0…»; блоки разного
  размера в вердикте H1; мета-анализ — `meta.note`: «Результат — описательный».
- [x] M7: числа вне отчёта — README (корневой и рабочий), notebook (ячейки 23,
  44) и дек сверены с `metrics.json` после перезапуска; округления ΔAUC сна
  исправлены (0.018 / −0.003–0.035).
