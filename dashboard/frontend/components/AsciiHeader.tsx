'use client';
import { useEffect, useState } from 'react';
import dynamic from 'next/dynamic';
import type { Heartbeat, WsStatus } from '@/hooks/useGengarWS';

const MiniRain = dynamic(() => import('@/components/MiniRain'), { ssr: false });
const RainStrip = dynamic(() => import('@/components/RainStrip'), { ssr: false });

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
  realBalance?: number;
  xpState?: { level: number; totalXP: number; title: string };
}

export function AsciiHeader({ heartbeat, wsStatus, realBalance, xpState }: Props) {
  // Gate client-only values (xpState from localStorage, realBalance from fetch)
  // to avoid hydration mismatch on first render.
  const [mounted, setMounted] = useState(false);
  useEffect(() => { setMounted(true); }, []);

  const hb = heartbeat;
  const mode = hb?.mode ?? '--';
  // On-chain wallet value (Data API) is source of truth; heartbeat is fallback.
  // Always render 0 on server to match initial client state.
  const balance = mounted
    ? (realBalance && realBalance > 0 ? realBalance : (hb?.balance ?? 0))
    : 0;
  const pnl = hb?.pnl_session ?? 0;
  const isLive = mode === 'LIVE';

  const wsColor =
    wsStatus === 'connected'   ? 'text-matrix border-matrix-dark glow-text-dim' :
    wsStatus === 'connecting'  ? 'text-matrix-mid border-matrix-dark' :
    'text-red-accent border-red-dim pulse-red';

  return (
    <header className="relative shrink-0 border-b border-terminal-border bg-terminal-bg overflow-hidden">
      {/* ── Full-header matrix rain backdrop ────────────────────────────────
          Absolute-positioned canvas covering the entire header surface so the
          black background reads as a fully-animated matrix tapestry. Content
          overlays on top via `relative z-10`. */}
      <div
        className="absolute inset-0 pointer-events-none"
        style={{ opacity: 0.50 }}
        aria-hidden="true"
      >
        <RainStrip density={18} speed={1.3} charSize={11} />
      </div>
      {/* Subtle vertical gradient so content stays legible on top of the rain */}
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background:
            'linear-gradient(180deg, rgba(0,0,0,0.50) 0%, rgba(0,0,0,0.30) 40%, rgba(0,0,0,0.55) 100%)',
        }}
        aria-hidden="true"
      />

      {/* ── Foreground content (z-10 so it floats above the rain) ──────── */}
      <div className="relative z-10">
        {/* Thin accent strip at the very top echoing the original banner */}
        <div
          className="w-full border-b border-matrix/20"
          style={{ height: '14px' }}
          aria-hidden="true"
        >
          <RainStrip height={14} density={11} speed={2.0} charSize={9} />
        </div>

        {/* ASCII art row */}
        <div className="flex items-start gap-2 sm:gap-3 px-2 sm:px-4 pt-2 pb-1 min-w-0">
          {/* Left: ASCII (hidden on mobile) + GENGAR OS title + inline rain */}
          <div className="flex flex-col gap-0.5 min-w-0 flex-1">
            <pre className="hidden sm:block ascii-art text-[6px] sm:text-[7px] md:text-[8px] leading-tight flicker select-none">
              {GENGAR_ASCII}
            </pre>
            <div className="flex items-center gap-2 pl-0.5 flex-wrap">
              <span
                className="font-mono font-black tracking-[0.25em] text-matrix glow-text"
                style={{ fontSize: '11px', textShadow: '0 0 8px #00FF41, 0 0 16px #00FF4155' }}
              >
                GENGAR OS
              </span>
              {/* Inline rain accent next to the brand name — framed so it pops
                  against the header-wide rain backdrop. */}
              <div
                className="hidden sm:block border border-matrix/40"
                style={{
                  width: '140px',
                  height: '18px',
                  background: '#000',
                  boxShadow: '0 0 8px #00FF4133, inset 0 0 10px #00FF4122',
                }}
                aria-hidden="true"
              >
                <RainStrip height={18} density={14} speed={2.1} charSize={10} />
              </div>
              <span className="text-3xs font-mono text-terminal-muted tracking-widest truncate">v2.1 // POLYMARKET</span>
            </div>
          </div>

          {/* Mini rain columns — hidden on mobile */}
          <div className="hidden md:flex items-end self-stretch pb-1 gap-1 opacity-70">
            <MiniRain cols={5} rows={7} />
          </div>

          {/* Right: clock + badges */}
          <div className="flex flex-col gap-1 mt-0 ml-auto text-right shrink-0">
            <DualClock />
            <div className="flex gap-1 justify-end">
              <span className={`text-2xs font-mono px-1.5 py-0.5 border font-bold tracking-wider ${isLive ? 'badge-live' : 'badge-sim'}`}>
                {mode}
              </span>
              <span className={`text-2xs font-mono px-1.5 py-0.5 border tracking-wider ${wsColor}`}>
                {wsStatus === 'connected' ? 'WS [+]' : wsStatus === 'connecting' ? 'WS ...' : 'WS [x]'}
              </span>
            </div>
          </div>
        </div>

        {/* Stats bar — wraps on mobile */}
        <div className="flex items-center flex-wrap gap-x-3 gap-y-1 sm:gap-4 px-2 sm:px-4 py-1.5 border-t border-terminal-border">
        <StatPill label="BALANCE" value={`$${balance.toFixed(2)}`} colorClass="text-matrix glow-text-dim" />
        <StatPill
          label="P&L"
          value={`${pnl >= 0 ? '[+]' : '[-]'}$${Math.abs(pnl).toFixed(2)}`}
          colorClass={pnl >= 0 ? 'text-matrix glow-text-dim' : 'text-red-accent glow-red'}
        />
        <StatPill label="WINS" value={`[+] ${hb?.wins ?? 0}`} colorClass="text-matrix" />
        <StatPill label="LOSSES" value={`[-] ${hb?.losses ?? 0}`} colorClass="text-matrix/50" />
        <StatPill label="STREAK" value={`x${hb?.kill_streak ?? 0}`} colorClass="text-matrix-hi" />
        <StatPill label="OPEN" value={`[>] ${hb?.open_count ?? 0}`} colorClass="text-matrix-mid" />
        {/* LVL + rank — same row as balance. Mounted gate prevents hydration mismatch. */}
        {mounted && xpState && (
          <div className="flex items-center gap-1.5 border border-matrix/30 px-2 py-0.5 bg-matrix/5">
            <span className="text-2xs font-mono text-terminal-muted">LVL</span>
            <span className="text-sm font-mono font-bold text-matrix" style={{ textShadow: '0 0 6px #00FF41' }}>
              {xpState.level}
            </span>
            <span className="hidden sm:inline text-2xs font-mono text-matrix-mid tracking-widest">{xpState.title.toUpperCase()}</span>
            <span className="text-3xs font-mono text-terminal-muted ml-1">{xpState.totalXP.toLocaleString()} XP</span>
          </div>
        )}
          {/* BankrollBar: hidden on mobile (<md) to save space; visible from md up */}
          <div className="ml-auto hidden md:block">
            <BankrollBar
              balance={balance}
              dailyPnl={hb?.daily_pnl ?? 0}
              dailyGoal={hb?.daily_goal ?? 100}
            />
          </div>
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
