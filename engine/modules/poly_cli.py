"""
poly_cli.py — Wrapper for Polymarket CLI (Rust tool)
Used for: price history, market search, portfolio data
NOT used for: trading (py_clob_client handles that)

Install CLI:
  Windows: Download from https://github.com/Polymarket/polymarket-cli/releases
  Or build: cargo install --git https://github.com/Polymarket/polymarket-cli

Usage example:
  from engine.modules.poly_cli import poly_cli
  history = await poly_cli.price_history(token_id, interval="1m", fidelity=100)
"""

import asyncio
import json
import logging
import subprocess
from typing import Optional


CLI_BINARY = "polymarket"  # Assumes CLI is in PATH


class PolymarketCLI:
    def __init__(self, binary: str = CLI_BINARY):
        self.binary = binary
        self._available: Optional[bool] = None

    def is_available(self) -> bool:
        """Check if CLI is installed and responds."""
        if self._available is None:
            try:
                result = subprocess.run(
                    [self.binary, "status", "--output", "json"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self._available = result.returncode == 0
            except (FileNotFoundError, subprocess.TimeoutExpired):
                self._available = False
                logging.info("[POLY_CLI] CLI not installed — using py_clob_client only")
        return self._available

    async def _run(self, *args: str) -> Optional[dict | list]:
        """Run CLI command asynchronously and return parsed JSON output."""
        if not self.is_available():
            return None
        try:
            proc = await asyncio.create_subprocess_exec(
                self.binary,
                *args,
                "--output",
                "json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15)
            if proc.returncode != 0:
                logging.debug(f"[POLY_CLI] Error: {stderr.decode()[:200]}")
                return None
            return json.loads(stdout.decode())
        except asyncio.TimeoutError:
            logging.debug("[POLY_CLI] Command timed out")
            return None
        except json.JSONDecodeError as e:
            logging.debug(f"[POLY_CLI] JSON parse error: {e}")
            return None
        except Exception as e:
            logging.debug(f"[POLY_CLI] Command failed: {e}")
            return None

    async def price_history(
        self,
        token_id: str,
        interval: str = "1m",
        fidelity: int = 100,
    ) -> Optional[list]:
        """
        Get price history for a token.

        interval: "1m", "1h", "6h", "1d", "1w", "max"
        fidelity: number of data points to return
        Returns list of {"t": timestamp, "p": price} dicts, or None if unavailable.
        """
        result = await self._run(
            "clob",
            "price-history",
            "--token-id",
            token_id,
            "--interval",
            interval,
            "--fidelity",
            str(fidelity),
        )
        if result is None:
            return None
        if isinstance(result, list):
            return result
        if isinstance(result, dict) and "history" in result:
            return result["history"]
        return None

    async def market_search(self, query: str) -> Optional[list]:
        """Search markets by keyword. Returns list of market dicts or None."""
        result = await self._run("markets", "search", "--query", query)
        if isinstance(result, list):
            return result
        return None

    async def get_positions(self, wallet: str) -> Optional[list]:
        """Get current open positions for a wallet address."""
        result = await self._run("data", "positions", "--user", wallet)
        if isinstance(result, list):
            return result
        return None

    async def redeem_position(
        self, token_id: str, dry_run: bool = True
    ) -> Optional[dict]:
        """
        Redeem a winning position.

        dry_run=True (default): logs the call, does not execute — safe for testing.
        Use dry_run=False only when you intend to actually redeem.
        Fallback for profit_monitor if that module fails.
        """
        if dry_run:
            logging.info(
                f"[POLY_CLI] DRY_RUN redeem {token_id[:20]}... "
                f"(set dry_run=False to execute)"
            )
            return None
        result = await self._run("ctf", "redeem", "--token-id", token_id)
        if isinstance(result, dict):
            return result
        return None

    async def get_balance(self) -> Optional[dict]:
        """Get wallet USDC balance from the CLI."""
        result = await self._run("clob", "balance")
        if isinstance(result, dict):
            return result
        return None


# Module-level singleton — import and use directly:
#   from engine.modules.poly_cli import poly_cli
poly_cli = PolymarketCLI()
