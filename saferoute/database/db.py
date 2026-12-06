import csv, os, sqlite3
from flask import g
from werkzeug.security import generate_password_hash

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def db_path():
    return os.environ.get("DATABASE_PATH") or os.path.join(BASE, "saferoute.db")

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(db_path())
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

def close_db(_e=None):
    d = g.pop("db", None)
    if d is not None:
        d.close()

def query(sql, args=(), one=False):
    rows = get_db().execute(sql, args).fetchall()
    return (rows[0] if rows else None) if one else rows

def execute(sql, args=()):
    d = get_db()
    cur = d.execute(sql, args)
    d.commit()
    return cur.lastrowid

def init_db():
    con = sqlite3.connect(db_path())
    with open(os.path.join(BASE, "database", "schema.sql"), encoding="utf-8") as f:
        con.executescript(f.read())
    if con.execute("SELECT COUNT(*) FROM hazards WHERE source='demo'").fetchone()[0] == 0:
        with open(os.path.join(BASE, "data", "demo_hazards.csv"), encoding="utf-8") as f:
            for r in csv.DictReader(f):
                con.execute("INSERT INTO hazards(category,description,lat,lng,location_name,reported_on,status,source) "
                            "VALUES(?,?,?,?,?,?,'demo','demo')",
                            (r["category"], r["description"], float(r["lat"]), float(r["lng"]), r["location_name"], r["reported_on"]))
    email, pw = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
    if email and pw and not con.execute("SELECT 1 FROM users WHERE email=?", (email.lower(),)).fetchone():
        con.execute("INSERT INTO users(name,email,password_hash,role) VALUES('Administrator',?,?,'admin')",
                    (email.lower(), generate_password_hash(pw)))
    con.commit(); con.close()
