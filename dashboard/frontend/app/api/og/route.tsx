// app/api/og/route.tsx
// Dynamic Open Graph image generation for GENGAR OS
// Generates shareable "Trade Receipts" and Achievement cards
// Uses @vercel/og (Edge Runtime)
//
// Install: npm install @vercel/og
// Usage: GET /api/og?type=trade&market=...&profit=...&ev=...&kelly=...&streak=...

import { ImageResponse } from '@vercel/og';
import { NextRequest } from 'next/server';

export const runtime = 'edge';

// ─────────────────────────────────────────────
// FONTS — loaded at edge (base64 or fetch)
// JetBrains Mono is required for the terminal aesthetic
// ─────────────────────────────────────────────

async function loadFont() {
  const response = await fetch(
    'https://fonts.gstatic.com/s/jetbrainsmono/v18/tDbY2o-flEEny0FZhsfKu5WU4zr3E_BX0PnT8RD8yKxjOVmVqFo.woff',
  );
  return response.arrayBuffer();
}

// ─────────────────────────────────────────────
// COLOR PALETTE
// ─────────────────────────────────────────────

const C = {
  bg:         '#0D0D12',
  surface:    '#13131A',
  surface2:   '#1A1A24',
  border:     '#1E1E2E',
  purple:     '#7852FF',
  purpleDim:  '#3D2A8A',
  green:      '#00FF41',
  greenDim:   '#00A829',
  red:        '#FF2A55',
  amber:      '#FFB800',
  text:       '#E2E8F0',
  muted:      '#6B7280',
  mutedDark:  '#374151',
} as const;

const RARITY_COLORS = {
  common:    { border: '#374151', accent: '#9CA3AF', glow: '#37415130' },
  rare:      { border: '#2563EB', accent: '#60A5FA', glow: '#2563EB30' },
  epic:      { border: '#7852FF', accent: '#A78BFA', glow: '#7852FF30' },
  legendary: { border: '#FFB800', accent: '#FCD34D', glow: '#FFB80030' },
} as const;

// ─────────────────────────────────────────────
// HELPERS
// ─────────────────────────────────────────────

function formatUSDC(val: number) {
  const sign = val >= 0 ? '+' : '';
  return `${sign}$${Math.abs(val).toFixed(2)} USDC`;
}

function formatTimestamp(ms: number) {
  return new Date(ms).toLocaleString('en-US', {
    month: 'short', day: 'numeric', year: 'numeric',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
    timeZoneName: 'short',
  });
}

// ─────────────────────────────────────────────
// TRADE RECEIPT IMAGE
// ─────────────────────────────────────────────

