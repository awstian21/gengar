import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import readline from 'readline';
import { xpForTrade } from '@/lib/xpSystem';

// If bot tunnel is configured, proxy to it
async function fetchFromBot(url: string): Promise<Response | null> {
  const botUrl = process.env.GENGAR_BOT_URL;
  if (!botUrl) return null;
  try {
    return await fetch(`${botUrl}${url}`, {
      signal: AbortSignal.timeout(5000),
      headers: { 'User-Agent': 'vercel-proxy/1.0' },
    });
  } catch {
    return null;
  }
}

export interface JournalEntry {
  ts: number;
  leader: string;
  market_type: string;
  token_id: string;
  title: string;
  entry_price: number;
  exit_price: number | null;  // null = unresolved
  size_usdc: number;
  pnl: number | null;  // null = unresolved
  won: boolean | null;  // null = unresolved
  p_win_estimated?: number;
  capital_allocated?: number;
  strategy?: string;
  leader?: string;  // motor_c, swisstony, etc.
  market_type?: string;
}

export interface BalancePoint {
  ts: number;
  balance: number;
  is_deposit?: boolean;
  deposit_amount?: number;
  deposit_note?: string;
}

export interface DepositEvent {
  ts: number;
  date: string;
  amount: number;
  note: string;
}

export interface CapitalSummary {
  initial_capital: number;
  deposits: DepositEvent[];
  total_deposited: number;
  total_invested: number;     // initial + all deposits
  trading_pnl: number;        // sum of journal PnL (what strategies made)
  // real_net_pnl = live_balance - total_invested (computed on frontend with liveBalance)
}

export interface JournalStats {
  total_pnl: number;
  win_rate: number;
  total_trades: number;
  wins: number;
  losses: number;
  by_type: Record<string, { wins: number; losses: number; pnl: number }>;
  balance_history: BalancePoint[];
  initial_balance: number;
  peak_balance: number;
  max_drawdown: number;
}

export interface XPData {
  total_xp: number;
  xp_breakdown: {
    from_wins: number;
    from_big_wins: number;
    from_underdogs: number;
    from_streaks: number;
    trade_count: number;
  };
}

// ── Projections types ─────────────────────────────────────────────────────────

export interface WeeklyBreakdownRow {
  week: string;
  trades: number;
  pnl: number;
  wr: number;
}

export interface MonthlyBreakdownRow {
  month: string;
  trades: number;
  pnl: number;
  wr: number;
}

export interface Projections {
  daily: {
    trades_per_day: number;
    pnl_per_day: number;
    current_wr: number;
  };
  /** Realized PnL computed from actual trade timestamps */
  daily_pnl: number;    // last 1 calendar day
  weekly_pnl: number;   // last 7 calendar days
  monthly_pnl: number;  // last 30 calendar days
  annual_scenarios: {
    bear: { wr: number; projected_pnl: number; growth_pct: number };
    base: { wr: number; projected_pnl: number; growth_pct: number };
    bull: { wr: number; projected_pnl: number; growth_pct: number };
  };
  weekly_breakdown: WeeklyBreakdownRow[];
  monthly_breakdown: MonthlyBreakdownRow[];
}

// Module budgets (USDC) — kept in sync with engine constants
const MODULE_BUDGETS: Record<string, number> = {
  WEEKLY_CRYPTO:  80.00,
  DAILY_BTC:      30.00,
  AUTO_BTC:      200.00,
  AUTO_ETH:       20.00,
  AUTO_SOL:       25.00,
  AUTO_XRP:       15.00,
  AUTO_STOCKS:    30.00,
  AUTO_GOLD:      10.00,
  AUTO_OIL:       50.00,
  GENGAR:          0,
  GENGAR_ELITE:    0,
  LAT_ARB:         0,
};

export interface StrategyRow {
  name: string;
  wins: number;
  losses: number;
  pending: number;
  pnl: number;
  win_rate: number;
  avg_stake: number;
  active: boolean;
  budget: number;       // USDC allocated to this module
  deployed_est: number; // estimated deployed = pending × avg_stake
}

export interface JournalStatsResponse {
  trades: JournalEntry[];
  stats: JournalStats;
  xp_data: XPData;
  balance_history_validated: BalancePoint[];
  capital_allocated_per_position: Record<string, number>;
  projections: Projections;
  strategy_breakdown: StrategyRow[];
  capital_summary: CapitalSummary;
}

// Try local engine path first (dev), fall back to bundled snapshot (Vercel)
const JOURNAL_PATH_LOCAL = path.join('D:', 'claude', 'polybot', 'logs', 'journal.jsonl');
const JOURNAL_PATH_BUNDLED = path.join(process.cwd(), 'public', 'data', 'journal.jsonl');
// Additional journals read in local dev mode
const AUTO_BTC_JOURNAL = path.join('D:', 'claude', 'polybot', 'logs', 'auto_btc_journal.jsonl');
const AUTO_BTC_JOURNAL_BUNDLED = path.join(process.cwd(), 'public', 'data', 'auto_btc_journal.jsonl');
const AUTO_SOL_JOURNAL = path.join('D:', 'claude', 'polybot', 'logs', 'auto_sol_journal.jsonl');
const AUTO_XRP_JOURNAL = path.join('D:', 'claude', 'polybot', 'logs', 'auto_xrp_journal.jsonl');
const AUTO_ETH_JOURNAL = path.join('D:', 'claude', 'polybot', 'logs', 'auto_eth_journal.jsonl');
const MOTOR_C_JOURNAL  = path.join('D:', 'claude', 'polybot', 'logs', 'motor_c_journal.jsonl');

