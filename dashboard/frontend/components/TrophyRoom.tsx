'use client';
import { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useGamification, type Achievement } from '@/lib/useGamification';

// ─────────────────────────────────────────────
// RARITY CONFIG
// ─────────────────────────────────────────────

const RARITY_CONFIG = {
  common: {
    label: 'COMMON',
    border: '#1E1E2E',
    glow: 'transparent',
    badge: 'text-[#9CA3AF] border-[#1E1E2E] bg-[#13131A]',
    ring: 'border-[#1E1E2E]',
  },
  rare: {
    label: 'RARE',
    border: '#0070F3',
    glow: '#0070F320',
    badge: 'text-[#60A5FA] border-[#0070F340] bg-[#0070F310]',
    ring: 'border-[#0070F360]',
  },
  epic: {
    label: 'EPIC',
    border: '#7852FF',
    glow: '#7852FF20',
    badge: 'text-[#A78BFA] border-[#7852FF40] bg-[#7852FF10]',
    ring: 'border-[#7852FF60]',
  },
  legendary: {
    label: 'LEGENDARY',
    border: '#FFB800',
    glow: '#FFB80020',
    badge: 'text-[#FFB800] border-[#FFB80040] bg-[#FFB80010]',
    ring: 'border-[#FFB80060]',
  },
};

// ─────────────────────────────────────────────
// ACHIEVEMENT CARD
// ─────────────────────────────────────────────

function AchievementCard({
  achievement,
  onSelect,
}: {
  achievement: Achievement;
  onSelect: (a: Achievement) => void;
}) {
  const rarity   = RARITY_CONFIG[achievement.rarity];
  const unlocked = !!achievement.unlockedAt;
  const hasProgress = achievement.progress !== undefined && !unlocked;

  return (
    <motion.button
      whileHover={{ scale: 1.02, transition: { duration: 0.15 } }}
      whileTap={{ scale: 0.98 }}
      onClick={() => onSelect(achievement)}
      style={unlocked ? {
        borderColor: rarity.border,
        boxShadow: `0 0 16px ${rarity.glow}, inset 0 0 20px ${rarity.glow}`,
      } : {}}
      className={`
        relative w-full text-left rounded-md border overflow-hidden
        transition-[border-color,box-shadow] duration-300
        ${unlocked ? '' : 'border-[#1E1E2E] opacity-60 grayscale'}
        bg-[#13131A] p-3 group
      `}
    >
      {/* Shimmer effect on unlock */}
      {unlocked && (
        <motion.div
          className="absolute inset-0 pointer-events-none"
          animate={{ x: ['-100%', '100%'] }}
          transition={{ duration: 2.5, repeat: Infinity, repeatDelay: 4, ease: 'easeInOut' }}
          style={{
            background: `linear-gradient(90deg, transparent, ${rarity.glow.replace('20', '15')}, transparent)`,
          }}
        />
      )}

      {/* Lock overlay */}
      {!unlocked && (
        <div className="absolute inset-0 flex items-center justify-center bg-[#0D0D12]/40 rounded-md z-10">
          <span className="text-2xl opacity-50">[LOCK]</span>
        </div>
      )}

      {/* Rarity badge */}
      <div className={`
        absolute top-2 right-2 text-[9px] font-mono font-bold px-1.5 py-0.5 rounded border
        ${rarity.badge}
      `}>
        {rarity.label}
      </div>

      {/* Icon */}
      <div className={`
        w-10 h-10 rounded-lg border flex items-center justify-center text-xl mb-2
        ${unlocked ? rarity.ring : 'border-[#1E1E2E]'}
        bg-[#0D0D12]
      `}>
        {achievement.icon}
      </div>

      {/* Title */}
      <div className="font-mono font-bold text-xs leading-tight mb-0.5 text-[#E2E8F0] pr-14">
        {achievement.title}
      </div>

      {/* Description */}
      <div className="text-[10px] text-[#9CA3AF] leading-snug pr-4">
        {achievement.description}
      </div>

      {/* Progress bar (partial achievements) */}
      {hasProgress && (
        <div className="mt-2">
          <div className="flex justify-between text-[9px] font-mono text-[#9CA3AF] mb-1">
            <span>Progress</span>
            <span>{achievement.current?.toFixed(0)} / {achievement.target}</span>
          </div>
          <div className="h-1 rounded-full bg-[#1E1E2E] overflow-hidden">
            <motion.div
              initial={{ width: 0 }}
              animate={{ width: `${achievement.progress ?? 0}%` }}
              transition={{ duration: 0.8, ease: 'easeOut' }}
              style={{ background: rarity.border }}
              className="h-full rounded-full"
            />
          </div>
        </div>
      )}

      {/* Unlock timestamp */}
      {unlocked && achievement.unlockedAt && (
        <div className="mt-2 text-[9px] font-mono text-[#9CA3AF]">
          Unlocked {new Date(achievement.unlockedAt).toLocaleDateString('en-US', {
            month: 'short', day: 'numeric', year: 'numeric',
          })}
        </div>
      )}
    </motion.button>
  );
}

