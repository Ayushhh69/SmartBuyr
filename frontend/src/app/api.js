// One place for calls to the SmartBuyr API (the FastAPI app in backend/).
// VITE_API_BASE overrides the default; with it unset the behaviour is as before.
export const API_BASE = import.meta.env.VITE_API_BASE ?? (import.meta.env.PROD ? "" : "http://localhost:8000");

export class ApiError extends Error {
  // kind: "network" (no answer at all) or "http" (the server answered with an error)
  constructor(kind, status, detail) {
    super(detail || kind);
    this.kind = kind;
    this.status = status;
    this.detail = detail;
  }
}

export async function api(path, options) {
  let res;
  try {
    // credentials: the session cookie is http-only, so the browser has to attach it itself
    res = await fetch(`${API_BASE}${path}`, { credentials: "include", ...options });
  } catch {
    throw new ApiError("network", 0, "");
  }
  let body = null;
  try { body = await res.json(); } catch { body = null; }
  if (!res.ok) throw new ApiError("http", res.status, body && typeof body.detail === "string" ? body.detail : "");
  return body;
}

const send = method => (path, payload) =>
  api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload ?? {}) });

export const postJSON = send("POST");
export const putJSON = send("PUT");
export const deleteJSON = send("DELETE");
