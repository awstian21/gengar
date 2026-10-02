# Dashboard Redemption Panel — Spec

> Created: 2026-04-17
> Goal: surface the redeemer state + pending winners in the dashboard
> Why: today the user discovered $54+ in unredeemed winners only by manual API query
>      — that data should be visible at-a-glance in the dashboard

---

## 1. The data the dashboard needs

For each open position, the user wants to see:
1. **Estado de redención** — `pending` | `ready` | `in_queue` | `redeemed`
2. **Time-to-redeemable** — for positions waiting for endDate (countdown)
3. **Total $$$ pending redemption** — aggregate of all winners stuck in limbo
4. **Recent redeem events** — last 10 redemptions with TX hash and amount
5. **Redeemer queue size** — how many positions queued, batch threshold
6. **On-chain confirmation status** — `payoutDenominator > 0` per condition

---

## 2. Backend changes (engine emits via WebSocket)

### 2.1 New WebSocket event: `redeemer_state`

The engine should emit this every 60s and on state changes:

```python
# Add to engine/modules/smart_redeemer.py — at end of _check_and_redeem():

async def _emit_state(self):
    """Push redeemer state to dashboard via ws_broadcaster."""
    try:
        from engine.modules import ws_broadcaster
        # Build snapshot
        all_pos = await self._fetch_all_positions()  # new method
        winners = []
        ready_now = []
        pending_endDate = []
        for p in all_pos:
            cur = float(p.get('curPrice', 0))
            if cur < 0.99:
                continue
            size = float(p.get('size', 0))
            entry = {
                "title":       p.get('title', '')[:60],
                "outcome":     p.get('outcome'),
                "size":        size,
                "value":       size * cur,
                "endDate":     p.get('endDate'),
                "redeemable":  p.get('redeemable', False),
                "neg_risk":    p.get('negativeRisk', False),
                "condition_id": p.get('conditionId'),
            }
            winners.append(entry)
            if entry["redeemable"]:
                ready_now.append(entry)
            else:
                pending_endDate.append(entry)
        
        snapshot = {
            "type": "redeemer_state",
            "ts": time.time(),
            "queue_size":      len(ready_now),
            "min_batch":       self.MIN_BATCH,
            "winners_count":   len(winners),
            "winners_value":   sum(w["value"] for w in winners),
            "ready_value":     sum(w["value"] for w in ready_now),
            "pending_value":   sum(w["value"] for w in pending_endDate),
            "next_unlock":     min((w["endDate"] for w in pending_endDate), default=None),
            "winners":         winners[:20],   # top 20 by value
        }
        await ws_broadcaster.broadcast(snapshot)
    except Exception as e:
        logging.debug(f"[REDEEMER] emit_state err: {e}")
```

### 2.2 Emit redeem-success events

After successful `_redeem_one()`:

```python
# In _redeem_one() after "logging.info(f"[REDEEMER] OK ..."):
try:
    from engine.modules import ws_broadcaster
    asyncio.create_task(ws_broadcaster.broadcast({
        "type": "redeem_success",
        "ts": time.time(),
        "title": title[:60],
        "amount": size * 1.0,    # winners pay $1/token
        "tx_hash": "0x" + tx_hash.hex(),
    }))
except Exception:
    pass
```

---

## 3. Frontend — new component `RedemptionPanel.tsx`

### 3.1 Type definition (add to `useGengarWS.ts`)

```typescript
export interface WinnerSnapshot {
  title: string;
  outcome: string;
  size: number;
  value: number;
  endDate: string;
  redeemable: boolean;
  neg_risk: boolean;
  condition_id: string;
}

export interface RedeemerState {
  ts: number;
  queue_size: number;
  min_batch: number;
  winners_count: number;
  winners_value: number;
  ready_value: number;
  pending_value: number;
  next_unlock: string | null;
  winners: WinnerSnapshot[];
}

export interface RedeemSuccess {
  ts: number;
  title: string;
  amount: number;
  tx_hash: string;
}

// Add to useGengarWS hook state:
const [redeemerState, setRedeemerState] = useState<RedeemerState | null>(null);
const [redeemHistory, setRedeemHistory] = useState<RedeemSuccess[]>([]);

// Add to message handler:
if (data.type === "redeemer_state") {
  setRedeemerState(data as RedeemerState);
}
if (data.type === "redeem_success") {
  setRedeemHistory(prev => [data as RedeemSuccess, ...prev].slice(0, 10));
}

// Return:
return { ...existing, redeemerState, redeemHistory };
```