const DEPOSITS_PATH = path.join('D:', 'claude', 'polybot', 'data', 'deposits.json');

function loadDeposits(): CapitalSummary {
  const fallback: CapitalSummary = {
    initial_capital: 50,
    deposits: [],
    total_deposited: 0,
    total_invested: 50,
    trading_pnl: 0,
  };
  try {
    if (!fs.existsSync(DEPOSITS_PATH)) return fallback;
    const raw = JSON.parse(fs.readFileSync(DEPOSITS_PATH, 'utf8'));
    const deposits: DepositEvent[] = (raw.deposits ?? []).map((d: DepositEvent) => ({
      ts: d.ts,
      date: d.date,
      amount: Number(d.amount),
      note: d.note ?? '',
    }));
    const initial_capital = Number(raw.initial_capital ?? 50);
    const total_deposited = deposits.reduce((s, d) => s + d.amount, 0);
    return {
      initial_capital,
      deposits,
      total_deposited,
      total_invested: initial_capital + total_deposited,
      trading_pnl: 0, // filled in GET handler
    };
  } catch {
    return fallback;
  }
}

export interface AutoBtcEntry {
  ts: number;
  signal: string;
  direction: string;
  title: string;
  entry_price: number;
  stake: number;
  outcome: 'WIN' | 'LOSS' | null;
  pnl: number | null;
}

async function readJournalFile(filePath: string): Promise<JournalEntry[]> {
  if (!fs.existsSync(filePath)) return [];
  const entries: JournalEntry[] = [];
  const rl = readline.createInterface({
    input: fs.createReadStream(filePath, { encoding: 'utf8' }),
    crlfDelay: Infinity,
  });
  for await (const line of rl) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const obj = JSON.parse(trimmed) as JournalEntry & { _pending?: boolean };
      obj.capital_allocated = obj.capital_allocated ?? obj.size_usdc;
      // Track pending state BEFORE normalizing (so stats can separate).
      const isPending = (obj.pnl === null || obj.pnl === undefined)
        || (obj.won === null || obj.won === undefined);
      obj._pending = isPending;
      // Normalize null/undefined fields so frontend .toFixed() never crashes.
      if (obj.pnl === null || obj.pnl === undefined || Number.isNaN(obj.pnl as number)) {
        obj.pnl = 0 as unknown as number;
      }
      if (obj.won === null || obj.won === undefined) {
        obj.won = false;
      }
      if (obj.exit_price === null || obj.exit_price === undefined) {
        obj.exit_price = 0 as unknown as number;
      }
      // FIX retroactivo: pnl es source of truth. Motor C tuvo bug histórico
      // donde partial sells a pérdida marcaban won=True. Rewrite: won = (pnl > 0).
      // Solo para entries con pnl no-cero (preserva pending/unresolved).
      if (!isPending && typeof obj.pnl === 'number' && obj.pnl !== 0) {
        obj.won = obj.pnl > 0;
      }
      entries.push(obj);
    } catch {
      // skip malformed lines
    }
  }
  return entries;
}

