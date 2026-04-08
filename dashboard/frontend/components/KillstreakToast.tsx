'use client';
import { useEffect, useRef } from 'react';
import { motion, AnimatePresence, useAnimate, stagger } from 'framer-motion';
import { useGamification, type KillstreakEvent, type PersonaId } from '@/lib/useGamification';

// ─────────────────────────────────────────────
// CONFIG — per persona visual styling
// ─────────────────────────────────────────────

interface PersonaStyle {
  accent: string;
  accentDim: string;
  glow: string;
  prefix: string;
  font: string;
}

const PERSONA_STYLES: Record<PersonaId, PersonaStyle> = {
  esports: {
    accent:    '#00FF41',
    accentDim: '#00A829',
    glow:      '0 0 20px #00FF4160, 0 0 60px #00FF4120',
    prefix:    '[GAME]',
    font:      '"JetBrains Mono", monospace',
  },
  wallstreet: {
    accent:    '#FFB800',
    accentDim: '#A37800',
    glow:      '0 0 20px #FFB80060, 0 0 60px #FFB80020',
    prefix:    '[USD]',
    font:      '"JetBrains Mono", monospace',
  },
  stoic: {
    accent:    '#7852FF',
    accentDim: '#3D2A8A',
    glow:      '0 0 20px #7852FF60, 0 0 60px #7852FF20',
    prefix:    '[SCALE]',
    font:      '"JetBrains Mono", monospace',
  },
};

// Streak → visual intensity
function getStreakTier(count: number): 'low' | 'mid' | 'high' | 'god' {
  if (count >= 6) return 'god';
  if (count >= 4) return 'high';
  if (count >= 2) return 'mid';
  return 'low';
}

// ─────────────────────────────────────────────
// SINGLE TOAST
// ─────────────────────────────────────────────

