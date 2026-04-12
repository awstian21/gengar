'use client';
import { motion } from 'framer-motion';
import type { ExecutionLog } from '@/hooks/useGengarWS';

// ── Agent definitions ─────────────────────────────────────────────────────────

const AGENTS = [
  { id: 'copy_trader',   label: 'CopyTrader',    icon: '↗', desc: 'Elite copy engine' },
  { id: 'auto_btc',      label: 'AutoBTC',        icon: '₿', desc: 'BTC v10 | WR 84.6% | $100' },
  { id: 'auto_eth',      label: 'AutoETH',        icon: 'Ξ', desc: 'ETH v1.2 | WR ~55% | $25' },
  { id: 'auto_sol',      label: 'AutoSOL',        icon: '◎', desc: 'SOL v1.6 | WR ~58% | $20' },
  { id: 'auto_xrp',      label: 'AutoXRP',        icon: '✦', desc: 'XRP v1.5 | WR ~60% | $30' },
  { id: 'latency_arb',   label: 'LatencyArb',     icon: '⚡', desc: 'Speed arbitrage' },
  { id: 'whale_detector',label: 'WhaleDetector',  icon: 'W', desc: 'Large order flow' },
  { id: 'arb_scanner',   label: 'ArbScanner',     icon: '⊙', desc: 'Cross-market arb' },
  { id: 'elite_copy',    label: 'EliteCopy',      icon: '★', desc: 'Top-tier leaders' },
] as const;

type AgentId = typeof AGENTS[number]['id'];

// ── Derive per-agent stats from log feed ───────────────────────────────────────

interface AgentStats {
  wins: number;
  losses: number;
  pnl: number;
  lastActive: number; // ms since epoch
}

function deriveStats(logs: ExecutionLog[]): Record<string, AgentStats> {
  const stats: Record<string, AgentStats> = {};

  for (const log of logs) {
    // Try to match agent from action_type or message
    const text = `${log.action_type ?? ''} ${log.message ?? ''}`.toLowerCase();
    let agentId: string | null = null;

    if (text.includes('copy_trader') || text.includes('copytrader')) agentId = 'copy_trader';
    else if (text.includes('auto_btc') || text.includes('autobtc') || text.includes('[auto_btc]')) agentId = 'auto_btc';
    else if (text.includes('auto_eth') || text.includes('[auto_eth]')) agentId = 'auto_eth';
    else if (text.includes('auto_sol') || text.includes('[auto_sol]')) agentId = 'auto_sol';
    else if (text.includes('auto_xrp') || text.includes('[auto_xrp]')) agentId = 'auto_xrp';
    else if (text.includes('latency') || text.includes('lat_arb')) agentId = 'latency_arb';
    else if (text.includes('whale')) agentId = 'whale_detector';
    else if (text.includes('arb_scan') || text.includes('arbscanner')) agentId = 'arb_scanner';
    else if (text.includes('elite')) agentId = 'elite_copy';

    if (!agentId) continue;

    if (!stats[agentId]) stats[agentId] = { wins: 0, losses: 0, pnl: 0, lastActive: 0 };

    const s = stats[agentId];
    if (log.action_type?.includes('WIN')) s.wins++;
    if (log.action_type?.includes('LOSS')) s.losses++;
    if (log.pnl_usdc) s.pnl += log.pnl_usdc;

    const ts = log.timestamp ? new Date(log.timestamp).getTime() : 0;
    if (ts > s.lastActive) s.lastActive = ts;
  }

  return stats;
}

// ── XP calculation (simple, based on trade count + pnl) ───────────────────────

function calcLevel(wins: number, pnl: number): { level: number; xpPct: number; title: string } {
  const raw = wins * 10 + Math.max(0, pnl) * 2;
  const level = Math.floor(raw / 100) + 1;
  const xpPct = (raw % 100);

  const titles = ['ROOKIE', 'HUNTER', 'PREDATOR', 'ASSASSIN', 'WARLORD', 'LEGEND', 'PHANTOM'];
  const title = titles[Math.min(level - 1, titles.length - 1)];

  return { level, xpPct, title };
}

