import { useEffect, useMemo, useState } from "react";
import { api } from "../app/api";
import { useDemo } from "../app/demo";
import { apiProblem, useApi } from "../app/hooks";
import { fmt, isObjectId, pct } from "../app/logic";
import { useList } from "../app/session";
import { Badge, Button, CopyLink, Link, ProductPhoto, Stars, StateBox } from "../components/ui";

const lowest = (a, b, get) => (get(a) <= get(b) ? a._id : b._id);
const highest = (a, b, get) => (get(a) >= get(b) ? a._id : b._id);
const drop = p => (p.highest_price ? Math.abs(pct(p.current_price, p.highest_price)) : 0);

const ROWS = [
  { key: "current_price", label: "Price now", render: p => <b className="num t-big">{fmt(p.current_price)}</b>, winner: (a, b) => lowest(a, b, p => p.current_price) },
  { key: "lowest_price", label: "Lowest recorded", render: p => <span className="num">{fmt(p.lowest_price)}</span>, winner: (a, b) => lowest(a, b, p => p.lowest_price) },
  { key: "highest_price", label: "Highest recorded", render: p => <span className="num">{fmt(p.highest_price)}</span> },
  { key: "price_drop", label: "Below its high", render: p => <span className="num">{drop(p)}%</span>, winner: (a, b) => highest(a, b, drop) },
  { key: "avg_rating", label: "Store rating", render: p => (p.avg_rating > 0 ? <span className="rating"><Stars rating={p.avg_rating} size={13} /><b className="num">{p.avg_rating}</b></span> : <span className="muted">Not recorded</span>) },
  { key: "sellers", label: "Sellers recorded", render: p => <span className="num">{(p.seller_prices || []).length}</span> },
];

// The products named in the address: records by id, plus demo products in demo mode.
function useProducts(ids, demo) {
  const [records, setRecords] = useState({});
  const wanted = ids.filter(isObjectId).join(",");
  useEffect(() => {
    let live = true;
    wanted.split(",").filter(Boolean).forEach(id => {
      api(`/api/products/${id}`)
        .then(p => { if (live) setRecords(r => ({ ...r, [id]: p })); })
        .catch(error => { if (live) setRecords(r => ({ ...r, [id]: { _id: id, error } })); });
    });
    return () => { live = false; };
  }, [wanted]);
  return ids.map(id => {
    if (!id) return null;
    if (isObjectId(id)) return records[id] || { _id: id, loading: true };
    return demo?.MOCK_PRODUCTS.find(p => p._id === id) || null;
  });
}

function Slot({ product, index, choices, onSelect, onRemove }) {
  const [open, setOpen] = useState(false);
  if (!product) {
    return (
      <div className="slot slot--empty">
        <button type="button" className="btn btn--sm slot__add" aria-expanded={open} onClick={() => setOpen(o => !o)}>Add product</button>
        {open && (
          <div className="slot__menu">
            {choices.length === 0 && <p className="small muted">Nothing to add yet. Products you track or view appear here.</p>}
            {choices.map(p => (
              <button type="button" className="slot__option" key={p._id} onClick={() => { onSelect(index, p._id); setOpen(false); }}>
                <span><b>{p.name}</b></span>
              </button>
            ))}
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="slot">
      <div className="slot__photo"><ProductPhoto src={product.image_url} alt="" width={320} height={180} /></div>
      <div className="slot__body">
        <div className="slot__name">{product.loading ? "Loading…" : product.error ? "This product did not load" : product.name}</div>
        <button type="button" className="btn btn--sm" onClick={() => onRemove(index)} aria-label={`Remove ${product.name || "this product"}`}>Remove</button>
      </div>
    </div>
  );
}

export default function ComparePage({ ids, onIds }) {
  const demo = useDemo();
  const saved = useList("saved");
  const recent = useList("recent");
  const home = useApi("/api/home");
  const chosen = useMemo(() => (ids || "").split(",").concat(["", "", ""]).slice(0, 3), [ids]);
  const slots = useProducts(chosen, demo);
  const setSlot = (i, id) => onIds(chosen.map((c, j) => (j === i ? id : c)).join(","));

  // What can be added: tracked products from the watchlist, recently viewed and the home page lists.
  const choices = useMemo(() => {
    const seen = new Set(chosen.filter(Boolean));
    const out = [];
    const push = (id, name) => { if (id && name && !seen.has(id)) { seen.add(id); out.push({ _id: id, name }); } };
    [...saved.items, ...recent.items].forEach(e => {
      const pid = e.product_id || (e.key.startsWith("pid:") ? e.key.slice(4) : "");
      if (isObjectId(pid)) push(pid, e.item?.name || e.item?.title);
    });
    [...(home.data?.most_tracked || []), ...(home.data?.biggest_drops || [])].forEach(p => push(p._id, p.name));
    (demo?.MOCK_PRODUCTS || []).forEach(p => push(p._id, `${p.name} (demo)`));
    return out.slice(0, 30);
  }, [saved.items, recent.items, home.data, demo, chosen]);

  const ready = slots.filter(p => p && !p.loading && !p.error);
  const failed = slots.find(p => p?.error);
  const hasTwo = ready.length >= 2;
  const anyDemo = slots.some(p => p && !isObjectId(p._id));

  return (
    <main id="main" className="screen screen--narrow">
      <div className="container">
        <div className="screen__head">
          <h1 className="screen__title">Compare products</h1>
          <p className="muted">Up to three tracked products side by side, on the prices SmartBuyr has recorded.</p>
          {anyDemo && <p className="notice"><Badge tone="mark">Demo data</Badge> A demo product is in this comparison. Its figures are examples, not store data.</p>}
          <div><CopyLink className="btn--sm" /></div>
        </div>

        {failed && (
          <StateBox error title="A product in this comparison did not load">
            <p>{failed.error.status === 404 ? "Its record no longer exists. Remove it and choose another." : apiProblem(failed.error)}</p>
          </StateBox>
        )}

        <div className="compare">
          <table>
            <caption>Recorded prices and ratings</caption>
            <thead>
              <tr>
                <td />
                {slots.map((product, i) => (
                  <th key={i} scope="col">
                    <Slot product={product} index={i} choices={choices} onSelect={setSlot} onRemove={idx => setSlot(idx, "")} />
                  </th>
                ))}
              </tr>
            </thead>
            {hasTwo && (
              <tbody>
                {ROWS.map(row => {
                  const winnerId = row.winner && ready.length === 2 ? row.winner(ready[0], ready[1]) : null;
                  return (
                    <tr key={row.key}>
                      <th scope="row">{row.label}</th>
                      {slots.map((product, si) => {
                        const usable = product && !product.loading && !product.error;
                        const best = usable && winnerId && product._id === winnerId;
                        return (
                          <td key={si} className={best ? "is-best" : usable ? undefined : "is-empty"}>
                            {usable ? <span className="cellrow">{row.render(product)}{best && <Badge tone="ink">Best</Badge>}</span> : <span className="muted">Empty</span>}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            )}
          </table>
        </div>
        <p className="small muted compare__scroll">Scroll sideways to see every product.</p>

        {!hasTwo && (
          <div className="compare__hint">
            <p className="muted">Add at least two products to compare them.</p>
            {choices.length === 0 && <Link className="btn btn--sm" to={{}}>Track a product first</Link>}
          </div>
        )}
        {hasTwo && <div className="compare__hint"><Button variant="ghost" className="btn--sm" onClick={() => onIds("")}>Clear the comparison</Button></div>}
      </div>
    </main>
  );
}
