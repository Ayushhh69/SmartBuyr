import { useEffect, useRef, useState } from "react";
import { fmt } from "../app/logic";

// ── Line chart ────────────────────────────────────────────────────────────────
// One series over time, drawn for the data: an ink line, hairline grid, the low marked.
export default function LineChart({ data, label }) {
  const [hover, setHover] = useState(null);
  // Drawn at the width it is given, so the axis text stays one size on a phone and on a desk.
  const [W, setW] = useState(720);
  const boxRef = useRef(null);
  useEffect(() => {
    const el = boxRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(entries => { const w = Math.round(entries[0].contentRect.width); if (w > 0) setW(w); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const H = W < 520 ? 220 : 300, L = 64, R = 16, T = 28, B = 30;
  if (!data || data.length < 2) return null;
  const prices = data.map(d => d.price);
  const lo = Math.min(...prices), hi = Math.max(...prices);
  const pad = Math.max((hi - lo) * 0.12, hi * 0.01, 1);
  const y0 = Math.max(0, lo - pad), y1 = hi + pad;
  const x = i => L + (i / (data.length - 1)) * (W - L - R);
  const y = v => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
  const path = data.map((d, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(d.price).toFixed(1)}`).join(" ");
  const ticks = [0, 1, 2, 3].map(t => y0 + ((y1 - y0) * t) / 3);
  const step = Math.max(1, Math.ceil((data.length - 1) / Math.max(1, Math.floor((W - L - R) / 96))));
  const xLabels = data.map((d, i) => i).filter(i => i % step === 0 && data.length - 1 - i >= step / 2).concat(data.length - 1);
  const lowIdx = prices.indexOf(lo);
  const lowX = Math.min(Math.max(x(lowIdx), L + 52), W - R - 52);
  const lowUp = y(lo) + 34 > H - B;
  const at = hover == null ? null : data[hover];

  const pick = e => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    const i = Math.round(((px - L) / (W - L - R)) * (data.length - 1));
    setHover(Math.max(0, Math.min(data.length - 1, i)));
  };
  const step1 = e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const cur = hover == null ? data.length - 1 : hover;
    setHover(Math.max(0, Math.min(data.length - 1, cur + (e.key === "ArrowRight" ? 1 : -1))));
  };

  return (
    <div className="chart" ref={boxRef}>
      <p className="chart__readout">
        {at ? <><b>{at.date}</b> {fmt(at.price)}</> : <span className="muted">Point at the line, or use the arrow keys, to read a day.</span>}
      </p>
      <svg className="price-chart" viewBox={`0 0 ${W} ${H}`} role="img" tabIndex={0}
        aria-label={`${label}. Low ${fmt(lo)}, high ${fmt(hi)}, ${data.length} points.`}
        onPointerMove={pick} onPointerDown={pick} onPointerLeave={() => setHover(null)} onKeyDown={step1}>
        {ticks.map(t => (
          <g key={t}>
            <line className="chart__grid" x1={L} x2={W - R} y1={y(t)} y2={y(t)} />
            <text className="chart__axis" x={L - 8} y={y(t) + 4} textAnchor="end">{fmt(Math.round(t))}</text>
          </g>
        ))}
        {xLabels.map(i => (
          <text key={i} className="chart__axis" x={x(i)} y={H - 8} textAnchor={i === data.length - 1 ? "end" : i === 0 ? "start" : "middle"}>{data[i].date}</text>
        ))}
        <path className="chart__line" d={path} />
        <circle className="chart__dot" cx={x(lowIdx)} cy={y(lo)} r="4" />
        <rect className="chart__low-box" x={lowX - 50} y={lowUp ? y(lo) - 32 : y(lo) + 10} width="100" height="22" />
        <text className="chart__low-text" x={lowX} y={lowUp ? y(lo) - 17 : y(lo) + 25} textAnchor="middle">Low {fmt(lo)}</text>
        {at && (
          <g>
            <line className="chart__cursor" x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
            <circle className="chart__dot" cx={x(hover)} cy={y(at.price)} r="4" />
          </g>
        )}
      </svg>
      <p className="chart__note">The price axis starts at {fmt(Math.round(y0))}, not at zero.</p>
    </div>
  );
}
