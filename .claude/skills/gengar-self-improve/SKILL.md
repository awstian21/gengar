---
name: gengar-self-improve
description: Use when auditing GENGAR after code changes, before deployments, after losing sessions, or on user request ("auditate", "revisa gengar", "/gengar-review", "self-improve", "review"). Performs academic research feed, backtest-validated edge optimization, new strategy design with all known filters, cybersecurity audit, blind-spot panorama, and interactive implementation with user permission. Primary focus is maximizing edge across existing and new Polymarket strategies.
---

# GENGAR Self-Improvement

## Purpose

GENGAR is a live Polymarket trading system with ~10 strategy modules, real capital at risk, a journaled history of every trade, a second brain (`brain/`) with ingested academic papers and calibrated knowledge, and a backtest framework (`research/`) with 6+ months of parquet data. This skill is its continuous-improvement audit loop.

**What changed from v1:** the skill now (1) searches for and ingests academic research before auditing, (2) validates every optimization suggestion against parquet backtest data, (3) presents findings to the user and asks permission before implementing any code changes.

**Non-negotiable principle:** every claim in the audit report must cite a file path + line number + current value OR a parquet backtest result with sample size N. No hand-waving. Evidence before claim.

## When to invoke

- User says: `review`, `auditate`, `revisate`, `/gengar-review`, `self-improve`, `mejora gengar`, `panorama`
- After any commit that touches `engine/modules/*.py`, `core/config.py`, `engine/main.py`, or `.env`
- Before any Vercel deploy to production
- After a losing session (session pnl < -15% of bankroll)
- Weekly health check (Sundays)
- When the journal shows a new market category with ≥5 trades

## What you already know (load this context first)

Before writing anything, load these references in order:

1. `references/filters_catalog.md` — every numeric filter, threshold, and guardrail currently active
2. `references/strategy_criteria.md` — the system criteria: edge definition, EV computation, Kelly bounds, market type classification, profitable price bands
3. `references/backtest_integration.md` — how to run and interpret parquet backtests
4. `references/security_checklist.md` — cybersecurity + opsec audit items
5. `references/audit_template.md` — exact output format
6. `state/reviewed_ledger.md` — persistent record of what has been audited before
7. `brain/knowledge.json` — StrategyBrain calibrations (p_win by price, by day, kelly adjustments, warning patterns)
8. `brain/rules.json` — current trading rules derived from journal + papers

If any reference file looks stale vs the code, **update the reference first**, then continue. Drift is itself a finding.

---

## The seven-phase workflow

Execute phases in order. Do not skip. You may parallelize file reads within a phase.

---

### Phase 0 — Academic research feed

**Goal:** before auditing, gather new knowledge from academic and industry sources to inform optimization proposals and discover edge hypotheses we haven't considered.

**Step 0a: Invoke the research bot**

Run `brain/research_bot.py` to search for recent papers and articles. The bot:
1. Searches the web for recent academic papers, articles, and blog posts on these topics:
   - Prediction market microstructure and pricing
   - Sports betting quantitative models
   - Cryptocurrency price discovery and arbitrage
   - Kelly criterion optimization and fractional Kelly
   - Behavioral finance in betting markets
   - Market maker strategies and orderbook dynamics
   - Latency arbitrage in fragmented markets
   - New Polymarket/Kalshi/Metaculus research
2. For each relevant finding, saves a summary to `brain/papers/`
3. Updates `brain/knowledge.json` with any new calibrations or insights

```bash
cd D:/claude/polybot && python brain/research_bot.py --auto 2>&1
```

If the bot finds nothing new, proceed. The bot is additive — it never deletes existing knowledge.

**Step 0b: Read the brain's current state**

After the bot runs, load the updated brain files:
```
brain/knowledge.json    → calibrated p_win, signal_weights, warning_patterns
brain/rules.json        → current trading rules
brain/report.txt        → latest brain analysis (if recently generated)
brain/episodes.jsonl    → last 10 episodes for context
```

Synthesize any new findings from the brain into a section:

