'use client';

import { useEffect, useRef, useCallback } from 'react';

interface LogEntry {
  id: number;
  action_type: string;
  message: string;
  market_name?: string;
  pnl_usdc?: number;
  severity: string;
  timestamp: string;
}

interface Props {
  logs: LogEntry[];
}

type BeamPhase = 'shooting' | 'floating';

interface Beam {
  id: number;
  x: number;
  y: number;
  speed: number;
  color: string;
  label: string;
  ttl: number;
  phase: BeamPhase;
  vy: number;
  alpha: number;
  floatY: number;
  floatText: string;
}

const MAX_BEAMS = 12;
const SHOOT_FRAMES = 60;
const TRAIL_LENGTH = 180;
const BULLET_RADIUS = 4;
const IDLE_INTERVAL_MS = 5000;

function getColor(action_type: string): string {
  const a = action_type.toUpperCase();
  if (a.includes('WIN')) return '#00FF88';
  if (a.includes('LOSS')) return '#C0184A';
  if (a.includes('COPY')) return '#00FF41';
  if (a.includes('ALERT')) return '#00CC33';
  return '#1a3a1a';
}

function truncate(s: string, n: number): string {
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

let beamIdCounter = 1;

export function LaserLog({ logs }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const beamsRef = useRef<Beam[]>([]);
  const rafRef = useRef<number>(0);
  const lastLogIdRef = useRef<number>(-1);
  const lastActivityRef = useRef<number>(Date.now());
  const sizeRef = useRef<{ w: number; h: number }>({ w: 300, h: 150 });

  // Spawn a new beam at a random Y position
  const spawnBeam = useCallback((entry: LogEntry | null) => {
    const { h } = sizeRef.current;
    const y = h * (0.1 + Math.random() * 0.8);

    let color = '#0a1a0a';
    let label = 'IDLE';
    let floatText = '...';

    if (entry) {
      color = getColor(entry.action_type);
      label = truncate(entry.action_type, 8);
      const msg = entry.market_name
        ? `[${entry.market_name}] ${entry.message}`
        : entry.message;
      floatText = truncate(msg, 40);
      lastActivityRef.current = Date.now();
    }

    const beam: Beam = {
      id: beamIdCounter++,
      x: 0,
      y,
      speed: sizeRef.current.w / SHOOT_FRAMES,
      color,
      label,
      ttl: SHOOT_FRAMES,
      phase: 'shooting',
      vy: -0.4 - Math.random() * 0.3,
      alpha: 1,
      floatY: y,
      floatText,
    };

    const beams = beamsRef.current;
    if (beams.length >= MAX_BEAMS) {
      beams.shift();
    }
    beams.push(beam);
  }, []);

  // Canvas draw loop
  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const { w, h } = sizeRef.current;

    // Phosphor / motion blur effect
    ctx.fillStyle = 'rgba(0,0,0,0.2)';
    ctx.fillRect(0, 0, w, h);

    const beams = beamsRef.current;
    const toRemove: number[] = [];

    for (let i = 0; i < beams.length; i++) {
      const b = beams[i];

      if (b.phase === 'shooting') {
        const progress = 1 - b.ttl / SHOOT_FRAMES; // 0→1
        const headX = progress * w;

        // Subtle scan line at beam Y
        ctx.fillStyle = `${b.color}08`;
        ctx.fillRect(0, b.y - 1, w, 2);

        // Trail gradient
        const trailStart = Math.max(0, headX - TRAIL_LENGTH);
        const grad = ctx.createLinearGradient(trailStart, b.y, headX, b.y);
        grad.addColorStop(0, `${b.color}00`);
        grad.addColorStop(1, `${b.color}99`);

        ctx.beginPath();
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1.5;
        ctx.shadowColor = b.color;
        ctx.shadowBlur = 4;
        ctx.moveTo(trailStart, b.y);
        ctx.lineTo(headX, b.y);
        ctx.stroke();
        ctx.shadowBlur = 0;

        // Bullet glow (outer)
        const bulletGrad = ctx.createRadialGradient(
          headX, b.y, 0,
          headX, b.y, BULLET_RADIUS * 4
        );
        bulletGrad.addColorStop(0, `${b.color}cc`);
        bulletGrad.addColorStop(1, `${b.color}00`);
        ctx.beginPath();
        ctx.fillStyle = bulletGrad;
        ctx.arc(headX, b.y, BULLET_RADIUS * 4, 0, Math.PI * 2);
        ctx.fill();

        // Bullet core
        ctx.beginPath();
        ctx.fillStyle = b.color;
        ctx.shadowColor = b.color;
        ctx.shadowBlur = 8;
        ctx.arc(headX, b.y, BULLET_RADIUS, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;

        // Label at head
        if (b.label && b.color !== '#0a1a0a') {
          ctx.font = '9px monospace';
          ctx.fillStyle = b.color;
          ctx.shadowColor = b.color;
          ctx.shadowBlur = 4;
          const lx = Math.min(headX + 8, w - 60);
          ctx.fillText(b.label, lx, b.y - 6);
          ctx.shadowBlur = 0;
        }

        b.x = headX;
        b.ttl--;

        if (b.ttl <= 0) {
          b.phase = 'floating';
          b.floatY = b.y;
          b.alpha = 1;
        }
      } else {
        // Floating text phase
        b.floatY += b.vy;
        b.alpha -= 0.012;

        if (b.alpha <= 0) {
          toRemove.push(i);
          continue;
        }

        const alphaHex = Math.round(b.alpha * 255)
          .toString(16)
          .padStart(2, '0');

        ctx.font = '10px monospace';
        ctx.fillStyle = `${b.color}${alphaHex}`;
        ctx.shadowColor = b.color;
        ctx.shadowBlur = Math.round(b.alpha * 6);
        ctx.fillText(b.floatText, 8, b.floatY);
        ctx.shadowBlur = 0;
      }
    }

    // Remove dead beams (reverse order to preserve indices)
    for (let i = toRemove.length - 1; i >= 0; i--) {
      beams.splice(toRemove[i], 1);
    }

    rafRef.current = requestAnimationFrame(draw);
  }, []);

  // Idle beam spawner
  useEffect(() => {
    const interval = setInterval(() => {
      const sinceActivity = Date.now() - lastActivityRef.current;
      if (sinceActivity >= IDLE_INTERVAL_MS) {
        spawnBeam(null);
      }
    }, IDLE_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [spawnBeam]);

  // Detect new logs
  useEffect(() => {
    if (logs.length === 0) return;
    const latest = logs[logs.length - 1];
    if (latest.id !== lastLogIdRef.current) {
      // Find all new entries since last processed
      const lastIdx = logs.findIndex(l => l.id === lastLogIdRef.current);
      const newEntries = lastIdx === -1 ? [latest] : logs.slice(lastIdx + 1);
      newEntries.forEach(entry => spawnBeam(entry));
      lastLogIdRef.current = latest.id;
    }
  }, [logs, spawnBeam]);

  // ResizeObserver
  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;

    const observer = new ResizeObserver(entries => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        canvas.width = width;
        canvas.height = height;
        sizeRef.current = { w: width, h: height };
        // Update beam speeds to match new width
        beamsRef.current.forEach(b => {
          if (b.phase === 'shooting') {
            b.speed = width / SHOOT_FRAMES;
          }
        });
      }
    });

    observer.observe(container);
    // Initial size
    const rect = container.getBoundingClientRect();
    canvas.width = rect.width;
    canvas.height = rect.height;
    sizeRef.current = { w: rect.width, h: rect.height };

    return () => observer.disconnect();
  }, []);

  // Start/stop animation loop
  useEffect(() => {
    rafRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafRef.current);
  }, [draw]);

  return (
    <div className="flex flex-col terminal-border bg-terminal-bg h-full overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-matrix-mid">[/]</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
          SIGNAL TRACE
        </span>
        <span className="ml-auto text-3xs font-mono text-terminal-muted">
          {logs.length} events
        </span>
      </div>
      <div ref={containerRef} className="flex-1 relative min-h-0">
        <canvas
          ref={canvasRef}
          className="absolute inset-0 w-full h-full"
          style={{ display: 'block' }}
        />
      </div>
    </div>
  );
}
