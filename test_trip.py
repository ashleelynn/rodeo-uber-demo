"""CLI: test the model with the 3 inputs (time, location, destination).

Examples
--------
# The demo trip (offline-safe: coords avoid needing the geocoder):
  python test_trip.py --time "2026-07-20 16:30" \
      --pickup "40.7359,-73.9911" --dropoff "40.8080,-73.9630"

# With real addresses (needs internet for geocoding):
  python test_trip.py --time "2026-07-20 16:30" \
      --pickup "873 Broadway, New York, NY" --dropoff "Columbia University, New York"

# Compare the prediction to Uber's ACTUAL fares from TLC (needs internet + duckdb):
  python test_trip.py --time "2024-06-18 16:30" \
      --pickup "40.7359,-73.9911" --dropoff "40.8080,-73.9630" \
      --compare --year 2024 --month 6

# Force offline (no live weather/events/transit; analytic model):
  ... --offline
"""
import argparse
import datetime as dt
from rodeo.predict import predict_trip


def main():
    ap = argparse.ArgumentParser(description="Rodeo price forecast — 3 inputs")
    ap.add_argument("--time", required=True, help='"YYYY-MM-DD HH:MM" local NYC')
    ap.add_argument("--pickup", required=True, help="address or 'lat,lng'")
    ap.add_argument("--dropoff", required=True, help="address or 'lat,lng'")
    ap.add_argument("--offline", action="store_true", help="skip live context APIs")
    ap.add_argument("--surge-now", type=float, default=None,
                    help="observed live multiplier now (from the rail); sim decays it "
                         "onto the forecast baseline")
    ap.add_argument("--live-price", type=float, default=None,
                    help="live Uber quote in $ (e.g. from the Uber connector); "
                         "implied surge is backed out and anchors the forecast")
    ap.add_argument("--compare", action="store_true", help="compare vs actual TLC Uber fares")
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--month", type=int, default=6)
    a = ap.parse_args()

    depart = dt.datetime.strptime(a.time, "%Y-%m-%d %H:%M")
    pickup = _coord(a.pickup)
    dropoff = _coord(a.dropoff)

    surge_now = a.surge_now
    if a.live_price is not None:
        # back out the multiplier Uber is applying right now (PRD R7.8)
        from rodeo.live import anchor_report
        from rodeo.predict import _resolve
        from rodeo import fares as _fares
        pu = _resolve(pickup); do = _resolve(dropoff)
        dist, dur = _fares.estimate_route((pu[0], pu[1]), (do[0], do[1]), depart.hour)
        anchor = anchor_report(a.live_price, dist, dur)
        surge_now = anchor["implied_surge"]
        print(f"\n  LIVE ANCHOR (Uber connector): quote ${anchor['live_price']:.2f}  "
              f"base ${anchor['modeled_base_fare']:.2f}  ->  "
              f"implied surge {surge_now}x  ({anchor['note']})")

    res = predict_trip(depart, pickup, dropoff, live_context=not a.offline,
                       observed_surge_now=surge_now)

    t = res["trip"]; c = res["context"]; q = res["quote_now"]; rec = res["recommendation"]
    print(f"\n  {t['pickup']} (z{t['pu_zone']})  ->  {t['dropoff']} (z{t['do_zone']})")
    print(f"  depart {t['depart']}   {t['distance_mi']} mi ~{t['duration_min']:.0f} min")
    print(f"  model: {c['model']}   rain: {c['precip_mm']}mm   "
          f"event: {c['event_proximity']}   transit: {c['transit_alert']}\n")
    print("  QUOTE NOW")
    print(f"    Uber  {q['uber']['tier']:<9} ${q['uber']['price']:>6.2f}  "
          f"({q['uber']['surge']}x)   band ${q['uber']['band'][0]:.0f}-${q['uber']['band'][1]:.0f}")
    print(f"    Lyft  {q['lyft']['tier']:<9} ${q['lyft']['price']:>6.2f}  ({q['lyft']['surge']}x)")
    print(f"    Curb  {q['curb']['tier']:<9} ${q['curb']['price']:>6.2f}  "
          f"(flat, {q['curb']['range'][0]:.0f}-{q['curb']['range'][1]:.0f})  <- no surge")
    print("\n  FORECAST (cheapest rideshare, next 60 min)")
    for r in res["forecast"]:
        cheap = min(r["uber"], r["lyft"])
        print(f"    {r['clock']}  {r['surge']:.2f}x  ${cheap:6.2f}  {'#' * max(0, int(cheap - 40))}")
    print(f"\n  >>> {rec['verdict']} <<<   ({rec['direction']})")
    print(f"      {rec['detail']}\n")

    if a.compare:
        from rodeo.compare import compare_to_uber
        # TLC dayofweek: 0=Sunday..6=Saturday
        dow_tlc = (depart.weekday() + 1) % 7
        cmp = compare_to_uber(t["pu_zone"], t["do_zone"], dow_tlc, depart.hour,
                              q["uber"]["price"], year=a.year, month=a.month)
        print("  COMPARE vs ACTUAL UBER (TLC HV0003)")
        if cmp.get("n"):
            print(f"    n={cmp['n']} real Uber trips  |  actual median ${cmp['actual_uber_median']} "
                  f"(p25 ${cmp['actual_uber_p25']} - p75 ${cmp['actual_uber_p75']})")
            print(f"    predicted ${cmp['predicted']}   error {cmp['pct_error_vs_median']:+.1f}%   "
                  f"{'WITHIN' if cmp['within_p25_p75'] else 'OUTSIDE'} p25-p75\n")
        else:
            print(f"    {cmp['note']}\n")


def _coord(s):
    if "," in s:
        try:
            a, b = s.split(",")[:2]
            return (float(a), float(b))
        except ValueError:
            pass
    return s


if __name__ == "__main__":
    main()
