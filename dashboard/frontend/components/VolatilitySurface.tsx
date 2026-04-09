'use client';
import { useEffect, useRef, useState } from 'react';
import type { JournalEntry } from '@/hooks/useJournalStats';

interface Props {
  trades: JournalEntry[];
}

// ── Black-Scholes cash-or-nothing (binary) ────────────────────────────────────

function normalCDF(x: number): number {
  const a1 =  0.254829592;
  const a2 = -0.284496736;
  const a3 =  1.421413741;
  const a4 = -1.453152027;
  const a5 =  1.061405429;
  const p  =  0.3275911;
  const sign = x < 0 ? -1 : 1;
  const t = 1.0 / (1.0 + p * Math.abs(x) / Math.sqrt(2));
  const y = 1.0 - (((((a5 * t + a4) * t) + a3) * t + a2) * t + a1) * t * Math.exp(-x * x / 2);
  return 0.5 * (1.0 + sign * y);
}

/** Binary (cash-or-nothing) call price */
function binaryCallPrice(S: number, K: number, r: number, T: number, sigma: number): number {
  if (sigma <= 0 || T <= 0) return S >= K ? Math.exp(-r * T) : 0;
  const d2 = (Math.log(S / K) + (r - 0.5 * sigma * sigma) * T) / (sigma * Math.sqrt(T));
  return Math.exp(-r * T) * normalCDF(d2);
}

/** Newton-Raphson IV solve for binary option */
function impliedVol(
  marketPrice: number,
  S: number,
  K: number,
  r: number,
  T: number
): number {
  let sigma = 0.5;
  const MAX_ITER = 50;
  const TOL = 1e-6;

  for (let i = 0; i < MAX_ITER; i++) {
    const price = binaryCallPrice(S, K, r, T, sigma);
    const diff = price - marketPrice;
    if (Math.abs(diff) < TOL) break;

    // Numerical vega (finite difference)
    const dS = 0.001;
    const vega = (binaryCallPrice(S, K, r, T, sigma + dS) - price) / dS;
    if (Math.abs(vega) < 1e-10) break;
    sigma -= diff / vega;
    sigma = Math.max(0.01, Math.min(5, sigma));
  }

  return sigma;
}

// ── Isometric 3D projection ───────────────────────────────────────────────────

function isoProject(
  x: number, y: number, z: number,
  rotX: number, rotY: number,
  scale: number, offsetX: number, offsetY: number
): { sx: number; sy: number } {
  // Rotate around Y axis
  const cosY = Math.cos(rotY);
  const sinY = Math.sin(rotY);
  const x1 = x * cosY - z * sinY;
  const z1 = x * sinY + z * cosY;

  // Rotate around X axis
  const cosX = Math.cos(rotX);
  const sinX = Math.sin(rotX);
  const y1 = y * cosX - z1 * sinX;
  const z2 = y * sinX + z1 * cosX;

  // Project to 2D (orthographic)
  const sx = offsetX + x1 * scale;
  const sy = offsetY - y1 * scale + z2 * 0.4 * scale;

  return { sx, sy };
}

function ivColor(iv: number): { r: number; g: number; b: number } {
  // Cold (blue) for low IV, hot (gold/red) for high IV
  const t = Math.min(1, Math.max(0, (iv - 0.2) / 2.0));
  if (t < 0.33) {
    // blue → green
    const s = t / 0.33;
    return { r: Math.floor(0 * (1 - s) + 0 * s), g: Math.floor(100 * (1-s) + 200 * s), b: Math.floor(255 * (1-s) + 100 * s) };
  } else if (t < 0.66) {
    const s = (t - 0.33) / 0.33;
    return { r: Math.floor(0 + 255 * s), g: Math.floor(200 * (1-s) + 200 * s), b: Math.floor(100 * (1-s)) };
  } else {
    const s = (t - 0.66) / 0.34;
    return { r: 255, g: Math.floor(200 * (1 - s) + 100 * s), b: 0 };
  }
}

