'use client';
import { useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import type { ExecutionLog } from '@/hooks/useGengarWS';

// ── Killstreak labels ─────────────────────────────────────────────────────────

function killstreakLabel(streak: number): string | null {
  if (streak < 2) return null;
  if (streak === 2) return 'DOUBLE KILL';
  if (streak === 3) return 'TRIPLE KILL';
  if (streak === 4) return 'QUAD KILL';
  if (streak === 5) return 'PENTA KILL';
  if (streak >= 10) return `GODLIKE ×${streak}`;
  if (streak >= 7) return `RAMPAGE ×${streak}`;
  return `KILLING SPREE ×${streak}`;
}

// ── Entry classifier ──────────────────────────────────────────────────────────

type EntryKind = 'win' | 'loss' | 'copy' | 'signal' | 'skip' | 'warn' | 'default';

function classify(log: ExecutionLog): EntryKind {
  const a = (log.action_type ?? '').toUpperCase();
  const m = (log.message ?? '').toUpperCase();
  const s = log.severity ?? '';
  if (a.includes('WIN') || s === 'success') return 'win';
  if (a.includes('LOSS') || s === 'error') return 'loss';
  if (a.includes('GENGAR') || a.includes('FILLED') || a.includes('COPY') || a.includes('→') || m.includes('ORDER FILLED')) return 'copy';
  if (a.includes('SIGNAL') || a.includes('KELLY') || a.includes('AUTO_BTC') || a.includes('WEEKLY_CRYPTO') || a.includes('⚡')) return 'signal';
  if (a.includes('SKIP')) return 'skip';
  if (s === 'warning') return 'warn';
  return 'default';
}

const KIND_STYLES: Record<EntryKind, { icon: string; cls: string; border: string }> = {
  win:    { icon: '✓', cls: 'text-matrix glow-text-dim', border: 'border-l-2 border-l-matrix' },
  loss:   { icon: '✗', cls: 'text-red-accent glow-red', border: 'border-l-2 border-l-red-accent' },
  copy:   { icon: '→', cls: 'text-cyan-accent glow-cyan', border: 'border-l-2 border-l-cyan-accent' },
  signal: { icon: '⚡', cls: 'text-gold-accent glow-gold', border: 'border-l-2 border-l-gold-accent' },
  skip:   { icon: '·', cls: 'text-terminal-muted', border: 'border-l-2 border-l-transparent' },
  warn:   { icon: '!', cls: 'text-gold-accent', border: 'border-l-2 border-l-gold-accent' },
  default: { icon: '»', cls: 'text-matrix-dim', border: 'border-l-2 border-l-transparent' },
};

function formatTime(isoOrTs: string): string {
  try {
    const d = new Date(isoOrTs);
    if (isNaN(d.getTime())) return isoOrTs.slice(11, 19) || '--:--:--';
    return d.toLocaleTimeString('en-US', { hour12: false });
  } catch {
    return '--:--:--';
  }
}

// ── Single entry row ──────────────────────────────────────────────────────────

function RadarEntry({ log, streak }: { log: ExecutionLog; streak?: number }) {
  const kind = classify(log);
  const style = KIND_STYLES[kind];
  const ksLabel = streak ? killstreakLabel(streak) : null;
  const hasPnl = log.pnl_usdc != null;

  return (
    <motion.div
      initial={{ opacity: 0, x: -12, backgroundColor: 'rgba(0,255,65,0.08)' }}
      animate={{ opacity: 1, x: 0, backgroundColor: 'rgba(0,0,0,0)' }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.3 }}
      className={`flex items-start gap-2 px-2 py-1 ${style.border} mb-0.5`}
    >
      {/* Icon */}
      <span className={`shrink-0 text-xs font-bold w-3 ${style.cls}`}>{style.icon}</span>

      {/* Time */}
      <span className="shrink-0 text-2xs font-mono text-terminal-muted w-16">
        {formatTime(log.timestamp)}
      </span>

      {/* Content */}
      <div className="flex-1 min-w-0">
        {ksLabel && (
          <div className="killstreak-badge text-2xs font-bold px-2 py-0.5 inline-block mb-0.5 tracking-wider">
            [X] {ksLabel}
          </div>
        )}
        <div className="flex items-center gap-1 flex-wrap">
          <span className={`text-2xs font-mono font-bold uppercase tracking-wider shrink-0 ${style.cls}`}>
            {log.action_type}
          </span>
          {log.market_name && (
            <span className="text-2xs font-mono text-matrix-dim truncate">
              {log.market_name}
            </span>
          )}
        </div>
        {log.message && (
          <p className="text-2xs font-mono text-terminal-muted truncate mt-0.5">{log.message}</p>
        )}
      </div>

      {/* PnL */}
      {hasPnl && (
        <span className={`shrink-0 text-xs font-mono font-bold ${(log.pnl_usdc ?? 0) >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}`}>
          {(log.pnl_usdc ?? 0) >= 0 ? '+' : ''}{(log.pnl_usdc ?? 0).toFixed(2)}
        </span>
      )}
    </motion.div>
  );
}

// ── Radar pulse indicator ──────────────────────────────────────────────────────

function RadarPulse({ active }: { active: boolean }) {
  return (
    <div className="relative flex items-center justify-center w-4 h-4">
      <div className={`w-1.5 h-1.5 rounded-full ${active ? 'bg-matrix' : 'bg-terminal-muted'}`} />
      {active && (
        <div className="absolute w-4 h-4 rounded-full border border-matrix radar-ring" />
      )}
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

interface Props {
  logs: ExecutionLog[];
  killStreak: number;
}

export function ExecutionRadar({ logs, killStreak }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  const isActive = logs.length > 0;
  const wins = logs.filter(l => classify(l) === 'win').length;
  const losses = logs.filter(l => classify(l) === 'loss').length;
  const total = wins + losses;
  const wr = total > 0 ? ((wins / total) * 100).toFixed(0) : '--';

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2 border-b border-terminal-border shrink-0">
        <RadarPulse active={isActive} />
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">EXECUTION RADAR</span>
        <div className="ml-auto flex items-center gap-3">
          <span className="text-2xs font-mono text-matrix">{wins}W</span>
          <span className="text-2xs font-mono text-red-accent">{losses}L</span>
          <span className="text-2xs font-mono text-gold-accent">WR {wr}%</span>
          <span className="text-2xs font-mono text-terminal-muted">{logs.length}/50</span>
        </div>
      </div>

      {/* Feed */}
      <div className="flex-1 overflow-y-auto py-1">
        <AnimatePresence initial={false}>
          {logs.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full gap-2 text-terminal-muted">
              <span className="text-2xl">◎</span>
              <span className="text-2xs font-mono tracking-widest">AWAITING SIGNAL...</span>
            </div>
          ) : (
            logs.map((log, i) => (
              <RadarEntry
                key={log.id}
                log={log}
                streak={i === logs.length - 1 && killStreak >= 2 ? killStreak : undefined}
              />
            ))
          )}
        </AnimatePresence>
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
