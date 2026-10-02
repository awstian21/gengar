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

// Classifier: is this trade from Motor C whipsaw (separate model)?
function isMotorC(t: JournalEntry): boolean {
  if (t.strategy === 'MOTOR_C') return true;
  const l = (t.leader ?? '').toLowerCase();
  return l === 'motor_c' || l.startsWith('motor_c');
}

export function SessionStats({ heartbeat, logs, trades = [], strategyBreakdown = [] }: Props) {
  const hb = heartbeat;
  const [view, setView] = useState<'type' | 'strategy'>('type');

  // Filter out bogus double-journal entries: copy_trader incorrectly scans Motor C positions
  // and writes won=false + pnl>0 entries tagged as GENGAR. Mathematically impossible for a
  // real loss, so we strip them from all calculations.
  const cleanTrades = trades.filter(t => !(t.won === false && t.pnl > 0));

  // Split trades: core (copy_trader, auto_btc, etc.) vs Motor C (whipsaw)
  const coreTrades    = cleanTrades.filter(t => !isMotorC(t));
  const motorCTrades  = cleanTrades.filter(t => isMotorC(t));

  // Market type breakdown uses CORE trades only (Motor C is all crypto anyway)
  const marketStats = coreTrades.length > 0
    ? deriveMarketStatsFromTrades(coreTrades)
    : deriveMarketStatsFromLogs(logs);

  // Session cutoff: today local midnight
  const todayStart = new Date(); todayStart.setHours(0, 0, 0, 0);
  const todayTs = todayStart.getTime() / 1000;
  const todayCore    = coreTrades.filter(t => t.ts >= todayTs);
  const todayMotorC  = motorCTrades.filter(t => t.ts >= todayTs);

  // Session P&L: separated
  const coreSessionPnl    = todayCore.reduce((s, t) => s + t.pnl, 0);
  const motorCSessionPnl  = todayMotorC.reduce((s, t) => s + t.pnl, 0);
  const totalSessionPnl   = coreSessionPnl + motorCSessionPnl;

  // Total P&L lifetime (for sub-labels)
  const coreTotalPnl      = coreTrades.reduce((s, t) => s + t.pnl, 0);
  const motorCTotalPnl    = motorCTrades.reduce((s, t) => s + t.pnl, 0);

  // Win rate: CORE only (Motor C has separate asymmetric mechanics)
  const coreWins          = coreTrades.filter(t => t.won).length;
  const coreLosses        = coreTrades.filter(t => !t.won).length;
  const coreTotal         = coreWins + coreLosses;
  const wr                = coreTotal > 0 ? ((coreWins / coreTotal) * 100).toFixed(1) : '--';

  // Motor C stats (for its block sub-label)
  const motorCWins        = motorCTrades.filter(t => t.won).length;
  const motorCLosses      = motorCTrades.filter(t => !t.won).length;
  const motorCTotal       = motorCWins + motorCLosses;
  const motorCWR          = motorCTotal > 0 ? ((motorCWins / motorCTotal) * 100).toFixed(0) : '--';

  // Total trades executed = resolved across ALL strategies (shown in header)
  const totalExecuted     = coreTotal + motorCTotal;

  // Best trade: from ALL trades (core + motor c)
  const bestTradeObj = hb?.best_trade;
  const bestTrade =
    typeof bestTradeObj === 'number'
      ? bestTradeObj
      : (bestTradeObj?.pnl ?? (trades.length > 0 ? Math.max(...trades.map(t => t.pnl)) : 0));
  const bestTradeTitle =
    typeof bestTradeObj === 'object' && bestTradeObj !== null
      ? bestTradeObj.title
      : (trades.find(t => t.pnl === bestTrade)?.title ?? '');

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
          className="grid grid-cols-5 gap-2 mb-3"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.4 }}
        >
          <StatBlock
            label="Session P&L (core)"
            value={`${coreSessionPnl >= 0 ? '+' : ''}$${coreSessionPnl.toFixed(2)}`}
            sub={`total ${coreTotalPnl >= 0 ? '+' : ''}$${coreTotalPnl.toFixed(2)}`}
            colorClass={coreSessionPnl >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}
          />
          <StatBlock
            label="Motor C P&L"
            value={`${motorCSessionPnl >= 0 ? '+' : ''}$${motorCSessionPnl.toFixed(2)}`}
            sub={motorCTotal > 0
              ? `${motorCWins}W/${motorCLosses}L · ${motorCWR}% · total ${motorCTotalPnl >= 0 ? '+' : ''}$${motorCTotalPnl.toFixed(2)}`
              : 'no trades yet'}
            colorClass={motorCSessionPnl >= 0 ? 'text-cyan-accent glow-cyan' : 'text-red-accent glow-red'}
          />
          <StatBlock
            label="Win Rate (core)"
            value={`${wr}%`}
            sub={`${coreWins}W / ${coreLosses}L`}
            colorClass={parseFloat(wr) >= 50 ? 'text-matrix' : 'text-red-accent'}
          />
          <StatBlock
            label="Best Trade"
            value={`${bestTrade >= 0 ? '+' : ''}$${bestTrade.toFixed(2)}`}
            sub={bestTradeTitle ? bestTradeTitle.slice(0, 18) : undefined}
            colorClass="text-gold-accent glow-gold"
          />
          <StatBlock
            label="Total Session"
            value={`${totalSessionPnl >= 0 ? '+' : ''}$${totalSessionPnl.toFixed(2)}`}
            sub="core + motor c"
            colorClass={totalSessionPnl >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}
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

          {view === 'strategy' && (() => {
            const STRAT_ICONS: Record<string, string> = {
              WEEKLY_CRYPTO: '[WC]',
              DAILY_BTC:     '[DLY]',
              AUTO_BTC:      '[BTC]',
              AUTO_ETH:      '[ETH]',
              AUTO_SOL:      '[SOL]',
              AUTO_XRP:      '[XRP]',
              GENGAR:        '[GNG]',
              GENGAR_ELITE:  '[ELT]',
              LAT_ARB:       '[ARB]',
              MOTOR_C:       '[M-C]',
              LSE_LIVE:      '[LSE]',
              VATIC:         '[VTC]',
              PATTERN:       '[PTN]',
            };

            const renderRow = (row: StrategyRow, isExperimental: boolean) => {
              const total = row.wins + row.losses;
              const hasTrades = total > 0;
              const wr = hasTrades ? ((row.wins / total) * 100).toFixed(0) : '--';
              const pnlColor = row.pnl >= 0 ? 'text-matrix' : 'text-red-accent';
              const dimmed = !hasTrades && row.pending === 0;
              // Experimental rows use cyan accent to distinguish from core
              const primaryColor = isExperimental ? 'text-cyan-accent' : 'text-matrix';
              const icon = STRAT_ICONS[row.name] ?? '[?]';
              const label = isExperimental ? `${row.name} (EXP)` : row.name;

              return (
                <div
                  key={row.name}
                  className="grid items-center py-0.5 border-b border-terminal-border last:border-0 overflow-hidden"
                  style={{ gridTemplateColumns: '34px 1fr 26px 22px 44px 50px', gap: '4px' }}
                >
                  <span className={`text-2xs font-mono truncate ${dimmed ? 'text-terminal-muted' : primaryColor}`}>
                    {icon}
                  </span>
                  <span className={`text-2xs font-mono truncate ${dimmed ? 'text-terminal-muted' : primaryColor}`}>
                    {label}
                  </span>
                  <span className={`text-2xs font-mono text-right ${dimmed ? 'text-terminal-muted' : primaryColor}`}>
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
            };

            const coreRows = strategyBreakdown.filter(r => r.name !== 'MOTOR_C');
            const expRows  = strategyBreakdown.filter(r => r.name === 'MOTOR_C');

            return (
              <>
                {coreRows.map(r => renderRow(r, false))}
                {expRows.length > 0 && (
                  <div className="mt-1 pt-1 pb-0.5 border-t border-cyan-accent/40">
                    <span className="text-3xs font-mono text-cyan-accent/80 tracking-widest uppercase">
                      ── experimental (fuera de core) ──
                    </span>
                  </div>
                )}
                {expRows.map(r => renderRow(r, true))}
              </>
            );
          })()}

          {view === 'strategy' && strategyBreakdown.length === 0 && (
            <div className="text-3xs font-mono text-terminal-muted text-center py-2">no strategy data</div>
          )}
        </div>
      </div>
    </div>
  );
}
