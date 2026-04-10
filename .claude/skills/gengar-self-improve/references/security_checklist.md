# GENGAR Security & Opsec Checklist

> **Purpose:** concrete, file-path-level checks the audit runs in Phase 5. Every item here has a grep command or a file check that produces a binary answer. No subjective items.

---

## Bucket A — CRITICAL (stop audit, notify user immediately if any hit)

### A1. Secrets in tracked files
```bash
# Must return exit 0 (ignored)
git check-ignore .env

# Must return zero matches
git ls-files | grep -E '\.env$|\.env\.|\.key$|\.pem$|credentials\.json$'

# Must return zero matches — hardcoded private keys
grep -rn "0x[a-fA-F0-9]\{64\}" engine/ core/ --include="*.py" | grep -v "token_id\|condition_id\|market_id\|neg_risk\|test_"

# Must return zero matches — hardcoded API keys in code
grep -rnE "(api_key|apiKey|API_KEY|secret|SECRET|token|TOKEN)\s*=\s*[\"'][A-Za-z0-9_\-]{20,}" engine/ core/ --include="*.py"
```

**If any hit:** `AUDIT HALTED — CRITICAL SECURITY FINDING`. Do not proceed to strategy review. Notify user with exact file:line.

### A2. Secrets in logs
```bash
# Log files must not contain the private key first or last 8 chars
grep -rn "POLY_PRIVATE_KEY\|poly_private_key" logs/ 2>/dev/null
grep -rnE "0x[a-fA-F0-9]{8}" logs/*.log 2>/dev/null | head -5
```

If a private key fragment appears in a log, rotate the key immediately and scrub the log.

### A3. Unsafe deserialization
```bash
grep -rn "pickle.loads\|yaml.load\b\|eval(\|exec(" engine/ core/ --include="*.py"
```

Any hit on untrusted input path is critical. `yaml.safe_load` is fine.

### A4. HTTP (non-HTTPS) endpoints
```bash
grep -rnE "http://[^\"' ]+" engine/ core/ --include="*.py" | grep -vE "http://localhost|http://127\.|http://0\.0\.0\.0"
```

Any external HTTP endpoint must become HTTPS.

### A5. Git-tracked secrets history
```bash
# Check if .env ever appeared in git history
git log --all --full-history -- .env
```

If .env was ever committed (even historically), flag for key rotation.

---

## Bucket B — HIGH (operational reliability)

### B1. Kill switch coverage
```bash
grep -rn "KillSwitch\|kill_switch" engine/modules/*.py | grep -v "import\|:.*#" | wc -l
```

Every strategy module in `engine/modules/` that places orders must accept a `KillSwitch` in its constructor and check `ks.is_active()` before every order. Manually verify:
- copy_trader.py
- haunter/haunter.py
- latency_arb.py
- whale_detector.py
- arb_scanner.py
- elite_copy_trader.py
- auto_btc.py
- pattern_trader.py
- bracket_sniper.py
- weekly_crypto_trader.py
- btc_copy_trader.py

### B2. PID lockfile
```bash
# engine/main.py must call _check_pid_lock() at startup
grep -n "_check_pid_lock\|_remove_pid_lock\|engine.pid" engine/main.py
```

### B3. Bankroll freshness
```bash
# live_bankroll must be called by copy_trader
grep -n "live_bankroll\|LiveBankroll" engine/modules/copy_trader.py core/live_bankroll.py
```

Verify the bankroll refresh interval is ≤ 300s.

### B4. Journal persistence
```bash
# journal.jsonl must exist, be > 0 bytes, and be in .gitignore
ls -l logs/journal.jsonl 2>/dev/null
grep -n "journal" .gitignore
```

### B5. Bare exceptions swallowing
```bash
grep -rn "except:$\|except Exception:$" engine/modules/*.py | head -20
```

Every bare `except:` or unqualified `except Exception:` without logging is a finding. Prefer narrow exceptions or at minimum log the exception object.

### B6. Daily loss circuit breaker wired
```bash
grep -n "max_daily_loss_usdc\|MAX_DAILY_LOSS" engine/modules/*.py core/config.py
```

`CONFIG.max_daily_loss_usdc` must be enforced somewhere (risk_manager or strategy layer).

### B7. Telegram token scope
- Token is read-only for the bot channel?
- Chat ID is pinned in `.env`?
- No reply-all behavior in `tg_commands.py`?

