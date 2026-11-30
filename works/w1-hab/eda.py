# -*- coding: utf-8 -*-
"""EDA and traditional (non-ML) statistics for w1-hab.

The module is intentionally dependency-light: pandas + scipy + matplotlib.
It returns plain Python structures so the result can be serialised into
``out/metrics.json`` and rendered in both HTML reports.

All tests are two-sided and descriptive.  They are not causal estimates.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd
from scipy.stats import (
    chi2_contingency,
    f_oneway,
    kruskal,
    mannwhitneyu,
    spearmanr,
)
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler
from statsmodels.stats.multitest import multipletests

# Human labels used in tables and figures.
LABELS = {
    "log_kcal": ("Калории", "лог(ккал/день)"),
    "log_prot": ("Белок", "лог(г/день)"),
    "log_fat": ("Жиры", "лог(г/день)"),
    "log_carb": ("Углеводы", "лог(г/день)"),
    "log_fiber": ("Клетчатка", "лог(г/день)"),
    "log_pota": ("Калий", "лог(мг/день)"),
    "log_water": ("Вода", "лог(г/день)"),
    "SLD012": ("Длительность сна", "ч/ночь"),
    "SLQ120": ("Восстановление сна", "0–4, больше = хуже"),
    "SLQ050": ("Диагноз нарушения сна", "да/нет"),
    "phq_mean": ("Стресс (PHQ-9)", "средний балл 0–3"),
    "log_mvpa": ("MVPA", "лог(мин/нед)"),
    "sed": ("Сидячее время", "мин/день"),
    "RIDAGEYR": ("Возраст", "лет"),
    "BMXBMI": ("ИМТ", "кг/м²"),
    "obesity": ("Ожирение", "ИМТ ≥ 30"),
    "fiber_density": ("Клетчатка на 1000 ккал", "г/1000 ккал"),
    "mvpa": ("MVPA", "мин/нед"),
}

# Continuous features used in the EDA / tests.  Categorical controls are
# handled separately by chi-square.
NUMERIC = [
    "log_kcal",
    "log_prot",
    "log_fat",
    "log_carb",
    "log_fiber",
    "log_pota",
    "log_water",
    "SLD012",
    "SLQ120",
    "phq_mean",
    "log_mvpa",
    "sed",
    "RIDAGEYR",
]

CATEGORICAL = ["RIAGENDR", "RIDRETH1", "DMDEDUC2", "SMQ020", "SLQ050"]


def _label(name: str) -> str:
    return LABELS.get(name, (name, ""))[0]


def _bh(rows: list[dict], pkey: str = "p", qkey: str = "q") -> list[dict]:
    """Benjamini–Hochberg FDR for a list of result rows."""
    ps = [r[pkey] for r in rows if r.get(pkey) is not None]
    if not ps:
        return rows
    q = multipletests(ps, method="fdr_bh")[1]
    it = iter(q)
    for r in rows:
        if r.get(pkey) is not None:
            r[qkey] = float(next(it))
    return rows


def descriptive(df: pd.DataFrame, features: Iterable[str] = NUMERIC) -> list[dict]:
    """Mean/SD/median/IQR/min/max and missing share for each feature."""
    rows: list[dict] = []
    for f in features:
        if f not in df:
            continue
        s = pd.to_numeric(df[f], errors="coerce")
        n = int(s.notna().sum())
        rows.append(
            {
                "variable": f,
                "label": _label(f),
                "n": n,
                "missing_pct": float(s.isna().mean() * 100),
                "mean": float(s.mean()) if n else None,
                "sd": float(s.std(ddof=1)) if n > 1 else None,
                "median": float(s.median()) if n else None,
                "q1": float(s.quantile(0.25)) if n else None,
                "q3": float(s.quantile(0.75)) if n else None,
                "min": float(s.min()) if n else None,
                "max": float(s.max()) if n else None,
            }
        )
    return rows


def spearman_table(df: pd.DataFrame, features: Iterable[str] = NUMERIC) -> list[dict]:
    """Spearman correlation of each feature with BMI (continuous) and obesity."""
    rows: list[dict] = []
    for f in features:
        if f not in df or "BMXBMI" not in df:
            continue
        d = df[[f, "BMXBMI", "obesity"]].dropna()
        if len(d) < 30 or d[f].nunique() < 3:
            continue
        rho_bmi, p_bmi = spearmanr(d[f], d["BMXBMI"])
        rho_ob, p_ob = spearmanr(d[f], d["obesity"])
        rows.append(
            {
                "variable": f,
                "label": _label(f),
                "n": int(len(d)),
                "rho_bmi": float(rho_bmi),
                "p_bmi": float(p_bmi),
                "rho_obesity": float(rho_ob),
                "p_obesity": float(p_ob),
            }
        )
    _bh(rows, "p_bmi", "q_bmi")
    _bh(rows, "p_obesity", "q_obesity")
    return rows


def mann_whitney_table(df: pd.DataFrame, features: Iterable[str] = NUMERIC) -> list[dict]:
    """Mann–Whitney U: feature distribution in obesity vs no obesity.

    Effect size is the rank-biserial correlation for the obesity group:
    positive means values are larger in the obesity group.
    """
    rows: list[dict] = []
    for f in features:
        if f not in df:
            continue
        g1 = pd.to_numeric(df.loc[df["obesity"] == 1, f], errors="coerce").dropna()
        g0 = pd.to_numeric(df.loc[df["obesity"] == 0, f], errors="coerce").dropna()
        if len(g1) < 20 or len(g0) < 20:
            continue
        try:
            u, p = mannwhitneyu(g1, g0, alternative="two-sided")
        except ValueError:
            continue
        r = 2.0 * u / (len(g1) * len(g0)) - 1.0
        rows.append(
            {
                "variable": f,
                "label": _label(f),
                "n_obese": int(len(g1)),
                "n_nonobese": int(len(g0)),
                "median_obese": float(g1.median()),
                "median_nonobese": float(g0.median()),
                "median_diff": float(g1.median() - g0.median()),
                "u": float(u),
                "p": float(p),
                "rank_biserial": float(r),
            }
        )
    _bh(rows, "p", "q")
    return rows


def kruskal_table(
    df: pd.DataFrame,
    features: Iterable[str] = NUMERIC,
    group_col: str = "DMDEDUC2",
) -> list[dict]:
    """Kruskal–Wallis: feature across education groups (a non-parametric ANOVA)."""
    if group_col not in df:
        return []
    rows: list[dict] = []
    for f in features:
        if f not in df:
            continue
        d = df[[f, group_col]].dropna()
        groups = [g[f].values for _, g in d.groupby(group_col) if len(g) >= 20]
        if len(groups) < 3:
            continue
        try:
            h, p = kruskal(*groups)
        except ValueError:
            continue
        rows.append(
            {
                "variable": f,
                "label": _label(f),
                "group": group_col,
                "n": int(len(d)),
                "n_groups": int(len(groups)),
                "h": float(h),
                "p": float(p),
            }
        )
    _bh(rows, "p", "q")
    return rows


def anova_table(df: pd.DataFrame) -> list[dict]:
    """One-way ANOVA of BMI across clinically meaningful habit groups."""
    if "BMXBMI" not in df:
        return []
    d = df.copy()
    d["sleep_group"] = np.select(
        [d["SLD012"] < 7, d["SLD012"].between(7, 9)],
        ["<7 ч", "7–9 ч"],
        default=">9 ч",
    )
    d["activity_group"] = np.where(d["mvpa"] < 150, "<150 мин/нед", "≥150 мин/нед")
    d["stress_group"] = np.where(d["phq_mean"] >= 1.0, "PHQ-9 ≥1", "PHQ-9 <1")
    d["fiber_group"] = np.where(
        d["fiber_density"] <= d["fiber_density"].quantile(1 / 3),
        "низкая клетчатка",
        np.where(
            d["fiber_density"] >= d["fiber_density"].quantile(2 / 3),
            "высокая клетчатка",
            "средняя клетчатка",
        ),
    )

    specs = [
        ("ИМТ по длительности сна", "sleep_group"),
        ("ИМТ по активности", "activity_group"),
        ("ИМТ по стрессу (PHQ-9)", "stress_group"),
        ("ИМТ по клетчатке", "fiber_group"),
        ("ИМТ по образованию", "DMDEDUC2"),
    ]
    rows: list[dict] = []
    for title, col in specs:
        if col not in d:
            continue
        sub = d[[col, "BMXBMI"]].dropna()
        groups = [g["BMXBMI"].values for _, g in sub.groupby(col) if len(g) >= 20]
        if len(groups) < 2:
            continue
        try:
            f_stat, p = f_oneway(*groups)
        except ValueError:
            continue
        rows.append(
            {
                "comparison": title,
                "group": col,
                "n": int(len(sub)),
                "n_groups": int(len(groups)),
                "f": float(f_stat),
                "p": float(p),
                "means": {
                    str(k): float(v)
                    for k, v in sub.groupby(col)["BMXBMI"].mean().items()
                },
            }
        )
    _bh(rows, "p", "q")
    return rows


def cramers_v(table: np.ndarray) -> float:
    """Cramér's V for a contingency table."""
    chi2 = chi2_contingency(table, correction=False)[0]
    n = table.sum()
    r, k = table.shape
    if n == 0 or min(r - 1, k - 1) == 0:
        return float("nan")
    return float(np.sqrt(chi2 / (n * (min(r - 1, k - 1)))))