function KillstreakToast({
  event,
  onDismiss,
  index,
}: {
  event: KillstreakEvent;
  onDismiss: () => void;
  index: number;
}) {
  const style   = PERSONA_STYLES[event.personaId];
  const tier    = getStreakTier(event.streakCount);
  const [scope, animate] = useAnimate();
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Auto-dismiss: longer for god tier
  const DURATIONS = { low: 3500, mid: 4000, high: 4500, god: 6000 };
  const duration  = DURATIONS[tier];

  useEffect(() => {
    timeoutRef.current = setTimeout(onDismiss, duration);
    return () => { if (timeoutRef.current) clearTimeout(timeoutRef.current); };
  }, [duration, onDismiss]);

  // God-tier: extra border flash animation
  useEffect(() => {
    if (tier === 'god' && scope.current) {
      animate(scope.current, {
        borderColor: [style.accentDim, style.accent, style.accentDim],
        boxShadow: [
          `0 0 8px ${style.accent}40`,
          `0 0 30px ${style.accent}90, 0 0 60px ${style.accent}40`,
          `0 0 8px ${style.accent}40`,
        ],
      }, { duration: 1.2, repeat: Infinity, ease: 'easeInOut' });
    }
  }, [tier, style, animate, scope]);

  const isPnlPositive = event.pnl >= 0;

  return (
    <motion.div
      ref={scope}
      layout
      initial={{ x: 420, opacity: 0, scale: 0.92 }}
      animate={{ x: 0, opacity: 1, scale: 1 }}
      exit={{
        x: 420,
        opacity: 0,
        scale: 0.9,
        transition: { duration: 0.25, ease: 'easeIn' },
      }}
      transition={{
        type: 'spring',
        stiffness: 380,
        damping: 28,
        delay: index * 0.06,
      }}
      onClick={onDismiss}
      style={{
        fontFamily: style.font,
        borderColor: tier === 'god' ? style.accent : style.accentDim,
        boxShadow: tier === 'god'
          ? `0 0 20px ${style.accent}40, 0 0 60px ${style.accent}15`
          : `0 2px 16px rgba(0,0,0,0.6)`,
      }}
      className="
        relative w-[340px] cursor-pointer select-none
        bg-[#0D0D12] border rounded-md overflow-hidden
        hover:brightness-110 transition-[filter]
      "
    >
      {/* ── Top accent bar ── */}
      <motion.div
        initial={{ scaleX: 0 }}
        animate={{ scaleX: 1 }}
        transition={{ duration: 0.45, ease: 'easeOut', delay: 0.1 }}
        style={{ background: style.accent, transformOrigin: 'left' }}
        className="absolute top-0 left-0 right-0 h-[2px]"
      />

      {/* ── Progress bar (auto-dismiss timer) ── */}
      <motion.div
        initial={{ scaleX: 1 }}
        animate={{ scaleX: 0 }}
        transition={{ duration: duration / 1000, ease: 'linear' }}
        style={{ background: style.accentDim, transformOrigin: 'left' }}
        className="absolute bottom-0 left-0 right-0 h-[2px]"
      />

      {/* ── Scanline overlay for god tier ── */}
      {tier === 'god' && (
        <motion.div
          className="absolute inset-0 pointer-events-none"
          animate={{ backgroundPosition: ['0% 0%', '0% 100%'] }}
          transition={{ duration: 3, repeat: Infinity, ease: 'linear' }}
          style={{
            background: `repeating-linear-gradient(
              0deg,
              transparent,
              transparent 3px,
              ${style.accent}08 3px,
              ${style.accent}08 4px
            )`,
          }}
        />
      )}

      <div className="p-3 relative z-10">
        {/* ── Header row: streak badge + emoji ── */}
        <div className="flex items-center justify-between mb-1.5">
          <div className="flex items-center gap-2">
            {/* Kill count badge */}
            <motion.div
              initial={{ scale: 0.5, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ type: 'spring', stiffness: 500, damping: 20, delay: 0.15 }}
              style={{
                background: style.accentDim,
                color: style.accent,
                border: `1px solid ${style.accent}60`,
              }}
              className="text-[10px] font-bold px-2 py-0.5 rounded-full"
            >
              {event.streakCount === 1 ? '×1' : `×${event.streakCount} STREAK`}
            </motion.div>

            <span className="text-[10px] text-[#6B7280]">
              {event.personaId.toUpperCase()}
            </span>
          </div>

          <span className="text-base leading-none">{PERSONA_STYLES[event.personaId].prefix}</span>
        </div>

        {/* ── Main label (the killstreak name) ── */}
        <motion.div
          initial={{ y: 6, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          transition={{ delay: 0.18, duration: 0.3, ease: 'easeOut' }}
        >
          <div
            style={{ color: style.accent }}
            className={`font-black tracking-widest leading-tight mb-0.5 ${
              tier === 'god' ? 'text-lg' :
              tier === 'high' ? 'text-base' :
              'text-sm'
            }`}
          >
            {event.label}
          </div>

          <div className="text-[11px] text-[#6B7280] leading-snug">
            {event.sublabel}
          </div>
        </motion.div>

        {/* ── Bottom row: PnL + market ── */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.3 }}
          className="flex items-center justify-between mt-2 pt-2 border-t border-[#1E1E2E]"
        >
          {event.marketId && (
            <span className="text-[10px] text-[#6B7280] truncate max-w-[180px] font-mono">
              {event.marketId}
            </span>
          )}

          <span
            className={`font-mono text-sm font-bold ml-auto ${
              isPnlPositive ? 'text-[#00FF41]' : 'text-[#FF2A55]'
            }`}
          >
            {isPnlPositive ? '+' : ''}${event.pnl.toFixed(2)} USDC
          </span>
        </motion.div>
      </div>
    </motion.div>
  );
}

// ─────────────────────────────────────────────
// TOAST CONTAINER — stacked list in top-right
// ─────────────────────────────────────────────

export function KillstreakToastContainer() {
  const { toastQueue, dismissToast } = useGamification();

  return (
    <div
      className="fixed top-16 right-4 z-[9999] flex flex-col gap-2 items-end pointer-events-none"
      aria-live="polite"
      aria-label="Trade announcements"
    >
      <AnimatePresence mode="popLayout">
        {toastQueue.map((event, index) => (
          <div key={event.id} className="pointer-events-auto">
            <KillstreakToast
              event={event}
              onDismiss={() => dismissToast(event.id)}
              index={index}
            />
          </div>
        ))}
      </AnimatePresence>
    </div>
  );
}

// ─────────────────────────────────────────────
// PERSONA SELECTOR WIDGET
// Drop this anywhere in the sidebar or settings panel
// ─────────────────────────────────────────────

export function PersonaSelector() {
  const { persona, setPersona } = useGamification();

  const options: { id: PersonaId; label: string; emoji: string; desc: string }[] = [
    { id: 'esports',    label: 'Esports',     emoji: '[GAME]', desc: 'Dota 2 / Quake style' },
    { id: 'wallstreet', label: 'Wall St.',     emoji: '[USD]',  desc: 'Gordon Gekko mode' },
    { id: 'stoic',      label: 'Stoic',        emoji: '[SCALE]', desc: 'Marcus Aurelius mode' },
  ];

  return (
    <div className="space-y-1">
      <div className="text-[10px] text-[#6B7280] uppercase tracking-widest font-mono mb-2">
        Announcer Persona
      </div>
      {options.map((opt) => {
        const isActive = persona === opt.id;
        const style    = PERSONA_STYLES[opt.id];
        return (
          <motion.button
            key={opt.id}
            whileTap={{ scale: 0.97 }}
            onClick={() => setPersona(opt.id)}
            style={isActive ? {
              borderColor: style.accent,
              background: `${style.accent}10`,
              color: style.accent,
            } : {}}
            className={`w-full flex items-center gap-2 px-3 py-2 rounded border text-left transition-colors ${
              isActive
                ? ''
                : 'border-[#1E1E2E] text-[#6B7280] hover:border-[#3D2A8A] hover:text-[#E2E8F0]'
            }`}
          >
            <span className="text-sm">{opt.emoji}</span>
            <div className="flex-1 min-w-0">
              <div className="text-xs font-mono font-semibold leading-none mb-0.5">
                {opt.label}
              </div>
              <div className="text-[10px] opacity-70">{opt.desc}</div>
            </div>
            {isActive && (
              <motion.div
                layoutId="persona-active"
                style={{ background: style.accent }}
                className="w-1.5 h-1.5 rounded-full flex-shrink-0"
              />
            )}
          </motion.button>
        );
      })}
    </div>
  );
}
