'use client';
import { useEffect, useRef, useState } from 'react';
import { TrophyRoom } from '@/components/TrophyRoom';
import { StreakWidget } from '@/components/ShareEngine';
import { AudioControls } from '@/components/AudioControls';
import { useGamification } from '@/lib/useGamification';

type LogEntry = { id: number; ts: string; action: string; msg: string; pnl?: number; severity: string };
type Position = { token_id: string; title: string; entry_price: number; size: number; current_price?: number };
type ModuleStatus = { name: string; active: boolean; trades?: number };

const MODULE_NAMES = ['ENGINE','COPY_TRADER','ELITE_COPY','ARB_SCAN','WHALE','AUTO_BTC','LAT_ARB','TRADER_SCAN'];

function severityColor(s: string, action: string) {
  if (action?.includes('[WIN]') || s === 'success') return 'text-[#00FF41]';
  if (action?.includes('[LOSS]') || s === 'error') return 'text-[#FF2A55]';
  if (action?.includes('SIGNAL') || action?.includes('KELLY')) return 'text-[#7852FF]';
  if (action?.includes('SKIP') || s === 'info') return 'text-[#4B5563]';
  if (s === 'warning') return 'text-[#FFB800]';
  return 'text-[#6B7280]';
}

export default function Dashboard() {
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [balance, setBalance] = useState(0);
  const [pnl, setPnl] = useState(0);
  const [mode, setMode] = useState('--');
  const [positions, setPositions] = useState<Record<string, Position>>({});
  const [modules, setModules] = useState<ModuleStatus[]>(MODULE_NAMES.map(n => ({ name: n, active: false })));
  const [showTrophies, setShowTrophies] = useState(false);
  const [wsStatus, setWsStatus] = useState<'connecting'|'connected'|'disconnected'>('connecting');
  const logEndRef = useRef<HTMLDivElement>(null);
  const logIdRef = useRef(0);
  const { onWin, onLoss } = useGamification();

  useEffect(() => {
    // Priority: env var → serveo tunnel (tonight's session) → localhost dev
    const WS_URL = process.env.NEXT_PUBLIC_GENGAR_WS_URL
      || 'wss://craniometrical-nondivisively-jessie.ngrok-free.dev/ws/stream';
    let ws: WebSocket;
    let reconnectTimer: ReturnType<typeof setTimeout>;

    function connect() {
      setWsStatus('connecting');
      ws = new WebSocket(WS_URL);

      ws.onopen = () => setWsStatus('connected');
      ws.onclose = () => {
        setWsStatus('disconnected');
        reconnectTimer = setTimeout(connect, 3000);
      };
      ws.onerror = () => setWsStatus('disconnected');

      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data);

          if (msg.type === 'state') {
            if (msg.balance != null) setBalance(msg.balance);
            if (msg.pnl != null) setPnl(msg.pnl);
            if (msg.mode) setMode(msg.mode);
            if (msg.open_positions) setPositions(msg.open_positions);
            if (msg.module_status) {
              setModules(MODULE_NAMES.map(n => ({
                name: n,
                active: !!msg.module_status[n.toLowerCase()]
              })));
            }
          }

          if (msg.type === 'log' || msg.type === 'execution_log') {
            const entry: LogEntry = {
              id: ++logIdRef.current,
              ts: new Date().toLocaleTimeString('en-US', { hour12: false }),
              action: msg.action_type || msg.type,
              msg: msg.message || '',
              pnl: msg.pnl_usdc,
              severity: msg.severity || 'info',
            };
            setLogs(prev => [...prev.slice(-200), entry]);

            if (msg.action_type === '[WIN]' && msg.pnl_usdc) {
              onWin({ pnl: msg.pnl_usdc, marketId: msg.market_id || 'unknown', marketName: msg.market_name || msg.message, yesPriceAtPeak: 0.9 });
            } else if (msg.action_type === '[LOSS]' && msg.pnl_usdc) {
              onLoss({ pnl: Math.abs(msg.pnl_usdc), marketId: msg.market_id || 'unknown' });
            }
          }
        } catch { /* ignore parse errors */ }
      };
    }

    connect();
    return () => { ws?.close(); clearTimeout(reconnectTimer); };
  }, [onWin, onLoss]);

  useEffect(() => { logEndRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [logs]);

  const posArr = Object.values(positions);
  const pnlColor = pnl >= 0 ? 'text-[#00FF41]' : 'text-[#FF2A55]';

  return (
    <div className="flex flex-col h-screen overflow-hidden bg-[#0D0D12]">
      {/* Header */}
      <header className="flex items-center gap-4 px-4 py-2 border-b border-[#1E1E2E] shrink-0">
        <span className="text-[#7852FF] font-mono font-bold text-sm tracking-widest">GENGAR OS</span>
        <div className="flex items-center gap-3 ml-2">
          <span className="text-[10px] font-mono text-[#6B7280]">BALANCE</span>
          <span className="text-sm font-mono text-[#E2E8F0]">${balance.toFixed(2)}</span>
          <span className="text-[10px] font-mono text-[#6B7280] ml-2">P&L</span>
          <span className={`text-sm font-mono ${pnlColor}`}>{pnl >= 0 ? '+' : ''}{pnl.toFixed(2)}</span>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <span className={`text-[9px] font-mono px-2 py-0.5 rounded border ${mode === 'LIVE' ? 'border-[#00FF41] text-[#00FF41]' : 'border-[#FFB800] text-[#FFB800]'}`}>{mode}</span>
          <span className={`text-[9px] font-mono px-2 py-0.5 rounded border ${wsStatus === 'connected' ? 'border-[#00FF41] text-[#00FF41]' : wsStatus === 'connecting' ? 'border-[#FFB800] text-[#FFB800]' : 'border-[#FF2A55] text-[#FF2A55]'}`}>WS {wsStatus.toUpperCase()}</span>
        </div>
      </header>

      {/* Main */}
      <div className="flex flex-1 overflow-hidden">
        {/* Left: Modules + Streak */}
        <aside className="w-48 flex flex-col gap-2 p-3 border-r border-[#1E1E2E] shrink-0 overflow-y-auto">
          <p className="text-[9px] font-mono text-[#4B5563] uppercase tracking-wider mb-1">Modules</p>
          {modules.map(m => (
            <div key={m.name} className="flex items-center gap-2">
              <span className={`w-1.5 h-1.5 rounded-full ${m.active ? 'bg-[#00FF41]' : 'bg-[#374151]'}`} />
              <span className={`text-[10px] font-mono ${m.active ? 'text-[#9CA3AF]' : 'text-[#374151]'}`}>{m.name}</span>
            </div>
          ))}
          <div className="mt-auto pt-3 border-t border-[#1E1E2E] space-y-3">
            <StreakWidget />
            <div className="border-t border-[#1E1E2E] pt-3">
              <AudioControls />
            </div>
          </div>
        </aside>

        {/* Center: Terminal log */}
        <main className="flex-1 flex flex-col overflow-hidden">
          <div className="flex items-center gap-2 px-3 py-1.5 border-b border-[#1E1E2E] shrink-0">
            <span className="text-[9px] font-mono text-[#4B5563] uppercase tracking-wider">Terminal</span>
            <span className="text-[9px] font-mono text-[#4B5563] ml-auto">{logs.length} entries</span>
          </div>
          <div className="flex-1 overflow-y-auto px-3 py-2 space-y-0.5">
            {logs.map(log => (
              <div key={log.id} className="flex gap-2 text-[10px] font-mono leading-5">
                <span className="text-[#374151] shrink-0">{log.ts}</span>
                <span className={`shrink-0 ${severityColor(log.severity, log.action)}`}>{log.action}</span>
                <span className="text-[#6B7280] truncate">{log.msg}</span>
                {log.pnl != null && (
                  <span className={`shrink-0 ml-auto ${log.pnl >= 0 ? 'text-[#00FF41]' : 'text-[#FF2A55]'}`}>
                    {log.pnl >= 0 ? '+' : ''}{log.pnl.toFixed(2)}
                  </span>
                )}
              </div>
            ))}
            <div ref={logEndRef} />
          </div>
        </main>

        {/* Right: Positions + Trophy toggle */}
        <aside className="w-64 flex flex-col border-l border-[#1E1E2E] shrink-0 overflow-y-auto">
          <div className="flex items-center gap-2 px-3 py-1.5 border-b border-[#1E1E2E]">
            <button onClick={() => setShowTrophies(false)} className={`text-[9px] font-mono px-2 py-0.5 rounded transition-colors ${!showTrophies ? 'text-[#7852FF] border border-[#7852FF]' : 'text-[#4B5563]'}`}>
              Positions {posArr.length > 0 && `(${posArr.length})`}
            </button>
            <button onClick={() => setShowTrophies(true)} className={`text-[9px] font-mono px-2 py-0.5 rounded transition-colors ${showTrophies ? 'text-[#FFB800] border border-[#FFB800]' : 'text-[#4B5563]'}`}>
              Trophies
            </button>
          </div>

          {showTrophies ? (
            <div className="flex-1 overflow-y-auto p-2"><TrophyRoom /></div>
          ) : (
            <div className="flex-1 overflow-y-auto p-2 space-y-2">
              {posArr.length === 0 ? (
                <p className="text-[10px] font-mono text-[#374151] text-center mt-8">No open positions</p>
              ) : posArr.map(p => (
                <div key={p.token_id} className="border border-[#1E1E2E] rounded p-2">
                  <p className="text-[10px] font-mono text-[#9CA3AF] truncate">{p.title}</p>
                  <div className="flex justify-between mt-1">
                    <span className="text-[9px] font-mono text-[#4B5563]">entry</span>
                    <span className="text-[9px] font-mono text-[#E2E8F0]">${p.entry_price?.toFixed(3)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[9px] font-mono text-[#4B5563]">size</span>
                    <span className="text-[9px] font-mono text-[#E2E8F0]">${p.size?.toFixed(2)}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
