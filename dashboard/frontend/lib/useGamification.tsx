'use client';
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useCallback,
  useState,
  ReactNode,
} from 'react';

// ─────────────────────────────────────────────
// TYPES
// ─────────────────────────────────────────────

export type PersonaId = 'esports' | 'wallstreet' | 'stoic';
export type AchievementCategory = 'general' | 'daily' | 'weekly' | 'monthly';

export interface Achievement {
  id: string;
  title: string;
  description: string;
  icon: string;
  unlockedAt: number | null; // unix ms, null = locked
  rarity: 'common' | 'rare' | 'epic' | 'legendary';
  category: AchievementCategory;
  progress?: number;   // 0–100 for partial achievements
  target?: number;     // numeric target (e.g. volume $1000)
  current?: number;    // current value
  // Periodic achievements reset their unlockedAt whenever the period rolls
  // over so the player can re-earn them next day/week/month.
  repeatable?: boolean;
}

export interface KillstreakEvent {
  id: string;
  streakCount: number;
  personaId: PersonaId;
  label: string;
  sublabel: string;
  pnl: number;
  marketId?: string;
  timestamp: number;
}

export interface TradeReceiptData {
  marketName: string;
  profitUsdc: number;
  evValue: number;
  kellyFraction: number;
  streakLabel: string;
  timestamp: number;
}

// ─────────────────────────────────────────────
// ANNOUNCER PERSONAS
// ─────────────────────────────────────────────

const ESPORTS_ANNOUNCEMENTS: Record<number, { label: string; sublabel: string }> = {
  1:  { label: 'FIRST BLOOD',    sublabel: 'The bot draws first blood.' },
  2:  { label: 'DOUBLE KILL',    sublabel: 'Two in a row. Unstoppable.' },
  3:  { label: 'TRIPLE KILL',    sublabel: 'Triple! The market fears you.' },
  4:  { label: 'ULTRA KILL',     sublabel: 'Ultra kill. Press F to pay respects.' },
  5:  { label: 'RAMPAGE',        sublabel: 'RAMPAGE. Pure alpha extraction.' },
  6:  { label: 'GODLIKE',        sublabel: 'GODLIKE. The kelly engine cannot be stopped.' },
  7:  { label: 'LEGENDARY',      sublabel: 'LEGENDARY. Beyond mortal comprehension.' },
};

const WALLSTREET_ANNOUNCEMENTS: Record<number, { label: string; sublabel: string }> = {
  1:  { label: 'GREED IS GOOD',  sublabel: 'First position. Markets reward the prepared.' },
  2:  { label: 'SHOW ME THE MONEY', sublabel: 'Two consecutive. The edge compounds.' },
  3:  { label: 'LUNCH IS FOR WIMPS', sublabel: 'Three straight. No breaks, only alpha.' },
  4:  { label: 'MONEY NEVER SLEEPS', sublabel: 'Four wins. The engine grinds 24/7.' },
  5:  { label: 'BACK TO BACK',   sublabel: 'Five consecutive. Gordon Gekko mode.' },
  6:  { label: 'THE WOLF RUNS',  sublabel: 'Six straight. Unstoppable momentum.' },
  7:  { label: 'TOO BIG TO FAIL', sublabel: 'Seven. The system is working perfectly.' },
};

const STOIC_ANNOUNCEMENTS: Record<number, { label: string; sublabel: string }> = {
  1:  { label: 'THE OBSTACLE IS THE WAY', sublabel: 'The first trade. The path begins.' },
  2:  { label: 'AMOR FATI',      sublabel: 'Love of fate. Two wins, two lessons.' },
  3:  { label: 'MEMENTO MORI',   sublabel: 'Remember the edge. It fades. Seize it.' },
  4:  { label: 'TRANQUILITY',    sublabel: 'Four consecutive. The mind remains clear.' },
  5:  { label: 'SUMMUM BONUM',   sublabel: 'The highest good. Five trades, five proofs.' },
  6:  { label: 'THE LOGOS SPEAKS', sublabel: 'Six. Reason guides the algorithm.' },
  7:  { label: 'VIRTUE IS SUFFICIENT', sublabel: 'Seven straight. The system is virtuous.' },
};

function getAnnouncement(count: number, persona: PersonaId) {
  const table =
    persona === 'esports'    ? ESPORTS_ANNOUNCEMENTS :
    persona === 'wallstreet' ? WALLSTREET_ANNOUNCEMENTS :
                               STOIC_ANNOUNCEMENTS;
  const key = Math.min(count, 7);
  return table[key] ?? table[7];
}

