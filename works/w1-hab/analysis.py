#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
w1-hab: Habits & Health — factor association analysis.

Primary sample : NHANES 2017-2018 (measured BMI/BP/pulse, 24-h diet recall,
                 sleep, depressive symptoms as a stress proxy, activity).
Replication    : BRFSS 2024 (self-reported stress, activity, BMI).
External check : AI4FoodDB (DASS-21 stress, sleep, IPAQ, anthropometry).

The analysis is observational: it estimates associations, not causal effects.
Run:  python analysis.py
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import sparse
from scipy.spatial import ConvexHull
from scipy.stats import chi2_contingency, norm, spearmanr
from sklearn.base import clone
from sklearn.calibration import calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    f1_score,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from eda import build_eda
from clusters import run_clusters
from meta import fisher_meta
from survey import design_ci, design_cov_logit, weighted_prevalence
from ml_a.config import N_BOOT, N_PERM, SEED, TEST_SIZE
from ml_a.handover import write_handover
from ml_a.pipeline import (
    EncodedPermutation,
    block_indices,
    build_pipeline,
    build_preprocessor,
    split_data,
)
from ml_b.integration import (
    build_mlb_metrics,
    build_report_section,
    canonical_factor_table,
    write_canonical_factors,
)

warnings.filterwarnings("ignore", category=UserWarning)

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "out"
REPORT = ROOT / "report"
REVIEW = ROOT / "review"
FIG_DIR = OUT / "figures"
for p in (OUT, REPORT, REVIEW, FIG_DIR):
    p.mkdir(parents=True, exist_ok=True)

FAST = os.environ.get("W1_HAB_FAST") == "1"
N_BOOT_EFF = 50 if FAST else N_BOOT
N_PERM_EFF = 100 if FAST else N_PERM

TARGET_DEF = "BMI >= 30 кг/м² (ожирение, измеренный рост и вес)"

RAW_LABELS = {
    "log_kcal": ("Калории", "питание", "лог(ккал/день)"),
    "log_prot": ("Белок", "питание", "лог(г/день)"),
    "log_fat": ("Жиры", "питание", "лог(г/день)"),
    "log_carb": ("Углеводы", "питание", "лог(г/день)"),
    "log_fiber": ("Клетчатка", "питание", "лог(г/день)"),
    "log_pota": ("Калий (овощи/фрукты)", "питание", "лог(мг/день)"),
    "log_water": ("Вода (всего)", "питание", "лог(г/день)"),
    "SLD012": ("Длительность сна", "сон", "ч/ночь"),
    "SLQ120": ("Плохое восстановление сна", "сон", "0–4, больше = хуже"),
    "SLQ050": ("Диагноз нарушения сна", "сон", "да/нет"),
    "phq_mean": ("Стресс (PHQ-9, прокси)", "стресс", "средний балл 0–3"),
    "log_mvpa": ("MVPA", "активность", "лог(мин/нед)"),
    "sed": ("Сидячее время", "активность", "мин/день"),
    "RIDAGEYR": ("Возраст", "контроль", "лет"),
    "RIAGENDR": ("Пол", "контроль", "категория"),
    "RIDRETH1": ("Раса/этничность", "контроль", "категория"),
    "DMDEDUC2": ("Образование", "контроль", "категория"),
    "SMQ020": ("Курение (100 сигарет за жизнь)", "контроль", "да/нет"),
}

LEVEL_LABELS = {
    "RIAGENDR": {"2.0": "женский (vs мужской)"},
    "RIDRETH1": {
        "2.0": "другая латиноамериканская (vs мексикано-американская)",
        "3.0": "белые неиспаноязычные (vs мексикано-американская)",
        "4.0": "чёрные неиспаноязычные (vs мексикано-американская)",
        "5.0": "другая раса (vs мексикано-американская)",
    },
    "DMDEDUC2": {
        "2.0": "9–11 класс (vs <9 класса)",
        "3.0": "среднее/GED (vs <9 класса)",
        "4.0": "неполное высшее (vs <9 класса)",
        "5.0": "высшее (vs <9 класса)",
    },
    "SMQ020": {"2.0": "никогда не курил (vs курил)"},
    "SLQ050": {"2.0": "нет диагноза нарушения сна (vs есть)"},
}

HARMONISATION = [
    {
        "role": "Питание",
        "nhanes": "DR1TKCAL, белки, жиры, углеводы, клетчатка, калий, вода (24-ч recall)",
        "brfss": "нет",
        "ai4": "DS2 water_ml, daily_meals, alcohol; DS3 — фото и метки, без граммов",
        "comparable": "частично: NHANES — граммы, AI4 — вода/частота; макронутриенты не сопоставимы",
    },
    {
        "role": "Сон",
        "nhanes": "SLD012 (ч), SLQ120, SLQ050",
        "brfss": "нет SLEPTIM1 в кодбуке 2024",
        "ai4": "DS2 sleep_weekdays/weekend, insomnia, somnolence; DS8 Oviedo",
        "comparable": "частично: длительность и симптомы есть, шкалы разные",
    },
    {
        "role": "Стресс",
        "nhanes": "PHQ-9: среднее доступных пунктов (0–3)",
        "brfss": "MENTHLTH: дней плохого психического здоровья",
        "ai4": "DS2 stress/anxiety/depression; DS9 DASS-21",
        "comparable": "концептуально да, но шкалы и пороги разные",
    },
    {
        "role": "Активность",
        "nhanes": "MVPA (мин/нед), PAD680 (сидячее время)",
        "brfss": "_TOTINDA (бинарно)",
        "ai4": "DS2 exercise; DS7 IPAQ total MET",
        "comparable": "частично: бинарно/минуты/MET — разные шкалы",
    },
    {
        "role": "Ожирение",
        "nhanes": "BMXBMI — измеренный",
        "brfss": "_BMI5 — самоотчёт",
        "ai4": "DS1 bmi_kg_m2 — измеренный",
        "comparable": "да, с поправкой на самоотчёт в BRFSS",
    },
    {
        "role": "АД / пульс",
        "nhanes": "BPXSY/BPXDI/BPXPLS — измеренные",
        "brfss": "нет",
        "ai4": "DS6 vital_signs — измеренные",
        "comparable": "только NHANES и AI4",
    },
]


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------

def read_xpt(name: str) -> pd.DataFrame:
    df = pd.read_sas(RAW / "nhanes" / f"{name}.xpt", format="xport")
    num = df.select_dtypes(include=[np.number])
    # pandas decodes an IBM zero (all-zero bytes) as ~5.4e-79, while true SAS
    # missing values arrive as NaN. Restore the zeros; keep NaN as missing.
    df[num.columns] = num.mask(num.abs() < 1e-70, 0.0)
    return df


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def paq_parts() -> dict[str, tuple[str, str, str]]:
    """PAQ_J activity domains: (yes/no flag, days per week, minutes per day)."""
    return {
        "vig": ("PAQ605", "PAQ610", "PAD615"),
        "mod": ("PAQ620", "PAQ625", "PAD630"),
        "vigr": ("PAQ650", "PAQ655", "PAD660"),
        "modr": ("PAQ665", "PAQ670", "PAD675"),
    }


def activity_minutes(paq: pd.DataFrame, flag: str, days: str, minutes: str) -> pd.Series:
    """Minutes/week for one PAQ domain with NHANES special codes as missing.

    flag: 1 = yes, 2 = no, 7/9 = refused/don't know -> missing.
    days: 1-7; 77/99 -> missing. minutes: 10-1440; 7777/9999 -> missing.
    "No" means 0 minutes; "yes" with a refused day or minute count is missing,
    not zero and not 99 x 9999.
    """
    f = paq[flag]
    d = paq[days].where(paq[days].between(1, 7))
    m = paq[minutes].where(paq[minutes].between(0, 1440))
    out = pd.Series(np.nan, index=paq.index)
    out[f == 2] = 0.0
    yes = f == 1
    out[yes] = d[yes] * m[yes]
    return out


def clean_replace(df: pd.DataFrame, col: str, bad=(7, 9)) -> None:
    if col in df:
        df[col] = df[col].where(~df[col].isin(bad))


def nfmt(x) -> str:
    """Integer with a thin-space thousands separator: 2988 -> '2 988'."""
    return f"{int(x):,}".replace(",", " ")


def fmt(x, nd=2):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"{x:.{nd}f}"


# ---------------------------------------------------------------------------
# NHANES primary sample
# ---------------------------------------------------------------------------

def prepare_nhanes():
    demo = read_xpt("DEMO_J")
    bmx = read_xpt("BMX_J")
    bpx = read_xpt("BPX_J")
    dr = read_xpt("DR1TOT_J")
    slq = read_xpt("SLQ_J")
    paq = read_xpt("PAQ_J")
    dpq = read_xpt("DPQ_J")
    bpq = read_xpt("BPQ_J")
    smq = read_xpt("SMQ_J")

    df = demo[
        [
            "SEQN",
            "RIAGENDR",
            "RIDAGEYR",
            "RIDRETH1",
            "DMDEDUC2",
            "RIDEXPRG",
            "WTMEC2YR",
            "WTINT2YR",
            "SDMVSTRA",
            "SDMVPSU",
        ]
    ].merge(bmx[["SEQN", "BMXBMI"]], on="SEQN", how="left")

    bpx["SBP"] = bpx[["BPXSY1", "BPXSY2", "BPXSY3"]].mean(axis=1)
    # A diastolic reading of 0 mmHg is a measurement artefact (Korotkoff sounds
    # heard down to zero), not a value: drop it before averaging the readings.
    dia = bpx[["BPXDI1", "BPXDI2", "BPXDI3"]]
    bpx["DBP"] = dia.where(dia > 0).mean(axis=1)
    df = df.merge(bpx[["SEQN", "SBP", "DBP", "BPXPLS"]], on="SEQN", how="left")

    df = df.merge(
        dr[
            [
                "SEQN",
                "DR1DRSTZ",
                "WTDRD1",
                "DR1TKCAL",
                "DR1TPROT",
                "DR1TTFAT",
                "DR1TCARB",
                "DR1TFIBE",
                "DR1TPOTA",
                "DR1TMOIS",
            ]
        ],
        on="SEQN",
        how="left",
    )
    df = df.merge(slq[["SEQN", "SLD012", "SLQ120", "SLQ050"]], on="SEQN", how="left")

    # Physical activity: work + recreational, moderate-equivalent minutes/week
    for name, minutes in paq_parts().items():
        paq[name] = activity_minutes(paq, *minutes)
    paq["mvpa"] = 2 * (paq["vig"] + paq["vigr"]) + (paq["mod"] + paq["modr"])
    paq["sed"] = paq["PAD680"].where(paq["PAD680"] < 1440)
    df = df.merge(paq[["SEQN", "mvpa", "sed"]], on="SEQN", how="left")

    # Stress proxy: mean of available PHQ-9 items (0-3). Not a stress scale,
    # but an emotional-distress measure with better coverage than the full sum.
    items = [f"DPQ0{i}0" for i in range(1, 10)]
    vals = dpq[items].where(dpq[items].isin([0, 1, 2, 3]))
    dpq["phq_mean"] = vals.mean(axis=1, skipna=True)
    df = df.merge(dpq[["SEQN", "phq_mean"]], on="SEQN", how="left")

    df = df.merge(bpq[["SEQN", "BPQ050A"]], on="SEQN", how="left")
    df = df.merge(smq[["SEQN", "SMQ020"]], on="SEQN", how="left")

    duplicates_raw = int(df["SEQN"].duplicated().sum())
    # Full design frame (every DEMO_J participant) for domain estimation:
    # variance must be computed over all PSUs, not only the analytic subset.
    design = df[["SEQN", "SDMVSTRA", "SDMVPSU", "WTDRD1", "WTMEC2YR"]].copy()

    # outcomes: missing source -> missing label (never a silent 0)
    def label(cond, known):
        return cond.astype(float).where(known)

    bp_known = df["SBP"].notna() & df["DBP"].notna()
    on_meds = df["BPQ050A"] == 1
    df["obesity"] = label(df["BMXBMI"] >= 30, df["BMXBMI"].notna())
    df["hypertension"] = label(
        (df["SBP"] >= 130) | (df["DBP"] >= 80) | on_meds, bp_known | on_meds
    )
    df["hypertension_140_90"] = label(
        (df["SBP"] >= 140) | (df["DBP"] >= 90) | on_meds, bp_known | on_meds
    )
    df["high_pulse"] = label(df["BPXPLS"] > 90, df["BPXPLS"].notna())
    df["high_pulse_80"] = label(df["BPXPLS"] >= 80, df["BPXPLS"].notna())
    df["sleep_disorder"] = label(df["SLQ050"] == 1, df["SLQ050"].isin([1, 2]))

    steps = []
    n0 = len(df)
    steps.append({"step": "исходный файл (все возрасты)", "n": n0, "removed": 0})

    d = df[df["RIDAGEYR"].between(20, 79)].copy()
    steps.append({"step": "возраст 20–79", "n": len(d), "removed": n0 - len(d)})

    before = len(d)
    d = d[d["RIDEXPRG"].ne(1)]
    steps.append({"step": "исключены беременные", "n": len(d), "removed": before - len(d)})

    before = len(d)
    d = d[d["DR1DRSTZ"].eq(1)]
    steps.append({"step": "надёжный 24-ч дневник питания", "n": len(d), "removed": before - len(d)})

    outlier_rules = [
        ("BMXBMI", 10, 70, "ИМТ 10–70"),
        ("SBP", 60, 250, "систолическое 60–250"),
        ("DBP", 30, 150, "диастолическое 30–150"),
        ("BPXPLS", 30, 200, "пульс 30–200"),
        ("SLD012", 0, 16, "сон 0–16 ч"),
        ("DR1TKCAL", 400, 6000, "калории 400–6000"),
    ]
    # The target must be measured; this is a missing-data step, not an outlier.
    before = len(d)
    d = d[d["BMXBMI"].notna()]
    steps.append({"step": "нет измеренного ИМТ (целевая)", "n": len(d), "removed": before - len(d)})

    # Outlier rules remove only out-of-range values. Missing values are kept
    # here (a missing BP must not drop someone from the obesity model) and are
    # handled by the complete-case step only if the column is a model feature.
    outliers = []
    for col, lo, hi, rule in outlier_rules:
        before = len(d)
        missing_kept = int(d[col].isna().sum())
        d = d[d[col].isna() | d[col].between(lo, hi)]
        outliers.append(
            {
                "variable": col,
                "rule": rule,
                "removed": before - len(d),
                "missing_kept": missing_kept,
            }
        )
        steps.append({"step": f"{rule}", "n": len(d), "removed": before - len(d)})

    d = d.copy()
    d["fiber_density"] = d["DR1TFIBE"] / np.maximum(d["DR1TKCAL"], 1) * 1000
    for src, dst in [
        ("DR1TKCAL", "log_kcal"),
        ("DR1TPROT", "log_prot"),
        ("DR1TTFAT", "log_fat"),
        ("DR1TCARB", "log_carb"),
        ("DR1TFIBE", "log_fiber"),
        ("DR1TPOTA", "log_pota"),
        ("DR1TMOIS", "log_water"),
        ("mvpa", "log_mvpa"),
    ]:
        d[dst] = np.log1p(d[src])

    clean_replace(d, "DMDEDUC2")
    clean_replace(d, "SMQ020")
    clean_replace(d, "RIDRETH1")
    clean_replace(d, "SLQ050")
    clean_replace(d, "SLQ120")

    features = [
        "log_kcal",
        "log_prot",
        "log_fat",
        "log_carb",
        "log_fiber",
        "log_pota",
        "log_water",
        "SLD012",
        "SLQ120",
        "SLQ050",
        "phq_mean",
        "log_mvpa",
        "sed",
        "RIDAGEYR",
        "RIAGENDR",
        "RIDRETH1",
        "DMDEDUC2",
        "SMQ020",
    ]
    cat = ["RIAGENDR", "RIDRETH1", "DMDEDUC2", "SMQ020", "SLQ050"]
    num = [c for c in features if c not in cat]

    before = len(d)
    cc = d.dropna(subset=features + ["obesity"]).copy()
    duplicates_model = int(cc["SEQN"].duplicated().sum())
    steps.append({"step": "complete-case по модели", "n": len(cc), "removed": before - len(cc)})

    # missingness before complete-case
    miss = (
        d[features + ["obesity"]]
        .isna()
        .mean()
        .mul(100)
        .round(1)
        .sort_values(ascending=False)
    )
    missing_table = [
        {"variable": k, "missing_pct": float(v)} for k, v in miss.items() if v > 0
    ]

    block_map = {}
    for f in features:
        block_map[f] = RAW_LABELS[f][1]

    return {
        "clean": d,
        "model": cc,
        "steps": steps,
        "outliers": outliers,
        "missing": missing_table,
        "features": features,
        "num": num,
        "cat": cat,
        "block_map": block_map,
        "dtypes": {f: str(d[f].dtype) for f in features},
        "n_raw": n0,
        "duplicates": duplicates_raw,
        "duplicates_model": duplicates_model,
        "design": design,
    }


# ---------------------------------------------------------------------------
# Primary model
# ---------------------------------------------------------------------------

def or_from_2x2(a, b, c, d):
    """OR for exposed vs unexposed; a/c events, b/d non-events."""
    if min(a, b, c, d) == 0:
        return np.nan, np.nan, np.nan
    orv = (a * d) / (b * c)
    se = np.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    return orv, np.exp(np.log(orv) - 1.96 * se), np.exp(np.log(orv) + 1.96 * se)


def auc_ci(y_true, p, n_boot=None, seed=SEED):
    """Percentile bootstrap CI for test ROC AUC."""
    n_boot = N_BOOT_EFF if n_boot is None else n_boot
    rng = np.random.default_rng(seed)
    vals = []
    y_true = np.asarray(y_true)
    p = np.asarray(p)
    for _ in range(n_boot):
        idx = rng.integers(0, len(y_true), len(y_true))
        if len(np.unique(y_true[idx])) < 2:
            continue
        vals.append(roc_auc_score(y_true[idx], p[idx]))
    if not vals:
        return [float("nan"), float("nan")]
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return [float(lo), float(hi)]


def calibration_stats(y_true, p, n_bins=10):
    """Calibration slope, intercept and expected calibration error."""
    y_true = np.asarray(y_true, dtype=float)
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    logit = np.log(p / (1 - p)).reshape(-1, 1)
    lr = LogisticRegression(penalty=None, max_iter=1000).fit(logit, y_true)
    slope = float(lr.coef_[0, 0])
    intercept = float(lr.intercept_[0])
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bin_id = np.clip(np.digitize(p, edges) - 1, 0, n_bins - 1)
    ece = 0.0
    for b in range(n_bins):
        m = bin_id == b
        if m.any():
            ece += (m.sum() / len(p)) * abs(p[m].mean() - y_true[m].mean())
    prob_true, prob_pred = calibration_curve(
        y_true, p, n_bins=n_bins, strategy="quantile"
    )
    return {
        "slope": slope,
        "intercept": intercept,
        "ece": float(ece),
        "curve": {
            "prob_true": [float(x) for x in prob_true],
            "prob_pred": [float(x) for x in prob_pred],
        },
    }


def paired_block_differences(perm, blocks, lead, repeats, rng) -> dict:
    """Paired bootstrap of ΔAUC(lead) − ΔAUC(other) on the same test resample.

    A direct test of H1: overlap of two marginal CIs is a conservative and
    indirect criterion; the paired difference uses one resample per draw.
    """
    n = len(perm.X)
    others = [b for b in blocks if b not in (lead, "контроль")]
    draws = {b: [] for b in others}
    while len(draws[others[0]]) < repeats:
        rows = rng.integers(0, n, n)
        if len(np.unique(perm.y[rows])) < 2:
            continue
        state = rng.integers(0, 2**32 - 1)
        lead_drop = perm._permuted_drop(rows, blocks[lead], np.random.default_rng(state))
        for b in others:
            other = perm._permuted_drop(rows, blocks[b], np.random.default_rng(state))
            draws[b].append(lead_drop - other)
    out = {}
    for b, vals in draws.items():
        vals = np.asarray(vals)
        out[b] = {
            "diff_mean": float(vals.mean()),
            "ci_low": float(np.percentile(vals, 2.5)),
            "ci_high": float(np.percentile(vals, 97.5)),
            "share_positive": float((vals > 0).mean()),
            "n_columns_lead": int(len(blocks[lead])),
            "n_columns_other": int(len(blocks[b])),
        }
    return out


def variance_inflation(X: pd.DataFrame, num) -> dict:
    """VIF of standardised numeric features on train (collinearity check)."""
    Z = X[list(num)].astype(float)
    Z = (Z - Z.mean()) / Z.std(ddof=0)
    out = {}
    for c in Z.columns:
        others = Z.drop(columns=c).to_numpy()
        target = Z[c].to_numpy()
        A_ = np.column_stack([np.ones(len(Z)), others])
        beta, *_ = np.linalg.lstsq(A_, target, rcond=None)
        resid = target - A_ @ beta
        r2 = 1 - resid.var() / target.var()
        out[c] = float(1 / max(1e-12, 1 - r2))
    return out


def weighted_sensitivity(df: pd.DataFrame, design: pd.DataFrame) -> dict:
    """Design-based survey estimate for key NHANES factors (domain analysis).

    The model uses the day-1 dietary recall, so the correct weight is the
    dietary day-1 weight WTDRD1 (the weight of the smallest subsample used),
    not the MEC weight. The analytic sample is treated as a *domain* of the
    full DEMO_J design: rows outside it keep their strata/PSU with weight 0,
    so the Taylor variance and design df are computed over all PSUs instead
    of over a subset.
    """
    d = df[df["WTDRD1"] > 0].copy()
    w = d["WTDRD1"].astype(float)
    w = w / w.mean()  # normalize for numerical stability; point estimates unchanged
    num = [
        "log_kcal", "log_prot", "log_fat", "log_carb", "log_fiber",
        "log_pota", "log_water", "SLD012", "SLQ120", "phq_mean",
        "log_mvpa", "sed", "RIDAGEYR",
    ]
    for c in num:
        d[c] = (d[c] - d[c].mean()) / d[c].std(ddof=0)
    formula = (
        "obesity ~ log_kcal + log_prot + log_fat + log_carb + log_fiber + "
        "log_pota + log_water + SLD012 + SLQ120 + C(SLQ050) + phq_mean + "
        "log_mvpa + sed + RIDAGEYR + C(RIAGENDR) + C(RIDRETH1) + "
        "C(DMDEDUC2) + C(SMQ020)"
    )
    m = smf.glm(
        formula, data=d, family=sm.families.Binomial(), freq_weights=w
    ).fit(disp=0)

    # Expand to the full design: out-of-domain rows get weight 0 (zero score
    # and zero Hessian contribution) but keep their stratum/PSU.
    full = design[["SEQN", "SDMVSTRA", "SDMVPSU"]].reset_index(drop=True)
    pos = pd.Series(np.arange(len(full)), index=full["SEQN"])
    at = pos.loc[d["SEQN"].to_numpy()].to_numpy()
    k = m.model.exog.shape[1]
    X_full = np.zeros((len(full), k))
    y_full = np.zeros(len(full))
    p_full = np.zeros(len(full))
    w_full = np.zeros(len(full))
    X_full[at] = m.model.exog
    y_full[at] = m.model.endog
    p_full[at] = np.asarray(m.fittedvalues)
    w_full[at] = w.to_numpy()
    strata = full["SDMVSTRA"].to_numpy()
    psu = full["SDMVPSU"].to_numpy()
    cov, df_design = design_cov_logit(X_full, y_full, p_full, w_full, strata, psu)
    lo, hi = design_ci(m.params.to_numpy(), cov, df_design)
    names = list(m.model.exog_names)
    keys = [
        "log_pota",
        "log_fiber",
        "log_prot",
        "log_kcal",
        "SLD012",
        "phq_mean",
        "log_mvpa",
        "sed",
    ]
    terms = {}
    for f in keys:
        if f not in names:
            continue
        i = names.index(f)
        terms[f] = {
            "or": float(np.exp(m.params.iloc[i])),
            "ci_low": float(np.exp(lo[i])),
            "ci_high": float(np.exp(hi[i])),
        }
    domain = np.zeros(len(full), dtype=bool)
    domain[at] = True
    prev = weighted_prevalence(y_full, w_full, strata, psu, domain=domain)
    return {
        "n": int(len(d)),
        "weight": "WTDRD1",
        "n_design": int(len(full)),
        "prevalence_unweighted": float(d["obesity"].mean()),
        "prevalence_weighted": float(prev["estimate"]),
        "prevalence_ci": [float(prev["ci_low"]), float(prev["ci_high"])],
        "df_design": int(df_design),
        "terms": terms,
        "note": (
            "WTDRD1 (вес 24-ч дневника дня 1 — самой малой подвыборки, которую "
            "использует модель); страты SDMVSTRA и PSU SDMVPSU; domain-анализ: "
            "строки вне аналитической выборки остаются в дизайне с весом 0; "
            "Taylor linearization, t-CI с df = PSU − страты. Это design-based "
            "оценка, но не полный survey-пакет."
        ),
    }


