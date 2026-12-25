import { useEffect, useMemo, useRef, useState } from "react";
import { API_BASE, postJSON } from "../app/api";
import { isDemoProduct, useDemo } from "../app/demo";
import { apiProblem, dayLabel, timeLabel, useApi } from "../app/hooks";
import { alertBody, fmt, guidanceLines, isObjectId, isWebUrl, priceOf, productKey, storeName, titleOf, toSeries } from "../app/logic";
import { useConfig, useList, useSession } from "../app/session";
import LineChart from "../components/LineChart";
import { AffiliateNote, Badge, Button, CopyLink, Link, SourceChip, Stars, StateBox, StoreLink } from "../components/ui";

// Finds the record SmartBuyr keeps for a product: sample (demo mode), tracked, untracked, loading or error.
function useTracked(product, sample) {
  const path = sample ? null
    : isObjectId(product._id) ? `/api/products/${product._id}`
    : `/api/products/resolve?title=${encodeURIComponent(titleOf(product))}`;
  const res = useApi(path);
  if (sample) return { status: "sample", record: null, pid: null, error: null, retry: () => {} };
  if (res.status === "ok") return { status: "tracked", record: res.data, pid: res.data._id, error: null, retry: res.retry };
  if (res.status === "error" && res.error.status === 404) return { status: "untracked", record: null, pid: null, error: res.error, retry: res.retry };
  return { status: res.status === "error" ? "error" : "loading", record: null, pid: null, error: res.error, retry: res.retry };
}

function RangePicker({ range, setRange }) {
  return (
    <div className="seg" role="group" aria-label="Range in days">
      {[7, 30, 90].map(d => (
        <button key={d} type="button" aria-pressed={range === d} onClick={() => setRange(d)}>{d} days</button>
      ))}
    </div>
  );
}

// Demo mode only: the line is generated in the browser and says so.
function SampleHistory({ product, demo }) {
  const [range, setRange] = useState(30);
  const history = useMemo(() => demo.generatePriceHistory(product.current_price, range), [demo, product.current_price, range]);
  return (
    <div>
      <div className="panel__head">
        <h2 className="panel__title visually-hidden">Price history</h2>
        <RangePicker range={range} setRange={setRange} />
      </div>
      <p className="notice"><Badge tone="mark">Demo data</Badge> This is a demo product. The line is generated in the browser and is not a record of real prices.</p>
      <LineChart data={history} label={`Demo price line for the last ${range} days`} />
    </div>
  );
}

function RecordedHistory({ pid }) {
  const [range, setRange] = useState(30);
  const hist = useApi(`/api/price-history/${pid}?days=${range}`);
  const rows = hist.data?.data;
  const series = useMemo(() => toSeries(rows || []), [rows]);
  const pts = series.points;
  const prices = pts.map(p => p.price);
  const ok = hist.status === "ok";
  return (
    <div>
      <div className="panel__head">
        <div>
          <h2 className="panel__title visually-hidden">Price history</h2>
          {ok && prices.length > 0 && (
            <dl className="kv">
              <div><dt>Lowest</dt><dd>{fmt(Math.min(...prices))}</dd></div>
              <div><dt>Highest</dt><dd>{fmt(Math.max(...prices))}</dd></div>
              <div><dt>Prices recorded</dt><dd className="num">{(rows || []).length}</dd></div>
            </dl>
          )}
        </div>
        <RangePicker range={range} setRange={setRange} />
      </div>
      {hist.status === "loading" && <div className="skel skel--chart" role="status" aria-label="Loading price history" />}
      {hist.status === "error" && (
        <StateBox error title="Price history did not load">
          <p>{apiProblem(hist.error)}</p>
          <Button variant="ghost" className="btn--sm" onClick={hist.retry}>Try again</Button>
        </StateBox>
      )}
      {ok && pts.length === 0 && (
        <StateBox title={`No prices recorded in the last ${range} days`}>
          <p className="muted">Try a longer range.</p>
        </StateBox>
      )}
      {ok && pts.length === 1 && (
        <StateBox title="One price recorded so far">
          <p>{fmt(pts[0].price)} on {pts[0].date}. The line appears once a second price is recorded, at the next scheduled check.</p>
        </StateBox>
      )}
      {ok && pts.length >= 2 && (
        <>
          <LineChart data={pts} label={`Recorded prices over the last ${range} days`} />
          <p className="chart__note">
            {series.byDay ? "Each point is the lowest price recorded that day." : "Each point is the lowest price recorded at one check."}
            {" "}<a href={`${API_BASE}/api/price-history/${pid}/export.csv`}>Download every recorded price (CSV)</a>
          </p>
        </>
      )}
    </div>
  );
}

