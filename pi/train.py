#!/usr/bin/env python3
"""
Train the in-bag classifier from data.csv (made by collect.py), compare it to the
single-receiver threshold baseline, and write the Results-section numbers and figures.
Saves model.joblib, which checkpack_hub.py loads automatically.

  python3 train.py                                  # uses data.csv
  python3 train.py --model logreg
  python3 train.py --test-data data_room2.csv       # also: train on data.csv, test on another room

Samples: one per (tag, 2-second bucket), with features = [RSSI at each receiver]
in config.RECEIVERS order: each receiver's latest reading of the tag within STALE_S seconds,
or MISSING_RSSI if it heard nothing in that time. That is the same vector the hub builds at
check time.

Split: within each position, the first 70% of time trains and the last 30% tests.
A random split would leak, because neighboring 2-second windows are nearly identical.

Outputs (in --out, default results/):
  train_summary.md            tables to paste into the paper
  metrics.json                the same numbers, machine-readable
  accuracy_by_position.png    baseline vs multi-receiver, per position
  receivers_ablation.png      accuracy with 1, 2 and 3 receivers
  confusion_matrix.png        multi-receiver model on the test split
"""
import argparse
import json
import os
from itertools import combinations

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import config as C


def build_samples(df):
    """One sample per (tag, 2-s bucket). Each receiver's feature is its latest real reading of that
    tag within the last STALE_S seconds, which is exactly what checkpack_hub.feature_vector sees at
    check time. Using only the readings inside one 2-s bucket would leave most features at
    MISSING_RSSI (tags are heard in ~1 of 4 windows) and train on sparser vectors than the hub uses."""
    df = df.copy()
    df["rssi"] = pd.to_numeric(df["rssi"], errors="coerce")
    df["bucket"] = (df["pi_time"] // 2).astype(int)
    grid = df[["position", "in_bag", "mac", "bucket"]].drop_duplicates()
    grid["t"] = (grid["bucket"] + 1) * 2.0  # sample at the end of each bucket
    grid = grid.sort_values("t")
    heard = df.dropna(subset=["rssi"])
    for rx in C.RECEIVERS:
        h = (heard[heard["receiver"] == rx][["position", "mac", "pi_time", "rssi"]]
             .rename(columns={"pi_time": "t", "rssi": rx}).sort_values("t"))
        grid = pd.merge_asof(grid, h, on="t", by=["position", "mac"], direction="backward",
                             tolerance=C.STALE_S)
    wide = grid.drop(columns="t")
    wide[C.RECEIVERS] = wide[C.RECEIVERS].fillna(C.MISSING_RSSI)
    wide["item"] = wide["mac"].map(C.TAGS).fillna("?")
    return wide.sort_values("bucket").reset_index(drop=True)


def time_split(wide, frac=0.7):
    train, test = [], []
    for _, g in wide.groupby("position"):
        cut = int(len(g) * frac)
        train.append(g.iloc[:cut])
        test.append(g.iloc[cut:])
    return pd.concat(train), pd.concat(test).reset_index(drop=True)


def make_model(kind):
    # class_weight="balanced": outside positions outnumber "inside" several times over, and an
    # unweighted model leans toward "not in bag", i.e. false missing-item alarms.
    if kind == "rf":
        return RandomForestClassifier(n_estimators=200, max_depth=6, random_state=0, class_weight="balanced")
    return make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced"))


def fit_threshold(train):
    """Baseline: one receiver, one threshold (in bag if RSSI >= thr). Best on train."""
    best = None
    for rx in C.RECEIVERS:
        x, y = train[rx].values, train["in_bag"].values
        for thr in np.unique(x):
            acc = ((x >= thr) == y).mean()
            if best is None or acc > best[2]:
                best = (rx, thr, acc)
    return best[0], best[1]


def predict_threshold(df, rx, thr):
    return (df[rx].values >= thr).astype(int)


def metrics(y, pred):
    """Accuracy plus precision/recall/F1 for the 'in bag' class (label 1)."""
    p, r, f, _ = precision_recall_fscore_support(y, pred, labels=[1], average=None, zero_division=0)
    return {"accuracy": float((pred == y).mean()), "precision": float(p[0]),
            "recall": float(r[0]), "f1": float(f[0]), "n": int(len(y))}


def per_group_accuracy(test, pred, col):
    return {str(k): float((pred[idx] == test["in_bag"].values[idx]).mean())
            for k, idx in test.groupby(col).indices.items()}


def position_order(positions):
    """inside first, then distances in numeric order, then other negatives alphabetically."""
    def key(p):
        if p == "inside":
            return (0, 0.0, p)
        if p.endswith("m"):
            try:
                return (1, float(p[:-1]), p)
            except ValueError:
                pass
        return (2, 0.0, p)
    return sorted(positions, key=key)


def save_figures(out, pos_base, pos_multi, ablation, cm, model_name):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("[figures] matplotlib not installed, skipping PNGs (pip install matplotlib)")
        return []

    files = []
    positions = position_order(pos_base)
    x = np.arange(len(positions))
    fig, ax = plt.subplots(figsize=(max(6, 1.1 * len(positions)), 3.6))
    ax.bar(x - 0.2, [pos_base[p] for p in positions], 0.4, label="Single receiver (threshold)", color="#9aa5b1")
    ax.bar(x + 0.2, [pos_multi[p] for p in positions], 0.4, label=f"3 receivers ({model_name})", color="#2f6fdf")
    ax.set_xticks(x, positions)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Accuracy")
    ax.set_xlabel("Tag position")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    files.append(os.path.join(out, "accuracy_by_position.png"))
    fig.savefig(files[-1], dpi=200)
    plt.close(fig)

    labels = list(ablation)
    fig, ax = plt.subplots(figsize=(max(6, 0.9 * len(labels)), 3.4))
    colors = ["#9aa5b1" if l.count("+") == 0 else "#7fa6ef" if l.count("+") == 1 else "#2f6fdf" for l in labels]
    ax.bar(labels, [ablation[l] for l in labels], color=colors)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Accuracy")
    ax.set_xlabel("Receivers used")
    ax.tick_params(axis="x", rotation=20)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    files.append(os.path.join(out, "receivers_ablation.png"))
    fig.savefig(files[-1], dpi=200)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(3.6, 3.2))
    ax.imshow(cm, cmap="Blues")
    names = ["not in bag", "in bag"]
    ax.set_xticks([0, 1], names)
    ax.set_yticks([0, 1], names)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("Actual")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, int(cm[i, j]), ha="center", va="center",
                    color="white" if cm[i, j] > cm.max() / 2 else "black")
    fig.tight_layout()
    files.append(os.path.join(out, "confusion_matrix.png"))
    fig.savefig(files[-1], dpi=200)
    plt.close(fig)
    return files


