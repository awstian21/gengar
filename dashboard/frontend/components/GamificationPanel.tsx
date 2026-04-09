'use client';
import { useRef, useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import type { Heartbeat } from '@/hooks/useGengarWS';
import type { JournalEntry } from '@/hooks/useJournalStats';

// ── Killstreak definitions — no emojis, matrix green only ────────────────────

interface KillstreakTier {
  min: number;
  label: string;
  symbol: string;    // ASCII symbol replaces emoji
  color: string;
}

const KILLSTREAK_TIERS: KillstreakTier[] = [
  { min: 10, label: 'GODLIKE',      symbol: '[*]',     color: '#00FF88' },
  { min: 5,  label: 'RAMPAGE',      symbol: '[X]',     color: '#00CC33' },
  { min: 4,  label: 'ULTRA KILL',   symbol: '[X][X]',  color: '#00CC33' },
  { min: 3,  label: 'TRIPLE KILL',  symbol: '[~][~]',  color: '#00CC33' },
  { min: 2,  label: 'DOUBLE KILL',  symbol: '[!][!]',  color: '#00FF88' },
  { min: 1,  label: 'FIRST BLOOD',  symbol: '[>]',     color: '#00FF41' },
];

function getStreakTier(streak: number): KillstreakTier | null {
  if (streak <= 0) return null;
  return KILLSTREAK_TIERS.find(t => streak >= t.min) ?? KILLSTREAK_TIERS[KILLSTREAK_TIERS.length - 1];
}

// ── Achievement definitions — no emojis ──────────────────────────────────────

interface Achievement {
  id: string;
  label: string;
  desc: string;
  req: string;
  symbol: string;   // ASCII symbol replaces emoji icon
  check: (trades: JournalEntry[], hb: Heartbeat | null) => boolean;
}

const ACHIEVEMENTS: Achievement[] = [
  {
    id: 'first_blood',
    label: 'First Blood',
    desc: 'First ever winning trade',
    req: '1 win',
    symbol: '[>]',
    check: (trades) => trades.some(t => t.won),
  },
  {
    id: 'degen',
    label: 'Degen',
    desc: '5 trades in one session',
    req: '5 trades total',
    symbol: '[#]',
    check: (trades) => trades.length >= 5,
  },
  {
    id: 'sharp',
    label: 'Sharp',
    desc: '5 consecutive wins',
    req: '5 win streak',
    symbol: '[~]',
    check: (trades) => {
      let streak = 0;
      for (const t of trades) {
        if (t.won) { streak++; if (streak >= 5) return true; }
        else streak = 0;
      }
      return false;
    },
  },
  {
    id: 'godlike',
    label: 'Godlike',
    desc: '10 consecutive wins',
    req: '10 win streak',
    symbol: '[*]',
    check: (trades) => {
      let streak = 0;
      for (const t of trades) {
        if (t.won) { streak++; if (streak >= 10) return true; }
        else streak = 0;
      }
      return false;
    },
  },
  {
    id: 'quant_god',
    label: 'Quant God',
    desc: 'Positive PnL 30 consecutive days',
    req: '30 profitable days',
    symbol: '[Q]',
    check: (trades) => {
      const byDay: Record<string, number> = {};
      for (const t of trades) {
        const day = new Date(t.ts * 1000).toISOString().slice(0, 10);
        byDay[day] = (byDay[day] ?? 0) + t.pnl;
      }
      const days = Object.entries(byDay).sort(([a], [b]) => a.localeCompare(b));
      let consec = 0;
      for (const [, pnl] of days) {
        if (pnl > 0) { consec++; if (consec >= 30) return true; }
        else consec = 0;
      }
      return false;
    },
  },
  {
    id: 'black_swan_survivor',
    label: 'Black Swan Survivor',
    desc: 'Survived a $5+ drawdown session',
    req: 'Session drawdown > $5',
    symbol: '[!]',
    check: (trades) => {
      const byDay: Record<string, number[]> = {};
      for (const t of trades) {
        const day = new Date(t.ts * 1000).toISOString().slice(0, 10);
        if (!byDay[day]) byDay[day] = [];
        byDay[day].push(t.pnl);
      }
      for (const pnls of Object.values(byDay)) {
        let running = 0; let peak = 0; let maxDD = 0;
        for (const p of pnls) {
          running += p;
          if (running > peak) peak = running;
          const dd = peak - running;
          if (dd > maxDD) maxDD = dd;
        }
        if (maxDD >= 5) return true;
      }
      return false;
    },
  },
  {
    id: 'kelly_optimal',
    label: 'Kelly Optimal',
    desc: '200 trades at WR > 60%',
    req: '200 trades, WR > 60%',
    symbol: '[K]',
    check: (trades) => {
      if (trades.length < 200) return false;
      const wins = trades.filter(t => t.won).length;
      return wins / trades.length > 0.6;
    },
  },
  {
    id: 'market_maker_slayer',
    label: 'Market Maker Slayer',
    desc: 'Beat a $0.72+ entry price market',
    req: 'Win at entry_price >= 0.72',
    symbol: '[X]',
    check: (trades) => trades.some(t => t.won && t.entry_price >= 0.72),
  },
  {
    id: 'crypto_master',
    label: 'Crypto Master',
    desc: 'Won 3 crypto/BTC trades',
    req: '3 crypto wins',
    symbol: '[BTC]',
    check: (trades) => trades.filter(t => t.won && t.leader?.includes('HAUNTER')).length >= 3,
  },
  {
    id: 'sports_prophet',
    label: 'Sports Prophet',
    desc: 'Won 5 sports copy trades',
    req: '5 sports wins',
    symbol: '[SP]',
    check: (trades) => trades.filter(t => t.won && t.leader?.includes('COPY')).length >= 5,
  },
  {
    id: 'whale_rider',
    label: 'Whale Rider',
    desc: 'Followed a whale signal to victory',
    req: '1 whale win',
    symbol: '[W]',
    check: (trades) => trades.some(t => t.won && t.leader?.includes('WHALE')),
  },
  {
    id: 'arb_master',
    label: 'Arb Master',
    desc: 'Completed a risk-free arb trade',
    req: '1 arb trade',
    symbol: '[=]',
    check: (trades) => trades.some(t => t.leader?.includes('ARB')),
  },
  {
    id: 'century_club',
    label: 'Century Club',
    desc: '100 total trades executed',
    req: '100 trades',
    symbol: '[C]',
    check: (trades) => trades.length >= 100,
  },
  {
    id: 'precision',
    label: 'Precision',
    desc: 'Won at entry price >= 0.85',
    req: 'Win at price >= 0.85',
    symbol: '[P]',
    check: (trades) => trades.some(t => t.won && t.entry_price >= 0.85),
  },
  {
    id: 'daily_grinder',
    label: 'Daily Grinder',
    desc: 'Traded for 7 consecutive days',
    req: '7 active days',
    symbol: '[7]',
    check: (trades) => {
      const days = new Set(trades.map(t => new Date(t.ts * 1000).toISOString().slice(0, 10)));
      return days.size >= 7;
    },
  },
  {
    id: 'pnl_master',
    label: 'PnL Master',
    desc: 'Total PnL exceeds $10',
    req: 'Total PnL > $10',
    symbol: '[$]',
    check: (trades, hb) => (hb?.daily_pnl ?? 0) >= 10 || trades.reduce((a, t) => a + t.pnl, 0) >= 10,
  },
];

// ── Win/Loss sparkline ────────────────────────────────────────────────────────

function WinLossSparkline({ trades }: { trades: JournalEntry[] }) {
  const last20 = trades.slice(-20);
  const W = 160;
  const H = 28;
  const barW = Math.floor(W / 20) - 1;

  if (last20.length === 0) {
    return (
      <div className="flex items-center justify-center h-7 text-2xs font-mono text-terminal-muted">
        NO DATA
      </div>
    );
  }

  return (
    <svg width={W} height={H} className="overflow-visible">
      {last20.map((t, i) => {
        const barH = Math.max(4, Math.min(H, Math.abs(t.pnl) * 2.5));
        const x = i * (barW + 1);
        const fill = t.won ? '#00FF41' : '#004411';
        const opacity = t.won ? 0.85 : 0.7;
        return (
          <rect
            key={i}
            x={x}
            y={t.won ? H - barH : H / 2}
            width={barW}
            height={barH}
            fill={fill}
            opacity={opacity}
          />
        );
      })}
      <line x1={0} y1={H / 2} x2={W} y2={H / 2} stroke="#00FF4122" strokeWidth={0.5} />
    </svg>
  );
}

// ── Achievement card ──────────────────────────────────────────────────────────

function AchievementCard({
  achievement,
  unlocked,
  index,
}: {
  achievement: Achievement;
  unlocked: boolean;
  index: number;
}) {
  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.95 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ delay: index * 0.04 }}
      className={`p-2 border text-left transition-all ${
        unlocked
          ? 'border-matrix/40 bg-matrix/5 shadow-[0_0_8px_rgba(0,255,65,0.1)]'
          : 'border-white/5 bg-white/2 opacity-50'
      }`}
    >
      <div className="flex items-center gap-2">
        <span className={`text-xs font-mono font-black tracking-widest ${unlocked ? 'text-matrix' : 'text-terminal-muted'}`}>
          {achievement.symbol}
        </span>
        <div className="flex-1 min-w-0">
          <div className={`text-xs font-mono font-bold truncate ${
            unlocked ? 'text-matrix' : 'text-terminal-muted'
          }`}>
            {achievement.label}
          </div>
          <div className="text-2xs font-mono text-terminal-muted truncate">
            {unlocked ? achievement.desc : achievement.req}
          </div>
        </div>
        {unlocked && (
          <span className="text-2xs font-mono text-matrix shrink-0">[+]</span>
        )}
      </div>
    </motion.div>
  );
}

