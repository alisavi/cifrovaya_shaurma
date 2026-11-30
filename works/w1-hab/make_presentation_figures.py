# -*- coding: utf-8 -*-
"""Generate the two compact defense charts from out/metrics.json."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out" / "figures"
OUT.mkdir(parents=True, exist_ok=True)
M = json.loads((ROOT / "out" / "metrics.json").read_text(encoding="utf-8"))

# ---- cohort obesity bar chart -------------------------------------------------
c = M["clusters"]
labels = [c["labels"][str(i)] for i in range(c["k"])]
sizes = [c["sizes"][str(i)] for i in range(c["k"])]
rates = [c["obesity_rate"][str(i)] * 100 for i in range(c["k"])]
colors = ["#2f6f4e", "#3b7ea1", "#b07a2a", "#7a4f9a"][: c["k"]]

fig, ax = plt.subplots(figsize=(7.2, 2.8))
y = np.arange(len(labels))
ax.barh(y, rates, color=colors, height=0.62)
for i, (r, n) in enumerate(zip(rates, sizes)):
    ax.text(r + 1, i, f"{r:.0f}%  ·  n={n}", va="center", fontsize=9)
ax.set_yticks(y, labels, fontsize=9)
ax.set_xlim(0, 68)
ax.set_xlabel("Доля с ожирением, %", fontsize=9)
ax.set_title(f"Когорты привычек: ожирение 39–56% (n={c['n']})", fontsize=11)
ax.grid(axis="x", alpha=0.2)
ax.invert_yaxis()
fig.tight_layout()
fig.savefig(OUT / "cluster_obesity.png", dpi=180, bbox_inches="tight")
plt.close(fig)

# ---- compact meta forest ------------------------------------------------------
m = M["meta_analysis"]
rows = list(m["rows"]) + [
    {"dataset": "Fixed", "r": m["fixed"]["r"], "ci_low": m["fixed"]["ci_low"],
     "ci_high": m["fixed"]["ci_high"]},
    {"dataset": "Random", "r": m["random"]["r"], "ci_low": m["random"]["ci_low"],
     "ci_high": m["random"]["ci_high"]},
]
fig, ax = plt.subplots(figsize=(7.2, 2.8))
for i, r in enumerate(rows):
    color = "#2f6f4e" if r["dataset"] in {"Fixed", "Random"} else "#3b7ea1"
    ax.errorbar(
        r["r"], i,
        xerr=[[r["r"] - r["ci_low"]], [r["ci_high"] - r["r"]]],
        fmt="o", color=color, ecolor="#7f8c8d", capsize=3,
    )
ax.axvline(0, color="#b03a2e", ls="--", lw=1)
ax.set_yticks(range(len(rows)), [r["dataset"] for r in rows], fontsize=9)
ax.set_xlabel("Spearman r (95% CI): активность–ИМТ", fontsize=9)
ax.set_title(f"Мета-анализ: fixed {m['fixed']['r']:.2f}, random {m['random']['r']:.2f}, I²={m['i2']:.0f}%", fontsize=10)
ax.grid(axis="x", alpha=0.2)
ax.invert_yaxis()
fig.tight_layout()
fig.savefig(OUT / "meta_summary.png", dpi=180, bbox_inches="tight")
plt.close(fig)

# ---- wide/short versions for the code-slide panels ---------------------------
fig, ax = plt.subplots(figsize=(7.6, 1.35))
ax.barh(y, rates, color=colors, height=0.62)
for i, (r, n) in enumerate(zip(rates, sizes)):
    ax.text(r + 1, i, f"{r:.0f}%  n={n}", va="center", fontsize=7)
ax.set_yticks(y, labels, fontsize=7.5)
ax.set_xlim(0, 70)
ax.set_xlabel("Доля с ожирением, %", fontsize=7)
ax.tick_params(axis="x", labelsize=7)
ax.grid(axis="x", alpha=0.2)
ax.invert_yaxis()
fig.tight_layout(pad=0.2)
fig.savefig(OUT / "cluster_obesity_slide.png", dpi=220, bbox_inches="tight")
plt.close(fig)

fig, ax = plt.subplots(figsize=(7.6, 1.35))
compact = [r for r in rows if r["dataset"] != "Fixed"]
for i, r in enumerate(compact):
    color = "#2f6f4e" if r["dataset"] == "Random" else "#3b7ea1"
    ax.errorbar(
        r["r"], i,
        xerr=[[r["r"] - r["ci_low"]], [r["ci_high"] - r["r"]]],
        fmt="o", color=color, ecolor="#7f8c8d", capsize=2,
    )
ax.axvline(0, color="#b03a2e", ls="--", lw=0.8)
ax.set_yticks(range(len(compact)), [r["dataset"] for r in compact], fontsize=7)
ax.set_xlabel("Spearman r (95% CI)", fontsize=7)
ax.tick_params(axis="x", labelsize=7)
ax.grid(axis="x", alpha=0.2)
ax.invert_yaxis()
fig.tight_layout(pad=0.2)
fig.savefig(OUT / "meta_summary_slide.png", dpi=220, bbox_inches="tight")
plt.close(fig)

print("saved", OUT / "cluster_obesity_slide.png")
print("saved", OUT / "meta_summary_slide.png")

# ---- compact AUC bars for slide 5 --------------------------------------------
auc = M["model"]["logistic"]["roc_auc"]
lo, hi = M["model"]["logistic"]["auc_ci"]
fig, ax = plt.subplots(figsize=(6.2, 1.25))
names = ["Baseline", "Логит"]
vals = [0.500, auc]
colors2 = ["#9aa0a6", "#2f6f4e"]
ax.barh(names, vals, color=colors2, height=0.55)
ax.errorbar([auc], [1], xerr=[[auc - lo], [hi - auc]], fmt="none",
            ecolor="#1f1f1f", capsize=3, lw=1)
ax.text(0.505, 0, "0.500", va="center", fontsize=7)
ax.text(auc + 0.005, 1, f"{auc:.3f} ({lo:.3f}–{hi:.3f})", va="center", fontsize=7)
ax.set_xlim(0.45, 0.72)
ax.set_xlabel("ROC AUC, test", fontsize=7)
ax.tick_params(labelsize=7)
ax.grid(axis="x", alpha=0.2)
fig.tight_layout(pad=0.2)
fig.savefig(OUT / "model_auc_slide.png", dpi=220, bbox_inches="tight")
plt.close(fig)
print("saved", OUT / "model_auc_slide.png")
