import sys
sys.stdout.reconfigure(encoding='utf-8')

with open('logs/engine.log', encoding='utf-8', errors='replace') as f:
    lines = f.readlines()

# Find all lines around the swisstony "Jie Cui" signal at 22:08
target_lines = []
for i, line in enumerate(lines):
    if '22:08' in line or '22:09:0' in line:
        target_lines.append((i, line.rstrip()))

print(f"Total lines in log: {len(lines)}")
print(f"Lines matching 22:08-22:09:0x: {len(target_lines)}")
print()
for i, line in target_lines[:80]:
    print(f"L{i:5d}: {line}")

# Also search for any SKIP or rejection after the senal
print("\n\n=== All lines after 22:08:25 senal (next 50 lines) ===")
for i, line in enumerate(lines):
    if 'Jie Cui' in line and '22:08:25' in line:
        start = i
        print(f"Signal found at line {i}")
        for j in range(i, min(i+30, len(lines))):
            print(f"L{j:5d}: {lines[j].rstrip()}")
        break

# Search for any explicit rejection patterns
print("\n\n=== Rejection/skip logs (non-precio) ===")
for i, line in enumerate(lines):
    if any(p in line for p in ['SKIP', 'skip', 'reject', 'fallo', 'error', 'Error']) and \
       '22:0' in line and 'BLOCK' not in line and 'precio' not in line and 'sports' not in line:
        print(f"L{i:5d}: {line.rstrip()}")
