"""Evaluate the trained surge model on a HELD-OUT month of TLC data.

Train on month A (train.py), evaluate on month B here — a true out-of-sample test.

Metrics (PRD §8.5):
  * MAE / RMSE of predicted (p50) vs observed surge
  * 80% band coverage: fraction of observed surges inside [p10, p90] (target ~0.80)
  * Surge classification: precision/recall on "will it surge > 1.25x?"
  * Baseline comparison: does the model beat always-predict-prior?

Usage:  .venv/bin/python evaluate.py --year 2024 --month 7 --sample 60000
"""
import argparse
import numpy as np

from rodeo import features
from rodeo.surge_model import load_model
from train import load_tlc, observed_surge


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--month", type=int, default=7)
    ap.add_argument("--sample", type=int, default=60_000)
    a = ap.parse_args()

    model = load_model()
    print(f"[eval] backend: {model.name}")
    df = load_tlc(a.year, a.month, a.sample)

    import pandas as pd
    y_true, p10s, p50s, p90s, priors = [], [], [], [], []
    for _, r in df.iterrows():
        s = observed_surge(r)
        if s is None:
            continue
        when = pd.to_datetime(r["request_datetime"]).to_pydatetime()
        prior = features.zone_hour_prior(int(r["PULocationID"]), when)
        feat = features.build_features(
            when, int(r["PULocationID"]), int(r["DOLocationID"]),
            zone_hour_prior=prior)
        pred = model.predict(feat)
        y_true.append(s)
        p10s.append(pred["p10"]); p50s.append(pred["p50"]); p90s.append(pred["p90"])
        priors.append(prior)

    y = np.array(y_true)
    p10, p50, p90 = np.array(p10s), np.array(p50s), np.array(p90s)
    prior = np.array(priors)
    n = len(y)
    print(f"\n[eval] n = {n:,} held-out trips  ({a.year}-{a.month:02d})")
    print(f"  observed surge: mean {y.mean():.3f}  p50 {np.median(y):.3f}  p90 {np.quantile(y,0.9):.3f}")

    mae = np.abs(p50 - y).mean()
    rmse = np.sqrt(((p50 - y) ** 2).mean())
    mae_prior = np.abs(prior - y).mean()
    print(f"\n  MODEL   MAE {mae:.4f}   RMSE {rmse:.4f}")
    print(f"  PRIOR   MAE {mae_prior:.4f}   (baseline: always predict the zone-hour prior)")
    print(f"  -> model {'BEATS' if mae < mae_prior else 'DOES NOT BEAT'} baseline "
          f"({100*(mae_prior-mae)/mae_prior:+.1f}% MAE)")

    cover = ((y >= p10) & (y <= p90)).mean()
    print(f"\n  80% band coverage: {cover:.1%}  (target ~80%)")

    thresh = 1.25
    pred_pos, true_pos = p50 > thresh, y > thresh
    tp = (pred_pos & true_pos).sum()
    prec = tp / max(1, pred_pos.sum())
    rec = tp / max(1, true_pos.sum())
    print(f"\n  'surge > {thresh}x' classification:  precision {prec:.1%}  recall {rec:.1%}  "
          f"(base rate {true_pos.mean():.1%})")


if __name__ == "__main__":
    main()
