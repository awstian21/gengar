'use client';
import { useEffect, useState, useCallback } from 'react';

export interface OnChainPosition {
  tokenId: string;
  title: string;
  size: number;
  avgPrice: number;
  curPrice: number;
  value: number;      // size * curPrice
  cost: number;       // size * avgPrice
  pnl: number;        // value - cost (unrealized)
  pnlPct: number;     // pnl / cost * 100
  redeemable: boolean;
  resolved: boolean;  // curPrice === 0 or 1 and redeemable
}

export function usePolyPositions(intervalMs = 30_000) {
  const [positions, setPositions] = useState<OnChainPosition[]>([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const fetch_ = useCallback(async () => {
    try {
      const r = await fetch('/api/positions');
      if (!r.ok) return;
      const data: Record<string, unknown>[] = await r.json();

      const mapped: OnChainPosition[] = data
        .filter(p => {
          const cur = parseFloat(String(p.curPrice ?? 0));
          // Only show open (non-fully-resolved-to-zero) positions
          return cur > 0.01;
        })
        .map(p => {
          const size = parseFloat(String(p.size ?? 0));
          const avg = parseFloat(String(p.avgPrice ?? 0));
          const cur = parseFloat(String(p.curPrice ?? 0));
          const value = size * cur;
          const cost = size * avg;
          const pnl = value - cost;
          const pnlPct = cost > 0 ? (pnl / cost) * 100 : 0;
          return {
            tokenId: String(p.asset ?? p.tokenId ?? ''),
            title: String(p.title ?? p.market ?? ''),
            size,
            avgPrice: avg,
            curPrice: cur,
            value,
            cost,
            pnl,
            pnlPct,
            redeemable: Boolean(p.redeemable),
            resolved: Boolean(p.redeemable) && (cur >= 0.99 || cur <= 0.01),
          };
        })
        .sort((a, b) => b.value - a.value);

      setPositions(mapped);
      setLastUpdated(new Date());
    } catch {
      // silently ignore
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetch_();
    const id = setInterval(fetch_, intervalMs);
    return () => clearInterval(id);
  }, [fetch_, intervalMs]);

  const totalValue = positions.reduce((s, p) => s + p.value, 0);
  const totalCost = positions.reduce((s, p) => s + p.cost, 0);
  const totalPnl = positions.reduce((s, p) => s + p.pnl, 0);
  const redeemableValue = positions.filter(p => p.redeemable).reduce((s, p) => s + p.value, 0);

  return { positions, loading, lastUpdated, totalValue, totalCost, totalPnl, redeemableValue };
}
