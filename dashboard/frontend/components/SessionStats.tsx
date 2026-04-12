'use client';
import { useState } from 'react';
import { motion } from 'framer-motion';
import type { Heartbeat, ExecutionLog } from '@/hooks/useGengarWS';
import type { JournalEntry, StrategyRow } from '@/hooks/useJournalStats';

// ── Market type classification ────────────────────────────────────────────────
// Must stay in sync with engine/modules/trade_journal.py → classify_market()
// which returns: crypto_5m | esports | sports | politics | other

type MarketType = 'crypto' | 'sports' | 'esports' | 'politics' | 'other';

const MARKET_KEYWORDS: Record<MarketType, string[]> = {
  crypto:   ['btc', 'eth', 'bitcoin', 'ethereum', 'crypto', 'solana', 'xrp', 'bnb', 'doge', 'sol', 'usd', 'usdc', 'token', 'price', 'above', 'below'],
  sports:   ['nfl', 'nba', 'mlb', 'nhl', 'soccer', 'fifa', 'j-league', 'j1', 'j2', 'super bowl', 'playoff', 'championship', 'match', 'team', 'player', 'league', 'cup', 'score', 'goal', 'basketball', 'football', 'baseball', 'win on '],
  esports:  ['lol ', 'league of legends', 'dota', 'csgo', 'cs:go', 'counter-strike', 'valorant', 'overwatch', 'starcraft', 'rocket league', 'esports', 'esl ', 'iem '],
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

/** Normalize raw journal market_type (from trade_journal.py) to UI MarketType. */
function normalizeJournalType(raw: string, title: string = ''): MarketType {
  const r = raw.toLowerCase();
  if (r === 'crypto' || r === 'crypto_5m' || r === 'crypto_weekly') return 'crypto';
  if (r === 'sports')   return 'sports';
  if (r === 'esports')  return 'esports';
  if (r === 'politics') return 'politics';
  if (r === 'other' || r === '') return classifyMarket(title);   // re-classify from title if journal says 'other'
  return 'other';
}

interface MarketStats {
  wins: number;
  losses: number;
  pnl: number;
}

const emptyStats = (): Record<MarketType, MarketStats> => ({
  crypto:   { wins: 0, losses: 0, pnl: 0 },
  sports:   { wins: 0, losses: 0, pnl: 0 },
  esports:  { wins: 0, losses: 0, pnl: 0 },
  politics: { wins: 0, losses: 0, pnl: 0 },
  other:    { wins: 0, losses: 0, pnl: 0 },
});

function deriveMarketStatsFromTrades(trades: JournalEntry[]): Record<MarketType, MarketStats> {
  const base = emptyStats();
  for (const t of trades) {
    const mt = normalizeJournalType(t.market_type ?? '', t.title ?? t.leader ?? '');
    const s = base[mt];
    if (t.won) s.wins++; else s.losses++;
    s.pnl += t.pnl;
  }
  return base;
}

function deriveMarketStatsFromLogs(logs: ExecutionLog[]): Record<MarketType, MarketStats> {
  const base = emptyStats();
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
  crypto:   '[BTC]',
  sports:   '[BALL]',
  esports:  '[GG]',
  politics: '[POL]',
  other:    '[?]',
};

const MARKET_ORDER: MarketType[] = ['crypto', 'sports', 'esports', 'politics', 'other'];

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
  strategyBreakdown?: StrategyRow[];
}

