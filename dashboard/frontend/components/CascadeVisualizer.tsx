'use client';
import { useEffect, useRef } from 'react';

// --- palette ---
const C_FG      = '#00FF41';          // foreground row — bright matrix green
const C_MG      = '#00CC33';          // midground row
const C_BG_ROW  = '#009922';          // background row
const C_PEAK    = 'rgba(0,255,136,0.9)';
const C_CANVAS_BG = '#000000';
const C_GRID    = 'rgba(0,255,65,0.08)';
const C_SCAN    = 'rgba(0,255,65,0.03)';

// flash tints
const C_WIN_TINT  = 'rgba(255,220,50,0.28)';
const C_LOSS_TINT = 'rgba(90,0,30,0.40)';
const WIN_BAR     = '#FFD700';
const LOSS_BAR    = '#6B001E';

interface CascadeVisualizerProps {
  analyser: AnalyserNode | null;
  playing: boolean;
  tradeFlash?: 'win' | 'loss' | null;
}

export default function CascadeVisualizer({
  analyser,
  playing,
  tradeFlash = null,
}: CascadeVisualizerProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef    = useRef<number>(0);
  const peaksRef  = useRef<number[]>([]);
  const peakVRef  = useRef<number[]>([]);
  const flashRef  = useRef<{ type: 'win' | 'loss'; ttl: number } | null>(null);

  // trigger flash
  useEffect(() => {
    if (tradeFlash) flashRef.current = { type: tradeFlash, ttl: 60 };
  }, [tradeFlash]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const BAR_COUNT = 32;

    const ro = new ResizeObserver(() => {
      canvas.width  = canvas.offsetWidth;
      canvas.height = canvas.offsetHeight;
      peaksRef.current = new Array(BAR_COUNT).fill(0);
      peakVRef.current = new Array(BAR_COUNT).fill(0);
    });
    ro.observe(canvas);

    canvas.width  = canvas.offsetWidth  || 300;
    canvas.height = canvas.offsetHeight || 170;
    peaksRef.current = new Array(BAR_COUNT).fill(0);
    peakVRef.current = new Array(BAR_COUNT).fill(0);

    // idle animation state
    let idlePhase = 0;

    // ─── helpers ────────────────────────────────────────────────────────────

    function drawScanlines(w: number, h: number) {
      ctx.save();
      ctx.fillStyle = C_SCAN;
      for (let y = 0; y < h; y += 4) {
        ctx.fillRect(0, y, w, 1);
      }
      ctx.restore();
    }

    function drawIdleGrid(w: number, h: number, phase: number) {
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = C_CANVAS_BG;
      ctx.fillRect(0, 0, w, h);

      const vp = { x: w / 2, y: h * 0.38 }; // vanishing point
      const COLS = 10;
      const ROWS = 8;

      ctx.strokeStyle = C_GRID;
      ctx.lineWidth = 1;

      // vertical perspective lines
      for (let i = 0; i <= COLS; i++) {
        const t  = i / COLS;
        const bx = t * w;
        ctx.beginPath();
        ctx.moveTo(vp.x + (bx - vp.x) * 0.05, vp.y);
        ctx.lineTo(bx, h);
        ctx.stroke();
      }

      // horizontal perspective lines (receding)
      for (let j = 0; j <= ROWS; j++) {
        const t  = Math.pow(j / ROWS, 1.6);
        const y  = vp.y + (h - vp.y) * t;
        const xL = vp.x - (vp.x) * t;
        const xR = vp.x + (w - vp.x) * t;
        ctx.beginPath();
        ctx.moveTo(xL, y);
        ctx.lineTo(xR, y);
        ctx.stroke();
      }

      // pulsing flat line in the middle
      const pulse = 0.5 + 0.5 * Math.sin(phase * 0.08);
      ctx.strokeStyle = `rgba(0,255,65,${0.3 + 0.35 * pulse})`;
      ctx.lineWidth   = 1 + pulse;
      ctx.shadowColor = C_FG;
      ctx.shadowBlur  = 6 * pulse;
      ctx.beginPath();
      ctx.moveTo(0,   h * 0.55);
      ctx.lineTo(w,   h * 0.55);
      ctx.stroke();
      ctx.shadowBlur = 0;

      drawScanlines(w, h);
    }

    function drawRows(
      fftData: Uint8Array,
      fftSize: number,
      w: number,
      h: number,
      flash: { type: 'win' | 'loss'; ttl: number } | null,
    ) {
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = C_CANVAS_BG;
      ctx.fillRect(0, 0, w, h);

      const PADDING    = 4;
      const usableW    = w - PADDING * 2;
      const cellW      = usableW / BAR_COUNT;

      // Flash tinting
      const flashActive = flash && flash.ttl > 0;
      const isWin  = flashActive && flash!.type === 'win';
      const isLoss = flashActive && flash!.type === 'loss';

      // Frequency band slices (32 bins each from the FFT)
      // We split the first ~60% of FFT bins into 3 equal bands
      const binTotal  = fftSize / 2;
      const bandSize  = Math.floor(binTotal * 0.6 / 3);

      function getBandValue(bandStart: number, barIndex: number): number {
        const binIndex = bandStart + Math.floor(barIndex * bandSize / BAR_COUNT);
        return fftData[Math.min(binIndex, fftData.length - 1)] / 255;
      }

      // We draw back-to-front so foreground renders on top
      // ── Layer definitions ──────────────────────────────────
      // background:  40% scale, highest y position (smallest bars, top of stack)
      // midground:   60% scale
      // foreground: 100% scale, lowest y position (tallest bars, bottom)

      const maxBarH_FG = h * 0.70;
      const maxBarH_MG = maxBarH_FG * 0.60;
      const maxBarH_BG = maxBarH_FG * 0.40;

      // Y baseline for each row (bottom of bars)
      const baseY_FG = h - 4;
      const baseY_MG = baseY_FG - maxBarH_FG * 0.14;
      const baseY_BG = baseY_MG - maxBarH_MG * 0.18;

      const bandStart_BG = bandSize * 2;  // high freqs
      const bandStart_MG = bandSize;      // mid freqs
      const bandStart_FG = 0;             // low freqs

      // ── Background row ─────────────────────────────────────
      ctx.save();
      ctx.globalAlpha = 0.40;
      for (let i = 0; i < BAR_COUNT; i++) {
        const val = getBandValue(bandStart_BG, i);
        const bh  = Math.max(1, val * maxBarH_BG);

        // perspective skew: bars near edges appear slightly narrower
        const perspScale = 0.75 + 0.25 * (1 - Math.abs((i / (BAR_COUNT - 1)) - 0.5) * 2);
        const bw = cellW * 0.80 * perspScale * 0.40;
        const bx = PADDING + i * cellW + (cellW - bw) / 2;
        const by = baseY_BG - bh;

        ctx.fillStyle = C_BG_ROW;
        ctx.fillRect(bx, by, bw, bh);
      }
      ctx.restore();

      // ── Midground row ──────────────────────────────────────
      ctx.save();
      ctx.globalAlpha = 0.70;
      for (let i = 0; i < BAR_COUNT; i++) {
        const val = getBandValue(bandStart_MG, i);
        const bh  = Math.max(1, val * maxBarH_MG);

        const perspScale = 0.80 + 0.20 * (1 - Math.abs((i / (BAR_COUNT - 1)) - 0.5) * 2);
        const bw = cellW * 0.80 * perspScale * 0.60;
        const bx = PADDING + i * cellW + (cellW - bw) / 2;
        const by = baseY_MG - bh;

        ctx.fillStyle = C_MG;
        ctx.fillRect(bx, by, bw, bh);
      }
      ctx.restore();

      // ── Foreground row (peaks live here) ───────────────────
      const peaks  = peaksRef.current;
      const peakVs = peakVRef.current;

      for (let i = 0; i < BAR_COUNT; i++) {
        const val = getBandValue(bandStart_FG, i);
        const bh  = Math.max(1, val * maxBarH_FG);

        const perspScale = 0.85 + 0.15 * (1 - Math.abs((i / (BAR_COUNT - 1)) - 0.5) * 2);
        const bw = cellW * 0.80 * perspScale;
        const bx = PADDING + i * cellW + (cellW - bw) / 2;
        const by = baseY_FG - bh;

        // bar colour driven by flash state
        let barColor = C_FG;
        if (isWin)  barColor = WIN_BAR;
        if (isLoss) barColor = LOSS_BAR;

        ctx.fillStyle = barColor;
        ctx.fillRect(bx, by, bw, bh);

        // subtle inner glow on foreground bars
        if (!isLoss) {
          const grad = ctx.createLinearGradient(bx, by, bx, baseY_FG);
          grad.addColorStop(0, 'rgba(0,255,65,0.45)');
          grad.addColorStop(1, 'rgba(0,255,65,0)');
          ctx.fillStyle = grad;
          ctx.fillRect(bx, by, bw, bh);
        }

        // peaks
        if (bh > (peaks[i] ?? 0)) {
          peaks[i]  = bh;
          peakVs[i] = 0;
        } else {
          peakVs[i] = (peakVs[i] ?? 0) + 0.3;
          peaks[i]  = Math.max(0, (peaks[i] ?? 0) - peakVs[i]);
        }

        const dotY = baseY_FG - (peaks[i] ?? 0) - 2;
        const dotW = bw * 0.6;
        const dotX = bx + (bw - dotW) / 2;
        ctx.fillStyle = C_PEAK;
        ctx.fillRect(dotX, dotY, dotW, 2);
      }

      // ── Flash overlay ──────────────────────────────────────
      if (flashActive) {
        ctx.save();
        const progress = 1 - flash!.ttl / 60;
        ctx.globalAlpha = Math.max(0, 1 - progress * 1.4);
        ctx.fillStyle = isWin ? C_WIN_TINT : C_LOSS_TINT;
        ctx.fillRect(0, 0, w, h);
        ctx.restore();
      }

      drawScanlines(w, h);
    }

    // ─── animation loop ─────────────────────────────────────────────────────

    function tick() {
      rafRef.current = requestAnimationFrame(tick);
      const w = canvas.width;
      const h = canvas.height;
      if (w === 0 || h === 0) return;

      // advance flash
      const flash = flashRef.current;
      if (flash && flash.ttl > 0) {
        flash.ttl -= 1;
        if (flash.ttl <= 0) flashRef.current = null;
      }

      if (!analyser || !playing) {
        drawIdleGrid(w, h, idlePhase++);
        return;
      }

      const bufLen  = analyser.frequencyBinCount;
      const fftData = new Uint8Array(bufLen);
      analyser.getByteFrequencyData(fftData);
      drawRows(fftData, bufLen * 2, w, h, flashRef.current);
    }

    rafRef.current = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafRef.current);
      ro.disconnect();
    };
  }, [analyser, playing]);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">{'[≋]'}</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
          SIGNAL CASCADE
        </span>
        <span className="ml-auto">
          {playing ? (
            <span className="text-2xs font-mono text-matrix glow-text-dim animate-pulse">[LIVE]</span>
          ) : (
            <span className="text-3xs font-mono text-terminal-muted">[STANDBY]</span>
          )}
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