// ── Single card ────────────────────────────────────────────────────────────────

interface CardProps {
  agent: typeof AGENTS[number];
  stats: AgentStats | undefined;
  index: number;
}

function AgentCard({ agent, stats, index }: CardProps) {
  const wins = stats?.wins ?? 0;
  const losses = stats?.losses ?? 0;
  const pnl = stats?.pnl ?? 0;
  const total = wins + losses;
  const wr = total > 0 ? ((wins / total) * 100).toFixed(0) : '--';
  const { level, xpPct, title } = calcLevel(wins, pnl);

  const secsSinceActive = stats?.lastActive
    ? (Date.now() - stats.lastActive) / 1000
    : Infinity;
  const isActive = secsSinceActive < 30;
  const isTrading = secsSinceActive < 5;

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.05, duration: 0.3 }}
      className={`agent-card p-2 rounded-none ${isActive ? 'agent-card-active' : ''} ${isTrading ? 'pulse-green' : ''}`}
    >
      {/* Row 1: icon + name + level */}
      <div className="flex items-center gap-2 mb-1">
        <span className="text-base leading-none">{agent.icon}</span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between">
            <span className={`text-2xs font-mono font-bold tracking-wider ${isActive ? 'text-matrix glow-text-dim' : 'text-terminal-muted'}`}>
              {agent.label}
            </span>
            <span className="text-3xs font-mono text-terminal-muted">LV{level}</span>
          </div>
          <span className="text-3xs font-mono text-terminal-muted tracking-widest">{title}</span>
        </div>
        {/* Active dot */}
        <div className={`w-1.5 h-1.5 rounded-full shrink-0 ${isActive ? 'bg-matrix' : 'bg-terminal-muted'}`} />
      </div>

      {/* XP bar */}
      <div className="h-0.5 bg-terminal-muted mb-1.5">
        <div className="xp-bar-fill h-full" style={{ width: `${xpPct}%` }} />
      </div>

      {/* Stats row */}
      <div className="flex gap-3">
        <MiniStat label="WR" value={`${wr}%`} green={parseInt(wr) >= 50} />
        <MiniStat label="W/L" value={`${wins}/${losses}`} green={wins > losses} />
        <MiniStat
          label="PNL"
          value={`${pnl >= 0 ? '+' : ''}${pnl.toFixed(1)}`}
          green={pnl >= 0}
        />
      </div>
    </motion.div>
  );
}

function MiniStat({ label, value, green }: { label: string; value: string; green: boolean }) {
  return (
    <div className="flex flex-col">
      <span className="text-3xs font-mono text-terminal-muted tracking-widest">{label}</span>
      <span className={`text-2xs font-mono font-bold ${green ? 'text-matrix' : 'text-red-accent'}`}>{value}</span>
    </div>
  );
}

// ── Container ─────────────────────────────────────────────────────────────────

interface Props {
  logs: ExecutionLog[];
}

export function AgentCards({ logs }: Props) {
  const statsByAgent = deriveStats(logs);

  return (
    <div className="flex flex-col h-full terminal-border bg-terminal-bg">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono">◈</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">AGENT STATUS</span>
        <span className="ml-auto text-2xs font-mono text-terminal-muted">
          {AGENTS.filter(a => statsByAgent[a.id]?.lastActive && (Date.now() - statsByAgent[a.id].lastActive) < 30000).length}/{AGENTS.length} ACTIVE
        </span>
      </div>

      {/* Cards */}
      <div className="flex-1 overflow-y-auto p-2 space-y-2">
        {AGENTS.map((agent, i) => (
          <AgentCard
            key={agent.id}
            agent={agent}
            stats={statsByAgent[agent.id]}
            index={i}
          />
        ))}
      </div>
    </div>
  );
}
