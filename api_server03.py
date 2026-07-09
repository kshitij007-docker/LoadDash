from flask import Flask, jsonify, request
import sqlite3
import os
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

# --- CONFIG ---
# DB lives in the same folder as this script — consistent with Load_JenkinsGPT.py
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "jenkins_load.db")

print(f"🗄️  API using DB: {DB_PATH}")


# -------------------------
# Helper: DB Connection
# -------------------------
def get_db_connection():
    """
    Returns a sqlite3 connection using the resolved DB_PATH.
    Returns None if the DB file doesn't exist yet.
    """
    if not os.path.exists(DB_PATH):
        print(f"⚠️  DB not found at: {DB_PATH}")
        return None
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# -------------------------
# Helper: Empty response
# -------------------------
def db_not_found_response():
    return jsonify({
        "error": "Database not found. Run init_db.py and trigger at least one Jenkins build."
    }), 503


# ============================================================
# ENDPOINT 1 — Job Summary (All / Success / Failed)
#
# Single endpoint replacing the old split between
# /api/load-summary and /api/load-summary/failed.
#
# Query param:
#   ?filter=all      → latest build per job, regardless of status (default)
#   ?filter=success  → jobs where Jenkins reported Finished: SUCCESS
#   ?filter=failed   → jobs where Jenkins reported Finished: FAILURE
#
# Uses CAST(build_number AS INTEGER) for correct numeric MAX() ordering.
# ============================================================
@app.route("/api/load-summary")
def get_load_summary():
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    f = request.args.get("filter", "all").lower()
    cursor = conn.cursor()

    if f == "success":
        cursor.execute("""
            SELECT *
            FROM load_summary
            WHERE build_status = 'SUCCESS'
              AND CAST(build_number AS INTEGER) = (
                  SELECT MAX(CAST(build_number AS INTEGER))
                  FROM load_summary AS inner_ls
                  WHERE inner_ls.job_name = load_summary.job_name
                    AND inner_ls.build_status = 'SUCCESS'
              )
            ORDER BY job_name
        """)
    elif f == "failed":
        cursor.execute("""
            SELECT *
            FROM load_summary
            WHERE build_status = 'FAILURE'
              AND CAST(build_number AS INTEGER) = (
                  SELECT MAX(CAST(build_number AS INTEGER))
                  FROM load_summary AS inner_ls
                  WHERE inner_ls.job_name = load_summary.job_name
                    AND inner_ls.build_status = 'FAILURE'
              )
            ORDER BY job_name
        """)
    else:
        cursor.execute("""
            SELECT *
            FROM load_summary
            WHERE CAST(build_number AS INTEGER) = (
                SELECT MAX(CAST(build_number AS INTEGER))
                FROM load_summary AS inner_ls
                WHERE inner_ls.job_name = load_summary.job_name
            )
            ORDER BY job_name
        """)

    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])


# ============================================================
# ENDPOINT 3 — Highest Concurrency (Peak Load) Run per Job
#
# Returns the build where each job was tested under the most
# simulated users. Useful to show max capacity results.
#
# Used by: Dashboard "Peak Load" toggle view
# ============================================================
@app.route("/api/load-summary/highest-concurrency")
def get_highest_concurrency():
    """
    Returns the build with the highest concurrency per job.
    If two builds share the same max concurrency, picks the more recent one.
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    cursor = conn.cursor()
    cursor.execute("""
        SELECT *
        FROM load_summary AS ls
        WHERE concurrency = (
            SELECT MAX(concurrency)
            FROM load_summary AS inner_ls
            WHERE inner_ls.job_name = ls.job_name
        )
        AND CAST(build_number AS INTEGER) = (
            SELECT MAX(CAST(build_number AS INTEGER))
            FROM load_summary AS inner_ls2
            WHERE inner_ls2.job_name = ls.job_name
              AND inner_ls2.concurrency = (
                  SELECT MAX(concurrency)
                  FROM load_summary AS inner_ls3
                  WHERE inner_ls3.job_name = ls.job_name
              )
        )
        ORDER BY concurrency DESC, job_name
    """)

    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])


# ============================================================
# ENDPOINT 4 — Summary Stats (for dashboard stat cards)
#
# Returns aggregate numbers across all jobs:
#   total_jobs, avg_error_rate, total_requests, jobs_with_errors
# ============================================================
@app.route("/api/stats")
def get_stats():
    """
    Stats for the dashboard summary cards.

    Returns:
      total_jobs        — distinct jobs tracked
      success_jobs      — latest build per job where build_status = SUCCESS
      highest_error     — job + label with the single highest error_percentage
      slowest_txn       — job + label with the highest avg_rt
      most_failed_txn   — job + label with the highest total_fail count
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    cursor = conn.cursor()
    import json as _json

    # Total distinct jobs
    cursor.execute("SELECT COUNT(DISTINCT job_name) FROM load_summary")
    total_jobs = cursor.fetchone()[0] or 0

    # Success jobs — latest build per job with build_status = SUCCESS
    cursor.execute("""
        SELECT COUNT(*) FROM load_summary
        WHERE build_status = 'SUCCESS'
          AND CAST(build_number AS INTEGER) = (
              SELECT MAX(CAST(build_number AS INTEGER))
              FROM load_summary AS i WHERE i.job_name = load_summary.job_name
          )
    """)
    success_jobs = cursor.fetchone()[0] or 0

    # Highest error rate — from label_detail (per-transaction)
    cursor.execute("""
        SELECT ld.job_name, ld.label_name, ld.error_percentage
        FROM label_detail ld
        JOIN (
            SELECT job_name, MAX(CAST(build_number AS INTEGER)) AS max_build
            FROM label_detail GROUP BY job_name
        ) latest ON ld.job_name = latest.job_name
               AND CAST(ld.build_number AS INTEGER) = latest.max_build
        ORDER BY ld.error_percentage DESC, ld.created_at DESC
        LIMIT 1
    """)
    row = cursor.fetchone()
    highest_error = dict(row) if row else {}

    # Slowest transaction — highest avg_rt in label_detail
    cursor.execute("""
        SELECT ld.job_name, ld.label_name, ld.avg_rt
        FROM label_detail ld
        JOIN (
            SELECT job_name, MAX(CAST(build_number AS INTEGER)) AS max_build
            FROM label_detail GROUP BY job_name
        ) latest ON ld.job_name = latest.job_name
               AND CAST(ld.build_number AS INTEGER) = latest.max_build
        ORDER BY ld.avg_rt DESC, ld.created_at DESC
        LIMIT 1
    """)
    row = cursor.fetchone()
    slowest_txn = dict(row) if row else {}

    # Most failed transaction — highest total_fail count in label_detail
    cursor.execute("""
        SELECT ld.job_name, ld.label_name, ld.total_fail
        FROM label_detail ld
        JOIN (
            SELECT job_name, MAX(CAST(build_number AS INTEGER)) AS max_build
            FROM label_detail GROUP BY job_name
        ) latest ON ld.job_name = latest.job_name
               AND CAST(ld.build_number AS INTEGER) = latest.max_build
        ORDER BY ld.total_fail DESC, ld.created_at DESC
        LIMIT 1
    """)
    row = cursor.fetchone()
    most_failed_txn = dict(row) if row else {}

    conn.close()
    return _json.dumps({
        "total_jobs"      : total_jobs,
        "success_jobs"    : success_jobs,
        "highest_error"   : highest_error,
        "slowest_txn"     : slowest_txn,
        "most_failed_txn" : most_failed_txn,
    }), 200, {"Content-Type": "application/json"}


