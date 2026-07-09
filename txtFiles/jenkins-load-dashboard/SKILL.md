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
output. No Flask, no SQLite, no Jenkins, no template upload needed.
The dashboard template is embedded in this skill.

---

## Inputs

| File | Required | Description |
|---|---|---|
| `perf_result.csv` | ✅ Yes | Taurus aggregated output — one row per label |
| Raw JMeter CSV | ❌ Optional | Individual request rows — adds failure messages |

Multiple jobs: user uploads multiple CSVs e.g. JobA_perf_result.csv, JobB_perf_result.csv.

---

## Output

1. **Chat summary** — key numbers printed immediately in conversation
2. **HTML dashboard** — self-contained, identical to DashJen_03.html, no server needed

---

## STEP 1 — Parse CSV(s)

Run this exact Python in bash_tool:

```python
import csv, json
from datetime import datetime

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

            rc = {}
            for k, v in row.items():
                if k.startswith('rc_') and v.strip():
                    try:
                        c = int(float(v.strip()))
                        if c > 0: rc[k[3:]] = c
                    except ValueError: pass

            if total > 0:
                labels.append({
                    'label_name': label, 'total_succ': succ, 'total_fail': fail,
                    'total_requests': total, 'error_percentage': err_pct,
                    'avg_rt': round(avg_rt, 2), 'p90': round(p90, 2),
                    'p95': round(p95, 2), 'response_codes': rc,
                    'sample_errors': '', 'max_threads': conc,
                })

            total_succ += succ; total_fail += fail; total_requests += total
            total_weighted_rt += avg_rt * succ
            if p95 > p95_max: p95_max = p95
            if conc > concurrency_max: concurrency_max = conc

    avg_rt_job  = round(total_weighted_rt / total_succ, 2) if total_succ > 0 else 0.0
    err_pct_job = round((total_fail / total_requests) * 100, 2) if total_requests > 0 else 0.0

    return {
        'job_name': job_name, 'build_number': 1, 'build_status': build_status,
        'concurrency': int(concurrency_max), 'avg_rt': avg_rt_job,
        'p95': round(p95_max, 2), 'error_percentage': err_pct_job,
        'total_requests': total_requests, 'total_succ': total_succ,
        'total_fail': total_fail, 'created_at': datetime.now().isoformat(),
        'labels': labels,
    }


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
    err_map = {lb: ' | '.join(list(msgs)[:3]) for lb, msgs in errors.items()}
    for lb in labels:
        lb['sample_errors'] = err_map.get(lb['label_name'], '')
    return labels
```

---

## STEP 2 — Print chat summary

After parsing, print in conversation:

```
## Load Test Summary — {job_name}

| Metric | Value |
|---|---|
| Concurrency | {concurrency} users |
| Avg Response Time | {avg_rt} ms |
| P95 Response Time | {p95} ms |
| Error Rate | {error_pct}% |
| Total Requests | {total:,} (✅ {succ:,} / ❌ {fail:,}) |

Top 3 failing transactions: (by error% DESC)
Top 3 slowest transactions: (by avg_rt DESC)
```

---

## STEP 3 — Build dashboard HTML using embedded template

CRITICAL: Run this exact Python in bash_tool.
Do NOT write HTML manually. Do NOT ask user to upload any template.
The template is embedded in TEMPLATE_PART1, TEMPLATE_PART2, TEMPLATE_PART3 below.

