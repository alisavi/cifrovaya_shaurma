# -*- coding: utf-8 -*-
"""Build the final 9-slide defense deck from the official MIPT template."""

from __future__ import annotations

from pathlib import Path
import shutil

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEMPLATE = HERE / "template.pptx"
OUT = HERE / "Привычки_и_здоровье_защита.pptx"
FIG = ROOT / "out" / "figures" / "blocks_importance.png"

NAVY = RGBColor(0x00, 0x20, 0x60)
INK = RGBColor(0x1F, 0x1F, 0x1F)
GREEN = RGBColor(0x00, 0xB0, 0x50)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)


def no_bullet(p):
    pPr = p._p.get_or_add_pPr()
    for tag in ("a:buChar", "a:buAutoNum", "a:buBlip", "a:buNone"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    pPr.insert_element_before(
        OxmlElement("a:buNone"), "a:tabLst", "a:defRPr", "a:extLst"
    )


def set_text(shape, lines, size=16, font="Arial", bold=False, color=INK,
             align=PP_ALIGN.LEFT, space_after=4, bullets=True):
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        p.space_before = Pt(0)
        p.line_spacing = 1.0
        if not bullets:
            no_bullet(p)
        r = p.add_run()
        r.text = line
        if size is not None:
            r.font.size = Pt(size)
        if font:
            r.font.name = font
        r.font.bold = bold
        r.font.color.rgb = color


def callout(shape, big, lines, big_size=30, small_size=12, color=NAVY):
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    p.space_after = Pt(0)
    p.space_before = Pt(0)
    p.line_spacing = 1.0
    no_bullet(p)
    r = p.add_run()
    r.text = big
    r.font.size = Pt(big_size)
    r.font.bold = True
    r.font.name = "Arial"
    r.font.color.rgb = color
    for line in lines:
        p = tf.add_paragraph()
        p.alignment = PP_ALIGN.CENTER
        p.space_after = Pt(0)
        p.space_before = Pt(0)
        p.line_spacing = 1.0
        no_bullet(p)
        r = p.add_run()
        r.text = line
        r.font.size = Pt(small_size)
        r.font.name = "Arial"
        r.font.color.rgb = color


def shape_with(slide, needle):
    for sh in slide.shapes:
        if sh.has_text_frame and needle in sh.text:
            return sh
    raise KeyError(needle)


def remove(shape):
    el = shape._element
    el.getparent().remove(el)


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


prs = Presentation(TEMPLATE)
slides = prs.slides

# ------------------------------------------------------------------ slide 1
s = slides[0]
shapes = list(s.shapes)
set_text(shapes[0], ["Привычки и здоровье:", "что связано с ожирением?"], size=28,
         bold=True, color=NAVY, align=PP_ALIGN.CENTER, space_after=2)
set_text(shapes[1], ["Шайбал Экрам · Алиса Викторова · Павел Комов"], size=15,
         color=NAVY, align=PP_ALIGN.LEFT)
set_text(shapes[2], ["Цифровая кафедра МФТИ · HAB-01", "Москва, 2026"], size=13,
         color=INK, align=PP_ALIGN.LEFT)
callout(shapes[3], "HAB-01", ["анализ привычек", "и здоровья", "NHANES · 3 984"], big_size=24)
notes(s, "Здравствуйте. Защищаю проект «Привычки и здоровье»: оцениваем, какие блоки привычек связаны с ожирением и насколько устойчивы эти связи.")

# ------------------------------------------------------------------ slide 2
s = slides[1]
set_text(shape_with(s, "Проблема/Введение"), ["Проблема/Введение"], size=None, font=None)
body = shape_with(s, "Текст")
body.width = Inches(6.55)
set_text(body, [
    "Ожирение — многофакторное состояние: питание, сон, стресс и активность действуют одновременно.",
    "На практике неясно, какой блок привычек связан сильнее и устойчиво ли ранжирование.",
    "NHANES 2017–2018: n = 3 984, ожирение 43,3%, измеренные ИМТ/АД/пульс.",
    "BRFSS 2024 и AI4FoodDB — независимые внешние проверки.",
    "Вопрос: какие связи устойчивы, а какие — артефакт выборки?",
], size=16, color=INK, space_after=8)
shape_with(s, "1 Ссылка")
set_text(shape_with(s, "1 Ссылка"),
         ["github.com/alisavi/cifrovaya_shaurma · report/report.html"], size=10,
         color=NAVY, font="Arial")
callout(shape_with(s, "Напишите 1–2 тезиса"), "43,3%", ["ожирения", "1 726 событий"], big_size=28, small_size=11)
notes(s, "Проблема не в отдельной привычке, а в сравнении четырёх блоков. Нужны не лозунги, а направление, сила и устойчивость связи.")

# ------------------------------------------------------------------ slide 3
s = slides[2]
title3 = shape_with(s, "Цели и задачи")
body3 = shape_with(s, "Текст")
set_text(title3, ["Цели и задачи"], size=None, font=None)
set_text(body3, [
    "Цель: оценить направление, силу и устойчивость связи четырёх блоков привычек с ожирением.",
    "Задачи:",
    "1. Собрать паспорт, очистку и четыре блока признаков.",
    "2. Сравнить baseline → логистическую регрессию → permutation importance.",
    "3. Дать OR, 95% CI и проверить устойчивость по seed/подвыборкам.",
    "4. Сверить с традиционным анализом и внешними массивами.",
    "5. Выделить описательные когорты привычек.",
    "Практическая значимость: карта гипотез для профилактики, не рекомендация.",
], size=13.5, color=INK, space_after=4)
body3.width = Inches(6.6)
callout(shape_with(s, "Обозначьте цель одной"), "H1–H3", ["питание сильнее?", "PHQ-9 > 1?", "активность воспроизводится?"], big_size=22, small_size=10.5)
notes(s, "Цель одна: сравнить блоки честно, с интервалами. Задачи — от паспорта до устойчивости и внешних проверок.")

# ------------------------------------------------------------------ slide 4
s = slides[3]
title4 = shape_with(s, "Подход / Инструменты")
body4 = shape_with(s, "Текст")
set_text(title4, ["Подход / Инструменты / Методы"], size=None, font=None)
set_text(body4, [
    "Данные: NHANES 2017–2018 — primary; BRFSS 2024 и AI4FoodDB — external.",
    "Методы: complete-case; 75/25; 5-fold CV; логистическая регрессия; permutation importance; bootstrap 1000; Taylor survey; KMeans; Fisher-z.",
    "Инструменты: Python, pandas, scikit-learn, statsmodels, matplotlib; pytest; Git.",
    "Роли: analyst — данные/паспорт; ML-A — модель/отчёты; ML-B — CI/устойчивость; LLM-агенты — executor/checker.",
    "AI-навыки: executor (паспорт→очистка→ML→отчёт), checker (рубрика, evidence, gap).",
], size=12.5, color=INK, space_after=6)
body4.width = Inches(6.6)
title4.width = Inches(6.6)
callout(shape_with(s, "Обозначьте 2–3 ключевых"), "ПОЧЕМУ", ["наблюдательные данные", "→ ассоциации,", "CI и устойчивость"], big_size=20, small_size=10)
notes(s, "Выбор методов объясняется дизайном: наблюдательные данные требуют CI, устойчивости и внешних проверок. Роли разделены, агенты выполняют executor/checker.")

# ------------------------------------------------------------------ slide 5
s = slides[4]
title5 = shape_with(s, "Основная часть (слайд")
body5 = shape_with(s, "Текст")
set_text(title5, ["Основная часть: данные → модель"], size=None, font=None)
set_text(body5, [
    "Подготовка: 9 254 → 4 120 → 3 984; 18 признаков, 4 блока + контроль.",
    "Baseline 0.500 → логит: AUC 0.667 (0.632–0.699), CV 0.661 ± 0.034.",
    "ΔAUC блоков: питание 0.041 (0.022–0.060), сон 0.020, активность 0.016, стресс 0.001 (CI включает 0).",
    "Питание — точечно сильнее, но CI пересекаются: ранг не устойчив.",
    "Калибровка: ECE 0.024, slope 0.93.",
    "Survey-веса: NHANES 43,3% → 43,7% (WTMEC2YR); BRFSS 34,6% → 34,0% (_LLCPWT).",
], size=14, color=INK, space_after=7)
body5.width = Inches(6.5)
title5.width = Inches(6.3)
callout(shape_with(s, "Опишите основные этапы"), "0.667", ["AUC test", "3 984", "участника"], big_size=26, small_size=10.5)
notes(s, "Полный путь: очистка, baseline, логистическая модель. AUC 0.667 — умеренная дискриминация; этого достаточно для сравнения блоков, но не для индивидуального прогноза.")

# ------------------------------------------------------------------ slide 6
s = slides[5]
set_text(shape_with(s, "Код"), ["Код"], size=None, font=None)
set_text(shape_with(s, "Код"), [
    "pipe = build_pipeline(num, cat, SEED)",
    "pipe.fit(Xtr, ytr)",
    "p_model = pipe.predict_proba(Xte)[:, 1]",
    "",
    "perm = EncodedPermutation(pipe, Xte, yte)",
    "blocks = block_indices(perm.names, block_map)",
    "block_imp = {",
    "    b: perm.drop(cols, N_PERM, rng)",
    "    for b, cols in blocks.items()",
    "}",
], size=11, font="Courier New", color=NAVY, space_after=0, bullets=False)
exps = [sh for sh in s.shapes if sh.has_text_frame and sh.text.strip() == "Пояснение"]
for sh, txt in zip(exps, [
    "Pipeline fit только на train: scaler + one-hot без утечки.",
    "Permutation на test: 1 000 повторов, падение ROC AUC.",
    "95% CI — перцентили; блоки сравниваем по ΔAUC.",
]):
    set_text(sh, [txt], size=12, color=NAVY, align=PP_ALIGN.CENTER)
notes(s, "Ключевой код: pipeline обучается только на train, permutation importance считается на test. Это защищает от утечки и даёт интервалы.")

# ------------------------------------------------------------------ slide 7
s = slides[6]
set_text(shape_with(s, "Объект/график"), ["Объект/график"], size=None, font=None)
# remove the placeholder and put the real chart in the same area
for sh in list(s.shapes):
    if sh.has_text_frame and "Объект/график" in sh.text:
        remove(sh)
    if sh.has_text_frame and sh.text.strip() == "Пояснение":
        pass
pic = s.shapes.add_picture(str(FIG), Inches(1.80), Inches(2.02), width=Inches(6.8))
cap = s.shapes.add_textbox(Inches(1.80), Inches(6.55), Inches(6.8), Inches(0.4))
set_text(cap, ["NHANES 2017–2018 · test n = 996 · ΔAUC, 95% CI"], size=10, color=NAVY)
exps = [sh for sh in s.shapes if sh.has_text_frame and sh.text.strip() == "Пояснение"]
for sh, (big, small) in zip(exps, [
    ("0.041", "питание\n(0.022–0.060)"),
    ("0.020", "сон\n(0.007–0.034)"),
    ("0.001", "стресс\nCI включает 0"),
]):
    callout(sh, big, small.split("\n"), big_size=24, small_size=11)
notes(s, "Точечно лидирует питание, но интервалы питания, сна и активности пересекаются. Стресс неотличим от нуля. Поэтому ранг блоков не объявляем.")

# ------------------------------------------------------------------ slide 8
s = slides[7]
set_text(shape_with(s, "Основная часть"), ["Основная часть: когорты и мета-анализ"], size=None, font=None)
shape_with(s, "Основная часть").width = Inches(10.2)
texts = [sh for sh in s.shapes if sh.has_text_frame and sh.text.strip() == "Текст"]
set_text(texts[0], ["Когорты привычек: k=4; ожирение 39–56%;", "ARI 0.98 seed / 0.90 subsample."], size=13, color=NAVY)
set_text(texts[1], ["Мета-анализ активности: fixed r=-0.12,", "random r=-0.08 (CI включает 0), I²=95%."], size=13, color=NAVY)
codes = [sh for sh in s.shapes if sh.has_text_frame and sh.text.strip() == "Код"]
set_text(codes[0], [
    "cl = run_clusters(df, k=4)",
    "st = cl['summary']['stability']",
    "print(st['ari_seed_mean'],",
    "      st['ari_subsample_min'])",
], size=10, font="Courier New", color=NAVY, bullets=False)
set_text(codes[1], [
    "meta = fisher_meta(activity_rows)",
    "print(meta['random'], meta['i2'])",
], size=10, font="Courier New", color=NAVY, bullets=False)
exps = [sh for sh in s.shapes if sh.has_text_frame and sh.text.strip() == "Пояснение"]
for sh, txt in zip(exps, [
    "Когорты описательные, не диагноз.",
    "Высокий I²: общий эффект неоднороден.",
]):
    set_text(sh, [txt], size=12, color=NAVY, align=PP_ALIGN.CENTER)
for sh in list(s.shapes):
    if sh.has_text_frame and sh.text.strip().startswith("Тайминг"):
        remove(sh)
notes(s, "Кластеры устойчивы: ARI 0.98 по seed'ам и 0.90 по подвыборкам. Мета-анализ показывает согласованное направление, но высокую неоднородность — pooled-оценку читаем осторожно.")

# ------------------------------------------------------------------ slide 9
s = slides[8]
title9 = shape_with(s, "Заключение (выводы)")
body9 = shape_with(s, "Текст")
set_text(title9, ["Заключение (выводы)"], size=None, font=None)
set_text(body9, [
    "Гипотезы: H1 не подтверждена (CI пересекаются); H2 не подтверждена (PHQ-9 1.09, CI 1.00–1.19); H3 частично (OR<1 во всех, CI<1 только в BRFSS).",
    "Находки: питание — первый кандидат; высокий стресс + малоподвижность — 56% ожирения; 4 когорты устойчивы (ARI 0.98/0.90).",
    "Ограничения: наблюдательные данные, self-report, no causality; BRFSS PSU ограничен.",
    "Токен-экономика: ≈818k input / 138k output / 118k reasoning; 32,4 млн cache-read; $0; одна модель OpenCode/DeepSeek — сравнение провайдеров не проводилось.",
    "Практика: полезно — паспорт/хеши, CI, устойчивость; лишнее — повторная генерация HTML; добавить — продольный дизайн.",
    "Чему научились: проверять паспорт и хеши, разделять train/test, не путать ассоциацию с причинностью.",
], size=11.5, color=INK, space_after=4)
body9.width = Inches(5.8)
title9.width = Inches(6.0)
callout(shape_with(s, "Сделайте 2–3 ключевых"), "Связь ≠ причинность", ["Результат — карта гипотез,", "а не рекомендация."], big_size=18, small_size=12)
notes(s, "Главный вывод: связи устойчивы по направлению, но ранг блоков не доказан. Работа даёт карту гипотез и честные ограничения.")

prs.save(OUT)
print("saved", OUT, "slides", len(prs.slides))
