# -*- coding: utf-8 -*-
"""Fisher-z fixed/random-effects meta-analysis for correlation effects.

Used for the common activity-BMI association across NHANES, BRFSS and
AI4FoodDB.  The measures are related but not identical; the report must say
that the comparison is indirect.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np
from scipy.stats import chi2, t


def fisher_meta(items: Iterable[dict]) -> dict:
    """Pool correlations r with Fisher z, fixed and DerSimonian-Laird random.

    Each item: {"dataset": str, "r": float, "n": int, "measure": str}
    """
    rows = [x for x in items if x.get("n", 0) > 4 and np.isfinite(x.get("r", np.nan))]
    if not rows:
        return {"rows": [], "note": "no eligible effects"}
    z = np.array([np.arctanh(max(min(x["r"], 0.999999), -0.999999)) for x in rows])
    se = np.array([1.0 / np.sqrt(x["n"] - 3) for x in rows])
    w = 1.0 / se**2

    fixed_z = float(np.sum(w * z) / np.sum(w))
    fixed_se = float(1.0 / np.sqrt(np.sum(w)))
    q = float(np.sum(w * (z - fixed_z) ** 2))
    df = len(rows) - 1
    p_q = float(chi2.sf(q, df)) if df > 0 else float("nan")

    c = float(np.sum(w) - np.sum(w**2) / np.sum(w)) if len(rows) > 1 else 0.0
    tau2 = max(0.0, (q - df) / c) if c > 0 else 0.0
    wr = 1.0 / (se**2 + tau2)
    random_z = float(np.sum(wr * z) / np.sum(wr))
    random_se = float(1.0 / np.sqrt(np.sum(wr)))

    i2 = float(max(0.0, (q - df) / q) * 100.0) if q > 0 else 0.0

    # Hartung-Knapp-Sidik-Jonkman CI for the random-effects mean: with k = 3
    # studies the DL z-interval is too narrow. Use a t(k-1) quantile and the
    # HK variance, floored at the DL variance (modified HKSJ, conservative).
    if df > 0:
        q_hk = float(np.sum(wr * (z - random_z) ** 2) / df)
        hk_se = max(float(np.sqrt(q_hk / np.sum(wr))), random_se)
        crit_hk = float(t.ppf(0.975, df))
    else:
        hk_se, crit_hk = random_se, 1.96
    weight_share = (wr / wr.sum()).tolist()
    fixed_share = (w / w.sum()).tolist()

    def back(zv, sev):
        lo, hi = zv - 1.96 * sev, zv + 1.96 * sev
        return [float(np.tanh(lo)), float(np.tanh(hi))]

    out_rows = []
    for x, zv, sev in zip(rows, z, se):
        lo, hi = back(zv, sev)
        out_rows.append(
            {
                "dataset": x["dataset"],
                "r": float(x["r"]),
                "n": int(x["n"]),
                "ci_low": lo,
                "ci_high": hi,
                "measure": x.get("measure", ""),
            }
        )

    return {
        "rows": out_rows,
        "fixed": {
            "r": float(np.tanh(fixed_z)),
            "ci_low": back(fixed_z, fixed_se)[0],
            "ci_high": back(fixed_z, fixed_se)[1],
        },
        "random": {
            "r": float(np.tanh(random_z)),
            "ci_low": float(np.tanh(random_z - crit_hk * hk_se)),
            "ci_high": float(np.tanh(random_z + crit_hk * hk_se)),
            "ci_method": f"HKSJ (modified), t(df={df})",
        },
        "random_dl_z": {
            "r": float(np.tanh(random_z)),
            "ci_low": back(random_z, random_se)[0],
            "ci_high": back(random_z, random_se)[1],
            "ci_method": "DerSimonian-Laird, normal z (too narrow for small k)",
        },
        "weight_share_fixed": dict(zip([x["dataset"] for x in rows], fixed_share)),
        "weight_share_random": dict(zip([x["dataset"] for x in rows], weight_share)),
        "descriptive_only": True,
        "q": q,
        "df": int(df),
        "p_q": p_q,
        "i2": i2,
        "tau2": float(tau2),
        "note": (
            "Fisher-z мета-анализ корреляций «активность–ИМТ». Шкалы разные: "
            "NHANES — log MVPA, BRFSS — бинарная активность, AI4FoodDB — log IPAQ MET. "
            "Сравнение косвенное; high I² означает, что общий эффект неоднороден. "
            "Всего 3 исследования: random-effects CI — HKSJ (t, df = k−1); fixed-"
            "effect почти целиком определяется BRFSS (n = 50 000). Результат — "
            "описательный, не единая популяционная оценка."
        ),
    }
