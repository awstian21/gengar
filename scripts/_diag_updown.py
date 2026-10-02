import sys, requests, time
sys.stdout.reconfigure(encoding='utf-8')
from datetime import datetime, timezone

now = time.time()
print(f'now = {now:.0f} = {datetime.now(timezone.utc).isoformat()}')

# Sweep multiple offsets without active filter
all_mkts = []
for offset in range(0, 5000, 500):
    r = requests.get('https://gamma-api.polymarket.com/markets',
                     params={'closed': 'false', 'limit': 500, 'offset': offset,
                             'order': 'endDate', 'ascending': 'true'},
                     timeout=15)
    if r.status_code != 200:
        print(f'offset {offset}: HTTP {r.status_code}')
        break
    j = r.json()
    if not j:
        break
    all_mkts.extend(j)
    if len(j) < 500:
        break
print(f'Total scanned: {len(all_mkts)}')

updown_imminent = []
updown_all = []
for m in all_mkts:
    s = (m.get('slug') or '').lower()
    if 'updown' not in s:
        continue
    end = m.get('endDate', '')
    try:
        end_ts = datetime.fromisoformat(end.replace('Z', '+00:00')).timestamp()
    except Exception:
        continue
    secs = end_ts - now
    updown_all.append((s, end, secs, m.get('volume', 0)))
    if -60 < secs < 7200:
        updown_imminent.append((s, end, secs, m.get('volume', 0), m.get('conditionId',''), m.get('clobTokenIds','')))

print(f'\nTotal updown found: {len(updown_all)}')
print(f'Imminent (<2h to resolution): {len(updown_imminent)}')
updown_imminent.sort(key=lambda x: x[2])
print('\nFirst 20 imminent:')
for s,e,secs,vol,cid,tids in updown_imminent[:20]:
    print(f'  {s[:50]:50} | secs={secs:+6.0f} | vol=${float(vol):.1f} | cid={cid[:14]}...')

if not updown_imminent:
    # Print soonest 5 anyway
    updown_all.sort(key=lambda x: x[2] if x[2]>=0 else 1e9)
    print('\nSoonest from full list:')
    for s,e,secs,vol in updown_all[:5]:
        print(f'  {s[:50]} | secs={secs:+.0f}')
