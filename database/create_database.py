"""SQLite layer. initialize_database() also migrates databases created by older versions."""
import sqlite3

import config

DB_PATH = config.DB_PATH  # tests may monkeypatch this

REPORT_COLUMNS = {
    "photo_path": "TEXT NOT NULL DEFAULT ''",
    "photo_hash": "TEXT",
    "latitude": "REAL NOT NULL DEFAULT 0",
    "longitude": "REAL NOT NULL DEFAULT 0",
    "severity": "TEXT NOT NULL DEFAULT 'Low'",
    "description": "TEXT",
    "landmark": "TEXT",
    "timestamp": "TEXT NOT NULL DEFAULT ''",
    "ai_prediction": "TEXT",
    "ai_confidence": "REAL",
    "ai_backend": "TEXT",
    "report_status": "TEXT NOT NULL DEFAULT 'Needs Review'",
    "review_note": "TEXT",
    "duplicate_of": "INTEGER",
    "hotspot_id": "INTEGER",
    "rainfall_mm": "REAL",
    "rainfall_source": "TEXT",
    "hazard_score": "REAL",
    "alert_sent": "INTEGER DEFAULT 0",
    "is_demo": "INTEGER DEFAULT 0",
}
STATUSES = {"Verified", "Needs Review", "Rejected", "Duplicate"}
_READY = set()  # database files already initialised in this process


def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_database(force=False):
    """Create/upgrade the schema. Cheap no-op after the first call (v1 re-ran DDL and committed on every query,
    which wastes time and invites 'database is locked' errors when several people use the app)."""
    key = str(DB_PATH)
    if not force and key in _READY and DB_PATH.exists():
        return
    conn = get_connection()
    try:
        try:
            conn.execute("PRAGMA journal_mode=WAL")  # readers no longer block the writer
        except sqlite3.DatabaseError:
            pass
        conn.execute(
            """CREATE TABLE IF NOT EXISTS flood_reports (
                report_id INTEGER PRIMARY KEY AUTOINCREMENT,
                photo_path TEXT NOT NULL DEFAULT '',
                latitude REAL NOT NULL DEFAULT 0,
                longitude REAL NOT NULL DEFAULT 0,
                severity TEXT NOT NULL DEFAULT 'Low' CHECK(severity IN ('Low','Medium','High')),
                timestamp TEXT NOT NULL DEFAULT ''
            )"""
        )
        existing = {r["name"] for r in conn.execute("PRAGMA table_info(flood_reports)")}
        for name, ddl in REPORT_COLUMNS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE flood_reports ADD COLUMN {name} {ddl}")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS alert_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hotspot_key INTEGER NOT NULL,
                level TEXT NOT NULL,
                channel TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                ok INTEGER NOT NULL,
                message TEXT
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reports_status ON flood_reports(report_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reports_time ON flood_reports(timestamp)")
        conn.commit()
        _READY.add(key)
    finally:
        conn.close()


def _rows(sql, params=()):
    initialize_database()
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _exec(sql, params=()):
    initialize_database()
    conn = get_connection()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur
    finally:
        conn.close()


# ---------------------------------------------------------------- reports
INSERT_FIELDS = [
    "photo_path", "photo_hash", "latitude", "longitude", "severity", "description", "landmark",
    "timestamp", "ai_prediction", "ai_confidence", "ai_backend", "report_status", "review_note",
    "duplicate_of", "rainfall_mm", "rainfall_source", "is_demo",
]


def insert_report(report):
    initialize_database()
    values = [report.get(f) for f in INSERT_FIELDS]
    conn = get_connection()
    try:
        cur = conn.execute(
            f"INSERT INTO flood_reports ({','.join(INSERT_FIELDS)}) VALUES ({','.join('?' * len(INSERT_FIELDS))})",
            values,
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def fetch_reports(status=None, statuses=None, since_iso=None, limit=None):
    where, params = [], []
    if status:
        where.append("report_status=?")
        params.append(status)
    if statuses:
        where.append(f"report_status IN ({','.join('?' * len(statuses))})")
        params.extend(statuses)
    if since_iso:
        where.append("timestamp>=?")
        params.append(since_iso)
    sql = "SELECT * FROM flood_reports"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY timestamp DESC, report_id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return _rows(sql, params)


def get_report(report_id):
    rows = _rows("SELECT * FROM flood_reports WHERE report_id=?", (report_id,))
    return rows[0] if rows else None


def count_by_status():
    out = {s: 0 for s in STATUSES}
    for r in _rows("SELECT report_status AS s, COUNT(*) AS n FROM flood_reports GROUP BY report_status"):
        out[r["s"]] = r["n"]
    return out


def count_demo():
    return _rows("SELECT COUNT(*) AS n FROM flood_reports WHERE is_demo=1")[0]["n"]


def update_report_status(report_id, status, note=None, duplicate_of=None):
    if status not in STATUSES:
        raise ValueError("Invalid report status")
    _exec(
        "UPDATE flood_reports SET report_status=?, review_note=COALESCE(?, review_note), duplicate_of=? WHERE report_id=?",
        (status, note, duplicate_of if status == "Duplicate" else None, report_id),
    )


def set_rainfall(report_id, rainfall_mm, source="manual"):
    _exec("UPDATE flood_reports SET rainfall_mm=?, rainfall_source=? WHERE report_id=?",
          (rainfall_mm, source, report_id))


def delete_report(report_id):
    """Delete a report; returns its photo_path so the caller can remove the file."""
    rep = get_report(report_id)
    _exec("DELETE FROM flood_reports WHERE report_id=?", (report_id,))
    _exec("UPDATE flood_reports SET duplicate_of=NULL WHERE duplicate_of=?", (report_id,))
    return rep["photo_path"] if rep else None


def delete_demo_reports():
    paths = [r["photo_path"] for r in _rows("SELECT photo_path FROM flood_reports WHERE is_demo=1")]
    _exec("DELETE FROM flood_reports WHERE is_demo=1")
    _exec("DELETE FROM alert_log")
    return paths


def apply_analysis(rows):
    """rows: (report_id, hotspot_id, hazard_score, alert_flag). Resets everything else first."""
    initialize_database()
    conn = get_connection()
    try:
        conn.execute("UPDATE flood_reports SET hotspot_id=NULL, hazard_score=NULL")
        conn.executemany(
            "UPDATE flood_reports SET hotspot_id=?, hazard_score=?, alert_sent=MAX(COALESCE(alert_sent,0), ?) WHERE report_id=?",
            [(h, s, a, rid) for rid, h, s, a in rows],
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- alert log
def log_alert(hotspot_key, level, channel, ok, message, sent_at):
    _exec("INSERT INTO alert_log (hotspot_key, level, channel, sent_at, ok, message) VALUES (?,?,?,?,?,?)",
          (hotspot_key, level, channel, sent_at, int(ok), message))


def alert_already_sent(hotspot_key, level, channel):
    rows = _rows("SELECT 1 FROM alert_log WHERE hotspot_key=? AND level=? AND channel=? AND ok=1 LIMIT 1",
                 (hotspot_key, level, channel))
    return bool(rows)


def recent_alert_log(limit=20):
    return _rows("SELECT * FROM alert_log ORDER BY id DESC LIMIT ?", (limit,))
