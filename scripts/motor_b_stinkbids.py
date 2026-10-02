"""
Motor B — STINK BID LADDER (passive limit BUYs at $0.02 YES).

Backtest-validated: $0.02 YES-side = +75% ROI over 7,728 historical trades.
Strategy:
  - Discover cripto updown markets (5m/15m) with secs_to_end > 120s
  - Only YES side (NO has +8% ROI vs YES +75%)
  - Place GTC limit BUY @ $0.02 on each (passive — only fills if market crashes to that level)
  - Stake: $1.00 per market
  - If filled → let it ride to resolution (or Motor C monitor handles)
  - Daily budget cap: $15 max deployed passive

Output: logs/motor_b_journal.jsonl
"""
from __future__ import annotations
import asyncio, json, logging, os, sys, time
from pathlib import Path
from typing import Optional

import aiohttp

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

LOG_DIR = Path("logs"); LOG_DIR.mkdir(exist_ok=True)
JOURNAL = LOG_DIR / "motor_b_journal.jsonl"
ENGINE_LOG = LOG_DIR / "motor_b.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    handlers=[
        logging.FileHandler(ENGINE_LOG, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("MOTOR_B")

GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

ASSETS = {
    "BTC":  "btc-updown-",
    "ETH":  "eth-updown-",
    "SOL":  "sol-updown-",
    "XRP":  "xrp-updown-",
    "DOGE": "doge-updown-",
    "BNB":  "bnb-updown-",
}

BID_PRICE   = float(os.environ.get("MOTOR_B_BID_PRICE", "0.02"))    # bid at 2 cents
STAKE       = float(os.environ.get("MOTOR_B_STAKE", "1.00"))
MAX_ACTIVE  = int(os.environ.get("MOTOR_B_MAX_ACTIVE", "15"))
TOTAL_BUDGET = float(os.environ.get("MOTOR_B_BUDGET", "15.00"))
SCAN_INTERVAL = 60

_live_client = None


def init_clob():
    global _live_client
    from py_clob_client.client import ClobClient
    pk = os.environ.get("PK") or os.environ.get("POLY_PRIVATE_KEY")
    if not pk:
        log.critical("[MOTOR_B] PK missing, abort")
        sys.exit(1)
    _live_client = ClobClient("https://clob.polymarket.com", key=pk, chain_id=137)
    creds = _live_client.create_or_derive_api_creds()
    _live_client.set_api_creds(creds)
    log.critical(f"[MOTOR_B] LIVE mode | bid=${BID_PRICE} stake=${STAKE} max_active={MAX_ACTIVE} budget=${TOTAL_BUDGET} | api={creds.api_key[:8]}...")


async def http_get(session, url, params=None, timeout=10):
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            if r.status == 200:
                return await r.json()
    except Exception as e:
        log.debug(f"GET err: {e}")
    return None


async def discover_markets(session):
    all_mkts = []
    for offset in range(0, 3000, 500):
        j = await http_get(session, f"{GAMMA_API}/markets", params={
            "closed":"false","order":"endDate","ascending":"true",
            "limit":500,"offset":offset,
        }, timeout=15)
        if not j: break
        all_mkts.extend(j)
        if len(j) < 500: break
    return all_mkts


def classify_asset(slug):
    s = (slug or '').lower()
    for asset, prefix in ASSETS.items():
        if s.startswith(prefix):
            return asset
    return None


def parse_yes_token(market):
    try:
        outcomes = market.get("outcomes")
        tids = market.get("clobTokenIds")
        if isinstance(outcomes, str): outcomes = json.loads(outcomes)
        if isinstance(tids, str): tids = json.loads(tids)
        if not outcomes or not tids or len(outcomes) != len(tids): return None
        for i, o in enumerate(outcomes):
            if str(o).lower() in ("yes","up"):
                return str(tids[i])
    except: return None
    return None


def parse_end_ts(m):
    end = m.get("endDate")
    if not end: return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(end.replace("Z","+00:00")).timestamp()
    except: return None


def append_journal(entry):
    try:
        with JOURNAL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")
        # Also write to main journal for dashboard
        main_entry = {
            "ts": entry.get("ts", time.time()),
            "leader": "motor_b",
            "market_type": "crypto_5m",
            "token_id": entry.get("token_id",""),
            "title": entry.get("slug",""),
            "entry_price": entry.get("price", BID_PRICE),
            "exit_price": None,
            "size_usdc": entry.get("stake", STAKE),
            "pnl": None,
            "won": None,
            "p_win_estimated": 0.024,  # backtest WR
            "strategy": "MOTOR_B",
        }
        with (LOG_DIR/"journal.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(main_entry, default=str) + "\n")
    except Exception as e:
        log.warning(f"journal write err: {e}")


async def place_stink_bid(token_id, slug, asset):
    """Place $0.02 YES limit BUY GTC."""
    try:
        from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions
        try:
            neg = _live_client.get_neg_risk(token_id=token_id)
        except:
            neg = True
        # CLOB min: stake >= $1, size >= 5 tokens
        size = round(STAKE / BID_PRICE, 2)   # 1/0.02 = 50 tokens
        if size < 5:
            return None
        args = OrderArgs(price=BID_PRICE, size=size, side="BUY", token_id=token_id)
        opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)
        signed = _live_client.create_order(args, options=opts)
        resp = _live_client.post_order(signed, OrderType.GTC)
        if resp.get("success"):
            oid = resp.get("orderID","?")
            log.critical(f"[MOTOR_B_STINK] {asset} YES stink @ ${BID_PRICE} sz={size} stake=${STAKE} order={str(oid)[:12]} {slug}")
            append_journal({
                "ts": time.time(), "asset": asset, "slug": slug,
                "token_id": token_id, "price": BID_PRICE, "stake": STAKE,
                "size": size, "order_id": oid,
            })
            return oid
        else:
            log.warning(f"[MOTOR_B_REJECT] {asset}: {str(resp)[:160]}")
            return None
    except Exception as e:
        log.error(f"[MOTOR_B_ERR] {e}")
        return None


async def get_my_open_orders():
    """Get active BUY orders by this bot."""
    try:
        orders = _live_client.get_orders()
        if not isinstance(orders, list): return []
        # Filter BUY orders at our stink price
        return [o for o in orders if str(o.get('side','')).upper() == 'BUY' and abs(float(o.get('price', 0)) - BID_PRICE) < 0.001]
    except Exception as e:
        log.debug(f"get_orders err: {e}")
        return []


async def main_loop():
    session = aiohttp.ClientSession()
    placed_tokens = set()   # track to avoid double-stink on same market
    try:
        log.info(f"[MOTOR_B] loop started")
        while True:
            try:
                now = time.time()
                # Check current open orders
                open_orders = await get_my_open_orders()
                n_open = len(open_orders)
                for o in open_orders:
                    tok = str(o.get('asset_id',''))
                    if tok:
                        placed_tokens.add(tok)
                deployed = n_open * STAKE
                log.info(f"[MOTOR_B] active stinks={n_open} deployed=${deployed:.2f} / ${TOTAL_BUDGET}")

                if n_open >= MAX_ACTIVE or deployed >= TOTAL_BUDGET:
                    log.info(f"[MOTOR_B] limit reached, skip scan")
                else:
                    # Discover + stink
                    mkts = await discover_markets(session)
                    new_placed = 0
                    for m in mkts:
                        if n_open + new_placed >= MAX_ACTIVE:
                            break
                        if deployed + new_placed*STAKE >= TOTAL_BUDGET:
                            break
                        slug = m.get('slug','')
                        asset = classify_asset(slug)
                        if not asset: continue
                        end_ts = parse_end_ts(m)
                        if not end_ts: continue
                        secs_left = end_ts - now
                        if secs_left <= 120 or secs_left > 3600: continue   # only 2min-1h horizon
                        yes_tok = parse_yes_token(m)
                        if not yes_tok or yes_tok in placed_tokens: continue
                        # Check current YES ask — only stink if current ask > $0.10 (real spread to $0.02)
                        book = await http_get(session, f"{CLOB_API}/price",
                                              params={"token_id": yes_tok, "side":"buy"}, timeout=5)
                        cur_ask = float(book.get('price', 0)) if book else 0
                        # Stink only if currently priced high (real opportunity for crash to $0.02)
                        if cur_ask < 0.10 or cur_ask > 0.95:
                            continue
                        oid = await place_stink_bid(yes_tok, slug, asset)
                        if oid:
                            placed_tokens.add(yes_tok)
                            new_placed += 1
                    if new_placed:
                        log.info(f"[MOTOR_B] placed {new_placed} new stinks")

            except Exception as e:
                log.warning(f"motor_b loop err: {e}")
            await asyncio.sleep(SCAN_INTERVAL)
    finally:
        await session.close()


if __name__ == "__main__":
    # Load .env
    env_path = Path(__file__).resolve().parent.parent / ".env"
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line: continue
        k,_,v = line.partition("=")
        k=k.strip(); v=v.strip().strip("'\"")
        if k and k not in os.environ: os.environ[k]=v
    if "PK" not in os.environ and "POLY_PRIVATE_KEY" in os.environ:
        os.environ["PK"] = os.environ["POLY_PRIVATE_KEY"]

    init_clob()
    try:
        asyncio.run(main_loop())
    except KeyboardInterrupt:
        log.info("[MOTOR_B] stopped")
