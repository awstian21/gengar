'use client';
import { useEffect, useRef, useState } from 'react';

interface WinGlitchOverlayProps {
  active: boolean;       // trigger a WIN flash (becomes true on win, stays true until dismissed)
  winCount?: number;     // intensity ∝ consecutive wins
  onDismiss?: () => void; // called when user clicks the overlay
}

/**
 * WinGlitchOverlay — full-screen WIN celebration.
 *
 * Behaviour:
 *   - Initial 3s "hero" animation (vignette flash, glitch slices, RGB split, WIN text)
 *   - After the hero finishes, a PERSISTENT idle state draws a pulsing "WIN — CLICK TO DISMISS" prompt
 *   - Any click (mouse) or Esc/Space/Enter key (keyboard) dismisses the overlay via `onDismiss`
 *   - pointerEvents switches to 'auto' while visible so the overlay is clickable
 */
export default function WinGlitchOverlay({ active, winCount = 1, onDismiss }: WinGlitchOverlayProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef    = useRef<number>(0);
  const ttlRef    = useRef<number>(0);
  const pulseRef  = useRef<number>(0);
  const [visible, setVisible] = useState(false);

  // When `active` flips to true, show the overlay + start the 3s hero TTL.
  useEffect(() => {
    if (active) {
      ttlRef.current = 90; // ~3 seconds at 30fps
      setVisible(true);
    }
  }, [active]);

  // Keyboard dismiss: Esc / Space / Enter
  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === ' ' || e.key === 'Enter') {
        e.preventDefault();
        setVisible(false);
        onDismiss?.();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [visible, onDismiss]);

  useEffect(() => {
    if (!visible) return;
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

    function drawHero(W: number, H: number, progress: number) {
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
        ctx.shadowColor = '#00FF41';
        ctx.shadowBlur = 40;
        ctx.fillStyle = `rgba(0,255,65,${textAlpha})`;
        ctx.fillText('WIN', W / 2, H / 2);
        ctx.strokeStyle = `rgba(0,255,200,${textAlpha * 0.5})`;
        ctx.lineWidth = 2;
        ctx.strokeText('WIN', W / 2, H / 2);
        ctx.restore();
      }
    }

    // Persistent idle state — stays visible after TTL, pulses, awaits dismiss
    function drawIdle(W: number, H: number, pulse: number) {
      ctx.clearRect(0, 0, W, H);

      // Dim vignette (faint, non-blocking)
      const a = 0.10 + 0.05 * Math.sin(pulse * 0.08);
      const grad = ctx.createRadialGradient(W / 2, H / 2, H * 0.3, W / 2, H / 2, H * 0.95);
      grad.addColorStop(0, 'transparent');
      grad.addColorStop(1, `rgba(0,255,65,${a * 0.45})`);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);

      // Screen edge pulse
      ctx.fillStyle = `rgba(0,255,65,${a * 0.18})`;
      ctx.fillRect(0, 0, W, H);

      // Large WIN text — held, gently pulsing
      const heroAlpha = 0.85 + 0.15 * Math.sin(pulse * 0.09);
      ctx.save();
      ctx.globalAlpha = heroAlpha;
      ctx.font = `bold ${Math.floor(H * 0.18)}px "JetBrains Mono", monospace`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.shadowColor = '#00FF41';
      ctx.shadowBlur = 32 + 16 * Math.sin(pulse * 0.1);
      ctx.fillStyle = 'rgba(0,255,65,1)';
      ctx.fillText('WIN', W / 2, H / 2);
      ctx.strokeStyle = 'rgba(0,255,200,0.45)';
      ctx.lineWidth = 2;
      ctx.strokeText('WIN', W / 2, H / 2);
      ctx.restore();

      // Win count chip
      if (winCount > 1) {
        ctx.save();
        ctx.font = `bold ${Math.floor(H * 0.03)}px "JetBrains Mono", monospace`;
        ctx.textAlign = 'center';
        ctx.fillStyle = 'rgba(0,255,136,0.9)';
        ctx.fillText(`x${winCount}`, W / 2, H / 2 + Math.floor(H * 0.12));
        ctx.restore();
      }

      // "CLICK TO DISMISS" prompt near bottom
      const promptAlpha = 0.5 + 0.5 * Math.sin(pulse * 0.12);
      ctx.save();
      ctx.globalAlpha = promptAlpha;
      ctx.font = `${Math.floor(H * 0.018)}px "JetBrains Mono", monospace`;
      ctx.textAlign = 'center';
      ctx.fillStyle = 'rgba(0,255,65,0.9)';
      ctx.fillText('[ CLICK OR PRESS ESC TO DISMISS ]', W / 2, H - Math.floor(H * 0.06));
      ctx.restore();
    }

    function frame() {
      rafRef.current = requestAnimationFrame(frame);
      const W = canvas.width;
      const H = canvas.height;

      if (ttlRef.current > 0) {
        const progress = ttlRef.current / 90;
        drawHero(W, H, progress);
        ttlRef.current = Math.max(0, ttlRef.current - 1);
        return;
      }

      // TTL expired → enter persistent idle state
      pulseRef.current += 1;
      drawIdle(W, H, pulseRef.current);
    }

    rafRef.current = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafRef.current);
      window.removeEventListener('resize', resize);
    };
  }, [visible, winCount]);

  if (!visible) return null;

  return (
    <canvas
      ref={canvasRef}
      onClick={() => {
        setVisible(false);
        onDismiss?.();
      }}
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        width: '100%',
        height: '100%',
        pointerEvents: 'auto',
        zIndex: 9998,
        cursor: 'pointer',
      }}
      aria-label="Win celebration — click to dismiss"
      role="button"
    />
  );
}