async function readAutoJournal(localPath: string, bundledPath?: string): Promise<AutoBtcEntry[]> {
  const filePath = fs.existsSync(localPath) ? localPath : (bundledPath && fs.existsSync(bundledPath) ? bundledPath : null);
  if (!filePath) return [];

  const raw: AutoBtcEntry[] = [];
  const rl = readline.createInterface({
    input: fs.createReadStream(filePath, { encoding: 'utf8' }),
    crlfDelay: Infinity,
  });
  for await (const line of rl) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      raw.push(JSON.parse(trimmed) as AutoBtcEntry);
    } catch {
      // skip malformed lines
    }
  }
  // Dedup: keep first resolved entry per (title, outcome)
  const seen = new Set<string>();
  return raw.filter(e => {
    if (!e.outcome) return true; // keep pending
    const key = `${e.title?.slice(0, 55)}|${e.outcome}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

// Keep backward compat alias
async function readAutoBtcJournal(): Promise<AutoBtcEntry[]> {
  return readAutoJournal(AUTO_BTC_JOURNAL, AUTO_BTC_JOURNAL_BUNDLED);
}

/** Convert resolved auto-strategy entries to JournalEntry format for unified trade log */
function autoEntriesToJournalEntries(entries: AutoBtcEntry[], leader: string): JournalEntry[] {
  return entries
    .filter(e => e.outcome === 'WIN' || e.outcome === 'LOSS')
    .map(e => ({
      ts: e.ts,
      leader,
      market_type: 'crypto',
      token_id: `${leader}-${e.ts}`,
      title: e.title ?? '',
      entry_price: e.entry_price ?? 0,
      exit_price: e.outcome === 'WIN' ? 1.0 : 0.0,
      size_usdc: e.stake ?? 0,
      pnl: e.pnl ?? 0,
      won: e.outcome === 'WIN',
      capital_allocated: e.stake ?? 0,
    }));
}

/** Read motor_c_journal.jsonl and return maps of live_buy entries and live resolves.
 *  The join key between live_buy and journal.jsonl is: live_buy.cheap_token === journal.token_id.
 */
async function readMotorCJournal(): Promise<{
  /** slug → resolve record for all LIVE motor_c_resolve events */
  liveResolves: Map<string, { slug: string; pnl: number; won: boolean; asset: string; entry_ask: number; ts: number; stake: number }>;
  /** slug → live_buy record */
  liveBuys: Map<string, { slug: string; cheap_token: string; condition_id: string; entry_ask: number; ts: number; stake: number; asset: string }>;
}> {
  const liveResolves = new Map<string, { slug: string; pnl: number; won: boolean; asset: string; entry_ask: number; ts: number; stake: number }>();
  const liveBuys = new Map<string, { slug: string; cheap_token: string; condition_id: string; entry_ask: number; ts: number; stake: number; asset: string }>();

  if (!fs.existsSync(MOTOR_C_JOURNAL)) return { liveResolves, liveBuys };

  const rl = readline.createInterface({
    input: fs.createReadStream(MOTOR_C_JOURNAL, { encoding: 'utf8' }),
    crlfDelay: Infinity,
  });

  for await (const line of rl) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const r = JSON.parse(trimmed);
      const slug: string = r.slug ?? '';
      if (!slug) continue;

      if (r.event === 'motor_c_live_buy' && !liveBuys.has(slug)) {
        const cheapToken: string = r.cheap_token ?? '';
        liveBuys.set(slug, {
          slug,
          cheap_token: cheapToken,
          condition_id: r.condition_id ?? '',
          entry_ask: r.entry_ask ?? 0,
          ts: r.ts ?? 0,
          stake: r.stake ?? 0,
          asset: r.asset ?? '?',
        });

      } else if (r.event === 'motor_c_resolve' && (r.mode ?? '').toUpperCase() === 'LIVE') {
        liveResolves.set(slug, {
          slug,
          pnl: r.pnl ?? 0,
          won: !!r.cheap_won,
          asset: r.asset ?? '?',
          entry_ask: r.entry_ask ?? 0,
          ts: r.ts ?? 0,
          stake: 0, // filled from liveBuys below
        });
      }
    } catch { /* skip malformed lines */ }
  }

  // Attach stake from live_buy to resolves
  for (const [slug, res] of liveResolves) {
    const buy = liveBuys.get(slug);
    if (buy) res.stake = buy.stake;
  }

  return { liveResolves, liveBuys };
}

async function readJournal(): Promise<JournalEntry[]> {
  const isLocal = fs.existsSync(JOURNAL_PATH_LOCAL);
  const journalPath = isLocal ? JOURNAL_PATH_LOCAL : JOURNAL_PATH_BUNDLED;

  const entries = await readJournalFile(journalPath);

  // NOTE: auto_btc_journal uses a different schema (outcome/stake instead of won/size_usdc).
  // Do NOT merge it here — mixing schemas corrupts computeStats() (won=undefined → loss).
  // AUTO_BTC stats are computed correctly and separately in computeStrategyBreakdown().

  // Dedup: skip duplicate entries for the same (title, won) to fix double-log bug
  const seen = new Set<string>();
  const deduped = entries.filter(e => {
    if (e.won == null) return true; // keep pending entries
    const key = `${e.title?.slice(0, 55)}|${e.won}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });

  // Motor C dedup: Motor C writes an OPEN entry (pnl=null→pending) to journal.jsonl,
  // but writes the CLOSE (motor_c_resolve) only to motor_c_journal.jsonl.
  // The join key is: journal.token_id === motor_c_live_buy.cheap_token.
  // We read motor_c_journal.jsonl to find which cheap_tokens have been resolved,
  // drop those phantom pending entries, then inject real resolved JournalEntry objects.
  const { liveResolves, liveBuys } = await readMotorCJournal();

  // Set of token_ids (cheap_tokens) that are resolved in motor_c_journal.jsonl
  const resolvedCheapTokens = new Set<string>();
  for (const [slug] of liveResolves) {
    const buy = liveBuys.get(slug);
    if (buy?.cheap_token) resolvedCheapTokens.add(buy.cheap_token);
  }

  // Also collect any Motor C entries already closed within journal.jsonl itself (legacy path)
  const motorCClosedTokens = new Set(
    deduped
      .filter(e => (e.strategy === 'MOTOR_C' || e.leader === 'motor_c') && !(e as JournalEntry & { _pending?: boolean })._pending && e.token_id)
      .map(e => e.token_id)
  );

  const filteredEntries = deduped.filter(e => {
    if ((e.strategy === 'MOTOR_C' || e.leader === 'motor_c') && (e as JournalEntry & { _pending?: boolean })._pending && e.token_id) {
      // Drop if resolved inside journal.jsonl (legacy) OR resolved in motor_c_journal.jsonl
      if (motorCClosedTokens.has(e.token_id)) return false;
      if (resolvedCheapTokens.has(e.token_id)) return false;
    }
    return true;
  });

  // Build proper JournalEntry objects for each LIVE resolved Motor C trade
  const motorCResolvedEntries: JournalEntry[] = [];
  for (const [slug, res] of liveResolves) {
    const buy = liveBuys.get(slug);
    motorCResolvedEntries.push({
      ts: res.ts,
      leader: 'motor_c',
      strategy: 'MOTOR_C',
      market_type: 'crypto',
      token_id: buy?.cheap_token ?? slug,
      title: `${res.asset} UpDown (Motor C LIVE)`,
      entry_price: res.entry_ask,
      exit_price: res.won ? 1.0 : 0.0,
      size_usdc: res.stake > 0 ? res.stake : Math.abs(res.pnl),
      pnl: res.pnl,
      won: res.won,
      p_win_estimated: res.entry_ask,
      capital_allocated: res.stake > 0 ? res.stake : Math.abs(res.pnl),
    } as JournalEntry);
  }

  const allEntries = [...filteredEntries, ...motorCResolvedEntries];
  allEntries.sort((a, b) => a.ts - b.ts);
  return allEntries;
}

