"""Rodeo demo server: serves the landing page and the pricing API backed by
the trained LightGBM quantile surge models.

The models are evaluated from data/model_bundle.json (exported by
scripts/export_for_vercel.py), so this runs with only FastAPI installed and
fits comfortably on Vercel. The original lightgbm/pandas version is kept in
app_lightgbm.py.

    uvicorn app:app --port 8321

Endpoints
    GET /api/quote     any NYC pickup/drop-off (lat/lng) -> Uber, Lyft and taxi
                       estimates for every 5 minutes of the next hour, plus a
                       book-now-or-wait recommendation.  Used by index.html.
    GET /api/zones     the TLC zones the demo can snap to.
    GET /api/predict   legacy zone-id endpoint (kept for the Node app).
    GET /v1/forecast   adapter consumed by the connected Node app.
"""
import json
import math
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).parent
app = FastAPI(title="Rodeo surge API")
# Local dev serves public/ from here. On Vercel, public/ is a separate static
# build (vercel.json) and isn't bundled into this function, so only mount it
# when present; mounting a missing directory crashes the app on import.
if (ROOT / "public").is_dir():
    app.mount("/public", StaticFiles(directory=ROOT / "public"), name="public")

with open(ROOT / "data" / "model_bundle.json") as f:
    BUNDLE = json.load(f)
with open(ROOT / "data" / "zones.json") as f:
    ZONE_LIST = json.load(f)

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

# TLC zones with approximate centroids. Every zone here has training data.
ZONE_BY_ID = {z["id"]: z for z in ZONE_LIST}
ZONES = {z["id"]: z["name"] for z in ZONE_LIST}

# NYC service area (the five boroughs, roughly).
NYC_BOUNDS = (40.49, -74.27, 40.92, -73.68)  # south, west, north, east

# Offline routing fallback: road miles ~= crow-flies * detour; speed by hour.
DETOUR_FACTOR = 1.35
SPEED_BY_HOUR = [
    18, 19, 20, 21, 22, 21, 18, 14, 11, 12, 13, 13,
    12, 12, 12, 11, 10, 9.5, 10, 12, 14, 15, 16, 17,
]
RIDESHARE_MINIMUM = 9.00  # NYC minimum base fare (rodeo/config.py rate cards)
# Waiting has a cost: t* = argmin E[price(t)] + V * t  (see README). $3/hour.
WAIT_COST_PER_MIN = 0.05

# Yellow taxi: metered, TLC-regulated, never surges.
TAXI = dict(initial=3.00, per_mile=3.50, per_min_slow=0.70, mta=0.50,
            improvement=1.00, congestion=2.50, rush=2.50, overnight=1.00)
JFK_FLAT = 70.00
JFK, LGA = 132, 138


def haversine_mi(lat1, lng1, lat2, lng2):
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_zone(lat, lng):
    return min(ZONE_LIST, key=lambda z: haversine_mi(lat, lng, z["lat"], z["lng"]))


def in_nyc(lat, lng):
    s, w, n, e = NYC_BOUNDS
    return s <= lat <= n and w <= lng <= e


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


def rideshare_estimate(pu, do, provider, hour, dow, miles):
    b = predict_band(pu, do, provider, hour, dow, miles)
    floor = lambda v: round(max(v, RIDESHARE_MINIMUM), 2)  # noqa: E731
    low, mid, high = sorted((floor(b["fare_low"]), floor(b["fare_p50"]), floor(b["fare_high"])))
    return {"low": low, "mid": mid, "high": high, "surge": b["surge_p50"]}


def taxi_estimate(pu, do, hour, dow, miles, minutes):
    weekday = dow < 5
    rush = TAXI["rush"] if weekday and 16 <= hour < 20 else 0.0
    overnight = TAXI["overnight"] if hour >= 20 or hour < 6 else 0.0
    surcharges = TAXI["mta"] + TAXI["improvement"] + TAXI["congestion"] + rush + overnight
    if JFK in (pu, do) and ZONE_BY_ID.get(do if pu == JFK else pu, {}).get("borough") == "Manhattan":
        mid = JFK_FLAT + surcharges
        return {"low": round(mid, 2), "mid": round(mid, 2), "high": round(mid, 2), "flat": True}
    slow_min = max(0.0, minutes - miles / 12.0 * 60.0)  # minutes spent below ~12 mph
    mid = TAXI["initial"] + TAXI["per_mile"] * miles + TAXI["per_min_slow"] * slow_min + surcharges
    if LGA in (pu, do):
        mid += 1.75
    return {"low": round(mid * 0.92, 2), "mid": round(mid, 2), "high": round(mid * 1.12, 2), "flat": False}


def zone_payload(z):
    return {"id": z["id"], "name": z["name"], "borough": z["borough"], "lat": z["lat"], "lng": z["lng"]}


