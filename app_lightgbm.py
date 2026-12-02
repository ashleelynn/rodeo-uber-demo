"""Rodeo demo server: serves the landing page and a /api/predict endpoint
backed by the trained LightGBM quantile surge models.

    uv run uvicorn app:app --port 8321
"""
import numpy as np
import pandas as pd
import lightgbm as lgb
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="Rodeo surge API")
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

MODELS = {q: lgb.Booster(model_file=f"data/model_q{q}.txt") for q in (10, 50, 90)}
FEATURES = ["hour_sin", "hour_cos", "dow_sin", "dow_cos",
            "PULocationID", "DOLocationID", "is_uber", "trip_miles"]

# High-volume NYC TLC zones (all in the training data's top-20 by trips).
ZONES = {
    132: "JFK Airport", 138: "LaGuardia Airport", 79: "East Village",
    61: "Crown Heights North", 230: "Times Sq / Theatre District",
    161: "Midtown Center", 148: "Lower East Side", 249: "West Village",
    164: "Midtown South", 68: "East Chelsea", 7: "Astoria",
    234: "Union Sq", 255: "Williamsburg (North Side)", 246: "West Chelsea",
    181: "Park Slope", 170: "Murray Hill",
    166: "Columbia University / Morningside Heights",
    247: "Yankee Stadium / West Concourse", 87: "Wall Street / Financial District",
}

# Per (zone, provider) off-peak $/mile baselines and per zone-pair median
# miles, both derived from the real training table at startup.
_table = pd.read_parquet("data/training_table.parquet")
BASELINE = (
    _table.groupby(["PULocationID", "provider"])["baseline_fare_per_mile"]
    .first().to_dict()
)
GLOBAL_BASELINE = float(_table["baseline_fare_per_mile"].median())
PAIR_MILES = (
    _table.groupby(["PULocationID", "DOLocationID"])["trip_miles"]
    .median().to_dict()
)
GLOBAL_MILES = float(_table["trip_miles"].median())


def predict_band(pu: int, do: int, provider: str, hour: float, dow: int, miles: float):
    row = pd.DataFrame([{
        "hour_sin": np.sin(2 * np.pi * hour / 24),
        "hour_cos": np.cos(2 * np.pi * hour / 24),
        "dow_sin": np.sin(2 * np.pi * dow / 7),
        "dow_cos": np.cos(2 * np.pi * dow / 7),
        "PULocationID": pu, "DOLocationID": do,
        "is_uber": 1 if provider == "Uber" else 0,
        "trip_miles": miles,
    }])[FEATURES]
    band = {q: float(MODELS[q].predict(row)[0]) for q in (10, 50, 90)}
    base = BASELINE.get((pu, provider), GLOBAL_BASELINE)
    return {
        "surge_p10": round(band[10], 3),
        "surge_p50": round(band[50], 3),
        "surge_p90": round(band[90], 3),
        "fare_p50": round(base * miles * band[50], 2),
        "fare_low": round(base * miles * band[10], 2),
        "fare_high": round(base * miles * band[90], 2),
    }


@app.get("/api/zones")
def zones():
    return [{"id": z, "name": n} for z, n in sorted(ZONES.items(), key=lambda kv: kv[1])]


@app.get("/api/predict")
def predict(pickup: int, dropoff: int, hour: float, dow: int):
    if pickup not in ZONES or dropoff not in ZONES:
        raise HTTPException(400, "unknown zone id")
    miles = float(PAIR_MILES.get((pickup, dropoff), GLOBAL_MILES))

    # Fare band now / +10 / +30 / +60 min for both providers, plus a
    # 12-step 5-min-resolution median-surge curve for the forecast bars.
    out = {"miles": round(miles, 2), "providers": {}, "curve": []}
    for provider in ("Uber", "Lyft"):
        out["providers"][provider] = {
            label: predict_band(pickup, dropoff, provider, (hour + dt / 60) % 24, dow, miles)
            for label, dt in [("now", 0), ("m10", 10), ("m30", 30), ("m60", 60)]
        }
    for i in range(12):
        h = (hour + i * 5 / 60) % 24
        both = [predict_band(pickup, dropoff, p, h, dow, miles)["surge_p50"]
                for p in ("Uber", "Lyft")]
        out["curve"].append(round(sum(both) / 2, 3))
    return out


@app.get("/v1/forecast")
def forecast(pickup: int, dropoff: int, hour: float, dow: int, scheduled_at: str | None = None):
    """Adapter consumed by the connected Node app.

    The `now` band is evaluated at the requested departure time; its
    5-minute curve covers the following hour.
    """
    prediction = predict(pickup, dropoff, hour, dow)
    return {
        "mode": "forecast",
        "model_version": "lightgbm-tlc-2024-01-v1",
        "scheduled_at": scheduled_at,
        "miles": prediction["miles"],
        "providers": prediction["providers"],
        "horizons": [
            {
                "minutes": index * 5,
                "expected_multiplier": multiplier,
                "multiplier_range": [multiplier, multiplier],
            }
            for index, multiplier in enumerate(prediction["curve"])
        ],
    }


@app.get("/")
def index():
    return FileResponse("index.html")
