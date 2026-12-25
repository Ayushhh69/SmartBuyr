import { useState } from "react";
import { API_BASE } from "../app/api";
import { goHref, storeName } from "../app/logic";
import { linkProps } from "../app/route";
import { useConfig } from "../app/session";

export function StateBox({ title, error, children, as = "h2" }) {
  const Tag = as;
  return (
    <div className={error ? "state state--error" : "state"} role={error ? "alert" : undefined}>
      <Tag className="state__title">{title}</Tag>
      {children}
    </div>
  );
}

export function Button({ children, className = "", variant = "primary", ...rest }) {
  const cls = variant === "primary" ? "btn btn--ink" : variant === "danger" ? "btn btn--danger" : "btn";
  return <button type="button" className={`${cls} ${className}`.trim()} {...rest}>{children}</button>;
}

// A link inside the app, with a real address.
export function Link({ to, state, className, children, ...rest }) {
  return <a className={className} {...linkProps(to, state)} {...rest}>{children}</a>;
}

export function CopyLink({ className = "" }) {
  const [said, setSaid] = useState("");
  const copy = () => {
    const done = text => { setSaid(text); window.setTimeout(() => setSaid(""), 2000); };
    if (!navigator.clipboard) { done("Copy failed"); return; }
    navigator.clipboard.writeText(window.location.href).then(() => done("Link copied"), () => done("Copy failed"));
  };
  return (
    <button type="button" className={`btn ${className}`.trim()} onClick={copy}>
      <span aria-live="polite">{said || "Copy link"}</span>
    </button>
  );
}

const STAR_POINTS = "12,2 15.09,8.26 22,9.27 17,14.14 18.18,21.02 12,17.77 5.82,21.02 7,14.14 2,9.27 8.91,8.26";

export function Stars({ rating, size = 14 }) {
  const r = Math.max(0, Math.min(5, Number(rating) || 0));
  const row = filled => (
    <span className="stars__row">
      {[1, 2, 3, 4, 5].map(i => (
        <svg key={i} aria-hidden="true" width={size} height={size} viewBox="0 0 24 24"
          fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.5">
          <polygon points={STAR_POINTS} />
        </svg>
      ))}
    </span>
  );
  return (
    <span className="stars" role="img" aria-label={`Rated ${r} out of 5`}>
      {row(false)}
      <span className="stars__fill" style={{ width: `${(r / 5) * 100}%` }}>{row(true)}</span>
    </span>
  );
}

export function Badge({ children, tone }) {
  return <span className={tone ? `tag tag--${tone}` : "tag"}>{children}</span>;
}

export function SourceChip({ source }) {
  return storeName(source) ? <span className="tag">{storeName(source)}</span> : null;
}

export function ProductPhoto({ src, alt, width = 400, height = 300, eager = false }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) return <span className="card__missing">No photo</span>;
  return <img src={src} alt={alt} width={width} height={height} loading={eager ? "eager" : "lazy"} onError={() => setFailed(true)} />;
}

// The outbound link to a store. It always goes through /api/go, which checks the destination
// against the store allow-list, adds the affiliate tag when one is configured and counts the click.
export function StoreLink({ pid, store, url, className = "btn", children }) {
  const paid = !!useConfig()?.affiliate?.[store];
  const href = goHref(API_BASE, { pid, store, url });
  if (!href) return null;
  return (
    <a className={className} href={href} target="_blank" rel={paid ? "sponsored noopener noreferrer" : "noopener noreferrer"}>
      {children || `Open on ${storeName(store) || "the store"}`}
      {paid && <span className="tag tag--ad">Ad</span>}
    </a>
  );
}

// Shown next to store links whenever a commission can be earned. The Amazon sentence is the
// one its Associates agreement prescribes, word for word.
export function AffiliateNote({ stores }) {
  const config = useConfig();
  const paid = (stores || ["amazon", "flipkart"]).filter(s => config?.affiliate?.[s]);
  if (paid.length === 0) return null;
  return (
    <p className="disclosure" data-testid="affiliate-disclosure">
      <span className="tag tag--ad">Ad</span>{" "}
      Links marked Ad are affiliate links: SmartBuyr may earn a commission when you buy through them, at no extra cost to you.
      {paid.includes("amazon") && " As an Amazon Associate I earn from qualifying purchases."}
    </p>
  );
}