def fit_primary(prep):
    df = prep["model"]
    feats, num, cat = prep["features"], prep["num"], prep["cat"]
    X = df[feats].copy()
    y = df["obesity"].astype(int).values

    pre = build_preprocessor(num, cat)
    pipe = build_pipeline(num, cat, SEED)

    Xtr, Xte, ytr, yte = split_data(X, y, TEST_SIZE, SEED)
    base = DummyClassifier(strategy="prior").fit(Xtr, ytr)
    p_base = base.predict_proba(Xte)[:, 1]
    pipe.fit(Xtr, ytr)
    p_model = pipe.predict_proba(Xte)[:, 1]

    def metrics(yt, pp):
        pred = (pp >= 0.5).astype(int)
        return {
            "roc_auc": float(roc_auc_score(yt, pp)),
            "pr_auc": float(average_precision_score(yt, pp)),
            "accuracy": float(accuracy_score(yt, pred)),
            "balanced_accuracy": float(balanced_accuracy_score(yt, pred)),
            "log_loss": float(log_loss(yt, pp)),
            "brier": float(brier_score_loss(yt, pp)),
            "f1": float(f1_score(yt, pred, zero_division=0)),
            "precision": float(precision_score(yt, pred, zero_division=0)),
            "recall": float(recall_score(yt, pred, zero_division=0)),
        }

    cv = cross_val_score(
        Pipeline(
            [
                ("pre", clone(pre)),
                ("lr", LogisticRegression(penalty=None, max_iter=2000, random_state=SEED)),
            ]
        ),
        Xtr,
        ytr,
        cv=5,
        scoring="roc_auc",
    )

    # ---- bootstrap coefficients on the full analysis sample ----
    pre_full = clone(pre).fit(X)
    Xm = pre_full.transform(X)
    Xm = Xm.toarray() if sparse.issparse(Xm) else np.asarray(Xm)
    names = list(pre_full.get_feature_names_out())
    lr_full = LogisticRegression(penalty=None, max_iter=2000, random_state=SEED).fit(Xm, y)
    coef = lr_full.coef_[0]

    rng = np.random.default_rng(SEED)
    boot = []
    for _ in range(N_BOOT_EFF):
        idx = rng.integers(0, len(y), len(y))
        m = LogisticRegression(penalty=None, max_iter=2000, random_state=SEED).fit(Xm[idx], y[idx])
        boot.append(m.coef_[0])
    boot = np.array(boot)
    ci_low, ci_high = np.percentile(boot, [2.5, 97.5], axis=0)
    boot_se = boot.std(axis=0, ddof=1)

    # ---- permutation importance (individual encoded features + whole blocks) ----
    perm = EncodedPermutation(pipe, Xte, yte)
    idx_by_name = {name: index for index, name in enumerate(perm.names)}
    # CIs bootstrap the test rows *and* shuffle, so they include sampling
    # uncertainty of the 25% test set, not only shuffle noise.
    indiv = {
        name: perm.drop([index], N_PERM_EFF, rng, bootstrap=True)
        for name, index in idx_by_name.items()
    }
    blocks = block_indices(perm.names, prep["block_map"])
    block_imp = {
        block: perm.drop(cols, N_PERM_EFF, rng, bootstrap=True)
        for block, cols in blocks.items()
    }
    block_diff = paired_block_differences(perm, blocks, "питание", N_PERM_EFF, rng)
    vif = variance_inflation(Xtr, num)

    # ---- factor table ----
    rows = []
    for i, name in enumerate(names):
        if name.startswith("num__"):
            raw = name[5:]
            level = None
            label = RAW_LABELS[raw][0]
            unit = RAW_LABELS[raw][2]
        else:
            raw, level = name[5:].split("_", 1)
            label = LEVEL_LABELS.get(raw, {}).get(level, f"{raw}={level}")
            unit = "уровень vs референс"
        imp, ilo, ihi = indiv.get(name, (np.nan, np.nan, np.nan))
        orv = float(np.exp(coef[i]))
        lo = float(np.exp(ci_low[i]))
        hi = float(np.exp(ci_high[i]))
        if lo > 1:
            direction = "positive"
        elif hi < 1:
            direction = "negative"
        else:
            direction = "unclear"
        a = abs(float(coef[i]))
        strength = "weak" if a < 0.2 else "moderate" if a <= 0.5 else "strong"
        se = float(boot_se[i])
        pval = float(2 * norm.sf(abs(float(coef[i]) / se))) if se > 0 else float("nan")
        rows.append(
            {
                "factor": label,
                "block": prep["block_map"][raw],
                "feature": raw,
                "level": level or "",
                "unit": unit,
                "n": int(len(df)),
                "coef_std": float(coef[i]),
                "or_per_sd": orv,
                "ci_low": lo,
                "ci_high": hi,
                "direction": direction,
                "strength": strength,
                "perm_importance": imp,
                "perm_ci_low": ilo,
                "perm_ci_high": ihi,
                "p_value": pval,
            }
        )
    fdf = pd.DataFrame(rows)
    order = {"питание": 0, "сон": 1, "стресс": 2, "активность": 3, "контроль": 4}
    fdf["_order"] = fdf["block"].map(order)
    fdf = fdf.sort_values(["_order", "perm_importance"], ascending=[True, False]).drop(columns="_order")

    # ---- secondary outcomes (same features, no sleep-disorder predictor) ----
    secondary = {}
    feats2 = [f for f in feats if f != "SLQ050"]
    cat2 = [c for c in cat if c != "SLQ050"]
    num2 = [c for c in feats2 if c not in cat2]
    pre2 = ColumnTransformer(
        [
            ("num", StandardScaler(), num2),
            ("cat", OneHotEncoder(drop="first", handle_unknown="ignore"), cat2),
        ]
    )
    for out in [
        "hypertension",
        "hypertension_140_90",
        "high_pulse_80",
        "high_pulse",
        "sleep_disorder",
    ]:
        d2 = df.dropna(subset=feats2 + [out])
        if d2[out].nunique() < 2:
            continue
        X2, y2 = d2[feats2], d2[out].astype(int)
        X2tr, X2te, y2tr, y2te = train_test_split(
            X2, y2, test_size=0.25, stratify=y2, random_state=SEED
        )
        p2 = Pipeline(
            [
                ("pre", clone(pre2)),
                ("lr", LogisticRegression(penalty=None, max_iter=2000, random_state=SEED)),
            ]
        ).fit(X2tr, y2tr)
        pp2 = p2.predict_proba(X2te)[:, 1]
        secondary[out] = {
            "n": int(len(d2)),
            "event_rate": float(y2.mean()),
            "auc": float(roc_auc_score(y2te, pp2)),
        }

    fpr_b, tpr_b, _ = roc_curve(yte, p_base)
    fpr_m, tpr_m, _ = roc_curve(yte, p_model)

    base_m = metrics(yte, p_base)
    model_m = metrics(yte, p_model)
    model_m["auc_ci"] = auc_ci(yte, p_model)
    model_m["calibration"] = calibration_stats(yte, p_model)

    _r_act, _p_act = spearmanr(df["log_mvpa"], df["BMXBMI"])
    activity_bmi = {
        "r": float(_r_act),
        "n": int(len(df)),
        "p": float(_p_act),
        "measure": "log MVPA vs BMI, measured",
    }
    weighted = weighted_sensitivity(df, prep["design"])

    return {
        "df": df,
        "X": X,
        "y": y,
        "X_train": Xtr,
        "X_test": Xte,
        "y_train": ytr,
        "y_test": yte,
        "train_index": Xtr.index,
        "test_index": Xte.index,
        "n_train": int(len(Xtr)),
        "n_test": int(len(Xte)),
        "test_events": int(yte.sum()),
        "pipe": pipe,
        "encoded_names": perm.names,
        "yte": yte,
        "p_model": p_model,
        "p_base": p_base,
        "fpr_base": fpr_b,
        "tpr_base": tpr_b,
        "fpr_model": fpr_m,
        "tpr_model": tpr_m,
        "baseline": base_m,
        "model": model_m,
        "activity_bmi": activity_bmi,
        "weighted": weighted,
        "cv": [float(v) for v in cv],
        "cv_mean": float(np.mean(cv)),
        "cv_sd": float(np.std(cv, ddof=1)),
        "n_model": int(len(df)),
        "events": int(y.sum()),
        "prevalence": float(y.mean()),
        "factors": fdf,
        "indiv": indiv,
        "blocks": block_imp,
        "blocks_cols": blocks,
        "block_diff": block_diff,
        "vif": vif,
        "secondary": secondary,
        "features": feats,
    }


# ---------------------------------------------------------------------------
# Traditional (non-ML) analysis
# ---------------------------------------------------------------------------

def traditional(df, full_cv):
    d = df.copy()
    d["fiber_low"] = d["fiber_density"] <= d["fiber_density"].quantile(1 / 3)
    d["fiber_high"] = d["fiber_density"] >= d["fiber_density"].quantile(2 / 3)
    d["sleep_short"] = d["SLD012"] < 7
    d["sleep_ref"] = d["SLD012"].between(7, 9)
    d["stress_high"] = d["phq_mean"] >= 1.0
    d["activity_low"] = d["mvpa"] < 150

    def row(name, comparison, exp, ref):
        # exp / ref are boolean masks of group membership; the event is obesity.
        e = pd.Series(exp, index=d.index).fillna(False).astype(bool)
        r = pd.Series(ref, index=d.index).fillna(False).astype(bool)
        y = d["obesity"].astype(bool)
        a = int((e & y).sum())
        b = int((e & ~y).sum())
        c = int((r & y).sum())
        dd = int((r & ~y).sum())
        orv, lo, hi = or_from_2x2(a, b, c, dd)
        tab = np.array([[a, b], [c, dd]])
        try:
            p = float(chi2_contingency(tab)[1])
        except Exception:
            p = np.nan
        return {
            "factor": name,
            "comparison": comparison,
            "n_exposed": a + b,
            "prev_exposed": a / (a + b) if (a + b) else np.nan,
            "n_ref": c + dd,
            "prev_ref": c / (c + dd) if (c + dd) else np.nan,
            "or": orv,
            "ci_low": lo,
            "ci_high": hi,
            "p": p,
        }

    rows = [
        row("Питание: клетчатка", "низкая треть vs высокая треть (на 1000 ккал)", d["fiber_low"], d["fiber_high"]),
        row("Сон", "<7 ч vs 7–9 ч", d["sleep_short"], d["sleep_ref"]),
        row("Стресс", "PHQ-9 ≥1 vs <1", d["stress_high"], ~d["stress_high"]),
        row("Активность", "<150 vs ≥150 мин/нед", d["activity_low"], ~d["activity_low"]),
    ]

    score = (
        d["fiber_low"].astype(int)
        + d["sleep_short"].astype(int)
        + d["stress_high"].astype(int)
        + d["activity_low"].astype(int)
    )
    score_tab = []
    for s in range(5):
        m = score == s
        score_tab.append(
            {"score": s, "n": int(m.sum()), "obesity_pct": float(d.loc[m, "obesity"].mean() * 100)}
        )

    auc_score = float(roc_auc_score(d["obesity"], score))
    flags = d[["fiber_low", "sleep_short", "stress_high", "activity_low"]].astype(int)
    cv_flags = cross_val_score(
        LogisticRegression(penalty=None, max_iter=1000),
        flags,
        d["obesity"],
        cv=5,
        scoring="roc_auc",
    )

    return {
        "rows": rows,
        "score": score_tab,
        "auc_score": auc_score,
        "auc_flags_cv": float(np.mean(cv_flags)),
        "auc_full_cv": float(full_cv),
        "n": int(len(d)),
    }


# ---------------------------------------------------------------------------
# External checks
# ---------------------------------------------------------------------------

def cache_is_fresh(cache: Path, source: Path, meta: Path) -> bool:
    """True when the cache was built from the same source bytes."""
    if not cache.exists() or not meta.exists() or not source.exists():
        return False
    try:
        m = json.loads(meta.read_text(encoding="utf-8"))
    except Exception:
        return False
    st = source.stat()
    return (
        m.get("source_size") == st.st_size
        and m.get("source_mtime") == int(st.st_mtime)
        and m.get("cache_size") == cache.stat().st_size
    )


