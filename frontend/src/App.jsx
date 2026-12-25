import { isDemoProduct, useDemo } from "./app/demo";
import { isObjectId, productKey } from "./app/logic";
import { navigate, useRoute } from "./app/route";
import { useTrackOrSearch } from "./app/track";
import { Footer, NavBar } from "./components/Chrome";
import { Button, StateBox } from "./components/ui";
import AccountPage from "./views/Account";
import AdminPage from "./views/Admin";
import ComparePage from "./views/Compare";
import HomePage from "./views/Home";
import { PrivacyPage, TermsPage } from "./views/Legal";
import { AlertsPage, DealsPage, WatchlistPage } from "./views/Lists";
import { ProductDetailPage, TrackedProductRoute } from "./views/Product";
import LiveSearchPage from "./views/Search";

const VIEWS = ["search", "product", "alerts", "compare", "saved", "deals", "account", "signin", "admin", "terms", "privacy"];

export default function App() {
  const route = useRoute();
  const demo = useDemo();
  const view = VIEWS.includes(route.view) ? (route.view === "signin" ? "account" : route.view) : "";
  const isProduct = view === "product";
  const from = isProduct ? (route.state?.from || "") : view;
  const quick = useTrackOrSearch();

  const handleSearch = q => navigate({ view: "search", q });
  const handleViewProduct = product => {
    const state = { from: view || "home" };
    if (isDemoProduct(demo, product)) navigate({ view: "product", id: product._id }, { state });
    else if (isObjectId(product._id)) navigate({ view: "product", pid: product._id }, { state });
    else navigate({ view: "product", q: route.q }, { state: { ...state, item: product } });
  };
  const handleBack = () => {
    if (route.state?.inApp && route.state.from !== undefined) window.history.back();
    else navigate({ view: route.q ? "search" : "", q: route.q });
  };
  const handleTracked = pid => {
    if (route.pid !== pid) navigate({ view: "product", pid, q: route.q }, { replace: true, state: route.state });
  };

  let selectedProduct = null;
  if (isProduct) {
    if (route.id) selectedProduct = demo?.MOCK_PRODUCTS.find(p => p._id === route.id) || null;
    else if (route.state?.item && !isObjectId(route.pid)) selectedProduct = route.state.item;
  }
  const loadsRecord = isProduct && !selectedProduct && isObjectId(route.pid);
  const detail = {
    onBack: handleBack,
    backLabel: route.state?.from === "search" ? "Back to results" : "Back",
    onTracked: handleTracked,
  };

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <NavBar view={from === "home" ? "" : from} onSearch={quick.submit} searchDup={view === "search" || view === ""} />
      {quick.status !== "idle" && (
        <div className="container">
          <p className={quick.status === "error" ? "help help--error" : "help"} role="status">{quick.status === "busy" ? "Reading the price from the store…" : quick.message}</p>
        </div>
      )}
      {isProduct && selectedProduct && <ProductDetailPage key={productKey(selectedProduct, p => isDemoProduct(demo, p))} product={selectedProduct} {...detail} />}
      {loadsRecord && <TrackedProductRoute key={route.pid} pid={route.pid} {...detail} />}
      {isProduct && !selectedProduct && !loadsRecord && (
        <main id="main" className="screen">
          <div className="container">
            <StateBox as="h1" title="This product link cannot be opened here">
              <p>A product opened from a search is kept in this browser tab until SmartBuyr tracks it. Run the search again to find it.</p>
              <Button className="btn--sm" onClick={() => handleSearch(route.q)}>{route.q ? `Search “${route.q}” again` : "Search products"}</Button>
            </StateBox>
          </div>
        </main>
      )}
      {view === "" && <HomePage onViewProduct={handleViewProduct} />}
      {view === "search" && (
        <LiveSearchPage key={route.q} initialQuery={route.q} setSearch={handleSearch} onViewProduct={handleViewProduct}
          source={route.source} sort={route.sort}
          onParams={patch => navigate({ ...route, ...patch }, { replace: true, state: route.state })} />
      )}
      {view === "alerts" && <AlertsPage />}
      {view === "saved" && <WatchlistPage onOpenProduct={handleViewProduct} />}
      {view === "deals" && <DealsPage />}
      {view === "compare" && <ComparePage ids={route.ids} onIds={ids => navigate({ view: "compare", ids }, { replace: true, state: route.state })} />}
      {view === "account" && <AccountPage key={route.token} token={route.token} next={route.next} failed={route.signin === "failed"} />}
      {view === "admin" && <AdminPage />}
      {view === "terms" && <TermsPage />}
      {view === "privacy" && <PrivacyPage />}
      <Footer />
    </>
  );
}
