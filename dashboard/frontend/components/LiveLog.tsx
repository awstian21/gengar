'use client';
import { useEffect, useRef, useCallback } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import type { ExecutionLog } from '@/hooks/useGengarWS';

// ── Mini matrix rain canvas ────────────────────────────────────────────────────
function MatrixRainBg() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const CHARS = 'ｦｧｨｩｪｫｬｭｮｯｰｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ01';
    const COL_W = 10;
    let cols: number[] = [];
    let rafId = 0;

    const resize = () => {
      canvas.width = canvas.offsetWidth;
      canvas.height = canvas.offsetHeight;
      const numCols = Math.floor(canvas.width / COL_W);
      cols = Array.from({ length: numCols }, () => Math.floor(Math.random() * canvas.height / 12));
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    let last = 0;
    function draw(now: number) {
      rafId = requestAnimationFrame(draw);
      if (now - last < 80) return; // ~12fps — slow rain
      last = now;

      const W = canvas.width;
      const H = canvas.height;
      ctx.fillStyle = 'rgba(0,8,2,0.18)';
      ctx.fillRect(0, 0, W, H);

      ctx.font = `9px monospace`;
      for (let i = 0; i < cols.length; i++) {
        const ch = CHARS[Math.floor(Math.random() * CHARS.length)];
        const y = cols[i] * 12;
        // Leading char bright
        ctx.fillStyle = 'rgba(0,255,65,0.55)';
        ctx.fillText(ch, i * COL_W, y);
        // Trail fades
        if (y > H || Math.random() > 0.975) {
          cols[i] = 0;
        } else {
          cols[i]++;
        }
      }
    }

    rafId = requestAnimationFrame(draw);
    return () => { cancelAnimationFrame(rafId); ro.disconnect(); };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: '100%', pointerEvents: 'none', opacity: 0.35 }}
      aria-hidden="true"
    />
  );
}

const MAX_LINES = 30;

// ── Color / label logic ───────────────────────────────────────────────────────

function getLineColor(log: ExecutionLog): string {
  const a = (log.action_type ?? '').toUpperCase();
  const s = log.severity ?? '';

  if (a.includes('WIN') || s === 'success')   return '#00FF88';
  if (a.includes('EXEC') || a.includes('FILL')) return '#00FF88';
  if (a.includes('LOSS') || s === 'error')    return '#FF4444';
  if (a.includes('SKIP'))                     return '#00AA33';   // dim green
  if (a.includes('SCAN') || a.includes('ARB')) return '#00CC44';
  if (a.includes('SIGNAL'))                   return '#00FF41';
  if (a.includes('COPY'))                     return '#00FF41';
  if (a.includes('CAPITAL'))                  return '#007722';
  return '#00883A';  // default dim matrix
}

function getTagColor(log: ExecutionLog): string {
  const a = (log.action_type ?? '').toUpperCase();
  const s = log.severity ?? '';

  if (a.includes('WIN') || s === 'success')   return '#00FF88';
  if (a.includes('LOSS') || s === 'error')    return '#FF4444';
  if (a.includes('SKIP'))                     return '#00AA33';
  if (a.includes('SIGNAL') || a.includes('EXEC')) return '#00FF41';
  if (a.includes('COPY'))                     return '#00FF41';
  return '#00BB44';
}

function sanitizeText(text: string): string {
  return text
    .replace(/✓/g, '[+]')
    .replace(/✗/g, '[-]')
    .replace(/→/g, '->')
    .replace(/⚡/g, '[!]')
    .replace(/🔥/g, '[FIRE]')
    .replace(/👑/g, '[KING]')
    .replace(/💀/g, '[X]')
    .replace(/🩸/g, '[>]')
    .replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, '[?]')
    .replace(/[\u2600-\u27FF]/g, '[?]');
}

function formatTime(iso: string): string {
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return '[--:--]';
    const h = d.getHours().toString().padStart(2, '0');
    const m = d.getMinutes().toString().padStart(2, '0');
    const s = d.getSeconds().toString().padStart(2, '0');
    return `${h}:${m}:${s}`;
  } catch {
    return '[--:--]';
  }
}

// Compact tag display
function formatTag(action_type: string): string {
  const a = action_type.toUpperCase();
  // truncate to ~12 chars
  if (a.length > 12) return a.slice(0, 11) + '~';
  return a;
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
    <div
      className="flex flex-col terminal-border h-full overflow-hidden relative"
      style={{ background: 'rgba(0,8,2,0.60)', backdropFilter: 'blur(2px)' }}
    >
      <MatrixRainBg />
      {/* Header */}
      <div
        className="flex items-center gap-2 px-3 py-1 border-b border-terminal-border shrink-0 relative"
        style={{ background: 'rgba(0,20,5,0.90)', zIndex: 1 }}
      >
        <span className="text-2xs font-mono" style={{ color: '#00FF41' }}>{'[>]'}</span>
        <span className="text-2xs font-mono tracking-widest uppercase" style={{ color: '#00FF41' }}>
          ENGINE SIGNALS
        </span>
        <span className="ml-auto text-2xs font-mono" style={{ color: '#007722' }}>
          {logs.length} events
        </span>
      </div>

      {/* Log lines */}
      <div className="flex-1 overflow-y-auto px-2 py-0.5 space-y-0 font-mono relative"
           style={{ fontFamily: "'Courier New', monospace", zIndex: 1 }}>
        <AnimatePresence initial={false}>
          {visible.map(log => {
            const lineColor = getLineColor(log);
            const tagColor = getTagColor(log);
            const tag = formatTag(log.action_type ?? 'LOG');
            const hasPnl = log.pnl_usdc != null;
            const pnlColor = (log.pnl_usdc ?? 0) >= 0 ? '#00FF88' : '#FF4444';

            return (
              <motion.div
                key={log.id}
                initial={{ opacity: 0, x: -4 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.12 }}
                className="flex gap-1.5 text-2xs leading-5 items-baseline"
              >
                {/* Time */}
                <span className="shrink-0 text-3xs" style={{ color: '#005C14', minWidth: '48px' }}>
                  {formatTime(log.timestamp)}
                </span>

                {/* Tag */}
                <span className="shrink-0 font-bold text-3xs" style={{ color: tagColor, minWidth: '72px', maxWidth: '72px' }}>
                  {tag}
                </span>

                {/* Market name */}
                {log.market_name && (
                  <span className="shrink-0 text-3xs" style={{ color: '#007722', maxWidth: '52px' }} title={log.market_name}>
                    [{log.market_name.slice(0, 8)}]
                  </span>
                )}

                {/* Message */}
                <span className="flex-1 truncate text-3xs" style={{ color: lineColor }}>
                  {sanitizeText(log.message)}
                </span>

                {/* PnL */}
                {hasPnl && (
                  <span className="shrink-0 font-bold text-3xs" style={{ color: pnlColor }}>
                    {(log.pnl_usdc ?? 0) >= 0 ? '+' : ''}{(log.pnl_usdc ?? 0).toFixed(2)}
                  </span>
                )}
              </motion.div>
            );
          })}
        </AnimatePresence>

        {visible.length === 0 && (
          <div className="text-2xs font-mono py-3" style={{ color: '#005C14' }}>
            {'> waiting for engine signals...'}
          </div>
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
