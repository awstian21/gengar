"""
Force redeem usando conditionIds de /trades recientes (bypass /positions lag).

Para cada trade BUY de las últimas 24h:
  1. Get conditionId + outcome
  2. Check on-chain si oracle resolvió (payoutDenominator > 0)
  3. Call CTF.redeemPositions() si ganó

Uso:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\redeem_recent_trades.py
"""
from __future__ import annotations
import logging
import os
import sys
import time
from datetime import datetime, timezone

import requests
from eth_account import Account
from web3 import Web3

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config import CONFIG
from engine.modules.smart_redeemer import SmartRedeemer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
log = logging.getLogger("RedeemRecent")

DATA_API = "https://data-api.polymarket.com"
EOA = Account.from_key(CONFIG.poly_private_key).address


def main():
    log.info(f"EOA: {EOA}")

    # Fetch recent trades (BUYs, last 24h)
    trades = requests.get(f"{DATA_API}/trades",
                          params={"user": EOA, "limit": 50},
                          timeout=20).json()
    cutoff = time.time() - 36 * 3600  # 36h
    recent_buys = [t for t in trades if t.get("side") == "BUY"
                   and (t.get("timestamp", 0) or 0) > cutoff]

    # Deduplicate by (conditionId, outcomeIndex)
    seen = set()
    unique_pos = []
    for t in recent_buys:
        cid = t.get("conditionId")
        # outcome_index: 'Up'=0, 'Down'=1 (based on Polymarket standard)
        outcome = (t.get("outcome", "") or "").lower()
        idx = 0 if outcome in ("up", "yes") else 1
        key = (cid, idx)
        if key in seen or not cid:
            continue
        seen.add(key)
        unique_pos.append({
            "conditionId": cid,
            "outcomeIndex": idx,
            "title": t.get("title", ""),
            "side": t.get("outcome", ""),
            "neg_risk": False,  # btc/eth/sol-updown are NOT neg-risk
            "size": float(t.get("size", 0) or 0),
        })

    log.info(f"Recent unique positions (last 36h): {len(unique_pos)}")

    # Init redeemer to reuse its _redeem_one method
    r = SmartRedeemer()
    w3 = Web3(Web3.HTTPProvider(r.RPC_URL, request_kwargs={"timeout": 30}))

    # Load CTF ABI from smart_redeemer
    from engine.modules.smart_redeemer import _CTF_ABI
    ctf = w3.eth.contract(address=Web3.to_checksum_address(r.CTF_ADDR), abi=_CTF_ABI)

    redeemed = 0
    failed = 0
    skipped = 0
    acct = Account.from_key(CONFIG.poly_private_key)

    for p in unique_pos:
        cid_bytes = bytes.fromhex(p["conditionId"].lstrip("0x").zfill(64))
        try:
            denom = ctf.functions.payoutDenominator(cid_bytes).call()
        except Exception as e:
            log.warning(f"[skip] oracle check fallo {p['title'][:40]}: {e}")
            skipped += 1
            continue

        if denom == 0:
            log.info(f"[skip] {p['title'][:40]} — oracle aún NO resolvió")
            skipped += 1
            continue

        # Check actual CTF balance for this outcome_index
        # positionId = keccak256(collateral + collectionId)
        # Easier: just attempt redeem; if balance=0 (side perdedor), tx no-op (gas wasted pero no daña)
        log.info(f"[try] {p['title'][:45]} side={p['side']} idx={p['outcomeIndex']}")

        # Use redeemer's method (sync)
        success = r._redeem_one(
            cond_id_hex=p["conditionId"],
            outcome_index=p["outcomeIndex"],
            size=p["size"],
            title=p["title"],
            neg_risk=p["neg_risk"],
        )
        if success:
            redeemed += 1
        else:
            failed += 1
        time.sleep(5)  # gap between redeems

    log.info(f"Done. Redeemed={redeemed} failed={failed} skipped={skipped}")


if __name__ == "__main__":
    main()
