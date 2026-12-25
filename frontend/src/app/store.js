// Saved products, recently viewed and the alert identity stay in this browser
// (localStorage). Nothing here is sent anywhere except the id and email an alert needs.
import { useMemo, useSyncExternalStore } from "react";

const PREFIX = "smartbuyr:";
const EVENT = "smartbuyr:store";

function raw(key) {
  try { return window.localStorage.getItem(PREFIX + key); } catch { return null; }
}

export function readStored(key, fallback) {
  const v = raw(key);
  if (v == null) return fallback;
  try { return JSON.parse(v); } catch { return fallback; }
}

export function writeStored(key, value) {
  try { window.localStorage.setItem(PREFIX + key, JSON.stringify(value)); } catch { /* storage is full or blocked */ }
  window.dispatchEvent(new Event(EVENT));
}

function subscribe(cb) {
  window.addEventListener(EVENT, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(EVENT, cb); window.removeEventListener("storage", cb); };
}

export function useStored(key, fallback) {
  const snap = useSyncExternalStore(subscribe, () => raw(key));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const value = useMemo(() => readStored(key, fallback), [snap, key]);
  return [value, next => writeStored(key, next)];
}

// A random id for this browser, used as the alerts router's user_id (the app has no sign-in).
export function deviceId() {
  let id = readStored("device", "");
  if (!id) {
    id = window.crypto?.randomUUID ? window.crypto.randomUUID() : `d-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    // written directly: this can run while a component renders, so no change event is sent
    try { window.localStorage.setItem(PREFIX + "device", JSON.stringify(id)); } catch { /* storage is blocked */ }
  }
  return id;
}