const ALL_STRATEGIES = [
  'WEEKLY_CRYPTO', 'DAILY_BTC',
  'AUTO_BTC', 'AUTO_ETH', 'AUTO_SOL', 'AUTO_XRP',
  'GENGAR', 'GENGAR_ELITE', 'LAT_ARB',
  'LSE_LIVE', 'VATIC', 'PATTERN',
  'MOTOR_C', // ← al final: se renderiza en sección "EXPERIMENTAL" aparte del core
] as const;

function leaderToStrategy(leader: string): string | null {
  if (!leader || leader === '?') return null; // pending auto_btc — handled separately
  const l = leader.toLowerCase();
  if (l === 'unknown' || l === 'swisstony') return 'GENGAR';
  if (l.startsWith('elite_')) return 'GENGAR_ELITE';
  if (l === 'motor_c') return 'MOTOR_C';
  if (l === 'lse' || l === 'lse_live') return 'LSE_LIVE';
  if (l.startsWith('gengar_top') || l.startsWith('rank')) return 'GENGAR';
  return null; // unrecognized — skip from journal strategy breakdown
}

function computeStrategyBreakdown(
  trades: JournalEntry[],
  autoBtcRaw: AutoBtcEntry[],
  autoEthRaw: AutoBtcEntry[] = [],
  autoSolRaw: AutoBtcEntry[] = [],
  autoXrpRaw: AutoBtcEntry[] = [],
): StrategyRow[] {
  const map = new Map<string, { wins: number; losses: number; pending: number; pnl: number; stakes: number[] }>();

  for (const s of ALL_STRATEGIES) {
    map.set(s, { wins: 0, losses: 0, pending: 0, pnl: 0, stakes: [] });
  }

  // Map journal.jsonl trades
  for (const t of trades) {
    // Skip bogus double-journal entries: Motor C positions mis-attributed to GENGAR by
    // copy_trader's loss paths. These have won=false but pnl>0 — mathematically impossible
    // for a real loss. They are copy_trader incorrectly scanning Motor C positions.
    if (t.won === false && typeof t.pnl === 'number' && t.pnl > 0) continue;

    // If trade has a direct strategy tag (WEEKLY_CRYPTO, DAILY_BTC, etc.), use it directly.
    // PERO: leader='motor_c' SIEMPRE manda — atrapa Motor C entries viejas que
    // copy_trader pudo mis-tagear como strategy='GENGAR' en el journal.
    let strategy: string | null = null;
    const leaderLower = (t.leader ?? '').toLowerCase();
    if (leaderLower === 'motor_c' || leaderLower.startsWith('motor_c')) {
      strategy = 'MOTOR_C';
    } else if (t.strategy && map.has(t.strategy)) {
      strategy = t.strategy;
    } else {
      strategy = leaderToStrategy(t.leader ?? '');
    }
    if (!strategy) continue;
    const row = map.get(strategy)!;
    const isPending = (t as JournalEntry & { _pending?: boolean })._pending;
    if (isPending) {
      row.pending++;
    } else if (t.won) {
      row.wins++;
      if (typeof t.pnl === 'number' && !Number.isNaN(t.pnl)) row.pnl += t.pnl;
    } else {
      row.losses++;
      if (typeof t.pnl === 'number' && !Number.isNaN(t.pnl)) row.pnl += t.pnl;
    }
    row.stakes.push(t.size_usdc ?? 0);
  }

  // Helper to map auto_*_journal.jsonl entries into a strategy row
  function mapAutoEntries(entries: AutoBtcEntry[], strategyName: string) {
    const row = map.get(strategyName)!;
    for (const e of entries) {
      if (e.outcome === 'WIN') {
        row.wins++;
        row.pnl += e.pnl ?? 0;
      } else if (e.outcome === 'LOSS') {
        row.losses++;
        row.pnl += e.pnl ?? 0;
      } else {
        row.pending++;
      }
      row.stakes.push(e.stake ?? 0);
    }
  }

  mapAutoEntries(autoBtcRaw, 'AUTO_BTC');
  mapAutoEntries(autoEthRaw, 'AUTO_ETH');
  mapAutoEntries(autoSolRaw, 'AUTO_SOL');
  mapAutoEntries(autoXrpRaw, 'AUTO_XRP');

  const result: StrategyRow[] = [];
  for (const name of ALL_STRATEGIES) {
    const r = map.get(name)!;
    const closed = r.wins + r.losses;
    const win_rate = closed > 0 ? r.wins / closed : 0;
    const avg_stake = r.stakes.length > 0
      ? r.stakes.reduce((a, b) => a + b, 0) / r.stakes.length
      : 0;
    const budget       = MODULE_BUDGETS[name] ?? 0;
    const deployed_est = r.pending * avg_stake;
    result.push({
      name,
      wins: r.wins,
      losses: r.losses,
      pending: r.pending,
      pnl: r.pnl,
      win_rate,
      avg_stake,
      active: true,
      budget,
      deployed_est,
    });
  }
  return result;
}

