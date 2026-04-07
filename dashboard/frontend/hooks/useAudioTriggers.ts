'use client';
import { useEffect, useRef } from 'react';
import { useGamification } from '@/lib/useGamification';
import { useSoundEngine } from '@/components/SoundEngineProvider';
import { getStreakSound, getStreakDelay } from '@/lib/soundEngine';

/**
 * useAudioTriggers — GENGAR OS audio bridge
 *
 * Instantiate ONCE inside GENGARGamificationProvider (via AudioTriggersInit).
 * Opens its own lightweight WebSocket connection (read-only) to listen for
 * action_type events and fire the correct sounds.
 *
 * Timing principles (from brief):
 *   [WIN]          → playSound('WIN_CLOSE') immediately
 *                  → setTimeout(playSound(streakSound), getStreakDelay(streak))
 *                    streak 1-4: 800ms | streak 5+: 1200ms (Dota 2 god tier)
 *   [LOSS]         → playSound('LOSS_CLOSE') immediately
 *   [KELLY_EXIT]   → playSound('LOSS_CLOSE') immediately
 *   [COPY]         → playSound('TRADE_OPEN')  [suppressed if major active]
 *   [TRADE_CLOSE]  → playSound('TRADE_CLOSE') [suppressed if major active]
 *
 * Note: store.ts / Zustand not present in this project — uses WS directly
 * and reads currentWinStreak from useGamification() context.
 */
export function useAudioTriggers() {
  const { stats }       = useGamification();
  const { playSound }   = useSoundEngine();
  const statsRef        = useRef(stats);
  const streakTimerRef  = useRef<ReturnType<typeof setTimeout> | null>(null);
  const wsRef           = useRef<WebSocket | null>(null);

  // Keep stats ref current without re-subscribing WS
  statsRef.current = stats;

  useEffect(() => {
    const WS_URL = process.env.NEXT_PUBLIC_GENGAR_WS_URL || 'ws://localhost:8000/ws/stream';

    const connect = () => {
      const ws = new WebSocket(WS_URL);
      wsRef.current = ws;

      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data);
          if (msg.type !== 'execution_log') return;

          const action = msg.action_type as string | undefined;
          if (!action) return;

          if (action === '[COPY]') {
            playSound('TRADE_OPEN');
            return;
          }

          if (action === '[TRADE_CLOSE]') {
            playSound('TRADE_CLOSE');
            return;
          }

          if (action === '[LOSS]' || action === '[KELLY_EXIT]') {
            playSound('LOSS_CLOSE');
            return;
          }

          if (action === '[WIN]') {
            // 1. Major event — immediate
            playSound('WIN_CLOSE');

            // 2. Cancel previous streak timer if a second WIN arrives fast
            if (streakTimerRef.current) {
              clearTimeout(streakTimerRef.current);
              streakTimerRef.current = null;
            }

            // 3. Streak voice with Dota 2-calibrated delay
            // stats.currentWinStreak is already incremented by GamificationBridge
            const streak = statsRef.current.currentWinStreak;
            const delay  = getStreakDelay(streak);
            const sound  = getStreakSound(streak);

            streakTimerRef.current = setTimeout(() => {
              playSound(sound);
              streakTimerRef.current = null;
            }, delay);
          }
        } catch { /* ignore parse errors */ }
      };

      // Reconnect on drop — same pattern as useGamificationBridge
      ws.onclose = () => {
        wsRef.current = null;
        setTimeout(connect, 3000);
      };
    };

    connect();

    return () => {
      wsRef.current?.close();
      if (streakTimerRef.current) clearTimeout(streakTimerRef.current);
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playSound]);
}

/**
 * Wrapper component — drop inside the provider tree to activate triggers.
 * Returns null (no UI).
 */
export function AudioTriggersInit() {
  useAudioTriggers();
  return null;
}
