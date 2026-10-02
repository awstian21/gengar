'use client';

import { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import { useGengarWS, type Position, type Heartbeat } from '@/hooks/useGengarWS';
import { RedemptionPanel } from '@/components/RedemptionPanel';
import { useJournalStats } from '@/hooks/useJournalStats';
import { useEngineLogs } from '@/hooks/useEngineLogs';
import { useXPState } from '@/components/XPBar';
import { usePolyPositions } from '@/hooks/usePolyPositions';

// Background layers
import DigitalRain from '@/components/DigitalRain';
import dynamic from 'next/dynamic';
const SpatialWarpGrid = dynamic(() => import('@/components/SpatialWarpGrid'), { ssr: false });

// Header
import { AsciiHeader } from '@/components/AsciiHeader';
import XPBar from '@/components/XPBar';

// Terminal tab
import SignalParticles from '@/components/SignalParticles';
import { ExecutionRadar } from '@/components/ExecutionRadar';
import LeagueDisplay from '@/components/LeagueDisplay';
import { PortfolioChart, PnlDistribution, KellyGauge } from '@/components/QuantCharts';
import { AgentCards } from '@/components/AgentCards';
import { SessionStats } from '@/components/SessionStats';
import {
  SignalHeatmap,
  RiskMonitor,
  BayesGauge,
  QuantTicker,
} from '@/components/QuantWidgets';
import { LiveLog } from '@/components/LiveLog';

// Analytics tab
import ProjectionsTab from '@/components/ProjectionsTab';
import VolatilitySurface from '@/components/VolatilitySurface';
import { BtcPriceChart } from '@/components/QuantCharts';
import BlackScholesSurface from '@/components/BlackScholesSurface';
import LinearAlgebraViz from '@/components/LinearAlgebraViz';

// League tab
import { GamificationPanel, AchievementsPanel } from '@/components/GamificationPanel';

// Overlays
import AchievementToastXbox, { Achievement as XboxAchievement } from '@/components/AchievementToastXbox';
import { useGamification, type Achievement as GamiAchievement } from '@/lib/useGamification';
import MouseGlow from '@/components/MouseGlow';
import GravityParticles from '@/components/GravityParticles';
import { LaserLog } from "@/components/LaserLog";
import MusicPlayer from '@/components/MusicPlayer';
import CascadeVisualizer from '@/components/CascadeVisualizer';
import WinGlitchOverlay from '@/components/WinGlitchOverlay';

// ── Tracks ────────────────────────────────────────────────────────────────────
const TRACKS = [
  { title: 'Every Step Counts',    url: '/music/Every Step Counts.mp3' },
  { title: 'Encrypted Cathedral',  url: '/music/Encrypted Cathedral.mp3' },
  { title: 'Red Pill Money',       url: '/music/Red Pill Money.mp3' },
  { title: 'Neo Money Sleeps',     url: '/music/Neo Money Sleeps.mp3' },
  { title: 'Green Candles',        url: '/music/Green Candles.mp3' },
  { title: 'Eat Sleep Trade',      url: '/music/Eat Sleep Trade.mp3' },
  { title: 'Ghosts in Code',       url: '/music/Ghosts in Code.mp3' },
  { title: 'Welcome Trader',       url: '/music/Welcome Trader.mp3' },
  { title: 'Welcome Trader Code',  url: '/music/Welcome Trader Code.mp3' },
  { title: 'Trade Repeat 2',       url: '/music/Trade Repeat 2.mp3' },
];

// ── Pre-recorded strategy theses (no real-time AI, static per type) ───────────
const TRADE_THESES: Record<string, { short: string; thesis: string }> = {
  COPY_SPORTS: {
    short: 'COPY · SPORTS',
    thesis: 'Leader with proven sports edge detected entry. Statistical edge confirmed by historical win rate on similar match types.',
  },
  COPY_CRYPTO: {
    short: 'COPY · CRYPTO',
    thesis: 'Whale accumulation detected via on-chain signal. CEX-to-oracle latency gap confirmed directional momentum.',
  },
  COPY_POLITICS: {
    short: 'COPY · POLITICS',
    thesis: 'Smart money entering political resolution market. High-conviction leader with pre-event information edge.',
  },
  LAT_ARB: {
    short: 'LAT ARB',
    thesis: 'Binance price moved before Polymarket oracle updated. Latency gap exceeds threshold — guaranteed directional edge.',
  },
  ZERO_SUM_ARB: {
    short: 'ZERO-SUM ARB',
    thesis: 'YES + NO combined cost below $1.00. Risk-free arbitrage: buying both sides guarantees profit regardless of outcome.',
  },
  WHALE_DETECTOR: {
    short: 'WHALE DETECTED',
    thesis: 'Large anonymous taker ($50+) entered at high conviction price. Following institutional-sized signal with minimal delay.',
  },
  HAUNTER_UP: {
    short: 'HAUNTER · UP',
    thesis: 'RSI oversold + Stochastic reversal confirmed. Crypto entering MID phase with volume spike confirming accumulation.',
  },
  HAUNTER_DOWN: {
    short: 'HAUNTER · DOWN',
    thesis: 'RSI overbought + Stochastic exhaustion confirmed. Crypto entering distribution phase, betting on NO resolution.',
  },
  AUTO_BTC: {
    short: 'AUTO · BTC',
    thesis: 'Bollinger Band breakout on BTC/USD 5-min. Adaptive momentum signal with BB_STD=2.25. Excludes low-WR hours. Kelly-sized stake.',
  },
  AUTO_ETH: {
    short: 'AUTO · ETH',
    thesis: 'ETH intraday momentum signal. BB_STD=1.5 optimal from 6-month grid search (51744 rows). BTC conflict multiplier 0.5x on adverse direction.',
  },
  AUTO_SOL: {
    short: 'AUTO · SOL',
    thesis: 'SOL 5-minute Bollinger Band signal. Trend-following with momentum confirmation. Polymarket crypto markets.',
  },
  AUTO_XRP: {
    short: 'AUTO · XRP',
    thesis: 'XRP intraday directional signal. BB breakout with hourly WR filter. Correlated with broader crypto momentum.',
  },
  AUTO_STOCKS: {
    short: 'AUTO · STOCKS',
    thesis: 'US stock intraday momentum (AAPL/TSLA/NVDA/MSFT). Signal at 11AM ET vs prev close. Entry 12-3PM ET. Backtest WR=92.5% Z=11.8.',
  },
  AUTO_GOLD: {
    short: 'AUTO · GOLD',
    thesis: 'Gold (GC=F) intraday directional signal. Ret=(price_11AM/prev_close)-1 threshold 0.8%. Backtest WR=98.5% n=200 Z=12.08.',
  },
  AUTO_OIL: {
    short: 'AUTO · OIL',
    thesis: 'WTI Oil intraday momentum (CL=F). 11AM ET signal vs prev close. Entry UTC 16-19. Backtest WR=93.47% n=352 Z=14.13.',
  },
  WIN: {
    short: 'RESOLVED · WIN',
    thesis: 'Position resolved successfully. Thesis validated by market outcome — strategy edge confirmed.',
  },
  LOSS: {
    short: 'RESOLVED · LOSS',
    thesis: 'Position resolved against. Variance event — strategy expected value remains positive over large sample sizes.',
  },
};

function classifyTrade(actionType: string, title: string): string {
  const a = actionType.toUpperCase();
  const t = title.toLowerCase();
  if (a.includes('WIN')) return 'WIN';
  if (a.includes('LOSS')) return 'LOSS';
  if (a.includes('LAT_ARB') || a.includes('LATENCY')) return 'LAT_ARB';
  if (a.includes('ARB_SCAN') || a.includes('ZERO_SUM')) return 'ZERO_SUM_ARB';
  if (a.includes('WHALE')) return 'WHALE_DETECTOR';
  if (a.includes('AUTO_BTC')) return (t.includes('up') || t.includes('bull')) ? 'HAUNTER_UP' : 'HAUNTER_DOWN';
  if (a.includes('AUTO_ETH')) return 'AUTO_ETH';
  if (a.includes('AUTO_SOL')) return 'AUTO_SOL';
  if (a.includes('AUTO_XRP')) return 'AUTO_XRP';
  if (a.includes('AUTO_STOCKS') || a.includes('STK')) return 'AUTO_STOCKS';
  if (a.includes('AUTO_GOLD') || a.includes('GLD')) return 'AUTO_GOLD';
  if (a.includes('AUTO_OIL') || a.includes('OIL')) return 'AUTO_OIL';
  if (a.includes('HAUNTER')) {
    return (t.includes('up') || t.includes('bull')) ? 'HAUNTER_UP' : 'HAUNTER_DOWN';
  }
  if (a.includes('COPY')) {
    if (t.includes('btc') || t.includes('eth') || t.includes('crypto') || t.includes('solana') || t.includes('xrp')) return 'COPY_CRYPTO';
    if (t.includes('president') || t.includes('election') || t.includes('iran') || t.includes('trump') || t.includes('biden')) return 'COPY_POLITICS';
    return 'COPY_SPORTS';
  }
  return 'COPY_SPORTS';
}

// XP persistence
import { loadXP, saveXP, syncXPToServer } from '@/lib/xpPersistence';

// ── Tab definition ────────────────────────────────────────────────────────────

type TabId = 'TERMINAL' | 'ANALYTICS' | 'LEAGUE' | 'WALLET_HUB';

const TABS: { id: TabId; label: string; key: string }[] = [
  { id: 'TERMINAL',   label: 'TERMINAL',    key: 'F1' },
  { id: 'ANALYTICS',  label: 'ANALYTICS',   key: 'F2' },
  { id: 'LEAGUE',     label: 'LEAGUE',      key: 'F3' },
  { id: 'WALLET_HUB', label: 'WALLET HUB',  key: 'F4' },
];

// ── Tab navigation ────────────────────────────────────────────────────────────

function TabNav({ activeTab, onTab }: { activeTab: TabId; onTab: (t: TabId) => void }) {
  return (
    <div className="tab-nav shrink-0 overflow-x-auto max-w-full scrollbar-thin">
      {TABS.map(tab => (
        <button
          key={tab.id}
          className={`tab-nav-item ${activeTab === tab.id ? 'active' : ''}`}
          onClick={() => onTab(tab.id)}
        >
          {tab.label}
          {/* Key hint hidden on mobile to save horizontal space */}
          <span className="tab-key-hint hidden sm:inline">[{tab.key}]</span>
        </button>
      ))}
    </div>
  );
}

// ── Mute toggle button ────────────────────────────────────────────────────────

function MuteButton() {
  const [isMuted, setIsMuted] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => { setMounted(true); }, []);

  const toggle = useCallback(() => {
    setIsMuted(m => !m);
    try {
      const raw = localStorage.getItem('gengar_audio_v1');
      const prefs = raw ? JSON.parse(raw) : { isMuted: false, volume: 0.7 };
      prefs.isMuted = !prefs.isMuted;
      localStorage.setItem('gengar_audio_v1', JSON.stringify(prefs));
    } catch { /* ignore */ }
  }, []);

  if (!mounted) return null;

  return (
    <button
      onClick={toggle}
      className="text-2xs font-mono px-2 py-0.5 border border-terminal-border text-terminal-muted hover:text-matrix hover:border-matrix transition-colors"
      title={isMuted ? 'Unmute' : 'Mute'}
    >
      {isMuted ? '[MUTED]' : '[SFX ON]'}
    </button>
  );
}

