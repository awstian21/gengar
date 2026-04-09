'use client';
import { useEffect, useRef } from 'react';

interface WinGlitchOverlayProps {
  active: boolean;       // trigger a WIN flash
  winCount?: number;     // intensity ∝ consecutive wins
}

export default function WinGlitchOverlay({ active, winCount = 1 }: WinGlitchOverlayProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef    = useRef<number>(0);
  const ttlRef    = useRef<number>(0);

  useEffect(() => {
    if (active) {
      ttlRef.current = 90; // ~3 seconds at 30fps
    }
  }, [active]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const resize = () => {
      canvas.width  = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener('resize', resize);

    const intensity = Math.min(3, winCount);

    function drawGlitch(W: number, H: number, progress: number) {
      // progress: 1→0 (fade out over TTL)
      ctx.clearRect(0, 0, W, H);

      // Vignette flash — bright green border pulse
      const alpha = progress * 0.6;
      const grad = ctx.createRadialGradient(W / 2, H / 2, H * 0.2, W / 2, H / 2, H * 0.9);
      grad.addColorStop(0, 'transparent');
      grad.addColorStop(1, `rgba(0,255,65,${alpha * 0.5})`);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);

      // Screen edge flash
      ctx.fillStyle = `rgba(0,255,65,${progress * 0.12})`;
      ctx.fillRect(0, 0, W, H);

      // Horizontal glitch slices (more with higher intensity + early in animation)
      const glitchIntensity = progress > 0.6 ? intensity : intensity * 0.5;
      const sliceCount = Math.floor(glitchIntensity * 4 * progress);
      for (let i = 0; i < sliceCount; i++) {
        const y = Math.random() * H;
        const h = 2 + Math.random() * 8 * glitchIntensity;
        const xOff = (Math.random() - 0.5) * 40 * glitchIntensity;
        // Capture and shift a horizontal slice
        if (y + h < H && Math.random() > 0.3) {
          const img = ctx.getImageData(0, y, W, h);
          ctx.putImageData(img, xOff, y);
        }
        ctx.fillStyle = `rgba(0,255,65,${Math.random() * 0.15 * progress})`;
        ctx.fillRect(0, y, W, h);
      }

      // RGB split effect — brief chromatic aberration
      if (progress > 0.5 && Math.random() > 0.6) {
        ctx.globalCompositeOperation = 'screen';
        ctx.fillStyle = `rgba(0,255,65,${progress * 0.08})`;
        ctx.fillRect(3, 0, W, H);
        ctx.fillStyle = `rgba(0,200,100,${progress * 0.05})`;
        ctx.fillRect(-3, 0, W, H);
        ctx.globalCompositeOperation = 'source-over';
      }

      // WIN text — large, centered, fades in/out
      if (progress > 0.3) {
        const textAlpha = Math.min(1, progress * 1.5);
        ctx.save();
        ctx.globalAlpha = textAlpha;
        ctx.font = `bold ${Math.floor(H * 0.18)}px "JetBrains Mono", monospace`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        // Shadow/glow
        ctx.shadowColor = '#00FF41';
        ctx.shadowBlur = 40;
        ctx.fillStyle = `rgba(0,255,65,${textAlpha})`;
        ctx.fillText('WIN', W / 2, H / 2);
        // Outline
        ctx.strokeStyle = `rgba(0,255,200,${textAlpha * 0.5})`;
        ctx.lineWidth = 2;
        ctx.strokeText('WIN', W / 2, H / 2);
        ctx.restore();
      }
    }

    function frame() {
      rafRef.current = requestAnimationFrame(frame);
      const W = canvas.width;
      const H = canvas.height;

      if (ttlRef.current <= 0) {
        ctx.clearRect(0, 0, W, H);
        return;
      }

      const progress = ttlRef.current / 90;
      drawGlitch(W, H, progress);
      ttlRef.current = Math.max(0, ttlRef.current - 1);
    }

    rafRef.current = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafRef.current);
      window.removeEventListener('resize', resize);
    };
  }, [winCount]);

  return (
    <canvas
      ref={canvasRef}
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        width: '100%',
        height: '100%',
        pointerEvents: 'none',
        zIndex: 9998,
      }}
      aria-hidden="true"
    />
  );
}
