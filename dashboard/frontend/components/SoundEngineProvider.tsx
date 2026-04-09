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

// ── Extended sound IDs ────────────────────────────────────────────────────────

const LEVEL_UP_SRC      = '/sounds/WIN_CLOSE.mp3';
const ACHIEVEMENT_SRC   = '/sounds/STREAK_godlike.mp3';

// ── Ambient ref shape ─────────────────────────────────────────────────────────

interface AmbientRig {
  ctx: AudioContext;
  oscs: OscillatorNode[];
  lfo: OscillatorNode;
  masterGain: GainNode;
  started: boolean;
}

// ── Context API ───────────────────────────────────────────────────────────────

interface SoundEngineContextValue {
  playSound:        (id: SoundId) => void;
  playLevelUp:      () => void;
  playAchievement:  () => void;
  isMuted:          boolean;
  toggleMute:       () => void;
  volume:           number;
  setVolume:        (v: number) => void;
  startAmbient:     () => void;
  stopAmbient:      () => void;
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

// ── Blade Runner ambient builder ──────────────────────────────────────────────

function buildAmbient(ctx: AudioContext): AmbientRig {
  const master = ctx.createGain();
  master.gain.value = 0; // start silent, fade in
  master.connect(ctx.destination);

  // Convolver reverb — 3s exponential decay impulse response
  const convolver = ctx.createConvolver();
  const irLen = ctx.sampleRate * 3;
  const irBuf = ctx.createBuffer(2, irLen, ctx.sampleRate);
  for (let ch = 0; ch < 2; ch++) {
    const data = irBuf.getChannelData(ch);
    for (let i = 0; i < irLen; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / irLen, 2.5);
    }
  }
  convolver.buffer = irBuf;
  convolver.connect(master);

  // Dry gain (direct signal)
  const dry = ctx.createGain();
  dry.gain.value = 0.4;
  dry.connect(master);

  // Wet gain (reverb send)
  const wet = ctx.createGain();
  wet.gain.value = 0.6;
  wet.connect(convolver);

  // LFO at 0.05Hz — slow amplitude breathe
  const lfo = ctx.createOscillator();
  const lfoGain = ctx.createGain();
  lfo.frequency.value = 0.05;
  lfoGain.gain.value = 0.015;
  lfo.connect(lfoGain);
  lfo.start();

  // Oscillator configs — Blade Runner harmonic series
  const oscConfigs: Array<{ freq: number; type: OscillatorType; gain: number }> = [
    { freq: 40.0,  type: 'sine',     gain: 0.3  },
    { freq: 41.0,  type: 'sine',     gain: 0.2  },
    { freq: 55.0,  type: 'sine',     gain: 0.25 },
    { freq: 27.5,  type: 'triangle', gain: 0.15 },
  ];

  const oscs: OscillatorNode[] = oscConfigs.map(cfg => {
    const osc = ctx.createOscillator();
    osc.type = cfg.type;
    osc.frequency.value = cfg.freq;

    const g = ctx.createGain();
    g.gain.value = cfg.gain;

    // LFO modulates each oscillator's gain
    lfoGain.connect(g.gain);

    osc.connect(g);
    g.connect(dry);
    g.connect(wet);
    osc.start();
    return osc;
  });

  return { ctx, oscs, lfo, masterGain: master, started: true };
}

// ── Provider ──────────────────────────────────────────────────────────────────

