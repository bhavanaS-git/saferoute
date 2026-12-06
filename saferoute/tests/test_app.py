import os, tempfile, importlib, pytest
os.environ["DATABASE_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"] = "admin@test.io", "AdminPass123"
app_mod = importlib.import_module("app")
from services import safety
from ml.risk_model import RiskModel

@pytest.fixture
def c(): return app_mod.app.test_client()

def reg(c, email="a@b.co"):
    return c.post("/api/register", json={"name": "Asha", "email": email, "password": "password1", "confirm": "password1"})

def test_auth_flow(c):
    assert reg(c).status_code == 201
    assert c.get("/api/me").json["user"]["email"] == "a@b.co"
    assert reg(c).status_code == 409
    c.post("/api/logout"); assert c.get("/api/me").json["user"] is None
    assert c.post("/api/login", json={"email": "a@b.co", "password": "bad"}).status_code == 401
    assert c.post("/api/login", json={"email": "a@b.co", "password": "password1"}).status_code == 200

def test_password_mismatch(c):
    r = c.post("/api/register", json={"name": "X Y", "email": "x@y.co", "password": "password1", "confirm": "nope"})
    assert r.status_code == 400

def test_requires_login_and_admin(c):
    assert c.get("/api/hazards").status_code == 401
    reg(c, "u@u.co"); assert c.get("/api/admin/stats").status_code == 403

def test_report_and_verify(c):
    reg(c, "r@r.co")
    r = c.post("/api/reports", data={"category": "pothole", "lat": "12.97", "lng": "77.6", "description": "Big pothole"})
    assert r.status_code == 201 and r.json["report"]["status"] == "pending"
    rid = r.json["report"]["id"]
    assert c.post("/api/reports", data={"category": "pothole", "lat": "28", "lng": "77", "description": "far away"}).status_code == 400
    c.post("/api/logout"); c.post("/api/login", json={"email": "admin@test.io", "password": "AdminPass123"})
    assert c.post(f"/api/admin/reports/{rid}", json={"status": "verified"}).status_code == 200
    assert c.get("/api/admin/stats").json["by_status"]["verified"] == 1

def test_safety_scoring():
    m = RiskModel()
    mix = {"local": .8, "main": .1, "footpaths": .1, "service": 0}
    good = {"dark_frac": .05, "poor_footpath_frac": .05, "busy_frac": .05, "lit_coverage": .9, "lit_yes_frac": .9, "unlit_frac": 0,
            "no_footpath_frac": .05, "bad_surface_frac": 0, "mix": mix, "via": ["A Road"]}
    bad = {**good, "dark_frac": .8, "poor_footpath_frac": .7, "busy_frac": .6, "unlit_frac": .6, "no_footpath_frac": .7}
    route = [(12.970, 77.6), (12.980, 77.6)]
    g = safety.analyze(route, 1100, [], [], 12, m, good); b = safety.analyze(route, 1100, [], [], 22, m, bad)
    assert g["level"] == "green" and b["score"] > g["score"] and g["accident_risk"] == "Insufficient safety data"
    assert "A Road" in g["road_summary"]
    none = safety.analyze(route, 1100, [], [], 12, m, None)
    assert none["insufficient"] and none["score"] is None

def test_osm_profile_offline():
    from services import osm
    route = [(12.970 + i * 0.0005, 77.6) for i in range(10)]
    way = {"type": "way", "tags": {"highway": "primary", "name": "Test Road", "lit": "no"}, "geometry": [{"lat": r[0], "lon": r[1] + 0.00005} for r in route]}
    p = osm.profile(route, [way])
    assert p and p["unlit_frac"] > .9 and p["busy_frac"] > .9 and p["no_footpath_frac"] > .9 and p["via"] == ["Test Road"]
    assert osm.profile(route, None) is None
