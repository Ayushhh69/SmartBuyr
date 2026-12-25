import { useState } from "react";
import { API_BASE } from "../app/api";
import { DEMO } from "../app/demo";
import { useConfig, useSession } from "../app/session";
import { AffiliateNote, Link } from "./ui";

const NAV_LINKS = [["search", "Search"], ["deals", "Deals"], ["saved", "Watchlist"], ["alerts", "Alerts"], ["compare", "Compare"]];

export function NavBar({ view, onSearch, searchDup = false }) {
  const [val, setVal] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const { user } = useSession();
  const links = close => (
    <>
      {NAV_LINKS.map(([k, label]) => (
        <Link key={k} to={{ view: k }} className="nav__link" aria-current={view === k ? "page" : undefined} onClickCapture={close}>{label}</Link>
      ))}
      <Link to={{ view: "account" }} className="nav__link nav__account" aria-current={view === "account" ? "page" : undefined} onClickCapture={close}>
        {user ? "Account" : "Sign in"}
      </Link>
    </>
  );
  return (
    <nav className="nav" aria-label="Main">
      <div className="container nav__in">
        <Link to={{}} className="nav__brand" aria-label="SmartBuyr home">
          <span className="nav__mark">
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="4,15 8,9 13,12 20,4" />
              <polyline points="16,4 20,4 20,8" />
            </svg>
          </span>
          SmartBuyr
        </Link>

        <form className={searchDup ? "nav__search nav__search--dup" : "nav__search"} role="search"
          onSubmit={e => { e.preventDefault(); if (val.trim()) { onSearch(val.trim()); setVal(""); } }}>
          <input
            className="input" type="search" name="q" autoComplete="off"
            aria-label="Search Amazon and Flipkart, or paste a product link"
            value={val} onChange={e => setVal(e.target.value)}
            placeholder="Search, or paste a product link"
          />
        </form>

        <div className="nav__links">{links(undefined)}</div>

        <button type="button" className="nav__link nav__menu" aria-expanded={menuOpen} aria-controls="nav-drawer"
          onClick={() => setMenuOpen(o => !o)}>Menu</button>

        {menuOpen && <div className="nav__links--drawer" id="nav-drawer">{links(() => setMenuOpen(false))}</div>}
      </div>
    </nav>
  );
}

export function Footer() {
  const config = useConfig();
  return (
    <footer className="footer">
      <div className="container footer__in">
        <div className="footer__notes">
          {DEMO && <p className="notice"><span className="tag tag--mark">Demo mode</span> Sample products are switched on in this build. They are not real store data.</p>}
          {config?.fixture_data && <p className="notice"><span className="tag tag--mark">Test data</span> This server is running on test prices. No store is being read.</p>}
          <AffiliateNote />
          <p className="small muted">Prices and availability are as recorded at the time shown beside them and change often. Check the store before you buy.</p>
        </div>
        <ul className="footer__links">
          <li><Link to={{ view: "terms" }}>Terms</Link></li>
          <li><Link to={{ view: "privacy" }}>Privacy</Link></li>
          <li><a href={`${API_BASE}/api/deals.rss`}>Deals feed (RSS)</a></li>
          <li><Link to={{ view: "admin" }}>Status</Link></li>
        </ul>
      </div>
    </footer>
  );
}
