# -*- coding: utf-8 -*-
"""Design-based (Taylor linearization) variance for weighted survey estimates.

This is a compact implementation for the two-stage stratified cluster designs
used by NHANES and BRFSS:

* point estimates are weighted;
* variance is linearized within strata and PSUs;
* CIs use a t distribution with df = number of PSUs - number of strata.

It is not a full survey package: it covers weighted proportions and logistic
regression coefficients, which is what the sensitivity block needs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import t


def _psu_totals(values: np.ndarray, strata: np.ndarray, psu: np.ndarray) -> pd.DataFrame:
    frame = pd.DataFrame({"v": values, "h": strata, "p": psu})
    return frame.groupby(["h", "p"], sort=False)["v"].sum().to_frame()


def _design_variance(totals: pd.DataFrame) -> tuple[float, int]:
    """Variance of a total from PSU totals, and design df."""
    var = 0.0
    n_psu = 0
    for _, group in totals.groupby(level=0, sort=False):
        arr = group["v"].to_numpy()
        n = len(arr)
        if n < 2:
            continue
        var += n / (n - 1) * float(np.sum((arr - arr.mean()) ** 2))
        n_psu += n
    n_strata = totals.index.get_level_values(0).nunique()
    return var, max(1, int(n_psu - n_strata))


def weighted_prevalence(
    y: np.ndarray,
    w: np.ndarray,
    strata: np.ndarray,
    psu: np.ndarray,
    alpha: float = 0.05,
    domain: np.ndarray | None = None,
) -> dict:
    """Design-based weighted proportion with a t CI.

    Without ``domain`` the rows with w > 0 are analysed as a subset. With a
    boolean ``domain`` the estimate is a domain (subpopulation) estimate:
    all rows stay in the design, out-of-domain rows contribute 0, so every
    PSU counts towards the variance and the design df.
    """
    y = np.asarray(y, dtype=float)
    w = np.asarray(w, dtype=float)
    strata = np.asarray(strata)
    psu = np.asarray(psu)
    if domain is None:
        mask = w > 0
        y, w, strata, psu = y[mask], w[mask], strata[mask], psu[mask]
    else:
        mask = np.asarray(domain, dtype=bool) & (w > 0)
        w = np.where(mask, w, 0.0)
        y = np.where(mask, y, 0.0)
    total = float(w.sum())
    prev = float(np.sum(w * y) / total)
    totals = _psu_totals(w * (y - prev), strata, psu)
    var, df = _design_variance(totals)
    se = float(np.sqrt(var) / total)
    crit = float(t.ppf(1 - alpha / 2, df))
    return {
        "estimate": prev,
        "se": se,
        "ci_low": float(prev - crit * se),
        "ci_high": float(prev + crit * se),
        "df": df,
        "n": int(mask.sum()),
    }


def design_cov_logit(
    exog: np.ndarray,
    endog: np.ndarray,
    fitted: np.ndarray,
    weights: np.ndarray,
    strata: np.ndarray,
    psu: np.ndarray,
) -> tuple[np.ndarray, int]:
    """Taylor-linearized covariance matrix for a weighted logistic model."""
    X = np.asarray(exog, dtype=float)
    y = np.asarray(endog, dtype=float)
    p = np.asarray(fitted, dtype=float)
    w = np.asarray(weights, dtype=float)
    strata = np.asarray(strata)
    psu = np.asarray(psu)
    score = w[:, None] * X * (y - p)[:, None]
    frame = pd.DataFrame(score)
    frame["_h"] = strata
    frame["_p"] = psu
    totals = frame.groupby(["_h", "_p"], sort=False).sum()
    var = np.zeros((X.shape[1], X.shape[1]))
    for _, group in totals.groupby(level=0, sort=False):
        arr = group.to_numpy()
        n = len(arr)
        if n < 2:
            continue
        centered = arr - arr.mean(axis=0)
        var += n / (n - 1) * centered.T @ centered
    hess = (X * (w * p * (1 - p))[:, None]).T @ X
    hess_inv = np.linalg.pinv(hess)
    cov = hess_inv @ var @ hess_inv
    n_psu = len(totals)
    n_strata = totals.index.get_level_values(0).nunique()
    return cov, max(1, int(n_psu - n_strata))


def design_ci(
    params: np.ndarray, cov: np.ndarray, df: int, alpha: float = 0.05
) -> tuple[np.ndarray, np.ndarray]:
    se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    crit = float(t.ppf(1 - alpha / 2, df))
    return params - crit * se, params + crit * se