### 3.2 New component `components/RedemptionPanel.tsx`

```tsx
'use client';
import { motion } from 'framer-motion';
import type { RedeemerState, RedeemSuccess } from '@/hooks/useGengarWS';

function formatTimeUntil(endDate: string | null): string {
  if (!endDate) return '—';
  const now = Date.now();
  const end = new Date(endDate).getTime();
  const diff = end - now;
  if (diff <= 0) return 'AHORA';
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

interface Props {
  state: RedeemerState | null;
  history: RedeemSuccess[];
}

export function RedemptionPanel({ state, history }: Props) {
  return (
    <div className="flex flex-col terminal-border bg-terminal-bg">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-terminal-border shrink-0">
        <span className="text-xs font-mono text-cyan-accent">◉</span>
        <span className="text-2xs font-mono text-matrix tracking-widest uppercase">
          REDEMPTION TRACKER
        </span>
        {state && (
          <span className="ml-auto text-2xs font-mono text-gold-accent">
            ${state.winners_value.toFixed(2)} EN WINNERS
          </span>
        )}
      </div>

      {!state ? (
        <div className="flex items-center justify-center py-4 text-terminal-muted">
          <span className="text-2xs font-mono tracking-widest">NO DATA YET</span>
        </div>
      ) : (
        <>
          {/* Summary tiles */}
          <div className="grid grid-cols-3 gap-1 px-3 py-2 border-b border-terminal-border/30">
            <div className="flex flex-col">
              <span className="text-3xs font-mono text-terminal-muted uppercase">
                Listos para redeem
              </span>
              <span className="text-xs font-mono text-matrix glow-text-dim">
                ${state.ready_value.toFixed(2)}
              </span>
              <span className="text-3xs font-mono text-terminal-muted">
                {state.queue_size} en cola (batch ≥ {state.min_batch})
              </span>
            </div>

            <div className="flex flex-col">
              <span className="text-3xs font-mono text-terminal-muted uppercase">
                Esperando endDate
              </span>
              <span className="text-xs font-mono text-cyan-accent">
                ${state.pending_value.toFixed(2)}
              </span>
              <span className="text-3xs font-mono text-terminal-muted">
                próx: {formatTimeUntil(state.next_unlock)}
              </span>
            </div>

            <div className="flex flex-col">
              <span className="text-3xs font-mono text-terminal-muted uppercase">
                Total winners
              </span>
              <span className="text-xs font-mono text-gold-accent">
                ${state.winners_value.toFixed(2)}
              </span>
              <span className="text-3xs font-mono text-terminal-muted">
                {state.winners_count} posiciones
              </span>
            </div>
          </div>

          {/* Winner detail table */}
          <div className="overflow-x-auto">
            <div
              className="grid gap-1 px-3 py-1 border-b border-terminal-border"
              style={{ gridTemplateColumns: '1fr 36px 60px 60px 70px' }}
            >
              {['MARKET', 'SIDE', 'VALOR', 'STATUS', 'UNLOCK'].map(h => (
                <span key={h} className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
                  {h}
                </span>
              ))}
            </div>

            {state.winners.map(w => (
              <motion.div
                key={w.condition_id}
                initial={{ opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                className="grid gap-1 px-3 py-1.5 items-center border-b border-terminal-border/30"
                style={{ gridTemplateColumns: '1fr 36px 60px 60px 70px' }}
              >
                <span className="text-2xs font-mono text-matrix truncate" title={w.title}>
                  {w.title}
                </span>
                <span className={`text-2xs font-mono font-bold ${
                  w.outcome === 'Yes' ? 'text-matrix' : 'text-red-accent'
                }`}>
                  {w.outcome.slice(0, 3).toUpperCase()}
                </span>
                <span className="text-2xs font-mono text-gold-accent">
                  ${w.value.toFixed(2)}
                </span>
                <span className={`text-2xs font-mono font-bold ${
                  w.redeemable ? 'text-matrix glow-text-dim' : 'text-cyan-accent'
                }`}>
                  {w.redeemable ? 'READY' : 'WAIT'}
                </span>
                <span className="text-2xs font-mono text-terminal-muted">
                  {formatTimeUntil(w.endDate)}
                </span>
              </motion.div>
            ))}
          </div>

          {/* Recent redemptions feed */}
          {history.length > 0 && (
            <div className="border-t border-terminal-border px-3 py-2">
              <span className="text-3xs font-mono text-terminal-muted tracking-widest uppercase">
                Últimas redemptions
              </span>
              <div className="mt-1 flex flex-col gap-0.5">
                {history.slice(0, 5).map(h => (
                  <div key={h.tx_hash} className="flex items-center gap-2">
                    <span className="text-3xs font-mono text-matrix">✓</span>
                    <span className="text-2xs font-mono text-matrix glow-text-dim">
                      ${h.amount.toFixed(2)}
                    </span>
                    <span className="text-2xs font-mono text-terminal-muted truncate" title={h.title}>
                      {h.title}
                    </span>
                    <a
                      href={`https://polygonscan.com/tx/${h.tx_hash}`}
                      target="_blank"
                      rel="noopener"
                      className="text-3xs font-mono text-cyan-accent ml-auto"
                    >
                      {h.tx_hash.slice(0, 8)}...
                    </a>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
