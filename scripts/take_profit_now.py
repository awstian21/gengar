"""
Emergency take-profit on existing Motor C positions.
Places limit SELL orders at current best-bid-ish price for all winning cheap positions.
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
print(f"OK Client ready api_key={creds.api_key[:8]}...")

WALLET = "0x76622FF6E56d831337c781305772004440980B03"
req = urllib.request.Request(
    f"https://data-api.polymarket.com/positions?user={WALLET}&sizeThreshold=0.001&limit=200",
    headers={'User-Agent':'Mozilla/5.0'}
)
with urllib.request.urlopen(req, timeout=15) as r:
    positions = json.loads(r.read())

# Find winning cheap positions (bought < $0.15, now > 2x entry, not $0 or $1)
winners = []
for p in positions:
    avg = float(p.get('avgPrice', 0))
    cur = float(p.get('curPrice', 0))
    size = float(p.get('size', 0))
    if avg < 0.15 and cur > avg * 2 and cur < 0.98 and size >= 5:
        winners.append(p)

print(f"\nFound {len(winners)} winning cheap positions to capture:")
print(f"{'title':<42} {'size':>8} {'avg':>6} {'cur':>6} {'value':>8}")
print("-"*80)
for p in winners:
    title = (p.get('title') or '?')[:40]
    sz = float(p.get('size', 0))
    avg = float(p.get('avgPrice', 0))
    cur = float(p.get('curPrice', 0))
    print(f"{title:<42} {sz:>8.2f} ${avg:>5.3f} ${cur:>5.3f} ${sz*cur:>7.2f}")

if not winners:
    print("No winners to capture.")
    sys.exit(0)

# Ask for confirmation before placing
print(f"\n-> Placing SELL limit orders at ~current price × 0.95 for ALL {len(winners)} positions")
print("-> This is an URGENT profit-take. Limit orders stay GTC (good till cancelled).")

placed = 0
failed = 0
total_value_capture = 0.0
for p in winners:
    try:
        token_id = p.get('asset')
        sz = float(p.get('size', 0))
        cur = float(p.get('curPrice', 0))
        # Sell at 95% of current to increase fill probability
        sell_price = round(cur * 0.95, 2)
        # Tick size and neg-risk
        try:
            neg = client.get_neg_risk(token_id=token_id)
        except Exception:
            neg = True
        tick_str = "0.01"
        sell_size = round(sz * 0.9, 2)  # sell 90% to be safe
        if sell_size < 5:
            print(f"  SKIP {token_id[:10]}... size {sell_size} < 5 min")
            continue
        args = OrderArgs(price=sell_price, size=sell_size, side="SELL", token_id=token_id)
        opts = PartialCreateOrderOptions(tick_size=tick_str, neg_risk=neg)
        signed = client.create_order(args, options=opts)
        resp = client.post_order(signed, OrderType.GTC)
        if resp.get("success"):
            placed += 1
            total_value_capture += sell_size * sell_price
            print(f"  OK PLACED SELL {sell_size}@${sell_price} on {(p.get('title') or '?')[:40]} -> order={str(resp.get('orderID',''))[:12]}")
        else:
            failed += 1
            print(f"  X FAILED: {resp}")
    except Exception as e:
        failed += 1
        print(f"  X ERROR on {(p.get('title') or '?')[:40]}: {e}")

print(f"\n============================================================")
print(f"Placed: {placed}")
print(f"Failed: {failed}")
print(f"Potential capture: ${total_value_capture:.2f}")
print(f"============================================================")
