import sys
import os
import sqlite3
import json
from datetime import datetime
import csv
from collections import defaultdict

# --- CONFIG: Use relative path so it always matches the API Server ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "jenkins_load.db")


# =========================================================
# PARSER 1: perf_result.csv  (Taurus aggregated — tab delimited)
# Produces one job-level summary row → load_summary table
# =========================================================
def extract_load_summary(csv_path):
    """
    Parses Taurus perf_result.csv (tab-delimited, 1 row per label).
    Aggregates all labels into a single job-level summary.

    Metrics:
      - concurrency   : last seen value (Taurus reports per row)
      - avg_rt        : weighted average RT across SUCCESSFUL requests only
                        (failed requests — often timeouts at 30000ms+ — are
                         excluded so the average reflects real app performance)
      - p95           : MAX p95 across all labels (worst-case SLA view)
      - throughput    : SUM of throughput across all labels (total RPS)
      - error_pct     : (total_fail / total_requests) * 100
      - total_requests: succ + fail across all labels
    """
    total_succ        = 0
    total_fail        = 0
    total_throughput  = 0.0
    total_weighted_rt = 0.0  # weighted by succ only
    total_requests    = 0
    concurrency       = 0
    p95_max           = 0.0

    with open(csv_path, newline='', encoding='latin-1') as f:
        first_line = f.readline()
        f.seek(0)
        delimiter = ',' if ',' in first_line else '\t'
        reader = csv.DictReader(f, delimiter=delimiter)
        for row in reader:
            succ        = int(float(row.get("succ", 0)))
            fail        = int(float(row.get("fail", 0)))
            avg_rt      = float(row.get("avg_rt", 0))
            throughput  = float(row.get("throughput", 0))
            concurrency = int(float(row.get("concurrency", 0)))
            p95         = float(row.get("perc_95.0", 0))

            total_succ        += succ
            total_fail        += fail
            total_throughput  += throughput
            # Weight RT by successful requests only — excludes timeout spikes
            # from failed requests which would inflate the average
            total_weighted_rt += avg_rt * succ
            total_requests    += (succ + fail)

            if p95 > p95_max:
                p95_max = p95

    error_percentage  = 0.0
    avg_response_time = 0.0

    if total_requests > 0:
        error_percentage = (total_fail / total_requests) * 100

    # Denominator is total_succ — avg RT only counts successful requests
    if total_succ > 0:
        avg_response_time = total_weighted_rt / total_succ

    return {
        "concurrency"     : concurrency,
        "avg_rt"          : round(avg_response_time, 2),
        "p95"             : round(p95_max, 2),
        "throughput"      : round(total_throughput, 2),
        "error_percentage": round(error_percentage, 2),
        "total_requests"  : total_requests,
        "total_succ"      : total_succ,
        "total_fail"      : total_fail,
    }


