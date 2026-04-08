'use client';
import { useState, useCallback } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useGamification, type TradeReceiptData } from '@/lib/useGamification';

// ─────────────────────────────────────────────
// TRADE SHARE BUTTON
// Place this next to any WIN log entry in TerminalLog
// ─────────────────────────────────────────────

interface TradeShareButtonProps {
  marketName: string;
  profitUsdc: number;
  evValue: number;
  kellyFraction: number;
  compact?: boolean;
}

export function TradeShareButton({
  marketName,
  profitUsdc,
  evValue,
  kellyFraction,
  compact = false,
}: TradeShareButtonProps) {
  const { stats, generateReceiptData } = useGamification();
  const [copied, setCopied] = useState(false);

  const handleShare = useCallback(async () => {
    const receiptData = generateReceiptData({
      marketName,
      profitUsdc,
      evValue,
      kellyFraction,
    });

    const ogUrl = `${window.location.origin}/api/og?${new URLSearchParams({
      type:   'trade',
      market: encodeURIComponent(marketName),
      profit: profitUsdc.toFixed(4),
      ev:     evValue.toFixed(4),
      kelly:  kellyFraction.toFixed(4),
      streak: encodeURIComponent(receiptData.streakLabel),
      ts:     String(receiptData.timestamp),
    })}`;

    const tweetText =
      `[BOT] @GENGARResearch just closed a trade:\n\n` +
      `[CHART] ${marketName}\n` +
      `[USD] P&L: ${profitUsdc >= 0 ? '+' : ''}$${profitUsdc.toFixed(2)} USDC\n` +
      `[~] EV: +${(evValue * 100).toFixed(1)}¢ per dollar\n` +
      (receiptData.streakLabel ? `[!] ${receiptData.streakLabel}\n` : '') +
      `\nBuilt on Bayesian Kelly + Polymarket alpha. [G]`;

    const twitterUrl = `https://twitter.com/intent/tweet?text=${encodeURIComponent(tweetText)}&url=${encodeURIComponent(ogUrl)}`;

    window.open(twitterUrl, '_blank', 'noopener,noreferrer');

    // Copy OG URL to clipboard too
    try {
      await navigator.clipboard.writeText(ogUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* clipboard access denied */ }
  }, [marketName, profitUsdc, evValue, kellyFraction, generateReceiptData]);

  if (compact) {
    return (
      <motion.button
        whileTap={{ scale: 0.9 }}
        onClick={handleShare}
        title="Share on X"
        className="text-[#6B7280] hover:text-[#7852FF] transition-colors text-[11px] font-mono"
      >
        ↗
      </motion.button>
    );
  }

  return (
    <motion.button
      whileTap={{ scale: 0.97 }}
      onClick={handleShare}
      className="flex items-center gap-1.5 px-2 py-1 rounded border border-[#1E1E2E] text-[10px] font-mono text-[#6B7280] hover:border-[#7852FF] hover:text-[#7852FF] transition-colors"
    >
      <AnimatePresence mode="wait" initial={false}>
        {copied ? (
          <motion.span
            key="copied"
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 4 }}
            className="text-[#00FF41]"
          >
            ✓ Copied
          </motion.span>
        ) : (
          <motion.span
            key="share"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
          >
            Share ↗
          </motion.span>
        )}
      </AnimatePresence>
    </motion.button>
  );
}

// ─────────────────────────────────────────────
// GENGAR PROVIDER (wrap your root layout with this)
// Combines: GamificationProvider + Toasts + Achievement Toasts
// ─────────────────────────────────────────────

import { GamificationProvider, useGamificationBridge, type Achievement } from '@/lib/useGamification';
import { KillstreakToastContainer } from './KillstreakToast';
import { AchievementUnlockToast } from './TrophyRoom';
import { SoundEngineProvider } from './SoundEngineProvider';
import { AudioTriggersInit } from '@/hooks/useAudioTriggers';
import { ReactNode, useEffect, useRef, useState as useStateInner } from 'react';

function GamificationBridgeInit() {
  // Connects WebSocket [WIN]/[LOSS] to the gamification engine
  useGamificationBridge();
  return null;
}

function AchievementWatcher() {
  // Watches for newly unlocked achievements and shows toast
  const { achievements } = useGamification();
  const prevRef = useRef<Set<string>>(new Set());
  const [newlyUnlocked, setNewlyUnlocked] = useStateInner<Achievement | null>(null);

  useEffect(() => {
    for (const a of achievements) {
      if (a.unlockedAt && !prevRef.current.has(a.id)) {
        prevRef.current.add(a.id);
        // Skip on initial load (all already unlocked ones)
        if (prevRef.current.size > 1) {
          setNewlyUnlocked(a);
          setTimeout(() => setNewlyUnlocked(null), 5000);
        }
      }
    }
  }, [achievements]);

  return (
    <div className="fixed top-16 left-1/2 -translate-x-1/2 z-[9999] pointer-events-none">
      <AnimatePresence>
        {newlyUnlocked && (
          <div className="pointer-events-auto">
            <AchievementUnlockToast
              achievement={newlyUnlocked}
              onDismiss={() => setNewlyUnlocked(null)}
            />
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function GENGARGamificationProvider({ children }: { children: ReactNode }) {
  return (
    <SoundEngineProvider>
      <GamificationProvider>
        <GamificationBridgeInit />
        <AudioTriggersInit />
        <AchievementWatcher />
        <KillstreakToastContainer />
        {children}
      </GamificationProvider>
    </SoundEngineProvider>
  );
}

// ─────────────────────────────────────────────
// STREAKS COMPACT WIDGET
// Drop into sidebar or top bar
// ─────────────────────────────────────────────

export function StreakWidget() {
  const { stats } = useGamification();

  return (
    <div className="flex items-center gap-3 font-mono">
      {/* Current streak */}
      <div className="flex flex-col items-center">
        <div
          className={`text-lg font-black leading-none ${
            stats.currentWinStreak > 0 ? 'text-[#00FF41]' : 'text-[#6B7280]'
          }`}
        >
          {stats.currentWinStreak > 0 ? `×${stats.currentWinStreak}` : '—'}
        </div>
        <div className="text-[9px] text-[#6B7280] uppercase tracking-wide">Streak</div>
      </div>

      <div className="w-px h-8 bg-[#1E1E2E]" />

      {/* Best streak */}
      <div className="flex flex-col items-center">
        <div className="text-sm font-bold text-[#7852FF] leading-none">
          ×{stats.bestWinStreak}
        </div>
        <div className="text-[9px] text-[#6B7280] uppercase tracking-wide">Best</div>
      </div>

      {/* Streak flames for 3+ */}
      {stats.currentWinStreak >= 3 && (
        <motion.div
          animate={{ scale: [1, 1.15, 1] }}
          transition={{ duration: 0.8, repeat: Infinity }}
          className="text-base"
        >
          [!]
        </motion.div>
      )}
    </div>
  );
}