# ============================================================
# ENDPOINT 5 — Build History for a specific job
#
# Returns all builds for a job in chronological order.
# Used by: Trend/history view when manager clicks a job row.
# ============================================================
@app.route("/api/job-history/<job_name>")
def get_job_history(job_name):
    """
    Returns all stored builds for a given job, ordered oldest → newest.
    Useful for trending avg_rt, error_percentage over time.
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    cursor = conn.cursor()
    cursor.execute("""
        SELECT *
        FROM load_summary
        WHERE job_name = ?
        ORDER BY CAST(build_number AS INTEGER) ASC
    """, (job_name,))

    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])


# ============================================================
# ENDPOINT 6 — Per-Label / Transaction Breakdown for a build
#
# Returns all label_detail rows for a specific job + build.
# Used by: Dashboard expandable row — shows per-transaction
#          health, SLA verdict, response codes, error messages.
#
# Falls back to latest build if build_number = "latest"
# ============================================================
@app.route("/api/job-labels/<job_name>/<build_number>")
def get_job_labels(job_name, build_number):
    """
    Returns per-label breakdown for a given job and build.

    Special value: build_number = "latest"
      → automatically resolves to the most recent build for that job.

    Each row contains:
      label_name, total_requests, total_succ, total_fail,
      error_percentage, avg_rt, p90, p95,
      response_codes (JSON string), sample_errors, max_threads
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    cursor = conn.cursor()

    # Resolve "latest" to the actual max build number for this job
    if build_number == "latest":
        cursor.execute("""
            SELECT MAX(CAST(build_number AS INTEGER))
            FROM label_detail
            WHERE job_name = ?
        """, (job_name,))
        row = cursor.fetchone()
        if not row or row[0] is None:
            conn.close()
            return jsonify([])
        build_number = row[0]

    cursor.execute("""
        SELECT
            label_name,
            total_requests,
            total_succ,
            total_fail,
            error_percentage,
            avg_rt,
            p90,
            p95,
            response_codes,
            sample_errors,
            max_threads,
            created_at
        FROM label_detail
        WHERE job_name    = ?
          AND CAST(build_number AS INTEGER) = CAST(? AS INTEGER)
        ORDER BY
            error_percentage DESC,   -- failing labels float to top
            avg_rt DESC              -- then slowest first
    """, (job_name, build_number))

    rows = cursor.fetchall()
    conn.close()

    result = []
    for row in rows:
        d = dict(row)
        # Parse response_codes JSON string back to dict for the frontend
        try:
            import json
            d["response_codes"] = json.loads(d["response_codes"] or "{}")
        except Exception:
            d["response_codes"] = {}
        result.append(d)

    return jsonify(result)


# ============================================================
# MAIN
# ============================================================
if __name__ == "__main__":
    print("🔥 Jenkins Load API running on port 5050")
    print("   Endpoints:")
    print("   GET /api/load-summary                         → All jobs  — latest build per job")
    print("   GET /api/load-summary?filter=success          → Success   — builds with build_status=SUCCESS")
    print("   GET /api/load-summary?filter=failed           → Failed    — builds with build_status=FAILURE")
    print("   GET /api/load-summary/highest-concurrency     → Peak Load — highest concurrency per job")
    print("   GET /api/stats                                → Aggregate stat cards")
    print("   GET /api/job-history/<job_name>               → All builds for one job")
    print("   GET /api/job-labels/<job_name>/<build_number> → Per-label breakdown for a build")
    print("   GET /api/job-labels/<job_name>/latest         → Per-label breakdown (latest build)")
    app.run(host="0.0.0.0", port=5050, debug=False)
