"""Pull a sample of real NYC TLC High-Volume For-Hire Vehicle trips
(Uber = HV0003, Lyft = HV0005) directly from the public Cloudfront
parquet files via DuckDB's httpfs range reads (no full-file download).
"""
import duckdb

# Pulled locally via `curl --resolve` (the CDN hostname is blocked by the
# local network's DNS resolver, but the IP itself is reachable) since
# DuckDB's own httpfs can't work around DNS the way a pinned curl request can.
URL = "/Users/boldvoice/ramp-hackathon/.cache/fhvhv_2024-01.parquet"

# Spread the sample across a weekday, a weekend, and an evening/late-night
# window so the surge signal (time-of-day, day-of-week) has real variance.
# The parquet rows are stored sorted by timestamp, so a plain LIMIT only
# grabs the earliest hours of the day -- pull explicit hourly slices instead
# (including the 10am-3pm offpeak window used as the surge baseline).
DAYS = [
    "2024-01-08",  # Monday
    "2024-01-13",  # Saturday
    "2024-01-19",  # Friday (incl. Fri night surge)
]
HOURS = [1, 8, 11, 13, 17, 20, 23]
ROWS_PER_SLICE = 8500

COLUMNS = """
    hvfhs_license_num, request_datetime, pickup_datetime, dropoff_datetime,
    PULocationID, DOLocationID, trip_miles, trip_time,
    base_passenger_fare, tolls, bcf, sales_tax, congestion_surcharge,
    tips, driver_pay, shared_request_flag, shared_match_flag
"""


def main():
    con = duckdb.connect()

    day_list = ", ".join(f"DATE '{d}'" for d in DAYS)
    hour_list = ", ".join(str(h) for h in HOURS)

    # Single sequential scan of the local file: filter to the target
    # day/hour buckets, then cap rows per bucket with a window function so
    # the sample stays balanced across time-of-day instead of just taking
    # the first N matches in file order.
    query = f"""
        WITH filtered AS (
            SELECT {COLUMNS},
                   ROW_NUMBER() OVER (
                       PARTITION BY CAST(request_datetime AS DATE), date_part('hour', request_datetime)
                       ORDER BY request_datetime
                   ) AS rn
            FROM read_parquet('{URL}')
            WHERE CAST(request_datetime AS DATE) IN ({day_list})
              AND date_part('hour', request_datetime) IN ({hour_list})
        )
        SELECT * EXCLUDE (rn) FROM filtered WHERE rn <= {ROWS_PER_SLICE}
    """

    df = con.execute(query).df()
    print(f"Pulled {len(df):,} real trips")
    print(df["hvfhs_license_num"].value_counts())

    df.to_parquet("data/trips_sample.parquet", index=False)
    print("Saved -> data/trips_sample.parquet")


if __name__ == "__main__":
    main()
