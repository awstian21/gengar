'use client';
import { useRef, useEffect, useMemo, useState } from 'react';
import type { Heartbeat } from '@/hooks/useGengarWS';
import type { JournalEntry, BalancePoint } from '@/hooks/useJournalStats';

// ── Colour palette ────────────────────────────────────────────────────────────

const C = {
  green:   '#00FF41',
  red:     '#FF0040',
  cyan:    '#00CC33',   // was #00BFFF — replaced with matrix-mid
  gold:    '#00FF88',   // was #FFD700 — replaced with matrix-hi
  white:   '#FFFFFF',
  dim:     'rgba(0,255,65,0.15)',
  bg:      '#000000',
  gridDim: 'rgba(0,255,65,0.06)',
  textDim: 'rgba(0,255,65,0.5)',
};

// ── Shared helpers ────────────────────────────────────────────────────────────

function clamp(v: number, lo: number, hi: number) { return Math.max(lo, Math.min(hi, v)); }

function linReg(xs: number[], ys: number[]): { m: number; b: number } {
  const n = xs.length;
  if (n < 2) return { m: 0, b: ys[0] ?? 0 };
  const sumX = xs.reduce((a, b) => a + b, 0);
  const sumY = ys.reduce((a, b) => a + b, 0);
  const sumXY = xs.reduce((a, b, i) => a + b * ys[i], 0);
  const sumX2 = xs.reduce((a, b) => a + b * b, 0);
  const m = (n * sumXY - sumX * sumY) / (n * sumX2 - sumX * sumX);
  const b = (sumY - m * sumX) / n;
  return { m, b };
}

function rollingStd(values: number[], window: number): number[] {
  return values.map((_, i) => {
    const slice = values.slice(Math.max(0, i - window + 1), i + 1);
    const mean = slice.reduce((a, b) => a + b, 0) / slice.length;
    const variance = slice.reduce((a, b) => a + (b - mean) ** 2, 0) / slice.length;
    return Math.sqrt(variance);
  });
}

function normalPdf(x: number, mean: number, std: number): number {
  if (std === 0) return 0;
  return (1 / (std * Math.sqrt(2 * Math.PI))) * Math.exp(-0.5 * ((x - mean) / std) ** 2);
}

// ── Scan-line skeleton ────────────────────────────────────────────────────────

function ChartSkeleton({ label }: { label: string }) {
  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-terminal-border">
        <span className="text-2xs font-mono text-terminal-muted tracking-widest animate-pulse">{label}</span>
      </div>
      <div className="flex-1 relative overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-b from-matrix/5 to-transparent animate-scan" />
        <div className="flex items-center justify-center h-full text-3xs font-mono text-terminal-muted">
          LOADING...
        </div>
      </div>
    </div>
  );
}

// ── Chart header row ──────────────────────────────────────────────────────────

function ChartHeader({ title, subtitle, action }: { title: string; subtitle?: string; action?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between px-3 py-1.5 border-b border-terminal-border shrink-0">
      <span className="text-2xs font-mono text-matrix tracking-widest uppercase">{title}</span>
      <div className="flex items-center gap-2">
        {action}
        {subtitle && <span className="text-3xs font-mono text-terminal-muted">{subtitle}</span>}
      </div>
    </div>
  );
}

// ── 3A: BTC Price Chart ───────────────────────────────────────────────────────

interface BtcPoint { ts: number; price: number }

interface BtcChartProps {
  btcHistory: BtcPoint[];
}

