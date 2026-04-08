'use client';
import { useEffect, useRef } from 'react';
import type { ExecutionLog } from '@/hooks/useGengarWS';

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  life: number;
  maxLife: number;
  color: string;
  size: number;
  type: 'signal' | 'noise' | 'winner' | 'loser';
}

interface Props {
  execLogs: ExecutionLog[];
}

// Matrix green palette — zero cyan, zero yellow
const COLORS = {
  signal: '#00CC33',               // matrix mid-green
  noise:  'rgba(0,255,65,0.2)',    // dim ambient
  winner: '#00FF88',               // matrix highlight
  loser:  '#FF0040',               // danger red (losses only)
} as const;

export default function SignalParticles({ execLogs }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const particlesRef = useRef<Particle[]>([]);
  const rafRef = useRef<number>(0);
  const mouseRef = useRef({ x: -9999, y: -9999 });
  const lastLogIdRef = useRef<number>(-1);

  // Watch execLogs for new entries and spawn bursts
  useEffect(() => {
    if (execLogs.length === 0) return;
    const last = execLogs[execLogs.length - 1];
    if (last.id === lastLogIdRef.current) return;
    lastLogIdRef.current = last.id;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const W = canvas.width;
    const H = canvas.height;
    const cx = W / 2 + (Math.random() - 0.5) * W * 0.4;
    const cy = H / 2 + (Math.random() - 0.5) * H * 0.4;

    const action = (last.action_type ?? '').toUpperCase();
    let type: Particle['type'] = 'noise';
    let count = 5;

    if (action.includes('WIN')) {
      type = 'winner';
      count = 20;
    } else if (action.includes('LOSS')) {
      type = 'loser';
      count = 15;
    } else if (action.includes('SIGNAL') || action.includes('COPY') || action.includes('AUTO_BTC')) {
      type = 'signal';
      count = 10;
    }

    const burst: Particle[] = [];
    for (let i = 0; i < count; i++) {
      const angle = (Math.PI * 2 * i) / count + Math.random() * 0.5;
      const speed = 0.5 + Math.random() * 2.5;
      const life = 60 + Math.floor(Math.random() * 60);
      burst.push({
        x: cx,
        y: cy,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 0.5,
        life,
        maxLife: life,
        color: COLORS[type],
        size: 1 + Math.random() * 2.5,
        type,
      });
    }
    particlesRef.current = [...particlesRef.current, ...burst].slice(-200);
  }, [execLogs]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    // Seed ambient particles
    const W = canvas.offsetWidth || 400;
    const H = canvas.offsetHeight || 300;
    canvas.width = W;
    canvas.height = H;

    const ro = new ResizeObserver(() => {
      const newW = canvas.offsetWidth;
      const newH = canvas.offsetHeight;
      if (newW > 0 && newH > 0) {
        canvas.width = newW;
        canvas.height = newH;
      }
    });
    ro.observe(canvas);

    const ambient: Particle[] = [];
    for (let i = 0; i < 80; i++) {
      const type: Particle['type'] = Math.random() < 0.7 ? 'noise' : 'signal';
      const life = 120 + Math.floor(Math.random() * 180);
      ambient.push({
        x: Math.random() * W,
        y: Math.random() * H,
        vx: (Math.random() - 0.5) * 0.4,
        vy: (Math.random() - 0.5) * 0.4,
        life,
        maxLife: life,
        color: COLORS[type],
        size: 0.5 + Math.random() * 1.5,
        type,
      });
    }
    particlesRef.current = ambient;

    const onMouseMove = (e: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      mouseRef.current = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    };
    canvas.addEventListener('mousemove', onMouseMove, { passive: true });

    const TARGET_FPS = 60;
    const FRAME_MS = 1000 / TARGET_FPS;
    let lastFrame = 0;

    function draw(now: number) {
      rafRef.current = requestAnimationFrame(draw);
      if (now - lastFrame < FRAME_MS) return;
      lastFrame = now;

      const cW = canvas.width;
      const cH = canvas.height;

      // Background fade: rgba(0,0,0,0.1) per frame
      ctx.fillStyle = 'rgba(0,0,0,0.10)';
      ctx.fillRect(0, 0, cW, cH);

      const centerX = cW / 2;
      const centerY = cH / 2;
      const { x: mx, y: my } = mouseRef.current;
      const surviving: Particle[] = [];

      for (const p of particlesRef.current) {
        if (p.life <= 0) continue;

        // Drift toward center
        const dxC = centerX - p.x;
        const dyC = centerY - p.y;
        const distC = Math.sqrt(dxC * dxC + dyC * dyC) || 1;
        p.vx += (dxC / distC) * 0.015;
        p.vy += (dyC / distC) * 0.015;

        // Repel from mouse
        const dxM = p.x - mx;
        const dyM = p.y - my;
        const distM = Math.sqrt(dxM * dxM + dyM * dyM) || 1;
        if (distM < 80) {
          const force = (80 - distM) / 80 * 1.5;
          p.vx += (dxM / distM) * force;
          p.vy += (dyM / distM) * force;
        }

        // Dampen velocity
        p.vx *= 0.98;
        p.vy *= 0.98;

        p.x += p.vx;
        p.y += p.vy;

        // Wrap around edges for ambient, fade for burst
        if (p.type === 'noise' || p.type === 'signal') {
          if (p.x < 0) p.x = cW;
          if (p.x > cW) p.x = 0;
          if (p.y < 0) p.y = cH;
          if (p.y > cH) p.y = 0;
          p.life = p.maxLife; // immortal ambient particles
        } else {
          p.life--;
        }

        const alpha = (p.life / p.maxLife);
        ctx.save();
        ctx.globalAlpha = alpha * 0.8;

        // Head particle of trails gets highlight color
        const isHead = p.type === 'winner' || p.type === 'signal';
        const drawColor = isHead ? '#00FF88' : p.color;

        // Particle glow — matrix primary
        ctx.shadowColor = '#00FF41';
        ctx.shadowBlur = isHead ? 6 : 2;
        ctx.fillStyle = drawColor;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        surviving.push(p);
      }

      particlesRef.current = surviving;
    }

    rafRef.current = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(rafRef.current);
      canvas.removeEventListener('mousemove', onMouseMove);
      ro.disconnect();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: '100%' }}
      aria-hidden="true"
    />
  );
}
