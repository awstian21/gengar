'use client';
import { useEffect, useState } from 'react';
import type { Heartbeat, WsStatus } from '@/hooks/useGengarWS';

const GENGAR_ASCII = `
 ██████╗ ███████╗███╗   ██╗ ██████╗  █████╗ ██████╗
██╔════╝ ██╔════╝████╗  ██║██╔════╝ ██╔══██╗██╔══██╗
██║  ███╗█████╗  ██╔██╗ ██║██║  ███╗███████║██████╔╝
██║   ██║██╔══╝  ██║╚██╗██║██║   ██║██╔══██║██╔══██╗
╚██████╔╝███████╗██║ ╚████║╚██████╔╝██║  ██║██║  ██║
 ╚═════╝ ╚══════╝╚═╝  ╚═══╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝`.trim();

// ── Timezone abbreviation helper ─────────────────────────────────────────────

function getTzAbbr(): string {
  try {
    const dtf = new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' });
    const parts = dtf.formatToParts(new Date());
    return parts.find(p => p.type === 'timeZoneName')?.value ?? 'LT';
  } catch {
    return 'LT';
  }
}

// ── Dual clock: UTC | LOCAL ───────────────────────────────────────────────────

function DualClock() {
  const [utcTime, setUtcTime] = useState('');
  const [localTime, setLocalTime] = useState('');
  const [tzAbbr] = useState(() => getTzAbbr());

  useEffect(() => {
    const tick = () => {
      const now = new Date();

      // UTC clock
      const uh = now.getUTCHours().toString().padStart(2, '0');
      const um = now.getUTCMinutes().toString().padStart(2, '0');
      const us = now.getUTCSeconds().toString().padStart(2, '0');
      setUtcTime(`${uh}:${um}:${us}`);

      // Local clock
      const lh = now.getHours().toString().padStart(2, '0');
      const lm = now.getMinutes().toString().padStart(2, '0');
      const ls = now.getSeconds().toString().padStart(2, '0');
      setLocalTime(`${lh}:${lm}:${ls}`);
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <div className="flex items-center gap-2 text-xs font-mono text-matrix-dim glow-text-dim">
      <span>
        <span className="text-terminal-muted text-3xs tracking-widest">UTC</span>
        {' '}
        <span>{utcTime}</span>
      </span>
      <span className="text-terminal-muted">|</span>
      <span>
        <span className="text-terminal-muted text-3xs tracking-widest">LOCAL</span>
        {' '}
        <span>{localTime}</span>
        {' '}
        <span className="text-3xs text-terminal-muted">{tzAbbr}</span>
      </span>
    </div>
  );
}

function BankrollBar({ balance, dailyPnl, dailyGoal }: { balance: number; dailyPnl: number; dailyGoal: number }) {
  const pct = dailyGoal > 0 ? Math.min(100, Math.max(0, (dailyPnl / dailyGoal) * 100)) : 0;
  const isPositive = dailyPnl >= 0;

  return (
    <div className="flex-1 max-w-xs">
      <div className="flex justify-between text-2xs font-mono mb-0.5">
        <span className="text-matrix-dim">DAILY GOAL</span>
        <span className={isPositive ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}>
          {isPositive ? '[+]' : '[-]'}{Math.abs(dailyPnl).toFixed(2)} / {dailyGoal.toFixed(0)} USDC
        </span>
      </div>
      <div className="h-1 bg-terminal-muted terminal-border">
        <div
          className={`h-full transition-all duration-700 ${isPositive ? 'xp-bar-fill' : 'bg-red-accent'}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

interface Props {
  heartbeat: Heartbeat | null;
  wsStatus: WsStatus;
}

export function AsciiHeader({ heartbeat, wsStatus }: Props) {
  const hb = heartbeat;
  const mode = hb?.mode ?? '--';
  const balance = hb?.balance ?? 0;
  const pnl = hb?.pnl_session ?? 0;
  const isLive = mode === 'LIVE';

  const wsColor =
    wsStatus === 'connected'   ? 'text-matrix border-matrix-dark glow-text-dim' :
    wsStatus === 'connecting'  ? 'text-matrix-mid border-matrix-dark' :
    'text-red-accent border-red-dim pulse-red';

  return (
    <header className="shrink-0 border-b border-terminal-border bg-terminal-bg">
      {/* ASCII art row */}
      <div className="flex items-start gap-6 px-4 pt-2 pb-1">
        <pre className="ascii-art text-[6px] sm:text-[7px] md:text-[8px] leading-tight flicker select-none">
          {GENGAR_ASCII}
        </pre>
        <div className="flex flex-col gap-1 mt-1 ml-auto text-right shrink-0">
          <DualClock />
          <span className={`text-2xs font-mono px-2 py-0.5 border font-bold tracking-widest ${isLive ? 'badge-live' : 'badge-sim'}`}>
            {mode}
          </span>
          <span className={`text-2xs font-mono px-2 py-0.5 border tracking-wider ${wsColor}`}>
            WS {wsStatus.toUpperCase()}
          </span>
        </div>
      </div>

      {/* Stats bar — no emojis */}
      <div className="flex items-center gap-6 px-4 py-1.5 border-t border-terminal-border">
        <StatPill label="BALANCE" value={`$${balance.toFixed(2)}`} colorClass="text-matrix glow-text-dim" />
        <StatPill
          label="SESSION P&L"
          value={`${pnl >= 0 ? '[+]' : '[-]'}$${Math.abs(pnl).toFixed(2)}`}
          colorClass={pnl >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}
        />
        <StatPill label="WINS" value={`[+] ${hb?.wins ?? 0}`} colorClass="text-matrix" />
        <StatPill label="LOSSES" value={`[-] ${hb?.losses ?? 0}`} colorClass="text-red-accent" />
        <StatPill label="STREAK" value={`x${hb?.kill_streak ?? 0}`} colorClass="text-matrix-hi" />
        <StatPill label="OPEN" value={`[>] ${hb?.open_count ?? 0}`} colorClass="text-matrix-mid" />
        <div className="ml-auto">
          <BankrollBar
            balance={balance}
            dailyPnl={hb?.daily_pnl ?? 0}
            dailyGoal={hb?.daily_goal ?? 100}
          />
        </div>
      </div>
    </header>
  );
}

function StatPill({ label, value, colorClass }: { label: string; value: string; colorClass: string }) {
  return (
    <div className="flex flex-col">
      <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">{label}</span>
      <span className={`text-xs font-mono font-bold ${colorClass}`}>{value}</span>
    </div>
  );
}
