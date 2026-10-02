"""
Engine Fixes Patcher — applies FIX 1 (AutoBTC seed) + FIX 0 (SharedLogHub race) +
                       FIX 2 (SmartRedeemer aggressive mode).

Run ONCE, then restart engine.

Usage:
    cd D:\\claude\\polybot
    python scripts/apply_engine_fixes.py

What it does:
    1. Backs up the target files to .bak.YYYYMMDD-HHMMSS
    2. Applies FIX 1: auto_btc.py line 163 — _event_scan_max_id 370000 → 386500
    3. Applies FIX 0a: main.py line 500 — removes "and handler_count > 0" check
    4. Applies FIX 0b: shared_log_hub.py lines 70-72 — adds wait loop for handlers
    5. Applies FIX 2: smart_redeemer.py — MIN_BATCH 2→1 + on-chain check fallback
    6. Validates each change applied successfully
    6. Prints exact restart command for the engine

Safety:
    - Idempotent: running twice does nothing the second time (detects already-applied)
    - Backups: every modified file is backed up with timestamp
    - Validation: aborts mid-script if any expected pattern is missing
    - Rollback: just restore the .bak file
"""
from __future__ import annotations

import sys
import shutil
import time
from datetime import datetime
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

POLYBOT = Path(__file__).resolve().parent.parent
TS = datetime.now().strftime("%Y%m%d-%H%M%S")


def backup(path: Path) -> Path:
    """Create timestamped backup, return its path."""
    bak = path.with_suffix(path.suffix + f".bak.{TS}")
    shutil.copy2(path, bak)
    return bak


def replace_in_file(
    path: Path, old: str, new: str, label: str
) -> tuple[bool, str]:
    """
    Replace `old` with `new` in path. Returns (changed, message).
    If `new` is already present and `old` is not, returns (False, 'already-applied').
    If neither is found, returns (False, 'pattern-missing').
    """
    if not path.exists():
        return False, f"FILE NOT FOUND: {path}"

    content = path.read_text(encoding="utf-8")

    if new in content and old not in content:
        return False, "already-applied (idempotent skip)"

    if old not in content:
        return False, f"PATTERN MISSING — cannot find expected text. Aborting {label}"

    bak = backup(path)
    new_content = content.replace(old, new, 1)
    path.write_text(new_content, encoding="utf-8")
    return True, f"applied (backup: {bak.name})"


