"""Fare model: base (non-surge) fare from a rate card, plus surged price.

Distance/duration come from a routing API in production (geo.route); offline we
estimate road distance from crow-flies * detour and duration from time-of-day speed.
"""
from . import config
from .zones import haversine_mi


def estimate_route(pu_latlng, do_latlng, hour):
    """Offline road distance (mi) + duration (min) estimate."""
    crow = haversine_mi(*pu_latlng, *do_latlng)
    dist = crow * config.DETOUR_FACTOR
    speed = config.SPEED_BY_HOUR[hour % 24]        # mph, slower at rush
    dur = (dist / speed) * 60.0
    return round(dist, 2), round(dur, 1)


def base_fare(provider, dist_mi, dur_min):
    """Non-surge base_passenger_fare for a rideshare provider."""
    c = config.RATE_CARDS[provider]
    fare = (c["base"] + c["per_min"] * dur_min + c["per_mile"] * dist_mi
            + c["booking"] + c["congestion"])
    return round(max(fare, c["minimum"]), 2)


def surged_price(provider, dist_mi, dur_min, surge_mult):
    return round(base_fare(provider, dist_mi, dur_min) * surge_mult, 2)


def taxi_fare(dist_mi, dur_min, hour):
    """Curb / yellow-taxi metered estimate (no surge). Returns (point, lo, hi)."""
    t = config.TAXI
    is_rush = 16 <= hour < 20            # weekday 4-8pm $1 surcharge
    slow_min = max(0.0, dur_min - dist_mi / 12.0 * 60.0)   # minutes below ~12mph
    fare = (t["initial"] + t["per_mile"] * dist_mi + t["per_min_slow"] * slow_min
            + (t["rush_surcharge"] if is_rush else 0.0)
            + t["mta"] + t["improvement"] + t["congestion"])
    return round(fare, 2), round(fare * 0.9, 2), round(fare * 1.1, 2)
