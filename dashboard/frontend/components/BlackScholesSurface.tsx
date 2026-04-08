'use client';
import { useRef, useEffect } from 'react';

// ── Black-Scholes binary option approximation ─────────────────────────────────
// For binary options: P(YES) ≈ N(d2) where d2 = (ln(S/K) + (r - σ²/2)*T) / (σ*√T)
// We treat S as current "spot" probability (0.5 center), K as strike, σ=0.8 (crypto vol)

const SIGMA = 0.8;   // implied vol
const R = 0.0;       // risk-free rate (crypto, no carry)

function erfc(x: number): number {
  // Complementary error function via Horner approximation
  const t = 1 / (1 + 0.3275911 * Math.abs(x));
  const poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))));
  const result = poly * Math.exp(-x * x);
  return x >= 0 ? result : 2 - result;
}

function normCdf(x: number): number {
  return 0.5 * erfc(-x / Math.SQRT2);
}

function binaryCallPrice(S: number, K: number, T: number, sigma: number, r: number): number {
  if (T <= 0.0001) return S >= K ? 1 : 0;
  const d2 = (Math.log(S / K) + (r - (sigma * sigma) / 2) * T) / (sigma * Math.sqrt(T));
  return normCdf(d2);
}

// ── Isometric projection ──────────────────────────────────────────────────────
// 3D point (x, y, z) → 2D screen (sx, sy)
// Standard isometric: angle 30°

function iso(
  x: number, y: number, z: number,
  originX: number, originY: number,
  scale: number
): [number, number] {
  const sx = originX + (x - y) * Math.cos(Math.PI / 6) * scale;
  const sy = originY + (x + y) * Math.sin(Math.PI / 6) * scale - z * scale * 0.8;
  return [sx, sy];
}

// ── Component ─────────────────────────────────────────────────────────────────

interface Props {
  width?: number;
  height?: number;
}

const GRID_X = 18;  // strike price steps
const GRID_Y = 12;  // time steps

