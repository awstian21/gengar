"""
Global budget coordinator — prevents over-deployment across modules.
All strategy modules import get_global_budget() and call reserve()/release().
"""
import asyncio
import logging
import time


class GlobalBudget:
    def __init__(self, total_usdc: float = 180.0):
        self._total   = total_usdc
        self._slots: dict[str, dict] = {}  # trade_id -> {module, amount, ts}
        self._lock    = asyncio.Lock()

    def set_total(self, amount: float):
        self._total = amount

    async def deployed(self) -> float:
        async with self._lock:
            return sum(s["amount"] for s in self._slots.values())

    async def remaining(self) -> float:
        return max(0.0, self._total - await self.deployed())

    async def reserve(self, trade_id: str, amount: float, module: str) -> bool:
        """Returns True if reservation succeeded, False if insufficient budget."""
        async with self._lock:
            dep = sum(s["amount"] for s in self._slots.values())
            if dep + amount > self._total + 0.01:  # 1-cent tolerance
                logging.info(
                    f"[GLOBAL_BUDGET] {module} quiere ${amount:.2f} "
                    f"pero deployed=${dep:.2f}/{self._total:.2f} — BLOQUEADO"
                )
                return False
            self._slots[trade_id] = {"module": module, "amount": amount, "ts": time.time()}
            logging.info(
                f"[GLOBAL_BUDGET] {module} reservó ${amount:.2f} | "
                f"deployed=${dep+amount:.2f}/{self._total:.2f}"
            )
            return True

    async def release(self, trade_id: str):
        async with self._lock:
            if trade_id in self._slots:
                s = self._slots.pop(trade_id)
                dep = sum(x["amount"] for x in self._slots.values())
                logging.info(
                    f"[GLOBAL_BUDGET] {s['module']} liberó ${s['amount']:.2f} | "
                    f"deployed=${dep:.2f}/{self._total:.2f}"
                )

    def status(self) -> dict:
        dep = sum(s["amount"] for s in self._slots.values())
        return {
            "total":     self._total,
            "deployed":  round(dep, 2),
            "remaining": round(max(0.0, self._total - dep), 2),
            "positions": len(self._slots),
            "by_module": {
                m: round(sum(s["amount"] for s in self._slots.values() if s["module"] == m), 2)
                for m in set(s["module"] for s in self._slots.values())
            },
        }


_budget: GlobalBudget | None = None


def get_global_budget(total: float = 180.0) -> GlobalBudget:
    global _budget
    if _budget is None:
        _budget = GlobalBudget(total)
    return _budget
