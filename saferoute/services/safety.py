"""Combines real OpenStreetMap road attributes with hazard records into model features, labels and reasons."""
import numpy as np
from services.routing import densify

GROUP = {"poor_lighting": "light", "streetlight_failure": "light", "damaged_footpath": "surface",
         "pothole": "surface", "accident": "accident", "unsafe_area": "other", "other": "other"}
NEAR_M = {"light": 50, "surface": 50, "accident": 75, "other": 50}
COVERAGE_M = 1500
NA = "Insufficient safety data"
pct = lambda v: f"{round(v * 100)}%"

def _min_dist(pts, rows):
    if not rows:
        return np.array([])
    la = np.radians([h["lat"] for h in rows])[:, None]
    lo = np.radians([h["lng"] for h in rows])[:, None]
    plat, plng = np.radians(pts[:, 0]), np.radians(pts[:, 1])
    a = np.sin((plat - la) / 2) ** 2 + np.cos(la) * np.cos(plat) * np.sin((plng - lo) / 2) ** 2
    return (2 * 6371000 * np.arcsin(np.sqrt(a))).min(axis=1)

def _insufficient(why):
    return {"insufficient": True, "score": None, "level": "unknown", "label": NA, "badge": "No data", "color": "#94a3b8",
            "lighting": NA, "road": NA, "accident_risk": NA, "hazards_total": 0, "public_reports": 0, "confidence": None,
            "road_summary": NA, "reasons": [{"type": "warn", "text": f"{NA}: {why}"}]}

def road_summary(osm):
    if not osm:
        return NA
    m = osm["mix"]; parts = [(m["local"], "local streets"), (m["main"], "main roads"), (m["footpaths"], "footpaths/pedestrian ways"), (m["service"], "service lanes")]
    txt = ", ".join(f"{pct(v)} {n}" for v, n in sorted(parts, reverse=True) if v >= 0.05) or "mixed roads"
    return f"{txt}." + (f" Via {' → '.join(osm['via'])}." if osm["via"] else "")

def analyze(coords, distance_m, scored, pending, hour, model, osm=None):
    """scored = demo + admin-verified records; pending = unverified (shown, never scored); osm = real OSM profile or None."""
    pts = np.array(densify(coords, 25))
    d = _min_dist(pts, scored)
    rec_cov = len(d) > 0 and bool((d <= COVERAGE_M).any())
    if osm is None and not rec_cov:
        return _insufficient("OpenStreetMap road data could not be loaded for this route and no hazard records are nearby.")
    counts = {"light": 0, "surface": 0, "accident": 0, "other": 0}
    user_near, acc_known = 0, False
    for h, dist in zip(scored, d):
        g = GROUP[h["category"]]
        acc_known |= g == "accident" and dist <= COVERAGE_M
        if dist <= NEAR_M[g]:
            counts[g] += 1; user_near += h["source"] == "user"
    pend_near = int((_min_dist(pts, pending) <= 50).sum()) if pending else 0
    km = max(distance_m / 1000, 0.5); night = int(hour >= 19 or hour < 6)
    o = osm or {"dark_frac": 0, "poor_footpath_frac": 0, "busy_frac": 0}
    feats = {"dark_frac": o["dark_frac"], "poor_footpath_frac": o["poor_footpath_frac"], "busy_frac": o["busy_frac"],
             "accident_per_km": counts["accident"] / km,
             "hazard_per_km": (counts["light"] + counts["surface"] + counts["other"]) / km, "is_night": night}
    out = model.predict(feats)
    # labels
    if counts["light"]: lighting = "Poor"
    elif osm and osm["lit_coverage"] >= 0.15: lighting = "Good" if o["dark_frac"] < 0.2 else "Moderate" if o["dark_frac"] < 0.5 else "Poor"
    else: lighting = NA
    if osm: road = "Good" if o["poor_footpath_frac"] < 0.15 else "Moderate" if o["poor_footpath_frac"] < 0.4 else "Poor"
    elif rec_cov: road = "Good"
    else: road = NA
    if counts["surface"] and road == "Good": road = "Moderate"
    accident = ("Low" if counts["accident"] == 0 else "Moderate" if feats["accident_per_km"] < 1.2 else "High") if acc_known else NA
    out.update({"insufficient": False, "features": {k: round(float(v), 2) for k, v in feats.items()}, "lighting": lighting, "road": road,
                "accident_risk": accident, "hazards_total": sum(counts.values()) + pend_near, "public_reports": user_near + pend_near,
                "road_summary": road_summary(osm)})
    R, add = [], lambda t, x: R.append({"type": t, "text": x})
    if osm is None:
        add("warn", "OpenStreetMap road data was unavailable, so this score uses hazard records only")
    else:
        if osm["lit_coverage"] >= 0.15:
            add("good" if o["dark_frac"] < 0.2 else "warn" if o["dark_frac"] < 0.5 else "bad",
                f"Lighting: {pct(osm['lit_yes_frac'])} of the route is mapped lit or near street lamps, {pct(osm['unlit_frac'])} mapped unlit")
        else:
            add("warn", "Lighting data is sparse on OpenStreetMap for this route; lighting is only roughly estimated")
        add("good" if o["poor_footpath_frac"] < 0.15 else "warn" if o["poor_footpath_frac"] < 0.4 else "bad",
            f"Footpaths: {pct(osm['no_footpath_frac'])} of the route is on roads with no mapped footpath" + (f", {pct(osm['bad_surface_frac'])} has a poor surface" if osm["bad_surface_frac"] >= 0.05 else ""))
        add("good" if o["busy_frac"] < 0.2 else "warn" if o["busy_frac"] < 0.5 else "bad", f"Traffic exposure: {pct(o['busy_frac'])} of the route is on main roads")
    if acc_known:
        add("good" if counts["accident"] == 0 else "bad", f"{counts['accident']} accident-prone location(s) near this route" if counts["accident"] else "No accident-prone locations on record near this route")
    else:
        add("warn", "No accident data is available for this area, so accident risk is not scored")
    if counts["light"] + counts["surface"] + counts["other"]:
        add("warn", f"{counts['light']} lighting, {counts['surface']} footpath/pothole and {counts['other']} other hazard record(s) near this route")
    if pend_near:
        add("warn", f"{pend_near} unverified public report(s) nearby (shown, not used in the score)")
    if night:
        add("warn", "Night-time walking selected: lighting and accident factors weigh more")
    out["reasons"] = R
    return out
