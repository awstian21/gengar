'use client';
import { useEffect } from 'react';
import { motion } from 'framer-motion';
import { useSoundEngine } from './SoundEngineProvider';

/**
 * AudioControls — compact sidebar widget for GENGAR OS
 *
 * Features:
 * - Mute toggle button + status indicator
 * - Volume slider (hidden when muted)
 * - Global keyboard shortcut: [M] toggles mute
 *   (only when no input/textarea is focused)
 */
export function AudioControls() {
  const { isMuted, toggleMute, volume, setVolume } = useSoundEngine();

  // Global [M] shortcut
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (document.activeElement as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key === 'm' || e.key === 'M') toggleMute();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [toggleMute]);

  return (
    <div className="space-y-2">
      {/* Status row + toggle button */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <div
            className={`w-1.5 h-1.5 rounded-full transition-colors ${
              isMuted ? 'bg-[#374151]' : 'bg-[#00FF41] animate-pulse'
            }`}
          />
          <span className="font-mono text-[10px] uppercase tracking-widest text-[#6B7280]">
            {isMuted ? 'AUDIO: MUTED' : 'AUDIO: LIVE'}
          </span>
        </div>

        <motion.button
          whileTap={{ scale: 0.90 }}
          onClick={toggleMute}
          title={`${isMuted ? 'Unmute' : 'Mute'} [M]`}
          className={`
            text-sm px-2 py-0.5 rounded border font-mono transition-colors
            ${isMuted
              ? 'border-[#1E1E2E] text-[#374151] hover:border-[#6B7280] hover:text-[#6B7280]'
              : 'border-[#7852FF40] text-[#7852FF] hover:border-[#7852FF] bg-[#7852FF08]'
            }
          `}
        >
          {isMuted ? '[MUTE]' : '[SFX]'}
        </motion.button>
      </div>

      {/* Volume slider — visible only when unmuted */}
      <motion.div
        initial={false}
        animate={{ opacity: isMuted ? 0 : 1, height: isMuted ? 0 : 'auto' }}
        transition={{ duration: 0.15 }}
        className="overflow-hidden"
      >
        <div className="flex items-center gap-2 pt-0.5">
          <span className="font-mono text-[9px] text-[#374151]">0</span>
          <input
            type="range"
            min={0}
            max={100}
            value={Math.round(volume * 100)}
            onChange={(e) => setVolume(Number(e.target.value) / 100)}
            className="flex-1 h-1 accent-[#7852FF] cursor-pointer"
          />
          <span className="font-mono text-[9px] text-[#374151] w-6 text-right">
            {Math.round(volume * 100)}
          </span>
        </div>
      </motion.div>

      {/* Keyboard hint */}
      <div className="font-mono text-[9px] text-[#1E1E2E] text-right select-none">
        press [M] to mute
      </div>
    </div>
  );
}
