"""Export GR00T Trainer history, for updates on the expanded C6 dataset."""

import csv
import math


def update(root, history, saves, schedule, start, warmup):
    keys = ("step", "loss", "learning_rate", "grad_norm")
    rows = [[h.get(k) for k in keys] for h in history if "loss" in h and "step" in h]
    if not rows:
        return
    tmp = root / ".metrics.tmp"
    with tmp.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(keys)
        writer.writerows(rows)
    tmp.replace(root / "metrics.csv")

    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import FuncFormatter

    steps, loss, lr, _ = np.array(rows, dtype=float).T
    end = max(saves)
    navy, blue, gold = "#142b44", "#1864bb", "#ae5319"
    fig = Figure(figsize=(11, 6.6), dpi=120)
    FigureCanvasAgg(fig)
    ax, rate = fig.subplots(2, gridspec_kw={"height_ratios": [1.55, 1]})
    fig.subplots_adjust(left=0.095, right=0.965, top=0.845, bottom=0.1, hspace=0.62)
    fig.text(.095, .93, "GR00T N1.7   /   C6   •   190 train / 10 held out", color=navy, size=16, weight="bold")
    fig.text(.965, .93, f"Step {int(steps[-1]):,} of {end:,}    |    Train loss {loss[-1]:.4g}",
             ha="right", color=navy, size=12)
    for axis in (ax, rate):
        axis.spines[["top", "right", "left"]].set_visible(False)
        axis.spines["bottom"].set_color("#c6d4e3")
        axis.tick_params(length=0, pad=7, labelsize=9, colors="#405a73")
        axis.grid(axis="y", color="#e3ebf2")
        axis.set_axisbelow(True)
    ax.set_title("Training loss", loc="left", color=navy, weight="bold", fontsize=11)
    ax.set_xlim(start, start + max((steps[-1]-start)*1.015, 20))
    for mark in saves:
        if mark <= steps[-1]:
            ax.axvline(mark, color="#adc3d0", ls=":", lw=1)
    if np.all(loss > 0):
        ax.set_yscale("log")
        ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:g}"))
        ax.tick_params(which="minor", length=0)
    ax.plot(steps, loss, marker="." if len(rows)<4 else None, color="#8bbbe9", lw=1.2, label="Logged loss")
    smoothed = np.cumsum(loss)
    smoothed[10:] -= smoothed[:-10].copy()
    smoothed /= np.minimum(10, np.arange(1, len(loss) + 1))
    ax.plot(steps, smoothed, color=blue, lw=1.9, label="10-log trailing mean")
    ax.set_xlabel("Completed optimizer steps", color=navy, fontsize=9)
    ax.legend(loc="upper right", frameon=False, fontsize=9, ncol=2)
    rate.set_title("Learning rate    /    8 half-epoch checkpoints", loc="left",
                   color=navy, weight="bold", fontsize=11)
    x = np.r_[start, np.linspace(start + warmup, end, 500)]
    y = np.array([schedule(s) for s in x])
    rate.plot(x, y, color="#9cacc1", ls="--", lw=1.6, label="Cosine plan")
    rate.plot(steps, lr, marker='.' if len(rows)<4 else None, color=gold, lw=2.1, label="Logged rate")
    rate.set_xlim(start, end + 300)
    rate.set_ylim(-0.0000006, 0.0000163)
    rate.set_yticks([0, 5e-6, 1e-5, 1.5e-5], labels=["0", "5e−6", "1e−5", "1.5e−5"])
    rate.set_xticks([start, *saves], labels=["0"] + [f"{e:g}" for e in saves.values()])
    rate.set_xlabel("Additional equivalent epochs", color=navy, fontsize=9)
    for mark in saves:
        rate.axvline(mark, color="#d6e0ea", ls=":", lw=1)
        rate.scatter(mark, np.interp(mark, x, y), s=25, zorder=4, edgecolor=gold,
                     facecolor=gold if mark <= steps[-1] else "white")
    rate.legend(loc="upper right", frameon=False, fontsize=9, ncol=2)
    fig.savefig(tmp, format="png")
    tmp.replace(root / "loss.png")
    fig.clear()