export function BtcPriceChart({ btcHistory }: BtcChartProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const prices = btcHistory.map(p => p.price);
  const mean = prices.length > 0 ? prices.reduce((a, b) => a + b, 0) / prices.length : 0;
  const std = prices.length > 1
    ? Math.sqrt(prices.reduce((a, p) => a + (p - mean) ** 2, 0) / prices.length)
    : 0;
  const mu = prices.length > 1
    ? ((prices[prices.length - 1] - prices[0]) / prices[0] / prices.length * 100).toFixed(3)
    : '0.000';
  const sigma = prices.length > 0 ? ((std / (mean || 1)) * 100).toFixed(2) : '0.00';

  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    const W = container.clientWidth;
    const H = container.clientHeight;
    if (W === 0 || H === 0) return;

    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    // Clear
    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, W, H);

    if (prices.length < 2) {
      ctx.fillStyle = C.textDim;
      ctx.font = '10px monospace';
      ctx.textAlign = 'center';
      ctx.fillText('AWAITING BTC DATA...', W / 2, H / 2);
      return;
    }

    const PAD = { top: 20, right: 50, bottom: 28, left: 8 };
    const cW = W - PAD.left - PAD.right;
    const cH = H - PAD.top - PAD.bottom;

    const minP = Math.min(...prices);
    const maxP = Math.max(...prices);
    const range = maxP - minP || 1;

    const toX = (i: number) => PAD.left + (i / (prices.length - 1)) * cW;
    const toY = (p: number) => PAD.top + cH - ((p - minP) / range) * cH;

    // Grid lines
    ctx.strokeStyle = C.gridDim;
    ctx.lineWidth = 0.5;
    for (let k = 0; k <= 4; k++) {
      const y = PAD.top + (k / 4) * cH;
      ctx.beginPath(); ctx.moveTo(PAD.left, y); ctx.lineTo(W - PAD.right, y); ctx.stroke();
    }

    // Rolling std for volatility cone
    const ROLL = 20;
    const stds = rollingStd(prices, ROLL);

    // Volatility cone (2σ upper/lower band)
    const upperBand = prices.map((p, i) => p + 2 * stds[i]);
    const lowerBand = prices.map((p, i) => p - 2 * stds[i]);

    // Clamp band to chart range
    const bandMinP = Math.min(minP, ...lowerBand);
    const bandMaxP = Math.max(maxP, ...upperBand);
    const bandRange = bandMaxP - bandMinP || 1;
    const toBandY = (p: number) => PAD.top + cH - ((p - bandMinP) / bandRange) * cH;

    // Draw filled band
    ctx.save();
    ctx.beginPath();
    upperBand.forEach((p, i) => {
      const x = toX(i);
      const y = toBandY(p);
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    for (let i = lowerBand.length - 1; i >= 0; i--) {
      ctx.lineTo(toX(i), toBandY(lowerBand[i]));
    }
    ctx.closePath();
    ctx.fillStyle = 'rgba(0,204,51,0.07)';
    ctx.fill();
    ctx.restore();

    // Band borders
    const drawPath = (pts: number[], color: string, dash: number[] = []) => {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = 0.5;
      ctx.setLineDash(dash);
      pts.forEach((p, i) => {
        const x = toX(i); const y = toBandY(p);
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.setLineDash([]);
    };
    drawPath(upperBand, 'rgba(0,204,51,0.3)', [3, 3]);
    drawPath(lowerBand, 'rgba(0,204,51,0.3)', [3, 3]);

    // Linear regression drift line (last ROLL points)
    const idxs = prices.map((_, i) => i);
    const { m, b } = linReg(idxs, prices);
    const regLine = idxs.map(i => m * i + b);

    ctx.beginPath();
    ctx.strokeStyle = C.cyan;
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 2]);
    regLine.forEach((p, i) => {
      const x = toX(i); const y = toBandY(p);
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.setLineDash([]);

    // Main price line
    const lastClose = prices[prices.length - 1];
    const firstClose = prices[0];
    const lineColor = lastClose >= firstClose ? C.green : C.red;

    ctx.beginPath();
    ctx.strokeStyle = lineColor;
    ctx.lineWidth = 1.5;
    ctx.shadowColor = lineColor;
    ctx.shadowBlur = 4;
    prices.forEach((p, i) => {
      const x = toX(i); const y = toBandY(p);
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Y-axis price labels (right side)
    ctx.fillStyle = C.textDim;
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    for (let k = 0; k <= 4; k++) {
      const val = bandMinP + (1 - k / 4) * bandRange;
      const y = PAD.top + (k / 4) * cH;
      const label = val >= 1000 ? `${(val / 1000).toFixed(1)}k` : val.toFixed(0);
      ctx.fillText(label, W - PAD.right + 4, y + 3);
    }

    // X-axis time labels
    ctx.textAlign = 'center';
    const timestamps = btcHistory.map(p => p.ts);
    [0, Math.floor(prices.length / 2), prices.length - 1].forEach(i => {
      if (i < timestamps.length) {
        const d = new Date(timestamps[i] * 1000);
        const label = `${d.getUTCHours().toString().padStart(2, '0')}:${d.getUTCMinutes().toString().padStart(2, '0')}`;
        ctx.fillText(label, toX(i), H - 8);
      }
    });

    // Stats overlay top-left
    ctx.fillStyle = C.textDim;
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`μ=${mu}% σ=${sigma}%`, PAD.left + 4, PAD.top - 6);

    // Current price label
    const lastY = toBandY(lastClose);
    ctx.fillStyle = lineColor;
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`$${lastClose.toFixed(0)}`, W - PAD.right + 4, lastY + 3);

  }, [btcHistory, prices, mean, std, mu, sigma]);

  const latest = prices[prices.length - 1];

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <ChartHeader
        title="BTC / USDC"
        subtitle={latest ? `$${latest.toLocaleString('en-US', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}` : '---'}
      />
      <div ref={containerRef} className="flex-1 relative">
        <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" />
      </div>
    </div>
  );
}

