# gengar
👻 Gengar OS | Institutional Quant Engine  | We don't trade on gut feelings; we trade on math. • Edge: Strict +EV targeting &amp; Hold-to-Expiration logic. • Risk: Dynamic Fractional Kelly sizing. • Tech: Zero-latency Python execution, Redis Pub/Sub, Next.js cyberpunk terminal.  Stop being retail liquidity.
Here is a comprehensive, institutional-grade description and README template for your GitHub repository. It captures the quantitative rigor, the high-performance architecture, and the cyberpunk/Matrix aesthetic of Gengar OS.

***

# 👻 Gengar OS | Quantitative Execution Engine

**Institutional-grade prediction market infrastructure for Polymarket (Polygon).**

Gengar OS is not a retail trading bot. It is a high-performance, mathematically rigorous execution engine designed to extract positive Expected Value (+EV) from decentralized prediction markets. Built on a zero-latency decoupled architecture, Gengar combines aggressive on-chain anomaly hunting with strict quantitative risk management.

We don't trade on gut feelings. We trade on probability, Z-statistics, and the Kelly Criterion.

## 🏗️ System Architecture

Gengar OS is designed to prevent slippage and protect the main execution event loop at all costs. It utilizes a strict Pub/Sub telemetry model to isolate the heavy lifting of mathematical execution from visual rendering.

* **The Core (Python/Asyncio):** A purely asynchronous trading engine scanning the Polygon network for Mispriced Anomalies and +EV windows. It manages capital using dynamic Fractional Kelly sizing and executes strict Hold-to-Expiration strategies validated by millions of out-of-sample data points.
* **The Bridge (Redis + FastAPI):** A zero-impact telemetry layer. The main engine fires non-blocking JSON payloads into a Redis message broker, which are instantly broadcasted via WebSockets by a standalone FastAPI worker.
* **The Matrix (Next.js):** A data-dense, institutional terminal UI. Built with Tailwind CSS, `shadcn/ui`, and Framer Motion, it features real-time probability mapping (via TradingView Lightweight Charts) and a gamified psychological feedback loop designed to reinforce quantitative discipline.

## 🧬 Core Quantitative Principles

* **Strict +EV Only:** Trades are exclusively executed when the true statistical probability (calculated via real-time data ingestion and NLP sentiment analysis) significantly outweighs the market's implied probability.
* **The "Hold-to-Expiration" Edge:** Hardcoded logic designed to hold high-probability trades to resolution, avoiding the mathematically destructive retail trap of taking early profits.
* **Capital Preservation:** Drawdowns are strictly managed by dynamic Quarter-Kelly sizing, ensuring the system survives variance streaks without relying on arbitrary stop-losses.

## 💻 Tech Stack

* **Execution Backend:** Python 3.10+, `asyncio`, `web3.py`, `pandas`, `scipy`.
* **Telemetry & Pipeline:** Redis, FastAPI, WebSockets (`aioredis`).
* **Frontend Terminal:** Next.js (App Router), Tailwind CSS (Abyssal Black & Gengar Purple), Framer Motion, Tremor.so.
* **Data Visualization:** HTML5 Canvas via Lightweight Charts.

## ⚠️ Disclaimer
This repository contains institutional-grade trading infrastructure. It interacts directly with smart contracts on the Polygon mainnet and manages real capital. Use at your own risk. System operators must understand Expected Value (EV), variance, and the Kelly Criterion before deploying.
