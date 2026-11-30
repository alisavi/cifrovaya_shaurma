#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Checker for the w1-hab practice.

Reads shared/rubric/practice-v1.json, inspects works/w1-hab/ and writes
works/w1-hab/review/report.json with technical statuses (ok / partial / missing).

It deliberately does NOT assign a human grade: weighted_compliance is only the
share of rubric criteria that are technically satisfied.

v4: checks correctness of the artifacts, not only their presence:
* cleaning steps add up, special codes did not leak into activity minutes;
* BMI is not a feature; train/test rows do not overlap; KT-2 freeze hashes;
* every factor's direction agrees with its CI; canonical CI is train-only;
* report numbers (n, events, AUC, ΔAUC, key ORs) match metrics/factors;
* H1-H3 verdicts present; no NaN/None in report text;
* causal wording is searched by word stems in every report, README and the
  notebook's markdown, with negated phrases allowed.

Usage: python shared/checker.py [--root PATH]   (default: repository root)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Habit-block features whose OR the report must quote (canonical table).
KEY_FACTORS = ["log_pota", "log_prot", "phq_mean", "log_mvpa", "sed"]
# Upper bound for moderate-equivalent activity minutes/week: vigorous minutes
# count double and a week has 10 080 minutes.
MAX_MVPA_MIN_WEEK = 2 * 10080
# Columns that would leak the target if used as features.
TARGET_LEAK = {"BMXBMI", "bmi", "bmi_kg_m2", "_BMI5", "BMXWT", "BMXWAIST", "obesity", "obese"}

