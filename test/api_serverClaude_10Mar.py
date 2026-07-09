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
# ENDPOINT 1 — Most Recent Successful Run per Job
#
# "Successful" = error_percentage is 0 OR below the threshold.
# Falls back to latest run if no clean run exists for a job.
#
# Used by: Dashboard default view (Test Manager's primary ask)
# ============================================================
@app.route("/api/load-summary")
def get_load_summary():
    """
    Returns the most recent build per job.
    Uses CAST(build_number AS INTEGER) so MAX() sorts numerically,
    fixing the TEXT lexicographic bug (e.g. '9' > '10').

    Optional query param:
      ?only_success=true  → only return jobs where total_fail = 0
                            (uses total_fail not error_percentage to avoid
                             rounding edge cases where 0.004% rounds to 0.00)
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    only_success = request.args.get("only_success", "false").lower() == "true"
    cursor = conn.cursor()

    if only_success:
        # Filter by Jenkins build_status = SUCCESS (Finished: SUCCESS in console)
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
# ENDPOINT 2 — Failed Jobs (latest build has at least one failed request)
#
# Returns the most recent build per job where total_fail > 0.
# Used by: Dashboard "Failed Jobs" tab
# ============================================================
@app.route("/api/load-summary/failed")
def get_failed_jobs():
    """
    Returns the most recent build per job where total_fail > 0.
    Uses total_fail (not error_percentage) for exact checking —
    avoids floating point rounding where 1 failure in 10000 requests
    rounds to 0.00% and gets incorrectly shown as passing.

    Results ordered by error_percentage descending so worst jobs
    appear at the top — most useful view for the Test Manager.
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    cursor = conn.cursor()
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
    Aggregated stats across the latest build of every job.
    Powers the top stat cards on the dashboard.
    """
    conn = get_db_connection()
    if not conn:
        return db_not_found_response()

    cursor = conn.cursor()
    cursor.execute("""
        SELECT
            COUNT(*)                        AS total_jobs,
            ROUND(AVG(error_percentage), 2) AS avg_error_rate,
            SUM(total_requests)             AS total_requests,
            SUM(CASE WHEN error_percentage > 0 THEN 1 ELSE 0 END) AS jobs_with_errors,
            ROUND(AVG(avg_rt), 2)           AS avg_response_time,
            MAX(concurrency)                AS max_concurrency
        FROM load_summary
        WHERE CAST(build_number AS INTEGER) = (
            SELECT MAX(CAST(build_number AS INTEGER))
            FROM load_summary AS inner_ls
            WHERE inner_ls.job_name = load_summary.job_name
        )
    """)

    row = cursor.fetchone()
    conn.close()
    return jsonify(dict(row) if row else {})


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
    print("   GET /api/load-summary?only_success=true       → Success   — latest build where total_fail = 0")
    print("   GET /api/load-summary/failed                  → Failed    — latest build where total_fail > 0")
    print("   GET /api/load-summary/highest-concurrency     → Peak Load — highest concurrency per job")
    print("   GET /api/stats                                → Aggregate stat cards")
    print("   GET /api/job-history/<job_name>               → All builds for one job")
    print("   GET /api/job-labels/<job_name>/<build_number> → Per-label breakdown for a build")
    print("   GET /api/job-labels/<job_name>/latest         → Per-label breakdown (latest build)")
    app.run(host="0.0.0.0", port=5050, debug=False)
