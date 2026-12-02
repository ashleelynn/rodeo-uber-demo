"""
Rodeo — precomputed demo for ONE fixed trip.

Trip:   873 Broadway (Union Square, Manhattan)  ->  Columbia University (116th & Broadway)
Depart: 4:30 PM (16:30), weekday PM rush building

This script demonstrates BOTH engines the PRD describes, on this single trip:
  1) FORECASTING MODEL  -> baseline surge from time/weather/event features
  2) SIMULATIVE AGENTS   -> decay of a transient demand bump (rider/driver feedback)
  3) OPTIMIZER           -> "book now vs wait" recommendation

NOTE: No live Uber/Lyft feed exists in this environment, so the surge functions
below are CALIBRATED STAND-INS for the trained LightGBM (forecast) and the
mean-field ODE (sim). In production these are fed by the live rails + trained
on TLC/telemetry data. All outputs are labeled MODELED, per PRD R2.5.
"""

import json
import math

# ----------------------------------------------------------------------------
# 0. TRIP CONSTANTS  (in prod: geocode + routing API return these)
# ----------------------------------------------------------------------------
TRIP = {
    "pickup": "873 Broadway, New York, NY (Union Square)",
    "dropoff": "Columbia University, 116th & Broadway",
    "depart_local": "16:30",
    "distance_mi": 6.0,        # ~Union Sq -> Morningside Heights
    "duration_min": 28,        # at 4:30pm traffic heading uptown
    "pickup_zone": "Union Sq (TLC zone 234)",
}

HORIZON_MIN = 60               # optimize over the next 60 minutes
STEP_MIN = 6                   # 6-min resolution
VALUE_OF_TIME_PER_MIN = 0.33   # ~$20/hr; rider-overridable (PRD R5.2)

# ----------------------------------------------------------------------------
# 1. FARE MODEL  (approx NYC 2026 rate cards -> base, non-surge fare)
# ----------------------------------------------------------------------------
def base_fare(base, per_min, per_mile, booking, congestion, minimum):
    fare = base + per_min * TRIP["duration_min"] + per_mile * TRIP["distance_mi"] \
        + booking + congestion
    return max(fare, minimum)

UBERX_BASE = base_fare(2.55, 0.55, 1.75, 3.00, 2.75, 9.00)   # ~$34
LYFT_BASE  = base_fare(2.30, 0.52, 1.70, 3.15, 2.75, 9.00)   # ~$33

# Curb (yellow taxi) is METERED and does NOT surge (PRD R2.6/R4.4).
# Metered estimate incl. 4-8pm $1 rush surcharge + congestion + MTA/improvement.
CURB_FLAT = 3.00 + 3.50 * TRIP["distance_mi"] + 1.00 + 0.50 + 0.30 + 2.50  # ~$34 flat
CURB_RANGE = (round(CURB_FLAT * 0.90), round(CURB_FLAT * 1.10))            # +/-10%

# ----------------------------------------------------------------------------
# 2. FORECASTING MODEL  (baseline surge from features)
#    Stand-in for trained LightGBM. Captures the PM-rush ramp: 4:30 -> 5:30pm
#    demand climbs, so baseline surge rises. Lyft slightly less aggressive.
# ----------------------------------------------------------------------------
def baseline_surge_uber(t):   # t = minutes after 16:30
    return 1.35 + 0.40 * (t / 60.0)        # 1.35x now -> 1.75x by 5:30pm

def baseline_surge_lyft(t):
    return 1.32 + 0.38 * (t / 60.0)        # 1.32x now -> 1.70x

# ----------------------------------------------------------------------------
# 3. SIMULATIVE AGENTS  (decay of a transient demand bump)
#    Scenario: light rain just stopped + a 1-train signal delay spiked demand
#    at pickup. Riders balk at the spike and drivers reposition in -> the bump
#    DECAYS. This is the mean-field ODE result, in closed form for the demo.
# ----------------------------------------------------------------------------
def decay_bump(t, initial):
    # exp decay ~ half-life 8 min: net effect of rider balk + driver inflow
    return initial * math.exp(-t / 12.0)

# ----------------------------------------------------------------------------
# 4. COMBINE  -> surge trajectory + price + confidence band (quantiles)
# ----------------------------------------------------------------------------
def surge_at(t, provider):
    if provider == "uber":
        s = baseline_surge_uber(t) + decay_bump(t, 0.30)
    else:
        s = baseline_surge_lyft(t) + decay_bump(t, 0.25)
    return max(1.0, s)

