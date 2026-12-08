import { apiJson } from "/dev/static/api.js";

function esc(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmtJson(val) {
  if (typeof val === "string") return val;
  try {
    return JSON.stringify(val, null, 2);
  } catch {
    return String(val);
  }
}

function fmtCost(cost) {
  if (cost === null || cost === undefined) return "unpriced";
  return `$${Number(cost).toFixed(6)}`;
}

function hasRedaction(obj) {
  try {
    return JSON.stringify(obj).includes("[REDACTED]");
  } catch {
    return false;
  }
}

function hasTruncation(attrs) {
  const p = attrs?.["gen_ai.prompt"];
  if (!p) return false;
  const txt = typeof p === "string" ? p : JSON.stringify(p);
  return txt.includes("omitted)") || txt.includes("... [truncated");
}

function buildSpanTree(spans) {
  const byId = new Map();
  const children = new Map();
  for (const s of spans) {
    byId.set(s.span_id, s);
    children.set(s.span_id, []);
  }
  const roots = [];
  for (const s of spans) {
    const pid = s.parent_span_id;
    if (pid && byId.has(pid)) {
      children.get(pid).push(s);
    } else {
      roots.push(s);
    }
  }
  const ordered = [];
  function walk(node, depth) {
    ordered.push({ span: node, depth });
    const kids = children.get(node.span_id) || [];
    for (const k of kids) walk(k, depth + 1);
  }
  for (const r of roots) walk(r, 0);
  return ordered;
}

export class TracesView {
  constructor(root, ctx, routeHash) {
    this.root = root;
    this.ctx = ctx;
    this.traces = [];
    this.activeTrace = null;
    this.sessionEventsBySpan = new Map();
    this.selectedSpanId = null;
    this.childEvents = null;
    this.compareSelection = [];
    this.compareResult = null;
    this.filters = { status: "", session_id: "", sinceHours: "" };
    this._parseRoute(routeHash);
  }

  _parseRoute(hash) {
    this.initialTraceId = null;
    this.initialSpanId = null;
    this.initialCompare = null;
    const raw = (hash || "").replace(/^#\/traces\/?/, "");
    if (!raw) return;
    const [pathPart, queryPart] = raw.split("?", 2);
    const params = new URLSearchParams(queryPart || "");
    if (pathPart === "compare") {
      const a = params.get("a");
      const b = params.get("b");
      if (a && b) this.initialCompare = [a, b];
      return;
    }
    if (pathPart) {
      this.initialTraceId = decodeURIComponent(pathPart);
      this.initialSpanId = params.get("span");
    }
  }

  async init() {
    await this.refreshTraces();
    if (this.initialCompare) {
      await this.runCompare(this.initialCompare[0], this.initialCompare[1]);
    } else if (this.initialTraceId) {
      await this.selectTrace(this.initialTraceId, this.initialSpanId);
    } else if (this.traces.length > 0) {
      await this.selectTrace(this.traces[0].trace_id, null);
    } else {
      this.render();
    }
  }

  async refreshTraces() {
    const qs = new URLSearchParams({ limit: "100" });
    if (this.filters.status) qs.set("status", this.filters.status);
    if (this.filters.session_id.trim()) qs.set("session_id", this.filters.session_id.trim());
    if (this.filters.sinceHours) {
      const ms = Number(this.filters.sinceHours) * 3600 * 1000;
      qs.set("since", new Date(Date.now() - ms).toISOString());
    }
    try {
      const res = await apiJson(`/dev/api/traces?${qs.toString()}`);
      this.traces = res.traces || [];
    } catch (err) {
      this.traces = [];
      this.ctx.toast(`Trace store unavailable: ${err.message}`);
    }
  }

  async selectTrace(traceId, spanId = null) {
    this.compareResult = null;
    this.childEvents = null;
    this.sessionEventsBySpan = new Map();
    try {
      this.activeTrace = await apiJson(`/dev/api/traces/${encodeURIComponent(traceId)}`);
      const spans = this.activeTrace.spans || [];
      this.selectedSpanId = spanId && spans.some((s) => s.span_id === spanId) ? spanId : spans[0]?.span_id || null;

      if (this.activeTrace.session_id) {
        const sid = this.activeTrace.session_id;
        const evPath = sid.includes(":child:")
          ? `/dev/api/sessions/${encodeURIComponent(sid)}/child-events`
          : `/v1/sessions/${encodeURIComponent(sid)}/events?limit=500`;
        const evRes = await apiJson(evPath).catch(() => ({ events: [] }));
        for (const ev of evRes.events || []) {
          if (ev.span_id) {
            if (!this.sessionEventsBySpan.has(ev.span_id)) {
              this.sessionEventsBySpan.set(ev.span_id, []);
            }
            this.sessionEventsBySpan.get(ev.span_id).push(ev);
          }
        }
      }
    } catch (err) {
      this.activeTrace = null;
      this.ctx.toast(`Could not load trace: ${err.message}`);
    }
    this.render();
  }

  async runCompare(a, b) {
    try {
      this.compareResult = await apiJson(
        `/dev/api/traces/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`,
      );
      this.activeTrace = null;
    } catch (err) {
      this.ctx.toast(`Compare failed: ${err.message}`);
    }
    this.render();
  }

  async loadChildSession(childSessionId) {
    try {
      this.childEvents = await apiJson(
        `/dev/api/sessions/${encodeURIComponent(childSessionId)}/child-events`,
      );
    } catch (err) {
      this.ctx.toast(`Child session unavailable: ${err.message}`);
    }
    this.render();
  }

  exportTraceJson() {
    if (!this.activeTrace) return;
    const blob = new Blob([JSON.stringify(this.activeTrace.spans || [], null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `trace-${this.activeTrace.trace_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  _renderTraceList() {
    if (!this.traces.length) {
      return `<div class="empty">No traces match the current filters.</div>`;
    }
    return this.traces
      .map((t) => {
        const active = this.activeTrace?.trace_id === t.trace_id;
        const checked = this.compareSelection.includes(t.trace_id) ? "checked" : "";
        const pillCls = t.status === "error" ? "err" : "ok";
        return `<div class="session-item ${active ? "active" : ""}" data-select-trace="${esc(t.trace_id)}">
          <div style="display:flex;gap:8px;align-items:flex-start;min-width:0;flex:1;">
            <input type="checkbox" data-cmp-id="${esc(t.trace_id)}" ${checked} style="margin-top:3px;" />
            <div style="min-width:0;flex:1;">
              <div class="session-id">${esc(t.root_name || t.trace_id)}</div>
              <div class="session-meta">${t.duration_ms} ms &middot; ${t.span_count} spans &middot; ${t.total_tokens} tok</div>
              ${t.session_id ? `<div class="session-meta">${esc(t.session_id)}</div>` : ""}
            </div>
          </div>
          <span class="pill ${pillCls}">${esc(t.status)}</span>
        </div>`;
      })
      .join("");
  }

  _renderWaterfall() {
    if (this.compareResult) return this._renderCompareView();
    if (!this.activeTrace) {
      return `<div class="empty">Select a trace on the left to inspect its span waterfall.</div>`;
    }
    const spans = this.activeTrace.spans || [];
    if (!spans.length) return `<div class="empty">Trace has no spans.</div>`;

    const starts = spans.map((s) => Date.parse(s.start_time)).filter((n) => !Number.isNaN(n));
    const ends = spans.map((s) => Date.parse(s.end_time || s.start_time)).filter((n) => !Number.isNaN(n));
    const minStart = Math.min(...starts);
    const maxEnd = Math.max(...ends, minStart + 1);
    const totalMs = Math.max(1, maxEnd - minStart);

    const rows = buildSpanTree(spans)
      .map(({ span, depth }) => {
        const sStart = Date.parse(span.start_time) || minStart;
        const sEnd = Date.parse(span.end_time || span.start_time) || sStart;
        const leftPct = Math.max(0, Math.min(98, ((sStart - minStart) / totalMs) * 100));
        const widthPct = Math.max(2, Math.min(100 - leftPct, ((sEnd - sStart) / totalMs) * 100));
        const selected = span.span_id === this.selectedSpanId ? "selected" : "";
        const errCls = span.status === "error" ? "err-row" : "";
        return `<div class="wf-row ${selected} ${errCls}" data-select-span="${esc(span.span_id)}">
          <div class="wf-label" style="padding-left:${depth * 14 + 8}px;">
            <span class="kind-dot kind-${esc(span.kind)}"></span>
            <span class="wf-name">${esc(span.name)}</span>
            <span class="pill">${esc(span.kind)}</span>
          </div>
          <div class="wf-track">
            <div class="wf-bar kind-${esc(span.kind)} ${span.status === "error" ? "bar-err" : ""}" style="left:${leftPct.toFixed(2)}%;width:${widthPct.toFixed(2)}%;"></div>
          </div>
          <div class="wf-dur">${span.duration_ms !== null && span.duration_ms !== undefined ? `${Number(span.duration_ms).toFixed(1)} ms` : "-"}</div>
        </div>`;
      })
      .join("");

    return `<div class="chat-toolbar">
      <div style="display:flex;gap:8px;align-items:center;min-width:0;">
        <span class="session-id">${esc(this.activeTrace.trace_id)}</span>
        <span class="pill ${this.activeTrace.status === "error" ? "err" : "ok"}">${esc(this.activeTrace.status)}</span>
        <span class="pill">${this.activeTrace.duration_ms} ms</span>
        <span class="pill">${this.activeTrace.total_tokens} tok</span>
        <span class="pill">${fmtCost(this.activeTrace.cost_usd)}</span>
      </div>
      <button class="mini" id="btn-export-trace">Export JSON</button>
    </div>
    <div class="scroll">${rows}</div>`;
  }

  _renderCompareView() {
    const cmp = this.compareResult;
    const d = cmp.deltas || {};
    const stepRows = (cmp.tool_sequence_diff || [])
      .map(
        (st) => `<div class="kv-card">
          <div class="kv-row">
            <strong>Step ${st.step + 1}</strong>
            <span class="pill ${st.matched ? "ok" : "warn"}">${st.matched ? "matched" : "diff"}</span>
          </div>
          <div class="kv-row"><span class="muted">A:</span><span>${esc(st.a ? `${st.a.name} (${st.a.status}, ${st.a.duration_ms ?? "-"} ms)` : "—")}</span></div>
          <div class="kv-row"><span class="muted">B:</span><span>${esc(st.b ? `${st.b.name} (${st.b.status}, ${st.b.duration_ms ?? "-"} ms)` : "—")}</span></div>
        </div>`,
      )
      .join("");

    return `<div class="chat-toolbar">
      <div><strong>Trace Diff:</strong> <span class="session-id">${esc(cmp.a.trace_id.slice(0, 10))}</span> vs <span class="session-id">${esc(cmp.b.trace_id.slice(0, 10))}</span></div>
      <button class="mini" id="btn-exit-compare">Back to Trace</button>
    </div>
    <div class="scroll">
      <div class="kv-card">
        <div class="kv-row"><span class="muted">Duration delta (B - A)</span><strong>${d.duration_ms >= 0 ? "+" : ""}${d.duration_ms} ms</strong></div>
        <div class="kv-row"><span class="muted">Span delta</span><strong>${d.span_count >= 0 ? "+" : ""}${d.span_count}</strong></div>
        <div class="kv-row"><span class="muted">Error delta</span><strong>${d.error_count >= 0 ? "+" : ""}${d.error_count}</strong></div>
        <div class="kv-row"><span class="muted">Token delta</span><strong>${d.total_tokens >= 0 ? "+" : ""}${d.total_tokens}</strong></div>
        <div class="kv-row"><span class="muted">Cost delta</span><strong>${d.cost_usd !== null && d.cost_usd !== undefined ? `${d.cost_usd >= 0 ? "+" : ""}${fmtCost(d.cost_usd)}` : "unpriced"}</strong></div>
      </div>
      <div class="pane-title" style="margin:10px 0 6px;">Tool Sequence Diff</div>
      ${stepRows || '<div class="empty">Neither trace invoked tools.</div>'}
    </div>`;
  }

  _renderDrawer() {
    if (!this.activeTrace || !this.selectedSpanId) {
      return `<div class="empty">Select a span to inspect prompt, arguments, result, and events.</div>`;
    }
    const span = (this.activeTrace.spans || []).find((s) => s.span_id === this.selectedSpanId);
    if (!span) return `<div class="empty">Span not found.</div>`;

    const attrs = span.attributes || {};
    const joinedEvents = this.sessionEventsBySpan.get(span.span_id) || [];
    const childSid = attrs["agentforge.child_session_id"];

    const badges = [];
    if (hasTruncation(attrs)) badges.push(`<span class="pill warn">Truncated (omitted)</span>`);
    if (hasRedaction(attrs)) badges.push(`<span class="pill accent">Redacted</span>`);

    const promptVal = attrs["gen_ai.prompt"];
    const compVal = attrs["gen_ai.completion"];
    const toolArgs = attrs["agentforge.tool.arguments"];
    const toolRes = attrs["agentforge.tool.result"];

    const childBtn = childSid
      ? `<div class="kv-card">
          <div class="kv-row"><strong>Sub-agent Session</strong><span class="pill accent">${esc(childSid)}</span></div>
          <button class="mini primary" id="btn-load-child" data-child-sid="${esc(childSid)}" style="margin-top:6px;">Inspect Child Session Events</button>
        </div>`
      : "";

    const childHtml = this.childEvents
      ? `<div class="kv-card">
          <div class="kv-row"><strong>Child Events (${(this.childEvents.events || []).length})</strong></div>
          <pre>${esc(fmtJson(this.childEvents.events || []))}</pre>
        </div>`
      : "";

    const fallbackHtml =
      !promptVal && !compVal && !toolRes && joinedEvents.length
        ? `<div class="kv-card">
            <div class="kv-row"><strong>Joined Session Events</strong><span class="pill">capture fallback</span></div>
            <pre>${esc(fmtJson(joinedEvents))}</pre>
          </div>`
        : "";

    const eventsHtml = (span.events || []).length
      ? `<div class="kv-card"><strong>Span Events (${span.events.length})</strong><pre>${esc(fmtJson(span.events))}</pre></div>`
      : "";

    return `<div class="kv-card">
      <div class="kv-row"><strong>${esc(span.name)}</strong><span class="pill ${span.status === "error" ? "err" : "ok"}">${esc(span.status)}</span></div>
      <div class="session-meta">kind=${esc(span.kind)} &middot; duration=${span.duration_ms ?? "-"} ms</div>
      <div class="session-meta">span_id=${esc(span.span_id)}</div>
      ${badges.length ? `<div style="display:flex;gap:6px;margin-top:6px;">${badges.join("")}</div>` : ""}
      ${span.status_message ? `<div style="color:#fca5a5;margin-top:6px;">${esc(span.status_message)}</div>` : ""}
    </div>
    ${childBtn}
    ${childHtml}
    ${promptVal !== undefined ? `<div class="kv-card"><strong>Prompt</strong><pre>${esc(fmtJson(promptVal))}</pre></div>` : ""}
    ${compVal !== undefined ? `<div class="kv-card"><strong>Completion</strong><pre>${esc(fmtJson(compVal))}</pre></div>` : ""}
    ${toolArgs !== undefined ? `<div class="kv-card"><strong>Tool Arguments</strong><pre>${esc(fmtJson(toolArgs))}</pre></div>` : ""}
    ${toolRes !== undefined ? `<div class="kv-card"><strong>Tool Result</strong><pre>${esc(fmtJson(toolRes))}</pre></div>` : ""}
    ${fallbackHtml}
    ${eventsHtml}
    <div class="kv-card"><strong>All Attributes</strong><pre>${esc(fmtJson(attrs))}</pre></div>`;
  }

  render() {
    const canCompare = this.compareSelection.length === 2;
    this.root.innerHTML = `<div class="playground">
      <aside class="sidebar">
        <div class="pane-head">
          <span class="pane-title">Traces</span>
          <button class="mini ${canCompare ? "primary" : ""}" id="btn-compare-traces" ${canCompare ? "" : "disabled"}>Compare (${this.compareSelection.length}/2)</button>
        </div>
        <div style="padding:8px;border-bottom:1px solid var(--border);display:flex;flex-direction:column;gap:6px;">
          <input id="tr-filter-session" type="text" placeholder="Filter session_id..." value="${esc(this.filters.session_id)}" />
          <div style="display:flex;gap:6px;">
            <select id="tr-filter-status" style="flex:1;">
              <option value="" ${this.filters.status === "" ? "selected" : ""}>All status</option>
              <option value="ok" ${this.filters.status === "ok" ? "selected" : ""}>OK only</option>
              <option value="error" ${this.filters.status === "error" ? "selected" : ""}>Errors only</option>
            </select>
            <select id="tr-filter-since" style="flex:1;">
              <option value="" ${this.filters.sinceHours === "" ? "selected" : ""}>Any time</option>
              <option value="0.25" ${this.filters.sinceHours === "0.25" ? "selected" : ""}>Last 15m</option>
              <option value="1" ${this.filters.sinceHours === "1" ? "selected" : ""}>Last 1h</option>
              <option value="24" ${this.filters.sinceHours === "24" ? "selected" : ""}>Last 24h</option>
            </select>
          </div>
          <button class="mini" id="btn-refresh-traces">Apply / Refresh</button>
        </div>
        <div class="scroll">${this._renderTraceList()}</div>
      </aside>

      <section class="chat-col">${this._renderWaterfall()}</section>

      <aside class="inspector">
        <div class="pane-head"><span class="pane-title">Span Inspector</span></div>
        <div class="scroll">${this._renderDrawer()}</div>
      </aside>
    </div>`;

    this._bindEvents();
  }

  _bindEvents() {
    this.root.querySelector("#btn-refresh-traces")?.addEventListener("click", async () => {
      this.filters.session_id = this.root.querySelector("#tr-filter-session").value;
      this.filters.status = this.root.querySelector("#tr-filter-status").value;
      this.filters.sinceHours = this.root.querySelector("#tr-filter-since").value;
      await this.refreshTraces();
      this.render();
    });

    this.root.querySelector("#btn-compare-traces")?.addEventListener("click", () => {
      if (this.compareSelection.length === 2) {
        this.runCompare(this.compareSelection[0], this.compareSelection[1]);
      }
    });

    this.root.querySelector("#btn-exit-compare")?.addEventListener("click", () => {
      this.compareResult = null;
      if (this.traces.length) {
        this.selectTrace(this.traces[0].trace_id, null);
      } else {
        this.render();
      }
    });

    this.root.querySelector("#btn-export-trace")?.addEventListener("click", () => this.exportTraceJson());

    this.root.querySelector("#btn-load-child")?.addEventListener("click", (ev) => {
      this.loadChildSession(ev.target.dataset.childSid);
    });

    this.root.querySelectorAll("[data-cmp-id]").forEach((cb) => {
      cb.addEventListener("click", (ev) => ev.stopPropagation());
      cb.addEventListener("change", () => {
        const id = cb.dataset.cmpId;
        if (cb.checked) {
          if (this.compareSelection.length >= 2) this.compareSelection.shift();
          this.compareSelection.push(id);
        } else {
          this.compareSelection = this.compareSelection.filter((x) => x !== id);
        }
        this.render();
      });
    });

    this.root.querySelectorAll("[data-select-trace]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-cmp-id]")) return;
        this.selectTrace(el.dataset.selectTrace, null);
      });
    });

    this.root.querySelectorAll("[data-select-span]").forEach((el) => {
      el.addEventListener("click", () => {
        this.selectedSpanId = el.dataset.selectSpan;
        this.childEvents = null;
        this.render();
      });
    });
  }
}