export function SoundEngineProvider({ children }: { children: ReactNode }) {
  const prefs = loadPrefs();
  const [isMuted, setIsMuted] = useState(prefs.isMuted);
  const [volume, setVolumeState] = useState(prefs.volume);

  const audioUnlocked = useRef(false);
  const isMajorPlaying = useRef(false);
  const majorTimeout   = useRef<ReturnType<typeof setTimeout> | null>(null);
  const playRefs = useRef<Map<SoundId, ReturnType<typeof useSound>[0]>>(new Map());
  const ambientRef = useRef<AmbientRig | null>(null);

  // Preload all existing sounds
  const [playTradeOpen]          = useSound(SOUND_CONFIG.TRADE_OPEN.src,           { volume: SOUND_CONFIG.TRADE_OPEN.volume,           preload: true });
  const [playTradeClose]         = useSound(SOUND_CONFIG.TRADE_CLOSE.src,          { volume: SOUND_CONFIG.TRADE_CLOSE.volume,          preload: true });
  const [playWinClose]           = useSound(SOUND_CONFIG.WIN_CLOSE.src,            { volume: SOUND_CONFIG.WIN_CLOSE.volume,            preload: true });
  const [playLossClose]          = useSound(SOUND_CONFIG.LOSS_CLOSE.src,           { volume: SOUND_CONFIG.LOSS_CLOSE.volume,           preload: true });
  const [playStreakFirstBlood]   = useSound(SOUND_CONFIG.STREAK_first_blood.src,   { volume: SOUND_CONFIG.STREAK_first_blood.volume,   preload: true });
  const [playStreakDoublePrint]  = useSound(SOUND_CONFIG.STREAK_double_print.src,  { volume: SOUND_CONFIG.STREAK_double_print.volume,  preload: true });
  const [playStreakKillingSpree] = useSound(SOUND_CONFIG.STREAK_killing_spree.src, { volume: SOUND_CONFIG.STREAK_killing_spree.volume, preload: true });
  const [playStreakGodlike]      = useSound(SOUND_CONFIG.STREAK_godlike.src,       { volume: SOUND_CONFIG.STREAK_godlike.volume,       preload: true });

  const [playLevelUpSnd]     = useSound(LEVEL_UP_SRC,    { volume: 0.85, preload: true });
  const [playAchievementSnd] = useSound(ACHIEVEMENT_SRC, { volume: 0.90, preload: true });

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

  // ── Ambient start/stop ──────────────────────────────────────────────────────

  const startAmbient = useCallback(() => {
    if (ambientRef.current) return; // already running
    try {
      const ctx = new AudioContext();
      const rig = buildAmbient(ctx);
      ambientRef.current = rig;
      // Fade master gain in over 3 seconds
      rig.masterGain.gain.setValueAtTime(0, ctx.currentTime);
      rig.masterGain.gain.linearRampToValueAtTime(0.08, ctx.currentTime + 3);
    } catch {
      // Web Audio not available — silent
    }
  }, []);

  const stopAmbient = useCallback(() => {
    const rig = ambientRef.current;
    if (!rig) return;
    try {
      rig.masterGain.gain.setValueAtTime(rig.masterGain.gain.value, rig.ctx.currentTime);
      rig.masterGain.gain.linearRampToValueAtTime(0, rig.ctx.currentTime + 1);
      setTimeout(() => {
        try {
          rig.oscs.forEach(o => o.stop());
          rig.lfo.stop();
          rig.ctx.close();
        } catch { /* already closed */ }
        ambientRef.current = null;
      }, 1200);
    } catch { /* silent */ }
  }, []);

  // Mute/unmute ramp ambient gain
  const isMutedRef = useRef(isMuted);
  isMutedRef.current = isMuted;

  useEffect(() => {
    const rig = ambientRef.current;
    if (!rig) return;
    const now = rig.ctx.currentTime;
    rig.masterGain.gain.cancelScheduledValues(now);
    rig.masterGain.gain.setValueAtTime(rig.masterGain.gain.value, now);
    if (isMuted) {
      rig.masterGain.gain.linearRampToValueAtTime(0, now + 0.5);
    } else {
      rig.masterGain.gain.linearRampToValueAtTime(0.08, now + 1);
    }
  }, [isMuted]);

  // Unlock AudioContext on first user gesture — also start ambient
  useEffect(() => {
    const unlock = () => {
      audioUnlocked.current = true;
      if (!isMutedRef.current) {
        startAmbient();
      }
    };
    window.addEventListener('click',      unlock, { once: true });
    window.addEventListener('keydown',    unlock, { once: true });
    window.addEventListener('touchstart', unlock, { once: true });
    return () => {
      window.removeEventListener('click',      unlock);
      window.removeEventListener('keydown',    unlock);
      window.removeEventListener('touchstart', unlock);
    };
  }, [startAmbient]);

  // Persist preferences
  const volumeRef = useRef(volume);
  volumeRef.current = volume;
  useEffect(() => {
    localStorage.setItem(LS_KEY, JSON.stringify({ isMuted, volume }));
  }, [isMuted, volume]);

  const playSound = useCallback((id: SoundId) => {
    // Howler.js handles its own auto-unlock — we don't gate on audioUnlocked
    // since the music player creates a separate AudioContext that won't trip our flag
    if (isMutedRef.current)     return;
    if (isMajorPlaying.current && !MAJOR_SOUNDS.has(id)) return;

    const play = playRefs.current.get(id);
    if (!play) return;

    try {
      play({ volume: SOUND_CONFIG[id].volume * volumeRef.current });
      if (MAJOR_SOUNDS.has(id)) {
        if (majorTimeout.current) clearTimeout(majorTimeout.current);
        isMajorPlaying.current = true;
        majorTimeout.current = setTimeout(() => {
          isMajorPlaying.current = false;
        }, 600);
      }
    } catch {
      // Silent — .mp3 may not exist in dev
    }
  }, []);

  const playLevelUp = useCallback(() => {
    if (isMutedRef.current) return;
    try { playLevelUpSnd({ volume: 0.85 * volumeRef.current }); } catch { /* silent */ }
  }, [playLevelUpSnd]);

  const playAchievement = useCallback(() => {
    if (isMutedRef.current) return;
    try { playAchievementSnd({ volume: 0.90 * volumeRef.current }); } catch { /* silent */ }
  }, [playAchievementSnd]);

  const toggleMute = useCallback(() => setIsMuted((m) => !m), []);
  const setVolume  = useCallback((v: number) => {
    setVolumeState(Math.max(0, Math.min(1, v)));
  }, []);

  useEffect(() => {
    return () => {
      if (majorTimeout.current) clearTimeout(majorTimeout.current);
      // Cleanup ambient on unmount
      const rig = ambientRef.current;
      if (rig) {
        try { rig.oscs.forEach(o => o.stop()); rig.lfo.stop(); rig.ctx.close(); } catch { /* silent */ }
      }
    };
  }, []);

  return (
    <SoundEngineContext.Provider value={{
      playSound,
      playLevelUp,
      playAchievement,
      isMuted,
      toggleMute,
      volume,
      setVolume,
      startAmbient,
      stopAmbient,
    }}>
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
