import math, os
import numpy as np
import requests

class RoutingError(Exception):
    pass

WALK_MS = 5000 / 3600  # 5 km/h

def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))

def densify(coords, step=25):
    out = [coords[0]]
    for a, b in zip(coords, coords[1:]):
        n = max(1, int(haversine(a, b) // step))
        for i in range(1, n + 1):
            t = i / n
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out

def length(coords):
    return sum(haversine(a, b) for a, b in zip(coords, coords[1:]))

def _similar(a, b, tol=40, frac=0.85):
    pa, pb = np.array(densify(a, 60)), np.array(densify(b, 25))
    hits = 0
    for p in pa:
        d = np.sqrt(((pb[:, 0] - p[0]) * 111000) ** 2 + ((pb[:, 1] - p[1]) * 108000) ** 2).min()
        hits += d < tol
    return hits / len(pa) >= frac

def _ors(src, dst, key):
    body = {"coordinates": [[src[1], src[0]], [dst[1], dst[0]]],
            "alternative_routes": {"target_count": 3, "share_factor": 0.6, "weight_factor": 1.6}}
    r = requests.post("https://api.openrouteservice.org/v2/directions/foot-walking/geojson", json=body,
                      headers={"Authorization": key}, timeout=20)
    if r.status_code != 200:
        raise RoutingError(f"openrouteservice returned HTTP {r.status_code}")
    return [[(c[1], c[0]) for c in f["geometry"]["coordinates"]] for f in r.json().get("features", [])]

def _osrm(points, alternatives=True):
    path = ";".join(f"{p[1]},{p[0]}" for p in points)
    r = requests.get(f"https://routing.openstreetmap.de/routed-foot/route/v1/foot/{path}",
                     params={"alternatives": "true" if alternatives else "false", "overview": "full", "geometries": "geojson"},
                     headers={"User-Agent": f"SafeRouteBengaluru/1.0 ({os.environ.get('CONTACT_EMAIL', 'unset')})"}, timeout=20)
    if r.status_code != 200:
        raise RoutingError(f"Walking router returned HTTP {r.status_code}")
    return [[(c[1], c[0]) for c in rt["geometry"]["coordinates"]] for rt in r.json().get("routes", [])]

def _offset(src, dst, frac, sign):
    """Via-point beside the midpoint, offset sideways by frac * straight-line distance (metres -> degrees)."""
    k = math.cos(math.radians(src[0]))
    e, n = (dst[1] - src[1]) * 111320 * k, (dst[0] - src[0]) * 111320
    dist = math.hypot(e, n) or 1
    pe, pn = -n / dist * frac * dist * sign, e / dist * frac * dist * sign
    mid = ((src[0] + dst[0]) / 2, (src[1] + dst[1]) / 2)
    return (mid[0] + pn / 111320, mid[1] + pe / (111320 * k))

MAX_DETOUR = 1.35  # an alternative may be at most 35% longer than the shortest route

def get_alternatives(src, dst, want=3):
    """Real walking routes from a routing service; alternatives that wander far off the direct path are dropped."""
    found = []
    def add(rs):
        for c in rs:
            if len(c) > 1 and not any(_similar(c, f) for f in found):
                found.append(c)
    try:
        key = os.environ.get("ORS_API_KEY")
        if key:
            try:
                add(_ors(src, dst, key))
            except (RoutingError, requests.RequestException):
                pass
        if len(found) < want:
            add(_osrm([src, dst]))
        if not found:
            raise RoutingError("No walking route found between these locations.")
        for frac in (0.08, 0.15):  # small sideways nudges produce plausible parallel streets
            for sign in (1, -1):
                if len(found) >= want:
                    break
                try:
                    c = _osrm([src, _offset(src, dst, frac, sign), dst], alternatives=False)
                except RoutingError:
                    continue
                shortest = min(length(x) for x in found)
                if c and length(c[0]) <= MAX_DETOUR * shortest:
                    add(c)
    except requests.RequestException:
        raise RoutingError("Could not reach the routing service. Check your internet connection and try again.")
    shortest = min(length(c) for c in found)
    found = [c for c in found if length(c) <= MAX_DETOUR * shortest]
    return sorted(found, key=length)[:want]
