#!/usr/bin/env python3
"""
Summarize a scripted trial (trials.csv from `checkpack_hub.py --trial`) for the Results section.

  python3 trial_report.py                    # reads trials.csv, writes results/trial_summary.md
  python3 trial_report.py --trials trials.csv --out results

Definitions (per run):
  missed alert  = an item was really missing but no alert fired
  false alarm   = everything was packed but an alert fired
  wrong item    = an alert fired for a missing run but named the wrong item(s)
Latency = from the lift (or Enter in --manual) until the buzzer started and ntfy returned.
"""
import argparse
import os

import pandas as pd


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "0/0"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", default="trials.csv")
    ap.add_argument("--out", default="results")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    df = pd.read_csv(args.trials, dtype=str, keep_default_na=False)
    for c in ["alert", "decision_correct", "classify_ms", "alert_ms"]:
        df[c] = pd.to_numeric(df[c])
    n = len(df)
    truly_missing = df["true_missing"] != ""
    complete = ~truly_missing

    missed = (truly_missing & (df["alert"] == 0)).sum()
    false_alarm = (complete & (df["alert"] == 1)).sum()
    wrong_item = (truly_missing & (df["alert"] == 1) & (df["true_missing"] != df["pred_missing"])).sum()
    exact = (df["true_missing"] == df["pred_missing"]).sum()

    alerts = df[df["alert"] == 1]
    lat = alerts["alert_ms"] if len(alerts) else df["alert_ms"]
    ntfy = alerts[alerts["ntfy_ok"] != ""]
    ntfy_ok = (ntfy["ntfy_ok"] == "1").sum()

    lines = [
        "# Scripted trial results", "",
        f"Trials: **{n}** ({truly_missing.sum()} with an item missing, {complete.sum()} fully packed), "
        f"mode: {', '.join(sorted(df['mode'].unique()))}, activities: {', '.join(sorted(df['activity'].unique()))}.", "",
        "| Metric | Result |", "|---|---|",
        f"| Correct alert/no-alert decision | {pct(df['decision_correct'].sum(), n)} |",
        f"| Exactly the right missing items | {pct(exact, n)} |",
        f"| Missed alerts (item missing, no alert) | {pct(missed, truly_missing.sum())} of missing-item runs |",
        f"| False alarms (all packed, alert fired) | {pct(false_alarm, complete.sum())} of fully packed runs |",
        f"| Alert named the wrong item | {pct(wrong_item, truly_missing.sum())} of missing-item runs |",
        f"| Phone notification delivered | {pct(ntfy_ok, len(ntfy))} of alerts |",
        f"| Lift-to-alert latency (median / 90th pct / max) | {lat.median():.0f} / {lat.quantile(0.9):.0f} / {lat.max():.0f} ms |",
    ]

    miss_runs = df[truly_missing & (df["left_out_spot"] != "")]
    if len(miss_runs):
        lines += ["", "## Missing-item runs by where the item was left", "",
                  "| Left-out item placed | Runs | Alert fired | Missed |", "|---|---|---|---|"]
        for spot, g in miss_runs.groupby("left_out_spot"):
            lines.append(f"| {spot} | {len(g)} | {(g['alert'] == 1).sum()} | {(g['alert'] == 0).sum()} |")

    wrong = df[df["decision_correct"] == 0]
    if len(wrong):
        lines += ["", "## Runs with a wrong decision", "",
                  "| Trial | Truly missing | Predicted missing | Left-out spot |", "|---|---|---|---|"]
        for _, r in wrong.iterrows():
            lines.append(f"| {r['trial']} | {r['true_missing'] or '-'} | {r['pred_missing'] or '-'} | {r['left_out_spot'] or '-'} |")

    summary = "\n".join(lines) + "\n"
    print(summary)
    path = os.path.join(args.out, "trial_summary.md")
    with open(path, "w") as f:
        f.write(summary)
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
