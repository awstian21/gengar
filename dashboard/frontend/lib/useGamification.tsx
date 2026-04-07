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

export interface Achievement {
  id: string;
  title: string;
  description: string;
  icon: string;
  unlockedAt: number | null; // unix ms, null = locked
  rarity: 'common' | 'rare' | 'epic' | 'legendary';
  progress?: number;   // 0–100 for partial achievements
  target?: number;     // numeric target (e.g. volume $1000)
  current?: number;    // current value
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
// ACHIEVEMENTS DEFINITION
// ─────────────────────────────────────────────

const ACHIEVEMENT_DEFAULTS: Achievement[] = [
  {
    id: 'first_print',
    title: 'The First Print',
    description: 'Execute the first successful trade.',
    icon: '🩸',
    unlockedAt: null,
    rarity: 'common',
  },
  {
    id: 'diamond_hands',
    title: 'Diamond Hands',
    description: 'Hold a position to resolution despite price dropping below 0.30 USDC.',
    icon: '💎',
    unlockedAt: null,
    rarity: 'rare',
  },
  {
    id: 'the_96_edge',
    title: 'The 96% Edge',
    description: 'Win a trade that reached the 0.80 price mark during its lifetime.',
    icon: '⚡',
    unlockedAt: null,
    rarity: 'epic',
  },
  {
    id: 'volume_lord',
    title: 'Volume Lord',
    description: 'Accumulate $1,000 in total trade volume.',
    icon: '👑',
    unlockedAt: null,
    rarity: 'legendary',
    progress: 0,
    target: 1000,
    current: 0,
  },
  {
    id: 'kelly_survivor',
    title: 'Kelly Survivor',
    description: 'Survive 3 consecutive losses without manual intervention, trusting Fractional Kelly.',
    icon: '🛡️',
    unlockedAt: null,
    rarity: 'epic',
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
  },
  {
    id: 'oracle_sniper',
    title: 'Oracle Sniper',
    description: 'Win a 5-min BTC market using oracle timing edge (Chainlink lag > $50).',
    icon: '🎯',
    unlockedAt: null,
    rarity: 'legendary',
  },
  {
    id: 'godlike',
    title: 'GODLIKE',
    description: 'Achieve a 6+ win streak without a loss.',
    icon: '⚔️',
    unlockedAt: null,
    rarity: 'legendary',
  },
];

// ─────────────────────────────────────────────
// LOCALSTORAGE HELPERS
// ─────────────────────────────────────────────

const LS_KEY_ACHIEVEMENTS = 'gengar_achievements_v1';
const LS_KEY_STREAK       = 'gengar_streak_v1';
const LS_KEY_PERSONA      = 'gengar_persona_v1';
const LS_KEY_STATS        = 'gengar_stats_v1';

interface PersistentStats {
  totalVolume: number;
  totalWins: number;
  totalLosses: number;
  currentWinStreak: number;
  currentLossStreak: number;
  bestWinStreak: number;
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
      return s ? { ...def, unlockedAt: s.unlockedAt, progress: s.progress, current: s.current } : def;
    });
  } catch { return [...ACHIEVEMENT_DEFAULTS]; }
}

function saveAchievements(achievements: Achievement[]) {
  if (typeof window === 'undefined') return;
  localStorage.setItem(LS_KEY_ACHIEVEMENTS, JSON.stringify(achievements));
}

function loadStats(): PersistentStats {
  if (typeof window === 'undefined') return {
    totalVolume: 0, totalWins: 0, totalLosses: 0,
    currentWinStreak: 0, currentLossStreak: 0, bestWinStreak: 0,
  };
  try {
    const raw = localStorage.getItem(LS_KEY_STATS);
    return raw ? JSON.parse(raw) : {
      totalVolume: 0, totalWins: 0, totalLosses: 0,
      currentWinStreak: 0, currentLossStreak: 0, bestWinStreak: 0,
    };
  } catch { return {
    totalVolume: 0, totalWins: 0, totalLosses: 0,
    currentWinStreak: 0, currentLossStreak: 0, bestWinStreak: 0,
  }; }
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
  persona: PersonaId;
  setPersona: (p: PersonaId) => void;
  toastQueue: KillstreakEvent[];
  dismissToast: (id: string) => void;
  stats: PersistentStats;
  // Manual triggers for bot to call
  onWin:  (payload: { pnl: number; marketId: string; marketName: string; yesPriceAtPeak?: number; isNegRisk?: boolean; isOracleSniper?: boolean; positionMinPrice?: number }) => void;
  onLoss: (payload: { pnl: number; marketId: string; wasManualIntervention?: boolean }) => void;
  onVolume: (usdcAmount: number) => void;
  generateReceiptData: (payload: { marketName: string; profitUsdc: number; evValue: number; kellyFraction: number }) => TradeReceiptData;
}

const GamificationContext = createContext<GamificationContextValue | null>(null);

// ─────────────────────────────────────────────
// PROVIDER
// ─────────────────────────────────────────────

