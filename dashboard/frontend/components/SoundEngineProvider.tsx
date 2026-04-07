'use client';
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useCallback,
  ReactNode,
} from 'react';
import useSound from 'use-sound';
import { SoundId, SOUND_CONFIG, MAJOR_SOUNDS } from '@/lib/soundEngine';

// ── Context API ───────────────────────────────────────────────────────────────

interface SoundEngineContextValue {
  playSound:  (id: SoundId) => void;
  isMuted:    boolean;
  toggleMute: () => void;
  volume:     number;           // 0.0 – 1.0 master multiplier
  setVolume:  (v: number) => void;
}

const SoundEngineContext = createContext<SoundEngineContextValue | null>(null);

const LS_KEY = 'gengar_audio_v1';

function loadPrefs(): { isMuted: boolean; volume: number } {
  if (typeof window === 'undefined') return { isMuted: false, volume: 0.7 };
  try {
    const raw = localStorage.getItem(LS_KEY);
    return raw ? JSON.parse(raw) : { isMuted: false, volume: 0.7 };
  } catch {
    return { isMuted: false, volume: 0.7 };
  }
}

// ── Provider ──────────────────────────────────────────────────────────────────

export function SoundEngineProvider({ children }: { children: ReactNode }) {
  const prefs = loadPrefs();
  const [isMuted, setIsMuted] = useState(prefs.isMuted);
  const [volume, setVolumeState] = useState(prefs.volume);

  // AudioContext unlock flag — browsers block audio until first user gesture
  const audioUnlocked = useRef(false);

  // CP2077 readability: suppress minor sounds for 600ms after a major event
  const isMajorPlaying = useRef(false);
  const majorTimeout   = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Map of play() functions from use-sound hooks
  const playRefs = useRef<Map<SoundId, ReturnType<typeof useSound>[0]>>(new Map());

  // ── Preload all sounds ──────────────────────────────────────────────────────
  // All hooks must be called at the top level of the component.
  const [playTradeOpen]          = useSound(SOUND_CONFIG.TRADE_OPEN.src,           { volume: SOUND_CONFIG.TRADE_OPEN.volume,           preload: true });
  const [playTradeClose]         = useSound(SOUND_CONFIG.TRADE_CLOSE.src,          { volume: SOUND_CONFIG.TRADE_CLOSE.volume,          preload: true });
  const [playWinClose]           = useSound(SOUND_CONFIG.WIN_CLOSE.src,            { volume: SOUND_CONFIG.WIN_CLOSE.volume,            preload: true });
  const [playLossClose]          = useSound(SOUND_CONFIG.LOSS_CLOSE.src,           { volume: SOUND_CONFIG.LOSS_CLOSE.volume,           preload: true });
  const [playStreakFirstBlood]   = useSound(SOUND_CONFIG.STREAK_first_blood.src,   { volume: SOUND_CONFIG.STREAK_first_blood.volume,   preload: true });
  const [playStreakDoublePrint]  = useSound(SOUND_CONFIG.STREAK_double_print.src,  { volume: SOUND_CONFIG.STREAK_double_print.volume,  preload: true });
  const [playStreakKillingSpree] = useSound(SOUND_CONFIG.STREAK_killing_spree.src, { volume: SOUND_CONFIG.STREAK_killing_spree.volume, preload: true });
  const [playStreakGodlike]      = useSound(SOUND_CONFIG.STREAK_godlike.src,       { volume: SOUND_CONFIG.STREAK_godlike.volume,       preload: true });

  // Populate map after mount
  useEffect(() => {
    playRefs.current.set('TRADE_OPEN',           playTradeOpen);
    playRefs.current.set('TRADE_CLOSE',          playTradeClose);
    playRefs.current.set('WIN_CLOSE',            playWinClose);
    playRefs.current.set('LOSS_CLOSE',           playLossClose);
    playRefs.current.set('STREAK_first_blood',   playStreakFirstBlood);
    playRefs.current.set('STREAK_double_print',  playStreakDoublePrint);
    playRefs.current.set('STREAK_killing_spree', playStreakKillingSpree);
    playRefs.current.set('STREAK_godlike',       playStreakGodlike);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── Unlock AudioContext on first user gesture ────────────────────────────────
  useEffect(() => {
    const unlock = () => { audioUnlocked.current = true; };
    window.addEventListener('click',     unlock, { once: true });
    window.addEventListener('keydown',   unlock, { once: true });
    window.addEventListener('touchstart', unlock, { once: true });
    return () => {
      window.removeEventListener('click',     unlock);
      window.removeEventListener('keydown',   unlock);
      window.removeEventListener('touchstart', unlock);
    };
  }, []);

  // ── Persist preferences ──────────────────────────────────────────────────────
  useEffect(() => {
    localStorage.setItem(LS_KEY, JSON.stringify({ isMuted, volume }));
  }, [isMuted, volume]);

  // ── playSound — fire-and-forget, no re-render ────────────────────────────────
  const isMutedRef = useRef(isMuted);
  const volumeRef  = useRef(volume);
  isMutedRef.current = isMuted;
  volumeRef.current  = volume;

  const playSound = useCallback((id: SoundId) => {
    if (!audioUnlocked.current) return;    // browser blocked
    if (isMutedRef.current)     return;    // user muted

    // Suppress minor sounds while a major event is playing (readability)
    if (isMajorPlaying.current && !MAJOR_SOUNDS.has(id)) return;

    const play = playRefs.current.get(id);
    if (!play) return;

    try {
      play({ volume: SOUND_CONFIG[id].volume * volumeRef.current });

      // Activate suppression window for 600ms after major events
      if (MAJOR_SOUNDS.has(id)) {
        if (majorTimeout.current) clearTimeout(majorTimeout.current);
        isMajorPlaying.current = true;
        majorTimeout.current = setTimeout(() => {
          isMajorPlaying.current = false;
        }, 600);
      }
    } catch {
      // Silent — .mp3 may not exist in dev (no crash)
    }
  }, []);

  const toggleMute = useCallback(() => setIsMuted((m) => !m), []);

  const setVolume = useCallback((v: number) => {
    setVolumeState(Math.max(0, Math.min(1, v)));
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (majorTimeout.current) clearTimeout(majorTimeout.current);
    };
  }, []);

  return (
    <SoundEngineContext.Provider value={{ playSound, isMuted, toggleMute, volume, setVolume }}>
      {children}
    </SoundEngineContext.Provider>
  );
}

// ── Public hook ───────────────────────────────────────────────────────────────

export function useSoundEngine() {
  const ctx = useContext(SoundEngineContext);
  if (!ctx) throw new Error('useSoundEngine must be used inside <SoundEngineProvider>');
  return ctx;
}
