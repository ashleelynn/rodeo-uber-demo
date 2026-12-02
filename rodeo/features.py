"""Feature engineering — turns (datetime, zones, context) into the model's feature
vector. Same function is used at train time (per TLC row) and inference time, so
training and serving never drift.
"""
import math

# Ordered feature names — the exact vector the model consumes.
FEATURE_NAMES = [
    "hour_sin", "hour_cos", "dow_sin", "dow_cos",
    "is_weekend", "is_holiday", "is_rush_pm", "is_rush_am", "is_late_night",
    "pu_zone", "do_zone",
    "precip_mm", "precip_next30_mm", "temp_c",
    "event_proximity", "transit_alert",
    "zone_hour_prior",         # long-run typical surge for this zone+hour (from TLC)
    "trailing_surge",          # most recent observed multiplier (from telemetry)
]

US_HOLIDAYS_2024_2026 = {  # minimal set; extend or use `holidays` package
    "2024-01-01", "2024-07-04", "2024-11-28", "2024-12-25",
    "2025-01-01", "2025-07-04", "2025-11-27", "2025-12-25",
    "2026-01-01", "2026-07-04", "2026-11-26", "2026-12-25",
}


def cyc(value, period):
    ang = 2 * math.pi * value / period
    return math.sin(ang), math.cos(ang)


def build_features(dt, pu_zone, do_zone, *,
                   precip_mm=0.0, precip_next30_mm=0.0, temp_c=20.0,
                   event_proximity=0.0, transit_alert=0.0,
                   zone_hour_prior=1.0, trailing_surge=1.0):
    """dt: datetime (local). Returns dict keyed by FEATURE_NAMES."""
    hour, dow = dt.hour, dt.weekday()
    hs, hc = cyc(hour + dt.minute / 60.0, 24)
    ds, dc = cyc(dow, 7)
    return {
        "hour_sin": hs, "hour_cos": hc, "dow_sin": ds, "dow_cos": dc,
        "is_weekend": 1.0 if dow >= 5 else 0.0,
        "is_holiday": 1.0 if dt.strftime("%Y-%m-%d") in US_HOLIDAYS_2024_2026 else 0.0,
        "is_rush_pm": 1.0 if 16 <= hour < 19 else 0.0,
        "is_rush_am": 1.0 if 7 <= hour < 10 else 0.0,
        "is_late_night": 1.0 if (hour >= 22 or hour < 4) else 0.0,
        "pu_zone": float(pu_zone), "do_zone": float(do_zone),
        "precip_mm": precip_mm, "precip_next30_mm": precip_next30_mm, "temp_c": temp_c,
        "event_proximity": event_proximity, "transit_alert": transit_alert,
        "zone_hour_prior": zone_hour_prior, "trailing_surge": trailing_surge,
    }


def to_vector(feat):
    return [feat[name] for name in FEATURE_NAMES]


# ---------------------------------------------------------------------------
# Hour-of-week surge PRIOR (bootstrap). In production this curve is LEARNED from
# TLC data (avg base_passenger_fare / modeled base fare, per zone x hour). Until
# then, a smooth NYC-shaped prior so the analytic backend responds sensibly and
# continuously to time-of-day (sum of Gaussian "rush humps").
# ---------------------------------------------------------------------------
def _gauss(x, mu, sig):
    return math.exp(-0.5 * ((x - mu) / sig) ** 2)


def citywide_surge(dow, hour_float):
    """Continuous typical surge for the whole city at a given day + fractional hour."""
    weekend = dow >= 5
    m = 1.0
    m += 0.40 * _gauss(hour_float, 8.5, 1.1)              # AM rush (weekday-ish)
    m += 0.65 * _gauss(hour_float, 17.7, 1.3)             # PM rush (strongest, ~5:45pm peak)
    m += 0.20 * _gauss(hour_float, 12.5, 1.8)             # midday bump
    # late-night nightlife: big on Fri/Sat, small on weekdays
    night = _gauss(hour_float, 1.0, 1.6) + _gauss(hour_float, 24.0, 1.6)
    m += (0.70 if weekend else 0.20) * night
    if weekend:
        m -= 0.20 * _gauss(hour_float, 8.5, 1.1)          # no weekday AM rush on weekends
    return max(1.0, m)


def zone_hour_prior(pu_zone, dt):
    """Bootstrap prior: continuous citywide curve x a per-zone intensity factor."""
    base = citywide_surge(dt.weekday(), dt.hour + dt.minute / 60.0)
    # a few zones surge harder (nightlife / transit deserts / airports)
    hot = {79: 1.08, 234: 1.05, 148: 1.06, 166: 1.03, 138: 1.10, 132: 1.10}
    return round(base * hot.get(pu_zone, 1.0), 3)
