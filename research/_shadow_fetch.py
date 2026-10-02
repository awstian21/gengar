"""Fetch raw data for 3 new shadow-watch candidate wallets."""
import json, time
from pathlib import Path
import httpx

WALLETS = {
    "updownupdown":   "0xd5196bdf50199e195c58a6aff2114cc0e455932c",
    "joethemeteor":   "0x1838cca016850ac7185a9b149fe7d0bd2d6629b4",
    "cyphercapital":  "0xffa6b3c90514d7b861c87d7e51cc35fff34530fe",
}

BASE = "https://data-api.polymarket.com"
OUT = Path("D:/claude/polybot/research/_raw")

def fetch(client, url, params, retries=3):
    for i in range(retries):
        try:
            r = client.get(url, params=params, timeout=30.0)
            if r.status_code == 200:
                return r.json()
            print(f"  HTTP {r.status_code} url={url} params={params} attempt {i+1}")
        except Exception as e:
            print(f"  err {e} attempt {i+1}")
        time.sleep(1 + i)
    return None

def main():
    with httpx.Client(headers={"User-Agent":"polybot-research/1.0"}) as c:
        for name, addr in WALLETS.items():
            d = OUT / name
            d.mkdir(parents=True, exist_ok=True)
            print(f"\n=== {name} {addr} ===")

            f = d / "closed.json"
            if not f.exists():
                data = fetch(c, f"{BASE}/closed-positions", {"user": addr, "limit": 500})
                if data is not None:
                    f.write_text(json.dumps(data))
                    print(f"  closed-positions: {len(data) if isinstance(data,list) else '?'} rows")
            time.sleep(0.25)

            f = d / "positions.json"
            if not f.exists():
                data = fetch(c, f"{BASE}/positions", {"user": addr, "limit": 500, "sizeThreshold":0.01})
                if data is not None:
                    f.write_text(json.dumps(data))
                    print(f"  positions(open): {len(data) if isinstance(data,list) else '?'}")
            time.sleep(0.25)

            f = d / "value.json"
            if not f.exists():
                data = fetch(c, f"{BASE}/value", {"user": addr})
                if data is not None:
                    f.write_text(json.dumps(data))
                    print(f"  value: {data}")
            time.sleep(0.25)

            f = d / "activity.json"
            if not f.exists():
                all_acts = []
                offset = 0
                while True:
                    data = fetch(c, f"{BASE}/activity", {"user": addr, "limit": 500, "offset": offset})
                    if not data or not isinstance(data, list) or len(data) == 0:
                        break
                    all_acts.extend(data)
                    if len(data) < 500:
                        break
                    offset += 500
                    if offset >= 3000:
                        break
                    time.sleep(0.25)
                f.write_text(json.dumps(all_acts))
                print(f"  activity: {len(all_acts)} events")
            time.sleep(0.4)

if __name__ == "__main__":
    main()
