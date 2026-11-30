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
ax.set_title(f"Когорты привычек: ожирение {min(rates):.0f}–{max(rates):.0f}% (n={c['n']})", fontsize=11)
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
compact = rows
for i, r in enumerate(compact):
    color = "#2f6f4e" if r["dataset"] in {"Fixed", "Random"} else "#3b7ea1"
    ax.errorbar(
        r["r"], i,
        xerr=[[r["r"] - r["ci_low"]], [r["ci_high"] - r["r"]]],
        fmt="o", color=color, ecolor="#7f8c8d", capsize=2,
    )
ax.axvline(0, color="#b03a2e", ls="--", lw=0.8)
ax.set_yticks(range(len(compact)), [r["dataset"] for r in compact], fontsize=6.5)
ax.set_xlabel("Spearman r (95% CI)", fontsize=7)
ax.tick_params(axis="x", labelsize=7)
ax.grid(axis="x", alpha=0.2)
ax.invert_yaxis()
fig.tight_layout(pad=0.2)
fig.savefig(OUT / "meta_summary_slide.png", dpi=220, bbox_inches="tight")
plt.close(fig)

print("saved", OUT / "cluster_obesity_slide.png")
print("saved", OUT / "meta_summary_slide.png")

# ---- compact AUC dot plot for slide 5 ---------------------------------------
auc = M["model"]["logistic"]["roc_auc"]
lo, hi = M["model"]["logistic"]["auc_ci"]
fig, ax = plt.subplots(figsize=(6.2, 1.45))
ax.scatter([0.500], [0], s=45, color="#7f8c8d", zorder=3)
ax.errorbar([auc], [1], xerr=[[auc - lo], [hi - auc]], fmt="o",
            color="#2f6f4e", ecolor="#1f1f1f", capsize=4, ms=6, zorder=3)
ax.axvline(0.500, color="#b03a2e", ls=":", lw=1)
ax.text(0.505, 0, "0.500", va="center", fontsize=7, color="#333")
ax.text(auc + 0.004, 1.18, f"{auc:.3f} ({lo:.3f}–{hi:.3f})", fontsize=7)
ax.set_yticks([0, 1], ["Baseline", "Логит"], fontsize=7)
ax.set_ylim(-0.6, 1.5)
ax.set_xlim(0.45, 0.72)
ax.set_xlabel("ROC AUC, test", fontsize=7)
ax.tick_params(axis="x", labelsize=7)
ax.grid(axis="x", alpha=0.2)
fig.tight_layout(pad=0.2)
fig.savefig(OUT / "model_auc_slide.png", dpi=220, bbox_inches="tight")
plt.close(fig)
print("saved", OUT / "model_auc_slide.png")

# ---- habit-only dot-and-whisker chart for slide 7 ----------------------------
blocks = [b for b in M["blocks"] if b["block"] != "контроль"]
order = sorted(blocks, key=lambda b: b["importance"], reverse=True)
labels_b = [b["block"].capitalize() for b in order]
colors_b = ["#2f6f4e", "#3b7ea1", "#b07a2a", "#7a4f9a"]
fig, ax = plt.subplots(figsize=(6.8, 3.25))
y = np.arange(len(order))
for i, b in enumerate(order):
    color = colors_b[i % len(colors_b)]
    ax.hlines(i, b["ci_low"], b["ci_high"], color=color, lw=3.2, alpha=0.55,
              zorder=2, capstyle="round")
    ax.scatter(b["importance"], i, s=95, color=color, edgecolor="white",
               linewidth=1.1, zorder=3)
    ax.text(
        1.02, i,
        f"{b['importance']:.3f}  ({b['ci_low']:.3f}–{b['ci_high']:.3f})",
        va="center", fontsize=8, color="#222",
        transform=ax.get_yaxis_transform(), clip_on=False,
    )

ax.axvline(0, color="#333", lw=1)
ax.set_yticks(y, labels_b, fontsize=10)
ax.invert_yaxis()
lo_x = min(0.0, min(b["ci_low"] for b in order)) - 0.004
hi_x = max(b["ci_high"] for b in order) + 0.004
ax.set_xlim(lo_x, hi_x)
ax.set_ylim(3.55, -0.75)
ax.set_xlabel("Δ ROC AUC (95% CI): 0 = блок не даёт вклада", fontsize=9)
ax.set_title("Вклад четырёх блоков привычек", fontsize=12)
ax.text(1.02, -0.62, "ΔAUC (95% CI)", fontsize=7.5, color="#666",
        transform=ax.get_yaxis_transform(), clip_on=False)
ax.grid(axis="x", alpha=0.18)
for side in ["top", "right"]:
    ax.spines[side].set_visible(False)
control = next(b for b in M["blocks"] if b["block"] == "контроль")
fig.text(0.01, 0.01, f"Контроль ({control['importance']:.3f}) не показан: это ориентир, не привычка.  "
         f"test n = {M['split']['n_test']}; CI — bootstrap test + permutation",
         fontsize=7, color="#555")
fig.tight_layout(rect=(0, 0.04, 1, 1))
fig.savefig(OUT / "blocks_importance_slide.png", dpi=220, bbox_inches="tight")
plt.close(fig)
print("saved", OUT / "blocks_importance_slide.png")
