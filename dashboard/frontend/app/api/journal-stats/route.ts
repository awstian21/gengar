import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import readline from 'readline';
import { xpForTrade } from '@/lib/xpSystem';

export interface JournalEntry {
  ts: number;
  leader: string;
  market_type: string;
  token_id: string;
  title: string;
  entry_price: number;
  exit_price: number;
  size_usdc: number;
  pnl: number;
  won: boolean;
  p_win_estimated?: number;
  capital_allocated?: number;
}

export interface BalancePoint {
  ts: number;
  balance: number;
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
  annual_scenarios: {
    bear: { wr: number; projected_pnl: number; growth_pct: number };
    base: { wr: number; projected_pnl: number; growth_pct: number };
    bull: { wr: number; projected_pnl: number; growth_pct: number };
  };
  weekly_breakdown: WeeklyBreakdownRow[];
  monthly_breakdown: MonthlyBreakdownRow[];
}

export interface JournalStatsResponse {
  trades: JournalEntry[];
  stats: JournalStats;
  xp_data: XPData;
  balance_history_validated: BalancePoint[];
  capital_allocated_per_position: Record<string, number>;
  projections: Projections;
}

// Try local engine path first (dev), fall back to bundled snapshot (Vercel)
const JOURNAL_PATH_LOCAL = path.join('D:', 'claude', 'polybot', 'logs', 'journal.jsonl');
const JOURNAL_PATH_BUNDLED = path.join(process.cwd(), 'public', 'data', 'journal.jsonl');

async function readJournal(): Promise<JournalEntry[]> {
  const journalPath = fs.existsSync(JOURNAL_PATH_LOCAL) ? JOURNAL_PATH_LOCAL : JOURNAL_PATH_BUNDLED;
  if (!fs.existsSync(journalPath)) return [];

  const entries: JournalEntry[] = [];
  const rl = readline.createInterface({
    input: fs.createReadStream(journalPath, { encoding: 'utf8' }),
    crlfDelay: Infinity,
  });

  for await (const line of rl) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    try {
      const obj = JSON.parse(trimmed) as JournalEntry;
      obj.capital_allocated = obj.capital_allocated ?? obj.size_usdc;
      entries.push(obj);
    } catch {
      // skip malformed lines
    }
  }

  entries.sort((a, b) => a.ts - b.ts);
  return entries;
}

function computeStats(trades: JournalEntry[]): JournalStats {
  const wins    = trades.filter(t => t.won).length;
  const losses  = trades.filter(t => !t.won).length;
  const total_trades = trades.length;
  const total_pnl    = trades.reduce((acc, t) => acc + t.pnl, 0);
  const win_rate     = total_trades > 0 ? wins / total_trades : 0;

  const by_type: Record<string, { wins: number; losses: number; pnl: number }> = {};
  for (const t of trades) {
    const mt = t.market_type ?? 'unknown';
    if (!by_type[mt]) by_type[mt] = { wins: 0, losses: 0, pnl: 0 };
    if (t.won) by_type[mt].wins++;
    else by_type[mt].losses++;
    by_type[mt].pnl += t.pnl;
  }

  // Original seed capital was $100 USDC. The $100 deposit on 2026-04-08 is NOT
  // a trade — it shouldn't inflate the historical curve. The chart appends
  // liveBalance (from WS heartbeat, currently ~$150) as the final point,
  // which naturally shows the jump from the deposit.
  const ORIGINAL_SEED = 100.0;
  const initial_balance = ORIGINAL_SEED;

  const balance_history: BalancePoint[] = [];
  let running = initial_balance;
  balance_history.push({
    ts: trades.length > 0 ? trades[0].ts - 1 : Date.now() / 1000,
    balance: initial_balance,
  });

  // Deposits: capital injections that aren't trades
  const DEPOSITS: Array<{ ts: number; amount: number }> = [
    { ts: 1775705296, amount: 100.96 },  // 2026-04-08 22:28 local — $100 from Polymarket Safe
  ];

  let depositIdx = 0;
  for (const t of trades) {
    // Insert any deposits that happened before this trade
    while (depositIdx < DEPOSITS.length && DEPOSITS[depositIdx].ts <= t.ts) {
      running += DEPOSITS[depositIdx].amount;
      balance_history.push({ ts: DEPOSITS[depositIdx].ts, balance: running });
      depositIdx++;
    }
    running += t.pnl;
    balance_history.push({ ts: t.ts, balance: running });
  }
  // Any deposits after last trade
  while (depositIdx < DEPOSITS.length) {
    running += DEPOSITS[depositIdx].amount;
    balance_history.push({ ts: DEPOSITS[depositIdx].ts, balance: running });
    depositIdx++;
  }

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

  // Avg daily PnL
  const totalPnl = trades.reduce((a, t) => a + t.pnl, 0);
  const byDay: Record<string, number> = {};
  for (const t of trades) {
    const day = new Date(t.ts * 1000).toISOString().slice(0, 10);
    byDay[day] = (byDay[day] ?? 0) + t.pnl;
  }
  const dayValues = Object.values(byDay);
  const pnlPerDay = dayValues.length > 0 ? dayValues.reduce((a, b) => a + b, 0) / dayValues.length : 0;

  // Kelly compound growth: G = (1+f*b)^(p*365*tpd) * (1-f)^((1-p)*365*tpd)
  const kellyGrowth = (wr: number): { projected_pnl: number; growth_pct: number } => {
    const f = clamp(kellyFraction, 0.01, 0.5);
    const tpd = clamp(tradesPerDay, 0.1, 50);
    const pW = clamp(wr, 0.01, 0.99);
    const pL = 1 - pW;
    const winTrades = pW * 365 * tpd;
    const lossTrades = pL * 365 * tpd;
    const logG = winTrades * Math.log(Math.max(1e-10, 1 + f * b)) + lossTrades * Math.log(Math.max(1e-10, 1 - f));
    const G = Math.exp(clamp(logG, -10, 10));
    const baseCap = 100;
    return {
      projected_pnl: baseCap * (G - 1),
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
  try {
    const trades = await readJournal();
    const stats  = computeStats(trades);
    const xp_data = computeXPData(trades);
    const balance_history_validated = validateBalanceHistory(stats.balance_history);
    const capital_allocated_per_position = buildCapitalAllocatedMap(trades);
    const projections = computeProjections(trades);

    const response: JournalStatsResponse = {
      trades,
      stats,
      xp_data,
      balance_history_validated,
      capital_allocated_per_position,
      projections,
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
          annual_scenarios: { bear: emptyScenario, base: emptyScenario, bull: emptyScenario },
          weekly_breakdown: [],
          monthly_breakdown: [],
        },
      },
      { status: 500 }
    );
  }
}