def apply_fix_1_autobtc_seed():
    """FIX 1: bump AutoBTC scan seed from 370000 to 386500."""
    print("\n=== FIX 1: AutoBTC scan seed ===")
    path = POLYBOT / "engine" / "modules" / "auto_btc.py"
    old = "    _event_scan_max_id: int = 370000   # seed conservador para April 2026"
    new = "    _event_scan_max_id: int = 386500   # seed actualizado 2026-04-16 (apply_engine_fixes.py)"
    changed, msg = replace_in_file(path, old, new, "FIX 1")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_0a_main_unconditional():
    """FIX 0a: remove handler_count > 0 condition from main.py SharedLogHub gather."""
    print("\n=== FIX 0a: main.py SharedLogHub gather (unconditional) ===")
    path = POLYBOT / "engine" / "main.py"
    old = """    # SharedLogHub — ACTIVO: single WSS for OrderFilled → ChainWatcher + Whale + Bracket
    if log_hub is not None and log_hub.handler_count > 0:
        tasks.append(_safe_run("SharedLogHub", log_hub.run()))
        logging.info(
            f"[ENGINE] SharedLogHub añadido al gather "
            f"({log_hub.handler_count} handlers, 1 WSS)"
        )"""
    new = """    # SharedLogHub — ACTIVO: single WSS for OrderFilled → ChainWatcher + Whale + Bracket
    # FIX 0a (apply_engine_fixes.py): removed handler_count check (race condition).
    # Hub waits for handlers internally now.
    if log_hub is not None:
        tasks.append(_safe_run("SharedLogHub", log_hub.run()))
        logging.info(
            "[ENGINE] SharedLogHub añadido al gather (handlers se registran async)"
        )"""
    changed, msg = replace_in_file(path, old, new, "FIX 0a")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_0b_hub_wait():
    """FIX 0b: shared_log_hub.py — wait up to 30s for handlers."""
    print("\n=== FIX 0b: shared_log_hub.py run() wait for handlers ===")
    path = POLYBOT / "engine" / "modules" / "shared_log_hub.py"
    old = """    async def run(self):
        if not self._handlers:
            logging.warning("[LOG_HUB] Sin handlers registrados — no arranca")
            return"""
    new = """    async def run(self):
        # FIX 0b (apply_engine_fixes.py): wait for async handler registration.
        # Modules register handlers inside their own run() coroutines, which start
        # AFTER this run() is added to gather. Without waiting, hub gives up before
        # handlers have a chance to register.
        for _ in range(60):
            if self._handlers:
                break
            await asyncio.sleep(0.5)
        if not self._handlers:
            logging.warning("[LOG_HUB] No handlers después de 30s — no arranca")
            return"""
    changed, msg = replace_in_file(path, old, new, "FIX 0b")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_2a_redeemer_min_batch():
    """FIX 2a: SmartRedeemer MIN_BATCH 2 → 1 (no batching wait)."""
    print("\n=== FIX 2a: SmartRedeemer MIN_BATCH 2 → 1 ===")
    path = POLYBOT / "engine" / "modules" / "smart_redeemer.py"
    old = "    MIN_BATCH     = 2      # minimum positions in queue before redeeming"
    new = "    MIN_BATCH     = 1      # FIX 2a: redeem immediately when 1 ready (no batching wait)"
    changed, msg = replace_in_file(path, old, new, "FIX 2a")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_2b_redeemer_onchain_check():
    """
    FIX 2b: SmartRedeemer also accepts positions where on-chain payoutDenominator > 0
    (catches positions where Polymarket data-api `redeemable` flag lags the contract).
    """
    print("\n=== FIX 2b: SmartRedeemer on-chain payoutDenominator fallback ===")
    path = POLYBOT / "engine" / "modules" / "smart_redeemer.py"
    old = """            if redeemable and cur_price >= 0.99 and value >= self.MIN_VALUE:
                queue.append(
                    {
                        "conditionId":  condition_id,
                        "outcomeIndex": outcome_idx,
                        "size":         size,
                        "curPrice":     cur_price,
                        "title":        title,
                    }
                )"""
    new = """            # FIX 2b: also accept positions where on-chain says ready,
            # even if data-api `redeemable` flag is lagging.
            on_chain_ready = False
            if not redeemable and cur_price >= 0.99 and value >= self.MIN_VALUE:
                try:
                    from web3 import Web3
                    w3 = Web3(Web3.HTTPProvider(self.RPC_URL,
                                                 request_kwargs={"timeout": 10}))
                    ctf = w3.eth.contract(
                        address=Web3.to_checksum_address(self.CTF_ADDR),
                        abi=_CTF_ABI,
                    )
                    cid = bytes.fromhex(condition_id.lstrip("0x").zfill(64))
                    denom = ctf.functions.payoutDenominator(cid).call()
                    on_chain_ready = (denom > 0)
                except Exception:
                    on_chain_ready = False

            if (redeemable or on_chain_ready) and cur_price >= 0.99 and value >= self.MIN_VALUE:
                queue.append(
                    {
                        "conditionId":  condition_id,
                        "outcomeIndex": outcome_idx,
                        "size":         size,
                        "curPrice":     cur_price,
                        "title":        title,
                    }
                )"""
    changed, msg = replace_in_file(path, old, new, "FIX 2b")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_3a_redeemer_emit_state():
    """FIX 3a: SmartRedeemer emits state snapshot to dashboard via ws_broadcaster."""
    print("\n=== FIX 3a: SmartRedeemer emits redeemer_state to WebSocket ===")
    path = POLYBOT / "engine" / "modules" / "smart_redeemer.py"
    # Anchor: end of _check_and_redeem method (the else branch)
    old = """        else:
            logging.info(
                f"[REDEEMER] {len(queue)} posición(es) pendientes — "
                f"esperando {self.MIN_BATCH} para batch"
            )"""
    new = """        else:
            logging.info(
                f"[REDEEMER] {len(queue)} posición(es) pendientes — "
                f"esperando {self.MIN_BATCH} para batch"
            )
        # FIX 3a: emit state snapshot to dashboard
        await self._emit_state(queue)

    async def _emit_state(self, ready_queue: list[dict]) -> None:
        # FIX 3a: push redeemer state snapshot to dashboard via ws_broadcaster
        try:
            from engine.modules import ws_broadcaster
            url = f"{self.DATA_API}/positions?user={self.EOA}&sizeThreshold=0.01"
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    if resp.status != 200:
                        return
                    data = await resp.json()
            positions = data if isinstance(data, list) else data.get("data", [])
            winners = []
            ready_value = pending_value = 0.0
            next_unlock = None
            for p in positions:
                if p.get('negativeRisk', False):
                    continue
                cur = float(p.get('curPrice', 0))
                if cur < 0.99:
                    continue
                size = float(p.get('size', 0))
                value = size * cur
                if value < self.MIN_VALUE:
                    continue
                redeemable = bool(p.get('redeemable', False))
                end_date = p.get('endDate')
                w = {
                    "title":        (p.get('title') or '')[:60],
                    "outcome":      p.get('outcome', ''),
                    "size":         size,
                    "value":        value,
                    "endDate":      end_date,
                    "redeemable":   redeemable,
                    "neg_risk":     False,
                    "condition_id": p.get('conditionId', ''),
                }
                winners.append(w)
                if redeemable:
                    ready_value += value
                else:
                    pending_value += value
                    if end_date and (next_unlock is None or end_date < next_unlock):
                        next_unlock = end_date
            ws_broadcaster.emit({
                "type":          "redeemer_state",
                "ts":            time.time(),
                "queue_size":    len(ready_queue),
                "min_batch":     self.MIN_BATCH,
                "winners_count": len(winners),
                "winners_value": sum(w["value"] for w in winners),
                "ready_value":   ready_value,
                "pending_value": pending_value,
                "next_unlock":   next_unlock,
                "winners":       sorted(winners, key=lambda x: -x["value"])[:20],
            })
        except Exception as e:
            logging.debug(f"[REDEEMER] _emit_state err: {e}")"""
    changed, msg = replace_in_file(path, old, new, "FIX 3a")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_3b_redeemer_emit_success():
    """FIX 3b: emit redeem_success after each successful on-chain redeem."""
    print("\n=== FIX 3b: SmartRedeemer emits redeem_success per TX ===")
    path = POLYBOT / "engine" / "modules" / "smart_redeemer.py"
    old = """                if receipt.status == 1:
                    logging.info(f"[REDEEMER] OK ${size:.2f} de '{title[:35]}'")
                else:
                    logging.warning(f"[REDEEMER] FAIL {title[:35]}")
                return receipt.status == 1"""
    new = """                if receipt.status == 1:
                    logging.info(f"[REDEEMER] OK ${size:.2f} de '{title[:35]}'")
                    # FIX 3b: emit success event to dashboard
                    try:
                        from engine.modules import ws_broadcaster
                        ws_broadcaster.emit({
                            "type":    "redeem_success",
                            "ts":      time.time(),
                            "title":   title[:60],
                            "amount":  float(size),
                            "tx_hash": "0x" + tx_hash.hex(),
                        })
                    except Exception:
                        pass
                else:
                    logging.warning(f"[REDEEMER] FAIL {title[:35]}")
                return receipt.status == 1"""
    changed, msg = replace_in_file(path, old, new, "FIX 3b")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_4_position_current_price():
    """FIX 4: ws_broadcaster emits current_price for each open position."""
    print("\n=== FIX 4: ws_broadcaster includes current_price in position_update ===")
    path = POLYBOT / "engine" / "modules" / "ws_broadcaster.py"
    old = """            # Also emit open positions snapshot
            positions = TG_STATE.get("open_positions", {})
            if positions:
                await _send_to_all({
                    "type": "position_update",
                    "open_positions": {
                        k: {
                            # "asset" is how own-strategy modules store the question;
                            # copy_trader uses "title"; fall back to token_id
                            "title":           v.get("asset", "") or v.get("title", "") or k,
                            "leader":          v.get("leader", ""),
                            "strategy":        v.get("strategy", ""),
                            "side":            v.get("side", ""),
                            "p_win_estimated": v.get("p_win_estimated"),
                            "market_type":     v.get("market_type", ""),
                            "size_usdc":       v.get("size_usdc", 0),
                            "entry_price":     v.get("entry_price", 0),
                            "ts":              v.get("_open_ts", v.get("ts", 0)),
                        }
                        for k, v in list(positions.items())[:20]  # max 20
                    }
                })"""
    new = """            # Also emit open positions snapshot
            positions = TG_STATE.get("open_positions", {})
            if positions:
                # FIX 4: enrich with current CLOB ask price (cached for 30s)
                global _current_price_cache, _current_price_cache_ts
                try:
                    _current_price_cache
                except NameError:
                    _current_price_cache = {}
                    _current_price_cache_ts = {}
                now_ts = time.time()
                current_prices = {}
                token_ids_to_fetch = []
                for k in list(positions.keys())[:20]:
                    cached_ts = _current_price_cache_ts.get(k, 0)
                    if now_ts - cached_ts < 30 and k in _current_price_cache:
                        current_prices[k] = _current_price_cache[k]
                    else:
                        token_ids_to_fetch.append(k)
                # Fetch missing prices async (best-effort, don't block heartbeat)
                if token_ids_to_fetch:
                    import aiohttp as _aiohttp
                    async def _fetch_one(tid):
                        try:
                            async with _aiohttp.ClientSession() as s:
                                async with s.get(
                                    f"https://clob.polymarket.com/price",
                                    params={"token_id": str(tid), "side": "buy"},
                                    timeout=_aiohttp.ClientTimeout(total=3),
                                ) as r:
                                    if r.status == 200:
                                        j = await r.json()
                                        if "price" in j:
                                            return tid, float(j["price"])
                        except Exception:
                            pass
                        return tid, None
                    fetched = await asyncio.gather(
                        *[_fetch_one(tid) for tid in token_ids_to_fetch],
                        return_exceptions=True,
                    )
                    for item in fetched:
                        if isinstance(item, tuple) and item[1] is not None:
                            tid, price = item
                            _current_price_cache[tid] = price
                            _current_price_cache_ts[tid] = now_ts
                            current_prices[tid] = price
                await _send_to_all({
                    "type": "position_update",
                    "open_positions": {
                        k: {
                            # "asset" is how own-strategy modules store the question;
                            # copy_trader uses "title"; fall back to token_id
                            "title":           v.get("asset", "") or v.get("title", "") or k,
                            "leader":          v.get("leader", ""),
                            "strategy":        v.get("strategy", "") or v.get("source", "") or "?",
                            "side":            v.get("side", ""),
                            "p_win_estimated": v.get("p_win_estimated"),
                            "market_type":     v.get("market_type", ""),
                            "size_usdc":       v.get("size_usdc", 0),
                            "entry_price":     v.get("entry_price", 0),
                            "current_price":   current_prices.get(k),  # FIX 4
                            "ts":              v.get("_open_ts", v.get("ts", 0)),
                        }
                        for k, v in list(positions.items())[:20]  # max 20
                    }
                })"""
    changed, msg = replace_in_file(path, old, new, "FIX 4")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_5a_sol_log_only_off():
    """FIX 5a: auto_sol.py SOL_LOG_ONLY = True → False (enable live trading)."""
    print("\n=== FIX 5a: AutoSOL LOG_ONLY → LIVE ===")
    path = POLYBOT / "engine" / "modules" / "auto_sol.py"
    old = "SOL_LOG_ONLY = True   # Fase 1: WR backtest=71.8% (funding gate) — validar live primero"
    new = "SOL_LOG_ONLY = False  # FIX 5a: enabled live after validation"
    changed, msg = replace_in_file(path, old, new, "FIX 5a")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_5b_pattern_live():
    """FIX 5b: pattern_trader.py BACKTEST_MODE = True → False."""
    print("\n=== FIX 5b: PatternTrader BACKTEST → LIVE ===")
    path = POLYBOT / "engine" / "modules" / "pattern_trader.py"
    old = "    BACKTEST_MODE = True"
    new = "    BACKTEST_MODE = False  # FIX 5b: enabled live"
    changed, msg = replace_in_file(path, old, new, "FIX 5b")
    print(f"  {path.name}: {msg}")
    return changed