function computeStats(trades: JournalEntry[], depositEvents?: DepositEvent[]): JournalStats {
  // Only count RESOLVED trades (_pending flag marked on parse, pre-normalization).
  const resolved = trades.filter(t => !(t as JournalEntry & { _pending?: boolean })._pending);
  const wins    = resolved.filter(t => t.won).length;
  const losses  = resolved.filter(t => !t.won).length;
  const total_trades = resolved.length;
  const total_pnl = resolved.reduce((acc, t) => {
    if (typeof t.pnl === 'number' && !Number.isNaN(t.pnl)) return acc + t.pnl;
    return acc;
  }, 0);
  const win_rate = total_trades > 0 ? wins / total_trades : 0;

  const by_type: Record<string, { wins: number; losses: number; pnl: number }> = {};
  for (const t of trades) {
    const mt = t.market_type ?? 'unknown';
    if (!by_type[mt]) by_type[mt] = { wins: 0, losses: 0, pnl: 0 };
    const isPending = (t as JournalEntry & { _pending?: boolean })._pending;
    if (isPending) continue;  // don't count pending
    if (t.won) by_type[mt].wins++;
    else by_type[mt].losses++;
    if (typeof t.pnl === 'number' && !Number.isNaN(t.pnl)) {
      by_type[mt].pnl += t.pnl;
    }
  }

  // FRESH START 2026-04-09 00:00 local — seed = CLOB cash + positions at reset.
  // Only count trades AFTER reset. Curve grows from new trades + liveBalance
  // (which comes from /api/wallet-value = CLOB cash + open positions).
  const RESET_TS = 1775710800;  // 2026-04-09 00:00 local (epoch)
  const FRESH_SEED = 170.00;   // CLOB $132.74 + native USDC $0.95 + positions $36.32

  const postResetTrades = trades.filter(t => t.ts >= RESET_TS);

  // Merge deposit events (after reset) into the balance history so the curve
  // clearly shows jumps from deposits vs organic trading growth.
  const postResetDeposits = (depositEvents ?? []).filter(d => d.ts >= RESET_TS);

  // Build a unified timeline of trade + deposit events, sorted by ts
  type TimelineEvent =
    | { kind: 'trade'; t: JournalEntry }
    | { kind: 'deposit'; d: DepositEvent };
  const timeline: TimelineEvent[] = [
    ...postResetTrades.map(t => ({ kind: 'trade' as const, t })),
    ...postResetDeposits.map(d => ({ kind: 'deposit' as const, d })),
  ].sort((a, b) => {
    const ta = a.kind === 'trade' ? a.t.ts : a.d.ts;
    const tb = b.kind === 'trade' ? b.t.ts : b.d.ts;
    return ta - tb;
  });

  const balance_history: BalancePoint[] = [];
  let running = FRESH_SEED;
  balance_history.push({ ts: RESET_TS, balance: FRESH_SEED });

  for (const ev of timeline) {
    if (ev.kind === 'trade') {
      running += ev.t.pnl;
      balance_history.push({ ts: ev.t.ts, balance: running });
    } else {
      // Deposit: add a point BEFORE the jump (so the step is visible on the chart)
      balance_history.push({ ts: ev.d.ts - 1, balance: running });
      running += ev.d.amount;
      balance_history.push({
        ts: ev.d.ts,
        balance: running,
        is_deposit: true,
        deposit_amount: ev.d.amount,
        deposit_note: ev.d.note,
      });
    }
  }

  const initial_balance = FRESH_SEED;

  let peak_balance = initial_balance;
  let max_drawdown = 0;

  for (const pt of balance_history) {
    if (pt.balance > peak_balance) {
      peak_balance = pt.balance;
    } else {
      const dd = peak_balance - pt.balance;
      if (dd > max_drawdown) max_drawdown = dd;
    }
  }

  return {
    total_pnl, win_rate, total_trades, wins, losses, by_type,
    balance_history, initial_balance, peak_balance, max_drawdown,
  };
}

