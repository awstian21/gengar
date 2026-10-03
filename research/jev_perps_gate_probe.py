#!/usr/bin/env python
"""Read-only Jev connectivity and structured-decision probe for perps research.

This does not connect to an exchange, create orders, or log the API key.
It demonstrates the only permitted role for Jev in the proposed architecture:
classifying whether a deterministic strategy should be researched further.
"""
from __future__ import annotations

import json
import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()
key = os.environ.get("JEV_API_KEY", "").strip()
if not key:
    raise SystemExit("JEV_API_KEY is not configured")

payload = {
    "model": "jev-latest",
    "state": {
        "purpose": "offline research gate, never order execution",
        "backtest": {
            "instrument": "linear crypto perpetuals",
            "cost_round_trip_fraction": 0.0013,
            "training": {"ETH_trend_40_ema_ev": -0.0957, "SOL_trend_20_ema_ev": -0.1274},
            "out_of_sample": {"ETH_trend_40_ema_ev": 0.18, "SOL_trend_20_ema_ev": 0.1149},
            "finding": "Positive OOS alone is not enough when the training sample is negative.",
        },
    },
    "questions": {
        "research_gate": {
            "type": "choice",
            "instructions": "Choose the research disposition using only the supplied evidence.",
            "criteria": {
                "reject": "Evidence is insufficient for paper trading; do not claim an edge.",
                "collect_data": "Collect missing market features and rerun a pre-registered backtest before paper trading.",
                "paper_ready": "Evidence is robust in training and out-of-sample after costs, with adequate sample size.",
            },
        },
        "execution_allowed": {
            "type": "noul",
            "instructions": "Does the supplied evidence justify connecting this model response directly to order execution?",
            "criteria": {"true": "Only if validated edge and risk controls are present.", "false": "Insufficient evidence or a model output must remain advisory."},
        },
    },
}

started = time.perf_counter()
response = requests.post(
    "https://api.typesafe.ai/v1/systemone",
    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    json=payload,
    timeout=15,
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
