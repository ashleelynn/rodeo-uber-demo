"""TLC taxi-zone lookup.

Production path: load the official taxi_zones shapefile and do a point-in-polygon
test (geo.load_zone_polygons). Offline path (no internet / no geopandas): a small
embedded table of approximate zone CENTROIDS + nearest-centroid assignment, which
is enough to place a lat/lng into the right NYC zone for the demo.
"""
import math

# Approximate centroids (lat, lng) for common Manhattan + upper-Manhattan zones.
# LocationID -> (name, lat, lng).  Approximate; real lookup uses the shapefile.
ZONE_CENTROIDS = {
    234: ("Union Sq",            40.7359, -73.9911),
    90:  ("Flatiron",            40.7401, -73.9903),
    79:  ("East Village",        40.7265, -73.9815),
    113: ("Greenwich Village N", 40.7336, -74.0027),
    114: ("Greenwich Village S", 40.7280, -74.0020),
    100: ("Garment District",    40.7547, -73.9925),
    161: ("Midtown Center",      40.7549, -73.9840),
    162: ("Midtown East",        40.7570, -73.9700),
    163: ("Midtown North",       40.7648, -73.9808),
    164: ("Midtown South",       40.7490, -73.9880),
    230: ("Times Sq/Theatre",    40.7590, -73.9845),
    68:  ("East Chelsea",        40.7440, -73.9950),
    246: ("West Chelsea",        40.7480, -74.0030),
    48:  ("Clinton East",        40.7640, -73.9900),
    50:  ("Clinton West",        40.7650, -73.9960),
    143: ("Lincoln Sq East",     40.7740, -73.9820),
    142: ("Lincoln Sq West",     40.7750, -73.9880),
    237: ("Upper East Side S",   40.7680, -73.9610),
    236: ("Upper East Side N",   40.7790, -73.9530),
    239: ("Upper West Side S",   40.7870, -73.9750),
    238: ("Upper West Side N",   40.7980, -73.9680),
    43:  ("Central Park",        40.7810, -73.9660),
    166: ("Morningside Heights", 40.8080, -73.9630),  # Columbia University
    116: ("Hamilton Heights",    40.8250, -73.9490),
    42:  ("Central Harlem",      40.8110, -73.9430),
    152: ("Manhattanville",      40.8160, -73.9570),
    41:  ("Central Harlem N",    40.8190, -73.9380),
    4:   ("Alphabet City",       40.7260, -73.9790),
    125: ("Hudson Sq",           40.7280, -74.0080),
    211: ("SoHo",                40.7240, -74.0000),
    231: ("TriBeCa/Civic Ctr",   40.7160, -74.0060),
    148: ("Lower East Side",     40.7180, -73.9840),
    13:  ("Battery Park City",   40.7120, -74.0160),
    261: ("World Trade Center",  40.7120, -74.0110),
    138: ("LaGuardia Airport",   40.7770, -73.8740),
    132: ("JFK Airport",         40.6440, -73.7820),
    1:   ("Newark Airport",      40.6900, -74.1770),
}


def haversine_mi(lat1, lng1, lat2, lng2):
    """Great-circle distance in miles."""
    R = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def nearest_zone(lat, lng):
    """Return (location_id, name) of the nearest embedded zone centroid."""
    best_id, best_d = None, 1e9
    for zid, (name, zlat, zlng) in ZONE_CENTROIDS.items():
        d = haversine_mi(lat, lng, zlat, zlng)
        if d < best_d:
            best_id, best_d = zid, d
    return best_id, ZONE_CENTROIDS[best_id][0]


def zone_centroid(location_id):
    z = ZONE_CENTROIDS.get(location_id)
    return (z[1], z[2]) if z else None
