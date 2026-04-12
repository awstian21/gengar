'use client';
import { useEffect, useRef, useState, useMemo } from 'react';
import { motion } from 'framer-motion';
import type { Heartbeat, Position } from '@/hooks/useGengarWS';
import type { JournalEntry } from '@/hooks/useJournalStats';

// ── Palette — matrix green only, no cyan, no yellow ──────────────────────────

const C = {
  green:   '#00FF41',
  red:     '#FF0040',
  matMid:  '#00CC33',
  matHi:   '#00FF88',
  matSoft: '#88FF88',
  dim:     'rgba(0,255,65,0.15)',
  textDim: 'rgba(0,255,65,0.4)',
  bg:      '#000000',
};

// ── Shared: section header ────────────────────────────────────────────────────

function SectionHeader({ title, sub }: { title: string; sub?: string }) {
  return (
    <div className="flex items-center justify-between px-3 py-1.5 border-b border-terminal-border shrink-0">
      <span className="text-2xs font-mono text-matrix tracking-widest uppercase">{title}</span>
      {sub && <span className="text-3xs font-mono text-terminal-muted">{sub}</span>}
    </div>
  );
}

// ── A: Market Microstructure Panel ────────────────────────────────────────────

interface MicrostructureProps {
  positions: Record<string, Position>;
  heartbeat: Heartbeat | null;
}