// ── Killstreak badge — no emojis ──────────────────────────────────────────────

function KillstreakBadge({ streak }: { streak: number }) {
  const tier = getStreakTier(streak);

  if (!tier) {
    return (
      <div className="flex flex-col items-center justify-center h-16 gap-1">
        <span className="text-xl text-terminal-muted font-mono">---</span>
        <span className="text-2xs font-mono text-terminal-muted tracking-widest">NO STREAK</span>
      </div>
    );
  }

  return (
    <motion.div
      key={streak}
      animate={{ scale: [1, 1.08, 1] }}
      transition={{ duration: 1.2, repeat: Infinity, ease: 'easeInOut' }}
      className="flex flex-col items-center justify-center gap-1 py-2"
    >
      <div
        className="px-4 py-2 text-center border"
        style={{
          borderColor: `${tier.color}66`,
          color: tier.color,
          background: `${tier.color}11`,
          boxShadow: `0 0 12px ${tier.color}33`,
          textShadow: `0 0 6px ${tier.color}`,
        }}
      >
        <div className="text-sm font-mono font-black tracking-widest">{tier.symbol} {tier.label}</div>
        <div className="text-xs font-mono opacity-70">x{streak} KILLS</div>
      </div>
    </motion.div>
  );
}

// ── Skeleton ──────────────────────────────────────────────────────────────────

