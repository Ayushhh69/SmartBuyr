import { useState } from "react";
import { postJSON } from "./api";
import { apiProblem } from "./hooks";
import { productLinkStore } from "./logic";
import { navigate } from "./route";

// One box for both jobs: paste an Amazon.in or Flipkart product link to start tracking it,
// or type words to search the stores.
export function useTrackOrSearch() {
  const [state, setState] = useState({ status: "idle", message: "" });
  const submit = text => {
    const value = (text || "").trim();
    if (!value) { setState({ status: "error", message: "Paste a product link, or type what you are looking for." }); return; }
    if (!productLinkStore(value)) {
      if (/^https?:\/\//i.test(value) || /^(www\.)?[a-z0-9-]+\.[a-z]{2,}\//i.test(value)) {
        setState({ status: "error", message: "That link is not an Amazon.in or Flipkart product page. Open the product, then copy its address." });
        return;
      }
      setState({ status: "idle", message: "" });
      navigate({ view: "search", q: value });
      return;
    }
    setState({ status: "busy", message: "" });
    postJSON("/api/track", { url: value })
      .then(body => { setState({ status: "idle", message: "" }); navigate({ view: "product", pid: body.product._id }, { state: { from: "home" } }); })
      .catch(err => setState({ status: "error", message: err.detail || apiProblem(err) }));
  };
  return { ...state, submit };
}
