"""Compare the model's predicted price against Uber's ACTUAL prices.

There is no live Uber price API, so the ground truth is what Uber actually charged
on comparable trips, recorded in TLC HVFHV data (license HV0003). For the given
pickup/dropoff zones and hour-of-week, pull the real distribution of Uber
base_passenger_fare and show predicted vs. actual (median, p25-p75).

Usage (needs internet + duckdb):
    from rodeo.compare import compare_to_uber
    compare_to_uber(pu_zone, do_zone, dow, hour, predicted_price, year=2024, month=6)
"""
from . import config


def actual_uber_fares(pu_zone, do_zone, dow, hour, year=2024, month=6, tol_zone=True):
    import duckdb
    url = config.TLC_PARQUET_URL.format(year=year, month=month)
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    zone_pred = (f"PULocationID = {pu_zone} AND DOLocationID = {do_zone}"
                 if not tol_zone else
                 f"PULocationID = {pu_zone}")     # broaden to PU zone if pair is sparse
    q = f"""
        SELECT base_passenger_fare AS fare,
               trip_miles AS miles, trip_time/60.0 AS minutes
        FROM read_parquet('{url}')
        WHERE hvfhs_license_num = 'HV0003'
          AND {zone_pred}
          AND dayofweek(request_datetime) = {dow}
          AND hour(request_datetime) = {hour}
          AND base_passenger_fare BETWEEN 5 AND 400
    """
    df = con.execute(q).df()
    return df


def compare_to_uber(pu_zone, do_zone, dow, hour, predicted_price, **kw):
    df = actual_uber_fares(pu_zone, do_zone, dow, hour, **kw)
    if len(df) == 0:
        return {"n": 0, "note": "no matching Uber trips in TLC sample"}
    q = df["fare"].quantile([0.25, 0.5, 0.75])
    med = float(q[0.5])
    err = (predicted_price - med) / med
    return {
        "n": int(len(df)),
        "actual_uber_p25": round(float(q[0.25]), 2),
        "actual_uber_median": round(med, 2),
        "actual_uber_p75": round(float(q[0.75]), 2),
        "predicted": round(predicted_price, 2),
        "pct_error_vs_median": round(100 * err, 1),
        "within_p25_p75": bool(q[0.25] <= predicted_price <= q[0.75]),
    }
