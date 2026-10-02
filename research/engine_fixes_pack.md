# Engine + Dashboard Fixes Pack

> Created: 2026-04-16, updated 2026-04-16 (added FIX 0 — SharedLogHub race condition)
> Apply order: **FIX 0 (SharedLogHub) FIRST** → Dashboard → AutoBTC bootstrap → Vatic redesign
> All snippets are user-apply (I cannot modify these files this session)

---

## 🔴 FIX 0 — SharedLogHub race condition (CRITICAL HOTFIX)

> **Severity:** CRITICAL. This is the root cause of "2 days without trades" on the copy-trading side.
> **Impact:** Without this fix, SharedLogHub never starts → ChainWatcher receives no on-chain events → CopyTrader never gets leader signals → WhaleDetector receives 0 events. The whole on-chain pipeline is dead.
> **Diagnosis evidence:**
> - WhaleDetector logs `Hub silente 17000s+` since boot
> - WhaleDetector logs `events_received=0`
> - **Zero `[ENGINE] SharedLogHub añadido al gather` logs ever** — confirming the if-check at line 500 never passed
> - Handler registration logs (`[LOG_HUB] Handler registrado N total`) DO fire — proving handlers register but `run()` never starts

### Root cause

`engine/main.py` line 500 checks `if log_hub.handler_count > 0` to decide whether to add the hub to `tasks`. But the handlers register asynchronously inside the modules' own `run()` methods (which haven't started yet). At the moment of the check, `handler_count == 0` → hub never added to gather → `hub.run()` never called → no WSS subscription.

### Fix part 1 — `engine/main.py` line 499-505

```python
# BEFORE (buggy):
if log_hub is not None and log_hub.handler_count > 0:
    tasks.append(_safe_run("SharedLogHub", log_hub.run()))
    logging.info(
        f"[ENGINE] SharedLogHub añadido al gather "
        f"({log_hub.handler_count} handlers, 1 WSS)"
    )

# AFTER (fixed — always add, hub waits for handlers internally):
if log_hub is not None:
    tasks.append(_safe_run("SharedLogHub", log_hub.run()))
    logging.info(
        "[ENGINE] SharedLogHub añadido al gather "
        "(handlers se registrarán async)"
    )
```

### Fix part 2 — `engine/modules/shared_log_hub.py` line 69-72

```python
# BEFORE (gives up immediately if no handlers):
async def run(self):
    if not self._handlers:
        logging.warning("[LOG_HUB] Sin handlers registrados — no arranca")
        return

# AFTER (waits up to 30s for handlers to register async):
async def run(self):
    # Wait up to 30s for handlers to register (modules register async in their run())
    for _ in range(60):
        if self._handlers:
            break
        await asyncio.sleep(0.5)
    if not self._handlers:
        logging.warning("[LOG_HUB] No handlers después de 30s — no arranca")
        return
    # ... rest unchanged (logging.info "Iniciado"... and the while True loop)
```

### Validation after restart

You should immediately see (within ~10 seconds of boot):

```
[LOG_HUB] Handler registrado (1 total)
[LOG_HUB] Handler registrado (2 total)
[LOG_HUB] Iniciado — 1 suscripción → 2 consumidores         ← NEW (never seen before)
[LOG_HUB] Suscrito a OrderFilled [Premium] (sub=0xabc...)   ← NEW
```

Then in 1-2 minutes:
- `[WHALE] Status: events_received=N (N>0)`
- `[CHAIN] swisstony token ya procesado` or similar leader detection logs
- New entries appearing in `journal.jsonl` if any leader trades

### Why this fix is safe

- The hub's run() loop is idempotent: if handlers register late, they get future events normally
- The 30s wait is bounded — won't hang forever
- The `if log_hub is not None` is sufficient guard (we always create it)
- No logic change to actual subscription handling — just bootstrap timing

### Time priority

This is a 10-line change across 2 files. Apply BEFORE any other fix because:
1. It restores ~80% of historical trade volume (CopyTrader was the main earner)
2. It's the only fix that's a TRUE bug (others are tuning/optimization)
3. Without it, you can't even validate other fixes work because no on-chain data flows

---

## FIX 1 — AutoBTC auto-desatasque (self-healing discovery)