```
## 0. RESEARCH FEED

### New papers ingested this session: N
- <title> — <key insight relevant to GENGAR>
- ...

### Brain calibrations updated:
- p_win[0.65-0.70] adjusted from X to Y (source: <paper>)
- New warning pattern: <description>
- ...

### Edge hypotheses from research (feed into Phase 4):
- <hypothesis 1 from a paper>
- <hypothesis 2>
```

**If the research bot is not available or fails:** proceed to Phase 1 with a note "Research feed: skipped (bot unavailable)". The audit must not block on the research bot.

---

### Phase 1 — Change intake

(Same as before)

1. `git log --oneline -5` and `git diff HEAD~1 --stat` to identify recent changes
2. For each changed file, classify as:
   - `strategy` — anything under `engine/modules/` except `ws_broadcaster`, `tg_commands`
   - `risk` — `kelly_engine.py`, `risk_manager.py`, `gas_oracle.py`
   - `config` — `core/config.py`, `.env`
   - `infra` — `engine/main.py`, `core/block_monitor.py`, `core/live_bankroll.py`
   - `data` — `engine/modules/trade_journal.py`, `engine/modules/market_intelligence.py`
   - `ui` — `dashboard/frontend/**`
   - `research` — `research/**`
   - `brain` — `brain/**`
3. Record classification in the audit report section 1.

---

### Phase 2 — Post-change regression review

For each file classified as `strategy`, `risk`, or `config`, verify invariants from `references/filters_catalog.md`.

Concrete checks:
- `TAKER_FEE_RATE` is 0.02 in `engine/modules/copy_trader.py`
- `_TAKER_FEE` is 0.0180 in `engine/modules/kelly_engine.py`
- `ARB_CFG["taker_fee"]` is 0.020 in `engine/modules/latency_arb.py`
- `_MIN_COPY_PRICE` is in [0.55, 0.70] range
- `_MAX_COPY_PRICE` is ≤ 0.92
- `CAPITAL_RULES["per_trade_max_pct"]` is ≤ 0.05
- `CAPITAL_RULES["max_open_positions"]` is ≤ 8
- `CAPITAL_RULES["drawdown_pause"]` is in [0.15, 0.25]
- `CAPITAL_RULES["stop_loss_balance"]` is > 0
- `MIN_WHALE_USDC` in `whale_detector.py` is ≥ 20.0
- `ARB_CFG["gap_min_s"]` is in [1.5, 4.0]
- Kelly `kelly_max_fraction` in `RISK` is ≤ 0.10
- `.env` is in `.gitignore` and untracked

For every violation: file + line + old value + new value + impact + recommended fix.

---

### Phase 3 — Edge optimization per strategy (backtest-validated)

This is the primary output. For each active strategy module, produce an optimization block **backed by data**.

**Strategies to cover (in order of capital allocation):**

1. `auto_btc.py` — BTC bracket sniper
2. `copy_trader.py` — leader copier (sports + politics)
3. `latency_arb.py` — CEX→oracle lag arbitrage
4. `whale_detector.py` — anonymous whale copier
5. `arb_scanner.py` — YES+NO < $1 zero-sum scanner
6. `haunter/haunter.py` — RSI/Stoch + lag signal
7. `pattern_trader.py` — pattern-based sniper
8. `elite_copy_trader.py` — top-WR trader copier
9. `weekly_crypto_trader.py` — weekly crypto strategy
10. `btc_copy_trader.py` — BTC-specific copier

**For each strategy, MUST run a backtest before proposing changes:**

```python
# Validation template: read the relevant parquet, filter by the proposed params,
# compute WR and EV. If N < 100, tag as "low confidence".
import pandas as pd
import numpy as np

df = pd.read_parquet('D:/claude/polybot/research/sample_spread.parquet')
# ... filter by proposed price band, market type, etc.
# ... compute win rate, EV/trade, Sharpe
```

