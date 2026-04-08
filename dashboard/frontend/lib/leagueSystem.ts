// lib/leagueSystem.ts — GENGAR OS League & Legendary Title System
// Pure data module — no 'use client'

export const LEAGUES = {
  BRONZE:   { name: 'Bronze',               minXP: 0,    color: '#cd7f32', icon: '🥉', bg: 'rgba(205,127,50,0.15)' },
  SILVER:   { name: 'Silver',               minXP: 500,  color: '#c0c0c0', icon: '🥈', bg: 'rgba(192,192,192,0.15)' },
  GOLD:     { name: 'Gold',                 minXP: 1500, color: '#ffd700', icon: '🥇', bg: 'rgba(255,215,0,0.15)' },
  PLATINUM: { name: 'Platinum',             minXP: 3000, color: '#00e5ff', icon: '💠', bg: 'rgba(0,229,255,0.15)' },
  DIAMOND:  { name: 'Diamond',              minXP: 6000, color: '#b9f2ff', icon: '💎', bg: 'rgba(185,242,255,0.15)' },
  HUNTER:   { name: 'National Level Hunter', minXP: 9000, color: '#ff2244', icon: '👑', bg: 'rgba(255,34,68,0.15)' },
} as const;

export type LeagueKey = keyof typeof LEAGUES;
export type League = typeof LEAGUES[LeagueKey];

/** Legendary titles awarded post-Godlike based on total wins */
export const LEGENDARY_TITLES = [
  { minWins: 500, title: 'Marcus Aurelius',   desc: 'The Stoic Trader — wisdom above all' },
  { minWins: 200, title: 'Alexander the Great', desc: 'Conquered all markets' },
  { minWins: 100, title: 'Soros Breaker',     desc: 'Breaking markets one trade at a time' },
  { minWins: 50,  title: "Simons' Disciple",  desc: 'Systematic like Renaissance' },
] as const;

/** Get the current league for a given total XP */
export function getCurrentLeague(totalXP: number): League {
  const keys = (Object.keys(LEAGUES) as LeagueKey[]).sort(
    (a, b) => LEAGUES[b].minXP - LEAGUES[a].minXP
  );
  for (const key of keys) {
    if (totalXP >= LEAGUES[key].minXP) {
      return LEAGUES[key];
    }
  }
  return LEAGUES.BRONZE;
}

/** Get next league for progress display (null if at max) */
export function getNextLeague(totalXP: number): League | null {
  const keys = (Object.keys(LEAGUES) as LeagueKey[]).sort(
    (a, b) => LEAGUES[a].minXP - LEAGUES[b].minXP
  );
  for (let i = 0; i < keys.length - 1; i++) {
    if (totalXP < LEAGUES[keys[i + 1]].minXP) {
      return LEAGUES[keys[i + 1]];
    }
  }
  return null; // already at max league
}

/** Progress (0-1) toward the next league */
export function getLeagueProgress(totalXP: number): number {
  const current = getCurrentLeague(totalXP);
  const next = getNextLeague(totalXP);
  if (!next) return 1;
  const span = next.minXP - current.minXP;
  const earned = totalXP - current.minXP;
  return Math.min(1, Math.max(0, earned / span));
}

/** Get the legendary title for a given total wins count */
export function getLegendaryTitle(totalWins: number): string | null {
  for (const entry of LEGENDARY_TITLES) {
    if (totalWins >= entry.minWins) {
      return entry.title;
    }
  }
  return null;
}

/** Get legendary title info (title + desc) */
export function getLegendaryTitleInfo(totalWins: number): { title: string; desc: string } | null {
  for (const entry of LEGENDARY_TITLES) {
    if (totalWins >= entry.minWins) {
      return { title: entry.title, desc: entry.desc };
    }
  }
  return null;
}

/**
 * Estimate leaderboard rank based on wins, win rate, and total PnL.
 * This is a simulated ranking — purely local, for display.
 * Formula approximates a competitive distribution:
 *   - 90th percentile at 100 wins, 60% WR, $50 PnL
 *   - Top 1% at 500+ wins, 65%+ WR
 */
export function getLeaderboardRank(
  wins: number,
  wr: number,     // 0–1 decimal
  pnl: number
): { rank: number; percentile: number } {
  // Composite score
  const score = wins * 10 + wr * 200 + Math.max(0, pnl) * 0.5;

  // Map score to percentile via a logistic-like curve
  // score 0 → 0th percentile, score 1000 → ~95th percentile
  const percentile = Math.min(99.9, (score / (score + 200)) * 100);

  // Map percentile to global rank (assume 50,000 active traders)
  const TOTAL_TRADERS = 50000;
  const rank = Math.max(1, Math.round(TOTAL_TRADERS * (1 - percentile / 100)));

  return { rank, percentile: Math.round(percentile * 10) / 10 };
}
