import { useEffect, useState } from "react";
import { api } from "./api";

export const apiProblem = err => err && err.kind === "http"
  ? `The server answered with an error (${err.status}${err.detail ? `: ${err.detail}` : ""}).`
  : "The SmartBuyr API did not answer. Check that the backend is running, then try again.";

// Loads one API path and reports loading, ok or error; retry() asks again.
export function useApi(path, options) {
  const [attempt, setAttempt] = useState(0);
  const key = path ? `${path}#${attempt}` : null;
  const [state, setState] = useState({ key: null, status: "loading", data: null, error: null });
  const headers = options?.headers ? JSON.stringify(options.headers) : "";
  useEffect(() => {
    if (!key) return;
    let live = true;
    api(path, headers ? { headers: JSON.parse(headers) } : undefined)
      .then(data => { if (live) setState({ key, status: "ok", data, error: null }); })
      .catch(error => { if (live) setState({ key, status: "error", data: null, error }); });
    return () => { live = false; };
  }, [key, path, headers]);
  const fresh = state.key === key;
  return {
    status: !path ? "idle" : fresh ? state.status : "loading",
    data: fresh ? state.data : null,
    error: fresh ? state.error : null,
    retry: () => setAttempt(a => a + 1),
  };
}

export const dayLabel = d => {
  const date = d instanceof Date ? d : new Date(typeof d === "string" && !/(Z|[+-]\d\d:?\d\d)$/.test(d) ? `${d}Z` : d);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
};

export const timeLabel = d => {
  const date = d instanceof Date ? d : new Date(typeof d === "string" && !/(Z|[+-]\d\d:?\d\d)$/.test(d) ? `${d}Z` : d);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};
