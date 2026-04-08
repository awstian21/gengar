'use client';

import { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useGengarWS, type Position } from '@/hooks/useGengarWS';
import { useJournalStats } from '@/hooks/useJournalStats';
import { useXPState } from '@/components/XPBar';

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
import LiveTradesGrid from '@/components/LiveTradesGrid';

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

// ── Open Positions ────────────────────────────────────────────────────────────

function OpenPositionsEnhanced({ positions }: { positions: Record<string, Position> }) {
  const posArr = Object.values(positions);
  const totalCapital = posArr.reduce((a, p) => a + p.size_usdc, 0);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">{'[>]'}</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">OPEN POSITIONS</span>
        <span className="ml-auto flex items-center gap-2">
          <span className="capital-allocated-tag">
            CAPITAL ALLOCATED: ${totalCapital.toFixed(2)}
          </span>
          <span className="text-2xs font-mono text-matrix-mid">
            {posArr.length} OPEN
          </span>
        </span>
      </div>

      {posArr.length === 0 ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted flex-1">
          <span className="text-2xs font-mono tracking-widest">NO OPEN POSITIONS</span>
        </div>
      ) : (
        <div className="overflow-y-auto flex-1">
          <div className="grid grid-cols-[1fr_80px_70px_70px_80px_60px] gap-1 px-3 py-1 border-b border-terminal-border">
            {['MARKET', 'LEADER', 'ENTRY', 'SIZE', 'CAPITAL', 'HELD'].map(h => (
              <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">{h}</span>
            ))}
          </div>
          <AnimatePresence initial={false}>
            {posArr.map(pos => (
              <motion.div
                key={pos.token_id}
                initial={{ opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, height: 0 }}
                transition={{ duration: 0.25 }}
                className="position-row px-3 py-1.5"
              >
                <div className="grid grid-cols-[1fr_80px_70px_70px_80px_60px] gap-1 items-center">
                  <span className="text-2xs font-mono text-matrix truncate" title={pos.title}>
                    {pos.title}
                  </span>
                  <span className="text-2xs font-mono text-terminal-muted truncate">
                    {pos.leader ?? '---'}
                  </span>
                  <span className="text-2xs font-mono text-matrix-mid">
                    ${pos.entry_price.toFixed(3)}
                  </span>
                  <span className="text-2xs font-mono text-matrix-hi">
                    ${pos.size_usdc.toFixed(2)}
                  </span>
                  <span className="capital-allocated-tag">
                    ${pos.size_usdc.toFixed(2)}
                  </span>
                  <span className="text-2xs font-mono text-terminal-muted">
                    {timeHeld(pos.ts)}
                  </span>
                </div>
                <div className="mt-0.5 col-span-6">
                  <span className="text-3xs font-mono text-terminal-muted tracking-widest">
                    [ENTRY: ${pos.size_usdc.toFixed(2)} | TIME: {formatEntryTime(pos.ts)}]
                  </span>
                </div>
              </motion.div>
            ))}
          </AnimatePresence>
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
                ? 'border-red-500 text-red-500 hover:bg-red-500/10'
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

const PLACEHOLDER_WALLETS = [
  { addr: '0x4a2b...c91f', winRate: 0.73, volume: 142300, trades: 847, signal: 'COPY' },
  { addr: '0x7f1e...3a80', winRate: 0.68, volume: 98700,  trades: 612, signal: 'WATCH' },
  { addr: '0x9c3d...52bb', winRate: 0.81, volume: 234000, trades: 1204, signal: 'COPY' },
  { addr: '0x2a8f...1d4e', winRate: 0.55, volume: 45200,  trades: 289, signal: 'WATCH' },
  { addr: '0xb3c1...9e7a', winRate: 0.77, volume: 187600, trades: 934, signal: 'COPY' },
  { addr: '0x6d4f...0c3b', winRate: 0.62, volume: 67400,  trades: 421, signal: 'WATCH' },
  { addr: '0x1f9e...8a2c', winRate: 0.88, volume: 312000, trades: 1567, signal: 'COPY' },
  { addr: '0x5b7a...d1f9', winRate: 0.49, volume: 23100,  trades: 156, signal: 'AVOID' },
  { addr: '0xc2e8...4b6d', winRate: 0.71, volume: 109800, trades: 703, signal: 'WATCH' },
];

function WalletCard({ wallet }: { wallet: typeof PLACEHOLDER_WALLETS[0] }) {
  const signalColor = wallet.signal === 'COPY'
    ? 'text-matrix border-matrix'
    : wallet.signal === 'AVOID'
    ? 'text-red-500 border-red-500'
    : 'text-matrix-mid border-matrix-mid';

  return (
    <div className="wallet-card p-3 flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <span className="text-2xs font-mono text-matrix font-bold">{wallet.addr}</span>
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

      <div className="grid grid-cols-2 gap-1">
        <div>
          <div className="text-3xs font-mono text-terminal-muted">VOLUME</div>
          <div className="text-2xs font-mono text-matrix-mid">
            ${(wallet.volume / 1000).toFixed(1)}k
          </div>
        </div>
        <div>
          <div className="text-3xs font-mono text-terminal-muted">TRADES</div>
          <div className="text-2xs font-mono text-matrix">{wallet.trades}</div>
        </div>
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
          {PLACEHOLDER_WALLETS.length} leaders tracked
        </span>
      </div>

      {/* Leader wallet grid */}
      <div className="bg-terminal-bg p-3">
        <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-2">
          LEADER WALLETS — ON-CHAIN PERFORMANCE
        </div>
        <div className="grid grid-cols-3 gap-px bg-terminal-border">
          {PLACEHOLDER_WALLETS.map((w, i) => (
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
          {/* Placeholder signals when no live positions */}
          {signalFeed.length === 0 && PLACEHOLDER_WALLETS.slice(0, 5).map((w, i) => (
            <div
              key={`ph-${i}`}
              className="grid gap-2 px-3 py-1.5 border border-terminal-border/20"
              style={{ gridTemplateColumns: '1fr 120px 80px 60px 70px' }}
            >
              <span className="text-2xs font-mono text-matrix/60">
                MARKET SIGNAL {i + 1}
              </span>
              <span className="text-2xs font-mono text-terminal-muted">{w.addr}</span>
              <span className="text-2xs font-mono text-matrix-mid">
                ${(0.4 + Math.random() * 0.4).toFixed(3)}
              </span>
              <span className="text-2xs font-mono text-matrix">
                ${(10 + i * 15).toFixed(0)}
              </span>
              <span className={`text-3xs font-mono font-bold ${
                w.signal === 'COPY' ? 'text-matrix' : w.signal === 'AVOID' ? 'text-red-500' : 'text-matrix-mid'
              }`}>
                {w.signal}
              </span>
            </div>
          ))}
        </div>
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
      <DigitalRain opacity={0.12} intensity={0.4 + volatilityFactor * 0.4} />
      <SpatialWarpGrid volatilityFactor={volatilityFactor} />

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

          {/* ── TAB 1: TERMINAL — 2-column layout ── */}
          {activeTab === 'TERMINAL' && (
            <div className="grid grid-cols-2 gap-px bg-terminal-border h-full" style={{ minHeight: '600px' }}>

              {/* LEFT COLUMN: Portfolio chart + Live Trades Grid */}
              <div className="flex flex-col gap-px bg-terminal-border">
                {/* Portfolio chart */}
                <div className="bg-terminal-bg overflow-hidden" style={{ height: '260px' }}>
                  <PortfolioChart
                    balanceHistory={balanceHistory}
                    trades={trades}
                    liveBalance={liveBalance}
                  />
                </div>
                {/* Live Trades Grid */}
                <div className="bg-terminal-bg overflow-hidden flex-1" style={{ minHeight: '280px' }}>
                  <LiveTradesGrid logs={execLogs} />
                </div>
              </div>

              {/* RIGHT COLUMN: Spatial Warp viz preview + Session stats + Live Log */}
              <div className="flex flex-col gap-px bg-terminal-border">

                {/* Top: signal flow + execution radar side by side */}
                <div className="grid grid-cols-2 gap-px bg-terminal-border" style={{ height: '200px' }}>
                  <div className="bg-terminal-bg overflow-hidden relative">
                    <div className="flex flex-col h-full terminal-border bg-terminal-bg">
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

                {/* Session stats */}
                <div className="bg-terminal-bg overflow-hidden" style={{ height: '140px' }}>
                  <SessionStats heartbeat={heartbeat} logs={execLogs} />
                </div>

                {/* Open Positions */}
                <div className="bg-terminal-bg overflow-hidden" style={{ height: '180px' }}>
                  <OpenPositionsEnhanced positions={positions} />
                </div>

                {/* Live Log */}
                <div className="bg-terminal-bg overflow-hidden flex-1" style={{ minHeight: '120px' }}>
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
                    style={{ fontSize: '3.75rem', lineHeight: 1, color: '#00FF41' }}
                  >
                    {xpState.totalXP.toLocaleString()}
                  </span>
                  <span className="text-2xs font-mono text-matrix-mid tracking-widest">XP</span>
                  <span className="text-sm font-mono text-matrix-mid ml-2">
                    LVL {xpState.level}
                  </span>
                  <span className="text-xs font-mono text-terminal-muted ml-2">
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
              <div className="grid grid-cols-12 gap-px bg-terminal-border" style={{ minHeight: '540px' }}>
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
              <div className="grid grid-cols-4 gap-px bg-terminal-border" style={{ height: '240px' }}>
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