function computeXPData(trades: JournalEntry[]): XPData {
  let totalXP = 0;
  let fromWins = 0;
  let fromBigWins = 0;
  let fromUnderdogs = 0;
  let fromStreaks = 0;
  let currentStreak = 0;
  let firstTradeDone = false;

  for (const trade of trades) {
    if (!firstTradeDone && trade.won) {
      totalXP += 50;
      firstTradeDone = true;
    }

    if (trade.won) currentStreak++;
    else currentStreak = 0;

    const xp = xpForTrade(trade.won, trade.pnl, trade.entry_price, currentStreak);
    totalXP += xp;

    if (trade.won) {
      fromWins += 25;
      if (trade.pnl > 5) fromBigWins += 50;
      if (trade.entry_price < 0.40) fromUnderdogs += 100;
      if (currentStreak > 1) fromStreaks += (Math.min(currentStreak, 10) * 5);
    }
  }

  return {
    total_xp: totalXP,
    xp_breakdown: {
      from_wins: fromWins,
      from_big_wins: fromBigWins,
      from_underdogs: fromUnderdogs,
      from_streaks: fromStreaks,
      trade_count: trades.length * 10,
    },
  };
}

function validateBalanceHistory(history: BalancePoint[]): BalancePoint[] {
  if (history.length < 2) return history;

  const validated: BalancePoint[] = [history[0]];

  for (let i = 1; i < history.length; i++) {
    const prev = history[i - 1];
    const curr = history[i];

    const gapSeconds = curr.ts - prev.ts;
    const gapHours = gapSeconds / 3600;

    if (gapHours > 24 && gapHours < 8760) {
      const steps = Math.floor(gapHours / 24);
      for (let s = 1; s < steps; s++) {
        const frac = s / steps;
        validated.push({
          ts: prev.ts + frac * gapSeconds,
          balance: prev.balance + frac * (curr.balance - prev.balance),
        });
      }
    }

    validated.push(curr);
  }

  return validated;
}

function buildCapitalAllocatedMap(trades: JournalEntry[]): Record<string, number> {
  const map: Record<string, number> = {};
  for (const t of trades) {
    if (t.token_id) {
      map[t.token_id] = t.size_usdc;
    }
  }
  return map;
}

// ── Projections computation ───────────────────────────────────────────────────

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

