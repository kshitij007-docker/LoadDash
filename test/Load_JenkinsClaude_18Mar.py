import sys
import os
import sqlite3
import json
from datetime import datetime
import csv
from collections import defaultdict

# --- CONFIG ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "jenkins_load.db")


# =========================================================
# PARSER 1: perf_result.csv — job-level summary
# Auto-detects comma or tab delimiter.
# avg_rt weighted by successful requests only.
# =========================================================
def extract_load_summary(csv_path):
    total_succ        = 0
    total_fail        = 0
    total_throughput  = 0.0
    total_weighted_rt = 0.0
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
            total_weighted_rt += avg_rt * succ
            total_requests    += (succ + fail)
            if p95 > p95_max:
                p95_max = p95

    error_percentage  = 0.0
    avg_response_time = 0.0
    if total_requests > 0:
        error_percentage = (total_fail / total_requests) * 100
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
# PARSER 1b: perf_result.csv — per-label breakdown
# ALWAYS called — gives transaction data without raw CSV.
# Uses Taurus aggregated columns: avg_rt, perc_90.0,
# perc_95.0, succ, fail, rc_XXX per label row.
# =========================================================
def extract_labels_from_perf(csv_path):
    label_rows = []

    with open(csv_path, newline='', encoding='latin-1') as f:
        first_line = f.readline()
        f.seek(0)
        delimiter = ',' if ',' in first_line else '\t'

        reader = csv.DictReader(f, delimiter=delimiter)
        for row in reader:
            label       = row.get("label", "Unknown").strip()
            succ        = int(float(row.get("succ", 0)))
            fail        = int(float(row.get("fail", 0)))
            avg_rt      = float(row.get("avg_rt", 0))
            p90         = float(row.get("perc_90.0", 0))
            p95         = float(row.get("perc_95.0", 0))
            concurrency = int(float(row.get("concurrency", 0)))

            total_requests = succ + fail
            error_pct = round((fail / total_requests) * 100, 2) if total_requests > 0 else 0.0

            # Reconstruct response codes from rc_XXX columns
            rc_dict = {}
            for key, val in row.items():
                if key.startswith("rc_") and val.strip():
                    try:
                        count = int(float(val.strip()))
                        if count > 0:
                            rc_dict[key[3:]] = count
                    except ValueError:
                        pass

            label_rows.append({
                "label_name"      : label,
                "total_requests"  : total_requests,
                "total_succ"      : succ,
                "total_fail"      : fail,
                "error_percentage": error_pct,
                "avg_rt"          : round(avg_rt, 2),
                "p90"             : round(p90, 2),
                "p95"             : round(p95, 2),
                "response_codes"  : json.dumps(rc_dict),
                "sample_errors"   : "",
                "max_threads"     : concurrency,
            })

    return label_rows