```python
import json
from datetime import datetime

# ── Build data from parsed jobs ──
jobs_data   = []
labels_data = {}
for job in all_jobs:
    labels = job.pop('labels', [])
    jobs_data.append(job)
    labels_data[job['job_name']] = labels

jobs_json   = json.dumps(jobs_data)
labels_json = json.dumps(labels_data)

# ── Embedded template parts (do not modify) ──
TEMPLATE_PART1 = '<!DOCTYPE html>\n<html lang="en">\n<head>\n    <meta charset="UTF-8">\n    <meta name="viewport" content="width=device-width, initial-scale=1.0">\n    <title>Jenkins Load Dashboard</title>\n    <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@300;400;600;700&display=swap" rel="stylesheet">\n    <link href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0/css/all.min.css" rel="stylesheet">\n    <style>\n        :root {\n            --bg:      #0a0e17;\n            --surface: #111827;\n            --surface2:#1a2436;\n            --border:  #1f2f47;\n            --accent:  #00d4ff;\n            --accent2: #0ea5e9;\n            --success: #10b981;\n            --warning: #f59e0b;\n            --danger:  #f43f5e;\n            --text:    #e2e8f0;\n            --muted:   #64748b;\n            --mono:    \'IBM Plex Mono\', monospace;\n            --sans:    \'IBM Plex Sans\', sans-serif;\n        }\n\n        * { box-sizing: border-box; margin: 0; padding: 0; }\n\n        body {\n            font-family: var(--sans);\n            background: var(--bg);\n            color: var(--text);\n            min-height: 100vh;\n            overflow-x: hidden;\n        }\n\n        body::before {\n            content: \'\';\n            position: fixed;\n            inset: 0;\n            background-image:\n                linear-gradient(rgba(0,212,255,0.03) 1px, transparent 1px),\n                linear-gradient(90deg, rgba(0,212,255,0.03) 1px, transparent 1px);\n            background-size: 40px 40px;\n            pointer-events: none;\n            z-index: 0;\n        }\n\n        .wrapper {\n            position: relative;\n            z-index: 1;\n            max-width: 1500px;\n            margin: 0 auto;\n            padding: 28px 32px;\n        }\n\n        /* ── HEADER ── */\n        header {\n            display: flex;\n            justify-content: space-between;\n            align-items: flex-start;\n            margin-bottom: 32px;\n            padding-bottom: 24px;\n            border-bottom: 1px solid var(--border);\n        }\n\n        .header-left h1 {\n            font-family: var(--mono);\n            font-size: 1.5rem;\n            font-weight: 600;\n            letter-spacing: -0.5px;\n        }\n\n        .header-left h1 span { color: var(--accent); }\n\n        .header-left p {\n            font-size: 0.8rem;\n            color: var(--muted);\n            margin-top: 4px;\n            font-family: var(--mono);\n        }\n\n        .header-right {\n            display: flex;\n            flex-direction: column;\n            align-items: flex-end;\n            gap: 10px;\n        }\n\n        .connection-badge {\n            display: flex;\n            align-items: center;\n            gap: 8px;\n            background: rgba(16,185,129,0.1);\n            border: 1px solid rgba(16,185,129,0.3);\n            color: var(--success);\n            padding: 6px 14px;\n            border-radius: 4px;\n            font-family: var(--mono);\n            font-size: 0.75rem;\n        }\n\n        .connection-badge.error {\n            background: rgba(244,63,94,0.1);\n            border-color: rgba(244,63,94,0.3);\n            color: var(--danger);\n        }\n\n        .pulse {\n            width: 7px; height: 7px;\n            border-radius: 50%;\n            background: var(--success);\n            animation: pulse 2s infinite;\n        }\n\n        .connection-badge.error .pulse { background: var(--danger); animation: none; }\n\n        @keyframes pulse {\n            0%, 100% { opacity: 1; }\n            50%       { opacity: 0.3; }\n        }\n\n        .last-refresh { font-family: var(--mono); font-size: 0.7rem; color: var(--muted); }\n\n        /* ── STAT CARDS ── */\n        .stats-grid {\n            display: grid;\n            grid-template-columns: repeat(5, 1fr);\n            gap: 12px;\n            margin-bottom: 20px;\n        }\n\n        .stat-card {\n            background: var(--surface);\n            border: 1px solid var(--border);\n            border-radius: 6px;\n            padding: 18px 20px;\n            position: relative;\n            overflow: hidden;\n        }\n\n        .stat-info-icon {\n            display: inline-flex;\n            align-items: center;\n            justify-content: center;\n            width: 15px;\n            height: 15px;\n            font-size: 0.75rem;\n            color: var(--muted);\n            cursor: help;\n            border-radius: 50%;\n            transition: color 0.2s;\n            flex-shrink: 0;\n        }\n        .stat-info-icon:hover { color: var(--accent); }\n        .stat-card::before {\n            content: \'\';\n            position: absolute;\n            top: 0; left: 0; right: 0;\n            height: 2px;\n            background: var(--accent);\n        }\n\n        .stat-card.warn::before    { background: var(--warning); }\n        .stat-card.danger::before  { background: var(--danger);  }\n        .stat-card.success::before { background: var(--success); }\n        .stat-card.neutral::before { background: var(--muted);   }\n\n        .stat-label {\n            font-family: var(--mono);\n            font-size: 0.65rem;\n            color: var(--muted);\n            text-transform: uppercase;\n            letter-spacing: 1px;\n            margin-bottom: 8px;\n        }\n\n        .stat-value {\n            font-family: var(--mono);\n            font-size: 1.8rem;\n            font-weight: 600;\n            line-height: 1;\n        }\n\n        .stat-value.accent  { color: var(--accent);  }\n        .stat-value.success { color: var(--success);  }\n        .stat-value.danger  { color: var(--danger);   }\n        .stat-value.warning { color: var(--warning);  }\n        .stat-sub { font-size: 0.7rem; color: var(--muted); margin-top: 6px; }\n\n        /* ── SLA CONFIG BAR ── */\n        .sla-config {\n            display: flex;\n            align-items: center;\n            gap: 20px;\n            padding: 10px 16px;\n            background: var(--surface);\n            border: 1px solid var(--border);\n            border-radius: 6px;\n            margin-bottom: 14px;\n            flex-wrap: wrap;\n        }\n\n        .sla-config-title {\n            font-family: var(--mono);\n            font-size: 0.68rem;\n            color: var(--muted);\n            text-transform: uppercase;\n            letter-spacing: 1px;\n            white-space: nowrap;\n            border-right: 1px solid var(--border);\n            padding-right: 20px;\n        }\n\n        .sla-field {\n            display: flex;\n            align-items: center;\n            gap: 7px;\n        }\n\n        .sla-field label {\n            font-family: var(--mono);\n            font-size: 0.7rem;\n            color: var(--text);\n            white-space: nowrap;\n        }\n\n        .sla-field input {\n            width: 74px;\n            padding: 4px 8px;\n            background: var(--bg);\n            border: 1px solid var(--border);\n            border-radius: 4px;\n            color: var(--accent);\n            font-family: var(--mono);\n            font-size: 0.75rem;\n            text-align: center;\n            transition: border-color 0.2s;\n        }\n\n        .sla-field input:focus { outline: none; border-color: var(--accent); }\n\n        .sla-apply {\n            margin-left: auto;\n            padding: 5px 14px;\n            font-family: var(--mono);\n            font-size: 0.7rem;\n            background: rgba(0,212,255,0.1);\n            border: 1px solid rgba(0,212,255,0.3);\n            color: var(--accent);\n            border-radius: 4px;\n            cursor: pointer;\n            transition: all 0.2s;\n        }\n\n        .sla-apply:hover { background: var(--accent); color: #000; }\n\n        /* ── CONTROLS BAR ── */\n        .controls-bar {\n            display: flex;\n            justify-content: space-between;\n            align-items: center;\n            margin-bottom: 14px;\n        }\n\n        .view-toggle {\n            display: flex;\n            background: var(--surface);\n            border: 1px solid var(--border);\n            border-radius: 6px;\n            overflow: hidden;\n        }\n\n        .toggle-btn {\n            padding: 8px 18px;\n            font-family: var(--mono);\n            font-size: 0.75rem;\n            border: none;\n            background: transparent;\n            color: var(--muted);\n            cursor: pointer;\n            transition: all 0.2s;\n            border-right: 1px solid var(--border);\n            white-space: nowrap;\n        }\n\n        .toggle-btn:last-child { border-right: none; }\n        .toggle-btn.active { background: var(--accent); color: #000; font-weight: 600; }\n        .toggle-btn:hover:not(.active) { background: var(--surface2); color: var(--text); }\n\n        .right-controls { display: flex; gap: 10px; align-items: center; }\n\n        .btn {\n            padding: 8px 16px;\n            font-family: var(--mono);\n            font-size: 0.75rem;\n            border-radius: 4px;\n            cursor: pointer;\n            transition: all 0.2s;\n            border: 1px solid var(--border);\n            background: var(--surface);\n            color: var(--text);\n        }\n\n        .btn:hover { border-color: var(--accent); color: var(--accent); }\n\n        .btn-primary {\n            background: var(--accent);\n            color: #000;\n            border-color: var(--accent);\n            font-weight: 600;\n        }\n\n        .btn-primary:hover { background: var(--accent2); border-color: var(--accent2); color: #000; }\n\n        /* ── MAIN TABLE PANEL ── */\n        .panel {\n            background: var(--surface);\n            border: 1px solid var(--border);\n            border-radius: 8px;\n            overflow: hidden;\n        }\n\n        .panel-header {\n            display: flex;\n            justify-content: space-between;\n            align-items: center;\n            padding: 16px 20px;\n            border-bottom: 1px solid var(--border);\n            background: var(--surface2);\n        }\n\n        .panel-title {\n            font-family: var(--mono);\n            font-size: 0.8rem;\n            font-weight: 600;\n            display: flex;\n            align-items: center;\n            gap: 8px;\n        }\n\n        .panel-title .view-label {\n            color: var(--accent);\n            font-size: 0.7rem;\n            background: rgba(0,212,255,0.1);\n            border: 1px solid rgba(0,212,255,0.2);\n            padding: 2px 8px;\n            border-radius: 3px;\n        }\n\n        .result-count { font-family: var(--mono); font-size: 0.7rem; color: var(--muted); }\n        .table-wrap { overflow-x: auto; }\n\n        table { width: 100%; border-collapse: collapse; }\n\n        thead th {\n            padding: 12px 14px;\n            font-family: var(--mono);\n            font-size: 0.63rem;\n            text-transform: uppercase;\n            letter-spacing: 1px;\n            color: var(--muted);\n            text-align: left;\n            border-bottom: 1px solid var(--border);\n            white-space: nowrap;\n            background: var(--surface2);\n        }\n\n        thead th.sortable { cursor: pointer; user-select: none; }\n        thead th.sortable:hover { color: var(--accent); }\n\n        tbody tr.job-row {\n            border-bottom: 1px solid var(--border);\n            transition: background 0.15s;\n            animation: rowIn 0.3s ease both;\n            cursor: pointer;\n        }\n\n        tbody tr.job-row:hover { background: var(--surface2); }\n\n        @keyframes rowIn {\n            from { opacity: 0; transform: translateY(6px); }\n            to   { opacity: 1; transform: translateY(0); }\n        }\n\n        td { padding: 13px 14px; font-size: 0.84rem; vertical-align: middle; }\n\n        .job-name-cell {\n            font-family: var(--mono);\n            font-weight: 600;\n            color: var(--accent);\n            font-size: 0.82rem;\n            display: flex;\n            align-items: center;\n            gap: 8px;\n        }\n\n        .expand-btn {\n            background: none;\n            border: none;\n            cursor: pointer;\n            color: var(--muted);\n            font-size: 0.7rem;\n            padding: 2px 5px;\n            border-radius: 3px;\n            transition: transform 0.2s, color 0.2s;\n            display: inline-flex;\n            align-items: center;\n        }\n\n        .expand-btn:hover { color: var(--accent); }\n        .expand-btn.open  { color: var(--accent); transform: rotate(90deg); }\n\n        .metric-val { font-family: var(--mono); font-size: 0.82rem; }\n\n        /* Badges */\n        .badge {\n            display: inline-block;\n            padding: 3px 9px;\n            border-radius: 3px;\n            font-family: var(--mono);\n            font-size: 0.72rem;\n            font-weight: 600;\n        }\n\n        .badge-success { background: rgba(16,185,129,0.15); color: var(--success); border: 1px solid rgba(16,185,129,0.3); }\n        .badge-warning { background: rgba(245,158,11,0.15);  color: var(--warning); border: 1px solid rgba(245,158,11,0.3); }\n        .badge-danger  { background: rgba(244,63,94,0.15);   color: var(--danger);  border: 1px solid rgba(244,63,94,0.3);  }\n\n        /* SLA verdict */\n        .sla-pass {\n            display: inline-flex; align-items: center; gap: 4px;\n            padding: 3px 9px; border-radius: 3px;\n            font-family: var(--mono); font-size: 0.7rem; font-weight: 700;\n            background: rgba(16,185,129,0.12); color: var(--success);\n            border: 1px solid rgba(16,185,129,0.3);\n        }\n\n        .sla-fail {\n            display: inline-flex; align-items: center; gap: 4px;\n            padding: 3px 9px; border-radius: 3px;\n            font-family: var(--mono); font-size: 0.7rem; font-weight: 700;\n            background: rgba(244,63,94,0.12); color: var(--danger);\n            border: 1px solid rgba(244,63,94,0.3);\n            cursor: help;\n        }\n\n        /* RT colour coding */\n        .rt-good { color: var(--success); font-family: var(--mono); }\n        .rt-warn { color: var(--warning); font-family: var(--mono); }\n        .rt-bad  { color: var(--danger);  font-family: var(--mono); }\n\n        .build-num  { font-family: var(--mono); font-size: 0.72rem; color: var(--muted); }\n        .timestamp  { font-family: var(--mono); font-size: 0.72rem; color: var(--muted); }\n\n        /* ── EXPANDED LABEL DETAIL ROW ── */\n        .detail-row { display: none; }\n        .detail-row.open { display: table-row; }\n\n        .detail-cell { padding: 0 !important; }\n\n        .detail-inner {\n            padding: 14px 20px 18px 48px;\n            background: var(--bg);\n            border-bottom: 2px solid var(--border);\n            animation: slideDown 0.2s ease;\n        }\n\n        @keyframes slideDown {\n            from { opacity: 0; transform: translateY(-4px); }\n            to   { opacity: 1; transform: translateY(0); }\n        }\n\n        .detail-header {\n            font-family: var(--mono);\n            font-size: 0.65rem;\n            color: var(--muted);\n            text-transform: uppercase;\n            letter-spacing: 1.2px;\n            margin-bottom: 12px;\n            display: flex;\n            align-items: center;\n            gap: 8px;\n        }\n\n        .detail-header b { color: var(--accent); font-weight: 600; }\n\n        /* Label detail table */\n        .label-table { width: 100%; border-collapse: collapse; }\n\n        .label-table th {\n            font-family: var(--mono);\n            font-size: 0.6rem;\n            text-transform: uppercase;\n            letter-spacing: 0.8px;\n            color: var(--muted);\n            padding: 6px 10px;\n            text-align: left;\n            border-bottom: 1px solid var(--border);\n            background: transparent;\n            white-space: nowrap;\n        }\n\n        .label-table td {\n            padding: 9px 10px;\n            border-bottom: 1px solid rgba(31,47,71,0.5);\n            font-family: var(--mono);\n            font-size: 0.74rem;\n            vertical-align: middle;\n        }\n\n        .label-table tr:last-child td { border-bottom: none; }\n        .label-table tr.lbl-fail { background: rgba(244,63,94,0.04); }\n        .label-table tr.lbl-fail:hover { background: rgba(244,63,94,0.08); }\n        .label-table tr.lbl-ok:hover { background: rgba(255,255,255,0.02); }\n\n        .lbl-name {\n            display: flex;\n            align-items: center;\n            gap: 7px;\n            font-weight: 600;\n            color: var(--text);\n        }\n\n        .dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }\n        .dot-ok   { background: var(--success); }\n        .dot-fail { background: var(--danger); box-shadow: 0 0 5px var(--danger); }\n\n        /* Response code pills */\n        .rc-pills { display: flex; gap: 4px; flex-wrap: wrap; }\n\n        .rc-pill {\n            font-family: var(--mono);\n            font-size: 0.6rem;\n            padding: 2px 6px;\n            border-radius: 3px;\n            font-weight: 600;\n        }\n\n        .rc-2xx { background: rgba(16,185,129,0.15); color: var(--success); }\n        .rc-3xx { background: rgba(0,212,255,0.12);  color: var(--accent);  }\n        .rc-4xx { background: rgba(245,158,11,0.15); color: var(--warning); }\n        .rc-5xx { background: rgba(244,63,94,0.15);  color: var(--danger);  }\n        .rc-unk { background: rgba(100,116,139,0.15);color: var(--muted);   }\n\n        .error-msg {\n            color: var(--danger);\n            font-size: 0.68rem;\n            max-width: 280px;\n            white-space: nowrap;\n            overflow: hidden;\n            text-overflow: ellipsis;\n        }\n\n        .no-label-data {\n            font-family: var(--mono);\n            font-size: 0.75rem;\n            color: var(--muted);\n            padding: 14px 0;\n            line-height: 1.7;\n        }\n\n        /* ── LOADING / EMPTY STATES ── */\n        .state-row td {\n            text-align: center;\n            padding: 60px 20px;\n            color: var(--muted);\n            font-family: var(--mono);\n            font-size: 0.8rem;\n        }\n\n        .spinner {\n            display: inline-block;\n            width: 14px; height: 14px;\n            border: 2px solid var(--border);\n            border-top-color: var(--accent);\n            border-radius: 50%;\n            animation: spin 0.7s linear infinite;\n            vertical-align: middle;\n            margin-right: 7px;\n        }\n\n        @keyframes spin { to { transform: rotate(360deg); } }\n\n        /* ── FOOTER ── */\n\n\n        @media (max-width: 1100px) { .stats-grid { grid-template-columns: repeat(3, 1fr); } }\n        @media (max-width: 700px)  {\n            .stats-grid { grid-template-columns: repeat(2, 1fr); }\n            .wrapper { padding: 16px; }\n            header { flex-direction: column; gap: 16px; }\n            .header-right { align-items: flex-start; }\n        }\n    </style>\n</head>\n<body>\n<div class="wrapper">\n\n    <!-- ── HEADER ── -->\n    <header>\n        <div class="header-left">\n            <h1><span>//</span> JENKINS LOAD DASHBOARD</h1>\n            <p>Taurus · JMeter · SQLite · Flask API :5050</p>\n        </div>\n        <div class="header-right">\n            <div class="connection-badge" id="connectionBadge">\n                <div class="pulse"></div>\n                <span id="connectionText">Connecting...</span>\n            </div>\n            <span class="last-refresh" id="lastRefresh">—</span>\n            <button onclick="fetchAll()" style="\n                margin-left:10px;padding:3px 11px;font-size:0.72rem;\n                background:var(--surface2);border:1px solid var(--border);\n                border-radius:4px;color:var(--text);cursor:pointer;\n                font-family:var(--mono);" title="Refresh data">⟳ Refresh</button>\n        </div>\n    </header>\n\n    <!-- ── STAT CARDS ── -->\n    <div class="stats-grid">\n        <div class="stat-card neutral">\n            <div class="stat-label">Total Jobs</div>\n            <div class="stat-value accent" id="stat-total">--</div>\n            <div class="stat-sub">tracked in DB</div>\n        </div>\n        <div class="stat-card success">\n            <div class="stat-label">Success Jobs</div>\n            <div class="stat-value success" id="stat-success">--</div>\n            <div class="stat-sub">Finished: SUCCESS</div>\n        </div>\n        <div class="stat-card danger">\n            <div class="stat-label" style="display:flex;align-items:center;gap:6px;">\n                Highest Error Rate\n                <span class="stat-info-icon" id="info-high-err" title="">&#9432;</span>\n            </div>\n            <div class="stat-value danger" id="stat-high-err">--</div>\n            <div class="stat-sub" id="stat-high-err-job">&#x2014;</div>\n            <div class="stat-sub" style="color:var(--muted);font-size:0.62rem;margin-top:2px">latest build &middot; per job</div>\n        </div>\n        <div class="stat-card warn">\n            <div class="stat-label" style="display:flex;align-items:center;gap:6px;">\n                Slowest Transaction\n                <span class="stat-info-icon" id="info-slow" title="">&#9432;</span>\n            </div>\n            <div class="stat-value" id="stat-slow">--</div>\n            <div class="stat-sub" id="stat-slow-job">&#x2014;</div>\n            <div class="stat-sub" style="color:var(--muted);font-size:0.62rem;margin-top:2px">latest build &middot; per job</div>\n        </div>\n        <div class="stat-card">\n            <div class="stat-label" style="display:flex;align-items:center;gap:6px;">\n                Most Failed Transaction\n                <span class="stat-info-icon" id="info-most-fail" title="">&#9432;</span>\n            </div>\n            <div class="stat-value danger" id="stat-most-fail">--</div>\n            <div class="stat-sub" id="stat-most-fail-job">&#x2014;</div>\n            <div class="stat-sub" style="color:var(--muted);font-size:0.62rem;margin-top:2px">latest build &middot; per job</div>\n        </div>\n    </div>\n\n    <!-- ── SLA CONFIG BAR ── -->\n    <div class="sla-config">\n        <span class="sla-config-title">⚙ SLA Thresholds</span>\n        <div class="sla-field">\n            <label>Avg RT ≤</label>\n            <input type="number" id="sla-avg-rt" value="1000" min="0"> ms\n        </div>\n        <div class="sla-field">\n            <label>P95 ≤</label>\n            <input type="number" id="sla-p95" value="2000" min="0"> ms\n        </div>\n        <div class="sla-field">\n            <label>Error Rate ≤</label>\n            <input type="number" id="sla-error" value="1" min="0" max="100" step="0.1"> %\n        </div>\n        <button class="sla-apply" onclick="applySLA()">Apply & Re-evaluate</button>\n    </div>\n\n    <!-- ── CONTROLS ── -->\n    <div class="controls-bar">\n        <div class="view-toggle">\n            <button class="toggle-btn active" onclick="switchView(\'latest\')" id="btn-latest">All Jobs</button>\n            <button class="toggle-btn" onclick="switchView(\'clean\')"  id="btn-clean">✅ Success Jobs</button>\n            <button class="toggle-btn" onclick="switchView(\'failed\')" id="btn-failed">❌ Failed Jobs</button>\n            <button class="toggle-btn" onclick="switchView(\'peak\')"   id="btn-peak">🔥 Peak Load</button>\n        </div>\n        <div class="right-controls">\n            <button class="btn btn-primary" onclick="fetchAll()">\n                <i class="fas fa-sync-alt"></i> Refresh\n            </button>\n        </div>\n    </div>\n\n    <!-- ── MAIN TABLE PANEL ── -->\n    <div class="panel">\n        <div class="panel-header">\n            <div class="panel-title">\n                <i class="fas fa-table"></i>\n                Load Test Results\n                <span class="view-label" id="viewLabel">ALL JOBS</span>\n            </div>\n            <span class="result-count" id="resultCount">— jobs</span>\n        </div>\n        <div class="table-wrap">\n            <table>\n                <thead>\n                    <tr>\n                        <th style="width:3%"></th>\n                        <th style="width:19%">Job / Application</th>\n                        <th style="width:6%"  class="sortable" onclick="sortTable(\'build_number\')">Build ↕</th>\n                        <th style="width:7%"  class="sortable" onclick="sortTable(\'concurrency\')">Users ↕</th>\n                        <th style="width:9%"  class="sortable" onclick="sortTable(\'avg_rt\')">Avg RT ↕</th>\n                        <th style="width:8%"  class="sortable" onclick="sortTable(\'p95\')">P95 ↕</th>\n                        <th style="width:9%"  class="sortable" onclick="sortTable(\'error_percentage\')">Error Rate ↕</th>\n                        <th style="width:8%"  class="sortable" onclick="sortTable(\'total_requests\')">Requests ↕</th>\n                        <th style="width:8%">SLA</th>\n                        <th style="width:14%">Timestamp</th>\n                    </tr>\n                </thead>\n                <tbody id="tableBody">\n                    <tr class="state-row">\n                        <td colspan="11"><span class="spinner"></span>Loading data...</td>\n                    </tr>\n                </tbody>\n            </table>\n        </div>\n    </div>\n\n    <!-- ── FOOTER ── -->\n\n</div>\n\n<script>\n'

TEMPLATE_PART2 = '\n\n    let currentView = "latest";\n    let currentData = [];\n    let sortKey     = null;\n    let sortAsc     = true;\n\n    // ── SLA helpers ──\n    function getSLA() {\n        return {\n            avg_rt : parseFloat(document.getElementById("sla-avg-rt").value) || 1000,\n            p95    : parseFloat(document.getElementById("sla-p95").value)    || 2000,\n            error  : parseFloat(document.getElementById("sla-error").value)  || 1,\n        };\n    }\n\n    function checkJobSLA(row) {\n        const sla   = getSLA();\n        const fails = [];\n        if (parseFloat(row.avg_rt)           > sla.avg_rt) fails.push(`Avg RT ${row.avg_rt}ms > ${sla.avg_rt}ms`);\n        if (parseFloat(row.p95)              > sla.p95)    fails.push(`P95 ${row.p95}ms > ${sla.p95}ms`);\n        if (parseFloat(row.error_percentage) > sla.error)  fails.push(`Error ${row.error_percentage}% > ${sla.error}%`);\n        return { pass: fails.length === 0, reasons: fails };\n    }\n\n    function slaVerdict(row) {\n        const { pass, reasons } = checkJobSLA(row);\n        if (pass) return `<span class="sla-pass">✔ PASS</span>`;\n        return `<span class="sla-fail" title="${reasons.join(\' | \')}">✘ FAIL</span>`;\n    }\n\n    function applySLA() {\n        // Re-render current data with new thresholds\n        // Also clear loaded label panels so SLA re-evaluates on next expand\n        document.querySelectorAll(".detail-inner").forEach(el => {\n            el.dataset.loaded = "";\n        });\n        renderTable(currentData);\n    }\n\n    // ── View switching ──\n    function switchView(view) {\n        currentView = view;\n        ["latest","clean","failed","peak"].forEach(v =>\n            document.getElementById(`btn-${v}`).classList.toggle("active", v === view)\n        );\n        const labels = {\n            latest: "ALL JOBS",\n            clean:  "SUCCESS JOBS",\n            failed: "FAILED JOBS",\n            peak:   "PEAK LOAD"\n        };\n        document.getElementById("viewLabel").textContent = labels[view];\n        fetchTable();\n    }\n\n    // ── Fetch all ──\n    async function fetchAll() {\n        setConnectionState("loading");\n        await Promise.all([fetchStats(), fetchTable()]);\n        document.getElementById("lastRefresh").textContent =\n            "Last refresh: " + new Date().toLocaleTimeString();\n    }\n\n    // ── Stat cards ──\n    async function fetchStats() {\n        try {\n            const res  = await fetch(`${API}/api/stats`);\n            const data = await res.json();\n\n            document.getElementById("stat-total").textContent   = data.total_jobs   || "--";\n            document.getElementById("stat-success").textContent = data.success_jobs || "--";\n\n            // Highest Error Rate card\n            const he = data.highest_error || {};\n            if (he.job_name) {\n                document.getElementById("stat-high-err").textContent     = (he.error_percentage || 0) + "%";\n                document.getElementById("stat-high-err-job").textContent = he.job_name;\n                document.getElementById("info-high-err").title           = `Job: ${he.job_name} | Label: ${he.label_name}`;\n            }\n\n            // Slowest Transaction card\n            const sl = data.slowest_txn || {};\n            if (sl.job_name) {\n                document.getElementById("stat-slow").textContent     = (sl.avg_rt || 0) + " ms";\n                document.getElementById("stat-slow-job").textContent = sl.job_name;\n                document.getElementById("info-slow").title           = `Job: ${sl.job_name} | Label: ${sl.label_name}`;\n            }\n\n            // Most Failed Transaction card\n            const mf = data.most_failed_txn || {};\n            if (mf.job_name) {\n                document.getElementById("stat-most-fail").textContent     = Number(mf.total_fail || 0).toLocaleString() + " fails";\n                document.getElementById("stat-most-fail-job").textContent = mf.job_name;\n                document.getElementById("info-most-fail").title           = `Job: ${mf.job_name} | Label: ${mf.label_name}`;\n            }\n        } catch(e) { console.error("Stats fetch failed", e); }\n    }\n\n    // ── Fetch main table ──\n    async function fetchTable() {\n        setTableLoading();\n        try {\n            let url;\n            if (currentView === "latest") url = `${API}/api/load-summary`;\n            if (currentView === "clean")  url = `${API}/api/load-summary?filter=success`;\n            if (currentView === "failed") url = `${API}/api/load-summary?filter=failed`;\n            if (currentView === "peak")   url = `${API}/api/load-summary/highest-concurrency`;\n\n            const res  = await fetch(url);\n            if (!res.ok) throw new Error(`HTTP ${res.status}`);\n            const data = await res.json();\n            currentData = data;\n            setConnectionState("ok");\n            renderTable(data);\n        } catch(e) {\n            setConnectionState("error");\n            document.getElementById("tableBody").innerHTML =\n                `<tr class="state-row"><td colspan="11" style="color:var(--danger)">\n                    ⚠️ Connection failed — is the Flask API running on port 5050?\n                </td></tr>`;\n        }\n    }\n\n    // ── Render main table rows ──\n    function renderTable(rows) {\n        const tbody = document.getElementById("tableBody");\n        document.getElementById("resultCount").textContent =\n            `${rows.length} job${rows.length !== 1 ? "s" : ""}`;\n\n        if (!rows || rows.length === 0) {\n            const msgs = {\n                latest: "No data found. Trigger a Jenkins build to see results.",\n                clean:  "No success jobs found — all jobs have errors, or no builds triggered yet.",\n                failed: "No failed jobs found. All latest builds are passing! ✅",\n                peak:   "No peak load data found."\n            };\n            tbody.innerHTML = `<tr class="state-row"><td colspan="11">${msgs[currentView]}</td></tr>`;\n            return;\n        }\n\n        tbody.innerHTML = "";\n\n        rows.forEach((row, i) => {\n            // Highlight SLA-breaching rows in Success Jobs tab\n            // Applied after tr is built below\n            const errVal = parseFloat(row.error_percentage) || 0;\n            const avgRt  = parseFloat(row.avg_rt) || 0;\n            const p95    = parseFloat(row.p95)    || 0;\n            const rowId  = `job-${i}`;\n\n            // Error badge\n            let errBadge;\n            if (errVal === 0)    errBadge = `<span class="badge badge-success">0.00%</span>`;\n            else if (errVal < 5) errBadge = `<span class="badge badge-warning">${errVal.toFixed(2)}%</span>`;\n            else                 errBadge = `<span class="badge badge-danger">${errVal.toFixed(2)}%</span>`;\n\n            // RT colour coding\n            const rtClass  = avgRt < 500 ? "rt-good" : avgRt < 1500 ? "rt-warn" : "rt-bad";\n            const p95Class = p95   < 800 ? "rt-good" : p95   < 2000 ? "rt-warn" : "rt-bad";\n\n            const ts = row.created_at ? row.created_at.replace("T"," ").substring(0,16) : "—";\n\n            // ── JOB ROW ──\n            const tr = document.createElement("tr");\n            tr.className = "job-row";\n            tr.style.animationDelay = `${i * 40}ms`;\n            tr.onclick = (e) => {\n                // Prevent sort-click from toggling expand\n                if (e.target.tagName === "TH") return;\n                toggleDetail(rowId, row.job_name, row.build_number);\n            };\n            tr.innerHTML = `\n                <td style="padding:13px 8px 13px 14px;">\n                    <button class="expand-btn" id="btn-${rowId}" onclick="event.stopPropagation();toggleDetail(\'${rowId}\',\'${row.job_name}\',${row.build_number})">▶</button>\n                </td>\n                <td>\n                    <div class="job-name-cell">\n                        <i class="fas fa-cube" style="color:var(--muted);font-size:0.75rem"></i>\n                        ${row.job_name || "Unknown"}\n                    </div>\n                </td>\n                <td>\n                    <span class="build-num">#${row.build_number || "—"}</span>\n                    ${row.build_status && row.build_status !== \'UNKNOWN\' ? `\n                    <span style="\n                        display:inline-block;margin-left:6px;padding:1px 6px;\n                        font-size:0.62rem;font-family:var(--mono);border-radius:3px;\n                        font-weight:700;vertical-align:middle;\n                        background:${row.build_status===\'SUCCESS\'?\'rgba(16,185,129,0.15)\':row.build_status===\'FAILURE\'?\'rgba(244,63,94,0.15)\':\'rgba(245,158,11,0.15)\'};\n                        color:${row.build_status===\'SUCCESS\'?\'var(--success)\':row.build_status===\'FAILURE\'?\'var(--danger)\':\'var(--warning)\'};\n                        border:1px solid ${row.build_status===\'SUCCESS\'?\'rgba(16,185,129,0.3)\':row.build_status===\'FAILURE\'?\'rgba(244,63,94,0.3)\':\'rgba(245,158,11,0.3)\'};\n                    ">${row.build_status}</span>` : \'\'}\n                </td>\n                <td class="metric-val">${row.concurrency || 0}</td>\n                <td class="${rtClass}">${avgRt} ms</td>\n                <td class="${p95Class}">${p95} ms</td>\n                <td>${errBadge}</td>\n                <td class="metric-val">${Number(row.total_requests || 0).toLocaleString()}</td>\n                <td>${slaVerdict(row)}</td>\n                <td class="timestamp">${ts}</td>\n            `;\n            // In Success Jobs tab: highlight + auto-expand rows that breach SLA\n            if (currentView === "clean") {\n                const { pass, reasons } = checkJobSLA(row);\n                if (!pass) {\n                    tr.style.borderLeft = "3px solid var(--warning)";\n                    tr.title = "⚠️ SLA breach — " + reasons.join(" | ");\n                }\n            }\n            tbody.appendChild(tr);\n\n            // ── DETAIL ROW (hidden until expanded) ──\n            const dr = document.createElement("tr");\n            dr.className = "detail-row";\n            dr.id = `detail-${rowId}`;\n            dr.innerHTML = `\n                <td class="detail-cell" colspan="11">\n                    <div class="detail-inner" id="inner-${rowId}">\n                        <div class="detail-header">\n                            Transaction Breakdown · <b>${row.job_name}</b> · Build #${row.build_number}\n                        </div>\n                        <div class="no-label-data">\n                            <span class="spinner"></span> Loading transactions...\n                        </div>\n                    </div>\n                </td>`;\n            tbody.appendChild(dr);\n        });\n    }\n\n    // ── Toggle expand / collapse ──\n    function toggleDetail(rowId, jobName, buildNumber) {\n        const detailRow = document.getElementById(`detail-${rowId}`);\n        const btn       = document.getElementById(`btn-${rowId}`);\n        const isOpen    = detailRow.classList.contains("open");\n\n        if (isOpen) {\n            detailRow.classList.remove("open");\n            btn.classList.remove("open");\n        } else {\n            detailRow.classList.add("open");\n            btn.classList.add("open");\n            loadLabelDetail(rowId, jobName, buildNumber);\n        }\n    }\n\n    // ── Fetch & render per-label breakdown ──\n    async function loadLabelDetail(rowId, jobName, buildNumber) {\n        const inner = document.getElementById(`inner-${rowId}`);\n\n        // Only fetch once — skip if already loaded\n        if (inner.dataset.loaded === "1") return;\n\n        try {\n            const res    = await fetch(`${API}/api/job-labels/${encodeURIComponent(jobName)}/${buildNumber}`);\n            if (!res.ok) throw new Error(`HTTP ${res.status}`);\n            const labels = await res.json();\n\n            inner.dataset.loaded = "1";\n\n            if (!labels || labels.length === 0) {\n                inner.innerHTML = `\n                    <div class="detail-header">\n                        Transaction Breakdown · <b>${jobName}</b> · Build #${buildNumber}\n                    </div>\n                    <div class="no-label-data">\n                        No transaction data found for this build.<br>\n                        Re-run the Jenkins job to populate transaction data.\n                    </div>`;\n                return;\n            }\n\n            const sla  = getSLA();\n\n            // Count SLA-breaching labels\n            const slaBreaches = labels.filter(lb =>\n                lb.avg_rt > sla.avg_rt || lb.p95 > sla.p95 || lb.error_percentage > sla.error\n            );\n\n            const rowsHtml = labels.map(lb => {\n                const isFail   = lb.total_fail > 0 || lb.error_percentage > 0;\n                const rowClass = isFail ? "lbl-fail" : "lbl-ok";\n                const dotClass = isFail ? "dot-fail" : "dot-ok";\n\n                // Per-label SLA check\n                const lblFails = [];\n                if (lb.avg_rt          > sla.avg_rt) lblFails.push("Avg RT");\n                if (lb.p95             > sla.p95)    lblFails.push("P95");\n                if (lb.error_percentage> sla.error)  lblFails.push("Error%");\n\n                const lblSla = lblFails.length === 0\n                    ? `<span class="sla-pass" style="font-size:0.65rem;padding:2px 7px">✔</span>`\n                    : `<span class="sla-fail" style="font-size:0.65rem;padding:2px 7px" title="${lblFails.join(\', \')} breached">✘ ${lblFails.join(\', \')}</span>`;\n\n                // Response code pills\n                const rcHtml = Object.entries(lb.response_codes || {})\n                    .map(([code, count]) => {\n                        const cls = code.startsWith("2") ? "rc-2xx"\n                                  : code.startsWith("3") ? "rc-3xx"\n                                  : code.startsWith("4") ? "rc-4xx"\n                                  : code.startsWith("5") ? "rc-5xx" : "rc-unk";\n                        return `<span class="rc-pill ${cls}">${code}:${count}</span>`;\n                    }).join("") || `<span style="color:var(--muted);font-size:0.68rem">—</span>`;\n\n                // Error message\n                const errHtml = lb.sample_errors\n                    ? `<span class="error-msg" title="${lb.sample_errors}">${lb.sample_errors}</span>`\n                    : `<span style="color:var(--muted);font-size:0.68rem">—</span>`;\n\n                const lrtClass  = lb.avg_rt < 500 ? "rt-good" : lb.avg_rt < 1500 ? "rt-warn" : "rt-bad";\n                const lp95Class = lb.p95    < 800 ? "rt-good" : lb.p95    < 2000 ? "rt-warn" : "rt-bad";\n\n                return `\n                    <tr class="${rowClass}">\n                        <td>\n                            <div class="lbl-name">\n                                <div class="dot ${dotClass}"></div>\n                                ${lb.label_name}\n                            </div>\n                        </td>\n                        <td>${lb.total_requests}</td>\n                        <td style="color:var(--success)">${lb.total_succ}</td>\n                        <td style="color:${lb.total_fail > 0 ? \'var(--danger)\' : \'var(--muted)\'}">\n                            ${lb.total_fail}\n                        </td>\n                        <td>\n                            ${lb.error_percentage > 0\n                                ? `<span class="badge badge-danger">${lb.error_percentage}%</span>`\n                                : `<span class="badge badge-success">0%</span>`}\n                        </td>\n                        <td class="${lrtClass}">${lb.avg_rt} ms</td>\n                        <td style="color:var(--muted);font-family:var(--mono)">${lb.p90} ms</td>\n                        <td class="${lp95Class}">${lb.p95} ms</td>\n                        <td><div class="rc-pills">${rcHtml}</div></td>\n                        <td>${lblSla}</td>\n                        <td>${errHtml}</td>\n                    </tr>`;\n            }).join("");\n\n            const slaPass = slaBreaches.length === 0;\n\n            // Per-breach detail: which label failed which metric\n            const slaBreachRows = slaBreaches.map(lb => {\n                const reasons = [];\n                if (lb.avg_rt          > sla.avg_rt) reasons.push(`Avg RT ${lb.avg_rt}ms &gt; ${sla.avg_rt}ms`);\n                if (lb.p95             > sla.p95)    reasons.push(`P95 ${lb.p95}ms &gt; ${sla.p95}ms`);\n                if (lb.error_percentage> sla.error)  reasons.push(`Error ${lb.error_percentage}% &gt; ${sla.error}%`);\n                return `<div style="display:flex;gap:10px;align-items:baseline;\n                            padding:3px 0;border-bottom:1px solid rgba(245,158,11,0.1)">\n                    <span style="color:var(--warning);min-width:180px;font-weight:600">${lb.label_name}</span>\n                    <span style="color:#bbb">${reasons.join(\' &nbsp;·&nbsp; \')}</span>\n                </div>`;\n            }).join(\'\');\n\n            const slaBannerHtml = `\n                <div style="\n                    font-family:var(--mono);font-size:0.72rem;\n                    background:${slaPass?\'rgba(16,185,129,0.06)\':\'rgba(244,63,94,0.06)\'};\n                    border:1px solid ${slaPass?\'rgba(16,185,129,0.3)\':\'rgba(244,63,94,0.3)\'};\n                    border-radius:6px;padding:10px 16px;margin-bottom:10px;">\n                    <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:${slaPass?\'0\':\'8px\'}">\n                        <span style="font-size:1.1rem">${slaPass?\'✅\':\'❌\'}</span>\n                        <span style="font-weight:700;font-size:0.82rem;\n                              color:${slaPass?\'var(--success)\':\'var(--danger)\'}">\n                            JOB SLA: ${slaPass?\'PASS\':\'FAIL\'}\n                        </span>\n                        <span style="color:var(--muted)">|</span>\n                        <span style="color:#aaa">Thresholds:</span>\n                        <span style="color:var(--accent)">Avg RT ≤ ${sla.avg_rt}ms</span>\n                        <span style="color:var(--muted)">·</span>\n                        <span style="color:var(--accent)">P95 ≤ ${sla.p95}ms</span>\n                        <span style="color:var(--muted)">·</span>\n                        <span style="color:var(--accent)">Error ≤ ${sla.error}%</span>\n                        ${!slaPass?`<span style="color:var(--muted)">|</span>\n                        <span style="color:var(--warning)">\n                            ⚠️ ${slaBreaches.length} label${slaBreaches.length!==1?\'s\':\'\'} breaching SLA\n                        </span>`:\'\'}\n                    </div>\n                    ${!slaPass ? `\n                    <div style="margin-top:4px;padding-top:6px;\n                                border-top:1px solid rgba(244,63,94,0.15)">\n                        ${slaBreachRows}\n                    </div>` : \'\'}\n                </div>`;\n\n            inner.innerHTML = `\n                <div class="detail-header">\n                    Transaction Breakdown · <b>${jobName}</b> · Build #${buildNumber}\n                    &nbsp;·&nbsp; ${labels.length} transaction${labels.length !== 1 ? "s" : ""}\n                </div>\n                ${slaBannerHtml}\n                <table class="label-table">\n                    <thead>\n                        <tr>\n                            <th style="width:16%">Transaction / Label</th>\n                            <th style="width:7%">Total</th>\n                            <th style="width:6%">Pass</th>\n                            <th style="width:6%">Fail</th>\n                            <th style="width:8%">Error %</th>\n                            <th style="width:9%">Avg RT</th>\n                            <th style="width:7%">P90</th>\n                            <th style="width:7%">P95</th>\n                            <th style="width:14%">Response Codes</th>\n                            <th style="width:8%">SLA</th>\n                            <th style="width:12%">Error Message</th>\n                        </tr>\n                    </thead>\n                    <tbody>${rowsHtml}</tbody>\n                </table>`;\n\n        } catch(e) {\n            inner.innerHTML = `\n                <div class="detail-header">Transaction Breakdown · <b>${jobName}</b></div>\n                <div class="no-label-data" style="color:var(--danger)">\n                    ⚠️ Failed to load transaction data — ${e.message}\n                </div>`;\n        }\n    }\n\n    // ── Sort main table ──\n    function sortTable(key) {\n        if (sortKey === key) sortAsc = !sortAsc;\n        else { sortKey = key; sortAsc = true; }\n\n        const sorted = [...currentData].sort((a, b) => {\n            let va = a[key], vb = b[key];\n            if (key === "build_number") { va = parseInt(va); vb = parseInt(vb); }\n            else if (typeof va === "string") { va = va.toLowerCase(); vb = vb.toLowerCase(); }\n            if (va < vb) return sortAsc ? -1 : 1;\n            if (va > vb) return sortAsc ?  1 : -1;\n            return 0;\n        });\n        renderTable(sorted);\n    }\n\n    // ── UI helpers ──\n    function setTableLoading() {\n        document.getElementById("tableBody").innerHTML =\n            `<tr class="state-row"><td colspan="11"><span class="spinner"></span>Fetching data...</td></tr>`;\n    }\n\n    function setConnectionState(state) {\n        const badge = document.getElementById("connectionBadge");\n        const text  = document.getElementById("connectionText");\n        badge.className = "connection-badge" + (state === "error" ? " error" : "");\n        if (state === "ok")      text.textContent = "Connected · localhost:5050";\n        if (state === "error")   text.textContent = "API Unreachable";\n        if (state === "loading") text.textContent = "Connecting...";\n    }\n\n    // No auto-refresh — user clicks ⟳ Refresh button manually\n'

