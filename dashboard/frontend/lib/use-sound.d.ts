// lib/use-sound.d.ts — Type override for use-sound v5
// Needed because use-sound v5 PlayOptions types differ from v4 signature

declare module 'use-sound' {
  type PlayFunction = (options?: { volume?: number; playbackRate?: number }) => void;
  type StopFunction = () => void;
  type UseSoundReturn = [PlayFunction, { stop: StopFunction; isPlaying: boolean; duration: number | null }];

  export default function useSound(
    src: string,
    options?: {
      volume?: number;
      preload?: boolean;
      loop?: boolean;
      playbackRate?: number;
      interrupt?: boolean;
      soundEnabled?: boolean;
      onend?: () => void;
      onload?: () => void;
    }
  ): UseSoundReturn;
}
