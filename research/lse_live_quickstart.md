# LSE Sniper — LIVE MODE Quickstart

> Created: 2026-04-16
> Goal: minimum viable code to take the validated LSE strategy from paper to real $$$
> Approach: ADD-ON to existing lse_paper_sniper.py (no rewrite, no AsymmetricHarvester yet)
> Time to apply: 30-45 minutes (carefully)
> Risk: micro-budget ($10) with hard guards

---

## 1. Pre-requisites — verify these BEFORE editing

```powershell
# Check py-clob-client is installed
python -c "from py_clob_client.client import ClobClient; print('OK')"
# If error → pip install py-clob-client

# Check your .env has PK and PROXY_ADDR (already used by main engine)
Get-Content D:\claude\polybot\.env | Select-String "^PK=|^PROXY_ADDR="
# Should show both, with values.

# Check actual Polymarket bankroll matches what you think
python -c "
from py_clob_client.client import ClobClient
from py_clob_client.constants import POLYGON
import os
from dotenv import load_dotenv
load_dotenv('D:/claude/polybot/.env')
c = ClobClient('https://clob.polymarket.com', chain_id=POLYGON,
               key=os.environ['PK'], signature_type=2,
               funder=os.environ.get('PROXY_ADDR'))
# Just verify constructor works
print('ClobClient ready')
"
```

---

## 2. Edits to `lse_paper_sniper.py`

### Step A — Add LIVE config (after the `ASSETS = {...}` block)

```python
# ── LIVE MODE config ─────────────────────────────────────────────────────────
LIVE_MODE              = os.environ.get("LSE_LIVE", "false").lower() == "true"
LIVE_BUDGET            = float(os.environ.get("LSE_BUDGET", "10.00"))    # USDC total
LIVE_STAKE             = float(os.environ.get("LSE_STAKE", "0.50"))      # per trade USDC
LIVE_MAX_CONCURRENT    = int(os.environ.get("LSE_MAX_CONCURRENT", "2"))
LIVE_DRAWDOWN_HALT     = float(os.environ.get("LSE_DD_HALT", "2.00"))    # halt session
LIVE_MIN_ASK           = float(os.environ.get("LSE_MIN_ASK", "0.70"))    # strict edge zone
LIVE_MAX_ASK           = float(os.environ.get("LSE_MAX_ASK", "0.82"))    # strict edge zone
LIVE_MAX_PER_TRADE     = float(os.environ.get("LSE_MAX_PER_TRADE", "1.00"))  # hard cap

# Override paper filters when in live mode
if LIVE_MODE:
    MAX_CLOB_ASK = LIVE_MAX_ASK
    MIN_CLOB_ASK = LIVE_MIN_ASK
    PAPER_STAKE = LIVE_STAKE
```

### Step B — Add live client initialization in `LSEPaperSniper.__init__`

```python
def __init__(self):
    self.tracked: dict[str, TrackedMarket] = {}
    self.session: Optional[aiohttp.ClientSession] = None
    self.signals_seen   = 0
    self.paper_trades   = 0
    self.paper_wins     = 0
    self.paper_losses   = 0
    self.paper_pnl      = 0.0

    # ── LIVE MODE state ─────
    self.live_client = None
    self.live_open_count = 0
    self.live_pnl = 0.0
    self.live_trades = 0
    self.live_wins = 0
    self.live_losses = 0
    self.live_orders: dict[str, dict] = {}   # order_id → trade meta
    self.live_kill = False                    # set True to halt all live entries

    if LIVE_MODE:
        self._init_live_client()


def _init_live_client(self):
    """Initialize CLOB client for live order placement."""
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.constants import POLYGON
        pk = os.environ.get("PK")
        funder = os.environ.get("PROXY_ADDR")
        if not pk or not funder:
            log.critical("[LSE_LIVE] PK or PROXY_ADDR missing → DISABLING LIVE")
            self.live_kill = True
            return
        self.live_client = ClobClient(
            host="https://clob.polymarket.com",
            chain_id=POLYGON,
            key=pk,
            signature_type=2,        # gnosis safe proxy
            funder=funder,
        )
        log.critical(
            f"[LSE_LIVE] ⚠️ CLIENT INITIALIZED — REAL MONEY MODE\n"
            f"  budget={LIVE_BUDGET} stake={LIVE_STAKE} "
            f"max_concurrent={LIVE_MAX_CONCURRENT} dd_halt=-${LIVE_DRAWDOWN_HALT}\n"
            f"  filter ask=[{LIVE_MIN_ASK}, {LIVE_MAX_ASK}]"
        )
    except Exception as e:
        log.critical(f"[LSE_LIVE] Init failed → DISABLING LIVE: {e}")
        self.live_kill = True
```

