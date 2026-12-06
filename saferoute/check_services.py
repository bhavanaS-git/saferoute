"""Run: python check_services.py  - tells you which online services your PC can reach."""
import requests
from services.osm import ENDPOINTS
H = {"User-Agent": "SafeRouteBengaluru-check/1.0"}
def t(name, fn):
    try:
        print(f"OK    {name}: {fn()}")
    except Exception as e:
        print(f"FAIL  {name}: {type(e).__name__} {e}")
for ep in ENDPOINTS:
    t(ep.split("/")[2], lambda ep=ep: requests.post(ep, data={"data": "[out:json];node(12.9716,77.5963,12.9720,77.5967);out 1;"}, headers=H, timeout=(8, 30)).status_code)
t("Nominatim (place search)", lambda: requests.get("https://nominatim.openstreetmap.org/search", params={"q": "MG Road Bengaluru", "format": "json", "limit": 1}, headers=H, timeout=15).status_code)
t("OSM foot router", lambda: requests.get("https://routing.openstreetmap.de/routed-foot/route/v1/foot/77.5963,12.9716;77.6066,12.9756", headers=H, timeout=20).status_code)
print("\n200 = reachable. 429/504 = server busy, retry later. FAIL = blocked by your network/firewall/VPN.")
