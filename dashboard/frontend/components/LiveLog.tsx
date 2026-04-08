'use client';
import { useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import type { ExecutionLog } from '@/hooks/useGengarWS';

const MAX_LINES = 15;

function lineClass(log: ExecutionLog): string {
  const a = (log.action_type ?? '').toUpperCase();
  const s = log.severity ?? '';

  // Copy signals — bright matrix green + glow
  if (a.includes('[COPY]') || a.includes('[ELITE_COPY]') || a.includes('COPY')) {
    return 'copy-signal';
  }
  // Wins — matrix highlight
  if (a.includes('WIN') || s === 'success') {
    return 'text-matrix glow-text-dim';
  }
  // Losses — danger red
  if (a.includes('LOSS') || s === 'error') {
    return 'text-red-accent';
  }
  // Everything else — dim matrix green, no glow
  return 'neutral-signal';
}

function lineStyle(log: ExecutionLog): React.CSSProperties {
  const a = (log.action_type ?? '').toUpperCase();
  if (a.includes('WIN') || (log.severity ?? '') === 'success') {
    return { color: '#00FF88' };
  }
  return {};
}

function sanitizeText(text: string): string {
  // Replace common emojis with ASCII equivalents
  return text
    .replace(/✓/g, '[+]')
    .replace(/✗/g, '[-]')
    .replace(/→/g, '[>]')
    .replace(/⚡/g, '[!]')
    .replace(/🔥/g, '[!]')
    .replace(/👑/g, '[*]')
    .replace(/💀/g, '[X]')
    .replace(/🩸/g, '[>]')
    // Strip any remaining emoji ranges
    .replace(/[\u{1F000}-\u{1FFFF}]/gu, '[?]')
    .replace(/[\u{2600}-\u{27FF}]/gu, '[?]');
}

function formatTime(iso: string): string {
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return '[--:--:--]';
    const h = d.getHours().toString().padStart(2, '0');
    const m = d.getMinutes().toString().padStart(2, '0');
    const s = d.getSeconds().toString().padStart(2, '0');
    return `[${h}:${m}:${s}]`;
  } catch {
    return '[--:--:--]';
  }
}

interface Props {
  logs: ExecutionLog[];
}

export function LiveLog({ logs }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);
  const visible = logs.slice(-MAX_LINES);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg">
      {/* Header — no emojis */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-matrix">{'[>]'}</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">LIVE LOG</span>
        <span className="ml-auto text-2xs font-mono text-terminal-muted cursor-blink" />
        <span className="text-2xs font-mono text-terminal-muted">{logs.length} total</span>
      </div>

      {/* Log lines — fixed height, last 15 visible */}
      <div className="px-3 py-1 space-y-0 overflow-hidden" style={{ minHeight: '6.5rem' }}>
        <AnimatePresence initial={false}>
          {visible.map(log => {
            const cls = lineClass(log);
            const sty = lineStyle(log);
            const isWin = (log.action_type ?? '').toUpperCase().includes('WIN');
            return (
              <motion.div
                key={log.id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.15 }}
                className={`flex gap-2 text-2xs font-mono leading-5 ${cls}`}
                style={sty}
              >
                <span className="shrink-0 text-terminal-muted w-20">{formatTime(log.timestamp)}</span>
                <span className="shrink-0 font-bold uppercase w-16 truncate">
                  {sanitizeText(log.action_type ?? '')}
                </span>
                <span className="flex-1 truncate opacity-80">
                  {log.market_name ? `[${log.market_name}] ` : ''}{sanitizeText(log.message)}
                </span>
                {log.pnl_usdc != null && (
                  <span className={`shrink-0 font-bold ${log.pnl_usdc >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent'}`}
                    style={isWin && log.pnl_usdc >= 0 ? { color: '#00FF88' } : {}}>
                    {log.pnl_usdc >= 0 ? '[+]' : '[-]'}{Math.abs(log.pnl_usdc).toFixed(2)}
                  </span>
                )}
              </motion.div>
            );
          })}
        </AnimatePresence>
        {visible.length === 0 && (
          <div className="text-2xs font-mono text-terminal-muted py-2">
            {'[>] '}<span className="cursor-blink" />
          </div>
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