Use the backtest framework at `research/backtest_math/` for structured analysis:
- `research/backtest_math/data_loader.py` — loads and normalizes parquet data
- `research/backtest_math/engine.py` — runs simulations
- `research/backtest_math/metrics.py` — computes EV, Sharpe, drawdown
- `research/backtest_math/math_primitives.py` — Kelly, p_win estimation

Also cross-reference with `brain/knowledge.json`:
- `calibrations.p_win_by_price` — validated p_win for each price bucket
- `calibrations.market_type_wr` — WR by sport/crypto/politics
- `calibrations.p_win_by_day` — day-of-week effects
- `kelly_adjustments` — multipliers for specific scenarios
- `warning_patterns` — known anti-patterns to avoid

**For each strategy emit:**

```
### STRATEGY: <name>
File: engine/modules/<file>.py
Allocation: $X from CAPITAL_PLAN

Current params (cited):
  - param1: value (line L1)
  - param2: value (line L2)

Performance — Journal (last N trades):
  - trades: N | WR: X% | EV/trade: $X | drawdown: $X
  - market types: [...]

Performance — Parquet backtest (N trades):
  - Applied filter: <exact filter used>
  - WR: X% | EV/trade: $X | Sharpe: X
  - Confidence: HIGH (N>1000) / MEDIUM (100<N<1000) / LOW (N<100)

Brain calibrations applied:
  - p_win[bucket]: X (knowledge.json)
  - kelly_adjustment: X
  - warning_patterns triggered: [list or none]

Edge assessment: <is it profitable? why?>

Optimization proposals (ranked by backtest-validated EV uplift):
  [P1] CONSERVATIVE
       Change: <param X from A to B>
       Backtest result: WR X% → Y%, EV $A → $B (N=1234 trades)
       Code change: <file>:<line>
       Risk: LOW
  [P2] AGGRESSIVE
       Change: <...>
       Backtest result: ...
  [P3] EXPERIMENTAL
       Change: <...>
       Backtest result: N < 100, tag as "needs paper test"

Research-informed insight:
  - <any relevant finding from Phase 0 that applies to this strategy>

Dependencies blocking optimization:
  - <any missing data, infra, module>
```

**Data source priority:**
1. `logs/journal.jsonl` — real live trades (highest weight)
2. `brain/knowledge.json` — calibrated from parquet + journal
3. `research/*.parquet` — direct parquet backtest (run it)
4. `research/*.md` — previous backtest reports
5. If no data: "no performance data, baseline proposal only (estimated, no data)"

**Never invent numbers.** If backtest returns N < 50, say "insufficient data".

---

### Phase 4 — New strategy proposals (research-backed)

Propose **3 new strategies** that compose with the filter catalog, system criteria, AND insights from Phase 0 research feed.

**Every proposal must include a backtest validation:**

```python
# For each new strategy proposal, run a parquet simulation:
# 1. Define the entry/exit rules
# 2. Apply them to historical parquet data
# 3. Report WR, EV, Sharpe, max drawdown
# 4. If WR < 50% or EV < 0: do NOT propose it
```

**Constraints every new strategy must respect:**
- Uses `CAPITAL_RULES`
- Routes through `TradeJournal.record()`
- Has a `KillSwitch` path
- Has a `run()` async method for `engine/main.py`'s gather
- Does not exceed `kelly_max_fraction`
- Emits `[<PREFIX>]` logs

**For each proposal:**

```
### NEW STRATEGY: <name>
Thesis: <1 sentence, citing the research source if from Phase 0>
Academic basis: <paper title or "novel hypothesis">

Backtest validation:
  Filter applied: <exact pandas filter>
  N trades: X
  WR: X%
  EV/trade: $X
  Sharpe: X
  Max drawdown: $X
  Confidence: HIGH/MEDIUM/LOW

EV estimate: $X/trade x N/day = $Y/day
Infrastructure: ...
Filters reused: ...
Capital allocation: $X
Code footprint: ~N lines, engine/modules/<name>.py
Integration points: ...
Validation plan:
  1. Paper-trade N days
  2. Compare journal EV to backtest
  3. Promote if EV > $0/trade with >=10 live trades

Risks: ...
```

