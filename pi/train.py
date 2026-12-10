#!/usr/bin/env python3
"""
Train the in-bag classifier from data.csv (made by collect.py) and compare it to
the single-receiver threshold baseline. Saves model.joblib, which checkpack_hub.py
loads automatically.

  python3 train.py                 # uses data.csv
  python3 train.py --data data.csv --model rf

Samples: one per (tag, 2-second bucket), with features = [RSSI at each receiver]
in config.RECEIVERS order. A missing receiver reading becomes MISSING_RSSI, the same
way the hub builds features at check time.

Split: within each position, the first 70% of time trains and the last 30% tests.
A random split would leak, because neighboring 2-second windows are nearly identical.
"""
import argparse

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import config as C


def build_samples(df):
    df = df.copy()
    df["rssi"] = pd.to_numeric(df["rssi"], errors="coerce")
    df["bucket"] = (df["pi_time"] // 2).astype(int)
    wide = df.pivot_table(index=["position", "in_bag", "mac", "bucket"], columns="receiver",
                          values="rssi", aggfunc="mean")
    wide = wide.reindex(columns=C.RECEIVERS).fillna(C.MISSING_RSSI).reset_index()
    return wide.sort_values("bucket")


def time_split(wide, frac=0.7):
    train, test = [], []
    for _, g in wide.groupby("position"):
        cut = int(len(g) * frac)
        train.append(g.iloc[:cut])
        test.append(g.iloc[cut:])
    return pd.concat(train), pd.concat(test)


def best_single_threshold(train, test):
    """Baseline: one receiver, one threshold. Pick the receiver+threshold that's best on train."""
    best = None
    for rx in C.RECEIVERS:
        x, y = train[rx].values, train["in_bag"].values
        for thr in np.unique(x):
            acc = ((x >= thr) == y).mean()
            if best is None or acc > best[2]:
                best = (rx, thr, acc)
    rx, thr, _ = best
    pred = (test[rx].values >= thr).astype(int)
    return rx, thr, pred


def per_position(test, pred):
    out = {}
    for pos, idx in test.groupby("position").groups.items():
        mask = test.index.isin(idx)
        out[pos] = (pred[mask] == test["in_bag"].values[mask]).mean()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data.csv")
    ap.add_argument("--model", choices=["logreg", "rf"], default="rf")
    args = ap.parse_args()

    wide = build_samples(pd.read_csv(args.data))
    train, test = time_split(wide)
    test = test.reset_index(drop=True)
    print(f"{len(wide)} samples ({len(train)} train / {len(test)} test), positions: {sorted(wide.position.unique())}")

    rx, thr, base_pred = best_single_threshold(train, test)

    if args.model == "rf":
        clf = RandomForestClassifier(n_estimators=200, max_depth=6, random_state=0)
    else:
        clf = make_pipeline(StandardScaler(), LogisticRegression())
    clf.fit(train[C.RECEIVERS].values, train["in_bag"].values)
    pred = clf.predict(test[C.RECEIVERS].values)

    y = test["in_bag"].values
    print(f"\nBaseline (single receiver '{rx}', in bag if RSSI >= {thr:.1f}): accuracy {(base_pred == y).mean():.3f}")
    print(f"Multi-receiver {args.model}:                                  accuracy {(pred == y).mean():.3f}")
    b, m = per_position(test, base_pred), per_position(test, pred)
    print(f"\n{'position':<10} {'baseline':>9} {'multi-rx':>9}")
    for pos in sorted(b):
        print(f"{pos:<10} {b[pos]:9.3f} {m[pos]:9.3f}")

    clf.fit(wide[C.RECEIVERS].values, wide["in_bag"].values)  # refit on everything for deployment
    joblib.dump(clf, C.MODEL_PATH)
    print(f"\nSaved {C.MODEL_PATH} (trained on all data)")


if __name__ == "__main__":
    main()
