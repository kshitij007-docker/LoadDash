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
generates the dashboard directly by embedding data into the exact template.

---

## Inputs

| File | Required | Description |
|---|---|---|
| `perf_result.csv` | ✅ Yes | Taurus aggregated output — one row per label |
| Raw JMeter CSV | ❌ Optional | Individual request rows — adds failure messages |

Multiple jobs: user uploads multiple CSVs named clearly e.g. JobA_perf_result.csv.
If filenames are ambiguous, ask the user which file belongs to which job.

---

## Output

1. **Chat summary** — key numbers printed in conversation immediately
2. **HTML dashboard file** — self-contained, matches DashJen_03.html exactly

---

## STEP 1 — Parse CSV(s) using bash_tool

Run this Python to parse each perf_result.csv:

```python
import csv, json

def parse_perf_result(filepath, job_name, build_status='UNKNOWN'):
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

            # Response codes from rc_XXX columns
            rc = {}
            for k, v in row.items():
                if k.startswith('rc_') and v.strip():
                    try:
                        c = int(float(v.strip()))
                        if c > 0: rc[k[3:]] = c
                    except ValueError: pass

            if total > 0:
                labels.append({
                    'label_name'      : label,
                    'total_succ'      : succ,
                    'total_fail'      : fail,
                    'total_requests'  : total,
                    'error_percentage': err_pct,
                    'avg_rt'          : round(avg_rt, 2),
                    'p90'             : round(p90, 2),
                    'p95'             : round(p95, 2),
                    'response_codes'  : rc,
                    'sample_errors'   : '',
                    'max_threads'     : conc,
                })

            total_succ += succ; total_fail += fail
            total_requests += total
            total_weighted_rt += avg_rt * succ
            if p95 > p95_max: p95_max = p95
            if conc > concurrency_max: concurrency_max = conc

    avg_rt_job  = round(total_weighted_rt / total_succ, 2) if total_succ > 0 else 0.0
    err_pct_job = round((total_fail / total_requests) * 100, 2) if total_requests > 0 else 0.0

    return {
        'job_name'        : job_name,
        'build_number'    : 1,
        'build_status'    : build_status,
        'concurrency'     : int(concurrency_max),
        'avg_rt'          : avg_rt_job,
        'p95'             : round(p95_max, 2),
        'error_percentage': err_pct_job,
        'total_requests'  : total_requests,
        'total_succ'      : total_succ,
        'total_fail'      : total_fail,
        'created_at'      : __import__('datetime').datetime.now().isoformat(),
        'labels'          : labels,
    }
```

If raw JMeter CSV also uploaded, enrich labels with failure messages:

```python
def enrich_with_raw(labels, raw_filepath):
    from collections import defaultdict
    errors = defaultdict(set)
    with open(raw_filepath, newline='', encoding='latin-1') as f:
        reader = csv.DictReader(f)
        for row in reader:
            label = row.get('label','').strip()
            msg   = row.get('failureMessage','').strip()
            if row.get('success','TRUE').strip().upper() != 'TRUE' and msg:
                errors[label].add(msg)
    err_map = {lbl: ' | '.join(list(msgs)[:3]) for lbl, msgs in errors.items()}
    for lb in labels:
        lb['sample_errors'] = err_map.get(lb['label_name'], '')
    return labels
```

Save parsed data to /home/claude/parsed_jobs.json for use in STEP 3.

---

## STEP 2 — Print chat summary

Print this block in conversation for each job:

```
## Load Test Summary — {job_name}

| Metric | Value |
|---|---|
| Concurrency | {concurrency} users |
| Avg Response Time | {avg_rt} ms |
| P95 Response Time | {p95} ms |
| Error Rate | {error_pct}% |
| Total Requests | {total:,} (✅ {succ:,} / ❌ {fail:,}) |

**Top 3 failing transactions:** (sorted by error% DESC)
**Top 3 slowest transactions:** (sorted by avg_rt DESC)
```

---

## STEP 3 — Generate dashboard HTML

**CRITICAL:** Generate the dashboard by taking the exact template below
and replacing only the two JS data lines. Do NOT change any CSS, HTML
structure, or JS logic. The template is the source of truth.

### What to replace

Find this section near the bottom of the `<script>` block:

```javascript
const API = "http://localhost:5050";
```

Replace with:

```javascript
const API = null; // Static mode — no API
```

