"""Pure metrics used by the credential-free copy observer."""

from typing import Optional


MAX_PAPER_COPY_LATENCY_S = 2.0
MAX_PAPER_COPY_SLIPPAGE = 0.02
_WEATHER_MARKERS = ("temperature", "rainfall", "snowfall", "weather in")


def best_book_price(book: dict, side: str) -> Optional[float]:
    levels = book.get("asks" if side.upper() == "BUY" else "bids", [])
    prices = []
    for level in levels:
        try:
            prices.append(float(level["price"]))
        except (KeyError, TypeError, ValueError):
            continue
    if not prices:
        return None
    return min(prices) if side.upper() == "BUY" else max(prices)


def copy_slippage(side: str, leader_price: float, copy_price: float) -> float:
    if leader_price <= 0:
        return 0.0
    direction = 1.0 if side.upper() == "BUY" else -1.0
    return direction * (copy_price - leader_price) / leader_price


def assess_copy_executability(
    *, source: str, latency_s: Optional[float], slippage: Optional[float]
) -> str:
    """Classify a paper observation without granting live execution permission."""
    if source != "polygon_order_filled_wss":
        return "observe_rest"
    if latency_s is None:
        return "observe_latency_unmeasured"
    if latency_s > MAX_PAPER_COPY_LATENCY_S:
        return "reject_latency"
    if slippage is None:
        return "reject_missing_price"
    if slippage > MAX_PAPER_COPY_SLIPPAGE:
        return "reject_slippage"
    return "paper_candidate"


def is_weather_market(title: str) -> bool:
    """Keep the weather shadow stream out of unrelated sports/news bets."""
    lowered = title.lower()
    return any(marker in lowered for marker in _WEATHER_MARKERS)


def wss_fast_path_active(log_text: str) -> bool:
    """Detect a successfully established filtered OrderFilled subscription."""
    return "[LOG_HUB] Filtered subs [" in log_text
