"""Build a training table from real TLC trips and fit a LightGBM
quantile model that predicts a fare/surge band, per the Rodeo PRD's
Phase-1 surge model (§8.2-8.4): cyclical time encoding + zone/provider
features -> quantile regression (alpha=0.1/0.5/0.9) for a median +
80% confidence interval.
"""
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error

PROVIDER_MAP = {"HV0003": "Uber", "HV0005": "Lyft"}


def cyclical(series, period):
    radians = 2 * np.pi * series / period
    return np.sin(radians), np.cos(radians)


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["provider"] = df["hvfhs_license_num"].map(PROVIDER_MAP)
    df["hour"] = df["request_datetime"].dt.hour + df["request_datetime"].dt.minute / 60
    df["dow"] = df["request_datetime"].dt.dayofweek

    df["hour_sin"], df["hour_cos"] = cyclical(df["hour"], 24)
    df["dow_sin"], df["dow_cos"] = cyclical(df["dow"], 7)

    df = df[(df["trip_miles"] > 0.1) & (df["base_passenger_fare"] > 0)]
    df["fare_per_mile"] = df["base_passenger_fare"] / df["trip_miles"]

    # Surge proxy (PRD R7.8): observed fare/mile vs. each zone+provider's
    # own off-peak (10am-3pm weekday) baseline fare/mile.
    offpeak = df[(df["dow"] < 5) & (df["hour"].between(10, 15))]
    baseline = (
        offpeak.groupby(["PULocationID", "provider"])["fare_per_mile"]
        .median()
        .reset_index()
        .rename(columns={"fare_per_mile": "baseline_fare_per_mile"})
    )
    df = df.merge(baseline, on=["PULocationID", "provider"], how="left")
    global_baseline = offpeak["fare_per_mile"].median()
    df["baseline_fare_per_mile"] = df["baseline_fare_per_mile"].fillna(global_baseline)
    df["surge_ratio"] = (df["fare_per_mile"] / df["baseline_fare_per_mile"]).clip(0.5, 4.0)

    df["is_uber"] = (df["provider"] == "Uber").astype(int)
    return df


FEATURES = [
    "hour_sin", "hour_cos", "dow_sin", "dow_cos",
    "PULocationID", "DOLocationID", "is_uber", "trip_miles",
]


def train_quantile_models(df: pd.DataFrame):
    X = df[FEATURES]
    y = df["surge_ratio"]
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=0)

    cat_features = ["PULocationID", "DOLocationID"]
    models = {}
    for alpha in (0.1, 0.5, 0.9):
        model = lgb.LGBMRegressor(
            objective="quantile", alpha=alpha,
            n_estimators=200, learning_rate=0.05, num_leaves=31,
            verbosity=-1,
        )
        model.fit(X_train, y_train, categorical_feature=cat_features)
        models[alpha] = model

    preds = {a: m.predict(X_test) for a, m in models.items()}
    mae = mean_absolute_error(y_test, preds[0.5])
    coverage = np.mean((y_test >= preds[0.1]) & (y_test <= preds[0.9]))
    print(f"Median (p50) surge-ratio MAE: {mae:.3f}")
    print(f"Empirical coverage of predicted 80% interval: {coverage:.1%} (target 80%)")
    return models, X_test, y_test, preds


def main():
    df = pd.read_parquet("data/trips_sample.parquet")
    df["request_datetime"] = pd.to_datetime(df["request_datetime"])

    feat_df = build_features(df)
    feat_df.to_parquet("data/training_table.parquet", index=False)
    print(f"Training table: {len(feat_df):,} rows -> data/training_table.parquet")

    models, X_test, y_test, preds = train_quantile_models(feat_df)

    for alpha, model in models.items():
        model.booster_.save_model(f"data/model_q{int(alpha*100)}.txt")
    print("Saved quantile models -> data/model_q10.txt / q50.txt / q90.txt")

    sample = X_test.head(5).copy()
    sample["actual_surge_ratio"] = y_test.head(5).values
    sample["p10"] = preds[0.1][:5]
    sample["p50"] = preds[0.5][:5]
    sample["p90"] = preds[0.9][:5]
    print("\nSample predictions (predicted surge band vs. actual):")
    print(sample[["PULocationID", "is_uber", "actual_surge_ratio", "p10", "p50", "p90"]]
          .to_string(index=False))


if __name__ == "__main__":
    main()