# =========================================================
# PARSER 2: <raw_jmeter>.csv  (JMeter raw — comma delimited)
# Produces one row per label/transaction → label_detail table
#
# Columns used from the raw file:
#   label          — transaction name (Login, Checkout etc.)
#   elapsed        — response time in ms for this single request
#   responseCode   — HTTP status code (200, 302, 404, 500 ...)
#   success        — TRUE / FALSE (JMeter's own verdict)
#   failureMessage — why it failed (empty if success)
#   allThreads     — concurrent users at time of this request
# =========================================================
def extract_label_details(raw_csv_path):
    """
    Reads the raw JMeter results CSV (1 row per request).
    Groups by label and computes per-label metrics:
      - total_requests, total_succ, total_fail
      - error_percentage
      - avg_rt, p90, p95  (computed from raw elapsed values)
      - response_codes     (JSON dict: {"200": 95, "500": 5})
      - sample_errors      (up to 3 unique failure messages)
      - max_threads        (peak concurrent users seen for this label)
    """
    # label → aggregation bucket
    buckets = defaultdict(lambda: {
        "succ_elapsed"  : [],   # elapsed times for SUCCESSFUL requests only
        "fail_elapsed"  : [],   # elapsed times for FAILED requests (for p90/p95 context)
        "total_succ"    : 0,
        "total_fail"    : 0,
        "response_codes": defaultdict(int),
        "failure_msgs"  : set(),
        "max_threads"   : 0,
    })

    with open(raw_csv_path, newline='', encoding='latin-1') as f:
        reader = csv.DictReader(f)    # comma-delimited (JMeter default)
        for row in reader:
            label    = row.get("label", "Unknown").strip()
            elapsed  = row.get("elapsed", "0").strip()
            rc       = row.get("responseCode", "").strip()
            success  = row.get("success", "TRUE").strip().upper()
            fail_msg = row.get("failureMessage", "").strip()
            threads  = row.get("allThreads", "0").strip()

            try:
                elapsed_ms = float(elapsed)
            except ValueError:
                elapsed_ms = 0.0

            try:
                thread_count = int(threads)
            except ValueError:
                thread_count = 0

            b = buckets[label]

            if success == "TRUE":
                b["total_succ"] += 1
                b["succ_elapsed"].append(elapsed_ms)   # only success → avg_rt
            else:
                b["total_fail"] += 1
                b["fail_elapsed"].append(elapsed_ms)   # failures tracked separately
                if fail_msg:
                    b["failure_msgs"].add(fail_msg)

            if rc:
                b["response_codes"][rc] += 1

            if thread_count > b["max_threads"]:
                b["max_threads"] = thread_count

    # Build output — one dict per label
    label_rows = []
    for label, b in buckets.items():
        # avg_rt  → from successful requests only (no timeout inflation)
        # p90/p95 → from ALL requests (success + fail) for worst-case SLA view
        succ_elapsed = sorted(b["succ_elapsed"])
        all_elapsed  = sorted(b["succ_elapsed"] + b["fail_elapsed"])
        total_requests = b["total_succ"] + b["total_fail"]

        avg_rt = round(sum(succ_elapsed) / len(succ_elapsed), 2) if succ_elapsed else 0.0

        def percentile(data, pct):
            if not data:
                return 0.0
            idx = max(0, int(len(data) * pct / 100) - 1)
            return round(data[min(idx, len(data) - 1)], 2)

        # p90/p95 use ALL requests — worst-case SLA view includes failures
        p90 = percentile(all_elapsed, 90)
        p95 = percentile(all_elapsed, 95)

        error_pct = round((b["total_fail"] / total_requests) * 100, 2) if total_requests > 0 else 0.0

        # Serialize response codes as JSON string {"200": 95, "500": 5}
        rc_json = json.dumps(dict(b["response_codes"]))

        # Up to 3 unique failure messages joined by pipe
        sample_errors = " | ".join(list(b["failure_msgs"])[:3]) if b["failure_msgs"] else ""

        label_rows.append({
            "label_name"      : label,
            "total_requests"  : total_requests,
            "total_succ"      : b["total_succ"],
            "total_fail"      : b["total_fail"],
            "error_percentage": error_pct,
            "avg_rt"          : avg_rt,
            "p90"             : p90,
            "p95"             : p95,
            "response_codes"  : rc_json,
            "sample_errors"   : sample_errors,
            "max_threads"     : b["max_threads"],
        })

    return label_rows