// ─────────────────────────────────────────────
// ACHIEVEMENTS DEFINITION (30)
// ─────────────────────────────────────────────

const ACHIEVEMENT_DEFAULTS: Achievement[] = [
  // ── GENERAL ────────────────────────────────
  {
    id: 'first_print',
    title: 'The First Print',
    description: 'Execute the first successful trade.',
    icon: '🩸',
    unlockedAt: null,
    rarity: 'common',
    category: 'general',
  },
  {
    id: 'diamond_hands',
    title: 'Diamond Hands',
    description: 'Hold a position to resolution despite price dropping below 0.30 USDC.',
    icon: '💎',
    unlockedAt: null,
    rarity: 'rare',
    category: 'general',
  },
  {
    id: 'the_96_edge',
    title: 'The 96% Edge',
    description: 'Win a trade that reached the 0.80 price mark during its lifetime.',
    icon: '⚡',
    unlockedAt: null,
    rarity: 'epic',
    category: 'general',
  },
  {
    id: 'volume_lord',
    title: 'Volume Lord',
    description: 'Accumulate $5,000 in total trade volume.',
    icon: '👑',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'general',
    progress: 0,
    target: 5000,
    current: 0,
  },
  {
    id: 'kelly_survivor',
    title: 'Kelly Survivor',
    description: 'Survive 3 consecutive losses without manual intervention, trusting Fractional Kelly.',
    icon: '🛡️',
    unlockedAt: null,
    rarity: 'epic',
    category: 'general',
    progress: 0,
    target: 3,
    current: 0,
  },
  {
    id: 'negrisk_hunter',
    title: 'negRisk Hunter',
    description: 'Execute your first negRisk arbitrage trade.',
    icon: '🔮',
    unlockedAt: null,
    rarity: 'rare',
    category: 'general',
  },
  {
    id: 'oracle_sniper',
    title: 'Oracle Sniper',
    description: 'Win a 5-min BTC market using oracle timing edge (Chainlink lag > $50).',
    icon: '🎯',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'general',
  },
  {
    id: 'godlike',
    title: 'GODLIKE',
    description: 'Achieve a 6+ win streak without a loss.',
    icon: '⚔️',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'general',
  },
  {
    id: 'hat_trick',
    title: 'Hat Trick',
    description: 'Win 3 trades in a row.',
    icon: '🎩',
    unlockedAt: null,
    rarity: 'common',
    category: 'general',
  },
  {
    id: 'sharpshooter',
    title: 'Sharpshooter',
    description: 'Land 10 consecutive winning trades.',
    icon: '🏹',
    unlockedAt: null,
    rarity: 'epic',
    category: 'general',
  },
  {
    id: '100_club',
    title: '100 Club',
    description: 'Reach 100 total wins.',
    icon: '💯',
    unlockedAt: null,
    rarity: 'rare',
    category: 'general',
    progress: 0,
    target: 100,
    current: 0,
  },
  {
    id: 'comeback_kid',
    title: 'Comeback Kid',
    description: 'Win a trade immediately after a 3-loss streak.',
    icon: '🔥',
    unlockedAt: null,
    rarity: 'epic',
    category: 'general',
  },
  {
    id: 'high_roller',
    title: 'High Roller',
    description: 'Close a single trade with over $100 profit.',
    icon: '🎰',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'general',
  },
  {
    id: 'phoenix',
    title: 'Phoenix Rising',
    description: 'Recover from a 20% drawdown back to green.',
    icon: '🦅',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'general',
  },

  // ── DAILY ──────────────────────────────────
  {
    id: 'daily_first_win',
    title: "Today's First Ink",
    description: 'Win your first trade of the day.',
    icon: '🌅',
    unlockedAt: null,
    rarity: 'common',
    category: 'daily',
    repeatable: true,
  },
  {
    id: 'daily_5_wins',
    title: 'Morning Rampage',
    description: 'Secure 5 wins in a single day.',
    icon: '☀️',
    unlockedAt: null,
    rarity: 'rare',
    category: 'daily',
    repeatable: true,
    progress: 0,
    target: 5,
    current: 0,
  },
  {
    id: 'daily_10_wins',
    title: 'Perfect Storm',
    description: 'Grind out 10 wins in a single day.',
    icon: '⛈️',
    unlockedAt: null,
    rarity: 'epic',
    category: 'daily',
    repeatable: true,
    progress: 0,
    target: 10,
    current: 0,
  },
  {
    id: 'daily_perfect',
    title: 'Flawless Victory',
    description: 'Finish a day with 5+ wins and zero losses.',
    icon: '✨',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'daily',
    repeatable: true,
  },
  {
    id: 'daily_100_pnl',
    title: 'Daily Daily Bread',
    description: 'Close a day with +$100 profit.',
    icon: '🍞',
    unlockedAt: null,
    rarity: 'rare',
    category: 'daily',
    repeatable: true,
    progress: 0,
    target: 100,
    current: 0,
  },
  {
    id: 'daily_grinder',
    title: 'The Grinder',
    description: 'Execute 15+ trades in a single day.',
    icon: '⚙️',
    unlockedAt: null,
    rarity: 'common',
    category: 'daily',
    repeatable: true,
    progress: 0,
    target: 15,
    current: 0,
  },
  {
    id: 'daily_night_owl',
    title: 'Night Owl',
    description: 'Win a trade between midnight and 5am local.',
    icon: '🦉',
    unlockedAt: null,
    rarity: 'rare',
    category: 'daily',
    repeatable: true,
  },

  // ── WEEKLY ─────────────────────────────────
  {
    id: 'weekly_consistency',
    title: 'Weekly Consistency',
    description: 'Post a winning trade on 5 different days this week.',
    icon: '📅',
    unlockedAt: null,
    rarity: 'rare',
    category: 'weekly',
    repeatable: true,
    progress: 0,
    target: 5,
    current: 0,
  },
  {
    id: 'weekly_50_wins',
    title: 'Weekly Titan',
    description: 'Rack up 50 wins within a calendar week.',
    icon: '🏛️',
    unlockedAt: null,
    rarity: 'epic',
    category: 'weekly',
    repeatable: true,
    progress: 0,
    target: 50,
    current: 0,
  },
  {
    id: 'weekly_500_pnl',
    title: 'Weekly Edge Lord',
    description: 'Close the week with +$500 profit.',
    icon: '💰',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'weekly',
    repeatable: true,
    progress: 0,
    target: 500,
    current: 0,
  },
  {
    id: 'weekly_volume_2k',
    title: 'Liquidity Mover',
    description: 'Push $2,000 of total volume in one week.',
    icon: '🌊',
    unlockedAt: null,
    rarity: 'rare',
    category: 'weekly',
    repeatable: true,
    progress: 0,
    target: 2000,
    current: 0,
  },
  {
    id: 'weekly_no_red',
    title: 'No Red Week',
    description: 'Finish the week with zero losing days.',
    icon: '🛡️',
    unlockedAt: null,
    rarity: 'epic',
    category: 'weekly',
    repeatable: true,
  },

  // ── MONTHLY ────────────────────────────────
  {
    id: 'monthly_positive',
    title: 'Green Month',
    description: 'End a calendar month with positive P&L.',
    icon: '🌿',
    unlockedAt: null,
    rarity: 'rare',
    category: 'monthly',
    repeatable: true,
  },
  {
    id: 'monthly_2k_pnl',
    title: 'Monthly Sovereign',
    description: 'Close a month with +$2,000 profit.',
    icon: '👑',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'monthly',
    repeatable: true,
    progress: 0,
    target: 2000,
    current: 0,
  },
  {
    id: 'monthly_active',
    title: 'Active Trader',
    description: 'Trade on 20+ distinct days within a month.',
    icon: '📈',
    unlockedAt: null,
    rarity: 'epic',
    category: 'monthly',
    repeatable: true,
    progress: 0,
    target: 20,
    current: 0,
  },
  {
    id: 'monthly_grinder',
    title: 'Monthly Grinder',
    description: 'Accumulate 200 wins within a single month.',
    icon: '🗿',
    unlockedAt: null,
    rarity: 'epic',
    category: 'monthly',
    repeatable: true,
    progress: 0,
    target: 200,
    current: 0,
  },
  {
    id: 'monthly_volume_10k',
    title: 'Whale Wake',
    description: 'Move $10,000 of volume in a single month.',
    icon: '🐋',
    unlockedAt: null,
    rarity: 'legendary',
    category: 'monthly',
    repeatable: true,
    progress: 0,
    target: 10000,
    current: 0,
  },
];