def prepare_brfss():
    cache = OUT / "brfss_subset.csv"
    meta = OUT / "brfss_subset.meta.json"
    p = RAW / "extracted" / "LLCP2024.XPT"
    cols = [
        "_BMI5",
        "MENTHLTH",
        "_TOTINDA",
        "_SEX",
        "_AGE80",
        "_RACE",
        "_EDUCAG",
        "_INCOMG1",
        "_SMOKER3",
        "_LLCPWT",
        "_STSTR",
        "_PSU",
    ]
    if cache_is_fresh(cache, p, meta):
        cached = pd.read_csv(cache)
        if all(c in cached.columns for c in cols):
            return cached
    parts = []
    for ch in pd.read_sas(p, format="xport", chunksize=100000):
        parts.append(ch[[c for c in cols if c in ch.columns]].copy())
    df = pd.concat(parts, ignore_index=True)
    df.to_csv(cache, index=False)
    st = p.stat()
    meta.write_text(
        json.dumps(
            {
                "source": p.relative_to(ROOT).as_posix(),
                "source_size": st.st_size,
                "source_mtime": int(st.st_mtime),
                "cache_size": cache.stat().st_size,
                "rows": int(len(df)),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return df


def external_brfss():
    df = prepare_brfss()
    d = df.copy()
    # 77/99 (refused/don't know) and 9 (DK/refused/missing) are missing, not
    # "low stress" / "inactive": keep them NaN so dropna() below removes them.
    d["stress_days"] = d["MENTHLTH"].replace({88: 0, 77: np.nan, 99: np.nan})
    d["high_stress"] = (d["stress_days"] >= 14).astype(float).where(d["stress_days"].notna())
    d["active"] = (d["_TOTINDA"] == 1).astype(float).where(d["_TOTINDA"].isin([1, 2]))
    d["obese"] = ((d["_BMI5"] >= 3000) & (d["_BMI5"] <= 6000)).astype(float)
    d.loc[~d["_BMI5"].between(1200, 6000), "obese"] = np.nan
    d["age"] = d["_AGE80"]
    d = d[
        d["age"].between(18, 80)
        & d["_RACE"].isin([1, 2, 3, 4, 5, 6, 7, 8])
        & d["_EDUCAG"].isin([1, 2, 3, 4])
        & d["_INCOMG1"].isin([1, 2, 3, 4, 5, 6, 7])
        & d["_SMOKER3"].isin([1, 2, 3, 4])
    ].dropna(subset=["obese", "high_stress", "active", "age", "_SEX"])
    d_full = d.copy()
    d = d.sample(n=min(50000, len(d)), random_state=SEED)

    bmi = d["_BMI5"] / 100
    r_act, p_act = spearmanr(d["active"], bmi)
    activity_bmi = {
        "r": float(r_act),
        "n": int(len(d)),
        "p": float(p_act),
        "measure": "active (_TOTINDA=1) vs BMI, self-report",
    }

    formula = (
        "obese ~ high_stress + active + age + C(_SEX) + C(_RACE) + "
        "C(_EDUCAG) + C(_INCOMG1) + C(_SMOKER3)"
    )
    m = smf.logit(formula, data=d).fit(disp=0)
    X = pd.get_dummies(
        d[["high_stress", "active", "age", "_SEX", "_RACE", "_EDUCAG", "_INCOMG1", "_SMOKER3"]],
        columns=["_SEX", "_RACE", "_EDUCAG", "_INCOMG1", "_SMOKER3"],
        drop_first=True,
    )
    cv = cross_val_score(
        LogisticRegression(penalty=None, max_iter=2000), X, d["obese"], cv=5, scoring="roc_auc"
    )
    out = {}
    for term in ["high_stress", "active"]:
        out[term] = {
            "or": float(np.exp(m.params[term])),
            "ci_low": float(np.exp(m.conf_int().loc[term, 0])),
            "ci_high": float(np.exp(m.conf_int().loc[term, 1])),
            "p": float(m.pvalues[term]),
        }
    w = d_full["_LLCPWT"].astype(float).fillna(0.0).clip(lower=0.0)
    w = w / w.mean()  # normalize for numerical stability
    wm = smf.logit(formula, data=d_full, freq_weights=w).fit(disp=0)
    cov, df_design = design_cov_logit(
        wm.model.exog,
        wm.model.endog,
        wm.fittedvalues,
        w.to_numpy(),
        d_full["_STSTR"].to_numpy(),
        d_full["_PSU"].to_numpy(),
    )
    lo, hi = design_ci(wm.params.to_numpy(), cov, df_design)
    names = list(wm.model.exog_names)
    weighted_terms = {}
    for term in ["high_stress", "active"]:
        i = names.index(term)
        weighted_terms[term] = {
            "or": float(np.exp(wm.params.iloc[i])),
            "ci_low": float(np.exp(lo[i])),
            "ci_high": float(np.exp(hi[i])),
        }
    prev = weighted_prevalence(
        d_full["obese"].to_numpy(),
        w.to_numpy(),
        d_full["_STSTR"].to_numpy(),
        d_full["_PSU"].to_numpy(),
    )
    weighted = {
        "n": int((w > 0).sum()),
        "prevalence_unweighted": float(d_full["obese"].mean()),
        "prevalence_weighted": float(prev["estimate"]),
        "prevalence_ci": [float(prev["ci_low"]), float(prev["ci_high"])],
        "df_design": int(df_design),
        "terms": weighted_terms,
        "note": (
            "_LLCPWT; страты _STSTR; Taylor linearization, t-CI. В публичном "
            "BRFSS _PSU = annual sequence number (уникален), поэтому дисперсия "
            "стратифицированная по записям, а не кластер-робастная."
        ),
    }
    pred = m.predict(d)
    return {
        "n": int(len(d)),
        "event_rate": float(d["obese"].mean()),
        "auc": float(roc_auc_score(d["obese"], pred)),
        "auc_cv": float(np.mean(cv)),
        "terms": out,
        "weighted": weighted,
        "activity_bmi": activity_bmi,
        "note": "BRFSS 2024 содержит стресс (дни плохого психического здоровья), "
        "активность и ИМТ; сна и макронутриентов в основном массиве нет.",
    }


def external_ai4food():
    b = RAW / "ai4food" / "extracted"
    pi = pd.read_csv(b / "participant_information.csv")
    life = pd.read_csv(b / "DS2_LifestyleHealth" / "lifestyle.csv")
    a1_full = pd.read_csv(b / "DS1_AnthropometricMeasurements" / "anthropometrics.csv")
    a1 = a1_full[a1_full["visit"] == 2]
    vit = pd.read_csv(b / "DS6_VitalSigns" / "vital_signs.csv")
    ip = pd.read_csv(b / "DS7_PhysicalActivity" / "IPAQ.csv")
    ip = ip[ip["visit"] == 2]
    sl = pd.read_csv(b / "DS8_SleepActivity" / "OviedoSleepQuestionnaire.csv")
    sl = sl[sl["visit"] == 2]
    da = pd.read_csv(b / "DS9_EmotionalState" / "DASS-21.csv")
    da = da[da["visit"] == 2]

    d = (
        pi.merge(life, on="id", how="left")
        .merge(a1[["id", "bmi_kg_m2"]], on="id", how="left")
        .merge(ip[["id", "total_met"]], on="id", how="left")
        .merge(sl[["id", "6a_hours_sleep", "total_score"]], on="id", how="left")
        .merge(da[["id", "stress_score"]], on="id", how="left")
    )
    d["sleep_hours"] = pd.to_numeric(d["6a_hours_sleep"], errors="coerce")
    # missing BMI -> missing label (dropped by complete-case), never "not obese"
    d["obesity"] = (d["bmi_kg_m2"] >= 30).astype(float).where(d["bmi_kg_m2"].notna())
    d["sex_male"] = (d["sex"] == "Male").astype(int)
    d["log_met"] = np.log1p(d["total_met"])
    d["water_l"] = d["water_ml"] / 1000
    d["sleep_disturbance"] = (
        (d["insomnia"] == 1) | (d["somnolence"] == 1)
    ).astype(int)

    _act = d[["log_met", "bmi_kg_m2"]].dropna()
    r_act, p_act = spearmanr(_act["log_met"], _act["bmi_kg_m2"])
    activity_bmi = {
        "r": float(r_act),
        "n": int(len(_act)),
        "p": float(p_act),
        "measure": "log IPAQ MET vs BMI, measured",
    }

    feats = ["stress_score", "sleep_hours", "log_met", "water_l", "age", "sex_male"]
    cc = d.dropna(subset=feats + ["obesity"]).copy()
    X = cc[feats].copy()
    for c in ["stress_score", "sleep_hours", "log_met", "water_l", "age"]:
        X[c] = (X[c] - X[c].mean()) / X[c].std(ddof=1)

    m = sm.Logit(cc["obesity"], sm.add_constant(X)).fit(disp=0)
    cv = cross_val_score(
        Pipeline(
            [
                ("sc", StandardScaler()),
                ("lr", LogisticRegression(penalty=None, max_iter=2000, random_state=SEED)),
            ]
        ),
        X,
        cc["obesity"],
        cv=5,
        scoring="roc_auc",
    )
    terms = {}
    for c in feats:
        terms[c] = {
            "or": float(np.exp(m.params[c])),
            "ci_low": float(np.exp(m.conf_int().loc[c, 0])),
            "ci_high": float(np.exp(m.conf_int().loc[c, 1])),
            "p": float(m.pvalues[c]),
        }

    v0 = vit[vit["visit"] == 0]
    v0_bmi = a1_full[a1_full["visit"] == 0]
    v0_bp = v0.dropna(
        subset=["systolic_blood_pressure_mmhg", "dyastolic_blood_pressure_mmhg"]
    )
    v0_hr = v0["heart_rate_bpm"].dropna()
    v0_labels = {
        "obesity": {
            "n": int(len(v0_bmi)),
            "event_rate": float((v0_bmi["bmi_kg_m2"] >= 30).mean()),
            "threshold": "BMI >= 30",
        },
        "hypertension": {
            "n": int(len(v0_bp)),
            "event_rate": float(
                (
                    (v0_bp["systolic_blood_pressure_mmhg"] >= 130)
                    | (v0_bp["dyastolic_blood_pressure_mmhg"] >= 80)
                ).mean()
            ),
            "threshold": "SBP >= 130 or DBP >= 80",
        },
        "high_hr": {
            "n": int(len(v0_hr)),
            "event_rate": float((v0_hr >= 80).mean()),
            "threshold": "HR >= 80",
        },
        "sleep_disturbance": {
            "n": int(len(life)),
            "event_rate": float(
                ((life["insomnia"] == 1) | (life["somnolence"] == 1)).mean()
            ),
            "threshold": "insomnia == 1 or somnolence == 1",
        },
    }
    return {
        "n": int(len(cc)),
        "event_rate": float(cc["obesity"].mean()),
        "auc_cv": float(np.mean(cv)),
        "terms": terms,
        "activity_bmi": activity_bmi,
        "v0_labels": v0_labels,
        "note": "AI4FoodDB: DS3 (питание) содержит только фото и метки, без макронутриентов; "
        "нутриционный блок в модели ограничен водой (число приёмов пищи показано описательно).",
        "sleep_disturbance": {
            "n": int(d["sleep_disturbance"].notna().sum()),
            "event_rate": float(d["sleep_disturbance"].mean()),
            "definition": "DS2 insomnia or somnolence (external secondary, not primary)",
        },
        "water_meals": {
            "water_ml_mean": float(d["water_ml"].mean()),
            "meals_mean": float(pd.to_numeric(d["daily_meals"], errors="coerce").mean()),
        },
    }


# ---------------------------------------------------------------------------
# Feature map, passport, outputs
# ---------------------------------------------------------------------------

def write_feature_map(prep):
    blocks = {}
    for f in prep["features"]:
        label, block, unit = RAW_LABELS[f]
        blocks.setdefault(block, []).append({"column": f, "label": label, "unit": unit})
    obj = {
        "target": {"name": "obesity", "definition": TARGET_DEF},
        "blocks": blocks,
        "derived": {
            "fiber_density": "DR1TFIBE / DR1TKCAL * 1000 (г клетчатки на 1000 ккал)",
            "log_*": "log1p исходной переменной",
            "phq_mean": "среднее доступных пунктов PHQ-9 (0–3), прокси стресса/дистресса",
            "mvpa": "2×минуты интенсивной + минуты умеренной активности в неделю",
        },
        "secondary_outcomes": {
            "hypertension": "secondary: САД ≥130 или ДАД ≥80 или приём гипотензивных",
            "hypertension_140_90": "sensitivity: САД ≥140 или ДАД ≥90 или приём гипотензивных",
            "high_pulse_80": "secondary: пульс ≥80",
            "high_pulse": "sensitivity: пульс >90",
            "sleep_disorder": "secondary: когда-либо диагностировано нарушение сна (SLQ050=1)",
        },
    }
    (OUT / "feature_map.json").write_text(
        json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def write_freeze(prep, primary):
    """KT-2: freeze the NHANES model dataset with a full sha256 manifest."""
    out = ROOT / "data" / "processed"
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for rel in ["handover/model_dataset.csv", "handover/test_set.csv"]:
        p = ROOT / rel
        if p.exists():
            files[p.name] = {
                "sha256": sha256_file(p),
                "bytes": int(p.stat().st_size),
            }
    payload = {
        "dataset": "NHANES 2017-2018 model dataset (complete-case)",
        "frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source": "https://wwwn.cdc.gov/nchs/nhanes/continuousnhanes/default.aspx?BeginYear=2017",
        "license": "Public domain (U.S. Government work)",
        "n": int(len(prep["model"])),
        "events": int(primary["events"]),
        "prevalence": float(primary["prevalence"]),
        "features": list(prep["features"]),
        "blocks": {
            block: [f for f in prep["features"] if prep["block_map"][f] == block]
            for block in ["питание", "сон", "стресс", "активность", "контроль"]
        },
        "split": {
            "test_size": TEST_SIZE,
            "seed": SEED,
            "n_train": int(primary["n_train"]),
            "n_test": int(primary["n_test"]),
            "test_events": int(primary["test_events"]),
        },
        "cleaning": {
            "imputation": "none (complete-case); no mean/median filling",
            "steps": prep["steps"],
            "outlier_rules": prep["outliers"],
        },
        "files": files,
        "note": (
            "Заморозка КТ-2: датасет не редактируется после этой даты. "
            "Любое изменение — новая версия с новым sha256."
        ),
    }
    (out / "nhanes_freeze.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def write_passport(n_model: int | None = None):
    paths = [
        RAW / "nhanes" / "DEMO_J.xpt",
        RAW / "nhanes" / "BMX_J.xpt",
        RAW / "nhanes" / "BPX_J.xpt",
        RAW / "nhanes" / "DR1TOT_J.xpt",
        RAW / "nhanes" / "SLQ_J.xpt",
        RAW / "nhanes" / "PAQ_J.xpt",
        RAW / "nhanes" / "DPQ_J.xpt",
        RAW / "nhanes" / "BPQ_J.xpt",
        RAW / "nhanes" / "SMQ_J.xpt",
        RAW / "extracted" / "LLCP2024.XPT",
        RAW / "ai4food" / "AI4FoodDB.zip",
    ]
    missing = [p for p in paths if not p.exists()]
    if missing:
        print(
            "PASSPORT: не хватает файлов ("
            + ", ".join(p.name for p in missing)
            + "); паспорт не перезаписан"
        )
        return
    files = []
    for p in paths:
        files.append((p.relative_to(ROOT).as_posix(), p.stat().st_size, sha256_file(p)))

    rows = "\n".join(f"| `{f}` | {s:,} | `{h}` |" for f, s, h in files)

    n_model_txt = f"{n_model:,}".replace(",", " ") if n_model else "—"
    text = f"""# Паспорт источника — w1-hab

Дата сборки: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}

## 1. Источники

| Источник | Что берём | Ссылка | Лицензия |
|---|---|---|---|
| NHANES 2017–2018 (cycle J) | питание (24-ч recall), сон, PHQ-9, активность, ИМТ, давление, пульс | https://wwwn.cdc.gov/nchs/nhanes/continuousnhanes/default.aspx?BeginYear=2017 | Public domain (U.S. Government work) |
| BRFSS 2024 | стресс (дни плохого психического здоровья), активность, ИМТ | https://www.cdc.gov/brfss/annual_data/annual_2024.html | Public domain (U.S. Government work) |
| AI4FoodDB | DASS-21 стресс, сон, IPAQ, антропометрия | https://github.com/AI4Food/AI4FoodDB | CC BY-NC-ND 4.0, только исследовательское использование |

**Важно:** три массива — независимые выборки. Их нельзя соединить по
участникам: нет общего идентификатора. Основная модель построена на NHANES,
BRFSS и AI4FoodDB используются как внешние проверки направления связей.

## 2. Файлы и sha256

| Файл | Размер (байт) | sha256 |
|---|---:|---|
{rows}

## 3. Единица наблюдения и целевые переменные

- NHANES: один участник, один цикл; 24-часовой дневник питания.
- BRFSS: один респондент, самоотчёт.
- AI4FoodDB: один участник, визит 2 (через ~15 дней интервенции).

### 3.1 Метки, роли и пороги (КТ-1)

| Метка | Роль | Определение | Данные | Порог |
|---|---|---|---|---|
| `obesity` (`y_obesity`) | **primary** | ИМТ ≥ 30 кг/м² | NHANES (измеренный); BRFSS — внешняя проверка | 30 |
| `hypertension` (`y_hypertension`) | secondary | САД ≥130 или ДАД ≥80 или приём гипотензивных | NHANES | 130/80 |
| `hypertension_140_90` | sensitivity | САД ≥140 или ДАД ≥90 или приём гипотензивных | NHANES | 140/90 |
| `high_pulse_80` (`y_high_hr`) | secondary | пульс ≥80 уд/мин | NHANES | 80 |
| `high_pulse` | sensitivity | пульс >90 уд/мин | NHANES | 90 |
| `sleep_disorder` (`y_sleep_disturbance`) | secondary | когда-либо диагностировано нарушение сна (`SLQ050=1`) | NHANES | диагноз |
| `sleep_disturbance_ai4` | external secondary | DS2 insomnia или somnolence | AI4FoodDB DS2 (n=100) | любой симптом |

**Важно:** 50 / 54.5 / 20.2 / 31% — это AI4FoodDB baseline V0
(DS1/DS6/DS2, n=99–100) из корневого `PASSPORT.md`, а не NHANES. Основная
модель ML-A построена на NHANES 2017–2018 (n={n_model_txt}), где измерены все четыре
блока; BRFSS и AI4FoodDB — независимые внешние проверки. Разница циклов
NHANES (2017–2018 vs 2021–2023 в корневом паспорте) — известное ограничение.
`DS2.insomnia/somnolence` и Oviedo — только внешний secondary, не primary.

**Target:** **{TARGET_DEF}**. n и доли событий — в `out/metrics.json`.

## 4. Смысл и единицы ключевых колонок

| Колонка | Смысл | Единицы | Невозможные / подозрительные значения |
|---|---|---|---|
| DR1TKCAL | энергия за 24 ч | ккал | <400 или >6000 — исключено |
| DR1TPROT | белок | г | <0 |
| DR1TTFAT | жиры | г | <0 |
| DR1TCARB | углеводы | г | <0 |
| DR1TFIBE | клетчатка | г | <0 |
| DR1TPOTA | калий (прокси овощей/фруктов) | мг | <0 |
| DR1TMOIS | вода из еды, напитков и питья | г | <0 |
| SLD012 | длительность сна | ч/ночь | <0 или >16 — исключено |
| SLQ120 | чувство восстановления после сна | 1 всегда … 5 никогда | 7/9 — пропуск |
| SLQ050 | диагноз нарушения сна | 1 да, 2 нет | 7/9 — пропуск |
| DPQ010–090 | пункты PHQ-9 | 0–3 | 7/9 — пропуск; среднее доступных пунктов |
| PAQ/PAD | дни и минуты активности | мин/нед | дни 77/99, минуты 7777/9999, флаг 7/9 — пропуск; «нет» = 0 мин |
| PAD680 | сидячее время | мин/день | ≥1440 — исключено |
| BMXBMI | ИМТ | кг/м² | 10–70 |
| BPXSY/BPXDI | САД/ДАД, среднее 1–3 измерений | мм рт. ст. | 60–250 / 30–150; ДАД = 0 — артефакт, пропуск до усреднения |
| BPXPLS | пульс | уд/мин | 30–200 |
| _BMI5 | ИМТ×100 (BRFSS) | кг/м²×100 | 1200–6000 |

## 5. Очистка

- Дубликатов по `SEQN` нет; BRFSS — один респондент на строку.
- Пропуски **не заполнялись средним или медианой**: для модели использован
  complete-case; в отчёте указано, сколько строк потеряно.
- PHQ-9: полная сумма требует всех 9 пунктов и резко сокращает выборку,
  поэтому используется среднее доступных пунктов (0–3) — это прокси
  эмоционального дистресса, а не валидированная шкала стресса.
- Выбросы: физически невозможные значения исключены по правилам выше;
  остальные экстремумы оставлены и логарифмированы (`log1p`). Правила
  выбросов удаляют только значения вне диапазона; пропуски на этом шаге не
  удаляются и не считаются выбросами (пропуск АД не исключает человека из
  модели ожирения). Строки без измеренного ИМТ — отдельный шаг очистки.
- `DMDEDUC2`, `RIDRETH1`, `SMQ020`, `SLQ050`: коды 7/9 переведены в пропуски.
- PAQ: коды отказа/«не знаю» (дни 77/99, минуты 7777/9999, флаг 7/9)
  переведены в пропуски; ответ «нет» = 0 минут.
- BRFSS: `MENTHLTH` 77/99 и `_TOTINDA` = 9 — пропуски, а не ответы.

## 6. Ограничения источника

- Наблюдательные данные: ассоциации, не причинные эффекты.
- NHANES: самоотчёт о сне и питании, один 24-ч recall, возможен недоучёт
  калорий; стресс измерен прокси-переменной.
- BRFSS: самоотчёт, нет сна и макронутриентов, срез 2024 г.
- AI4FoodDB: n=100, интервенционная выборка с избыточной массой тела,
  нет макронутриентов в DS3 (только изображения и метки).
- Все результаты — гипотезы для дальнейших исследований.

## 7. EDA и традиционные тесты

- Описательные статистики: n, пропуски, медиана (IQR), среднее ± SD, мин–макс.
- Boxplot: распределения привычек по статусу ожирения (1–99 % для отображения;
  тесты — на полных данных).
- Корреляционная матрица: Spearman по привычкам, контролю, ИМТ и ожирению.
- Mann–Whitney U: каждый непрерывный признак в группах «ожирение / нет»;
  размер эффекта — rank-biserial.
- Kruskal–Wallis: признак по группам образования (непараметрический ANOVA).
- ANOVA: средний ИМТ по группам сна, активности, стресса, клетчатки и
  образования.
- χ² и Cramér's V: категориальные контроли против ожирения.
- PCA: scree, накопленная дисперсия, нагрузки; гармонизация массивов;
  мета-анализ Fisher-z для связи «активность–ИМТ».
- Survey-веса: чувствительность к `WTDRD1` (NHANES, вес 24-ч дневника; domain-анализ) и `_LLCPWT` (BRFSS);
  SE design-based (Taylor, страты/PSU, t-CI); в публичном BRFSS _PSU уникален,
  поэтому кластер-робастность ограничена.
- p-значения сырые, q — Benjamini–Hochberg FDR внутри каждой таблицы; это
  разведочный анализ, а не подтверждающая проверка. Результаты — в `out/metrics.json`
  (`eda`, `traditional`, `meta_analysis`) и в обоих отчётах.

## 8. КТ-2: заморозка

- `data/processed/nhanes_freeze.json` — дата, n, события, sha256
  `handover/model_dataset.csv` и `handover/test_set.csv`, split, seed, правила
  очистки.
- `data/processed/manifest.json` — AI4FoodDB cleaned: shape 100 × 105,
  target rates, полные sha256 CSV и parquet.
- После заморозки датасет не редактируется; изменение — новая версия с новым
  хешем.
"""
    (ROOT / "data" / "PASSPORT.md").write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def fig_b64(fig, name=None):
    if name:
        FIG_DIR.mkdir(parents=True, exist_ok=True)
        fig.savefig(FIG_DIR / name, dpi=150, bbox_inches="tight")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def make_figures(primary, trad, factors=None, eda=None, prep=None, clusters=None, meta=None):
    # block importance
    blocks = primary["blocks"]
    names = ["Питание", "Сон", "Стресс", "Активность", "Контроль"]
    keys = ["питание", "сон", "стресс", "активность", "контроль"]
    vals = [blocks[k][0] for k in keys]
    err = [
        [blocks[k][0] - blocks[k][1] for k in keys],
        [blocks[k][2] - blocks[k][0] for k in keys],
    ]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    colors = ["#2f6f4e", "#3b7ea1", "#b07a2a", "#7a4f9a", "#9aa0a6"]
    ax.barh(names[::-1], vals[::-1], xerr=[err[0][::-1], err[1][::-1]], color=colors[::-1])
    ax.axvline(0, color="black", lw=0.8)
    ax.set_xlabel("Падение ROC AUC при перемешивании блока")
    ax.set_title("Важность блоков привычек (permutation, 95% CI)")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    f_blocks = fig_b64(fig, "blocks_importance.png")

    # forest
    f = factors if factors is not None else primary["factors"]
    f = f[f["block"].isin(["питание", "сон", "стресс", "активность"])].copy()
    f = f.drop_duplicates("feature").sort_values("perm_importance", ascending=False).head(10)
    f = f.iloc[::-1]
    fig, ax = plt.subplots(figsize=(9, 4.6))
    y = np.arange(len(f))
    ax.errorbar(
        f["or_per_sd"],
        y,
        xerr=[f["or_per_sd"] - f["ci_low"], f["ci_high"] - f["or_per_sd"]],
        fmt="o",
        color="#1f3b57",
        ecolor="#7f8c8d",
        capsize=3,
    )
    ax.axvline(1, color="#b03a2e", ls="--", lw=1)
    ax.set_yticks(y)
    ax.set_yticklabels(f["factor"], fontsize=9)
    ax.set_xlabel("Odds ratio (95% bootstrap CI), на 1 SD / уровень")
    ax.set_title("Факторы привычек: направление и сила связи")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    f_forest = fig_b64(fig, "factors_forest.png")

    # traditional 2x2
    fig, axes = plt.subplots(2, 2, figsize=(10, 6.5))
    specs = [
        ("Питание: клетчатка", "fiber_low", "fiber_high", "низкая", "высокая"),
        ("Сон", "sleep_short", "sleep_ref", "<7 ч", "7–9 ч"),
        ("Стресс", "stress_high", "stress_high", "PHQ ≥1", "PHQ <1"),
        ("Активность", "activity_low", "activity_low", "<150 мин", "≥150 мин"),
    ]
    d = primary["df"]
    d = d.copy()
    d["fiber_low"] = d["fiber_density"] <= d["fiber_density"].quantile(1 / 3)
    d["fiber_high"] = d["fiber_density"] >= d["fiber_density"].quantile(2 / 3)
    d["sleep_short"] = d["SLD012"] < 7
    d["sleep_ref"] = d["SLD012"].between(7, 9)
    d["stress_high"] = d["phq_mean"] >= 1.0
    d["activity_low"] = d["mvpa"] < 150
    for ax, (title, pos, neg, lp, ln) in zip(axes.ravel(), specs):
        if title == "Стресс":
            p1, p2 = d[d[pos]].obesity.mean(), d[~d[pos]].obesity.mean()
        elif title == "Активность":
            p1, p2 = d[d[pos]].obesity.mean(), d[~d[pos]].obesity.mean()
        else:
            p1, p2 = d[d[pos]].obesity.mean(), d[d[neg]].obesity.mean()
        ax.bar([lp, ln], [p1 * 100, p2 * 100], color=["#b07a2a", "#3b7ea1"])
        ax.set_ylim(0, 80)
        ax.set_ylabel("% с ожирением")
        ax.set_title(title)
        for i, v in enumerate([p1 * 100, p2 * 100]):
            ax.text(i, v + 1, f"{v:.0f}%", ha="center", fontsize=9)
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("Традиционный способ: доли ожирения по группам", fontsize=12)
    fig.tight_layout()
    f_trad = fig_b64(fig, "traditional_groups.png")

    # ROC
    fig, ax = plt.subplots(figsize=(5.2, 4.4))
    ax.plot(primary["fpr_base"], primary["tpr_base"], label="Baseline (доля класса)", ls="--", color="#9aa0a6")
    ax.plot(primary["fpr_model"], primary["tpr_model"], label=f"Логит (AUC={primary['model']['roc_auc']:.3f})", color="#2f6f4e")
    ax.plot([0, 1], [0, 1], color="black", lw=0.6, alpha=0.4)
    ax.set_xlabel("False positive rate")
    ax.set_ylabel("True positive rate")
    ax.set_title("ROC: baseline vs логистическая регрессия")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    f_roc = fig_b64(fig, "roc_curve.png")

    # Calibration curve
    f_calibration = None
    cal = (primary.get("model") or {}).get("calibration") or {}
    curve = cal.get("curve") or {}
    if curve:
        fig, ax = plt.subplots(figsize=(5.2, 4.4))
        ax.plot([0, 1], [0, 1], ls="--", color="#9aa0a6", label="идеальная калибровка")
        ax.plot(
            curve["prob_pred"], curve["prob_true"],
            marker="o", color="#2f6f4e", label="модель",
        )
        ax.set_xlabel("Предсказанная вероятность")
        ax.set_ylabel("Наблюдаемая доля")
        ax.set_title(f"Калибровка (ECE={cal.get('ece', float('nan')):.3f})")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.25)
        fig.tight_layout()
        f_calibration = fig_b64(fig, "calibration_curve.png")

    # distributions used by the four blocks and the target
    d = primary["df"]
    panels = [
        ("ИМТ", d["BMXBMI"], 30, "кг/м²", 0.99),
        ("Длительность сна", d["SLD012"], 7, "ч/ночь", 0.99),
        ("Стресс-прокси PHQ-9", d["phq_mean"], 1.0, "средний балл (0–3)", 0.99),
        ("MVPA", d["mvpa"], 150, "мин/нед", 0.99),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(10, 6.2))
    for ax, (title, series, cut, unit, q) in zip(axes.ravel(), panels):
        s = series.dropna()
        clipped = s > s.quantile(q)
        s = s.clip(upper=s.quantile(q))
        ax.hist(s, bins=40, color="#3b7ea1", alpha=0.85)
        ax.axvline(cut, color="#b03a2e", ls="--", lw=1)
        ax.set_title(title)
        ax.set_xlabel(unit + (" (обрезано по 99%)" if clipped.any() else ""))
        ax.set_ylabel("n")
        ax.text(
            0.98,
            0.95,
            f"медиана {series.median():.3g}",
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=8,
        )
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("Распределения ключевых переменных (модельная выборка)")
    fig.tight_layout()
    f_dist = fig_b64(fig, "distributions.png")

    # EDA: boxplots by obesity status
    d = primary["df"]
    box_feats = [
        ("log_pota", "Калий, лог(мг/день)"),
        ("log_fiber", "Клетчатка, лог(г/день)"),
        ("log_fat", "Жиры, лог(г/день)"),
        ("SLD012", "Сон, ч/ночь"),
        ("phq_mean", "Стресс PHQ-9, 0–3"),
        ("sed", "Сидячее время, мин/день"),
        ("log_mvpa", "MVPA, лог(мин/нед)"),
        ("log_kcal", "Калории, лог(ккал/день)"),
    ]
    fig, axes = plt.subplots(2, 4, figsize=(14, 6.4))
    for ax, (col, title) in zip(axes.ravel(), box_feats):
        if col not in d:
            ax.axis("off")
            continue
        g0 = d.loc[d["obesity"] == 0, col].dropna()
        g1 = d.loc[d["obesity"] == 1, col].dropna()
        # clip for display only; the test uses the full data
        lo = min(g0.quantile(0.01), g1.quantile(0.01))
        hi = max(g0.quantile(0.99), g1.quantile(0.99))
        bp = ax.boxplot(
            [g0.clip(lo, hi), g1.clip(lo, hi)],
            tick_labels=["нет", "есть"],
            patch_artist=True,
            widths=0.6,
            showfliers=False,
            medianprops={"color": "#b03a2e", "lw": 1.4},
        )
        for patch, color in zip(bp["boxes"], ["#8fb8d6", "#e2b07a"]):
            patch.set_facecolor(color)
            patch.set_alpha(0.85)
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("ожирение", fontsize=8)
        ax.tick_params(labelsize=8)
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("EDA: распределения привычек по статусу ожирения (1–99%)")
    fig.tight_layout()
    f_box = fig_b64(fig, "eda_boxplot.png")

    # EDA: Spearman correlation heatmap
    corr_cols = [
        "log_kcal", "log_prot", "log_fat", "log_carb", "log_fiber",
        "log_pota", "log_water", "SLD012", "SLQ120", "phq_mean",
        "log_mvpa", "sed", "RIDAGEYR", "BMXBMI", "obesity",
    ]
    corr_cols = [c for c in corr_cols if c in d]
    corr = d[corr_cols].corr(method="spearman")
    fig, ax = plt.subplots(figsize=(10, 8))
    im = ax.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(corr_cols)))
    ax.set_yticks(range(len(corr_cols)))
    ax.set_xticklabels(corr_cols, rotation=90, fontsize=8)
    ax.set_yticklabels(corr_cols, fontsize=8)
    for i in range(len(corr_cols)):
        for j in range(len(corr_cols)):
            v = corr.values[i, j]
            if np.isfinite(v):
                ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=6,
                        color="white" if abs(v) > 0.55 else "#222")
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Spearman ρ")
    ax.set_title("Корреляционная матрица (Spearman): привычки, контроль, ИМТ")
    fig.tight_layout()
    f_corr = fig_b64(fig, "correlation_heatmap.png")

    # Overview: sample flow, outcome balance, missingness
    f_overview = None
    if prep is not None:
        fig, axes = plt.subplots(1, 3, figsize=(14, 3.8))
        n_raw = prep["n_raw"]
        n_clean = len(prep["clean"])
        n_model = primary["n_model"]
        axes[0].bar(
            ["исходно", "после очистки", "в модели"],
            [n_raw, n_clean, n_model],
            color=["#9aa0a6", "#8fb8d6", "#2f6f4e"],
        )
        for i, v in enumerate([n_raw, n_clean, n_model]):
            axes[0].text(i, v, f"{v:,}".replace(",", " "), ha="center", va="bottom", fontsize=9)
        axes[0].set_title("Путь выборки")
        axes[0].set_ylabel("n")
        axes[0].grid(axis="y", alpha=0.2)
        axes[0].tick_params(labelsize=8)

        prev = primary["prevalence"]
        axes[1].bar(
            ["нет", "есть"],
            [(1 - prev) * 100, prev * 100],
            color=["#8fb8d6", "#e2b07a"],
        )
        for i, v in enumerate([(1 - prev) * 100, prev * 100]):
            axes[1].text(i, v + 1, f"{v:.0f}%", ha="center", fontsize=10)
        axes[1].set_ylim(0, 75)
        axes[1].set_title("Ожирение (ИМТ ≥ 30)")
        axes[1].set_ylabel("%")
        axes[1].grid(axis="y", alpha=0.2)
        axes[1].tick_params(labelsize=8)

        miss = sorted(prep["missing"], key=lambda x: x["missing_pct"], reverse=True)[:6]
        if miss:
            axes[2].barh(
                [m["variable"] for m in miss][::-1],
                [m["missing_pct"] for m in miss][::-1],
                color="#b07a2a",
            )
            for i, m in enumerate(miss[::-1]):
                axes[2].text(m["missing_pct"], i, f" {m['missing_pct']:.1f}%", va="center", fontsize=8)
            axes[2].set_title("Пропуски до complete-case")
            axes[2].set_xlabel("%")
            axes[2].grid(axis="x", alpha=0.2)
            axes[2].tick_params(labelsize=8)
        fig.suptitle("Обзор исходных данных и аналитической выборки")
        fig.tight_layout()
        f_overview = fig_b64(fig, "overview.png")

    # Cluster map: PCA scatter with convex-hull regions + obesity by cluster
    f_cluster = None
    f_cluster_profile = None
    if clusters is not None:
        c = clusters["summary"]
        coords = clusters["coords"]
        labels = clusters["labels"]
        k = c["k"]
        colors = ["#2f6f4e", "#3b7ea1", "#b07a2a", "#7a4f9a", "#9aa0a6", "#b03a2e"]
        fig, axes = plt.subplots(
            1, 2, figsize=(14, 5.8), gridspec_kw={"width_ratios": [1.75, 1]}
        )
        ax = axes[0]
        for j in range(k):
            m = labels == j
            ax.scatter(
                coords[m, 0], coords[m, 1], s=10, alpha=0.32,
                color=colors[j % len(colors)], label=f"К{j + 1}",
            )
            pts = coords[m]
            if len(pts) >= 3:
                try:
                    hull = ConvexHull(pts)
                except Exception:
                    hull = None
                if hull is not None:
                    poly = pts[hull.vertices]
                    ax.fill(
                        poly[:, 0], poly[:, 1],
                        color=colors[j % len(colors)], alpha=0.10,
                    )
                    ax.plot(
                        np.append(poly[:, 0], poly[0, 0]),
                        np.append(poly[:, 1], poly[0, 1]),
                        color=colors[j % len(colors)], lw=1.2,
                    )
            cx, cy = clusters["centroids"][j]
            ax.scatter([cx], [cy], marker="*", s=220, color=colors[j % len(colors)],
                       edgecolor="black", linewidth=0.7, zorder=5)
            ax.annotate(f"К{j + 1}", (cx, cy), textcoords="offset points",
                        xytext=(6, 6), fontsize=9, fontweight="bold")
        ev = c["pca_explained_variance"]
        ax.set_xlabel(f"PC1 ({ev[0] * 100:.0f}% дисперсии)")
        ax.set_ylabel(f"PC2 ({ev[1] * 100:.0f}% дисперсии)")
        ax.set_title("Когорты привычек: проекция PCA и области кластеров")
        ax.legend(fontsize=8, loc="best")
        ax.grid(alpha=0.18)

        ax = axes[1]
        ks = list(range(k))
        rates = [c["obesity_rate"][j] * 100 for j in ks]
        ax.barh(
            [f"К{j + 1}" for j in ks][::-1],
            rates[::-1],
            color=[colors[j % len(colors)] for j in ks][::-1],
        )
        for i, v in enumerate(rates[::-1]):
            ax.text(v + 1, i, f"{v:.0f}%", va="center", fontsize=9)
        ax.set_xlim(0, 70)
        ax.set_xlabel("% с ожирением")
        ax.set_title("Ожирение по когортам")
        ax.grid(axis="x", alpha=0.2)
        fig.tight_layout()
        f_cluster = fig_b64(fig, "cluster_map.png")

        fig, ax = plt.subplots(figsize=(10, 5.6))
        feats = c["features"]
        zmat = np.array([[c["z_profiles"][j][f] for j in range(k)] for f in feats])
        im = ax.imshow(zmat, aspect="auto", cmap="RdBu_r", vmin=-1.6, vmax=1.6)
        ax.set_xticks(range(k))
        ax.set_xticklabels([f"К{j + 1}" for j in range(k)])
        ax.set_yticks(range(len(feats)))
        ax.set_yticklabels([RAW_LABELS[f][0] for f in feats], fontsize=8)
        for i in range(len(feats)):
            for j in range(k):
                ax.text(j, i, f"{zmat[i, j]:.1f}", ha="center", va="center", fontsize=7,
                        color="white" if abs(zmat[i, j]) > 0.9 else "#222")
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="z-оценка среднего")
        ax.set_title("Профили когорт: отклонение от среднего (z)")
        fig.tight_layout()
        f_cluster_profile = fig_b64(fig, "cluster_profiles.png")

    # PCA: scree + loadings
    f_pca = None
    if eda and eda.get("pca") and eda["pca"].get("explained"):
        pca = eda["pca"]
        exp = pca["explained"]
        cum = pca["cumulative"]
        fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
        axes[0].bar(range(1, len(exp) + 1), exp, color="#8fb8d6", label="доля")
        axes[0].plot(range(1, len(cum) + 1), cum, marker="o", color="#b03a2e", label="накопленная")
        axes[0].set_xlabel("компонента")
        axes[0].set_ylabel("доля дисперсии")
        axes[0].set_ylim(0, 1.05)
        axes[0].set_title(f"Scree: PC1+PC2 = {cum[min(1, len(cum)-1)]*100:.0f}%")
        axes[0].legend(fontsize=8)
        axes[0].grid(axis="y", alpha=0.2)
        load = pca["loadings"]
        feats = list(load)
        mat = np.array([[load[f]["PC1"], load[f]["PC2"]] for f in feats])
        im = axes[1].imshow(mat, aspect="auto", cmap="RdBu_r", vmin=-1, vmax=1)
        axes[1].set_xticks([0, 1], ["PC1", "PC2"])
        axes[1].set_yticks(range(len(feats)), [RAW_LABELS.get(f, (f,))[0] for f in feats], fontsize=8)
        for i in range(len(feats)):
            for j in range(2):
                axes[1].text(j, i, f"{mat[i, j]:.2f}", ha="center", va="center", fontsize=7,
                            color="white" if abs(mat[i, j]) > 0.55 else "#222")
        fig.colorbar(im, ax=axes[1], fraction=0.046, pad=0.04, label="нагрузка")
        axes[1].set_title("Нагрузки PC1 и PC2")
        fig.tight_layout()
        f_pca = fig_b64(fig, "pca_scree_loadings.png")

    # Meta-analysis forest: activity vs BMI across datasets
    f_meta = None
    if meta and meta.get("rows"):
        rows = list(meta["rows"])
        rows = rows + [
            {"dataset": "Fixed", "r": meta["fixed"]["r"], "ci_low": meta["fixed"]["ci_low"],
             "ci_high": meta["fixed"]["ci_high"]},
            {"dataset": "Random", "r": meta["random"]["r"], "ci_low": meta["random"]["ci_low"],
             "ci_high": meta["random"]["ci_high"]},
        ]
        fig, ax = plt.subplots(figsize=(8, 4.4))
        y = np.arange(len(rows))
        for i, r in enumerate(rows):
            color = "#2f6f4e" if r["dataset"] in {"Fixed", "Random"} else "#3b7ea1"
            ax.errorbar(
                r["r"], i,
                xerr=[[r["r"] - r["ci_low"]], [r["ci_high"] - r["r"]]],
                fmt="o", color=color, ecolor="#7f8c8d", capsize=3,
            )
        ax.axvline(0, color="#b03a2e", ls="--", lw=1)
        ax.set_yticks(y, [r["dataset"] for r in rows])
        ax.set_xlabel("Spearman r (95% CI): активность–ИМТ")
        ax.set_title(f"Мета-анализ: I² = {meta['i2']:.0f}%, Q p = {meta['p_q']:.3f}")
        ax.grid(axis="x", alpha=0.2)
        fig.tight_layout()
        f_meta = fig_b64(fig, "meta_activity_bmi.png")

    return {
        "blocks": f_blocks,
        "forest": f_forest,
        "trad": f_trad,
        "roc": f_roc,
        "calibration": f_calibration,
        "dist": f_dist,
        "box": f_box,
        "corr": f_corr,
        "overview": f_overview,
        "cluster": f_cluster,
        "cluster_profile": f_cluster_profile,
        "pca": f_pca,
        "meta": f_meta,
    }


