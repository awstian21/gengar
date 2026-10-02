"""
FIRE SALE — cancel all stale SELLs and place new SELLs at CURRENT BID minus 1 tick.
Forces instant fill.
"""
import os, sys, json, urllib.request, time
from pathlib import Path

ROOT = Path("D:/claude/polybot")
for line in (ROOT/".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, _, v = line.partition("=")
    k = k.strip(); v = v.strip().strip("'\"")
    if k and k not in os.environ:
        os.environ[k] = v

sys.path.insert(0, str(ROOT))
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

pk = os.environ["POLY_PRIVATE_KEY"]
c = ClobClient("https://clob.polymarket.com", key=pk, chain_id=137)
creds = c.create_or_derive_api_creds()
c.set_api_creds(creds)

# Step 1: cancel ALL open SELL orders
try:
    orders = c.get_orders()
    sell_ids = [o.get('id') for o in orders if str(o.get('side','')).upper() == 'SELL' and o.get('id')]
    print(f"Open SELL orders to cancel: {len(sell_ids)}")
    if sell_ids:
        try:
            resp = c.cancel_orders(sell_ids)
            print(f"  cancel_orders response: {resp}")
        except Exception as e:
            print(f"  cancel_orders err: {e}")
            # fallback: one by one
            for sid in sell_ids:
                try:
                    c.cancel(sid)
                    print(f"    cancelled {str(sid)[:12]}")
                except Exception as e2:
                    print(f"    cancel {sid[:12]} err: {e2}")
except Exception as e:
    print(f"get_orders err: {e}")

time.sleep(2)

# Step 2: for each winner, fetch actual book, place SELL at best_bid
WALLET = "0x76622FF6E56d831337c781305772004440980B03"
req = urllib.request.Request(
    f"https://data-api.polymarket.com/positions?user={WALLET}&sizeThreshold=0.001&limit=200",
    headers={'User-Agent':'Mozilla/5.0'}
)
with urllib.request.urlopen(req, timeout=15) as r:
    positions = json.loads(r.read())

winners = [p for p in positions if float(p.get('avgPrice',0)) < 0.15 and 0.01 < float(p.get('curPrice',0)) < 0.98 and float(p.get('size',0)) >= 5]
print(f"\nWinners still alive: {len(winners)}")

placed = 0
total_expected = 0
for p in winners:
    token_id = p.get('asset')
    sz = float(p.get('size', 0))
    avg = float(p.get('avgPrice', 0))
    cur = float(p.get('curPrice', 0))
    title = (p.get('title') or '?')[:45]

    # Get actual orderbook
    try:
        book = c.get_order_book(token_id)
        bids = book.bids if hasattr(book, 'bids') else []
        # Sort bids descending by price
        if bids:
            best_bid = max(float(b.price) for b in bids)
        else:
            best_bid = cur * 0.5  # no bids, drastically low
    except Exception as e:
        print(f"  book err {title[:20]}: {e}")
        best_bid = cur * 0.5

    # Sell at best_bid (fill immediately) or slightly below
    sell_price = round(best_bid, 2)
    if sell_price <= 0.01:
        print(f"  SKIP {title}: best_bid too low ${best_bid:.3f}")
        continue
    if sell_price <= avg:
        print(f"  SKIP {title}: best_bid ${sell_price} <= entry ${avg} (would be loss)")
        continue

    sell_size = round(sz * 0.98, 2)
    if sell_size < 5:
        print(f"  SKIP {title}: size {sell_size} < 5")
        continue

    try:
        try:
            neg = c.get_neg_risk(token_id=token_id)
        except:
            neg = True
        args = OrderArgs(price=sell_price, size=sell_size, side="SELL", token_id=token_id)
        opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)
        signed = c.create_order(args, options=opts)
        resp = c.post_order(signed, OrderType.GTC)
        if resp.get("success"):
            placed += 1
            expected = sell_size * sell_price
            total_expected += expected
            cost = sell_size * avg
            profit = expected - cost
            print(f"  OK {title:<47} SELL {sell_size}@${sell_price} (bid=${best_bid}) expect=${expected:.2f} profit=+${profit:.2f}")
        else:
            print(f"  X FAIL {title}: {resp}")
    except Exception as e:
        print(f"  X ERR {title}: {e}")

print(f"\n============================================================")
print(f"Placed: {placed}")
print(f"Expected total cash: ${total_expected:.2f}")
print(f"============================================================")
