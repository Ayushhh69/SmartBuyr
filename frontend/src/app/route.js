// The view and its filters live in the query string, so a search, a product,
// a comparison or a list can be reloaded, shared and reached with Back.
import { useMemo, useSyncExternalStore } from "react";

const KEYS = ["view", "q", "source", "sort", "id", "pid", "ids", "token", "next", "signin"];
const EVENT = "smartbuyr:route";

export function readRoute() {
  const p = new URLSearchParams(window.location.search);
  const r = {};
  KEYS.forEach(k => { r[k] = p.get(k) || ""; });
  return r;
}

export function hrefFor(params) {
  const p = new URLSearchParams();
  KEYS.forEach(k => { if (params[k]) p.set(k, params[k]); });
  const qs = p.toString();
  return qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
}

export function navigate(params, { replace = false, state = null } = {}) {
  const next = { ...(state || {}), inApp: true, n: Date.now() };
  window.history[replace ? "replaceState" : "pushState"](next, "", hrefFor(params));
  window.dispatchEvent(new Event(EVENT));
  if (!replace) window.scrollTo(0, 0);
}

function subscribe(cb) {
  window.addEventListener("popstate", cb);
  window.addEventListener(EVENT, cb);
  return () => { window.removeEventListener("popstate", cb); window.removeEventListener(EVENT, cb); };
}

const snapshot = () => `${window.location.search}#${window.history.state?.n ?? ""}`;

export function useRoute() {
  const snap = useSyncExternalStore(subscribe, snapshot);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => ({ ...readRoute(), state: window.history.state || null }), [snap]);
}

// A real link that moves inside the app: it has an address (open in a new tab, copy, share)
// and a plain click does not reload the page.
export function linkProps(params, state) {
  return {
    href: hrefFor(params),
    onClick: e => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      navigate(params, { state });
    },
  };
}
