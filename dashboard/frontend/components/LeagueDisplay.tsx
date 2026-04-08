'use client';
import { useMemo } from 'react';
import { computeXPState, RANK_SYSTEM, type RankKey } from '@/lib/xpSystem';
import {
  getCurrentLeague,
  getNextLeague,
  getLeagueProgress,
  getLegendaryTitleInfo,
  getLeaderboardRank,
  LEAGUES,
} from '@/lib/leagueSystem';

// ── League ASCII symbol map — replaces emojis ─────────────────────────────────
// 🥉 → [B]  (Bronze)
// 🥈 → [S]  (Silver)
// 🥇 → [G]  (Gold)
// 💠 → [P]  (Platinum)
// 💎 → [D]  (Diamond)
// 👑 → [*]  (National Hunter)

const LEAGUE_SYMBOLS: Record<string, string> = {
  Bronze:                '[B]',
  Silver:                '[S]',
  Gold:                  '[G]',
  Platinum:              '[P]',
  Diamond:               '[D]',
  'National Level Hunter': '[*]',
};

// ── League color map — override forbidden cyan/gold from leagueSystem ─────────
// Gold was #ffd700 → #00FF88, Platinum was #00e5ff → #00CC33, Diamond was #b9f2ff → #88FF88

const LEAGUE_COLORS: Record<string, string> = {
  Bronze:                '#cd7f32',
  Silver:                '#c0c0c0',
  Gold:                  '#00FF88',
  Platinum:              '#00CC33',
  Diamond:               '#88FF88',
  'National Level Hunter': '#FF0040',
};

function getLeagueSymbol(name: string): string {
  return LEAGUE_SYMBOLS[name] ?? '[?]';
}

function getLeagueColor(name: string): string {
  return LEAGUE_COLORS[name] ?? '#00FF41';
}

interface Props {
  totalXP: number;
  wins: number;
  losses: number;
  totalPnl: number;
  winRate: number; // 0-1
}

function RankBadge({ rank }: { rank: RankKey }) {
  return (
    <div
      className={`rank-badge rank-${rank}`}
      style={{ width: '2.5rem', height: '2.5rem', fontSize: '0.875rem' }}
    >
      {rank}
    </div>
  );
}

function LeagueProgressBar({ progress, color }: { progress: number; color: string }) {
  return (
    <div className="xp-progress-bar w-full" style={{ height: '4px' }}>
      <div
        className="xp-progress-fill"
        style={{
          width: `${progress * 100}%`,
          background: `linear-gradient(90deg, ${color} 0%, ${color}88 100%)`,
          boxShadow: `0 0 8px ${color}66`,
        }}
      />
    </div>
  );
}

function ProgressSparkline({ totalXP }: { totalXP: number }) {
  const W = 200;
  const H = 32;
  const PAD = 4;

  const points = useMemo(() => {
    const pts: Array<{ x: number; y: number }> = [];
    for (let i = 0; i < 8; i++) {
      const frac = i / 7;
      const pastXP = totalXP * Math.pow(frac, 1.5);
      pts.push({ x: PAD + frac * (W - PAD * 2), y: pastXP });
    }
    return pts;
  }, [totalXP]);

  if (totalXP === 0) return null;

  const maxY = Math.max(...points.map(p => p.y), 1);
  const toSvgY = (xp: number) => PAD + (H - PAD * 2) * (1 - xp / maxY);

  const d = points.map((p, i) =>
    i === 0 ? `M ${p.x} ${toSvgY(p.y)}` : `L ${p.x} ${toSvgY(p.y)}`
  ).join(' ');

  return (
    <svg width={W} height={H} style={{ overflow: 'visible' }}>
      <path d={d} fill="none" stroke="#00FF41" strokeWidth="1.5"
        style={{ filter: 'drop-shadow(0 0 3px #00FF41)' }} />
      {points.map((p, i) => (
        <circle key={i} cx={p.x} cy={toSvgY(p.y)} r={i === points.length - 1 ? 3 : 1.5}
          fill={i === points.length - 1 ? '#00FF41' : '#00FF4166'}
          style={i === points.length - 1 ? { filter: 'drop-shadow(0 0 4px #00FF41)' } : {}} />
      ))}
    </svg>
  );
}

