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
  // orbit
  angle: number;
  orbitR: number;
  orbitSpeed: number;
  orbitX: number;
  orbitY: number;
  useOrbit: boolean;
}

interface Props {
  execLogs: ExecutionLog[];
  playing?: boolean;
}

const COLORS = {
  signal: '#00CC33',
  noise:  'rgba(0,255,65,0.25)',
  winner: '#00FF88',
  loser:  '#FF0040',
} as const;

export default function SignalParticles({ execLogs, playing = false }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const particlesRef = useRef<Particle[]>([]);
  const rafRef = useRef<number>(0);
  const mouseRef = useRef({ x: -9999, y: -9999, active: false });
  const lastLogIdRef = useRef<number>(-1);
  const playingRef = useRef(playing);
  const timeRef = useRef(0);

  // Keep playingRef in sync
  useEffect(() => { playingRef.current = playing; }, [playing]);

  // New signals → burst
  useEffect(() => {
    if (execLogs.length === 0) return;
    const last = execLogs[execLogs.length - 1];
    if (last.id === lastLogIdRef.current) return;
    lastLogIdRef.current = last.id;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const W = canvas.width;
    const H = canvas.height;
    const cx = W / 2 + (Math.random() - 0.5) * W * 0.35;
    const cy = H / 2 + (Math.random() - 0.5) * H * 0.35;

    const action = (last.action_type ?? '').toUpperCase();
    let type: Particle['type'] = 'noise';
    let count = 6;

    if (action.includes('WIN'))  { type = 'winner'; count = 25; }
    else if (action.includes('LOSS')) { type = 'loser'; count = 18; }
    else if (action.includes('SIGNAL') || action.includes('COPY') || action.includes('AUTO_BTC')) {
      type = 'signal'; count = 12;
    }

    const burst: Particle[] = [];
    for (let i = 0; i < count; i++) {
      const angle = (Math.PI * 2 * i) / count + Math.random() * 0.5;
      const speed = 0.8 + Math.random() * 3;
      const life = 70 + Math.floor(Math.random() * 80);
      burst.push({
        x: cx, y: cy,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed - 0.6,
        life, maxLife: life,
        color: COLORS[type], size: 1.2 + Math.random() * 2.5, type,
        angle: 0, orbitR: 0, orbitSpeed: 0, orbitX: 0, orbitY: 0, useOrbit: false,
      });
    }
    particlesRef.current = [...particlesRef.current, ...burst].slice(-250);
  }, [execLogs]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const resize = () => {
      const W = canvas.offsetWidth || 400;
      const H = canvas.offsetHeight || 300;
      canvas.width = W;
      canvas.height = H;
    };
    resize();

    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    // Seed particles with orbit behavior
    const spawnAmbient = (W: number, H: number, count: number): Particle[] => {
      const pts: Particle[] = [];
      const cx = W / 2;
      const cy = H / 2;
      for (let i = 0; i < count; i++) {
        const type: Particle['type'] = Math.random() < 0.65 ? 'noise' : 'signal';
        const useOrbit = Math.random() < 0.6;
        const orbitR = 20 + Math.random() * Math.min(W, H) * 0.38;
        const angle = Math.random() * Math.PI * 2;
        const orbitX = cx + (Math.random() - 0.5) * W * 0.3;
        const orbitY = cy + (Math.random() - 0.5) * H * 0.3;
        const life = 200 + Math.floor(Math.random() * 300);
        pts.push({
          x: useOrbit ? orbitX + Math.cos(angle) * orbitR : Math.random() * W,
          y: useOrbit ? orbitY + Math.sin(angle) * orbitR : Math.random() * H,
          vx: (Math.random() - 0.5) * 0.5,
          vy: (Math.random() - 0.5) * 0.5,
          life, maxLife: life,
          color: COLORS[type], size: 0.6 + Math.random() * 1.8, type,
          angle,
          orbitR,
          orbitSpeed: (0.002 + Math.random() * 0.008) * (Math.random() < 0.5 ? 1 : -1),
          orbitX, orbitY,
          useOrbit,
        });
      }
      return pts;
    };

    particlesRef.current = spawnAmbient(canvas.width, canvas.height, 90);

    // Mouse
    const onMouseMove = (e: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      mouseRef.current = { x: e.clientX - rect.left, y: e.clientY - rect.top, active: true };
    };
    const onMouseLeave = () => { mouseRef.current.active = false; };
    canvas.addEventListener('mousemove', onMouseMove, { passive: true });
    canvas.addEventListener('mouseleave', onMouseLeave);

    const TARGET_FPS = 60;
    const FRAME_MS = 1000 / TARGET_FPS;
    let lastFrame = 0;

    function draw(now: number) {
      rafRef.current = requestAnimationFrame(draw);
      if (now - lastFrame < FRAME_MS) return;
      lastFrame = now;
      timeRef.current += 0.016;
      const t = timeRef.current;

      const cW = canvas.width;
      const cH = canvas.height;
      const isPlaying = playingRef.current;

      // Fade background — lighter when music playing for more trail
      ctx.fillStyle = isPlaying ? 'rgba(0,0,0,0.07)' : 'rgba(0,0,0,0.12)';
      ctx.fillRect(0, 0, cW, cH);

      const centerX = cW / 2;
      const centerY = cH / 2;
      const { x: mx, y: my, active: mouseActive } = mouseRef.current;

      // Music pulse: expand orbit radii
      const musicScale = isPlaying ? 1 + 0.3 * Math.sin(t * 3.5) : 1;
      const speedMult = isPlaying ? 1.8 : 1.0;

      const surviving: Particle[] = [];

      for (const p of particlesRef.current) {
        if (p.life <= 0) continue;

        if (p.useOrbit && (p.type === 'noise' || p.type === 'signal')) {
          // Orbit motion — always active
          p.angle += p.orbitSpeed * speedMult;
          const r = p.orbitR * musicScale;
          p.x = p.orbitX + Math.cos(p.angle) * r;
          p.y = p.orbitY + Math.sin(p.angle) * r;
          // Drift orbit center slowly
          p.orbitX += Math.sin(t * 0.1 + p.angle) * 0.08;
          p.orbitY += Math.cos(t * 0.13 + p.angle) * 0.08;
          // Keep orbit center in bounds
          p.orbitX = Math.max(r, Math.min(cW - r, p.orbitX));
          p.orbitY = Math.max(r, Math.min(cH - r, p.orbitY));
        } else if (p.type === 'noise' || p.type === 'signal') {
          // Drift + center pull
          const dxC = centerX - p.x;
          const dyC = centerY - p.y;
          const distC = Math.sqrt(dxC * dxC + dyC * dyC) || 1;
          p.vx += (dxC / distC) * 0.012 * speedMult;
          p.vy += (dyC / distC) * 0.012 * speedMult;
          p.vx *= 0.97;
          p.vy *= 0.97;
          p.x += p.vx;
          p.y += p.vy;
          if (p.x < 0) p.x = cW;
          if (p.x > cW) p.x = 0;
          if (p.y < 0) p.y = cH;
          if (p.y > cH) p.y = 0;
        } else {
          // Burst particle physics
          const dxC = centerX - p.x;
          const dyC = centerY - p.y;
          const distC = Math.sqrt(dxC * dxC + dyC * dyC) || 1;
          p.vx += (dxC / distC) * 0.02;
          p.vy += (dyC / distC) * 0.02;
          p.vx *= 0.97;
          p.vy *= 0.97;
          p.x += p.vx;
          p.y += p.vy;
          p.life--;
        }

        // Mouse repulsion (when mouse is over or always-on with distance)
        const dxM = p.x - mx;
        const dyM = p.y - my;
        const distM = Math.sqrt(dxM * dxM + dyM * dyM) || 1;
        const repelRadius = mouseActive ? 90 : 40;
        if (distM < repelRadius) {
          const force = ((repelRadius - distM) / repelRadius) * (mouseActive ? 2.0 : 0.5);
          p.vx += (dxM / distM) * force;
          p.vy += (dyM / distM) * force;
        }

        // Ambient particles are immortal
        if (p.type === 'noise' || p.type === 'signal') {
          p.life = p.maxLife;
        }

        const alpha = p.type === 'noise' || p.type === 'signal'
          ? (isPlaying ? 0.6 + 0.4 * Math.sin(t * 4 + p.angle) : 0.4)
          : (p.life / p.maxLife) * 0.9;

        ctx.save();
        ctx.globalAlpha = Math.max(0, alpha);
        const isHead = p.type === 'winner' || p.type === 'signal';
        ctx.shadowColor = p.type === 'loser' ? '#FF0040' : '#00FF41';
        ctx.shadowBlur = isHead ? (isPlaying ? 10 : 6) : (isPlaying ? 5 : 2);
        ctx.fillStyle = p.type === 'loser' ? '#FF4444' : (isHead ? '#00FF88' : p.color);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size * (isPlaying ? 1.15 : 1), 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        surviving.push(p);
      }

      // Replenish ambient if too few
      if (surviving.filter(p => p.type === 'noise' || p.type === 'signal').length < 60) {
        surviving.push(...spawnAmbient(cW, cH, 10));
      }

      particlesRef.current = surviving;
    }

    rafRef.current = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(rafRef.current);
      canvas.removeEventListener('mousemove', onMouseMove);
      canvas.removeEventListener('mouseleave', onMouseLeave);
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