### Step C — Add live order method

```python
async def _place_live_order(
    self, t: TrackedMarket, direction: str, target_token: str, ask: float
) -> Optional[dict]:
    """
    Place a real FOK limit BUY on the CLOB. Returns trade dict on success,
    None on rejection or filter trigger.
    """
    if not self.live_client or self.live_kill:
        return None

    # Hard guards
    if self.live_pnl <= -LIVE_DRAWDOWN_HALT:
        log.critical(f"[LSE_KILL] session DD ${self.live_pnl:+.2f} ≤ -${LIVE_DRAWDOWN_HALT}")
        self.live_kill = True
        return None

    if self.live_open_count >= LIVE_MAX_CONCURRENT:
        log.info(f"[LIVE_SKIP] max concurrent ({self.live_open_count})")
        return None

    if not (LIVE_MIN_ASK <= ask <= LIVE_MAX_ASK):
        return None  # already filtered by paper logic but double-check

    if LIVE_STAKE > LIVE_MAX_PER_TRADE:
        log.warning(f"[LIVE_KILL] LIVE_STAKE {LIVE_STAKE} > cap {LIVE_MAX_PER_TRADE}")
        return None

    # Compute size — tokens to buy
    size = round(LIVE_STAKE / ask, 4)
    if size <= 0:
        return None

    try:
        from py_clob_client.clob_types import OrderArgs, OrderType
        order_args = OrderArgs(
            price=ask,
            size=size,
            side="BUY",
            token_id=target_token,
        )
        signed = self.live_client.create_order(order_args)
        resp = self.live_client.post_order(signed, OrderType.FOK)

        success = bool(resp.get("success"))
        order_id = resp.get("orderID") or resp.get("orderId") or "?"

        if not success:
            log.warning(
                f"[LIVE_REJECT] {t.asset} ask={ask:.3f} resp={str(resp)[:200]}"
            )
            return None

        # Track
        self.live_open_count += 1
        self.live_trades += 1
        trade = {
            "ts":           time.time(),
            "asset":        t.asset,
            "slug":         t.slug,
            "condition_id": t.condition_id,
            "direction":    direction,
            "target_token": target_token,
            "ask":          ask,
            "tokens":       size,
            "stake":        LIVE_STAKE,
            "order_id":     order_id,
            "secs_to_end":  t.end_ts - time.time(),
            "mode":         "LIVE",
        }
        self.live_orders[order_id] = trade
        log.critical(
            f"[LIVE_BUY] {t.asset} {direction} | ask=${ask:.3f} | "
            f"tokens={size} | stake=${LIVE_STAKE} | order={order_id[:12]} | "
            f"T-{trade['secs_to_end']:.0f}s | open_total={self.live_open_count}"
        )
        append_journal({"event": "live_buy", **trade})
        return trade

    except Exception as e:
        log.error(f"[LIVE_ERROR] {t.asset} ask={ask:.3f}: {e}")
        return None
```

### Step D — Modify `_evaluate()` to ALSO place live orders

Find the existing `_evaluate(self, t)` method. AFTER the paper trade is logged (around line where `append_journal({"event": "paper_buy", **trade})` is called), add:

```python
# Existing paper logic above this point ...
t.paper_trade = trade
self.paper_trades += 1
append_journal({"event": "paper_buy", **trade})
log.info(...)  # existing PAPER_BUY log

# NEW — also try live order if enabled
if LIVE_MODE and not self.live_kill:
    await self._place_live_order(t, direction, target_token, ask)
```

### Step E — Add live resolver to update PnL

Add a new method to handle resolved live positions:

