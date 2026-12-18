// Empty in local dev (Vite proxies /api to :8000). In production, the backend's address,
// e.g. https://ai-sre-backend.onrender.com. A bare host (what Render's Blueprint passes) gets https://.
const rawBase = (import.meta.env.VITE_API_URL ?? "").trim().replace(/\/+$/, "");
export const API_BASE = rawBase && !/^https?:\/\//.test(rawBase) ? `https://${rawBase}` : rawBase;

async function request(method, path, body) {
  const res = await fetch(API_BASE + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  health: () => request("GET", "/api/health"),
  scenarios: () => request("GET", "/api/scenarios"),
  memories: () => request("GET", "/api/memories"),
  resetMemories: () => request("POST", "/api/memories/reset"),
  simulate: (scenario) => request("POST", "/api/incidents/simulate", { scenario }),
  approve: (id, command) => request("POST", `/api/incidents/${id}/approve`, { command }),
  reject: (id, reason) => request("POST", `/api/incidents/${id}/reject`, { reason }),
  setMode: (mode) => request("POST", "/api/mode", { mode }),
  injectFault: (fault) => request("POST", `/api/live/faults/${fault}`),
  resetLive: () => request("POST", "/api/live/reset"),
};