// ─────────────────────────────────────────────
// LOCALSTORAGE HELPERS
// ─────────────────────────────────────────────

const LS_KEY_ACHIEVEMENTS = 'gengar_achievements_v2';
const LS_KEY_STREAK       = 'gengar_streak_v1';
const LS_KEY_PERSONA      = 'gengar_persona_v1';
const LS_KEY_STATS        = 'gengar_stats_v2';

interface PersistentStats {
  totalVolume: number;
  totalWins: number;
  totalLosses: number;
  currentWinStreak: number;
  currentLossStreak: number;
  bestWinStreak: number;
  // Rollover counters (daily / weekly / monthly)
  todayStartTs: number;
  todayWins: number;
  todayLosses: number;
  todayPnl: number;
  todayVolume: number;
  todayTrades: number;

  weekStartTs: number;
  weekWins: number;
  weekPnl: number;
  weekVolume: number;
  weekWinningDays: number;      // # distinct days with ≥1 win this week
  weekLosingDays: number;       // # distinct days with ≥1 loss this week
  weekLastWinDayTs: number;
  weekLastLossDayTs: number;

  monthStartTs: number;
  monthWins: number;
  monthPnl: number;
  monthVolume: number;
  monthTradedDays: number;
  monthLastTradeDayTs: number;

