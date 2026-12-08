import { apiJson, getToken, setToken } from "/dev/static/api.js";
import { PlaygroundView } from "/dev/static/playground.js";

class DevConsoleApp {
  constructor() {
    this.root = document.getElementById("app");
    this.agentInfo = null;
    this.config = null;
    this.route = this._parseRoute();
    this.authPrompt = false;
    this.toastMsg = null;
    window.addEventListener("hashchange", () => {
      this.route = this._parseRoute();
      this.render();
    });
  }

  _parseRoute() {
    const hash = window.location.hash || "#/playground";
    if (hash.startsWith("#/traces")) return { tab: "traces", hash };
    if (hash.startsWith("#/evals")) return { tab: "evals", hash };
    return { tab: "playground", hash };
  }

  toast(msg) {
    this.toastMsg = msg;
    this._renderToast();
    setTimeout(() => {
      this.toastMsg = null;
      this._renderToast();
    }, 3500);
  }

  _renderToast() {
    const existing = document.querySelector(".toast");
    if (existing) existing.remove();
    if (this.toastMsg) {
      const div = document.createElement("div");
      div.className = "toast";
      div.textContent = this.toastMsg;
      document.body.appendChild(div);
    }
  }

  async boot() {
    try {
      const [agentInfo, config] = await Promise.all([
        apiJson("/dev/api/agent"),
        apiJson("/dev/api/config").catch(() => ({ content_capture_enabled: false })),
      ]);
      this.agentInfo = agentInfo;
      this.config = config;
      this.authPrompt = false;
    } catch (err) {
      if (err.status === 401) {
        this.authPrompt = true;
      } else {
        this.toast(`Failed to load dev API: ${err.message}`);
      }
    }
    await this.render();
  }

  async render() {
    const captureOn = this.config?.content_capture_enabled;
    const warnings = this.config?.hitl_warnings || [];
    const bannerHtml =
      captureOn || warnings.length
        ? `<div class="banner">
            <span>
              ${captureOn ? "Content capture ON (prompts & tool results stored locally). " : ""}
              ${warnings.join(" ")}
            </span>
          </div>`
        : "";

    const authModal = this.authPrompt
      ? `<div class="modal-backdrop">
          <div class="modal">
            <h3>API Key Required</h3>
            <p class="muted">Enter a valid bearer token or API key to access this dev console.</p>
            <input id="auth-token-input" type="password" value="${getToken()}" />
            <div style="display:flex;justify-content:flex-end;gap:8px;">
              <button class="primary" id="auth-save-btn">Connect</button>
            </div>
          </div>
        </div>`
      : "";

    this.root.innerHTML = `<div class="shell">
      <header class="topbar">
        <div class="brand">
          <span>agentforge dev</span>
          <span class="pill accent">${this.agentInfo?.name || "connecting..."}</span>
        </div>
        <nav class="nav-tabs">
          <button class="nav-tab ${this.route.tab === "playground" ? "active" : ""}" data-nav="#/playground">Playground</button>
          <button class="nav-tab ${this.route.tab === "traces" ? "active" : ""}" data-nav="#/traces">Traces</button>
          <button class="nav-tab ${this.route.tab === "evals" ? "active" : ""}" data-nav="#/evals">Evals</button>
        </nav>
        <div class="topbar-meta">
          <span class="pill ${captureOn ? "warn" : ""}">Capture: ${captureOn ? "ON" : "OFF"}</span>
          <button class="mini" id="btn-auth-key">Auth Key</button>
        </div>
      </header>
      ${bannerHtml}
      <main id="view-root" style="flex:1;min-height:0;display:flex;flex-direction:column;"></main>
    </div>${authModal}`;

    this.root.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => {
        window.location.hash = btn.dataset.nav;
      });
    });

    this.root.querySelector("#btn-auth-key")?.addEventListener("click", () => {
      this.authPrompt = true;
      this.render();
    });
    this.root.querySelector("#auth-save-btn")?.addEventListener("click", () => {
      const val = this.root.querySelector("#auth-token-input").value.trim();
      setToken(val || "dev");
      this.boot();
    });

    if (this.authPrompt) return;

    const viewRoot = this.root.querySelector("#view-root");
    if (this.route.tab === "playground") {
      const pg = new PlaygroundView(viewRoot, this);
      await pg.init();
    } else if (this.route.tab === "traces") {
      viewRoot.innerHTML = `<div class="placeholder-page">
        <h2>Trace Viewer (Phase 8.4)</h2>
        <p class="muted" style="margin-top:8px;">Backend trace endpoints (<code>/dev/api/traces</code>) are live; the interactive waterfall &amp; diff UI lands in Phase 8.4.</p>
      </div>`;
    } else {
      viewRoot.innerHTML = `<div class="placeholder-page">
        <h2>Eval Console (Phase 8.5)</h2>
        <p class="muted" style="margin-top:8px;">The interactive evaluation runner &amp; run comparison UI lands in Phase 8.5.</p>
      </div>`;
    }
  }
}

new DevConsoleApp().boot();
