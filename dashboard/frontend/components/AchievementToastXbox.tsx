'use client';
import { useEffect, useRef, useState } from 'react';

export interface Achievement {
  id: string;
  title: string;
  description: string;
  icon: string;
  rarity: 'COMMON' | 'RARE' | 'EPIC' | 'LEGENDARY';
  xp: number;
}

interface ToastItem {
  achievement: Achievement;
  key: string;
  visible: boolean;
}

interface Props {
  achievements: Achievement[];
}

// ── Rarity colors — matrix green spectrum, no cyan, no gold ──────────────────
// COMMON = #00CC33, RARE = #00FF88, EPIC = #00FF41, LEGENDARY = #FF0040 (max impact)

const RARITY_STYLES: Record<Achievement['rarity'], { color: string; label: string; glow: string }> = {
  COMMON:    { color: '#00CC33', label: 'COMMON',    glow: 'rgba(0,204,51,0.3)' },
  RARE:      { color: '#00FF88', label: 'RARE',      glow: 'rgba(0,255,136,0.4)' },
  EPIC:      { color: '#00FF41', label: 'EPIC',      glow: 'rgba(0,255,65,0.4)' },
  LEGENDARY: { color: '#FF0040', label: 'LEGENDARY', glow: 'rgba(255,0,64,0.5)' },
};

// ── ASCII icon replacer — strip emojis from icon field ────────────────────────

function sanitizeIcon(icon: string): string {
  // Replace known emoji patterns with ASCII
  const replacements: Array<[RegExp, string]> = [
    [/🩸/g, '[>]'],
    [/⚡/g, '[~]'],
    [/👑/g, '[*]'],
    [/💀/g, '[X]'],
    [/🔥/g, '[!]'],
    [/🎰/g, '[?]'],
    [/🧮/g, '[K]'],
    [/🦢/g, '[!]'],
    [/📐/g, '[K]'],
    [/⚔/g, '[X]'],
    [/🎮/g, '[G]'],
    // Catch any remaining emoji using surrogate pair ranges (ES5-compatible)
    [/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, '[?]'],
    [/[\u2600-\u27FF]/g, '[?]'],
  ];
  let result = icon;
  for (const [pattern, replacement] of replacements) {
    result = result.replace(pattern, replacement);
  }
  return result || '[?]';
}

