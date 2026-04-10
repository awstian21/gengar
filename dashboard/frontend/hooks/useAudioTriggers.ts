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
 * Timing principles:
 *   [WIN]              → playSound('WIN_CLOSE') immediately
 *                      → setTimeout(streakSound, getStreakDelay(streak))
 *   [LOSS]             → playSound('LOSS_CLOSE') immediately
 *   [KELLY_EXIT]       → playSound('LOSS_CLOSE') immediately
 *   [GENGAR*]          → playSound('TRADE_OPEN')  (ORDER_FILLED trigger)
 *   [AUTO_BTC]         → playSound('TRADE_OPEN')  (ORDER_FILLED trigger)
 *   [WEEKLY_CRYPTO]    → playSound('TRADE_OPEN')  (ORDER_FILLED trigger)
 *   [TRADE_CLOSE]      → playSound('TRADE_CLOSE')
 *   LEVEL_UP event     → playLevelUp()
 */
export function useAudioTriggers(currentXPLevel?: number) {
  const { stats }      = useGamification();
  const { playSound, playLevelUp }  = useSoundEngine();
  const statsRef       = useRef(stats);
  const streakTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const wsRef          = useRef<WebSocket | null>(null);
  const prevLevelRef   = useRef(currentXPLevel ?? 0);

  // Keep stats ref current without re-subscribing WS
  statsRef.current = stats;

  // Trigger LEVEL_UP sound when XP level increases
  useEffect(() => {
    if (currentXPLevel === undefined) return;
    if (currentXPLevel > prevLevelRef.current && prevLevelRef.current > 0) {
      playLevelUp();
    }
    prevLevelRef.current = currentXPLevel;
  }, [currentXPLevel, playLevelUp]);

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

          // ORDER_FILLED trigger: GENGAR copy traders, AUTO_BTC, WEEKLY_CRYPTO
          const isFillTrigger =
            action === '[GENGAR]' ||
            action === '[GENGAR_ELITE]' ||
            action === '[GENGAR_BTC]' ||
            action === 'GENGAR' ||
            action === 'GENGAR_ELITE' ||
            action === 'GENGAR_BTC' ||
            action === 'ORDER_FILLED' ||
            action === '[COPY]' ||           // legacy
            action === '[AUTO_BTC]' ||
            action === '[WEEKLY_CRYPTO]';
          if (isFillTrigger) {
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
            // 1. Immediate major event
            playSound('WIN_CLOSE');

            // 2. Cancel any pending streak timer
            if (streakTimerRef.current) {
              clearTimeout(streakTimerRef.current);
              streakTimerRef.current = null;
            }

            // 3. Streak voice with Dota 2-calibrated delay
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
  }, [playSound, playLevelUp]);
}

/**
 * Wrapper component — drop inside the provider tree to activate triggers.
 * Returns null (no UI).
 */
export function AudioTriggersInit({ xpLevel }: { xpLevel?: number }) {
  useAudioTriggers(xpLevel);
  return null;
}
