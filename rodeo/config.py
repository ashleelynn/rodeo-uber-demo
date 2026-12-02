"""Central config: data-source endpoints, provider codes, NYC rate cards."""

# ---------------------------------------------------------------------------
# NYC TLC High-Volume For-Hire Vehicle (HVFHV) trip records.
# Public, no auth. Monthly parquet on CloudFront. Schema incl. actual fares.
#   hvfhs_license_num: HV0003=Uber, HV0005=Lyft, HV0002=Via, HV0004=Juno
#   request_datetime, PULocationID, DOLocationID, trip_miles, trip_time,
#   base_passenger_fare, tolls, congestion_surcharge, ...
# ---------------------------------------------------------------------------
TLC_PARQUET_URL = (
    "https://d37ci6vzurychx.cloudfront.net/trip-data/fhvhv_tripdata_{year}-{month:02d}.parquet"
)
TLC_ZONE_LOOKUP_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"
TLC_ZONE_SHAPEFILE_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zones.zip"

HVFHS = {"HV0003": "uber", "HV0005": "lyft", "HV0002": "via", "HV0004": "juno"}
PROVIDER_LICENSE = {"uber": "HV0003", "lyft": "HV0005"}

# ---------------------------------------------------------------------------
# Live feature sources (all reachable from a machine with internet).
# ---------------------------------------------------------------------------
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"   # historical, for training
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"           # free geocoding
PREDICTHQ_URL = "https://api.predicthq.com/v1/events/"                 # needs PREDICTHQ_TOKEN env
MTA_ALERTS_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fsubway-alerts.json"

# ---------------------------------------------------------------------------
# NYC rate cards (approx 2026). base_passenger_fare, before surge multiplier.
# ---------------------------------------------------------------------------
RATE_CARDS = {
    "uber": dict(base=2.55, per_min=0.55, per_mile=1.75, booking=3.00,
                 congestion=2.75, minimum=9.00),
    "lyft": dict(base=2.30, per_min=0.52, per_mile=1.70, booking=3.15,
                 congestion=2.75, minimum=9.00),
}
# Curb / yellow taxi: METERED, does NOT surge (TLC-regulated).
TAXI = dict(initial=3.00, per_mile=3.50, rush_surcharge=1.00, mta=0.50,
            improvement=0.30, congestion=2.50, per_min_slow=0.70)

# Offline routing estimate: road distance ~= crow-flies * detour, speed by hour.
DETOUR_FACTOR = 1.35
# avg NYC traffic speed (mph) by hour-of-day (slow at rush)
SPEED_BY_HOUR = [
    18, 19, 20, 21, 22, 21, 18, 14, 11, 12, 13, 13,   # 0-11
    12, 12, 12, 11, 10, 9.5, 10, 12, 14, 15, 16, 17,  # 12-23
]

MODEL_PATH = "data/surge_lgbm.txt"          # saved LightGBM booster
FEATURE_META_PATH = "data/feature_meta.json"
