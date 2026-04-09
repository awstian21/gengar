'use client';
import { useEffect, useRef, useState } from 'react';
import { computeXPState, RANK_SYSTEM, XP_CONFIG, type RankKey } from '@/lib/xpSystem';

interface XPState {
  totalXP: number;
  level: number;
  rank: RankKey;
  xpToNextLevel: number;
  xpProgress: number;
  title: string;
}

interface Props {
  xpState: XPState;
  onLevelUp?: (newLevel: number) => void;
}

const LS_KEY = 'gengar_xp_v1';

// Stand-alone XP bar with passive ticker and level-up animation
export default function XPBar({ xpState, onLevelUp }: Props) {
  // Mount gate: xpState is eagerly loaded from localStorage on the client, so
  // SSR renders E-rank/0 XP and the client immediately diverges. Render the
  // placeholder until mounted to match the server HTML, then swap in real.
  const [mounted, setMounted] = useState(false);
  useEffect(() => { setMounted(true); }, []);

  const [flash, setFlash] = useState(false);
  const [floatText, setFloatText] = useState<string | null>(null);
  const prevLevelRef = useRef(xpState.level);
  const prevXPRef = useRef(xpState.totalXP);

  // Detect level up
  useEffect(() => {
    if (xpState.level > prevLevelRef.current) {
      setFlash(true);
      setFloatText(`LEVEL UP! LV${xpState.level}`);
      onLevelUp?.(xpState.level);
      const t1 = setTimeout(() => setFlash(false), 1200);
      const t2 = setTimeout(() => setFloatText(null), 2000);
      return () => { clearTimeout(t1); clearTimeout(t2); };
    }
    prevLevelRef.current = xpState.level;
  }, [xpState.level, onLevelUp]);

  // Show float text on any XP gain
  useEffect(() => {
    if (xpState.totalXP > prevXPRef.current && xpState.level === prevLevelRef.current) {
      const gained = xpState.totalXP - prevXPRef.current;
      setFloatText(`+${gained} XP`);
      const t = setTimeout(() => setFloatText(null), 1500);
      prevXPRef.current = xpState.totalXP;
      return () => clearTimeout(t);
    }
    prevXPRef.current = xpState.totalXP;
  }, [xpState.totalXP, xpState.level]);

  // Use default E-rank/0-XP on server + first client render to match SSR.
  const shown = mounted ? xpState : { rank: 'E' as RankKey, level: 0, totalXP: 0, xpProgress: 0, xpToNextLevel: 0, title: '' };
  const rankData = RANK_SYSTEM[shown.rank];

  return (
    <div
      className="flex items-center gap-2 px-2 py-1 relative"
      style={{ minWidth: '280px' }}
    >
      {/* Level-up flash overlay */}
      {flash && (
        <div className="level-up-flash absolute inset-0 pointer-events-none" />
      )}

      {/* Float text */}
      {floatText && (
        <div
          style={{
            position: 'absolute',
            top: '-1.5rem',
            left: '50%',
            transform: 'translateX(-50%)',
            fontSize: '0.625rem',
            color: '#00FF88',
            fontFamily: '"JetBrains Mono", monospace',
            fontWeight: 700,
            textShadow: '0 0 8px #00FF88',
            animation: 'float-up 1.5s ease-out forwards',
            whiteSpace: 'nowrap',
            pointerEvents: 'none',
            zIndex: 50,
          }}
        >
          {floatText}
        </div>
      )}

      {/* Rank badge */}
      <div
        className={`rank-badge rank-${shown.rank}`}
        title={`${rankData.label} — ${rankData.title}`}
      >
        {shown.rank}
      </div>

      {/* Level pill */}
      <span className="text-2xs font-mono font-bold text-terminal-muted shrink-0">
        LV{shown.level}
      </span>

      {/* XP Bar */}
      <div className="flex-1 flex flex-col gap-0.5">
        <div className="xp-progress-bar flex-1" style={{ height: '4px' }}>
          <div
            className="xp-progress-fill"
            style={{ width: `${shown.xpProgress * 100}%` }}
          />
        </div>
        <div className="flex justify-between" style={{ fontSize: '0.45rem', fontFamily: 'monospace', color: 'rgba(0,255,65,0.4)' }}>
          <span>{shown.totalXP} XP</span>
          <span>{shown.xpToNextLevel > 0 ? `${shown.xpToNextLevel} to next` : 'MAX'}</span>
        </div>
      </div>

      {/* Rank title */}
      <span
        className="text-3xs font-mono font-bold shrink-0"
        style={{ color: rankData.color, textShadow: `0 0 4px ${rankData.color}`, maxWidth: '80px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
      >
        {rankData.title}
      </span>
    </div>
  );
}

// ── Standalone XP persistence hook ───────────────────────────────────────────

export function useXPState() {
  const loadedRef = useRef(false);
  // SSR-safe: always start at 0 so server and client first render match.
  // localStorage is read in a post-mount effect below.
  const [totalXP, setTotalXP] = useState<number>(0);
  const passiveTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Post-mount: hydrate from localStorage first (instant), then from server
  // (may have a higher value). Both keys checked for v1→v2 migration.
  useEffect(() => {
    if (loadedRef.current) return;
    loadedRef.current = true;
    try {
      const v1 = localStorage.getItem(LS_KEY);
      const v2 = localStorage.getItem('gengar_xp_v2');
      let best = 0;
      if (v1) { const p = JSON.parse(v1); best = Math.max(best, p.totalXP ?? p.xp ?? 0); }
      if (v2) { const p = JSON.parse(v2); best = Math.max(best, p.xp ?? p.totalXP ?? 0); }
      if (best > 0) setTotalXP(prev => Math.max(prev, best));
    } catch { /* ignore */ }
    fetch('/api/xp').then(r => r.json()).then((data: { xp?: number }) => {
      if (typeof data.xp === 'number' && data.xp > 0) {
        setTotalXP(prev => Math.max(prev, data.xp!));
      }
    }).catch(() => {});
  }, []);

  // Persist whenever XP changes (but only after initial load)
  useEffect(() => {
    if (typeof window === 'undefined' || !loadedRef.current) return;
    // Save to BOTH keys for compat
    localStorage.setItem(LS_KEY, JSON.stringify({ totalXP }));
    localStorage.setItem('gengar_xp_v2', JSON.stringify({ xp: totalXP, level: computeXPState(totalXP).level, wins: 0, losses: 0, streak: 0, achievements: [] }));
    // Sync to server (fire-and-forget)
    fetch('/api/xp', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ xp: totalXP, level: computeXPState(totalXP).level, wins: 0, losses: 0, streak: 0, achievements: [] }),
    }).catch(() => {});
  }, [totalXP]);

  // Passive XP ticker: +2 XP per minute
  useEffect(() => {
    passiveTimerRef.current = setInterval(() => {
      setTotalXP(prev => prev + XP_CONFIG.TIME_PASSIVE_PER_MINUTE);
    }, 60_000);
    return () => {
      if (passiveTimerRef.current) clearInterval(passiveTimerRef.current);
    };
  }, []);

  const addXP = (amount: number) => {
    setTotalXP(prev => prev + amount);
  };

  const xpState = computeXPState(totalXP);

  return { xpState, addXP, totalXP };
}
