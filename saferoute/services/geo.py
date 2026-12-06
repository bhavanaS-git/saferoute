import os, time
import requests

_cache = {}
UA = lambda: {"User-Agent": f"SafeRouteBengaluru/1.0 ({os.environ.get('CONTACT_EMAIL', 'unset')})"}
VIEWBOX = "77.35,13.25,77.85,12.70"  # Bengaluru region (left,top,right,bottom)

def _get(url, params):
    key = (url, tuple(sorted(params.items())))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        r = requests.get(url, params=params, headers=UA(), timeout=10)
        r.raise_for_status()
    except requests.RequestException:
        raise ConnectionError("Location service is unavailable right now.")
    _cache[key] = (time.time(), r.json())
    return r.json()

def search(q):
    data = _get("https://nominatim.openstreetmap.org/search",
                {"q": q, "format": "jsonv2", "limit": 6, "viewbox": VIEWBOX, "bounded": 1, "countrycodes": "in"})
    return [{"name": d["display_name"], "lat": float(d["lat"]), "lng": float(d["lon"])} for d in data]

def reverse(lat, lng):
    d = _get("https://nominatim.openstreetmap.org/reverse", {"lat": round(lat, 5), "lon": round(lng, 5), "format": "jsonv2"})
    return d.get("display_name")
