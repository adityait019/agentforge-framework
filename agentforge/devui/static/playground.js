import { apiJson, streamSSE } from "/dev/static/api.js";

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

export class PlaygroundView {
  constructor(root, ctx) {
    this.root = root;
    this.ctx = ctx;
    this.sessions = [];
    this.activeSessionId = null;
    this.events = [];
    this.pending = [];
    this.sessionState = {};
    this.jobs = [];
    this.forkPoints = [];
    this.inspectorTab = "tools";
    this.sending = false;
    this.newSessionModal = false;
    this.editForkTarget = null;
    this.evalDraftModal = null;
  }

  async init() {
    await this.refreshSessions();
    if (this.ctx.preferredSessionId) {
      const target = this.ctx.preferredSessionId;
      this.ctx.preferredSessionId = null;
      await this.selectSession(target);
    } else if (this.sessions.length > 0) {
      await this.selectSession(this.sessions[0].session_id);
    } else {
      this.render();
    }
  }

  async refreshSessions() {
    const res = await apiJson("/v1/sessions?limit=50");
    this.sessions = res.sessions || [];
  }

  async selectSession(sessionId) {
    this.activeSessionId = sessionId;
    await this.reloadActiveSession();
  }

  async reloadActiveSession() {
    if (!this.activeSessionId) {
      this.events = [];
      this.pending = [];
      this.sessionState = {};
      this.forkPoints = [];
      this.render();
      return;
    }
    const sid = this.activeSessionId;
    const [evRes, pendRes, stateRes, fpRes, jobsRes] = await Promise.all([
      apiJson(`/v1/sessions/${encodeURIComponent(sid)}/events?limit=500`),
      apiJson(`/v1/sessions/${encodeURIComponent(sid)}/pending`),
      apiJson(`/dev/api/sessions/${encodeURIComponent(sid)}/state`).catch(() => ({ state: {} })),
      apiJson(`/dev/api/sessions/${encodeURIComponent(sid)}/fork-points`).catch(() => ({
        valid_fork_points: [],
      })),
      apiJson("/v1/jobs").catch(() => ({ jobs: [] })),
    ]);
    this.events = evRes.events || [];
    this.pending = pendRes.pending || [];
    this.sessionState = stateRes.state || {};
    this.forkPoints = fpRes.valid_fork_points || [];
    this.jobs = jobsRes.jobs || [];
    this.render();
    const box = this.root.querySelector("#chat-messages");
    if (box) box.scrollTop = box.scrollHeight;
  }

  async createSession(initialState = {}) {
    const sess = await apiJson("/v1/sessions", {
      method: "POST",
      body: JSON.stringify({ state: initialState }),
    });
    await this.refreshSessions();
    await this.selectSession(sess.session_id);
  }

