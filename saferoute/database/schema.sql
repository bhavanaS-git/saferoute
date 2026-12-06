CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'pedestrian' CHECK (role IN ('pedestrian','admin')),
  emergency_name TEXT, emergency_phone TEXT,
  reset_token_hash TEXT, reset_expires INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- source 'demo' = bundled demonstration data (status 'demo'); source 'user' = public reports (pending/verified/rejected)
CREATE TABLE IF NOT EXISTS hazards (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category TEXT NOT NULL CHECK (category IN ('accident','poor_lighting','streetlight_failure','damaged_footpath','pothole','unsafe_area','other')),
  description TEXT NOT NULL,
  lat REAL NOT NULL, lng REAL NOT NULL,
  location_name TEXT,
  reported_on TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('demo','pending','verified','rejected')),
  source TEXT NOT NULL CHECK (source IN ('demo','user')),
  photo TEXT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_hazards_status ON hazards(status);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  route_label TEXT, rating INTEGER CHECK (rating BETWEEN 1 AND 5), comment TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
