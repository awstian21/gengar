"""Best-effort Telegram alerts independent from the local Redis event bus."""

from __future__ import annotations

import asyncio
import logging

import aiohttp


def format_trade_opened(data: dict) -> str:
    mode = str(data.get("execution_mode") or "UNCLASSIFIED").upper()
    signal = str(data.get("signal") or "?")
    market = str(data.get("market_slug") or "?")
    return (
        f"AUTO_BTC | {mode} | APERTURA\n"
        f"{data.get('asset', '?')[:80]}\n"
        f"Dir: {data.get('direction', '?')} | ${float(data.get('size_usdc', 0)):.2f}\n"
        f"Entrada: {float(data.get('entry_price', 0)):.3f}\n"
        f"Señal: {signal} | Mercado: {market}"
    )


def format_trade_closed(data: dict) -> str:
    pnl = float(data.get("pnl_usdc", 0))
    result = "WIN" if pnl >= 0 else "LOSS"
    sign = "+" if pnl >= 0 else ""
    mode = str(data.get("execution_mode") or "UNCLASSIFIED").upper()
    pnl_label = "PnL simulado" if mode == "PAPER" else "PnL de resolución"
    signal = str(data.get("signal") or "?")
    market = str(data.get("market_slug") or "?")
    return (
        f"AUTO_BTC | {mode} | {result}\n"
        f"{data.get('asset', '?')[:80]}\n"
        f"Dir: {data.get('direction', '?')} | {pnl_label}: {sign}${pnl:.2f}\n"
        f"Señal: {signal} | Mercado: {market}"
    )


async def _send(text: str) -> bool:
    """Send one alert without logging tokens, chat ids, or payload secrets."""
    try:
        from core.config import CONFIG

        url = f"https://api.telegram.org/bot{CONFIG.telegram_token}/sendMessage"
        timeout = aiohttp.ClientTimeout(total=4)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json={"chat_id": CONFIG.telegram_chat_id, "text": text}) as response:
                if response.status != 200:
                    logging.warning("[TELEGRAM] alert rejected (HTTP %s)", response.status)
                    return False
        return True
    except Exception as error:
        logging.warning("[TELEGRAM] alert delivery failed: %s", type(error).__name__)
        return False


def notify_trade_opened(data: dict) -> asyncio.Task:
    return asyncio.create_task(_send(format_trade_opened(data)))


def notify_trade_closed(data: dict) -> asyncio.Task:
    return asyncio.create_task(_send(format_trade_closed(data)))