export default function LeagueDisplay({ totalXP, wins, losses, totalPnl, winRate }: Props) {
  const xpState = useMemo(() => computeXPState(totalXP), [totalXP]);
  const league = getCurrentLeague(totalXP);
  const nextLeague = getNextLeague(totalXP);
  const leagueProgress = getLeagueProgress(totalXP);
  const legendaryInfo = getLegendaryTitleInfo(wins);
  const { rank, percentile } = getLeaderboardRank(wins, winRate, totalPnl);
  const total = wins + losses;

  const leagueColor = getLeagueColor(league.name);
  const leagueSymbol = getLeagueSymbol(league.name);

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      {/* Header — no emoji, ASCII symbol */}
      <div className="flex items-center gap-2 px-3 py-2 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono font-black" style={{ color: leagueColor }}>
          {leagueSymbol}
        </span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">LEAGUE STATUS</span>
        <span className="ml-auto text-2xs font-mono text-terminal-muted">XP {totalXP}</span>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-3">

        {/* Rank + League hero row */}
        <div className="flex items-center gap-4">
          <RankBadge rank={xpState.rank} />
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 mb-1">
              <span
                className="text-sm font-mono font-black tracking-wider"
                style={{ color: RANK_SYSTEM[xpState.rank].color, textShadow: `0 0 8px ${RANK_SYSTEM[xpState.rank].color}` }}
              >
                {RANK_SYSTEM[xpState.rank].label}
              </span>
              <span className="text-2xs font-mono text-terminal-muted">LVL {xpState.level}</span>
            </div>
            <div className="text-2xs font-mono text-terminal-muted">{xpState.title}</div>
            {legendaryInfo && (
              <div className="text-2xs font-mono mt-0.5" style={{ color: '#00FF88', textShadow: '0 0 6px #00FF88' }}>
                {legendaryInfo.title}
              </div>
            )}
          </div>
          {/* League badge — ASCII symbol, no emoji */}
          <div className="flex flex-col items-center gap-1">
            <span className="text-2xl font-mono font-black" style={{ color: leagueColor }}>
              {leagueSymbol}
            </span>
            <span className="text-3xs font-mono font-bold" style={{ color: leagueColor }}>
              {league.name.toUpperCase()}
            </span>
          </div>
        </div>

        {/* XP Progress to next level */}
        <div className="space-y-1">
          <div className="flex justify-between text-3xs font-mono">
            <span className="text-terminal-muted">LEVEL {xpState.level}</span>
            <span className="text-terminal-muted">
              {xpState.xpToNextLevel > 0 ? `${xpState.xpToNextLevel} XP to LVL ${xpState.level + 1}` : 'MAX LEVEL'}
            </span>
          </div>
          <div className="xp-progress-bar">
            <div className="xp-progress-fill" style={{ width: `${xpState.xpProgress * 100}%` }} />
          </div>
        </div>

        {/* League progress to next tier */}
        {nextLeague && (
          <div className="terminal-border p-2 space-y-1">
            <div className="flex justify-between text-3xs font-mono">
              <span className="text-terminal-muted">LEAGUE PROGRESS</span>
              <span style={{ color: getLeagueColor(nextLeague.name) }}>
                {'[>]'} {nextLeague.name}
              </span>
            </div>
            <LeagueProgressBar progress={leagueProgress} color={leagueColor} />
            <div className="flex justify-between text-3xs font-mono text-terminal-muted">
              <span>{Math.round(leagueProgress * 100)}%</span>
              <span>{nextLeague.minXP - totalXP > 0 ? `${nextLeague.minXP - totalXP} XP needed` : 'READY!'}</span>
            </div>
          </div>
        )}

        {/* Global rank estimate */}
        <div className="terminal-border p-2">
          <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-2">ESTIMATED GLOBAL RANK</div>
          <div className="flex items-center gap-3">
            <div className="text-center">
              <div className="text-lg font-mono font-black text-matrix-hi" style={{ textShadow: '0 0 6px #00FF88' }}>
                #{rank.toLocaleString()}
              </div>
              <div className="text-3xs font-mono text-terminal-muted">GLOBAL</div>
            </div>
            <div className="h-8 w-px bg-terminal-border" />
            <div className="text-center">
              <div className="text-sm font-mono font-bold text-matrix">{percentile}%</div>
              <div className="text-3xs font-mono text-terminal-muted">PERCENTILE</div>
            </div>
            <div className="h-8 w-px bg-terminal-border" />
            <div className="flex-1 space-y-0.5">
              <div className="flex justify-between text-3xs font-mono">
                <span className="text-terminal-muted">Wins</span>
                <span className="text-matrix">{wins}</span>
              </div>
              <div className="flex justify-between text-3xs font-mono">
                <span className="text-terminal-muted">WR</span>
                <span className="text-matrix">{total > 0 ? (winRate * 100).toFixed(1) : '--'}%</span>
              </div>
              <div className="flex justify-between text-3xs font-mono">
                <span className="text-terminal-muted">PnL</span>
                <span className={totalPnl >= 0 ? 'text-matrix' : 'text-red-accent'}>
                  {totalPnl >= 0 ? '[+]' : '[-]'}${Math.abs(totalPnl).toFixed(2)}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* 7-day sparkline */}
        <div className="terminal-border p-2">
          <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-2">XP PROGRESSION (7D ESTIMATE)</div>
          <div className="flex justify-center">
            <ProgressSparkline totalXP={totalXP} />
          </div>
        </div>

        {/* All leagues reference — no emojis */}
        <div className="terminal-border p-2">
          <div className="text-3xs font-mono text-terminal-muted tracking-widest mb-2">LEAGUE TIERS</div>
          <div className="space-y-1">
            {(Object.entries(LEAGUES) as [string, typeof LEAGUES[keyof typeof LEAGUES]][]).map(([key, lg]) => {
              const isActive = league.name === lg.name;
              const lgColor = getLeagueColor(lg.name);
              const lgSymbol = getLeagueSymbol(lg.name);
              return (
                <div key={key} className="flex items-center gap-2" style={{ opacity: isActive ? 1 : 0.4 }}>
                  <span className="font-mono font-black text-2xs" style={{ color: lgColor, minWidth: '32px' }}>
                    {lgSymbol}
                  </span>
                  <span className="text-2xs font-mono font-bold" style={{ color: lgColor, minWidth: '80px' }}>
                    {lg.name}
                  </span>
                  <span className="text-3xs font-mono text-terminal-muted">{lg.minXP} XP</span>
                  {isActive && (
                    <span className="ml-auto text-3xs font-mono text-matrix">CURRENT</span>
                  )}
                </div>
              );
            })}
          </div>
        </div>

      </div>
    </div>
  );
}
