import { useEffect, useState } from "react";
import { api } from "../app/api";
import { useDemo } from "../app/demo";
import { apiProblem } from "../app/hooks";
import { storeName } from "../app/logic";
import { SearchResultCard, SkeletonCard } from "../components/cards";
import { useTrackOrSearch } from "../app/track";
import { Button as GlowButton, CopyLink, StateBox } from "../components/ui";

// ── Live Search Page ──────────────────────────────────────────────────────────
// Results are kept for the session, and one request is shared between callers,
// so Back from a product (or a double mount in development) does not search the stores again.
const SEARCH_CACHE = new Map();
const SEARCH_FLIGHT = new Map();
const SORTS = ["price_asc", "price_desc", "rating", "discount"];

function fetchSearch(q, source, max) {
  const url = `/api/search/?q=${encodeURIComponent(q)}&source=${source}&max_results=${max}`;
  if (!SEARCH_FLIGHT.has(url)) {
    SEARCH_FLIGHT.set(url, api(url).finally(() => SEARCH_FLIGHT.delete(url)));
  }
  return SEARCH_FLIGHT.get(url);
}

// One search, settled into the state the page shows: ok with results, or error.
async function searchOnce(q, source = "all", max = 12) {
  let next;
  try {
    const data = await fetchSearch(q, source, max);
    const found = data.results || [];
    const count = s => found.filter(r => r.source === s).length;
    next = {
      status: "ok", results: found, error: null,
      meta: { amazon: data.amazon_count ?? count("amazon"), flipkart: data.flipkart_count ?? count("flipkart"), cached: data.cached, total: data.total, stores: data.source_status || null },
    };
    SEARCH_CACHE.set(q, next);
  } catch (error) {
    next = { status: "error", results: [], meta: null, error };
  }
return next;
}