export function SessionStats({ heartbeat, logs, trades = [], strategyBreakdown = [] }: Props) {
  const hb = heartbeat;
  const [view, setView] = useState<'type' | 'strategy'>('type');

  // Use journal trades for market breakdown if available, fallback to logs
  const marketStats = trades.length > 0
    ? deriveMarketStatsFromTrades(trades)
    : deriveMarketStatsFromLogs(logs);

  // Combined W/L across ALL strategies (copy + auto) from strategyBreakdown
  const allWins   = strategyBreakdown.length > 0
    ? strategyBreakdown.reduce((s, r) => s + r.wins, 0)
    : trades.filter(t => t.won).length;
  const allLosses = strategyBreakdown.length > 0
    ? strategyBreakdown.reduce((s, r) => s + r.losses, 0)
    : trades.filter(t => !t.won).length;
  const allTotal  = allWins + allLosses;
  const wr = allTotal > 0 ? ((allWins / allTotal) * 100).toFixed(1) : '--';

  // Total trades executed = all resolved across all strategies
  const totalExecuted = allTotal;

  // Session P&L = today's journal trades only (UTC midnight to now)
  // Do NOT add hb?.pnl_session — it overlaps with what's already in the journal
  const todayStart = new Date(); todayStart.setHours(0, 0, 0, 0);
  const todayTs = todayStart.getTime() / 1000;
  const todayTrades = trades.filter(t => t.ts >= todayTs);
  const sessionPnl = todayTrades.reduce((s, t) => s + t.pnl, 0);

  const bestTradeObj = hb?.best_trade;
  const bestTrade =
    typeof bestTradeObj === 'number'
      ? bestTradeObj
      : (bestTradeObj?.pnl ?? (trades.length > 0 ? Math.max(...trades.map(t => t.pnl)) : 0));
  const bestTradeTitle =
    typeof bestTradeObj === 'object' && bestTradeObj !== null
      ? bestTradeObj.title
      : (trades.find(t => t.pnl === bestTrade)?.title ?? '');

  const killsToday = todayTrades.filter(t => t.won).length + (hb?.kills_today ?? 0);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-gold-accent">★</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">SESSION STATS</span>
        {totalExecuted > 0 && (
          <span className="ml-auto text-3xs font-mono text-terminal-muted">{totalExecuted} trades executed</span>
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
            sub={`${allWins}W / ${allLosses}L`}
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

        {/* Market / Strategy breakdown */}
        <div className="terminal-border p-2 overflow-hidden">
          {/* view toggle + column headers */}
          <div className="grid items-center mb-0.5 overflow-hidden"
               style={{ gridTemplateColumns: '34px 1fr 26px 22px 44px 50px', gap: '4px' }}>
            <span className="col-span-2 flex items-center gap-1">
              <button
                onClick={() => setView('type')}
                className={`text-3xs font-mono tracking-widest px-1 ${view === 'type' ? 'text-matrix border-b border-matrix' : 'text-terminal-muted'}`}
              >
                [TYPE]
              </button>
              <button
                onClick={() => setView('strategy')}
                className={`text-3xs font-mono tracking-widest px-1 ${view === 'strategy' ? 'text-matrix border-b border-matrix' : 'text-terminal-muted'}`}
              >
                [STRATEGY]
              </button>
            </span>
            <span className="text-3xs font-mono text-terminal-muted text-right">W</span>
            <span className="text-3xs font-mono text-terminal-muted text-right">L</span>
            <span className="text-3xs font-mono text-terminal-muted text-right">WR%</span>
            <span className="text-3xs font-mono text-terminal-muted text-right">PNL</span>
          </div>

          {view === 'type' && MARKET_ORDER.map((type) => (
            <MarketRow key={type} type={type} stats={marketStats[type]} />
          ))}

          {view === 'strategy' && strategyBreakdown.map((row) => {
            const total = row.wins + row.losses;
            const hasTrades = total > 0;
            const wr = hasTrades ? ((row.wins / total) * 100).toFixed(0) : '--';
            const pnlColor = row.pnl >= 0 ? 'text-matrix' : 'text-red-accent';
            const dimmed = !hasTrades && row.pending === 0;
            const STRAT_ICONS: Record<string, string> = {
              AUTO_BTC: '[BTC]', AUTO_ETH: '[ETH]', AUTO_SOL: '[SOL]', AUTO_XRP: '[XRP]',
              GENGAR: '[GNG]', GENGAR_ELITE: '[ELT]', LAT_ARB: '[ARB]',
            };
            const icon = STRAT_ICONS[row.name] ?? '[?]';

            return (
              <div
                key={row.name}
                className="grid items-center py-0.5 border-b border-terminal-border last:border-0 overflow-hidden"
                style={{ gridTemplateColumns: '34px 1fr 26px 22px 44px 50px', gap: '4px' }}
              >
                <span className={`text-2xs font-mono truncate ${dimmed ? 'text-terminal-muted' : 'text-matrix'}`}>
                  {icon}
                </span>
                <span className={`text-2xs font-mono truncate ${dimmed ? 'text-terminal-muted' : 'text-matrix'}`}>
                  {row.name}
                </span>
                <span className={`text-2xs font-mono text-right ${dimmed ? 'text-terminal-muted' : 'text-matrix'}`}>
                  {row.wins}W
                </span>
                <span className={`text-2xs font-mono text-right ${dimmed ? 'text-terminal-muted' : 'text-red-accent'}`}>
                  {row.losses}L
                </span>
                <span className={`text-2xs font-mono text-right ${dimmed ? 'text-terminal-muted' : 'text-terminal-muted'}`}>
                  {!hasTrades && row.pending > 0 ? `${row.pending}p` : `${wr}%`}
                </span>
                <span className={`text-2xs font-mono text-right ${dimmed ? 'text-terminal-muted' : pnlColor}`}>
                  {hasTrades || row.pending > 0
                    ? `${row.pnl >= 0 ? '+' : ''}${row.pnl.toFixed(2)}`
                    : '--'}
                </span>
              </div>
            );
          })}

          {view === 'strategy' && strategyBreakdown.length === 0 && (
            <div className="text-3xs font-mono text-terminal-muted text-center py-2">no strategy data</div>
          )}
        </div>
      </div>
    </div>
  );
}
