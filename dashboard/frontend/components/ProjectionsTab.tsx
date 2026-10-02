'use client';
import { useMemo, useRef, useEffect, useState } from 'react';
import type { JournalEntry } from '@/hooks/useJournalStats';

interface ProjectionsSummary {
  daily_pnl:   number;
  weekly_pnl:  number;
  monthly_pnl: number;
  daily: { trades_per_day: number; pnl_per_day: number; current_wr: number };
}

interface Props {
  trades: JournalEntry[];
  currentWR: number;   // 0-1
  currentKelly: number; // 0-1 fraction
  projections?: ProjectionsSummary;
  period?: 'DAILY' | 'WEEKLY' | 'MONTHLY' | 'YEARLY';
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

// Matrix green palette — zero cyan, zero yellow
const C = {
  green:  '#00FF41',
  red:    '#FF0040',
  matMid: '#00CC33',
  matHi:  '#00FF88',
  dim:    'rgba(0,255,65,0.06)',
  textDim:'rgba(0,255,65,0.45)',
  bg:     '#000000',
};

// ── Time period types ─────────────────────────────────────────────────────────

type Period = 'DAILY' | 'WEEKLY' | 'MONTHLY';

// ── Period breakdown helpers ──────────────────────────────────────────────────

interface PeriodRow {
  label: string;
  trades: number;
  pnl: number;
  wr: number;
}

function buildDailyBreakdown(trades: JournalEntry[], limit = 30): PeriodRow[] {
  const byDay: Record<string, JournalEntry[]> = {};
  for (const t of trades) {
    const day = new Date(t.ts * 1000).toISOString().slice(0, 10);
    if (!byDay[day]) byDay[day] = [];
    byDay[day].push(t);
  }
  return Object.entries(byDay)
    .sort(([a], [b]) => b.localeCompare(a))
    .slice(0, limit)
    .map(([day, ts]) => ({
      label: day,
      trades: ts.length,
      pnl: ts.reduce((a, t) => a + t.pnl, 0),
      wr: ts.length > 0 ? ts.filter(t => t.won).length / ts.length : 0,
    }));
}

function buildWeeklyBreakdown(trades: JournalEntry[], limit = 12): PeriodRow[] {
  const byWeek: Record<string, JournalEntry[]> = {};
  for (const t of trades) {
    const d = new Date(t.ts * 1000);
    const jan1 = new Date(d.getFullYear(), 0, 1);
    const weekNum = Math.ceil(((d.getTime() - jan1.getTime()) / 86400000 + jan1.getDay() + 1) / 7);
    const key = `${d.getFullYear()}-W${weekNum.toString().padStart(2, '0')}`;
    if (!byWeek[key]) byWeek[key] = [];
    byWeek[key].push(t);
  }
  return Object.entries(byWeek)
    .sort(([a], [b]) => b.localeCompare(a))
    .slice(0, limit)
    .map(([week, ts]) => ({
      label: week,
      trades: ts.length,
      pnl: ts.reduce((a, t) => a + t.pnl, 0),
      wr: ts.length > 0 ? ts.filter(t => t.won).length / ts.length : 0,
    }));
}

function buildMonthlyBreakdown(trades: JournalEntry[], limit = 12): PeriodRow[] {
  const byMonth: Record<string, JournalEntry[]> = {};
  for (const t of trades) {
    const d = new Date(t.ts * 1000);
    const key = `${d.getFullYear()}-${(d.getMonth() + 1).toString().padStart(2, '0')}`;
    if (!byMonth[key]) byMonth[key] = [];
    byMonth[key].push(t);
  }
  return Object.entries(byMonth)
    .sort(([a], [b]) => b.localeCompare(a))
    .slice(0, limit)
    .map(([month, ts]) => ({
      label: month,
      trades: ts.length,
      pnl: ts.reduce((a, t) => a + t.pnl, 0),
      wr: ts.length > 0 ? ts.filter(t => t.won).length / ts.length : 0,
    }));
}

// ── Period breakdown table ────────────────────────────────────────────────────

function PeriodTable({ rows, period }: { rows: PeriodRow[]; period: Period }) {
  if (rows.length === 0) {
    return (
      <div className="text-2xs font-mono text-terminal-muted text-center py-4">
        NO DATA FOR THIS PERIOD
      </div>
    );
  }
  return (
    <div className="overflow-y-auto" style={{ maxHeight: '180px' }}>
      <div className="grid grid-cols-4 gap-1 px-2 py-1 border-b border-terminal-border">
        {[period, 'TRADES', 'PNL', 'WR'].map(h => (
          <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">{h}</span>
        ))}
      </div>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-4 gap-1 px-2 py-0.5 border-b border-terminal-border/30 hover:bg-matrix/5">
          <span className="text-3xs font-mono text-terminal-muted">{r.label}</span>
          <span className="text-3xs font-mono text-matrix">{r.trades}</span>
          <span className={`text-3xs font-mono font-bold ${r.pnl >= 0 ? 'text-matrix' : 'text-red-accent'}`}>
            {r.pnl >= 0 ? '+' : ''}{r.pnl.toFixed(2)}
          </span>
          <span className="text-3xs font-mono" style={{ color: r.wr >= 0.5 ? C.green : C.red }}>
            {(r.wr * 100).toFixed(1)}%
          </span>
        </div>
      ))}
    </div>
  );
}