function TradeReceiptImage({
  marketName,
  profit,
  ev,
  kelly,
  streak,
  timestamp,
}: {
  marketName: string;
  profit: number;
  ev: number;
  kelly: number;
  streak: string;
  timestamp: number;
}) {
  const isPositive = profit >= 0;
  const profitColor = isPositive ? C.green : C.red;

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        width: '100%',
        height: '100%',
        background: C.bg,
        fontFamily: '"JetBrains Mono", monospace',
        position: 'relative',
        overflow: 'hidden',
      }}
    >
      {/* Background grid */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          backgroundImage: `
            linear-gradient(rgba(120, 82, 255, 0.04) 1px, transparent 1px),
            linear-gradient(90deg, rgba(120, 82, 255, 0.04) 1px, transparent 1px)
          `,
          backgroundSize: '40px 40px',
        }}
      />

      {/* Purple glow top-left */}
      <div
        style={{
          position: 'absolute',
          top: -100,
          left: -100,
          width: 400,
          height: 400,
          background: 'radial-gradient(circle, rgba(120,82,255,0.12) 0%, transparent 70%)',
          borderRadius: '50%',
        }}
      />

      {/* Green glow bottom-right */}
      <div
        style={{
          position: 'absolute',
          bottom: -80,
          right: -80,
          width: 300,
          height: 300,
          background: `radial-gradient(circle, ${isPositive ? 'rgba(0,255,65,0.10)' : 'rgba(255,42,85,0.10)'} 0%, transparent 70%)`,
          borderRadius: '50%',
        }}
      />

      {/* Main card */}
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          margin: 40,
          flex: 1,
          background: C.surface,
          border: `1px solid ${C.border}`,
          borderRadius: 12,
          overflow: 'hidden',
          position: 'relative',
          zIndex: 1,
        }}
      >
        {/* Top accent line */}
        <div
          style={{
            height: 2,
            background: `linear-gradient(90deg, transparent, ${profitColor}, ${C.purple}, transparent)`,
          }}
        />

        {/* Header */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '20px 28px 16px',
            borderBottom: `1px solid ${C.border}`,
          }}
        >
          {/* Gengar OS branding */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div
              style={{
                width: 32,
                height: 32,
                background: C.purpleDim,
                border: `1px solid ${C.purple}`,
                borderRadius: 6,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: 16,
              }}
            >
              👻
            </div>
            <div style={{ display: 'flex', flexDirection: 'column' }}>
              <span style={{ color: C.purple, fontSize: 14, fontWeight: 700, letterSpacing: '0.1em' }}>
                GENGAR OS
              </span>
              <span style={{ color: C.muted, fontSize: 10, letterSpacing: '0.05em' }}>
                TRADE RECEIPT
              </span>
            </div>
          </div>

          {/* Timestamp */}
          <span style={{ color: C.muted, fontSize: 11 }}>
            {formatTimestamp(timestamp)}
          </span>
        </div>

        {/* Market name */}
        <div
          style={{
            padding: '20px 28px 12px',
            borderBottom: `1px solid ${C.border}`,
          }}
        >
          <div style={{ color: C.muted, fontSize: 10, letterSpacing: '0.08em', marginBottom: 6 }}>
            MARKET
          </div>
          <div
            style={{
              color: C.text,
              fontSize: 16,
              fontWeight: 600,
              lineHeight: 1.3,
            }}
          >
            {marketName.length > 80 ? marketName.substring(0, 77) + '...' : marketName}
          </div>
        </div>

        {/* Main profit display */}
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            padding: '28px 28px 20px',
            borderBottom: `1px solid ${C.border}`,
          }}
        >
          <div style={{ color: C.muted, fontSize: 10, letterSpacing: '0.08em', marginBottom: 10 }}>
            {isPositive ? 'PROFIT' : 'LOSS'}
          </div>
          <div
            style={{
              color: profitColor,
              fontSize: 52,
              fontWeight: 900,
              letterSpacing: '-0.02em',
              lineHeight: 1,
              textShadow: `0 0 30px ${profitColor}60`,
            }}
          >
            {formatUSDC(profit)}
          </div>

          {/* Killstreak label */}
          {streak && (
            <div
              style={{
                marginTop: 12,
                background: `${profitColor}15`,
                border: `1px solid ${profitColor}40`,
                color: profitColor,
                fontSize: 11,
                fontWeight: 700,
                padding: '4px 14px',
                borderRadius: 100,
                letterSpacing: '0.12em',
              }}
            >
              {streak}
            </div>
          )}
        </div>

        {/* Metrics row */}
        <div
          style={{
            display: 'flex',
            borderBottom: `1px solid ${C.border}`,
          }}
        >
          {[
            { label: 'EV/DOLLAR',     value: `+${(ev * 100).toFixed(1)}¢`,   color: C.green },
            { label: 'KELLY FRACTION', value: `${(kelly * 100).toFixed(1)}%`,  color: C.purple },
          ].map((metric, i) => (
            <div
              key={i}
              style={{
                flex: 1,
                padding: '16px 28px',
                borderRight: i === 0 ? `1px solid ${C.border}` : 'none',
                display: 'flex',
                flexDirection: 'column',
                alignItems: i === 0 ? 'flex-start' : 'flex-end',
              }}
            >
              <div style={{ color: C.muted, fontSize: 10, letterSpacing: '0.08em', marginBottom: 6 }}>
                {metric.label}
              </div>
              <div style={{ color: metric.color, fontSize: 22, fontWeight: 700 }}>
                {metric.value}
              </div>
            </div>
          ))}
        </div>

        {/* Footer watermark */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '12px 28px',
            background: C.surface2,
          }}
        >
          <span style={{ color: C.mutedDark, fontSize: 10, letterSpacing: '0.05em' }}>
            GENGAR RESEARCH — POLYMARKET ALPHA ENGINE
          </span>
          <span style={{ color: C.mutedDark, fontSize: 10 }}>
            gengar-os.app
          </span>
        </div>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────
// ACHIEVEMENT IMAGE
// ─────────────────────────────────────────────