  async deleteSession(sessionId) {
    await apiJson(`/v1/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
    if (this.activeSessionId === sessionId) this.activeSessionId = null;
    await this.refreshSessions();
    if (!this.activeSessionId && this.sessions.length > 0) {
      await this.selectSession(this.sessions[0].session_id);
    } else {
      await this.reloadActiveSession();
    }
  }

  async sendMessage(text) {
    const trimmed = text.trim();
    if (!trimmed || this.sending) return;
    if (!this.activeSessionId) {
      await this.createSession({});
    }
    const sid = this.activeSessionId;
    this.sending = true;
    this.events.push({
      id: "local-user",
      kind: "message",
      role: "user",
      author: "user",
      text: trimmed,
      tool_calls: [],
    });
    this.render();

    try {
      await streamSSE(`/v1/sessions/${encodeURIComponent(sid)}/messages`, { message: trimmed }, (kind, ev) => {
        if (kind === "done") return;
        if (kind === "stream_error") {
          this.ctx.toast(`Stream error: ${ev.message || "unknown"}`);
          return;
        }
        this.events.push(ev);
        this.render();
        const box = this.root.querySelector("#chat-messages");
        if (box) box.scrollTop = box.scrollHeight;
      });
    } catch (err) {
      this.ctx.toast(`Error: ${err.message}`);
    } finally {
      this.sending = false;
      await this.refreshSessions();
      await this.reloadActiveSession();
    }
  }

  async resolvePending(requestId, payload) {
    if (!this.activeSessionId || this.sending) return;
    const sid = this.activeSessionId;
    this.sending = true;
    this.render();
    try {
      await streamSSE(
        `/v1/sessions/${encodeURIComponent(sid)}/resume`,
        { responses: { [requestId]: payload } },
        (kind, ev) => {
          if (kind === "done") return;
          if (kind === "stream_error") {
            this.ctx.toast(`Resume error: ${ev.message || "unknown"}`);
            return;
          }
          this.events.push(ev);
          this.render();
        },
      );
    } catch (err) {
      this.ctx.toast(`Resume failed: ${err.message}`);
    } finally {
      this.sending = false;
      await this.refreshSessions();
      await this.reloadActiveSession();
    }
  }

  async forkAt(beforeIndex, editedMessage = null) {
    if (!this.activeSessionId) return;
    const res = await apiJson(`/dev/api/sessions/${encodeURIComponent(this.activeSessionId)}/fork`, {
      method: "POST",
      body: JSON.stringify({ before_index: beforeIndex }),
    });
    if (res.state_warning) {
      this.ctx.toast(res.state_warning);
    } else {
      this.ctx.toast(`Forked session (${res.copied_events} events)`);
    }
    await this.refreshSessions();
    await this.selectSession(res.session_id);
    if (editedMessage !== null && editedMessage.trim()) {
      await this.sendMessage(editedMessage);
    }
  }

  async rerunLastTurn() {
    let lastUserIdx = -1;
    let lastUserText = "";
    for (let i = this.events.length - 1; i >= 0; i--) {
      const e = this.events[i];
      if (e.kind === "message" && e.role === "user") {
        lastUserIdx = i;
        lastUserText = e.text || "";
        break;
      }
    }
    if (lastUserIdx < 0 || !this.forkPoints.includes(lastUserIdx)) {
      this.ctx.toast("No settled last user turn available to re-run.");
      return;
    }
    await this.forkAt(lastUserIdx, lastUserText);
  }

  _totals() {
    let prompt = 0;
    let completion = 0;
    let total = 0;
    for (const ev of this.events) {
      if (ev.usage) {
        prompt += ev.usage.prompt_tokens || 0;
        completion += ev.usage.completion_tokens || 0;
        total += ev.usage.total_tokens || 0;
      }
    }
    return { prompt, completion, total };
  }

  _renderEvents() {
    if (!this.activeSessionId) {
      return `<div class="empty">Create or select a session to start testing your agent.</div>`;
    }
    if (this.events.length === 0) {
      return `<div class="empty">Empty session. Send a message below to start a turn.</div>`;
    }

    const fpSet = new Set(this.forkPoints);
    return this.events
      .map((ev, idx) => {
        const traceLink = ev.trace_id
          ? `<a class="pill accent" href="#/traces/${esc(ev.trace_id)}${ev.span_id ? `?span=${esc(ev.span_id)}` : ""}">trace</a>`
          : "";
        const canFork = fpSet.has(idx) && ev.kind === "message" && ev.role === "user";
        const forkBtns = canFork
          ? `<button class="mini" data-fork-idx="${idx}">Fork before</button>
             <button class="mini" data-edit-idx="${idx}">Edit &amp; resend</button>`
          : "";

        if (ev.kind === "tool_call") {
          const calls = (ev.tool_calls || [])
            .map(
              (tc) =>
                `<div><strong>${esc(tc.name)}</strong><pre>${esc(fmtJson(tc.arguments || {}))}</pre></div>`,
            )
            .join("");
          return `<div class="msg-card tool">
            <div class="msg-head">
              <span class="msg-role">Tool Call (${esc(ev.author)})</span>
              <div class="msg-actions">${traceLink}</div>
            </div>
            ${calls}
          </div>`;
        }

        if (ev.kind === "tool_result") {
          return `<div class="msg-card tool">
            <div class="msg-head">
              <span class="msg-role">Tool Result: ${esc(ev.tool_name || "")}</span>
              <div class="msg-actions">${traceLink}</div>
            </div>
            <div class="msg-body"><pre>${esc(ev.text || "")}</pre></div>
          </div>`;
        }

        if (ev.kind === "error") {
          return `<div class="msg-card error">
            <div class="msg-head"><span class="msg-role">Error</span>${traceLink}</div>
            <div class="msg-body">${esc(ev.error || ev.text || "Unknown error")}</div>
          </div>`;
        }

        if (ev.kind === "thinking") {
          return `<div class="msg-card">
            <div class="msg-head"><span class="msg-role">Thinking</span>${traceLink}</div>
            <div class="msg-body muted">${esc(ev.text || "")}</div>
          </div>`;
        }

        if (ev.kind !== "message") {
          return `<div class="msg-card">
            <div class="msg-head"><span class="msg-role">${esc(ev.kind)}</span>${traceLink}</div>
            <div class="msg-body muted">${esc(ev.text || fmtJson(ev.data || {}))}</div>
          </div>`;
        }

        const roleCls = ev.role === "user" ? "user" : "assistant";
        const usagePill = ev.usage ? `<span class="pill">${ev.usage.total_tokens} tok</span>` : "";
        return `<div class="msg-card ${roleCls}">
          <div class="msg-head">
            <span class="msg-role">${esc(ev.role || ev.author)}</span>
            <div class="msg-actions">${usagePill}${traceLink}${forkBtns}</div>
          </div>
          <div class="msg-body">${esc(ev.text || "")}</div>
        </div>`;
      })
      .join("");
  }

  _renderPending() {
    if (!this.pending.length) return "";
    return this.pending
      .map((p) => {
        if (p.kind === "approval") {
          const args = fmtJson((p.data && p.data.arguments) || {});
          return `<div class="msg-card hitl" data-pending-id="${esc(p.id)}">
            <div class="msg-head">
              <span class="msg-role">Approval Required: ${esc(p.tool)}</span>
              <span class="pill warn">${esc(p.id)}</span>
            </div>
            <div class="msg-body">${esc(p.summary)}</div>
            <label class="muted" style="display:block;margin-top:6px;">Arguments (editable JSON):</label>
            <textarea rows="4" class="hitl-args">${esc(args)}</textarea>
            <div style="display:flex;gap:8px;margin-top:8px;">
              <button class="primary" data-approve="${esc(p.id)}">Approve</button>
              <button class="danger" data-deny="${esc(p.id)}">Deny</button>
            </div>
          </div>`;
        }
        const opts = (p.data && p.data.options) || [];
        const optBtns = opts
          .map((o) => `<button class="mini" data-opt="${esc(o)}" data-req="${esc(p.id)}">${esc(o)}</button>`)
          .join("");
        return `<div class="msg-card hitl" data-pending-id="${esc(p.id)}">
          <div class="msg-head">
            <span class="msg-role">Question from Agent</span>
            <span class="pill warn">${esc(p.id)}</span>
          </div>
          <div class="msg-body">${esc(p.summary)}</div>
          ${optBtns ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${optBtns}</div>` : ""}
          <div style="display:flex;gap:8px;margin-top:8px;">
            <input type="text" class="hitl-answer" placeholder="Type answer..." style="flex:1;" />
            <button class="primary" data-answer="${esc(p.id)}">Send</button>
            <button class="danger" data-decline="${esc(p.id)}">Decline</button>
          </div>
        </div>`;
      })
      .join("");
  }

