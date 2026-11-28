-- Same tables and constraints as the Django models, for Cloudflare D1 (SQLite).
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin', 'auditor', 'technician')),
  is_active INTEGER NOT NULL DEFAULT 1,
  date_joined TEXT NOT NULL,
  last_login TEXT
);

-- One token per user, reused across logins, as DRF's authtoken does.
CREATE TABLE tokens (
  key TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL
);

CREATE TABLE pallets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pallet_number TEXT NOT NULL,
  barcode TEXT NOT NULL,
  product_name TEXT NOT NULL,
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  location TEXT NOT NULL CHECK (location <> 'A1'),
  status TEXT NOT NULL DEFAULT 'stored' CHECK (status IN ('stored', 'unloaded')),
  loaded_at TEXT NOT NULL,
  unloaded_at TEXT,
  loaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  unloaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX one_pallet_per_location ON pallets(location) WHERE status = 'stored';
CREATE UNIQUE INDEX unique_stored_pallet_number ON pallets(pallet_number) WHERE status = 'stored';
CREATE UNIQUE INDEX unique_stored_barcode ON pallets(barcode) WHERE status = 'stored';
CREATE INDEX pallets_loaded_at ON pallets(loaded_at);

CREATE TABLE operations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('load', 'unload')),
  pallet_id INTEGER NOT NULL REFERENCES pallets(id),
  location TEXT NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX operations_created_at ON operations(created_at);

CREATE TABLE shuttles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  identifier TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'idle' CHECK (status IN ('idle', 'busy', 'charging', 'fault')),
  battery_percent INTEGER NOT NULL CHECK (battery_percent BETWEEN 0 AND 100),
  updated_at TEXT NOT NULL
);

-- Login attempts per client IP, for the rate limit.
CREATE TABLE login_attempts (ip TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX login_attempts_ip_at ON login_attempts(ip, at);