function Toast({ item, onDone }: { item: ToastItem; onDone: (key: string) => void }) {
  const { achievement } = item;
  const rarity = RARITY_STYLES[achievement.rarity];
  const [phase, setPhase] = useState<'in' | 'hold' | 'out'>('in');
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    timerRef.current = setTimeout(() => setPhase('hold'), 400);
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, []);

  useEffect(() => {
    if (phase !== 'hold') return;
    timerRef.current = setTimeout(() => setPhase('out'), 4000);
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, [phase]);

  useEffect(() => {
    if (phase !== 'out') return;
    timerRef.current = setTimeout(() => onDone(item.key), 500);
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, [phase, item.key, onDone]);

  const translateX =
    phase === 'in'   ? 'translateX(110%)' :
    phase === 'hold' ? 'translateX(0)' :
    'translateX(110%)';

  const iconText = sanitizeIcon(achievement.icon);

  return (
    <div
      style={{
        transform: translateX,
        transition: phase === 'in'
          ? 'transform 0.4s cubic-bezier(0.16,1,0.3,1)'
          : phase === 'out'
          ? 'transform 0.5s cubic-bezier(0.4,0,1,1)'
          : 'none',
        background: '#050505',
        border: `1px solid ${rarity.color}`,
        boxShadow: `0 0 20px ${rarity.glow}, inset 0 0 20px rgba(0,0,0,0.8)`,
        width: '320px',
        padding: '12px',
        fontFamily: '"JetBrains Mono", monospace',
        position: 'relative',
        overflow: 'hidden',
      }}
    >
      {/* Top bar — "ACHIEVEMENT UNLOCKED" in matrix green, no gold */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
        <div style={{
          width: '6px',
          height: '6px',
          background: '#00FF41',
          boxShadow: '0 0 6px #00FF41',
        }} />
        <span style={{
          fontSize: '0.5rem',
          color: '#00FF41',
          letterSpacing: '0.15em',
          textTransform: 'uppercase',
          textShadow: '0 0 6px #00FF41',
        }}>
          ACHIEVEMENT UNLOCKED
        </span>
        <span style={{
          marginLeft: 'auto',
          fontSize: '0.5rem',
          color: '#00FF88',
          letterSpacing: '0.1em',
        }}>
          +{achievement.xp} XP
        </span>
      </div>

      {/* Content row */}
      <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
        {/* Icon square — ASCII symbol, no emoji */}
        <div style={{
          width: '48px',
          height: '48px',
          border: `1px solid ${rarity.color}66`,
          background: 'rgba(0,0,0,0.8)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: '0.875rem',
          fontWeight: 900,
          flexShrink: 0,
          boxShadow: `0 0 12px ${rarity.glow}`,
          color: rarity.color,
          fontFamily: '"JetBrains Mono", monospace',
          textShadow: `0 0 6px ${rarity.color}`,
        }}>
          {iconText}
        </div>

        {/* Text */}
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{
            fontSize: '0.75rem',
            fontWeight: 700,
            color: '#00FF41',
            textShadow: '0 0 6px #00FF41',
            marginBottom: '2px',
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}>
            {achievement.title}
          </div>
          <div style={{
            fontSize: '0.5rem',
            color: 'rgba(0,255,65,0.6)',
            lineHeight: 1.4,
            overflow: 'hidden',
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
          } as React.CSSProperties}>
            {achievement.description}
          </div>
          {/* Rarity badge */}
          <div style={{
            display: 'inline-block',
            marginTop: '4px',
            fontSize: '0.45rem',
            color: rarity.color,
            border: `1px solid ${rarity.color}55`,
            padding: '1px 6px',
            letterSpacing: '0.1em',
            textShadow: `0 0 4px ${rarity.color}`,
          }}>
            {rarity.label}
          </div>
        </div>
      </div>

      {/* Animated bottom glow line */}
      <div style={{
        position: 'absolute',
        bottom: 0,
        left: 0,
        right: 0,
        height: '2px',
        background: `linear-gradient(90deg, transparent, ${rarity.color}, transparent)`,
        opacity: 0.8,
      }} />
    </div>
  );
}

export default function AchievementToastXbox({ achievements }: Props) {
  const [queue, setQueue] = useState<ToastItem[]>([]);
  const seenRef = useRef<Set<string>>(new Set());
  const prevLengthRef = useRef(0);

  useEffect(() => {
    if (achievements.length <= prevLengthRef.current) {
      prevLengthRef.current = achievements.length;
      return;
    }

    const newOnes = achievements.slice(prevLengthRef.current);
    prevLengthRef.current = achievements.length;

    for (const a of newOnes) {
      if (seenRef.current.has(a.id)) continue;
      seenRef.current.add(a.id);

      const item: ToastItem = {
        achievement: a,
        key: `${a.id}-${Date.now()}`,
        visible: true,
      };

      setQueue(q => {
        const next = [...q, item];
        return next.slice(-3);
      });
    }
  }, [achievements]);

  const handleDone = (key: string) => {
    setQueue(q => q.filter(t => t.key !== key));
  };

  if (queue.length === 0) return null;

  return (
    <div
      style={{
        position: 'fixed',
        bottom: '48px',
        right: '16px',
        zIndex: 9999,
        display: 'flex',
        flexDirection: 'column',
        gap: '8px',
        alignItems: 'flex-end',
        pointerEvents: 'none',
      }}
    >
      {queue.map(item => (
        <Toast key={item.key} item={item} onDone={handleDone} />
      ))}
    </div>
  );
}
