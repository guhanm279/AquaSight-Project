
"""SQLite layer. initialize_database() also migrates databases created by older versions."""
import sqlite3

import config
from utils.time_utils import now_utc, to_iso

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
EMAIL_STATUSES = {"Draft", "Sent", "Failed"}
CORRECTION_REQUEST_STATUSES = {"Pending Review", "Approved", "Rejected"}
EMAIL_COLUMNS = {
    "request_type": "TEXT NOT NULL DEFAULT 'manual'",
    "request_status": "TEXT NOT NULL DEFAULT 'Not Required'",
    "request_note": "TEXT",
}
_READY = set()  # database files already initialised in this process


def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_database(force=False):
    """Create/upgrade the schema. Cheap no-op after the first call."""
    key = str(DB_PATH)
    if not force and key in _READY and DB_PATH.exists():
        return

    conn = get_connection()
    try:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass

        conn.execute(
            """CREATE TABLE IF NOT EXISTS flood_reports (
                report_id INTEGER PRIMARY KEY AUTOINCREMENT,
                photo_path TEXT NOT NULL DEFAULT '',
                latitude REAL NOT NULL DEFAULT 0,
                longitude REAL NOT NULL DEFAULT 0,
                severity TEXT NOT NULL DEFAULT 'Low'
                    CHECK(severity IN ('Low','Medium','High')),
                timestamp TEXT NOT NULL DEFAULT ''
            )"""
        )

        existing = {
            r["name"] for r in conn.execute("PRAGMA table_info(flood_reports)")
        }
        for name, ddl in REPORT_COLUMNS.items():
            if name not in existing:
                conn.execute(
                    f"ALTER TABLE flood_reports ADD COLUMN {name} {ddl}"
                )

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

        # Authority email drafts and sending history.
        # Draft creation/editing does not send an email.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS authority_email_log (
                email_id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_id INTEGER NOT NULL,
                recipient TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Draft'
                    CHECK(status IN ('Draft', 'Sent', 'Failed')),
                provider_message_id TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                sent_at TEXT,
                request_type TEXT NOT NULL DEFAULT 'manual',
                request_status TEXT NOT NULL DEFAULT 'Not Required',
                request_note TEXT
            )"""
        )

        existing_email_columns = {
            row["name"] for row in conn.execute(
                "PRAGMA table_info(authority_email_log)"
            )
        }
        for name, ddl in EMAIL_COLUMNS.items():
            if name not in existing_email_columns:
                conn.execute(
                    f"ALTER TABLE authority_email_log ADD COLUMN {name} {ddl}"
                )

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_reports_status "
            "ON flood_reports(report_status)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_reports_time "
            "ON flood_reports(timestamp)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_email_report "
            "ON authority_email_log(report_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_email_status "
            "ON authority_email_log(status)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_email_request_status "
            "ON authority_email_log(request_type, request_status)"
        )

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
    "photo_path", "photo_hash", "latitude", "longitude", "severity",
    "description", "landmark", "timestamp", "ai_prediction",
    "ai_confidence", "ai_backend", "report_status", "review_note",
    "duplicate_of", "rainfall_mm", "rainfall_source", "is_demo",
]


def insert_report(report, correction_request=None):
    initialize_database()
    values = [report.get(f) for f in INSERT_FIELDS]
    request_values = None
    if correction_request:
        recipient = (correction_request.get("recipient") or "").strip()
        subject = (correction_request.get("subject") or "").strip()
        body = (correction_request.get("body") or "").strip()
        created_at = correction_request.get("created_at")
        if not recipient or not subject or not body or not created_at:
            raise ValueError("Correction email request details are incomplete.")
        if recipient != config.CORRECTION_DEPARTMENT_EMAIL:
            raise ValueError("Correction email requests must use the configured department address.")
        request_values = (
            recipient,
            subject,
            body,
            correction_request.get("request_note") or "",
            created_at,
        )
    conn = get_connection()
    try:
        cur = conn.execute(
            f"INSERT INTO flood_reports ({','.join(INSERT_FIELDS)}) "
            f"VALUES ({','.join('?' * len(INSERT_FIELDS))})",
            values,
        )
        report_id = cur.lastrowid
        if request_values:
            conn.execute(
                """INSERT INTO authority_email_log
                   (report_id, recipient, subject, body, status, created_at,
                    updated_at, request_type, request_status, request_note)
                   VALUES (?, ?, ?, ?, 'Draft', ?, ?, 'correction',
                           'Pending Review', ?)""",
                (
                    report_id,
                    request_values[0],
                    request_values[1],
                    request_values[2],
                    request_values[4],
                    request_values[4],
                    request_values[3],
                ),
            )
        conn.commit()
        return report_id
    finally:
        conn.close()


def fetch_reports(status=None, statuses=None, since_iso=None, limit=None):
    where, params = [], []

    if status:
        where.append("report_status=?")
        params.append(status)

    if statuses:
        where.append(
            f"report_status IN ({','.join('?' * len(statuses))})"
        )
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
    rows = _rows(
        "SELECT * FROM flood_reports WHERE report_id=?",
        (report_id,),
    )
    return rows[0] if rows else None


def count_by_status():
    out = {s: 0 for s in STATUSES}
    for r in _rows(
        "SELECT report_status AS s, COUNT(*) AS n "
        "FROM flood_reports GROUP BY report_status"
    ):
        out[r["s"]] = r["n"]
    return out


def count_demo():
    return _rows(
        "SELECT COUNT(*) AS n FROM flood_reports WHERE is_demo=1"
    )[0]["n"]


def update_report_status(report_id, status, note=None, duplicate_of=None):
    if status not in STATUSES:
        raise ValueError("Invalid report status")

    _exec(
        """UPDATE flood_reports
           SET report_status=?,
               review_note=COALESCE(?, review_note),
               duplicate_of=?
           WHERE report_id=?""",
        (
            status,
            note,
            duplicate_of if status == "Duplicate" else None,
            report_id,
        ),
    )


def set_rainfall(report_id, rainfall_mm, source="manual"):
    _exec(
        "UPDATE flood_reports SET rainfall_mm=?, rainfall_source=? "
        "WHERE report_id=?",
        (rainfall_mm, source, report_id),
    )


def delete_report(report_id):
    """Delete a report; returns its photo_path so the caller can remove the file."""
    rep = get_report(report_id)
    _exec("DELETE FROM flood_reports WHERE report_id=?", (report_id,))
    _exec(
        "UPDATE flood_reports SET duplicate_of=NULL WHERE duplicate_of=?",
        (report_id,),
    )
    return rep["photo_path"] if rep else None


def delete_demo_reports():
    paths = [
        r["photo_path"]
        for r in _rows(
            "SELECT photo_path FROM flood_reports WHERE is_demo=1"
        )
    ]
    _exec("DELETE FROM flood_reports WHERE is_demo=1")
    _exec("DELETE FROM alert_log")
    return paths


def apply_analysis(rows):
    """rows: (report_id, hotspot_id, hazard_score, alert_flag)."""
    initialize_database()
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE flood_reports "
            "SET hotspot_id=NULL, hazard_score=NULL"
        )
        conn.executemany(
            """UPDATE flood_reports
               SET hotspot_id=?,
                   hazard_score=?,
                   alert_sent=MAX(COALESCE(alert_sent,0), ?)
               WHERE report_id=?""",
            [(h, s, a, rid) for rid, h, s, a in rows],
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- alert log

def log_alert(hotspot_key, level, channel, ok, message, sent_at):
    _exec(
        """INSERT INTO alert_log
           (hotspot_key, level, channel, sent_at, ok, message)
           VALUES (?,?,?,?,?,?)""",
        (hotspot_key, level, channel, sent_at, int(ok), message),
    )


def alert_already_sent(hotspot_key, level, channel):
    rows = _rows(
        """SELECT 1 FROM alert_log
           WHERE hotspot_key=? AND level=? AND channel=? AND ok=1
           LIMIT 1""",
        (hotspot_key, level, channel),
    )
    return bool(rows)


def recent_alert_log(limit=20):
    return _rows(
        "SELECT * FROM alert_log ORDER BY id DESC LIMIT ?",
        (limit,),
    )


# ---------------------------------------------------------------- authority email log

def create_email_draft(report_id, recipient, subject, body, created_at):
    """Save a new authority email draft. This function never sends email."""
    if not recipient or not recipient.strip():
        raise ValueError("An email recipient is required.")

    if not get_report(report_id):
        raise ValueError(f"Report {report_id} does not exist.")

    cur = _exec(
        """INSERT INTO authority_email_log
           (report_id, recipient, subject, body, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, 'Draft', ?, ?)""",
        (
            report_id,
            recipient.strip(),
            subject or "",
            body or "",
            created_at,
            created_at,
        ),
    )
    return cur.lastrowid


def correction_email_requests(status="Pending Review"):
    """Fetch correction email requests for the admin review queue."""
    if status not in CORRECTION_REQUEST_STATUSES:
        raise ValueError("Invalid correction request status.")
    return _rows(
        """SELECT * FROM authority_email_log
           WHERE request_type='correction' AND request_status=?
           ORDER BY email_id""",
        (status,),
    )


def update_correction_request_status(email_id, status):
    """Approve or reject a correction request; sending remains a separate action."""
    if status not in {"Approved", "Rejected"}:
        raise ValueError("Correction requests can only be approved or rejected.")
    cur = _exec(
        """UPDATE authority_email_log
           SET request_status=?, updated_at=?
           WHERE email_id=? AND request_type='correction'
             AND request_status='Pending Review'""",
        (status, to_iso(now_utc()), email_id),
    )
    if cur.rowcount == 0:
        raise ValueError("Correction request not found or already reviewed.")


def get_email_draft(email_id):
    """Fetch one saved email draft or sending record."""
    rows = _rows(
        "SELECT * FROM authority_email_log WHERE email_id=?",
        (email_id,),
    )
    return rows[0] if rows else None


def update_email_draft(email_id, recipient, subject, body, updated_at):
    """Edit a draft. Sent emails cannot be edited."""
    if not recipient or not recipient.strip():
        raise ValueError("An email recipient is required.")

    cur = _exec(
        """UPDATE authority_email_log
           SET recipient=?, subject=?, body=?, updated_at=?
           WHERE email_id=? AND status='Draft'""",
        (
            recipient.strip(),
            subject or "",
            body or "",
            updated_at,
            email_id,
        ),
    )

    if cur.rowcount == 0:
        raise ValueError(
            "Draft not found or it has already been sent."
        )


def mark_email_sent(email_id, sent_at, provider_message_id=None):
    """Record that the email provider accepted the send request."""
    cur = _exec(
        """UPDATE authority_email_log
           SET status='Sent',
               sent_at=?,
               updated_at=?,
               provider_message_id=?,
               error_message=NULL
           WHERE email_id=? AND status IN ('Draft', 'Failed')""",
        (
            sent_at,
            sent_at,
            provider_message_id,
            email_id,
        ),
    )

    if cur.rowcount == 0:
        raise ValueError(
            "Email record not found or it has already been marked as sent."
        )


def mark_email_failed(email_id, updated_at, error_message):
    """Record a failed send attempt so an admin can review or retry it."""
    cur = _exec(
        """UPDATE authority_email_log
           SET status='Failed',
               updated_at=?,
               error_message=?
           WHERE email_id=? AND status IN ('Draft', 'Failed')""",
        (
            updated_at,
            str(error_message)[:2000],
            email_id,
        ),
    )

    if cur.rowcount == 0:
        raise ValueError(
            "Email record not found or it has already been marked as sent."
        )


def recent_email_log(limit=20):
    """Return recent authority email drafts and sending outcomes."""
    return _rows(
        """SELECT * FROM authority_email_log
           ORDER BY email_id DESC LIMIT ?""",
        (limit,),
    )


def email_log_for_report(report_id):
    """Return the email history associated with one flood report."""
    return _rows(
        """SELECT * FROM authority_email_log
           WHERE report_id=?
           ORDER BY email_id DESC""",
        (report_id,),
    )
