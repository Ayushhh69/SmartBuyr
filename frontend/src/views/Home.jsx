import { useDemo } from "../app/demo";
import { apiProblem, useApi } from "../app/hooks";
import { fmt } from "../app/logic";
import { RecordCard, RecordRow } from "../components/cards";
import TrackBox from "../components/TrackBox";
import { Badge, Button, Link, ProductPhoto, StateBox } from "../components/ui";

// Counted from the database on every load. A count of zero is not shown.
const FIGURES = [
  ["products_tracked", "Products tracked"],
  ["prices_recorded", "Prices recorded"],
  ["alerts_watching", "Alerts watching"],
  ["alert_emails_sent", "Alert emails sent"],
];

function Figures({ counts }) {
  const shown = FIGURES.filter(([k]) => counts[k] > 0);
  if (shown.length === 0) return null;
  return (
    <dl className="figures" data-testid="figures">
      {shown.map(([k, label]) => (
        <div key={k}><dt>{label}</dt><dd className="num">{Number(counts[k]).toLocaleString("en-IN")}</dd></div>
      ))}
    </dl>
  );
}

function DemoProducts({ demo, onViewProduct }) {
  return (
    <section className="index" aria-labelledby="demo-title">
      <div className="container">
        <div className="headrow">
          <h2 id="demo-title">Demo products</h2>
          <Badge tone="mark">Demo data</Badge>
        </div>
        <p className="notice">These sample products are shown because this build has demo mode on. Their prices are examples, not store data.</p>
        <div className="grid product-grid">
          {demo.MOCK_PRODUCTS.map(p => (
            <article className="card" key={p._id}>
              <div className="card__photo"><ProductPhoto src={p.image_url} alt="" /></div>
              <div className="card__body">
                <h3 className="card__title">{p.name}</h3>
                <div className="card__foot">
                  <div className="card__price">{fmt(p.current_price)}</div>
                  <button type="button" className="btn btn--sm card__go" onClick={() => onViewProduct(p)} aria-label={`View ${p.name}`}>View</button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

export default function HomePage({ onViewProduct }) {
  const home = useApi("/api/home");
  const demo = useDemo();
  const data = home.data;
  const empty = home.status === "ok" && data.biggest_drops.length === 0 && data.most_tracked.length === 0;
  const state = { from: "home" };
  return (
    <main id="main" className="home">
      <section className="hero">
        <div className="container hero__grid">
          <div className="hero__text">
            <h1>Never overpay for anything again.</h1>
            <p className="lead">SmartBuyr records a product’s price and emails you when it drops.</p>
          </div>
          <div className="hero__action">
            <TrackBox />
          </div>
          {home.status === "ok" && <Figures counts={data.counts} />}
        </div>
      </section>

      {home.status === "loading" && (
        <section className="index" aria-label="Loading tracked products">
          <div className="container"><div className="skel-rows">{[0, 1, 2, 3].map(i => <div key={i} className="skel skel--row" />)}</div></div>
        </section>
      )}

      {home.status === "error" && (
        <section className="index">
          <div className="container">
            <StateBox error title="Tracked products did not load">
              <p>{apiProblem(home.error)}</p>
              <Button variant="ghost" className="btn--sm" onClick={home.retry}>Try again</Button>
            </StateBox>
          </div>
        </section>
      )}

      {empty && (
        <section className="index">
          <div className="container">
            <StateBox title="Nothing is tracked yet">
              <p>Paste a product link above and it becomes the first product on this page. Price drops and the most watched products appear here as the record grows.</p>
            </StateBox>
          </div>
        </section>
      )}

      {home.status === "ok" && data.biggest_drops.length > 0 && (
        <section className="index" aria-labelledby="drops-title">
          <div className="container">
            <div className="headrow">
              <h2 id="drops-title">Biggest recorded drops</h2>
              <Link className="btn" to={{ view: "deals" }}>All deals</Link>
            </div>
            <ul className="rows">
              {data.biggest_drops.map(p => (
                <RecordRow key={p._id} product={p} state={state}
                  note={<><b className="num">{p.drop_pct}% lower</b> than {fmt(p.was_price)}, its high in the last {p.window_days} days</>} />
              ))}
            </ul>
          </div>
        </section>
      )}

      {home.status === "ok" && data.most_tracked.length > 0 && (
        <section className="index index--quiet" aria-labelledby="tracked-title">
          <div className="container">
            <div className="headrow"><h2 id="tracked-title">Most tracked</h2></div>
            <div className="grid product-grid">
              {data.most_tracked.map(p => (
                <RecordCard key={p._id} product={p} state={state}
                  note={<span className="num">On {p.watchers} {p.watchers === 1 ? "watchlist" : "watchlists"}</span>} />
              ))}
            </div>
          </div>
        </section>
      )}

      {demo && <DemoProducts demo={demo} onViewProduct={onViewProduct} />}
    </main>
  );
}
