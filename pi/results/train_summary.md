# Training results (rf)

Data: `data.csv`, 2768 samples (one per tag per 2 s), 1935 train / 833 test (time-based split, last 30% of each position).

Baseline: best single receiver + threshold on train = **bottom**, in bag if RSSI >= -44.0 dBm.

| Method | Accuracy | Precision (in bag) | Recall (in bag) | F1 |
|---|---|---|---|---|
| Single receiver (threshold) | 0.848 | 0.814 | 0.691 | 0.748 |
| 3 receivers (rf) | 0.965 | 0.932 | 0.963 | 0.948 |

## Accuracy by tag position

| Position | Baseline | 3 receivers |
|---|---|---|
| inside | 0.691 | 0.963 |
| 1m | 1.000 | 1.000 |
| 2m | 1.000 | 1.000 |
| beside | 0.782 | 0.904 |

## Receiver ablation (same model, subset of receivers)

| Receivers | Accuracy |
|---|---|
| front | 0.800 |
| side | 0.821 |
| bottom | 0.725 |
| front+side | 0.887 |
| front+bottom | 0.926 |
| side+bottom | 0.820 |
| front+side+bottom | 0.965 |

## Accuracy by item (3 receivers)

| Item | Accuracy |
|---|---|
| brown_box | 0.957 |
| glasses | 0.981 |
| tissues | 0.962 |
| white_box | 0.962 |

## Confusion matrix (3 receivers, test split)

| | Predicted not in bag | Predicted in bag |
|---|---|---|
| Actually not in bag | 542 | 19 |
| Actually in bag | 10 | 262 |
