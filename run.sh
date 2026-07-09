#!/bin/bash

# 1. Fix PATH
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

# ---------------------------------------------------------
# SCRIPT LOCATION
# Jenkins copies this .sh to a temp dir at runtime so
# BASH_SOURCE won't point to the real folder.
# Set this to wherever your scripts folder lives.
# When moving to official Jenkins, update this one line.
# ---------------------------------------------------------
SCRIPT_DIR="/Users/kshitij/Desktop/log-triage/jenkins_Load/03/03_06Mar"

# ---------------------------------------------------------
# ARGUMENT PARSING
# Usage: run.sh <job_name> <build_number> [raw_csv_filename]
#
#   $1 = Job name           (e.g. CodeProject)
#   $2 = Build number       (e.g. 42)
#   $3 = Raw CSV filename   (e.g. CodeProject_input.csv) — OPTIONAL
#        Each Jenkins job passes its own raw CSV name here.
#        If not provided, only perf_result.csv is processed.
#        This is fully backward compatible — existing jobs without
#        $3 will still work exactly as before.
# ---------------------------------------------------------

JOB_NAME_VAL="Manual-Job"
BUILD_NUM_VAL="0"
RAW_CSV_NAME=""

# CHECK 1: Command-line arguments
if [ ! -z "$1" ]; then
    JOB_NAME_VAL="$1"
fi

if [ ! -z "$2" ]; then
    BUILD_NUM_VAL="$2"
fi

if [ ! -z "$3" ]; then
    RAW_CSV_NAME="$3"
fi

# CHECK 2: Fall back to Jenkins environment variables if args not provided
if [ "$JOB_NAME_VAL" == "Manual-Job" ] && [ ! -z "$JOB_NAME" ]; then
    JOB_NAME_VAL="$JOB_NAME"
fi

if [ "$BUILD_NUM_VAL" == "0" ] && [ ! -z "$BUILD_NUMBER" ]; then
    BUILD_NUM_VAL="$BUILD_NUMBER"
fi

# BUILD_RESULT — Jenkins sets this automatically in post-build steps
# Values: SUCCESS, FAILURE, UNSTABLE, ABORTED
# If not set (e.g. manual run), default to UNKNOWN
BUILD_RESULT_VAL="${BUILD_RESULT:-UNKNOWN}"

# ---------------------------------------------------------
# EXECUTION
# ---------------------------------------------------------

echo "🔍 Starting Load Analysis"
echo "   ➡️  Job:        $JOB_NAME_VAL"
echo "   ➡️  Build:      #$BUILD_NUM_VAL"
echo "   ➡️  Status:     $BUILD_RESULT_VAL"
echo "   ➡️  Script Dir: $SCRIPT_DIR"

# Export so Python can read them via os.getenv()
export JOB_NAME="$JOB_NAME_VAL"
export BUILD_NUMBER="$BUILD_NUM_VAL"
export BUILD_RESULT="$BUILD_RESULT_VAL"

# perf_result.csv — always in the Jenkins job workspace (pwd)
TARGET_CSV="$(pwd)/perf_result.csv"
echo "   ➡️  Perf CSV:   $TARGET_CSV"

# Validate perf_result.csv exists
if [ ! -f "$TARGET_CSV" ]; then
    echo "❌ perf_result.csv not found at: $TARGET_CSV"
    echo "   Make sure the Taurus/JMeter pre-build step ran successfully."
    exit 1
fi

# Validate Python script exists
PYTHON_SCRIPT="$SCRIPT_DIR/Load_Jenkins03.py"
if [ ! -f "$PYTHON_SCRIPT" ]; then
    echo "❌ Python script not found: $PYTHON_SCRIPT"
    echo "   Check SCRIPT_DIR is set correctly in run.sh"
    exit 1
fi

# ---------------------------------------------------------
# RAW JMETER CSV — optional, enables per-transaction detail
#
# Each Jenkins job passes its own raw CSV name as $3:
#   CodeProject job  → run.sh Load3 42 CodeProject_input.csv
#   PaymentApp job   → run.sh PayApp 7 PaymentApp_input.csv
#
# If $3 is not provided, script runs in summary-only mode.
# ---------------------------------------------------------
if [ ! -z "$RAW_CSV_NAME" ]; then
    RAW_CSV_PATH="$(pwd)/$RAW_CSV_NAME"
    echo "   ➡️  Raw CSV:    $RAW_CSV_PATH"

    if [ ! -f "$RAW_CSV_PATH" ]; then
        echo "⚠️  Raw JMeter CSV not found: $RAW_CSV_PATH"
        echo "   Transaction-level detail will be skipped for this build."
        echo "   Check that '$RAW_CSV_NAME' is generated in the workspace."
        # Run Python with only perf_result.csv — do not fail the build
        python3 "$PYTHON_SCRIPT" "$TARGET_CSV"
    else
        echo "   ➡️  Mode:       Full (job summary + transaction detail)"
        # Run Python with both CSVs
        python3 "$PYTHON_SCRIPT" "$TARGET_CSV" "$RAW_CSV_PATH"
    fi
else
    echo "   ➡️  Raw CSV:    Not provided — transaction detail skipped"
    echo "   ℹ️  To enable:  add raw CSV filename as 3rd arg in Jenkins post-build step"
    echo "                  e.g. run.sh \$JOB_NAME \$BUILD_NUMBER MyApp_input.csv"
    # Run Python with only perf_result.csv
    python3 "$PYTHON_SCRIPT" "$TARGET_CSV"
fi

if [ $? -ne 0 ]; then
    echo "❌ Load Analysis failed"
    exit 1
fi

echo "✅ Load Analysis complete for $JOB_NAME_VAL #$BUILD_NUM_VAL"