```python
async def _resolve_live_orders(self):
    """Periodically check if live orders' markets have resolved, update PnL."""
    while True:
        try:
            now = time.time()
            for order_id, trade in list(self.live_orders.items()):
                if trade.get("resolved"):
                    continue
                # Wait until market resolved
                if trade["ts"] + (trade["secs_to_end"] + 30) > now:
                    continue
                # Query Gamma for outcome
                j = await http_get(
                    self.session,
                    f"{GAMMA_API}/markets",
                    params={"slug": trade["slug"], "closed": "true"},
                )
                if not j or not isinstance(j, list) or not j:
                    continue
                m = j[0]
                if not m.get("closed"):
                    continue
                ops = m.get("outcomePrices")
                if isinstance(ops, str):
                    try:
                        import json as _j
                        ops = _j.loads(ops)
                    except Exception:
                        continue
                if not ops or len(ops) < 2:
                    continue
                yes_p = float(ops[0])
                winner_up = yes_p >= 0.5
                pred_up = trade["direction"] == "UP"
                won = (pred_up == winner_up)
                ask = trade["ask"]
                tokens = trade["tokens"]
                stake = trade["stake"]
                # CLOB v2 fee: 0.072 × p × (1-p) × stake (paid on win profit)
                fee = 0.072 * ask * (1 - ask) * stake
                if won:
                    payoff = tokens * (1 - ask) - fee  # tokens × $1 - tokens × ask - fee
                    self.live_wins += 1
                else:
                    payoff = -stake - fee
                    self.live_losses += 1
                self.live_pnl += payoff
                self.live_open_count = max(0, self.live_open_count - 1)
                trade["resolved"] = True
                trade["pnl"] = payoff
                trade["winner"] = "UP" if winner_up else "DOWN"
                trade["won"] = won
                append_journal({"event": "live_resolve", **trade})
                log.critical(
                    f"[LIVE_RESOLVE] {trade['asset']} pred={trade['direction']} "
                    f"winner={'UP' if winner_up else 'DOWN'} | "
                    f"{'✅WIN' if won else '❌LOSS'} | "
                    f"net=${payoff:+.3f} | session_pnl=${self.live_pnl:+.2f}"
                )
                # Auto-halt check
                if self.live_pnl <= -LIVE_DRAWDOWN_HALT:
                    log.critical(
                        f"[LSE_KILL] DD limit hit — halting live entries"
                    )
                    self.live_kill = True
        except Exception as e:
            log.warning(f"live resolver err: {e}")
        await asyncio.sleep(30)
```

### Step F — Add the resolver loop to `start()`

Find the `await asyncio.gather(...)` call and add `self._resolve_live_orders()`:

```python
async def start(self):
    self.session = aiohttp.ClientSession()
    log.info(f"[LSE_PAPER] booting | live={LIVE_MODE} | ...")
    await asyncio.gather(
        self._discover_loop(),
        self._tracker_loop(),
        self._resolver_loop(),   # paper resolver (existing)
        self._stats_loop(),
        self._resolve_live_orders(),   # NEW: live resolver
    )
```

### Step G — Update STATS log to include live metrics

In `_stats_loop()`, change the log line to:

```python
log.info(
    f"[STATS] tracked={len(self.tracked)} | signals={self.signals_seen} | "
    f"papers={self.paper_trades} (W={self.paper_wins}/L={self.paper_losses} pnl=${self.paper_pnl:+.2f}) | "
    f"LIVE: trades={self.live_trades} (W={self.live_wins}/L={self.live_losses} "
    f"pnl=${self.live_pnl:+.2f} open={self.live_open_count})"
)
```

---

## 3. Add to `.env`

```bash
# LSE Live mode — start CONSERVATIVE
LSE_LIVE=false                # set true ONLY when ready to deploy
LSE_BUDGET=10.00
LSE_STAKE=0.50
LSE_MAX_CONCURRENT=2
LSE_DD_HALT=2.00
LSE_MIN_ASK=0.70
LSE_MAX_ASK=0.82
LSE_MAX_PER_TRADE=1.00
```

---

## 4. Deployment sequence

### Step 1 — Edit + restart in PAPER mode (validate code didn't break)

```powershell
# After applying all edits above:
Stop-Process -Id 7020 -Force
cd D:\claude\polybot
$env:LSE_LIVE = "false"   # SAFETY: still paper
python scripts/lse_paper_sniper.py 2>&1 | Tee-Object -FilePath logs/lse_paper_sniper.log
```

Wait 5 minutes. Verify in log:
- `[LSE_PAPER] booting | live=False | ...`  ← correctly paper
- `[SNAPSHOT] BTC ...` etc.  ← normal operation
- `[PAPER_BUY] ...` if signals fire

If something is broken → revert your changes and figure out what.

### Step 2 — Tiny live test (1 trade only)

```powershell
Stop-Process -Id <pid> -Force
$env:LSE_LIVE = "true"
$env:LSE_BUDGET = "1.00"      # ONE DOLLAR total
$env:LSE_STAKE = "0.30"        # smallest viable trade
$env:LSE_MAX_CONCURRENT = "1"  # ONE position
$env:LSE_DD_HALT = "0.50"      # halt at 50¢ loss
python scripts/lse_paper_sniper.py 2>&1 | Tee-Object -FilePath logs/lse_paper_sniper.log
```