// ── 3B: Trade PnL Distribution ────────────────────────────────────────────────

interface PnlDistributionProps {
  trades: JournalEntry[];
}

export function PnlDistribution({ trades }: PnlDistributionProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const pnls = useMemo(() => trades.map(t => t.pnl), [trades]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    const W = container.clientWidth;
    const H = container.clientHeight;
    if (W === 0 || H === 0) return;

    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, W, H);

    if (pnls.length < 2) {
      ctx.fillStyle = C.textDim;
      ctx.font = '10px monospace';
      ctx.textAlign = 'center';
      ctx.fillText('AWAITING TRADE DATA...', W / 2, H / 2);
      return;
    }

    const PAD = { top: 16, right: 8, bottom: 24, left: 8 };
    const cW = W - PAD.left - PAD.right;
    const cH = H - PAD.top - PAD.bottom;

    const mean = pnls.reduce((a, b) => a + b, 0) / pnls.length;
    const std = Math.sqrt(pnls.reduce((a, p) => a + (p - mean) ** 2, 0) / pnls.length);

    const BINS = 20;
    const minP = Math.min(...pnls);
    const maxP = Math.max(...pnls);
    const binW = (maxP - minP) / BINS || 1;

    const counts = new Array<number>(BINS).fill(0);
    const wins = new Array<boolean>(BINS).fill(false);

    for (const p of pnls) {
      const bin = clamp(Math.floor((p - minP) / binW), 0, BINS - 1);
      counts[bin]++;
      if (p > 0) wins[bin] = true;
    }

    const maxCount = Math.max(...counts);
    const barW = cW / BINS;

    // Grid
    ctx.strokeStyle = C.gridDim;
    ctx.lineWidth = 0.5;
    for (let k = 0; k <= 3; k++) {
      const y = PAD.top + (k / 3) * cH;
      ctx.beginPath(); ctx.moveTo(PAD.left, y); ctx.lineTo(W - PAD.right, y); ctx.stroke();
    }

    // Bars
    counts.forEach((c, i) => {
      if (c === 0) return;
      const h = (c / maxCount) * cH;
      const x = PAD.left + i * barW;
      const y = PAD.top + cH - h;
      const binMid = minP + (i + 0.5) * binW;
      const isWin = binMid > 0;
      ctx.fillStyle = isWin ? '#00FF41' : '#004411';
      ctx.fillRect(x + 0.5, y, barW - 1, h);
    });

    // Normal curve overlay
    const curvePoints = 100;
    const xRange = maxP - minP;
    let maxPdf = 0;
    const pdfVals: number[] = [];
    for (let i = 0; i <= curvePoints; i++) {
      const x = minP + (i / curvePoints) * xRange;
      const pdf = normalPdf(x, mean, std);
      pdfVals.push(pdf);
      if (pdf > maxPdf) maxPdf = pdf;
    }

    ctx.beginPath();
    ctx.strokeStyle = C.gold;
    ctx.lineWidth = 1.5;
    ctx.shadowColor = C.gold;
    ctx.shadowBlur = 3;
    pdfVals.forEach((pdf, i) => {
      const x = PAD.left + (i / curvePoints) * cW;
      const y = PAD.top + cH - (pdf / maxPdf) * cH * 0.9;
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Mean line
    const meanX = PAD.left + ((mean - minP) / xRange) * cW;
    ctx.strokeStyle = C.green;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 2]);
    ctx.beginPath(); ctx.moveTo(meanX, PAD.top); ctx.lineTo(meanX, PAD.top + cH); ctx.stroke();

    // ±1σ lines
    [-1, 1].forEach(sign => {
      const sigmaX = PAD.left + ((mean + sign * std - minP) / xRange) * cW;
      ctx.strokeStyle = 'rgba(0,204,51,0.5)';
      ctx.beginPath(); ctx.moveTo(sigmaX, PAD.top); ctx.lineTo(sigmaX, PAD.top + cH); ctx.stroke();
    });
    ctx.setLineDash([]);

    // X axis labels
    ctx.fillStyle = C.textDim;
    ctx.font = '8px monospace';
    ctx.textAlign = 'center';
    [minP, 0, maxP].forEach(val => {
      const x = PAD.left + ((val - minP) / xRange) * cW;
      if (x >= PAD.left && x <= W - PAD.right) {
        ctx.fillText(`${val >= 0 ? '+' : ''}${val.toFixed(1)}`, x, H - 6);
      }
    });

    // Stats overlay
    ctx.fillStyle = C.textDim;
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`μ=${mean.toFixed(2)} σ=${std.toFixed(2)} n=${pnls.length}`, PAD.left + 2, PAD.top - 4);

  }, [pnls]);

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <ChartHeader title="PnL DISTRIBUTION" subtitle="bell curve overlay" />
      <div ref={containerRef} className="flex-1 relative">
        <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" />
      </div>
    </div>
  );
}

