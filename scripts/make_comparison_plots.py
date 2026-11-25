#!/usr/bin/env python3
"""Generate comparison figures for the HepatoOmics SPEC.

Reads benchmarks/published_baselines.csv and benchmarks/capability_matrix.csv,
plus an optional benchmarks/results/*.csv (same columns as published_baselines,
with method starting "HepatoOmics"). Writes PNG and SVG to --out-dir.

No fabricated numbers: every published value comes from the CSVs, which trace
back to docs/research/sota-2026.md.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

# Okabe-Ito colourblind-safe palette.
C_YES = "#009E73"
C_PARTIAL = "#E69F00"
C_NO = "#D55E00"
C_UNKNOWN = "#999999"
C_BAR = "#0072B2"
C_HIGHLIGHT = "#CC79A7"
C_TARGET = "#444444"
C_PLANNED = "#CDEBF7"
STATE_COLOURS = {"planned": C_PLANNED, "yes": C_YES, "partial": C_PARTIAL,
                 "no": C_NO, "unknown": C_UNKNOWN}
LIGHT_STATES = {"unknown", "planned"}

FOOTNOTE = (
    "Values from different papers are not directly comparable; "
    "see docs/research/sota-2026.md"
)

# task value in CSV -> (filename stem, plot title, x label)
TASK_GROUPS = [
    ("CYP2D6 star-allele calling", "task_cyp2d6_calling",
     "CYP2D6 star-allele calling accuracy", "accuracy (%)"),
    ("HCC survival", "task_hcc_survival",
     "HCC survival discrimination", "C-index"),
    ("liver tumour segmentation", "task_liver_tumour_segmentation",
     "Liver tumour segmentation", "Dice"),
    ("ADE relation extraction", "task_ade_relation_extraction",
     "ADE relation extraction", "F1 (%)"),
]


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _load_baselines(root: Path) -> pd.DataFrame:
    base = pd.read_csv(root / "benchmarks" / "published_baselines.csv")
    results_dir = root / "benchmarks" / "results"
    frames = [base]
    if results_dir.is_dir():
        for f in sorted(results_dir.glob("*.csv")):
            frames.append(pd.read_csv(f))
    df = pd.concat(frames, ignore_index=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna(subset=["value"])


def _save(fig, out_dir: Path, stem: str) -> None:
    fig.savefig(out_dir / f"{stem}.png", dpi=150, bbox_inches="tight")
    fig.savefig(out_dir / f"{stem}.svg", bbox_inches="tight")
    plt.close(fig)


def plot_capability_matrix(root: Path, out_dir: Path) -> None:
    df = pd.read_csv(root / "benchmarks" / "capability_matrix.csv")
    caps = df["capability"].tolist()
    tools = [c for c in df.columns if c != "capability"]
    matrix = df[tools].to_numpy()

    fig, ax = plt.subplots(figsize=(1.1 * len(tools) + 3, 0.55 * len(caps) + 2))
    for i in range(len(caps)):
        for j in range(len(tools)):
            state = str(matrix[i, j]).strip().lower()
            ax.add_patch(plt.Rectangle((j, len(caps) - 1 - i), 1, 1,
                                       facecolor=STATE_COLOURS.get(state, C_UNKNOWN),
                                       edgecolor="white"))
            ax.text(j + 0.5, len(caps) - 1 - i + 0.5, state, ha="center",
                    va="center", fontsize=8, color="black" if state in LIGHT_STATES else "white")
    ax.set_xlim(0, len(tools))
    ax.set_ylim(0, len(caps))
    ax.set_xticks([j + 0.5 for j in range(len(tools))])
    ax.set_xticklabels(tools, rotation=40, ha="right", fontsize=8)
    ax.set_yticks([len(caps) - 1 - i + 0.5 for i in range(len(caps))])
    ax.set_yticklabels(caps, fontsize=8)
    ax.tick_params(length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_title("Capability matrix (HepatoOmics column = planned, not built)",
                 fontsize=11)
    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=STATE_COLOURS[k])
               for k in STATE_COLOURS]
    ax.legend(handles, list(STATE_COLOURS), loc="upper left",
              bbox_to_anchor=(1.01, 1.0), fontsize=8, title="state")
    ax.text(1.01, 0.0, "planned = specified in docs/spec,\nnot yet built or measured.\n"
            "unknown = not verified;\nnever assumed 'no'.",
            transform=ax.transAxes, fontsize=7, color="#555555", va="bottom")
    _save(fig, out_dir, "capability_matrix")


def plot_task(df: pd.DataFrame, out_dir: Path, task: str, stem: str,
              title: str, xlabel: str) -> None:
    sub = df[df["task"] == task].copy()
    if sub.empty:
        return
    published = sub[~sub["method"].astype(str).str.startswith("HepatoOmics")]
    ours = sub[sub["method"].astype(str).str.startswith("HepatoOmics")]

    pub = published.sort_values("value")  # ascending -> best at top after invert
    labels = pub["method"].tolist()
    values = pub["value"].tolist()

    fig, ax = plt.subplots(figsize=(8, 0.5 * (len(labels) + len(ours) + 3) + 1.5))
    ypos = list(range(len(labels)))
    bars = ax.barh(ypos, values, color=C_BAR, edgecolor="black", linewidth=0.5)
    for y, v in zip(ypos, values):
        ax.text(v, y, f" {v:g}", va="center", ha="left", fontsize=8)

    if not ours.empty:
        o = ours.sort_values("value")
        oy = list(range(len(labels), len(labels) + len(o)))
        ax.barh(oy, o["value"].tolist(), color=C_HIGHLIGHT, edgecolor="black",
                linewidth=0.5)
        for y, v in zip(oy, o["value"].tolist()):
            ax.text(v, y, f" {v:g} (HepatoOmics)", va="center", ha="left",
                    fontsize=8, fontweight="bold")
    else:
        # hatched placeholder bar
        best = max(values)
        py = len(labels)
        ax.barh([py], [best], color="white", edgecolor=C_HIGHLIGHT, hatch="///",
                linewidth=0.8)
        ax.text(best, py, " HepatoOmics: not yet measured", va="center",
                ha="left", fontsize=8, color=C_HIGHLIGHT)

    target = max(values)
    ax.axvline(target, color=C_TARGET, linestyle="--", linewidth=1)
    ax.text(target, -0.8, f"target to beat = {target:g} ", color=C_TARGET,
            fontsize=7, ha="right", va="center")

    ax.set_yticks(list(ypos) + ([py] if ours.empty else list(oy)))
    ax.set_yticklabels(labels + (["HepatoOmics"] if ours.empty else o["method"].tolist()),
                       fontsize=8)
    ax.set_xlabel(xlabel, fontsize=9)
    ax.set_title(title, fontsize=11)
    ax.invert_yaxis()

    sources = sorted(set(pub["source_url"].astype(str)))
    src_text = "Sources: " + "; ".join(sources)
    fig.text(0.01, 0.01, src_text, fontsize=6, color="#555555", wrap=True)
    fig.text(0.01, 0.035, FOOTNOTE, fontsize=6, color="#888888")
    fig.subplots_adjust(bottom=0.2)
    _save(fig, out_dir, stem)


def plot_differentiation(root: Path, out_dir: Path) -> None:
    df = pd.read_csv(root / "benchmarks" / "capability_matrix.csv")
    tools = [c for c in df.columns if c != "capability"]
    yes = [(df[t].astype(str).str.lower() == "yes").sum() for t in tools]
    partial = [(df[t].astype(str).str.lower() == "partial").sum() for t in tools]
    planned = [(df[t].astype(str).str.lower() == "planned").sum() for t in tools]

    fig, ax = plt.subplots(figsize=(1.0 * len(tools) + 3, 5))
    x = range(len(tools))
    ax.bar([i - 0.27 for i in x], planned, width=0.27, color=C_PLANNED,
           edgecolor="#0072B2", hatch="//", label="planned (not built)")
    ax.bar(list(x), yes, width=0.27, color=C_YES, label="yes")
    ax.bar([i + 0.27 for i in x], partial, width=0.27, color=C_PARTIAL, label="partial")
    ax.set_xticks(list(x))
    ax.set_xticklabels(tools, rotation=40, ha="right", fontsize=8)
    ax.set_ylabel("capability count", fontsize=9)
    ax.set_title("Capabilities per tool (HepatoOmics bars are planned scope, not results)",
                 fontsize=11)
    ax.legend(fontsize=8)
    _save(fig, out_dir, "differentiation")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="docs/spec/figures",
                        help="output directory for PNG/SVG figures")
    args = parser.parse_args(argv)

    root = _repo_root()
    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = (Path.cwd() / out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = _load_baselines(root)
    plot_capability_matrix(root, out_dir)
    for task, stem, title, xlabel in TASK_GROUPS:
        plot_task(df, out_dir, task, stem, title, xlabel)
    plot_differentiation(root, out_dir)
    print(f"wrote figures to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())