TEMPLATE_PART3 = '\n</script>\n</body>\n</html>\n'

# ── Static JS override (replaces API calls with embedded data) ──
static_js = f"""document.addEventListener("DOMContentLoaded", function() {{
    const STATIC_JOBS   = {jobs_json};
    const STATIC_LABELS = {labels_json};

    window.fetchStats = function() {{
        const jobs = STATIC_JOBS;
        document.getElementById("stat-total").textContent   = jobs.length;
        document.getElementById("stat-success").textContent =
            jobs.filter(j => j.build_status === 'SUCCESS').length;
        let he = null, sl = null, mf = null;
        for (const job of jobs) {{
            const lbls = STATIC_LABELS[job.job_name] || [];
            for (const lb of lbls) {{
                if (!he || lb.error_percentage > he.error_percentage)
                    he = {{job_name:job.job_name,label_name:lb.label_name,error_percentage:lb.error_percentage}};
                if (!sl || lb.avg_rt > sl.avg_rt)
                    sl = {{job_name:job.job_name,label_name:lb.label_name,avg_rt:lb.avg_rt}};
                if (!mf || lb.total_fail > mf.total_fail)
                    mf = {{job_name:job.job_name,label_name:lb.label_name,total_fail:lb.total_fail}};
            }}
        }}
        if (he) {{
            document.getElementById("stat-high-err").textContent     = he.error_percentage + "%";
            document.getElementById("stat-high-err-job").textContent = he.job_name;
            document.getElementById("info-high-err").title = `Job: ${{he.job_name}} | Label: ${{he.label_name}}`;
        }}
        if (sl) {{
            document.getElementById("stat-slow").textContent     = sl.avg_rt + " ms";
            document.getElementById("stat-slow-job").textContent = sl.job_name;
            document.getElementById("info-slow").title = `Job: ${{sl.job_name}} | Label: ${{sl.label_name}}`;
        }}
        if (mf) {{
            document.getElementById("stat-most-fail").textContent     = Number(mf.total_fail).toLocaleString() + " fails";
            document.getElementById("stat-most-fail-job").textContent = mf.job_name;
            document.getElementById("info-most-fail").title = `Job: ${{mf.job_name}} | Label: ${{mf.label_name}}`;
        }}
        document.getElementById("connectionBadge").innerHTML =
            '<div class="pulse" style="background:var(--accent)"></div>' +
            '<span id="connectionText">Static \u00b7 No API</span>';
        document.getElementById("lastRefresh").textContent =
            "Generated: " + new Date().toLocaleTimeString();
    }};

    window.fetchTable = function() {{
        let rows = [...STATIC_JOBS];
        if (currentView === "clean")  rows = rows.filter(j => j.build_status === 'SUCCESS');
        if (currentView === "failed") rows = rows.filter(j => j.build_status === 'FAILURE');
        if (currentView === "peak")   rows = [...rows].sort((a,b) => b.concurrency - a.concurrency);
        currentData = rows;
        renderTable(rows);
    }};

    window.loadLabelDetail = function(rowId, jobName, buildNumber) {{
        const inner = document.getElementById(`inner-${{rowId}}`);
        if (inner.dataset.loaded === "1") return;
        inner.dataset.loaded = "1";
        const labels = (STATIC_LABELS[jobName] || []).map(lb => ({{
            ...lb, response_codes: lb.response_codes || {{}}
        }}));
        if (!labels.length) {{
            inner.innerHTML = `<div class="detail-header">Transaction Breakdown · <b>${{jobName}}</b></div>
                <div class="no-label-data">No transaction data found.</div>`;
            return;
        }}
        const sla = getSLA();
        const slaBreaches = labels.filter(lb =>
            lb.avg_rt > sla.avg_rt || lb.p95 > sla.p95 || lb.error_percentage > sla.error);
        const slaPass = slaBreaches.length === 0;
        const slaBreachRows = slaBreaches.map(lb => {{
            const r = [];
            if (lb.avg_rt>sla.avg_rt)           r.push(`Avg RT ${{lb.avg_rt}}ms &gt; ${{sla.avg_rt}}ms`);
            if (lb.p95>sla.p95)                  r.push(`P95 ${{lb.p95}}ms &gt; ${{sla.p95}}ms`);
            if (lb.error_percentage>sla.error)   r.push(`Error ${{lb.error_percentage}}% &gt; ${{sla.error}}%`);
            return `<div style="display:flex;gap:10px;padding:3px 0;border-bottom:1px solid rgba(245,158,11,0.1)">
                <span style="color:var(--warning);min-width:180px;font-weight:600">${{lb.label_name}}</span>
                <span style="color:#bbb">${{r.join(' &nbsp;·&nbsp; ')}}</span></div>`;
        }}).join('');
        const slaBannerHtml = `<div style="font-family:var(--mono);font-size:0.72rem;
            background:${{slaPass?'rgba(16,185,129,0.06)&':'rgba(244,63,94,0.06)&'}};
            border:1px solid ${{slaPass?'rgba(16,185,129,0.3)':' rgba(244,63,94,0.3)'}};
            border-radius:6px;padding:10px 16px;margin-bottom:10px;">
            <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:${{slaPass?'0':'8px'}}">
                <span style="font-size:1.1rem">${{slaPass?'✅':'❌'}}</span>
                <span style="font-weight:700;font-size:0.82rem;color:${{slaPass?'var(--success)':'var(--danger)'}}">
                    JOB SLA: ${{slaPass?'PASS':'FAIL'}}</span>
                <span style="color:var(--muted)">|</span>
                <span style="color:#aaa">Avg RT ≤ ${{sla.avg_rt}}ms · P95 ≤ ${{sla.p95}}ms · Error ≤ ${{sla.error}}%</span>
                ${{!slaPass?`<span style="color:var(--warning)">⚠️ ${{slaBreaches.length}} labels breaching</span>`:''}}
            </div>
            ${{!slaPass?`<div style="margin-top:4px;padding-top:6px;
                border-top:1px solid rgba(244,63,94,0.15)">${{slaBreachRows}}</div>`:''}}
        </div>`;
        const rowsHtml = labels.map(lb => {{
            const isFail = lb.total_fail > 0;
            const lblFails = [];
            if (lb.avg_rt>sla.avg_rt)          lblFails.push("Avg RT");
            if (lb.p95>sla.p95)                 lblFails.push("P95");
            if (lb.error_percentage>sla.error)  lblFails.push("Error%");
            const lblSla = lblFails.length===0
                ? `<span class="sla-pass" style="font-size:0.65rem;padding:2px 7px">✔</span>`
                : `<span class="sla-fail" style="font-size:0.65rem;padding:2px 7px"
                    title="${{lblFails.join(', ')}} breached">✘ ${{lblFails.join(', ')}}</span>`;
            const rcHtml = Object.entries(lb.response_codes||{{}}).map(([code,cnt]) => {{
                const cls = code.startsWith("2")?"rc-2xx":code.startsWith("3")?"rc-3xx":
                            code.startsWith("4")?"rc-4xx":code.startsWith("5")?"rc-5xx":"rc-unk";
                return `<span class="rc-pill ${{cls}}">${{code}}:${{cnt}}</span>`;
            }}).join("")||`<span style="color:var(--muted)">—</span>`;
            const errHtml = lb.sample_errors
                ? `<span class="error-msg" title="${{lb.sample_errors}}">${{lb.sample_errors}}</span>`
                : `<span style="color:var(--muted)">—</span>`;
            const lrtClass  = lb.avg_rt<500?"rt-good":lb.avg_rt<1500?"rt-warn":"rt-bad";
            const lp95Class = lb.p95<800?"rt-good":lb.p95<2000?"rt-warn":"rt-bad";
            return `<tr class="${{isFail?'lbl-fail':'lbl-ok'}}">
                <td><div class="lbl-name">
                    <div class="dot ${{isFail?'dot-fail':'dot-ok'}}"></div>${{lb.label_name}}
                </div></td>
                <td>${{lb.total_requests}}</td>
                <td style="color:var(--success)">${{lb.total_succ}}</td>
                <td style="color:${{lb.total_fail>0?'var(--danger)':'var(--muted)'}}">
                    ${{lb.total_fail}}</td>
                <td>${{lb.error_percentage>0
                    ?`<span class="badge badge-danger">${{lb.error_percentage}}%</span>`
                    :`<span class="badge badge-success">0%</span>`}}</td>
                <td class="${{lrtClass}}">${{lb.avg_rt}} ms</td>
                <td style="color:var(--muted);font-family:var(--mono)">${{lb.p90}} ms</td>
                <td class="${{lp95Class}}">${{lb.p95}} ms</td>
                <td><div class="rc-pills">${{rcHtml}}</div></td>
                <td>${{lblSla}}</td>
                <td>${{errHtml}}</td>
            </tr>`;
        }}).join("");
        inner.innerHTML = `
            <div class="detail-header">Transaction Breakdown · <b>${{jobName}}</b>
                · Build #${{buildNumber}} &nbsp;·&nbsp;
                ${{labels.length}} transaction${{labels.length!==1?"s":""}}</div>
            ${{slaBannerHtml}}
            <table class="label-table"><thead><tr>
                <th style="width:16%">Transaction / Label</th>
                <th style="width:7%">Total</th><th style="width:6%">Pass</th>
                <th style="width:6%">Fail</th><th style="width:8%">Error %</th>
                <th style="width:9%">Avg RT</th><th style="width:7%">P90</th>
                <th style="width:7%">P95</th><th style="width:14%">Response Codes</th>
                <th style="width:8%">SLA</th><th style="width:12%">Error Message</th>
            </tr></thead><tbody>${{rowsHtml}}</tbody></table>`;
    }};

    fetchAll();
}});"""

