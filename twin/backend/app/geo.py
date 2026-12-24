"""Geometry helpers (FRS Spatial Data Standards).

Processing and analysis run in UTM zone 44N (EPSG:32644), metres. To keep numbers small the analysis
plane uses a false origin at Pushkar Ghat, Rajamahendravaram: x = E − E0, y = N − N0 (a pure translation of EPSG:32644).
Display and exchange use WGS84 lon/lat (EPSG:4326) GeoJSON."""
import math
from shapely.geometry import shape, mapping, Point, Polygon, LineString
import numpy as np
import shapely
from pyproj import Transformer

ANALYSIS_EPSG = 32644
EXCHANGE_EPSG = 4326
LON0, LAT0 = 81.7672, 17.0068           # Pushkar Ghat, Rajamahendravaram (AOI-1 origin)
KOVVUR_LON, KOVVUR_LAT = 81.7376, 17.0166  # Goshpada Kshetram, Kovvur (AOI-2 origin; name kept for code compatibility)
_FWD = Transformer.from_crs(EXCHANGE_EPSG, ANALYSIS_EPSG, always_xy=True)
_INV = Transformer.from_crs(ANALYSIS_EPSG, EXCHANGE_EPSG, always_xy=True)
E0, N0 = _FWD.transform(LON0, LAT0)


def to_xy(lon, lat):
    e, n = _FWD.transform(lon, lat)
    return (e - E0, n - N0)


def to_ll(x, y):
    if hasattr(x, "__len__"):
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    return _INV.transform(x + E0, y + N0)


def to_utm(x, y):
    """Local analysis coordinates -> true EPSG:32644 easting / northing."""
    return x + E0, y + N0


def geom_to_ll(g):
    def f(a):
        lon, lat = _INV.transform(a[:, 0] + E0, a[:, 1] + N0)
        return np.column_stack((lon, lat))
    return shapely.transform(g, f)


def geom_to_xy(g):
    def f(a):
        e, n = _FWD.transform(a[:, 0], a[:, 1])
        return np.column_stack((np.asarray(e) - E0, np.asarray(n) - N0))
    return shapely.transform(g, f)


def gj(g, ndp=6):
    """shapely (metric) -> GeoJSON geometry dict in lon/lat."""
    m = mapping(geom_to_ll(g))
    return _round(m, ndp)


def _round(obj, ndp):
    if isinstance(obj, dict):
        return {k: _round(v, ndp) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v, ndp) for v in obj]
    if isinstance(obj, float):
        return round(obj, ndp)
    return obj


def from_gj(geom_dict):
    """GeoJSON geometry dict in lon/lat -> shapely metric geometry."""
    return geom_to_xy(shape(geom_dict))


def kovvur_xy():
    return to_xy(KOVVUR_LON, KOVVUR_LAT)


def sector(x, y, azimuth_deg, fov_deg, rng, n=24):
    """Camera view sector. Azimuth: degrees clockwise from north."""
    pts = [(x, y)]
    a0 = azimuth_deg - fov_deg / 2
    for i in range(n + 1):
        a = math.radians(a0 + fov_deg * i / n)
        pts.append((x + rng * math.sin(a), y + rng * math.cos(a)))
    return Polygon(pts)


def bearing(x1, y1, x2, y2):
    return (math.degrees(math.atan2(x2 - x1, y2 - y1)) + 360) % 360


def feature(geom, props, ndp=6):
    return {"type": "Feature", "geometry": gj(geom, ndp), "properties": props}


def fc(features):
    return {"type": "FeatureCollection", "features": list(features)}


def ll_point(lon, lat):
    return Point(*to_xy(lon, lat))