def load_mlb_factors(fallback: pd.DataFrame):
    """Return the canonical train-only ML-B factor table and stability JSON."""
    factor_path = ROOT / "handover" / "factors_mlb.csv"
    stability_path = ROOT / "handover" / "stability.json"
    if not factor_path.exists() or not stability_path.exists():
        return None, None
    raw = pd.read_csv(factor_path, encoding="utf-8", keep_default_na=False)
    if "n_train" not in raw.columns:
        return None, None
    units = {
        (str(row["feature"]), "" if pd.isna(row["level"]) else str(row["level"])): str(row["unit"])
        for _, row in fallback.iterrows()
    }
    labels = {
        (str(row["feature"]), "" if pd.isna(row["level"]) else str(row["level"])): str(row["factor"])
        for _, row in fallback.iterrows()
    }
    table = canonical_factor_table(raw, units, labels)
    stability = json.loads(stability_path.read_text(encoding="utf-8"))
    return table, stability


def hypothesis_verdicts(results, factors) -> dict:
    """H1/H3 verdicts computed from the numbers, not typed by hand."""
    primary = results["primary"]
    brfss = results["brfss"]
    ai4 = results["ai4food"]
    blocks = primary["blocks"]
    diff = primary["block_diff"]

    def fr(feature):
        r = factors[factors["feature"] == feature].iloc[0]
        return float(r["or_per_sd"]), float(r["ci_low"]), float(r["ci_high"])

    # H1: paired bootstrap difference nutrition − other habit block.
    beats = {b: d["ci_low"] > 0 for b, d in diff.items()}
    parts = ", ".join(
        f"{b}: {d['diff_mean']:+.3f} ({d['ci_low']:+.3f}…{d['ci_high']:+.3f})"
        for b, d in diff.items()
    )
    n_cols = {b: len(c) for b, c in primary["blocks_cols"].items()}
    size_note = (
        f"Блоки разного размера (питание — {n_cols.get('питание', 0)} признаков, "
        f"стресс — {n_cols.get('стресс', 0)}): permutation целого блока "
        "благоприятствует большим блокам, поэтому даже подтверждённое различие "
        "нельзя читать как «питание важнее» в содержательном смысле."
    )
    if all(beats.values()):
        h1 = (f"<b>H1 — формально подтверждена.</b> Парная bootstrap-разность ΔAUC "
              f"(питание − блок) исключает 0 для всех блоков: {parts}. {size_note}")
        h1_short = "H1 формально подтверждена (парная разность исключает 0), но блоки разного размера"
    else:
        not_beaten = [b for b, ok in beats.items() if not ok]
        h1 = (f"<b>H1 — не подтверждена.</b> Парная bootstrap-разность ΔAUC "
              f"(питание − блок): {parts}; для блока(ов) «{', '.join(not_beaten)}» "
              f"95% CI разности включает 0, поэтому превосходство питания не доказано. "
              f"{size_note}")
        h1_short = f"H1 не подтверждена: разность с «{', '.join(not_beaten)}» включает 0"

    # H2: PHQ-9 OR > 1 with CI excluding 1.
    p_or, p_lo, p_hi = fr("phq_mean")
    if p_lo > 1:
        h2 = (f"<b>H2 — формально подтверждена, но хрупко.</b> OR PHQ-9 {p_or:.3f} "
              f"({p_lo:.3f}–{p_hi:.3f}) на 1 SD: CI исключает 1, но нижняя граница "
              "близка к 1, а permutation-вклад блока «стресс» неотличим от нуля. "
              "PHQ-9 — прокси дистресса, не шкала стресса.")
        h2_short = f"H2 формально подтверждена, но хрупко: OR PHQ-9 {p_or:.3f} ({p_lo:.3f}–{p_hi:.3f}), граница близка к 1"
    else:
        h2 = (f"<b>H2 — не подтверждена.</b> OR PHQ-9 {p_or:.3f} ({p_lo:.3f}–{p_hi:.3f}) "
              "включает 1; направление не определено.")
        h2_short = f"H2 не подтверждена: CI PHQ-9 ({p_lo:.3f}–{p_hi:.3f}) включает 1"

    # H3: activity in each source; sign alone is not evidence.
    m_or, m_lo, m_hi = fr("log_mvpa")
    s_or, s_lo, s_hi = fr("sed")
    b = brfss["terms"]["active"]
    a = ai4["terms"]["log_met"]
    sig = {
        "NHANES (MVPA)": m_hi < 1,
        "BRFSS": b["ci_high"] < 1,
        "AI4FoodDB": a["ci_high"] < 1,
    }
    supported = [k for k, v in sig.items() if v]
    detail = (
        f"NHANES MVPA OR {m_or:.2f} ({m_lo:.2f}–{m_hi:.2f}); "
        f"BRFSS «активен» OR {b['or']:.2f} ({b['ci_low']:.2f}–{b['ci_high']:.2f}); "
        f"AI4FoodDB IPAQ OR {a['or']:.2f} ({a['ci_low']:.2f}–{a['ci_high']:.2f}), "
        f"CV AUC модели AI4FoodDB {ai4['auc_cv']:.2f}"
    )
    if len(supported) >= 2:
        h3 = f"<b>H3 — подтверждена.</b> CI исключает 1 в: {', '.join(supported)}. {detail}."
        h3_short = f"H3 подтверждена в {', '.join(supported)}"
    else:
        where = ", ".join(supported) if supported else "ни одном массиве"
        h3 = (
            f"<b>H3 — не подтверждена.</b> Связь активности с ожирением (CI исключает 1) "
            f"воспроизводится только в {where}: {detail}. Формальный критерий "
            "«совпадение знака» выполнен, но знак точечной оценки при CI, включающем 1, "
            "не является свидетельством репликации; модель AI4FoodDB не лучше случайной. "
            f"В NHANES с ожирением связано сидячее время (OR {s_or:.2f}, "
            f"{s_lo:.2f}–{s_hi:.2f}), а не MVPA."
        )
        h3_short = f"H3 не подтверждена: CI исключает 1 только в {where}"
    # Machine-readable verdicts: the single source for claims-guard
    # (expected_from = metrics.json:hypotheses.Hx).
    codes = {
        "H1": {
            "verdict": "confirmed" if all(beats.values()) else "not_confirmed",
            "criterion": "paired bootstrap ΔAUC (nutrition − block) CI excludes 0 for sleep, stress, activity",
            "evidence": {b: [d["ci_low"], d["ci_high"]] for b, d in diff.items()},
        },
        "H2": {
            # a formal pass is always reported as fragile: the lower bound sits
            # next to 1 and the stress block adds nothing to AUC
            "verdict": "fragile" if p_lo > 1 else "not_confirmed",
            "criterion": "PHQ-9 OR > 1 and 95% CI excludes 1",
            "evidence": {"or": p_or, "ci": [p_lo, p_hi]},
        },
        "H3": {
            "verdict": "confirmed" if len(supported) >= 2 else "not_confirmed",
            "criterion": "activity OR < 1 with CI excluding 1 in at least two datasets",
            "evidence": {"supported_in": supported},
        },
    }
    return {"h1": h1, "h2": h2, "h3": h3, "h1_short": h1_short,
            "h2_short": h2_short, "h3_short": h3_short, "codes": codes}