# =========================================================
# DB WRITER 1: job-level summary → load_summary
# =========================================================
def save_summary_to_db(job_name, build_number, metrics):
    conn   = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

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
    # Add build_status column to existing DBs that predate this field
    try:
        cursor.execute("ALTER TABLE load_summary ADD COLUMN build_status TEXT DEFAULT 'UNKNOWN'")
    except Exception:
        pass  # Column already exists — safe to ignore

    cursor.execute("""
        INSERT INTO load_summary (
            job_name, build_number, build_status, concurrency, avg_rt, p95,
            throughput, error_percentage, total_requests,
            total_succ, total_fail, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        job_name,
        build_number,
        metrics["build_status"],
        metrics["concurrency"],
        metrics["avg_rt"],
        metrics["p95"],
        metrics["throughput"],
        metrics["error_percentage"],
        metrics["total_requests"],
        metrics["total_succ"],
        metrics["total_fail"],
        datetime.now().isoformat()
    ))

    conn.commit()
    conn.close()


# =========================================================
# DB WRITER 2: per-label rows → label_detail
# =========================================================
def save_labels_to_db(job_name, build_number, label_rows):
    conn   = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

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
            avg_rt           REAL    DEFAULT 0,
            p90              REAL    DEFAULT 0,
            p95              REAL    DEFAULT 0,
            response_codes   TEXT,
            sample_errors    TEXT,
            max_threads      INTEGER DEFAULT 0,
            created_at       TEXT    NOT NULL
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_label_job_build
        ON label_detail (job_name, build_number)
    """)

    now = datetime.now().isoformat()
    for lr in label_rows:
        cursor.execute("""
            INSERT INTO label_detail (
                job_name, build_number, label_name,
                total_requests, total_succ, total_fail, error_percentage,
                avg_rt, p90, p95,
                response_codes, sample_errors, max_threads, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job_name,
            build_number,
            lr["label_name"],
            lr["total_requests"],
            lr["total_succ"],
            lr["total_fail"],
            lr["error_percentage"],
            lr["avg_rt"],
            lr["p90"],
            lr["p95"],
            lr["response_codes"],
            lr["sample_errors"],
            lr["max_threads"],
            now
        ))

    conn.commit()
    conn.close()


# =========================================================
# MAIN
# =========================================================
if __name__ == "__main__":

    # ── Validate arguments ──
    # sys.argv[1] = path to perf_result.csv   (required)
    # sys.argv[2] = path to raw JMeter CSV    (optional — passed by run.sh $3)
    if len(sys.argv) < 2:
        print("❌ Usage: python3 Load_JenkinsClaude.py <perf_result.csv> [raw_jmeter.csv]")
        sys.exit(1)

    perf_csv = sys.argv[1]
    raw_csv  = sys.argv[2] if len(sys.argv) >= 3 else None

    if not os.path.exists(perf_csv):
        print(f"❌ perf_result.csv not found: {perf_csv}")
        sys.exit(1)

    if raw_csv and not os.path.exists(raw_csv):
        print(f"⚠️  Raw JMeter CSV not found: {raw_csv}")
        print(f"   Skipping label-level analysis. Only job summary will be stored.")
        raw_csv = None

    # ── Read Jenkins environment variables (set by run.sh) ──
    job_name     = os.getenv("JOB_NAME", "Unknown-Job")
    build_number = int(os.getenv("BUILD_NUMBER", 0))
    node_name    = os.getenv("NODE_NAME", "local")
    # Jenkins sets BUILD_RESULT in post-build steps: SUCCESS / FAILURE / UNSTABLE / ABORTED
    build_status = os.getenv("BUILD_RESULT", "UNKNOWN").upper()

    print(f"📂 Database  : {DB_PATH}")
    print(f"📄 Perf CSV  : {perf_csv}")
    print(f"📄 Raw CSV   : {raw_csv or 'Not provided — label detail skipped'}")
    print(f"🏷️  Job       : {job_name}")
    print(f"🔢 Build     : #{build_number}")
    print(f"🖥️  Node      : {node_name}")

    # ── STEP 1: Parse & store job-level summary ──
    print(f"\n── Parsing perf_result.csv ──")
    metrics = extract_load_summary(perf_csv)

    metrics["build_status"] = build_status
    print(f"   Build Status  : {build_status}")
    print(f"   Concurrency   : {metrics['concurrency']}")
    print(f"   Avg RT        : {metrics['avg_rt']} ms  (success requests only)")
    print(f"   P95           : {metrics['p95']} ms")
    print(f"   Throughput    : {metrics['throughput']} RPS")
    print(f"   Error %       : {metrics['error_percentage']}%")
    print(f"   Total Requests: {metrics['total_requests']} "
          f"(✅ {metrics['total_succ']} / ❌ {metrics['total_fail']})")

    save_summary_to_db(job_name, build_number, metrics)
    print(f"✅ Job summary saved → load_summary")

    # ── STEP 2: Parse & store per-label detail (only if raw CSV provided) ──
    if raw_csv:
        print(f"\n── Parsing raw JMeter CSV ──")
        label_rows = extract_label_details(raw_csv)

        print(f"   Labels found  : {len(label_rows)}")
        for lr in label_rows:
            status = "❌" if lr["total_fail"] > 0 else "✅"
            print(f"   {status} {lr['label_name']:<30} "
                  f"reqs={lr['total_requests']}  "
                  f"err={lr['error_percentage']}%  "
                  f"avg={lr['avg_rt']}ms  "
                  f"p95={lr['p95']}ms  "
                  f"rc={lr['response_codes']}")
            if lr["sample_errors"]:
                print(f"      ⚠️  Errors: {lr['sample_errors']}")

        save_labels_to_db(job_name, build_number, label_rows)
        print(f"✅ Label details saved → label_detail ({len(label_rows)} rows)")
    else:
        print(f"\n⏭️  Skipping label-level analysis (no raw CSV provided)")

    print(f"\n✅ Done: {job_name} | Build #{build_number}")