// ─────────────────────────────────────────────
// ACHIEVEMENT DETAIL MODAL
// ─────────────────────────────────────────────

function AchievementModal({
  achievement,
  onClose,
  onShare,
}: {
  achievement: Achievement;
  onClose: () => void;
  onShare: (a: Achievement) => void;
}) {
  const rarity   = RARITY_CONFIG[achievement.rarity];
  const unlocked = !!achievement.unlockedAt;

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      onClick={onClose}
      className="fixed inset-0 bg-black/70 backdrop-blur-sm z-[9998] flex items-center justify-center p-4"
    >
      <motion.div
        initial={{ scale: 0.88, y: 20, opacity: 0 }}
        animate={{ scale: 1, y: 0, opacity: 1 }}
        exit={{ scale: 0.92, y: 10, opacity: 0 }}
        transition={{ type: 'spring', stiffness: 350, damping: 28 }}
        onClick={(e) => e.stopPropagation()}
        style={unlocked ? {
          borderColor: rarity.border,
          boxShadow: `0 0 40px ${rarity.glow}, 0 0 80px ${rarity.glow}`,
        } : {}}
        className="w-full max-w-sm bg-[#0D0D12] border border-[#1E1E2E] rounded-xl overflow-hidden"
      >
        {/* Top gradient bar */}
        {unlocked && (
          <div
            style={{ background: `linear-gradient(90deg, transparent, ${rarity.border}, transparent)` }}
            className="h-px w-full"
          />
        )}

        <div className="p-6">
          {/* Icon + rarity */}
          <div className="flex items-start justify-between mb-4">
            <motion.div
              initial={{ rotate: -10, scale: 0.8 }}
              animate={{ rotate: 0, scale: 1 }}
              transition={{ type: 'spring', stiffness: 400, delay: 0.1 }}
              className={`
                w-16 h-16 rounded-xl border-2 flex items-center justify-center text-3xl
                bg-[#13131A]
                ${unlocked ? rarity.ring : 'border-[#1E1E2E] grayscale opacity-50'}
              `}
            >
              {achievement.icon}
            </motion.div>

            <div className="flex flex-col items-end gap-1">
              <span className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded border ${rarity.badge}`}>
                {rarity.label}
              </span>
              <span className={`text-[10px] font-mono ${unlocked ? 'text-[#00FF41]' : 'text-[#9CA3AF]'}`}>
                {unlocked ? '✓ UNLOCKED' : '○ LOCKED'}
              </span>
            </div>
          </div>

          {/* Title + description */}
          <h2 className="font-mono font-black text-lg text-[#E2E8F0] mb-2">
            {achievement.title}
          </h2>
          <p className="text-sm text-[#9CA3AF] leading-relaxed mb-4">
            {achievement.description}
          </p>

          {/* Progress */}
          {achievement.target && (
            <div className="mb-4">
              <div className="flex justify-between text-xs font-mono mb-1.5">
                <span className="text-[#9CA3AF]">Progress</span>
                <span style={{ color: rarity.border }}>
                  {achievement.current?.toFixed(achievement.id === 'volume_lord' ? 2 : 0)}
                  {' / '}
                  {achievement.target}
                  {achievement.id === 'volume_lord' ? ' USDC' : ''}
                </span>
              </div>
              <div className="h-2 rounded-full bg-[#1E1E2E] overflow-hidden">
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${Math.min(achievement.progress ?? 0, 100)}%` }}
                  transition={{ duration: 1, ease: 'easeOut', delay: 0.2 }}
                  style={{ background: rarity.border }}
                  className="h-full rounded-full"
                />
              </div>
            </div>
          )}

          {/* Unlock date */}
          {unlocked && achievement.unlockedAt && (
            <div className="text-xs font-mono text-[#9CA3AF] mb-4">
              Achieved on {new Date(achievement.unlockedAt).toLocaleString('en-US', {
                month: 'long', day: 'numeric', year: 'numeric',
                hour: '2-digit', minute: '2-digit',
              })}
            </div>
          )}

          {/* Action buttons */}
          <div className="flex gap-2">
            <button
              onClick={onClose}
              className="flex-1 py-2 rounded border border-[#1E1E2E] text-xs font-mono text-[#9CA3AF] hover:border-[#3D2A8A] hover:text-[#E2E8F0] transition-colors"
            >
              Close
            </button>
            {unlocked && (
              <motion.button
                whileTap={{ scale: 0.96 }}
                onClick={() => onShare(achievement)}
                style={{ background: rarity.border }}
                className="flex-1 py-2 rounded text-xs font-mono font-bold text-[#0D0D12] hover:brightness-110 transition-[filter]"
              >
                Share on X
              </motion.button>
            )}
          </div>
        </div>
      </motion.div>
    </motion.div>
  );
}

