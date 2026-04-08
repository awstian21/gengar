'use client';
import { useRef, useEffect, useMemo } from 'react';
import type { JournalEntry } from '@/hooks/useJournalStats';

interface Props {
  trades: JournalEntry[];
  width?: number;
  height?: number;
}

// ── PCA helpers ───────────────────────────────────────────────────────────────

function mean(arr: number[]): number {
  return arr.length === 0 ? 0 : arr.reduce((a, b) => a + b, 0) / arr.length;
}

function std(arr: number[], m?: number): number {
  const mu = m ?? mean(arr);
  if (arr.length < 2) return 1;
  return Math.sqrt(arr.reduce((a, v) => a + (v - mu) ** 2, 0) / arr.length) || 1;
}

// Simple 2x2 covariance eigenvectors (power iteration, 2D)
function eigenvector2x2(
  cov00: number, cov01: number, cov10: number, cov11: number
): { v1: [number, number]; v2: [number, number]; e1: number; e2: number } {
  // Power iteration for dominant eigenvector
  let vx = 1, vy = 1;
  for (let i = 0; i < 30; i++) {
    const nx = cov00 * vx + cov01 * vy;
    const ny = cov10 * vx + cov11 * vy;
    const mag = Math.sqrt(nx * nx + ny * ny) || 1;
    vx = nx / mag;
    vy = ny / mag;
  }
  const e1 = cov00 * vx * vx + 2 * cov01 * vx * vy + cov11 * vy * vy;
  // Second eigenvector is perpendicular
  const v2x = -vy;
  const v2y = vx;
  const e2 = cov00 * v2x * v2x + 2 * cov01 * v2x * v2y + cov11 * v2y * v2y;
  return { v1: [vx, vy], v2: [v2x, v2y], e1, e2 };
}