// ── 3C: Portfolio Tick-by-Tick ────────────────────────────────────────────────

type TimeframeMode = 'daily' | 'weekly' | 'monthly';

interface PortfolioChartProps {
  balanceHistory: BalancePoint[];
  trades: JournalEntry[];
  liveBalance: number | null;
}

/**
 * Bucket balance-history points into daily/weekly/monthly closing values.
 * - daily   → last point of each UTC day
 * - weekly  → last point of each ISO-week (Mon-Sun)
 * - monthly → last point of each calendar month
 * Keeps the raw first point as seed so the curve always starts on the
 * account's initial balance. Returns raw `pts` when the series is too short
 * (<3 points) to be bucketed meaningfully.
 */
function bucketHistory(pts: BalancePoint[], mode: TimeframeMode): BalancePoint[] {
  if (pts.length < 3 || mode === 'daily' && pts.length < 8) {
    // Very short series → let the raw tick-by-tick curve render
    if (mode === 'daily') return pts;
  }
  const keyOf = (ts: number): string => {
    const d = new Date(ts * 1000);
    if (mode === 'daily') {
      return `${d.getUTCFullYear()}-${(d.getUTCMonth() + 1).toString().padStart(2, '0')}-${d.getUTCDate().toString().padStart(2, '0')}`;
    }
    if (mode === 'weekly') {
      // ISO week: Monday start
      const tmp = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
      const dayNum = (tmp.getUTCDay() + 6) % 7;  // Mon=0..Sun=6
      tmp.setUTCDate(tmp.getUTCDate() - dayNum + 3);
      const firstThursday = new Date(Date.UTC(tmp.getUTCFullYear(), 0, 4));
      const week = 1 + Math.round(((tmp.getTime() - firstThursday.getTime()) / 86400000 - 3 + ((firstThursday.getUTCDay() + 6) % 7)) / 7);
      return `${tmp.getUTCFullYear()}-W${week.toString().padStart(2, '0')}`;
    }
    // monthly
    return `${d.getUTCFullYear()}-${(d.getUTCMonth() + 1).toString().padStart(2, '0')}`;
  };

  // Last point per bucket = closing balance of that bucket
  const closing = new Map<string, BalancePoint>();
  for (const p of pts) closing.set(keyOf(p.ts), p);
  const bucketed = Array.from(closing.values()).sort((a, b) => a.ts - b.ts);

  // Seed with the very first raw point so the curve starts from account start
  if (bucketed.length > 0 && bucketed[0].ts !== pts[0].ts) {
    bucketed.unshift(pts[0]);
  }
  return bucketed;
}

