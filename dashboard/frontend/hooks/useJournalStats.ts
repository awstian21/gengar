'use client';
import { useState, useEffect, useCallback } from 'react';
import type { JournalEntry, JournalStats, BalancePoint, StrategyRow, Projections, CapitalSummary } from '@/app/api/journal-stats/route';

export type { JournalEntry, JournalStats, BalancePoint, StrategyRow, Projections, CapitalSummary };

export interface UseJournalStatsResult {
  trades: JournalEntry[];
  stats: JournalStats | null;
  balanceHistory: BalancePoint[];
  initialBalance: number;
  peakBalance: number;
  maxDrawdown: number;
  loading: boolean;
  error: string | null;
  strategyBreakdown: StrategyRow[];
  projections: Projections | null;
  capitalSummary: CapitalSummary | null;
  /** Call with live balance to correct the history curve */
  adjustWithLiveBalance: (liveBalance: number) => void;
}

const POLL_INTERVAL_MS = 30_000; // refresh every 30s

export function useJournalStats(): UseJournalStatsResult {
  const [trades, setTrades] = useState<JournalEntry[]>([]);
  const [stats, setStats] = useState<JournalStats | null>(null);
  const [balanceHistory, setBalanceHistory] = useState<BalancePoint[]>([]);
  const [liveBalanceOverride, setLiveBalanceOverride] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [strategyBreakdown, setStrategyBreakdown] = useState<StrategyRow[]>([]);
  const [projections, setProjections] = useState<Projections | null>(null);
  const [capitalSummary, setCapitalSummary] = useState<CapitalSummary | null>(null);

  const fetchStats = useCallback(async () => {
    try {
      const res = await fetch('/api/journal-stats', { cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json() as { trades: JournalEntry[]; stats: JournalStats; strategy_breakdown?: StrategyRow[]; projections?: Projections; capital_summary?: CapitalSummary };
      setTrades(data.trades);
      setStats(data.stats);
      setStrategyBreakdown(data.strategy_breakdown ?? []);
      if (data.projections) setProjections(data.projections);
      if (data.capital_summary) setCapitalSummary(data.capital_summary);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Fetch failed');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStats();
    const id = setInterval(fetchStats, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [fetchStats]);

  // Recompute balance history when stats or live balance changes
  useEffect(() => {
    if (!stats) { setBalanceHistory([]); return; }

    // If we have a live balance override, recalibrate the history
    if (liveBalanceOverride !== null) {
      const inferredInitial = liveBalanceOverride - stats.total_pnl;
      const history: BalancePoint[] = [];
      if (trades.length > 0) {
        history.push({ ts: trades[0].ts - 1, balance: inferredInitial });
      }
      let running = inferredInitial;
      for (const t of trades) {
        running += t.pnl;
        history.push({ ts: t.ts, balance: running });
      }
      setBalanceHistory(history);
    } else {
      setBalanceHistory(stats.balance_history);
    }
  }, [stats, trades, liveBalanceOverride]);

  const adjustWithLiveBalance = useCallback((liveBalance: number) => {
    setLiveBalanceOverride(liveBalance);
  }, []);

  const effectiveStats = stats ?? {
    total_pnl: 0,
    win_rate: 0,
    total_trades: 0,
    wins: 0,
    losses: 0,
    by_type: {},
    balance_history: [],
    initial_balance: 0,
    peak_balance: 0,
    max_drawdown: 0,
  };

  return {
    trades,
    stats,
    balanceHistory,
    initialBalance: effectiveStats.initial_balance,
    peakBalance: effectiveStats.peak_balance,
    maxDrawdown: effectiveStats.max_drawdown,
    loading,
    error,
    strategyBreakdown,
    projections,
    capitalSummary,
    adjustWithLiveBalance,
  };
}
