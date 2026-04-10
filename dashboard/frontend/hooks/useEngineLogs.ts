'use client';
import { useEffect, useState, useRef, useCallback } from 'react';
import type { EngineLogLine } from '@/app/api/engine-logs/route';
import type { ExecutionLog } from '@/hooks/useGengarWS';

export type { EngineLogLine };

let idCounter = -1000; // negative IDs so they don't clash with WS log IDs

function toExecutionLog(e: EngineLogLine): ExecutionLog {
  const raw = e.raw.toLowerCase();
  const tag = e.tag.replace(/[\[\]]/g, '').toUpperCase(); // e.g. "AUTO_BTC"
  const msg = e.message;

  let action_type = tag;
  let severity: ExecutionLog['severity'] = 'info';
  let pnl_usdc: number | undefined;
  let market_name: string | undefined;

  // ── AUTO_BTC / AUTO_SOL / AUTO_XRP / WEEKLY_CRYPTO decision logic ──────────
  if (tag === 'AUTO_BTC' || tag === 'AUTO_SOL' || tag === 'AUTO_XRP' || tag === 'WEEKLY_CRYPTO') {
    // Indicator line: show vol/rsi info as a SKIP decision
    const volMatch = msg.match(/vol=([\d.]+)x\(need ([\d.]+)x\)/);
    const rsiMatch = msg.match(/rsi=([\d.]+)/);
    const priceMatch = msg.match(/price=([\d.]+)/);

    // BTC state log (v9.3 correlation filter)
    if (raw.includes('btc state:')) {
      const dirMatch = msg.match(/dir=(\w+)/);
      const streakMatch = msg.match(/streak_down=(\w+)/);
      const dir = dirMatch?.[1] ?? '?';
      const streak = streakMatch?.[1] === 'True';
      return {
        id: idCounter--,
        action_type: `${tag}:BTC_FILTER`,
        pnl_usdc: undefined,
        market_name: undefined,
        severity: streak ? 'error' : 'info',
        message: streak ? `BTC streak DOWN → skip all entries` : `BTC dir=${dir} — filters active`,
        timestamp: e.ts,
      };
    }
    // BTC divergence / aligned signals
    if (raw.includes('divergen') || raw.includes('alineado')) {
      return {
        id: idCounter--,
        action_type: `${tag}:BTC_BOOST`,
        pnl_usdc: undefined,
        market_name: undefined,
        severity: 'success',
        message: msg.slice(0, 100),
        timestamp: e.ts,
      };
    }

    if (volMatch) {
      const vol = parseFloat(volMatch[1]);
      const need = parseFloat(volMatch[2]);
      const rsi = rsiMatch ? parseFloat(rsiMatch[1]) : null;
      const price = priceMatch ? parseFloat(priceMatch[1]) : null;

      if (vol < need) {
        action_type = `${tag}:SKIP`;
        severity = 'info';
        const assetHint = tag === 'AUTO_SOL' ? 'SOL' : tag === 'AUTO_XRP' ? 'XRP' : price && price < 10000 ? 'ETH' : 'BTC';
        market_name = assetHint;
        // Format a readable message
        const rsiStr = rsi ? ` rsi=${rsi.toFixed(0)}` : '';
        return {
          id: idCounter--,
          action_type,
          pnl_usdc: undefined,
          market_name,
          severity,
          message: `vol=${vol.toFixed(2)}x < ${need}x needed${rsiStr} — no entry`,
          timestamp: e.ts,
        };
      }
      // vol >= need → signal found, continue to check direction below
      action_type = `${tag}:SIGNAL`;
      severity = 'success';
    }

    // Skip edge insufficient
    if (raw.includes('edge insuficiente') || raw.includes('skip:')) {
      action_type = `${tag}:SKIP`;
      severity = 'info';
      // extract edge %
      const edgeMatch = msg.match(/edge=([\d.]+)%?/i);
      return {
        id: idCounter--,
        action_type,
        pnl_usdc: undefined,
        market_name: undefined,
        severity,
        message: edgeMatch ? `edge=${edgeMatch[1]}% < min 3% — skip` : msg.slice(0, 80),
        timestamp: e.ts,
      };
    }

    // "Razones skip" summary
    if (raw.includes('razones skip')) {
      action_type = `${tag}:SKIP`;
      return {
        id: idCounter--,
        action_type,
        pnl_usdc: undefined,
        market_name: undefined,
        severity: 'info',
        message: msg.slice(0, 100),
        timestamp: e.ts,
      };
    }

    // "Evaluando" — just a scan start, make compact
    if (raw.includes('evaluando')) {
      const hourMatch = msg.match(/hora UTC=(\d+)/);
      return {
        id: idCounter--,
        action_type: `${tag}:SCAN`,
        pnl_usdc: undefined,
        market_name: undefined,
        severity: 'info',
        message: hourMatch ? `scanning UTC ${hourMatch[1]}h...` : 'scanning...',
        timestamp: e.ts,
      };
    }
  }

  // ── GENGAR (copy trader) / legacy COPY tags ────────────────────────────────
  if (tag === 'GENGAR' || tag === 'GENGAR_ELITE' || tag === 'GENGAR_BTC' ||
      tag === 'ELITE_COPY' || tag === 'COPY') {
    action_type = tag;   // keep full tag for styling (GENGAR_ELITE, GENGAR_BTC, etc.)
    // ORDER FILLED success → classify as success for audio/radar
    if (msg.toUpperCase().includes('ORDER FILLED')) {
      severity = 'success';
      const priceMatch = msg.match(/@\s*\$?([\d.]+)/);
      const shMatch    = msg.match(/([\d.]+)\s*sh/i);
      return {
        id: idCounter--,
        action_type,
        pnl_usdc: undefined,
        market_name: undefined,
        severity,
        message: shMatch && priceMatch ? `ORDER FILLED ${shMatch[1]}sh @ $${priceMatch[1]}` : msg.slice(0, 100),
        timestamp: e.ts,
      };
    }
    // Extract wallet address if present
    const walletMatch = msg.match(/0x[a-fA-F0-9]{8,}/);
    const budgetMatch = msg.match(/budget=\$([\d.]+)/i);
    const wrMatch = msg.match(/WR=([\d.]+)%/i);
    if (walletMatch) {
      market_name = walletMatch[0].slice(0, 10) + '...';
    }
    if (budgetMatch) {
      const budget = parseFloat(budgetMatch[1]);
      const wr = wrMatch ? ` WR=${wrMatch[1]}%` : '';
      return {
        id: idCounter--,
        action_type,
        pnl_usdc: undefined,
        market_name,
        severity: 'info',
        message: `tracking | budget=$${budget}${wr}`,
        timestamp: e.ts,
      };
    }
  }

  // ── LAT_ARB ───────────────────────────────────────────────────────────────
  if (tag === 'LAT_ARB') {
    const gapMatch = msg.match(/gap=([\d.]+)s/i);
    const edgeMatch = msg.match(/edge=([\d.]+)/i);
    const dirMatch = msg.match(/dir=(\w+)/i);
    if (gapMatch && edgeMatch) {
      const executing = raw.includes('ejecutando') || raw.includes('placing');
      action_type = executing ? 'LAT_ARB:EXEC' : 'LAT_ARB:SKIP';
      severity = executing ? 'success' : 'info';
      return {
        id: idCounter--,
        action_type,
        pnl_usdc: undefined,
        market_name: dirMatch ? dirMatch[1] : undefined,
        severity,
        message: `gap=${gapMatch[1]}s edge=${edgeMatch[1]}${executing ? ' — EXECUTING' : ' — skip'}`,
        timestamp: e.ts,
      };
    }
  }

  // ── ARB_SCAN (non-routine) ─────────────────────────────────────────────────
  if (tag === 'ARB_SCAN') {
    action_type = 'ARB_SCAN';
    const oppMatch = msg.match(/(\d+) oportunidad/i);
    if (oppMatch && parseInt(oppMatch[1]) > 0) {
      severity = 'success';
      action_type = 'ARB_SCAN:HIT';
    }
  }

  // ── Generic WIN / LOSS / SKIP signals ─────────────────────────────────────
  // Only classify as WIN/LOSS if it's an actual trade close — not a SKIP line
  if (!raw.includes('skip') && !raw.includes('señal:') && !raw.includes('signal:')) {
    if (raw.includes('win') || raw.includes('profit') || (raw.includes('exit') && raw.includes('+'))) {
      severity = 'success';
      action_type = 'WIN';
    } else if (raw.includes('loss') || raw.includes('reject')) {
      severity = 'error';
      action_type = 'LOSS';
    }
  }

  // Try to extract PnL from message
  const pnlMatch = msg.match(/pnl[:\s=]+([+-]?\$?[\d.]+)/i) ?? msg.match(/([+-]\$[\d.]+)/);
  if (pnlMatch) {
    pnl_usdc = parseFloat(pnlMatch[1].replace('$', ''));
  }

  return {
    id: idCounter--,
    action_type,
    pnl_usdc,
    market_name,
    severity,
    message: msg.slice(0, 120),
    timestamp: e.ts,
  };
}

export function useEngineLogs(intervalMs = 3000): ExecutionLog[] {
  const [logs, setLogs] = useState<ExecutionLog[]>([]);
  const sinceRef = useRef<string>('');

  const poll = useCallback(async () => {
    try {
      const url = sinceRef.current
        ? `/api/engine-logs?n=50&since=${encodeURIComponent(sinceRef.current)}`
        : '/api/engine-logs?n=50';
      const r = await fetch(url);
      if (!r.ok) return;
      const data = await r.json() as { lines: EngineLogLine[] };
      if (!data.lines?.length) return;

      // Update since cursor
      sinceRef.current = data.lines[data.lines.length - 1].ts;

      const newLogs = data.lines.map(toExecutionLog);
      setLogs(prev => {
        const combined = [...prev, ...newLogs];
        return combined.slice(-80); // keep last 80
      });
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    poll(); // immediate first fetch
    const id = setInterval(poll, intervalMs);
    return () => clearInterval(id);
  }, [poll, intervalMs]);

  return logs;
}