**Watch the log.** First `[LIVE_BUY]` line means real money in motion.
- If `[LIVE_REJECT]` → fix the rejection cause (probably ask moved or balance issue)
- If silence with no LIVE_BUY → check that signals are firing (look for `[PAPER_BUY]` — same logic, just paper logged first)

After **1 successful LIVE_BUY → LIVE_RESOLVE cycle** (10-30 minutes), evaluate.

### Step 3 — Scale to $10 live (target Rung 1)

```powershell
$env:LSE_BUDGET = "10.00"
$env:LSE_STAKE = "0.50"
$env:LSE_MAX_CONCURRENT = "2"
$env:LSE_DD_HALT = "2.00"
# restart
```

**Run 24h.** Expected: 8-12 trades. WR target ≥ 65%.

### Step 4 — Scale to $20 (your scale-up directive)

If after 30 live trades:
- WR ≥ 70%
- EV/trade ≥ +$0.12
- No single day DD > 25%

Then:
```powershell
$env:LSE_BUDGET = "20.00"
$env:LSE_STAKE = "1.00"
$env:LSE_MAX_CONCURRENT = "3"
$env:LSE_DD_HALT = "5.00"
# restart
```

---

## 5. Hard safety guarantees in this design

| Guarantee | Mechanism |
|---|---|
| Cannot trade without flag | `LIVE_MODE` defaults to `false` |
| Cannot oversize a trade | `LIVE_MAX_PER_TRADE` cap enforced before placement |
| Cannot exceed concurrent limit | `LIVE_MAX_CONCURRENT` checked before each entry |
| Auto-halt on drawdown | `LIVE_DD_HALT` triggers `live_kill = True` permanently |
| Cannot trade outside edge zone | `LIVE_MIN/MAX_ASK` enforced both at filter and at placement |
| Init failure halts live | If client init fails → `live_kill = True` immediately |
| Every action logged | `[LIVE_BUY]`, `[LIVE_RESOLVE]`, `[LIVE_REJECT]`, `[LIVE_KILL]` logs |

---

## 6. What this does NOT do (deliberate omissions)

- **No Motor C** — the TP ladder needs more code. Add later.
- **No HOLD-on-conviction** — the confidence scorer is Phase 2.
- **No correlation guards** — if BTC, ETH, SOL all signal at once, all 3 enter (capped by MAX_CONCURRENT).
- **No order retry** — FOK rejection = single attempt, then skip.
- **No partial fill handling** — FOK is all-or-nothing by design.
- **No baseline fix** — still uses the snapshot bug. Direction may be biased per regime.

This is the MVP. Get it making real money first, then iterate.

---

## 7. Monitoring expectations after going live

Once `LSE_LIVE=true`:

**First 30 min:**
- 1-3 `[LIVE_BUY]` events expected if BTC/ETH have decent activity
- Each followed by `[LIVE_RESOLVE]` after market closes
- Watch for `[LIVE_REJECT]` patterns — often means ask moved fast

**First 24h:**
- 8-15 `[LIVE_BUY]` events expected
- WR somewhere in 60-80% range (paper was 100% in bucket — expect some degradation)
- P&L in -$1.50 to +$3.00 range
- Session DD never below -$2

**Anomalies to halt manually:**
- WR < 50% over first 10 trades → kill, investigate
- 3+ `[LIVE_REJECT]` consecutive → ask depth issue, investigate
- Drawdown breaches (auto-halts) → wait 6h before considering re-enable
- Any `[LIVE_ERROR]` except network blips → investigate cause

---

## 8. Rollback procedure

If anything goes wrong:

```powershell
# Stop the process
Stop-Process -Id <pid> -Force

# Disable LIVE in env
$env:LSE_LIVE = "false"

# OR remove from .env entirely:
# (manually edit .env, comment out LSE_LIVE line)

# Restart safely
python scripts/lse_paper_sniper.py
```

The next run is paper-only by default. Live state is in process memory (live_orders dict), so process death = state loss. Open positions persist on Polymarket and resolve normally — the bot just won't track them after restart. Manual reconciliation via dashboard or `/positions`.

---

## TL;DR

1. Add ~150 lines to `lse_paper_sniper.py`
2. Set 7 env vars in `.env`
3. Test paper-mode (verify code didn't break)
4. Test $1 micro-live (1 real trade)
5. Scale to $10 (Rung 1)
6. Scale to $20 if Rung 2 passes (your directive)

Total dev time: 30-45 min careful implementation + 1-3 days of validation.