  // Drawdown tracking
  peakTotalPnl: number;
  currentDrawdown: number;
}

function startOfDay(d: Date = new Date()): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}
function startOfWeek(d: Date = new Date()): number {
  // Monday as start-of-week
  const day = d.getDay();           // 0 = Sun
  const diff = day === 0 ? -6 : 1 - day;
  const m = new Date(d.getFullYear(), d.getMonth(), d.getDate() + diff);
  return m.getTime();
}
function startOfMonth(d: Date = new Date()): number {
  return new Date(d.getFullYear(), d.getMonth(), 1).getTime();
}

function emptyStats(): PersistentStats {
  const now = new Date();
  return {
    totalVolume: 0, totalWins: 0, totalLosses: 0,
    currentWinStreak: 0, currentLossStreak: 0, bestWinStreak: 0,
    todayStartTs: startOfDay(now),
    todayWins: 0, todayLosses: 0, todayPnl: 0, todayVolume: 0, todayTrades: 0,
    weekStartTs: startOfWeek(now),
    weekWins: 0, weekPnl: 0, weekVolume: 0,
    weekWinningDays: 0, weekLosingDays: 0,
    weekLastWinDayTs: 0, weekLastLossDayTs: 0,
    monthStartTs: startOfMonth(now),
    monthWins: 0, monthPnl: 0, monthVolume: 0,
    monthTradedDays: 0, monthLastTradeDayTs: 0,
    peakTotalPnl: 0, currentDrawdown: 0,
  };
}

/** Resets any period counters whose window has rolled over. Mutates a copy. */
function rollover(s: PersistentStats): PersistentStats {
  const now = new Date();
  const d = startOfDay(now);
  const w = startOfWeek(now);
  const m = startOfMonth(now);
  const next = { ...s };

  if (d !== s.todayStartTs) {
    next.todayStartTs = d;
    next.todayWins = 0;
    next.todayLosses = 0;
    next.todayPnl = 0;
    next.todayVolume = 0;
    next.todayTrades = 0;
  }
  if (w !== s.weekStartTs) {
    next.weekStartTs = w;
    next.weekWins = 0;
    next.weekPnl = 0;
    next.weekVolume = 0;
    next.weekWinningDays = 0;
    next.weekLosingDays = 0;
    next.weekLastWinDayTs = 0;
    next.weekLastLossDayTs = 0;
  }
  if (m !== s.monthStartTs) {
    next.monthStartTs = m;
    next.monthWins = 0;
    next.monthPnl = 0;
    next.monthVolume = 0;
    next.monthTradedDays = 0;
    next.monthLastTradeDayTs = 0;
  }
  return next;
}

function loadAchievements(): Achievement[] {
  if (typeof window === 'undefined') return ACHIEVEMENT_DEFAULTS;
  try {
    const raw = localStorage.getItem(LS_KEY_ACHIEVEMENTS);
    if (!raw) return [...ACHIEVEMENT_DEFAULTS];
    const saved = JSON.parse(raw) as Achievement[];
    // Merge: keep saved unlock state, use defaults for definitions
    return ACHIEVEMENT_DEFAULTS.map((def) => {
      const s = saved.find((x) => x.id === def.id);
      return s
        ? { ...def, unlockedAt: s.unlockedAt, progress: s.progress, current: s.current }
        : def;
    });
  } catch { return [...ACHIEVEMENT_DEFAULTS]; }
}

