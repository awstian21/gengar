'use client';
import { useState, useRef, useEffect, useCallback } from 'react';

export interface Track {
  title: string;
  url: string;
}

interface Props {
  tracks?: Track[];
  defaultVolume?: number;
  onAnalyserReady?: (analyser: AnalyserNode | null) => void;
  onPlayingChange?: (playing: boolean) => void;
}

export default function MusicPlayer({ tracks = [], defaultVolume = 0.4, onAnalyserReady, onPlayingChange }: Props) {
  const audioRef    = useRef<HTMLAudioElement>(null);
  const ctxRef      = useRef<AudioContext | null>(null);
  const sourceRef   = useRef<MediaElementAudioSourceNode | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);

  const [trackIdx,  setTrackIdx]  = useState(0);
  const [playing,   setPlaying]   = useState(false);
  const [volume,    setVolume]    = useState(defaultVolume);
  const [progress,  setProgress]  = useState(0);
  const [duration,  setDuration]  = useState(0);
  const [curTime,   setCurTime]   = useState(0);
  const [expanded,  setExpanded]  = useState(false);
  const [analyser,  setAnalyser]  = useState<AnalyserNode | null>(null);

  const current = tracks[trackIdx];

  // Build Web Audio chain once (lazy — requires user gesture)
  const ensureAudioChain = useCallback(() => {
    if (ctxRef.current || !audioRef.current) return;
    const ctx = new AudioContext();
    const src = ctx.createMediaElementSource(audioRef.current);
    const an  = ctx.createAnalyser();
    an.fftSize = 256;
    an.smoothingTimeConstant = 0.8;
    src.connect(an);
    an.connect(ctx.destination);
    ctxRef.current    = ctx;
    sourceRef.current = src;
    analyserRef.current = an;
    setAnalyser(an);
    onAnalyserReady?.(an);
  }, [onAnalyserReady]);

  // Volume sync
  useEffect(() => {
    if (audioRef.current) audioRef.current.volume = volume;
  }, [volume]);

  // Load new track
  useEffect(() => {
    if (!audioRef.current || !current) return;
    audioRef.current.src = current.url;
    audioRef.current.load();
    if (playing) audioRef.current.play().catch(() => setPlaying(false));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trackIdx]);

  const togglePlay = useCallback(() => {
    if (!audioRef.current || !current) return;
    ensureAudioChain();
    if (ctxRef.current?.state === 'suspended') ctxRef.current.resume();
    if (playing) {
      audioRef.current.pause();
      setPlaying(false);
      onPlayingChange?.(false);
    } else {
      audioRef.current.play().then(() => { setPlaying(true); onPlayingChange?.(true); }).catch(() => setPlaying(false));
    }
  }, [playing, current, ensureAudioChain]);

  const prev = useCallback(() => setTrackIdx(i => (i - 1 + tracks.length) % tracks.length), [tracks.length]);
  const next = useCallback(() => setTrackIdx(i => (i + 1) % tracks.length), [tracks.length]);

  const onTimeUpdate = () => {
    if (!audioRef.current) return;
    setCurTime(audioRef.current.currentTime);
    setProgress(audioRef.current.duration ? audioRef.current.currentTime / audioRef.current.duration : 0);
  };
  const onLoadedMetadata = () => { if (audioRef.current) setDuration(audioRef.current.duration); };
  const onEnded = () => next();

  const seek = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!audioRef.current || !duration) return;
    const rect = e.currentTarget.getBoundingClientRect();
    audioRef.current.currentTime = ((e.clientX - rect.left) / rect.width) * duration;
  };

  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

  if (tracks.length === 0) return null;

  return (
    <div className="shrink-0 border-t border-terminal-border bg-terminal-bg" style={{ zIndex: 100, position: 'relative' }}>
      <audio
        ref={audioRef}
        onTimeUpdate={onTimeUpdate}
        onLoadedMetadata={onLoadedMetadata}
        onEnded={onEnded}
        preload="metadata"
        crossOrigin="anonymous"
        style={{ display: 'none' }}
      />

        {/* Collapsible playlist */}
        {expanded && (
          <div className="border-b border-terminal-border max-h-36 overflow-y-auto">
            {tracks.map((t, i) => (
              <button
                key={i}
                onClick={() => {
                  ensureAudioChain();
                  setTrackIdx(i);
                  setPlaying(true);
                  setTimeout(() => audioRef.current?.play().then(() => setPlaying(true)).catch(() => {}), 80);
                }}
                className={`w-full text-left px-4 py-1 text-2xs font-mono transition-colors ${
                  i === trackIdx ? 'text-matrix bg-matrix/10' : 'text-terminal-muted hover:text-matrix hover:bg-matrix/5'
                }`}
              >
                {i === trackIdx && playing ? '[▶] ' : '    '}{String(i + 1).padStart(2, '0')}
              </button>
            ))}
          </div>
        )}

        {/* Player bar — compact on mobile, larger tap targets */}
        <div className="flex items-center gap-2 sm:gap-3 px-2 sm:px-3 py-1.5 min-w-0">
          {/* List toggle */}
          <button onClick={() => setExpanded(e => !e)}
            className="text-2xs font-mono text-matrix-mid hover:text-matrix transition-colors shrink-0 min-w-[32px] min-h-[32px] flex items-center justify-center">
            {expanded ? '[▼]' : '[♫]'}
          </button>

          {/* Controls — ≥36px tap targets on mobile */}
          <div className="flex items-center gap-0.5 sm:gap-1.5 shrink-0">
            <button onClick={prev} className="text-2xs font-mono text-terminal-muted hover:text-matrix transition-colors min-w-[34px] min-h-[34px] flex items-center justify-center">[◀◀]</button>
            <button onClick={togglePlay} className="text-base font-mono font-bold text-matrix shrink-0 min-w-[38px] min-h-[38px] flex items-center justify-center"
              style={{ textShadow: playing ? '0 0 8px #00FF41' : 'none' }}>
              {playing ? '▐▐' : '▶'}
            </button>
            <button onClick={next} className="text-2xs font-mono text-terminal-muted hover:text-matrix transition-colors min-w-[34px] min-h-[34px] flex items-center justify-center">[▶▶]</button>
          </div>

          {/* Track + progress */}
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <span className={`text-2xs font-mono truncate flex-1 ${playing ? 'text-matrix' : 'text-terminal-muted'}`}
                style={{ textShadow: playing ? '0 0 6px #00FF4166' : 'none' }}>
                {String(trackIdx + 1).padStart(2, '0')} {current?.title ?? ''}
              </span>
              <span className="text-3xs font-mono text-terminal-muted shrink-0 hidden sm:inline">{fmt(curTime)}/{fmt(duration)}</span>
            </div>
            {/* Seek bar */}
            <div className="mt-1 h-1.5 bg-terminal-border/60 relative cursor-pointer rounded-none" onClick={seek}>
              <div className="absolute top-0 left-0 h-full bg-matrix transition-none rounded-none"
                style={{ width: `${progress * 100}%`, boxShadow: playing ? '0 0 4px #00FF41' : 'none' }} />
            </div>
          </div>

          {/* Volume — hidden on mobile (<sm) to save horizontal space */}
          <div className="hidden sm:flex items-center gap-1.5 shrink-0">
            <span className="text-3xs font-mono text-terminal-muted">VOL</span>
            <input type="range" min={0} max={1} step={0.01} value={volume}
              onChange={e => setVolume(parseFloat(e.target.value))}
              className="w-20 h-1" style={{ accentColor: '#00FF41' }} />
            <span className="text-3xs font-mono text-terminal-muted w-7 text-right">{Math.round(volume * 100)}%</span>
          </div>
        </div>
    </div>
  );
}