**Edge hypotheses bank (expand with Phase 0 findings):**
- Orderbook imbalance + 5-min momentum
- Resolution-time decay on near-certain markets
- Cross-market correlation arbitrage (O/U + BTTS same match)
- Social volume spike → price momentum
- New market liquidity injection
- Gas-adjusted latency arb
- Leader-of-leaders (who copies whom)
- Post-whale mean reversion
- Implied vol vs realized vol mispricing
- Multi-leg independent parlays
- *Any new hypothesis from Phase 0 research papers*

---

### Phase 5 — Blind spot and security panorama

Run the checklist in `references/security_checklist.md`. Produce findings in Buckets A-D.

(Same as v1 — refer to security_checklist.md for full details.)

---

### Phase 6 — Interactive implementation (REQUIRES USER PERMISSION)

**This is the new action phase.** After the audit report is written and presented, the skill asks the user for permission to implement each proposed change.

**Workflow:**

1. **Present the priority actions list** (top 5 from the report)
2. **For each action, ask:**

```
ACTION 1: [OPT-XX] <title>
  Change: <param X from A to B in file:line>
  Backtest support: WR X%→Y%, EV +$X/trade (N=1234)
  Risk: LOW/MEDIUM/HIGH
  
  Implement this change? [yes/no/skip]
```

3. **Wait for user response.** Do NOT proceed without explicit approval.
4. **If user says yes:**
   - Read the target file
   - Make the exact change described in the proposal
   - Run `npx tsc --noEmit` (if TypeScript) or `python -c "import engine.modules.<module>"` (if Python) to verify no syntax errors
   - Show the diff to the user
   - Ask: "Change applied. Want me to commit this? [yes/no]"
5. **If user says no or skip:** move to the next action
6. **After all actions processed:** update `state/reviewed_ledger.md` with which actions were DONE vs DECLINED vs SKIPPED

**Rules for implementation:**
- NEVER modify code without asking first
- NEVER touch `.env`, private keys, or secrets
- NEVER change more than what was proposed — if the fix reveals a deeper issue, propose a new action instead
- NEVER commit without user approval
- Always verify the change compiles/imports after applying
- If verification fails: revert the change, report the error, and move on

**Example interaction:**

```
Assistant: Audit complete. Here are the top 5 actions:

  1. [OPT-01] Raise MIN_COPY_PRICE from 0.65 to 0.68
     Backtest: WR 73%→76%, EV +$0.04/trade (N=2891)
     File: engine/modules/copy_trader.py:396
     Risk: LOW
     
     Implement this? [yes/no/skip]

User: yes

  Assistant: [reads file, applies change, runs verification, shows diff]
     MIN_COPY_PRICE changed from 0.65 to 0.68.
     Verification: python import OK.
     Commit this? [yes/no]

User: yes, next

  Assistant:
  2. [OPT-02] Lower gap_min_s from 1.5 to 1.2 in latency_arb
     Backtest: ... 
     Implement this? [yes/no/skip]

User: skip

  Assistant: Skipped OPT-02. Moving to action 3...
```

---

## Assembling the report

Use `references/audit_template.md` as the exact format. Fill each section. Do not add or drop sections.

The report includes at the bottom:

```
## PRIORITY ACTIONS (top 5, ranked by EV impact x urgency)

1. [OPT-XX] <title> — +$X/trade expected — file:line — effort: S/M/L — backtest: N=X, WR X%
2. ...

## REVIEWED LEDGER UPDATE

This audit touched:
- Strategies: [list]
- Research papers ingested: N new
- Backtest validations run: N
- Brain calibrations updated: [list]
- New areas: [list not previously reviewed]
- Blind spots cleared: [list now in reviewed ledger]
- Actions implemented: [list with status DONE/DECLINED/SKIPPED]
- Next unreviewed target: <what to audit next time>
```

After writing the report, **append the entry to `state/reviewed_ledger.md`**.

## Output rules