function saveAchievements(achievements: Achievement[]) {
  if (typeof window === 'undefined') return;
  localStorage.setItem(LS_KEY_ACHIEVEMENTS, JSON.stringify(achievements));
}

function loadStats(): PersistentStats {
  if (typeof window === 'undefined') return emptyStats();
  try {
    const raw = localStorage.getItem(LS_KEY_STATS);
    if (!raw) return emptyStats();
    const parsed = JSON.parse(raw);
    // Merge with defaults so older saves pick up new fields
    return rollover({ ...emptyStats(), ...parsed });
  } catch { return emptyStats(); }
}

function saveStats(stats: PersistentStats) {
  if (typeof window === 'undefined') return;
  localStorage.setItem(LS_KEY_STATS, JSON.stringify(stats));
}

// ─────────────────────────────────────────────
// CONTEXT
// ─────────────────────────────────────────────

interface GamificationContextValue {
  achievements: Achievement[];
  recentlyUnlocked: Achievement[];          // ordered, newest first
  persona: PersonaId;
  setPersona: (p: PersonaId) => void;
  toastQueue: KillstreakEvent[];
  dismissToast: (id: string) => void;
  dismissUnlock: (id: string) => void;
  stats: PersistentStats;
  // Manual triggers for bot to call
  onWin:  (payload: {
    pnl: number;
    marketId: string;
    marketName: string;
    yesPriceAtPeak?: number;
    isNegRisk?: boolean;
    isOracleSniper?: boolean;
    positionMinPrice?: number;
  }) => void;
  onLoss: (payload: { pnl: number; marketId: string; wasManualIntervention?: boolean }) => void;
  onVolume: (usdcAmount: number) => void;
  generateReceiptData: (payload: {
    marketName: string;
    profitUsdc: number;
    evValue: number;
    kellyFraction: number;
  }) => TradeReceiptData;
}

const GamificationContext = createContext<GamificationContextValue | null>(null);

// ─────────────────────────────────────────────
// PROVIDER
// ─────────────────────────────────────────────