function computeProjections(trades: JournalEntry[]): Projections {
  if (trades.length === 0) {
    const emptyScenario = { wr: 0, projected_pnl: 0, growth_pct: 0 };
    return {
      daily: { trades_per_day: 0, pnl_per_day: 0, current_wr: 0 },
      daily_pnl: 0,
      weekly_pnl: 0,
      monthly_pnl: 0,
      annual_scenarios: { bear: emptyScenario, base: emptyScenario, bull: emptyScenario },
      weekly_breakdown: [],
      monthly_breakdown: [],
    };
  }

  const wins = trades.filter(t => t.won);
  const losses = trades.filter(t => !t.won);
  const p = trades.length > 0 ? wins.length / trades.length : 0;

  const avgWin  = wins.length > 0 ? wins.reduce((a, t) => a + Math.abs(t.pnl), 0) / wins.length : 1;
  const avgLoss = losses.length > 0 ? losses.reduce((a, t) => a + Math.abs(t.pnl), 0) / losses.length : 1;
  const b = avgLoss > 0 ? avgWin / avgLoss : 1;

  // Kelly fraction f* = (p*b - q) / b
  const q = 1 - p;
  const kellyFraction = clamp((p * b - q) / b, 0, 0.5);

  // Avg trades per day
  let tradesPerDay = 1;
  if (trades.length >= 2) {
    const daySpan = (trades[trades.length - 1].ts - trades[0].ts) / 86400;
    tradesPerDay = daySpan > 0 ? trades.length / daySpan : trades.length;
  }

  // Avg PnL per trade (used as base unit for annual projection)
  const avgPnlPerTrade = trades.length > 0
    ? trades.reduce((a, t) => a + t.pnl, 0) / trades.length
    : 0;

  // Avg daily PnL
  const byDay: Record<string, number> = {};
  for (const t of trades) {
    const day = new Date(t.ts * 1000).toISOString().slice(0, 10);
    byDay[day] = (byDay[day] ?? 0) + t.pnl;
  }
  const dayValues = Object.values(byDay);
  const pnlPerDay = dayValues.length > 0 ? dayValues.reduce((a, b) => a + b, 0) / dayValues.length : 0;

  // Realized PnL for recent windows using actual trade timestamps
  const nowSec = Date.now() / 1000;
  const daily_pnl  = trades
    .filter(t => nowSec - t.ts <= 86400)
    .reduce((a, t) => a + t.pnl, 0);
  const weekly_pnl = trades
    .filter(t => nowSec - t.ts <= 7 * 86400)
    .reduce((a, t) => a + t.pnl, 0);
  const monthly_pnl = trades
    .filter(t => nowSec - t.ts <= 30 * 86400)
    .reduce((a, t) => a + t.pnl, 0);

  // Annual projection using actual avg PnL/trade and trade rate:
  //   projected_pnl = avgPnlPerTrade * tradesPerDay * 365 * (wr / currentWR)
  // We also compute compound Kelly growth as growth_pct, but anchor the dollar
  // figure to the actual observed edge rather than a fixed $100 nominal.
  const annualTrades = tradesPerDay * 365;
  const kellyGrowth = (wr: number): { projected_pnl: number; growth_pct: number } => {
    const f = clamp(kellyFraction, 0.01, 0.5);
    const tpd = clamp(tradesPerDay, 0.1, 50);
    const pW = clamp(wr, 0.01, 0.99);
    const pL = 1 - pW;
    const winTrades = pW * 365 * tpd;
    const lossTrades = pL * 365 * tpd;
    const logG = winTrades * Math.log(Math.max(1e-10, 1 + f * b)) + lossTrades * Math.log(Math.max(1e-10, 1 - f));
    const G = Math.exp(clamp(logG, -10, 10));
    // Dollar projection: scale actual avg_pnl/trade by win-rate ratio vs current WR,
    // multiplied by annual trade count. This anchors to real observed data.
    const wrRatio = p > 0 ? wr / p : 1;
    const projected_pnl = avgPnlPerTrade * annualTrades * wrRatio;
    return {
      projected_pnl,
      growth_pct: (G - 1) * 100,
    };
  };

  const bearWR = Math.max(0.01, p - 0.08);
  const baseWR = p;
  const bullWR = Math.min(0.99, p + 0.08);

  const bearCalc = kellyGrowth(bearWR);
  const baseCalc = kellyGrowth(baseWR);
  const bullCalc = kellyGrowth(bullWR);

  // Weekly breakdown
  const byWeek: Record<string, JournalEntry[]> = {};
  for (const t of trades) {
    const d = new Date(t.ts * 1000);
    const jan1 = new Date(d.getFullYear(), 0, 1);
    const weekNum = Math.ceil(((d.getTime() - jan1.getTime()) / 86400000 + jan1.getDay() + 1) / 7);
    const key = `${d.getFullYear()}-W${weekNum.toString().padStart(2, '0')}`;
    if (!byWeek[key]) byWeek[key] = [];
    byWeek[key].push(t);
  }
  const weekly_breakdown: WeeklyBreakdownRow[] = Object.entries(byWeek)
    .sort(([a], [b]) => b.localeCompare(a))
    .slice(0, 12)
    .map(([week, ts]) => ({
      week,
      trades: ts.length,
      pnl: ts.reduce((a, t) => a + t.pnl, 0),
      wr: ts.length > 0 ? ts.filter(t => t.won).length / ts.length : 0,
    }));

  // Monthly breakdown
  const byMonth: Record<string, JournalEntry[]> = {};
  for (const t of trades) {
    const d = new Date(t.ts * 1000);
    const key = `${d.getFullYear()}-${(d.getMonth() + 1).toString().padStart(2, '0')}`;
    if (!byMonth[key]) byMonth[key] = [];
    byMonth[key].push(t);
  }
  const monthly_breakdown: MonthlyBreakdownRow[] = Object.entries(byMonth)
    .sort(([a], [b]) => b.localeCompare(a))
    .slice(0, 12)
    .map(([month, ts]) => ({
      month,
      trades: ts.length,
      pnl: ts.reduce((a, t) => a + t.pnl, 0),
      wr: ts.length > 0 ? ts.filter(t => t.won).length / ts.length : 0,
    }));

  return {
    daily: {
      trades_per_day: tradesPerDay,
      pnl_per_day: pnlPerDay,
      current_wr: p,
    },
    daily_pnl,
    weekly_pnl,
    monthly_pnl,
    annual_scenarios: {
      bear: { wr: bearWR, projected_pnl: bearCalc.projected_pnl, growth_pct: bearCalc.growth_pct },
      base: { wr: baseWR, projected_pnl: baseCalc.projected_pnl, growth_pct: baseCalc.growth_pct },
      bull: { wr: bullWR, projected_pnl: bullCalc.projected_pnl, growth_pct: bullCalc.growth_pct },
    },
    weekly_breakdown,
    monthly_breakdown,
  };
}