export default function LiveSearchPage({ initialQuery, setSearch, onViewProduct, source, sort, onParams }) {
  const query = initialQuery || "";
  const demo = useDemo();
  const track = useTrackOrSearch();
  const [inputVal, setInputVal] = useState(query);
  const [run, setRun] = useState(() => SEARCH_CACHE.get(query) || { status: query ? "loading" : "idle", results: [], meta: null, error: null });
  const { results, meta } = run;
  const loading = run.status === "loading";
  const filter = source === "amazon" || source === "flipkart" ? source : "all";
  const sortBy = SORTS.includes(sort) ? sort : "default";
  const setFilter = val => onParams({ source: val === "all" ? "" : val });
  const setSortBy = val => onParams({ sort: val === "default" ? "" : val });

  const runSearch = (q, source = "all", max = 12) => {
    if (!q.trim()) return;
    setRun({ status: "loading", results: [], meta: null, error: null });
    searchOnce(q, source, max).then(setRun);
  };

  // The owner's sample results, shown only when asked for and marked as samples.
  const showSample = () => {
    const sample = demo.generateMockSearchResults(query);
    const count = s => sample.filter(r => r.source === s).length;
    const next = { status: "ok", results: sample, error: null, meta: { amazon: count("amazon"), flipkart: count("flipkart"), cached: false, total: sample.length, mock: true, stores: null } };
    SEARCH_CACHE.set(query, next);
    setRun(next);
  };

  // The first render already shows the loading state for a query that is not cached.
  useEffect(() => {
    if (!initialQuery || SEARCH_CACHE.has(initialQuery)) return;
    let live = true;
    searchOnce(initialQuery).then(next => { if (live) setRun(next); });
    return () => { live = false; };
  }, [initialQuery]);

  const go = q => {
    const text = q.trim();
    if (!text) return;
    if (/^https?:\/\//i.test(text) || /^(www\.)?[a-z0-9-]+\.[a-z]{2,}\//i.test(text)) { track.submit(text); return; }
    setSearch(text);
    if (text === query) runSearch(text);
  };

  const sorted = [...results].sort((a, b) => {
    if (sortBy === "price_asc") return (a.price || 0) - (b.price || 0);
    if (sortBy === "price_desc") return (b.price || 0) - (a.price || 0);
    if (sortBy === "rating") return (b.rating || 0) - (a.rating || 0);
    if (sortBy === "discount") return (b.discount_pct || 0) - (a.discount_pct || 0);
    return 0;
  });
  const displayed = filter === "all" ? sorted : sorted.filter(r => r.source === filter);

  // What each store did, said plainly when one of them came back with nothing.
  const storeNotes = [];
  if (meta && !meta.mock) {
    ["amazon", "flipkart"].forEach(s => {
      const state = meta.stores?.[s] || (meta[s] === 0 ? "empty" : "ok");
      if (state === "not_configured") storeNotes.push(`No price source is set up for ${storeName(s)} on this server, so it was not searched.`);
      if (state === "failed") storeNotes.push(`${storeName(s)} could not be reached, so its prices are missing from this search.`);
      if (state === "empty") storeNotes.push(`${storeName(s)} returned nothing for this search. Stores sometimes turn away automated requests, so this may not mean the product is missing there.`);
    });
  }

  return (
    <main id="main" className="screen">
      <div className="container">
        <form className="searchbar" role="search" onSubmit={e => { e.preventDefault(); go(inputVal); }}>
          <input className="input" type="search" name="q" autoComplete="off" aria-label="Search Amazon and Flipkart, or paste a product link"
            value={inputVal} onChange={e => setInputVal(e.target.value)}
            placeholder="Search, or paste a product link"
          />
          <GlowButton type="submit" disabled={track.status === "busy"}>{track.status === "busy" ? "Reading the price…" : "Search"}</GlowButton>
        </form>
        {track.status === "error" && <p className="help help--error" role="alert">{track.message}</p>}

        {/* Loading skeletons */}
        {loading && (
          <div>
            <div className="status-row" role="status">
              {["Amazon", "Flipkart"].map(s => (
                <span key={s} className="tag">Searching {s}…</span>
              ))}
            </div>
            <div className="grid search-result-grid">
              {Array(8).fill(0).map((_, i) => <SkeletonCard key={i} />)}
            </div>
          </div>
        )}

        {/* The API did not answer */}
        {run.status === "error" && (
          <StateBox error as="h1" title="The search did not run">
            <p>{apiProblem(run.error)} No store was searched, so there are no prices to show.</p>
            <div className="chips">
              <GlowButton className="btn--sm" onClick={() => runSearch(query)}>Try again</GlowButton>
              {demo && <GlowButton variant="ghost" className="btn--sm" onClick={showSample}>Show demo results</GlowButton>}
            </div>
          </StateBox>
        )}

        {/* Results */}
        {!loading && results.length > 0 && (
          <>
            <div className="toolbar">
              <div className="toolbar__group">
                <span>
                  <b className="num">{displayed.length}</b> results for <b>“{query}”</b>
                </span>
                {meta?.mock && <span className="tag tag--mark">Demo data, not real prices</span>}
                {meta?.cached && <span className="tag">Saved result, up to 30 minutes old</span>}
                {meta && <span className="muted num">Amazon {meta.amazon}, Flipkart {meta.flipkart}</span>}
              </div>
              <div className="toolbar__group">
                <div className="seg" role="group" aria-label="Store">
                  {[["all", "All"], ["amazon", "Amazon"], ["flipkart", "Flipkart"]].map(([val, label]) => (
                    <button key={val} type="button" aria-pressed={filter === val} onClick={() => setFilter(val)}>{label}</button>
                  ))}
                </div>
                <select className="input input--app" aria-label="Sort results" name="sort" value={sortBy} onChange={e => setSortBy(e.target.value)}>
                  <option value="default">Sort by relevance</option>
                  <option value="price_asc">Price, low to high</option>
                  <option value="price_desc">Price, high to low</option>
                  <option value="rating">Best rated</option>
                  <option value="discount">Biggest discount</option>
                </select>
                <CopyLink className="btn--sm" />
              </div>
            </div>
            {storeNotes.map(note => <p key={note} className="notice" role="status">{note}</p>)}
            {displayed.length === 0 && (
              <StateBox title={`No ${storeName(filter)} results in this search`}>
                <GlowButton variant="ghost" className="btn--sm" onClick={() => setFilter("all")}>Show all stores</GlowButton>
              </StateBox>
            )}
            <div className="grid search-result-grid">
              {displayed.map((item, i) => (
                <SearchResultCard key={`${item.source}-${i}`} item={item} onClick={() => onViewProduct(item)} />
              ))}
            </div>
          </>
        )}

        {/* Empty */}
        {run.status === "ok" && results.length === 0 && query && (
          <StateBox as="h1" title="No results found">
            <p>Amazon and Flipkart both returned nothing for “{query}”. Stores sometimes turn away automated requests, so this may not mean the product is missing.</p>
            <p className="muted">Try a different search term</p>
            <div className="chips">
              <GlowButton className="btn--sm" onClick={() => runSearch(query)}>Try again</GlowButton>
              {demo && <GlowButton variant="ghost" className="btn--sm" onClick={showSample}>Show demo results</GlowButton>}
            </div>
          </StateBox>
        )}

        {/* Prompt */}
        {!loading && !query && (
          <div className="state">
            <h1 className="state__title">Search Amazon and Flipkart</h1>
            <p className="muted">Results open inside SmartBuyr, where you can track a product and set an alert.</p>
            <div className="chips">
              {["Sony headphones", "iPhone 15", "Nike shoes", "Samsung TV", "MacBook Air", "Gaming laptop", "Air purifier", "Milk frother"].map(s => (
                <button key={s} type="button" className="btn btn--sm" onClick={() => go(s)}>{s}</button>
              ))}
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