export function MicrostructurePanel({ positions, heartbeat }: MicrostructureProps) {
  const posArr = Object.values(positions);

  const estimateImpact = (size: number): number => size * 0.0015;

  const totalDeployed = posArr.reduce((a, p) => a + p.size_usdc, 0);
  const balance = heartbeat?.balance ?? 0;
  const deployedPct = balance > 0 ? (totalDeployed / balance) * 100 : 0;

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <SectionHeader title="MICROSTRUCTURE" sub={`${posArr.length} positions`} />
      <div className="flex-1 overflow-y-auto p-2 space-y-1">

        <div className="grid grid-cols-3 gap-1 mb-2">
          <div className="terminal-border p-1.5 text-center">
            <div className="text-3xs font-mono text-terminal-muted">DEPLOYED</div>
            <div className="text-xs font-mono font-bold text-matrix-mid">${totalDeployed.toFixed(2)}</div>
          </div>
          <div className="terminal-border p-1.5 text-center">
            <div className="text-3xs font-mono text-terminal-muted">UTIL%</div>
            <div className={`text-xs font-mono font-bold ${deployedPct > 80 ? 'text-red-accent' : deployedPct > 50 ? 'text-matrix-hi' : 'text-matrix'}`}>
              {deployedPct.toFixed(1)}%
            </div>
          </div>
          <div className="terminal-border p-1.5 text-center">
            <div className="text-3xs font-mono text-terminal-muted">FREE</div>
            <div className="text-xs font-mono font-bold text-matrix">${Math.max(0, balance - totalDeployed).toFixed(2)}</div>
          </div>
        </div>

        {posArr.length === 0 ? (
          <div className="text-2xs font-mono text-terminal-muted text-center py-4">NO OPEN POSITIONS</div>
        ) : posArr.map(pos => {
          const mid = 0.5;
          const spread = Math.abs(pos.entry_price - mid);
          const impact = estimateImpact(pos.size_usdc);
          const effSpread = spread + impact;
          return (
            <div key={pos.token_id} className="terminal-border p-1.5 space-y-0.5">
              <div className="text-2xs font-mono text-matrix truncate">{pos.title.slice(0, 32)}...</div>
              <div className="flex gap-3">
                <div>
                  <span className="text-3xs font-mono text-terminal-muted">ENTRY </span>
                  <span className="text-2xs font-mono text-matrix-mid">{pos.entry_price.toFixed(3)}</span>
                </div>
                <div>
                  <span className="text-3xs font-mono text-terminal-muted">SPREAD </span>
                  <span className="text-2xs font-mono text-matrix-hi">{(effSpread * 100).toFixed(1)}c</span>
                </div>
                <div>
                  <span className="text-3xs font-mono text-terminal-muted">IMPACT </span>
                  <span className="text-2xs font-mono text-red-accent">{(impact * 100).toFixed(1)}c</span>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── B: Signal Heatmap (7xN calendar) — no emojis ─────────────────────────────

interface HeatmapProps {
  trades: JournalEntry[];
}

export function SignalHeatmap({ trades }: HeatmapProps) {
  const byDay: Record<string, number> = {};
  for (const t of trades) {
    const day = new Date(t.ts * 1000).toISOString().slice(0, 10);
    byDay[day] = (byDay[day] ?? 0) + t.pnl;
  }

  const today = new Date();
  const days: Array<{ date: string; pnl: number | null }> = [];
  for (let i = 55; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(d.getDate() - i);
    const key = d.toISOString().slice(0, 10);
    days.push({ date: key, pnl: byDay[key] ?? null });
  }

  const maxAbsPnl = Math.max(...Object.values(byDay).map(Math.abs), 1);

  const cellColor = (pnl: number | null): string => {
    if (pnl === null) return 'rgba(0,255,65,0.04)';
    if (pnl === 0) return 'rgba(0,255,65,0.08)';
    const intensity = Math.min(1, Math.abs(pnl) / maxAbsPnl);
    if (pnl > 0) return `rgba(0,255,65,${0.15 + intensity * 0.7})`;
    return `rgba(255,0,64,${0.15 + intensity * 0.7})`;
  };

  // [CAL] replaces calendar emoji, no other emojis
  const DAYS = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
  const cellSize = 'w-4 h-4';

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <SectionHeader title="[CAL] SIGNAL HEATMAP" sub="8-week PnL" />
      <div className="flex-1 p-2 overflow-hidden">
        <div className="flex gap-0.5 mb-1">
          {DAYS.map((d, i) => (
            <div key={i} className={`${cellSize} flex items-center justify-center text-3xs font-mono text-terminal-muted`}>
              {d}
            </div>
          ))}
        </div>

        <div className="flex flex-col gap-0.5">
          {Array.from({ length: 8 }).map((_, week) => (
            <div key={week} className="flex gap-0.5">
              {Array.from({ length: 7 }).map((_, dow) => {
                const idx = week * 7 + dow;
                const cell = days[idx];
                if (!cell) return <div key={dow} className={`${cellSize}`} />;
                return (
                  <div
                    key={dow}
                    className={`${cellSize} border border-white/5 transition-all`}
                    style={{ background: cellColor(cell.pnl) }}
                    title={cell.pnl !== null ? `${cell.date}: ${cell.pnl >= 0 ? '+' : ''}$${cell.pnl.toFixed(2)}` : cell.date}
                  />
                );
              })}
            </div>
          ))}
        </div>

        <div className="flex items-center gap-2 mt-2">
          <span className="text-3xs font-mono text-terminal-muted">LESS</span>
          {[0.1, 0.3, 0.6, 0.9].map(i => (
            <div key={i} className="w-3 h-3 border border-white/5" style={{ background: `rgba(0,255,65,${i})` }} />
          ))}
          <span className="text-3xs font-mono text-terminal-muted">MORE</span>
          <div className="w-3 h-3 border border-white/5 ml-2" style={{ background: 'rgba(255,0,64,0.6)' }} />
          <span className="text-3xs font-mono text-red-accent">LOSS</span>
        </div>
      </div>
    </div>
  );
}

// ── C: Bayesian P(Win) Gauge ──────────────────────────────────────────────────

const STRATEGIES = ['CopyTrader', 'AutoBTC', 'AutoETH', 'AutoSOL', 'AutoXRP', 'Sports'];

const STRATEGY_KEYWORDS: Record<string, string[]> = {
  CopyTrader:  ['copy_trader', 'copytrader', 'swisstony', 'elite_5'],
  AutoBTC:     ['auto_btc', 'btc', 'bitcoin'],
  AutoETH:     ['auto_eth', 'ethereum'],
  AutoSOL:     ['auto_sol', 'solana'],
  AutoXRP:     ['auto_xrp', 'xrp', 'ripple'],
  Sports:      ['sports', 'soccer', 'football', 'nba', 'nhl', 'mlb'],
};

function classifyStrategy(trade: JournalEntry): string {
  const text = `${trade.market_type} ${trade.leader} ${trade.title}`.toLowerCase();
  for (const [strat, keys] of Object.entries(STRATEGY_KEYWORDS)) {
    if (keys.some(k => text.includes(k))) return strat;
  }
  return 'Sports';
}

interface BayesGaugeProps {
  trades: JournalEntry[];
  heartbeat: Heartbeat | null;
}

export function BayesGauge({ trades, heartbeat }: BayesGaugeProps) {
  const statsByStrat: Record<string, { wins: number; total: number }> = {};
  for (const strat of STRATEGIES) statsByStrat[strat] = { wins: 0, total: 0 };

  for (const t of trades) {
    const strat = classifyStrategy(t);
    if (statsByStrat[strat]) {
      statsByStrat[strat].total++;
      if (t.won) statsByStrat[strat].wins++;
    }
  }

  const bayesianWR = (wins: number, total: number) => {
    const alpha = 2 + wins;
    const beta = 2 + (total - wins);
    return alpha / (alpha + beta);
  };

  return (
    <div className="flex flex-col h-full terminal-border overflow-hidden" style={{ background: 'rgba(0,0,0,0.65)' }}>
      <SectionHeader title="BAYESIAN P(WIN)" sub="per strategy" />
      <div className="flex-1 overflow-y-auto p-1.5 space-y-1">
        {STRATEGIES.map(strat => {
          const { wins, total } = statsByStrat[strat];
          const pWin = bayesianWR(wins, total);
          const pct = pWin * 100;
          const color = pct >= 60 ? C.green : pct >= 45 ? C.matHi : C.red;
          return (
            <div key={strat}>
              <div className="flex justify-between items-center">
                <span className="text-3xs font-mono text-matrix">{strat}</span>
                <span className="text-3xs font-mono font-bold" style={{ color }}>
                  {pct.toFixed(0)}% [{total}]
                </span>
              </div>
              <div className="h-1 bg-terminal-muted relative overflow-hidden mt-0.5">
                <motion.div
                  className="h-full"
                  style={{ background: color }}
                  initial={{ width: 0 }}
                  animate={{ width: `${pct}%` }}
                  transition={{ duration: 0.8, ease: 'easeOut' }}
                />
                <div className="absolute top-0 left-1/2 w-px h-full bg-white/20" />
              </div>
            </div>
          );
        })}

        {heartbeat && (
          <div className="border-t border-terminal-border pt-1 mt-1">
            <div className="flex justify-between">
              <span className="text-3xs font-mono text-terminal-muted">SESSION</span>
              <span className="text-3xs font-mono text-matrix-hi">
                {heartbeat.wins}W/{heartbeat.losses}L
              </span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ── D: Risk Monitor — SVG Radar Chart ────────────────────────────────────────

interface RiskMonitorProps {
  trades: JournalEntry[];
  heartbeat: Heartbeat | null;
}

function computeVaR(pnls: number[], confidence = 0.95): number {
  if (pnls.length < 2) return 0;
  const sorted = [...pnls].sort((a, b) => a - b);
  const idx = Math.floor((1 - confidence) * sorted.length);
  return Math.abs(sorted[idx] ?? sorted[0]);
}

function RadarRiskMonitor({ heartbeat, trades }: { heartbeat: Heartbeat | null; trades: JournalEntry[] }) {
  const SIZE = 200;
  const CX = 100;
  const CY = 100;
  const R = 80;

  // Compute 5 axis values (all normalized 0-1)
  const balance = heartbeat?.balance ?? 0;
  const openCount = heartbeat?.open_count ?? 0;
  const deployedReal = heartbeat?.deployed_usdc ?? 0;
  // v9: use real deployed USDC from heartbeat; fallback to estimate if unavailable
  const deployed = deployedReal > 0 ? deployedReal : openCount * 6.0;
  const capitalUtil = balance > 0 ? Math.min(1, deployed / balance) : 0;

  const wins = trades.filter(t => t.won);
  const losses = trades.filter(t => !t.won);
  const winRate = trades.length > 0 ? wins.length / trades.length : 0;

  // Max drawdown normalized
  let peak = 0, maxDD = 0, running = 0;
  for (const t of trades) {
    running += t.pnl;
    if (running > peak) peak = running;
    const dd = peak - running;
    if (dd > maxDD) maxDD = dd;
  }
  const drawdownRisk = balance > 0 ? Math.min(1, Math.max(0, 1 - (maxDD / (balance || 1)))) : 1;

  // Rolling Sharpe (last 30 trades) normalized to 0-2 -> 0-1
  const last30 = trades.slice(-30).map(t => t.pnl);
  const mean30 = last30.length > 0 ? last30.reduce((a, b) => a + b, 0) / last30.length : 0;
  const std30 = last30.length > 1
    ? Math.sqrt(last30.reduce((a, v) => a + (v - mean30) ** 2, 0) / last30.length)
    : 1;
  const sharpeRaw = std30 > 0 ? (mean30 / std30) * Math.sqrt(252) : 0;
  const sharpeNorm = Math.min(1, Math.max(0, sharpeRaw / 2));

  // Kelly fraction normalized by 0.25
  const avgWin = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 0;
  const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 1;
  const b = avgLoss > 0 ? avgWin / avgLoss : 1;
  const p = winRate;
  const q = 1 - p;
  const kellyRaw = Math.max(0, Math.min(1, (b * p - q) / b));
  const kellyEff = Math.min(1, kellyRaw / 0.25);

  const axes = [
    { label: 'CAPITAL UTIL', value: capitalUtil },
    { label: 'WIN RATE',     value: winRate },
    { label: 'DD RISK',      value: drawdownRisk },
    { label: 'SHARPE',       value: sharpeNorm },
    { label: 'KELLY EFF',    value: kellyEff },
  ];

  const N = axes.length;
  const angles = axes.map((_, i) => (Math.PI * 2 * i) / N - Math.PI / 2);

  const polarToXY = (angle: number, radius: number) => ({
    x: CX + radius * Math.cos(angle),
    y: CY + radius * Math.sin(angle),
  });

  // Reference rings
  const rings = [0.2, 0.4, 0.6, 0.8, 1.0];

  // Radar polygon points
  const polygonPoints = axes.map((ax, i) => {
    const pt = polarToXY(angles[i], ax.value * R);
    return `${pt.x},${pt.y}`;
  }).join(' ');

  // Status badge
  const allSafe = axes.every(a => a.value > 0.5);
  const anyCritical = axes.some(a => a.value < 0.25);
  const statusLabel = anyCritical ? 'CRITICAL' : allSafe ? 'SAFE' : 'CAUTION';
  const statusColor = anyCritical ? C.green : allSafe ? C.green : C.matHi;

  return (
    <div className="flex flex-col h-full terminal-border overflow-hidden" style={{ background: 'rgba(0,0,0,0.65)' }}>
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">RISK RADAR</span>
        <span className="text-2xs font-mono font-bold tracking-widest" style={{ color: statusColor }}>
          {statusLabel}
        </span>
      </div>
      <div className="flex-1 flex flex-col items-center justify-center p-1 overflow-hidden">
        <svg width="100%" height="100%" viewBox={`0 0 ${SIZE} ${SIZE}`} style={{ maxHeight: '90px' }}>
          {/* Reference rings */}
          {rings.map((r, ri) => (
            <polygon
              key={ri}
              points={angles.map(a => {
                const pt = polarToXY(a, r * R);
                return `${pt.x},${pt.y}`;
              }).join(' ')}
              fill="none"
              stroke="rgba(0,255,65,0.08)"
              strokeWidth={0.5}
            />
          ))}

          {/* Axis lines */}
          {angles.map((a, i) => {
            const outer = polarToXY(a, R);
            return (
              <line
                key={i}
                x1={CX} y1={CY}
                x2={outer.x} y2={outer.y}
                stroke="rgba(0,255,65,0.12)"
                strokeWidth={0.5}
              />
            );
          })}

          {/* Radar sweep — thin rotating line via CSS */}
          <line
            x1={CX} y1={CY}
            x2={CX} y2={CY - R}
            stroke="rgba(0,255,65,0.4)"
            strokeWidth={1}
            className="radar-sweep"
            style={{ transformOrigin: `${CX}px ${CY}px` }}
          />

          {/* Filled polygon */}
          <polygon
            points={polygonPoints}
            fill="rgba(0,255,65,0.1)"
            stroke="#00FF41"
            strokeWidth={1}
            style={{ filter: 'drop-shadow(0 0 3px #00FF41)' }}
          />

          {/* Axis dots at each vertex */}
          {axes.map((ax, i) => {
            const pt = polarToXY(angles[i], ax.value * R);
            return (
              <circle
                key={i}
                cx={pt.x}
                cy={pt.y}
                r={3}
                fill="#00FF41"
                style={{ filter: 'drop-shadow(0 0 4px #00FF41)' }}
              />
            );
          })}

          {/* Axis labels */}
          {axes.map((ax, i) => {
            const labelPt = polarToXY(angles[i], R + 14);
            return (
              <text
                key={i}
                x={labelPt.x}
                y={labelPt.y}
                fill="rgba(0,255,65,0.6)"
                fontSize={5}
                textAnchor="middle"
                dominantBaseline="middle"
                fontFamily="monospace"
              >
                {ax.label}
              </text>
            );
          })}
        </svg>

        {/* Values row */}
        <div className="grid grid-cols-5 gap-0.5 w-full text-center mt-0.5 shrink-0">
          {axes.map(ax => (
            <div key={ax.label}>
              <div className="text-3xs font-mono text-terminal-muted truncate" style={{ fontSize: '8px' }}>{ax.label.split(' ')[0]}</div>
              <div className="text-3xs font-mono font-bold text-matrix">{(ax.value * 100).toFixed(0)}%</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function RiskMonitor({ trades, heartbeat }: RiskMonitorProps) {
  return <RadarRiskMonitor heartbeat={heartbeat} trades={trades} />;
}

// ── E: Advanced Multi-Ring Kelly Dashboard ────────────────────────────────────

interface KellyGaugeProps {
  trades: JournalEntry[];
  heartbeat?: Heartbeat | null;
}

export function KellyGauge({ trades, heartbeat }: KellyGaugeProps) {
  const wins = trades.filter(t => t.won);
  const losses = trades.filter(t => !t.won);
  const p = trades.length > 0 ? wins.length / trades.length : 0;
  const q = 1 - p;

  const avgWin = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 0;
  const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 1;
  const b = avgLoss > 0 ? avgWin / avgLoss : 1;
  const kelly = Math.max(0, Math.min(1, (b * p - q) / b));
  const kellyPct = kelly * 100;

  // Portfolio efficiency: % of trades with positive EV (entry_price < 0.5 and won, or general edge)
  const positiveEV = trades.filter(t => (t.won && t.pnl > 0) || (!t.won && t.pnl === 0)).length;
  const portEff = trades.length > 0 ? positiveEV / trades.length : 0;

  // Win/loss ratio for inner ring
  const winRatio = trades.length > 0 ? wins.length / trades.length : 0.5;
  const lossRatio = 1 - winRatio;

  // Kelly level
  const kellyLevel = kelly < 0.1 ? 'UNDER' : kelly < 0.3 ? 'OPTIMAL' : 'OVER';
  const kellyLevelColor = kelly < 0.1 ? C.matMid : kelly < 0.3 ? C.green : C.red;

  // EV per trade
  const evPerTrade = trades.length > 0 ? trades.reduce((a, t) => a + t.pnl, 0) / trades.length : 0;

  // Rolling Sharpe
  const last30 = trades.slice(-30).map(t => t.pnl);
  const mean30 = last30.length > 0 ? last30.reduce((a, b) => a + b, 0) / last30.length : 0;
  const std30 = last30.length > 1
    ? Math.sqrt(last30.reduce((a, v) => a + (v - mean30) ** 2, 0) / last30.length)
    : 1;
  const sharpe = std30 > 0 ? (mean30 / std30) * Math.sqrt(252) : 0;

  const SIZE = 200;
  const CX = 100;
  const CY = 100;

  const startAngle = Math.PI * 0.75;
  const sweep = Math.PI * 1.5;

  const polarToXY = (angle: number, radius: number) => ({
    x: CX + radius * Math.cos(angle),
    y: CY + radius * Math.sin(angle),
  });

  const arcPath = (from: number, to: number, r: number) => {
    if (Math.abs(to - from) < 0.001) return '';
    const s = polarToXY(from, r);
    const e = polarToXY(to, r);
    const large = to - from > Math.PI ? 1 : 0;
    return `M ${s.x} ${s.y} A ${r} ${r} 0 ${large} 1 ${e.x} ${e.y}`;
  };

  // Ring 1 (outer, r=80): Portfolio Efficiency
  const r1 = 80;
  const r1End = startAngle + sweep * portEff;
  const r1Color = portEff > 0.5 ? C.matMid : C.red;

  // Ring 2 (middle, r=62): Kelly Fraction (0.25 = full)
  const r2 = 62;
  const maxKelly = 0.25;
  const r2Frac = Math.min(1, kelly / maxKelly);
  const r2End = startAngle + sweep * r2Frac;

  // Ring 3 (inner, r=44): Win/Loss Balance split
  const r3 = 44;
  const r3WinEnd = startAngle + sweep * winRatio;

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <div className="flex items-center justify-between px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">KELLY GAUGE</span>
        <span className="text-2xs font-mono" style={{ color: kellyLevelColor }}>
          f*={(kelly * 100).toFixed(1)}%
        </span>
      </div>
      <div className="flex-1 flex flex-col items-center justify-center gap-1 p-2">

        {/* Mathematical formula overlay — top right */}
        <div className="w-full flex justify-end mb-1">
          <div className="text-right" style={{ color: 'rgba(0,255,65,0.3)', fontSize: '0.42rem', fontFamily: 'monospace', lineHeight: 1.4 }}>
            <div>f* = (pb - q)/b</div>
            <div>b = E[W]/E[L]</div>
          </div>
        </div>

        <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`}>
          {/* Ring 1 background */}
          <path d={arcPath(startAngle, startAngle + sweep, r1)} fill="none" stroke="rgba(0,255,65,0.1)" strokeWidth={8} />
          {/* Ring 1 fill — portfolio efficiency */}
          {portEff > 0.01 && (
            <path d={arcPath(startAngle, r1End, r1)} fill="none" stroke={r1Color}
              strokeWidth={8} style={{ filter: `drop-shadow(0 0 3px ${r1Color})` }} />
          )}

          {/* Ring 2 background */}
          <path d={arcPath(startAngle, startAngle + sweep, r2)} fill="none" stroke="rgba(0,255,65,0.08)" strokeWidth={7} />
          {/* Ring 2 fill — kelly fraction */}
          {r2Frac > 0.01 && (
            <path d={arcPath(startAngle, r2End, r2)} fill="none" stroke={C.green}
              strokeWidth={7} style={{ filter: 'drop-shadow(0 0 3px #00FF41)' }} />
          )}
          {/* Kelly threshold markers at 0.25, 0.5, 1.0 of maxKelly */}
          {[0.25, 0.5, 1.0].map(frac => {
            const a = startAngle + sweep * frac;
            const inner = polarToXY(a, r2 - 5);
            const outer = polarToXY(a, r2 + 5);
            return (
              <line key={frac} x1={inner.x} y1={inner.y} x2={outer.x} y2={outer.y}
                stroke="rgba(0,255,65,0.5)" strokeWidth={1} />
            );
          })}

          {/* Ring 3 background */}
          <path d={arcPath(startAngle, startAngle + sweep, r3)} fill="none" stroke="rgba(0,255,65,0.06)" strokeWidth={6} />
          {/* Ring 3 — win side (green) */}
          {winRatio > 0.01 && (
            <path d={arcPath(startAngle, r3WinEnd, r3)} fill="none" stroke={C.green} strokeWidth={6} />
          )}
          {/* Ring 3 — loss side (red) */}
          {lossRatio > 0.01 && (
            <path d={arcPath(r3WinEnd, startAngle + sweep, r3)} fill="none" stroke={C.red} strokeWidth={6} />
          )}

          {/* Center text */}
          <text x={CX} y={CY - 10} fill={kellyLevelColor} fontSize={13} textAnchor="middle"
            dominantBaseline="middle" fontFamily="monospace" fontWeight="bold"
            style={{ filter: `drop-shadow(0 0 4px ${kellyLevelColor})` }}>
            {kellyPct.toFixed(0)}%
          </text>
          <text x={CX} y={CY + 4} fill={kellyLevelColor} fontSize={7} textAnchor="middle"
            dominantBaseline="middle" fontFamily="monospace" fontWeight="bold">
            {kellyLevel}
          </text>
          <text x={CX} y={CY + 16} fill="rgba(0,255,65,0.5)" fontSize={6} textAnchor="middle"
            dominantBaseline="middle" fontFamily="monospace">
            b={b.toFixed(1)} | p={Math.round(p * 100)}%
          </text>
        </svg>

        {/* Bottom stats bar */}
        <div className="grid grid-cols-4 gap-1 w-full text-center mt-1">
          <div>
            <div className="text-3xs font-mono text-terminal-muted">EV/TRADE</div>
            <div className="text-2xs font-mono font-bold" style={{ color: evPerTrade >= 0 ? C.green : C.red }}>
              {evPerTrade >= 0 ? '+' : ''}{evPerTrade.toFixed(3)}
            </div>
          </div>
          <div>
            <div className="text-3xs font-mono text-terminal-muted">SHARPE</div>
            <div className="text-2xs font-mono font-bold" style={{ color: sharpe > 1 ? C.matHi : sharpe > 0 ? C.green : C.red }}>
              {sharpe.toFixed(2)}
            </div>
          </div>
          <div>
            <div className="text-3xs font-mono text-terminal-muted">MAX f*</div>
            <div className="text-2xs font-mono font-bold text-matrix">{(maxKelly * 100).toFixed(0)}%</div>
          </div>
          <div>
            <div className="text-3xs font-mono text-terminal-muted">CUR f*</div>
            <div className="text-2xs font-mono font-bold" style={{ color: kellyLevelColor }}>
              {kellyPct.toFixed(1)}%
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

// ── F: Quant Ticker Tape ──────────────────────────────────────────────────────

interface TickerProps {
  heartbeat: Heartbeat | null;
  btcPrice: number | null;
  trades: JournalEntry[];
}

export function QuantTicker({ heartbeat, btcPrice, trades }: TickerProps) {
  const hb = heartbeat;
  const balance = hb?.balance ?? 0;
  const sessionPnl = hb?.pnl_session ?? 0;
  const streak = hb?.kill_streak ?? 0;
  const daily = hb?.daily_pnl ?? 0;
  const open = hb?.open_count ?? 0;
  const wins = hb?.wins ?? 0;
  const losses = hb?.losses ?? 0;
  const total = wins + losses;
  const wr = total > 0 ? ((wins / total) * 100).toFixed(1) : '--';

  const allTimePnl = trades.reduce((a, t) => a + t.pnl, 0);

  const items = [
    btcPrice ? `BTC $${btcPrice.toLocaleString('en-US', { maximumFractionDigits: 0 })}` : 'BTC ---',
    `BALANCE $${balance.toFixed(2)}`,
    `SESSION ${sessionPnl >= 0 ? '+' : ''}$${sessionPnl.toFixed(2)}`,
    `ALL-TIME ${allTimePnl >= 0 ? '+' : ''}$${allTimePnl.toFixed(2)}`,
    `DAILY ${daily >= 0 ? '+' : ''}$${daily.toFixed(2)}`,
    `WR ${wr}%`,
    `STREAK x${streak}`,
    `OPEN ${open} POS`,
    hb?.mode ? `MODE ${hb.mode}` : 'MODE --',
  ];

  const ticker = items.join('   [>]   ');
  const fullText = `${ticker}   [>]   ${ticker}   [>]   ${ticker}`;

  return (
    <div className="shrink-0 border-t border-terminal-border overflow-hidden bg-terminal-bg">
      <div className="relative h-6 overflow-hidden flex items-center">
        <motion.div
          className="flex items-center whitespace-nowrap text-2xs font-mono text-matrix absolute"
          animate={{ x: [0, -800] }}
          transition={{
            duration: 25,
            repeat: Infinity,
            ease: 'linear',
            repeatType: 'loop',
          }}
        >
          <span className="text-matrix-hi font-bold mr-3" style={{ textShadow: '0 0 6px #00FF88' }}>
            [#] GENGAR
          </span>
          <span style={{ letterSpacing: '0.05em' }}>{fullText}</span>
        </motion.div>
        <div className="absolute left-0 top-0 w-8 h-full bg-gradient-to-r from-black to-transparent pointer-events-none z-10" />
        <div className="absolute right-0 top-0 w-8 h-full bg-gradient-to-l from-black to-transparent pointer-events-none z-10" />
      </div>
    </div>
  );
}