export function PortfolioChart({ balanceHistory, trades, liveBalance }: PortfolioChartProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const [mode, setMode] = useState<TimeframeMode>('daily');

  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    const W = container.clientWidth;
    const H = container.clientHeight;
    if (W === 0 || H === 0) return;

    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, W, H);

    // Show history from API + append liveBalance as current point
    const raw: BalancePoint[] = [...balanceHistory];
    if (liveBalance !== null && liveBalance > 0) {
      raw.push({ ts: Date.now() / 1000, balance: liveBalance });
    }
    // Apply daily/weekly/monthly bucketing
    const pts: BalancePoint[] = bucketHistory(raw, mode);

    if (pts.length < 2) {
      ctx.fillStyle = C.textDim;
      ctx.font = '10px monospace';
      ctx.textAlign = 'center';
      ctx.fillText('AWAITING HISTORY...', W / 2, H / 2);
      return;
    }

    const PAD = { top: 16, right: 52, bottom: 28, left: 4 };
    const cW = W - PAD.left - PAD.right;
    const cH = H - PAD.top - PAD.bottom;

    const balances = pts.map(p => p.balance);
    const minB = Math.min(...balances);
    const maxB = Math.max(...balances);
    const range = maxB - minB || 1;
    const initial = pts[0].balance;

    const toX = (i: number) => PAD.left + (i / (pts.length - 1)) * cW;
    const toY = (b: number) => PAD.top + cH - ((b - minB) / range) * cH;

    // Grid
    ctx.strokeStyle = C.gridDim;
    ctx.lineWidth = 0.5;
    for (let k = 0; k <= 4; k++) {
      const y = PAD.top + (k / 4) * cH;
      ctx.beginPath(); ctx.moveTo(PAD.left, y); ctx.lineTo(W - PAD.right, y); ctx.stroke();
    }

    // Fill area (green above initial, red below)
    const zeroY = toY(initial);
    const clampedZeroY = clamp(zeroY, PAD.top, PAD.top + cH);

    // Positive fill
    ctx.save();
    ctx.beginPath();
    pts.forEach((p, i) => { i === 0 ? ctx.moveTo(toX(i), toY(p.balance)) : ctx.lineTo(toX(i), toY(p.balance)); });
    ctx.lineTo(toX(pts.length - 1), clampedZeroY);
    ctx.lineTo(toX(0), clampedZeroY);
    ctx.closePath();
    ctx.clip();
    const gradGreen = ctx.createLinearGradient(0, PAD.top, 0, clampedZeroY);
    gradGreen.addColorStop(0, 'rgba(0,255,65,0.25)');
    gradGreen.addColorStop(1, 'rgba(0,255,65,0.02)');
    ctx.fillStyle = gradGreen;
    ctx.fillRect(PAD.left, PAD.top, cW, clampedZeroY - PAD.top);
    ctx.restore();

    // Negative fill
    ctx.save();
    ctx.beginPath();
    pts.forEach((p, i) => { i === 0 ? ctx.moveTo(toX(i), toY(p.balance)) : ctx.lineTo(toX(i), toY(p.balance)); });
    ctx.lineTo(toX(pts.length - 1), clampedZeroY);
    ctx.lineTo(toX(0), clampedZeroY);
    ctx.closePath();
    ctx.clip();
    const gradRed = ctx.createLinearGradient(0, clampedZeroY, 0, PAD.top + cH);
    gradRed.addColorStop(0, 'rgba(0,100,30,0.15)');
    gradRed.addColorStop(1, 'rgba(0,50,15,0.02)');
    ctx.fillStyle = gradRed;
    ctx.fillRect(PAD.left, clampedZeroY, cW, PAD.top + cH - clampedZeroY);
    ctx.restore();

    const peakBalance = Math.max(...balances);
    const peakY = toY(peakBalance);
    ctx.strokeStyle = C.gold;
    ctx.lineWidth = 0.75;
    ctx.setLineDash([6, 3]);
    ctx.globalAlpha = 0.6;
    ctx.beginPath(); ctx.moveTo(PAD.left, peakY); ctx.lineTo(W - PAD.right, peakY); ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);

    // Drawdown shading
    let peak = initial;
    let ddStart = -1;
    pts.forEach((p, i) => {
      if (p.balance > peak) {
        if (ddStart >= 0) {
          // shade drawdown region
          const x1 = toX(ddStart);
          const x2 = toX(i);
          const grad = ctx.createLinearGradient(x1, 0, x2, 0);
          grad.addColorStop(0, 'rgba(0,100,30,0.0)');
          grad.addColorStop(0.5, 'rgba(0,100,30,0.08)');
          grad.addColorStop(1, 'rgba(0,100,30,0.0)');
          ctx.fillStyle = grad;
          ctx.fillRect(x1, PAD.top, x2 - x1, cH);
          ddStart = -1;
        }
        peak = p.balance;
      } else if (ddStart < 0 && p.balance < peak - 0.5) {
        ddStart = i;
      }
    });

    // Main portfolio line — smooth bezier (organic finance curve)
    ctx.beginPath();
    ctx.strokeStyle = C.green;
    ctx.lineWidth = 1.8;
    ctx.shadowColor = C.green;
    ctx.shadowBlur = 6;
    if (pts.length === 2) {
      ctx.moveTo(toX(0), toY(pts[0].balance));
      ctx.lineTo(toX(1), toY(pts[1].balance));
    } else {
      ctx.moveTo(toX(0), toY(pts[0].balance));
      for (let i = 1; i < pts.length; i++) {
        const x0 = toX(i - 1), y0 = toY(pts[i - 1].balance);
        const x1 = toX(i),     y1 = toY(pts[i].balance);
        const cpX = (x0 + x1) / 2;
        ctx.bezierCurveTo(cpX, y0, cpX, y1, x1, y1);
      }
    }
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Mini volume bars at bottom (trade activity per bucket) — matrix green
    // with glow so they pop against the dark background.
    const BUCKETS = 20;
    const bucketSize = Math.ceil(pts.length / BUCKETS);
    const tradeTimes = new Set(trades.map(t => t.ts));
    const barH = 12;
    ctx.save();
    ctx.shadowColor = '#00FF41';
    ctx.shadowBlur = 6;
    for (let b = 0; b < BUCKETS; b++) {
      const start = b * bucketSize;
      const end = Math.min(start + bucketSize, pts.length);
      const count = pts.slice(start, end).filter(p => tradeTimes.has(p.ts)).length;
      if (count === 0) continue;
      const x = toX(start);
      const bW = toX(end - 1) - x;
      const bH = Math.min(barH, count * 3);
      // Gradient for each bar — brighter at top, softer at bottom
      const grad = ctx.createLinearGradient(0, PAD.top + cH - bH, 0, PAD.top + cH + 2);
      grad.addColorStop(0, 'rgba(0,255,65,0.85)');
      grad.addColorStop(1, 'rgba(0,255,65,0.30)');
      ctx.fillStyle = grad;
      ctx.fillRect(x, PAD.top + cH - bH + 2, Math.max(1, bW), bH);
    }
    ctx.restore();
    ctx.shadowBlur = 0;

    // Trade dots
    const tradeMap = new Map<number, JournalEntry>();
    for (const t of trades) tradeMap.set(t.ts, t);

    pts.forEach((p, i) => {
      const trade = tradeMap.get(p.ts);
      if (!trade) return;
      const x = toX(i);
      const y = toY(p.balance);
      ctx.beginPath();
      ctx.arc(x, y, 2.5, 0, Math.PI * 2);
      ctx.fillStyle = '#00FF41';
      ctx.fill();
      ctx.strokeStyle = C.bg;
      ctx.lineWidth = 0.5;
      ctx.stroke();
    });

    // Deposit markers — vertical dashed line + label in gold
    pts.forEach((p, i) => {
      if (!p.is_deposit) return;
      const x = toX(i);
      ctx.save();
      ctx.strokeStyle = '#FFD700';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.globalAlpha = 0.7;
      ctx.beginPath();
      ctx.moveTo(x, PAD.top);
      ctx.lineTo(x, PAD.top + cH);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      // Diamond marker
      ctx.fillStyle = '#FFD700';
      ctx.beginPath();
      ctx.moveTo(x, toY(p.balance) - 5);
      ctx.lineTo(x + 4, toY(p.balance));
      ctx.lineTo(x, toY(p.balance) + 5);
      ctx.lineTo(x - 4, toY(p.balance));
      ctx.closePath();
      ctx.fill();
      // Label
      ctx.font = '7px monospace';
      ctx.fillStyle = '#FFD700';
      ctx.textAlign = 'center';
      ctx.fillText(`+$${(p.deposit_amount ?? 0).toFixed(0)}`, x, PAD.top + 10);
      ctx.restore();
    });

    // Y-axis labels
    ctx.fillStyle = C.textDim;
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    for (let k = 0; k <= 4; k++) {
      const val = minB + (1 - k / 4) * range;
      ctx.fillText(`$${val.toFixed(1)}`, W - PAD.right + 4, PAD.top + (k / 4) * cH + 3);
    }

    // X-axis labels (date range)
    ctx.textAlign = 'center';
    [0, Math.floor(pts.length / 2), pts.length - 1].forEach(i => {
      if (i < pts.length) {
        const d = new Date(pts[i].ts * 1000);
        const label = `${d.getMonth() + 1}/${d.getDate()}`;
        ctx.fillText(label, toX(i), H - 6);
      }
    });
    // Range label
    if (pts.length >= 2) {
      const d0 = new Date(pts[0].ts * 1000);
      const d1 = new Date(pts[pts.length - 1].ts * 1000);
      const days = Math.round((d1.getTime() - d0.getTime()) / 86400000);
      if (days > 0) {
        ctx.fillStyle = C.textDim;
        ctx.textAlign = 'left';
        ctx.fillText(`${days}d`, PAD.left + 2, PAD.top + 10);
      }
    }

    // Current balance label
    const last = pts[pts.length - 1];
    ctx.fillStyle = C.green;
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`$${last.balance.toFixed(2)}`, W - PAD.right + 4, toY(last.balance) + 3);

    // High-water label
    ctx.fillStyle = C.gold;
    ctx.textAlign = 'left';
    ctx.fillText(`HWM $${peakBalance.toFixed(2)}`, W - PAD.right + 4, peakY - 2);

  }, [balanceHistory, trades, liveBalance, mode]);

  const current = liveBalance ?? (balanceHistory.length > 0 ? balanceHistory[balanceHistory.length - 1].balance : null);
  const first = balanceHistory.length > 0 ? balanceHistory[0].balance : null;
  const pnl = current !== null && first !== null ? current - first : null;

  const TIMEFRAMES: { key: TimeframeMode; label: string }[] = [
    { key: 'daily',   label: '1D' },
    { key: 'weekly',  label: '1W' },
    { key: 'monthly', label: '1M' },
  ];

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <ChartHeader
        title="PORTFOLIO CURVE"
        subtitle={pnl !== null ? `${pnl >= 0 ? '+' : ''}$${pnl.toFixed(2)} total` : undefined}
        action={
          <div className="flex gap-0 border border-terminal-border overflow-hidden">
            {TIMEFRAMES.map(tf => {
              const isActive = mode === tf.key;
              return (
                <button
                  key={tf.key}
                  type="button"
                  onClick={() => setMode(tf.key)}
                  className={`px-1.5 py-0.5 text-3xs font-mono tracking-widest uppercase transition-colors ${
                    isActive
                      ? 'bg-matrix/20 text-matrix glow-text-dim'
                      : 'text-terminal-muted hover:text-matrix-mid hover:bg-matrix/5'
                  }`}
                  aria-pressed={isActive}
                  aria-label={`Timeframe ${tf.label}`}
                >
                  {tf.label}
                </button>
              );
            })}
          </div>
        }
      />
      <div ref={containerRef} className="flex-1 relative">
        <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" />
      </div>
    </div>
  );
}

