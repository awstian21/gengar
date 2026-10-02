'use client';
import { motion, AnimatePresence } from 'framer-motion';
import type { Position } from '@/hooks/useGengarWS';

function timeHeld(ts: number): string {
  const secs = Math.floor(Date.now() / 1000 - ts);
  if (secs < 60) return `${secs}s`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m${secs % 60}s`;
  return `${Math.floor(secs / 3600)}h${Math.floor((secs % 3600) / 60)}m`;
}

// Abbreviate strategy names to fit in a compact column
const STRAT_ABBREV: Record<string, string> = {
  WEEKLY_CRYPTO: 'WC',
  DAILY_BTC:     'DLY',
  AUTO_BTC:      'ABTC',
  AUTO_ETH:      'AETH',
  AUTO_SOL:      'ASOL',
  AUTO_XRP:      'AXRP',
  GENGAR:        'GNG',
  GENGAR_ELITE:  'ELT',
  LAT_ARB:       'ARB',
  HAUNTER:       'HNT',
  MOTOR_C:       'MC',
  LSE_LIVE:      'LSE',
  VATIC:         'VAT',
  PATTERN:       'PAT',
};

function stratAbbrev(s?: string): string {
  if (!s) return '?';
  return STRAT_ABBREV[s.toUpperCase()] ?? s.slice(0, 5);
}

function confColor(p?: number): string {
  if (p == null) return 'text-terminal-muted';
  if (p >= 0.80) return 'text-matrix glow-text-dim';
  if (p >= 0.65) return 'text-gold-accent';
  return 'text-terminal-muted';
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

      {posArr.length === 0 ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted">
          <span className="text-2xs font-mono tracking-widest">NO OPEN POSITIONS</span>
        </div>
      ) : (
        <div className="overflow-x-auto">
          {/* Table header — 8 columns: MARKET | STRAT | SIDE | CONF | ENTRY | NOW | SIZE | HELD */}
          <div
            className="grid gap-1 px-3 py-1 border-b border-terminal-border"
            style={{ gridTemplateColumns: '1fr 42px 36px 44px 56px 56px 54px 52px' }}
          >
            {['MARKET', 'STRAT', 'SIDE', 'CONF%', 'ENTRY', 'NOW', 'SIZE', 'HELD'].map(h => (
              <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">{h}</span>
            ))}
          </div>

          <AnimatePresence initial={false}>
            {posArr.map(pos => {
              const side = pos.side ?? '?';
              const sideColor = side === 'YES'
                ? 'text-matrix glow-text-dim'
                : side === 'NO'
                  ? 'text-red-accent'
                  : 'text-terminal-muted';
              const conf = pos.p_win;
              const confPct = conf != null ? `${Math.round(conf * 100)}%` : '—';
              const cur = (pos as { current_price?: number }).current_price;
              const curStr = cur != null ? `$${cur.toFixed(3)}` : '—';
              const curColor = cur == null
                ? 'text-terminal-muted'
                : cur > pos.entry_price
                  ? 'text-matrix glow-text-dim'
                  : cur < pos.entry_price
                    ? 'text-red-accent'
                    : 'text-terminal-muted';

              return (
                <motion.div
                  key={pos.token_id}
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.25 }}
                  className="position-row grid gap-1 px-3 py-1.5 items-center border-b border-terminal-border/30 last:border-0"
                  style={{ gridTemplateColumns: '1fr 42px 36px 44px 56px 56px 54px 52px' }}
                >
                  {/* Market title */}
                  <span className="text-2xs font-mono text-matrix truncate" title={pos.title}>
                    {pos.title}
                  </span>

                  {/* Strategy abbreviated */}
                  <span className="text-2xs font-mono text-cyan-accent truncate" title={pos.strategy}>
                    {stratAbbrev(pos.strategy)}
                  </span>

                  {/* Side: YES (green) or NO (red) */}
                  <span className={`text-2xs font-mono font-bold ${sideColor}`}>
                    {side}
                  </span>

                  {/* Confidence */}
                  <span className={`text-2xs font-mono ${confColor(conf)}`}>
                    {confPct}
                  </span>

                  {/* Entry price */}
                  <span className="text-2xs font-mono text-cyan-accent glow-cyan">
                    ${pos.entry_price.toFixed(3)}
                  </span>

                  {/* Current mark price (color: green if up, red if down vs entry) */}
                  <span className={`text-2xs font-mono ${curColor}`} title={cur != null ? `Δ ${((cur - pos.entry_price) / pos.entry_price * 100).toFixed(1)}%` : ''}>
                    {curStr}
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
              );
            })}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}