// ── Master Control Period ─────────────────────────────────────────────────────

type Period = 'DAILY' | 'WEEKLY' | 'MONTHLY' | 'YEARLY';

interface MasterControlPeriodProps {
  period: Period;
  onPeriodChange: (p: Period) => void;
}

function MasterControlPeriod({ period, onPeriodChange }: MasterControlPeriodProps) {
  const periods: Period[] = ['DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY'];

  return (
    <div className="flex flex-col items-center gap-1 py-3">
      <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase mb-1">
        MASTER CONTROL PERIOD
      </span>
      <div className="flex gap-1">
        {periods.map(p => (
          <button
            key={p}
            className={`period-btn ${period === p ? 'active' : ''}`}
            onClick={() => onPeriodChange(p)}
          >
            [{p}]
          </button>
        ))}
      </div>
    </div>
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function timeHeld(ts: number): string {
  const secs = Math.floor(Date.now() / 1000 - ts);
  if (secs < 60) return `${secs}s`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m ${secs % 60}s`;
  return `${Math.floor(secs / 3600)}h ${Math.floor((secs % 3600) / 60)}m`;
}

function formatEntryTime(ts: number): string {
  return new Date(ts * 1000).toTimeString().slice(0, 8);
}

// ── Open Positions (real-time from Polymarket API) ────────────────────────────

const _POS_STRAT_ABBREV: Record<string, string> = {
  WEEKLY_CRYPTO:      'WC',
  DAILY_BTC:          'DLY',
  AUTO_BTC:           'ABTC',
  AUTO_ETH:           'AETH',
  AUTO_SOL:           'ASOL',
  AUTO_XRP:           'AXRP',
  AUTO_STOCKS:        'STK',
  AUTO_GOLD:          'GLD',
  AUTO_OIL:           'OIL',
  GENGAR:             'GNG',
  GENGAR_ELITE:       'ELT',
  LAT_ARB:            'ARB',
  HAUNTER:            'HNT',
  WHALE_DETECTOR:     'WHL',
  PATTERN_TRADER:     'PAT',
};

function OpenPositionsEnhanced({ positions: wsPositions, trades: histTrades = [] }: { positions: Record<string, Position>; trades?: import('@/hooks/useJournalStats').JournalEntry[] }) {
  const { positions, loading, lastUpdated, totalValue, totalPnl, redeemableValue } = usePolyPositions(30_000);
  const [view, setView] = useState<'open' | 'history'>('open');

  const displayPositions = view === 'open'
    ? (positions.length > 0 ? positions : Object.values(wsPositions).map(p => ({
        tokenId: p.token_id, title: p.title,
        size: p.size_usdc / (p.entry_price || 1), avgPrice: p.entry_price,
        curPrice: p.entry_price, value: p.size_usdc, cost: p.size_usdc,
        pnl: 0, pnlPct: 0, redeemable: false, resolved: false, isOpen: true,
      })))
    : [];

  const summaryPnl = view === 'open' ? totalPnl : 0;

  const tabBtn = (label: string, key: typeof view) => (
    <button
      onClick={() => setView(key)}
      className={`text-2xs font-mono px-1.5 py-0.5 border transition-colors ${
        view === key ? 'border-matrix text-matrix bg-matrix/10' : 'border-terminal-border text-terminal-muted hover:text-matrix'
      }`}
    >
      {label}
    </button>
  );

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      {/* Header with OPEN/CLOSED/HISTORY toggle */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">{'[>]'}</span>
        {tabBtn('OPEN', 'open')}
        {tabBtn('HISTORY', 'history')}
        <span className="ml-auto flex items-center gap-2">
          {view === 'open' && redeemableValue > 0 && (
            <span className="text-2xs font-mono text-matrix-hi">REDEEM +${redeemableValue.toFixed(2)}</span>
          )}
          {view !== 'history' && (
            <span className={`text-2xs font-mono font-bold ${summaryPnl >= 0 ? 'text-matrix' : 'text-matrix/50'}`}>
              {summaryPnl >= 0 ? '+' : ''}${summaryPnl.toFixed(2)}
            </span>
          )}
          {view === 'open' && (
            <span className="text-2xs font-mono text-matrix-mid">${totalValue.toFixed(2)}</span>
          )}
          <span className="text-2xs font-mono text-terminal-muted">
            {view === 'history' ? `${histTrades.length} TRADES` : `${displayPositions.length} OPEN`}
          </span>
        </span>
      </div>

      {/* HISTORY tab */}
      {view === 'history' ? (
        histTrades.length === 0 ? (
          <div className="flex items-center justify-center flex-1">
            <span className="text-2xs font-mono tracking-widest text-terminal-muted">NO HISTORY</span>
          </div>
        ) : (
          <div className="overflow-y-auto flex-1">
            {/* MARKET | STRAT | RESULT | ENTRY | EXIT | P&L */}
            <div className="grid items-center px-3 py-1 border-b border-terminal-border"
                 style={{ gridTemplateColumns: '1fr 36px 24px 48px 48px 52px' }}>
              {['MARKET', 'STRAT', '', 'ENTRY', 'EXIT', 'P&L'].map(h => (
                <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase text-right first:text-left">{h}</span>
              ))}
            </div>
            {[...histTrades].sort((a, b) => b.ts - a.ts).map((t, i) => {
              const pnlColor = t.pnl >= 0 ? 'text-matrix' : 'text-red-accent';
              // Strategy abbreviation: handle "COPY_LEADER" format
              const rawStrat = t.strategy ?? '';
              const stratAbbr = rawStrat.toUpperCase().startsWith('COPY_')
                ? 'GNG'
                : (_POS_STRAT_ABBREV[rawStrat.toUpperCase()] ?? (t.leader ? t.leader.slice(0, 4).toUpperCase() : '?'));
              return (
                <div key={i}
                  className="grid items-center px-3 py-1 border-b border-terminal-border/40 last:border-0 hover:bg-matrix/5 transition-colors"
                  style={{ gridTemplateColumns: '1fr 36px 24px 48px 48px 52px' }}
                >
                  <span className="text-2xs font-mono text-matrix truncate pr-1" title={t.title || t.leader}>
                    {(t.title || t.leader || '').slice(0, 22)}
                  </span>
                  <span className="text-2xs font-mono text-cyan-accent text-right">{stratAbbr}</span>
                  {(() => {
                    const isPending = (t as unknown as { _pending?: boolean })._pending;
                    const statusLabel = isPending ? 'P' : (t.won ? 'W' : 'L');
                    const statusColor = isPending ? 'text-yellow-400' : (t.won ? 'text-matrix' : 'text-red-accent');
                    const exitColor = isPending ? 'text-yellow-400/70' : (t.won ? 'text-matrix' : 'text-red-accent/70');
                    const exitText = isPending ? '—' : `$${(t.exit_price ?? 0).toFixed(3)}`;
                    const pnlText = isPending ? '—' : `${(t.pnl ?? 0) >= 0 ? '+' : ''}${(t.pnl ?? 0).toFixed(2)}`;
                    const pnlCol = isPending ? 'text-yellow-400' : pnlColor;
                    return (
                      <>
                        <span className={`text-2xs font-mono font-bold text-center ${statusColor}`}>{statusLabel}</span>
                        <span className="text-2xs font-mono text-terminal-muted text-right">${(t.entry_price ?? 0).toFixed(3)}</span>
                        <span className={`text-2xs font-mono text-right ${exitColor}`}>{exitText}</span>
                        <span className={`text-2xs font-mono text-right font-bold ${pnlCol}`}>{pnlText}</span>
                      </>
                    );
                  })()}
                </div>
              );
            })}
          </div>
        )
      ) : (
        /* OPEN / CLOSED tab */
        loading && displayPositions.length === 0 ? (
          <div className="flex items-center justify-center flex-1">
            <span className="text-2xs font-mono tracking-widest animate-pulse text-terminal-muted">FETCHING CHAIN DATA...</span>
          </div>
        ) : displayPositions.length === 0 ? (
          <div className="flex items-center justify-center flex-1">
            <span className="text-2xs font-mono tracking-widest text-terminal-muted">NO {view.toUpperCase()} POSITIONS</span>
          </div>
        ) : (
          <div className="overflow-y-auto flex-1">
            {/* MARKET | STRAT | SIDE | CONF% | ENTRY | VALUE | P&L | TP */}
            <div className="grid items-center px-3 py-1 border-b border-terminal-border"
                 style={{ gridTemplateColumns: '1fr 36px 30px 38px 48px 50px 52px 90px' }}>
              {['MARKET', 'STRAT', 'SIDE', 'CONF', 'ENTRY', 'VALUE', 'P&L', 'TP'].map(h => (
                <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase text-right first:text-left">{h}</span>
              ))}
            </div>
            {displayPositions.map(pos => {
              const pnlColor = pos.pnl >= 0 ? 'text-matrix' : 'text-matrix/50';
              // Look up live WS data for strategy / side / confidence
              const ws = wsPositions[pos.tokenId];
              const strat = ws?.strategy
                ? (_POS_STRAT_ABBREV[ws.strategy.toUpperCase()] ?? ws.strategy.slice(0, 5))
                : '--';
              const side = ws?.side ?? '--';
              const conf = ws?.p_win != null ? `${Math.round(ws.p_win * 100)}%` : '--';
              const sideColor = (side === 'YES' || side === 'UP') ? 'text-matrix glow-text-dim'
                : (side === 'NO' || side === 'DOWN') ? 'text-red-accent'
                : 'text-terminal-muted';
              const confColor = ws?.p_win == null ? 'text-terminal-muted'
                : ws.p_win >= 0.80 ? 'text-matrix'
                : ws.p_win >= 0.65 ? 'text-gold-accent'
                : 'text-terminal-muted';
              return (
                <div key={pos.tokenId}
                  className="grid items-center px-3 py-1 border-b border-terminal-border/40 last:border-0 hover:bg-matrix/5 transition-colors"
                  style={{ gridTemplateColumns: '1fr 36px 30px 38px 48px 50px 52px 90px' }}
                >
                  <span className="text-2xs font-mono text-matrix truncate pr-1" title={pos.title}>
                    {pos.title.length > 22 ? pos.title.slice(0, 21) + '…' : pos.title}
                  </span>
                  <span className="text-2xs font-mono text-cyan-accent text-right truncate" title={ws?.strategy}>{strat}</span>
                  <span className={`text-2xs font-mono font-bold text-right ${sideColor}`}>{side}</span>
                  <span className={`text-2xs font-mono text-right ${confColor}`}>{conf}</span>
                  <span className="text-2xs font-mono text-terminal-muted text-right">${pos.avgPrice.toFixed(3)}</span>
                  <span className="text-2xs font-mono text-matrix text-right">${pos.value.toFixed(2)}</span>
                  <span className={`text-2xs font-mono text-right font-bold ${pnlColor}`}>
                    {pos.pnl >= 0 ? '+' : ''}{pos.pnl.toFixed(2)}
                  </span>
                  <div className="flex justify-end pl-1">
                    <TakeProfitButton tokenId={pos.tokenId} title={pos.title} value={pos.value} />
                  </div>
                </div>
              );
            })}
          </div>
        )
      )}
      {lastUpdated && view !== 'history' && (
        <div className="px-3 py-0.5 border-t border-terminal-border shrink-0">
          <span className="text-3xs font-mono text-terminal-muted">
            SYNC: {lastUpdated.toTimeString().slice(0, 8)} · 30s
          </span>
        </div>
      )}
    </div>
  );
}

// ── Strategy Breakdown (Analytics tab) ───────────────────────────────────────

import type { StrategyRow, JournalEntry as JEntry } from '@/hooks/useJournalStats';

function StrategyBreakdown({ rows }: { rows: StrategyRow[] }) {
  const BAR_CHARS = 10;

  function winBar(wr: number): string {
    const filled = Math.round(wr * BAR_CHARS);
    return '█'.repeat(filled) + '─'.repeat(BAR_CHARS - filled);
  }

  function statusBadge(row: StrategyRow): { label: string; className: string } {
    const closed = row.wins + row.losses;
    if (row.pending > 0 && closed === 0) {
      return { label: `${row.pending} PENDING`, className: 'text-yellow-400' };
    }
    if (row.pending > 0) {
      return { label: `+${row.pending} OPEN`, className: 'text-yellow-400' };
    }
    if (closed > 0) {
      return { label: 'ACTIVE', className: 'text-matrix' };
    }
    return { label: 'STANDBY', className: 'text-terminal-muted' };
  }

  return (
    <div className="px-4 py-3 flex flex-col gap-1.5">
      {rows.map(row => {
        const closed = row.wins + row.losses;
        const wrPct = closed > 0 ? Math.round(row.win_rate * 100) : null;
        const pnlStr = row.pnl >= 0
          ? `+$${row.pnl.toFixed(2)}`
          : `-$${Math.abs(row.pnl).toFixed(2)}`;
        const pnlColor = row.pnl > 0 ? 'text-matrix' : row.pnl < 0 ? 'text-red-accent' : 'text-terminal-muted';
        const badge = statusBadge(row);

        return (
          <div key={row.name} className="grid font-mono text-3xs" style={{ gridTemplateColumns: '10rem 12ch 14ch 8ch 10ch 10ch' }}>
            <span className="text-matrix font-bold tracking-widest">{row.name}</span>
            <span className="text-matrix-mid">{winBar(row.win_rate)}</span>
            <span className="text-terminal-muted">
              <span className="text-matrix">{row.wins}W</span>
              {' / '}
              <span className="text-red-accent">{row.losses}L</span>
            </span>
            <span className={wrPct !== null ? 'text-matrix-mid' : 'text-terminal-muted'}>
              WR {wrPct !== null ? `${wrPct}%` : '–%'}
            </span>
            <span className={pnlColor}>PnL {pnlStr}</span>
            <span className={`${badge.className} text-right`}>[{badge.label}]</span>
          </div>
        );
      })}
    </div>
  );
}

// ── Global Trade Breakdown (Analytics tab) ───────────────────────────────────

function GlobalTradeBreakdown({
  trades,
  strategyBreakdown,
  liveBalance = 0,
  onChainCash,
  onChainPositions,
}: {
  trades: JEntry[];
  strategyBreakdown: StrategyRow[];
  liveBalance?: number;
  onChainCash?: number;        // real available cash (USDC.e + native)
  onChainPositions?: number;   // real open positions current value
}) {
  const [showTrades, setShowTrades] = useState(false);

  const totalWins      = strategyBreakdown.reduce((s, r) => s + r.wins, 0);
  const totalLosses    = strategyBreakdown.reduce((s, r) => s + r.losses, 0);
  const totalPnl       = strategyBreakdown.reduce((s, r) => s + r.pnl, 0);
  const totalPending   = strategyBreakdown.reduce((s, r) => s + r.pending, 0);
  const totalClosed    = totalWins + totalLosses;
  const totalWR        = totalClosed > 0 ? ((totalWins / totalClosed) * 100).toFixed(1) : '--';
  const totalDeployed  = strategyBreakdown.reduce((s, r) => s + (r.deployed_est ?? 0), 0);
  const totalBudgetCap = strategyBreakdown.reduce((s, r) => s + (r.budget ?? 0), 0);

  // Prefer real on-chain data; fall back to estimates from journal
  const displayCash      = onChainCash     ?? Math.max(0, liveBalance - totalDeployed);
  const displayPositions = onChainPositions ?? totalDeployed;
  const deployedPct      = liveBalance > 0 ? Math.round((displayPositions / liveBalance) * 100) : 0;
  const liquidCash       = displayCash;

  const sorted = [...trades].sort((a, b) => b.ts - a.ts);

  return (
    <div className="flex flex-col">
      {/* ── BUDGET OVERVIEW ─────────────────────────────────── */}
      <div className="px-4 py-3 border-b border-terminal-border">
        <div className="flex items-center gap-2 mb-3">
          <span className="text-xs font-mono text-matrix tracking-widest">BUDGET OVERVIEW</span>
        </div>

        {/* ── Fila top: balance real on-chain ───────────── */}
        <div className="grid font-mono text-2xs mb-1 gap-px" style={{ gridTemplateColumns: '1fr 1fr 1fr' }}>
          <div className="flex flex-col gap-0.5">
            <span className="text-3xs text-terminal-muted tracking-widest">TOTAL CAPITAL</span>
            <span className="text-matrix font-bold text-sm">${liveBalance > 0 ? liveBalance.toFixed(2) : '--'}</span>
          </div>
          <div className="flex flex-col gap-0.5">
            <span className="text-3xs text-terminal-muted tracking-widest">EN POSICIONES</span>
            <span className="text-yellow-400 font-bold text-sm">
              {onChainPositions != null ? '$' : '~$'}{displayPositions.toFixed(2)}
            </span>
          </div>
          <div className="flex flex-col gap-0.5">
            <span className="text-3xs text-terminal-muted tracking-widest">CASH LIBRE</span>
            <span className={`font-bold text-sm ${liquidCash > 20 ? 'text-matrix' : 'text-red-accent'}`}>
              {onChainCash != null ? '$' : '~$'}{liquidCash.toFixed(2)}
            </span>
          </div>
        </div>

        {/* utilization bar live balance */}
        <div className="w-full h-1.5 bg-terminal-border rounded mb-3 overflow-hidden">
          <div
            className={`h-1.5 rounded transition-all ${deployedPct > 80 ? 'bg-red-accent' : deployedPct > 50 ? 'bg-yellow-400' : 'bg-matrix'}`}
            style={{ width: `${Math.min(deployedPct, 100)}%` }}
          />
        </div>

        {/* ── Módulos: cap asignado ─────────────────── */}
        <div className="grid font-mono text-3xs mb-1 opacity-70" style={{ gridTemplateColumns: '7rem 1fr 6rem 6rem 6rem' }}>
          <span className="text-terminal-muted">MÓDULO</span>
          <span className="text-terminal-muted">CAP USO</span>
          <span className="text-terminal-muted text-right">CAP $</span>
          <span className="text-terminal-muted text-right">DEPLOYED</span>
          <span className="text-terminal-muted text-right">LIBRE CAP</span>
        </div>
        {strategyBreakdown.filter(r => (r.budget ?? 0) > 0).map(r => {
          const dep   = r.deployed_est ?? 0;
          const bud   = r.budget ?? 0;
          const avail = bud - dep;
          const pct   = bud > 0 ? Math.round((dep / bud) * 100) : 0;
          return (
            <div key={r.name} className="grid font-mono text-3xs items-center mb-0.5"
                 style={{ gridTemplateColumns: '7rem 1fr 6rem 6rem 6rem' }}>
              <span className="text-matrix font-bold">{r.name}</span>
              <div className="flex items-center gap-1 pr-2">
                <div className="flex-1 h-0.5 bg-terminal-border">
                  <div className={`h-0.5 ${pct > 100 ? 'bg-red-accent' : 'bg-matrix-mid'}`}
                       style={{ width: `${Math.min(pct, 100)}%` }} />
                </div>
                <span className={`w-7 text-right ${pct > 100 ? 'text-red-accent' : 'text-terminal-muted'}`}>{pct}%</span>
              </div>
              <span className="text-terminal-muted text-right">${bud.toFixed(2)}</span>
              <span className={`text-right ${dep > 0 ? 'text-yellow-400' : 'text-terminal-muted'}`}>${dep.toFixed(2)}</span>
              <span className={`text-right text-3xs ${avail < 0 ? 'text-red-accent' : 'text-terminal-muted'}`}>${avail.toFixed(2)}</span>
            </div>
          );
        })}
        <div className="grid font-mono text-3xs mt-1 pt-1 border-t border-terminal-border"
             style={{ gridTemplateColumns: '7rem 1fr 6rem 6rem 6rem' }}>
          <span className="text-terminal-muted">CAP TOTAL</span>
          <span />
          <span className="text-terminal-muted text-right">${totalBudgetCap.toFixed(2)}</span>
          <span className="text-yellow-400 text-right">${totalDeployed.toFixed(2)}</span>
          <span className="text-terminal-muted text-right">${(totalBudgetCap - totalDeployed).toFixed(2)}</span>
        </div>
      </div>

      {/* ── PERFORMANCE BREAKDOWN ───────────────────────────── */}
      <div className="px-4 py-2 border-b border-terminal-border">
        <span className="text-xs font-mono text-matrix tracking-widest">PERFORMANCE</span>
      </div>

      {/* Per-strategy rows */}
      <StrategyBreakdown rows={strategyBreakdown} />

      {/* Totals row */}
      {strategyBreakdown.length > 0 && (
        <div
          className="grid font-mono text-3xs px-4 pt-1.5 pb-2 border-t border-terminal-border"
          style={{ gridTemplateColumns: '10rem 12ch 14ch 8ch 10ch 10ch' }}
        >
          <span className="text-gold-accent font-bold tracking-widest">TOTAL</span>
          <span className="text-terminal-muted">──────────</span>
          <span className="text-terminal-muted">
            <span className="text-matrix">{totalWins}W</span>
            {' / '}
            <span className="text-red-accent">{totalLosses}L</span>
          </span>
          <span className="text-matrix-mid">WR {totalWR}%</span>
          <span className={totalPnl >= 0 ? 'text-matrix' : 'text-red-accent'}>
            PnL {totalPnl >= 0 ? '+' : ''}${totalPnl.toFixed(2)}
          </span>
          <span className="text-yellow-400 text-right">[{totalPending} OPEN]</span>
        </div>
      )}

      {/* Trade log toggle */}
      <div className="border-t border-terminal-border px-4 py-1.5">
        <button
          onClick={() => setShowTrades(v => !v)}
          className="text-3xs font-mono text-terminal-muted hover:text-matrix tracking-widest transition-colors"
        >
          {showTrades ? '▼' : '▶'} TRADE LOG ({sorted.length} entries)
        </button>
      </div>

      {showTrades && (
        <div className="overflow-y-auto" style={{ maxHeight: '400px' }}>
          {/* Column headers */}
          <div
            className="grid font-mono text-3xs px-4 py-0.5 border-b border-terminal-border sticky top-0 bg-terminal-bg z-10"
            style={{ gridTemplateColumns: '80px 7rem 1fr 42px 44px 52px' }}
          >
            <span className="text-terminal-muted">DATE</span>
            <span className="text-terminal-muted">STRATEGY</span>
            <span className="text-terminal-muted">MARKET</span>
            <span className="text-terminal-muted text-right">SIZE</span>
            <span className="text-terminal-muted text-right">RESULT</span>
            <span className="text-terminal-muted text-right">PNL</span>
          </div>

          {sorted.map((t, i) => {
            const d = new Date(t.ts * 1000);
            const dateStr = `${(d.getMonth()+1).toString().padStart(2,'0')}/${d.getDate().toString().padStart(2,'0')} ${d.getHours().toString().padStart(2,'0')}:${d.getMinutes().toString().padStart(2,'0')}`;
            const pnlColor = t.pnl >= 0 ? 'text-matrix' : 'text-red-accent';
            const strategy = (t.leader ?? '?').toUpperCase().slice(0, 12);
            return (
              <div
                key={`${t.token_id}-${i}`}
                className="grid font-mono text-3xs px-4 py-0.5 border-b border-terminal-border last:border-0"
                style={{ gridTemplateColumns: '80px 7rem 1fr 42px 44px 52px' }}
              >
                <span className="text-terminal-muted">{dateStr}</span>
                <span className={t.won ? 'text-matrix' : 'text-red-accent'}>{strategy}</span>
                <span className="text-terminal-muted truncate">{(t.title ?? '–').slice(0, 32)}</span>
                <span className="text-terminal-muted text-right">${(t.size_usdc ?? 0).toFixed(1)}</span>
                <span className={`${t.won ? 'text-matrix' : 'text-red-accent'} text-right`}>
                  {t.won ? 'WIN' : 'LOSS'}
                </span>
                <span className={`${pnlColor} text-right`}>
                  {t.pnl >= 0 ? '+' : ''}${t.pnl.toFixed(2)}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ── Wallet Hub tab ────────────────────────────────────────────────────────────

const REAL_LEADERS = [
  { name: 'rank146',  addr: '0x3880...ab7d', wallet: '0x38807741f9f8a18dd257286e7539b3175be5ab7d', winRate: 1.00,  desc: 'Turkish SL + EPL',   signal: 'COPY'  as const },
  { name: 'rank89',   addr: '0x9902...34b3', wallet: '0x9902cc1ffb582e079c902380b655fdc3afb534b3', winRate: 1.00,  desc: 'Champions League',  signal: 'COPY'  as const },
  { name: 'rank97',   addr: '0x5eeb...01b2', wallet: '0x5eeb2911bf927d7ded5fccf150293105ef7e01b2', winRate: 1.00,  desc: 'Serie A + EPL',     signal: 'COPY'  as const },
  { name: 'swisstony',addr: '0x204f...5e14', wallet: '0x204f72f35326db932158cba6adff0b9a1da95e14', winRate: 0.67,  desc: 'Multi-league',      signal: 'WATCH' as const },
  { name: 'rank450',  addr: '0x50e9...5efe', wallet: '0x50e9c0d387c3889eb457d0d0071fcd258e055efe', winRate: 0.958, desc: 'EU lower-leagues',   signal: 'COPY'  as const },
  { name: 'rank435',  addr: '0xrank...435x', wallet: '',                                          winRate: 0.90,  desc: 'NBA + lower-leagues', signal: 'COPY'  as const },
];

type Leader = typeof REAL_LEADERS[0];

function WalletCard({ wallet }: { wallet: Leader }) {
  const signalColor = wallet.signal === 'COPY'
    ? 'text-matrix border-matrix'
    : wallet.signal === 'WATCH'
    ? 'text-matrix-mid border-matrix-mid'
    : 'text-red-accent border-red-accent';

  const profileUrl = wallet.wallet
    ? `https://polymarket.com/profile/${wallet.wallet}`
    : null;

  return (
    <div className="wallet-card p-3 flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <div className="flex flex-col gap-0.5">
          <span className="text-2xs font-mono text-matrix font-bold">{wallet.name}</span>
          <span className="text-3xs font-mono text-terminal-muted">{wallet.addr}</span>
        </div>
        <span className={`text-3xs font-mono font-bold border px-1 py-0.5 ${signalColor}`}>
          {wallet.signal}
        </span>
      </div>

      {/* Win rate bar */}
      <div className="flex items-center gap-2">
        <span className="text-3xs font-mono text-terminal-muted w-12">WIN</span>
        <div className="flex-1 h-1 bg-terminal-border">
          <div
            className="h-full transition-all"
            style={{
              width: `${wallet.winRate * 100}%`,
              background: wallet.winRate > 0.7 ? '#00FF41' : wallet.winRate > 0.55 ? '#00CC33' : '#FF0040',
              boxShadow: `0 0 4px ${wallet.winRate > 0.7 ? '#00FF41' : '#FF0040'}`,
            }}
          />
        </div>
        <span className="text-3xs font-mono text-matrix w-10 text-right">
          {(wallet.winRate * 100).toFixed(0)}%
        </span>
      </div>

      {/* Specialty */}
      <div className="flex items-center justify-between">
        <span className="text-3xs font-mono text-terminal-muted truncate">{wallet.desc}</span>
        {profileUrl && (
          <span className="text-3xs font-mono text-matrix-mid shrink-0 ml-1">
            polymarket.com/profile/{wallet.addr}
          </span>
        )}
      </div>
    </div>
  );
}

function WalletHubTab({ positions }: { positions: Record<string, Position> }) {
  // Build signal feed from open positions
  const posArr = Object.values(positions);
  const signalFeed = posArr.slice(0, 8).map((pos, i) => ({
    id: i,
    market: pos.title,
    leader: pos.leader ?? '0x????...????',
    price: pos.entry_price,
    size: pos.size_usdc,
    ts: pos.ts,
  }));

  return (
    <div className="flex flex-col gap-px bg-terminal-border">
      {/* Header */}
      <div className="bg-terminal-bg px-4 py-3 border-b border-terminal-border">
        <span className="text-sm font-mono text-matrix font-bold tracking-widest glow-text">
          WALLET INTELLIGENCE HUB
        </span>
        <span className="ml-4 text-2xs font-mono text-terminal-muted">
          {REAL_LEADERS.length} leaders tracked
        </span>
      </div>

      {/* Leader wallet grid */}
      <div className="bg-terminal-bg p-3">
        <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-2">
          LEADER WALLETS — ON-CHAIN PERFORMANCE
        </div>
        <div className="grid grid-cols-3 gap-px bg-terminal-border">
          {REAL_LEADERS.map((w, i) => (
            <WalletCard key={i} wallet={w} />
          ))}
        </div>
      </div>

      {/* Signal feed */}
      <div className="bg-terminal-bg p-3">
        <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-2">
          LIVE ON-CHAIN SIGNALS
        </div>
        <div className="flex flex-col gap-0.5">
          {signalFeed.length === 0 ? (
            <div className="text-3xs font-mono text-terminal-muted py-2">
              NO ACTIVE SIGNALS — AWAITING POSITION DATA...
            </div>
          ) : (
            signalFeed.map(sig => (
              <div
                key={sig.id}
                className="grid gap-2 px-3 py-1.5 border border-terminal-border/30 hover:border-matrix/30 transition-colors"
                style={{ gridTemplateColumns: '1fr 120px 80px 60px 70px' }}
              >
                <span className="text-2xs font-mono text-matrix truncate">{sig.market}</span>
                <span className="text-2xs font-mono text-terminal-muted truncate">{sig.leader}</span>
                <span className="text-2xs font-mono text-matrix-mid">${sig.price.toFixed(3)}</span>
                <span className="text-2xs font-mono text-matrix">${sig.size.toFixed(0)}</span>
                <span className="text-3xs font-mono text-terminal-muted">
                  {new Date(sig.ts * 1000).toTimeString().slice(0, 8)}
                </span>
              </div>
            ))
          )}
          {/* Leader reference rows when no live signals */}
          {signalFeed.length === 0 && REAL_LEADERS.map((w, i) => (
            <div
              key={`ref-${i}`}
              className="grid gap-2 px-3 py-1.5 border border-terminal-border/20"
              style={{ gridTemplateColumns: '1fr 160px 80px 70px' }}
            >
              <span className="text-2xs font-mono text-matrix/80 font-bold">{w.name}</span>
              <span className="text-2xs font-mono text-terminal-muted truncate">{w.desc}</span>
              <span className="text-2xs font-mono text-matrix">{(w.winRate * 100).toFixed(0)}% WR</span>
              <span className={`text-3xs font-mono font-bold ${
                w.signal === 'COPY' ? 'text-matrix' : w.signal === 'WATCH' ? 'text-matrix-mid' : 'text-red-accent'
              }`}>
                [{w.signal}]
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── Take-Profit Button (per position) ─────────────────────────────────────────

function TakeProfitButton({ tokenId, title, value }: { tokenId: string; title: string; value: number }) {
  const [status, setStatus] = useState<'idle' | 'confirm' | 'loading' | 'ok' | 'err'>('idle');
  const [msg, setMsg] = useState('');
  const [sellPct, setSellPct] = useState(100);

  const fire = async (orderType: 'FAK' | 'GTC' | 'AUTO') => {
    setStatus('loading');
    setMsg(orderType);
    try {
      const r = await fetch('/engine/api/take-profit', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({
          token_id:    tokenId,
          sell_pct:    sellPct / 100,
          price_floor: 0.90,
          order_type:  orderType,
        }),
      });
      const d = await r.json() as {
        ok: boolean; message?: string; error?: string;
        sell_size?: number; sell_price?: number; order_id?: string; order_type?: string;
      };
      if (d.ok) {
        setStatus('ok');
        const tag = d.order_type ?? orderType;
        setMsg(`${tag} ${d.sell_size}@$${d.sell_price}`);
      } else {
        setStatus('err');
        setMsg((d.error ?? 'Error').slice(0, 40));
      }
    } catch {
      setStatus('err');
      setMsg('Network');
    }
    setTimeout(() => { setStatus('idle'); setMsg(''); }, 6000);
  };

  // Idle: just show [TP] button
  if (status === 'idle') {
    return (
      <button
        onClick={(e) => { e.stopPropagation(); setStatus('confirm'); }}
        title={`Take profit on ${title} (value $${value.toFixed(2)})`}
        className="text-3xs font-mono px-1.5 py-0.5 border border-gold-accent/70 text-gold-accent hover:bg-gold-accent/10 transition-colors tracking-widest"
      >
        TP
      </button>
    );
  }

  // Confirm: show % + [FAK] [GTC] [AUTO] [×]
  if (status === 'confirm') {
    return (
      <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
        <input
          type="number"
          min={10} max={100} step={10}
          value={sellPct}
          onChange={(e) => setSellPct(Math.max(10, Math.min(100, parseInt(e.target.value) || 100)))}
          className="w-10 text-3xs font-mono px-1 py-0.5 bg-terminal-bg border border-gold-accent/70 text-gold-accent text-center"
          title="% of position to sell"
        />
        <span className="text-3xs font-mono text-gold-accent">%</span>
        <button
          onClick={() => fire('FAK')}
          title="FAK: fill now or cancel (no order left in book)"
          className="text-3xs font-mono px-1 py-0.5 border border-cyan-accent/70 text-cyan-accent hover:bg-cyan-accent/10 tracking-widest"
        >
          FAK
        </button>
        <button
          onClick={() => fire('GTC')}
          title="GTC: resting order in book until filled or cancelled"
          className="text-3xs font-mono px-1 py-0.5 border border-gold-accent/70 text-gold-accent hover:bg-gold-accent/10 tracking-widest"
        >
          GTC
        </button>
        <button
          onClick={() => fire('AUTO')}
          title="AUTO: try FAK first, fall back to GTC if no match"
          className="text-3xs font-mono px-1 py-0.5 border border-matrix text-matrix hover:bg-matrix/10 tracking-widest"
        >
          AUTO
        </button>
        <button
          onClick={() => { setStatus('idle'); }}
          className="text-3xs font-mono px-1 py-0.5 border border-terminal-border text-terminal-muted hover:text-red-accent"
        >
          ×
        </button>
      </div>
    );
  }

  // Loading / OK / ERR
  const color = status === 'ok' ? 'text-matrix' : status === 'err' ? 'text-red-accent' : 'text-gold-accent';
  const label = status === 'loading' ? '…' : status === 'ok' ? '✓' : '✗';
  return (
    <span className={`text-3xs font-mono ${color} tracking-widest`} title={msg}>
      [{label}]{msg ? ` ${msg}` : ''}
    </span>
  );
}

// ── Redeem Button ─────────────────────────────────────────────────────────────

function RedeemButton() {
  const [status, setStatus] = useState<'idle' | 'loading' | 'ok' | 'err'>('idle');
  const [msg, setMsg] = useState('');

  const trigger = async () => {
    setStatus('loading');
    try {
      const r = await fetch('/engine/api/redeem', { method: 'POST' });
      const d = await r.json() as { ok: boolean; message?: string; error?: string };
      if (d.ok) { setStatus('ok'); setMsg(d.message ?? 'Scan triggered'); }
      else { setStatus('err'); setMsg(d.error ?? 'Error'); }
    } catch { setStatus('err'); setMsg('Network error'); }
    setTimeout(() => setStatus('idle'), 4000);
  };

  const colors = {
    idle:    { border: '#007722', text: '#00CC44', bg: 'rgba(0,40,10,0.6)' },
    loading: { border: '#005511', text: '#007722', bg: 'rgba(0,20,5,0.6)' },
    ok:      { border: '#00FF88', text: '#00FF88', bg: 'rgba(0,60,20,0.8)' },
    err:     { border: '#FF4444', text: '#FF4444', bg: 'rgba(40,0,0,0.8)' },
  }[status];

  return (
    <div className="flex items-center gap-2 w-full">
      <button
        onClick={trigger}
        disabled={status === 'loading'}
        className="text-2xs font-mono px-2 py-0.5 border tracking-widest uppercase transition-all"
        style={{ borderColor: colors.border, color: colors.text, background: colors.bg, cursor: status === 'loading' ? 'wait' : 'pointer' }}
      >
        {status === 'loading' ? '[SCANNING...]' : '[REDEEM]'}
      </button>
      {msg && <span className="text-3xs font-mono truncate" style={{ color: colors.text }}>{msg}</span>}
      <span className="ml-auto text-3xs font-mono text-terminal-muted">libera fondos al CLOB</span>
    </div>
  );
}

// ── Compact League Bar ────────────────────────────────────────────────────────

function CompactLeagueBar({ xpState, wins, losses }: {
  xpState: { level: number; totalXP: number; title: string };
  wins: number;
  losses: number;
}) {
  const total = wins + losses;
  const winRate = total > 0 ? (wins / total * 100).toFixed(1) : '--';
  const xpPerLevel = 500;
  const progress = Math.min(100, (xpState.totalXP % xpPerLevel) / xpPerLevel * 100);
  const tier = xpState.level >= 15 ? 'LEGEND' : xpState.level >= 10 ? 'ELITE' : xpState.level >= 7 ? 'ADVANCED' : xpState.level >= 4 ? 'SKILLED' : xpState.level >= 2 ? 'RISING' : 'RECRUIT';

  return (
    <div className="bg-terminal-bg px-3 py-2 border-b border-terminal-border shrink-0">
      <div className="flex items-center justify-between mb-1">
        <span className="text-2xs font-mono text-terminal-muted tracking-widest">LEAGUE PROGRESS</span>
        <span className="text-2xs font-mono text-matrix font-bold">{tier}</span>
      </div>
      <div className="flex items-center gap-3 mb-1.5">
        <span className="text-sm font-mono font-bold text-matrix" style={{ textShadow: '0 0 6px #00FF41' }}>LVL {xpState.level}</span>
        <span className="text-xs font-mono text-matrix-mid">{xpState.totalXP.toLocaleString()} XP</span>
        <span className="text-xs font-mono text-matrix">{winRate}% WR</span>
        <span className="text-xs font-mono text-matrix-mid ml-auto">{wins}W/{losses}L</span>
      </div>
      <div className="h-0.5 bg-terminal-border">
        <div
          className="h-full bg-matrix transition-all duration-500"
          style={{ width: `${progress}%`, boxShadow: '0 0 4px #00FF41' }}
        />
      </div>
    </div>
  );
}

// ── Gamification Strip ────────────────────────────────────────────────────────

function GamificationStrip({ heartbeat, xpState }: { heartbeat: Heartbeat | null; xpState: { level: number; totalXP: number; title: string } }) {
  const streak = heartbeat?.kill_streak ?? 0;
  const dailyPnl = heartbeat?.daily_pnl ?? 0;
  const dailyGoal = heartbeat?.daily_goal ?? 5;
  const goalPct = Math.min(100, Math.max(0, (dailyPnl / dailyGoal) * 100));
  const streakColor = streak >= 5 ? '#FF0040' : streak >= 3 ? '#00FF88' : '#00FF41';

  return (
    <div className="flex items-center gap-3 px-3 py-2 border-b border-terminal-border bg-terminal-bg shrink-0">
      {/* Kill streak */}
      <div className="flex items-center gap-1.5">
        <span className="text-3xs font-mono text-terminal-muted uppercase tracking-widest">STREAK</span>
        <span className="text-sm font-mono font-bold" style={{ color: streakColor }}>{streak}x</span>
      </div>
      <span className="text-terminal-border">|</span>
      {/* Daily goal */}
      <div className="flex items-center gap-2 flex-1">
        <span className="text-3xs font-mono text-terminal-muted uppercase tracking-widest whitespace-nowrap">DAILY</span>
        <div className="flex-1 h-1.5 bg-terminal-border rounded-none">
          <div className="h-full bg-matrix transition-all duration-500" style={{ width: `${goalPct}%` }} />
        </div>
        <span className={`text-2xs font-mono font-bold ${dailyPnl >= 0 ? 'text-matrix' : 'text-red-accent'}`}>
          {dailyPnl >= 0 ? '+' : ''}${dailyPnl.toFixed(2)}
        </span>
        <span className="text-3xs font-mono text-terminal-muted">/ ${dailyGoal.toFixed(0)}</span>
      </div>
      <span className="text-terminal-border">|</span>
      {/* XP */}
      <div className="flex items-center gap-1.5">
        <span className="text-3xs font-mono text-terminal-muted">LVL</span>
        <span className="text-2xs font-mono font-bold text-gold-accent">{xpState.level}</span>
        <span className="text-3xs font-mono text-terminal-muted">{xpState.totalXP.toLocaleString()} XP</span>
      </div>
    </div>
  );
}

// ── Main Dashboard ────────────────────────────────────────────────────────────

export default function Dashboard() {
  const { wsStatus, heartbeat, execLogs, positions, btcHistory, redeemerState, redeemHistory } = useGengarWS();
  const { trades, stats, balanceHistory, loading: journalLoading, adjustWithLiveBalance, strategyBreakdown, projections, capitalSummary } = useJournalStats();
  const engineLogs = useEngineLogs(3000);
  const { xpState, addXP } = useXPState();

  const [activeTab, setActiveTab] = useState<TabId>('TERMINAL');
  const [musicAnalyser, setMusicAnalyser] = useState<AnalyserNode | null>(null);
  const [musicPlaying, setMusicPlaying]   = useState(false);
  const [tradeFlash, setTradeFlash]       = useState<'win' | 'loss' | null>(null);
  const [winGlitch, setWinGlitch]         = useState(false);
  const [mouseX, setMouseX] = useState(0);
  const [mouseY, setMouseY] = useState(0);
  const [winCount, setWinCount]           = useState(0);
  const [tradeThesis, setTradeThesis]     = useState<{ short: string; thesis: string } | null>(null);
  const [realBalance, setRealBalance]     = useState<number | undefined>(undefined);
  const [onChainCash, setOnChainCash]     = useState<number | undefined>(undefined);
  const [onChainPositions, setOnChainPositions] = useState<number | undefined>(undefined);
  const [masterPeriod, setMasterPeriod]   = useState<Period>('DAILY');

  // Fetch on-chain wallet value every 60s — source of truth
  useEffect(() => {
    const doFetch = async () => {
      try {
        const r = await fetch('/api/wallet-value');
        if (!r.ok) return;
        const d = await r.json() as {
          value: number; total: number;
          cash: number; positions_value: number;
        };
        if (d.total > 0) setRealBalance(d.total);
        if (d.cash >= 0)            setOnChainCash(d.cash);
        if (d.positions_value >= 0) setOnChainPositions(d.positions_value);
      } catch { /* ignore */ }
    };
    doFetch();
    const id = setInterval(doFetch, 60_000);
    return () => clearInterval(id);
  }, []);

  // Sync live balance
  useEffect(() => {
    if (heartbeat?.balance != null) {
      adjustWithLiveBalance(heartbeat.balance);
    }
  }, [heartbeat?.balance, adjustWithLiveBalance]);

  // Seed XP from journal history on first load (one-time)
  const xpSeededRef = useRef(false);
  useEffect(() => {
    if (xpSeededRef.current || journalLoading || trades.length === 0) return;
    xpSeededRef.current = true;
    // Compute XP earned from all historical trades
    let historicalXP = 0;
    for (const t of trades) {
      if (t.won) {
        historicalXP += 35; // WIN
        if (t.pnl > 5) historicalXP += 15; // BIG_WIN bonus
        if (t.entry_price < 0.40) historicalXP += 65; // UNDERDOG bonus
      } else {
        historicalXP += 5; // participated
      }
    }
    // Only set if current XP is lower (don't reset if user already has more)
    const currentXP = loadXP();
    if (historicalXP > currentXP.xp) {
      addXP(historicalXP - currentXP.xp);
    }
  }, [trades, journalLoading, addXP]);

  // Award XP on new winning trades + persist to localStorage + server
  const lastLogIdRef = useRef<number>(-1);
  useEffect(() => {
    if (execLogs.length === 0) return;
    const last = execLogs[execLogs.length - 1];
    if (last.id === lastLogIdRef.current) return;
    lastLogIdRef.current = last.id;

    const action = (last.action_type ?? '').toUpperCase();
    let earned = 0;
    if (action.includes('WIN')) {
      addXP(35);
      earned = 35;
    } else if (action.includes('COPY') || action.includes('AUTO_BTC')) {
      addXP(10);
      earned = 10;
    }

    // Persist XP state to localStorage via xpPersistence
    if (earned > 0) {
      try {
        const stored = loadXP();
        const updated = { ...stored, xp: stored.xp + earned };
        saveXP(updated);
        // Fire-and-forget server sync
        syncXPToServer(updated).catch(() => {/* ignore */});
      } catch {/* ignore */}
    }
  }, [execLogs, addXP]);

  // Trade flash for MusicVisualizer + WinGlitch + thesis
  const lastFlashIdRef = useRef<number>(-1);
  useEffect(() => {
    if (execLogs.length === 0) return;
    const last = execLogs[execLogs.length - 1];
    if (last.id === lastFlashIdRef.current) return;
    lastFlashIdRef.current = last.id;
    const action = (last.action_type ?? '').toUpperCase();
    const isWin  = action.includes('WIN');
    const isLoss = action.includes('LOSS');
    const isCopy = action.includes('COPY') || action.includes('AUTO_BTC') || action.includes('HAUNTER') || action.includes('LAT_ARB');
    const type   = isWin ? 'win' : isLoss ? 'loss' : isCopy ? 'win' : null;
    if (type) {
      setTradeFlash(type);
      setTimeout(() => setTradeFlash(null), 1000);
    }
    if (isWin) {
      setWinCount(c => c + 1);
      setWinGlitch(true);
      // NOTE: the overlay stays visible until the user clicks (or presses
      // Esc/Space/Enter). Dismissal is owned by the overlay's internal state,
      // so we only pulse `winGlitch` true once here and clear it so the next
      // win can re-trigger the hero animation.
      setTimeout(() => setWinGlitch(false), 200);
    }
    // Set pre-recorded thesis
    const thesisKey = classifyTrade(action, last.market_name ?? '');
    const thesis = TRADE_THESES[thesisKey] ?? TRADE_THESES['COPY_SPORTS'];
    setTradeThesis(thesis);
    setTimeout(() => setTradeThesis(null), 8000);
  }, [execLogs]);

  // Keyboard shortcuts for tab navigation
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'F1') { e.preventDefault(); setActiveTab('TERMINAL'); }
      if (e.key === 'F2') { e.preventDefault(); setActiveTab('ANALYTICS'); }
      if (e.key === 'F3') { e.preventDefault(); setActiveTab('LEAGUE'); }
      if (e.key === 'F4') { e.preventDefault(); setActiveTab('WALLET_HUB'); }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, []);

  const killStreak = heartbeat?.kill_streak ?? 0;
  // Prefer on-chain wallet value (/api/wallet-value) — source of truth.
  // Fallback to heartbeat balance, then last balance_history point.
  const lastHistBalance = balanceHistory.length > 0 ? balanceHistory[balanceHistory.length - 1].balance : null;
  const liveBalance =
    (realBalance && realBalance > 0) ? realBalance :
    (heartbeat?.balance && heartbeat.balance > 0) ? heartbeat.balance :
    (lastHistBalance && lastHistBalance > 0) ? lastHistBalance :
    null;
  const btcPrice = btcHistory.length > 0 ? btcHistory[btcHistory.length - 1].price : null;

  // Volatility factor for SpatialWarpGrid
  const volatilityFactor = useMemo(() => {
    if (btcHistory.length < 5) return 0.3;
    const prices = btcHistory.map(p => p.price);
    const m = prices.reduce((a, b) => a + b, 0) / prices.length;
    const std = Math.sqrt(prices.reduce((a, p) => a + (p - m) ** 2, 0) / prices.length);
    return Math.min(1, Math.max(0.1, (std / (m || 1)) * 50));
  }, [btcHistory]);

  // Compute Kelly fraction
  const { currentKelly, currentWR } = useMemo(() => {
    const wins = trades.filter(t => t.won);
    const losses = trades.filter(t => !t.won);
    const p = trades.length > 0 ? wins.length / trades.length : 0;
    const q = 1 - p;
    const avgWin = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 0;
    const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 1;
    const b = avgLoss > 0 ? avgWin / avgLoss : 1;
    const kelly = Math.max(0, Math.min(1, (b * p - q) / b));
    return { currentKelly: kelly, currentWR: p };
  }, [trades]);

  // ── Gamification pipeline ─────────────────────────────────────────────
  // Convert the context's `recentlyUnlocked` achievements into the Xbox toast
  // shape. The Xbox component treats each new entry as a toast to show, so we
  // accumulate a monotonically growing list keyed by unlock timestamp.
  const gami = useGamification();
  const xboxAchievements: XboxAchievement[] = useMemo(() => {
    const rarityMap: Record<GamiAchievement['rarity'], XboxAchievement['rarity']> = {
      common:    'COMMON',
      rare:      'RARE',
      epic:      'EPIC',
      legendary: 'LEGENDARY',
    };
    const xpMap: Record<GamiAchievement['rarity'], number> = {
      common: 50, rare: 125, epic: 300, legendary: 750,
    };
    // Reverse so oldest unlock fires first in the toast stream
    return [...gami.recentlyUnlocked].reverse().map((a) => ({
      id: `${a.id}-${a.unlockedAt ?? 0}`,
      title: a.title,
      description: a.description,
      icon: a.icon,
      rarity: rarityMap[a.rarity],
      xp: xpMap[a.rarity],
    }));
  }, [gami.recentlyUnlocked]);

  const totalPnl = stats?.total_pnl ?? 0;
  const totalWins = trades.filter(t => t.won).length;
  const totalLosses = trades.filter(t => !t.won).length;

  // Live log = engine file logs (real signals) + WS events on top
  const allLogs = useMemo(() => {
    // Merge engine logs + WS events, dedup by id, sort by timestamp
    const merged = [...engineLogs, ...execLogs];
    merged.sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime());
    return merged.slice(-50);
  }, [engineLogs, execLogs]);

  // ExecutionRadar: live logs + recent journal entries as historical baseline
  const radarLogs = useMemo(() => {
    const journalAsLogs = [...trades]
      .sort((a, b) => b.ts - a.ts)
      .slice(0, 20)
      .map((t, i) => ({
        id: -(9000000 + i),
        action_type: t.won ? 'WIN' : 'LOSS',
        pnl_usdc: t.pnl,
        market_name: (t.title || t.leader || '').slice(0, 30),
        severity: (t.won ? 'success' : 'error') as 'success' | 'error',
        message: `${t.leader || ''} | entry $${t.entry_price?.toFixed(3)} → $${t.exit_price?.toFixed(3)}`,
        timestamp: new Date(t.ts * 1000).toISOString(),
      }));
    // Live logs take precedence (newest at end), journal fills the rest
    const live = execLogs.filter(l => l.id > 0);
    const combined = [...journalAsLogs.reverse(), ...live];
    return combined.slice(-30);
  }, [execLogs, trades]);

  return (
    <div className="scanlines crt-vignette flex flex-col min-h-screen md:h-screen md:overflow-hidden overflow-x-hidden bg-terminal-bg w-full max-w-full">

      {/* Fixed background layers */}
      <DigitalRain opacity={0.18} intensity={0.4 + volatilityFactor * 0.4} />
      <SpatialWarpGrid volatilityFactor={volatilityFactor} />
      <MouseGlow />

      {/* All content z-index 10+ */}
      <div className="dashboard-content flex flex-col md:h-full md:overflow-hidden">

        {/* Header */}
        <AsciiHeader heartbeat={heartbeat} wsStatus={wsStatus} realBalance={realBalance} xpState={xpState} />

        {/* XP Bar + Tab Nav + Controls — wraps on mobile */}
        <div className="shrink-0 flex items-center flex-wrap gap-y-1 justify-between gap-x-2 px-2 sm:px-3 py-1 border-b border-terminal-border bg-terminal-bg">
          <div className="order-2 sm:order-1 w-full sm:w-auto sm:flex-shrink">
            <XPBar
              xpState={xpState}
              onLevelUp={(lvl) => console.log(`LEVEL UP [>] ${lvl}`)}
            />
          </div>
          <div className="order-1 sm:order-2 flex items-center gap-2 min-w-0 flex-1 sm:flex-initial">
            <TabNav activeTab={activeTab} onTab={setActiveTab} />
            <MuteButton />
          </div>
        </div>

        {/* TERMINAL: desktop grid → mobile single-column scroll */}
        {activeTab === 'TERMINAL' && (
          <div
            className="flex-1 min-h-0 grid gap-px overflow-y-auto md:overflow-hidden grid-cols-1 md:[grid-template-columns:30%_40%_30%] md:[grid-template-rows:1fr]"
            style={{ background: 'rgba(0,255,65,0.04)' }}
          >

            {/* LEFT: Portfolio → Open Positions (flex) → Achievements (fixed bottom) */}
            <div className="flex flex-col gap-px bg-terminal-border md:overflow-hidden md:h-full">
              <div className="bg-terminal-bg overflow-hidden shrink-0" style={{ height: '120px' }}>
                <PortfolioChart balanceHistory={balanceHistory} trades={trades} liveBalance={liveBalance} />
              </div>
              <div className="bg-terminal-bg shrink-0 px-2 py-1 flex items-center gap-2 border-b border-terminal-border">
                <RedeemButton />
              </div>
              <div className="bg-terminal-bg overflow-hidden flex-1 min-h-0">
                <OpenPositionsEnhanced positions={positions} trades={trades} />
              </div>
              {redeemerState && redeemerState.winners_count > 0 && (
                <div className="bg-terminal-bg shrink-0 border-t border-terminal-border flex flex-col" style={{ maxHeight: '140px' }}>
                  <RedemptionPanel state={redeemerState} history={redeemHistory} />
                </div>
              )}
              <div className="bg-terminal-bg overflow-hidden shrink-0" style={{ height: '200px' }}>
                <AchievementsPanel heartbeat={heartbeat} trades={trades} />
              </div>
            </div>

            {/* CENTER: Signal Cascade → Risk Radar + Bayesian P → Live Logs (flex) */}
            <div className="flex flex-col gap-px md:overflow-hidden md:h-full" style={{ background: 'rgba(0,255,65,0.03)' }}>
              <div className="bg-terminal-bg overflow-hidden shrink-0" style={{ height: '55px' }}>
                <CascadeVisualizer analyser={musicAnalyser} playing={musicPlaying} tradeFlash={tradeFlash} />
              </div>
              <div className="grid grid-cols-2 gap-px shrink-0" style={{ height: '130px', maxHeight: '130px', background: 'rgba(0,255,65,0.03)' }}>
                <div className="overflow-hidden" style={{ height: '130px', maxHeight: '130px', background: 'rgba(0,0,0,0.7)' }}>
                  <RiskMonitor trades={trades} heartbeat={heartbeat} />
                </div>
                <div className="overflow-hidden" style={{ height: '130px', maxHeight: '130px', background: 'rgba(0,0,0,0.7)' }}>
                  <BayesGauge trades={trades} heartbeat={heartbeat} />
                </div>
              </div>
              <div className="bg-terminal-bg overflow-hidden flex-1 min-h-0">
                <LiveLog logs={allLogs} />
              </div>
              {tradeThesis && (
                <div className="bg-terminal-bg px-3 py-2 border-t border-matrix/30 shrink-0">
                  <div className="text-3xs font-mono text-matrix-mid tracking-widest uppercase mb-0.5">
                    [{tradeThesis.short}] STRATEGY THESIS
                  </div>
                  <div className="text-2xs font-mono text-matrix/80 leading-relaxed">
                    {tradeThesis.thesis}
                  </div>
                </div>
              )}
            </div>

            {/* RIGHT: GamificationStrip → CompactLeagueBar → Session Stats → Signal Flow + Execution Radar → Gamification */}
            <div className="flex flex-col gap-px bg-terminal-border md:overflow-hidden md:h-full">
              <div className="bg-terminal-bg overflow-hidden shrink-0">
                <GamificationStrip heartbeat={heartbeat} xpState={xpState} />
              </div>
              <div className="bg-terminal-bg overflow-hidden shrink-0">
                <CompactLeagueBar xpState={xpState} wins={totalWins} losses={totalLosses} />
              </div>
              <div className="bg-terminal-bg overflow-hidden shrink-0">
                <SessionStats heartbeat={heartbeat} logs={allLogs} trades={trades} strategyBreakdown={strategyBreakdown} />
              </div>
              <div className="grid grid-cols-2 gap-px bg-terminal-border shrink-0" style={{ height: '160px' }}>
                <div className="bg-terminal-bg overflow-hidden relative">
                  <div className="flex flex-col h-full bg-terminal-bg">
                    <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
                      <span className="text-2xs font-mono text-matrix-mid tracking-widest uppercase">SIGNAL FLOW</span>
                      <span className="ml-auto text-3xs font-mono text-terminal-muted">{execLogs.length}</span>
                    </div>
                    <div className="flex-1 relative overflow-hidden">
                      <SignalParticles execLogs={execLogs} playing={musicPlaying} />
                    </div>
                  </div>
                </div>
                <div className="bg-terminal-bg overflow-hidden">
                  <ExecutionRadar logs={radarLogs} killStreak={killStreak} />
                </div>
              </div>
              <div className="bg-terminal-bg overflow-hidden flex-1 min-h-0">
                <GamificationPanel heartbeat={heartbeat} trades={trades} loading={journalLoading} />
              </div>
            </div>
          </div>
        )}

        {/* Other tabs: scrollable */}
        {activeTab !== 'TERMINAL' && (
          <div className="flex-1 overflow-y-auto overflow-x-hidden">

            {/* ── TAB 2: ANALYTICS ── */}
            {activeTab === 'ANALYTICS' && (
              <div className="flex flex-col gap-px bg-terminal-border">

                {/* Master Control Period — prominent center */}
                <div className="bg-terminal-bg border-b border-terminal-border">
                  <MasterControlPeriod period={masterPeriod} onPeriodChange={setMasterPeriod} />
                </div>

                {/* Strategy panel: AgentCards + BayesGauge side by side */}
                <div className="grid grid-cols-2 gap-px bg-terminal-border" style={{ height: '320px' }}>
                  <div className="bg-terminal-bg overflow-hidden">
                    <AgentCards logs={allLogs} />
                  </div>
                  <div className="bg-terminal-bg overflow-hidden">
                    <BayesGauge trades={trades} heartbeat={heartbeat} />
                  </div>
                </div>

                {/* Projections */}
                <div className="bg-terminal-bg" style={{ minHeight: '380px' }}>
                  <ProjectionsTab
                    trades={trades}
                    currentWR={currentWR}
                    currentKelly={currentKelly}
                    projections={projections ?? undefined}
                    period={masterPeriod}
                  />
                </div>

                {/* Volatility Surface */}
                <div className="bg-terminal-bg overflow-hidden" style={{ height: '320px' }}>
                  <VolatilitySurface trades={trades} />
                </div>

                {/* Capital Breakdown — deposits vs trading PnL */}
                {capitalSummary && (
                  <div className="bg-terminal-bg px-4 py-3 border-b border-terminal-border">
                    <div className="text-[10px] text-terminal-dim font-mono mb-2 tracking-widest">CAPITAL BREAKDOWN</div>
                    {/* Main grid: 5 cells */}
                    <div className="grid grid-cols-5 gap-px bg-terminal-border mb-2">
                      {/* Capital inicial */}
                      <div className="bg-terminal-bg px-3 py-2">
                        <div className="text-[9px] text-terminal-dim font-mono tracking-widest mb-1">CAPITAL INICIAL</div>
                        <div className="text-sm font-mono font-bold text-terminal-text">${capitalSummary.initial_capital.toFixed(2)}</div>
                      </div>
                      {/* Depósitos */}
                      <div className="bg-terminal-bg px-3 py-2">
                        <div className="text-[9px] text-terminal-dim font-mono tracking-widest mb-1">DEPÓSITOS ({capitalSummary.deposits.length})</div>
                        <div className="text-sm font-mono font-bold text-terminal-text">+${capitalSummary.total_deposited.toFixed(2)}</div>
                        <div className="text-[9px] text-terminal-dim font-mono mt-0.5">
                          {capitalSummary.deposits.map((d, i) => (
                            <span key={i} className="block">{d.date}: +${d.amount.toFixed(2)}</span>
                          ))}
                        </div>
                      </div>
                      {/* Total invertido */}
                      <div className="bg-terminal-bg px-3 py-2">
                        <div className="text-[9px] text-terminal-dim font-mono tracking-widest mb-1">TOTAL INVERTIDO</div>
                        <div className="text-sm font-mono font-bold text-terminal-text">${capitalSummary.total_invested.toFixed(2)}</div>
                        <div className="text-[9px] text-terminal-dim font-mono mt-0.5">inicial + depósitos</div>
                      </div>
                      {/* PnL Trading (journals) */}
                      <div className="bg-terminal-bg px-3 py-2">
                        <div className="text-[9px] text-terminal-dim font-mono tracking-widest mb-1">PNL TRADING</div>
                        <div className={`text-sm font-mono font-bold ${capitalSummary.trading_pnl >= 0 ? 'text-matrix' : 'text-red-400'}`}>
                          {capitalSummary.trading_pnl >= 0 ? '+' : ''}{capitalSummary.trading_pnl.toFixed(2)}
                        </div>
                        <div className="text-[9px] text-terminal-dim font-mono mt-0.5">ganado por trades</div>
                      </div>
                      {/* PnL Real (balance vs invested) */}
                      {(() => {
                        const lb = heartbeat?.balance ?? 0;
                        const realNet = lb > 0 ? lb - capitalSummary.total_invested : null;
                        const realPct = realNet !== null && capitalSummary.total_invested > 0
                          ? (realNet / capitalSummary.total_invested) * 100 : null;
                        return (
                          <div className="bg-terminal-bg px-3 py-2">
                            <div className="text-[9px] text-terminal-dim font-mono tracking-widest mb-1">PNL REAL DE CAPITAL</div>
                            <div className={`text-sm font-mono font-bold ${realNet !== null && realNet >= 0 ? 'text-matrix' : 'text-red-400'}`}>
                              {lb > 0 ? `${realNet! >= 0 ? '+' : ''}${realNet!.toFixed(2)}` : '--'}
                            </div>
                            <div className="text-[9px] text-terminal-dim font-mono mt-0.5">
                              {realPct !== null ? `${realPct >= 0 ? '+' : ''}${realPct.toFixed(1)}% ROI` : 'esperando balance'}
                            </div>
                          </div>
                        );
                      })()}
                    </div>
                    {/* Note explaining discrepancy */}
                    <div className="text-[9px] text-terminal-dim font-mono">
                      <span className="text-yellow-400">⚠</span> PnL Trading = suma de trades cerrados en journals |
                      PnL Real = balance CLOB actual − capital total invertido
                    </div>
                  </div>
                )}

                {/* Global Trade Breakdown — all strategies, all numbers */}
                <div className="bg-terminal-bg">
                  <GlobalTradeBreakdown
                    trades={trades}
                    strategyBreakdown={strategyBreakdown}
                    liveBalance={liveBalance ?? heartbeat?.balance ?? 0}
                    onChainCash={onChainCash}
                    onChainPositions={onChainPositions}
                  />
                </div>
              </div>
            )}

            {/* ── TAB 3: LEAGUE ── */}
            {activeTab === 'LEAGUE' && (
              <div className="flex flex-col gap-px bg-terminal-border min-h-full">

                {/* XP counter — huge */}
                <div className="bg-terminal-bg px-4 py-4 border-b border-terminal-border">
                  <div className="flex items-baseline gap-4">
                    <span
                      className="font-mono font-bold glow-text"
                      style={{ fontSize: '4rem', lineHeight: 1, color: '#00FF41' }}
                    >
                      {xpState.totalXP.toLocaleString()}
                    </span>
                    <span className="text-2xs font-mono text-matrix-mid tracking-widest">XP</span>
                    <span className="text-base font-mono text-matrix-mid ml-2">
                      LVL {xpState.level}
                    </span>
                    <span className="text-sm font-mono text-terminal-muted ml-2">
                      {xpState.title}
                    </span>
                  </div>
                  <div className="mt-2">
                    <XPBar
                      xpState={xpState}
                      onLevelUp={(lvl) => console.log(`LEVEL UP [>] ${lvl}`)}
                    />
                  </div>
                </div>

                {/* League Display + Gamification side by side */}
                <div className="grid grid-cols-12 gap-px bg-terminal-border" style={{ minHeight: '600px' }}>
                  <div className="col-span-5 bg-terminal-bg overflow-y-auto">
                    <LeagueDisplay
                      totalXP={xpState.totalXP}
                      wins={totalWins}
                      losses={totalLosses}
                      totalPnl={totalPnl}
                      winRate={currentWR}
                    />
                  </div>
                  <div className="col-span-7 bg-terminal-bg overflow-y-auto">
                    <GamificationPanel
                      heartbeat={heartbeat}
                      trades={trades}
                      loading={journalLoading}
                    />
                  </div>
                </div>

                {/* Quant widgets row — Signal Heatmap only */}
                <div className="grid grid-cols-1 gap-px bg-terminal-border" style={{ height: '260px' }}>
                  <div className="bg-terminal-bg overflow-hidden">
                    <SignalHeatmap trades={trades} />
                  </div>
                </div>
              </div>
            )}

            {/* ── TAB 4: WALLET HUB ── */}
            {activeTab === 'WALLET_HUB' && (
              <WalletHubTab positions={positions} />
            )}

          </div>
        )}

        {/* Music Player — pinned above ticker */}
        <MusicPlayer
          tracks={TRACKS}
          onAnalyserReady={setMusicAnalyser}
          onPlayingChange={setMusicPlaying}
        />

        {/* Ticker tape pinned to bottom */}
        <QuantTicker
          heartbeat={heartbeat}
          btcPrice={btcPrice}
          trades={trades}
        />

      </div>

      {/* Achievement Toast (corner overlay, above everything) */}
      <AchievementToastXbox achievements={xboxAchievements} />

      {/* WIN full-screen glitch overlay — persists until user clicks / Esc / Space / Enter */}
      <WinGlitchOverlay
        active={winGlitch}
        winCount={winCount}
        onDismiss={() => setWinGlitch(false)}
      />

    </div>
  );
}