// ── 3D: Kelly Efficiency Gauge ────────────────────────────────────────────────

interface KellyGaugeProps {
  trades: JournalEntry[];
}

export function KellyGauge({ trades }: KellyGaugeProps) {
  // Compute Kelly fraction: f* = (b*p - q) / b where b = avg_win/avg_loss, p = wr, q = 1-p
  const wins = trades.filter(t => t.won);
  const losses = trades.filter(t => !t.won);
  const p = trades.length > 0 ? wins.length / trades.length : 0;
  const q = 1 - p;

  const avgWin = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 0;
  const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 1;
  const b = avgLoss > 0 ? avgWin / avgLoss : 1;
  const kelly = Math.max(0, Math.min(1, (b * p - q) / b));

  // For display: "efficiency" is what fraction of full Kelly is being used
  // We assume the bot uses half-Kelly sizing, so efficiency = actual_fraction / kelly
  // Since we don't have actual deployed fraction here, just show raw Kelly %
  const kellyPct = kelly * 100;

  const size = 120;
  const cx = size / 2;
  const cy = size / 2;
  const r = 48;
  const startAngle = Math.PI * 0.75;  // 135 deg
  const endAngle = Math.PI * 2.25;    // 405 deg (270 deg sweep)
  const sweep = endAngle - startAngle;

  const arcColor = kellyPct <= 50 ? C.green : kellyPct <= 75 ? C.gold : C.red;

  const polarToXY = (angle: number, radius: number) => ({
    x: cx + radius * Math.cos(angle),
    y: cy + radius * Math.sin(angle),
  });

  const arcPath = (from: number, to: number, radius: number) => {
    const s = polarToXY(from, radius);
    const e = polarToXY(to, radius);
    const large = to - from > Math.PI ? 1 : 0;
    return `M ${s.x} ${s.y} A ${radius} ${radius} 0 ${large} 1 ${e.x} ${e.y}`;
  };

  const fillAngle = startAngle + sweep * (kelly);

  // Threshold markers
  const markers = [
    { pct: 0.25, label: '¼K', color: C.green },
    { pct: 0.50, label: '½K', color: C.gold },
    { pct: 0.75, label: '¾K', color: C.red },
  ];

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <ChartHeader title="KELLY GAUGE" subtitle={`f*=${(kelly * 100).toFixed(1)}%`} />
      <div className="flex-1 flex flex-col items-center justify-center gap-2 p-2">
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
          {/* Background arc */}
          <path
            d={arcPath(startAngle, endAngle, r)}
            fill="none"
            stroke="rgba(0,255,65,0.1)"
            strokeWidth={8}
            strokeLinecap="butt"
          />

          {/* Fill arc */}
          {kelly > 0.01 && (
            <path
              d={arcPath(startAngle, fillAngle, r)}
              fill="none"
              stroke={arcColor}
              strokeWidth={8}
              strokeLinecap="butt"
              style={{ filter: `drop-shadow(0 0 4px ${arcColor})` }}
            />
          )}

          {/* Threshold markers */}
          {markers.map(m => {
            const angle = startAngle + sweep * m.pct;
            const inner = polarToXY(angle, r - 6);
            const outer = polarToXY(angle, r + 6);
            return (
              <g key={m.pct}>
                <line x1={inner.x} y1={inner.y} x2={outer.x} y2={outer.y}
                  stroke={m.color} strokeWidth={1} opacity={0.6} />
                <text
                  x={polarToXY(angle, r + 16).x}
                  y={polarToXY(angle, r + 16).y}
                  fill={m.color}
                  fontSize={6}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fontFamily="monospace"
                  opacity={0.7}
                >
                  {m.label}
                </text>
              </g>
            );
          })}

          {/* Center text */}
          <text x={cx} y={cy - 6} fill={arcColor} fontSize={14} textAnchor="middle"
            dominantBaseline="middle" fontFamily="monospace" fontWeight="bold"
            style={{ filter: `drop-shadow(0 0 4px ${arcColor})` }}>
            {kellyPct.toFixed(0)}%
          </text>
          <text x={cx} y={cy + 10} fill={C.textDim} fontSize={7} textAnchor="middle"
            dominantBaseline="middle" fontFamily="monospace">
            KELLY
          </text>
        </svg>

        {/* Stats below gauge */}
        <div className="grid grid-cols-3 gap-1 w-full text-center">
          <div>
            <div className="text-3xs font-mono text-terminal-muted">WIN RATE</div>
            <div className="text-2xs font-mono font-bold text-matrix">{(p * 100).toFixed(1)}%</div>
          </div>
          <div>
            <div className="text-3xs font-mono text-terminal-muted">b (W/L)</div>
            <div className="text-2xs font-mono font-bold text-cyan-accent">{b.toFixed(2)}x</div>
          </div>
          <div>
            <div className="text-3xs font-mono text-terminal-muted">f*</div>
            <div className="text-2xs font-mono font-bold" style={{ color: arcColor }}>
              {(kelly * 100).toFixed(1)}%
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