// ─────────────────────────────────────────────
// STATS BAR
// ─────────────────────────────────────────────

function StatsBar() {
  const { stats, achievements } = useGamification();
  const unlocked = achievements.filter((a) => !!a.unlockedAt).length;
  const winRate  = stats.totalWins + stats.totalLosses > 0
    ? ((stats.totalWins / (stats.totalWins + stats.totalLosses)) * 100).toFixed(1)
    : '0.0';

  const metrics = [
    { label: 'Total Wins',   value: stats.totalWins,          color: '#00FF41' },
    { label: 'Win Rate',     value: `${winRate}%`,            color: '#00FF41' },
    { label: 'Best Streak',  value: `×${stats.bestWinStreak}`, color: '#00FF88' },
    { label: 'Volume',       value: `$${stats.totalVolume.toFixed(0)}`, color: '#00FF41' },
    { label: 'Achievements', value: `${unlocked}/${achievements.length}`, color: '#00FF88' },
  ];

  return (
    <div className="grid grid-cols-5 gap-px bg-[#1E1E2E] rounded-lg overflow-hidden mb-4">
      {metrics.map((m) => (
        <div key={m.label} className="bg-[#13131A] px-3 py-2 text-center">
          <div style={{ color: m.color }} className="font-mono font-bold text-sm">
            {m.value}
          </div>
          <div className="text-[9px] text-[#9CA3AF] font-mono uppercase tracking-wide mt-0.5">
            {m.label}
          </div>
        </div>
      ))}
    </div>
  );
}

// ─────────────────────────────────────────────
// TROPHY ROOM — main export
// ─────────────────────────────────────────────

type StatusFilter = 'all' | 'unlocked' | 'locked';
type CategoryFilter = 'all' | 'general' | 'daily' | 'weekly' | 'monthly';

const CATEGORY_META: Record<CategoryFilter, { label: string; color: string }> = {
  all:     { label: 'All',     color: '#00FF41' },
  general: { label: 'General', color: '#00FF88' },
  daily:   { label: 'Daily',   color: '#00CC33' },
  weekly:  { label: 'Weekly',  color: '#7852FF' },
  monthly: { label: 'Monthly', color: '#FFB800' },
};

