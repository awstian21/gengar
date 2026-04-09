'use client';
import { motion } from 'framer-motion';
import type { Heartbeat, ExecutionLog } from '@/hooks/useGengarWS';
import type { JournalEntry } from '@/hooks/useJournalStats';

// ── Market type classification ────────────────────────────────────────────────

type MarketType = 'sports' | 'crypto' | 'politics' | 'other';

const MARKET_KEYWORDS: Record<MarketType, string[]> = {
  sports:   ['nfl', 'nba', 'mlb', 'nhl', 'soccer', 'fifa', 'super bowl', 'playoff', 'championship', 'match', 'game', 'team', 'player', 'league', 'cup', 'score', 'goal', 'basketball', 'football', 'baseball'],
  crypto:   ['btc', 'eth', 'bitcoin', 'ethereum', 'crypto', 'solana', 'price', 'usd', 'usdc', 'token', 'xrp', 'bnb', 'above', 'below'],
  politics: ['trump', 'biden', 'election', 'president', 'congress', 'senate', 'vote', 'poll', 'political', 'democrat', 'republican', 'iran', 'war', 'forces'],
  other:    [],
};

function classifyMarket(name: string = ''): MarketType {
  const lower = name.toLowerCase();
  for (const [type, keywords] of Object.entries(MARKET_KEYWORDS) as [MarketType, string[]][]) {
    if (type === 'other') continue;
    if (keywords.some(k => lower.includes(k))) return type;
  }
  return 'other';
}

interface MarketStats {
  wins: number;
  losses: number;
  pnl: number;
}

function deriveMarketStatsFromTrades(trades: JournalEntry[]): Record<MarketType, MarketStats> {
  const base: Record<MarketType, MarketStats> = {
    sports:   { wins: 0, losses: 0, pnl: 0 },
    crypto:   { wins: 0, losses: 0, pnl: 0 },
    politics: { wins: 0, losses: 0, pnl: 0 },
    other:    { wins: 0, losses: 0, pnl: 0 },
  };

  for (const t of trades) {
    // Use pre-classified market_type from journal, fallback to classify from title
    const raw = (t.market_type ?? '').toLowerCase();
    const mt: MarketType =
      raw === 'sports'   ? 'sports' :
      raw === 'crypto'   ? 'crypto' :
      raw === 'crypto_5m' ? 'crypto' :
      raw === 'politics' ? 'politics' :
      classifyMarket(t.title || t.leader || '');
    const s = base[mt];
    if (t.won) s.wins++; else s.losses++;
    s.pnl += t.pnl;
  }

  return base;
}

function deriveMarketStatsFromLogs(logs: ExecutionLog[]): Record<MarketType, MarketStats> {
  const base: Record<MarketType, MarketStats> = {
    sports:   { wins: 0, losses: 0, pnl: 0 },
    crypto:   { wins: 0, losses: 0, pnl: 0 },
    politics: { wins: 0, losses: 0, pnl: 0 },
    other:    { wins: 0, losses: 0, pnl: 0 },
  };

  for (const log of logs) {
    if (!log.action_type?.match(/WIN|LOSS/)) continue;
    const mt = classifyMarket(log.market_name);
    const s = base[mt];
    if (log.action_type?.includes('WIN')) s.wins++;
    if (log.action_type?.includes('LOSS')) s.losses++;
    if (log.pnl_usdc) s.pnl += log.pnl_usdc;
  }

  return base;
}

// ── Stat block ────────────────────────────────────────────────────────────────

function StatBlock({ label, value, sub, colorClass }: {
  label: string;
  value: string;
  sub?: string;
  colorClass?: string;
}) {
  return (
    <div className="flex flex-col gap-0 terminal-border p-1.5 min-w-0 overflow-hidden">
      <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase truncate">{label}</span>
      <span className={`text-xs font-mono font-bold truncate ${colorClass ?? 'text-matrix'}`}>{value}</span>
      {sub && <span className="text-3xs font-mono text-terminal-muted truncate">{sub}</span>}
    </div>
  );
}

// ── Market row ────────────────────────────────────────────────────────────────

const MARKET_ICONS: Record<MarketType, string> = {
  sports:   '[BALL]',
  crypto:   '[BTC]',
  politics: '[POL]',
  other:    '[?]',
};

const MARKET_ORDER: MarketType[] = ['crypto', 'sports', 'politics', 'other'];

