'use client';
import { useEffect, useRef } from 'react';
// ── Matrix palette ────────────────────────────────────────────────────────────
const C_BASS   = '#FF0040';   // bass energy — red
const C_MID    = '#00FF41';   // mids — matrix green
const C_HIGH   = '#00FFCC';   // highs — cyan-ish
const C_GLOW   = '#00FF41';
const C_BG     = '#000000';
const C_GRID   = 'rgba(0,255,65,0.06)';
const C_WAVE   = 'rgba(0,255,65,0.55)';
const C_PEAK   = 'rgba(0,255,136,0.9)';

interface VisualizerProps {
  analyser: AnalyserNode | null;
  playing: boolean;
  tradeFlash?: 'win' | 'loss' | null;  // triggers color shift
}

export default function MusicVisualizer({ analyser, playing, tradeFlash = null }: VisualizerProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef    = useRef<number>(0);
  const peaksRef  = useRef<number[]>([]);
  const peakVRef  = useRef<number[]>([]);
  const flashRef  = useRef<{ type: 'win' | 'loss'; ttl: number } | null>(null);

  useEffect(() => {
    if (tradeFlash) {
      flashRef.current = { type: tradeFlash, ttl: 60 };  // 60 frames ~1s
    }
  }, [tradeFlash]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    // ResizeObserver keeps canvas pixel-perfect
    const ro = new ResizeObserver(() => {
      canvas.width  = canvas.offsetWidth;
      canvas.height = canvas.offsetHeight;
      peaksRef.current  = [];
      peakVRef.current  = [];
    });
    ro.observe(canvas);
    canvas.width  = canvas.offsetWidth  || 300;
    canvas.height = canvas.offsetHeight || 170;

    const BAR_COUNT = 48;

    // init peaks
    peaksRef.current = new Array(BAR_COUNT).fill(0);
    peakVRef.current = new Array(BAR_COUNT).fill(0);

    // Idle waveform state
    let idlePhase = 0;

    function drawIdle(W: number, H: number) {
      ctx.fillStyle = C_BG;
      ctx.fillRect(0, 0, W, H);

      // Grid lines
      ctx.strokeStyle = C_GRID;
      ctx.lineWidth = 1;
      for (let y = H; y > 0; y -= H / 6) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      }
      for (let x = 0; x < W; x += W / 8) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
      }

      // Idle flat pulse
      idlePhase += 0.03;
      const amplitude = 4 + Math.sin(idlePhase * 0.7) * 3;
      ctx.beginPath();
      ctx.strokeStyle = 'rgba(0,255,65,0.25)';
      ctx.lineWidth = 1.5;
      for (let x = 0; x < W; x++) {
        const t = x / W;
        const yVal = H / 2 + Math.sin(t * Math.PI * 8 + idlePhase) * amplitude
                            * Math.sin(t * Math.PI);
        x === 0 ? ctx.moveTo(x, yVal) : ctx.lineTo(x, yVal);
      }
      ctx.stroke();

      // Label
      ctx.fillStyle = 'rgba(0,255,65,0.3)';
      ctx.font = '10px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText('AUDIO SYNC — STANDBY', W / 2, H / 2 - 14);
      ctx.fillStyle = 'rgba(0,255,65,0.15)';
      ctx.fillText('[ PLAY MUSIC TO ACTIVATE ]', W / 2, H / 2 + 2);
    }

    function drawActive(W: number, H: number, data: Uint8Array) {
      ctx.fillStyle = C_BG;
      ctx.fillRect(0, 0, W, H);

      // Subtle grid
      ctx.strokeStyle = C_GRID;
      ctx.lineWidth = 0.5;
      for (let y = H; y > 0; y -= H / 5) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      }

      const barW = W / BAR_COUNT;
      const gap  = Math.max(1, barW * 0.15);
      const freq = data.length;

      // Flash tint computation
      let flashTint = { r: 0, g: 255, b: 65 };  // default matrix green
      if (flashRef.current && flashRef.current.ttl > 0) {
        const pct = flashRef.current.ttl / 60;
        if (flashRef.current.type === 'win') {
          // Flash to bright gold/white
          flashTint = { r: Math.floor(200 * pct), g: 255, b: Math.floor(136 * pct) };
        } else {
          // Flash to wine/burgundy
          flashTint = { r: 192, g: Math.floor(24 * (1 - pct)), b: Math.floor(74 * (1 - pct)) };
        }
        flashRef.current.ttl--;
        if (flashRef.current.ttl <= 0) flashRef.current = null;
      }

      for (let i = 0; i < BAR_COUNT; i++) {
        // Sample from FFT — use log scale for musical frequency distribution
        const lo = Math.floor((i / BAR_COUNT) ** 1.5 * freq);
        const hi = Math.floor(((i + 1) / BAR_COUNT) ** 1.5 * freq);
        let sum = 0;
        const count = Math.max(1, hi - lo);
        for (let j = lo; j < hi; j++) sum += data[j];
        const avg = sum / count;

        const normH = (avg / 255) * H * 0.88;
        const x = i * barW + gap / 2;
        const bw = barW - gap;

        // Color gradient: flash mode or normal bass/mid/high
        const t = i / BAR_COUNT;
        let barColor: string;
        if (flashRef.current || (flashRef.current === null && flashTint.r > 0 && flashTint.b > 60)) {
          // During flash — use flash tint
          const brightness = 0.5 + (normH / H) * 0.5;
          barColor = `rgb(${Math.floor(flashTint.r * brightness)},${Math.floor(flashTint.g * brightness)},${Math.floor(flashTint.b * brightness)})`;
        } else {
          // Normal mode
          if (t < 0.15)       barColor = '#8B1A3A';   // wine bass
          else if (t < 0.55)  barColor = '#00FF41';   // matrix mid
          else                barColor = '#00FFCC';   // cyan high
        }

        // Glow
        ctx.shadowColor = barColor;
        ctx.shadowBlur  = normH > H * 0.4 ? 10 : 4;

        // Bar with top-fade gradient
        const dimColor = barColor.startsWith('#')
          ? barColor + '66'
          : barColor.replace('rgb(', 'rgba(').replace(')', ',0.4)');
        const grad = ctx.createLinearGradient(0, H, 0, H - normH);
        grad.addColorStop(0, barColor);
        grad.addColorStop(1, dimColor);
        ctx.fillStyle = grad;
        ctx.fillRect(x, H - normH, bw, normH);

        ctx.shadowBlur = 0;

        // Peak dot
        const peak = peaksRef.current[i] ?? 0;
        const vel  = peakVRef.current[i] ?? 0;
        if (normH > peak) {
          peaksRef.current[i] = normH;
          peakVRef.current[i] = 0;
        } else {
          peaksRef.current[i] = Math.max(0, peak - vel);
          peakVRef.current[i] = vel + 0.3;
        }
        if (peak > 2) {
          ctx.fillStyle = C_PEAK;
          ctx.shadowColor = C_GLOW;
          ctx.shadowBlur = 6;
          ctx.fillRect(x, H - peak - 2, bw, 2);
          ctx.shadowBlur = 0;
        }
      }

      // Waveform overlay — using full FFT for smooth wave
      const waveData = new Uint8Array(data.length * 2);
      ctx.beginPath();
      ctx.strokeStyle = C_WAVE;
      ctx.lineWidth   = 1.5;
      ctx.shadowColor = C_GLOW;
      ctx.shadowBlur  = 3;
      for (let i = 0; i < W; i++) {
        const idx = Math.floor((i / W) * data.length);
        const v   = (data[idx] / 128 - 1) * (H * 0.18);
        const y   = H * 0.15 + v;
        i === 0 ? ctx.moveTo(i, y) : ctx.lineTo(i, y);
      }
      ctx.stroke();
      ctx.shadowBlur = 0;

      // Header label
      ctx.fillStyle = 'rgba(0,255,65,0.5)';
      ctx.font = '9px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText('SPECTRUM ANALYZER', 6, 12);
      ctx.textAlign = 'right';
      ctx.fillStyle = 'rgba(0,255,65,0.3)';
      ctx.fillText('BASS → MID → HIGH', W - 6, 12);
    }

    const dataArr = new Uint8Array(analyser ? analyser.frequencyBinCount : 128);

    function frame() {
      rafRef.current = requestAnimationFrame(frame);
      const W = canvas.width;
      const H = canvas.height;
      if (W === 0 || H === 0) return;

      if (!analyser || !playing) {
        drawIdle(W, H);
        return;
      }
      analyser.getByteFrequencyData(dataArr);
      drawActive(W, H, dataArr);
    }

    rafRef.current = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafRef.current);
      ro.disconnect();
    };
  }, [analyser, playing]);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">{'[≋]'}</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">MUSIC VISUALIZER</span>
        <span className="ml-auto">
          {playing
            ? <span className="text-2xs font-mono text-matrix glow-text-dim animate-pulse">[LIVE]</span>
            : <span className="text-3xs font-mono text-terminal-muted">[STANDBY]</span>
          }
        </span>
      </div>
      <div className="flex-1 relative overflow-hidden">
        <canvas
          ref={canvasRef}
          style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: '100%' }}
          aria-hidden="true"
        />
      </div>
    </div>
  );
}