# =========================================================
# PARSER 2: raw JMeter CSV — richer per-label data
# Only used when $3 raw CSV is passed to run.sh.
# Has individual elapsed times → exact p90/p95,
# failure messages, and per-request response codes.
# =========================================================
def extract_label_details(raw_csv_path):
    buckets = defaultdict(lambda: {
        "succ_elapsed"  : [],
        "fail_elapsed"  : [],
        "total_succ"    : 0,
        "total_fail"    : 0,
        "response_codes": defaultdict(int),
        "failure_msgs"  : set(),
        "max_threads"   : 0,
    })

    with open(raw_csv_path, newline='', encoding='latin-1') as f:
        reader = csv.DictReader(f)
        for row in reader:
            label    = row.get("label", "Unknown").strip()
            elapsed  = row.get("elapsed", "0").strip()
            rc       = row.get("responseCode", "").strip()
            success  = row.get("success", "TRUE").strip().upper()
            fail_msg = row.get("failureMessage", "").strip()
            threads  = row.get("allThreads", "0").strip()

            try:    elapsed_ms = float(elapsed)
            except: elapsed_ms = 0.0
            try:    thread_count = int(threads)
            except: thread_count = 0

            b = buckets[label]
            if success == "TRUE":
                b["total_succ"] += 1
                b["succ_elapsed"].append(elapsed_ms)
            else:
                b["total_fail"] += 1
                b["fail_elapsed"].append(elapsed_ms)
                if fail_msg:
                    b["failure_msgs"].add(fail_msg)

            if rc:
                b["response_codes"][rc] += 1
            if thread_count > b["max_threads"]:
                b["max_threads"] = thread_count

    label_rows = []
    for label, b in buckets.items():
        succ_elapsed   = sorted(b["succ_elapsed"])
        all_elapsed    = sorted(b["succ_elapsed"] + b["fail_elapsed"])
        total_requests = b["total_succ"] + b["total_fail"]

        avg_rt = round(sum(succ_elapsed) / len(succ_elapsed), 2) if succ_elapsed else 0.0

        def percentile(data, pct):
            if not data: return 0.0
            idx = max(0, int(len(data) * pct / 100) - 1)
            return round(data[min(idx, len(data) - 1)], 2)

        p90       = percentile(all_elapsed, 90)
        p95       = percentile(all_elapsed, 95)
        error_pct = round((b["total_fail"] / total_requests) * 100, 2) if total_requests > 0 else 0.0
        rc_json   = json.dumps(dict(b["response_codes"]))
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
    # Migrate existing DBs that predate build_status column
    try:
        cursor.execute("ALTER TABLE load_summary ADD COLUMN build_status TEXT DEFAULT 'UNKNOWN'")
    except Exception:
        pass

    cursor.execute("""
        INSERT INTO load_summary (
            job_name, build_number, build_status, concurrency, avg_rt, p95,
            throughput, error_percentage, total_requests,
            total_succ, total_fail, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        job_name, build_number, metrics["build_status"],
        metrics["concurrency"], metrics["avg_rt"], metrics["p95"],
        metrics["throughput"], metrics["error_percentage"],
        metrics["total_requests"], metrics["total_succ"], metrics["total_fail"],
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
                avg_rt, p90, p95, response_codes, sample_errors,
                max_threads, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job_name, build_number, lr["label_name"],
            lr["total_requests"], lr["total_succ"], lr["total_fail"],
            lr["error_percentage"], lr["avg_rt"], lr["p90"], lr["p95"],
            lr["response_codes"], lr["sample_errors"],
            lr["max_threads"], now
        ))
    conn.commit()
    conn.close()


# =========================================================
# MAIN
# =========================================================
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("❌ Usage: python3 Load_JenkinsClaude.py <perf_result.csv> [raw_jmeter.csv]")
        sys.exit(1)

    perf_csv = sys.argv[1]
    raw_csv  = sys.argv[2] if len(sys.argv) >= 3 else None

    if not os.path.exists(perf_csv):
        print(f"❌ perf_result.csv not found: {perf_csv}")
        sys.exit(1)

    if raw_csv and not os.path.exists(raw_csv):
        print(f"⚠️  Raw JMeter CSV not found: {raw_csv} — will fall back to perf_result.csv labels")
        raw_csv = None

    job_name     = os.getenv("JOB_NAME", "Unknown-Job")
    build_number = int(os.getenv("BUILD_NUMBER", 0))
    node_name    = os.getenv("NODE_NAME", "local")
    build_status = os.getenv("BUILD_RESULT", "UNKNOWN").upper()

    print(f"📂 Database  : {DB_PATH}")
    print(f"📄 Perf CSV  : {perf_csv}")
    print(f"📄 Raw CSV   : {raw_csv or 'Not provided — labels extracted from perf_result.csv'}")
    print(f"🏷️  Job       : {job_name}")
    print(f"🔢 Build     : #{build_number}")
    print(f"🖥️  Node      : {node_name}")

    # ── STEP 1: Job-level summary ──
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

    # ── STEP 2: Per-label detail — ALWAYS populated ──
    # Raw JMeter CSV (if passed) → richer data: exact elapsed times + failure messages
    # perf_result.csv fallback   → always available, has avg_rt/p90/p95/rc per label
    if raw_csv:
        print(f"\n── Parsing raw JMeter CSV (rich label detail) ──")
        label_rows = extract_label_details(raw_csv)
        source = "raw JMeter CSV"
    else:
        print(f"\n── Extracting label detail from perf_result.csv ──")
        label_rows = extract_labels_from_perf(perf_csv)
        source = "perf_result.csv"

    print(f"   Source        : {source}")
    print(f"   Labels found  : {len(label_rows)}")
    for lr in label_rows:
        status = "❌" if lr["total_fail"] > 0 else "✅"
        print(f"   {status} {lr['label_name']:<30} "
              f"reqs={lr['total_requests']}  err={lr['error_percentage']}%  "
              f"avg={lr['avg_rt']}ms  p95={lr['p95']}ms")
        if lr.get("sample_errors"):
            print(f"      ⚠️  Errors: {lr['sample_errors']}")

    save_labels_to_db(job_name, build_number, label_rows)
    print(f"✅ Label details saved → label_detail ({len(label_rows)} rows from {source})")
    print(f"\n✅ Done: {job_name} | Build #{build_number}")
