// lib/xpPersistence.ts — XP persistence via localStorage + server API
// No 'use client' — imported from both client and server contexts

export interface XPPersistState {
  xp: number;
  level: number;
  wins: number;
  losses: number;
  streak: number;
  achievements: string[];
}

const STORAGE_KEY = 'gengar_xp_v2';
const API_ENDPOINT = '/api/xp';

const DEFAULT_STATE: XPPersistState = {
  xp: 0,
  level: 0,
  wins: 0,
  losses: 0,
  streak: 0,
  achievements: [],
};

// ── localStorage helpers (client-side only) ───────────────────────────────────

export function loadXP(): XPPersistState {
  if (typeof window === 'undefined') return { ...DEFAULT_STATE };
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_STATE };
    const parsed = JSON.parse(raw) as Partial<XPPersistState>;
    return {
      xp: typeof parsed.xp === 'number' ? parsed.xp : 0,
      level: typeof parsed.level === 'number' ? parsed.level : 0,
      wins: typeof parsed.wins === 'number' ? parsed.wins : 0,
      losses: typeof parsed.losses === 'number' ? parsed.losses : 0,
      streak: typeof parsed.streak === 'number' ? parsed.streak : 0,
      achievements: Array.isArray(parsed.achievements) ? parsed.achievements : [],
    };
  } catch {
    return { ...DEFAULT_STATE };
  }
}

export function saveXP(state: XPPersistState): void {
  if (typeof window === 'undefined') return;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // storage quota or private mode — silently ignore
  }
}

export function addXP(amount: number): XPPersistState {
  const current = loadXP();
  const next: XPPersistState = {
    ...current,
    xp: current.xp + Math.max(0, amount),
  };
  // Recompute level (simplified thresholds matching xpSystem.ts)
  const THRESHOLDS = [0, 100, 250, 500, 900, 1500, 2500, 4000, 6000, 9000, 13000];
  let level = 0;
  for (let i = THRESHOLDS.length - 1; i >= 0; i--) {
    if (next.xp >= THRESHOLDS[i]) { level = i; break; }
  }
  next.level = level;
  saveXP(next);
  return next;
}

export function recordWin(): XPPersistState {
  const current = loadXP();
  const next: XPPersistState = {
    ...current,
    wins: current.wins + 1,
    streak: current.streak + 1,
  };
  saveXP(next);
  return next;
}

export function recordLoss(): XPPersistState {
  const current = loadXP();
  const next: XPPersistState = {
    ...current,
    losses: current.losses + 1,
    streak: 0,
  };
  saveXP(next);
  return next;
}

export function unlockAchievement(id: string): XPPersistState {
  const current = loadXP();
  if (current.achievements.includes(id)) return current;
  const next: XPPersistState = {
    ...current,
    achievements: [...current.achievements, id],
  };
  saveXP(next);
  return next;
}

// ── Server sync helpers ───────────────────────────────────────────────────────

export async function syncXPToServer(state: XPPersistState): Promise<void> {
  try {
    await fetch(API_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state),
    });
  } catch {
    // offline — localStorage still has the data
  }
}

export async function loadXPFromServer(): Promise<XPPersistState | null> {
  try {
    const res = await fetch(API_ENDPOINT);
    if (!res.ok) return null;
    const data = await res.json() as Partial<XPPersistState>;
    return {
      xp: typeof data.xp === 'number' ? data.xp : 0,
      level: typeof data.level === 'number' ? data.level : 0,
      wins: typeof data.wins === 'number' ? data.wins : 0,
      losses: typeof data.losses === 'number' ? data.losses : 0,
      streak: typeof data.streak === 'number' ? data.streak : 0,
      achievements: Array.isArray(data.achievements) ? data.achievements : [],
    };
  } catch {
    return null;
  }
}