def build_trajectory():
    rows = []
    for t in range(0, HORIZON_MIN + 1, STEP_MIN):
        u_s, l_s = surge_at(t, "uber"), surge_at(t, "lyft")
        u_p, l_p = UBERX_BASE * u_s, LYFT_BASE * l_s
        rows.append({
            "t_plus_min": t,
            "clock": f"{16 + (30 + t)//60}:{(30 + t)%60:02d}",
            "uber_surge": round(u_s, 2), "uber_price": round(u_p, 2),
            "lyft_surge": round(l_s, 2), "lyft_price": round(l_p, 2),
            "curb_price": round(CURB_FLAT, 2),   # flat, no surge
            # 80% confidence band (stand-in for LightGBM quantile alpha=0.1/0.9)
            "uber_price_lo": round(u_p * 0.93, 2), "uber_price_hi": round(u_p * 1.09, 2),
        })
    return rows

# ----------------------------------------------------------------------------
# 5. OPTIMIZER  -> book now vs wait   (PRD R5.2)
#    t* = argmin over tau of  E[price(tau)] + V * wait(tau)
#    Uses the cheapest rideshare provider at each step.
# ----------------------------------------------------------------------------
def recommend(rows):
    now_price = min(rows[0]["uber_price"], rows[0]["lyft_price"])
    best = None
    for r in rows:
        cheapest = min(r["uber_price"], r["lyft_price"])
        cost = cheapest + VALUE_OF_TIME_PER_MIN * r["t_plus_min"]
        if best is None or cost < best["cost"]:
            best = {"cost": cost, "row": r, "cheapest": cheapest}
    wait = best["row"]["t_plus_min"]
    gross_save = now_price - best["cheapest"]
    # direction over the horizon
    end_price = min(rows[-1]["uber_price"], rows[-1]["lyft_price"])
    direction = "RISING" if end_price > now_price + 1 else \
                "FALLING" if end_price < now_price - 1 else "STABLE"
    if wait == 0 or gross_save < VALUE_OF_TIME_PER_MIN * wait:
        verdict = "BOOK NOW"
        detail = (f"Surge is climbing into rush hour (forecast {direction}). "
                  f"Waiting {rows[-1]['t_plus_min']} min costs about "
                  f"${end_price - now_price:.0f} more.")
    else:
        verdict = f"WAIT {wait} MIN"
        detail = f"Price dips to ${best['cheapest']:.0f} at {best['row']['clock']} — save ${gross_save:.0f}."
    return {
        "verdict": verdict, "detail": detail, "direction": direction,
        "curb_escape": (f"Or skip the surge entirely: Curb taxi is a flat "
                        f"~${CURB_FLAT:.0f}, cheaper than every rideshare option right now."),
        "confidence": "Medium",   # set by measured calibration in prod (PRD R5.5)
    }

# ----------------------------------------------------------------------------
# 6. RUN + EMIT
# ----------------------------------------------------------------------------
traj = build_trajectory()
rec = recommend(traj)
now = traj[0]

output = {
    "trip": TRIP,
    "quote_now": {
        "uber":  {"tier": "UberX",    "price": now["uber_price"], "surge": now["uber_surge"],
                  "band": [now["uber_price_lo"], now["uber_price_hi"]], "quality": "MODELED"},
        "lyft":  {"tier": "Standard", "price": now["lyft_price"], "surge": now["lyft_surge"],
                  "quality": "MODELED"},
        "curb":  {"tier": "Taxi", "price": round(CURB_FLAT, 2), "range": CURB_RANGE,
                  "surge": None, "quality": "MODELED", "note": "Fixed metered pricing - no surge"},
    },
    "forecast_trajectory": traj,
    "recommendation": rec,
}

with open("demo_output.json", "w") as f:
    json.dump(output, f, indent=2)

# pretty print
print(f"\nTRIP: {TRIP['pickup']}  ->  {TRIP['dropoff']}   depart {TRIP['depart_local']}")
print(f"      {TRIP['distance_mi']} mi, ~{TRIP['duration_min']} min\n")
print("QUOTE NOW (4:30 PM):")
print(f"  Uber UberX     ${now['uber_price']:.2f}   ({now['uber_surge']}x surge)   band ${now['uber_price_lo']:.0f}-${now['uber_price_hi']:.0f}")
print(f"  Lyft Standard  ${now['lyft_price']:.2f}   ({now['lyft_surge']}x surge)")
print(f"  Curb Taxi      ${CURB_FLAT:.2f}   (flat, no surge)   <- cheapest\n")
print("FORECAST (next 60 min, cheapest rideshare):")
for r in traj:
    cheap = min(r["uber_price"], r["lyft_price"])
    bar = "#" * int((cheap - 45))
    print(f"  {r['clock']}  ${cheap:5.1f}  {bar}")
print(f"\nRECOMMENDATION:  >>> {rec['verdict']} <<<")
print(f"  {rec['detail']}")
print(f"  {rec['curb_escape']}")
print(f"  (forecast direction: {rec['direction']}, confidence: {rec['confidence']})")
print(f"\nWrote demo_output.json")