def build_report(results, checker=None, runtime_seconds=None):
    primary = results["primary"]
    trad = results["traditional"]
    prep = results["prep"]
    brfss = results["brfss"]
    ai4 = results["ai4food"]
    eda = results["eda"]
    freeze = results["freeze"]
    clusters = results["clusters"]

    report_factors, stability = load_mlb_factors(primary["factors"])
    mlb_canonical = report_factors is not None
    if report_factors is None:
        report_factors = primary["factors"]
    hv = hypothesis_verdicts(results, report_factors)
    figs = make_figures(primary, trad, factors=report_factors, eda=eda, prep=prep, clusters=clusters, meta=results["meta"])

    f = report_factors
    main = f[f["block"].isin(["питание", "сон", "стресс", "активность"])].copy()
    main = main.drop_duplicates("feature").sort_values("perm_importance", ascending=False)

    direct_ru = {"positive": "положительное", "negative": "отрицательное", "unclear": "неясное"}
    strength_ru = {"weak": "слабая", "moderate": "умеренная", "strong": "сильная"}

    def pick(feature, level=None):
        sel = f[f["feature"] == feature]
        if level is not None:
            sel = sel[sel["level"].astype(str) == str(level)]
        return sel.iloc[0]

    phq = pick("phq_mean")
    pota = pick("log_pota")
    fat = pick("log_fat")
    fiber = pick("log_fiber")
    sleep_h = pick("SLD012")
    sleep_dx = pick("SLQ050", "2.0")
    sed = pick("sed")
    mvpa = pick("log_mvpa")

    def esc(value: object) -> str:
        return (
            str(value)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    def frow(r):
        return (
            "<tr>"
            f"<td>{esc(r['factor'])}</td><td>{esc(r['block'])}</td>"
            f"<td>{r['or_per_sd']:.3f} ({r['ci_low']:.3f}–{r['ci_high']:.3f})</td>"
            f"<td>{direct_ru.get(r['direction'], r['direction'])}</td>"
            f"<td>{strength_ru.get(r['strength'], r['strength'])}</td>"
            f"<td>{r['perm_importance']:.4f}</td>"
            "</tr>"
        )

    def phtml(p):
        return "&lt;0.001" if p < 0.001 else f"{p:.3f}"

    factors_rows = "\n".join(frow(r) for _, r in main.head(12).iterrows())

    trad_rows = "\n".join(
        "<tr>"
        f"<td>{esc(r['factor'])}</td><td>{esc(r['comparison'])}</td>"
        f"<td>{r['prev_exposed']*100:.0f}%</td><td>{r['prev_ref']*100:.0f}%</td>"
        f"<td>{r['or']:.2f} ({r['ci_low']:.2f}–{r['ci_high']:.2f})</td>"
        f"<td>{'&lt;0.001' if r['p'] < 0.001 else f'{r[chr(112)]:.3f}'}</td>"
        "</tr>"
        for r in trad["rows"]
    )

    steps_rows = "\n".join(
        f"<tr><td>{s['step']}</td><td>{s['n']:,}</td><td>{s['removed']:,}</td></tr>".replace(",", " ")
        for s in prep["steps"]
    )
    miss_rows = "\n".join(
        f"<tr><td><code>{m['variable']}</code></td><td>{m['missing_pct']:.1f}%</td></tr>"
        for m in prep["missing"]
    )
    cat_set = set(prep["cat"])
    dtype_rows = "\n".join(
        f"<tr><td><code>{k}</code></td><td>{v}</td>"
        f"<td>{'категориальный' if k in cat_set else 'числовой'}</td></tr>"
        for k, v in prep["dtypes"].items()
    )
    outlier_rows = "\n".join(
        f"<tr><td><code>{o['variable']}</code></td><td>{o['rule']}</td><td>{o['removed']}</td><td>{o.get('missing_kept', 0)}</td></tr>"
        for o in prep["outliers"]
    )
    score_rows = "\n".join(
        f"<tr><td>{s['score']}</td><td>{s['n']}</td><td>{s['obesity_pct']:.0f}%</td></tr>"
        for s in trad["score"]
    )

    block_labels = {"питание": "Питание", "сон": "Сон", "стресс": "Стресс", "активность": "Активность", "контроль": "Контроль"}
    block_rows = "\n".join(
        f"<tr><td>{block_labels[k]}</td><td>{primary['blocks'][k][0]:.4f}</td>"
        f"<td>{primary['blocks'][k][1]:.4f} – {primary['blocks'][k][2]:.4f}</td></tr>"
        for k in ["питание", "сон", "стресс", "активность", "контроль"]
    )

    sec_rows = "\n".join(
        f"<tr><td>{k}</td><td>{v['n']}</td><td>{v['event_rate']*100:.0f}%</td><td>{v['auc']:.3f}</td></tr>"
        for k, v in primary["secondary"].items()
    )
    ai4_label_ru = {
        "obesity": "Ожирение (ИМТ ≥30)",
        "hypertension": "Гипертензия 130/80",
        "high_hr": "Пульс ≥80",
        "sleep_disturbance": "Insomnia/somnolence",
    }
    ai4_v0_rows = "\n".join(
        f"<tr><td>{ai4_label_ru.get(k, k)}</td><td>{v['n']}</td>"
        f"<td>{v['event_rate']*100:.1f}%</td><td>{v['threshold']}</td></tr>"
        for k, v in ai4["v0_labels"].items()
    )

    def pfmt(p):
        return "&lt;0.001" if p < 0.001 else f"{p:.3f}"

    desc_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['n']}</td><td>{r['missing_pct']:.1f}%</td>"
        f"<td>{r['median']:.2f} ({r['q1']:.2f}–{r['q3']:.2f})</td>"
        f"<td>{r['mean']:.2f} ± {r['sd']:.2f}</td>"
        f"<td>{r['min']:.2f} – {r['max']:.2f}</td></tr>"
        for r in eda["descriptive"]
    )
    spear_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['rho_bmi']:.3f}</td><td>{pfmt(r['p_bmi'])}</td>"
        f"<td>{pfmt(r.get('q_bmi', float('nan')))}</td>"
        f"<td>{r['rho_obesity']:.3f}</td><td>{pfmt(r['p_obesity'])}</td>"
        f"<td>{pfmt(r.get('q_obesity', float('nan')))}</td></tr>"
        for r in eda["spearman"]
    )
    chi_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['n']}</td><td>{r['chi2']:.2f}</td>"
        f"<td>{pfmt(r['p'])}</td><td>{pfmt(r.get('q', float('nan')))}</td>"
        f"<td>{r['cramers_v']:.3f}</td></tr>"
        for r in eda["chi_square"]
    )
    mw_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['median_nonobese']:.2f}</td>"
        f"<td>{r['median_obese']:.2f}</td><td>{r['median_diff']:+.2f}</td>"
        f"<td>{r['rank_biserial']:+.3f}</td><td>{pfmt(r['p'])}</td>"
        f"<td>{pfmt(r.get('q', float('nan')))}</td></tr>"
        for r in eda["mann_whitney"]
    )
    kw_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['n']}</td><td>{r['n_groups']}</td>"
        f"<td>{r['h']:.2f}</td><td>{pfmt(r['p'])}</td>"
        f"<td>{pfmt(r.get('q', float('nan')))}</td></tr>"
        for r in eda["kruskal"]
    )
    anova_rows = "\n".join(
        f"<tr><td>{esc(r['comparison'])}</td><td>{r['n']}</td><td>{r['n_groups']}</td>"
        f"<td>{r['f']:.2f}</td><td>{pfmt(r['p'])}</td>"
        f"<td>{pfmt(r.get('q', float('nan')))}</td></tr>"
        for r in eda["anova"]
    )
    cl = clusters["summary"]
    st = cl["stability"]
    sw = primary["weighted"]
    uw = primary["factors"].drop_duplicates("feature").set_index("feature")
    sw_rows = "\n".join(
        f"<tr><td>{esc(RAW_LABELS.get(f, (f,))[0])}</td>"
        f"<td>{uw.loc[f, 'or_per_sd']:.3f} ({uw.loc[f, 'ci_low']:.3f}–{uw.loc[f, 'ci_high']:.3f})</td>"
        f"<td>{sw['terms'][f]['or']:.3f} ({sw['terms'][f]['ci_low']:.3f}–{sw['terms'][f]['ci_high']:.3f})</td></tr>"
        for f in ["log_pota", "log_fiber", "log_prot", "log_kcal", "SLD012", "phq_mean", "log_mvpa", "sed"]
        if f in sw["terms"] and f in uw.index
    )
    cluster_rows = "\n".join(
        f"<tr><td>К{j + 1}</td><td>{esc(cl['labels'][j])}</td>"
        f"<td>{cl['sizes'][j]:,}</td><td>{cl['obesity_rate'][j] * 100:.0f}%</td></tr>".replace(",", " ")
        for j in range(cl["k"])
    )
    silhouette_rows = "\n".join(
        f"<tr><td>{k}</td><td>{v:.3f}</td></tr>"
        for k, v in cl["silhouette_by_k"].items()
    )
    worst = max(range(cl["k"]), key=lambda j: cl["obesity_rate"][j])
    best = min(range(cl["k"]), key=lambda j: cl["obesity_rate"][j])
    best_k_sil = max(cl["silhouette_by_k"], key=cl["silhouette_by_k"].get)
    best_sil = cl["silhouette_by_k"][best_k_sil]
    pca = eda.get("pca", {})
    pca_load_rows = "\n".join(
        f"<tr><td>{esc(RAW_LABELS.get(f, (f,))[0])}</td>"
        f"<td>{v['PC1']:+.2f}</td><td>{v['PC2']:+.2f}</td></tr>"
        for f, v in pca.get("loadings", {}).items()
    )
    meta = results["meta"]
    meta_rows = "\n".join(
        f"<tr><td>{esc(r['dataset'])}</td><td>{r['n']:,}</td>"
        f"<td>{r['r']:.3f}</td><td>{r['ci_low']:.3f}–{r['ci_high']:.3f}</td></tr>".replace(",", " ")
        for r in meta.get("rows", [])
    )
    harm_rows = "\n".join(
        f"<tr><td>{esc(h['role'])}</td><td>{esc(h['nhanes'])}</td>"
        f"<td>{esc(h['brfss'])}</td><td>{esc(h['ai4'])}</td>"
        f"<td>{esc(h['comparable'])}</td></tr>"
        for h in HARMONISATION
    )

    checker_html = ""
    if checker:
        crit = "".join(
            f"<tr><td>{c['id']}</td><td>{c['status']}</td><td>{c['weight']:.2f}</td></tr>"
            for c in checker["criteria"]
        )
        checker_html = f"""
        <h3>Результат checker</h3>
        <p>Взвешенное соответствие рубрике: <b>{checker['summary']['weighted_compliance']:.2f}</b>.
        Блокеров: <b>{checker['summary']['blockers']}</b>. Это техническая проверка,
        не оценка за практику.</p>
        <table><thead><tr><th>Критерий</th><th>Статус</th><th>Вес</th></tr></thead>
        <tbody>{crit}</tbody></table>
        """

    top_block = max(
        [("питание", primary["blocks"]["питание"][0]), ("сон", primary["blocks"]["сон"][0]),
         ("стресс", primary["blocks"]["стресс"][0]), ("активность", primary["blocks"]["активность"][0])],
        key=lambda x: x[1],
    )[0]
    runtime_txt = f"{runtime_seconds / 60:.1f} мин" if runtime_seconds else "не измерено"
    ranked = sorted(
        [("питание", primary["blocks"]["питание"][0]), ("сон", primary["blocks"]["сон"][0]),
         ("стресс", primary["blocks"]["стресс"][0]), ("активность", primary["blocks"]["активность"][0])],
        key=lambda x: x[1],
        reverse=True,
    )
    ranking_txt = " → ".join(f"{block_labels[b]} {v:.4f}" for b, v in ranked)
    _habit = ["питание", "сон", "активность"]
    _excl = [block_labels[b] for b in _habit if primary["blocks"][b][1] > 0]
    _incl = [block_labels[b] for b in _habit if primary["blocks"][b][1] <= 0]
    zero_txt = (
        (f"95% CI исключает ноль: {', '.join(_excl)}. " if _excl else "")
        + (f"95% CI включает ноль: {', '.join(_incl)}." if _incl else "")
    )

    mlb_section_html = ""
    if stability:
        mlb_section_html = f"""
<div class="card">
{build_report_section(stability)}
</div>
"""
    if mlb_canonical:
        stress_phrase = (
            "слабая положительная связь"
            if phq["direction"] == "positive"
            else "направление не определено: 95% CI включает 1"
        )
        stress_conclusion = (
            f"слабая положительная ассоциация (OR {phq['or_per_sd']:.3f}, "
            f"95% CI {phq['ci_low']:.3f}–{phq['ci_high']:.3f}); нижняя граница CI "
            "близка к 1, поэтому вывод хрупкий"
            if phq["direction"] == "positive"
            else f"точечная ассоциация (OR {phq['or_per_sd']:.3f}, "
            f"95% CI {phq['ci_low']:.3f}–{phq['ci_high']:.3f}), но CI включает 1, "
            "поэтому направление не определено"
        )
        ci_note = (
            f"канонические OR/CI — train-only (n = {nfmt(primary['n_train'])}), test исключён; "
            "полная таблица — <code>out/factors.csv</code>"
        )
    else:
        stress_phrase = (
            "слабая положительная связь"
            if phq["direction"] == "positive"
            else "направление не определено"
        )
        stress_conclusion = (
            f"ассоциация OR {phq['or_per_sd']:.3f} "
            f"(95% CI {phq['ci_low']:.3f}–{phq['ci_high']:.3f})"
        )
        ci_note = "полная таблица — <code>out/factors.csv</code>"

    html = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{block_labels[top_block]} — точечно самый сильный блок, но ранг не устойчив: ассоциация, не причина</title>