@app.get("/api/zones")
def zones():
    return [zone_payload(z) for z in sorted(ZONE_LIST, key=lambda z: z["name"])]


@app.get("/api/quote")
def quote(plat: float, plng: float, dlat: float, dlng: float, hour: float, dow: int,
          miles: float | None = None, minutes: float | None = None):
    """Price a trip between two points for each 5-minute slot of the next hour.

    `hour` (0-24, fractional) and `dow` (Monday=0) are NYC wall-clock time of
    the planned departure. `miles` / `minutes` come from the client's driving
    route; without them we fall back to the TLC median for the zone pair.
    """
    if not (0 <= hour < 24) or not (0 <= dow <= 6):
        raise HTTPException(400, "hour must be 0-24 and dow 0-6")
    if not in_nyc(plat, plng):
        raise HTTPException(400, "Pickup is outside New York City. Rodeo prices NYC trips only.")
    if not in_nyc(dlat, dlng):
        raise HTTPException(400, "Drop-off is outside New York City. Rodeo prices NYC trips only.")
    crow = haversine_mi(plat, plng, dlat, dlng)
    if crow < 0.15:
        raise HTTPException(400, "Pickup and drop-off are the same place. Pick a different drop-off.")

    pu, do = nearest_zone(plat, plng), nearest_zone(dlat, dlng)
    if miles and 0.1 < miles < 80:
        miles_source = "route"
    else:
        pair = PAIR_MILES.get(f"{pu['id']}|{do['id']}")
        miles, miles_source = (float(pair), "tlc_median") if pair else (crow * DETOUR_FACTOR, "estimate")
    speed = SPEED_BY_HOUR[int(hour) % 24]
    if minutes and 1 <= minutes < 300:
        # Routers assume free-flowing traffic; scale to typical NYC speed at this hour.
        minutes = minutes * min(max(22 / speed, 1.0), 2.2)
    else:
        minutes = miles / speed * 60

    slots = []
    for offset in range(0, 65, 5):
        t = hour + offset / 60
        h, d = t % 24, (dow + int(t // 24)) % 7
        uber = rideshare_estimate(pu["id"], do["id"], "Uber", h, d, miles)
        lyft = rideshare_estimate(pu["id"], do["id"], "Lyft", h, d, miles)
        taxi = taxi_estimate(pu["id"], do["id"], h, d, miles, minutes)
        slots.append({"offset": offset, "uber": uber, "lyft": lyft, "taxi": taxi})

    def cheapest_app(slot):
        return min(("uber", "lyft"), key=lambda p: slot[p]["mid"])

    now = slots[0]
    now_app = cheapest_app(now)
    best = min(slots, key=lambda s: s[cheapest_app(s)]["mid"] + WAIT_COST_PER_MIN * s["offset"])
    best_app = cheapest_app(best)
    savings = round(now[now_app]["mid"] - best[best_app]["mid"], 2)
    worth_waiting = best["offset"] > 0 and savings >= max(1.0, 0.03 * now[now_app]["mid"])
    taxi_gap = round(now[now_app]["mid"] - now["taxi"]["mid"], 2)

    if worth_waiting:
        rec = {"action": "wait", "provider": best_app, "wait_minutes": best["offset"],
               "fare": best[best_app]["mid"], "fare_now": now[now_app]["mid"], "savings": savings}
    else:
        rec = {"action": "book", "provider": now_app, "wait_minutes": 0,
               "fare": now[now_app]["mid"], "fare_now": now[now_app]["mid"], "savings": 0.0}
    rec["taxi_cheaper_by"] = taxi_gap if taxi_gap >= 1.0 else 0.0

    return {
        "trip": {
            "pickup_zone": zone_payload(pu), "dropoff_zone": zone_payload(do),
            "miles": round(miles, 2), "minutes": round(minutes, 1), "miles_source": miles_source,
        },
        "depart": {"hour": hour, "dow": dow},
        "slots": slots,
        "recommendation": rec,
        "model": "lightgbm-tlc-2024-01-v1",
    }


@app.get("/api/predict")
def predict(pickup: int, dropoff: int, hour: float, dow: int):
    if pickup not in ZONES or dropoff not in ZONES:
        raise HTTPException(400, "unknown zone id")
    miles = float(PAIR_MILES.get(f"{pickup}|{dropoff}", GLOBAL_MILES))

    # Fare band now / +10 / +30 / +60 min for both providers, plus a
    # 12-step 5-min-resolution median-surge curve.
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


@app.get("/favicon.ico")
def favicon():
    return RedirectResponse("/public/favicon.png", status_code=308)


@app.get("/")
def index():
    return FileResponse(ROOT / "index.html")
