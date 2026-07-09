---
name: jenkins-load-dashboard
description: >
  Generates a Jenkins load test performance dashboard from uploaded CSV files.
  Use this skill whenever a user uploads a perf_result.csv or raw JMeter CSV
  and wants to analyse load test results, view transaction breakdowns, check
  SLA compliance, or see performance metrics. Also triggers when the user says
  "analyse my load test", "show me performance results", "build a dashboard
  from this CSV", or uploads any file that looks like JMeter/Taurus output.
  Always use this skill for load test CSV analysis — even if the user only
  asks a simple question like "what's the error rate", use this skill to
  produce the full dashboard alongside the answer.
---

# Jenkins Load Dashboard Skill

Produces a self-contained HTML performance dashboard from JMeter/Taurus CSV
output. No Flask, no SQLite, no Jenkins needed — Claude parses the CSV and
generates the dashboard directly.

---

## Inputs

| File | Required | Description |
|---|---|---|
| `perf_result.csv` | ✅ Yes | Taurus aggregated output — one row per label |
| Raw JMeter CSV | ❌ Optional | Individual request rows — adds failure messages |

Multiple jobs can be uploaded at once (one perf_result.csv per job).
Name files clearly: JobA_perf_result.csv, JobB_perf_result.csv.
If filenames are ambiguous, ask the user to clarify which file belongs to which job.

---

## Output

1. **Chat summary** — key numbers visible immediately in conversation
2. **HTML dashboard file** — self-contained, downloadable, no server needed

---

## Step-by-Step Instructions

### STEP 1 — Read and parse the CSV(s)

Use bash_tool to parse each uploaded CSV file.

For perf_result.csv (Taurus aggregated), run this Python:

```python
import csv, json

def parse_perf_result(filepath, job_name):
    labels = []
    total_succ = total_fail = total_requests = 0
    total_weighted_rt = 0.0
    concurrency_max = 0
    p95_max = 0.0

    with open(filepath, newline='', encoding='latin-1') as f:
        first_line = f.readline(); f.seek(0)
        delimiter = ',' if ',' in first_line else '\t'
        reader = csv.DictReader(f, delimiter=delimiter)
        for row in reader:
            succ   = int(float(row.get('succ', 0)))
            fail   = int(float(row.get('fail', 0)))
            avg_rt = float(row.get('avg_rt', 0))
            p90    = float(row.get('perc_90.0', 0))
            p95    = float(row.get('perc_95.0', 0))
            conc   = int(float(row.get('concurrency', 0)))
            label  = row.get('label', 'Unknown').strip()
            total  = succ + fail
            err_pct = round((fail / total) * 100, 2) if total > 0 else 0.0

            rc = {}
            for k, v in row.items():
                if k.startswith('rc_') and v.strip():
                    try:
                        c = int(float(v.strip()))
                        if c > 0: rc[k[3:]] = c
                    except ValueError: pass

            if total > 0:
                labels.append({
                    'label': label, 'succ': succ, 'fail': fail,
                    'total': total, 'error_pct': err_pct,
                    'avg_rt': round(avg_rt, 2),
                    'p90': round(p90, 2), 'p95': round(p95, 2),
                    'rc': rc, 'errors': '', 'concurrency': conc
                })

            total_succ += succ; total_fail += fail
            total_requests += total
            total_weighted_rt += avg_rt * succ
            if p95 > p95_max: p95_max = p95
            if conc > concurrency_max: concurrency_max = conc

    avg_rt_job = round(total_weighted_rt / total_succ, 2) if total_succ > 0 else 0.0
    err_pct_job = round((total_fail / total_requests) * 100, 2) if total_requests > 0 else 0.0

    return {
        'job': job_name, 'concurrency': int(concurrency_max),
        'avg_rt': avg_rt_job, 'p95': round(p95_max, 2),
        'error_pct': err_pct_job, 'total': total_requests,
        'succ': total_succ, 'fail': total_fail,
        'build_status': 'UNKNOWN', 'labels': labels
    }
```

For raw JMeter CSV (optional), extract failure messages per label:

```python
def parse_raw_csv(filepath):
    from collections import defaultdict
    errors = defaultdict(set)
    with open(filepath, newline='', encoding='latin-1') as f:
        reader = csv.DictReader(f)
        for row in reader:
            label = row.get('label','').strip()
            msg   = row.get('failureMessage','').strip()
            if row.get('success','TRUE').strip().upper() != 'TRUE' and msg:
                errors[label].add(msg)
    return {lbl: ' | '.join(list(msgs)[:3]) for lbl, msgs in errors.items()}
```

If raw CSV is present, merge errors into labels:
```python
err_map = parse_raw_csv(raw_csv_path)
for lb in job['labels']:
    lb['errors'] = err_map.get(lb['label'], '')
```

---

### STEP 2 — Print chat summary

After parsing, print this in the conversation before generating HTML:

```
## Load Test Summary — {job_name}

| Metric | Value |
|---|---|
| Concurrency | {concurrency} users |
| Avg Response Time | {avg_rt} ms |
| P95 Response Time | {p95} ms |
| Error Rate | {error_pct}% |
| Total Requests | {total:,} (✅ {succ:,} / ❌ {fail:,}) |

**Top 3 failing transactions:**
- list top 3 labels sorted by error_pct DESC

**Top 3 slowest transactions:**
- list top 3 labels sorted by avg_rt DESC
```

For multiple jobs, print one block per job.

---

### STEP 3 — Generate self-contained HTML dashboard

Generate a single HTML file with all CSS and JS inline.
No external dependencies. All data embedded as a JS object.

Design tokens (dark theme):
```
--bg:      #0d1117
--surface: #161b22
--surface2:#1c2128
--border:  #30363d
--text:    #e6edf3
--muted:   #7d8590
--accent:  #58a6ff
--success: #3fb950
--danger:  #f85149
--warning: #d29922
--mono:    'JetBrains Mono', monospace
```

Dashboard sections:
1. Header — title, generated timestamp
2. Stat cards — Total Jobs | Success Jobs | Highest Error Rate (ⓘ) | Slowest Transaction (ⓘ) | Most Failed Transaction (ⓘ)
3. SLA config bar — editable Avg RT / P95 / Error% thresholds with Apply button
4. Tabs — All Jobs | Success | Failed | Peak Load
5. Job table — Job | Status | Concurrency | Avg RT | P95 | Error% | Total | Pass | Fail | SLA
6. Expandable rows — click job → show JOB SLA card + transaction breakdown table

Embed all data as JS:
```html
<script>
const ALL_JOBS = [ /* parsed job objects with labels array */ ];
const LABELS_MAP = { "JobName": [ /* label objects */ ] };
</script>
```

All rendering done from embedded JS — no API calls.

Key behaviours:
- SLA verdict per row: ✅ PASS / ❌ FAIL computed from thresholds
- JOB SLA card in expanded panel: shows PASS/FAIL + which labels breached + exact metric vs threshold
- Response code pills: green (2xx), cyan (3xx), amber (4xx), red (5xx)
- Tabs filter job rows client-side from embedded data
- Stat card ⓘ icons show Job · Label on hover
- No auto-refresh — static data

---

### STEP 4 — Ask for build status if not obvious

Before generating HTML, ask:
> "What was the Jenkins build status? (SUCCESS / FAILURE / UNKNOWN)"

If user says skip or doesn't know, default to UNKNOWN.

---

### STEP 5 — Save and present

Save to: /mnt/user-data/outputs/load_dashboard_{job_name}.html
Present using present_files tool.

---

## Edge Cases

| Situation | Handling |
|---|---|
| Single CSV, no job name | Use filename as job name (strip _perf_result, .csv) |
| Label with 0 total requests | Skip that label row |
| All requests failed (succ=0) | avg_rt = 0, show 100% error |
| Missing perc_90.0 column | Set p90 = 0 |
| Raw CSV has no failureMessage | Leave errors blank silently |
| Ambiguous delimiter | Auto-detect: comma if ',' in first line, else tab |

---

## Quality Checks Before Presenting

- Total requests = sum of all label totals
- error_pct consistent with fail/total counts
- At least one label row exists per job
- HTML is self-contained (no broken external links)
- SLA logic fires correctly