### B8. Vercel env vars
- Are secrets (API keys) stored as Vercel env vars, not in `vercel.json`?
- Is `vercel.json` free of any token-looking strings?

```bash
grep -iE "key|token|secret|passphrase" dashboard/frontend/vercel.json 2>/dev/null
```

---

## Bucket C — MEDIUM (unreviewed surface area)

### C1. Stale TODO/FIXME
```bash
grep -rnE "TODO|FIXME|XXX|HACK" engine/ core/ --include="*.py" | head -20
```

Any marker present. Audit notes which are stale (>30 days old per file mtime) and flags for cleanup.

### C2. Unreferenced modules
```bash
# List modules in engine/modules
ls engine/modules/*.py
# Check which are imported in main.py
grep "from engine.modules" engine/main.py
```

Any module in `engine/modules/` not imported by `engine/main.py` (or by another module that is) is dead code or unused.

### C3. Config drift
```bash
# Every key in .env.example should be read by core/config.py
# Every _optional/_require key in core/config.py should be in .env.example
grep -oE "_optional\(\"[A-Z_]+\"|_require\(\"[A-Z_]+\"" core/config.py
```

### C4. Old log files
```bash
# Logs older than 7 days should be rotated or compressed
find logs/ -name "*.log" -mtime +7 2>/dev/null
```

### C5. Research vs engine parity
- Does `research/STRATEGY_AUDIT_2026Q2.md` have findings that never made it to the code?
- Does `research/FINAL_REPORT.md` recommend filters not in `filters_catalog.md`?

---

## Bucket D — COMPROMISE INDICATORS

### D1. Unexpected git activity
```bash
# Last 5 commits: authors must be expected
git log -5 --format='%h %an %s'
# Any force-push in reflog
git reflog --date=iso | head -20 | grep -i "force\|reset"
```

### D2. Balance reconciliation gap
- Compare `logs/STATUS.md` reported bankroll to on-chain query
- Any gap > $1 not explained by open positions = investigate

### D3. Journal integrity
```bash
# Journal entries should be monotonic in timestamp
python3 -c "
import json
ts_prev = 0
with open('logs/journal.jsonl') as f:
    for line in f:
        e = json.loads(line)
        if e['ts'] < ts_prev:
            print(f'OUT OF ORDER: {e[\"ts\"]} < {ts_prev}')
        ts_prev = e['ts']
print('OK' if ts_prev > 0 else 'EMPTY')
" 2>/dev/null
```

### D4. Unknown origin trades
```bash
grep -c "leader.*unknown\|origin.*unknown" logs/journal.jsonl 2>/dev/null
```

Any trade with unknown origin is suspect.

### D5. New modules not in catalog
```bash
# Cross-check engine/modules/*.py against filters_catalog.md
ls engine/modules/*.py | xargs -n1 basename | sort > /tmp/current_modules.txt
grep -oE "engine/modules/[a-z_]+\.py" .claude/skills/gengar-self-improve/references/filters_catalog.md | sort -u > /tmp/catalog_modules.txt
diff /tmp/current_modules.txt /tmp/catalog_modules.txt 2>/dev/null
```

Any module in code but not in catalog = audit coverage gap.

---

## Reporting format for Phase 5

```
## 5. BLIND SPOTS & SECURITY

### Bucket A — Critical
✅ A1 secrets in tracked files: clean
✅ A2 secrets in logs: clean
...
(or)
🚨 A1 FAILED: hardcoded key at engine/modules/foo.py:42 — AUDIT HALTED

### Bucket B — Operational (High)
⚠️ B5 bare except: 3 findings
   - engine/modules/copy_trader.py:912 — catches everything silently
   - engine/modules/haunter/haunter.py:255
   - engine/modules/whale_detector.py:198

### Bucket C — Unreviewed
ℹ️ C1 stale TODO: 14 markers, oldest is engine/modules/copy_trader.py:381 (2026-01-11)
ℹ️ C2 unreferenced: market_intelligence.py not imported by main.py

### Bucket D — Compromise Indicators
✅ D1 git activity: normal
✅ D2 balance reconciliation: $0.12 gap (within tolerance)
⚠️ D3 journal integrity: 2 out-of-order entries at ts=1759876543, 1759876544
```

---

## Cadence

- Buckets A and D: every audit, unconditionally.
- Bucket B: every audit, unconditionally.
- Bucket C: every audit but allowed to be terse if nothing changed.
- Full deep-check: weekly or on user request `gengar-review --full`.