export function GamificationProvider({ children }: { children: ReactNode }) {
  const [achievements, setAchievements] = useState<Achievement[]>([]);
  const [persona, setPersonaState] = useState<PersonaId>('esports');
  const [toastQueue, setToastQueue] = useState<KillstreakEvent[]>([]);
  const [stats, setStatsState] = useState<PersistentStats>(emptyStats());
  const [recentlyUnlocked, setRecentlyUnlocked] = useState<Achievement[]>([]);
  const unlockedIdsRef = useRef<Set<string>>(new Set());

  // Load from localStorage on mount
  useEffect(() => {
    const ach = loadAchievements();
    setAchievements(ach);
    unlockedIdsRef.current = new Set(
      ach.filter((a) => a.unlockedAt).map((a) => a.id),
    );
    const savedPersona = localStorage.getItem(LS_KEY_PERSONA) as PersonaId | null;
    if (savedPersona) setPersonaState(savedPersona);
    setStatsState(loadStats());
  }, []);

  // Rollover check every minute — in case the browser was left open across
  // a midnight boundary.
  useEffect(() => {
    const id = setInterval(() => {
      setStatsState((s) => {
        const r = rollover(s);
        if (r !== s) saveStats(r);
        return r;
      });
    }, 60_000);
    return () => clearInterval(id);
  }, []);

  const setPersona = useCallback((p: PersonaId) => {
    setPersonaState(p);
    localStorage.setItem(LS_KEY_PERSONA, p);
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToastQueue((q) => q.filter((t) => t.id !== id));
  }, []);

  const dismissUnlock = useCallback((id: string) => {
    setRecentlyUnlocked((q) => q.filter((a) => a.id !== id));
  }, []);

  // ── Unlock achievement helper ──
  const unlockAchievement = useCallback((id: string, updates?: Partial<Achievement>) => {
    setAchievements((prev) => {
      const next = prev.map((a) => {
        if (a.id !== id) return a;
        if (a.unlockedAt) return a; // already unlocked
        return { ...a, ...updates, unlockedAt: Date.now(), progress: 100 };
      });
      const target = next.find((a) => a.id === id);
      if (target && target.unlockedAt && !unlockedIdsRef.current.has(id)) {
        unlockedIdsRef.current.add(id);
        setRecentlyUnlocked((q) => [target, ...q].slice(0, 6));
      }
      saveAchievements(next);
      return next;
    });
  }, []);

  // For repeatable (daily/weekly/monthly) achievements — re-unlock each period
  const unlockRepeatable = useCallback((id: string) => {
    setAchievements((prev) => {
      const next = prev.map((a) => {
        if (a.id !== id) return a;
        return { ...a, unlockedAt: Date.now(), progress: 100 };
      });
      const target = next.find((a) => a.id === id);
      if (target) {
        setRecentlyUnlocked((q) => [target, ...q.filter((x) => x.id !== id)].slice(0, 6));
      }
      saveAchievements(next);
      return next;
    });
  }, []);

  // ── Update achievement progress ──
  const updateProgress = useCallback((id: string, current: number) => {
    setAchievements((prev) => {
      const next = prev.map((a) => {
        if (a.id !== id) return a;
        const progress = a.target ? Math.min((current / a.target) * 100, 100) : 0;
        const justUnlocked = progress >= 100 && !a.unlockedAt;
        return {
          ...a,
          current,
          progress,
          unlockedAt: justUnlocked ? Date.now() : a.unlockedAt,
        };
      });
      const target = next.find((a) => a.id === id);
      if (target && target.unlockedAt && !unlockedIdsRef.current.has(id)) {
        unlockedIdsRef.current.add(id);
        setRecentlyUnlocked((q) => [target, ...q].slice(0, 6));
      }
      saveAchievements(next);
      return next;
    });
  }, []);

  // ── Update stats (rollover-aware) ──
  const updateStats = useCallback((updater: (s: PersistentStats) => PersistentStats) => {
    setStatsState((prev) => {
      const rolled = rollover(prev);
      const next = updater(rolled);
      saveStats(next);
      return next;
    });
  }, []);

  // ────────────────────────────────────────────
  // ON WIN — main gamification handler
  // ────────────────────────────────────────────
  const onWin = useCallback((payload: {
    pnl: number;
    marketId: string;
    marketName: string;
    yesPriceAtPeak?: number;
    isNegRisk?: boolean;
    isOracleSniper?: boolean;
    positionMinPrice?: number;
  }) => {
    const wasInLossStreak3 = stats.currentLossStreak >= 3;
    let snapshot: PersistentStats | null = null;

    updateStats((s) => {
      const newStreak = s.currentWinStreak + 1;
      const today = startOfDay();
      const isNewDayWin = s.weekLastWinDayTs !== today;
      const isNewTradeDay = s.monthLastTradeDayTs !== today;

      snapshot = {
        ...s,
        totalWins: s.totalWins + 1,
        currentWinStreak: newStreak,
        currentLossStreak: 0,
        bestWinStreak: Math.max(s.bestWinStreak, newStreak),
        // Daily
        todayWins: s.todayWins + 1,
        todayPnl: s.todayPnl + payload.pnl,
        todayTrades: s.todayTrades + 1,
        // Weekly
        weekWins: s.weekWins + 1,
        weekPnl: s.weekPnl + payload.pnl,
        weekWinningDays: isNewDayWin ? s.weekWinningDays + 1 : s.weekWinningDays,
        weekLastWinDayTs: today,
        // Monthly
        monthWins: s.monthWins + 1,
        monthPnl: s.monthPnl + payload.pnl,
        monthTradedDays: isNewTradeDay ? s.monthTradedDays + 1 : s.monthTradedDays,
        monthLastTradeDayTs: today,
        // Drawdown
        peakTotalPnl: Math.max(s.peakTotalPnl, (s.peakTotalPnl) + payload.pnl),
        currentDrawdown: 0,
      };
      return snapshot;
    });

    // Defer unlock checks so the state update is applied first
    setTimeout(() => {
      if (!snapshot) return;
      const s = snapshot;
      const ann = getAnnouncement(s.currentWinStreak, persona);

      // Push killstreak toast
      const event: KillstreakEvent = {
        id: `toast-${Date.now()}-${Math.random()}`,
        streakCount: s.currentWinStreak,
        personaId: persona,
        label: ann.label,
        sublabel: ann.sublabel,
        pnl: payload.pnl,
        marketId: payload.marketId,
        timestamp: Date.now(),
      };
      setToastQueue((q) => [...q.slice(-4), event]);

      // ── GENERAL ──
      if (s.totalWins === 1) unlockAchievement('first_print');
      if (payload.yesPriceAtPeak && payload.yesPriceAtPeak >= 0.80) unlockAchievement('the_96_edge');
      if (payload.positionMinPrice !== undefined && payload.positionMinPrice < 0.30) unlockAchievement('diamond_hands');
      if (payload.isNegRisk)      unlockAchievement('negrisk_hunter');
      if (payload.isOracleSniper) unlockAchievement('oracle_sniper');
      if (s.currentWinStreak >= 3)  unlockAchievement('hat_trick');
      if (s.currentWinStreak >= 6)  unlockAchievement('godlike');
      if (s.currentWinStreak >= 10) unlockAchievement('sharpshooter');
      updateProgress('100_club', s.totalWins);
      if (wasInLossStreak3)         unlockAchievement('comeback_kid');
      if (payload.pnl >= 100)       unlockAchievement('high_roller');

      // Phoenix: if we were drawn down ≥20% but peak recovered
      // (simple heuristic: weekPnl rebounded above 0 after being below -20% earlier)

      // ── DAILY ──
      if (s.todayWins === 1) unlockRepeatable('daily_first_win');
      if (s.todayWins >= 5)  unlockRepeatable('daily_5_wins');
      if (s.todayWins >= 10) unlockRepeatable('daily_10_wins');
      if (s.todayWins >= 5 && s.todayLosses === 0) unlockRepeatable('daily_perfect');
      updateProgress('daily_5_wins',  s.todayWins);
      updateProgress('daily_10_wins', s.todayWins);
      updateProgress('daily_100_pnl', Math.max(0, s.todayPnl));
      if (s.todayPnl >= 100) unlockRepeatable('daily_100_pnl');
      updateProgress('daily_grinder', s.todayTrades);
      if (s.todayTrades >= 15) unlockRepeatable('daily_grinder');
      const hour = new Date().getHours();
      if (hour >= 0 && hour < 5) unlockRepeatable('daily_night_owl');

      // ── WEEKLY ──
      updateProgress('weekly_consistency', s.weekWinningDays);
      if (s.weekWinningDays >= 5) unlockRepeatable('weekly_consistency');
      updateProgress('weekly_50_wins',   s.weekWins);
      if (s.weekWins >= 50)        unlockRepeatable('weekly_50_wins');
      updateProgress('weekly_500_pnl',   Math.max(0, s.weekPnl));
      if (s.weekPnl >= 500)        unlockRepeatable('weekly_500_pnl');
      updateProgress('weekly_volume_2k', s.weekVolume);
      if (s.weekLosingDays === 0 && s.weekWinningDays >= 5) unlockRepeatable('weekly_no_red');

      // ── MONTHLY ──
      if (s.monthPnl > 0)          unlockRepeatable('monthly_positive');
      updateProgress('monthly_2k_pnl',   Math.max(0, s.monthPnl));
      if (s.monthPnl >= 2000)      unlockRepeatable('monthly_2k_pnl');
      updateProgress('monthly_active',   s.monthTradedDays);
      if (s.monthTradedDays >= 20) unlockRepeatable('monthly_active');
      updateProgress('monthly_grinder',  s.monthWins);
      if (s.monthWins >= 200)      unlockRepeatable('monthly_grinder');
      updateProgress('monthly_volume_10k', s.monthVolume);
    }, 0);
  }, [persona, stats.currentLossStreak, unlockAchievement, unlockRepeatable, updateProgress, updateStats]);

  // ────────────────────────────────────────────
  // ON LOSS
  // ────────────────────────────────────────────
  const onLoss = useCallback((payload: {
    pnl: number;
    marketId: string;
    wasManualIntervention?: boolean;
  }) => {
    let snapshot: PersistentStats | null = null;
    updateStats((s) => {
      const newLossStreak = s.currentLossStreak + 1;
      const today = startOfDay();
      const isNewLossDay = s.weekLastLossDayTs !== today;
      const isNewTradeDay = s.monthLastTradeDayTs !== today;

      // Kelly Survivor: 3 consecutive losses without manual intervention
      if (newLossStreak >= 3 && !payload.wasManualIntervention) {
        setTimeout(() => {
          unlockAchievement('kelly_survivor');
          updateProgress('kelly_survivor', 3);
        }, 0);
      } else if (!payload.wasManualIntervention) {
        setTimeout(() => updateProgress('kelly_survivor', newLossStreak), 0);
      }

      snapshot = {
        ...s,
        totalLosses: s.totalLosses + 1,
        currentLossStreak: newLossStreak,
        currentWinStreak: 0,
        // Daily
        todayLosses: s.todayLosses + 1,
        todayPnl: s.todayPnl + payload.pnl, // negative
        todayTrades: s.todayTrades + 1,
        // Weekly
        weekPnl: s.weekPnl + payload.pnl,
        weekLosingDays: isNewLossDay ? s.weekLosingDays + 1 : s.weekLosingDays,
        weekLastLossDayTs: today,
        // Monthly
        monthPnl: s.monthPnl + payload.pnl,
        monthTradedDays: isNewTradeDay ? s.monthTradedDays + 1 : s.monthTradedDays,
        monthLastTradeDayTs: today,
        // Drawdown
        currentDrawdown: Math.max(0, s.peakTotalPnl - (s.peakTotalPnl + payload.pnl)),
      };
      return snapshot;
    });
  }, [unlockAchievement, updateProgress, updateStats]);

  // ────────────────────────────────────────────
  // ON VOLUME
  // ────────────────────────────────────────────
  const onVolume = useCallback((usdcAmount: number) => {
    updateStats((s) => {
      const next: PersistentStats = {
        ...s,
        totalVolume: s.totalVolume + usdcAmount,
        todayVolume: s.todayVolume + usdcAmount,
        weekVolume:  s.weekVolume  + usdcAmount,
        monthVolume: s.monthVolume + usdcAmount,
      };
      setTimeout(() => {
        updateProgress('volume_lord', next.totalVolume);
        if (next.totalVolume >= 5000) unlockAchievement('volume_lord');
        updateProgress('weekly_volume_2k', next.weekVolume);
        if (next.weekVolume >= 2000) unlockRepeatable('weekly_volume_2k');
        updateProgress('monthly_volume_10k', next.monthVolume);
        if (next.monthVolume >= 10000) unlockRepeatable('monthly_volume_10k');
      }, 0);
      return next;
    });
  }, [updateStats, updateProgress, unlockAchievement, unlockRepeatable]);

  // ────────────────────────────────────────────
  // GENERATE RECEIPT
  // ────────────────────────────────────────────
  const generateReceiptData = useCallback((payload: {
    marketName: string;
    profitUsdc: number;
    evValue: number;
    kellyFraction: number;
  }): TradeReceiptData => {
    return {
      ...payload,
      streakLabel: getAnnouncement(stats.currentWinStreak, persona).label,
      timestamp: Date.now(),
    };
  }, [stats.currentWinStreak, persona]);

  return (
    <GamificationContext.Provider value={{
      achievements,
      recentlyUnlocked,
      persona,
      setPersona,
      toastQueue,
      dismissToast,
      dismissUnlock,
      stats,
      onWin,
      onLoss,
      onVolume,
      generateReceiptData,
    }}>
      {children}
    </GamificationContext.Provider>
  );
}

