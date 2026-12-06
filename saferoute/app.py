import hashlib, os, re, secrets, smtplib, time, uuid
from datetime import date, datetime
from email.message import EmailMessage
from functools import wraps
from dotenv import load_dotenv
load_dotenv()
from flask import Flask, jsonify, render_template, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

from database import db
from ml.risk_model import RiskModel
from services import geo, osm, routing, safety

BASE = os.path.dirname(os.path.abspath(__file__))
UPLOADS = os.environ.get("UPLOAD_DIR") or os.path.join(BASE, "uploads")
os.makedirs(UPLOADS, exist_ok=True)
app = Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32), MAX_CONTENT_LENGTH=5 * 1024 * 1024,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")))
app.teardown_appcontext(db.close_db)
db.init_db()
model = RiskModel()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CATEGORIES = {"accident", "poor_lighting", "streetlight_failure", "damaged_footpath", "pothole", "unsafe_area", "other"}
BBOX = (12.70, 13.25, 77.35, 77.85)

def err(msg, code=400):
    return jsonify(error=msg), code

def me():
    uid = session.get("uid")
    return db.query("SELECT * FROM users WHERE id=?", (uid,), one=True) if uid else None

def pub(u):
    return {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"],
            "emergency_name": u["emergency_name"], "emergency_phone": u["emergency_phone"]}

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        return f(*a, **k) if me() else err("Please log in first.", 401)
    return w

def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        u = me()
        if not u: return err("Please log in first.", 401)
        if u["role"] != "admin": return err("Admin access required.", 403)
        return f(*a, **k)
    return w

@app.get("/")
def index():
    return render_template("index.html")

# ---------- auth ----------
@app.post("/api/register")
def register():
    d = request.get_json(silent=True) or {}
    name, email, pw = (d.get("name") or "").strip(), (d.get("email") or "").strip().lower(), d.get("password") or ""
    if len(name) < 2: return err("Enter your name.")
    if not EMAIL_RE.match(email): return err("Enter a valid email address.")
    if len(pw) < 8: return err("Password must be at least 8 characters.")
    if pw != d.get("confirm"): return err("Passwords do not match.")
    if db.query("SELECT 1 FROM users WHERE email=?", (email,), one=True): return err("An account with this email already exists.", 409)
    uid = db.execute("INSERT INTO users(name,email,password_hash) VALUES(?,?,?)", (name, email, generate_password_hash(pw)))
    session.clear(); session["uid"] = uid
    return jsonify(user=pub(me())), 201

@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    u = db.query("SELECT * FROM users WHERE email=?", ((d.get("email") or "").strip().lower(),), one=True)
    if not u or not check_password_hash(u["password_hash"], d.get("password") or ""):
        return err("Incorrect email or password.", 401)
    session.clear(); session["uid"] = u["id"]
    return jsonify(user=pub(u))

@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)

@app.get("/api/me")
def whoami():
    u = me()
    return jsonify(user=pub(u) if u else None)

@app.put("/api/profile")
@login_required
def profile():
    d, u = request.get_json(silent=True) or {}, me()
    name = (d.get("name") or u["name"]).strip()
    phone = re.sub(r"[^\d+]", "", d.get("emergency_phone") or "")
    if len(name) < 2: return err("Enter your name.")
    db.execute("UPDATE users SET name=?, emergency_name=?, emergency_phone=? WHERE id=?",
               (name, (d.get("emergency_name") or "").strip()[:80], phone[:16], u["id"]))
    return jsonify(user=pub(me()))

def send_mail(to, subject, body):
    host = os.environ.get("SMTP_HOST")
    if not host:
        print(f"\n[SafeRoute DEV] No SMTP configured. Email to {to}: {subject}\n{body}\n")
        return False
    m = EmailMessage(); m["To"], m["Subject"], m["From"] = to, subject, os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")
    m.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587)), timeout=15) as s:
        s.starttls(); s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"]); s.send_message(m)
    return True

@app.post("/api/forgot")
def forgot():
    email = ((request.get_json(silent=True) or {}).get("email") or "").strip().lower()
    u = db.query("SELECT * FROM users WHERE email=?", (email,), one=True)
    if u:
        tok = secrets.token_urlsafe(24)
        db.execute("UPDATE users SET reset_token_hash=?, reset_expires=? WHERE id=?",
                   (hashlib.sha256(tok.encode()).hexdigest(), int(time.time()) + 1800, u["id"]))
        try:
            send_mail(email, "SafeRoute password reset", f"Reset your password (valid 30 min):\n{request.host_url}?reset={tok}")
        except Exception as e:
            print("Mail error:", e)
    return jsonify(message="If that email is registered, a reset link has been sent (in development without SMTP, check the server console).")