def chi_square_table(df: pd.DataFrame) -> list[dict]:
    """Chi-square association of each categorical control with obesity."""
    rows: list[dict] = []
    for c in CATEGORICAL:
        if c not in df:
            continue
        sub = df[[c, "obesity"]].dropna()
        if sub[c].nunique() < 2:
            continue
        tab = pd.crosstab(sub[c], sub["obesity"]).values
        if tab.shape[0] < 2 or tab.shape[1] < 2:
            continue
        try:
            chi2, p, _, _ = chi2_contingency(tab, correction=False)
        except ValueError:
            continue
        rows.append(
            {
                "variable": c,
                "label": _label(c),
                "n": int(len(sub)),
                "chi2": float(chi2),
                "p": float(p),
                "cramers_v": cramers_v(tab),
            }
        )
    _bh(rows, "p", "q")
    return rows


def pca_analysis(df: pd.DataFrame, features: Iterable[str] = NUMERIC) -> dict:
    """PCA on complete rows: explained variance and PC1/PC2 loadings."""
    cols = [f for f in features if f in df]
    d = df[cols].dropna()
    if len(d) < 30:
        return {"n": int(len(d)), "explained": [], "cumulative": [], "loadings": {}}
    X = StandardScaler().fit_transform(d)
    pca = PCA(n_components=min(5, len(cols)), random_state=42).fit(X)
    load = pd.DataFrame(
        pca.components_[:2].T, index=cols, columns=["PC1", "PC2"]
    )
    return {
        "n": int(len(d)),
        "features": cols,
        "explained": [float(v) for v in pca.explained_variance_ratio_],
        "cumulative": [
            float(v) for v in np.cumsum(pca.explained_variance_ratio_)
        ],
        "loadings": {
            k: {c: float(load.loc[k, c]) for c in ["PC1", "PC2"]}
            for k in load.index
        },
        "note": (
            "PCA на полных строках; компоненты нельзя сравнивать между "
            "массивами, потому что наборы и шкалы переменных разные."
        ),
    }


def build_eda(df: pd.DataFrame) -> dict:
    """All EDA tables in one JSON-serialisable dict."""
    return {
        "descriptive": descriptive(df),
        "spearman": spearman_table(df),
        "mann_whitney": mann_whitney_table(df),
        "kruskal": kruskal_table(df),
        "anova": anova_table(df),
        "chi_square": chi_square_table(df),
        "pca": pca_analysis(df),
        "n": int(len(df)),
        "note": (
            "Описательная статистика и традиционные тесты на модельной выборке. "
            "p-значения не скорректированы; q — Benjamini–Hochberg FDR внутри "
            "каждой таблицы. Это разведочный анализ, а не подтверждающая "
            "проверка гипотез."
        ),
    }