function AchievementImage({
  title,
  description,
  icon,
  rarity,
  timestamp,
}: {
  title: string;
  description: string;
  icon: string;
  rarity: keyof typeof RARITY_COLORS;
  timestamp: number;
}) {
  const rc = RARITY_COLORS[rarity] ?? RARITY_COLORS.epic;

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        width: '100%',
        height: '100%',
        background: C.bg,
        fontFamily: '"JetBrains Mono", monospace',
        alignItems: 'center',
        justifyContent: 'center',
        position: 'relative',
        overflow: 'hidden',
      }}
    >
      {/* Background glow */}
      <div
        style={{
          position: 'absolute',
          width: 500,
          height: 500,
          background: `radial-gradient(circle, ${rc.glow} 0%, transparent 70%)`,
          borderRadius: '50%',
        }}
      />

      {/* Card */}
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          background: C.surface,
          border: `2px solid ${rc.border}`,
          borderRadius: 16,
          padding: '48px 60px',
          width: 520,
          boxShadow: `0 0 40px ${rc.glow}`,
          position: 'relative',
          zIndex: 1,
        }}
      >
        {/* Top accent */}
        <div
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            height: 2,
            background: `linear-gradient(90deg, transparent, ${rc.border}, transparent)`,
            borderRadius: '16px 16px 0 0',
          }}
        />

        {/* Achievement header */}
        <div
          style={{
            color: C.muted,
            fontSize: 11,
            letterSpacing: '0.16em',
            marginBottom: 24,
          }}
        >
          ACHIEVEMENT UNLOCKED
        </div>

        {/* Icon */}
        <div
          style={{
            width: 80,
            height: 80,
            background: C.surface2,
            border: `2px solid ${rc.border}`,
            borderRadius: 16,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 40,
            marginBottom: 24,
            boxShadow: `0 0 20px ${rc.glow}`,
          }}
        >
          {icon}
        </div>

        {/* Rarity badge */}
        <div
          style={{
            color: rc.accent,
            background: `${rc.border}20`,
            border: `1px solid ${rc.border}60`,
            fontSize: 10,
            fontWeight: 700,
            padding: '4px 12px',
            borderRadius: 100,
            letterSpacing: '0.12em',
            marginBottom: 16,
          }}
        >
          {rarity.toUpperCase()}
        </div>

        {/* Title */}
        <div
          style={{
            color: rc.accent,
            fontSize: 26,
            fontWeight: 900,
            textAlign: 'center',
            lineHeight: 1.2,
            marginBottom: 12,
            letterSpacing: '-0.01em',
          }}
        >
          {title}
        </div>

        {/* Description */}
        <div
          style={{
            color: C.muted,
            fontSize: 13,
            textAlign: 'center',
            lineHeight: 1.5,
            maxWidth: 380,
            marginBottom: 28,
          }}
        >
          {description}
        </div>

        {/* Footer */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            color: C.mutedDark,
            fontSize: 11,
          }}
        >
          <span style={{ color: C.purple, fontSize: 14 }}>👻</span>
          <span style={{ color: C.purple, fontWeight: 700, letterSpacing: '0.1em' }}>GENGAR OS</span>
          <span>·</span>
          <span>{new Date(timestamp).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</span>
        </div>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────
// ROUTE HANDLER
// ─────────────────────────────────────────────

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);

  const type = searchParams.get('type') ?? 'trade'; // 'trade' | 'achievement'

  try {
    const fontData = await loadFont();

    // ── ACHIEVEMENT IMAGE ──
    if (type === 'achievement') {
      const title       = searchParams.get('title')       ?? 'Unknown Achievement';
      const description = searchParams.get('description') ?? '';
      const icon        = searchParams.get('icon')        ?? '🏆';
      const rarity      = (searchParams.get('rarity')     ?? 'epic') as keyof typeof RARITY_COLORS;
      const timestamp   = parseInt(searchParams.get('ts') ?? String(Date.now()));

      return new ImageResponse(
        <AchievementImage
          title={title}
          description={description}
          icon={icon}
          rarity={rarity}
          timestamp={timestamp}
        />,
        {
          width: 800,
          height: 418,
          fonts: [
            { name: 'JetBrains Mono', data: fontData, style: 'normal', weight: 400 },
          ],
          headers: {
            'Cache-Control': 'public, max-age=86400',
          },
        },
      );
    }

    // ── TRADE RECEIPT IMAGE (default) ──
    const market    = searchParams.get('market')    ?? 'Unknown Market';
    const profitStr = searchParams.get('profit')    ?? '0';
    const evStr     = searchParams.get('ev')        ?? '0';
    const kellyStr  = searchParams.get('kelly')     ?? '0';
    const streak    = searchParams.get('streak')    ?? '';
    const tsStr     = searchParams.get('ts')        ?? String(Date.now());

    const profit = parseFloat(profitStr);
    const ev     = parseFloat(evStr);
    const kelly  = parseFloat(kellyStr);
    const ts     = parseInt(tsStr);

    return new ImageResponse(
      <TradeReceiptImage
        marketName={decodeURIComponent(market)}
        profit={profit}
        ev={ev}
        kelly={kelly}
        streak={decodeURIComponent(streak)}
        timestamp={ts}
      />,
      {
        width:  1200,
        height: 630,
        fonts: [
          { name: 'JetBrains Mono', data: fontData, style: 'normal', weight: 400 },
        ],
        headers: {
          'Cache-Control': 'public, max-age=3600', // 1h cache
        },
      },
    );
  } catch (error) {
    // Fallback minimal image on font/render error
    return new ImageResponse(
      <div
        style={{
          display: 'flex',
          width: '100%',
          height: '100%',
          background: '#0D0D12',
          alignItems: 'center',
          justifyContent: 'center',
          color: '#7852FF',
          fontSize: 32,
          fontFamily: 'monospace',
          fontWeight: 700,
        }}
      >
        👻 GENGAR OS
      </div>,
      { width: 1200, height: 630 },
    );
  }
}
