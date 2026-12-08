/** Thin client for /v1 and /dev/api routes + SSE streaming. */

export function getToken() {
  return localStorage.getItem("agentforge_dev_token") || "dev";
}

export function setToken(token) {
  localStorage.setItem("agentforge_dev_token", token || "dev");
}

function authHeaders(extra = {}) {
  return {
    Authorization: `Bearer ${getToken()}`,
    ...extra,
  };
}

export async function apiJson(path, options = {}) {
  const headers = authHeaders({
    "Content-Type": "application/json",
    ...(options.headers || {}),
  });
  const resp = await fetch(path, { ...options, headers });
  if (resp.status === 204) return null;
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    const msg = data?.detail || data?.error?.message || `HTTP ${resp.status}`;
    const err = new Error(msg);
    err.status = resp.status;
    throw err;
  }
  return data;
}

export async function streamSSE(path, body, onEvent) {
  const resp = await fetch(path, {
    method: "POST",
    headers: authHeaders({
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    }),
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const txt = await resp.text();
    let detail = txt;
    try {
      detail = JSON.parse(txt).detail || txt;
    } catch {}
    throw new Error(detail || `HTTP ${resp.status}`);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split("\n\n");
    buffer = frames.pop() || "";
    for (const frame of frames) {
      if (!frame.trim() || frame.startsWith(":")) continue;
      let eventType = "message";
      const dataLines = [];
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) {
          eventType = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      const rawData = dataLines.join("\n");
      let parsed = {};
      try {
        parsed = rawData ? JSON.parse(rawData) : {};
      } catch {
        parsed = { raw: rawData };
      }
      onEvent(eventType, parsed);
    }
  }
}
