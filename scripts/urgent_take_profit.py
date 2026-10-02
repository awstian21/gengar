"""
URGENT take profit — replace existing SELL orders with TIGHTER ones at 90% of current.
Cancels stale SELLs (placed before market reverted) and places new ones at current market.
"""
import os
import sys
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env_path = ROOT / ".env"
for line in env_path.read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, _, v = line.partition("=")
    k = k.strip()
    v = v.strip().strip("'\"")
    if k and k not in os.environ:
        os.environ[k] = v

sys.path.insert(0, str(ROOT))

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

pk = os.environ["POLY_PRIVATE_KEY"]
client = ClobClient("https://clob.polymarket.com", key=pk, chain_id=137)
creds = client.create_or_derive_api_creds()
client.set_api_creds(creds)
print(f"OK Client ready")

# Cancel ALL open orders first
try:
    existing = client.get_orders()
    print(f"\nExisting open orders: {len(existing) if isinstance(existing, list) else '?'}")
    if isinstance(existing, list):
        for o in existing:
            oid = o.get('id') or o.get('orderID')
            if oid:
                try:
                    client.cancel_order(oid)
                    print(f"  cancelled {str(oid)[:12]}")
                except Exception as e:
                    print(f"  cancel err {oid}: {e}")
except Exception as e:
    print(f"get_orders err: {e}")

# Wait a moment
import time
time.sleep(2)

# Fetch current positions
WALLET = "0x76622FF6E56d831337c781305772004440980B03"
req = urllib.request.Request(
    f"https://data-api.polymarket.com/positions?user={WALLET}&sizeThreshold=0.001&limit=200",
    headers={'User-Agent':'Mozilla/5.0'}
)
with urllib.request.urlopen(req, timeout=15) as r:
    positions = json.loads(r.read())

# Winners still alive (cur > 2*avg AND cur not 0 or 1)
winners = []
for p in positions:
    avg = float(p.get('avgPrice', 0))
    cur = float(p.get('curPrice', 0))
    size = float(p.get('size', 0))
    if avg < 0.15 and cur > avg * 1.5 and cur < 0.98 and size >= 5:
        winners.append(p)

print(f"\n{len(winners)} winners still alive to capture NOW:")
placed = 0
for p in winners:
    try:
        token_id = p.get('asset')
        sz = float(p.get('size', 0))
        cur = float(p.get('curPrice', 0))
        # VERY AGGRESSIVE: sell at 90% of current for INSTANT fill
        sell_price = round(cur * 0.90, 2)
        if sell_price <= 0:
            continue
        # Ensure tick alignment
        try:
            neg = client.get_neg_risk(token_id=token_id)
        except Exception:
            neg = True
        # Sell 95% of size
        sell_size = round(sz * 0.95, 2)
        if sell_size < 5:
            continue
        args = OrderArgs(price=sell_price, size=sell_size, side="SELL", token_id=token_id)
        opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)
        signed = client.create_order(args, options=opts)
        resp = client.post_order(signed, OrderType.GTC)
        if resp.get("success"):
            placed += 1
            print(f"  OK SELL {sell_size}@${sell_price} (was cur=${cur}) on {(p.get('title') or '?')[:45]} order={str(resp.get('orderID',''))[:12]}")
        else:
            print(f"  X FAILED: {resp}")
    except Exception as e:
        print(f"  X ERROR: {e}")

print(f"\nPlaced {placed} new TIGHT sell orders at 90% current price")