export function TrophyRoom() {
  const { achievements } = useGamification();
  const [selected, setSelected] = useState<Achievement | null>(null);
  const [filter, setFilter] = useState<StatusFilter>('all');
  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>('all');

  const filtered = achievements.filter((a) => {
    if (filter === 'unlocked' && !a.unlockedAt) return false;
    if (filter === 'locked'   &&  a.unlockedAt) return false;
    if (categoryFilter !== 'all' && a.category !== categoryFilter) return false;
    return true;
  });

  const unlockedCount = achievements.filter((a) => !!a.unlockedAt).length;

  // Count unlocked per category for the tab badges
  const countByCategory = (cat: CategoryFilter): { unlocked: number; total: number } => {
    const subset = cat === 'all'
      ? achievements
      : achievements.filter((a) => a.category === cat);
    return {
      unlocked: subset.filter((a) => !!a.unlockedAt).length,
      total: subset.length,
    };
  };

  const handleShare = (achievement: Achievement) => {
    const url = `${window.location.origin}/api/og?` + new URLSearchParams({
      type: 'achievement',
      title: achievement.title,
      description: achievement.description,
      icon: achievement.icon,
      rarity: achievement.rarity,
    });
    window.open(
      `https://twitter.com/intent/tweet?text=${encodeURIComponent(
        `[CUP] Achievement Unlocked on Gengar OS: ${achievement.title}\n${achievement.description}\n\nBuilt with quantitative edge. [G]`
      )}&url=${encodeURIComponent(url)}`,
      '_blank',
    );
  };

  return (
    <>
      <div className="h-full flex flex-col bg-[#0D0D12] rounded-md border border-[#1E1E2E] overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-4 py-3 border-b border-[#1E1E2E] flex-shrink-0 flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <span className="text-[#7852FF] text-sm">[CUP]</span>
            <span className="font-mono font-bold text-sm text-[#E2E8F0]">Trophy Room</span>
            <span className="text-[10px] font-mono text-[#9CA3AF]">
              {unlockedCount}/{achievements.length}
            </span>
          </div>

          {/* Status filter tabs */}
          <div className="flex gap-1">
            {(['all', 'unlocked', 'locked'] as const).map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`
                  text-[10px] font-mono px-2 py-1 rounded transition-colors
                  ${filter === f
                    ? 'bg-[#7852FF] text-white'
                    : 'text-[#9CA3AF] hover:text-[#E2E8F0]'
                  }
                `}
              >
                {f.charAt(0).toUpperCase() + f.slice(1)}
              </button>
            ))}
          </div>
        </div>

        {/* Category filter row */}
        <div className="flex items-center gap-1.5 px-4 py-2 border-b border-[#1E1E2E] flex-shrink-0 overflow-x-auto">
          {(['all', 'general', 'daily', 'weekly', 'monthly'] as const).map((c) => {
            const { unlocked, total } = countByCategory(c);
            const active = categoryFilter === c;
            const meta = CATEGORY_META[c];
            return (
              <button
                key={c}
                onClick={() => setCategoryFilter(c)}
                style={active ? {
                  borderColor: meta.color,
                  color: meta.color,
                  boxShadow: `0 0 10px ${meta.color}33, inset 0 0 12px ${meta.color}22`,
                } : {}}
                className={`
                  text-[10px] font-mono px-2.5 py-1 rounded border transition-all whitespace-nowrap
                  ${active
                    ? 'bg-[#0D0D12]'
                    : 'border-[#1E1E2E] text-[#9CA3AF] hover:text-[#E2E8F0] hover:border-[#3D2A8A]'
                  }
                `}
              >
                <span className="font-bold">{meta.label}</span>
                <span className="ml-1.5 opacity-70">{unlocked}/{total}</span>
              </button>
            );
          })}
        </div>

        {/* Stats */}
        <div className="px-4 pt-3 flex-shrink-0">
          <StatsBar />
        </div>

        {/* Bento grid of achievements */}
        <div className="flex-1 overflow-y-auto px-4 pb-4">
          <motion.div
            layout
            className="grid grid-cols-2 gap-2"
          >
            <AnimatePresence mode="popLayout">
              {filtered.map((achievement, i) => (
                <motion.div
                  key={achievement.id}
                  layout
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, scale: 0.9 }}
                  transition={{ delay: i * 0.04 }}
                >
                  <AchievementCard
                    achievement={achievement}
                    onSelect={setSelected}
                  />
                </motion.div>
              ))}
            </AnimatePresence>
          </motion.div>

          {filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center py-12 text-center">
              <span className="text-3xl mb-3">[G]</span>
              <div className="text-sm font-mono text-[#9CA3AF]">
                {filter === 'unlocked'
                  ? 'No achievements unlocked yet. Keep trading!'
                  : 'All achievements unlocked. Legendary.'}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Detail modal */}
      <AnimatePresence>
        {selected && (
          <AchievementModal
            achievement={selected}
            onClose={() => setSelected(null)}
            onShare={handleShare}
          />
        )}
      </AnimatePresence>
    </>
  );
}

// ─────────────────────────────────────────────
// COMPACT ACHIEVEMENT NOTIFICATION
// Shows briefly when a new achievement unlocks
// ─────────────────────────────────────────────

export function AchievementUnlockToast({ achievement, onDismiss }: {
  achievement: Achievement;
  onDismiss: () => void;
}) {
  const rarity = RARITY_CONFIG[achievement.rarity];

  return (
    <motion.div
      initial={{ y: -80, opacity: 0, scale: 0.9 }}
      animate={{ y: 0, opacity: 1, scale: 1 }}
      exit={{ y: -80, opacity: 0, scale: 0.9 }}
      transition={{ type: 'spring', stiffness: 400, damping: 30 }}
      onClick={onDismiss}
      style={{
        borderColor: rarity.border,
        boxShadow: `0 0 20px ${rarity.glow}`,
      }}
      className="flex items-center gap-3 bg-[#0D0D12] border rounded-md px-4 py-3 cursor-pointer"
    >
      <span className="text-2xl">{achievement.icon}</span>
      <div>
        <div className="text-[10px] font-mono text-[#9CA3AF] mb-0.5">
          Achievement Unlocked
        </div>
        <div style={{ color: rarity.border }} className="font-mono font-bold text-sm">
          {achievement.title}
        </div>
      </div>
    </motion.div>
  );
}
