'use client';
import { useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import type { ExecutionLog } from '@/hooks/useGengarWS';

interface Props {
  logs: ExecutionLog[];
}

function formatTime(timestamp: string): string {
  try {
    return new Date(timestamp).toTimeString().slice(0, 8);
  } catch {
    return '--:--:--';
  }
}

function getTradeType(log: ExecutionLog): string {
  const action = (log.action_type ?? '').toUpperCase();
  if (action.includes('WIN')) return 'WIN';
  if (action.includes('LOSS') || action.includes('STOP')) return 'LOSS';
  if (action.includes('COPY')) return 'COPY';
  if (action.includes('BTC') || action.includes('AUTO')) return 'AUTO';
  if (action.includes('CLOSE')) return 'CLOSE';
  return 'LOG';
}

function isWin(log: ExecutionLog): boolean {
  const action = (log.action_type ?? '').toUpperCase();
  return action.includes('WIN') || (!!log.pnl_usdc && log.pnl_usdc > 0);
}

function isLoss(log: ExecutionLog): boolean {
  const action = (log.action_type ?? '').toUpperCase();
  return action.includes('LOSS') || action.includes('STOP') || (!!log.pnl_usdc && log.pnl_usdc < 0);
}

function extractPrice(log: ExecutionLog): string {
  // Try to parse price from message like "@ 0.72" or "entry: 0.55"
  const msg = log.message ?? '';
  const priceMatch = msg.match(/[@\s](0\.\d{2,4})/);
  if (priceMatch) return priceMatch[1];
  return '---';
}

function extractStop(log: ExecutionLog): string {
  const msg = log.message ?? '';
  const stopMatch = msg.match(/stop[:\s]*(0\.\d{2,4})/i);
  if (stopMatch) return stopMatch[1];
  return '---';
}

function formatPnl(pnl: number | undefined): string {
  if (pnl === undefined || pnl === null) return '---';
  return `${pnl >= 0 ? '+' : ''}$${pnl.toFixed(2)}`;
}

function truncateMarket(name: string | undefined): string {
  if (!name) return '---';
  return name.length > 22 ? name.slice(0, 20) + '..' : name;
}

// Last 20 execution logs that look like trades
function filterTradeLogs(logs: ExecutionLog[]): ExecutionLog[] {
  return [...logs]
    .reverse()
    .slice(0, 20);
}

export default function LiveTradesGrid({ logs }: Props) {
  const tradeLogs = filterTradeLogs(logs);

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-2xs font-mono text-matrix-mid tracking-widest">{'[>]'}</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">LIVE TRADES</span>
        <span className="ml-auto text-3xs font-mono text-terminal-muted">{tradeLogs.length} / 20</span>
      </div>

      {/* Column headers */}
      <div className="grid px-3 py-1 border-b border-terminal-border shrink-0"
        style={{ gridTemplateColumns: '1fr 60px 60px 70px 55px 48px' }}>
        {['ASSET', 'PRICE', 'STOP', 'PNL', 'CHANGE', 'TYPE'].map(h => (
          <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
            {h}
          </span>
        ))}
      </div>

      {/* Rows */}
      <div className="flex-1 overflow-y-auto overflow-x-hidden">
        {tradeLogs.length === 0 ? (
          <div className="flex items-center justify-center h-full text-3xs font-mono text-terminal-muted tracking-widest">
            AWAITING TRADE EVENTS...
          </div>
        ) : (
          <AnimatePresence initial={false}>
            {tradeLogs.map((log) => {
              const win = isWin(log);
              const loss = isLoss(log);
              const type = getTradeType(log);
              const pnl = log.pnl_usdc;
              const pnlText = formatPnl(pnl);
              const pnlColor = pnl === undefined ? 'text-terminal-muted'
                : pnl > 0 ? 'text-matrix'
                : pnl < 0 ? 'text-red-500'
                : 'text-terminal-muted';

              // Change% based on pnl relative to trade size (estimated from message or default)
              let changePct = '---';
              const sizeMatch = (log.message ?? '').match(/\$?([\d.]+)\s*usdc/i);
              const tradeSize = sizeMatch ? parseFloat(sizeMatch[1]) : 10;
              if (pnl !== undefined && tradeSize > 0) {
                const pct = (pnl / tradeSize) * 100;
                changePct = `${pct >= 0 ? '+' : ''}${pct.toFixed(1)}%`;
              }

              const rowBg = win
                ? 'bg-matrix/5 border-l-2 border-l-matrix'
                : loss
                ? 'bg-red-500/5 border-l-2 border-l-red-500'
                : 'border-l-2 border-l-transparent';

              return (
                <motion.div
                  key={log.id}
                  initial={{ opacity: 0, y: -8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.2, ease: 'easeOut' }}
                  className={`grid px-3 py-1 border-b border-terminal-border/30 hover:bg-matrix/5 transition-colors ${rowBg}`}
                  style={{ gridTemplateColumns: '1fr 60px 60px 70px 55px 48px' }}
                >
                  <span className="text-2xs font-mono text-matrix truncate" title={log.market_name}>
                    {truncateMarket(log.market_name)}
                  </span>
                  <span className="text-2xs font-mono text-matrix-mid">
                    {extractPrice(log)}
                  </span>
                  <span className="text-2xs font-mono text-terminal-muted">
                    {extractStop(log)}
                  </span>
                  <span className={`text-2xs font-mono font-bold ${pnlColor}`}>
                    {pnlText}
                  </span>
                  <span className={`text-2xs font-mono ${
                    changePct.startsWith('+') ? 'text-matrix' : changePct.startsWith('-') ? 'text-red-500' : 'text-terminal-muted'
                  }`}>
                    {changePct}
                  </span>
                  <span className={`text-3xs font-mono font-bold tracking-widest ${
                    type === 'WIN' ? 'text-matrix' :
                    type === 'LOSS' ? 'text-red-500' :
                    type === 'COPY' ? 'text-matrix-mid' :
                    'text-terminal-muted'
                  }`}>
                    {type}
                  </span>
                </motion.div>
              );
            })}
          </AnimatePresence>
        )}
      </div>
    </div>
  );
}
