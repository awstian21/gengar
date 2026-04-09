'use client';

import { useEffect, useRef, useCallback } from 'react';

interface Position {
  token_id: string;
  title: string;
  size_usdc: number;
  entry_price: number;
  curPrice?: number;
  pnl?: number;
}

interface Props {
  positions: Record<string, Position>;
  mouseX?: number;
  mouseY?: number;
}

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  color: string;
  life: number;
  alpha: number;
  maxLife: number;
}

const GRAVITY = 0.08;
const FRICTION = 0.99;
const BOUNCE_DAMPING = 0.6;
const REPEL_RADIUS = 80;
const MAX_VELOCITY = 6;

function getPositionColor(pnl: number | undefined): string {
  if (pnl === undefined || pnl === null) return '#00CC33';
  if (pnl > 0) return '#00FF41';
  if (pnl < 0) return '#6B001E';
  return '#00CC33';
}

function randomBetween(a: number, b: number): number {
  return a + Math.random() * (b - a);
}

function spawnParticle(canvasWidth: number, positionKeys: string[], positionValues: Position[]): Particle {
  let color = '#00CC33';

  if (positionValues.length > 0) {
    const idx = Math.floor(Math.random() * positionValues.length);
    color = getPositionColor(positionValues[idx]?.pnl);
  }

  const maxLife = randomBetween(180, 360);

  return {
    x: randomBetween(0, canvasWidth),
    y: randomBetween(-20, 0),
    vx: randomBetween(-1, 1),
    vy: randomBetween(0.5, 2),
    radius: randomBetween(1.5, 3),
    color,
    life: 1,
    alpha: 1,
    maxLife,
  };
}

export default function GravityParticles({ positions, mouseX, mouseY }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const particlesRef = useRef<Particle[]>([]);
  const animFrameRef = useRef<number>(0);
  const mouseRef = useRef<{ x: number | undefined; y: number | undefined }>({ x: undefined, y: undefined });
  const dimensionsRef = useRef<{ width: number; height: number }>({ width: 0, height: 0 });
  const positionsRef = useRef(positions);

  // Keep latest positions accessible inside rAF without closure staleness
  positionsRef.current = positions;

  // Update mouse ref from props
  mouseRef.current = { x: mouseX, y: mouseY };

  const openCount = Object.keys(positions).length;

  const targetParticleCount = Math.min(200, Math.max(20, openCount * 15));

  const initParticles = useCallback((width: number, height: number) => {
    const pos = positionsRef.current;
    const keys = Object.keys(pos);
    const vals = Object.values(pos);
    const count = Math.min(200, Math.max(20, keys.length * 15));

    const particles: Particle[] = [];
    for (let i = 0; i < count; i++) {
      const p = spawnParticle(width, keys, vals);
      // Scatter initial y so they don't all start at top
      p.y = randomBetween(-height * 0.5, height * 0.9);
      p.life = randomBetween(0.3, 1);
      particles.push(p);
    }
    particlesRef.current = particles;
  }, []);

  // ResizeObserver
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const container = canvas.parentElement;
    if (!container) return;

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        canvas.width = Math.floor(width);
        canvas.height = Math.floor(height);
        dimensionsRef.current = { width: canvas.width, height: canvas.height };
        if (particlesRef.current.length === 0) {
          initParticles(canvas.width, canvas.height);
        }
      }
    });

    observer.observe(container);
    return () => observer.disconnect();
  }, [initParticles]);

  // Respawn when positions change (trade count changes)
  useEffect(() => {
    const { width, height } = dimensionsRef.current;
    if (width > 0 && height > 0) {
      initParticles(width, height);
    }
  }, [openCount, initParticles]);

  // Animation loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    let running = true;

    const tick = () => {
      if (!running) return;

      const ctx = canvas.getContext('2d');
      if (!ctx) {
        animFrameRef.current = requestAnimationFrame(tick);
        return;
      }

      const { width, height } = canvas;
      if (width === 0 || height === 0) {
        animFrameRef.current = requestAnimationFrame(tick);
        return;
      }

      // Trail effect instead of full clear
      ctx.fillStyle = 'rgba(0,0,0,0.15)';
      ctx.fillRect(0, 0, width, height);

      // Faint horizontal grid lines
      ctx.save();
      ctx.strokeStyle = `rgba(0,255,65,0.04)`;
      ctx.lineWidth = 1;
      const gridStep = Math.floor(height / 8);
      for (let gy = gridStep; gy < height; gy += gridStep) {
        ctx.beginPath();
        ctx.moveTo(0, gy);
        ctx.lineTo(width, gy);
        ctx.stroke();
      }
      ctx.restore();

      const pos = positionsRef.current;
      const keys = Object.keys(pos);
      const vals = Object.values(pos);
      const target = Math.min(200, Math.max(20, keys.length * 15));
      const particles = particlesRef.current;
      const mx = mouseRef.current.x;
      const my = mouseRef.current.y;

      // Adjust particle count toward target
      while (particles.length < target) {
        particles.push(spawnParticle(width, keys, vals));
      }
      if (particles.length > target) {
        particles.splice(target);
      }

      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];

        // Gravity
        p.vy += GRAVITY;

        // Mouse repulsion
        if (mx !== undefined && my !== undefined) {
          const dx = p.x - mx;
          const dy = p.y - my;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < REPEL_RADIUS && dist > 0.5) {
            const force = (REPEL_RADIUS - dist) / (dist * dist + 1);
            p.vx += (dx / dist) * force * 8;
            p.vy += (dy / dist) * force * 8;
          }
        }

        // Velocity cap
        const speed = Math.sqrt(p.vx * p.vx + p.vy * p.vy);
        if (speed > MAX_VELOCITY) {
          p.vx = (p.vx / speed) * MAX_VELOCITY;
          p.vy = (p.vy / speed) * MAX_VELOCITY;
        }

        // Friction
        p.vx *= FRICTION;
        p.vy *= FRICTION;

        // Move
        p.x += p.vx;
        p.y += p.vy;

        // Bounce off bottom
        if (p.y + p.radius >= height) {
          p.y = height - p.radius;
          p.vy = -Math.abs(p.vy) * BOUNCE_DAMPING;
          p.vx *= FRICTION;
        }

        // Wrap horizontal edges
        if (p.x < -p.radius) p.x = width + p.radius;
        if (p.x > width + p.radius) p.x = -p.radius;

        // Life decay — slower when bouncing near bottom, faster otherwise
        p.life -= 1 / p.maxLife;
        p.alpha = Math.max(0, p.life);

        // Respawn dead particles
        if (p.life <= 0) {
          const np = spawnParticle(width, keys, vals);
          particles[i] = np;
          continue;
        }

        // Draw particle
        ctx.save();
        ctx.globalAlpha = p.alpha * 0.85;
        ctx.fillStyle = p.color;
        ctx.shadowColor = p.color;
        ctx.shadowBlur = p.radius * 2;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }

      animFrameRef.current = requestAnimationFrame(tick);
    };

    animFrameRef.current = requestAnimationFrame(tick);

    return () => {
      running = false;
      cancelAnimationFrame(animFrameRef.current);
    };
  }, []);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">[◈]</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">FIELD DYNAMICS</span>
        <span className="ml-auto text-3xs font-mono text-terminal-muted">{openCount} vectors</span>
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