@app.post("/api/reset")
def reset():
    d = request.get_json(silent=True) or {}
    h = hashlib.sha256((d.get("token") or "").encode()).hexdigest()
    u = db.query("SELECT * FROM users WHERE reset_token_hash=? AND reset_expires>?", (h, int(time.time())), one=True)
    if not u: return err("This reset link is invalid or has expired.")
    if len(d.get("password") or "") < 8: return err("Password must be at least 8 characters.")
    if d.get("password") != d.get("confirm"): return err("Passwords do not match.")
    db.execute("UPDATE users SET password_hash=?, reset_token_hash=NULL, reset_expires=NULL WHERE id=?",
               (generate_password_hash(d["password"]), u["id"]))
    return jsonify(message="Password updated. You can log in now.")

# ---------- geocoding ----------
@app.get("/api/geocode")
@login_required
def geocode():
    q = (request.args.get("q") or "").strip()
    if len(q) < 3: return jsonify(results=[])
    try: return jsonify(results=geo.search(q))
    except ConnectionError as e: return err(str(e), 502)

@app.get("/api/reverse")
@login_required
def reverse():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        return jsonify(name=geo.reverse(lat, lng) or f"{lat:.5f}, {lng:.5f}")
    except (KeyError, ValueError): return err("lat and lng are required.")
    except ConnectionError: return jsonify(name=f"{request.args['lat']}, {request.args['lng']}")

# ---------- hazards & reports ----------
def hz(r):
    return {"id": r["id"], "category": r["category"], "description": r["description"], "lat": r["lat"], "lng": r["lng"],
            "location_name": r["location_name"], "reported_on": r["reported_on"], "status": r["status"], "source": r["source"],
            "photo": f"/uploads/{r['photo']}" if r["photo"] else None}

@app.get("/api/hazards")
@login_required
def hazards():
    rows = db.query("SELECT * FROM hazards WHERE status!='rejected'")
    return jsonify(hazards=[hz(r) for r in rows])

