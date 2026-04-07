'use client';

/**
 * SoundEngineProvider — GENGAR OS audio system
 *
 * Wraps the app and exposes useSoundEngine() hook.
 * All audio is lazy-loaded via use-sound (howler.js under the hood).
 * Read-only: no WebSocket sends, no trade execution.
 */

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react';
import useSound from 'use-sound';

// ── Volume presets ────────────────────────────────────────────────────────────
const VOL_AMBIENT = 0.4;  // trade open/close — fires ~50x/day
const VOL_EVENT   = 0.7;  // win/loss/streak — less frequent, deserves punch

// ── Context API ───────────────────────────────────────────────────────────────
interface SoundEngineContextValue {
  playTradeOpen:  () => void;
  playTradeClose: (isWin: boolean) => void;
  playStreak:     (count: number) => void;
  setEnabled:     (enabled: boolean) => void;
  isEnabled:      boolean;
}

const SoundEngineContext = createContext<SoundEngineContextValue | null>(null);

// ── Internal player component — must be inside React tree ─────────────────────
function SoundPlayer({
  onReady,
}: {
  onReady: (api: SoundEngineContextValue) => void;
}) {
  const [enabled, setEnabledState] = useState(true);

  // Lazy-load all sounds via use-sound (Howler.js)
  const [playOpen]        = useSound('/sounds/TRADE_OPEN.mp3',           { volume: VOL_AMBIENT });
  const [playClose]       = useSound('/sounds/TRADE_CLOSE.mp3',          { volume: VOL_AMBIENT });
  const [playWin]         = useSound('/sounds/WIN_CLOSE.mp3',            { volume: VOL_EVENT });
  const [playLoss]        = useSound('/sounds/LOSS_CLOSE.mp3',           { volume: VOL_EVENT });
  const [playFirstBlood]  = useSound('/sounds/STREAK_first_blood.mp3',   { volume: VOL_EVENT });
  const [playDoubleP]     = useSound('/sounds/STREAK_double_print.mp3',  { volume: VOL_EVENT });
  const [playKilling]     = useSound('/sounds/STREAK_killing_spree.mp3', { volume: VOL_EVENT });
  const [playGodlike]     = useSound('/sounds/STREAK_godlike.mp3',       { volume: VOL_EVENT });

  const enabledRef = useRef(enabled);
  enabledRef.current = enabled;

  const guard = useCallback(
    (fn: () => void) => {
      if (enabledRef.current) fn();
    },
    [],
  );

  useEffect(() => {
    const api: SoundEngineContextValue = {
      playTradeOpen:  ()          => guard(playOpen),
      playTradeClose: (isWin)     => guard(isWin ? playWin : playLoss),
      playStreak:     (count)     => {
        if (count >= 5)      guard(playGodlike);
        else if (count >= 3) guard(playKilling);
        else if (count >= 2) guard(playDoubleP);
        else if (count >= 1) guard(playFirstBlood);
        // count <= 0 → no sound
      },
      setEnabled: (val) => setEnabledState(val),
      get isEnabled() { return enabledRef.current; },
    };
    onReady(api);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return null;
}

// ── Provider ──────────────────────────────────────────────────────────────────
export function SoundEngineProvider({ children }: { children: React.ReactNode }) {
  const [api, setApi] = useState<SoundEngineContextValue | null>(null);

  // No-op stubs while Howler loads (prevents null-ref before first interaction)
  const noop = useCallback(() => {}, []);
  const noopBool = useCallback((_: boolean) => {}, []);

  const stub: SoundEngineContextValue = {
    playTradeOpen:  noop,
    playTradeClose: noopBool,
    playStreak:     noop,
    setEnabled:     noopBool,
    isEnabled:      true,
  };

  return (
    <SoundEngineContext.Provider value={api ?? stub}>
      {/* SoundPlayer mounts once, reports back its API when Howler is ready */}
      <SoundPlayer onReady={setApi} />
      {children}
    </SoundEngineContext.Provider>
  );
}

// ── Consumer hook ─────────────────────────────────────────────────────────────
export function useSoundEngine(): SoundEngineContextValue {
  const ctx = useContext(SoundEngineContext);
  if (!ctx) {
    throw new Error('useSoundEngine must be used inside <SoundEngineProvider>');
  }
  return ctx;
}
