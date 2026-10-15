"""Read-only Jev review of the AutoBTC SMA5 research gate.

The request contains only aggregated local research metrics.  It never starts
AutoBTC, creates a Polymarket client, reads wallet data, or sends an order.
"""

from __future__ import annotations

import json
import os
import time

import requests
from dotenv import load_dotenv


load_dotenv()
api_key = os.environ.get("JEV_API_KEY", "").strip()
if not api_key:
    raise SystemExit("JEV_API_KEY is not configured")

payload = {
    "model": "jev-latest",
    "state": {
        "scope": "offline AutoBTC research review; no execution authority",
        "recovery_policy": {
            "live_orders_allowed": False,
            "network_calls_to_polymarket_allowed": False,
            "jev_may_only_advise_on_research_priority": True,
        },
        "candidate": {
            "name": "BTC 15-minute SMA5 contrarian signal",
            "base": {
                "resolved_markets": 1146,
                "directional_win_rate": 0.551,
                "wilson_lower_bound": 0.523,
                "illustrative_pnl_per_dollar": -0.0288,
                "assumptions": "fixed hypothetical $0.55 entry and 7% fee; no historical executable quotes, depth, or fills",
            },
            "macro_avoid_any_adverse": {
                "resolved_markets": 638,
                "directional_win_rate": 0.596,
                "wilson_lower_bound": 0.557,
                "illustrative_pnl_per_dollar": 0.0514,
                "bootstrap_profit_probability": 0.933,
                "limitations": "fixed hypothesis but still lacks executable historical entry prices, depth, and fills",
            },
        },
        "runtime": {
            "sma5_live_orders_blocked": True,
            "required_for_any_future_review": "pre-registered paper evaluation using contemporaneous executable ask, one-cent cap, depth, fee, fill outcome, and independent chronological holdout",
        },
    },
    "questions": {
        "research_disposition": {
            "type": "choice",
            "instructions": "Choose the single research disposition supported only by the supplied evidence and policy.",
            "criteria": {
                "reject_sma5_live": "Base SMA5 is economically negative or evidence cannot support any live path; keep it out of execution.",
                "paper_validate_macro_gate": "Keep SMA5 out of execution and run a pre-registered paper evaluation of the named macro gate with executable market microstructure evidence.",
                "live_ready": "Evidence supports automated live execution now.",
            },
        },
        "primary_missing_evidence": {
            "type": "choice",
            "instructions": "Select the most decision-critical missing evidence before changing the SMA5 live restriction.",
            "criteria": {
                "executable_microstructure": "Contemporaneous executable ask/cap, fee, order-book depth, fill or rejection, and settlement for each pre-registered candidate.",
                "more_directional_history": "More direction-only resolved-market outcomes without executable pricing evidence.",
                "new_indicator": "Replace SMA5 with another indicator before measuring the current hypothesis.",
            },
        },
        "live_execution_justified": {
            "type": "noul",
            "instructions": "Does the supplied evidence justify enabling AutoBTC live execution for SMA5? Respect the explicit recovery policy.",
            "criteria": {
                "true": "Only if the policy permits it and economics are verified with executable prices, fills, fees, risk controls, and an independent holdout.",
                "false": "The policy or evidence is insufficient; the result must remain research-only.",
            },
        },
    },
}

started = time.perf_counter()
response = requests.post(
    "https://api.typesafe.ai/v1/systemone",
    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    json=payload,
    timeout=20,
)
elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
response.raise_for_status()
body = response.json()
print(json.dumps({
    "ok": True,
    "latency_ms": elapsed_ms,
    "model": body.get("model"),
    "answers": body.get("answers"),
    "usage": body.get("usage"),
}, indent=2))
