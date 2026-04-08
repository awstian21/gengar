'use client';

import { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import { useGengarWS, type Position, type Heartbeat } from '@/hooks/useGengarWS';
import { useJournalStats } from '@/hooks/useJournalStats';
import { useXPState } from '@/components/XPBar';
import { usePolyPositions } from '@/hooks/usePolyPositions';

// Background layers
import DigitalRain from '@/components/DigitalRain';
import SpatialWarpGrid from '@/components/SpatialWarpGrid';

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
import { GamificationPanel } from '@/components/GamificationPanel';

// Overlays
import AchievementToastXbox, { Achievement as XboxAchievement } from '@/components/AchievementToastXbox';
import MouseGlow from '@/components/MouseGlow';
import MusicPlayer from '@/components/MusicPlayer';
import MusicVisualizer from '@/components/MusicVisualizer';

// ── Tracks ────────────────────────────────────────────────────────────────────
const TRACKS = [
  { title: 'Neon Ledger Blade',       url: '/music/Neon Ledger Blade.mp3' },
  { title: 'Neon Ledger Blade (1)',    url: '/music/Neon Ledger Blade (1).mp3' },
  { title: 'Neon Ledger Blade (2)',    url: '/music/Neon Ledger Blade (2).mp3' },
  { title: 'Ghost in the Green Code', url: '/music/Ghost in the Green Code.mp3' },
  { title: 'Ghost in the Green Code (1)', url: '/music/Ghost in the Green Code (1).mp3' },
];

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
    <div className="tab-nav shrink-0">
      {TABS.map(tab => (
        <button
          key={tab.id}
          className={`tab-nav-item ${activeTab === tab.id ? 'active' : ''}`}
          onClick={() => onTab(tab.id)}
        >
          {tab.label}
          <span className="tab-key-hint">[{tab.key}]</span>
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

function MasterControlPeriod() {
  const [period, setPeriod] = useState<Period>('DAILY');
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
            onClick={() => setPeriod(p)}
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

function OpenPositionsEnhanced({ positions: wsPositions }: { positions: Record<string, Position> }) {
  const { positions, loading, lastUpdated, totalValue, totalPnl, redeemableValue } = usePolyPositions(30_000);

  // Merge: on-chain positions take priority, add any ws-only positions not yet on-chain
  const displayPositions = positions.length > 0 ? positions : Object.values(wsPositions).map(p => ({
    tokenId: p.token_id,
    title: p.title,
    size: p.size_usdc / (p.entry_price || 1),
    avgPrice: p.entry_price,
    curPrice: p.entry_price,
    value: p.size_usdc,
    cost: p.size_usdc,
    pnl: 0,
    pnlPct: 0,
    redeemable: false,
    resolved: false,
  }));

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">{'[>]'}</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">OPEN POSITIONS</span>
        <span className="ml-auto flex items-center gap-3">
          {redeemableValue > 0 && (
            <span className="text-2xs font-mono text-gold-accent glow-gold">
              REDEEM: +${redeemableValue.toFixed(2)}
            </span>
          )}
          <span className={`text-2xs font-mono font-bold ${totalPnl >= 0 ? 'text-matrix' : 'text-red-accent'}`}>
            P&L: {totalPnl >= 0 ? '+' : ''}${totalPnl.toFixed(2)}
          </span>
          <span className="text-2xs font-mono text-matrix-mid">
            VAL: ${totalValue.toFixed(2)}
          </span>
          <span className="text-2xs font-mono text-terminal-muted">
            {displayPositions.length} OPEN
          </span>
        </span>
      </div>

      {loading && displayPositions.length === 0 ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted flex-1">
          <span className="text-2xs font-mono tracking-widest animate-pulse">FETCHING CHAIN DATA...</span>
        </div>
      ) : displayPositions.length === 0 ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted flex-1">
          <span className="text-2xs font-mono tracking-widest">NO OPEN POSITIONS</span>
        </div>
      ) : (
        <div className="overflow-y-auto flex-1">
          {/* Column headers */}
          <div className="grid items-center px-3 py-1 border-b border-terminal-border"
               style={{ gridTemplateColumns: '1fr 52px 52px 52px 60px 52px' }}>
            {['MARKET', 'ENTRY', 'CUR', 'SIZE', 'VALUE', 'P&L'].map(h => (
              <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase text-right first:text-left">{h}</span>
            ))}
          </div>
          {displayPositions.map(pos => {
            const pnlColor = pos.pnl >= 0 ? 'text-matrix' : 'text-red-accent';
            const curColor = pos.curPrice >= pos.avgPrice ? 'text-matrix' : 'text-red-accent';
            return (
              <div
                key={pos.tokenId}
                className="grid items-center px-3 py-1 border-b border-terminal-border/40 last:border-0 hover:bg-matrix/5 transition-colors"
                style={{ gridTemplateColumns: '1fr 52px 52px 52px 60px 52px' }}
              >
                <span className="text-2xs font-mono text-matrix truncate pr-1" title={pos.title}>
                  {pos.title.length > 28 ? pos.title.slice(0, 27) + '…' : pos.title}
                </span>
                <span className="text-2xs font-mono text-terminal-muted text-right">
                  ${pos.avgPrice.toFixed(3)}
                </span>
                <span className={`text-2xs font-mono text-right font-bold ${curColor}`}>
                  ${pos.curPrice.toFixed(3)}
                </span>
                <span className="text-2xs font-mono text-matrix-mid text-right">
                  {pos.size.toFixed(1)}
                </span>
                <span className="text-2xs font-mono text-matrix text-right">
                  ${pos.value.toFixed(2)}
                </span>
                <span className={`text-2xs font-mono text-right font-bold ${pnlColor}`}>
                  {pos.pnl >= 0 ? '+' : ''}{pos.pnl.toFixed(2)}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {/* Footer: last updated */}
      {lastUpdated && (
        <div className="px-3 py-0.5 border-t border-terminal-border shrink-0">
          <span className="text-3xs font-mono text-terminal-muted">
            CHAIN SYNC: {lastUpdated.toTimeString().slice(0, 8)} · AUTO-REFRESH 30s
          </span>
        </div>
      )}
    </div>
  );
}

// ── Strategy Cards (Analytics tab) ───────────────────────────────────────────

const STRATEGY_NAMES = [
  'MOMENTUM SCALPER',
  'KELLY OPTIMIZER',
  'BAYES SIGNAL',
  'LEADER COPIER',
  'VOLATILITY ARB',
  'TREND FOLLOWER',
];

function StrategyCards() {
  const [deployed, setDeployed] = useState<Set<number>>(new Set());

  return (
    <div className="grid grid-cols-3 gap-px bg-terminal-border">
      {STRATEGY_NAMES.map((name, i) => (
        <div key={i} className="strategy-card bg-terminal-bg p-3 flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
              STRATEGY {i + 1}
            </span>
            <span className={`text-3xs font-mono ${deployed.has(i) ? 'text-matrix' : 'text-terminal-muted'}`}>
              {deployed.has(i) ? '[ACTIVE]' : '[STANDBY]'}
            </span>
          </div>
          <span className="text-2xs font-mono text-matrix font-bold tracking-wide">{name}</span>
          <div className="flex items-center gap-2 mt-auto">
            <div className="flex-1 h-0.5 bg-terminal-border">
              <div
                className="h-full bg-matrix"
                style={{ width: `${20 + i * 12}%`, opacity: deployed.has(i) ? 1 : 0.4 }}
              />
            </div>
            <span className="text-3xs font-mono text-terminal-muted">{20 + i * 12}%</span>
          </div>
          <button
            onClick={() => {
              console.log(`[GENGAR] DEPLOY STRATEGY: ${name}`);
              setDeployed(prev => {
                const next = new Set(prev);
                if (next.has(i)) next.delete(i);
                else next.add(i);
                return next;
              });
            }}
            className={`text-3xs font-mono py-1 px-2 border transition-all ${
              deployed.has(i)
                ? 'border-red-accent text-red-accent hover:bg-red-accent/10'
                : 'border-matrix-mid text-matrix-mid hover:border-matrix hover:text-matrix hover:bg-matrix/10'
            }`}
          >
            {deployed.has(i) ? '[HALT]' : '[CLICK TO DEPLOY]'}
          </button>
        </div>
      ))}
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
  const { wsStatus, heartbeat, execLogs, positions, btcHistory } = useGengarWS();
  const { trades, stats, balanceHistory, loading: journalLoading, adjustWithLiveBalance } = useJournalStats();
  const { xpState, addXP } = useXPState();

  const [activeTab, setActiveTab] = useState<TabId>('TERMINAL');
  const [musicAnalyser, setMusicAnalyser] = useState<AnalyserNode | null>(null);
  const [musicPlaying, setMusicPlaying]   = useState(false);
  const [tradeFlash, setTradeFlash]       = useState<'win' | 'loss' | null>(null);

  // Sync live balance
  useEffect(() => {
    if (heartbeat?.balance != null) {
      adjustWithLiveBalance(heartbeat.balance);
    }
  }, [heartbeat?.balance, adjustWithLiveBalance]);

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

  // Trade flash for MusicVisualizer
  const lastFlashIdRef = useRef<number>(-1);
  useEffect(() => {
    if (execLogs.length === 0) return;
    const last = execLogs[execLogs.length - 1];
    if (last.id === lastFlashIdRef.current) return;
    lastFlashIdRef.current = last.id;
    const action = (last.action_type ?? '').toUpperCase();
    const type = action.includes('WIN') ? 'win' : action.includes('LOSS') ? 'loss' : action.includes('COPY') || action.includes('AUTO_BTC') ? 'win' : null;
    if (type) {
      setTradeFlash(type);
      setTimeout(() => setTradeFlash(null), 1000);
    }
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
  const liveBalance = heartbeat?.balance ?? null;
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

  const xboxAchievements: XboxAchievement[] = [];

  const totalPnl = stats?.total_pnl ?? 0;
  const totalWins = trades.filter(t => t.won).length;
  const totalLosses = trades.filter(t => !t.won).length;

  return (
    <div className="scanlines crt-vignette flex flex-col h-screen overflow-hidden bg-terminal-bg">

      {/* Fixed background layers */}
      <DigitalRain opacity={0.18} intensity={0.4 + volatilityFactor * 0.4} />
      <SpatialWarpGrid volatilityFactor={volatilityFactor} />
      <MouseGlow />

      {/* All content z-index 10+ */}
      <div className="dashboard-content flex flex-col h-full overflow-hidden">

        {/* Header */}
        <AsciiHeader heartbeat={heartbeat} wsStatus={wsStatus} />

        {/* XP Bar + Tab Nav + Controls */}
        <div className="shrink-0 flex items-center justify-between px-3 py-1 border-b border-terminal-border bg-terminal-bg">
          <XPBar
            xpState={xpState}
            onLevelUp={(lvl) => console.log(`LEVEL UP [>] ${lvl}`)}
          />
          <div className="flex items-center gap-2">
            <TabNav activeTab={activeTab} onTab={setActiveTab} />
            <MuteButton />
          </div>
        </div>

        {/* Main scroll area */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden">

          {/* ── TAB 1: TERMINAL — 3-column layout ── */}
          {activeTab === 'TERMINAL' && (
            <div className="grid gap-px bg-terminal-border"
                 style={{ gridTemplateColumns: '35% 35% 30%', minHeight: 'calc(100vh - 130px)' }}>

              {/* LEFT: Portfolio (compact) + Open Positions (big) */}
              <div className="flex flex-col gap-px bg-terminal-border">
                <div className="bg-terminal-bg overflow-hidden" style={{ height: '200px' }}>
                  <PortfolioChart balanceHistory={balanceHistory} trades={trades} liveBalance={liveBalance} />
                </div>
                <div className="bg-terminal-bg overflow-hidden flex-1" style={{ minHeight: '180px' }}>
                  <OpenPositionsEnhanced positions={positions} />
                </div>
              </div>

              {/* CENTER: Gamification strip + Big Music Visualizer */}
              <div className="flex flex-col gap-px bg-terminal-border">
                <GamificationStrip heartbeat={heartbeat} xpState={xpState} />
                <div className="bg-terminal-bg overflow-hidden flex-1" style={{ minHeight: '300px' }}>
                  <MusicVisualizer analyser={musicAnalyser} playing={musicPlaying} tradeFlash={tradeFlash} />
                </div>
              </div>

              {/* RIGHT: Signal Flow (bigger) + Session Stats + Live Log */}
              <div className="flex flex-col gap-px bg-terminal-border">
                <div className="grid grid-cols-2 gap-px bg-terminal-border" style={{ height: '200px' }}>
                  <div className="bg-terminal-bg overflow-hidden relative">
                    <div className="flex flex-col h-full bg-terminal-bg">
                      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
                        <span className="text-2xs font-mono text-matrix-mid tracking-widest uppercase">SIGNAL FLOW</span>
                        <span className="ml-auto text-3xs font-mono text-terminal-muted">{execLogs.length} events</span>
                      </div>
                      <div className="flex-1 relative overflow-hidden">
                        <SignalParticles execLogs={execLogs} />
                      </div>
                    </div>
                  </div>
                  <div className="bg-terminal-bg overflow-hidden">
                    <ExecutionRadar logs={execLogs} killStreak={killStreak} />
                  </div>
                </div>
                <div className="bg-terminal-bg overflow-hidden shrink-0">
                  <SessionStats heartbeat={heartbeat} logs={execLogs} />
                </div>
                <div className="bg-terminal-bg overflow-hidden flex-1" style={{ minHeight: '140px' }}>
                  <LiveLog logs={execLogs} />
                </div>
              </div>
            </div>
          )}

          {/* ── TAB 2: ANALYTICS ── */}
          {activeTab === 'ANALYTICS' && (
            <div className="flex flex-col gap-px bg-terminal-border">

              {/* Master Control Period — prominent center */}
              <div className="bg-terminal-bg border-b border-terminal-border">
                <MasterControlPeriod />
              </div>

              {/* Quant Charts row: Black-Scholes + Linear Algebra */}
              <div className="grid grid-cols-2 gap-px bg-terminal-border" style={{ height: '200px' }}>
                <div className="bg-terminal-bg overflow-hidden flex items-center justify-center">
                  <div className="flex flex-col h-full w-full">
                    <div className="px-3 py-1.5 border-b border-terminal-border shrink-0">
                      <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
                        QUANT CHARTS — BLACK-SCHOLES SURFACE
                      </span>
                    </div>
                    <div className="flex-1 flex items-center justify-center p-2">
                      <BlackScholesSurface width={320} height={160} />
                    </div>
                  </div>
                </div>
                <div className="bg-terminal-bg overflow-hidden">
                  <div className="flex flex-col h-full">
                    <div className="px-3 py-1.5 border-b border-terminal-border shrink-0">
                      <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
                        LINEAR ALGEBRA PROJECTION
                      </span>
                    </div>
                    <div className="flex-1 flex items-center justify-center p-2">
                      <LinearAlgebraViz trades={trades} width={200} height={160} />
                    </div>
                  </div>
                </div>
              </div>

              {/* Trading Strategies Grid 3x2 */}
              <div className="bg-terminal-bg">
                <div className="px-3 py-1.5 border-b border-terminal-border">
                  <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
                    TRADING STRATEGIES
                  </span>
                </div>
                <StrategyCards />
              </div>

              {/* Projections */}
              <div className="bg-terminal-bg" style={{ minHeight: '380px' }}>
                <ProjectionsTab
                  trades={trades}
                  currentWR={currentWR}
                  currentKelly={currentKelly}
                />
              </div>

              {/* Volatility + PnL Distribution */}
              <div className="grid grid-cols-2 gap-px bg-terminal-border" style={{ height: '320px' }}>
                <div className="bg-terminal-bg overflow-hidden">
                  <VolatilitySurface trades={trades} />
                </div>
                <div className="bg-terminal-bg overflow-hidden">
                  <PnlDistribution trades={trades} />
                </div>
              </div>

              {/* BTC Price Chart */}
              <div className="bg-terminal-bg" style={{ height: '200px' }}>
                <BtcPriceChart btcHistory={btcHistory} />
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

              {/* Quant widgets row */}
              <div className="grid grid-cols-4 gap-px bg-terminal-border" style={{ height: '260px' }}>
                <div className="bg-terminal-bg overflow-hidden">
                  <SignalHeatmap trades={trades} />
                </div>
                <div className="bg-terminal-bg overflow-hidden">
                  <RiskMonitor trades={trades} heartbeat={heartbeat} />
                </div>
                <div className="bg-terminal-bg overflow-hidden">
                  <BayesGauge trades={trades} heartbeat={heartbeat} />
                </div>
                <div className="bg-terminal-bg overflow-hidden">
                  <KellyGauge trades={trades} />
                </div>
              </div>
            </div>
          )}

          {/* ── TAB 4: WALLET HUB ── */}
          {activeTab === 'WALLET_HUB' && (
            <WalletHubTab positions={positions} />
          )}

        </div>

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

    </div>
  );
}