@app.post("/api/reports")
@login_required
def report():
    f = request.form
    cat = f.get("category")
    try: lat, lng = float(f["lat"]), float(f["lng"])
    except (KeyError, ValueError): return err("Choose a location for the report.")
    if cat not in CATEGORIES: return err("Choose an incident category.")
    if not (BBOX[0] <= lat <= BBOX[1] and BBOX[2] <= lng <= BBOX[3]): return err("Location must be in the Bengaluru area.")
    desc = (f.get("description") or "").strip()
    if len(desc) < 5: return err("Add a short description (at least 5 characters).")
    photo = None
    p = request.files.get("photo")
    if p and p.filename:
        ext = os.path.splitext(p.filename)[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp") or not (p.mimetype or "").startswith("image/"):
            return err("Photo must be a JPG, PNG or WebP image.")
        photo = uuid.uuid4().hex + ext
        p.save(os.path.join(UPLOADS, photo))
    rid = db.execute("INSERT INTO hazards(category,description,lat,lng,location_name,reported_on,status,source,photo,user_id) "
                     "VALUES(?,?,?,?,?,?, 'pending','user',?,?)",
                     (cat, desc[:1000], lat, lng, (f.get("location_name") or "")[:200], date.today().isoformat(), photo, me()["id"]))
    return jsonify(report=hz(db.query("SELECT * FROM hazards WHERE id=?", (rid,), one=True))), 201

@app.get("/uploads/<path:name>")
@login_required
def uploads(name):
    return send_from_directory(UPLOADS, name)

@app.post("/api/feedback")
@login_required
def feedback():
    d = request.get_json(silent=True) or {}
    try: rating = int(d.get("rating"))
    except (TypeError, ValueError): return err("Choose a rating from 1 to 5.")
    if not 1 <= rating <= 5: return err("Choose a rating from 1 to 5.")
    db.execute("INSERT INTO feedback(user_id,route_label,rating,comment) VALUES(?,?,?,?)",
               (me()["id"], str(d.get("route_label") or "")[:40], rating, (d.get("comment") or "")[:1000]))
    return jsonify(message="Thanks for your feedback."), 201

# ---------- routing + AI analysis ----------
@app.post("/api/routes")
@login_required
def routes():
    d = request.get_json(silent=True) or {}
    try:
        s = (float(d["source"]["lat"]), float(d["source"]["lng"])); t = (float(d["destination"]["lat"]), float(d["destination"]["lng"]))
    except (KeyError, TypeError, ValueError): return err("Source and destination coordinates are required.")
    for p in (s, t):
        if not (BBOX[0] <= p[0] <= BBOX[1] and BBOX[2] <= p[1] <= BBOX[3]): return err("Both locations must be inside Bengaluru.")
    if routing.haversine(s, t) < 50: return err("Source and destination are too close together.")
    try: hour = int(d.get("hour", datetime.now().hour)) % 24
    except (TypeError, ValueError): hour = datetime.now().hour
    try: raw = routing.get_alternatives(s, t)
    except routing.RoutingError as e: return err(str(e), 502)
    rows = [dict(r) for r in db.query("SELECT * FROM hazards WHERE status IN ('demo','verified','pending')")]
    scored = [r for r in rows if r["status"] in ("demo", "verified")]
    pending = [r for r in rows if r["status"] == "pending"]
    elements, osm_err = osm.fetch(raw)
    out = []
    for c in raw:
        dist = routing.length(c)
        a = safety.analyze(c, dist, scored, pending, hour, model, osm.profile(c, elements))
        if a["insufficient"] and osm_err:
            a["reasons"][0]["text"] += f" (Reason: {osm_err})"
        a.update(coords=[[round(x, 5), round(y, 5)] for x, y in c], distance_km=round(dist / 1000, 2),
                 duration_min=max(1, round(dist / routing.WALK_MS / 60)))
        out.append(a)
    out.sort(key=lambda r: (r["insufficient"], r["score"] if r["score"] is not None else 0, r["distance_km"]))
    for i, r in enumerate(out):
        r["label"] = "Route " + "ABC"[i]
        r["recommended"] = i == 0 and not r["insufficient"]
    note = None
    if out[0]["recommended"] and len(out) > 1:
        fastest = min(out, key=lambda r: r["distance_km"])
        if fastest is not out[0]:
            note = f"{out[0]['label']} is {round(out[0]['distance_km'] - fastest['distance_km'], 2)} km longer than the shortest route but has the lowest risk score."
    return jsonify(routes=out, recommendation_note=note, meta={
        "data_sources": {"demo_records": len(scored) - sum(r["source"] == "user" for r in scored),
                         "verified_user_reports": sum(r["source"] == "user" for r in scored), "pending_reports_not_scored": len(pending)},
        "model": model.meta, "hour_used": hour, "osm_available": elements is not None, "osm_error": osm_err,
        "disclaimer": "Scores are comparative estimates from OpenStreetMap road attributes, demonstration/verified records and a model trained on synthetic data. They are not a guarantee of safety."})

# ---------- admin ----------
@app.get("/api/admin/stats")
@admin_required
def stats():
    q = lambda s, a=(): [dict(r) for r in db.query(s, a)]
    users = db.query("SELECT COUNT(*) c FROM users", one=True)["c"]
    by_status = {r["status"]: r["c"] for r in q("SELECT status, COUNT(*) c FROM hazards WHERE source='user' GROUP BY status")}
    by_cat = q("SELECT category, COUNT(*) c FROM hazards WHERE source='user' GROUP BY category ORDER BY c DESC")
    areas = q("SELECT ROUND(lat,3) lat, ROUND(lng,3) lng, COUNT(*) c, MAX(location_name) name FROM hazards WHERE source='user' AND status!='rejected' "
              "GROUP BY ROUND(lat,3), ROUND(lng,3) ORDER BY c DESC LIMIT 8")
    acc = q("SELECT id, description, location_name, lat, lng, source, status, reported_on FROM hazards WHERE category='accident' AND status!='rejected' ORDER BY id DESC LIMIT 50")
    fb = db.query("SELECT COUNT(*) n, AVG(rating) a FROM feedback", one=True)
    return jsonify(users=users, reports_total=sum(by_status.values()), by_status=by_status, by_category=by_cat, hot_areas=areas,
                   accidents=acc, demo_records=db.query("SELECT COUNT(*) c FROM hazards WHERE source='demo'", one=True)["c"],
                   feedback={"count": fb["n"], "avg": round(fb["a"], 2) if fb["a"] else None})

@app.get("/api/admin/users")
@admin_required
def admin_users():
    return jsonify(users=[dict(r) for r in db.query("SELECT id,name,email,role,created_at FROM users ORDER BY id DESC")])

@app.get("/api/admin/reports")
@admin_required
def admin_reports():
    rows = db.query("SELECT h.*, u.name uname FROM hazards h LEFT JOIN users u ON u.id=h.user_id WHERE h.source='user' ORDER BY h.id DESC")
    return jsonify(reports=[{**hz(r), "reporter": r["uname"]} for r in rows])

@app.post("/api/admin/reports/<int:rid>")
@admin_required
def admin_set_status(rid):
    st = (request.get_json(silent=True) or {}).get("status")
    if st not in ("verified", "rejected", "pending"): return err("Invalid status.")
    if not db.query("SELECT 1 FROM hazards WHERE id=? AND source='user'", (rid,), one=True): return err("Report not found.", 404)
    db.execute("UPDATE hazards SET status=? WHERE id=?", (st, rid))
    return jsonify(ok=True)

@app.delete("/api/admin/reports/<int:rid>")
@admin_required
def admin_delete(rid):
    db.execute("DELETE FROM hazards WHERE id=? AND source='user'", (rid,))
    return jsonify(ok=True)

@app.errorhandler(413)
def too_big(_e): return err("Photo is too large (max 5 MB).", 413)

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=int(os.environ.get("PORT", 5000)))
