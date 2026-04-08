'use client';
import { useEffect, useRef } from 'react';

// Katakana + Latin + digits + symbols
const CHARS =
  'アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン' +
  'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@#$%&*<>{}[]|';

interface Column {
  x: number;
  y: number;
  speed: number;
  chars: string[];
  length: number;
  opacity: number;
  fast?: boolean;
}

interface Props {
  opacity?: number;
  intensity?: number; // 0.5–1.0, speeds up rain when high
}

export default function DigitalRain({ opacity = 0.15, intensity = 0.5 }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const FONT_SIZE = 13;
    let cols: Column[] = [];
    let rafId = 0;
    let lastFrame = 0;
    const TARGET_FPS = 20;
    const FRAME_MS = 1000 / TARGET_FPS;

    function randomChar(): string {
      return CHARS[Math.floor(Math.random() * CHARS.length)];
    }

    function initColumns(W: number, H: number) {
      const numCols = Math.floor(W / FONT_SIZE);
      cols = [];
      for (let i = 0; i < numCols; i++) {
        const length = 12 + Math.floor(Math.random() * 28);
        const chars: string[] = [];
        for (let j = 0; j < length; j++) chars.push(randomChar());
        const baseSpeed = (0.5 + Math.random() * 1.5) * (0.8 + intensity * 0.6);
        const isFast = i % 4 === 0;
        cols.push({
          x: i * FONT_SIZE,
          y: -Math.floor(Math.random() * H),
          speed: isFast ? baseSpeed * 2.5 : baseSpeed,
          chars,
          length,
          opacity: isFast ? 0.5 + Math.random() * 0.3 : 0.6 + Math.random() * 0.4,
          fast: isFast,
        });
      }
    }

    function resize() {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
      initColumns(canvas.width, canvas.height);
    }

    function draw(now: number) {
      rafId = requestAnimationFrame(draw);

      if (now - lastFrame < FRAME_MS) return;
      lastFrame = now;

      const W = canvas.width;
      const H = canvas.height;

      // Trail fade — alpha channel creates the ghost trail
      ctx.fillStyle = 'rgba(0,0,0,0.05)';
      ctx.fillRect(0, 0, W, H);

      ctx.font = `${FONT_SIZE}px "JetBrains Mono", monospace`;

      for (const col of cols) {
        // Mutate one character per frame for glitch effect
        const mutateIdx = Math.floor(Math.random() * col.chars.length);
        if (Math.random() < 0.1) col.chars[mutateIdx] = randomChar();

        for (let j = 0; j < col.chars.length; j++) {
          const charY = col.y - j * FONT_SIZE;
          if (charY < -FONT_SIZE || charY > H + FONT_SIZE) continue;

          // Head: bright white
          if (j === 0) {
            ctx.fillStyle = `rgba(255,255,255,${col.opacity * opacity * 8})`;
          } else {
            // Trail: graduate from bright green to dark green
            const fade = 1 - j / col.chars.length;
            const green = Math.floor(fade * 255);
            const r = 0;
            const g = green;
            const b = Math.floor(fade * 65);
            const a = fade * col.opacity * opacity * 5;
            ctx.fillStyle = `rgba(${r},${g},${b},${a})`;
          }

          ctx.fillText(col.chars[j], col.x, charY);
        }

        // Advance column
        col.y += col.speed * FONT_SIZE;

        // Reset when column exits bottom
        if (col.y - col.length * FONT_SIZE > H) {
          col.y = -FONT_SIZE * 2;
          const baseSpeed = (0.5 + Math.random() * 1.5) * (0.8 + intensity * 0.6);
          col.speed = col.fast ? baseSpeed * 2.5 : baseSpeed;
          col.length = 12 + Math.floor(Math.random() * 28);
          col.chars = [];
          for (let j = 0; j < col.length; j++) col.chars.push(randomChar());
          col.opacity = col.fast ? 0.5 + Math.random() * 0.3 : 0.6 + Math.random() * 0.4;
        }
      }
    }

    resize();
    window.addEventListener('resize', resize);
    rafId = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
    };
  }, [opacity, intensity]);

  return (
    <canvas
      ref={canvasRef}
      className="digital-rain-canvas"
      aria-hidden="true"
    />
  );
}
