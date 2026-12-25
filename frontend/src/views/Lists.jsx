import { useState } from "react";
import { api, postJSON } from "../app/api";
import { isDemoProduct, useDemo } from "../app/demo";
import { apiProblem, dayLabel, useApi } from "../app/hooks";
import { alertRule, fmt, storeName, titleOf } from "../app/logic";
import { useConfig, useList, useSession } from "../app/session";
import { Badge, Button, Link, StateBox } from "../components/ui";

function SignInPrompt({ title, children }) {
  return (
    <StateBox title={title}>
      <p>{children}</p>
      <Link className="btn btn--ink btn--sm" to={{ view: "account", next: window.location.search }}>Sign in</Link>
    </StateBox>
  );
}

// ── Alerts ────────────────────────────────────────────────────────────────────
export function AlertsPage() {
  const { status: sessionStatus, user } = useSession();
  const list = useApi(user ? "/api/alerts/" : null);
  const config = useConfig();
  const [confirm, setConfirm] = useState(null);
  const [problem, setProblem] = useState(null);
  const [busy, setBusy] = useState(null);
  const alerts = list.data || [];
  const mailNote = a => a.notified ? `Emailed ${a.notified_at ? dayLabel(a.notified_at) : ""}`.trim()
    : a.notify_error === "no verified address" ? "Not emailed: no verified address"
    : a.notify_error === "send failed" ? ((a.notify_attempts || 0) >= 3 ? "Not emailed: sending failed" : "Email failed, will try again")
    : config?.email === false ? "Not emailed: email is not set up"
    : "Email pending";

  const act = (a, what) => {
    setProblem(null);
    if (what === "delete" && confirm !== a._id) { setConfirm(a._id); return; }
    setBusy(a._id);
    const call = what === "delete" ? api(`/api/alerts/${a._id}`, { method: "DELETE" }) : postJSON(`/api/alerts/${a._id}/rearm`);
    call.then(() => { setConfirm(null); list.retry(); })
      .catch(err => setProblem({ id: a._id, message: `${what === "delete" ? "Not deleted" : "Not re-armed"}. ${apiProblem(err)}` }))
      .finally(() => setBusy(null));
  };

  return (
    <main id="main" className="screen">
      <div className="container">
        <div className="screen__head">
          <h1 className="screen__title">Price alerts</h1>
          {user && <p className="muted">Emails go to {user.email}.</p>}
        </div>

        {sessionStatus === "loading" && <div className="skel skel--row" role="status" aria-label="Checking your sign-in" />}
        {sessionStatus !== "loading" && !user && (
          <SignInPrompt title="Sign in to see your alerts">Alerts belong to an account, and are emailed to the address you sign in with.</SignInPrompt>
        )}

        {user && list.status === "loading" && (
          <div className="panel" role="status" aria-label="Loading your alerts">
            <div className="skel-rows">{[0, 1, 2].map(i => <div key={i} className="skel skel--row" />)}</div>
          </div>
        )}
        {user && list.status === "error" && (
          <StateBox error title="Your alerts did not load">
            <p>{apiProblem(list.error)}</p>
            <Button variant="ghost" className="btn--sm" onClick={list.retry}>Try again</Button>
          </StateBox>
        )}
        {user && list.status === "ok" && alerts.length === 0 && (
          <StateBox title="No alerts yet">
            <p>Open a tracked product and press Set price alert.</p>
            <Link className="btn btn--ink btn--sm" to={{ view: "saved" }}>Open the watchlist</Link>
          </StateBox>
        )}
        {user && list.status === "ok" && alerts.length > 0 && config?.email === false && (
          <p className="notice" role="status">Email is not set up on this server. Alerts are still marked as fired here, and no email is sent.</p>
        )}
        {user && list.status === "ok" && alerts.length > 0 && (
          <div className="panel panel--flush">
            <table className="table table--stack">
              <thead>
                <tr><th scope="col">Product</th><th scope="col">Alert</th><th scope="col">Price now</th><th scope="col">Status</th><th scope="col"><span className="visually-hidden">Actions</span></th></tr>
              </thead>
              <tbody>
                {alerts.map(a => (
                  <tr key={a._id} data-testid="alert-row">
                    <td className="t-name">
                      <Link className="linklike" to={{ view: "product", pid: a.product_id }} state={{ from: "alerts" }} title={a.product_name}>{a.product_name}</Link>
                      <div className="small muted">Set {dayLabel(a.rearmed_at || a.created_at)}</div>
                    </td>
                    <td data-label="Alert">{alertRule(a)}</td>
                    <td className="t-num" data-label="Price now">
                      {a.current_price == null ? <span className="muted">Not known</span> : <b>{fmt(a.current_price)}</b>}
                      {a.in_stock === false && <div className="small muted">Out of stock</div>}
                    </td>
                    <td data-label="Status">
                      <div className="status">
                        <Badge tone={a.triggered ? "mark" : undefined}>{a.triggered ? "Fired" : "Watching"}</Badge>
                        {a.triggered && <div className="small muted">{a.triggered_price ? `${fmt(a.triggered_price)}, ` : ""}{dayLabel(a.triggered_at)}</div>}
                        {a.triggered && <div className="small muted">{mailNote(a)}</div>}
                      </div>
                    </td>
                    <td className="t-act">
                      <span className="cellrow cellrow--end">
                        {a.triggered && confirm !== a._id && <Button variant="ghost" className="btn--sm" disabled={busy === a._id} onClick={() => act(a, "rearm")}>Watch again</Button>}
                        {confirm === a._id && <Button variant="ghost" className="btn--sm" onClick={() => setConfirm(null)}>Keep</Button>}
                        <Button variant="danger" className="btn--sm" disabled={busy === a._id} onClick={() => act(a, "delete")}>{confirm === a._id ? "Confirm delete" : "Delete"}</Button>
                      </span>
                      {problem?.id === a._id && <div className="help help--error" role="alert">{problem.message}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </main>
  );
}

// ── Watchlist (saved products) and recently viewed ────────────────────────────
function ListTable({ caption, list, dateHead, priceHead, onOpenProduct, demo, live }) {
  const [problem, setProblem] = useState("");
  const remove = key => { setProblem(""); list.remove(key).catch(err => setProblem(`Not removed. ${apiProblem(err)}`)); };
  return (
    <div className="panel panel--flush">
      <table className="table table--stack">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Product</th><th scope="col">Store</th><th scope="col">{priceHead}</th>
            {live && <th scope="col">Price now</th>}
            <th scope="col">{dateHead}</th><th scope="col"><span className="visually-hidden">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {list.items.map(e => {
            const pid = e.product_id || (e.key.startsWith("pid:") ? e.key.slice(4) : "");
            return (
              <tr key={e.key} data-testid="list-row">
                <td className="t-name">
                  {pid
                    ? <Link className="linklike" to={{ view: "product", pid }} state={{ from: "saved" }} title={titleOf(e.item)}>{titleOf(e.item)}</Link>
                    : <button type="button" className="linklike" title={titleOf(e.item)} onClick={() => onOpenProduct(e.item)}>{titleOf(e.item)}</button>}
                </td>
                <td data-label="Store">{isDemoProduct(demo, e.item) ? "Demo product" : storeName(e.item.source || e.item.store) || "SmartBuyr record"}</td>
                <td className="t-num" data-label={priceHead}>{fmt(e.price)}</td>
                {live && (
                  <td className="t-num" data-label="Price now">
                    {e.current_price != null ? <b>{fmt(e.current_price)}</b> : <span className="muted">Not tracked</span>}
                    {e.current_price != null && e.price > 0 && e.current_price !== e.price && (
                      <div className="small muted">{e.current_price < e.price ? `${fmt(e.price - e.current_price)} lower` : `${fmt(e.current_price - e.price)} higher`}</div>
                    )}
                  </td>
                )}
                <td data-label={dateHead}>{dayLabel(e.at)}</td>
                <td className="t-act"><Button variant="ghost" className="btn--sm" onClick={() => remove(e.key)} aria-label={`Remove ${titleOf(e.item)}`}>Remove</Button></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {problem && <p className="help help--error" role="alert">{problem}</p>}
    </div>
  );
}

export function WatchlistPage({ onOpenProduct }) {
  const saved = useList("saved");
  const recent = useList("recent");
  const demo = useDemo();
  return (
    <main id="main" className="screen">
      <div className="container">
        <div className="screen__head">
          <h1 className="screen__title">Watchlist</h1>
          <p className="muted">
            {saved.signedIn ? "Saved to your account, with the price each product had when you added it."
              : <>Kept in this browser. <Link to={{ view: "account", next: "?view=saved" }}>Sign in</Link> to keep it across devices; what is here comes with you.</>}
          </p>
        </div>
        <div className="stack">
          {saved.status === "loading" && <div className="panel" role="status" aria-label="Loading your watchlist"><div className="skel-rows">{[0, 1, 2].map(i => <div key={i} className="skel skel--row" />)}</div></div>}
          {saved.status === "error" && (
            <StateBox error title="Your watchlist did not load">
              <p>{apiProblem(saved.error)}</p>
              <Button variant="ghost" className="btn--sm" onClick={saved.retry}>Try again</Button>
            </StateBox>
          )}
          {saved.status === "ok" && saved.items.length === 0 && (
            <StateBox title="Nothing on your watchlist yet">
              <p>Paste a product link on the home page, or open a product and press Add to watchlist.</p>
              <Link className="btn btn--ink btn--sm" to={{}}>Track a product</Link>
            </StateBox>
          )}
          {saved.status === "ok" && saved.items.length > 0 && (
            <ListTable caption="Watching" list={saved} priceHead="Price when added" dateHead="Added" live={saved.signedIn} onOpenProduct={onOpenProduct} demo={demo} />
          )}
          {recent.status === "ok" && recent.items.length > 0 && (
            <ListTable caption="Recently viewed" list={recent} priceHead="Price seen" dateHead="Viewed" onOpenProduct={onOpenProduct} demo={demo} />
          )}
        </div>
      </div>
    </main>
  );
}

// ── Deals ─────────────────────────────────────────────────────────────────────
export function DealsPage() {
  const res = useApi("/api/deals?days=30");
  const deals = res.data?.deals || [];
  return (
    <main id="main" className="screen">
      <div className="container">
        <div className="screen__head">
          <h1 className="screen__title">Deals</h1>
          <p className="muted">Tracked products whose recorded price is furthest below their own high of the last 30 days.</p>
        </div>
        {res.status === "loading" && <div className="panel" role="status" aria-label="Loading deals"><div className="skel-rows">{[0, 1, 2].map(i => <div key={i} className="skel skel--row" />)}</div></div>}
        {res.status === "error" && (
          <StateBox error title="Deals did not load">
            <p>{apiProblem(res.error)}</p>
            <Button variant="ghost" className="btn--sm" onClick={res.retry}>Try again</Button>
          </StateBox>
        )}
        {res.status === "ok" && deals.length === 0 && (
          <StateBox title="No price drops recorded in the last 30 days">
            <p>A product appears here when a scheduled check records a lower price than an earlier one.</p>
            <Link className="btn btn--ink btn--sm" to={{}}>Track a product</Link>
          </StateBox>
        )}
        {res.status === "ok" && deals.length > 0 && (
          <>
            <div className="panel panel--flush">
              <table className="table table--stack">
                <thead>
                  <tr><th scope="col">Product</th><th scope="col">Price now</th><th scope="col">30-day high</th><th scope="col">Drop</th><th scope="col">Score</th></tr>
                </thead>
                <tbody>
                  {deals.map(d => (
                    <tr key={d._id} data-testid="deal-row">
                      <td className="t-name">
                        <Link className="linklike" to={{ view: "product", pid: d._id }} state={{ from: "deals" }} title={d.name}>{d.name}</Link>
                        <div className="small muted">{storeName(d.store)}</div>
                      </td>
                      <td className="t-num t-big" data-label="Price now">{fmt(d.current_price)}</td>
                      <td className="t-num" data-label="30-day high"><span className="strike">{fmt(d.was_price)}</span></td>
                      <td className="t-num" data-label="Drop"><b>{d.drop_pct}%</b></td>
                      <td data-label="Score">{d.deal_score == null ? <span className="muted">Not enough history</span> : `${d.deal_score} of 100`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small muted table-note">{res.data.score_note}</p>
          </>
        )}
      </div>
    </main>
  );
}
