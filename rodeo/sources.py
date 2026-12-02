"""Live data-source connectors. All require internet; each degrades to a neutral
default so the pipeline still runs offline (returns the 'no signal' value).

  * weather  -> Open-Meteo (free, no key): precip now + 30-min, temp
  * events   -> PredictHQ (needs PREDICTHQ_TOKEN env): nearby event proximity 0..1
  * transit  -> MTA GTFS-RT subway alerts (free): active-disruption flag 0..1
  * geocode  -> Nominatim (free): address string -> (lat, lng)
"""
import os
import datetime as dt
import requests
from . import config

_HEADERS = {"User-Agent": "Rodeo/0.2 (research demo)"}


def geocode(address):
    """Address string -> (lat, lng). Accepts 'lat,lng' directly too."""
    if "," in address:
        parts = address.split(",")
        try:
            return float(parts[0]), float(parts[1])
        except ValueError:
            pass
    r = requests.get(config.NOMINATIM_URL,
                     params={"q": address, "format": "json", "limit": 1,
                             "countrycodes": "us"},
                     headers=_HEADERS, timeout=15)
    r.raise_for_status()
    j = r.json()
    if not j:
        raise ValueError(f"Could not geocode: {address!r}")
    return float(j[0]["lat"]), float(j[0]["lon"])


def weather(lat, lng, when=None):
    """precip_mm (now), precip_next30_mm, temp_c. Uses forecast API; for a past
    datetime use archive. Returns neutral defaults on failure."""
    when = when or dt.datetime.now()
    try:
        past = when.date() < dt.date.today()
        url = config.OPEN_METEO_ARCHIVE if past else config.OPEN_METEO_FORECAST
        params = {"latitude": lat, "longitude": lng,
                  "hourly": "temperature_2m,precipitation",
                  "timezone": "America/New_York"}
        if past:
            params["start_date"] = params["end_date"] = when.strftime("%Y-%m-%d")
        r = requests.get(url, params=params, headers=_HEADERS, timeout=15)
        r.raise_for_status()
        h = r.json()["hourly"]
        times = h["time"]
        key = when.strftime("%Y-%m-%dT%H:00")
        i = times.index(key) if key in times else 0
        precip = h["precipitation"][i] or 0.0
        precip30 = h["precipitation"][min(i + 1, len(times) - 1)] or 0.0
        temp = h["temperature_2m"][i]
        return dict(precip_mm=precip, precip_next30_mm=precip30, temp_c=temp)
    except Exception as e:
        print(f"[weather] offline/failed ({e}); neutral defaults.")
        return dict(precip_mm=0.0, precip_next30_mm=0.0, temp_c=20.0)


def event_proximity(lat, lng, when=None, radius_m=1200):
    """0..1 signal: is a large venue letting out near pickup soon? Needs PredictHQ."""
    token = os.environ.get("PREDICTHQ_TOKEN")
    if not token:
        return 0.0
    when = when or dt.datetime.now()
    try:
        r = requests.get(
            config.PREDICTHQ_URL,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            params={"within": f"{radius_m/1000:.1f}km@{lat},{lng}",
                    "active.gte": when.strftime("%Y-%m-%d"),
                    "active.lte": when.strftime("%Y-%m-%d"),
                    "category": "concerts,sports,performing-arts",
                    "rank.gte": 60, "limit": 20},
            timeout=15)
        r.raise_for_status()
        best = 0.0
        for ev in r.json().get("results", []):
            end = ev.get("end")
            if not end:
                continue
            end_dt = dt.datetime.fromisoformat(end.replace("Z", "+00:00")).replace(tzinfo=None)
            mins = abs((end_dt - when).total_seconds()) / 60.0
            if mins <= 45:                                  # let-out window
                score = (1 - mins / 45.0) * (ev.get("rank", 60) / 100.0)
                best = max(best, min(1.0, score))
        return round(best, 3)
    except Exception as e:
        print(f"[events] failed ({e}); 0.")
        return 0.0


def transit_alert(zone_id=None):
    """0..1: are there active NYC subway service alerts right now?"""
    try:
        r = requests.get(config.MTA_ALERTS_URL, headers=_HEADERS, timeout=15)
        r.raise_for_status()
        entities = r.json().get("entity", [])
        active = sum(1 for e in entities if "alert" in e)
        return round(min(1.0, active / 25.0), 3)           # normalize
    except Exception as e:
        print(f"[transit] failed ({e}); 0.")
        return 0.0