def fmt_row(name, m):
    return f"| {name} | {m['accuracy']:.3f} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} |"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data.csv")
    ap.add_argument("--model", choices=["logreg", "rf"], default="rf")
    ap.add_argument("--test-data", help="optional second session (e.g. another room) to test generalization")
    ap.add_argument("--out", default=None, help="results folder (default: results, or results_lenient)")
    ap.add_argument("--lenient", action="store_true",
                    help="count 'beside' (touching the bag) as in the bag, so only ~1 m and further is 'out'. "
                         "For a forgiving live demo; the strict run is the one to report as the main result.")
    args = ap.parse_args()
    args.out = args.out or ("results_lenient" if args.lenient else "results")
    os.makedirs(args.out, exist_ok=True)

    raw = pd.read_csv(args.data)
    if args.lenient:
        raw.loc[raw["position"] == "beside", "in_bag"] = 1
    wide = build_samples(raw)
    train, test = time_split(wide)
    if train["in_bag"].nunique() < 2:
        raise SystemExit("Need both 'inside' and at least one outside position in the data.")
    print(f"{len(wide)} samples ({len(train)} train / {len(test)} test), "
          f"positions: {position_order(wide.position.unique())}")
    y = test["in_bag"].values

    # Baseline vs multi-receiver
    rx, thr = fit_threshold(train)
    base_pred = predict_threshold(test, rx, thr)
    clf = make_model(args.model).fit(train[C.RECEIVERS].values, train["in_bag"].values)
    pred = clf.predict(test[C.RECEIVERS].values)
    m_base, m_multi = metrics(y, base_pred), metrics(y, pred)
    pos_base = per_group_accuracy(test, base_pred, "position")
    pos_multi = per_group_accuracy(test, pred, "position")
    item_multi = per_group_accuracy(test, pred, "item")
    cm = confusion_matrix(y, pred, labels=[0, 1])

    # Receiver ablation: same model on every subset of receivers
    ablation = {}
    for k in range(1, len(C.RECEIVERS) + 1):
        for subset in combinations(C.RECEIVERS, k):
            cols = list(subset)
            p = make_model(args.model).fit(train[cols].values, train["in_bag"].values).predict(test[cols].values)
            ablation["+".join(cols)] = float((p == y).mean())

    # Optional cross-session test: train on all of --data, test on --test-data
    cross = None
    if args.test_data:
        other = build_samples(pd.read_csv(args.test_data))
        full = make_model(args.model).fit(wide[C.RECEIVERS].values, wide["in_bag"].values)
        rx_f, thr_f = fit_threshold(wide)
        yo = other["in_bag"].values
        cross = {"baseline": metrics(yo, predict_threshold(other, rx_f, thr_f)),
                 "multi": metrics(yo, full.predict(other[C.RECEIVERS].values)),
                 "by_position": per_group_accuracy(other, full.predict(other[C.RECEIVERS].values), "position")}

    # print + write summary
    lines = [
        f"# Training results ({args.model}{', lenient: beside counts as in bag' if args.lenient else ''})", "",
        f"Data: `{args.data}`, {len(wide)} samples (one per tag per 2 s), "
        f"{len(train)} train / {len(test)} test (time-based split, last 30% of each position).", "",
        f"Baseline: best single receiver + threshold on train = **{rx}**, in bag if RSSI >= {thr:.1f} dBm.", "",
        "| Method | Accuracy | Precision (in bag) | Recall (in bag) | F1 |", "|---|---|---|---|---|",
        fmt_row("Single receiver (threshold)", m_base), fmt_row(f"3 receivers ({args.model})", m_multi), "",
        "## Accuracy by tag position", "", "| Position | Baseline | 3 receivers |", "|---|---|---|",
        *[f"| {p} | {pos_base[p]:.3f} | {pos_multi[p]:.3f} |" for p in position_order(pos_base)], "",
        "## Receiver ablation (same model, subset of receivers)", "", "| Receivers | Accuracy |", "|---|---|",
        *[f"| {k} | {v:.3f} |" for k, v in ablation.items()], "",
        "## Accuracy by item (3 receivers)", "", "| Item | Accuracy |", "|---|---|",
        *[f"| {k} | {v:.3f} |" for k, v in sorted(item_multi.items())], "",
        "## Confusion matrix (3 receivers, test split)", "",
        "| | Predicted not in bag | Predicted in bag |", "|---|---|---|",
        f"| Actually not in bag | {cm[0, 0]} | {cm[0, 1]} |", f"| Actually in bag | {cm[1, 0]} | {cm[1, 1]} |",
    ]
    if cross:
        lines += ["", f"## Generalization: train on `{args.data}`, test on `{args.test_data}`", "",
                  "| Method | Accuracy | Precision | Recall | F1 |", "|---|---|---|---|---|",
                  fmt_row("Single receiver (threshold)", cross["baseline"]),
                  fmt_row(f"3 receivers ({args.model})", cross["multi"]), "",
                  "| Position | 3 receivers |", "|---|---|",
                  *[f"| {p} | {cross['by_position'][p]:.3f} |" for p in position_order(cross["by_position"])]]
    summary = "\n".join(lines) + "\n"
    print("\n" + summary)
    with open(os.path.join(args.out, "train_summary.md"), "w") as f:
        f.write(summary)
    with open(os.path.join(args.out, "metrics.json"), "w") as f:
        json.dump({"model": args.model, "baseline_rule": {"receiver": rx, "threshold": float(thr)},
                   "baseline": m_base, "multi": m_multi, "by_position": {"baseline": pos_base, "multi": pos_multi},
                   "by_item": item_multi, "ablation": ablation, "confusion_matrix": cm.tolist(),
                   "cross_session": cross}, f, indent=2)
    figs = save_figures(args.out, pos_base, pos_multi, ablation, cm, args.model)

    clf.fit(wide[C.RECEIVERS].values, wide["in_bag"].values)  # refit on everything for deployment
    joblib.dump(clf, C.MODEL_PATH)
    print(f"Wrote {args.out}/train_summary.md, metrics.json" + (f", {len(figs)} figures" if figs else ""))
    print(f"Saved {C.MODEL_PATH} (trained on all data)")


if __name__ == "__main__":
    main()
