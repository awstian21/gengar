'use client';
import { useEffect, useRef } from 'react';

/**
 * RainStrip — a thin canvas strip of matrix rain designed to decorate the
 * header. Unlike the full-screen `DigitalRain`, this renders in a small
 * bounded box (e.g. 20px tall) and uses faster, brighter droplets tuned for
 * a horizontal "ticker" feel.
 *
 * Use inline (e.g. next to a logo) with a fixed height, or span the full
 * header width. The canvas fills its parent's width & height.
 */
interface RainStripProps {
  height?: number;       // pixel height (default: fill parent)
  speed?: number;        // 1 = normal, 2 = fast (default: 1.2)
  density?: number;      // cols per 100px (default: 6)
  charSize?: number;     // font size in px (default: 10)
  className?: string;
}

const RAIN_CHARS = '01アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホ$#@%&*+=<>[]{}|';

export default function RainStrip({
  height,
  speed = 1.2,
  density = 6,
  charSize = 10,
  className,
}: RainStripProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef = useRef<number>(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = 0;
    let h = 0;
    let dropsY: number[] = [];
    let dropChars: string[] = [];

    const resize = () => {
      const parent = canvas.parentElement;
      if (!parent) return;
      width = parent.clientWidth;
      h = height ?? parent.clientHeight;
      if (width === 0 || h === 0) return;
      canvas.width  = width;
      canvas.height = h;

      const cols = Math.max(4, Math.floor((width / 100) * density));
      dropsY = Array.from({ length: cols }, () => Math.random() * h);
      dropChars = Array.from({ length: cols }, () => RAIN_CHARS[Math.floor(Math.random() * RAIN_CHARS.length)]);
    };
    resize();
    const ro = new ResizeObserver(resize);
    if (canvas.parentElement) ro.observe(canvas.parentElement);

    let frame = 0;
    function tick() {
      rafRef.current = requestAnimationFrame(tick);
      frame++;
      if (width === 0 || h === 0) return;

      // trailing fade
      ctx.fillStyle = 'rgba(0,0,0,0.30)';
      ctx.fillRect(0, 0, width, h);

      ctx.font = `${charSize}px "JetBrains Mono", monospace`;
      ctx.textBaseline = 'top';

      const cols = dropsY.length;
      const colW = width / cols;

      for (let i = 0; i < cols; i++) {
        const x = i * colW + colW / 2;
        const y = dropsY[i];

        // head — bright
        ctx.fillStyle = '#00FF88';
        ctx.shadowColor = '#00FF41';
        ctx.shadowBlur = 6;
        ctx.fillText(dropChars[i], x, y);
        ctx.shadowBlur = 0;

        // trail — dim
        ctx.fillStyle = 'rgba(0,200,80,0.6)';
        ctx.fillText(dropChars[i], x, y - charSize);

        // advance
        dropsY[i] += speed * (0.8 + (i % 3) * 0.35);
        if (dropsY[i] > h + charSize) {
          dropsY[i] = -charSize * 2;
          dropChars[i] = RAIN_CHARS[Math.floor(Math.random() * RAIN_CHARS.length)];
        }
        // flip char occasionally
        if (frame % (6 + i % 5) === 0) {
          dropChars[i] = RAIN_CHARS[Math.floor(Math.random() * RAIN_CHARS.length)];
        }
      }
    }
    rafRef.current = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafRef.current);
      ro.disconnect();
    };
  }, [height, speed, density, charSize]);

  return (
    <div
      className={className}
      style={{ position: 'relative', height: height ? `${height}px` : '100%', pointerEvents: 'none' }}
      aria-hidden="true"
    >
      <canvas
        ref={canvasRef}
        style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}
      />
    </div>
  );
}
