import { useState } from "react";
import { productLinkStore } from "../app/logic";
import { useTrackOrSearch } from "../app/track";
import { Button } from "./ui";

export default function TrackBox({ id = "track" }) {
  const [value, setValue] = useState("");
  const track = useTrackOrSearch();
  const busy = track.status === "busy";
  return (
    <form className="trackbox" onSubmit={e => { e.preventDefault(); track.submit(value); }} noValidate>
      <label className="field__label" htmlFor={id}>Product link, or a search</label>
      <div className="trackbox__row">
        <input className="input" id={id} name="link" type="text" inputMode="url" autoComplete="off" spellCheck="false"
          value={value} onChange={e => setValue(e.target.value)}
          placeholder="https://www.amazon.in/dp/…"
          aria-invalid={track.status === "error" ? "true" : undefined} aria-describedby={`${id}-help`} />
        <Button type="submit" disabled={busy} aria-busy={busy || undefined}>{busy ? "Reading the price…" : productLinkStore(value) ? "Track price" : "Go"}</Button>
      </div>
      <p className={track.status === "error" ? "help help--error" : "help"} id={`${id}-help`} role="status">
        {track.status === "error" ? track.message : "Paste an Amazon.in or Flipkart product address to track its price."}
      </p>
    </form>
  );
}
