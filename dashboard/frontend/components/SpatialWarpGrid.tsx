'use client';
import { useEffect, useRef, useState, useCallback } from 'react';

interface Props {
  volatilityFactor?: number; // 0-1
}

interface Ripple {
  x: number;
  y: number;
  startTime: number;
}

const COLS = 30;
const ROWS = 20;
const DISTORT_RADIUS = 200;
const MAX_PULL = 30;
const RIPPLE_DURATION = 1200; // ms
const MAX_RIPPLES = 5;

export default function SpatialWarpGrid({ volatilityFactor = 0.3 }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const mouseRef = useRef({ x: -9999, y: -9999 });
  const ripplesRef = useRef<Ripple[]>([]);
  const rafRef = useRef<number>(0);
  const lastFrameRef = useRef(0);
  const [pathData, setPathData] = useState<string>('');
  const [nearPathData, setNearPathData] = useState<string>('');
  const [rippleElements, setRippleElements] = useState<Ripple[]>([]);

  const buildGrid = useCallback((
    W: number,
    H: number,
    mx: number,
    my: number,
    vf: number,
    now: number
  ): { base: string; near: string } => {
    const cellW = W / COLS;
    const cellH = H / ROWS;
    const maxPull = MAX_PULL * vf;

    // Build displaced vertices
    const vertices: Array<{ x: number; y: number; distToMouse: number }> = [];

    for (let row = 0; row <= ROWS; row++) {
      for (let col = 0; col <= COLS; col++) {
        let baseX = col * cellW;
        let baseY = row * cellH;

        // Mouse pull distortion — attract toward cursor within radius
        const dxM = baseX - mx;
        const dyM = baseY - my;
        const distM = Math.sqrt(dxM * dxM + dyM * dyM);

        if (distM < DISTORT_RADIUS && distM > 0) {
          const pullStrength = (1 - distM / DISTORT_RADIUS) * maxPull;
          // Pull toward mouse (negative direction toward mouse)
          baseX -= (dxM / distM) * pullStrength;
          baseY -= (dyM / distM) * pullStrength;
        }

        // Ripple distortion — emanates from click point
        for (const ripple of ripplesRef.current) {
          const age = now - ripple.startTime;
          if (age > RIPPLE_DURATION) continue;

          const progress = age / RIPPLE_DURATION;
          const waveRadius = progress * 400; // expands outward
          const dxR = baseX - ripple.x;
          const dyR = baseY - ripple.y;
          const distR = Math.sqrt(dxR * dxR + dyR * dyR);

          const waveBandWidth = 60;
          const distFromWave = Math.abs(distR - waveRadius);
          if (distFromWave < waveBandWidth && distR > 0) {
            const waveStrength = (1 - distFromWave / waveBandWidth)
              * (1 - progress)  // fades out
              * 12 * vf;
            // Push outward from ripple center
            baseX += (dxR / distR) * waveStrength * Math.sin(progress * Math.PI);
            baseY += (dyR / distR) * waveStrength * Math.sin(progress * Math.PI);
          }
        }

        // Distance to mouse for color bucketing
        const dx2 = baseX - mx;
        const dy2 = baseY - my;
        const distToMouse = Math.sqrt(dx2 * dx2 + dy2 * dy2);

        vertices.push({ x: baseX, y: baseY, distToMouse });
      }
    }

    const getV = (col: number, row: number) => vertices[row * (COLS + 1) + col];

    const baseParts: string[] = [];
    const nearParts: string[] = [];

    // Horizontal lines
    for (let row = 0; row <= ROWS; row++) {
      let d = '';
      let isNear = false;
      for (let col = 0; col <= COLS; col++) {
        const v = getV(col, row);
        if (v.distToMouse < DISTORT_RADIUS) isNear = true;
        if (col === 0) {
          d += `M ${v.x.toFixed(1)} ${v.y.toFixed(1)}`;
        } else {
          const prev = getV(col - 1, row);
          const cpx = ((prev.x + v.x) / 2).toFixed(1);
          const cpy = ((prev.y + v.y) / 2).toFixed(1);
          d += ` Q ${cpx} ${cpy} ${v.x.toFixed(1)} ${v.y.toFixed(1)}`;
        }
      }
      if (isNear) nearParts.push(d);
      else baseParts.push(d);
    }

    // Vertical lines
    for (let col = 0; col <= COLS; col++) {
      let d = '';
      let isNear = false;
      for (let row = 0; row <= ROWS; row++) {
        const v = getV(col, row);
        if (v.distToMouse < DISTORT_RADIUS) isNear = true;
        if (row === 0) {
          d += `M ${v.x.toFixed(1)} ${v.y.toFixed(1)}`;
        } else {
          const prev = getV(col, row - 1);
          const cpx = ((prev.x + v.x) / 2).toFixed(1);
          const cpy = ((prev.y + v.y) / 2).toFixed(1);
          d += ` Q ${cpx} ${cpy} ${v.x.toFixed(1)} ${v.y.toFixed(1)}`;
        }
      }
      if (isNear) nearParts.push(d);
      else baseParts.push(d);
    }

    return { base: baseParts.join(' '), near: nearParts.join(' ') };
  }, []);

  useEffect(() => {
    const TARGET_FPS = 30;
    const FRAME_MS = 1000 / TARGET_FPS;

    const onMouseMove = (e: MouseEvent) => {
      mouseRef.current = { x: e.clientX, y: e.clientY };
    };

    const onClick = (e: MouseEvent) => {
      const now = performance.now();
      const newRipple: Ripple = { x: e.clientX, y: e.clientY, startTime: now };
      // Clean up old ripples and add new one
      ripplesRef.current = [
        ...ripplesRef.current
          .filter(r => now - r.startTime < RIPPLE_DURATION)
          .slice(-MAX_RIPPLES + 1),
        newRipple,
      ];
      // Sync to state for SVG rendering
      setRippleElements([...ripplesRef.current]);
    };

    window.addEventListener('mousemove', onMouseMove, { passive: true });
    window.addEventListener('click', onClick, { passive: true });

    function tick(now: number) {
      rafRef.current = requestAnimationFrame(tick);
      if (now - lastFrameRef.current < FRAME_MS) return;
      lastFrameRef.current = now;

      const W = window.innerWidth;
      const H = window.innerHeight;
      const { x: mx, y: my } = mouseRef.current;

      // Prune expired ripples
      ripplesRef.current = ripplesRef.current.filter(r => now - r.startTime < RIPPLE_DURATION);

      const { base, near } = buildGrid(W, H, mx, my, volatilityFactor, now);
      setPathData(base);
      setNearPathData(near);

      // Update ripple state every few frames to drive circle animations
      if (ripplesRef.current.length > 0) {
        setRippleElements([...ripplesRef.current]);
      }
    }

    rafRef.current = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafRef.current);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('click', onClick);
    };
  }, [volatilityFactor, buildGrid]);

  const W = typeof window !== 'undefined' ? window.innerWidth : 1280;
  const H = typeof window !== 'undefined' ? window.innerHeight : 800;
  const now = typeof performance !== 'undefined' ? performance.now() : 0;

  return (
    <svg
      ref={svgRef}
      className="spatial-warp-grid"
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {/* Base grid lines — dim matrix green */}
      <path
        d={pathData}
        fill="none"
        stroke="rgba(0,255,65,0.06)"
        strokeWidth="0.5"
      />
      {/* Near-mouse displaced lines — brighter */}
      <path
        d={nearPathData}
        fill="none"
        stroke="rgba(0,255,65,0.22)"
        strokeWidth="0.75"
        style={{ filter: 'drop-shadow(0 0 2px rgba(0,255,65,0.4))' }}
      />
      {/* Click ripple circles */}
      {rippleElements.map((ripple, i) => {
        const age = now - ripple.startTime;
        if (age > RIPPLE_DURATION) return null;
        const progress = age / RIPPLE_DURATION;
        const r = progress * 400;
        const opacity = (1 - progress) * 0.5 * (1 - progress);
        return (
          <circle
            key={`${i}-${ripple.startTime}`}
            cx={ripple.x}
            cy={ripple.y}
            r={r}
            fill="none"
            stroke={`rgba(0,255,65,${opacity})`}
            strokeWidth={1.5 * (1 - progress)}
          />
        );
      })}
    </svg>
  );
}
