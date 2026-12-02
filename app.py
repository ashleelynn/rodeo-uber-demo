"""Rodeo demo server: serves the landing page and a /api/predict endpoint
backed by the trained LightGBM quantile surge models.

The models are evaluated from data/model_bundle.json (exported by
scripts/export_for_vercel.py), so this runs with only FastAPI installed and
fits comfortably on Vercel. The original lightgbm/pandas version is kept in
app_lightgbm.py.

    uvicorn app:app --port 8321
"""
import json
import math
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

ROOT = Path(__file__).parent
app = FastAPI(title="Rodeo surge API")

with open(ROOT / "data" / "model_bundle.json") as f:
    BUNDLE = json.load(f)

FEATURES = BUNDLE["features"]
MODELS = {int(q): trees for q, trees in BUNDLE["models"].items()}
BASELINE = BUNDLE["baseline"]
GLOBAL_BASELINE = BUNDLE["global_baseline"]
PAIR_MILES = BUNDLE["pair_miles"]
GLOBAL_MILES = BUNDLE["global_miles"]
for trees in MODELS.values():  # category lists -> sets for fast lookups
    stack = list(trees)
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            if node[1] == "c":
                node[2] = set(node[2])
            stack += [node[3], node[4]]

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


def _tree_value(node, x):
    while isinstance(node, list):
        feature, kind, split, left, right = node
        v = x[feature]
        if kind == "n":
            go_left = v <= split
        else:  # categorical: non-negative integer in the category set
            go_left = v >= 0 and int(v) in split
        node = left if go_left else right
    return node


def _predict(q, x):
    return sum(_tree_value(t, x) for t in MODELS[q])


def predict_band(pu: int, do: int, provider: str, hour: float, dow: int, miles: float):
    row = {
        "hour_sin": math.sin(2 * math.pi * hour / 24),
        "hour_cos": math.cos(2 * math.pi * hour / 24),
        "dow_sin": math.sin(2 * math.pi * dow / 7),
        "dow_cos": math.cos(2 * math.pi * dow / 7),
        "PULocationID": pu, "DOLocationID": do,
        "is_uber": 1 if provider == "Uber" else 0,
        "trip_miles": miles,
    }
    x = [row[name] for name in FEATURES]
    band = {q: _predict(q, x) for q in (10, 50, 90)}
    base = BASELINE.get(f"{pu}|{provider}", GLOBAL_BASELINE)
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
    miles = float(PAIR_MILES.get(f"{pickup}|{dropoff}", GLOBAL_MILES))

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
    return FileResponse(ROOT / "index.html")