export default function LinearAlgebraViz({ trades, width = 180, height = 180 }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef = useRef<number>(0);
  const timeRef = useRef<number>(0);

  // Compute normalized data points from trades
  const { points, pc1, pc2, e1, e2 } = useMemo(() => {
    if (trades.length < 2) {
      return { points: [], pc1: [1, 0] as [number, number], pc2: [0, 1] as [number, number], e1: 1, e2: 0 };
    }

    const xs = trades.map(t => t.entry_price ?? 0);
    const ys = trades.map(t => t.pnl ?? 0);

    const mx = mean(xs);
    const my = mean(ys);
    const sx = std(xs, mx);
    const sy = std(ys, my);

    // Normalize
    const normXs = xs.map(x => (x - mx) / sx);
    const normYs = ys.map(y => (y - my) / sy);

    // Covariance matrix 2x2
    const cov00 = normXs.reduce((a, v) => a + v * v, 0) / normXs.length;
    const cov01 = normXs.reduce((a, v, i) => a + v * normYs[i], 0) / normXs.length;
    const cov11 = normYs.reduce((a, v) => a + v * v, 0) / normYs.length;

    const { v1, v2, e1, e2 } = eigenvector2x2(cov00, cov01, cov01, cov11);

    const pts = trades.map((t, i) => ({
      x: normXs[i],
      y: normYs[i],
      won: t.won,
    }));

    return { points: pts, pc1: v1, pc2: v2, e1, e2 };
  }, [trades]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.scale(dpr, dpr);

    const cx = width / 2;
    const cy = height / 2;
    const scale = Math.min(width, height) / 5.5;

    function draw(t: number) {
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = '#000000';
      ctx.fillRect(0, 0, width, height);

      // Grid lines
      ctx.strokeStyle = 'rgba(0,255,65,0.06)';
      ctx.lineWidth = 0.5;
      for (let g = -4; g <= 4; g++) {
        ctx.beginPath();
        ctx.moveTo(cx + g * scale, 0);
        ctx.lineTo(cx + g * scale, height);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(0, cy + g * scale);
        ctx.lineTo(width, cy + g * scale);
        ctx.stroke();
      }

      // Axes
      ctx.strokeStyle = 'rgba(0,255,65,0.2)';
      ctx.lineWidth = 0.75;
      ctx.beginPath();
      ctx.moveTo(4, cy); ctx.lineTo(width - 4, cy);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(cx, 4); ctx.lineTo(cx, height - 4);
      ctx.stroke();

      // Axis labels
      ctx.fillStyle = 'rgba(0,255,65,0.4)';
      ctx.font = '6px JetBrains Mono, monospace';
      ctx.textAlign = 'right';
      ctx.fillText('ENTRY', width - 4, cy - 3);
      ctx.textAlign = 'center';
      ctx.fillText('PNL', cx, 9);

      // Slow drift offset per point (phase offset)
      const drift = Math.sin(t * 0.001) * 2;

      // Draw data points
      points.forEach((p, i) => {
        // Gentle drift animation
        const phase = (i * 137.5 * Math.PI) / 180; // golden angle
        const px = cx + (p.x + Math.sin(t * 0.0008 + phase) * 0.05) * scale;
        const py = cy - (p.y + Math.cos(t * 0.0008 + phase) * 0.05) * scale;

        const alpha = 0.55 + 0.3 * Math.sin(t * 0.001 + i * 0.3);
        ctx.beginPath();
        ctx.arc(px, py, 2.5, 0, Math.PI * 2);
        ctx.fillStyle = p.won
          ? `rgba(0,255,65,${alpha})`
          : `rgba(255,0,64,${alpha})`;
        ctx.fill();
      });

      // PC1 arrow (dominant eigenvector)
      if (e1 > 0.01) {
        const arrowLen = Math.min(scale * 2.2, scale * Math.sqrt(e1) * 1.5);
        const ax = cx + pc1[0] * arrowLen;
        const ay = cy - pc1[1] * arrowLen;

        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(ax, ay);
        ctx.strokeStyle = 'rgba(0,255,136,0.8)';
        ctx.lineWidth = 1.5;
        ctx.shadowColor = '#00FF88';
        ctx.shadowBlur = 4;
        ctx.stroke();
        ctx.shadowBlur = 0;

        // Arrowhead
        const angle = Math.atan2(-(pc1[1]), pc1[0]);
        ctx.beginPath();
        ctx.moveTo(ax, ay);
        ctx.lineTo(
          ax - 6 * Math.cos(angle - 0.4),
          ay - 6 * Math.sin(angle - 0.4) // note: screen Y inverted
        );
        ctx.lineTo(
          ax - 6 * Math.cos(angle + 0.4),
          ay - 6 * Math.sin(angle + 0.4)
        );
        ctx.closePath();
        ctx.fillStyle = 'rgba(0,255,136,0.8)';
        ctx.fill();

        ctx.fillStyle = 'rgba(0,255,136,0.9)';
        ctx.font = '6px JetBrains Mono, monospace';
        ctx.textAlign = 'center';
        ctx.fillText('PC1', ax + 6, ay - 4);
      }

      // PC2 arrow
      if (e2 > 0.001) {
        const arrowLen2 = Math.min(scale * 1.4, scale * Math.sqrt(Math.abs(e2)) * 1.2);
        const bx = cx + pc2[0] * arrowLen2;
        const by = cy - pc2[1] * arrowLen2;

        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(bx, by);
        ctx.strokeStyle = 'rgba(0,204,51,0.5)';
        ctx.lineWidth = 1;
        ctx.stroke();

        ctx.fillStyle = 'rgba(0,204,51,0.7)';
        ctx.font = '6px JetBrains Mono, monospace';
        ctx.textAlign = 'center';
        ctx.fillText('PC2', bx + 6, by - 4);
      }

      // Stats
      ctx.fillStyle = 'rgba(0,255,65,0.5)';
      ctx.font = '6px JetBrains Mono, monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`n=${points.length}  e1=${e1.toFixed(2)}`, 4, height - 4);

      // Title
      ctx.fillText('PCA SCATTER', 4, 9);

      // Suppress unused drift variable warning
      void drift;
    }

    function tick(now: number) {
      timeRef.current = now;
      draw(now);
      rafRef.current = requestAnimationFrame(tick);
    }

    rafRef.current = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafRef.current);
    };
  }, [points, pc1, pc2, e1, e2, width, height]);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg overflow-hidden" style={{ width, height }}>
      <canvas ref={canvasRef} style={{ width, height, display: 'block' }} />
    </div>
  );
}
