'use client';
import { motion, AnimatePresence } from 'framer-motion';
import type { Position } from '@/hooks/useGengarWS';

function timeHeld(ts: number): string {
  const secs = Math.floor(Date.now() / 1000 - ts);
  if (secs < 60) return `${secs}s`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m ${secs % 60}s`;
  return `${Math.floor(secs / 3600)}h ${Math.floor((secs % 3600) / 60)}m`;
}

interface Props {
  positions: Record<string, Position>;
}

export function OpenPositions({ positions }: Props) {
  const posArr = Object.values(positions);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-cyan-accent">◉</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">OPEN POSITIONS</span>
        <span className="ml-auto text-2xs font-mono text-cyan-accent glow-cyan">
          {posArr.length} OPEN
        </span>
      </div>

      {/* Table */}
      {posArr.length === 0 ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted">
          <span className="text-2xs font-mono tracking-widest">NO OPEN POSITIONS</span>
        </div>
      ) : (
        <div className="overflow-x-auto">
          {/* Table header */}
          <div className="grid grid-cols-[1fr_80px_70px_70px_60px] gap-1 px-3 py-1 border-b border-terminal-border">
            {['MARKET', 'LEADER', 'ENTRY', 'SIZE', 'HELD'].map(h => (
              <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">{h}</span>
            ))}
          </div>

          {/* Rows */}
          <AnimatePresence initial={false}>
            {posArr.map(pos => (
              <motion.div
                key={pos.token_id}
                initial={{ opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, height: 0 }}
                transition={{ duration: 0.25 }}
                className="position-row grid grid-cols-[1fr_80px_70px_70px_60px] gap-1 px-3 py-1.5 items-center"
              >
                {/* Market */}
                <span className="text-2xs font-mono text-matrix truncate" title={pos.title}>
                  {pos.title}
                </span>

                {/* Leader */}
                <span className="text-2xs font-mono text-terminal-muted truncate">
                  {pos.leader ?? '—'}
                </span>

                {/* Entry */}
                <span className="text-2xs font-mono text-cyan-accent glow-cyan">
                  ${pos.entry_price.toFixed(3)}
                </span>

                {/* Size */}
                <span className="text-2xs font-mono text-gold-accent">
                  ${pos.size_usdc.toFixed(2)}
                </span>

                {/* Time held */}
                <span className="text-2xs font-mono text-terminal-muted">
                  {timeHeld(pos.ts)}
                </span>
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}