  _renderInspector() {
    if (this.inspectorTab === "tools") {
      const totals = this._totals();
      const toolCalls = this.events.filter((e) => e.kind === "tool_call" || e.kind === "tool_result");
      const list = toolCalls.length
        ? toolCalls
            .map((e) =>
              e.kind === "tool_call"
                ? (e.tool_calls || [])
                    .map(
                      (tc) =>
                        `<div class="kv-card"><div class="kv-row"><strong>${esc(tc.name)}</strong><span class="pill warn">call</span></div><pre>${esc(fmtJson(tc.arguments))}</pre></div>`,
                    )
                    .join("")
                : `<div class="kv-card"><div class="kv-row"><strong>${esc(e.tool_name || "tool")}</strong><span class="pill ok">result</span></div><pre>${esc(e.text || "")}</pre></div>`,
            )
            .join("")
        : `<div class="empty">No tool calls in this session yet.</div>`;
      return `<div class="kv-card">
        <div class="kv-row"><span class="muted">Prompt tokens</span><strong>${totals.prompt}</strong></div>
        <div class="kv-row"><span class="muted">Completion tokens</span><strong>${totals.completion}</strong></div>
        <div class="kv-row"><span class="muted">Total tokens</span><strong>${totals.total}</strong></div>
      </div>${list}`;
    }

    if (this.inspectorTab === "state") {
      const skills = this.events.filter((e) => e.kind === "skill_loaded" || e.kind === "skill_file_read");
      const skillHtml = skills.length
        ? skills
            .map(
              (s) =>
                `<div class="kv-card"><div class="kv-row"><strong>${esc(s.kind)}</strong></div><pre>${esc(fmtJson(s.data || {}))}</pre></div>`,
            )
            .join("")
        : `<div class="muted" style="margin-top:8px;">No skill loads recorded.</div>`;
      return `<div class="kv-card"><strong>Session State</strong><pre>${esc(fmtJson(this.sessionState))}</pre></div>
        <div class="pane-title" style="margin:10px 0 6px;">Skill Loads</div>${skillHtml}`;
    }

    if (this.inspectorTab === "jobs") {
      if (!this.jobs.length) return `<div class="empty">No background jobs for this user.</div>`;
      return this.jobs
        .map(
          (j) => `<div class="kv-card">
            <div class="kv-row"><strong>${esc(j.task)}</strong><span class="pill">${esc(j.status)}</span></div>
            <div class="session-meta">${esc(j.job_id)}</div>
            ${j.status === "running" || j.status === "queued" ? `<button class="mini danger" style="margin-top:6px;" data-cancel-job="${esc(j.job_id)}">Cancel</button>` : ""}
          </div>`,
        )
        .join("");
    }

    const ag = this.ctx.agentInfo || {};
    return `<div class="kv-card">
      <div class="kv-row"><span class="muted">Name</span><strong>${esc(ag.name || "-")}</strong></div>
      <div class="kv-row"><span class="muted">Type</span><span>${esc(ag.agent_type || "-")}</span></div>
      <div class="kv-row"><span class="muted">Model</span><span>${esc(ag.model?.model || "-")}</span></div>
      <div class="kv-row"><span class="muted">Max steps</span><span>${esc(ag.max_steps ?? "-")}</span></div>
    </div>
    ${ag.instruction ? `<div class="kv-card"><strong>Instruction</strong><pre>${esc(ag.instruction)}</pre></div>` : ""}
    <div class="kv-card"><strong>Tools (${(ag.tools || []).length})</strong><pre>${esc(fmtJson((ag.tools || []).map((t) => ({ name: t.name, approval: t.requires_human_approval, sub_agent: t.is_sub_agent }))))}</pre></div>`;
  }