# ── KEY: Replace original function bodies directly using regex ──
# window.override does NOT work with named function declarations.
# Must replace the actual function bodies in the template.
import re

content = TEMPLATE_PART1 + '    const API = null; // Static mode' + TEMPLATE_PART2 + TEMPLATE_PART3

content = re.sub(
    r'async function fetchStats\(\) \{.*?\n    \}',
    new_fetch_stats, content, flags=re.DOTALL
)
content = re.sub(
    r'async function fetchTable\(\) \{.*?\n    \}',
    new_fetch_table, content, flags=re.DOTALL
)
content = re.sub(
    r'async function loadLabelDetail\(.*?\n    \}',
    new_load_label, content, flags=re.DOTALL
)

# Update subtitle
content = content.replace(
    'Taurus · JMeter · SQLite · Flask API :5050',
    f'Static Dashboard · Generated {datetime.now().strftime("%Y-%m-%d %H:%M")} · No server required'
)

# ── Save ──
job_name_safe = list(labels_data.keys())[0].replace(' ', '_') if labels_data else 'dashboard'
output_path   = f'/mnt/user-data/outputs/load_dashboard_{job_name_safe}.html'
with open(output_path, 'w', encoding='utf-8') as f:
    f.write(content)
print(f"✅ Dashboard saved: {output_path}")
print(f"   Jobs: {len(jobs_data)} · Labels: {sum(len(v) for v in labels_data.values())}")
```

---

## Edge Cases

| Situation | Handling |
|---|---|
| Single CSV, no job name | Use filename stripped of _perf_result and .csv |
| Label with 0 total requests | Skip that label |
| All requests failed (succ=0) | avg_rt = 0, show 100% error |
| Missing perc_90.0 column | p90 = 0 silently |
| Multiple jobs | Parse each CSV, combine into all_jobs list |
