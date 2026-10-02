'use client';
import { useEffect, useRef, useState, useCallback } from 'react';
import type { RedeemerState, RedeemSuccess } from '@/components/RedemptionPanel';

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
  deployed_usdc?: number;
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
  // New fields:
  strategy?: string;       // "WEEKLY_CRYPTO" | "DAILY_BTC" | "GENGAR" | "AUTO_BTC" | etc.
  side?: string;           // "YES" | "NO"
  p_win?: number;          // confidence 0.0-1.0
  market_type?: string;    // "crypto_5m" | "sports" | etc.
  current_price?: number;  // FIX 4: live CLOB ask price (updates every 30s via WS heartbeat)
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
  const [redeemerState, setRedeemerState] = useState<RedeemerState | null>(null);
  const [redeemHistory, setRedeemHistory] = useState<RedeemSuccess[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const connect = useCallback(() => {
    // Engine WS broadcaster runs on port 8000/ws/stream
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
              deployed_usdc: msg.deployed_usdc ?? 0,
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

          case 'redeemer_state': {
            setRedeemerState(msg as unknown as RedeemerState);
            break;
          }

          case 'redeem_success': {
            setRedeemHistory(prev => [msg as unknown as RedeemSuccess, ...prev].slice(0, 20));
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
                  strategy:    (p.strategy as string) ?? undefined,
                  side:        (p.side as string) ?? undefined,
                  p_win:       (p.p_win_estimated as number) ?? undefined,
                  market_type: (p.market_type as string) ?? undefined,
                  current_price: (p.current_price as number) ?? undefined,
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
                  strategy:    (p.strategy as string) ?? undefined,
                  side:        (p.side as string) ?? undefined,
                  p_win:       (p.p_win_estimated as number) ?? undefined,
                  market_type: (p.market_type as string) ?? undefined,
                  current_price: (p.current_price as number) ?? undefined,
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

          // ── Bot server native format: {type, data, state} ──────────────────
          case 'INIT':
          case 'TICK':
          case 'TRADE_OPENED':
          case 'TRADE_CLOSED':
          case 'ALERT':
          case 'PRICE_UPDATE':
          case 'BLOCK_UPDATE':
          case 'KILL_SWITCH': {
            const s = msg.state as Record<string, unknown> | undefined;
            const d = msg.data as Record<string, unknown> | undefined;

            // Update heartbeat from state snapshot
            if (s) {
              const openPositions = s.open_positions as unknown[] ?? [];
              setHeartbeat(prev => ({
                ...(prev ?? DEFAULT_HEARTBEAT),
                balance:     (s.bankroll_current as number) ?? prev?.balance ?? 0,
                daily_pnl:   (s.pnl_today       as number) ?? prev?.daily_pnl ?? 0,
                wins:        (s.wins             as number) ?? prev?.wins ?? 0,
                losses:      (s.losses           as number) ?? prev?.losses ?? 0,
                open_count:  openPositions.length,
                mode:        (s.mode             as string) ?? prev?.mode ?? '--',
                kill_streak: (s.wins             as number) ?? prev?.kill_streak ?? 0,
                kills_today: (s.wins             as number) ?? prev?.kills_today ?? 0,
                daily_goal:  prev?.daily_goal ?? 5,
                pnl_session: (s.pnl_today        as number) ?? prev?.pnl_session ?? 0,
                best_trade:  prev?.best_trade ?? { title: '', pnl: 0 },
                ts:          Date.now() / 1000,
              }));

              // Update positions from array
              const posArr = s.open_positions as Array<Record<string, unknown>>;
              if (Array.isArray(posArr) && posArr.length >= 0) {
                const normalized: Record<string, Position> = {};
                for (const p of posArr) {
                  const tid = (p.token_id as string) ?? '';
                  normalized[tid] = {
                    token_id: tid,
                    title:    (p.asset as string) || tid,
                    leader:   (p.leader as string) ?? undefined,
                    size_usdc:    (p.size_usdc    as number) ?? 0,
                    entry_price:  (p.entry_price  as number) ?? 0,
                    ts:           (p.open_ts      as number) ?? (p._open_ts as number) ?? Date.now() / 1000,
                    strategy:    (p.strategy as string) ?? undefined,
                    side:        (p.side as string) ?? undefined,
                    p_win:       (p.p_win_estimated as number) ?? undefined,
                    market_type: (p.market_type as string) ?? undefined,
                    current_price: (p.current_price as number) ?? undefined,
                  };
                }
                setPositions(normalized);
              }
            }

            // Add execution log entry
            if (msg.type === 'TRADE_OPENED') {
              // Map strategy → action_type tag (GENGAR / GENGAR_ELITE / GENGAR_BTC / AUTO_BTC / HAUNTER / …)
              const strategy = String(d?.strategy ?? '').toUpperCase();
              const tag =
                strategy === 'COPY_TRADER'     ? 'GENGAR' :
                strategy === 'ELITE_COPY'      ? 'GENGAR_ELITE' :
                strategy === 'BTC_COPY_TRADER' ? 'GENGAR_BTC' :
                strategy || 'GENGAR';
              const entry: ExecutionLog = {
                id: ++logIdCounter,
                action_type: tag,
                pnl_usdc:    undefined,
                market_name: (d?.asset as string) ?? '',
                severity:    'success',
                message:     `ORDER FILLED ${d?.direction ?? '?'} $${d?.size_usdc ?? 0} @ ${d?.entry_price ?? 0}`,
                timestamp:   new Date().toISOString(),
              };
              setExecLogs(prev => [...prev.slice(-(MAX_LOGS - 1)), entry]);
            } else if (msg.type === 'TRADE_CLOSED') {
              const pnl = (d?.pnl_usdc as number) ?? 0;
              const entry: ExecutionLog = {
                id: ++logIdCounter,
                action_type: pnl >= 0 ? 'WIN' : 'LOSS',
                pnl_usdc:    pnl,
                market_name: (d?.asset as string) ?? '',
                severity:    pnl >= 0 ? 'success' : 'error',
                message:     `${d?.strategy ?? '?'} closed ${d?.direction ?? '?'} | entry ${d?.entry_price ?? 0} → exit ${d?.exit_price ?? 0}`,
                timestamp:   new Date().toISOString(),
              };
              setExecLogs(prev => [...prev.slice(-(MAX_LOGS - 1)), entry]);
              // Update heartbeat stats immediately on trade close
              setHeartbeat(prev => {
                const base = prev ?? DEFAULT_HEARTBEAT;
                const newWins   = pnl >= 0 ? base.wins + 1   : base.wins;
                const newLosses = pnl < 0  ? base.losses + 1 : base.losses;
                const newStreak = pnl >= 0 ? base.kill_streak + 1 : 0;
                const newKills  = pnl >= 0 ? base.kills_today + 1 : base.kills_today;
                const newPnl    = base.pnl_session + pnl;
                const bestTrade = pnl > (base.best_trade?.pnl ?? 0)
                  ? { title: (d?.asset as string) ?? '', pnl }
                  : base.best_trade;
                return {
                  ...base,
                  wins: newWins,
                  losses: newLosses,
                  kill_streak: newStreak,
                  kills_today: newKills,
                  pnl_session: newPnl,
                  best_trade: bestTrade,
                };
              });
            } else if (msg.type === 'ALERT') {
              const entry: ExecutionLog = {
                id: ++logIdCounter,
                action_type: 'ALERT',
                pnl_usdc:    undefined,
                market_name: undefined,
                severity:    (d?.level as string) ?? 'info',
                message:     (d?.message as string) ?? '',
                timestamp:   new Date().toISOString(),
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

  // ── REST polling fallback when WS is disconnected ────────────────────────────
  const wsStatusRef = useRef<WsStatus>('connecting');
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const applyState = useCallback((s: Record<string, unknown>) => {
    const posArr = s.open_positions as Array<Record<string, unknown>> ?? [];
    setHeartbeat(prev => ({
      ...(prev ?? DEFAULT_HEARTBEAT),
      balance:     (s.bankroll_current as number) ?? prev?.balance ?? 0,
      pnl_session: (s.pnl_today        as number) ?? prev?.pnl_session ?? 0,
      daily_pnl:   (s.pnl_today        as number) ?? prev?.daily_pnl ?? 0,
      wins:        (s.wins             as number) ?? prev?.wins ?? 0,
      losses:      (s.losses           as number) ?? prev?.losses ?? 0,
      open_count:  posArr.length,
      mode:        (s.mode             as string) ?? prev?.mode ?? '--',
      kill_streak: prev?.kill_streak ?? 0,
      kills_today: prev?.kills_today ?? 0,
      daily_goal:  prev?.daily_goal ?? 5,
      best_trade:  prev?.best_trade ?? { title: '', pnl: 0 },
      ts:          Date.now() / 1000,
    }));
    if (Array.isArray(posArr)) {
      const normalized: Record<string, Position> = {};
      for (const p of posArr) {
        const tid = (p.token_id as string) ?? '';
        if (!tid) continue;
        normalized[tid] = {
          token_id:    tid,
          title:       (p.asset as string) || (p.title as string) || tid,
          leader:      (p.leader as string) ?? undefined,
          size_usdc:   (p.size_usdc   as number) ?? 0,
          entry_price: (p.entry_price as number) ?? 0,
          ts:          (p.open_ts     as number) ?? (p._open_ts as number) ?? Date.now() / 1000,
          strategy:    (p.strategy as string) ?? undefined,
          side:        (p.side as string) ?? undefined,
          p_win:       (p.p_win_estimated as number) ?? undefined,
          market_type: (p.market_type as string) ?? undefined,
          current_price: (p.current_price as number) ?? undefined,
        };
      }
      setPositions(normalized);
    }
  }, []);

  useEffect(() => {
    // Poll REST every 5s when WS is not connected
    pollTimerRef.current = setInterval(async () => {
      if (wsStatusRef.current === 'connected') return;
      try {
        const r = await fetch('/bot/api/state');
        if (!r.ok) return;
        const data = await r.json() as Record<string, unknown>;
        applyState(data);
        // Mark as connected via polling so badge shows correctly
        if (wsStatusRef.current === 'disconnected') {
          setWsStatus('connected');
          wsStatusRef.current = 'connected';
        }
      } catch { /* bot offline */ }
    }, 5000);
    return () => { if (pollTimerRef.current) clearInterval(pollTimerRef.current); };
  }, [applyState]);

  // Track wsStatus in ref so polling interval can read it without stale closure
  useEffect(() => {
    wsStatusRef.current = wsStatus;
  }, [wsStatus]);

  useEffect(() => {
    connect();
    return () => {
      wsRef.current?.close();
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [connect]);

  return { wsStatus, heartbeat, execLogs, positions, btcHistory, redeemerState, redeemHistory };
}
