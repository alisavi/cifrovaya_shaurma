# -*- coding: utf-8 -*-
"""Descriptive cohort discovery with KMeans.

The clusters are **descriptive**, not causal groups: they summarise recurring
combinations of habits.  ``k`` is chosen for interpretability; the silhouette
curve is reported so the reader can see how strong the separation is.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

CLUSTER_FEATURES = [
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
]

# Descriptive names assigned after inspecting the profiles.  They describe the
# dominant pattern, not a diagnosis and not a causal type.
CLUSTER_LABELS = {
    0: "Низкий стресс и хороший сон",
    1: "Высокое потребление нутриентов",
    2: "Низкое потребление",
    3: "Высокий стресс и малоподвижность",
}


def _matrix(df: pd.DataFrame, features: Iterable[str]) -> pd.DataFrame:
    X = df[list(features)].astype(float).copy()
    if "SLQ050" in df:
        X["SLQ050"] = (df["SLQ050"] == 1).astype(int)
    return X


def run_clusters(
    df: pd.DataFrame,
    features: Iterable[str] = CLUSTER_FEATURES,
    k: int = 4,
    seed: int = 42,
) -> dict:
    """Fit KMeans, PCA and return a JSON-serialisable summary plus plot data."""
    X = _matrix(df, features)
    Z = StandardScaler().fit_transform(X)

    sil = {}
    for kk in range(2, 7):
        km = KMeans(n_clusters=kk, n_init=10, random_state=seed).fit(Z)
        sil[kk] = float(
            silhouette_score(
                Z, km.labels_, sample_size=min(2000, len(Z)), random_state=seed
            )
        )

    km = KMeans(n_clusters=k, n_init=20, random_state=seed).fit(Z)
    labels = km.labels_
    pca = PCA(n_components=2, random_state=seed)
    coords = pca.fit_transform(Z)

    # Centroids in PCA space for annotation.
    centroids = np.vstack([coords[labels == c].mean(axis=0) for c in range(k)])

    prof = (
        df.assign(_cluster=labels)
        .groupby("_cluster")[list(features) + ["obesity", "RIDAGEYR"]]
        .mean()
    )
    overall = df[list(features)].mean()
    spread = df[list(features)].std(ddof=0).replace(0, np.nan)
    z = (prof[list(features)] - overall) / spread

    sizes = {int(c): int((labels == c).sum()) for c in range(k)}
    obesity = {int(c): float(prof.loc[c, "obesity"]) for c in range(k)}
    profiles = {
        int(c): {f: float(prof.loc[c, f]) for f in features} for c in range(k)
    }
    zprofiles = {
        int(c): {f: float(z.loc[c, f]) for f in features} for c in range(k)
    }

    summary = {
        "method": "KMeans on standardized habit features; PCA for the 2-D map",
        "k": int(k),
        "seed": int(seed),
        "n": int(len(df)),
        "features": list(features),
        "silhouette_by_k": {int(a): round(b, 4) for a, b in sil.items()},
        "silhouette": round(sil[k], 4),
        "pca_explained_variance": [float(v) for v in pca.explained_variance_ratio_],
        "sizes": sizes,
        "obesity_rate": obesity,
        "labels": {int(c): CLUSTER_LABELS.get(c, f"Кластер {c + 1}") for c in range(k)},
        "profiles": profiles,
        "z_profiles": zprofiles,
        "note": (
            "Кластеры описательные: это устойчивые комбинации привычек, а не "
            "причинные типы. Silhouette невысокий, поэтому границы когорт "
            "следует читать как разведочные. Различия по ожирению — ассоциации."
        ),
    }
    return {
        "summary": summary,
        "coords": coords,
        "labels": labels,
        "centroids": centroids,
        "feature_matrix": X,
    }
