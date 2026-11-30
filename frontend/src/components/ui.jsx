import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import { STATUS_LABELS } from "../api.js";

export function LogoMark({ size = 30 }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <defs>
        <linearGradient id="lm-g" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#3d7563" />
          <stop offset="1" stopColor="#22483c" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="18" fill="url(#lm-g)" />
      <g fill="#fff">
        <rect x="13" y="26" width="4.5" height="12" rx="2.25" />
        <rect x="21.5" y="19" width="4.5" height="26" rx="2.25" />
        <rect x="30" y="14" width="4.5" height="36" rx="2.25" />
        <rect x="38.5" y="22" width="4.5" height="20" rx="2.25" />
        <rect x="47" y="28" width="4.5" height="8" rx="2.25" opacity=".7" />
      </g>
      <path d="M49 9.5c.5 2.6 1.4 3.5 4 4-2.6.5-3.5 1.4-4 4-.5-2.6-1.4-3.5-4-4 2.6-.5 3.5-1.4 4-4z" fill="#c9f0dc" />
    </svg>
  );
}

export function Brand() {
  return (
    <span className="brand">
      <LogoMark />
      <span>
        Protokol<em>.ai</em>
      </span>
    </span>
  );
}

export function StatusChip({ status, progress }) {
  return (
    <span className={`chip chip-${status}`}>
      {(status === "processing" || status === "pending") && <i className="pulse" />}
      {STATUS_LABELS[status]}
      {status === "processing" && progress > 0 && ` · ${progress}%`}
    </span>
  );
}

export function Sheet({ title, icon, onClose, children, wide, footer }) {
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className={`sheet ${wide ? "sheet-wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="sheet-head">
          {icon}
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Yopish">
            <X size={18} />
          </button>
        </div>
        {children}
        {footer}
      </div>
    </div>
  );
}

/** Bosh sahifadagi bezak to'lqin (statik, yengil animatsiya) */
export function DecoWave({ bars = 13, seed = 1, height = 70 }) {
  const items = [];
  for (let i = 0; i < bars; i++) {
    const v = Math.abs(Math.sin((i + 1) * 1.7 * seed) * 0.8 + Math.sin(i * 0.6) * 0.2);
    items.push(
      <i key={i} style={{ height: `${Math.max(12, v * height)}px`, animationDelay: `${(i * 0.11) % 1.2}s` }} />
    );
  }
  return (
    <div className="deco-wave" aria-hidden="true">
      {items}
    </div>
  );
}

/** Kanvasga cho'qqilar asosida to'lqin chizish (pleyer va mini pleyer) */
export function drawBars(canvas, peaks, { progress = 0, played = "#fff", rest = "rgba(255,255,255,.35)", bar = 3, gap = 2, minH = 2 } = {}) {
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const n = Math.max(1, Math.floor((w + gap) / (bar + gap)));
  const src = peaks?.length ? peaks : null;
  for (let i = 0; i < n; i++) {
    let v = 0.08;
    if (src) {
      const a = Math.floor((i / n) * src.length);
      const b = Math.max(a + 1, Math.floor(((i + 1) / n) * src.length));
      for (let k = a; k < b; k++) v = Math.max(v, src[k] || 0);
    }
    const bh = Math.max(minH, v * h);
    const x = i * (bar + gap);
    ctx.fillStyle = (i + 0.5) / n <= progress ? played : rest;
    roundRect(ctx, x, (h - bh) / 2, bar, bh, bar / 2);
  }
}

function roundRect(ctx, x, y, w, h, r) {
  r = Math.min(r, h / 2, w / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
  ctx.fill();
}

export function useResizeRedraw(ref, draw) {
  const drawRef = useRef(draw);
  drawRef.current = draw;
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(() => drawRef.current());
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [ref]);
}

export function EmptyArt() {
  return (
    <svg className="art" viewBox="0 0 160 120" fill="none" aria-hidden="true">
      <rect x="20" y="14" width="96" height="92" rx="18" fill="#eef5f1" />
      <rect x="34" y="34" width="52" height="6" rx="3" fill="#cfe0d7" />
      <rect x="34" y="48" width="64" height="6" rx="3" fill="#dde9e2" />
      <rect x="34" y="62" width="44" height="6" rx="3" fill="#dde9e2" />
      <rect x="34" y="76" width="56" height="6" rx="3" fill="#dde9e2" />
      <circle cx="116" cy="78" r="26" fill="#3d7563" />
      <g fill="#fff">
        <rect x="104" y="72" width="3" height="12" rx="1.5" />
        <rect x="110" y="66" width="3" height="24" rx="1.5" />
        <rect x="116" y="70" width="3" height="16" rx="1.5" />
        <rect x="122" y="64" width="3" height="28" rx="1.5" />
        <rect x="128" y="73" width="3" height="10" rx="1.5" />
      </g>
      <path d="M140 30c.6 3 1.6 4 4.6 4.6-3 .6-4 1.6-4.6 4.6-.6-3-1.6-4-4.6-4.6 3-.6 4-1.6 4.6-4.6z" fill="#8fb5a3" />
    </svg>
  );
}

export function Switch({ on, dark }) {
  return <span className={`switch ${dark ? "dark" : ""} ${on ? "on" : ""}`} aria-hidden="true" />;
}

/** Matn ichida topilgan so'zlarni belgilash (natijalar ro'yxati uchun) */
export function Highlight({ text, matches }) {
  if (!matches?.length) return text;
  const words = text.split(/(\s+)/);
  const marked = new Set();
  for (const [a, b] of matches) for (let i = a; i <= b; i++) marked.add(i);
  let wi = -1;
  return words.map((part, i) => {
    if (!part || /^\s+$/.test(part)) return part;
    wi += 1;
    return marked.has(wi) ? <mark key={i}>{part}</mark> : <span key={i}>{part}</span>;
  });
}
