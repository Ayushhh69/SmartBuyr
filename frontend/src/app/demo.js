// Demo mode: sample products and reviews for showing the interface without a database.
// Off unless the app is built with VITE_DEMO_MODE=1. The sample module is not even
// part of a build made without the flag.
import { useEffect, useState } from "react";

export const DEMO = import.meta.env.VITE_DEMO_MODE === "1";

let data = null;
let flight = null;

export function useDemo() {
  const [loaded, setLoaded] = useState(data);
  useEffect(() => {
    if (!DEMO || data) return;
    let live = true;
    if (!flight) flight = import("../demo/data.js").then(m => { data = m; return m; });
    flight.then(m => { if (live) setLoaded(m); });
    return () => { live = false; };
  }, []);
  return DEMO ? loaded : null;
}

export const isDemoProduct = (demo, p) => !!demo && demo.MOCK_PRODUCTS.some(m => m._id === p._id && m.name === p.name);
