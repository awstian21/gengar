import { NextResponse } from 'next/server';

// Real capital = CLOB cash (USDC.e on-chain) + open positions value.
// Both sources queried on every request so balance always reflects
// deposits, redemptions, and open positions in real time.

const EOA = '0x76622FF6E56d831337c781305772004440980B03';
const USDC_E = '0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174';
const USDC_NATIVE = '0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359';

// Fallback RPCs in order of preference. Alchemy gets rate-limited, so the
// first working public RPC wins.
const RPCS = [
  process.env.POLYGON_RPC_URL,
  'https://polygon-rpc.com',
  'https://polygon.drpc.org',
  'https://1rpc.io/matic',
  'https://polygon.llamarpc.com',
].filter(Boolean) as string[];

async function rpcCall(rpc: string, method: string, params: unknown[]): Promise<string | null> {
  try {
    const r = await fetch(rpc, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'User-Agent': 'polybot-dashboard/1.0' },
      body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
      signal: AbortSignal.timeout(5000),
    });
    if (!r.ok) return null;
    const j = await r.json() as { result?: string };
    return j.result ?? null;
  } catch {
    return null;
  }
}

async function erc20Balance(token: string, owner: string): Promise<number | null> {
  const data = '0x70a08231' + '0'.repeat(24) + owner.toLowerCase().replace('0x', '');
  for (const rpc of RPCS) {
    const res = await rpcCall(rpc, 'eth_call', [{ to: token, data }, 'latest']);
    if (res) {
      try { return parseInt(res, 16) / 1e6; } catch { /* try next */ }
    }
  }
  return null;
}

interface Position {
  currentValue?: number | string;
  redeemable?: boolean;
}

async function getPositionsValue(): Promise<{ openValue: number; redeemValue: number; count: number }> {
  try {
    const r = await fetch(
      `https://data-api.polymarket.com/positions?user=${EOA.toLowerCase()}&sizeThreshold=0.01`,
      { next: { revalidate: 0 }, signal: AbortSignal.timeout(8000) }
    );
    if (!r.ok) return { openValue: 0, redeemValue: 0, count: 0 };
    const positions = await r.json() as Position[];
    let openValue = 0;
    let redeemValue = 0;
    let count = 0;
    for (const p of positions) {
      const cv = parseFloat(String(p.currentValue ?? 0));
      if (cv > 0.01) {
        openValue += cv;
        count += 1;
        if (p.redeemable) redeemValue += cv;
      }
    }
    return { openValue, redeemValue, count };
  } catch {
    return { openValue: 0, redeemValue: 0, count: 0 };
  }
}

export async function GET() {
  // Query cash + positions in parallel
  const [usdcE, usdcNative, positions] = await Promise.all([
    erc20Balance(USDC_E, EOA),
    erc20Balance(USDC_NATIVE, EOA),
    getPositionsValue(),
  ]);

  const cash = (usdcE ?? 0) + (usdcNative ?? 0);
  const total = cash + positions.openValue;

  return NextResponse.json({
    value: total,                      // legacy field: dashboard uses this as "liveBalance"
    total,
    cash,
    positions_value: positions.openValue,
    breakdown: {
      clob_collateral_usdc: usdcE ?? 0,
      native_usdc: usdcNative ?? 0,
      open_positions_value: positions.openValue,
      redeemable_value: positions.redeemValue,
    },
    positions_count: positions.count,
    ts: Math.floor(Date.now() / 1000),
  }, {
    headers: { 'Cache-Control': 'no-store' },
  });
}
