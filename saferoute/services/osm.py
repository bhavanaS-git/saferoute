"""Real road attributes from OpenStreetMap (Overpass API) along each route."""
import math, os, re, time
import numpy as np, requests
from services.routing import densify, haversine

ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
             "https://overpass.private.coffee/api/interpreter"]
PED = {"footway", "pedestrian", "path", "steps", "cycleway", "corridor"}
BUSY = {"motorway", "trunk", "primary", "secondary"}
NEED_FOOTPATH = BUSY | {"tertiary", "residential", "unclassified"}
BAD_SURFACE = {"unpaved", "gravel", "dirt", "ground", "sand", "mud", "grass", "earth", "compacted", "fine_gravel", "pebblestone"}
BAD_SMOOTH = {"bad", "very_bad", "horrible", "very_horrible", "impassable"}
LIT_YES = {"yes", "24/7", "automatic", "sunset-sunrise", "limited"}

def _simplify(coords, step=150):
    out, acc = [coords[0]], 0.0
    for a, b in zip(coords, coords[1:]):
        acc += haversine(a, b)
        if acc >= step:
            out.append(b); acc = 0.0
    if out[-1] != coords[-1]:
        out.append(coords[-1])
    return out

def fetch(routes):
    """One Overpass call covering all routes. Returns (elements, error); elements is None if every server failed."""
    parts = []
    for c in routes:
        pl = ",".join(f"{la:.5f},{lo:.5f}" for la, lo in _simplify(c))
        parts.append(f'way(around:30,{pl})["highway"];node(around:40,{pl})["highway"="street_lamp"];')
    q = "[out:json][timeout:40];(" + "".join(parts) + ");out tags geom;"
    err = None
    for attempt in range(2):
        for ep in ENDPOINTS:
            host = ep.split("/")[2]
            try:
                r = requests.post(ep, data={"data": q}, timeout=(8, 45),
                                  headers={"User-Agent": f"SafeRouteBengaluru/1.0 ({os.environ.get('CONTACT_EMAIL', 'unset')})"})
                if r.status_code == 200:
                    return r.json().get("elements", []), None
                err = f"{host} returned HTTP {r.status_code}"
            except ValueError:
                err = f"{host} sent an unreadable reply"
            except requests.RequestException as e:
                err = f"{host}: {type(e).__name__}"
            print("[SafeRoute] Overpass problem:", err, flush=True)
        time.sleep(2)
    return None, err

def _m(A, B):
    k = math.cos(math.radians(12.97))
    dy = (A[:, None, 0] - B[None, :, 0]) * 111320
    dx = (A[:, None, 1] - B[None, :, 1]) * 111320 * k
    return np.sqrt(dx * dx + dy * dy)

def profile(coords, elements):
    if not elements:
        return None
    ways = [e for e in elements if e.get("type") == "way" and len(e.get("geometry", [])) > 1]
    if not ways:
        return None
    lamps = np.array([[e["lat"], e["lon"]] for e in elements if e.get("type") == "node" and "lat" in e]).reshape(-1, 2)
    nodes, widx = [], []
    for i, w in enumerate(ways):
        d = densify([(p["lat"], p["lon"]) for p in w["geometry"]], 20)
        nodes += d; widx += [i] * len(d)
    N, W = np.array(nodes), np.array(widx)
    ped_node = np.array([ways[i]["tags"].get("highway") in PED for i in W])
    pts = np.array(densify(coords, 25))
    cnt = dict(n=0, dark=0.0, lit_yes=0, lit_no=0, lit_known=0, poor_fp=0, busy=0, nofp=0, badsurf=0)
    mix = {"footpaths": 0, "main": 0, "local": 0, "service": 0}
    names = []
    for s in range(0, len(pts), 40):
        P = pts[s:s + 40]; D = _m(P, N)
        nearest = D.argmin(axis=1); dmin = D[np.arange(len(P)), nearest]
        dped = np.where(ped_node[None, :], D, 1e9).min(axis=1)
        dlamp = _m(P, lamps).min(axis=1) if len(lamps) else np.full(len(P), 1e9)
        for j in range(len(P)):
            if dmin[j] > 30:
                continue
            t = ways[W[nearest[j]]]["tags"]; hw = re.sub(r"_link$", "", t.get("highway", ""))
            cnt["n"] += 1
            lit = t.get("lit"); lamp = dlamp[j] <= 40
            known = lit is not None or lamp
            cnt["lit_known"] += known
            if lit == "no":
                cnt["dark"] += 1; cnt["lit_no"] += 1
            elif lit in LIT_YES or (lit is None and lamp):
                cnt["lit_yes"] += 1
            elif not known:
                cnt["dark"] += 0.5  # unknown and no lamp mapped: neutral-ish penalty
            sidewalk = any(t.get(k) in ("yes", "both", "left", "right", "separate") for k in ("sidewalk", "sidewalk:left", "sidewalk:right", "sidewalk:both"))
            nofp = hw in NEED_FOOTPATH and hw not in PED and not sidewalk and dped[j] > 20
            bad = t.get("surface") in BAD_SURFACE or t.get("smoothness") in BAD_SMOOTH
            cnt["nofp"] += nofp; cnt["badsurf"] += bad; cnt["poor_fp"] += (nofp or bad)
            cnt["busy"] += hw in BUSY
            mix["footpaths" if hw in PED else "main" if hw in BUSY else "service" if hw in ("service", "living_street") else "local"] += 1
            nm = t.get("name")
            if nm and (not names or names[-1] != nm):
                names.append(nm)
    n = cnt["n"]
    if n < 3:
        return None
    return {"dark_frac": cnt["dark"] / n, "poor_footpath_frac": cnt["poor_fp"] / n, "busy_frac": cnt["busy"] / n,
            "lit_coverage": cnt["lit_known"] / n, "lit_yes_frac": cnt["lit_yes"] / n, "unlit_frac": cnt["lit_no"] / n,
            "no_footpath_frac": cnt["nofp"] / n, "bad_surface_frac": cnt["badsurf"] / n,
            "mix": {k: v / n for k, v in mix.items()}, "via": names[:4]}