export default function VolatilitySurface({ trades }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const rotRef = useRef({ x: 0.4, y: -0.7 });
  const dragRef = useRef({ dragging: false, lastX: 0, lastY: 0 });
  const rafRef = useRef<number>(0);
  const [pointCount, setPointCount] = useState(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    const W = container.clientWidth;
    const H = container.clientHeight;
    if (!W || !H) return;
    canvas.width = W;
    canvas.height = H;

    // ── Build IV surface from journal trades ──────────────────────────────────
    const MONEYNESS_STEPS = 10; // K/S from 0.3 to 0.95
    const EXPIRY_STEPS = 8;     // T from 0.1 to 1.0
    const r = 0.05;

    // Gather market data points from trades
    interface DataPoint { ks: number; T: number; iv: number }
    const dataPoints: DataPoint[] = [];

    for (const trade of trades) {
      const S = trade.entry_price;   // current market price
      const K = trade.exit_price;    // resolution price (0 or 1)
      const T = Math.max(0.01, Math.min(1, (trade.ts % (30 * 86400)) / (30 * 86400)));
      const marketPx = clamp(S, 0.01, 0.99);

      if (S <= 0 || S >= 1 || K <= 0 || T <= 0) continue;

      const ks = marketPx;
      const iv = impliedVol(marketPx, 1, K > 0.5 ? 1 : 0, r, T);
      if (iv > 0.05 && iv < 10) {
        dataPoints.push({ ks, T, iv });
      }
    }

    setPointCount(dataPoints.length);

    // Build grid of IV values via bilinear interpolation (or fallback to ~smile)
    const ksValues: number[] = [];
    const tValues: number[] = [];
    for (let i = 0; i <= MONEYNESS_STEPS; i++) {
      ksValues.push(0.30 + (i / MONEYNESS_STEPS) * 0.65);
    }
    for (let j = 0; j <= EXPIRY_STEPS; j++) {
      tValues.push(0.1 + (j / EXPIRY_STEPS) * 0.9);
    }

    // Build IV grid
    const ivGrid: number[][] = [];
    for (let j = 0; j <= EXPIRY_STEPS; j++) {
      const row: number[] = [];
      for (let i = 0; i <= MONEYNESS_STEPS; i++) {
        const ks = ksValues[i];
        const T = tValues[j];

        let iv: number;
        if (dataPoints.length >= 3) {
          // Inverse-distance weighted interpolation
          let weightedIV = 0;
          let totalWeight = 0;
          for (const dp of dataPoints) {
            const dks = ks - dp.ks;
            const dT  = T - dp.T;
            const dist = Math.sqrt(dks * dks + dT * dT) + 0.001;
            const w = 1 / (dist * dist);
            weightedIV += dp.iv * w;
            totalWeight += w;
          }
          iv = totalWeight > 0 ? weightedIV / totalWeight : defaultIV(ks, T);
        } else {
          iv = defaultIV(ks, T);
        }

        row.push(clamp(iv, 0.1, 4.0));
      }
      ivGrid.push(row);
    }

    // ── Drawing loop ──────────────────────────────────────────────────────────
    let autoRotAngle = 0;

    function draw() {
      rafRef.current = requestAnimationFrame(draw);

      const ctx = canvas!.getContext('2d');
      if (!ctx) return;

      ctx.fillStyle = '#000000';
      ctx.fillRect(0, 0, W, H);

      if (!dragRef.current.dragging) {
        autoRotAngle += 0.003;
      }

      const rotX = rotRef.current.x;
      const rotY = rotRef.current.y + autoRotAngle;
      const scale = Math.min(W, H) * 0.18;
      const offsetX = W * 0.5;
      const offsetY = H * 0.55;

      // Grid dimensions in model space
      const GRID_W = 4;
      const GRID_D = 2.5;
      const GRID_H_SCALE = 1.5;

      // Draw tiles back-to-front (painter's algorithm)
      // Collect all quads
      interface Quad {
        verts: Array<{ sx: number; sy: number }>;
        avgZ: number;
        color: string;
        iv: number;
      }

      const quads: Quad[] = [];

      for (let j = 0; j < EXPIRY_STEPS; j++) {
        for (let i = 0; i < MONEYNESS_STEPS; i++) {
          const corners = [
            { i, j }, { i: i + 1, j }, { i: i + 1, j: j + 1 }, { i, j: j + 1 }
          ];

          const ivVals = corners.map(c => ivGrid[c.j][c.i]);
          const avgIV = ivVals.reduce((a, b) => a + b, 0) / 4;

          const verts = corners.map(c => {
            const x = (c.i / MONEYNESS_STEPS - 0.5) * GRID_W;
            const z = (c.j / EXPIRY_STEPS - 0.5) * GRID_D;
            const y = (ivGrid[c.j][c.i] / 4) * GRID_H_SCALE;
            return isoProject(x, y, z, rotX, rotY, scale, offsetX, offsetY);
          });

          const avgSY = verts.reduce((a, v) => a + v.sy, 0) / 4;

          const col = ivColor(avgIV);
          const colorStr = `rgba(${col.r},${col.g},${col.b},0.7)`;

          quads.push({ verts, avgZ: avgSY, color: colorStr, iv: avgIV });
        }
      }

      // Sort back-to-front
      quads.sort((a, b) => b.avgZ - a.avgZ);

      for (const q of quads) {
        ctx.beginPath();
        ctx.moveTo(q.verts[0].sx, q.verts[0].sy);
        q.verts.slice(1).forEach(v => ctx.lineTo(v.sx, v.sy));
        ctx.closePath();
        ctx.fillStyle = q.color;
        ctx.fill();

        // Matrix green wireframe
        ctx.strokeStyle = 'rgba(0,255,65,0.25)';
        ctx.lineWidth = 0.5;
        ctx.stroke();
      }

      // Axes labels
      ctx.fillStyle = 'rgba(0,255,65,0.6)';
      ctx.font = '8px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';

      // Title
      ctx.fillStyle = 'rgba(0,255,65,0.5)';
      ctx.fillText('IV SURFACE — POLYMARKET BINARY', W / 2, 14);

      // Data point count
      ctx.fillText(`${dataPoints.length} trade data points`, W / 2, H - 8);
    }

    draw();

    // Drag to rotate
    const onMouseDown = (e: MouseEvent) => {
      dragRef.current = { dragging: true, lastX: e.clientX, lastY: e.clientY };
    };
    const onMouseMove = (e: MouseEvent) => {
      if (!dragRef.current.dragging) return;
      const dx = e.clientX - dragRef.current.lastX;
      const dy = e.clientY - dragRef.current.lastY;
      rotRef.current.y += dx * 0.01;
      rotRef.current.x += dy * 0.01;
      rotRef.current.x = clamp(rotRef.current.x, -1.2, 1.2);
      dragRef.current.lastX = e.clientX;
      dragRef.current.lastY = e.clientY;
    };
    const onMouseUp = () => { dragRef.current.dragging = false; };

    canvas.addEventListener('mousedown', onMouseDown);
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);

    return () => {
      cancelAnimationFrame(rafRef.current);
      canvas.removeEventListener('mousedown', onMouseDown);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };
  }, [trades]);

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-matrix tracking-widest">VOLATILITY SURFACE</span>
        <span className="text-3xs font-mono text-terminal-muted">
          {pointCount} pts | drag to rotate | auto-spin
        </span>
      </div>
      <div ref={containerRef} className="flex-1 relative">
        <canvas
          ref={canvasRef}
          className="volatility-surface-canvas absolute inset-0"
        />
      </div>
    </div>
  );
}

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

/** Default IV smile when no data (typical binary option smile) */
function defaultIV(ks: number, T: number): number {
  // Smile: high IV at extremes (OTM/ITM), lower at ATM (0.5)
  const atmDist = Math.abs(ks - 0.5);
  const smile = 0.5 + atmDist * 2.0;
  // Term structure: higher IV for shorter T
  const term = 1.0 + (1 - T) * 0.5;
  return smile * term;
}