  render() {
    const sessionsHtml = this.sessions.length
      ? this.sessions
          .map(
            (s) => `<div class="session-item ${s.session_id === this.activeSessionId ? "active" : ""}" data-select-session="${esc(s.session_id)}">
              <div style="min-width:0;">
                <div class="session-id">${esc(s.session_id)}</div>
                <div class="session-meta">${s.events} events</div>
              </div>
              <button class="mini danger" data-delete-session="${esc(s.session_id)}">&times;</button>
            </div>`,
          )
          .join("")
      : `<div class="empty">No sessions yet</div>`;

    const modalHtml = this.newSessionModal
      ? `<div class="modal-backdrop">
          <div class="modal">
            <h3>New Session</h3>
            <label class="muted">Optional initial state (JSON)</label>
            <textarea id="new-session-state" rows="4">{}</textarea>
            <div style="display:flex;justify-content:flex-end;gap:8px;">
              <button id="cancel-new-session">Cancel</button>
              <button class="primary" id="confirm-new-session">Create</button>
            </div>
          </div>
        </div>`
      : "";

    const editModalHtml = this.editForkTarget
      ? `<div class="modal-backdrop">
          <div class="modal">
            <h3>Edit &amp; Resend (Forks before turn)</h3>
            <textarea id="edit-fork-text" rows="4">${esc(this.editForkTarget.text)}</textarea>
            <div style="display:flex;justify-content:flex-end;gap:8px;">
              <button id="cancel-edit-fork">Cancel</button>
              <button class="primary" id="confirm-edit-fork">Fork &amp; Send</button>
            </div>
          </div>
        </div>`
      : "";

    const draftModalHtml = this.evalDraftModal
      ? `<div class="modal-backdrop">
          <div class="modal">
            <h3>Save Session as Eval Case (YAML)</h3>
            <textarea id="pg-eval-yaml" rows="12">${esc(this.evalDraftModal.yaml)}</textarea>
            <div style="display:flex;justify-content:flex-end;gap:8px;">
              <button id="close-pg-eval">Close</button>
              <button class="primary" id="copy-pg-eval">Copy YAML</button>
            </div>
          </div>
        </div>`
      : "";

    this.root.innerHTML = `<div class="playground">
      <aside class="sidebar">
        <div class="pane-head">
          <span class="pane-title">Sessions</span>
          <button class="primary mini" id="btn-new-session">+ New</button>
        </div>
        <div class="scroll">${sessionsHtml}</div>
      </aside>

      <section class="chat-col">
        <div class="chat-toolbar">
          <div>
            <span class="session-id">${esc(this.activeSessionId || "No session selected")}</span>
          </div>
          <div style="display:flex;gap:6px;">
            <button class="mini" id="btn-save-eval" ${!this.activeSessionId || this.sending ? "disabled" : ""}>Save as Eval Case</button>
            <button class="mini" id="btn-rerun" ${!this.activeSessionId || this.sending ? "disabled" : ""}>Re-run last turn</button>
            <button class="mini" id="btn-refresh" ${!this.activeSessionId ? "disabled" : ""}>Refresh</button>
          </div>
        </div>
        <div class="messages" id="chat-messages">
          ${this._renderEvents()}
          ${this._renderPending()}
        </div>
        <form class="composer" id="chat-form">
          <textarea id="chat-input" rows="2" placeholder="Send a message to the agent... (Enter to send, Shift+Enter for newline)" ${this.sending || this.pending.length ? "disabled" : ""}></textarea>
          <button class="primary" type="submit" ${this.sending || this.pending.length ? "disabled" : ""}>${this.sending ? "Running..." : "Send"}</button>
        </form>
      </section>

      <aside class="inspector">
        <div class="tabs">
          ${[
            ["tools", "Tools"],
            ["state", "State"],
            ["jobs", "Jobs"],
            ["agent", "Agent"],
          ]
            .map(
              ([id, label]) =>
                `<div class="tab ${this.inspectorTab === id ? "active" : ""}" data-tab="${id}">${label}</div>`,
            )
            .join("")}
        </div>
        <div class="scroll">${this._renderInspector()}</div>
      </aside>
    </div>${modalHtml}${editModalHtml}${draftModalHtml}`;

    this._bindEvents();
  }

