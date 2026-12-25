// Who is signed in, what this deployment can do, and the lists that follow the account.
// Signed out, saved and recently viewed stay in this browser (localStorage); signed in,
// they live in the account, and what the browser held is merged in once.
import { useCallback, useEffect, useSyncExternalStore } from "react";
import { api, deleteJSON, postJSON, putJSON } from "./api";
import { mergePayload } from "./logic";
import { deviceId, readStored, useStored, writeStored } from "./store";

const listeners = new Set();
let state = { session: { status: "loading", user: null, emailSignIn: false, googleSignIn: false },
  config: null, lists: {} };
const emit = () => listeners.forEach(fn => fn());
const set = patch => { state = { ...state, ...patch }; emit(); };
const subscribe = fn => { listeners.add(fn); return () => listeners.delete(fn); };
const useShared = pick => useSyncExternalStore(subscribe, () => pick(state));

let sessionFlight = null;
export function refreshSession() {
  if (!sessionFlight) {
    sessionFlight = api("/api/auth/me")
      .then(me => {
        set({ session: { status: "ready", user: me.user, emailSignIn: !!me.email_sign_in, googleSignIn: !!me.google_sign_in } });
        return me.user ? mergeLocal().then(() => me.user) : me.user;
      })
      .catch(() => { set({ session: { status: "offline", user: null, emailSignIn: false, googleSignIn: false } }); return null; })
      .finally(() => { sessionFlight = null; });
  }
  return sessionFlight;
}

let configFlight = null;
function loadConfig() {
  if (!configFlight) configFlight = api("/api/config").then(config => set({ config })).catch(() => { configFlight = null; });
  return configFlight;
}

export function useSession() {
  const session = useShared(s => s.session);
  useEffect(() => { if (session.status === "loading") refreshSession(); }, [session.status]);
  return session;
}

export function useConfig() {
  const config = useShared(s => s.config);
  useEffect(() => { if (!config) loadConfig(); }, [config]);
  return config;
}

// ── lists ─────────────────────────────────────────────────────────────────────
const setList = (kind, value) => set({ lists: { ...state.lists, [kind]: value } });

export function loadList(kind) {
  setList(kind, { status: state.lists[kind]?.items ? "ok" : "loading", items: state.lists[kind]?.items || null, error: null });
  return api(`/api/me/items/${kind}`)
    .then(body => setList(kind, { status: "ok", items: body.items, error: null }))
    .catch(error => setList(kind, { status: "error", items: null, error }));
}

// Local entries go to the account once, after a sign-in. They are cleared from the browser
// only when the server has confirmed it holds them, so a failed merge loses nothing.
async function mergeLocal() {
  const saved = readStored("saved", []);
  const recent = readStored("recent", []);
  const device = readStored("device", "");
  if (!saved.length && !recent.length && !device) return;
  if (readStored("merged-device", "") === device && !saved.length && !recent.length) return;
  try {
    await postJSON("/api/me/merge", mergePayload(device, saved, recent));
    writeStored("saved", []);
    writeStored("recent", []);
    writeStored("merged-device", device);
    set({ lists: {} });
  } catch { /* kept in the browser; tried again on the next visit */ }
}

export async function signOut() {
  try { await postJSON("/api/auth/logout"); } catch { /* the cookie may already be gone */ }
  set({ session: { ...state.session, status: "ready", user: null }, lists: {} });
}

export function sessionEnded() {
  set({ session: { ...state.session, status: "ready", user: null }, lists: {} });
}

// One list ("saved" is the watchlist, "recent" is recently viewed), wherever it lives.
export function useList(kind) {
  const { status: sessionStatus, user } = useSession();
  const [local, setLocal] = useStored(kind, []);
  const remote = useShared(s => s.lists[kind]);
  const signedIn = !!user;

  useEffect(() => { if (signedIn && !remote) loadList(kind); }, [signedIn, remote, kind]);

  const add = useCallback(async entry => {
    const at = new Date().toISOString();
    if (!signedIn) {
      const cap = kind === "recent" ? 8 : 200;
      writeStored(kind, [{ ...entry, at }, ...readStored(kind, []).filter(e => e.key !== entry.key)].slice(0, cap));
      return;
    }
    await putJSON(`/api/me/items/${kind}`, entry);
    await loadList(kind);
  }, [signedIn, kind]);

  const remove = useCallback(async key => {
    if (!signedIn) { writeStored(kind, readStored(kind, []).filter(e => e.key !== key)); return; }
    await deleteJSON(`/api/me/items/${kind}?key=${encodeURIComponent(key)}`);
    await loadList(kind);
  }, [signedIn, kind]);

  if (sessionStatus === "loading") return { status: "loading", items: [], signedIn: false, add, remove, has: () => false, retry: () => {} };
  if (!signedIn) return { status: "ok", items: local, signedIn, add, remove, has: key => local.some(e => e.key === key), retry: () => setLocal(local) };
  const items = remote?.items || [];
  return { status: remote?.status || "loading", items, error: remote?.error, signedIn, add, remove,
    has: key => items.some(e => e.key === key), retry: () => loadList(kind) };
}

export { deviceId };