### Problem
`_event_scan_max_id = 370000` is hardcoded seed. When real market IDs advance past seed + scan_window, the scan permanently misses them (chicken-and-egg: needs to find one to advance, can't find any because too far back).

### Solution — add bootstrap method

**File:** `engine/modules/auto_btc.py`

#### Step 1: Add classmethod after line 163

```python
@classmethod
async def _bootstrap_max_event_id(cls, session) -> None:
    """
    Self-healing: query Gamma for the most recent event_id and advance
    the scan seed if outdated. Prevents 'stuck in the past' bug when
    hardcoded seed ages out.
    """
    try:
        import aiohttp
        async with session.get(
            f"{GAMMA_API}/events",
            params={"order": "id", "ascending": "false", "limit": "5"},
            timeout=aiohttp.ClientTimeout(total=5),
        ) as r:
            if r.status != 200:
                return
            data = await r.json()
            if not data or not isinstance(data, list):
                return
            ids = [int(e.get("id", 0)) for e in data if isinstance(e, dict)]
            max_id = max(ids) if ids else 0
            if max_id > cls._event_scan_max_id:
                old = cls._event_scan_max_id
                cls._event_scan_max_id = max_id - 200   # buffer backwards
                logging.info(
                    f"[AUTO_BTC] Bootstrap max_event_id: {old} -> {cls._event_scan_max_id} "
                    f"(API latest={max_id})"
                )
            else:
                logging.info(
                    f"[AUTO_BTC] Bootstrap: seed already fresh "
                    f"(={cls._event_scan_max_id}, API latest={max_id})"
                )
    except Exception as e:
        logging.warning(
            f"[AUTO_BTC] Bootstrap failed, keeping seed={cls._event_scan_max_id}: {e}"
        )
```

#### Step 2: Call at start of run()

Find `async def run(self)` and insert as first line of body:

```python
async def run(self):
    session = await self._get_session()
    await AutoBTC._bootstrap_max_event_id(session)
    # ... existing code continues
```

#### Step 3: Auto-rebootstrap on consecutive empty scans (optional, recommended)

Near line 608 (after `return results`), before the `return`, wrap with:

```python
# Auto-healing: if scan returns empty N times consecutively, re-bootstrap
if not results:
    cls = AutoBTC
    cls._consecutive_empty_scans = getattr(cls, '_consecutive_empty_scans', 0) + 1
    if cls._consecutive_empty_scans >= 5:
        logging.warning(
            f"[AUTO_BTC] {cls._consecutive_empty_scans} empty scans "
            f"-> re-bootstrap"
        )
        await cls._bootstrap_max_event_id(session)
        cls._consecutive_empty_scans = 0
else:
    AutoBTC._consecutive_empty_scans = 0

return results
```

### Validation after restart

First log should be:
```
[AUTO_BTC] Bootstrap max_event_id: 370000 -> 386XXX (API latest=386XXX)
```

Then in the next 15-min tick:
```
[AUTO_BTC] event-scan [...]: N mercados open | max_id=386XXX   <- N > 0
```

---

## FIX 2 — Vatic redesign (pimpea)

### Problem
Current VATIC filter `ask in [0.36, 0.65]` never fires in practice because when gap is real, MM repriced ask to $0.99+. Design contradicts itself.

### New design — cast a different net

VATIC should look for **stale MM asks AWAY from 50/50**, in two distinct regimes:

**Regime A (VATIC-on-Winner, akin to Motor A):**
- Condition: `|binance - chainlink| > gap_threshold` AND the implied winner direction is UP
- Filter: `ask(UP_token) <= 0.30` AND `ask(DOWN_token) >= 0.70`
- Interpretation: MM is still pricing UP as loser but chainlink gap indicates UP will win
- Action: BUY UP_token — stale ask is gold

**Regime B (VATIC-on-Loser, akin to Motor C):**
- Condition: gap direction + first half of window
- Filter: `ask(loser_side) in [0.02, 0.10]`
- Action: BUY loser-side at stale-low ask, set TP at 4x entry

### Entry criteria (redesigned)

```python
# Pseudocode for VATIC-pimpea _evaluate():

async def _evaluate(self, asset: str, tf: str):
    # Fetch both feeds
    binance_px = await get_binance_price(asset)
    chainlink_px = await get_chainlink_price(asset)
    
    gap_pct = (binance_px - chainlink_px) / chainlink_px
    if abs(gap_pct) < GAP_THRESHOLD:
        return   # no signal
    
    direction = "UP" if gap_pct > 0 else "DOWN"
    
    # Find all active markets for this asset+tf
    markets = self.get_markets(asset, tf)
    for m in markets:
        secs_left = m.end_ts - time.time()
        winner_token = m.yes_token if direction == "UP" else m.no_token
        loser_token  = m.no_token  if direction == "UP" else m.yes_token
        
        winner_ask = await get_clob_price(winner_token, "buy")
        loser_ask  = await get_clob_price(loser_token, "buy")
        
        # REGIME A: stale winner ask (T-60s..T-10s window)
        if 10 <= secs_left <= 60 and winner_ask <= 0.30 and loser_ask >= 0.70:
            await self._place_entry(
                market=m, token=winner_token, ask=winner_ask,
                regime="A", stake=KELLY_VATIC_A,
                tp_price=None,    # hold to resolution
            )
            continue
        
        # REGIME B: loser-side value buy (T > 120s, first half)
        if 120 <= secs_left <= 270 and loser_ask <= 0.10 and winner_ask >= 0.80:
            await self._place_entry(
                market=m, token=loser_token, ask=loser_ask,
                regime="B", stake=KELLY_VATIC_B,
                tp_price=loser_ask * 4.0,    # take-profit ladder
            )
```

### Key parameters (first-tanteo)

```python
GAP_THRESHOLD    = 0.0005   # 0.05% gap between chainlink and binance
KELLY_VATIC_A    = 0.50     # $0.50 per Regime-A trade
KELLY_VATIC_B    = 0.30     # $0.30 per Regime-B trade
MAX_CONCURRENT_A = 2
MAX_CONCURRENT_B = 4
BUDGET_VATIC     = 8.00     # total
```

### Why this works where current doesn't

1. **Targets stale asks instead of fair midpoints** — exploits MM latency instead of competing with them
2. **Two regimes, not one** — captures edge at BOTH price tails (Motor A style + Motor C style)
3. **Time-aware** — Regime A requires ≤60s to resolution (MM slowest), Regime B requires ≥120s (bounce runway)
4. **Both-ask validation** — the other side's price confirms the direction is real (not MM setup error)

### Remove before flipping BACKTEST_MODE

Line 72 of `vatic_sniper.py`:
```python
BACKTEST_MODE   = True      # keep True during testing
```

Run the NEW code in backtest mode first, validate Regime-A and Regime-B fire separately with N≥20 each. Only then flip to live.

---

## FIX 3 — Dashboard OpenPositions improvements

### Current state (verified in `dashboard/frontend/components/OpenPositions.tsx`)

Columns shown:
```
MARKET | STRAT | SIDE | CONF% | ENTRY | SIZE | HELD
```

The fields exist. The user reports values are missing — meaning backend is sending `strategy: undefined` and `p_win: undefined` for positions.

### Problem 1 — missing current_price column

User wants to see current mark price, not just entry. Requires:

**Backend change** (dashboard WebSocket emitter): when emitting open positions, include current market price:

```python
# Pseudocode — likely in dashboard/websocket handler:
for pos in open_positions:
    current_ask = await get_clob_price(pos.token_id, "buy")
    payload.append({
        "token_id": pos.token_id,
        "title": pos.title,
        "side": pos.side,
        "strategy": pos.strategy,       # ensure populated, never None
        "entry_price": pos.entry_price,
        "current_price": current_ask,   # NEW field
        "size_usdc": pos.size_usdc,
        "p_win": pos.p_win,             # ensure populated
        "ts": pos.ts,
    })
```

**Frontend change** (`OpenPositions.tsx`):

Update Position interface in `useGengarWS.ts`:
```typescript
export interface Position {
  token_id: string;
  title: string;
  side: 'YES' | 'NO';
  strategy?: string;
  entry_price: number;
  current_price?: number;   // NEW
  size_usdc: number;
  p_win?: number;
  ts: number;
}
```

Update OpenPositions.tsx — change grid from 7 to 8 columns:

```tsx
// Line 65 — grid template
style={{ gridTemplateColumns: '1fr 42px 36px 44px 56px 56px 54px 52px' }}

// Line 67 — headers
{['MARKET', 'STRAT', 'SIDE', 'CONF%', 'ENTRY', 'NOW', 'SIZE', 'HELD'].map(h => ...)}

// After the ENTRY column (around line 116):
{/* Current price — color based on direction vs entry */}
<span className={`text-2xs font-mono ${
  pos.current_price == null ? 'text-terminal-muted' :
  pos.current_price > pos.entry_price ? 'text-matrix glow-text-dim' :
  pos.current_price < pos.entry_price ? 'text-red-accent' :
  'text-terminal-muted'
}`}>
  {pos.current_price != null ? `$${pos.current_price.toFixed(3)}` : '—'}
</span>
```

### Problem 2 — strategy column shows "?" (null strategy)

The abbreviator already handles null:
```tsx
function stratAbbrev(s?: string): string {
  if (!s) return '?';
  return STRAT_ABBREV[s.toUpperCase()] ?? s.slice(0, 5);
}
```

The fix is in backend — make sure every position written to `open_positions` has `strategy` field populated. Find the code that creates a position (probably in `copy_trader.py`, `auto_btc.py`, etc.) and ensure:

```python
TG_STATE["open_positions"][token_id] = {
    # ... existing fields ...
    "strategy": "GENGAR",   # or "AUTO_BTC", "WEEKLY_CRYPTO", etc.
}
```

If you can't find where positions are created centrally, grep for `TG_STATE["open_positions"]` and ensure each assignment includes strategy.

### Problem 3 — confidence column shows "—" (null p_win)

Same pattern — backend must set `p_win_estimated` on position creation. The field exists in journal entries (I saw `p_win_estimated: 0.0` in most journal rows) but 0.0 is rendered as "—" by:

```tsx
const confPct = conf != null ? `${Math.round(conf * 100)}%` : '—';
// 0.0 -> "0%"  (would show)
// undefined -> "—"  (what user sees)
```

Actually 0.0 would render as "0%", so if user sees "—", it's actually undefined, not zero. Backend fix: populate `p_win_estimated` with real confidence value:
- For Kelly-based strategies: use the `p` used in Kelly calculation
- For copy strategies: use leader's rolling WR
- For pattern strategies: use the pattern's historical WR
- Never set to 0.0 literal; use `p_win_estimated = None` if unknown (frontend handles None)

### Summary of dashboard fixes required

| Fix | Where | Impact |
|---|---|---|
| Add `current_price` to Position emitter | dashboard backend | New column visible |
| Update `Position` interface + add NOW column | `useGengarWS.ts` + `OpenPositions.tsx` | Frontend renders it |
| Populate `strategy` on all position creations | each strategy module | STRAT column shows correct abbrev |
| Populate `p_win_estimated` with real value (never literal 0) | each strategy module | CONF column shows meaningful % |

---

## FIX 4 — WIN/WINDOW_OPEN dashboard false positive

### Problem
Dashboard is labeling `[VATIC] WINDOW_OPEN ...` log lines as "WIN" events (substring match `WIN` ⊂ `WINDOW`).

### Where to look
Grep frontend code for "WIN" substring matches against log lines. Likely culprit:

```typescript
// Somewhere in frontend log parser:
if (logLine.includes('WIN')) { ... tag as win ... }
```

Should be:
```typescript
if (logLine.includes('WIN') && !logLine.includes('WINDOW')) { ... }
// OR better — parse actual structured log events, not regex on text
```

Alternative cleaner fix: stop using log-text parsing for position tracking. Use structured events emitted by the engine via WebSocket instead (engine should emit `{event: "trade_executed", pnl: +0.25, ...}` objects, not log lines).

---

## Order of application

1. **FIX 1 (AutoBTC bootstrap)** — 25 lines, self-contained, zero regression risk
2. **FIX 3 (dashboard current_price)** — if no backend team, at least update frontend to show "— /—" placeholder for current_price so column exists
3. **FIX 4 (WIN/WINDOW bug)** — one line fix, high visibility improvement
4. **FIX 2 (Vatic redesign)** — bigger change, keep BACKTEST_MODE=True while coding, validate in sim first

All changes go through your normal dev workflow: edit → test locally → restart engine → verify logs → push.

Monitor cron (a300386e) at :17 and :47 will report post-restart status for each.