export async function GET() {
  // Load deposit ledger (always local — not proxied)
  const capitalBase = loadDeposits();

  // Try bot tunnel proxy first — returns raw journal array, run stats locally
  const botRes = await fetchFromBot('/api/journal');
  if (botRes?.ok) {
    try {
      const rawTrades = (await botRes.json()) as JournalEntry[];
      const trades = rawTrades.map(obj => ({
        ...obj,
        capital_allocated: obj.capital_allocated ?? obj.size_usdc,
      }));
      trades.sort((a, b) => a.ts - b.ts);
      const stats = computeStats(trades, capitalBase.deposits);
      const xp_data = computeXPData(trades);
      const balance_history_validated = validateBalanceHistory(stats.balance_history);
      const capital_allocated_per_position = buildCapitalAllocatedMap(trades);
      const projections = computeProjections(trades);
      const [autoBtcRaw, autoEthRaw, autoSolRaw, autoXrpRaw] = await Promise.all([
        readAutoBtcJournal(),
        readAutoJournal(AUTO_ETH_JOURNAL),
        readAutoJournal(AUTO_SOL_JOURNAL),
        readAutoJournal(AUTO_XRP_JOURNAL),
      ]);
      const strategy_breakdown = computeStrategyBreakdown(trades, autoBtcRaw, autoEthRaw, autoSolRaw, autoXrpRaw);
      const allTrades = [
        ...trades,
        ...autoEntriesToJournalEntries(autoBtcRaw, 'AUTO_BTC'),
        ...autoEntriesToJournalEntries(autoEthRaw, 'AUTO_ETH'),
        ...autoEntriesToJournalEntries(autoSolRaw, 'AUTO_SOL'),
        ...autoEntriesToJournalEntries(autoXrpRaw, 'AUTO_XRP'),
      ].sort((a, b) => a.ts - b.ts);
      // Recalculate stats/projections from full trade set so curve & PnL include all strategies
      const allStats = computeStats(allTrades, capitalBase.deposits);
      const allXp    = computeXPData(allTrades);
      const allBhv   = validateBalanceHistory(allStats.balance_history);
      const allCap   = buildCapitalAllocatedMap(allTrades);
      const allProj  = computeProjections(allTrades);
      const capital_summary: CapitalSummary = {
        ...capitalBase,
        trading_pnl: allStats.total_pnl,
      };
      return NextResponse.json(
        { trades: allTrades, stats: allStats, xp_data: allXp, balance_history_validated: allBhv, capital_allocated_per_position: allCap, projections: allProj, strategy_breakdown, capital_summary },
        { headers: { 'Cache-Control': 'no-store' } },
      );
    } catch {
      // fall through to local read
    }
  }

  try {
    const [trades, autoBtcRaw, autoEthRaw, autoSolRaw, autoXrpRaw] = await Promise.all([
      readJournal(), readAutoBtcJournal(),
      readAutoJournal(AUTO_ETH_JOURNAL),
      readAutoJournal(AUTO_SOL_JOURNAL),
      readAutoJournal(AUTO_XRP_JOURNAL),
    ]);
    const stats  = computeStats(trades, capitalBase.deposits);
    const xp_data = computeXPData(trades);
    const balance_history_validated = validateBalanceHistory(stats.balance_history);
    const capital_allocated_per_position = buildCapitalAllocatedMap(trades);
    const projections = computeProjections(trades);
    const strategy_breakdown = computeStrategyBreakdown(trades, autoBtcRaw, autoEthRaw, autoSolRaw, autoXrpRaw);

    // Merge all strategies into one trade list, recalculate stats from it
    const allTrades = [
      ...trades,
      ...autoEntriesToJournalEntries(autoBtcRaw, 'AUTO_BTC'),
      ...autoEntriesToJournalEntries(autoEthRaw, 'AUTO_ETH'),
      ...autoEntriesToJournalEntries(autoSolRaw, 'AUTO_SOL'),
      ...autoEntriesToJournalEntries(autoXrpRaw, 'AUTO_XRP'),
    ].sort((a, b) => a.ts - b.ts);

    // stats/projections computed from ALL strategies so curve & PnL are accurate
    const allStats = computeStats(allTrades, capitalBase.deposits);
    const allXp    = computeXPData(allTrades);
    const allBhv   = validateBalanceHistory(allStats.balance_history);
    const allCap   = buildCapitalAllocatedMap(allTrades);
    const allProj  = computeProjections(allTrades);

    const capital_summary: CapitalSummary = {
      ...capitalBase,
      trading_pnl: allStats.total_pnl,
    };

    const response: JournalStatsResponse = {
      trades: allTrades,
      stats: allStats,
      xp_data: allXp,
      balance_history_validated: allBhv,
      capital_allocated_per_position: allCap,
      projections: allProj,
      strategy_breakdown,
      capital_summary,
    };

    return NextResponse.json(response, {
      headers: { 'Cache-Control': 'no-store' },
    });
  } catch (err) {
    console.error('[journal-stats] error:', err);
    const emptyScenario = { wr: 0, projected_pnl: 0, growth_pct: 0 };
    return NextResponse.json(
      {
        error: 'Failed to read journal',
        trades: [],
        stats: null,
        xp_data: { total_xp: 0, xp_breakdown: { from_wins: 0, from_big_wins: 0, from_underdogs: 0, from_streaks: 0, trade_count: 0 } },
        balance_history_validated: [],
        capital_allocated_per_position: {},
        projections: {
          daily: { trades_per_day: 0, pnl_per_day: 0, current_wr: 0 },
          daily_pnl: 0,
          weekly_pnl: 0,
          monthly_pnl: 0,
          annual_scenarios: { bear: emptyScenario, base: emptyScenario, bull: emptyScenario },
          weekly_breakdown: [],
          monthly_breakdown: [],
        },
        strategy_breakdown: [],
      },
      { status: 500 }
    );
  }
}
