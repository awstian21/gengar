"""Phase 1: fetch per-wallet data from Polymarket data-api.
Dumps raw JSON per wallet to research/_raw/{name}/ for downstream analysis."""
import json, os, time, sys
from pathlib import Path
import httpx

WALLETS = {
    "gengar_top1": "0x2055b6a642839e86644d381c619aabc0afec1d9d",
    "gengar_top3": "0xaf2ebcdfadc60f8c56549d2663ce05fc3d66dd28",
    "gengar_top6": "0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc",
    "gengar_top7": "0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7",
    "gengar_top5": "0x0a67dce598eded48079fa02d3fa9745cd08988e2",
    "gengar_top2": "0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246",
    "gengar_top4": "0x636a7413ab8cee5e5689c038aeb5abc432e41140",
    "rank97":      "0x5eeb2911bf927d7ded5fccf150293105ef7e01b2",
    "rank435":     "0xe6a3e2f9af2bc666692a6da98009659ad8aa04be",
    "rank89":      "0x9902cc1ffb582e079c902380b655fdc3afb534b3",
    "rank146":     "0x38807741f9f8a18dd257286e7539b3175be5ab7d",
    "lucky":       "0xd4253cf046d1e7080c2bab443737710d55a9c0e4",
    "rank450":     "0x50e9c0d387c3889eb457d0d0071fcd258e055efe",
}

BASE = "https://data-api.polymarket.com"
OUT = Path("D:/claude/polybot/research/_raw")
OUT.mkdir(parents=True, exist_ok=True)

def fetch(client, url, params, retries=3):
    for i in range(retries):
        try:
            r = client.get(url, params=params, timeout=30.0)
            if r.status_code == 200:
                return r.json()
            print(f"  HTTP {r.status_code} url={url} attempt {i+1}")
        except Exception as e:
            print(f"  err {e} attempt {i+1}")
        time.sleep(1 + i)
    return None

def main():
    with httpx.Client(headers={"User-Agent":"polybot-research/1.0"}) as c:
        for name, addr in WALLETS.items():
            d = OUT / name
            d.mkdir(exist_ok=True)
            print(f"\n=== {name} {addr} ===")

            # closed positions
            f = d / "closed.json"
            if not f.exists():
                data = fetch(c, f"{BASE}/closed-positions", {"user": addr, "limit": 500})
                if data is not None:
                    f.write_text(json.dumps(data))
                    print(f"  closed-positions: {len(data) if isinstance(data,list) else '?'} rows")

            # open positions
            f = d / "positions.json"
            if not f.exists():
                data = fetch(c, f"{BASE}/positions", {"user": addr, "limit": 500, "sizeThreshold":0.01})
                if data is not None:
                    f.write_text(json.dumps(data))
                    print(f"  positions(open): {len(data) if isinstance(data,list) else '?'}")

            # value
            f = d / "value.json"
            if not f.exists():
                data = fetch(c, f"{BASE}/value", {"user": addr})
                if data is not None:
                    f.write_text(json.dumps(data))
                    print(f"  value: {data}")

            # activity with pagination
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
                    if offset >= 3000:  # cap
                        break
                    time.sleep(0.3)
                f.write_text(json.dumps(all_acts))
                print(f"  activity: {len(all_acts)} events")

            time.sleep(0.4)

if __name__ == "__main__":
    main()