// Where today's price sits in its own recorded range. Shown only when the record is long enough.
function RangeMeter({ w }) {
  if (!w || w.position == null) return null;
  return (
    <div className="meter">
      <div className="meter__head"><span>Last {w.days} days</span><span className="num">{fmt(w.low)} to {fmt(w.high)}</span></div>
      <div className="meter__track" role="img" aria-label={`Today is ${Math.round(w.position * 100)}% of the way from the lowest to the highest price of the last ${w.days} days`}>
        <span className="meter__mark" style={{ left: `${Math.round(w.position * 100)}%` }} />
      </div>
      <div className="meter__ends small muted"><span>Lowest</span><span>Highest</span></div>
    </div>
  );
}

export function Guidance({ pid }) {
  const res = useApi(`/api/price-history/${pid}/guidance`);
  const g = res.data;
  const lines = guidanceLines(g);
  return (
    <section className="guidance" aria-labelledby="guidance-title">
      <h2 className="panel__title" id="guidance-title">Buy or wait</h2>
      {res.status === "loading" && <div className="skel skel--row" role="status" aria-label="Loading guidance" />}
      {res.status === "error" && (
        <>
          <p className="help help--error" role="alert">Guidance did not load. {apiProblem(res.error)}</p>
          <Button variant="ghost" className="btn--sm" onClick={res.retry}>Try again</Button>
        </>
      )}
      {res.status === "ok" && !g.enough && <p className="muted" data-testid="guidance-thin">{g.reason}</p>}
      {res.status === "ok" && g.enough && (
        <div className="guidance__body" data-testid="guidance">
          {g.verdict && (
            <p className="guidance__verdict">
              <b>{g.verdict.text}</b>{" "}
              <span className="tag">Rule of thumb</span>
            </p>
          )}
          <div className="guidance__meters">
            <RangeMeter w={g.range_30} />
            {g.range_90 && g.range_90.days_with_prices > (g.range_30?.days_with_prices || 0) && <RangeMeter w={g.range_90} />}
          </div>
          <ul className="guidance__lines">{lines.map(l => <li key={l.key}>{l.text}</li>)}</ul>
          <p className="small muted">{g.verdict?.note} Based on {g.days_with_prices} days of recorded prices since {dayLabel(g.first_day)}.</p>
        </div>
      )}
    </section>
  );
}