export function GamificationProvider({ children }: { children: ReactNode }) {
  const [achievements, setAchievements] = useState<Achievement[]>([]);
  const [persona, setPersonaState] = useState<PersonaId>('esports');
  const [toastQueue, setToastQueue] = useState<KillstreakEvent[]>([]);
  const [stats, setStatsState] = useState<PersistentStats>(loadStats());

  // Load from localStorage on mount
  useEffect(() => {
    setAchievements(loadAchievements());
    const savedPersona = localStorage.getItem(LS_KEY_PERSONA) as PersonaId | null;
    if (savedPersona) setPersonaState(savedPersona);
    setStatsState(loadStats());
  }, []);

  const setPersona = useCallback((p: PersonaId) => {
    setPersonaState(p);
    localStorage.setItem(LS_KEY_PERSONA, p);
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToastQueue((q) => q.filter((t) => t.id !== id));
  }, []);

  // ── Unlock achievement helper ──
  const unlockAchievement = useCallback((id: string, updates?: Partial<Achievement>) => {
    setAchievements((prev) => {
      const next = prev.map((a) => {
        if (a.id !== id) return a;
        if (a.unlockedAt) return a; // already unlocked
        return { ...a, ...updates, unlockedAt: Date.now(), progress: 100 };
      });
      saveAchievements(next);
      return next;
    });
  }, []);

  // ── Update achievement progress ──
  const updateProgress = useCallback((id: string, current: number) => {
    setAchievements((prev) => {
      const next = prev.map((a) => {
        if (a.id !== id || a.unlockedAt) return a;
        const progress = a.target ? Math.min((current / a.target) * 100, 100) : 0;
        const justUnlocked = progress >= 100;
        return {
          ...a,
          current,
          progress,
          unlockedAt: justUnlocked ? Date.now() : a.unlockedAt,
        };
      });
      saveAchievements(next);
      return next;
    });
  }, []);

  // ── Update stats ──
  const updateStats = useCallback((updater: (s: PersistentStats) => PersistentStats) => {
    setStatsState((prev) => {
      const next = updater(prev);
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
    let newStreak = 0;

    updateStats((s) => {
      newStreak = s.currentWinStreak + 1;
      return {
        ...s,
        totalWins: s.totalWins + 1,
        currentWinStreak: newStreak,
        currentLossStreak: 0,
        bestWinStreak: Math.max(s.bestWinStreak, newStreak),
      };
    });

    // Wait one tick so newStreak is set
    setTimeout(() => {
      setStatsState((s) => {
        const streak = s.currentWinStreak;
        const ann = getAnnouncement(streak, persona);

        // Push toast
        const event: KillstreakEvent = {
          id: `toast-${Date.now()}-${Math.random()}`,
          streakCount: streak,
          personaId: persona,
          label: ann.label,
          sublabel: ann.sublabel,
          pnl: payload.pnl,
          marketId: payload.marketId,
          timestamp: Date.now(),
        };
        setToastQueue((q) => [...q.slice(-4), event]); // max 5 toasts

        // ── Achievement checks ──

        // First Print
        if (s.totalWins === 1) unlockAchievement('first_print');

        // The 96% Edge
        if (payload.yesPriceAtPeak && payload.yesPriceAtPeak >= 0.80) {
          unlockAchievement('the_96_edge');
        }

        // Diamond Hands
        if (payload.positionMinPrice !== undefined && payload.positionMinPrice < 0.30) {
          unlockAchievement('diamond_hands');
        }

        // negRisk Hunter
        if (payload.isNegRisk) unlockAchievement('negrisk_hunter');

        // Oracle Sniper
        if (payload.isOracleSniper) unlockAchievement('oracle_sniper');

        // Godlike (6+ streak)
        if (streak >= 6) unlockAchievement('godlike');

        return s;
      });
    }, 0);
  }, [persona, unlockAchievement, updateStats]);

  // ────────────────────────────────────────────
  // ON LOSS
  // ────────────────────────────────────────────
  const onLoss = useCallback((payload: {
    pnl: number;
    marketId: string;
    wasManualIntervention?: boolean;
  }) => {
    updateStats((s) => {
      const newLossStreak = s.currentLossStreak + 1;

      // Kelly Survivor: 3 consecutive losses without manual intervention
      if (newLossStreak >= 3 && !payload.wasManualIntervention) {
        // Use setTimeout to avoid state-in-state
        setTimeout(() => {
          unlockAchievement('kelly_survivor');
          updateProgress('kelly_survivor', 3);
        }, 0);
      } else if (!payload.wasManualIntervention) {
        setTimeout(() => updateProgress('kelly_survivor', newLossStreak), 0);
      }

      return {
        ...s,
        totalLosses: s.totalLosses + 1,
        currentLossStreak: newLossStreak,
        currentWinStreak: 0, // reset streak on loss
      };
    });
  }, [unlockAchievement, updateProgress, updateStats]);

  // ────────────────────────────────────────────
  // ON VOLUME
  // ────────────────────────────────────────────
  const onVolume = useCallback((usdcAmount: number) => {
    updateStats((s) => {
      const next = { ...s, totalVolume: s.totalVolume + usdcAmount };
      setTimeout(() => {
        updateProgress('volume_lord', next.totalVolume);
        if (next.totalVolume >= 1000) unlockAchievement('volume_lord');
      }, 0);
      return next;
    });
  }, [updateStats, updateProgress, unlockAchievement]);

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
      achievements, persona, setPersona,
      toastQueue, dismissToast, stats,
      onWin, onLoss, onVolume, generateReceiptData,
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