Then find `document.addEventListener("DOMContentLoaded", fetchAll);`

Replace with:

```javascript
document.addEventListener("DOMContentLoaded", function() {
    // ── EMBEDDED STATIC DATA ──
    const STATIC_JOBS   = __JOBS_JSON__;
    const STATIC_LABELS = __LABELS_JSON__;

    // Override fetchStats to use embedded data
    window.fetchStats = function() {
        const jobs = STATIC_JOBS;
        document.getElementById("stat-total").textContent   = jobs.length;
        document.getElementById("stat-success").textContent =
            jobs.filter(j => j.build_status === 'SUCCESS').length;

        // Find highest error label across all jobs
        let he = null, sl = null, mf = null;
        for (const job of jobs) {
            const lbls = STATIC_LABELS[job.job_name] || [];
            for (const lb of lbls) {
                if (!he || lb.error_percentage > he.error_percentage)
                    he = { job_name: job.job_name, label_name: lb.label_name,
                           error_percentage: lb.error_percentage };
                if (!sl || lb.avg_rt > sl.avg_rt)
                    sl = { job_name: job.job_name, label_name: lb.label_name,
                           avg_rt: lb.avg_rt };
                if (!mf || lb.total_fail > mf.total_fail)
                    mf = { job_name: job.job_name, label_name: lb.label_name,
                           total_fail: lb.total_fail };
            }
        }
        if (he) {
            document.getElementById("stat-high-err").textContent     = he.error_percentage + "%";
            document.getElementById("stat-high-err-job").textContent = he.job_name;
            document.getElementById("info-high-err").title =
                `Job: ${he.job_name} | Label: ${he.label_name}`;
        }
        if (sl) {
            document.getElementById("stat-slow").textContent     = sl.avg_rt + " ms";
            document.getElementById("stat-slow-job").textContent = sl.job_name;
            document.getElementById("info-slow").title =
                `Job: ${sl.job_name} | Label: ${sl.label_name}`;
        }
        if (mf) {
            document.getElementById("stat-most-fail").textContent     =
                Number(mf.total_fail).toLocaleString() + " fails";
            document.getElementById("stat-most-fail-job").textContent = mf.job_name;
            document.getElementById("info-most-fail").title =
                `Job: ${mf.job_name} | Label: ${mf.label_name}`;
        }
        // Update connection badge to Static mode
        document.getElementById("connectionBadge").innerHTML =
            '<div class="pulse" style="background:var(--accent)"></div>' +
            '<span id="connectionText">Static · No API</span>';
        document.getElementById("lastRefresh").textContent =
            "Generated: " + new Date().toLocaleTimeString();
    };

    // Override fetchTable to use embedded data
    window.fetchTable = function() {
        let rows = [...STATIC_JOBS];
        if (currentView === "clean")  rows = rows.filter(j => j.build_status === 'SUCCESS');
        if (currentView === "failed") rows = rows.filter(j => j.build_status === 'FAILURE');
        if (currentView === "peak")
            rows = [...rows].sort((a,b) => b.concurrency - a.concurrency);
        currentData = rows;
        renderTable(rows);
    };

    // Override loadLabelDetail to use embedded data
    window.loadLabelDetail = function(rowId, jobName, buildNumber) {
        const inner = document.getElementById(`inner-${rowId}`);
        if (inner.dataset.loaded === "1") return;
        inner.dataset.loaded = "1";
        const labels = (STATIC_LABELS[jobName] || []).map(lb => ({
            ...lb,
            response_codes: lb.response_codes || {}
        }));

        if (!labels.length) {
            inner.innerHTML = `
                <div class="detail-header">
                    Transaction Breakdown · <b>${jobName}</b> · Build #${buildNumber}
                </div>
                <div class="no-label-data">No transaction data found for this build.</div>`;
            return;
        }

        const sla = getSLA();
        const slaBreaches = labels.filter(lb =>
            lb.avg_rt > sla.avg_rt || lb.p95 > sla.p95 || lb.error_percentage > sla.error
        );
        const slaPass = slaBreaches.length === 0;

        const slaBreachRows = slaBreaches.map(lb => {
            const reasons = [];
            if (lb.avg_rt           > sla.avg_rt) reasons.push(`Avg RT ${lb.avg_rt}ms &gt; ${sla.avg_rt}ms`);
            if (lb.p95              > sla.p95)    reasons.push(`P95 ${lb.p95}ms &gt; ${sla.p95}ms`);
            if (lb.error_percentage > sla.error)  reasons.push(`Error ${lb.error_percentage}% &gt; ${sla.error}%`);
            return `<div style="display:flex;gap:10px;align-items:baseline;
                        padding:3px 0;border-bottom:1px solid rgba(245,158,11,0.1)">
                <span style="color:var(--warning);min-width:180px;font-weight:600">${lb.label_name}</span>
                <span style="color:#bbb">${reasons.join(' &nbsp;·&nbsp; ')}</span>
            </div>`;
        }).join('');

        const slaBannerHtml = `
            <div style="
                font-family:var(--mono);font-size:0.72rem;
                background:${slaPass?'rgba(16,185,129,0.06)':'rgba(244,63,94,0.06)'};
                border:1px solid ${slaPass?'rgba(16,185,129,0.3)':'rgba(244,63,94,0.3)'};
                border-radius:6px;padding:10px 16px;margin-bottom:10px;">
                <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:${slaPass?'0':'8px'}">
                    <span style="font-size:1.1rem">${slaPass?'✅':'❌'}</span>
                    <span style="font-weight:700;font-size:0.82rem;color:${slaPass?'var(--success)':'var(--danger)'}">
                        JOB SLA: ${slaPass?'PASS':'FAIL'}
                    </span>
                    <span style="color:var(--muted)">|</span>
                    <span style="color:#aaa">Thresholds:</span>
                    <span style="color:var(--accent)">Avg RT ≤ ${sla.avg_rt}ms</span>
                    <span style="color:var(--muted)">·</span>
                    <span style="color:var(--accent)">P95 ≤ ${sla.p95}ms</span>
                    <span style="color:var(--muted)">·</span>
                    <span style="color:var(--accent)">Error ≤ ${sla.error}%</span>
                    ${!slaPass?`<span style="color:var(--muted)">|</span>
                    <span style="color:var(--warning)">
                        ⚠️ ${slaBreaches.length} label${slaBreaches.length!==1?'s':''} breaching SLA
                    </span>`:''}
                </div>
                ${!slaPass ? `<div style="margin-top:4px;padding-top:6px;
                    border-top:1px solid rgba(244,63,94,0.15)">${slaBreachRows}</div>` : ''}
            </div>`;

        const rowsHtml = labels.map(lb => {
            const isFail   = lb.total_fail > 0 || lb.error_percentage > 0;
            const rowClass = isFail ? "lbl-fail" : "lbl-ok";
            const dotClass = isFail ? "dot-fail" : "dot-ok";
            const lblFails = [];
            if (lb.avg_rt           > sla.avg_rt) lblFails.push("Avg RT");
            if (lb.p95              > sla.p95)    lblFails.push("P95");
            if (lb.error_percentage > sla.error)  lblFails.push("Error%");
            const lblSla = lblFails.length === 0
                ? `<span class="sla-pass" style="font-size:0.65rem;padding:2px 7px">✔</span>`
                : `<span class="sla-fail" style="font-size:0.65rem;padding:2px 7px"
                    title="${lblFails.join(', ')} breached">✘ ${lblFails.join(', ')}</span>`;
            const rcHtml = Object.entries(lb.response_codes || {})
                .map(([code, count]) => {
                    const cls = code.startsWith("2") ? "rc-2xx"
                              : code.startsWith("3") ? "rc-3xx"
                              : code.startsWith("4") ? "rc-4xx"
                              : code.startsWith("5") ? "rc-5xx" : "rc-unk";
                    return `<span class="rc-pill ${cls}">${code}:${count}</span>`;
                }).join("") || `<span style="color:var(--muted);font-size:0.68rem">—</span>`;
            const errHtml = lb.sample_errors
                ? `<span class="error-msg" title="${lb.sample_errors}">${lb.sample_errors}</span>`
                : `<span style="color:var(--muted);font-size:0.68rem">—</span>`;
            const lrtClass  = lb.avg_rt < 500 ? "rt-good" : lb.avg_rt < 1500 ? "rt-warn" : "rt-bad";
            const lp95Class = lb.p95    < 800 ? "rt-good" : lb.p95    < 2000 ? "rt-warn" : "rt-bad";
            return `
                <tr class="${rowClass}">
                    <td><div class="lbl-name">
                        <div class="dot ${dotClass}"></div>${lb.label_name}
                    </div></td>
                    <td>${lb.total_requests}</td>
                    <td style="color:var(--success)">${lb.total_succ}</td>
                    <td style="color:${lb.total_fail>0?'var(--danger)':'var(--muted)'}">
                        ${lb.total_fail}</td>
                    <td>${lb.error_percentage > 0
                        ? `<span class="badge badge-danger">${lb.error_percentage}%</span>`
                        : `<span class="badge badge-success">0%</span>`}</td>
                    <td class="${lrtClass}">${lb.avg_rt} ms</td>
                    <td style="color:var(--muted);font-family:var(--mono)">${lb.p90} ms</td>
                    <td class="${lp95Class}">${lb.p95} ms</td>
                    <td><div class="rc-pills">${rcHtml}</div></td>
                    <td>${lblSla}</td>
                    <td>${errHtml}</td>
                </tr>`;
        }).join("");

        inner.innerHTML = `
            <div class="detail-header">
                Transaction Breakdown · <b>${jobName}</b> · Build #${buildNumber}
                &nbsp;·&nbsp; ${labels.length} transaction${labels.length!==1?"s":""}
            </div>
            ${slaBannerHtml}
            <table class="label-table">
                <thead><tr>
                    <th style="width:16%">Transaction / Label</th>
                    <th style="width:7%">Total</th>
                    <th style="width:6%">Pass</th>
                    <th style="width:6%">Fail</th>
                    <th style="width:8%">Error %</th>
                    <th style="width:9%">Avg RT</th>
                    <th style="width:7%">P90</th>
                    <th style="width:7%">P95</th>
                    <th style="width:14%">Response Codes</th>
                    <th style="width:8%">SLA</th>
                    <th style="width:12%">Error Message</th>
                </tr></thead>
                <tbody>${rowsHtml}</tbody>
            </table>`;
    };

    fetchAll();
});
```