function SellerTable({ sellers, pid }) {
  const sorted = [...sellers].sort((a, b) => a.price - b.price);
  const best = sorted[0]?.price;
  return (
    <>
      <table className="table table--stack">
        <thead>
          <tr><th scope="col">Seller</th><th scope="col">Price</th><th scope="col">Against the best</th><th scope="col"><span className="visually-hidden">Open</span></th></tr>
        </thead>
        <tbody>
          {sorted.map((s, i) => {
            const store = s.seller_name.toLowerCase();
            return (
              <tr key={s.seller_name} className={i === 0 ? "is-best" : undefined}>
                <td className="t-name">
                  <span className="cellrow">{s.seller_name}{!s.in_stock && <span className="tag tag--error">Out of stock</span>}</span>
                </td>
                <td className="t-num t-big" data-label="Price">{fmt(s.price)}</td>
                <td className="t-num" data-label="Against the best">{i === 0 ? <Badge tone="ink">Best price</Badge> : <span>+{fmt(s.price - best)}</span>}</td>
                <td className="t-act">
                  {isWebUrl(s.url) && storeName(store)
                    ? <StoreLink pid={pid} store={store} url={s.url} className="btn btn--sm">Open store</StoreLink>
                    : <span className="small muted">No store link recorded</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <AffiliateNote />
    </>
  );
}

function ReviewsPanel({ reviews }) {
  const total = reviews.length;
  const avg = (reviews.reduce((s, r) => s + r.rating, 0) / total).toFixed(1);
  const dist = { 5: 0, 4: 0, 3: 0, 2: 0, 1: 0 };
  reviews.forEach(r => { dist[Math.max(1, Math.min(5, Math.round(r.rating)))]++; });
  return (
    <div>
      <div className="reviews__summary">
        <div>
          <div className="reviews__avg">{avg}</div>
          <Stars rating={parseFloat(avg)} size={16} />
          <div className="small muted">{total} reviews</div>
        </div>
        <div className="dist">
          {[5, 4, 3, 2, 1].map(star => (
            <div key={star} className="dist__row">
              <span>{star} star</span>
              <div className="dist__track"><div className="dist__bar" style={{ transform: `scaleX(${dist[star] / total})` }} /></div>
              <span>{dist[star]}</span>
            </div>
          ))}
        </div>
      </div>
      {reviews.map(r => (
        <article key={r._id} className="review">
          <div className="review__head">
            <div>
              <div><b>{r.user_name}</b></div>
              <div className="cellrow"><Stars rating={r.rating} size={12} />{r.verified && <Badge>Verified</Badge>}</div>
            </div>
            <span className="review__date">{r.created_at}</span>
          </div>
          <h3 className="review__title">{r.title}</h3>
          <p>{r.body}</p>
          {(r.pros.length > 0 || r.cons.length > 0) && (
            <div className="proscons">
              {r.pros.length > 0 && <ul aria-label="Pros">{r.pros.map(p => <li key={p}>+ {p}</li>)}</ul>}
              {r.cons.length > 0 && <ul aria-label="Cons" className="muted">{r.cons.map(c => <li key={c}>− {c}</li>)}</ul>}
            </div>
          )}
        </article>
      ))}
    </div>
  );
}

function RecordedReviews({ pid }) {
  const res = useApi(`/api/reviews/${pid}`);
  if (res.status === "loading") return <div className="skel skel--chart" role="status" aria-label="Loading reviews" />;
  if (res.status === "error") {
    return (
      <StateBox error title="Reviews did not load">
        <p>{apiProblem(res.error)}</p>
        <Button variant="ghost" className="btn--sm" onClick={res.retry}>Try again</Button>
      </StateBox>
    );
  }
  const reviews = (res.data?.reviews || []).map(r => ({
    ...r, user_name: r.user_name || "Anonymous", pros: r.pros || [], cons: r.cons || [], created_at: dayLabel(r.created_at),
  }));
  if (reviews.length === 0) {
    return (
      <StateBox title="No reviews recorded yet">
        <p className="muted">SmartBuyr has no reviews stored for this product. Any rating shown above is the store’s own.</p>
      </StateBox>
    );
  }
  return <ReviewsPanel reviews={reviews} />;
}

function ProductReviews({ product, tracked, demo }) {
  if (tracked.status === "sample") {
    if (product._id !== demo.MOCK_PRODUCTS[0]._id) {
      return <StateBox title="No reviews for this demo product"><p className="muted">Reviews appear for products SmartBuyr has recorded.</p></StateBox>;
    }
    return (
      <>
        <p className="notice"><Badge tone="mark">Demo reviews</Badge> Written for this demo product, not collected from buyers.</p>
        <ReviewsPanel reviews={demo.MOCK_REVIEWS} />
      </>
    );
  }
  if (tracked.status === "tracked") return <RecordedReviews pid={tracked.pid} />;
  if (tracked.status === "loading") return <div className="skel skel--chart" role="status" aria-label="Looking this product up" />;
  if (tracked.status === "error") {
    return (
      <StateBox error title="Reviews did not load">
        <p>{apiProblem(tracked.error)}</p>
        <Button variant="ghost" className="btn--sm" onClick={tracked.retry}>Try again</Button>
      </StateBox>
    );
  }
  return <StateBox title="No reviews recorded yet"><p className="muted">SmartBuyr has no record of this product yet, so it has no reviews for it.</p></StateBox>;
}

// ── Alert dialog ──────────────────────────────────────────────────────────────
const ALERT_KINDS = [
  ["target", "Target price", "When the price is at or below an amount you choose."],
  ["lowest_in_days", "Lowest in days", "When the price is below every price recorded in the days before."],
  ["drop_percent", "Drops by percent", "When the price falls this far below today's price."],
  ["any_drop", "Any drop", "The next time the recorded price goes down at all."],
  ["back_in_stock", "Back in stock", "When it was out of stock and can be bought again."],
];

function AlertDialog({ product, tracked, onClose }) {
  const { status: sessionStatus, user } = useSession();
  const config = useConfig();
  const price = tracked.record?.current_price || priceOf(product);
  const [kind, setKind] = useState("target");
  const [values, setValues] = useState({ target_price: Math.round(price * 0.9) || "", days: 30, percent: 10 });
  const [status, setStatus] = useState({ kind: "idle", field: "", message: "" });
  const dialogRef = useRef(null);
  const busy = status.kind === "busy";

  useEffect(() => { dialogRef.current?.querySelector("input, a, button")?.focus(); }, []);
  useEffect(() => {
    const onKey = e => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const blocked = tracked.status === "sample" ? "This is a demo product, so there is no recorded price to watch."
    : tracked.status === "untracked" ? "SmartBuyr is not tracking this product yet. Press Track this product first."
    : tracked.status === "error" ? "SmartBuyr could not reach its API to look this product up. Try again in a minute."
    : tracked.status === "loading" ? "Looking this product up…"
    : "";

  const submit = e => {
    e.preventDefault();
    if (blocked || busy) return;
    const checked = alertBody(kind, values, price);
    if (!checked.body) {
      setStatus({ kind: "error", field: checked.field, message: checked.message });
      dialogRef.current?.querySelector(`input[name="${checked.field}"]`)?.focus();
      return;
    }
    setStatus({ kind: "busy", field: "", message: "" });
    postJSON("/api/alerts/", { product_id: tracked.pid, ...checked.body })
      .then(() => setStatus({ kind: "saved", field: "", message: "" }))
      .catch(err => setStatus({ kind: "error", field: "", message: err.status === 409 ? "You already have this alert." : `The alert was not saved. ${apiProblem(err)}` }));
  };
  const field = (name, label, suffix) => (
    <label className="field">
      <span className="field__label">{label}</span>
      <span className="field__row">
        <input className="input" type="number" name={name} inputMode="decimal" autoComplete="off" value={values[name]}
          onChange={e => setValues(v => ({ ...v, [name]: e.target.value }))}
          aria-invalid={status.field === name ? "true" : undefined} aria-describedby="alert-help" />
        {suffix && <span className="muted">{suffix}</span>}
      </span>
    </label>
  );

  return (
    <div className="overlay" onClick={onClose}>
      <div className="dialog" ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="alert-title" onClick={e => e.stopPropagation()}>
        {sessionStatus !== "loading" && !user ? (
          <>
            <h2 className="dialog__title" id="alert-title">Sign in to set an alert</h2>
            <p>An alert is emailed to the address you sign in with, so SmartBuyr needs to know it is yours.</p>
            <div className="dialog__actions">
              <Button onClick={onClose} variant="ghost">Cancel</Button>
              <Link className="btn btn--ink" to={{ view: "account", next: window.location.search }}>Sign in</Link>
            </div>
          </>
        ) : status.kind === "saved" ? (
          <>
            <h2 className="dialog__title" id="alert-title">Alert set</h2>
            <p role="status">SmartBuyr checks this price on a schedule. {config?.email
              ? `When the alert fires, one email goes to ${user?.email}.`
              : "Email is not set up on this server, so no email will be sent: the Alerts page shows when it fires."}</p>
            <div className="dialog__actions">
              <Button onClick={onClose} variant="ghost">Close</Button>
              <Link className="btn btn--ink" to={{ view: "alerts" }}>See my alerts</Link>
            </div>
          </>
        ) : (
          <form onSubmit={submit} noValidate className="dialog__form">
            <div>
              <h2 className="dialog__title" id="alert-title">Price alert</h2>
              <p className="muted">{titleOf(product)}, now {fmt(price)}</p>
            </div>
            <fieldset className="choice">
              <legend className="field__label">Tell me when</legend>
              {ALERT_KINDS.map(([k, label]) => (
                <label key={k} className="choice__item">
                  <input type="radio" name="kind" value={k} checked={kind === k} onChange={() => { setKind(k); setStatus({ kind: "idle", field: "", message: "" }); }} />
                  <span>{label}</span>
                </label>
              ))}
            </fieldset>
            <p className="small muted">{ALERT_KINDS.find(k => k[0] === kind)[2]} It fires once; you can re-arm it from Alerts.</p>
            {kind === "target" && field("target_price", "Target price, in rupees")}
            {kind === "lowest_in_days" && field("days", "Number of days", "days")}
            {kind === "drop_percent" && field("percent", "Drop", "percent")}
            <p className={status.kind === "error" ? "help help--error" : "help"} id="alert-help" role="status">
              {status.kind === "error" ? status.message : blocked}
            </p>
            <div className="dialog__actions">
              <Button onClick={onClose} variant="ghost">Cancel</Button>
              <Button type="submit" disabled={!!blocked || busy} aria-busy={busy || undefined}>{busy ? "Saving…" : "Set alert"}</Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

// ── Product page ──────────────────────────────────────────────────────────────
export function ProductDetailPage({ product, onBack, backLabel = "Back", onTracked }) {
  const demo = useDemo();
  const sample = isDemoProduct(demo, product);
  const [tab, setTab] = useState("price");
  const [showAlert, setShowAlert] = useState(false);
  const [track, setTrack] = useState({ status: "idle", message: "" });
  const tracked = useTracked(product, sample);
  const key = productKey(product, p => isDemoProduct(demo, p));
  const saved = useList("saved");
  const recent = useList("recent");
  const record = tracked.record;
  const pid = tracked.pid;
  const savedKey = pid ? `pid:${pid}` : key;
  const isSaved = saved.has(savedKey) || saved.has(key);
  const [saveProblem, setSaveProblem] = useState("");

  const name = record?.name || titleOf(product);
  const price = record?.current_price || priceOf(product);
  const store = record?.store || product.source || product.store;
  const snapshot = { _id: pid || product._id, name, image_url: record?.image_url || product.image_url, source: store, product_url: product.product_url };

  const recentReady = recent.status !== "loading";
  useEffect(() => {
    if (!recentReady || tracked.status === "loading") return;
    recent.add({ key: savedKey, item: snapshot, price }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedKey, recentReady, tracked.status]);

  // Once SmartBuyr has a record for a searched product, the address carries its id, so the link can be shared.
  useEffect(() => {
    if (pid && onTracked) onTracked(pid);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  const toggleSave = () => {
    setSaveProblem("");
    const done = isSaved
      ? Promise.all([savedKey, key].filter((k, i, a) => a.indexOf(k) === i && saved.has(k)).map(k => saved.remove(k)))
      : saved.add({ key: savedKey, item: snapshot, price });
    done.catch(err => setSaveProblem(`Not saved. ${apiProblem(err)}`));
  };

  const startTracking = () => {
    setTrack({ status: "busy", message: "" });
    postJSON("/api/track", { url: product.product_url })
      .then(body => { setTrack({ status: "idle", message: "" }); onTracked?.(body.product._id); tracked.retry(); })
      .catch(err => setTrack({ status: "error", message: err.detail || apiProblem(err) }));
  };

  const origPrice = sample ? product.highest_price : (record?.original_price || product.original_price);
  const lowest = sample ? product.lowest_price : record?.lowest_price;
  const highest = sample ? product.highest_price : record?.highest_price;
  const image = record?.image_url || product.image_url;
  const rating = product.avg_rating || product.rating || record?.avg_rating;
  const reviews = product.review_count || record?.review_count;
  const sellers = record?.seller_prices?.length ? record.seller_prices : product.seller_prices || [];
  const inStock = record ? record.in_stock !== false : product.in_stock !== false;
  const checkedAt = record?.last_checked_at || record?.updated_at;
  const TABS = [["price", "Price history"], ["sellers", "Sellers"], ["reviews", "Reviews"]];

  return (
    <main id="main">
      {showAlert && <AlertDialog product={product} tracked={tracked} onClose={() => setShowAlert(false)} />}
      <div className="backbar">
        <div className="container"><button type="button" className="btn btn--sm" onClick={onBack}>{backLabel}</button></div>
      </div>

      <div className="screen screen--narrow">
        <div className="container">
          <div className={image ? "product" : "product product--bare"}>
            {image && (
              <div className="product__photo">
                <img src={image} alt={name} width="560" height="560" />
              </div>
            )}

            <div className="product__info">
              <h1 className="product__name">{name}</h1>
              {sample && <p className="notice"><Badge tone="mark">Demo data</Badge> A demo product. Its prices, sellers and ratings are examples, not store data.</p>}
              <div className="product__meta">
                {store && <SourceChip source={store} />}
                {!inStock && <span className="tag tag--error">Out of stock</span>}
                {rating > 0 && (
                  <span className="rating">
                    <Stars rating={rating} size={14} />
                    <b className="num">{rating}</b>
                    {reviews > 0 && <span className="muted num">({Number(reviews).toLocaleString("en-IN")} reviews)</span>}
                  </span>
                )}
              </div>

              <div className="pricebox">
                <div className="pricebox__now">
                  <div className="pricebox__figure" data-testid="price">{fmt(price)}</div>
                  {origPrice > price && <div className="pricebox__was"><span className="strike num">{fmt(origPrice)}</span> <span className="small muted">list price</span></div>}
                  {checkedAt && <div className="small muted" data-testid="price-time">Recorded {timeLabel(checkedAt)}</div>}
                </div>
                {(lowest || highest) && (
                  <dl className="pricebox__stats">
                    {lowest && <div><dt>{sample ? "Lowest (demo)" : "Lowest recorded"}</dt><dd>{fmt(lowest)}</dd></div>}
                    {highest && <div><dt>{sample ? "Highest (demo)" : "Highest recorded"}</dt><dd>{fmt(highest)}</dd></div>}
                  </dl>
                )}
              </div>

              <div className="product__actions">
                {tracked.status === "untracked" && isWebUrl(product.product_url) ? (
                  <Button onClick={startTracking} disabled={track.status === "busy"} aria-busy={track.status === "busy" || undefined}>
                    {track.status === "busy" ? "Starting…" : "Track this product"}
                  </Button>
                ) : (
                  <Button onClick={() => setShowAlert(true)}>Set price alert</Button>
                )}
                <button type="button" className="btn" aria-pressed={isSaved} onClick={toggleSave} disabled={saved.status === "loading"}>
                  {isSaved ? "On watchlist" : "Add to watchlist"}
                </button>
                {pid ? <StoreLink pid={pid} store={storeName(store) ? store : undefined} />
                  : <StoreLink url={product.product_url} store={product.source} />}
                <CopyLink />
              </div>
              {track.status === "error" && <p className="help help--error" role="alert">{track.message}</p>}
              {saveProblem && <p className="help help--error" role="alert">{saveProblem}</p>}
              {!saved.signedIn && isSaved && <p className="small muted">Kept in this browser. <Link to={{ view: "account" }}>Sign in</Link> to keep your watchlist across devices.</p>}
              <AffiliateNote stores={store ? [store] : undefined} />
            </div>
          </div>

          {pid && <Guidance pid={pid} />}

          <div className="tabs" role="tablist" aria-label="Product details">
            {TABS.map(([k, label]) => (
              <button key={k} type="button" role="tab" id={`tab-${k}`} aria-selected={tab === k} aria-controls="product-panel" onClick={() => setTab(k)}>{label}</button>
            ))}
          </div>

          <div className={tab === "sellers" && sellers.length > 0 ? "panel panel--flush" : "panel"} role="tabpanel" id="product-panel" aria-labelledby={`tab-${tab}`}>
            {tab === "price" && (
              tracked.status === "sample" ? <SampleHistory product={{ current_price: price }} demo={demo} />
              : tracked.status === "tracked" ? <RecordedHistory pid={pid} />
              : (
                <div>
                  <div className="panel__head"><h2 className="panel__title visually-hidden">Price history</h2></div>
                  {tracked.status === "loading" && <div className="skel skel--chart" role="status" aria-label="Looking this product up" />}
                  {tracked.status === "error" && (
                    <StateBox error title="Price history did not load">
                      <p>{apiProblem(tracked.error)}</p>
                      <Button variant="ghost" className="btn--sm" onClick={tracked.retry}>Try again</Button>
                    </StateBox>
                  )}
                  {tracked.status === "untracked" && (
                    <StateBox title="No recorded prices yet">
                      <p className="muted">SmartBuyr starts a record when a product is tracked. Press Track this product and its price is checked on a schedule from then on.</p>
                    </StateBox>
                  )}
                </div>
              )
            )}
            {tab === "sellers" && (sellers.length > 0
              ? <SellerTable sellers={sellers} pid={pid} />
              : <p className="muted">No seller prices recorded.</p>)}
            {tab === "reviews" && <ProductReviews product={product} tracked={tracked} demo={demo} />}
          </div>
        </div>
      </div>
    </main>
  );
}

// A product link that carries only a record id: load the record, then show it.
export function TrackedProductRoute({ pid, ...rest }) {
  const res = useApi(`/api/products/${pid}`);
  if (res.status === "ok") return <ProductDetailPage key={pid} product={res.data} {...rest} />;
  return (
    <main id="main" className="screen">
      <div className="container">
        {res.status === "error" ? (
          <StateBox error as="h1" title={res.error.status === 404 ? "This product is not in SmartBuyr’s records" : "This product did not load"}>
            <p>{res.error.status === 404 ? "The link points at a record that no longer exists." : apiProblem(res.error)}</p>
            <div className="chips">
              {res.error.status !== 404 && <Button className="btn--sm" onClick={res.retry}>Try again</Button>}
              <Button variant="ghost" className="btn--sm" onClick={rest.onBack}>Back</Button>
            </div>
          </StateBox>
        ) : (
          <div className="skel skel--chart" role="status" aria-label="Loading the product" />
        )}
      </div>
    </main>
  );
}
