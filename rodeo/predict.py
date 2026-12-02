"""Orchestration: the 3-input entry point.

    predict_trip(depart_dt, pickup, dropoff) -> full quote + forecast + recommendation

Pulls context (weather/events/transit) live where possible, builds features, runs
the surge model over a 60-min horizon (the forecast baseline), overlays the sim's
decay dynamics, prices Uber/Lyft/Curb, and runs the book-now-vs-wait optimizer.
"""
import datetime as dt
from . import fares, features, sources, zones
from .surge_model import load_model
from .sim import simulate_decay

HORIZON_MIN = 60
STEP_MIN = 6
VALUE_OF_TIME_PER_MIN = 0.33     # ~$20/hr, rider-overridable


def _resolve(point):
    """point: address string OR (lat,lng) tuple -> (lat, lng, zone_id, zone_name)."""
    if isinstance(point, (tuple, list)):
        lat, lng = point
    else:
        lat, lng = sources.geocode(point)
    zid, zname = zones.nearest_zone(lat, lng)
    return lat, lng, zid, zname


def predict_trip(depart_dt, pickup, dropoff, *, model=None, live_context=True,
                 observed_surge_now=None):
    model = model or load_model()
    pu_lat, pu_lng, pu_zone, pu_name = _resolve(pickup)
    do_lat, do_lng, do_zone, do_name = _resolve(dropoff)

    # ---- context features (live, with offline fallback) ----
    if live_context:
        wx = sources.weather(pu_lat, pu_lng, depart_dt)
        evt = sources.event_proximity(pu_lat, pu_lng, depart_dt)
        trn = sources.transit_alert(pu_zone)
    else:
        wx, evt, trn = dict(precip_mm=0, precip_next30_mm=0, temp_c=20), 0.0, 0.0

    dist_mi, dur_min = fares.estimate_route((pu_lat, pu_lng), (do_lat, do_lng),
                                            depart_dt.hour)

    # ---- forecast baseline over the horizon (surge model per future step) ----
    baseline = []
    for t in range(0, HORIZON_MIN + 1, STEP_MIN):
        when = depart_dt + dt.timedelta(minutes=t)
        feat = features.build_features(
            when, pu_zone, do_zone,
            precip_mm=wx["precip_mm"], precip_next30_mm=wx["precip_next30_mm"],
            temp_c=wx["temp_c"], event_proximity=evt, transit_alert=trn,
            zone_hour_prior=features.zone_hour_prior(pu_zone, when),
            trailing_surge=1.0)
        baseline.append(model.predict(feat))          # {p10,p50,p90}

    base_p50 = [b["p50"] for b in baseline]
    # observed_surge_now = live multiplier from the rail (may spike above forecast).
    # Absent a live feed, it equals the forecast baseline -> sim == forecast.
    surge_now = observed_surge_now if observed_surge_now is not None else base_p50[0]

    # ---- sim: decay a transient deviation onto the forecast baseline ----
    sim_p50 = simulate_decay(surge_now, base_p50, dt_min=STEP_MIN)

    # ---- build trajectory + prices ----
    traj = []
    for i, t in enumerate(range(0, HORIZON_MIN + 1, STEP_MIN)):
        s = sim_p50[i]
        band = baseline[i]
        clock = (depart_dt + dt.timedelta(minutes=t)).strftime("%H:%M")
        u = fares.surged_price("uber", dist_mi, dur_min, s)
        l = fares.surged_price("lyft", dist_mi, dur_min, s * 0.97)
        traj.append(dict(t=t, clock=clock, surge=s,
                         uber=u, lyft=l,
                         uber_lo=fares.surged_price("uber", dist_mi, dur_min, band["p10"]),
                         uber_hi=fares.surged_price("uber", dist_mi, dur_min, band["p90"])))

    taxi_pt, taxi_lo, taxi_hi = fares.taxi_fare(dist_mi, dur_min, depart_dt.hour)

    rec = _optimize(traj)
    now = traj[0]
    return {
        "trip": {"pickup": pu_name, "dropoff": do_name,
                 "pu_zone": pu_zone, "do_zone": do_zone,
                 "depart": depart_dt.strftime("%Y-%m-%d %H:%M"),
                 "distance_mi": dist_mi, "duration_min": dur_min},
        "context": {"precip_mm": wx["precip_mm"], "event_proximity": evt,
                    "transit_alert": trn, "model": model.name},
        "quote_now": {
            "uber": {"tier": "UberX", "price": now["uber"], "surge": now["surge"],
                     "band": [now["uber_lo"], now["uber_hi"]]},
            "lyft": {"tier": "Standard", "price": now["lyft"], "surge": round(now["surge"]*0.97, 3)},
            "curb": {"tier": "Taxi", "price": taxi_pt, "range": [taxi_lo, taxi_hi],
                     "surge": None, "note": "Fixed metered pricing - no surge"},
        },
        "forecast": traj,
        "recommendation": rec,
    }


def _optimize(traj):
    now_price = min(traj[0]["uber"], traj[0]["lyft"])
    best = min(traj, key=lambda r: min(r["uber"], r["lyft"])
               + VALUE_OF_TIME_PER_MIN * r["t"])
    wait = best["t"]
    cheapest_at_best = min(best["uber"], best["lyft"])
    gross_save = now_price - cheapest_at_best
    end_price = min(traj[-1]["uber"], traj[-1]["lyft"])
    direction = ("RISING" if end_price > now_price + 1 else
                 "FALLING" if end_price < now_price - 1 else "STABLE")
    if wait == 0 or gross_save < VALUE_OF_TIME_PER_MIN * wait:
        verdict = "BOOK NOW"
        detail = (f"Forecast {direction}. Waiting to {traj[-1]['clock']} costs "
                  f"~${end_price - now_price:+.0f}.")
    else:
        verdict = f"WAIT {wait} MIN"
        detail = f"Cheapest at {best['clock']} (${cheapest_at_best:.0f}) — save ~${gross_save:.0f}."
    return {"verdict": verdict, "detail": detail, "direction": direction}
