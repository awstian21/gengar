'use client';
import { motion, AnimatePresence } from 'framer-motion';

// ── Types (mirror backend snapshot from smart_redeemer._emit_state) ───────────
export interface WinnerSnapshot {
  title: string;
  outcome: string;
  size: number;
  value: number;
  endDate: string | null;
  redeemable: boolean;
  neg_risk: boolean;
  condition_id: string;
}

export interface RedeemerState {
  ts: number;
  queue_size: number;
  min_batch: number;
  winners_count: number;
  winners_value: number;
  ready_value: number;
  pending_value: number;
  next_unlock: string | null;
  winners: WinnerSnapshot[];
}

export interface RedeemSuccess {
  ts: number;
  title: string;
  amount: number;
  tx_hash: string;
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function formatTimeUntil(endDate: string | null): string {
  if (!endDate) return '—';
  const now = Date.now();
  const end = new Date(endDate).getTime();
  if (Number.isNaN(end)) return '—';
  const diff = end - now;
  if (diff <= 0) return 'AHORA';
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function shortHash(tx: string): string {
  if (!tx) return '—';
  if (tx.length <= 14) return tx;
  return `${tx.slice(0, 8)}...${tx.slice(-4)}`;
}

// ── Component ─────────────────────────────────────────────────────────────────
interface Props {
  state: RedeemerState | null;
  history: RedeemSuccess[];
}

export function RedemptionPanel({ state, history }: Props) {
  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full min-h-0 overflow-hidden">
      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-cyan-accent">◉</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
          REDEMPTION TRACKER
        </span>
        {state && state.winners_count > 0 && (
          <span className="ml-auto text-2xs font-mono text-gold-accent">
            ${state.winners_value.toFixed(2)} EN WINNERS
          </span>
        )}
      </div>

      {!state ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted">
          <span className="text-2xs font-mono tracking-widest">
            WAITING FOR REDEEMER STATE...
          </span>
        </div>
      ) : state.winners_count === 0 ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted">
          <span className="text-2xs font-mono tracking-widest">
            NO WINNERS PENDING
          </span>
        </div>
      ) : (
        <>
          {/* ── Summary tiles ─────────────────────────────────────────────── */}
          <div className="grid grid-cols-3 gap-1 px-3 py-2 border-b border-terminal-border/30 shrink-0">
            <div className="flex flex-col">
              <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
                Listos para redeem
              </span>
              <span className="text-sm font-mono text-matrix glow-text-dim">
                ${state.ready_value.toFixed(2)}
              </span>
              <span className="text-3xs font-mono text-terminal-muted">
                {state.queue_size} en cola (batch ≥ {state.min_batch})
              </span>
            </div>

            <div className="flex flex-col">
              <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
                Esperando endDate
              </span>
              <span className="text-sm font-mono text-cyan-accent">
                ${state.pending_value.toFixed(2)}
              </span>
              <span className="text-3xs font-mono text-terminal-muted">
                próx: {formatTimeUntil(state.next_unlock)}
              </span>
            </div>

            <div className="flex flex-col">
              <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
                Total winners
              </span>
              <span className="text-sm font-mono text-gold-accent">
                ${state.winners_value.toFixed(2)}
              </span>
              <span className="text-3xs font-mono text-terminal-muted">
                {state.winners_count} posiciones
              </span>
            </div>
          </div>

          {/* ── Winners table (scrollable) ────────────────────────────────── */}
          <div className="flex-1 min-h-0 overflow-y-auto">
            <div
              className="grid gap-1 px-3 py-1 border-b border-terminal-border sticky top-0 bg-terminal-bg z-10"
              style={{ gridTemplateColumns: '1fr 36px 60px 60px 70px' }}
            >
              {['MARKET', 'SIDE', 'VALOR', 'STATUS', 'UNLOCK'].map(h => (
                <span
                  key={h}
                  className="text-3xs font-mono text-terminal-muted tracking-widest uppercase"
                >
                  {h}
                </span>
              ))}
            </div>

            <AnimatePresence initial={false}>
              {state.winners.map(w => {
                const sideColor =
                  w.outcome.toLowerCase().startsWith('y') || w.outcome.toLowerCase().startsWith('u')
                    ? 'text-matrix'
                    : 'text-red-accent';
                const statusColor = w.redeemable
                  ? 'text-matrix glow-text-dim'
                  : 'text-cyan-accent';
                return (
                  <motion.div
                    key={w.condition_id}
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, height: 0 }}
                    transition={{ duration: 0.25 }}
                    className="grid gap-1 px-3 py-1.5 items-center border-b border-terminal-border/30 last:border-0"
                    style={{ gridTemplateColumns: '1fr 36px 60px 60px 70px' }}
                  >
                    <span
                      className="text-2xs font-mono text-matrix truncate"
                      title={w.title}
                    >
                      {w.title}
                    </span>
                    <span className={`text-2xs font-mono font-bold ${sideColor}`}>
                      {w.outcome.slice(0, 3).toUpperCase()}
                    </span>
                    <span className="text-2xs font-mono text-gold-accent">
                      ${w.value.toFixed(2)}
                    </span>
                    <span className={`text-2xs font-mono font-bold ${statusColor}`}>
                      {w.redeemable ? 'READY' : 'WAIT'}
                    </span>
                    <span className="text-2xs font-mono text-terminal-muted">
                      {formatTimeUntil(w.endDate)}
                    </span>
                  </motion.div>
                );
              })}
            </AnimatePresence>
          </div>

          {/* ── Recent redemptions feed ───────────────────────────────────── */}
          {history.length > 0 && (
            <div className="border-t border-terminal-border px-3 py-2 shrink-0 max-h-[90px] overflow-y-auto">
              <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
                Últimas redemptions ({history.length})
              </span>
              <div className="mt-1 flex flex-col gap-0.5">
                {history.slice(0, 5).map(h => (
                  <div key={h.tx_hash + h.ts} className="flex items-center gap-2">
                    <span className="text-3xs font-mono text-matrix">✓</span>
                    <span className="text-2xs font-mono text-matrix glow-text-dim">
                      ${h.amount.toFixed(2)}
                    </span>
                    <span
                      className="text-2xs font-mono text-terminal-muted truncate flex-1"
                      title={h.title}
                    >
                      {h.title}
                    </span>
                    <a
                      href={`https://polygonscan.com/tx/${h.tx_hash}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-3xs font-mono text-cyan-accent hover:underline"
                    >
                      {shortHash(h.tx_hash)}
                    </a>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
