import { useState } from "react";
import { apiProblem, timeLabel, useApi } from "../app/hooks";
import { storeName } from "../app/logic";
import { Badge, Button, StateBox } from "../components/ui";

const when = t => (t ? timeLabel(t) : "Never");

function Sources({ sources }) {
  return (
    <div className="panel panel--flush">
      <table className="table table--stack">
        <caption>Price sources</caption>
        <thead><tr><th scope="col">Source</th><th scope="col">Configured</th><th scope="col">In use for</th><th scope="col">Last fetch</th><th scope="col">Last success</th></tr></thead>
        <tbody>
          {sources.map(s => (
            <tr key={s.name} data-testid="source-row">
              <td className="t-name">{s.label}</td>
              <td data-label="Configured">{s.configured ? "Yes" : <span>Not configured{s.missing?.length ? <span className="small muted"> (set {s.missing.join(", ")})</span> : null}</span>}</td>
              <td data-label="In use for">{s.in_use_for.map(storeName).join(", ") || <span className="muted">Nothing</span>}</td>
              <td data-label="Last fetch">
                {s.last_result ? <Badge tone={s.last_result === "ok" || s.last_result === "empty" ? undefined : "error"}>{s.last_result === "ok" ? "Worked" : s.last_result === "empty" ? "Worked, nothing found" : s.last_result === "rate_limited" ? "Rate limited" : "Failed"}</Badge> : <span className="muted">Not tried yet</span>}
                {s.last_error && <div className="small muted">{s.last_error}</div>}
              </td>
              <td className="t-num" data-label="Last success">{when(s.last_ok_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Tracker({ tracker, schedule }) {
  const last = tracker.last_run;
  return (
    <div className="panel">
      <h2 className="panel__title">Scheduled tracker</h2>
      <dl className="kv kv--rows">
        <div><dt>Tracked products</dt><dd className="num">{tracker.tracked_products}</dd></div>
        <div><dt>Last run</dt><dd data-testid="last-run">{last ? `${when(last.started_at)}, ${last.status}: ${last.checked} checked, ${last.updated} changed, ${last.failed} failed, ${last.alerts_emailed} emails` : "No run recorded yet"}</dd></div>
        <div><dt>Next product due</dt><dd data-testid="next-run">{tracker.tracked_products === 0 ? "Nothing to check" : when(tracker.next_product_due_at)}</dd></div>
        <div><dt>Check interval</dt><dd>Every {tracker.interval_minutes} minutes per product</dd></div>
        <div><dt>Running now</dt><dd>{tracker.running ? "Yes" : "No"}</dd></div>
        <div><dt>Cron endpoint</dt><dd>{schedule.cron_endpoint}</dd></div>
        <div><dt>How it is scheduled</dt><dd>{schedule.mode}</dd></div>
      </dl>
      {last?.errors?.length > 0 && (
        <>
          <h3 className="panel__title">Failures in the last run</h3>
          <ul className="plain-list">{last.errors.map((e, i) => <li key={i}>{e.source ? `${e.source}: ` : ""}{e.error}</li>)}</ul>
        </>
      )}
      {tracker.failing_products.length > 0 && (
        <>
          <h3 className="panel__title">Products that keep failing</h3>
          <ul className="plain-list">{tracker.failing_products.map(p => <li key={p._id}>{p.name}: {p.fail_count} failed {p.fail_count === 1 ? "check" : "checks"}, next try {when(p.next_check_at)}. {p.last_error}</li>)}</ul>
        </>
      )}
    </div>
  );
}

function Clicks({ clicks }) {
  if (clicks.total === 0) return <StateBox title="No store-link clicks in the last 30 days"><p className="muted">A click is counted each time a visitor opens a store through SmartBuyr.</p></StateBox>;
  return (
    <div className="stack">
      <div className="panel panel--flush">
        <table className="table table--stack">
          <caption>Store-link clicks by store, last {clicks.days} days</caption>
          <thead><tr><th scope="col">Store</th><th scope="col">Clicks</th><th scope="col">With affiliate tag</th></tr></thead>
          <tbody>{clicks.by_store.map(s => <tr key={s.store}><td className="t-name">{storeName(s.store) || s.store}</td><td className="t-num" data-label="Clicks">{s.clicks}</td><td className="t-num" data-label="With affiliate tag">{s.with_affiliate_tag}</td></tr>)}</tbody>
        </table>
      </div>
      {clicks.by_product.length > 0 && (
        <div className="panel panel--flush">
          <table className="table table--stack">
            <caption>Clicks by product</caption>
            <thead><tr><th scope="col">Product</th><th scope="col">Store</th><th scope="col">Clicks</th><th scope="col">Last click</th></tr></thead>
            <tbody>{clicks.by_product.map(p => <tr key={`${p.product_id}-${p.store}`}><td className="t-name">{p.name || p.product_id}</td><td data-label="Store">{storeName(p.store)}</td><td className="t-num" data-label="Clicks">{p.clicks}</td><td className="t-num" data-label="Last click">{when(p.last_click_at)}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Dashboard({ token, onLock }) {
  const headers = { "X-Admin-Token": token };
  const status = useApi("/api/admin/status", { headers });
  const clicks = useApi("/api/admin/clicks?days=30", { headers });
  if (status.status === "loading") return <div className="panel" role="status" aria-label="Loading status"><div className="skel-rows">{[0, 1, 2].map(i => <div key={i} className="skel skel--row" />)}</div></div>;
  if (status.status === "error") {
    const denied = status.error.status === 401;
    return (
      <StateBox error title={denied ? "That admin token was not accepted" : "Status did not load"}>
        <p>{denied ? "Check the value of ADMIN_TOKEN on the server." : status.error.detail || apiProblem(status.error)}</p>
        <div className="chips">
          {!denied && <Button className="btn--sm" onClick={status.retry}>Try again</Button>}
          <Button variant="ghost" className="btn--sm" onClick={onLock}>Enter another token</Button>
        </div>
      </StateBox>
    );
  }
  const d = status.data;
  return (
    <div className="stack">
      <div className="chips">
        <Button variant="ghost" className="btn--sm" onClick={() => { status.retry(); clicks.retry(); }}>Refresh</Button>
        <Button variant="ghost" className="btn--sm" onClick={onLock}>Lock</Button>
      </div>
      <Sources sources={d.sources} />
      <Tracker tracker={d.tracker} schedule={d.schedule} />
      {clicks.status === "ok" && <Clicks clicks={clicks.data} />}
      {clicks.status === "error" && <StateBox error title="Clicks did not load"><p>{apiProblem(clicks.error)}</p></StateBox>}
    </div>
  );
}

// The owner's view. The token is held in memory for this page only: it is not stored, and a reload asks again.
export default function AdminPage() {
  const [token, setToken] = useState("");
  const [typed, setTyped] = useState("");
  return (
    <main id="main" className="screen">
      <div className="container">
        <div className="screen__head">
          <h1 className="screen__title">Status</h1>
          <p className="muted">For the site owner: price sources, the scheduled tracker and store-link clicks.</p>
        </div>
        {token ? <Dashboard token={token} onLock={() => { setToken(""); setTyped(""); }} /> : (
          <form className="panel signin dialog__form" onSubmit={e => { e.preventDefault(); if (typed.trim()) setToken(typed.trim()); }}>
            <label className="field">
              <span className="field__label">Admin token</span>
              <input className="input" type="password" name="admin_token" autoComplete="off" value={typed} onChange={e => setTyped(e.target.value)} aria-describedby="admin-help" />
            </label>
            <p className="help" id="admin-help">The value of ADMIN_TOKEN on the server. It is kept in this tab only until you reload.</p>
            <div><Button type="submit">Show status</Button></div>
          </form>
        )}
      </div>
    </main>
  );
}