### How to apply these replacements in Python

```python
# After reading DashJen_03.html content:
jobs_data   = [...]  # list of job dicts (without labels key)
labels_data = {...}  # dict: job_name -> list of label dicts

jobs_json   = json.dumps(jobs_data)
labels_json = json.dumps(labels_data)

# Build the replacement block
static_block = replacement_js_above
static_block = static_block.replace('__JOBS_JSON__',   jobs_json)
static_block = static_block.replace('__LABELS_JSON__', labels_json)

# Apply to template
content = open('/mnt/user-data/uploads/DashJen_03.html').read()
content = content.replace(
    'const API = "http://localhost:5050";',
    'const API = null; // Static mode'
)
content = content.replace(
    'document.addEventListener("DOMContentLoaded", fetchAll);',
    static_block
)

# Update header subtitle
content = content.replace(
    'Taurus · JMeter · SQLite · Flask API :5050',
    f'Static Dashboard · Generated {datetime.now().strftime("%Y-%m-%d %H:%M")} · No server required'
)
```

---

## STEP 4 — Ask for build status

Before generating HTML ask:
> "What was the Jenkins build status for each job? (SUCCESS / FAILURE / UNKNOWN)"

Default to UNKNOWN if user skips.

---

## STEP 5 — Save and present

```python
job_name_safe = job_name.replace(' ', '_')
output_path = f'/mnt/user-data/outputs/load_dashboard_{job_name_safe}.html'
with open(output_path, 'w', encoding='utf-8') as f:
    f.write(content)
```

Present using present_files tool.

---

## Edge Cases

| Situation | Handling |
|---|---|
| Single CSV, no job name | Use filename stripped of _perf_result and .csv |
| Label with 0 total requests | Skip that label row |
| All requests failed (succ=0) | avg_rt = 0, show 100% error |
| Missing perc_90.0 column | Set p90 = 0 |
| Raw CSV has no failureMessage | Leave sample_errors blank silently |
| Ambiguous delimiter | Auto-detect: comma if comma in first line else tab |
| DashJen_03.html not uploaded | Ask user to upload it — it is the required template |

---

## Quality Checks Before Presenting

- Stat cards show correct values (not --)
- Clicking a job row expands the transaction table
- SLA PASS/FAIL badges appear correctly
- Response code pills are coloured
- Connection badge shows "Static · No API"
