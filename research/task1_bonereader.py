import json, sys
sys.stdout.reconfigure(encoding='utf-8')
with open('elite_traders.json') as f:
    traders = json.load(f)
# bonereader wallet
target = "0xd84c2b6d65dc596f49c7b6aadd6d74ca91e407b9"
found = [t for t in traders if t.get('address','').lower() == target.lower()]
print(f"Bonereader found: {len(found)}")
if found:
    print(json.dumps(found[0], indent=2))
else:
    # Show first trader structure
    print("Fields available:", list(traders[0].keys()))
    print("Sample entry:", json.dumps(traders[0], indent=2))