  _bindEvents() {
    this.root.querySelector("#btn-new-session")?.addEventListener("click", () => {
      this.newSessionModal = true;
      this.render();
    });
    this.root.querySelector("#cancel-new-session")?.addEventListener("click", () => {
      this.newSessionModal = false;
      this.render();
    });
    this.root.querySelector("#confirm-new-session")?.addEventListener("click", async () => {
      const raw = this.root.querySelector("#new-session-state").value.trim() || "{}";
      try {
        const parsed = JSON.parse(raw);
        this.newSessionModal = false;
        await this.createSession(parsed);
      } catch (err) {
        this.ctx.toast(`Invalid JSON state: ${err.message}`);
      }
    });

    this.root.querySelector("#btn-rerun")?.addEventListener("click", () => this.rerunLastTurn());
    this.root.querySelector("#btn-refresh")?.addEventListener("click", () => this.reloadActiveSession());
    this.root.querySelector("#btn-save-eval")?.addEventListener("click", async () => {
      if (!this.activeSessionId) return;
      try {
        const res = await apiJson("/dev/api/evals/cases/from-session", {
          method: "POST",
          body: JSON.stringify({ session_id: this.activeSessionId }),
        });
        this.evalDraftModal = { yaml: res.yaml };
        this.render();
      } catch (err) {
        this.ctx.toast(`Failed to draft eval case: ${err.message}`);
      }
    });
    this.root.querySelector("#close-pg-eval")?.addEventListener("click", () => {
      this.evalDraftModal = null;
      this.render();
    });
    this.root.querySelector("#copy-pg-eval")?.addEventListener("click", async () => {
      const txt = this.root.querySelector("#pg-eval-yaml").value;
      await navigator.clipboard?.writeText(txt);
      this.ctx.toast("EvalCase YAML copied");
    });

    this.root.querySelectorAll("[data-select-session]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-delete-session]")) return;
        this.selectSession(el.dataset.selectSession);
      });
    });

    this.root.querySelectorAll("[data-delete-session]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this.deleteSession(el.dataset.deleteSession);
      });
    });

    this.root.querySelectorAll("[data-tab]").forEach((el) => {
      el.addEventListener("click", () => {
        this.inspectorTab = el.dataset.tab;
        this.render();
      });
    });

    this.root.querySelectorAll("[data-fork-idx]").forEach((el) => {
      el.addEventListener("click", () => this.forkAt(Number(el.dataset.forkIdx)));
    });

    this.root.querySelectorAll("[data-edit-idx]").forEach((el) => {
      el.addEventListener("click", () => {
        const idx = Number(el.dataset.editIdx);
        this.editForkTarget = { index: idx, text: this.events[idx]?.text || "" };
        this.render();
      });
    });

    this.root.querySelector("#cancel-edit-fork")?.addEventListener("click", () => {
      this.editForkTarget = null;
      this.render();
    });
    this.root.querySelector("#confirm-edit-fork")?.addEventListener("click", async () => {
      const txt = this.root.querySelector("#edit-fork-text").value;
      const idx = this.editForkTarget.index;
      this.editForkTarget = null;
      await this.forkAt(idx, txt);
    });

    this.root.querySelectorAll("[data-approve]").forEach((el) => {
      el.addEventListener("click", () => {
        const card = el.closest("[data-pending-id]");
        const rawArgs = card.querySelector(".hitl-args")?.value || "{}";
        try {
          const edited = JSON.parse(rawArgs);
          this.resolvePending(el.dataset.approve, { approved: true, edited_arguments: edited });
        } catch (err) {
          this.ctx.toast(`Invalid JSON arguments: ${err.message}`);
        }
      });
    });

    this.root.querySelectorAll("[data-deny]").forEach((el) => {
      el.addEventListener("click", () => {
        this.resolvePending(el.dataset.deny, { approved: false, reason: "Denied in dev console" });
      });
    });

    this.root.querySelectorAll("[data-opt]").forEach((el) => {
      el.addEventListener("click", () => this.resolvePending(el.dataset.req, el.dataset.opt));
    });

    this.root.querySelectorAll("[data-answer]").forEach((el) => {
      el.addEventListener("click", () => {
        const card = el.closest("[data-pending-id]");
        const ans = card.querySelector(".hitl-answer")?.value || "";
        this.resolvePending(el.dataset.answer, ans);
      });
    });

    this.root.querySelectorAll("[data-decline]").forEach((el) => {
      el.addEventListener("click", () => {
        this.resolvePending(el.dataset.decline, { answer: "", declined: true });
      });
    });

    this.root.querySelectorAll("[data-cancel-job]").forEach((el) => {
      el.addEventListener("click", async () => {
        await apiJson(`/v1/jobs/${encodeURIComponent(el.dataset.cancelJob)}/cancel`, { method: "POST" });
        await this.reloadActiveSession();
      });
    });

    const input = this.root.querySelector("#chat-input");
    const form = this.root.querySelector("#chat-form");
    input?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        form?.requestSubmit();
      }
    });
    form?.addEventListener("submit", (ev) => {
      ev.preventDefault();
      this.sendMessage(input.value);
    });
  }
}