function Skeleton() {
  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg animate-pulse">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-terminal-border">
        <div className="h-2 w-32 bg-matrix/10 rounded" />
      </div>
      <div className="flex-1 p-2 space-y-2">
        {[1, 2, 3].map(i => (
          <div key={i} className="h-10 bg-matrix/5 rounded" />
        ))}
      </div>
    </div>
  );
}

// ── Main ──────────────────────────────────────────────────────────────────────

interface Props {
  heartbeat: Heartbeat | null;
  trades: JournalEntry[];
  loading?: boolean;
}

export function GamificationPanel({ heartbeat, trades, loading = false }: Props) {
  if (loading) return <Skeleton />;

  const streak = heartbeat?.kill_streak ?? 0;

  const wins   = trades.filter(t => t.won).length;
  const losses = trades.filter(t => !t.won).length;
  const total  = wins + losses;
  const wr     = total > 0 ? ((wins / total) * 100).toFixed(1) : '--';

  // Today's trades
  const todayStart = new Date(); todayStart.setHours(0, 0, 0, 0);
  const todayTs    = todayStart.getTime() / 1000;
  const todayT     = trades.filter(t => t.ts >= todayTs);
  const todayWins  = todayT.filter(t => t.won).length;
  const todayLoss  = todayT.filter(t => !t.won).length;
  const todayPnl   = todayT.reduce((a, t) => a + t.pnl, 0);

  // Best historical streak
  let bestStreak = 0; let curStr = 0;
  for (const t of trades) {
    if (t.won) { curStr++; if (curStr > bestStreak) bestStreak = curStr; }
    else curStr = 0;
  }

  const unlockedIds = new Set(ACHIEVEMENTS.filter(a => a.check(trades, heartbeat)).map(a => a.id));

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      {/* Active killstreak — no GAMIFICATION title */}
      <div className="px-2 pt-2 pb-1 shrink-0">
        <div className="text-2xs font-mono text-terminal-muted tracking-widest mb-1 px-1">
          ACTIVE KILLSTREAK
        </div>
        <AnimatePresence mode="wait">
          <KillstreakBadge key={streak} streak={streak} />
        </AnimatePresence>
      </div>

      {/* TODAY vs ALL TIME records */}
      <div className="grid grid-cols-2 gap-px bg-terminal-border mx-2 mb-2 shrink-0">
        <div className="bg-terminal-bg p-2">
          <div className="text-2xs font-mono text-matrix tracking-widest mb-1.5">TODAY</div>
          <div className="space-y-1">
            <div className="flex justify-between">
              <span className="text-2xs font-mono text-terminal-muted">W/L</span>
              <span className="text-2xs font-mono text-matrix font-bold">{todayWins}W/{todayLoss}L</span>
            </div>
            <div className="flex justify-between">
              <span className="text-2xs font-mono text-terminal-muted">PnL</span>
              <span className="text-2xs font-mono font-bold" style={{ color: todayPnl >= 0 ? '#00FF41' : '#009922' }}>
                {todayPnl >= 0 ? '+' : ''}{todayPnl.toFixed(2)}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-2xs font-mono text-terminal-muted">STREAK</span>
              <span className="text-2xs font-mono text-matrix-hi font-bold">{streak}x</span>
            </div>
          </div>
        </div>
        <div className="bg-terminal-bg p-2">
          <div className="text-2xs font-mono text-matrix tracking-widest mb-1.5">ALL TIME</div>
          <div className="space-y-1">
            <div className="flex justify-between">
              <span className="text-2xs font-mono text-terminal-muted">W/L</span>
              <span className="text-2xs font-mono text-matrix font-bold">{wins}W/{losses}L</span>
            </div>
            <div className="flex justify-between">
              <span className="text-2xs font-mono text-terminal-muted">WR</span>
              <span className="text-2xs font-mono font-bold text-matrix">{wr}%</span>
            </div>
            <div className="flex justify-between">
              <span className="text-2xs font-mono text-terminal-muted">BEST</span>
              <span className="text-2xs font-mono text-matrix-hi font-bold">{bestStreak}x</span>
            </div>
          </div>
        </div>
      </div>

      {/* Unlocked count */}
      <div className="px-3 pb-2 shrink-0">
        <span className="text-2xs font-mono text-terminal-muted">
          LOGROS {unlockedIds.size}/{ACHIEVEMENTS.length} UNLOCKED
        </span>
      </div>
    </div>
  );
}

