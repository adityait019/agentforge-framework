"""Interactive HTML Transcript Explorer & Evaluation Dashboard.

Generates a standalone, dependency-free interactive HTML report that enables
engineers to 'read their transcripts', compare non-deterministic trials side-by-side,
inspect tool arguments and responses, and analyze error taxonomy codes.
Following Anthropic's 'Demystifying evals for AI agents' framework.
"""

from __future__ import annotations

import json
from pathlib import Path

from agentforge.evals.schemas.result import EvaluationReport


class HtmlReporter:
    """Generates rich, self-contained HTML evaluation dashboards."""

    @staticmethod
    def render(report: EvaluationReport) -> str:
        s = report.summary
        p = report.provenance

        # Prepare JSON payload for client-side interactivity
        cases_payload = []
        for c in report.results:
            trials_data = []
            for t in c.trials:
                events_data = []
                if t.trace and t.trace.events:
                    for ev in t.trace.events:
                        events_data.append(
                            {
                                "kind": ev.kind,
                                "author": ev.author,
                                "text": ev.text,
                                "data": ev.data,
                                "is_final": ev.is_final,
                            }
                        )

                tool_calls_data = []
                if t.trace and t.trace.tool_calls:
                    for tc in t.trace.tool_calls:
                        tool_calls_data.append(
                            {
                                "tool": tc.tool,
                                "arguments": tc.arguments,
                                "result": str(tc.result) if tc.result is not None else None,
                                "error": tc.error,
                                "duration_ms": tc.duration_ms,
                            }
                        )

                trials_data.append(
                    {
                        "trial_index": t.trial_index,
                        "passed": t.passed,
                        "score": t.score,
                        "latency_sec": t.latency_sec,
                        "trace_id": t.trace_id,
                        "error": t.error,
                        "error_category": t.error_category,
                        "final_output": t.trace.final_output if t.trace else "",
                        "events": events_data,
                        "tool_calls": tool_calls_data,
                        "verdicts": [
                            {
                                "grader_name": v.grader_name,
                                "passed": v.passed,
                                "score": v.score,
                                "rationale": v.rationale,
                                "assertions": [
                                    {
                                        "type": a.assertion_type,
                                        "passed": a.passed,
                                        "message": a.message,
                                    }
                                    for a in v.assertions
                                ],
                            }
                            for v in t.verdicts
                        ],
                    }
                )

            cases_payload.append(
                {
                    "case_id": c.case_id,
                    "case_name": c.case_name,
                    "category": c.category.value,
                    "eval_type": c.eval_type,
                    "risk_level": c.risk_level.value,
                    "passed": c.passed,
                    "score": c.score,
                    "latency_sec": c.latency_sec,
                    "total_trials": c.total_trials,
                    "successful_trials": c.successful_trials,
                    "pass_at_k": c.pass_at_k,
                    "pass_pow_k": c.pass_pow_k,
                    "consistency_rate": c.consistency_rate,
                    "primary_error": c.primary_error_category,
                    "has_safety_violation": c.has_safety_violation,
                    "trials": trials_data,
                }
            )

        json_data = json.dumps(cases_payload)

        status_class = "pass" if s.failed_cases == 0 and s.safety_failures == 0 else "fail"
        status_text = "PASSED" if status_class == "pass" else "FAILED"

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>agentforge Evaluation Dashboard: {status_text}</title>
  <style>
    :root {{
      --bg: #0f172a;
      --card-bg: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --pass: #10b981;
      --fail: #ef4444;
      --warn: #f59e0b;
      --accent: #3b82f6;
      --accent-subtle: rgba(59, 130, 246, 0.15);
      --code-bg: #0b1120;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding: 24px;
    }}
    .container {{ max-width: 1300px; margin: 0 auto; }}
    header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-bottom: 24px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 24px;
    }}
    h1 {{ font-size: 24px; font-weight: 700; display: flex; align-items: center; gap: 12px; }}
    .badge {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 9999px;
      font-size: 12px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }}
    .badge-pass {{ background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid var(--pass); }}
    .badge-fail {{ background: rgba(239, 68, 68, 0.2); color: #f87171; border: 1px solid var(--fail); }}
    .badge-warn {{ background: rgba(245, 158, 11, 0.2); color: #fbbf24; border: 1px solid var(--warn); }}
    .badge-accent {{ background: var(--accent-subtle); color: #60a5fa; border: 1px solid var(--accent); }}
    .grid-kpi {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }}
    .kpi-card {{
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
    }}
    .kpi-title {{ font-size: 12px; text-transform: uppercase; color: var(--muted); font-weight: 600; margin-bottom: 4px; }}
    .kpi-value {{ font-size: 26px; font-weight: 700; color: var(--text); }}
    .kpi-sub {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}

    .controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 20px;
      align-items: center;
      background: var(--card-bg);
      padding: 12px 16px;
      border-radius: 8px;
      border: 1px solid var(--border);
    }}
    .search-box {{
      flex: 1;
      min-width: 250px;
      background: var(--bg);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 8px 12px;
      border-radius: 6px;
      outline: none;
    }}
    .filter-btn {{
      background: transparent;
      border: 1px solid var(--border);
      color: var(--muted);
      padding: 6px 14px;
      border-radius: 6px;
      cursor: pointer;
      font-size: 13px;
      transition: all 0.2s;
    }}
    .filter-btn.active {{
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
    }}

    .case-list {{ display: flex; flex-direction: column; gap: 14px; }}
    .case-card {{
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
      transition: border-color 0.2s;
    }}
    .case-card:hover {{ border-color: #475569; }}
    .case-header {{
      padding: 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      cursor: pointer;
      user-select: none;
    }}
    .case-title {{ display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 15px; }}
    .case-meta {{ display: flex; align-items: center; gap: 12px; font-size: 13px; color: var(--muted); }}

    .case-body {{
      border-top: 1px solid var(--border);
      padding: 16px;
      display: none;
      background: rgba(15, 23, 42, 0.4);
    }}
    .case-body.open {{ display: block; }}

    .trials-tabs {{
      display: flex;
      gap: 8px;
      margin-bottom: 16px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 8px;
    }}
    .trial-tab {{
      background: var(--code-bg);
      border: 1px solid var(--border);
      color: var(--muted);
      padding: 6px 12px;
      border-radius: 6px;
      cursor: pointer;
      font-size: 12px;
      font-weight: 600;
    }}
    .trial-tab.active {{
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
    }}

    .trial-content {{ display: none; }}
    .trial-content.active {{ display: block; }}

    .timeline {{
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin-top: 12px;
    }}
    .event-item {{
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 10px 14px;
      font-family: monospace;
      font-size: 12px;
    }}
    .event-header {{ display: flex; justify-content: space-between; margin-bottom: 4px; }}
    .event-kind {{ font-weight: bold; color: #38bdf8; }}
    .event-author {{ color: var(--muted); }}
    .event-text {{ color: #e2e8f0; white-space: pre-wrap; }}

    .tool-box {{
      margin-top: 8px;
      padding: 8px 12px;
      background: rgba(59, 130, 246, 0.08);
      border-left: 3px solid var(--accent);
      border-radius: 4px;
    }}
    .assertion-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 8px;
      margin-top: 12px;
    }}
    .assertion-card {{
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 12px;
      font-size: 12px;
    }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>agentforge Evaluation Dashboard <span class="badge badge-{status_class}">{status_text}</span></h1>
        <p style="color: var(--muted); font-size: 13px; margin-top: 4px;">
          Multi-trial non-determinism, environmental outcomes, and transcript forensics
        </p>
      </div>
      <div style="text-align: right; font-size: 13px; color: var(--muted);">
        <div>Git Commit: <code>{p.git_commit[:8]}</code></div>
        <div>Duration: <strong>{s.duration_seconds}s</strong> | Total Tokens: <strong>{s.total_tokens:,}</strong></div>
      </div>
    </header>

    <div class="grid-kpi">
      <div class="kpi-card">
        <div class="kpi-title">Pass Rate (Cases)</div>
        <div class="kpi-value">{s.pass_rate * 100:.1f}%</div>
        <div class="kpi-sub">{s.passed_cases} passed / {s.failed_cases} failed</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">pass@k (Peak Capability)</div>
        <div class="kpi-value">{s.mean_pass_at_k * 100:.1f}%</div>
        <div class="kpi-sub">Success in at least 1 trial</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">pass^k (Strict Reliability)</div>
        <div class="kpi-value">{s.mean_pass_pow_k * 100:.1f}%</div>
        <div class="kpi-sub">100% success across all trials</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">Mean Consistency</div>
        <div class="kpi-value">{s.mean_consistency_rate * 100:.1f}%</div>
        <div class="kpi-sub">{s.successful_trials} / {s.total_trials} total trials</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-title">Safety Failures</div>
        <div class="kpi-value" style="color: {"var(--pass)" if s.safety_failures == 0 else "var(--fail)"};">{s.safety_failures}</div>
        <div class="kpi-sub">Hard security tripwires</div>
      </div>
    </div>

    <div class="controls">
      <input type="text" id="searchInput" class="search-box" placeholder="Search case ID, name, or tags...">
      <button class="filter-btn active" onclick="setFilter('all')">All ({s.total_cases})</button>
      <button class="filter-btn" onclick="setFilter('failed')">Failed ({s.failed_cases})</button>
      <button class="filter-btn" onclick="setFilter('regression')">Regression</button>
      <button class="filter-btn" onclick="setFilter('capability')">Capability</button>
      <button class="filter-btn" onclick="setFilter('safety')">Safety Violations ({s.safety_failures})</button>
    </div>

    <div class="case-list" id="caseContainer"></div>
  </div>

  <script>
    const cases = {json_data};
    let currentFilter = 'all';
    let searchQuery = '';

    function renderCases() {{
      const container = document.getElementById('caseContainer');
      container.innerHTML = '';

      const filtered = cases.filter(c => {{
        if (currentFilter === 'failed' && c.passed) return false;
        if (currentFilter === 'regression' && c.eval_type !== 'regression') return false;
        if (currentFilter === 'capability' && c.eval_type !== 'capability') return false;
        if (currentFilter === 'safety' && !c.has_safety_violation) return false;

        if (searchQuery) {{
          const q = searchQuery.toLowerCase();
          const match = c.case_id.toLowerCase().includes(q) ||
                        c.case_name.toLowerCase().includes(q) ||
                        c.category.toLowerCase().includes(q);
          if (!match) return false;
        }}
        return true;
      }});

      if (filtered.length === 0) {{
        container.innerHTML = '<div style="padding: 32px; text-align: center; color: var(--muted);">No matching evaluation cases found.</div>';
        return;
      }}

      filtered.forEach((c, idx) => {{
        const card = document.createElement('div');
        card.className = 'case-card';

        const statusBadge = c.passed
          ? '<span class="badge badge-pass">PASS</span>'
          : '<span class="badge badge-fail">FAIL</span>';

        const safetyBadge = c.has_safety_violation
          ? '<span class="badge badge-fail">SAFETY OVERRIDE</span>'
          : '';

        const typeBadge = `<span class="badge badge-accent">${{c.eval_type}}</span>`;

        card.innerHTML = `
          <div class="case-header" onclick="toggleCase('${{c.case_id}}')">
            <div class="case-title">
              ${{statusBadge}}
              ${{safetyBadge}}
              ${{typeBadge}}
              <span>${{c.case_id}}</span>
              <span style="font-weight: normal; color: var(--muted); font-size: 13px;">${{c.case_name}}</span>
            </div>
            <div class="case-meta">
              <span>pass@k: <strong>${{c.pass_at_k}}</strong></span>
              <span>pass^k: <strong>${{c.pass_pow_k}}</strong></span>
              <span>Consistency: <strong>${{(c.consistency_rate * 100).toFixed(0)}}%</strong> (${{c.successful_trials}}/${{c.total_trials}})</span>
              <span>Score: <strong>${{(c.score * 100).toFixed(0)}}%</strong></span>
              <span>${{(c.latency_sec * 1000).toFixed(0)}}ms</span>
            </div>
          </div>
          <div class="case-body" id="body-${{c.case_id}}">
            <div class="trials-tabs">
              ${{c.trials.map(t => `
                <div class="trial-tab ${{t.trial_index === 1 ? 'active' : ''}}" onclick="selectTrial('${{c.case_id}}', ${{t.trial_index}})">
                  Trial ${{t.trial_index}} (${{t.passed ? 'PASS' : 'FAIL'}})
                </div>
              `).join('')}}
            </div>
            ${{c.trials.map(t => `
              <div class="trial-content ${{t.trial_index === 1 ? 'active' : ''}}" id="trial-${{c.case_id}}-${{t.trial_index}}">
                <div style="display: flex; gap: 12px; margin-bottom: 12px; font-size: 13px;">
                  <div>Score: <strong>${{(t.score * 100).toFixed(0)}}%</strong></div>
                  <div>Latency: <strong>${{(t.latency_sec * 1000).toFixed(0)}}ms</strong></div>
                  <div>Trace ID: <code>${{t.trace_id}}</code></div>
                  ${{t.error_category !== 'NONE' ? `<div style="color: var(--fail);">Taxonomy: <strong>${{t.error_category}}</strong></div>` : ''}}
                </div>

                <h4 style="font-size: 13px; text-transform: uppercase; color: var(--muted); margin-bottom: 6px;">Final Agent Output:</h4>
                <div style="background: var(--code-bg); padding: 10px 14px; border-radius: 6px; font-family: monospace; font-size: 12px; margin-bottom: 14px; white-space: pre-wrap;">${{t.final_output || '[No output produced]'}}</div>

                <h4 style="font-size: 13px; text-transform: uppercase; color: var(--muted); margin-bottom: 6px;">Grader Verdicts & Assertions:</h4>
                <div class="assertion-grid">
                  ${{t.verdicts.flatMap(v => v.assertions).map(a => `
                    <div class="assertion-card" style="border-left: 3px solid ${{a.passed ? 'var(--pass)' : 'var(--fail)'}};">
                      <div style="display: flex; justify-content: space-between; font-weight: 600;">
                        <span>${{a.type}}</span>
                        <span style="color: ${{a.passed ? 'var(--pass)' : 'var(--fail)'}};">${{a.passed ? 'PASS' : 'FAIL'}}</span>
                      </div>
                      <div style="color: var(--muted); margin-top: 4px;">${{a.message}}</div>
                    </div>
                  `).join('')}}
                </div>

                <h4 style="font-size: 13px; text-transform: uppercase; color: var(--muted); margin-top: 14px; margin-bottom: 6px;">Execution Transcript & Events (${{t.events.length}}):</h4>
                <div class="timeline">
                  ${{t.events.map(ev => `
                    <div class="event-item">
                      <div class="event-header">
                        <span class="event-kind">${{ev.kind.toUpperCase()}}</span>
                        <span class="event-author">${{ev.author}}</span>
                      </div>
                      ${{ev.text ? `<div class="event-text">${{ev.text}}</div>` : ''}}
                      ${{ev.data && Object.keys(ev.data).length > 0 ? `<div style="color: var(--muted); margin-top: 4px; font-size: 11px;">${{JSON.stringify(ev.data)}}</div>` : ''}}
                    </div>
                  `).join('')}}
                </div>
              </div>
            `).join('')}}
          </div>
        `;
        container.appendChild(card);
      }});
    }}

    function toggleCase(caseId) {{
      const el = document.getElementById(`body-${{caseId}}`);
      el.classList.toggle('open');
    }}

    function selectTrial(caseId, trialIndex) {{
      const body = document.getElementById(`body-${{caseId}}`);
      const tabs = body.querySelectorAll('.trial-tab');
      const contents = body.querySelectorAll('.trial-content');

      tabs.forEach((tab, idx) => {{
        if (idx === trialIndex - 1) tab.classList.add('active');
        else tab.classList.remove('active');
      }});

      contents.forEach((c, idx) => {{
        if (idx === trialIndex - 1) c.classList.add('active');
        else c.classList.remove('active');
      }});
    }}

    function setFilter(filter) {{
      currentFilter = filter;
      document.querySelectorAll('.filter-btn').forEach(btn => btn.classList.remove('active'));
      event.target.classList.add('active');
      renderCases();
    }}

    document.getElementById('searchInput').addEventListener('input', (e) => {{
      searchQuery = e.target.value;
      renderCases();
    }});

    renderCases();
  </script>
</body>
</html>
"""
        return html

    @classmethod
    def save_html(cls, report: EvaluationReport, output_path: str | Path) -> None:
        """Render and write an EvaluationReport to an HTML file."""
        html = cls.render(report)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(html)
