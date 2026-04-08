'use client';
import { useEffect, useRef, useState, useCallback } from 'react';

// ── Types ────────────────────────────────────────────────────────────────────

export type WsStatus = 'connecting' | 'connected' | 'disconnected';

export interface Heartbeat {
  balance: number;
  pnl_session: number;
  wins: number;
  losses: number;
  kill_streak: number;
  kills_today: number;
  daily_pnl: number;
  daily_goal: number;
  best_trade: { title: string; pnl: number };
  mode: string;
  open_count: number;
  ts: number;
}

export interface ExecutionLog {
  id: number;
  action_type: string;
  pnl_usdc?: number;
  market_name?: string;
  severity: string;
  message: string;
  timestamp: string;
}

export interface Position {
  token_id: string;
  title: string;
  leader?: string;
  size_usdc: number;
  entry_price: number;
  ts: number;
}

export interface BtcPoint {
  ts: number;
  price: number;
}

export interface GengarState {
  wsStatus: WsStatus;
  heartbeat: Heartbeat | null;
  execLogs: ExecutionLog[];
  positions: Record<string, Position>;
  btcHistory: BtcPoint[];
}

// ── Hook ──────────────────────────────────────────────────────────────────────

const MAX_LOGS = 50;
const MAX_BTC_HISTORY = 100;

const DEFAULT_HEARTBEAT: Heartbeat = {
  balance: 0,
  pnl_session: 0,
  wins: 0,
  losses: 0,
  kill_streak: 0,
  kills_today: 0,
  daily_pnl: 0,
  daily_goal: 0,
  best_trade: { title: '', pnl: 0 },
  mode: '--',
  open_count: 0,
  ts: Date.now() / 1000,
};

let logIdCounter = 0;

export function useGengarWS(): GengarState {
  const [wsStatus, setWsStatus] = useState<WsStatus>('connecting');
  const [heartbeat, setHeartbeat] = useState<Heartbeat | null>(null);
  const [execLogs, setExecLogs] = useState<ExecutionLog[]>([]);
  const [positions, setPositions] = useState<Record<string, Position>>({});
  const [btcHistory, setBtcHistory] = useState<BtcPoint[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const connect = useCallback(() => {
    const url =
      process.env.NEXT_PUBLIC_GENGAR_WS_URL || 'ws://localhost:8000/ws/stream';

    setWsStatus('connecting');

    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      setWsStatus('connected');
    };

    ws.onclose = () => {
      setWsStatus('disconnected');
      timerRef.current = setTimeout(connect, 3000);
    };

    ws.onerror = () => {
      setWsStatus('disconnected');
    };

    ws.onmessage = (e: MessageEvent) => {
      try {
        const msg = JSON.parse(e.data as string);

        switch (msg.type) {
          case 'heartbeat': {
            const hbTs = msg.ts ?? Date.now() / 1000;
            setHeartbeat({
              balance: msg.balance ?? 0,
              pnl_session: msg.pnl_session ?? 0,
              wins: msg.wins ?? 0,
              losses: msg.losses ?? 0,
              kill_streak: msg.kill_streak ?? 0,
              kills_today: msg.kills_today ?? 0,
              daily_pnl: msg.daily_pnl ?? 0,
              daily_goal: msg.daily_goal ?? 100,
              best_trade:
                msg.best_trade && typeof msg.best_trade === 'object'
                  ? { title: msg.best_trade.title ?? '', pnl: msg.best_trade.pnl ?? 0 }
                  : { title: '', pnl: typeof msg.best_trade === 'number' ? msg.best_trade : 0 },
              mode: msg.mode ?? '--',
              open_count: msg.open_count ?? 0,
              ts: hbTs,
            });
            // Track BTC price if included in heartbeat
            if (msg.btc_price != null && typeof msg.btc_price === 'number') {
              setBtcHistory(prev => [
                ...prev.slice(-(MAX_BTC_HISTORY - 1)),
                { ts: hbTs, price: msg.btc_price as number },
              ]);
            }
            break;
          }

          case 'execution_log': {
            const entry: ExecutionLog = {
              id: ++logIdCounter,
              action_type: msg.action_type ?? 'LOG',
              pnl_usdc: msg.pnl_usdc,
              market_name: msg.market_name,
              severity: msg.severity ?? 'info',
              message: msg.message ?? '',
              timestamp: msg.timestamp ?? new Date().toISOString(),
            };
            setExecLogs(prev => [...prev.slice(-(MAX_LOGS - 1)), entry]);
            break;
          }

          case 'position_update': {
            if (msg.open_positions && typeof msg.open_positions === 'object') {
              // Normalize: server sends {token_id: {...}} map
              const normalized: Record<string, Position> = {};
              for (const [tid, pos] of Object.entries(
                msg.open_positions as Record<string, Record<string, unknown>>
              )) {
                const p = pos as Record<string, unknown>;
                normalized[tid] = {
                  token_id: tid,
                  title: (p.title as string) || tid,   // || so empty string falls back to tid
                  leader: p.leader as string | undefined,
                  size_usdc: (p.size_usdc as number) ?? 0,
                  entry_price: (p.entry_price as number) ?? 0,
                  ts: (p.ts as number) ?? Date.now() / 1000,
                };
              }
              setPositions(normalized);
            }
            break;
          }

          // Legacy fallback
          case 'state':
          case 'log': {
            if (msg.balance != null) {
              setHeartbeat(prev => ({
                ...(prev ?? DEFAULT_HEARTBEAT),
                balance: msg.balance,
                pnl_session: msg.pnl ?? prev?.pnl_session ?? 0,
                mode: msg.mode ?? prev?.mode ?? '--',
              }));
            }
            if (msg.open_positions && typeof msg.open_positions === 'object') {
              // Normalize the same way position_update does so token_id is always present
              const normalized: Record<string, Position> = {};
              for (const [tid, pos] of Object.entries(
                msg.open_positions as Record<string, Record<string, unknown>>
              )) {
                const p = pos as Record<string, unknown>;
                normalized[tid] = {
                  token_id: tid,
                  title: (p.title as string) || tid,
                  leader: p.leader as string | undefined,
                  size_usdc: (p.size_usdc as number) ?? 0,
                  entry_price: (p.entry_price as number) ?? 0,
                  ts: (p.ts as number) ?? Date.now() / 1000,
                };
              }
              setPositions(normalized);
            }
            if (msg.type === 'log') {
              const entry: ExecutionLog = {
                id: ++logIdCounter,
                action_type: msg.action_type ?? msg.type,
                pnl_usdc: msg.pnl_usdc,
                market_name: msg.market_name,
                severity: msg.severity ?? 'info',
                message: msg.message ?? '',
                timestamp: new Date().toISOString(),
              };
              setExecLogs(prev => [...prev.slice(-(MAX_LOGS - 1)), entry]);
            }
            break;
          }
        }
      } catch {
        // silently ignore parse errors
      }
    };
  }, []);

  useEffect(() => {
    connect();
    return () => {
      wsRef.current?.close();
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [connect]);

  return { wsStatus, heartbeat, execLogs, positions, btcHistory };
}
