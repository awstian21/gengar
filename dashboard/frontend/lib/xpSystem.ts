// lib/xpSystem.ts — GENGAR OS XP Progression Engine
// Do NOT add 'use client' — pure data module, no React

export const XP_CONFIG = {
  TIME_PASSIVE_PER_MINUTE: 2,       // passive XP per minute in terminal
  TRADE_EXECUTED: 10,               // XP for any trade
  TRADE_WIN: 25,                    // XP for winning trade
  TRADE_WIN_STREAK_BONUS: 5,        // bonus per streak level
  BIG_WIN: 50,                      // trade > $5 pnl
  UNDERDOG_WIN: 100,                // win at < 40% entry price
  FIRST_TRADE: 50,                  // one-time first trade bonus
} as const;

// Level thresholds — XP needed to REACH that level (levels 0-10)
export const LEVEL_THRESHOLDS: readonly number[] = [
  0,      // level 0
  100,    // level 1
  250,    // level 2
  500,    // level 3
  900,    // level 4
  1500,   // level 5
  2500,   // level 6
  4000,   // level 7
  6000,   // level 8
  9000,   // level 9
  13000,  // level 10
] as const;

// Solo Leveling rank system (based on totalXP)
export const RANK_SYSTEM = {
  E: { min: 0,    max: 99,       label: 'E-Rank', color: '#666666', title: 'Rookie Hunter' },
  D: { min: 100,  max: 249,      label: 'D-Rank', color: '#4488ff', title: 'Iron Hunter' },
  C: { min: 250,  max: 499,      label: 'C-Rank', color: '#44ff88', title: 'Bronze Hunter' },
  B: { min: 500,  max: 899,      label: 'B-Rank', color: '#ffdd44', title: 'Silver Hunter' },
  A: { min: 900,  max: 1499,     label: 'A-Rank', color: '#ff8800', title: 'Gold Hunter' },
  S: { min: 1500, max: Infinity, label: 'S-Rank', color: '#ff2244', title: 'National Level Hunter' },
} as const;

export type RankKey = keyof typeof RANK_SYSTEM;

export interface XPState {
  totalXP: number;
  level: number;
  rank: RankKey;
  xpToNextLevel: number;
  xpProgress: number; // 0-1 fraction through current level
  title: string;
}

/** Compute full XP state from raw totalXP */
export function computeXPState(totalXP: number): XPState {
  const xp = Math.max(0, totalXP);

  // Determine level
  let level = 0;
  for (let i = LEVEL_THRESHOLDS.length - 1; i >= 0; i--) {
    if (xp >= LEVEL_THRESHOLDS[i]) {
      level = i;
      break;
    }
  }

  const maxLevel = LEVEL_THRESHOLDS.length - 1;
  const isMaxLevel = level >= maxLevel;

  const currentThreshold = LEVEL_THRESHOLDS[level] ?? 0;
  const nextThreshold = isMaxLevel ? currentThreshold : (LEVEL_THRESHOLDS[level + 1] ?? currentThreshold);

  const xpIntoLevel = xp - currentThreshold;
  const levelSpan = nextThreshold - currentThreshold;
  const xpProgress = isMaxLevel ? 1 : levelSpan > 0 ? Math.min(1, xpIntoLevel / levelSpan) : 0;
  const xpToNextLevel = isMaxLevel ? 0 : Math.max(0, nextThreshold - xp);

  // Determine rank
  let rank: RankKey = 'E';
  for (const [key, data] of Object.entries(RANK_SYSTEM) as [RankKey, typeof RANK_SYSTEM[RankKey]][]) {
    if (xp >= data.min && xp <= data.max) {
      rank = key;
      break;
    }
  }

  const title = RANK_SYSTEM[rank].title;

  return {
    totalXP: xp,
    level,
    rank,
    xpToNextLevel,
    xpProgress,
    title,
  };
}

/** Compute XP to award for a single trade */
export function xpForTrade(
  won: boolean,
  pnl: number,
  entryPrice: number,
  streak: number
): number {
  let xp = XP_CONFIG.TRADE_EXECUTED;

  if (won) {
    xp += XP_CONFIG.TRADE_WIN;

    // Streak bonus: streak * bonus per level (capped at 10 for sanity)
    const streakBonus = Math.min(streak, 10) * XP_CONFIG.TRADE_WIN_STREAK_BONUS;
    xp += streakBonus;

    // Big win bonus
    if (pnl > 5) {
      xp += XP_CONFIG.BIG_WIN;
    }

    // Underdog win: entry price < 40%
    if (entryPrice < 0.40) {
      xp += XP_CONFIG.UNDERDOG_WIN;
    }
  }

  return xp;
}

export interface LeagueInfo {
  league: string;
  color: string;
  icon: string;
  nextLeague: string;
  progress: number; // 0-1
}

const LEAGUE_TIERS = [
  { name: 'Bronze',    minXP: 0,    color: '#cd7f32', icon: 'B', nextName: 'Silver' },
  { name: 'Silver',    minXP: 500,  color: '#c0c0c0', icon: 'S', nextName: 'Gold' },
  { name: 'Gold',      minXP: 1500, color: '#ffd700', icon: 'G', nextName: 'Platinum' },
  { name: 'Platinum',  minXP: 3000, color: '#00e5ff', icon: 'P', nextName: 'Diamond' },
  { name: 'Diamond',   minXP: 6000, color: '#b9f2ff', icon: 'D', nextName: 'National' },
  { name: 'National Level Hunter', minXP: 9000, color: '#ff2244', icon: 'S', nextName: 'MAX' },
] as const;

/** Get league info including next-tier progress */
export function getLeagueInfo(totalXP: number): LeagueInfo {
  let currentIdx = 0;
  for (let i = LEAGUE_TIERS.length - 1; i >= 0; i--) {
    if (totalXP >= LEAGUE_TIERS[i].minXP) {
      currentIdx = i;
      break;
    }
  }

  const current = LEAGUE_TIERS[currentIdx];
  const isMax = currentIdx >= LEAGUE_TIERS.length - 1;
  const next = isMax ? null : LEAGUE_TIERS[currentIdx + 1];

  let progress = 1;
  if (!isMax && next) {
    const span = next.minXP - current.minXP;
    const earned = totalXP - current.minXP;
    progress = Math.min(1, earned / span);
  }

  return {
    league: current.name,
    color: current.color,
    icon: current.icon,
    nextLeague: isMax ? 'MAX' : (next?.name ?? 'MAX'),
    progress,
  };
}