// ── Realized PnL + Rest-of-Period Panel ──────────────────────────────────────

function RealizedPnlPanel({ trades, projections }: { trades: JournalEntry[]; projections?: ProjectionsSummary }) {
  const nowSec = Date.now() / 1000;

  // Fallback: compute from trades if projections not provided
  const daily_pnl   = projections?.daily_pnl   ?? trades.filter(t => nowSec - t.ts <= 86400).reduce((a, t) => a + t.pnl, 0);
  const weekly_pnl  = projections?.weekly_pnl  ?? trades.filter(t => nowSec - t.ts <= 7 * 86400).reduce((a, t) => a + t.pnl, 0);
  const monthly_pnl = projections?.monthly_pnl ?? trades.filter(t => nowSec - t.ts <= 30 * 86400).reduce((a, t) => a + t.pnl, 0);

  // Daily run rate = avg PnL per trading-active day over last 30 days
  const last30Trades = trades.filter(t => nowSec - t.ts <= 30 * 86400);
  const activeDaysSet = new Set(last30Trades.map(t => new Date(t.ts * 1000).toISOString().slice(0, 10)));
  const activeDays = activeDaysSet.size || 1;
  const dailyRunRate = last30Trades.reduce((a, t) => a + t.pnl, 0) / activeDays;

  // Day of week (0=Sun) and day of month for rest-of-period calc
  const now = new Date();
  const dow = now.getDay(); // 0=Sun,1=Mon...6=Sat
  const daysRemainingInWeek  = 7 - dow;   // days left incl. today
  const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  const daysRemainingInMonth = daysInMonth - now.getDate() + 1;

  const restOfWeek  = dailyRunRate * daysRemainingInWeek;
  const restOfMonth = dailyRunRate * daysRemainingInMonth;

  const fmt = (v: number) => `${v >= 0 ? '+' : ''}$${Math.abs(v).toFixed(2)}`;
  const color = (v: number) => v >= 0 ? C.green : C.red;

  const cells = [
    { label: 'TODAY',           realized: daily_pnl,   projected: null,         projLabel: null },
    { label: 'THIS WEEK',       realized: weekly_pnl,  projected: restOfWeek,   projLabel: 'REST-OF-WK' },
    { label: 'THIS MONTH (30D)', realized: monthly_pnl, projected: restOfMonth,  projLabel: 'REST-OF-MO' },
  ];

  return (
    <div className="terminal-border bg-terminal-bg p-3">
      <div className="flex items-center justify-between mb-2">
        <span className="text-2xs font-mono text-matrix tracking-widest">REALIZED P&amp;L</span>
        <span className="text-3xs font-mono text-terminal-muted">
          RUN RATE: <span style={{ color: color(dailyRunRate) }}>{fmt(dailyRunRate)}/day</span>
        </span>
      </div>
      <div className="grid grid-cols-3 gap-2">
        {cells.map(c => (
          <div key={c.label} className="terminal-border p-2 bg-matrix/[0.03]">
            <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-1">{c.label}</div>
            <div className="text-sm font-mono font-black" style={{ color: color(c.realized) }}>
              {fmt(c.realized)}
            </div>
            {c.projected !== null && c.projLabel && (
              <div className="mt-1 pt-1 border-t border-terminal-border/40">
                <div className="text-3xs font-mono text-terminal-muted">{c.projLabel} (proj)</div>
                <div className="text-xs font-mono font-bold" style={{ color: color(c.projected), opacity: 0.75 }}>
                  {fmt(c.projected)}
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="mt-2 text-3xs font-mono text-terminal-muted">
        Projections based on {activeDays}-day active avg · {last30Trades.length} trades in window
      </div>
    </div>
  );
}

// ── Annual Projections Panel ──────────────────────────────────────────────────

function AnnualProjections({ trades, currentWR, currentKelly }: Props) {
  const wins = trades.filter(t => t.won);
  const losses = trades.filter(t => !t.won);

  const avgWin = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 1;
  const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 1;
  const b = avgLoss > 0 ? avgWin / avgLoss : 1;

  // Estimate avg trades per day
  let tradesPerDay = 1;
  if (trades.length >= 2) {
    const daySpan = (trades[trades.length - 1].ts - trades[0].ts) / 86400;
    tradesPerDay = daySpan > 0 ? trades.length / daySpan : trades.length;
  }

  // Avg PnL per trade — used to anchor dollar projection to real observed edge
  const avgPnlPerTrade = trades.length > 0
    ? trades.reduce((a, t) => a + t.pnl, 0) / trades.length
    : 0;
  const annualTotalTrades = tradesPerDay * 365;

  // Kelly compound growth formula
  // G = (1+f*b)^(p*365*tpd) * (1-f)^((1-p)*365*tpd)
  // Dollar projection anchored to actual avg PnL/trade scaled by WR ratio.
  const kellyCompoundGrowth = (wr: number): { pnl: number; growthPct: number } => {
    const f = clamp(currentKelly, 0.01, 0.5);
    const tpd = clamp(tradesPerDay, 0.1, 50);
    const pW = clamp(wr, 0.01, 0.99);
    const pL = 1 - pW;
    const winTrades  = pW * 365 * tpd;
    const lossTrades = pL * 365 * tpd;

    // Avoid log(0)
    const winFactor  = Math.max(1e-10, 1 + f * b);
    const lossFactor = Math.max(1e-10, 1 - f);

    const logG = winTrades * Math.log(winFactor) + lossTrades * Math.log(lossFactor);
    const G = Math.exp(clamp(logG, -10, 10));

    // Scale actual edge by WR ratio (bear WR → less edge, bull WR → more edge)
    const wrRatio = currentWR > 0 ? wr / currentWR : 1;
    const projectedPnl = avgPnlPerTrade * annualTotalTrades * wrRatio;
    const growthPct = (G - 1) * 100;

    return { pnl: projectedPnl, growthPct };
  };

  const scenarios = [
    {
      label: 'BEAR',
      wr: Math.max(0.01, currentWR - 0.08),
      color: C.red,
      borderColor: '#FF004066',
    },
    {
      label: 'BASE',
      wr: currentWR,
      color: C.matMid,
      borderColor: '#00CC3366',
    },
    {
      label: 'BULL',
      wr: Math.min(0.99, currentWR + 0.08),
      color: C.matHi,
      borderColor: '#00FF8866',
    },
  ];

  const annualTradeCount = Math.round(tradesPerDay * 365);

  return (
    <div className="terminal-border bg-terminal-bg p-3">
      <div className="text-2xs font-mono text-matrix tracking-widest mb-3">ANNUAL SCENARIO PROJECTIONS</div>
      <div className="grid grid-cols-3 gap-2">
        {scenarios.map(s => {
          const { pnl, growthPct } = kellyCompoundGrowth(s.wr);
          return (
            <div
              key={s.label}
              className="terminal-border p-2 text-center"
              style={{ borderColor: s.borderColor, background: `${s.color}08` }}
            >
              <div className="text-xs font-mono font-black tracking-widest mb-1" style={{ color: s.color }}>
                {s.label}
              </div>
              <div className="space-y-1">
                <div>
                  <div className="text-3xs font-mono text-terminal-muted">WIN RATE</div>
                  <div className="text-2xs font-mono font-bold" style={{ color: s.color }}>
                    {(s.wr * 100).toFixed(1)}%
                  </div>
                </div>
                <div>
                  <div className="text-3xs font-mono text-terminal-muted">PROJ PNL</div>
                  <div className="text-2xs font-mono font-bold" style={{ color: s.color }}>
                    {pnl >= 0 ? '+' : ''}{pnl.toFixed(1)}
                  </div>
                </div>
                <div>
                  <div className="text-3xs font-mono text-terminal-muted">GROWTH</div>
                  <div className="text-2xs font-mono font-bold" style={{ color: s.color }}>
                    {growthPct >= 0 ? '+' : ''}{growthPct.toFixed(1)}%
                  </div>
                </div>
                <div>
                  <div className="text-3xs font-mono text-terminal-muted">TRADES/YR</div>
                  <div className="text-2xs font-mono text-matrix">{annualTradeCount}</div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
      <div className="mt-2 text-3xs font-mono text-terminal-muted text-center">
        Kelly compound formula | f*={(currentKelly * 100).toFixed(1)}% | b={b.toFixed(2)} | ~{tradesPerDay.toFixed(1)} trades/day
      </div>
    </div>
  );
}

// ── Monte Carlo simulation (canvas) ──────────────────────────────────────────

const PERIOD_DAYS: Record<string, number> = { DAILY: 1, WEEKLY: 7, MONTHLY: 30, YEARLY: 365 };
const PERIOD_LABEL: Record<string, string> = { DAILY: '1 DAY', WEEKLY: '7 DAYS', MONTHLY: '30 DAYS', YEARLY: '365 DAYS' };

function MonteCarloChart({ trades, period = 'DAILY' }: { trades: JournalEntry[]; period?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const pnls = useMemo(() => trades.map(t => t.pnl), [trades]);

  // Compute trades-per-day from actual data
  const tradesPerDay = useMemo(() => {
    if (trades.length < 2) return 2;
    const spanSec = trades[trades.length - 1].ts - trades[0].ts;
    const spanDays = spanSec / 86400;
    return spanDays > 0 ? trades.length / spanDays : trades.length;
  }, [trades]);

  // STEPS = trades per day × period days (clamped 5–500)
  const periodDays = PERIOD_DAYS[period] ?? 1;
  const STEPS = Math.min(500, Math.max(5, Math.round(tradesPerDay * periodDays)));
  const stepLabel = PERIOD_LABEL[period] ?? period;

  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;
    const W = container.clientWidth;
    const H = container.clientHeight;
    if (!W || !H) return;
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

    const PATHS = 300;
    const PAD = { top: 20, right: 12, bottom: 28, left: 50 };
    const cW = W - PAD.left - PAD.right;
    const cH = H - PAD.top - PAD.bottom;

    // Bootstrap paths from actual pnls
    const allPaths: number[][] = [];
    for (let i = 0; i < PATHS; i++) {
      const path: number[] = [0];
      let acc = 0;
      for (let s = 0; s < STEPS; s++) {
        const sample = pnls[Math.floor(Math.random() * pnls.length)];
        acc += sample;
        path.push(acc);
      }
      allPaths.push(path);
    }

    const endVals = allPaths.map(p => p[STEPS]).sort((a, b) => a - b);
    const p10Idx = Math.floor(0.10 * PATHS);
    const p50Idx = Math.floor(0.50 * PATHS);
    const p90Idx = Math.floor(0.90 * PATHS);

    const p10Path: number[] = [];
    const p50Path: number[] = [];
    const p90Path: number[] = [];
    for (let s = 0; s <= STEPS; s++) {
      const stepVals = allPaths.map(p => p[s]).sort((a, b) => a - b);
      p10Path.push(stepVals[Math.floor(0.10 * PATHS)]);
      p50Path.push(stepVals[Math.floor(0.50 * PATHS)]);
      p90Path.push(stepVals[Math.floor(0.90 * PATHS)]);
    }

    const allVals = [...p10Path, ...p90Path];
    const maxV = Math.max(...allVals, 1);
    const minV = Math.min(...allVals, -1);

    const toX = (i: number) => PAD.left + (i / STEPS) * cW;
    const toY = (v: number) => PAD.top + cH - ((v - minV) / (maxV - minV)) * cH;

    // Grid
    ctx.strokeStyle = C.dim;
    ctx.lineWidth = 0.5;
    for (let k = 0; k <= 4; k++) {
      const y = PAD.top + (k / 4) * cH;
      ctx.beginPath(); ctx.moveTo(PAD.left, y); ctx.lineTo(W - PAD.right, y); ctx.stroke();
      const val = maxV - (k / 4) * (maxV - minV);
      ctx.fillStyle = C.textDim;
      ctx.font = '8px monospace';
      ctx.textAlign = 'right';
      ctx.fillText(`$${val.toFixed(1)}`, PAD.left - 3, y + 3);
    }

    // Faint paths (sample 50)
    ctx.globalAlpha = 0.04;
    ctx.strokeStyle = C.green;
    ctx.lineWidth = 0.5;
    for (let i = 0; i < Math.min(50, allPaths.length); i++) {
      ctx.beginPath();
      allPaths[i].forEach((v, s) => {
        const x = toX(s); const y = toY(v);
        s === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      });
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // Band fill p10-p90 — matrix green
    ctx.save();
    ctx.beginPath();
    p90Path.forEach((v, i) => {
      const x = toX(i); const y = toY(v);
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    for (let i = p10Path.length - 1; i >= 0; i--) {
      ctx.lineTo(toX(i), toY(p10Path[i]));
    }
    ctx.closePath();
    ctx.fillStyle = 'rgba(0,255,65,0.06)';
    ctx.fill();
    ctx.restore();

    // Percentile lines
    const drawLine = (pts: number[], color: string, lw = 1.5) => {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = lw;
      ctx.shadowColor = color;
      ctx.shadowBlur = 3;
      pts.forEach((v, i) => {
        const x = toX(i); const y = toY(v);
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.shadowBlur = 0;
    };

    // p90 = bull = matHi, p50 = base = green, p10 = bear = red
    drawLine(p90Path, C.matHi, 1.5);
    drawLine(p50Path, C.green, 2);
    drawLine(p10Path, C.red, 1.5);

    // Zero line
    const zeroY = toY(0);
    if (zeroY >= PAD.top && zeroY <= PAD.top + cH) {
      ctx.strokeStyle = 'rgba(255,255,255,0.15)';
      ctx.lineWidth = 0.75;
      ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(PAD.left, zeroY); ctx.lineTo(W - PAD.right, zeroY); ctx.stroke();
      ctx.setLineDash([]);
    }

    // Labels (x-axis: trade indices scaled to period)
    ctx.fillStyle = C.textDim;
    ctx.font = '8px monospace';
    ctx.textAlign = 'center';
    [0, 25, 50, 75, 100].forEach(pct => {
      const i = Math.round((pct / 100) * STEPS);
      ctx.fillText(`${i}`, toX(i), H - 6);
    });

    // End value labels
    ctx.font = '8px monospace';
    ctx.textAlign = 'left';
    const endX = toX(STEPS) + 3;
    ctx.fillStyle = C.matHi;
    ctx.fillText(`${endVals[p90Idx] >= 0 ? '+' : ''}$${endVals[p90Idx].toFixed(1)}`, endX, toY(p90Path[STEPS]) + 3);
    ctx.fillStyle = C.green;
    ctx.fillText(`${endVals[p50Idx] >= 0 ? '+' : ''}$${endVals[p50Idx].toFixed(1)}`, endX, toY(p50Path[STEPS]) + 3);
    ctx.fillStyle = C.red;
    ctx.fillText(`${endVals[p10Idx] >= 0 ? '+' : ''}$${endVals[p10Idx].toFixed(1)}`, endX, toY(p10Path[STEPS]) + 3);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pnls, STEPS]);

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-matrix tracking-widest">MONTE CARLO</span>
        <span className="text-3xs font-mono text-terminal-muted">
          300 PATHS · {STEPS} TRADES ({stepLabel})
        </span>
      </div>
      <div ref={containerRef} className="flex-1 relative">
        <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" />
      </div>
    </div>
  );
}

// ── Break-Even & Sharpe Stats panel ──────────────────────────────────────────

function StatsPanel({ trades, currentWR, currentKelly }: Props) {
  const wins = trades.filter(t => t.won);
  const losses = trades.filter(t => !t.won);

  const avgWin = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 0;
  const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 0;

  const breakevenWR = avgWin + avgLoss > 0 ? avgLoss / (avgWin + avgLoss) : 0;
  const wrEdge = currentWR - breakevenWR;

  const last30 = trades.slice(-30).map(t => t.pnl);
  const mean30 = last30.length > 0 ? last30.reduce((a, b) => a + b, 0) / last30.length : 0;
  const std30 = last30.length > 1
    ? Math.sqrt(last30.reduce((a, v) => a + (v - mean30) ** 2, 0) / last30.length)
    : 1;
  const sharpe = std30 > 0 ? (mean30 / std30) * Math.sqrt(252) : 0;

  const grossWin = wins.reduce((a, t) => a + Math.abs(t.pnl), 0);
  const grossLoss = losses.reduce((a, t) => a + Math.abs(t.pnl), 0);
  const profitFactor = grossLoss > 0 ? grossWin / grossLoss : grossWin > 0 ? 99 : 0;

  const stats = [
    { label: 'AVG WIN',        value: `$${avgWin.toFixed(3)}`,    color: C.green },
    { label: 'AVG LOSS',       value: `$${avgLoss.toFixed(3)}`,   color: C.red },
    { label: 'BREAKEVEN WR',   value: `${(breakevenWR * 100).toFixed(1)}%`, color: C.matMid },
    { label: 'WR EDGE',        value: `${wrEdge >= 0 ? '+' : ''}${(wrEdge * 100).toFixed(1)}%`, color: wrEdge >= 0 ? C.green : C.red },
    { label: 'SHARPE (30T)',   value: sharpe.toFixed(2),           color: sharpe > 1 ? C.matHi : sharpe > 0 ? C.green : C.red },
    { label: 'PROFIT FACTOR',  value: profitFactor >= 99 ? 'INF' : profitFactor.toFixed(2), color: profitFactor > 1.5 ? C.green : profitFactor > 1 ? C.matHi : C.red },
    { label: 'KELLY f*',       value: `${(currentKelly * 100).toFixed(1)}%`, color: C.matHi },
    { label: 'CURRENT WR',     value: `${(currentWR * 100).toFixed(1)}%`, color: currentWR >= breakevenWR ? C.green : C.red },
  ];

  return (
    <div className="terminal-border bg-terminal-bg p-3">
      <div className="text-2xs font-mono text-matrix tracking-widest mb-3">MATHEMATICAL EDGE ANALYSIS</div>
      <div className="grid grid-cols-4 gap-2">
        {stats.map(s => (
          <div key={s.label} className="terminal-border p-2 text-center">
            <div className="text-3xs font-mono text-terminal-muted mb-0.5">{s.label}</div>
            <div className="text-xs font-mono font-bold" style={{ color: s.color }}>
              {s.value}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Main export ───────────────────────────────────────────────────────────────

// Internal table period excludes YEARLY (shows daily/weekly/monthly breakdown rows)
type TablePeriod = 'DAILY' | 'WEEKLY' | 'MONTHLY';

export default function ProjectionsTab({ trades, currentWR, currentKelly, projections, period: masterPeriod = 'DAILY' }: Props) {
  // Internal breakdown table period — syncs with master but clamps YEARLY → MONTHLY
  const [activePeriod, setActivePeriod] = useState<TablePeriod>('DAILY');

  // When master period changes, sync the breakdown table period (YEARLY → MONTHLY)
  const prevMasterRef = useRef(masterPeriod);
  if (prevMasterRef.current !== masterPeriod) {
    prevMasterRef.current = masterPeriod;
    const mapped: TablePeriod = masterPeriod === 'YEARLY' ? 'MONTHLY'
      : masterPeriod === 'MONTHLY' ? 'MONTHLY'
      : masterPeriod === 'WEEKLY'  ? 'WEEKLY'
      : 'DAILY';
    if (mapped !== activePeriod) setActivePeriod(mapped);
  }

  const dailyRows   = useMemo(() => buildDailyBreakdown(trades, 30),  [trades]);
  const weeklyRows  = useMemo(() => buildWeeklyBreakdown(trades, 12), [trades]);
  const monthlyRows = useMemo(() => buildMonthlyBreakdown(trades, 12),[trades]);

  const activeRows = activePeriod === 'DAILY' ? dailyRows : activePeriod === 'WEEKLY' ? weeklyRows : monthlyRows;

  const tablePeriods: TablePeriod[] = ['DAILY', 'WEEKLY', 'MONTHLY'];

  // Whether to highlight Annual Projections (when master = YEARLY)
  const emphasizeAnnual = masterPeriod === 'YEARLY';

  return (
    <div className="flex flex-col gap-px bg-terminal-border h-full overflow-y-auto">
      {/* Realized PnL + rest-of-period projections — top of page */}
      <div className="bg-terminal-bg p-2">
        <RealizedPnlPanel trades={trades} projections={projections} />
      </div>

      {/* Stats row */}
      <div className="bg-terminal-bg p-2">
        <StatsPanel trades={trades} currentWR={currentWR} currentKelly={currentKelly} />
      </div>

      {/* Annual Projections Panel — highlighted when YEARLY selected */}
      <div
        className="bg-terminal-bg p-2"
        style={emphasizeAnnual ? { outline: '1px solid #00FF41', outlineOffset: '-2px' } : undefined}
      >
        {emphasizeAnnual && (
          <div className="text-3xs font-mono text-matrix tracking-widest mb-1 px-1 opacity-75">
            ▶ YEARLY VIEW ACTIVE — ANNUAL PROJECTION
          </div>
        )}
        <AnnualProjections trades={trades} currentWR={currentWR} currentKelly={currentKelly} />
      </div>

      {/* Time Period Breakdown Table — local toggle, synced with master */}
      <div className="bg-terminal-bg p-2">
        <div className="terminal-border bg-terminal-bg overflow-hidden">
          <div className="flex border-b border-terminal-border">
            {tablePeriods.map(p => (
              <button
                key={p}
                onClick={() => setActivePeriod(p)}
                className={`flex-1 py-1.5 text-2xs font-mono font-bold tracking-widest uppercase transition-colors ${
                  activePeriod === p
                    ? 'text-matrix bg-matrix/10 border-b-2 border-matrix'
                    : 'text-terminal-muted hover:text-matrix hover:bg-matrix/5'
                }`}
              >
                [{p}]
              </button>
            ))}
          </div>
          <div className="text-2xs font-mono text-matrix px-2 py-1 border-b border-terminal-border">
            {activePeriod === 'DAILY' ? 'LAST 30 DAYS' : activePeriod === 'WEEKLY' ? 'LAST 12 WEEKS' : 'LAST 12 MONTHS'}
          </div>
          <PeriodTable rows={activeRows} period={activePeriod} />
        </div>
      </div>

      {/* Monte Carlo — reflects selected master period */}
      <div className="bg-terminal-bg" style={{ height: '300px' }}>
        <MonteCarloChart trades={trades} period={masterPeriod} />
      </div>
    </div>
  );
}
