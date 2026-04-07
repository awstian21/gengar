import pathlib, sys

issues = []
ok     = []

skip = {'venv', '__pycache__', '.git', 'logs', 'scripts'}

for path in pathlib.Path('.').rglob('*.py'):
    if any(s in str(path) for s in skip):
        continue
    try:
        content = path.read_text(errors='ignore')
    except Exception:
        continue

    # Credenciales hardcodeadas
    if 'tD9yChnqE89RRO9F7QzT-' in content:
        issues.append(f'ALCHEMY KEY hardcoded: {path}')
    if '019d54ba' in content:
        issues.append(f'POLY_API_KEY hardcoded: {path}')
    if '3a7234f2' in content:
        issues.append(f'PRIVATE_KEY hardcoded: {path}')
    if '8771774282' in content and 'telegram' not in str(path).lower():
        issues.append(f'TG_TOKEN hardcoded: {path}')

# .gitignore
gi = pathlib.Path('.gitignore').read_text()
if '.env' in gi:
    ok.append('.env en .gitignore')
else:
    issues.append('.env NO esta en .gitignore')

# Dashboard sin auth
dash = pathlib.Path('dashboard/server.py').read_text()
if 'authorization' in dash.lower() or 'token' in dash.lower() or 'password' in dash.lower():
    ok.append('Dashboard auth presente')
else:
    issues.append('Dashboard SIN autenticacion (acceso abierto en red)')

# CORS en dashboard
if 'CORSMiddleware' in dash or 'allow_origins' in dash:
    ok.append('CORS configurado')
else:
    issues.append('CORS no configurado en dashboard')

# Credenciales en .env
env = pathlib.Path('.env').read_text()
for key in ['POLY_API_KEY','POLY_PRIVATE_KEY','TELEGRAM_BOT_TOKEN','POLY_API_SECRET']:
    val = ''
    for line in env.splitlines():
        if line.startswith(key + '='):
            val = line.split('=', 1)[1].strip()
    if len(val) > 8:
        ok.append(f'{key} configurado')
    else:
        issues.append(f'{key} vacio o faltante')

# DRY_RUN check
for line in env.splitlines():
    if line.startswith('DRY_RUN='):
        val = line.split('=')[1].strip()
        if val.lower() == 'true':
            ok.append('DRY_RUN=true (seguro para operar)')
        else:
            issues.append('DRY_RUN=false — ordenes REALES activas')

print("=== SECURITY AUDIT ===")
print(f"Issues: {len(issues)}  |  OK: {len(ok)}")
print()
for i in issues: print(f"  ISSUE: {i}")
for o in ok:     print(f"  OK:    {o}")
