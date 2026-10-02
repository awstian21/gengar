"""Run recovered tests on a disposable source copy, without credentials or network.

Usage: python docs/recovery/test_local_seguro.py (with test dependencies installed)
This is a guard for the reviewed tests, not an OS security sandbox.
"""
import ast
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import threading

platform.uname()  # Cache Windows metadata before blocking subprocesses.

SOURCE = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.gettempdir()) / 'gengar-recovery-tests'
WORK.mkdir(parents=True, exist_ok=True)
run = Path(tempfile.mkdtemp(prefix='offline-', dir=WORK))
copy = run / 'source'
copy.mkdir()
manifest = {}
syntax_errors = []
for folder in ('core', 'engine', 'tests', 'research'):
    for src in (SOURCE / folder).rglob('*.py'):
        relative = src.relative_to(SOURCE)
        dst = copy / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        manifest[str(relative)] = hashlib.sha256(src.read_bytes()).hexdigest()
        try:
            ast.parse(src.read_text(encoding='utf-8-sig'), filename=str(relative))
        except (SyntaxError, UnicodeError) as error:
            syntax_errors.append(f'{relative}: {error}')
(run / 'source-sha256.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
(run / 'syntax.json').write_text(json.dumps(syntax_errors, indent=2), encoding='utf-8')

# No inherited service credentials or .env loading.
keep = {k: v for k, v in os.environ.items() if k.upper() in
        {'SYSTEMROOT', 'WINDIR', 'PATH', 'COMSPEC', 'PATHEXT'}}
os.environ.clear()
os.environ.update(keep)
os.environ.update({
    'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1', 'PYTHONDONTWRITEBYTECODE': '1',
    'PYTHON_DOTENV_DISABLED': '1', 'DRY_RUN': 'true', 'LIVE_PILOT': 'false',
    'POLY_API_KEY': 'offline-test', 'POLY_API_SECRET': 'offline-test',
    'POLY_API_PASSPHRASE': 'offline-test', 'POLY_PRIVATE_KEY': 'offline-test',
    'TELEGRAM_BOT_TOKEN': 'offline-test', 'TELEGRAM_CHAT_ID': 'offline-test',
    'GENGAR_VAULT_PATH': str(run / 'vault'),
    'TEMP': str(run), 'TMP': str(run), 'HOME': str(run), 'USERPROFILE': str(run),
})
tempfile.tempdir = str(run)
sys.dont_write_bytecode = True
sys.path.insert(0, str(copy))
os.chdir(copy)
(copy / 'logs').mkdir()

# asyncio on Windows uses a local socketpair internally. Permit only that
# operation; deny ordinary connections, DNS, datagrams and child processes.
local = threading.local()
original_pair = socket.socketpair
def local_pair(*args, **kwargs):
    local.pair = True
    try:
        return original_pair(*args, **kwargs)
    finally:
        local.pair = False
socket.socketpair = local_pair

def inside(path):
    return Path(os.fsdecode(path)).resolve().is_relative_to(run)

def guard(event, args):
    if event in {'socket.connect', 'socket.bind', 'socket.getaddrinfo',
                 'socket.gethostbyname', 'socket.sendto'}:
        if not getattr(local, 'pair', False):
            raise RuntimeError('Offline test blocked network: ' + event)
    if event in {'subprocess.Popen', 'os.system', 'os.startfile'}:
        raise RuntimeError('Offline test blocked subprocess')
    if event == 'open':
        path, mode, flags = args
        if isinstance(path, (str, bytes, os.PathLike)):
            if Path(os.fsdecode(path)).name.startswith('.env'):
                raise RuntimeError('Offline test blocked .env access')
            writes = (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
            if writes and not inside(path):
                raise RuntimeError('Offline test blocked write outside temporary run')
    if event in {'os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.utime'}:
        if not inside(args[0]):
            raise RuntimeError('Offline test blocked mutation outside temporary run')
    if event in {'os.rename', 'os.link', 'os.symlink'}:
        if not inside(args[0]) or not inside(args[1]):
            raise RuntimeError('Offline test blocked move/link outside temporary run')
sys.addaudithook(guard)

for event, args in [('socket.connect', (None, ('127.0.0.1', 6379))),
                    ('subprocess.Popen', ('blocked',)),
                    ('open', (str(SOURCE / '.env'), 'r', 0)),
                    ('open', (str(SOURCE / 'blocked-write'), 'w', os.O_WRONLY))]:
    try:
        guard(event, args)
    except RuntimeError:
        pass
    else:
        raise AssertionError('Offline guard failed: ' + event)
print('Guards verified: network, subprocesses, .env reads, original-tree writes')

import pytest
print(f'Temporary run: {run}')
print(f'Syntax: {len(manifest)} files, {len(syntax_errors)} errors')
code = pytest.main(['-q', '-p', 'no:cacheprovider', '--tb=short',
                    '--log-file', str(run / 'pytest.log'),
                    '--basetemp', str(run / 'pytest'),
                    '--junitxml', str(run / 'results.xml'), str(copy / 'tests')])
changed = [name for name, digest in manifest.items()
           if hashlib.sha256((SOURCE / name).read_bytes()).hexdigest() != digest]
print(f'Original source files changed during tests: {len(changed)}')
raise SystemExit(code or bool(changed) or bool(syntax_errors))