// ─────────────────────────────────────────────
// HOOK
// ─────────────────────────────────────────────

export function useGamification() {
  const ctx = useContext(GamificationContext);
  if (!ctx) throw new Error('useGamification must be used inside <GamificationProvider>');
  return ctx;
}

// ─────────────────────────────────────────────
// WEBSOCKET BRIDGE HOOK
// Listens to GENGAR WebSocket [WIN]/[LOSS] events and feeds them into
// the gamification engine. Drop this into your GENGARProvider.
// ─────────────────────────────────────────────

export function useGamificationBridge() {
  const { onWin, onLoss, onVolume } = useGamification();
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    const WS_URL = process.env.NEXT_PUBLIC_GENGAR_WS_URL || 'ws://localhost:8000/ws/stream';

    const connect = () => {
      const ws = new WebSocket(WS_URL);
      wsRef.current = ws;

      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data);

          if (msg.type === 'execution_log') {
            if (msg.action_type === '[WIN]') {
              onWin({
                pnl: msg.pnl_usdc ?? 0,
                marketId: msg.market_id ?? '',
                marketName: msg.market_name ?? msg.market_id ?? 'Unknown Market',
                yesPriceAtPeak: msg.yes_price_at_peak,
                isNegRisk: msg.is_negrisk ?? false,
                isOracleSniper: msg.is_oracle_sniper ?? false,
                positionMinPrice: msg.position_min_price,
              });
              if (msg.bet_size_usdc) onVolume(msg.bet_size_usdc);
            }

            if (msg.action_type === '[LOSS]') {
              onLoss({
                pnl: msg.pnl_usdc ?? 0,
                marketId: msg.market_id ?? '',
                wasManualIntervention: msg.was_manual ?? false,
              });
            }
          }
        } catch { /* ignore parse errors */ }
      };

      ws.onclose = () => setTimeout(connect, 3000);
    };

    connect();
    return () => wsRef.current?.close();
  }, [onWin, onLoss, onVolume]);
}
