'use client';
import { useEffect, useState, useCallback } from 'react';

export interface OnChainPosition {
  tokenId: string;
  title: string;
  size: number;
  avgPrice: number;
  curPrice: number;
  value: number;
  cost: number;
  pnl: number;
  pnlPct: number;
  redeemable: boolean;
  resolved: boolean;
  isOpen: boolean;   // curPrice > 0.01
}

export function usePolyPositions(intervalMs = 30_000) {
  const [allPositions, setAllPositions] = useState<OnChainPosition[]>([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const fetch_ = useCallback(async () => {
    try {
      const r = await fetch('/api/positions');
      if (!r.ok) return;
      const data: Record<string, unknown>[] = await r.json();

      const mapped: OnChainPosition[] = data
        .map(p => {
          const size   = parseFloat(String(p.size ?? 0));
          const avg    = parseFloat(String(p.avgPrice ?? 0));
          const cur    = parseFloat(String(p.curPrice ?? p.price ?? 0));
          const cost   = parseFloat(String(p.initialValue ?? size * avg));
          const value  = size * cur;
          const pnl    = value - cost;
          const pnlPct = cost > 0 ? (pnl / cost) * 100 : 0;
          // A position is "closed" once the market has resolved in either
          // direction (WIN → price ≈ $1.00, LOSS → price ≈ $0.00) or once it
          // is marked redeemable by Polymarket. Previously `isOpen = cur > 0.01`
          // meant that winning positions (price ≈ $1.00) stayed in the OPEN
          // tab and losing positions (price ≈ $0.00) were the ONLY ones
          // appearing under CLOSED — which is why the Closed tab only showed
          // losses. The corrected logic treats both terminal resolutions as
          // closed.
          const redeemable = Boolean(p.redeemable);
          const isResolved = redeemable || cur >= 0.99 || cur <= 0.01;
          const isOpen     = !isResolved;
          return {
            tokenId:   String(p.asset ?? p.conditionId ?? ''),
            title:     String(p.title ?? p.market ?? ''),
            size,
            avgPrice:  avg,
            curPrice:  cur,
            value,
            cost,
            pnl,
            pnlPct,
            redeemable,
            resolved:   isResolved,
            isOpen,
          };
        })
        .sort((a, b) => {
          // Open positions first, then closed; within each group sort by value desc
          if (a.isOpen !== b.isOpen) return a.isOpen ? -1 : 1;
          return b.value - a.value;
        });

      setAllPositions(mapped);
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

  const positions       = allPositions.filter(p => p.isOpen);
  const closedPositions = allPositions.filter(p => !p.isOpen);

  const totalValue       = positions.reduce((s, p) => s + p.value, 0);
  const totalCost        = positions.reduce((s, p) => s + p.cost, 0);
  const totalPnl         = positions.reduce((s, p) => s + p.pnl, 0);
  const redeemableValue  = positions.filter(p => p.redeemable).reduce((s, p) => s + p.value, 0);
  const closedPnl        = closedPositions.reduce((s, p) => s + p.pnl, 0);

  return {
    positions, closedPositions, allPositions,
    loading, lastUpdated,
    totalValue, totalCost, totalPnl, redeemableValue, closedPnl,
  };
}