<style>
:root {{ --ink:#16202a; --muted:#5b6773; --line:#d9e1e8; --accent:#2f6f4e; --bg:#f6f8fa; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:16px/1.55 -apple-system,Segoe UI,Roboto,Arial,sans-serif; }}
.wrap {{ max-width:1120px; margin:0 auto; padding:32px 20px 64px; }}
header {{ background:linear-gradient(135deg,#16352a,#2f6f4e); color:#fff; border-radius:14px; padding:34px 36px; }}
header h1 {{ margin:0 0 8px; font-size:32px; line-height:1.15; }}
header p {{ margin:6px 0; color:#dcebe3; }}
.badges {{ margin-top:16px; display:flex; flex-wrap:wrap; gap:8px; }}
.badge {{ background:rgba(255,255,255,.14); border:1px solid rgba(255,255,255,.25); padding:4px 10px; border-radius:999px; font-size:13px; }}
.card {{ background:#fff; border:1px solid var(--line); border-radius:12px; padding:24px 26px; margin:18px 0; }}
h2 {{ margin:0 0 12px; font-size:23px; }}
h3 {{ margin:18px 0 8px; font-size:18px; }}
p {{ margin:8px 0; }}
.muted {{ color:var(--muted); }}
.kpi {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:18px 0; }}
.kpi div {{ background:#f0f5f2; border:1px solid #d7e3dc; border-radius:10px; padding:14px; }}
.kpi b {{ display:block; font-size:24px; color:var(--accent); }}
.kpi span {{ font-size:13px; color:var(--muted); }}
.hero {{ display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin:20px 0 0; }}
.hero div {{ background:rgba(255,255,255,.12); border:1px solid rgba(255,255,255,.22); border-radius:10px; padding:14px 16px; }}
.hero b {{ display:block; font-size:34px; line-height:1.05; }}
.hero span {{ font-size:13px; color:#dcebe3; }}
a.badge {{ color:#fff; text-decoration:none; }}
a.badge:hover {{ background:rgba(255,255,255,.22); }}
table {{ width:100%; border-collapse:collapse; margin:10px 0; font-size:14px; }}
th,td {{ border-bottom:1px solid var(--line); padding:8px 9px; text-align:left; vertical-align:top; }}
th {{ background:#f2f5f7; font-weight:600; }}
tr:last-child td {{ border-bottom:0; }}
.note {{ border-left:4px solid #b07a2a; background:#fdf7ec; padding:12px 16px; border-radius:6px; }}
.good {{ border-left-color:var(--accent); background:#eef7f1; }}
img {{ max-width:100%; height:auto; display:block; margin:10px auto; }}
code {{ background:#eef1f4; padding:1px 5px; border-radius:4px; font-size:13px; }}
ul,ol {{ margin:8px 0 8px 20px; }}
li {{ margin:4px 0; }}
.small {{ font-size:13px; }}
@media (max-width:800px) {{ .kpi {{ grid-template-columns:repeat(2,1fr); }} header {{ padding:24px; }} }}
</style>
</head>
<body><div class="wrap">
<header>
  <h1>{block_labels[top_block]} — точечно самый сильный блок привычек, но ранг не устойчив</h1>
  <p>Питание · сон · стресс · физическая активность → ожирение (ИМТ ≥ 30)</p>
  <p class="small">Не доказано: это наблюдательные ассоциации. Причинность, обратная причинность и конфаундеры не исключены.</p>
  <div class="hero">
    <div><b>{primary['model']['roc_auc']:.3f}</b><span>ROC AUC, test</span></div>
    <div><b>{len(primary['features'])}</b><span>факторов в модели</span></div>
    <div><b>{primary['prevalence']*100:.0f}%</b><span>доля с ожирением</span></div>
  </div>
  <div class="badges">
    <span class="badge">NHANES 2017–2018 · основная выборка</span>
    <span class="badge">BRFSS 2024 · репликация</span>
    <span class="badge">AI4FoodDB · внешняя проверка</span>
    <span class="badge">n = {primary['n_model']}</span>
    <a class="badge" href="report_engineer.html">Инженерная версия →</a>
  </div>
</header>

<div class="card">
  <h2>0. Обзор исходных данных</h2>
  <p>Исследование опирается на три <b>независимых</b> массива. Основная модель построена на NHANES 2017–2018: это единственный из трёх источников, где все четыре блока привычек и измеренный ИМТ доступны на одном человеке. BRFSS 2024 и AI4FoodDB проверяют направления связей, но не соединяются с NHANES по участникам.</p>
  <table>
    <thead><tr><th>Массив</th><th>Роль</th><th>Что даёт</th><th>n</th></tr></thead>
    <tbody>
      <tr><td>NHANES 2017–2018</td><td>основная модель</td><td>питание, сон, PHQ-9, активность, измеренные ИМТ/АД/пульс</td><td>{primary['n_model']:,}</td></tr>
      <tr><td>BRFSS 2024</td><td>репликация</td><td>стресс, активность, самоотчётный ИМТ</td><td>{brfss['n']:,}</td></tr>
      <tr><td>AI4FoodDB</td><td>внешняя проверка</td><td>DASS-21, сон, IPAQ, антропометрия</td><td>{ai4['n']}</td></tr>
    </tbody>
  </table>
  <img src="data:image/png;base64,{figs['overview']}" alt="Обзор выборки, исхода и пропусков">
  <p class="small muted">Слева — путь выборки: {prep['n_raw']:,} строк в исходном файле → {len(prep['clean']):,} после очистки → {primary['n_model']:,} в модели. В центре — баланс целевого исхода. Справа — крупнейшие пропуски до complete-case.</p>
</div>

<div class="card">
  <h2>0.1. Цель и проблема</h2>
  <p><b>Проблема.</b> Ожирение — многофакторное состояние, и на практике трудно понять, какие именно привычки связаны с ним сильнее: питание, сон, стресс или активность. Без такого сравнения профилактика распыляется на всё сразу, а выводы часто делаются по одному признаку без поправки на возраст, пол и социальные факторы.</p>
  <p><b>Цель.</b> Оценить <b>направление, силу и устойчивость</b> связи четырёх блоков привычек с ожирением (ИМТ ≥ 30) на репрезентативной по измерениям выборке NHANES; для каждого фактора дать OR, 95% CI и permutation-вклад, а ранжирование блоков проверить на устойчивость.</p>
  <p><b>Гипотезы и критерий опровержения.</b></p>
  <ul>
    <li><b>H1.</b> Питание имеет больший permutation-вклад, чем сон, стресс и активность. Критерий: 95% CI парной bootstrap-разности ΔAUC (питание − блок, на одних и тех же ресэмплах test) не включает 0 для сна, стресса и активности. Исходный критерий «CI не пересекаются» заменён: он косвенный и консервативный.</li>
    <li><b>H2.</b> PHQ-9 положительно связан с ожирением. Критерий: OR &gt; 1 и 95% CI не включает 1. Если включает — направление не определено.</li>
    <li><b>H3.</b> Направление связи активности с ожирением воспроизводится в BRFSS 2024 и AI4FoodDB. Критерий: OR &lt; 1 и 95% CI не включает 1 хотя бы в двух массивах; иначе — не воспроизведено. Исходный критерий «совпадение знака» ужесточён: знак при CI, включающем 1, не информативен.</li>
  </ul>
  <p><b>Вопросы исследования.</b></p>
  <ol>
    <li>Какой блок привычек точечно сильнее связан с ожирением и устойчив ли этот ранг?</li>
    <li>Какие отдельные факторы имеют направление, не включающее 1 в 95% CI?</li>
    <li>Воспроизводятся ли направления в BRFSS 2024 и AI4FoodDB?</li>
    <li>Какие устойчивые когорты привычек можно выделить и как в них различается доля ожирения?</li>
  </ol>
  <p><b>Что это даёт.</b> Результат — не причинный вывод и не рекомендация, а <b>карта гипотез</b>: какие блоки и факторы стоит проверять в продольных исследованиях и на каких группах строить профилактику. Это помогает сузить пространство гипотез и честно показать, где данные не позволяют утверждать направление.</p>
  <div class="note">Наблюдательные данные: все утверждения — ассоциации. Причинность, обратная причинность и конфаундеры не исключены.</div>
</div>

<div class="card">
  <h2>Коротко</h2>
  <ul>
    <li><b>Наибольшая точечная важность — {block_labels[top_block].lower()}</b>: {primary['blocks'][top_block][0]:.4f} ROC AUC (95% CI {primary['blocks'][top_block][1]:.4f}–{primary['blocks'][top_block][2]:.4f}). Интервалы питания, сна и активности пересекаются, поэтому ранг между ними не объявляем. Блок контроля (возраст, раса и др.) ещё сильнее и служит ориентиром.</li>
    <li><b>Питание.</b> Калий как прокси овощей и фруктов: OR {pota['or_per_sd']:.3f} ({pota['ci_low']:.3f}–{pota['ci_high']:.3f}); жиры: OR {fat['or_per_sd']:.3f} ({fat['ci_low']:.3f}–{fat['ci_high']:.3f}); клетчатка: OR {fiber['or_per_sd']:.3f} ({fiber['ci_low']:.3f}–{fiber['ci_high']:.3f}).</li>
    <li><b>Сон.</b> Диагноз нарушения сна: OR {sleep_dx['or_per_sd']:.3f} ({sleep_dx['ci_low']:.3f}–{sleep_dx['ci_high']:.3f}); длительность: OR {sleep_h['or_per_sd']:.3f} ({sleep_h['ci_low']:.3f}–{sleep_h['ci_high']:.3f}) — направление длительности не определено.</li>
    <li><b>Стресс.</b> Прокси PHQ-9: OR {phq['or_per_sd']:.3f} ({phq['ci_low']:.3f}–{phq['ci_high']:.3f}) — {stress_phrase}; permutation-вклад блока неотличим от нуля.</li>
    <li><b>Активность.</b> Сидячее время: OR {sed['or_per_sd']:.3f} ({sed['ci_low']:.3f}–{sed['ci_high']:.3f}); MVPA: OR {mvpa['or_per_sd']:.3f} ({mvpa['ci_low']:.3f}–{mvpa['ci_high']:.3f}) — неясно.</li>
    <li>Модель умеренно лучше константы: AUC {primary['model']['roc_auc']:.3f} против 0.500; это описательная, а не прогностическая модель.</li>
    <li>Внешние массивы: в BRFSS высокий стресс OR {brfss['terms']['high_stress']['or']:.2f} ({brfss['terms']['high_stress']['ci_low']:.2f}–{brfss['terms']['high_stress']['ci_high']:.2f}), активность OR {brfss['terms']['active']['or']:.2f} ({brfss['terms']['active']['ci_low']:.2f}–{brfss['terms']['active']['ci_high']:.2f}); в AI4FoodDB связь стресса не определена (OR {ai4['terms']['stress_score']['or']:.2f}, CI включает 1).</li>
  </ul>
  <div class="note"><b>Осторожно:</b> калории и вода показывают обратные/неожиданные направления. Это типично для самоотчёта и наблюдательных данных: недоучёт еды у людей с ожирением и обратная причинность. Мы не интерпретируем это как защитный эффект.</div>
  <div class="note"><b>Как читать OR питания.</b> Калории, белки, жиры, углеводы, клетчатка, калий и вода входят в модель одновременно и сильно коррелируют (VIF калорий на train = {primary['vif']['log_kcal']:.1f}; жиров {primary['vif']['log_fat']:.1f}, углеводов {primary['vif']['log_carb']:.1f}). Поэтому каждый OR — это связь «при тех же остальных нутриентах»: OR белка означает «больше белка при тех же калориях, жирах и углеводах» (эффект замещения), а не просто «больше белка». OR калорий при таком наборе не интерпретируется. Блок «питание» содержит {len(primary['blocks_cols']['питание'])} признаков против {len(primary['blocks_cols']['стресс'])} у стресса, поэтому его permutation-вклад структурно больше.</div>
</div>

<div class="card">
  <h2>1. Вопрос и данные</h2>
  <p><b>Вопрос.</b> Насколько сильно питание, сон, стресс и активность связаны с показателями здоровья и какой блок сильнее? Основной исход — ожирение (ИМТ ≥ 30), измеренный в NHANES. Дополнительно: гипертензия (130/80; чувствительность 140/90), пульс ≥80 (чувствительность &gt;90), диагностированное нарушение сна.</p>
  <table>
    <thead><tr><th>Массив</th><th>Роль</th><th>Что даёт</th><th>Лицензия</th></tr></thead>
    <tbody>
      <tr><td>NHANES 2017–2018</td><td>основная модель</td><td>питание, сон, PHQ-9, активность, ИМТ, давление, пульс</td><td>public domain</td></tr>
      <tr><td>BRFSS 2024</td><td>репликация</td><td>стресс, активность, ИМТ (нет сна и макронутриентов)</td><td>public domain</td></tr>
      <tr><td>AI4FoodDB</td><td>внешняя проверка</td><td>DASS-21, сон, IPAQ, ИМТ; n≈100</td><td>CC BY-NC-ND 4.0</td></tr>
    </tbody>
  </table>
  <p class="small muted">Три массива нельзя соединить по участникам: это независимые выборки. Поэтому сравнение факторов идёт внутри NHANES, а BRFSS/AI4FoodDB проверяют устойчивость направлений.</p>
  <h3>1.1. Гармонизация массивов</h3>
  <p class="small">Таблица соответствия: что измерено в каждом массиве и что сопоставимо. Общий эффект считается только по сопоставимым переменным; сравнение NHANES/BRFSS/AI4FoodDB — косвенное.</p>
  <table><thead><tr><th>Блок</th><th>NHANES 2017–2018</th><th>BRFSS 2024</th><th>AI4FoodDB</th><th>Сопоставимость</th></tr></thead><tbody>{harm_rows}</tbody></table>
</div>

<div class="card">
  <h2>2. Паспорт и очистка</h2>
  <p>Ссылки, лицензии, единицы, невозможные значения и sha256 — в <code>data/PASSPORT.md</code>. Пропуски не заполнялись средним: для модели использован complete-case.</p>
  <table><thead><tr><th>Шаг</th><th>n</th><th>Удалено</th></tr></thead><tbody>{steps_rows}</tbody></table>
  <p class="small">Пропуски до complete-case (показаны только переменные с пропусками):</p>
  <table><thead><tr><th>Переменная</th><th>Пропусков, %</th></tr></thead><tbody>{miss_rows}</tbody></table>
  <details><summary>Типы признаков после очистки</summary>
    <table><thead><tr><th>Признак</th><th>Тип</th><th>Роль</th></tr></thead><tbody>{dtype_rows}</tbody></table>
  </details>
  <p class="small">Выбросы — значения вне физически возможного диапазона по единицам измерения:</p>
  <table><thead><tr><th>Переменная</th><th>Правило</th><th>Удалено (вне диапазона)</th><th>Пропусков оставлено</th></tr></thead><tbody>{outlier_rows}</tbody></table>
  <p class="small">Итог: {prep['n_raw']:,} строк в исходном файле → {primary['n_model']:,} в модели; событий {primary['events']:,} ({primary['prevalence']*100:.1f}%). Дубликатов по <code>SEQN</code> нет.</p>
  <img src="data:image/png;base64,{figs['dist']}" alt="Распределения ключевых переменных">
  <p class="small muted">Красная линия — порог: ИМТ 30 (исход), сон 7 ч, PHQ-9 1, MVPA 150 мин/нед (традиционные сравнения).</p>
</div>

<div class="card">
  <h2>2.1. EDA: описательные статистики, boxplot, корреляции</h2>
  <p>Ниже — разведочный анализ <b>до</b> модели на выборке после очистки (n = {eda['n']:,}; до complete-case). Распределения, разброс по группам ожирения и корреляционная матрица. p — сырые, q — Benjamini–Hochberg FDR внутри каждой таблицы; это описательный шаг, а не подтверждающая проверка.</p>
  <h3>Описательные статистики</h3>
  <table><thead><tr><th>Переменная</th><th>n</th><th>Пропуски</th><th>Медиана (IQR)</th><th>Среднее ± SD</th><th>Мин – макс</th></tr></thead><tbody>{desc_rows}</tbody></table>
  <img src="data:image/png;base64,{figs['box']}" alt="Boxplot привычек по статусу ожирения">
  <p class="small muted">Boxplot: 1–99% для отображения, тесты — на полных данных. Красная линия — медиана.</p>
  <img src="data:image/png;base64,{figs['corr']}" alt="Корреляционная матрица">
  <p class="small muted">Spearman: устойчив к выбросам и нелинейности; ИМТ и ожирение включены для ориентира.</p>
  <h3>Корреляции с ИМТ и ожирением</h3>
  <table><thead><tr><th>Переменная</th><th>ρ с ИМТ</th><th>p</th><th>q (BH)</th><th>ρ с ожирением</th><th>p</th><th>q (BH)</th></tr></thead><tbody>{spear_rows}</tbody></table>
  <h3>Связь категориальных контролей с ожирением</h3>
  <table><thead><tr><th>Переменная</th><th>n</th><th>χ²</th><th>p</th><th>q (BH)</th><th>Cramér's V</th></tr></thead><tbody>{chi_rows}</tbody></table>
  <div class="note">Корреляции и χ² не учитывают конфаундеры. Например, возраст связан и с ИМТ, и с привычками, поэтому «сырая» связь может исчезнуть в модели.</div>
</div>

<div class="card">
  <h2>2.2. PCA и корреляции</h2>
  <p>PCA на полных строках ({pca['n']:,} наблюдений): PC1 объясняет {pca['explained'][0]*100:.0f}% дисперсии, PC2 — {pca['explained'][1]*100:.0f}%, вместе — {pca['cumulative'][1]*100:.0f}%. Если первые две компоненты объясняют меньше половины, одной сводной шкалой набор не описать.</p>
  <img src="data:image/png;base64,{figs['pca']}" alt="PCA: scree и нагрузки">
  <table><thead><tr><th>Признак</th><th>PC1</th><th>PC2</th></tr></thead><tbody>{pca_load_rows}</tbody></table>
  <p class="small muted">Нагрузки — вклад стандартизованных признаков в компоненты. Компоненты нельзя сравнивать между NHANES, BRFSS и AI4FoodDB: разные наборы и шкалы переменных. Это описательный шаг, не модель.</p>
</div>

<div class="card">
  <h2>2.3. Кластерный анализ: когорты привычек</h2>
  <p>Чтобы увидеть не отдельные факторы, а <b>сочетания привычек</b>, мы кластеризовали модельную выборку методом k-means по стандартизованным признакам четырёх блоков (питание, сон, стресс, активность). Число кластеров <b>k = {cl['k']}</b> выбрано для интерпретируемости: максимум silhouette достигается при k = {best_k_sil} ({best_sil:.3f}), но такое разбиение делит выборку в основном по калорийности. Для k = {cl['k']} silhouette = {cl['silhouette']:.3f}, поэтому границы когорт — разведочные, а не жёсткие.</p>
  <table><thead><tr><th>Когорта</th><th>Описание</th><th>n</th><th>Ожирение</th></tr></thead><tbody>{cluster_rows}</tbody></table>
  <img src="data:image/png;base64,{figs['cluster']}" alt="Когорты привычек: PCA-скаттер и доля ожирения">
  <p class="small muted">Слева — проекция PCA: точки — участники, цвет — когорта, выпуклые области — границы кластеров, звёзды — центроиды. Справа — доля ожирения по когортам. Области на скаттере описательные, а не диагностические.</p>
  <img src="data:image/png;base64,{figs['cluster_profile']}" alt="Профили когорт">
  <p class="small muted">Тепловая карта: средние признаки когорты в z-оценках относительно всей выборки. Красное — выше среднего, синее — ниже.</p>
  <details><summary>Silhouette по числу кластеров</summary>
    <table><thead><tr><th>k</th><th>silhouette</th></tr></thead><tbody>{silhouette_rows}</tbody></table>
  </details>
  <p class="small"><b>Устойчивость разбиения.</b> ARI к базовому разбиению: по 10 seed'ам — {st['ari_seed_mean']:.2f} в среднем (мин {st['ari_seed_min']:.2f}); по 10 подвыборкам 80% — {st['ari_subsample_mean']:.2f} в среднем (мин {st['ari_subsample_min']:.2f}). ARI ≈ 1 означает почти то же разбиение; значения ниже 0.8 указывали бы на нестабильные когорты.</p>
  <div class="note">Когорты — описательные комбинации привычек, а не причинные типы. Различия в доле ожирения между ними — ассоциации; малый silhouette означает, что границы могут смещаться при другой выборке.</div>
</div>

<div class="card">
  <h2>3. Четыре блока признаков</h2>
  <table>
    <thead><tr><th>Блок</th><th>Признаки</th><th>Смысл</th></tr></thead>
    <tbody>
      <tr><td>Питание</td><td>калории, белок, жиры, углеводы, клетчатка, калий, вода</td><td>энергия и качество рациона; калий — прокси овощей и фруктов</td></tr>
      <tr><td>Сон</td><td>длительность, восстановление, диагноз нарушения сна</td><td>количество и качество сна</td></tr>
      <tr><td>Стресс</td><td>средний балл PHQ-9</td><td>эмоциональный дистресс как прокси стресса</td></tr>
      <tr><td>Активность</td><td>MVPA, сидячее время</td><td>движение и малоподвижность</td></tr>
      <tr><td>Контроль</td><td>возраст, пол, раса, образование, курение</td><td>поправка на конфаундеры</td></tr>
    </tbody>
  </table>
  <p class="small muted">Полное соответствие колонок — в <code>out/feature_map.json</code>.</p>
</div>

<div class="card">
  <h2>4. Метод</h2>
  <ol>
    <li>Паспорт и проверка sha256; фиксация единиц и невозможных значений.</li>
    <li>Очистка: типы, дубликаты, пропуски, выбросы; без заполнения средним.</li>
    <li>Baseline: константная доля положительного класса.</li>
    <li>Логистическая регрессия: стандартизация чисел, one-hot категорий, стратифицированный split 75/25, seed 42, 5-fold CV.</li>
    <li>Permutation importance: 1000 перестановок, отдельно закодированные признаки и целые блоки; 95% CI — перцентили.</li>
    <li>Bootstrap 1000 ресэмплов для коэффициентов и OR; направление и сила по CI.</li>
    <li>Традиционный анализ: доли, χ², простые OR, счёт из четырёх флагов.</li>
  </ol>
</div>

<div class="card">
  <h2>5. Результаты модели</h2>
  <div class="kpi">
    <div><b>{primary['model']['roc_auc']:.3f}</b><span>ROC AUC, test</span></div>
    <div><b>{primary['cv_mean']:.3f}</b><span>CV AUC (5-fold)</span></div>
    <div><b>{primary['model']['brier']:.3f}</b><span>Brier score</span></div>
    <div><b>{primary['prevalence']*100:.0f}%</b><span>доля ожирения</span></div>
  </div>
  <table><thead><tr><th>Модель</th><th>ROC AUC (95% CI)</th><th>PR AUC</th><th>F1</th><th>Accuracy</th><th>Balanced acc.</th><th>Log loss</th><th>Brier</th><th>Калибровка, slope / ECE</th></tr></thead>
  <tbody>
    <tr><td>Baseline (доля класса)</td><td>{primary['baseline']['roc_auc']:.3f}</td><td>{primary['baseline']['pr_auc']:.3f}</td><td>{primary['baseline'].get('f1', float('nan')):.3f}</td><td>{primary['baseline']['accuracy']:.3f}</td><td>{primary['baseline']['balanced_accuracy']:.3f}</td><td>{primary['baseline']['log_loss']:.3f}</td><td>{primary['baseline']['brier']:.3f}</td><td>—</td></tr>
    <tr><td>Логистическая регрессия</td><td>{primary['model']['roc_auc']:.3f} ({primary['model']['auc_ci'][0]:.3f}–{primary['model']['auc_ci'][1]:.3f})</td><td>{primary['model']['pr_auc']:.3f}</td><td>{primary['model']['f1']:.3f}</td><td>{primary['model']['accuracy']:.3f}</td><td>{primary['model']['balanced_accuracy']:.3f}</td><td>{primary['model']['log_loss']:.3f}</td><td>{primary['model']['brier']:.3f}</td><td>{primary['model']['calibration']['slope']:.2f} / {primary['model']['calibration']['ece']:.3f}</td></tr>
  </tbody></table>
  <img src="data:image/png;base64,{figs['roc']}" alt="ROC">
  <img src="data:image/png;base64,{figs['calibration']}" alt="Калибровка">
  <p class="small muted">Калибровка: предсказанная вероятность против наблюдаемой доли; идеал — диагональ. ECE = {primary['model']['calibration']['ece']:.3f}, slope = {primary['model']['calibration']['slope']:.2f}.</p>
  <p class="small">AUC {primary['model']['roc_auc']:.3f} — умеренная дискриминация. Этого достаточно, чтобы сравнивать вклады блоков, но недостаточно для индивидуального прогноза.</p>
  <h3>5.1. Чувствительность к survey-весам</h3>
  <p>Основные оценки — без весов, чтобы сохранить простой complete-case дизайн. Для проверки чувствительности используем <code>WTDRD1</code> — вес 24-ч дневника дня 1, потому что модель использует диету (самая малая подвыборка); аналитическая выборка оценивается как domain полного дизайна NHANES: доля ожирения меняется с {sw['prevalence_unweighted']*100:.1f}% до {sw['prevalence_weighted']*100:.1f}%. OR ниже — design-based: Taylor linearization по стратам/PSU, t-CI (df = {sw['df_design']}); это оценка с учётом дизайна, а не только весов.</p>
  <table><thead><tr><th>Фактор</th><th>OR на 1 SD без весов (95% CI)</th><th>OR на 1 SD с WTDRD1 (95% CI)</th></tr></thead><tbody>{sw_rows}</tbody></table>
</div>

{mlb_section_html}

<div class="card">
  <h2>6. Факторы: направление, сила, 95% CI</h2>
  <img src="data:image/png;base64,{figs['blocks']}" alt="Важность блоков">
  <table><thead><tr><th>Блок</th><th>Δ AUC</th><th>95% CI</th></tr></thead><tbody>{block_rows}</tbody></table>
  <p>Ранжирование по точечным оценкам: {ranking_txt}. {zero_txt} Интервалы пересекаются, а парная bootstrap-разность ΔAUC с питанием — в проверке H1, поэтому превосходство одного блока над другим не доказано. CI — bootstrap строк test + permutation (учитывает выборочную неопределённость test, а не только шум перестановок). У стресса CI {primary['blocks']['стресс'][1]:.4f}–{primary['blocks']['стресс'][2]:.4f} — вклад неотличим от нуля. Контроль (возраст, раса и др.) ожидаемо важен и служит ориентиром.</p>
  <img src="data:image/png;base64,{figs['forest']}" alt="Forest plot">
  <table><thead><tr><th>Фактор</th><th>Блок</th><th>OR (95% CI)</th><th>Направление</th><th>Сила</th><th>Δ AUC</th></tr></thead><tbody>{factors_rows}</tbody></table>
  <p class="small muted">OR — на 1 SD для числовых признаков (после log1p) и «уровень против референса» для категорий. {ci_note}.</p>
  <h3>Вторичные исходы</h3>
  <table><thead><tr><th>Исход</th><th>n</th><th>Доля событий</th><th>AUC</th></tr></thead><tbody>{sec_rows}</tbody></table>
  <p class="small muted">Secondary: гипертензия 130/80, пульс ≥80, диагностированное нарушение сна. Sensitivity: гипертензия 140/90 и пульс &gt;90.</p>
</div>

<div class="card">
  <h2>7. Традиционный способ</h2>
  <p>До ML ту же задачу решали бы таблицами сопряжённости: сравнивали долю ожирения в группах по одному фактору, считали простой OR и χ². Ниже — именно такой анализ, без поправок и взаимодействий.</p>
  <table><thead><tr><th>Фактор</th><th>Сравнение</th><th>Ожирение в группе</th><th>Ожирение в референсе</th><th>OR (95% CI)</th><th>p</th></tr></thead><tbody>{trad_rows}</tbody></table>
  <img src="data:image/png;base64,{figs['trad']}" alt="Традиционный анализ">
  <h3>Непараметрические тесты и ANOVA</h3>
  <p class="small">Mann–Whitney U сравнивает распределение признака у людей с ожирением и без; rank-biserial — размер эффекта (положительный = выше в группе ожирения). Kruskal–Wallis — непараметрический аналог ANOVA по группам образования. ANOVA — сравнение среднего ИМТ по клинически осмысленным группам.</p>
  <table><thead><tr><th>Признак</th><th>Медиана, нет ожирения</th><th>Медиана, ожирение</th><th>Разница</th><th>Rank-biserial</th><th>p (Mann–Whitney)</th><th>q (BH)</th></tr></thead><tbody>{mw_rows}</tbody></table>
  <table><thead><tr><th>Признак</th><th>n</th><th>Групп</th><th>H</th><th>p (Kruskal–Wallis)</th><th>q (BH)</th></tr></thead><tbody>{kw_rows}</tbody></table>
  <table><thead><tr><th>Сравнение</th><th>n</th><th>Групп</th><th>F</th><th>p (ANOVA)</th><th>q (BH)</th></tr></thead><tbody>{anova_rows}</tbody></table>
  <h3>Счёт неблагоприятных признаков</h3>
  <p>Складываем четыре флага: низкая клетчатка, сон &lt;7 ч, PHQ-9 ≥1, активность &lt;150 мин/нед.</p>
  <table><thead><tr><th>Число флагов</th><th>n</th><th>Ожирение</th></tr></thead><tbody>{score_rows}</tbody></table>
  <p><b>Сравнение:</b> AUC счёта = {trad['auc_score']:.3f}; логит на четырёх флагах (CV) = {trad['auc_flags_cv']:.3f}; полная модель (CV) = {trad['auc_full_cv']:.3f}. Разница показывает, что ML добавляет немного, в основном за счёт совместного учёта и градаций признаков, а не «магии».</p>
  <div class="note">Традиционный способ прозрачен и удобен для коммуникации, но страдает от конфаундеров: например, короткий сон чаще встречается у людей с ожирением, и без поправок легко переоценить связь.</div>
  <h3>Сколько это стоит</h3>
  <ul>
    <li>По методике практикума: вручную ≈ <b>2 ч 10 мин</b>, агент ≈ <b>6 мин</b>, ≈ <b>6 тыс. токенов</b>.</li>
    <li>Фактический прогон конвейера на этой машине: <b>{runtime_txt}</b> (включает 1000 bootstrap и 1000 permutation-повторов).</li>
    <li>Вручную для этой работы: ~2–3 ч (оценка: выгрузка, чистка, проверка кода глазами).</li>
    <li>Токены агентской сессии: учитываются харнесом OpenCode, в отчёт автоматически не переносятся; фактические числа — в <code>review/llm_report_review.md</code>.</li>
  </ul>
</div>

<div class="card">
  <h2>8. Проверка на других массивах</h2>
  <h3>BRFSS 2024 · n = {brfss['n']:,}</h3>
  <p>Модель: ожирение ~ высокий стресс (≥14 дней плохого психического здоровья) + активность + возраст, пол, раса, образование, доход, курение. AUC in-sample = {brfss['auc']:.3f}; CV AUC = {brfss['auc_cv']:.3f}.</p>
  <table><thead><tr><th>Фактор</th><th>OR (95% CI)</th><th>p</th></tr></thead><tbody>
    <tr><td>Высокий стресс</td><td>{brfss['terms']['high_stress']['or']:.2f} ({brfss['terms']['high_stress']['ci_low']:.2f}–{brfss['terms']['high_stress']['ci_high']:.2f})</td><td>{phtml(brfss['terms']['high_stress']['p'])}</td></tr>
    <tr><td>Физическая активность</td><td>{brfss['terms']['active']['or']:.2f} ({brfss['terms']['active']['ci_low']:.2f}–{brfss['terms']['active']['ci_high']:.2f})</td><td>{phtml(brfss['terms']['active']['p'])}</td></tr>
  </tbody></table>
  <p class="small">С весами <code>_LLCPWT</code>: доля ожирения {brfss['weighted']['prevalence_unweighted']*100:.1f}% → {brfss['weighted']['prevalence_weighted']*100:.1f}%; OR стресса {brfss['weighted']['terms']['high_stress']['or']:.2f} ({brfss['weighted']['terms']['high_stress']['ci_low']:.2f}–{brfss['weighted']['terms']['high_stress']['ci_high']:.2f}), активности {brfss['weighted']['terms']['active']['or']:.2f} ({brfss['weighted']['terms']['active']['ci_low']:.2f}–{brfss['weighted']['terms']['active']['ci_high']:.2f}). SE design-based (Taylor, страты/PSU, t-CI); df = {brfss['weighted']['df_design']}; в публичном BRFSS _PSU уникален, поэтому кластер-робастность ограничена.</p>
  <p class="small muted">{brfss['note']}</p>

  <h3>AI4FoodDB · n = {ai4['n']}</h3>
  <p>Логит с DASS-21 стрессом, сном, IPAQ, водой и возрастом; CV AUC = {ai4['auc_cv']:.3f}. Выборка мала (n={ai4['n']}), CV AUC ниже 0.5 — модель не лучше случайной; интерпретация только как разведочная.</p>
  <table><thead><tr><th>Фактор</th><th>OR на 1 SD (95% CI)</th><th>p</th></tr></thead><tbody>
    <tr><td>Стресс (DASS-21)</td><td>{ai4['terms']['stress_score']['or']:.2f} ({ai4['terms']['stress_score']['ci_low']:.2f}–{ai4['terms']['stress_score']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['stress_score']['p'])}</td></tr>
    <tr><td>Сон, часы</td><td>{ai4['terms']['sleep_hours']['or']:.2f} ({ai4['terms']['sleep_hours']['ci_low']:.2f}–{ai4['terms']['sleep_hours']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['sleep_hours']['p'])}</td></tr>
    <tr><td>Активность (IPAQ MET)</td><td>{ai4['terms']['log_met']['or']:.2f} ({ai4['terms']['log_met']['ci_low']:.2f}–{ai4['terms']['log_met']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['log_met']['p'])}</td></tr>
    <tr><td>Вода (л)</td><td>{ai4['terms']['water_l']['or']:.2f} ({ai4['terms']['water_l']['ci_low']:.2f}–{ai4['terms']['water_l']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['water_l']['p'])}</td></tr>
  </tbody></table>
  <p class="small muted">DS2 insomnia/somnolence: {ai4['sleep_disturbance']['event_rate']*100:.0f}% (n={ai4['sleep_disturbance']['n']}); внешний secondary, не primary. {ai4['note']}</p>
  <h3>AI4FoodDB V0: метки из паспорта (external)</h3>
  <table><thead><tr><th>Метка</th><th>n</th><th>Доля «1»</th><th>Порог</th></tr></thead><tbody>{ai4_v0_rows}</tbody></table>
  <p class="small muted">Эти метки — AI4FoodDB baseline V0 (n≈100), не NHANES. Они не используются как primary: выборка мала и интервенционная; пороги совпадают с корневым PASSPORT.md.</p>
</div>

<div class="card">
  <h2>8.1. Мета-анализ: активность и ИМТ</h2>
  <p>Один и тот же вопрос — связь активности с ИМТ — можно оценить в трёх массивах. Шкалы разные (log MVPA, бинарная активность, log IPAQ MET), поэтому сравнение <b>косвенное</b>. Ниже — корреляции и pooled-оценки Fisher-z.</p>
  <img src="data:image/png;base64,{figs['meta']}" alt="Forest plot: активность и ИМТ">
  <table><thead><tr><th>Массив</th><th>n</th><th>r</th><th>95% CI</th></tr></thead><tbody>{meta_rows}</tbody></table>
  <table><thead><tr><th>Модель</th><th>r</th><th>95% CI</th></tr></thead><tbody>
    <tr><td>Fixed effects</td><td>{meta['fixed']['r']:.3f}</td><td>{meta['fixed']['ci_low']:.3f}–{meta['fixed']['ci_high']:.3f}</td></tr>
    <tr><td>Random effects (DL, CI — HKSJ)</td><td>{meta['random']['r']:.3f}</td><td>{meta['random']['ci_low']:.3f}–{meta['random']['ci_high']:.3f}</td></tr>
  </tbody></table>
  <p class="small">Q = {meta['q']:.2f}, df = {meta['df']}, p(Q) = {meta['p_q']:.3f}, I² = {meta['i2']:.0f}%, τ² = {meta['tau2']:.4f}. {meta['note']}</p>
  <div class="note">Высокий I² означает, что общий эффект неоднороден и pooled-оценку нельзя читать как единый эффект для всех популяций.</div>
</div>

<div class="card">
  <h2>9. Ограничения</h2>
  <ul>
    <li>Наблюдательные данные: ассоциации не доказывают причинность; возможны конфаундеры и обратная причинность.</li>
    <li>NHANES: один 24-часовой дневник питания, самоотчёт о сне, стресс — прокси PHQ-9, а не шкала стресса.</li>
    <li>Полная модель требует complete-case: из {prep['n_raw']:,} строк в неё вошло {primary['n_model']:,}; остальные исключены по возрасту вне 20–79, беременности, неполному дневнику питания и пропускам в признаках. Выборка смещена в сторону тех, у кого есть все измерения.</li>
    <li>BRFSS и AI4FoodDB — независимые выборки; их нельзя соединить с NHANES по людям. AI4FoodDB мал (n={ai4['n']}) и интервенционный.</li>
    <li>Питание измерено с ошибкой; калории и вода могут отражать недоучёт и размер тела, поэтому их OR не следует читать как «эффект».</li>
    <li><b>Перенос на другие популяции не проверен.</b> В демонстрационном наборе MIPT-12 было 374 человека; здесь NHANES n = {primary['n_model']:,} — другая выборка и другое измерение.</li>
  </ul>
</div>

<div class="card">
  <h2>10. Выводы-гипотезы</h2>
  <ol>
    <li><b>Питание — точечно самый сильный блок привычек</b> в этой выборке, но парная разность ΔAUC с другими блоками не везде исключает 0 (см. H1), а его CI пересекается с CI сна и активности: ранг не устойчив. Гипотеза для проверки: качество рациона (калий/овощи-фрукты, жиры, клетчатка) может быть связано с ожирением сильнее, чем сон, стресс и активность.</li>
    <li><b>У сна связь с ожирением сильнее для диагностированного нарушения сна</b> (OR {sleep_dx['or_per_sd']:.2f}, 95% CI {sleep_dx['ci_low']:.2f}–{sleep_dx['ci_high']:.2f}), чем для длительности (OR {sleep_h['or_per_sd']:.2f}, CI включает 1); это ассоциация, требующая продольной проверки.</li>
    <li><b>У активности связь с ожирением наблюдается в основном для сидячего времени</b>: OR {sed['or_per_sd']:.2f} ({sed['ci_low']:.2f}–{sed['ci_high']:.2f}); MVPA — OR {mvpa['or_per_sd']:.2f} ({mvpa['ci_low']:.2f}–{mvpa['ci_high']:.2f}). Это может быть следствием измерения и обратной причинности.</li>
    <li><b>Стресс-прокси:</b> в NHANES {stress_conclusion}; в BRFSS (OR {brfss['terms']['high_stress']['or']:.2f}) связь положительная, но permutation-вклад блока в NHANES неотличим от нуля, а в AI4FoodDB связь не определена. Гипотеза: связь слабая, возможно нелинейная, и требует лучшей шкалы стресса.</li>
    <li><b>Когорты привычек.</b> K-means (k = {cl['k']}) выделил {cl['k']} описательные когорты. Самая высокая доля ожирения — «{esc(cl['labels'][worst])}» ({cl['obesity_rate'][worst] * 100:.0f}%), самая низкая — «{esc(cl['labels'][best])}» ({cl['obesity_rate'][best] * 100:.0f}%). Это описательное различие: когорты не являются причинными типами, а silhouette = {cl['silhouette']:.3f} невысок, поэтому границы разведочные.</li>
    <li>Все утверждения — ассоциации. Для причинных выводов нужны продольные данные, инструменты и контроль конфаундеров.</li>
  </ol>
  <h3>Проверка гипотез</h3>
  <ul>
    <li>{hv['h1']}</li>
    <li>{hv['h2']}</li>
    <li>{hv['h3']}</li>
  </ul>
  <h3>Как это помогает решить проблему</h3>
  <p>Работа даёт <b>приоритеты для проверки</b>: питание — точечно самый сильный блок, но ранг не устойчив; поэтому в профилактике нельзя опираться только на один блок. Когорты показывают, что высокий стресс и малоподвижность сочетаются с наибольшей долей ожирения, а низкий стресс и хороший сон — с наименьшей. Это не доказательство причинности, но <b>сужает пространство гипотез</b>: следующие шаги — продольные данные, лучшие шкалы стресса и проверка когорт на независимых выборках. Для практики это означает, что сравнивать блоки и когорты нужно честно, с 95% CI и оговоркой о наблюдательном дизайне.</p>
</div>

<div class="card">
  <h2>11. Воспроизводимость и проверка</h2>
  <p>Seed = {SEED}; версии: pandas {pd.__version__}, numpy {np.__version__}, scikit-learn {__import__('sklearn').__version__}. Запуск: <code>python analysis.py</code>. Данные: <code>data/fetch.py</code> / <code>data/fetch.sh</code>; хеши — в паспорте.</p>
  <p>Артефакты: <code>out/metrics.json</code>, <code>out/factors.csv</code>, <code>out/harmonisation.csv</code>, <code>out/notebook_run.json</code>, <code>out/figures/</code>, <code>report/report.html</code>. Заморозка КТ-2: <code>data/processed/nhanes_freeze.json</code> (n = {freeze['n']:,}, sha256 датасета).</p>
  <p class="small">ML-A handover для ML-B: <code>handover/CARD.md</code>, <code>handover/contract.json</code>, <code>handover/model.joblib</code>.</p>
  <p>Инженерная версия того же результата: <a href="report_engineer.html">report/report_engineer.html</a>.</p>
  <h3>Проверка через LLM</h3>
  <p class="small">Отчёт прогнан через LLM-ревью 2026-11-25: исправлены экранирование символа «&lt;» в таблицах, дублирование permutation importance у категориальных уровней и формулировка ограничения по complete-case. Журнал — <code>review/llm_report_review.md</code>.</p>
  {checker_html}
  <p class="small muted">Оценку за практику ставит человек. Checker проверяет только соответствие рубрике.</p>
</div>
</div></body></html>"""
    (REPORT / "report.html").write_text(html, encoding="utf-8")
    build_engineer_report(results, figs, runtime_seconds=runtime_seconds, checker=checker)


def build_engineer_report(results, figs, runtime_seconds=None, checker=None):
    """Engineering-style report: same numbers, denser tables, monospace metadata."""
    primary = results["primary"]
    trad = results["traditional"]
    prep = results["prep"]
    brfss = results["brfss"]
    ai4 = results["ai4food"]
    eda = results["eda"]
    freeze = results["freeze"]
    clusters = results["clusters"]

    report_factors, stability = load_mlb_factors(primary["factors"])
    if report_factors is None:
        report_factors = primary["factors"]
    hv = hypothesis_verdicts(results, report_factors)
    mlb_section_html = build_report_section(stability) if stability else ""
    mlb_canonical = stability is not None
    ci_note = (
        f"Канонические OR/CI — train-only (n = {nfmt(primary['n_train'])}), test исключён; "
        "<code>out/factors.csv</code>."
        if mlb_canonical
        else "OR/CI — полная выборка; <code>out/factors.csv</code>."
    )

    direct_ru = {"positive": "положительное", "negative": "отрицательное", "unclear": "неясное"}
    strength_ru = {"weak": "слабая", "moderate": "умеренная", "strong": "сильная"}
    block_labels = {"питание": "Питание", "сон": "Сон", "стресс": "Стресс", "активность": "Активность", "контроль": "Контроль"}

    def esc(value: object) -> str:
        return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def phtml(p) -> str:
        return "&lt;0.001" if p < 0.001 else f"{p:.3f}"

    def metric_row(name, m):
        auc = f"{m['roc_auc']:.3f}"
        if m.get("auc_ci"):
            auc += f" ({m['auc_ci'][0]:.3f}–{m['auc_ci'][1]:.3f})"
        cal = "—"
        if m.get("calibration"):
            cal = f"{m['calibration']['slope']:.2f} / {m['calibration']['ece']:.3f}"
        return (
            f"<tr><td>{name}</td><td>{auc}</td><td>{m['pr_auc']:.3f}</td>"
            f"<td>{m.get('f1', float('nan')):.3f}</td>"
            f"<td>{m['accuracy']:.3f}</td><td>{m['balanced_accuracy']:.3f}</td>"
            f"<td>{m['log_loss']:.3f}</td><td>{m['brier']:.3f}</td>"
            f"<td>{cal}</td></tr>"
        )

    factor_rows = "\n".join(
        "<tr>"
        f"<td>{esc(r['factor'])}</td><td>{esc(r['block'])}</td>"
        f"<td>{r['coef_std']:.3f}</td>"
        f"<td>{r['or_per_sd']:.3f} ({r['ci_low']:.3f}–{r['ci_high']:.3f})</td>"
        f"<td>{phtml(r['p_value'])}</td>"
        f"<td>{direct_ru.get(r['direction'], r['direction'])}</td>"
        f"<td>{strength_ru.get(r['strength'], r['strength'])}</td>"
        f"<td>{esc(r.get('conclusion', ''))}</td>"
        f"<td>{r['perm_importance']:.4f}</td>"
        "</tr>"
        for _, r in report_factors.iterrows()
    )
    block_rows = "\n".join(
        f"<tr><td>{block_labels[k]}</td><td>{primary['blocks'][k][0]:.4f}</td>"
        f"<td>{primary['blocks'][k][1]:.4f} – {primary['blocks'][k][2]:.4f}</td></tr>"
        for k in ["питание", "сон", "стресс", "активность", "контроль"]
    )
    sec_rows = "\n".join(
        f"<tr><td>{k}</td><td>{v['n']}</td><td>{v['event_rate']*100:.0f}%</td><td>{v['auc']:.3f}</td></tr>"
        for k, v in primary["secondary"].items()
    )
    ai4_label_ru = {
        "obesity": "Ожирение (ИМТ ≥30)",
        "hypertension": "Гипертензия 130/80",
        "high_hr": "Пульс ≥80",
        "sleep_disturbance": "Insomnia/somnolence",
    }
    ai4_v0_rows = "\n".join(
        f"<tr><td>{ai4_label_ru.get(k, k)}</td><td>{v['n']}</td>"
        f"<td>{v['event_rate']*100:.1f}%</td><td>{v['threshold']}</td></tr>"
        for k, v in ai4["v0_labels"].items()
    )
    trad_rows = "\n".join(
        "<tr>"
        f"<td>{esc(r['factor'])}</td><td>{esc(r['comparison'])}</td>"
        f"<td>{r['prev_exposed']*100:.0f}%</td><td>{r['prev_ref']*100:.0f}%</td>"
        f"<td>{r['or']:.2f} ({r['ci_low']:.2f}–{r['ci_high']:.2f})</td>"
        f"<td>{phtml(r['p'])}</td>"
        "</tr>"
        for r in trad["rows"]
    )
    score_rows = "\n".join(
        f"<tr><td>{s['score']}</td><td>{s['n']}</td><td>{s['obesity_pct']:.0f}%</td></tr>"
        for s in trad["score"]
    )
    desc_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['n']}</td><td>{r['missing_pct']:.1f}%</td>"
        f"<td>{r['median']:.2f} ({r['q1']:.2f}–{r['q3']:.2f})</td>"
        f"<td>{r['mean']:.2f} ± {r['sd']:.2f}</td>"
        f"<td>{r['min']:.2f} – {r['max']:.2f}</td></tr>"
        for r in eda["descriptive"]
    )
    spear_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['rho_bmi']:.3f}</td><td>{phtml(r['p_bmi'])}</td>"
        f"<td>{phtml(r.get('q_bmi', float('nan')))}</td>"
        f"<td>{r['rho_obesity']:.3f}</td><td>{phtml(r['p_obesity'])}</td>"
        f"<td>{phtml(r.get('q_obesity', float('nan')))}</td></tr>"
        for r in eda["spearman"]
    )
    chi_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['n']}</td><td>{r['chi2']:.2f}</td>"
        f"<td>{phtml(r['p'])}</td><td>{phtml(r.get('q', float('nan')))}</td>"
        f"<td>{r['cramers_v']:.3f}</td></tr>"
        for r in eda["chi_square"]
    )
    mw_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['median_nonobese']:.2f}</td>"
        f"<td>{r['median_obese']:.2f}</td><td>{r['median_diff']:+.2f}</td>"
        f"<td>{r['rank_biserial']:+.3f}</td><td>{phtml(r['p'])}</td>"
        f"<td>{phtml(r.get('q', float('nan')))}</td></tr>"
        for r in eda["mann_whitney"]
    )
    kw_rows = "\n".join(
        f"<tr><td>{esc(r['label'])}</td><td>{r['n']}</td><td>{r['n_groups']}</td>"
        f"<td>{r['h']:.2f}</td><td>{phtml(r['p'])}</td>"
        f"<td>{phtml(r.get('q', float('nan')))}</td></tr>"
        for r in eda["kruskal"]
    )
    anova_rows = "\n".join(
        f"<tr><td>{esc(r['comparison'])}</td><td>{r['n']}</td><td>{r['n_groups']}</td>"
        f"<td>{r['f']:.2f}</td><td>{phtml(r['p'])}</td>"
        f"<td>{phtml(r.get('q', float('nan')))}</td></tr>"
        for r in eda["anova"]
    )
    cl = clusters["summary"]
    st = cl["stability"]
    sw = primary["weighted"]
    uw = primary["factors"].drop_duplicates("feature").set_index("feature")
    sw_rows = "\n".join(
        f"<tr><td>{esc(RAW_LABELS.get(f, (f,))[0])}</td>"
        f"<td>{uw.loc[f, 'or_per_sd']:.3f} ({uw.loc[f, 'ci_low']:.3f}–{uw.loc[f, 'ci_high']:.3f})</td>"
        f"<td>{sw['terms'][f]['or']:.3f} ({sw['terms'][f]['ci_low']:.3f}–{sw['terms'][f]['ci_high']:.3f})</td></tr>"
        for f in ["log_pota", "log_fiber", "log_prot", "log_kcal", "SLD012", "phq_mean", "log_mvpa", "sed"]
        if f in sw["terms"] and f in uw.index
    )
    cluster_rows = "\n".join(
        f"<tr><td>К{j + 1}</td><td>{esc(cl['labels'][j])}</td>"
        f"<td>{cl['sizes'][j]:,}</td><td>{cl['obesity_rate'][j] * 100:.0f}%</td></tr>".replace(",", " ")
        for j in range(cl["k"])
    )
    silhouette_rows = "\n".join(
        f"<tr><td>{k}</td><td>{v:.3f}</td></tr>"
        for k, v in cl["silhouette_by_k"].items()
    )
    worst = max(range(cl["k"]), key=lambda j: cl["obesity_rate"][j])
    best = min(range(cl["k"]), key=lambda j: cl["obesity_rate"][j])
    best_k_sil = max(cl["silhouette_by_k"], key=cl["silhouette_by_k"].get)
    best_sil = cl["silhouette_by_k"][best_k_sil]
    pca = eda.get("pca", {})
    pca_load_rows = "\n".join(
        f"<tr><td>{esc(RAW_LABELS.get(f, (f,))[0])}</td>"
        f"<td>{v['PC1']:+.2f}</td><td>{v['PC2']:+.2f}</td></tr>"
        for f, v in pca.get("loadings", {}).items()
    )
    meta = results["meta"]
    meta_rows = "\n".join(
        f"<tr><td>{esc(r['dataset'])}</td><td>{r['n']:,}</td>"
        f"<td>{r['r']:.3f}</td><td>{r['ci_low']:.3f}–{r['ci_high']:.3f}</td></tr>".replace(",", " ")
        for r in meta.get("rows", [])
    )
    harm_rows = "\n".join(
        f"<tr><td>{esc(h['role'])}</td><td>{esc(h['nhanes'])}</td>"
        f"<td>{esc(h['brfss'])}</td><td>{esc(h['ai4'])}</td>"
        f"<td>{esc(h['comparable'])}</td></tr>"
        for h in HARMONISATION
    )
    steps_rows = "\n".join(
        f"<tr><td>{s['step']}</td><td>{s['n']:,}</td><td>{s['removed']:,}</td></tr>".replace(",", " ")
        for s in prep["steps"]
    )
    miss_rows = "\n".join(
        f"<tr><td><code>{m['variable']}</code></td><td>{m['missing_pct']:.1f}%</td></tr>"
        for m in prep["missing"]
    )
    cat_set = set(prep["cat"])
    dtype_rows = "\n".join(
        f"<tr><td><code>{k}</code></td><td>{v}</td>"
        f"<td>{'категориальный' if k in cat_set else 'числовой'}</td></tr>"
        for k, v in prep["dtypes"].items()
    )
    outlier_rows = "\n".join(
        f"<tr><td><code>{o['variable']}</code></td><td>{o['rule']}</td><td>{o['removed']}</td><td>{o.get('missing_kept', 0)}</td></tr>"
        for o in prep["outliers"]
    )

    passport_text = (ROOT / "data" / "PASSPORT.md").read_text(encoding="utf-8")
    hashes = re.findall(r"\|\s*`([^`]+)`\s*\|\s*[\d,\s]+\|\s*`([0-9a-fA-F]{64})`\s*\|", passport_text)
    hash_rows = "\n".join(
        f"<tr><td><code>{esc(rel)}</code></td><td class=\"mono\">{digest.lower()}</td></tr>"
        for rel, digest in hashes
    )

    checker_html = ""
    if checker:
        crit = "".join(
            f"<tr><td>{c['id']}</td><td>{c['status']}</td><td>{c['weight']:.2f}</td></tr>"
            for c in checker["criteria"]
        )
        checker_html = f"""
        <p>Взвешенное соответствие рубрике: <b>{checker['summary']['weighted_compliance']:.2f}</b>;
        блокеров: <b>{checker['summary']['blockers']}</b>. Это техническая проверка, не оценка.</p>
        <table><thead><tr><th>Критерий</th><th>Статус</th><th>Вес</th></tr></thead><tbody>{crit}</tbody></table>
        """

    runtime_txt = f"{runtime_seconds / 60:.1f} мин" if runtime_seconds else "не измерено"
    brfss_cv_txt = f"; CV AUC = {brfss['auc_cv']:.3f}" if "auc_cv" in brfss else ""
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    css = """
    :root { --ink:#1c1c22; --muted:#5b6773; --line:#d9e1e8; --accent:#2f6f4e; }
    * { box-sizing:border-box; }
    body { margin:0; background:#fff; color:var(--ink); font:14px/1.5 'Segoe UI',Arial,sans-serif; }
    .wrap { max-width:1120px; margin:0 auto; padding:28px 24px 56px; }
    .meta { font:12px/1.6 Consolas,monospace; color:var(--muted); border-bottom:1px solid var(--line); padding-bottom:8px; }
    h1 { font-size:26px; margin:16px 0 4px; }
    .sub { color:var(--muted); margin:0 0 12px; }
    h2 { font-size:15px; text-transform:uppercase; letter-spacing:.05em; color:#4a4a5a;
         margin:26px 0 8px; border-bottom:1px solid #e3e3ec; padding-bottom:4px; }
    h3 { font-size:14px; margin:16px 0 6px; }
    table { width:100%; border-collapse:collapse; font-size:12.5px; margin:8px 0 12px; }
    th { text-align:left; background:#f2f2f7; padding:6px 8px; font-size:10.5px;
         text-transform:uppercase; letter-spacing:.04em; color:#4a4a5a; border-bottom:1px solid #ddd; }
    td { padding:5px 8px; border-bottom:1px solid #eee; font-variant-numeric:tabular-nums; vertical-align:top; }
    tr:last-child td { border-bottom:0; }
    .mono { font-family:Consolas,monospace; font-size:11px; word-break:break-all; }
    .note { background:#f7f7fb; border-left:3px solid #6b6b8a; padding:9px 11px; margin:12px 0; }
    .small { font-size:12px; color:var(--muted); }
    img { max-width:100%; height:auto; display:block; margin:10px auto; }
    a { color:var(--accent); }
    code { background:#eef1f4; padding:1px 4px; border-radius:3px; font-size:12px; }
    """

    html = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>w1-hab · инженерный отчёт</title>
<style>{css}</style>
</head>
<body><div class="wrap">
<div class="meta">W1-HAB · REPORT-ENG · v1.0 · {generated} · seed {SEED} · n={primary['n_model']} · {prep['n_raw']} строк raw · прогон {runtime_txt}</div>
<h1>Связь привычек с ожирением: инженерный отчёт</h1>
<p class="sub">То же содержание, что в <a href="report.html">яркой версии</a>; меняется только подача. Наблюдательные данные: ассоциации, не причинность.</p>

<h2>0. Обзор данных</h2>
<img src="data:image/png;base64,{figs['overview']}" alt="Обзор выборки">
<table><thead><tr><th>Массив</th><th>Роль</th><th>n</th></tr></thead><tbody>
<tr><td>NHANES 2017–2018</td><td>основная модель</td><td>{primary['n_model']:,}</td></tr>
<tr><td>BRFSS 2024</td><td>репликация</td><td>{brfss['n']:,}</td></tr>
<tr><td>AI4FoodDB</td><td>внешняя проверка</td><td>{ai4['n']}</td></tr>
</tbody></table>
<h2>0.1. Цель и проблема</h2>
<p class="small"><b>Проблема:</b> ожирение многофакторно; неясно, какой блок привычек связан с ним сильнее и устойчиво ли ранжирование. <b>Цель:</b> оценить направление, силу и 95% CI связи четырёх блоков с ожирением и проверить устойчивость; выводы — только ассоциации и гипотезы.</p>
<p class="small"><b>H1:</b> питание имеет больший permutation-вклад, чем сон/стресс/активность; критерий — CI парной bootstrap-разности ΔAUC не включает 0. <b>H2:</b> PHQ-9 положительно связан с ожирением; критерий — OR &gt; 1 и CI не включает 1. <b>H3:</b> направление активности воспроизводится в BRFSS/AI4; критерий — OR &lt; 1 и CI не включает 1 хотя бы в двух массивах.</p>

<h2>1. Данные и паспорт</h2>
<table><thead><tr><th>Массив</th><th>Роль</th><th>Лицензия</th></tr></thead><tbody>
<tr><td>NHANES 2017–2018</td><td>основная модель: питание, сон, PHQ-9, активность, ИМТ</td><td>public domain</td></tr>
<tr><td>BRFSS 2024</td><td>репликация: стресс, активность, ИМТ</td><td>public domain</td></tr>
<tr><td>AI4FoodDB</td><td>внешняя проверка: DASS-21, сон, IPAQ; n={ai4['n']}</td><td>CC BY-NC-ND 4.0</td></tr>
</tbody></table>
<p class="small">Независимые выборки, не соединяются по участникам. Полные ссылки, единицы и невозможные значения — в <code>data/PASSPORT.md</code>.</p>
<table><thead><tr><th>Файл</th><th>sha256</th></tr></thead><tbody>{hash_rows}</tbody></table>

<h3>1.1. Гармонизация массивов</h3>
<table><thead><tr><th>Блок</th><th>NHANES</th><th>BRFSS</th><th>AI4FoodDB</th><th>Сопоставимость</th></tr></thead><tbody>{harm_rows}</tbody></table>

<h2>2. Очистка</h2>
<table><thead><tr><th>Шаг</th><th>n</th><th>Удалено</th></tr></thead><tbody>{steps_rows}</tbody></table>
<table><thead><tr><th>Переменная</th><th>Пропусков, %</th></tr></thead><tbody>{miss_rows}</tbody></table>
<details><summary>Типы признаков после очистки</summary>
<table><thead><tr><th>Признак</th><th>Тип</th><th>Роль</th></tr></thead><tbody>{dtype_rows}</tbody></table>
</details>
<table><thead><tr><th>Переменная</th><th>Правило выброса</th><th>Удалено (вне диапазона)</th><th>Пропусков оставлено</th></tr></thead><tbody>{outlier_rows}</tbody></table>
<p class="small">Средним/медианой не заполняли; для модели — complete-case. Итог: {prep['n_raw']:,} → {primary['n_model']:,}; событий {primary['events']:,} ({primary['prevalence']*100:.1f}%). Дубликатов по SEQN нет.</p>

<h2>2.1. EDA: описательные статистики и корреляции</h2>
<table><thead><tr><th>Переменная</th><th>n</th><th>Пропуски</th><th>Медиана (IQR)</th><th>Среднее ± SD</th><th>Мин – макс</th></tr></thead><tbody>{desc_rows}</tbody></table>
<img src="data:image/png;base64,{figs['box']}" alt="Boxplot">
<img src="data:image/png;base64,{figs['corr']}" alt="Корреляции">
<table><thead><tr><th>Переменная</th><th>ρ с ИМТ</th><th>p</th><th>q (BH)</th><th>ρ с ожирением</th><th>p</th><th>q (BH)</th></tr></thead><tbody>{spear_rows}</tbody></table>
<table><thead><tr><th>Переменная</th><th>n</th><th>χ²</th><th>p</th><th>q (BH)</th><th>Cramér's V</th></tr></thead><tbody>{chi_rows}</tbody></table>
<p class="small">{eda['note']}</p>

<h2>2.2. PCA и корреляции</h2>
<p class="small">n = {pca['n']:,}; PC1 = {pca['explained'][0]*100:.0f}%, PC2 = {pca['explained'][1]*100:.0f}%, вместе = {pca['cumulative'][1]*100:.0f}%. Компоненты нельзя сравнивать между массивами.</p>
<img src="data:image/png;base64,{figs['pca']}" alt="PCA">
<table><thead><tr><th>Признак</th><th>PC1</th><th>PC2</th></tr></thead><tbody>{pca_load_rows}</tbody></table>

<h2>2.3. Кластерный анализ: когорты привычек</h2>
<p class="small">KMeans по стандартизованным признакам четырёх блоков; k = {cl['k']}, silhouette = {cl['silhouette']:.3f}. Максимум silhouette при k = {best_k_sil} ({best_sil:.3f}), но k = {cl['k']} выбран для интерпретируемости. Кластеры описательные, не причинные типы.</p>
<table><thead><tr><th>Когорта</th><th>Описание</th><th>n</th><th>Ожирение</th></tr></thead><tbody>{cluster_rows}</tbody></table>
<img src="data:image/png;base64,{figs['cluster']}" alt="Когорты привычек">
<img src="data:image/png;base64,{figs['cluster_profile']}" alt="Профили когорт">
<details><summary>Silhouette по k</summary><table><thead><tr><th>k</th><th>silhouette</th></tr></thead><tbody>{silhouette_rows}</tbody></table></details>
<p class="small"><b>Устойчивость:</b> ARI по 10 seed'ам — {st['ari_seed_mean']:.2f} (мин {st['ari_seed_min']:.2f}); по 10 подвыборкам 80% — {st['ari_subsample_mean']:.2f} (мин {st['ari_subsample_min']:.2f}).</p>

<h2>3. Модель</h2>
<table><thead><tr><th>Модель</th><th>ROC AUC (95% CI)</th><th>PR AUC</th><th>F1</th><th>Accuracy</th><th>Balanced acc.</th><th>Log loss</th><th>Brier</th><th>Калибровка, slope / ECE</th></tr></thead><tbody>
{metric_row('Baseline (доля класса)', primary['baseline'])}
{metric_row('Логистическая регрессия', primary['model'])}
</tbody></table>
<p class="small">CV ROC AUC = {primary['cv_mean']:.3f} ± {primary['cv_sd']:.3f} (5-fold, train); test AUC = {primary['model']['roc_auc']:.3f}. Стандартизация и one-hot — внутри Pipeline, fit только на train; тест не участвовал в обучении evaluated-модели.</p>
<img src="data:image/png;base64,{figs['roc']}" alt="ROC">
<img src="data:image/png;base64,{figs['calibration']}" alt="Калибровка">
<p class="small">Калибровка: ECE = {primary['model']['calibration']['ece']:.3f}, slope = {primary['model']['calibration']['slope']:.2f}.</p>
<h3>3.1. Чувствительность к survey-весам</h3>
<p class="small">Без весов доля ожирения {sw['prevalence_unweighted']*100:.1f}%, с WTDRD1 (domain-анализ) — {sw['prevalence_weighted']*100:.1f}%. OR с весами — design-based: Taylor, страты/PSU, t-CI (df = {sw['df_design']}).</p>
<table><thead><tr><th>Фактор</th><th>OR на 1 SD без весов (95% CI)</th><th>OR на 1 SD с WTDRD1 (95% CI)</th></tr></thead><tbody>{sw_rows}</tbody></table>

<h2>4. Факторы: β, OR, 95% CI</h2>
<p class="small">β — стандартизованный коэффициент логита; OR — на 1 SD (числовые после log1p) или уровень против референса. p — по bootstrap SE (1000 ресэмплов). {ci_note} ΔAUC — падение ROC AUC при перемешивании закодированного признака (1000 повторов).</p>
<table><thead><tr><th>Фактор</th><th>Блок</th><th>β</th><th>OR (95% CI)</th><th>p</th><th>Направление</th><th>Сила</th><th>Вывод</th><th>ΔAUC</th></tr></thead><tbody>{factor_rows}</tbody></table>
<img src="data:image/png;base64,{figs['forest']}" alt="Forest plot">

<h2>5. Блоки</h2>
<table><thead><tr><th>Блок</th><th>ΔAUC</th><th>95% CI</th></tr></thead><tbody>{block_rows}</tbody></table>
<p class="small">Интервалы питания, сна и активности пересекаются: ранжирование по точечным оценкам не устойчиво.</p>
<img src="data:image/png;base64,{figs['blocks']}" alt="Важность блоков">
<h3>Вторичные исходы</h3>
<table><thead><tr><th>Исход</th><th>n</th><th>Доля событий</th><th>AUC</th></tr></thead><tbody>{sec_rows}</tbody></table>
<p class="small">Secondary: гипертензия 130/80, пульс ≥80, нарушение сна. Sensitivity: 140/90, пульс &gt;90.</p>

{mlb_section_html}

<h2>6. Традиционный способ</h2>
<p class="small">Доли ожирения по группам, простой OR и χ² без поправок. Клетчатка — на 1000 ккал.</p>
<table><thead><tr><th>Фактор</th><th>Сравнение</th><th>Ожирение в группе</th><th>Ожирение в референсе</th><th>OR (95% CI)</th><th>p</th></tr></thead><tbody>{trad_rows}</tbody></table>
<h3>Mann–Whitney U, Kruskal–Wallis, ANOVA</h3>
<table><thead><tr><th>Признак</th><th>Медиана, нет ожирения</th><th>Медиана, ожирение</th><th>Разница</th><th>Rank-biserial</th><th>p (MWU)</th></tr></thead><tbody>{mw_rows}</tbody></table>
<table><thead><tr><th>Признак</th><th>n</th><th>Групп</th><th>H</th><th>p (KW)</th><th>q (BH)</th></tr></thead><tbody>{kw_rows}</tbody></table>
<table><thead><tr><th>Сравнение</th><th>n</th><th>Групп</th><th>F</th><th>p (ANOVA)</th><th>q (BH)</th></tr></thead><tbody>{anova_rows}</tbody></table>
<table><thead><tr><th>Число флагов</th><th>n</th><th>Ожирение</th></tr></thead><tbody>{score_rows}</tbody></table>
<p class="small">AUC счёта = {trad['auc_score']:.3f}; логит на четырёх флагах (CV) = {trad['auc_flags_cv']:.3f}; полная модель (CV) = {trad['auc_full_cv']:.3f}.</p>
<div class="note"><b>Стоимость.</b> Полный прогон конвейера: {runtime_txt} (измерено; 1000 bootstrap + 1000 permutation). Вручную: ~2–3 ч (оценка). Токены сессии учитывает харнес OpenCode; фактические числа — в <code>review/llm_report_review.md</code>.</div>

<h2>7. Внешние проверки</h2>
<h3>BRFSS 2024 · n = {brfss['n']:,}</h3>
<table><thead><tr><th>Фактор</th><th>OR (95% CI)</th><th>p</th></tr></thead><tbody>
<tr><td>Высокий стресс (≥14 дней)</td><td>{brfss['terms']['high_stress']['or']:.2f} ({brfss['terms']['high_stress']['ci_low']:.2f}–{brfss['terms']['high_stress']['ci_high']:.2f})</td><td>{phtml(brfss['terms']['high_stress']['p'])}</td></tr>
<tr><td>Физическая активность</td><td>{brfss['terms']['active']['or']:.2f} ({brfss['terms']['active']['ci_low']:.2f}–{brfss['terms']['active']['ci_high']:.2f})</td><td>{phtml(brfss['terms']['active']['p'])}</td></tr>
</tbody></table>
<p class="small">AUC in-sample = {brfss['auc']:.3f}{brfss_cv_txt}. {brfss['note']}</p>
<p class="small">С весами _LLCPWT: ожирение {brfss['weighted']['prevalence_unweighted']*100:.1f}% → {brfss['weighted']['prevalence_weighted']*100:.1f}%; OR стресса {brfss['weighted']['terms']['high_stress']['or']:.2f} ({brfss['weighted']['terms']['high_stress']['ci_low']:.2f}–{brfss['weighted']['terms']['high_stress']['ci_high']:.2f}), активности {brfss['weighted']['terms']['active']['or']:.2f} ({brfss['weighted']['terms']['active']['ci_low']:.2f}–{brfss['weighted']['terms']['active']['ci_high']:.2f}). SE design-based (Taylor, страты/PSU, t-CI); df = {brfss['weighted']['df_design']}; в публичном BRFSS _PSU уникален, поэтому кластер-робастность ограничена.</p>
<h3>AI4FoodDB · n = {ai4['n']}</h3>
<table><thead><tr><th>Фактор</th><th>OR на 1 SD (95% CI)</th><th>p</th></tr></thead><tbody>
<tr><td>Стресс (DASS-21)</td><td>{ai4['terms']['stress_score']['or']:.2f} ({ai4['terms']['stress_score']['ci_low']:.2f}–{ai4['terms']['stress_score']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['stress_score']['p'])}</td></tr>
<tr><td>Сон, часы</td><td>{ai4['terms']['sleep_hours']['or']:.2f} ({ai4['terms']['sleep_hours']['ci_low']:.2f}–{ai4['terms']['sleep_hours']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['sleep_hours']['p'])}</td></tr>
<tr><td>Активность (IPAQ MET)</td><td>{ai4['terms']['log_met']['or']:.2f} ({ai4['terms']['log_met']['ci_low']:.2f}–{ai4['terms']['log_met']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['log_met']['p'])}</td></tr>
<tr><td>Вода (л)</td><td>{ai4['terms']['water_l']['or']:.2f} ({ai4['terms']['water_l']['ci_low']:.2f}–{ai4['terms']['water_l']['ci_high']:.2f})</td><td>{phtml(ai4['terms']['water_l']['p'])}</td></tr>
</tbody></table>
<p class="small">CV AUC = {ai4['auc_cv']:.3f}; выборка мала, интерпретация разведочная. DS2 insomnia/somnolence: {ai4['sleep_disturbance']['event_rate']*100:.0f}% (n={ai4['sleep_disturbance']['n']}); внешний secondary. {ai4['note']}</p>
<h3>AI4FoodDB V0: метки из паспорта (external)</h3>
<table><thead><tr><th>Метка</th><th>n</th><th>Доля «1»</th><th>Порог</th></tr></thead><tbody>{ai4_v0_rows}</tbody></table>
<p class="small">AI4 baseline V0, n≈100; не primary, пороги совпадают с корневым PASSPORT.md.</p>

<h2>7.1. Мета-анализ: активность и ИМТ</h2>
<p class="small">Fisher-z, fixed и DerSimonian–Laird random effects; CI random — HKSJ (t, df = k−1), потому что исследований всего 3. Шкалы разные; сравнение косвенное и описательное: fixed-effect почти целиком определяется BRFSS.</p>
<img src="data:image/png;base64,{figs['meta']}" alt="Forest plot">
<table><thead><tr><th>Массив</th><th>n</th><th>r</th><th>95% CI</th></tr></thead><tbody>{meta_rows}</tbody></table>
<p class="small">Fixed: r = {meta['fixed']['r']:.3f} ({meta['fixed']['ci_low']:.3f}–{meta['fixed']['ci_high']:.3f}); Random: r = {meta['random']['r']:.3f} ({meta['random']['ci_low']:.3f}–{meta['random']['ci_high']:.3f}). Q = {meta['q']:.2f}, p(Q) = {meta['p_q']:.3f}, I² = {meta['i2']:.0f}%, τ² = {meta['tau2']:.4f}.</p>

<h2>8. Выводы-гипотезы</h2>
<ul>
<li>Питание — точечно самый сильный блок привычек, но 95% CI блоков пересекаются, поэтому ранг не устойчив.</li>
<li>Стресс-прокси (PHQ-9): {hv['h2_short']}.</li>
<li>Когорты: самая высокая доля ожирения — «{esc(cl['labels'][worst])}» ({cl['obesity_rate'][worst] * 100:.0f}%), самая низкая — «{esc(cl['labels'][best])}» ({cl['obesity_rate'][best] * 100:.0f}%); это описательное различие, не причинный эффект.</li>
<li>Все утверждения — ассоциации. Для причинных выводов нужны продольные данные и контроль конфаундеров.</li>
</ul>
<p class="small"><b>Проверка гипотез.</b> {hv['h1_short']}. {hv['h2_short']}. {hv['h3_short']}.</p>
<p class="small"><b>Как это помогает:</b> работа сужает пространство гипотез — показывает, какие блоки и когорты проверять в первую очередь, и честно фиксирует, где 95% CI не позволяет утверждать направление. Это основа для продольного исследования и профилактики, а не готовая рекомендация.</p>

<h2>9. Ограничения</h2>
<ul>
<li>Наблюдательные данные: ассоциации, не причинные эффекты; конфаундеры и обратная причинность.</li>
<li>NHANES: один 24-ч дневник, самоотчёт о сне; PHQ-9 — прокси дистресса, не шкала стресса.</li>
<li>Complete-case: {prep['n_raw']:,} → {primary['n_model']:,}; выборка смещена к полным наблюдениям.</li>
<li>BRFSS и AI4FoodDB независимы; AI4FoodDB мал (n={ai4['n']}) и интервенционный.</li>
<li>Калории и вода могут отражать недоучёт и размер тела; их OR — не «эффект».</li>
<li><b>Перенос на другие популяции не проверен.</b> В демонстрационном наборе MIPT-12 было 374 человека; здесь NHANES n = {primary['n_model']:,} — другая выборка и другое измерение, поэтому абсолютные числа не переносятся.</li>
</ul>

<h2>10. Воспроизводимость и проверка</h2>
<p class="small">Seed = {SEED}; pandas {pd.__version__}, numpy {np.__version__}, scikit-learn {__import__('sklearn').__version__}. Запуск: <code>python analysis.py</code>. Данные: <code>data/fetch.py</code>; хеши выше и в паспорте. Артефакты: <code>out/metrics.json</code>, <code>out/factors.csv</code>, <code>out/harmonisation.csv</code>, <code>out/notebook_run.json</code>, <code>out/figures/</code>. Заморозка КТ-2: <code>data/processed/nhanes_freeze.json</code> (n = {freeze['n']:,}).</p>
<p class="small">ML-A handover: <code>handover/CARD.md</code>, <code>handover/contract.json</code>, <code>handover/model.joblib</code>.</p>
{checker_html}
<p class="small">Оценку за практику ставит человек; checker проверяет только соответствие рубрике.</p>
</div></body></html>"""
    (REPORT / "report_engineer.html").write_text(html, encoding="utf-8")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    t0 = time.perf_counter()
    print("NHANES: подготовка…")
    prep = prepare_nhanes()
    print(f"  model n={len(prep['model'])}, events={int(prep['model']['obesity'].sum())}")

    print("NHANES: модель, bootstrap, permutation…")
    primary = fit_primary(prep)

    print("Традиционный анализ…")
    trad = traditional(prep["model"], primary["cv_mean"])

    print("EDA…")
    eda = build_eda(prep["clean"])

    print("Кластерный анализ…")
    clusters = run_clusters(primary["df"])

    print("BRFSS…")
    brfss = external_brfss()

    print("AI4FoodDB…")
    ai4 = external_ai4food()

    print("Мета-анализ активности…")
    meta = fisher_meta(
        [
            {"dataset": "NHANES 2017–2018", **primary["activity_bmi"]},
            {"dataset": "BRFSS 2024", **brfss["activity_bmi"]},
            {"dataset": "AI4FoodDB", **ai4["activity_bmi"]},
        ]
    )

    runtime_seconds = time.perf_counter() - t0

    print("Handover ML-B…")
    handover = write_handover(prep, primary, trad)
    freeze = write_freeze(prep, primary)
    print(f"  freeze: n={freeze['n']}, events={freeze['events']}")

    results = {
        "primary": primary,
        "traditional": trad,
        "prep": prep,
        "brfss": brfss,
        "ai4food": ai4,
        "eda": eda,
        "clusters": clusters,
        "meta": meta,
        "freeze": freeze,
    }

    canonical_factors, _ = load_mlb_factors(primary["factors"])
    if canonical_factors is None:
        canonical_factors = primary["factors"]
    hv = hypothesis_verdicts(results, canonical_factors)

    # factors.csv
    primary["factors"].to_csv(OUT / "factors.csv", index=False, encoding="utf-8-sig")
    # Full-sample ML-A table kept separately (sensitivity only), so ML-B can
    # compare against it even after out/factors.csv becomes the train-only table.
    primary["factors"].to_csv(
        ROOT / "handover" / "factors_mla_full.csv", index=False, encoding="utf-8"
    )
    # If ML-B has already run, the train-only table is canonical and replaces
    # the full-sample ML-A table in the public artifact.
    mlb_factors_path = ROOT / "handover" / "factors_mlb.csv"
    if mlb_factors_path.exists():
        mlb_raw = pd.read_csv(mlb_factors_path, encoding="utf-8", keep_default_na=False)
        if "n_train" in mlb_raw.columns:
            write_canonical_factors(
                mlb_raw,
                OUT / "factors.csv",
                units_path=OUT / "factors.csv",
            )

    # Same verdicts as the reports (canonical train-only factors when ML-B ran).
    canonical_factors = load_mlb_factors(primary["factors"])[0]
    hypothesis_codes = hypothesis_verdicts(
        results, canonical_factors if canonical_factors is not None else primary["factors"]
    )["codes"]

    # metrics.json
    metrics = {
        "project": "w1-hab",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runtime_seconds": round(runtime_seconds, 1),
        "seed": SEED,
        "target": {"name": "obesity", "definition": TARGET_DEF},
        "sample": {
            "n_raw": prep["n_raw"],
            "n_clean": int(len(prep["clean"])),
            "n_model": primary["n_model"],
            "events": primary["events"],
            "prevalence": primary["prevalence"],
            "duplicates": prep["duplicates"],
            "duplicates_model": prep["duplicates_model"],
        },
        "cleaning": {
            "steps": prep["steps"],
            "dtypes": prep["dtypes"],
            "missing_pct": prep["missing"],
            "outlier_rules": prep["outliers"],
            "imputation": "none (complete-case); no mean/median filling",
        },
        "model": {
            "baseline": primary["baseline"],
            "logistic": primary["model"],
            "cv_auc": primary["cv"],
            "cv_mean": primary["cv_mean"],
            "cv_sd": primary["cv_sd"],
            "secondary": primary["secondary"],
            "params": {
                "type": "LogisticRegression",
                "penalty": None,
                "max_iter": 2000,
                "random_state": SEED,
                "preprocessing": "StandardScaler(num) + OneHotEncoder(drop='first')(cat)",
            },
        },
        "split": {
            "test_size": TEST_SIZE,
            "stratify": True,
            "n_train": primary["n_train"],
            "n_test": primary["n_test"],
            "test_events": primary["test_events"],
            "seed": SEED,
            "metric": "roc_auc",
        },
        "survey_weighted": primary["weighted"],
        "blocks": [
            {
                "block": b,
                "importance": primary["blocks"][b][0],
                "ci_low": primary["blocks"][b][1],
                "ci_high": primary["blocks"][b][2],
            }
            for b in ["питание", "сон", "стресс", "активность", "контроль"]
        ],
        "blocks_ci_method": (
            "point = mean ΔAUC over permutations of the full test set; "
            "95% CI = percentile over bootstrap resamples of test rows, each permuted"
        ),
        "blocks_n_columns": {b: len(c) for b, c in primary["blocks_cols"].items()},
        "blocks_paired_vs_nutrition": primary["block_diff"],
        "vif_train": primary["vif"],
        "hypotheses": hypothesis_codes,
        "traditional": trad,
        "eda": eda,
        "clusters": clusters["summary"],
        "harmonisation": HARMONISATION,
        "meta_analysis": meta,
        "external_checks": {"brfss": brfss, "ai4fooddb": ai4},
        "ml_a": handover,
        "kt2_freeze": {
            "path": "data/processed/nhanes_freeze.json",
            "n": freeze["n"],
            "events": freeze["events"],
            "frozen_at": freeze["frozen_at"],
            "files": freeze["files"],
        },
        "limitations": [
            "observational data: associations, not causal effects",
            "stress is a PHQ-9 proxy, not a validated stress scale",
            "complete-case analysis loses rows with missing data",
            "three sources are independent and cannot be joined at person level",
            "self-reported diet and sleep; reverse causality and under-reporting are possible",
        ],
        "causal_claim": False,
        "hypotheses": hv["codes"],
        "versions": {
            "python": sys.version.split()[0],
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "scikit-learn": __import__("sklearn").__version__,
        },
    }
    mlb_stability_path = ROOT / "handover" / "stability.json"
    if mlb_stability_path.exists():
        metrics["ml_b"] = build_mlb_metrics(
            json.loads(mlb_stability_path.read_text(encoding="utf-8"))
        )
    pd.DataFrame(HARMONISATION).to_csv(
        OUT / "harmonisation.csv", index=False, encoding="utf-8-sig"
    )
    (OUT / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    notebook_run = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "scikit-learn": __import__("sklearn").__version__,
        "seed": SEED,
        "n_raw": prep["n_raw"],
        "n_clean": int(len(prep["clean"])),
        "n_model": primary["n_model"],
        "events": primary["events"],
        "target": "obesity (BMI >= 30)",
        "auc_test": primary["model"]["roc_auc"],
        "auc_ci": primary["model"]["auc_ci"],
        "cv_mean": primary["cv_mean"],
        "clusters": {"k": clusters["summary"]["k"], "silhouette": clusters["summary"]["silhouette"]},
        "meta": {
            "i2": meta["i2"],
            "fixed": meta["fixed"],
            "random": meta["random"],
        },
        "meta_i2": meta["i2"],
        "figures": sorted(p.name for p in FIG_DIR.glob("*.png")),
        "artifacts": ["out/metrics.json", "out/factors.csv", "out/harmonisation.csv", "report/report.html"],
    }
    (OUT / "notebook_run.json").write_text(
        json.dumps(notebook_run, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    write_feature_map(prep)
    write_passport(primary["n_model"])
    print("Отчёт…")
    build_report(results, runtime_seconds=runtime_seconds)

    checker_path = ROOT.parent.parent / "shared" / "checker.py"
    if checker_path.exists():
        print("Checker…")
        subprocess.run([sys.executable, str(checker_path)], cwd=str(ROOT.parent.parent))
        rev = REVIEW / "report.json"
        if rev.exists():
            checker = json.loads(rev.read_text(encoding="utf-8"))
            build_report(results, checker=checker, runtime_seconds=runtime_seconds)
            subprocess.run([sys.executable, str(checker_path)], cwd=str(ROOT.parent.parent))
    print("Готово:", REPORT / "report.html")


if __name__ == "__main__":
    main()
