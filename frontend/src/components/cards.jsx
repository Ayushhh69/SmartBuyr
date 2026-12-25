import { fmt, storeName } from "../app/logic";
import { timeLabel } from "../app/hooks";
import { Link, ProductPhoto, Stars } from "./ui";

// A product SmartBuyr has a record of, as one line of an index: the name, what was recorded, the price.
export function RecordRow({ product, note, state }) {
  return (
    <li className="row">
      {product.image_url && <div className="row__photo"><ProductPhoto src={product.image_url} alt="" width={96} height={96} /></div>}
      <div className="row__main">
        <h3 className="row__name"><Link to={{ view: "product", pid: product._id }} state={state}>{product.name}</Link></h3>
        <div className="small muted">
          {storeName(product.store) || "Recorded"}{product.last_checked_at ? `, ${timeLabel(product.last_checked_at)}` : ""}
        </div>
      </div>
      {note && <div className="row__note">{note}</div>}
      <div className="row__price">{fmt(product.current_price)}</div>
    </li>
  );
}

// A product SmartBuyr has a record of, as a cell of a grid (most tracked).
export function RecordCard({ product, note, state }) {
  return (
    <article className="card">
      {product.image_url && (
        <div className="card__photo card__photo--fit">
          <ProductPhoto src={product.image_url} alt="" />
        </div>
      )}
      <div className="card__body">
        <h3 className="card__title card__title--clamp">
          <Link to={{ view: "product", pid: product._id }} state={state}>{product.name}</Link>
        </h3>
        <div className="card__price">{fmt(product.current_price)}</div>
        {note && <div className="small">{note}</div>}
        <div className="small muted">
          {storeName(product.store) || "Recorded"}{product.last_checked_at ? `, ${timeLabel(product.last_checked_at)}` : ""}
        </div>
      </div>
    </article>
  );
}

// One result of a live search.
export function SearchResultCard({ item, onClick }) {
  const savings = item.original_price && item.price ? item.original_price - item.price : 0;
  return (
    <article className="card">
      {item.image_url && (
        <div className="card__photo card__photo--fit">
          <ProductPhoto src={item.image_url} alt="" />
        </div>
      )}
      <div className="card__body">
        <h2 className="card__title card__title--clamp">{item.title}</h2>
        <div className="small muted">{storeName(item.source)}{item.in_stock === false ? ", out of stock" : ""}</div>
        {item.rating > 0 && (
          <div className="rating">
            <Stars rating={item.rating} size={12} />
            <b className="num">{item.rating}</b>
            {item.review_count > 0 && <span className="muted num">({Number(item.review_count).toLocaleString("en-IN")})</span>}
          </div>
        )}
        <div className="card__foot">
          <div>
            <div className="card__price">{fmt(item.price)}</div>
            {savings > 0 && <div className="small muted"><span className="strike num">{fmt(item.original_price)}</span> list price</div>}
          </div>
          <button type="button" className="btn btn--sm card__go" onClick={onClick} aria-label={`View details of ${item.title}`}>View details</button>
        </div>
      </div>
    </article>
  );
}

export function SkeletonCard() {
  return (
    <div className="card" aria-hidden="true">
      <div className="skel skel--photo" />
      <div className="card__body">
        <div className="skel skel--line w-90" />
        <div className="skel skel--line w-60" />
        <div className="skel skel--line w-45" />
      </div>
    </div>
  );
}