- The report is written to `audits/YYYY-MM-DD_HHMM.md` (create `audits/` if needed, add to `.gitignore`).
- Print a **terse summary** to the chat: 5-line summary + top 3 actions + path to full report.
- **Never modify strategy code without explicit user permission** (Phase 6 handles this).
- **Never commit without user approval.**
- Security regressions (secret leaked) = `AUDIT HALTED — CRITICAL SECURITY FINDING` immediately.

## Integration with the brain

The skill is the **conscious audit loop**. The brain (`brain/strategy_brain.py`) is the **unconscious pattern detector**. They communicate through files:

```
[Research Bot] ──searches web──→ brain/papers/*.txt
                                      ↓
[StrategyBrain] ──reads papers + journal──→ brain/knowledge.json
                                            brain/rules.json
                                            brain/episodes.jsonl
                                                  ↓
[Self-Improve Skill] ──reads brain + runs backtests──→ audit report
                                                        ↓
                              ──asks user permission──→ code changes
                                                        ↓
                              ──updates ledger──→ state/reviewed_ledger.md
```

**Data flow per audit:**
1. Research bot searches web → saves to `brain/papers/`
2. StrategyBrain reads papers + journal → updates `brain/knowledge.json`
3. Self-improve reads knowledge.json + runs parquet backtests → produces audit
4. User approves/declines each action → skill implements approved changes
5. Ledger updated with what was done → next audit builds on this

## What this skill does

- Searches for academic research and industry insights
- Runs parquet backtests to validate every suggestion
- Cross-references journal, brain, and backtests for evidence-based proposals
- Proposes code changes with exact file:line citations
- Asks user permission before any implementation
- Implements approved changes with verification
- Tracks everything in the reviewed ledger for compounding knowledge

## What this skill does NOT do

- It does not implement changes without user permission
- It does not execute trades or touch the live engine
- It does not modify `.env` or any secret
- It does not deploy anything
- It does not hallucinate performance numbers
- It does not delete any brain knowledge (additive only)

## Failure modes to avoid

1. **Proposing changes that violate CAPITAL_RULES** — re-read filters_catalog first.
2. **Citing wrong line numbers** — always verify by reading the file.
3. **Overstating EV** — if backtest N < 50, tag as "insufficient data".
4. **Implementing without permission** — Phase 6 is BLOCKING. Always ask.
5. **Repeating rejected proposals** — check reviewed_ledger for DECLINED items.
6. **Skipping Phase 0** — research feed compounds knowledge over time.
7. **Skipping backtest** — unvalidated proposals are guesses, not science.
8. **Forgetting the ledger** — the ledger is what makes this skill compounding.

## Example invocation

```
User: review
Assistant:
  Phase 0: research_bot.py → 2 new papers ingested, knowledge.json updated
  Phase 1: git log → 3 files changed (strategy, config, risk)
  Phase 2: regression checks → 0 violations across 14 checks
  Phase 3: 10 strategy optimizations with parquet backtests (avg N=2400)
  Phase 4: 3 new strategy proposals, all backtest-validated
  Phase 5: security clean, 2 stale TODOs, 1 unreferenced module
  Phase 6: presenting top 5 actions for approval...

  ACTION 1: [OPT-01] Raise MIN_COPY_PRICE 0.65→0.68
    Backtest: WR 73→76%, EV +$0.04/trade (N=2891). Implement? [yes/no/skip]

User: yes
Assistant: [applies change, verifies, shows diff] Done. Commit? [yes/no]
User: yes, next
...
```

## Cross-references

- Filters catalog: `references/filters_catalog.md`
- Strategy criteria: `references/strategy_criteria.md`
- Backtest integration: `references/backtest_integration.md`
- Security checklist: `references/security_checklist.md`
- Report template: `references/audit_template.md`
- Review history: `state/reviewed_ledger.md`
- Brain knowledge: `brain/knowledge.json`
- Brain rules: `brain/rules.json`
- Research bot: `brain/research_bot.py`
- Strategy brain: `brain/strategy_brain.py`