export default function BlackScholesSurface({ width = 280, height = 180 }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef = useRef<number>(0);
  const angleRef = useRef<number>(0);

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

    // Pre-compute the surface Z values (IV surface: Black-Scholes implied price)
    // X axis: strike probability 0.3 → 1.0 (GRID_X steps)
    // Y axis: time 0.001 → 1.0 (GRID_Y steps)
    // Z axis: P(YES) from Black-Scholes

    const surface: number[][] = [];
    const S = 0.65; // "spot" — approximate mid market

    for (let yi = 0; yi < GRID_Y; yi++) {
      const row: number[] = [];
      const T = 0.05 + (yi / (GRID_Y - 1)) * 0.95; // 0.05 to 1.0 days
      for (let xi = 0; xi < GRID_X; xi++) {
        const K = 0.30 + (xi / (GRID_X - 1)) * 0.70; // 0.30 to 1.00
        const iv = binaryCallPrice(S, K, T, SIGMA, R);
        row.push(iv);
      }
      surface.push(row);
    }

    // Normalize Z for display
    let minZ = Infinity, maxZ = -Infinity;
    surface.forEach(row => row.forEach(v => {
      if (v < minZ) minZ = v;
      if (v > maxZ) maxZ = v;
    }));
    const rangeZ = maxZ - minZ || 1;

    function draw(angle: number) {
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);

      // Dark background
      ctx.fillStyle = '#000000';
      ctx.fillRect(0, 0, width, height);

      // Isometric origin and scale with rotation applied to X
      const originX = width * 0.5;
      const originY = height * 0.62;
      const scale = 8;

      // We rotate by applying offset to the angle of the x/y axes
      // Simpler: rotate the logical x,y axes in the isometric projection
      const rot = angle;

      function isoRot(xi: number, yi: number, zi: number): [number, number] {
        // Apply rotation in the XY plane
        const rx = xi * Math.cos(rot) - yi * Math.sin(rot);
        const ry = xi * Math.sin(rot) + yi * Math.cos(rot);
        return iso(rx, ry, zi, originX, originY, scale);
      }

      // Draw wireframe — back to front for proper painter ordering
      // Horizontal lines (along X axis for each Y row)
      for (let yi = 0; yi < GRID_Y; yi++) {
        const t = yi / (GRID_Y - 1);
        const baseAlpha = 0.25 + t * 0.4;

        ctx.beginPath();
        for (let xi = 0; xi < GRID_X; xi++) {
          const z = (surface[yi][xi] - minZ) / rangeZ;
          const [sx, sy] = isoRot(xi, yi, z * 6);
          if (xi === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        }
        ctx.strokeStyle = `rgba(0,204,51,${baseAlpha})`;
        ctx.lineWidth = 0.75;
        ctx.stroke();
      }

      // Vertical lines (along Y axis for each X column)
      for (let xi = 0; xi < GRID_X; xi++) {
        const t = xi / (GRID_X - 1);
        const baseAlpha = 0.2 + t * 0.25;

        ctx.beginPath();
        for (let yi = 0; yi < GRID_Y; yi++) {
          const z = (surface[yi][xi] - minZ) / rangeZ;
          const [sx, sy] = isoRot(xi, yi, z * 6);
          if (yi === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        }
        ctx.strokeStyle = `rgba(0,255,65,${baseAlpha})`;
        ctx.lineWidth = 0.5;
        ctx.stroke();
      }

      // Highlight top ridge (ATM ~ center X)
      const itmX = Math.round(GRID_X * 0.35); // S=0.65, near the ATM
      ctx.beginPath();
      for (let yi = 0; yi < GRID_Y; yi++) {
        const z = (surface[yi][itmX] - minZ) / rangeZ;
        const [sx, sy] = isoRot(itmX, yi, z * 6);
        if (yi === 0) ctx.moveTo(sx, sy);
        else ctx.lineTo(sx, sy);
      }
      ctx.strokeStyle = 'rgba(0,255,65,0.9)';
      ctx.lineWidth = 1.5;
      ctx.shadowColor = '#00FF41';
      ctx.shadowBlur = 4;
      ctx.stroke();
      ctx.shadowBlur = 0;

      // Axis labels
      ctx.font = '7px JetBrains Mono, monospace';
      ctx.fillStyle = 'rgba(0,255,65,0.5)';
      ctx.textAlign = 'center';

      // X axis label (Strike Price)
      const [xlx, xly] = isoRot(GRID_X / 2, GRID_Y - 0.5, -0.5);
      ctx.fillText('STRIKE PRICE', xlx, xly + 8);

      // Y axis label (Time to Exp)
      const [ytx, yty] = isoRot(-0.5, GRID_Y / 2, -0.5);
      ctx.fillText('TIME', ytx - 8, yty);

      // Z axis label (Impl Vol)
      const [ztx, zty] = isoRot(itmX, 0, 7.5);
      ctx.fillStyle = 'rgba(0,255,65,0.7)';
      ctx.fillText('IMPL VOL', ztx, zty - 4);

      // Title
      ctx.fillStyle = 'rgba(0,255,65,0.6)';
      ctx.font = '7px JetBrains Mono, monospace';
      ctx.textAlign = 'left';
      ctx.fillText('BLACK-SCHOLES 3D SURFACE  σ=0.8', 4, 10);
    }

    let lastTime = 0;
    const RPM = 1; // 1 rotation per minute
    const RAD_PER_MS = (RPM * 2 * Math.PI) / 60000;

    function tick(now: number) {
      const dt = lastTime === 0 ? 0 : now - lastTime;
      lastTime = now;
      angleRef.current += dt * RAD_PER_MS;
      draw(angleRef.current);
      rafRef.current = requestAnimationFrame(tick);
    }

    rafRef.current = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafRef.current);
    };
  }, [width, height]);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg overflow-hidden" style={{ width, height }}>
      <canvas ref={canvasRef} style={{ width, height, display: 'block' }} />
    </div>
  );
}