function MarketRow({ type, stats }: { type: MarketType; stats: MarketStats }) {
  const total = stats.wins + stats.losses;
  const wr = total > 0 ? ((stats.wins / total) * 100).toFixed(0) : '--';
  const pnlColor = stats.pnl >= 0 ? 'text-matrix' : 'text-red-accent';

  return (
    <div className="grid items-center py-0.5 border-b border-terminal-border last:border-0 overflow-hidden"
         style={{ gridTemplateColumns: '34px 1fr 26px 22px 44px 50px', gap: '4px' }}>
      <span className="text-2xs font-mono text-matrix truncate">{MARKET_ICONS[type]}</span>
      <span className="text-2xs font-mono text-matrix capitalize truncate">{type}</span>
      <span className="text-2xs font-mono text-matrix text-right">{stats.wins}W</span>
      <span className="text-2xs font-mono text-red-accent text-right">{stats.losses}L</span>
      <span className="text-2xs font-mono text-terminal-muted text-right">{wr}%</span>
      <span className={`text-2xs font-mono text-right ${pnlColor}`}>
        {stats.pnl >= 0 ? '+' : ''}{stats.pnl.toFixed(2)}
      </span>
    </div>
  );
}

// ── Main ──────────────────────────────────────────────────────────────────────

interface Props {
  heartbeat: Heartbeat | null;
  logs: ExecutionLog[];
  trades?: JournalEntry[];
}

export function SessionStats({ heartbeat, logs, trades = [] }: Props) {
  const hb = heartbeat;

  // Use journal trades for market breakdown if available, fallback to logs
  const marketStats = trades.length > 0
    ? deriveMarketStatsFromTrades(trades)
    : deriveMarketStatsFromLogs(logs);

  // Session totals: use journal for all-time, heartbeat for live session delta
  const journalWins   = trades.filter(t => t.won).length;
  const journalLosses = trades.filter(t => !t.won).length;
  const liveWins   = hb?.wins ?? 0;
  const liveLosses = hb?.losses ?? 0;
  // Show journal totals + live session additions
  const wins   = journalWins + liveWins;
  const losses = journalLosses + liveLosses;
  const total = wins + losses;
  const wr = total > 0 ? ((wins / total) * 100).toFixed(1) : '--';

  // Session P&L = today's journal trades + live heartbeat delta
  const todayStart = new Date(); todayStart.setHours(0, 0, 0, 0);
  const todayTs = todayStart.getTime() / 1000;
  const todayTrades = trades.filter(t => t.ts >= todayTs);
  const todayPnl = todayTrades.reduce((s, t) => s + t.pnl, 0);
  const sessionPnl = todayPnl + (hb?.pnl_session ?? 0);

  const bestTradeObj = hb?.best_trade;
  const bestTrade =
    typeof bestTradeObj === 'number'
      ? bestTradeObj
      : (bestTradeObj?.pnl ?? (trades.length > 0 ? Math.max(...trades.map(t => t.pnl)) : 0));
  const bestTradeTitle =
    typeof bestTradeObj === 'object' && bestTradeObj !== null
      ? bestTradeObj.title
      : (trades.find(t => t.pnl === bestTrade)?.title ?? '');

  const killsToday = journalWins + (hb?.kills_today ?? 0);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-gold-accent">★</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">SESSION STATS</span>
        {trades.length > 0 && (
          <span className="ml-auto text-3xs font-mono text-terminal-muted">{trades.length} journal trades</span>
        )}
      </div>

      <div className="p-2">
        {/* Top stat blocks */}
        <motion.div
          className="grid grid-cols-4 gap-2 mb-3"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.4 }}
        >
          <StatBlock
            label="Session P&L"
            value={`${sessionPnl >= 0 ? '+' : ''}$${sessionPnl.toFixed(2)}`}
            colorClass={sessionPnl >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}
          />
          <StatBlock
            label="Win Rate"
            value={`${wr}%`}
            sub={`${wins}W / ${losses}L`}
            colorClass={parseFloat(wr) >= 50 ? 'text-matrix' : 'text-red-accent'}
          />
          <StatBlock
            label="Best Trade"
            value={`${bestTrade >= 0 ? '+' : ''}$${bestTrade.toFixed(2)}`}
            sub={bestTradeTitle ? bestTradeTitle.slice(0, 18) : undefined}
            colorClass="text-gold-accent glow-gold"
          />
          <StatBlock
            label="Kills Today"
            value={String(killsToday)}
            sub="confirmed wins"
            colorClass="text-cyan-accent glow-cyan"
          />
        </motion.div>

        {/* Market breakdown */}
        <div className="terminal-border p-2 overflow-hidden">
          {/* column headers */}
          <div className="grid items-center mb-0.5 overflow-hidden"
               style={{ gridTemplateColumns: '34px 1fr 26px 22px 44px 50px', gap: '4px' }}>
            <span className="text-3xs font-mono text-terminal-muted uppercase">TYPE</span>
            <span></span>
            <span className="text-3xs font-mono text-terminal-muted text-right">W</span>
            <span className="text-3xs font-mono text-terminal-muted text-right">L</span>
            <span className="text-3xs font-mono text-terminal-muted text-right">WR%</span>
            <span className="text-3xs font-mono text-terminal-muted text-right">PNL</span>
          </div>
          {MARKET_ORDER.map((type) => (
            <MarketRow key={type} type={type} stats={marketStats[type]} />
          ))}
        </div>
      </div>
    </div>
  );
}
