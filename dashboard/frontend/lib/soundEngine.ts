// lib/soundEngine.ts — GENGAR OS Audio Engine: config, types, helpers
// Do NOT add 'use client' — this is a pure data module (no React)

export type SoundId =
  | 'TRADE_OPEN'
  | 'TRADE_CLOSE'
  | 'WIN_CLOSE'
  | 'LOSS_CLOSE'
  | 'STREAK_first_blood'
  | 'STREAK_double_print'
  | 'STREAK_killing_spree'
  | 'STREAK_godlike';

// Volumes calibrated CP2077-style:
// Ambient sounds (tick, close) lower than major events (win, streak).
// Trader hears these for hours — must not fatigue.
export const SOUND_CONFIG: Record<SoundId, { src: string; volume: number }> = {
  TRADE_OPEN:           { src: '/sounds/TRADE_OPEN.mp3',           volume: 0.45 },
  TRADE_CLOSE:          { src: '/sounds/TRADE_CLOSE.mp3',          volume: 0.40 },
  WIN_CLOSE:            { src: '/sounds/WIN_CLOSE.mp3',            volume: 0.75 },
  LOSS_CLOSE:           { src: '/sounds/LOSS_CLOSE.mp3',           volume: 0.65 },
  STREAK_first_blood:   { src: '/sounds/STREAK_first_blood.mp3',   volume: 0.80 },
  STREAK_double_print:  { src: '/sounds/STREAK_double_print.mp3',  volume: 0.82 },
  STREAK_killing_spree: { src: '/sounds/STREAK_killing_spree.mp3', volume: 0.88 },
  STREAK_godlike:       { src: '/sounds/STREAK_godlike.mp3',       volume: 1.00 },
};

// Sounds that activate suppression of minor sounds (CP2077 readability principle)
export const MAJOR_SOUNDS: Set<SoundId> = new Set<SoundId>(['WIN_CLOSE', 'LOSS_CLOSE']);

// Dota 2 kill sequence mapping
// streak 1   → first_blood   (declarative, unique in the session)
// streak 2   → double_print  (surprise, staccato)
// streak 3-4 → killing_spree (urgency building)
// streak 5+  → godlike       (god tier — different register)
export function getStreakSound(streak: number): SoundId {
  if (streak >= 5) return 'STREAK_godlike';
  if (streak >= 3) return 'STREAK_killing_spree';
  if (streak >= 2) return 'STREAK_double_print';
  return 'STREAK_first_blood';
}

// Delay before STREAK_VOICE — Dota 2 cadence:
// streak 1-4: 800ms  (staccato — low tier)
// streak 5+:  1200ms (dramatic — god tier, 400ms extra anticipation)
export function getStreakDelay(streak: number): number {
  return streak >= 5 ? 1200 : 800;
}
