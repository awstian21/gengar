'use client';
import { createContext, useContext } from 'react';

export interface MusicContextValue {
  analyser: AnalyserNode | null;
  playing: boolean;
}

export const MusicContext = createContext<MusicContextValue>({ analyser: null, playing: false });

export function useMusicAnalyser() {
  return useContext(MusicContext);
}