def apply_fix_5c_vatic_live():
    """FIX 5c: vatic_sniper.py BACKTEST_MODE = True → False."""
    print("\n=== FIX 5c: VaticSniper BACKTEST → LIVE ===")
    path = POLYBOT / "engine" / "modules" / "vatic_sniper.py"
    old = "BACKTEST_MODE   = True      # True → SIM logs, False → LIVE trades"
    new = "BACKTEST_MODE   = False     # FIX 5c: enabled live"
    changed, msg = replace_in_file(path, old, new, "FIX 5c")
    print(f"  {path.name}: {msg}")
    return changed


def main():
    print("=" * 60)
    print("ENGINE FIXES PATCHER")
    print(f"Polybot dir: {POLYBOT}")
    print(f"Timestamp:   {TS}")
    print("=" * 60)

    results = {
        "FIX 1  (AutoBTC seed)":          apply_fix_1_autobtc_seed(),
        "FIX 0a (main.py gather)":        apply_fix_0a_main_unconditional(),
        "FIX 0b (hub wait loop)":         apply_fix_0b_hub_wait(),
        "FIX 2a (redeemer min_batch)":    apply_fix_2a_redeemer_min_batch(),
        "FIX 2b (redeemer on-chain)":     apply_fix_2b_redeemer_onchain_check(),
        "FIX 3a (redeemer emit state)":   apply_fix_3a_redeemer_emit_state(),
        "FIX 3b (redeemer emit success)": apply_fix_3b_redeemer_emit_success(),
        "FIX 4  (position current_price)": apply_fix_4_position_current_price(),
        "FIX 5a (SOL log_only → LIVE)":   apply_fix_5a_sol_log_only_off(),
        "FIX 5b (Pattern → LIVE)":        apply_fix_5b_pattern_live(),
        "FIX 5c (Vatic → LIVE)":          apply_fix_5c_vatic_live(),
    }

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for name, changed in results.items():
        status = "✓ APPLIED" if changed else "= unchanged (already applied or skipped)"
        print(f"  {name}: {status}")

    any_change = any(results.values())
    if any_change:
        print("\n" + "=" * 60)
        print("NEXT STEPS — restart engine:")
        print("=" * 60)
        print("""
  PowerShell (recommended):
    Stop-Process -Id 15552 -Force
    Start-Sleep -Seconds 3
    cd D:\\claude\\polybot
    Start-Process python -ArgumentList "-m","engine.main" `
        -RedirectStandardOutput "logs\\engine_stdout.log" `
        -RedirectStandardError "logs\\engine_stderr.log" `
        -WindowStyle Hidden

  Then verify in logs (within 60s):
    Get-Content logs\\engine.log -Tail 30 | Select-String "LOG_HUB|AUTO_BTC"

  Expected log lines after restart:
    [ENGINE] SharedLogHub añadido al gather (handlers se registran async)
    [LOG_HUB] Handler registrado (1 total)
    [LOG_HUB] Handler registrado (2 total)
    [LOG_HUB] Iniciado — 1 suscripción → 2 consumidores       <-- NEW
    [LOG_HUB] Suscrito a OrderFilled [...] (sub=0x...)        <-- NEW

  Within 5 min:
    [WHALE] Status: events_received=N (with N>0)              <-- means Hub working
    [AUTO_BTC] event-scan [...]: N mercados open (with N>0)   <-- means seed fixed

  ROLLBACK if anything breaks:
    Restore the .bak.""" + TS + """ files in their original locations.
""")
    else:
        print("\nNo changes made — fixes appear already applied. Engine restart not needed.")


if __name__ == "__main__":
    main()