CAUSAL_PATTERNS = [
    r"вызыва\w*",
    r"влия(?:ет|ют|ть|ние|ния|нию|нием|нии)\b",
    r"приводит\s+к",
    r"приводят\s+к",
    r"\bcauses?\b",
    r"\bcaused\s+by\b",
]
NEGATION = re.compile(r"(?:\bне|\bнельзя|\bбез|\bnot|\bno)\s*(?:\S+\s+){0,2}$", re.I)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_lf(path: Path) -> str:
    """Hash with CRLF normalised to LF (git autocrlf on Windows rewrites CSVs)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_csv(path: Path):
    if not path.exists():
        return [], []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader), reader.fieldnames or []


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?is)<img[^>]*>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text)


def fnum(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def int_forms(n) -> list[str]:
    """4082 -> ['4082', '4 082', '4 082', '4,082', '4 082']."""
    n = int(n)
    s = f"{n:,}"
    return list({str(n), s, s.replace(",", " "), s.replace(",", " "), s.replace(",", " ")})


def num_forms(x, nd) -> list[str]:
    s = f"{x:.{nd}f}"
    return [s, s.replace(".", ",")]


def quote(text: str, needle: str, width: int = 70) -> str:
    i = text.find(needle)
    if i < 0:
        return ""
    a, b = max(0, i - width // 2), min(len(text), i + len(needle) + width // 2)
    return "«…" + text[a:b].strip() + "…»"


def add(checks, name, status, evidence):
    """status: True/False or 'ok'/'partial'/'missing'."""
    if isinstance(status, bool):
        status = "ok" if status else "missing"
    checks.append({"check": name, "status": status, "evidence": evidence})
    return status == "ok"


def causal_hits(text: str) -> list[str]:
    hits = []
    for pat in CAUSAL_PATTERNS:
        for m in re.finditer(pat, text, re.I):
            before = text[max(0, m.start() - 40): m.start()]
            if NEGATION.search(before):
                continue
            hits.append(text[max(0, m.start() - 30): m.end() + 30].strip())
    return hits


def notebook_markdown(path: Path) -> str:
    nb = load_json(path) or {}
    return "\n".join(
        "".join(c.get("source", []))
        for c in nb.get("cells", [])
        if c.get("cell_type") == "markdown"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=ROOT)
    root = ap.parse_args().root.resolve()
    rubric_path = root / "shared" / "rubric" / "practice-v1.json"
    work = root / "works" / "w1-hab"
    review = work / "review"
    review.mkdir(parents=True, exist_ok=True)

    rubric = load_json(rubric_path)
    if not rubric:
        out = {
            "rubric": "practice-v1",
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "artifacts": {},
            "criteria": [],
            "summary": {"weighted_compliance": 0.0, "blockers": 1, "status": "missing"},
            "blockers": [{"id": "rubric_missing", "evidence": "shared/rubric/practice-v1.json"}],
            "note": "Рубрика не найдена; критерии не выдумывались.",
        }
        (review / "report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1

    def artifact_status(rel: str) -> str:
        p = root / rel
        return "ok" if p.is_file() and p.stat().st_size > 0 else "missing"

    artifacts = {rel: artifact_status(rel) for rel in rubric.get("required_artifacts", [])}

    passport = (work / "data" / "PASSPORT.md").read_text(encoding="utf-8") if (work / "data" / "PASSPORT.md").exists() else ""
    report_html = (work / "report" / "report.html").read_text(encoding="utf-8") if (work / "report" / "report.html").exists() else ""
    report_text = strip_html(report_html)
    eng_html = (work / "report" / "report_engineer.html").read_text(encoding="utf-8") if (work / "report" / "report_engineer.html").exists() else ""
    metrics = load_json(work / "out" / "metrics.json") or {}
    feature_map = load_json(work / "out" / "feature_map.json") or {}
    contract = load_json(work / "handover" / "contract.json") or {}
    freeze = load_json(work / "data" / "processed" / "nhanes_freeze.json") or {}
    spec = (work / "spec.md").read_text(encoding="utf-8").lower() if (work / "spec.md").exists() else ""
    factor_rows, factor_cols = read_csv(work / "out" / "factors.csv")
    dataset_rows, dataset_cols = read_csv(work / "handover" / "model_dataset.csv")

    sample = metrics.get("sample", {})
    cleaning = metrics.get("cleaning", {})
    model = metrics.get("model", {})
    logistic = model.get("logistic", {})
    split = metrics.get("split", {})
    results = {}

    # ------------------------------------------------------------------
    # 1. Passport (blocker)
    # ------------------------------------------------------------------
    checks = []
    url = re.search(r"https?://\S+|doi\.org\S*|10\.\d{4,9}/\S+", passport)
    add(checks, "ссылка на источник", bool(url), quote(passport, url.group(0)) if url else "URL/DOI не найден")
    lic = re.search(r"(?i)public domain|cc[ -]?by[\w .-]*|лицензи\w*|license", passport)
    add(checks, "лицензия", bool(lic), quote(passport, lic.group(0)) if lic else "лицензия не найдена")
    hash_rows = re.findall(r"\|\s*`([^`]+)`\s*\|\s*[\d,\s]+\|\s*`([0-9a-fA-F]{64})`\s*\|", passport)
    checked = matched = 0
    for rel, digest in hash_rows:
        p = work / rel
        if p.is_file():
            checked += 1
            matched += sha256_file(p) == digest.lower()
    hash_ok = checked > 0 and checked == matched
    add(checks, "sha256 указан", len(hash_rows) > 0, f"{len(hash_rows)} хешей в data/PASSPORT.md")
    add(checks, "фактический хеш совпадает", hash_ok,
        f"проверено файлов: {checked}, совпало: {matched}" + ("" if checked else " (сырых данных нет на диске)"))
    results["passport"] = checks

    # ------------------------------------------------------------------
    # 2. Structure
    # ------------------------------------------------------------------
    checks = []
    spec_ok = all(k in spec for k in ["вопрос", "метод", "границ"]) and ("данные" in spec or "источник" in spec)
    add(checks, "spec.md: вопрос, данные, метод, границы", spec_ok, "works/w1-hab/spec.md")
    missing_dirs = [d for d in ["data/raw", "out", "report", "review"] if not (work / d).is_dir()]
    add(checks, "data/raw, out, report, review", not missing_dirs, "каталоги на месте" if not missing_dirs else "нет: " + ", ".join(missing_dirs))
    fetch_ok = (work / "data" / "fetch.sh").exists() or (work / "data" / "fetch.py").exists()
    add(checks, "скрипт загрузки данных", fetch_ok, "data/fetch.py" if fetch_ok else "не найден")
    optional = ["out/harmonisation.csv", "out/notebook_run.json", "data/processed/nhanes_freeze.json",
                "notebook.ipynb", "review/llm_report_review.md"]
    absent = [o for o in optional if not (work / o).exists()]
    figs = list((work / "out" / "figures").glob("*.png"))
    if not figs:
        absent.append("out/figures/*.png")
    add(checks, "заявленные доп. артефакты", "ok" if not absent else "partial",
        f"на месте; рисунков: {len(figs)}" if not absent else "нет: " + ", ".join(absent))
    results["structure"] = checks

    # ------------------------------------------------------------------
    # 3. Features
    # ------------------------------------------------------------------
    checks = []
    blocks = feature_map.get("blocks", {}) if isinstance(feature_map, dict) else {}
    need = ["питание", "сон", "стресс", "активность"]
    present = [b for b in need if blocks.get(b)]
    add(checks, "четыре блока различены", len(present) == 4,
        "блоки: " + ", ".join(f"{b} ({len(blocks[b])})" for b in present) if present else "feature_map.json отсутствует или неполон")
    columns = {item.get("column") for items in blocks.values() for item in items} if blocks else set()
    add(checks, "таблица соответствия колонок блокам", bool(columns), f"out/feature_map.json: {len(columns)} колонок")
    target = feature_map.get("target", {}) if isinstance(feature_map, dict) else {}
    add(checks, "целевая переменная определена", bool(target.get("name")) and bool(target.get("definition")),
        f"{target.get('name')}: {target.get('definition')}")
    feats = set(contract.get("features", [])) | columns
    leak = sorted(feats & TARGET_LEAK)
    add(checks, "ИМТ/цель не входит в признаки", not leak and bool(feats),
        f"признаков: {len(feats)}; утечки нет" if not leak else "в признаках: " + ", ".join(leak))
    results["features"] = checks

    # ------------------------------------------------------------------
    # 4. Cleaning (blocker)
    # ------------------------------------------------------------------
    checks = []
    steps = cleaning.get("steps", [])
    dtypes = cleaning.get("dtypes", {})
    add(checks, "приведены типы", bool(dtypes) and all(dtypes.values()), f"dtypes для {len(dtypes)} признаков")
    add(checks, "учтены пропуски", "missing_pct" in cleaning, f"missing_pct: {len(cleaning.get('missing_pct', []))} переменных с пропусками")
    dup = sample.get("duplicates")
    add(checks, "дубликаты проверены и зафиксированы", isinstance(dup, int) and sample.get("duplicates_model") == 0,
        f"duplicates={dup}, в модели={sample.get('duplicates_model')}")
    rules = cleaning.get("outlier_rules", [])
    rules_ok = bool(rules) and all(r.get("rule") and isinstance(r.get("removed"), int) for r in rules)
    add(checks, "выбросы с правилами", rules_ok, f"правил: {len(rules)}")
    # Missing values must not be counted (or silently dropped) as outliers:
    # each rule has to report how many missing values it kept.
    sep_ok = bool(rules) and all("missing_kept" in r for r in rules)
    add(checks, "пропуски не считаются выбросами", sep_ok,
        "каждое правило фиксирует missing_kept" if sep_ok else "в outlier_rules нет missing_kept — пропуски могли удаляться как выбросы")
    imputation = str(cleaning.get("imputation", "")).lower()
    stated = imputation.replace("no mean/median filling", "").replace("no mean", "")
    no_mean = ("none" in imputation or "complete-case" in imputation) and not re.search(r"(mean|median)", stated)
    add(checks, "средним не заполняли", no_mean, cleaning.get("imputation", "не указано"))
    chain_ok, chain_msg = bool(steps), "шагов нет"
    for prev, cur in zip(steps, steps[1:]):
        if prev["n"] - cur["removed"] != cur["n"]:
            chain_ok, chain_msg = False, f"шаг «{cur['step']}»: {prev['n']} − {cur['removed']} ≠ {cur['n']}"
            break
    else:
        if steps:
            chain_msg = f"{steps[0]['n']} → {steps[-1]['n']} за {len(steps)} шагов"
            if steps[-1]["n"] != sample.get("n_model"):
                chain_ok, chain_msg = False, f"последний шаг {steps[-1]['n']} ≠ n_model {sample.get('n_model')}"
    add(checks, "n до/после сходится по шагам", chain_ok, chain_msg)
    if dataset_rows and "log_mvpa" in dataset_cols:
        vals = [fnum(r["log_mvpa"]) for r in dataset_rows]
        mx = max(v for v in vals if v is not None)
        minutes = math.expm1(mx)
        add(checks, "коды отказа не попали в минуты активности", minutes <= MAX_MVPA_MIN_WEEK,
            f"max MVPA = {minutes:,.0f} мин/нед (предел {MAX_MVPA_MIN_WEEK:,})")
    else:
        add(checks, "коды отказа не попали в минуты активности", "partial", "handover/model_dataset.csv без log_mvpa — не проверено")
    results["cleaning"] = checks

    # ------------------------------------------------------------------
    # 5. Modeling
    # ------------------------------------------------------------------
    checks = []
    baseline = model.get("baseline", {})
    add(checks, "константный baseline", bool(baseline) and abs(float(baseline.get("roc_auc", 0)) - 0.5) < 1e-9,
        f"baseline AUC={baseline.get('roc_auc')}")
    add(checks, "логистическая регрессия, test AUC и CV", bool(logistic.get("roc_auc")) and bool(model.get("cv_auc")),
        f"test AUC={logistic.get('roc_auc')}, CI={logistic.get('auc_ci')}, CV={model.get('cv_mean')}")
    if dataset_rows and "split" in dataset_cols:
        tr = {r["SEQN"] for r in dataset_rows if r["split"] == "train"}
        te = {r["SEQN"] for r in dataset_rows if r["split"] == "test"}
        overlap = tr & te
        sizes_ok = len(tr) == split.get("n_train") and len(te) == split.get("n_test")
        add(checks, "train/test не пересекаются и совпадают с split", not overlap and sizes_ok,
            f"train {len(tr)}, test {len(te)}, пересечение {len(overlap)}; metrics.split {split.get('n_train')}/{split.get('n_test')}")
    else:
        add(checks, "train/test не пересекаются и совпадают с split", "partial", "нет handover/model_dataset.csv со split")
    perm_ok = bool(factor_rows) and {"perm_importance", "perm_ci_low", "perm_ci_high"} <= set(factor_cols) \
        and any((fnum(r.get("perm_importance")) or 0) != 0 for r in factor_rows) and bool(metrics.get("blocks"))
    add(checks, "permutation importance с CI", perm_ok, f"блоков: {len(metrics.get('blocks', []))}; ΔAUC + CI в factors.csv")
    add(checks, "метрики и random_state", bool(metrics.get("seed")) and bool(logistic), f"seed={metrics.get('seed')}")
    results["modeling"] = checks

    # ------------------------------------------------------------------
    # 6. Factors
    # ------------------------------------------------------------------
    checks = []
    add(checks, "направление по каждому фактору", bool(factor_rows) and all(r.get("direction") for r in factor_rows),
        f"строк: {len(factor_rows)}")
    add(checks, "мера силы", bool(factor_rows) and all(r.get("strength") for r in factor_rows), "strength по |coef|")
    bad_ci = [r.get("factor") for r in factor_rows
              if None in (fnum(r.get("ci_low")), fnum(r.get("ci_high")), fnum(r.get("or_per_sd")))
              or not fnum(r["ci_low"]) <= fnum(r["or_per_sd"]) <= fnum(r["ci_high"])]
    add(checks, "95% CI заполнен и содержит OR", bool(factor_rows) and not bad_ci,
        "все строки" if not bad_ci else "нарушено: " + ", ".join(bad_ci[:5]))
    mismatch = []
    for r in factor_rows:
        lo, hi = fnum(r.get("ci_low")), fnum(r.get("ci_high"))
        if lo is None or hi is None:
            continue
        expected = "positive" if lo > 1 else "negative" if hi < 1 else "unclear"
        if r.get("direction") != expected:
            mismatch.append(f"{r.get('factor')}: {r.get('direction')} при CI {lo:.2f}–{hi:.2f}")
    add(checks, "direction согласован с CI (неинформативные не выданы за значимые)", bool(factor_rows) and not mismatch,
        f"{sum(r.get('direction') == 'unclear' for r in factor_rows)} unclear из {len(factor_rows)}; противоречий нет"
        if not mismatch else "; ".join(mismatch[:5]))
    if "ci_scope" in factor_cols:
        scopes = {r.get("ci_scope", "") for r in factor_rows}
        n_vals = {r.get("n") for r in factor_rows}
        train_ok = all("train" in s for s in scopes) and n_vals == {str(split.get("n_train"))}
        add(checks, "канонический CI — train-only", train_ok, f"ci_scope={sorted(scopes)}; n={sorted(n_vals)}; n_train={split.get('n_train')}")
    else:
        add(checks, "канонический CI — train-only", "partial", "нет колонки ci_scope")
    results["factors"] = checks

    # ------------------------------------------------------------------
    # 7. Report
    # ------------------------------------------------------------------
    checks = []
    add(checks, "report.html существует", report_html.lstrip().lower().startswith("<!doctype html") or "<html" in report_html.lower(),
        f"{len(report_html)} байт")
    add(checks, "секция «Традиционный способ»", "традиционный способ" in report_text.lower(), quote(report_text, "Традиционный способ"))
    missing_nums = []
    if sample.get("n_model") is not None and not any(f in report_text for f in int_forms(sample["n_model"])):
        missing_nums.append(f"n_model {sample['n_model']}")
    if sample.get("events") is not None and not any(f in report_text for f in int_forms(sample["events"])):
        missing_nums.append(f"events {sample['events']}")
    if logistic.get("roc_auc") is not None and not any(f in report_text for f in num_forms(logistic["roc_auc"], 3)):
        missing_nums.append(f"AUC {logistic['roc_auc']:.3f}")
    for b in metrics.get("blocks", []):
        if b.get("block") == "контроль":
            continue
        forms = num_forms(b["importance"], 4) + num_forms(b["importance"], 3)
        if not any(f in report_text for f in forms):
            missing_nums.append(f"ΔAUC {b['block']} {b['importance']:.4f}")
    for feat in KEY_FACTORS:
        row = next((r for r in factor_rows if r.get("feature") == feat and not r.get("level")), None)
        if row and not any(f in report_text for f in num_forms(float(row["or_per_sd"]), 2)):
            missing_nums.append(f"OR {feat} {float(row['or_per_sd']):.2f}")
    add(checks, "числа отчёта согласованы с metrics.json / factors.csv", not missing_nums,
        "n, события, AUC, ΔAUC блоков, OR ключевых факторов найдены" if not missing_nums else "не найдено в отчёте: " + "; ".join(missing_nums))
    verdicts = {h: bool(re.search(rf"{h}\s*[—–-]\s*(не\s+)?(формально\s+)?(подтвержден|частично|не\s+подтвержден)", report_text, re.I))
                for h in ("H1", "H2", "H3")}
    add(checks, "явные вердикты H1–H3", all(verdicts.values()),
        "найдены: " + ", ".join(h for h, ok in verdicts.items() if ok) if any(verdicts.values()) else "вердиктов нет")
    junk = sorted(set(re.findall(r"\b(?:NaN|nan|None|null|undefined)\b", report_text)))
    add(checks, "нет NaN/None в тексте", not junk, "чисто" if not junk else "найдено: " + ", ".join(junk))
    results["report"] = checks

    # ------------------------------------------------------------------
    # 8. Causality (blocker) + forbidden phrases
    # ------------------------------------------------------------------
    checks = []
    sources = {
        "report/report.html": report_text,
        "report/report_engineer.html": strip_html(eng_html),
        "README.md": (work / "README.md").read_text(encoding="utf-8") if (work / "README.md").exists() else "",
        "../../README.md": (root / "README.md").read_text(encoding="utf-8") if (root / "README.md").exists() else "",
        "notebook.ipynb (markdown)": notebook_markdown(work / "notebook.ipynb"),
    }
    forbidden_hits = []
    for name, text in sources.items():
        forbidden_hits += [f"{name}: «{h}»" for h in causal_hits(text)]
    add(checks, "нет причинных формулировок", not forbidden_hits,
        f"проверено источников: {sum(bool(t) for t in sources.values())}; находок нет" if not forbidden_hits else "; ".join(forbidden_hits[:5]))
    low = report_text.lower()
    add(checks, "выводы как гипотезы/ассоциации", "ассоциац" in low or "гипотез" in low, quote(report_text, "ассоциац") or quote(report_text, "гипотез"))
    lim = [k for k in ("конфаундер", "обратн", "самоотч", "complete-case") if k in low]
    add(checks, "ограничения наблюдательных данных", len(lim) >= 3, "упомянуто: " + ", ".join(lim))
    results["causality"] = checks

    # ------------------------------------------------------------------
    # 9. Reproducibility
    # ------------------------------------------------------------------
    checks = []
    add(checks, "seed", bool(metrics.get("seed")), f"seed={metrics.get('seed')}")
    versions = metrics.get("versions", {})
    add(checks, "версии библиотек", len(versions) >= 3, ", ".join(f"{k} {v}" for k, v in versions.items()))
    add(checks, "скрипт загрузки данных", fetch_ok, "data/fetch.py")
    fz = freeze.get("files", {})
    if fz:
        bad = []
        for name, info in fz.items():
            p = work / "handover" / name
            if not p.exists() or (sha256_file(p) != info["sha256"] and sha256_lf(p) != info["sha256"]):
                bad.append(name)
        add(checks, "KT-2 freeze: sha256 handover совпадает", not bad,
            f"{len(fz)} файлов совпали (с учётом CRLF)" if not bad else "не совпало: " + ", ".join(bad))
    else:
        add(checks, "KT-2 freeze: sha256 handover совпадает", "partial", "нет data/processed/nhanes_freeze.json")
    results["reproducibility"] = checks

    # ------------------------------------------------------------------
    # Audit skills (shared/run_audits.py) folded into the rubric criteria.
    # Absent -> not counted (run them!); stale (older than metrics.json) ->
    # partial; hard error -> missing; warnings -> ok, and listed in
    # pending_decisions until review/decisions.json records a human decision.
    # ------------------------------------------------------------------
    audit_map = {
        "data_quality.json": ("cleaning", "аудит качества данных (data-quality-audit)"),
        "leakage.json": ("modeling", "аудит утечек (leakage-audit)"),
        "claims.json": ("causality", "формулировки и вердикты H1–H3 (claims-guard)"),
        "parity.json": ("report", "числа во всех документах (report-parity)"),
    }
    metrics_time = str(metrics.get("generated_at", ""))
    audits_summary = {}
    # Human decisions on audit warnings: review/decisions.json. A decision
    # counts only with a reason, a person and a date — the checker never
    # accepts a warning on its own.
    decisions_raw = (load_json(review / "decisions.json") or {}).get("decisions", [])
    decided = {
        (d.get("skill"), d.get("check"))
        for d in decisions_raw
        if d.get("decision") in {"accept", "accepted"} and d.get("reason") and d.get("by") and d.get("date")
    }
    incomplete_decisions = [d for d in decisions_raw if (d.get("skill"), d.get("check")) not in decided]
    pending_decisions = []
    for fname, (crit_id, label) in audit_map.items():
        data = load_json(review / fname)
        if not data:
            audits_summary[fname] = "not run"
            continue
        summary = data.get("summary", {})
        st = summary.get("status")
        when = str(data.get("generated_at", ""))
        audits_summary[fname] = st
        if metrics_time and when and when < metrics_time:
            add(results[crit_id], label, "partial",
                f"устарел: {fname} от {when}, metrics.json от {metrics_time} — перезапустите shared/run_audits.py")
            continue
        if st == "error":
            bad = [c.get("id") for c in data.get("checks", []) if c.get("status") == "error"]
            bad += [h.get("id") for h in data.get("hypotheses", []) if h.get("status") == "error"]
            bad += [f.get("id") for f in data.get("facts", []) if f.get("status") == "error"]
            if data.get("causal_claims"):
                bad.append(f"causal_claims={len(data['causal_claims'])}")
            add(results[crit_id], label, False, f"{fname}: errors={summary.get('errors')}: {', '.join(map(str, bad[:6]))}")
        else:
            warn = [c.get("id") for c in data.get("checks", []) if c.get("status") == "warning"]
            skill = data.get("skill", fname)
            accepted = [w for w in warn if (skill, w) in decided]
            pending = [w for w in warn if (skill, w) not in decided]
            pending_decisions += [{"skill": skill, "check": w} for w in pending]
            note = ""
            if accepted:
                note += "; предупреждения приняты (review/decisions.json): " + ", ".join(accepted)
            if pending:
                note += "; ждут решения человека: " + ", ".join(pending)
            add(results[crit_id], label, True, f"{fname}: {st}{note}")

    # ------------------------------------------------------------------
    # Assemble report
    # ------------------------------------------------------------------
    score = {"ok": 1.0, "partial": 0.5, "missing": 0.0}
    criteria_out, blockers = [], []
    weighted = 0.0
    for crit in rubric.get("criteria", []):
        cid = crit["id"]
        sub = results.get(cid, [])
        n_ok = sum(c["status"] == "ok" for c in sub)
        n_missing = sum(c["status"] == "missing" for c in sub)
        status = "ok" if sub and n_ok == len(sub) else ("missing" if n_missing == len(sub) else "partial")
        is_blocker = bool(crit.get("blocker")) and status != "ok"
        if is_blocker:
            blockers.append({"id": cid, "status": status, "missing": [c["check"] for c in sub if c["status"] != "ok"]})
        weighted += float(crit.get("weight", 0)) * score[status]
        criteria_out.append({
            "id": cid,
            "title": crit.get("title", ""),
            "status": status,
            "weight": crit.get("weight", 0),
            "evidence": [f"{c['check']}: {c['evidence']}" for c in sub],
            "gap": [f"{c['check']}: {c['evidence']}" for c in sub if c["status"] != "ok"],
            "checks": sub,
            "blockers": [cid] if is_blocker else [],
        })

    forbidden_issues = list(forbidden_hits)
    if not no_mean:
        forbidden_issues.append("imputation=mean/median")
    if not hash_ok:
        forbidden_issues.append("sha256_mismatch_or_missing")
    if not all(v == "ok" for v in artifacts.values()):
        forbidden_issues.append("required_artifact_missing")
    manual_path = review / "manual_review.md"
    manual = {"file": "review/manual_review.md", "open": None, "closed": None}
    if manual_path.exists():
        mtext = manual_path.read_text(encoding="utf-8")
        manual["open"] = len(re.findall(r"^\s*-\s*\[ \]", mtext, re.M))
        manual["closed"] = len(re.findall(r"^\s*-\s*\[[xX]\]", mtext, re.M))
        manual["open_items"] = [l.strip()[6:] for l in mtext.splitlines() if re.match(r"^\s*-\s*\[ \]", l)]
    overall = "ok" if weighted >= rubric.get("scoring", {}).get("pass_threshold", 0.8) and not blockers else ("partial" if weighted > 0 else "missing")
    out = {
        "rubric": rubric.get("id", "practice-v1"),
        "checker_version": 5,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artifacts": artifacts,
        "criteria": criteria_out,
        "summary": {"weighted_compliance": round(weighted, 4), "blockers": len(blockers), "status": overall},
        "blockers": blockers,
        "forbidden_issues": forbidden_issues,
        "manual_review": manual,
        "audits": audits_summary,
        "pending_decisions": pending_decisions,
        "incomplete_decisions": incomplete_decisions,
        "not_automated": [
            "достаточно ли строг критерий гипотезы (напр. совпадение знака при CI, включающем 1)",
            "корректность кодировок в исходном коде очистки, кроме проверяемых по выходам",
            "уместность метода и интерпретации — проверяет человек",
        ],
        "note": "Оценку выставляет человек; здесь только соответствие рубрике. "
        "weighted_compliance — техническая доля выполненных критериев.",
    }
    (review / "report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"checker: weighted_compliance={weighted:.4f}, blockers={len(blockers)}, status={overall}")
    print("  audits           " + ", ".join(f"{k.split('.')[0]}={v}" for k, v in audits_summary.items()))
    if pending_decisions:
        print("  decisions        ждут решения: " + ", ".join(f"{d['skill']}/{d['check']}" for d in pending_decisions)
              + "  → review/decisions.json")
    if incomplete_decisions:
        print(f"  decisions        неполных записей (нужны reason, by, date): {len(incomplete_decisions)}")
    if manual["open"] is None:
        print("  manual review    не выполнена (нет review/manual_review.md)")
    else:
        print(f"  manual review    открыто {manual['open']}, закрыто {manual['closed']}")
    for c in criteria_out:
        print(f"  {c['id']:16s} {c['status']}")
        for g in c["gap"]:
            print(f"      - {g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
