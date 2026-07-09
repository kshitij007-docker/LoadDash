import sqlite3
import os

# --- CONFIG: Same BASE_DIR pattern as all other scripts ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "jenkins_load.db")

print(f"📂 Initialising DB at: {DB_PATH}")

conn   = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

# ── Create main table ──
# NOTE:
#   build_number → INTEGER (not TEXT) so MAX() sorts numerically
#   total_succ / total_fail → stored separately for clean/error filtering
cursor.execute("""
    CREATE TABLE IF NOT EXISTS load_summary (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        job_name         TEXT    NOT NULL,
        build_number     INTEGER NOT NULL,
        build_status     TEXT    DEFAULT 'UNKNOWN',
        concurrency      INTEGER DEFAULT 0,
        avg_rt           REAL    DEFAULT 0,
        p95              REAL    DEFAULT 0,
        throughput       REAL    DEFAULT 0,
        error_percentage REAL    DEFAULT 0,
        total_requests   INTEGER DEFAULT 0,
        total_succ       INTEGER DEFAULT 0,
        total_fail       INTEGER DEFAULT 0,
        created_at       TEXT    NOT NULL
    )
""")

# ── Indexes for the queries used by the API ──
# These make MAX(build_number) GROUP BY job_name fast even with many rows
# Migrate existing DBs that predate build_status column
try:
    cursor.execute("ALTER TABLE load_summary ADD COLUMN build_status TEXT DEFAULT 'UNKNOWN'")
except Exception:
    pass  # Already exists

cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_job_build
    ON load_summary (job_name, build_number)
""")

cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_job_concurrency
    ON load_summary (job_name, concurrency)
""")

cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_error_pct
    ON load_summary (error_percentage)
""")

# ── Create label_detail table ──
# Stores per-transaction breakdown from raw JMeter CSV.
# Populated by Load_JenkinsClaude.py when $3 raw CSV is passed to run.sh.
# One row per label per build — queried by /api/job-labels/<job>/<build>
cursor.execute("""
    CREATE TABLE IF NOT EXISTS label_detail (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        job_name         TEXT    NOT NULL,
        build_number     INTEGER NOT NULL,
        label_name       TEXT    NOT NULL,
        total_requests   INTEGER DEFAULT 0,
        total_succ       INTEGER DEFAULT 0,
        total_fail       INTEGER DEFAULT 0,
        error_percentage REAL    DEFAULT 0,
        avg_rt           REAL    DEFAULT 0,   -- success requests only
        p90              REAL    DEFAULT 0,   -- all requests (worst-case)
        p95              REAL    DEFAULT 0,   -- all requests (worst-case)
        response_codes   TEXT,               -- JSON: {"200": 95, "500": 5}
        sample_errors    TEXT,               -- up to 3 failure messages
        max_threads      INTEGER DEFAULT 0,
        created_at       TEXT    NOT NULL
    )
""")

cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_label_job_build
    ON label_detail (job_name, build_number)
""")

# Index for quickly finding failing labels across all jobs
cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_label_error
    ON label_detail (error_percentage)
""")

conn.commit()

# ── Verify ──
cursor.execute("PRAGMA table_info(load_summary)")
cols = cursor.fetchall()
print("\n✅ Table 'load_summary' ready. Columns:")
for col in cols:
    print(f"   {col[1]:<20} {col[2]}")

cursor.execute("SELECT COUNT(*) FROM load_summary")
print(f"\n📊 load_summary rows: {cursor.fetchone()[0]}")

cursor.execute("PRAGMA table_info(label_detail)")
cols = cursor.fetchall()
print("\n✅ Table 'label_detail' ready. Columns:")
for col in cols:
    print(f"   {col[1]:<20} {col[2]}")

cursor.execute("SELECT COUNT(*) FROM label_detail")
print(f"\n📊 label_detail rows : {cursor.fetchone()[0]}")

conn.close()
print("\n✅ Database initialised successfully.")