```

### 3.3 Mount in dashboard layout

In `app/page.tsx` (or wherever main dashboard is composed):

```tsx
import { RedemptionPanel } from '@/components/RedemptionPanel';
// ...
const { redeemerState, redeemHistory, ...rest } = useGengarWS();
// ...
<div className="grid grid-cols-2 gap-2">
  <OpenPositions positions={positions} />
  <RedemptionPanel state={redeemerState} history={redeemHistory} />
</div>
```

---

## 4. Bonus — manual redeem button (optional)

Add a "Force Redeem Ready" button that calls a new engine endpoint to bypass MIN_BATCH:

### Backend (new endpoint in engine)

```python
# In dashboard/server.py or wherever the HTTP API lives:
@app.post("/api/redeemer/force")
async def force_redeem():
    """Bypass MIN_BATCH and redeem all ready positions now."""
    if redeemer_instance:
        await redeemer_instance.redeem_now()
        return {"status": "triggered"}
    return {"status": "no_redeemer"}, 503
```

### Frontend button

```tsx
<button
  onClick={async () => {
    const r = await fetch('/api/redeemer/force', { method: 'POST' });
    const j = await r.json();
    alert(`Triggered: ${j.status}`);
  }}
  className="..."
>
  FORCE REDEEM ALL READY
</button>
```

This gives the user a manual override when they don't want to wait for the polling loop.

---

## 5. What NOT to put in the dashboard

- **Don't show losing positions** that are already at $0 — pollutes the view. They cleanup automatically over time.
- **Don't show negativeRisk positions** — different redeem path, handled by copy_trader. Confusing if mixed.
- **Don't show countdown to redeem if endDate is unknown** — show "—" instead of bogus time.

---

## 6. Estimated implementation

```
Backend changes:    ~80 lines (smart_redeemer.py + ws_broadcaster integration)
Frontend types:     ~30 lines (useGengarWS.ts)
RedemptionPanel:    ~140 lines (new component)
Dashboard mount:    ~5 lines  (compositional)
Force-redeem API:   ~20 lines (optional)
─────────────────────────────────────────────
Total:              ~275 lines, ~1.5h dev work
```

---

## 7. Connection to today's findings

Today the user discovered manually that:
- 8 winning positions worth $57.64 are sitting unredeemed
- Only 1 has `redeemable=true` from data-api ($3.35)
- 7 are waiting for endDate=2026-04-17 to pass

Without this dashboard panel, that information was invisible. With it:
- User sees `$57.64 EN WINNERS` at top of panel
- User sees `1 READY ($3.35)` and `7 WAIT (next unlock: 4h)`
- User sees countdown to next unlock per position
- User gets feed of successful redemptions as they happen

This eliminates the need for manual API queries to know your "true" cash position.
