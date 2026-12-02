"""Train the surge model on REAL NYC TLC data (+ historical weather).

Runs on a machine with internet + the deps in requirements.txt. Uses DuckDB to
query the TLC parquet directly over HTTP (column/row pruning -> no full download).

Pipeline:
  1. Pull a sample of Uber (HV0003) trips for a month from TLC.
  2. Derive an observed surge label per trip:
        surge = base_passenger_fare / modeled_base_fare(distance, time)
     (base fare model from rate card; validated on off-peak in fares.py).
  3. Join historical weather (Open-Meteo archive) by hour.
  4. Build features (features.build_features) and train LightGBM quantile
     regressors at alpha = 0.1 / 0.5 / 0.9.
  5. Save boosters to data/surge_lgbm_{p10,p50,p90}.txt.

Usage:  python train.py --year 2024 --month 6 --sample 400000
"""
import argparse
import datetime as dt
import json
import os

from rodeo import config, fares, features


def load_tlc(year, month, sample, provider="uber"):
    import duckdb
    # prefer a locally-downloaded copy (data/fhvhv_YYYY-MM.parquet); else HTTP
    local = f"data/fhvhv_{year}-{month:02d}.parquet"
    url = local if os.path.exists(local) else \
        config.TLC_PARQUET_URL.format(year=year, month=month)
    lic = config.PROVIDER_LICENSE[provider]
    print(f"[tlc] querying {url}  (license {lic})")
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    q = f"""
        SELECT request_datetime, PULocationID, DOLocationID,
               trip_miles, trip_time, base_passenger_fare
        FROM read_parquet('{url}')
        WHERE hvfhs_license_num = '{lic}'
          AND trip_miles BETWEEN 0.3 AND 40
          AND trip_time BETWEEN 120 AND 7200
          AND base_passenger_fare BETWEEN 5 AND 400
        USING SAMPLE {int(sample)} ROWS
    """
    df = con.execute(q).df()
    print(f"[tlc] {len(df):,} rows")
    return df


def observed_surge(row):
    """Label: actual fare / modeled base fare."""
    dist = row["trip_miles"]
    dur = row["trip_time"] / 60.0
    base = fares.base_fare("uber", dist, dur)
    if base <= 0:
        return None
    s = row["base_passenger_fare"] / base
    return s if 0.6 <= s <= 5.0 else None       # drop implausible labels


def build_training_frame(df, with_weather=True):
    import pandas as pd
    from rodeo import sources
    rows, labels = [], []
    # weather cache by (date, hour) at a Manhattan reference point
    wx_cache = {}
    for _, r in df.iterrows():
        s = observed_surge(r)
        if s is None:
            continue
        when = pd.to_datetime(r["request_datetime"]).to_pydatetime()
        wx = dict(precip_mm=0.0, precip_next30_mm=0.0, temp_c=20.0)
        if with_weather:
            key = when.strftime("%Y-%m-%d %H")
            if key not in wx_cache:
                wx_cache[key] = sources.weather(40.75, -73.99, when)
            wx = wx_cache[key]
        feat = features.build_features(
            when, int(r["PULocationID"]), int(r["DOLocationID"]),
            precip_mm=wx["precip_mm"], precip_next30_mm=wx["precip_next30_mm"],
            temp_c=wx["temp_c"],
            zone_hour_prior=features.zone_hour_prior(int(r["PULocationID"]), when))
        rows.append(features.to_vector(feat))
        labels.append(s)
    return rows, labels


def train(rows, labels):
    import lightgbm as lgb
    import numpy as np
    X, y = np.array(rows), np.array(labels)
    n = len(X); cut = int(n * 0.85)
    idx = np.random.permutation(n)
    tr, va = idx[:cut], idx[cut:]
    os.makedirs("data", exist_ok=True)
    for q, alpha in [("p10", 0.1), ("p50", 0.5), ("p90", 0.9)]:
        dtrain = lgb.Dataset(X[tr], label=y[tr])
        dvalid = lgb.Dataset(X[va], label=y[va], reference=dtrain)
        params = dict(objective="quantile", alpha=alpha, metric="quantile",
                      num_leaves=63, learning_rate=0.05, feature_fraction=0.9,
                      min_data_in_leaf=100, verbose=-1)
        booster = lgb.train(params, dtrain, num_boost_round=600,
                            valid_sets=[dvalid],
                            callbacks=[lgb.early_stopping(40), lgb.log_evaluation(0)])
        booster.save_model(f"data/surge_lgbm_{q}.txt")
        print(f"[train] saved {q}  (best_iter={booster.best_iteration})")
    json.dump({"features": features.FEATURE_NAMES},
              open(config.FEATURE_META_PATH, "w"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--month", type=int, default=6)
    ap.add_argument("--sample", type=int, default=400_000)
    ap.add_argument("--no-weather", action="store_true")
    a = ap.parse_args()
    df = load_tlc(a.year, a.month, a.sample)
    rows, labels = build_training_frame(df, with_weather=not a.no_weather)
    print(f"[train] {len(rows):,} labeled examples")
    train(rows, labels)
    print("[train] done -> data/surge_lgbm_*.txt")
