"""
smart_redeemer.py — Auto-redeems winning Polymarket positions.

Condition: only executes batch redemption when 2+ positions are queued.
This avoids wasting gas on single redemptions.
"""

import asyncio
import logging
import time
import sys
import os

import aiohttp
from web3 import Web3
from eth_account import Account

# ---------------------------------------------------------------------------
# Support running from any working directory
# ---------------------------------------------------------------------------
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))  # D:/claude/polybot
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(_ROOT, ".env"))

from core.config import CONFIG  # noqa: E402 — after sys.path fixup

# ---------------------------------------------------------------------------
# CTF ABI — only the functions we need
# ---------------------------------------------------------------------------
_CTF_ABI = [
    {
        "name": "redeemPositions",
        "type": "function",
        "inputs": [
            {"name": "collateralToken",    "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId",        "type": "bytes32"},
            {"name": "indexSets",          "type": "uint256[]"},
        ],
        "outputs": [],
        "stateMutability": "nonpayable",
    },
    {
        "name": "payoutDenominator",
        "type": "function",
        "inputs": [{"name": "conditionId", "type": "bytes32"}],
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
    },
]


class SmartRedeemer:
    """
    Auto-redeems winning Polymarket positions.
    Condition: only executes batch redemption when 2+ positions are queued.
    This avoids wasting gas on single redemptions.
    """

    POLL_INTERVAL = 60     # OPT 4: poll every 60s (was 300s) for fast cash liberation
    MIN_BATCH     = 1      # redeem immediately when 1 ready
    MIN_VALUE     = 0.20   # OPT 4: lower min (was 0.50) to catch small Motor C/B winners

    DATA_API   = "https://data-api.polymarket.com"
    RPC_URL    = "https://polygon-bor-rpc.publicnode.com"
    CTF_ADDR   = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"
    COLLATERAL = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"
    EOA        = "0x76622FF6E56d831337c781305772004440980b03"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run(self) -> None:
        """Main loop — polls every POLL_INTERVAL seconds."""
        logging.info("[REDEEMER] SmartRedeemer iniciado (batch >= 2 posiciones)")
        while True:
            try:
                await self._check_and_redeem()
            except Exception as e:
                logging.error(f"[REDEEMER] error en ciclo: {e}")
            await asyncio.sleep(self.POLL_INTERVAL)

    async def redeem_now(self) -> None:
        """
        Bypass MIN_BATCH check — redeem everything in queue immediately.
        Designed for manual / one-shot triggering.
        """
        queue = await self._build_queue()
        if not queue:
            logging.info("[REDEEMER] redeem_now: cola vacía, nada que redimir")
            return
        total = sum(p["size"] * p["curPrice"] for p in queue)
        logging.info(
            f"[REDEEMER] redeem_now: {len(queue)} posición(es) → ${total:.2f} — ejecutando sin esperar MIN_BATCH"
        )
        await self._execute_queue(queue)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _check_and_redeem(self) -> None:
        """
        1. Fetch positions from data-api.
        2. Filter redeemable positions above MIN_VALUE.
        3. If queue >= MIN_BATCH: redeem all; else log and wait.
        """
        queue = await self._build_queue()

        if len(queue) >= self.MIN_BATCH:
            total = sum(p["size"] * p["curPrice"] for p in queue)
            logging.info(
                f"[REDEEMER] {len(queue)} posiciones esperando → batch redeem de ${total:.2f}"
            )
            await self._execute_queue(queue)
        else:
            logging.info(
                f"[REDEEMER] {len(queue)} posición(es) pendientes — "
                f"esperando {self.MIN_BATCH} para batch"
            )
        # Emit state snapshot to dashboard (after queue handling)
        await self._emit_state(queue)

    async def _emit_state(self, ready_queue: list[dict]) -> None:
        """Push redeemer state snapshot to dashboard via ws_broadcaster."""
        try:
            from engine.modules import ws_broadcaster
            url = f"{self.DATA_API}/positions?user={self.EOA}&sizeThreshold=0.01&limit=500"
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
                    "neg_risk":     bool(p.get('negativeRisk', False)),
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
            logging.debug(f"[REDEEMER] _emit_state err: {e}")

    async def _build_queue(self) -> list[dict]:
        """
        Fetch positions and return those that are redeemable above MIN_VALUE.
        Now includes negativeRisk positions (uses same CTF redeemPositions call).
        """
        url = f"{self.DATA_API}/positions?user={self.EOA}&sizeThreshold=0.01&limit=500"
        queue: list[dict] = []

        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status != 200:
                    logging.warning(f"[REDEEMER] data-api returned {resp.status}")
                    return queue
                data = await resp.json()

        positions = data if isinstance(data, list) else data.get("data", [])

        for pos in positions:
            cur_price    = float(pos.get("curPrice", 0))
            size         = float(pos.get("size", 0))
            redeemable   = pos.get("redeemable", False)
            condition_id = pos.get("conditionId", "")
            outcome_idx  = int(pos.get("outcomeIndex", 0))
            title        = pos.get("title", pos.get("question", "unknown"))
            neg_risk     = bool(pos.get("negativeRisk", False))

            value = size * cur_price

            # FIX 2b: also accept positions where on-chain says ready,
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
                        "negativeRisk": neg_risk,
                    }
                )

        return queue

    async def _execute_queue(self, queue: list[dict]) -> None:
        """Redeem each position in the queue sequentially."""
        loop = asyncio.get_event_loop()
        for i, pos in enumerate(queue):
            if i > 0:
                await asyncio.sleep(10)   # 10s gap to avoid nonce conflicts
            await loop.run_in_executor(
                None,
                self._redeem_one,
                pos["conditionId"],
                pos["outcomeIndex"],
                pos["size"],
                pos["title"],
                pos.get("negativeRisk", False),
            )

    def _redeem_one(
        self,
        cond_id_hex: str,
        outcome_index: int,
        size: float,
        title: str,
        neg_risk: bool = False,
    ) -> bool:
        """
        Synchronous CTF redeemPositions call.
        Returns True on success, False otherwise.
        """
        w3   = Web3(Web3.HTTPProvider(self.RPC_URL, request_kwargs={"timeout": 30}))
        acct = Account.from_key(CONFIG.poly_private_key)

        # NegativeRisk positions use the NegRiskAdapter contract
        if neg_risk:
            neg_risk_adapter = "0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296"
            contract_addr = neg_risk_adapter
            logging.info(f"[REDEEMER] Using NegRiskAdapter for '{title[:35]}'")
        else:
            contract_addr = self.CTF_ADDR

        ctf  = w3.eth.contract(
            address=Web3.to_checksum_address(contract_addr),
            abi=_CTF_ABI,
        )

        cid       = bytes.fromhex(cond_id_hex.lstrip("0x").zfill(64))
        index_set = 2 ** outcome_index

        # Confirm oracle has resolved this condition
        try:
            denom = ctf.functions.payoutDenominator(cid).call()
        except Exception as e:
            logging.warning(f"[REDEEMER] payoutDenominator error para '{title[:35]}': {e}")
            return False

        if denom == 0:
            logging.info(f"[REDEEMER] {title[:35]} oracle no confirmado aún")
            return False

        gas_price = int(w3.eth.gas_price * 1.3)
        nonce     = w3.eth.get_transaction_count(acct.address)

        try:
            tx = ctf.functions.redeemPositions(
                Web3.to_checksum_address(self.COLLATERAL),
                b"\x00" * 32,
                cid,
                [index_set],
            ).build_transaction(
                {
                    "from":     acct.address,
                    "nonce":    nonce,
                    "gas":      300_000,
                    "gasPrice": gas_price,
                    "chainId":  137,
                }
            )
        except Exception as e:
            logging.error(f"[REDEEMER] build_transaction falló para '{title[:35]}': {e}")
            return False

        signed  = acct.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        logging.info(
            f"[REDEEMER] TX enviado {title[:35]} → 0x{tx_hash.hex()[:12]}..."
        )

        # Poll for receipt up to 30 seconds
        for _ in range(15):
            time.sleep(2)
            try:
                receipt = w3.eth.get_transaction_receipt(tx_hash)
            except Exception:
                continue
            if receipt is not None:
                if receipt.status == 1:
                    logging.info(f"[REDEEMER] OK ${size:.2f} de '{title[:35]}'")
                    # Emit success event to dashboard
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
                return receipt.status == 1

        logging.warning(f"[REDEEMER] TX no confirmado en 30s para '{title[:35]}'")
        return False
