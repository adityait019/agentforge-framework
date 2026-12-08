import { apiJson, getToken } from "/dev/static/api.js";

function esc(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmtJson(val) {
  try {
    return JSON.stringify(val, null, 2);
  } catch {
    return String(val);
  }
}

export class EvalsView {
  constructor(root, ctx) {
    this.root = root;
    this.ctx = ctx;
    this.datasets = { cases: [], files: [], invalid_files: [] };
    this.runs = [];
    this.activeRun = null;
    this.selectedCaseId = null;
    this.selectedTrial = 1;
    this.compareSelection = [];
    this.compareResult = null;
    this.importModal = false;
    this.draftModal = null;
    this.regradeInfo = null;
    this.progress = null;
    this.form = {
      eval_type: "",
      tags: "",
      trials: 1,
      concurrency: 1,
      timeout_seconds: 30,
      gate_type: "all",
      use_hosted_agent: true,
    };
  }

  async init() {
    await Promise.all([this.refreshDatasets(), this.refreshRuns()]);
    if (this.runs.length > 0) {
      await this.selectRun(this.runs[0].run_id);
    } else {
      this.render();
    }
  }

  async refreshDatasets() {
    this.datasets = await apiJson("/dev/api/evals/datasets").catch(() => ({
      cases: [],
      files: [],
      invalid_files: [],
    }));
  }

  async refreshRuns() {
    const res = await apiJson("/dev/api/evals/runs?limit=50").catch(() => ({ runs: [] }));
    this.runs = res.runs || [];
  }

  async selectRun(runId) {
    this.compareResult = null;
    this.regradeInfo = null;
    this.activeRun = await apiJson(`/dev/api/evals/runs/${encodeURIComponent(runId)}`);
    const results = this.activeRun?.report?.results || [];
    this.selectedCaseId = results[0]?.case_id || null;
    this.selectedTrial = 1;
    this.render();
    if (this.activeRun?.status === "running") {
      this._followStream(runId);
    }
  }

  async _followStream(runId) {
    try {
      const resp = await fetch(`/dev/api/evals/runs/${encodeURIComponent(runId)}/stream`, {
        headers: { Authorization: `Bearer ${getToken()}` },
      });
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const frames = buf.split("\n\n");
        buf = frames.pop() || "";
        for (const frame of frames) {
          if (!frame.trim() || frame.startsWith(":")) continue;
          let evName = "message";
          let dataStr = "";
          for (const line of frame.split("\n")) {
            if (line.startsWith("event:")) evName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataStr += line.slice(5).trim();
          }
          const payload = dataStr ? JSON.parse(dataStr) : {};
          if (evName === "progress") {
            this.progress = payload;
            this.render();
          } else if (evName === "done" || evName === "cancelled" || evName === "stream_error") {
            this.progress = null;
            await this.refreshRuns();
            await this.selectRun(runId);
            return;
          }
        }
      }
    } catch {
      await this.refreshRuns();
      this.render();
    }
  }

  _matchingCaseCount() {
    let items = this.datasets.cases || [];
    if (this.form.eval_type) {
      items = items.filter((c) => c.eval_type === this.form.eval_type);
    }
    if (this.form.tags.trim()) {
      const wanted = this.form.tags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      items = items.filter((c) => wanted.some((w) => (c.tags || []).includes(w)));
    }
    return items.length;
  }

  async startRun(caseIds = null) {
    const payload = {
      case_ids: caseIds,
      eval_types: this.form.eval_type ? [this.form.eval_type] : null,
      tags: this.form.tags.trim()
        ? this.form.tags
            .split(",")
            .map((t) => t.trim())
            .filter(Boolean)
        : null,
      trials: Number(this.form.trials) || 1,
      concurrency: Number(this.form.concurrency) || 1,
      timeout_seconds: Number(this.form.timeout_seconds) || 30,
      gate_type: this.form.gate_type,
      use_hosted_agent: this.form.use_hosted_agent,
    };
    try {
      const res = await apiJson("/dev/api/evals/runs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      this.ctx.toast(`Started ${res.run_id} (${res.estimated_trials} trial(s))`);
      await this.refreshRuns();
      await this.selectRun(res.run_id);
    } catch (err) {
      this.ctx.toast(`Failed to start run: ${err.message}`);
    }
  }

  async cancelActiveRun() {
    if (!this.activeRun) return;
    await apiJson(`/dev/api/evals/runs/${encodeURIComponent(this.activeRun.run_id)}/cancel`, {
      method: "POST",
    });
    this.progress = null;
    await this.refreshRuns();
    await this.selectRun(this.activeRun.run_id);
  }

  async runCompare(a, b) {
    try {
      this.compareResult = await apiJson(
        `/dev/api/evals/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`,
      );
      this.render();
    } catch (err) {
      this.ctx.toast(`Compare failed: ${err.message}`);
    }
  }

  async regradeSelected() {
    if (!this.activeRun || !this.selectedCaseId) return;
    try {
      this.regradeInfo = await apiJson(
        `/dev/api/evals/runs/${encodeURIComponent(this.activeRun.run_id)}/cases/${encodeURIComponent(this.selectedCaseId)}/regrade`,
        { method: "POST", body: JSON.stringify({ trial_index: this.selectedTrial }) },
      );
      this.render();
    } catch (err) {
      this.ctx.toast(`Re-grade failed: ${err.message}`);
    }
  }

  async forkToPlayground() {
    if (!this.activeRun || !this.selectedCaseId) return;
    try {
      const res = await apiJson("/dev/api/evals/cases/fork-to-playground", {
        method: "POST",
        body: JSON.stringify({
          run_id: this.activeRun.run_id,
          case_id: this.selectedCaseId,
          trial_index: this.selectedTrial,
        }),
      });
      this.ctx.preferredSessionId = res.session_id;
      this.ctx.toast(`Seeded session ${res.session_id} (${res.events_copied} events)`);
      window.location.hash = "#/playground";
    } catch (err) {
      this.ctx.toast(`Fork failed: ${err.message}`);
    }
  }

  async draftFromSelectedTrial() {
    if (!this.activeRun || !this.selectedCaseId) return;
    try {
      const res = await apiJson("/dev/api/evals/cases/from-session", {
        method: "POST",
        body: JSON.stringify({
          run_id: this.activeRun.run_id,
          case_id: this.selectedCaseId,
          trial_index: this.selectedTrial,
        }),
      });
      this.draftModal = { yaml: res.yaml, savePath: `${res.case.id}.yaml` };
      this.render();
    } catch (err) {
      this.ctx.toast(`Draft failed: ${err.message}`);
    }
  }

  _renderLeftPane() {
    const casesHtml = (this.datasets.cases || []).length
      ? this.datasets.cases
          .map(
            (c) => `<div class="kv-card">
              <div class="kv-row">
                <strong style="overflow:hidden;text-overflow:ellipsis;">${esc(c.id)}</strong>
                <button class="mini" data-run-one="${esc(c.id)}">Run 1x</button>
              </div>
              <div class="session-meta">${esc(c.eval_type)} &middot; ${esc(c.category)}</div>
            </div>`,
          )
          .join("")
      : `<div class="empty">No YAML datasets found.</div>`;

    const runsHtml = this.runs.length
      ? this.runs
          .map((r) => {
            const active = this.activeRun?.run_id === r.run_id;
            const checked = this.compareSelection.includes(r.run_id) ? "checked" : "";
            const badgeCls =
              r.status === "running"
                ? "warn"
                : r.gate_passed === true
                  ? "ok"
                  : r.gate_passed === false || r.status === "failed"
                    ? "err"
                    : "";
            const scoreTxt = r.mean_score !== null && r.mean_score !== undefined ? `${(r.mean_score * 100).toFixed(0)}%` : r.status;
            return `<div class="session-item ${active ? "active" : ""}" data-select-run="${esc(r.run_id)}">
              <div style="display:flex;gap:6px;align-items:flex-start;min-width:0;flex:1;">
                <input type="checkbox" data-cmp-run="${esc(r.run_id)}" ${checked} style="margin-top:3px;" />
                <div style="min-width:0;flex:1;">
                  <div class="session-id">${esc(r.run_id)}</div>
                  <div class="session-meta">${r.completed_cases}/${r.total_cases} cases</div>
                </div>
              </div>
              <span class="pill ${badgeCls}">${esc(scoreTxt)}</span>
            </div>`;
          })
          .join("")
      : `<div class="empty">No runs yet.</div>`;

    const canCmp = this.compareSelection.length === 2;
    return `<aside class="sidebar">
      <div class="pane-head">
        <span class="pane-title">Runs</span>
        <div style="display:flex;gap:4px;">
          <button class="mini" id="btn-import-report">Import</button>
          <button class="mini ${canCmp ? "primary" : ""}" id="btn-compare-runs" ${canCmp ? "" : "disabled"}>Cmp (${this.compareSelection.length}/2)</button>
        </div>
      </div>
      <div class="scroll" style="max-height:42%;border-bottom:1px solid var(--border);">${runsHtml}</div>
      <div class="pane-head">
        <span class="pane-title">Datasets (${(this.datasets.cases || []).length})</span>
        <span class="pill ${(this.datasets.invalid_files || []).length ? "err" : "ok"}">${(this.datasets.invalid_files || []).length ? `${this.datasets.invalid_files.length} invalid` : "valid"}</span>
      </div>
      <div class="scroll">${casesHtml}</div>
    </aside>`;
  }

  _renderCenterPane() {
    const matchCount = this._matchingCaseCount();
    const estCalls = matchCount * (Number(this.form.trials) || 1);
    const liveWarn = this.form.use_hosted_agent
      ? `Calls hosted agent (${matchCount} cases × ${this.form.trials} trials = ${estCalls} run(s)). Use concurrency=1 for stateful agents.`
      : `Offline/dataset targets (${estCalls} trial(s)).`;

    const runControls = `<div style="padding:10px 14px;border-bottom:1px solid var(--border);background:var(--panel);display:flex;flex-direction:column;gap:8px;">
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
        <select id="ev-type">
          <option value="" ${this.form.eval_type === "" ? "selected" : ""}>All types</option>
          <option value="regression" ${this.form.eval_type === "regression" ? "selected" : ""}>regression</option>
          <option value="capability" ${this.form.eval_type === "capability" ? "selected" : ""}>capability</option>
        </select>
        <input id="ev-tags" type="text" placeholder="tags (comma-sep)" value="${esc(this.form.tags)}" style="width:140px;" />
        <input id="ev-trials" type="number" min="1" max="20" value="${this.form.trials}" title="Trials" style="width:64px;" />
        <input id="ev-conc" type="number" min="1" max="16" value="${this.form.concurrency}" title="Concurrency" style="width:64px;" />
        <select id="ev-gate">
          <option value="all" ${this.form.gate_type === "all" ? "selected" : ""}>gate: all</option>
          <option value="regression" ${this.form.gate_type === "regression" ? "selected" : ""}>gate: regression</option>
          <option value="capability" ${this.form.gate_type === "capability" ? "selected" : ""}>gate: capability</option>
        </select>
        <label class="session-meta" style="display:flex;align-items:center;gap:4px;">
          <input id="ev-hosted" type="checkbox" ${this.form.use_hosted_agent ? "checked" : ""} /> hosted agent
        </label>
        <button class="primary" id="btn-start-eval" ${matchCount === 0 ? "disabled" : ""}>Run Suite (${estCalls})</button>
        ${this.activeRun?.status === "running" ? `<button class="danger" id="btn-cancel-eval">Cancel</button>` : ""}
      </div>
      <div class="session-meta">${esc(liveWarn)}</div>
      ${this.progress ? `<div class="pill warn">Running: ${this.progress.completed_cases}/${this.progress.total_cases} (${esc(this.progress.case_id)})</div>` : ""}
    </div>`;

    if (this.compareResult) {
      const c = this.compareResult;
      const d = c.deltas || {};
      const regHtml = (c.regressions || [])
        .map((r) => `<div class="kv-card"><strong style="color:#f87171;">${esc(r.case_id)}</strong> (${r.baseline_score} &rarr; ${r.candidate_score})</div>`)
        .join("");
      const fixHtml = (c.fixes || [])
        .map((r) => `<div class="kv-card"><strong style="color:#34d399;">${esc(r.case_id)}</strong> (${r.baseline_score} &rarr; ${r.candidate_score})</div>`)
        .join("");
      return `<section class="chat-col">${runControls}<div class="scroll">
        <div class="kv-card">
          <div class="kv-row"><strong>Run Comparison</strong><span class="pill ${c.has_regression ? "err" : "ok"}">${c.has_regression ? "REGRESSION" : "NO REGRESSION"}</span></div>
          <div class="kv-row"><span class="muted">Mean score delta</span><strong>${(d.mean_score * 100).toFixed(1)}%</strong></div>
          <div class="kv-row"><span class="muted">Passed cases delta</span><strong>${d.passed_cases >= 0 ? "+" : ""}${d.passed_cases}</strong></div>
          <div class="kv-row"><span class="muted">Tokens delta</span><strong>${d.total_tokens >= 0 ? "+" : ""}${d.total_tokens}</strong></div>
        </div>
        <div class="pane-title" style="margin:10px 0 6px;">Regressions (${(c.regressions || []).length})</div>${regHtml || '<div class="muted">None</div>'}
        <div class="pane-title" style="margin:10px 0 6px;">Fixes (${(c.fixes || []).length})</div>${fixHtml || '<div class="muted">None</div>'}
      </div></section>`;
    }

    const report = this.activeRun?.report;
    if (!report) {
      return `<section class="chat-col">${runControls}<div class="empty">Select a run or start one above.</div></section>`;
    }

    const s = report.summary || {};
    const rows = (report.results || [])
      .map((r) => {
        const sel = r.case_id === this.selectedCaseId ? "selected" : "";
        return `<div class="wf-row ${sel} ${!r.passed ? "err-row" : ""}" data-select-case="${esc(r.case_id)}">
          <div class="wf-label">
            <span class="pill ${r.passed ? "ok" : "err"}">${r.passed ? "PASS" : "FAIL"}</span>
            <span class="wf-name">${esc(r.case_id)}</span>
            ${r.has_safety_violation ? `<span class="pill err">SAFETY</span>` : ""}
          </div>
          <div class="session-meta">score=${Number(r.score).toFixed(2)} &middot; pass@k=${r.pass_at_k} &middot; pass^k=${r.pass_pow_k} &middot; ${esc(r.primary_error_category)}</div>
          <div class="wf-dur">${Math.round((r.latency_sec || 0) * 1000)} ms</div>
        </div>`;
      })
      .join("");

    return `<section class="chat-col">${runControls}
      <div class="chat-toolbar">
        <div style="display:flex;gap:8px;align-items:center;">
          <span class="session-id">${esc(this.activeRun.run_id)}</span>
          <span class="pill ${this.activeRun.gate_passed ? "ok" : "err"}">Gate(${esc(this.activeRun.gate_type)}): ${this.activeRun.gate_passed ? "PASS" : `FAIL (exit ${this.activeRun.gate_exit_code})`}</span>
          <span class="pill">${s.passed_cases}/${s.total_cases} passed</span>
          <span class="pill">Mean ${(Number(s.mean_score || 0) * 100).toFixed(1)}%</span>
        </div>
      </div>
      <div class="scroll">${rows}</div>
    </section>`;
  }

  _renderRightPane() {
    const results = this.activeRun?.report?.results || [];
    const caseRes = results.find((r) => r.case_id === this.selectedCaseId);
    if (!caseRes) {
      return `<aside class="inspector"><div class="pane-head"><span class="pane-title">Case Detail</span></div><div class="empty">Select a case result to inspect grader verdicts.</div></aside>`;
    }

    const trials = caseRes.trials || [];
    const trial = trials.find((t) => t.trial_index === this.selectedTrial) || trials[0];
    const tracerId = trial?.trace?.metadata?.tracer_trace_id;
    const verdicts = (trial?.verdicts || caseRes.verdicts || [])
      .map(
        (v) => `<div class="kv-card">
          <div class="kv-row"><strong>${esc(v.grader_name)}</strong><span class="pill ${v.passed ? "ok" : "err"}">${Number(v.score).toFixed(2)}</span></div>
          ${v.rationale ? `<div class="session-meta" style="margin-bottom:4px;">${esc(v.rationale)}</div>` : ""}
          ${(v.assertions || [])
            .map(
              (a) =>
                `<div class="session-meta">${a.passed ? "&#10003;" : "&#10007;"} <strong>${esc(a.assertion_type)}</strong>: ${esc(a.message)}</div>`,
            )
            .join("")}
        </div>`,
      )
      .join("");

    const regradeHtml = this.regradeInfo
      ? `<div class="kv-card">
          <div class="kv-row"><strong>Offline Re-grade</strong><span class="pill warn">OutcomeGrader excluded</span></div>
          <div class="session-meta">Passed: ${this.regradeInfo.result.passed} &middot; Score: ${this.regradeInfo.result.score}</div>
        </div>`
      : "";

    return `<aside class="inspector">
      <div class="pane-head">
        <span class="pane-title">Case Detail</span>
        <div style="display:flex;gap:4px;">
          <button class="mini" id="btn-regrade-case">Re-grade</button>
          <button class="mini" id="btn-draft-yaml">Draft YAML</button>
          <button class="mini primary" id="btn-fork-playground">Debug in Playground</button>
        </div>
      </div>
      <div class="scroll">
        <div class="kv-card">
          <div class="kv-row"><strong>${esc(caseRes.case_id)}</strong><span class="pill ${caseRes.passed ? "ok" : "err"}">${caseRes.passed ? "PASS" : "FAIL"}</span></div>
          <div class="session-meta">Error category: ${esc(trial?.error_category || caseRes.primary_error_category)}</div>
          ${trials.length > 1 ? `<div style="margin-top:6px;"><label class="session-meta">Trial: </label><select id="sel-trial">${trials.map((t) => `<option value="${t.trial_index}" ${t.trial_index === (trial?.trial_index || 1) ? "selected" : ""}>Trial #${t.trial_index} (${t.passed ? "pass" : "fail"})</option>`).join("")}</select></div>` : ""}
          ${tracerId ? `<div style="margin-top:6px;"><a class="pill accent" href="#/traces/${esc(tracerId)}">Open Span Tree (${esc(tracerId.slice(0, 10))})</a></div>` : ""}
        </div>
        ${regradeHtml}
        ${verdicts}
      </div>
    </aside>`;
  }

  render() {
    const importHtml = this.importModal
      ? `<div class="modal-backdrop"><div class="modal">
          <h3>Import EvaluationReport JSON</h3>
          <textarea id="import-json-text" rows="8" placeholder="Paste JSON from evals_out/..."></textarea>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button id="cancel-import">Cancel</button>
            <button class="primary" id="confirm-import">Import</button>
          </div>
        </div></div>`
      : "";

    const draftHtml = this.draftModal
      ? `<div class="modal-backdrop"><div class="modal">
          <h3>Draft EvalCase YAML</h3>
          <textarea id="draft-yaml-text" rows="12">${esc(this.draftModal.yaml)}</textarea>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button id="close-draft">Close</button>
            <button class="primary" id="copy-draft">Copy YAML</button>
          </div>
        </div></div>`
      : "";

    this.root.innerHTML = `<div class="playground">${this._renderLeftPane()}${this._renderCenterPane()}${this._renderRightPane()}</div>${importHtml}${draftHtml}`;
    this._bindEvents();
  }

  _bindEvents() {
    this.root.querySelector("#ev-type")?.addEventListener("change", (e) => {
      this.form.eval_type = e.target.value;
      this.render();
    });
    this.root.querySelector("#ev-tags")?.addEventListener("input", (e) => {
      this.form.tags = e.target.value;
    });
    this.root.querySelector("#ev-trials")?.addEventListener("change", (e) => {
      this.form.trials = Number(e.target.value) || 1;
      this.render();
    });
    this.root.querySelector("#ev-conc")?.addEventListener("change", (e) => {
      this.form.concurrency = Number(e.target.value) || 1;
    });
    this.root.querySelector("#ev-gate")?.addEventListener("change", (e) => {
      this.form.gate_type = e.target.value;
    });
    this.root.querySelector("#ev-hosted")?.addEventListener("change", (e) => {
      this.form.use_hosted_agent = e.target.checked;
      this.render();
    });

    this.root.querySelector("#btn-start-eval")?.addEventListener("click", () => this.startRun(null));
    this.root.querySelector("#btn-cancel-eval")?.addEventListener("click", () => this.cancelActiveRun());

    this.root.querySelectorAll("[data-run-one]").forEach((btn) => {
      btn.addEventListener("click", () => this.startRun([btn.dataset.runOne]));
    });

    this.root.querySelectorAll("[data-select-run]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-cmp-run]")) return;
        this.selectRun(el.dataset.selectRun);
      });
    });

    this.root.querySelectorAll("[data-cmp-run]").forEach((cb) => {
      cb.addEventListener("click", (ev) => ev.stopPropagation());
      cb.addEventListener("change", () => {
        const id = cb.dataset.cmpRun;
        if (cb.checked) {
          if (this.compareSelection.length >= 2) this.compareSelection.shift();
          this.compareSelection.push(id);
        } else {
          this.compareSelection = this.compareSelection.filter((x) => x !== id);
        }
        this.render();
      });
    });

    this.root.querySelector("#btn-compare-runs")?.addEventListener("click", () => {
      if (this.compareSelection.length === 2) {
        this.runCompare(this.compareSelection[0], this.compareSelection[1]);
      }
    });

    this.root.querySelectorAll("[data-select-case]").forEach((el) => {
      el.addEventListener("click", () => {
        this.selectedCaseId = el.dataset.selectCase;
        this.selectedTrial = 1;
        this.regradeInfo = null;
        this.render();
      });
    });

    this.root.querySelector("#sel-trial")?.addEventListener("change", (e) => {
      this.selectedTrial = Number(e.target.value) || 1;
      this.regradeInfo = null;
      this.render();
    });

    this.root.querySelector("#btn-regrade-case")?.addEventListener("click", () => this.regradeSelected());
    this.root.querySelector("#btn-fork-playground")?.addEventListener("click", () => this.forkToPlayground());
    this.root.querySelector("#btn-draft-yaml")?.addEventListener("click", () => this.draftFromSelectedTrial());

    this.root.querySelector("#btn-import-report")?.addEventListener("click", () => {
      this.importModal = true;
      this.render();
    });
    this.root.querySelector("#cancel-import")?.addEventListener("click", () => {
      this.importModal = false;
      this.render();
    });
    this.root.querySelector("#confirm-import")?.addEventListener("click", async () => {
      try {
        const parsed = JSON.parse(this.root.querySelector("#import-json-text").value);
        const imported = await apiJson("/dev/api/evals/import", {
          method: "POST",
          body: JSON.stringify({ report: parsed, gate_type: this.form.gate_type }),
        });
        this.importModal = false;
        await this.refreshRuns();
        await this.selectRun(imported.run_id);
      } catch (err) {
        this.ctx.toast(`Import failed: ${err.message}`);
      }
    });

    this.root.querySelector("#close-draft")?.addEventListener("click", () => {
      this.draftModal = null;
      this.render();
    });
    this.root.querySelector("#copy-draft")?.addEventListener("click", async () => {
      const txt = this.root.querySelector("#draft-yaml-text").value;
      await navigator.clipboard?.writeText(txt);
      this.ctx.toast("YAML copied to clipboard");
    });
  }
}