// ── Achievements Panel (standalone, for LEFT column) ──────────────────────────

export function AchievementsPanel({ heartbeat, trades }: { heartbeat: Heartbeat | null; trades: JournalEntry[] }) {
  const achRef = useRef<HTMLDivElement>(null);
  const [canScrollAch, setCanScrollAch] = useState(false);

  useEffect(() => {
    const el = achRef.current;
    if (!el) return;
    const check = () => setCanScrollAch(el.scrollHeight > el.clientHeight + el.scrollTop + 4);
    check();
    el.addEventListener('scroll', check);
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => { el.removeEventListener('scroll', check); ro.disconnect(); };
  }, []);

  const unlockedIds = new Set(ACHIEVEMENTS.filter(a => a.check(trades, heartbeat)).map(a => a.id));

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-terminal-muted tracking-widest">ACHIEVEMENTS</span>
        <span className="ml-auto text-2xs font-mono text-matrix">{unlockedIds.size}/{ACHIEVEMENTS.length}</span>
        {canScrollAch && (
          <button
            onClick={() => achRef.current?.scrollBy({ top: 120, behavior: 'smooth' })}
            className="text-2xs font-mono text-matrix ml-1 hover:text-matrix-hi"
          >
            [v]
          </button>
        )}
      </div>
      <div ref={achRef} className="flex-1 overflow-y-auto p-2">
        <div className="grid grid-cols-2 gap-1">
          {ACHIEVEMENTS.map((a, i) => (
            <AchievementCard key={a.id} achievement={a} unlocked={unlockedIds.has(a.id)} index={i} />
          ))}
        </div>
      </div>
    </div>
  );
}
