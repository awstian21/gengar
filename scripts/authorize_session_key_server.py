"""Local Phantom flow to authorize the configured AutoBTC session signer.

Runs only on 127.0.0.1.  Phantom signs an EIP-712 authorization; this process
never receives a Phantom private key.  Builder credentials remain in .env and
are used only to submit the signed authorization to the Polymarket Relayer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from dotenv import load_dotenv
from eth_account import Account
from eth_utils import keccak

load_dotenv()

HOST = "127.0.0.1"
PORT = int(os.getenv("SESSION_KEY_AUTH_PORT", "8765"))
RELAYER = "https://relayer-v2.polymarket.com"
WALLET = os.environ.get("POLYMARKET_WALLET_ADDRESS", "").strip()
SESSION_PRIVATE_KEY = os.environ.get("POLYMARKET_PRIVATE_KEY", "").strip()
BUILDER_KEY = os.environ.get("POLY_BUILDER_API_KEY", "").strip()
BUILDER_SECRET = os.environ.get("POLY_BUILDER_API_SECRET", "").strip()
BUILDER_PASSPHRASE = os.environ.get("POLY_BUILDER_API_PASSPHRASE", "").strip()


def _require_config() -> str:
    if not all((WALLET, SESSION_PRIVATE_KEY, BUILDER_KEY, BUILDER_SECRET, BUILDER_PASSPHRASE)):
        raise RuntimeError("missing deposit wallet, session signer, or Builder credentials")
    return Account.from_key(SESSION_PRIVATE_KEY).address


def _json_request(url: str, *, method: str = "GET", body: bytes | None = None, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", "User-Agent": "polybot-session-authorizer/1.0", **(headers or {})},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())


def _authorization_typed_data(owner: str) -> dict:
    query = urllib.parse.urlencode({"address": owner, "type": "WALLET"})
    params = _json_request(f"{RELAYER}/v1/account/transactions/params?{query}")
    nonce = str(params["nonce"])
    valid_until = int(time.time()) + 4_315 * 60 * 60  # Polymarket requires 180 days.
    deadline = int(time.time()) + 15 * 60
    session_address = _require_config()
    selector = keccak(text="authorizeSessionSigner(address,uint256)")[:4]
    calldata = "0x" + (selector + bytes.fromhex(session_address[2:].rjust(64, "0")) + valid_until.to_bytes(32, "big")).hex()
    typed_data = {
        "domain": {"name": "DepositWallet", "version": "1", "chainId": 137, "verifyingContract": WALLET},
        "types": {
            "Call": [{"name": "target", "type": "address"}, {"name": "value", "type": "uint256"}, {"name": "data", "type": "bytes"}],
            "Batch": [{"name": "wallet", "type": "address"}, {"name": "nonce", "type": "uint256"}, {"name": "deadline", "type": "uint256"}, {"name": "calls", "type": "Call[]"}],
        },
        "primaryType": "Batch",
        "message": {"wallet": WALLET, "nonce": nonce, "deadline": str(deadline), "calls": [{"target": WALLET, "value": "0", "data": calldata}]},
    }
    return {"typedData": typed_data, "nonce": nonce, "validUntil": str(valid_until), "sessionSignerAddress": session_address}


def _submit(payload: dict) -> dict:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    message = (timestamp + "POST" + "/v1/session-signers/authorizations").encode() + raw
    signature = base64.urlsafe_b64encode(hmac.new(base64.b64decode(BUILDER_SECRET), message, hashlib.sha256).digest()).decode()
    return _json_request(
        f"{RELAYER}/v1/session-signers/authorizations",
        method="POST",
        body=raw,
        headers={
            "POLY_BUILDER_API_KEY": BUILDER_KEY,
            "POLY_BUILDER_TIMESTAMP": timestamp,
            "POLY_BUILDER_PASSPHRASE": BUILDER_PASSPHRASE,
            "POLY_BUILDER_SIGNATURE": signature,
            "Idempotency-Key": secrets.token_hex(16),
        },
    )


HTML = """<!doctype html><meta charset=utf-8><title>Authorize AutoBTC Session Key</title>
<style>body{font:16px system-ui;max-width:720px;margin:48px auto;line-height:1.5}button{font-size:16px;padding:12px 16px}code{word-break:break-all}</style>
<h1>Autorizar Session Key de AutoBTC</h1><p>Esto no transfiere fondos. Phantom firmará un permiso CLOB de 180 días para el signer piloto.</p>
<p>Deposit Wallet: <code id=wallet></code></p><p>Session signer: <code id=signer></code></p><button id=authorize>Conectar Phantom y firmar autorización</button><pre id=status></pre>
<script>
const out=document.querySelector('#status');
async function load(){const meta=await (await fetch('/prepare')).json();wallet.textContent=meta.wallet;signer.textContent=meta.sessionSignerAddress;}
function phantomEvm(){return window.phantom?.ethereum?.isPhantom ? window.phantom.ethereum : null;}
async function signWithPhantom(provider, owner, typedData){const data=JSON.stringify(typedData);try{return await provider.request({method:'eth_signTypedData_v4',params:[owner,data]})}catch(error){if(!/missing|invalid parameters/i.test(String(error?.message||error)))throw error;return provider.request({method:'eth_signTypedData_v4',params:[data,owner]})}}
authorize.onclick=async()=>{try{const provider=phantomEvm();if(!provider)throw Error('Phantom no está activo para esta página. Abre 127.0.0.1:8765 en Edge, pulsa el icono de Phantom y permite el acceso al sitio.');const [owner]=await provider.request({method:'eth_requestAccounts'});const preparation=await (await fetch('/prepare',{headers:{'X-Owner':owner}})).json();if(preparation.error)throw Error(preparation.error);out.textContent='Solicitando firma en Phantom…';const sig=await signWithPhantom(provider,owner,preparation.typedData);out.textContent='Enviando autorización al Relayer…';const result=await (await fetch('/submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...preparation,owner,signature:sig})})).json();out.textContent=JSON.stringify(result,null,2)}catch(e){out.textContent='Error: '+e.message}}
load().catch(e=>out.textContent='Error: '+e.message);
</script>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, data: dict | str, status: int = 200) -> None:
        raw = data.encode() if isinstance(data, str) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8" if isinstance(data, str) else "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        try:
            if self.path == "/":
                self._send(HTML)
            elif self.path == "/prepare":
                owner = self.headers.get("X-Owner", "")
                if not owner:
                    # Browser supplies this after Phantom connection; metadata only on first load.
                    self._send({"wallet": WALLET, "sessionSignerAddress": _require_config()})
                else:
                    data = _authorization_typed_data(owner)
                    data.update({"wallet": WALLET, "owner": owner})
                    self._send(data)
            else:
                self._send({"error": "not found"}, 404)
        except Exception as exc:
            self._send({"error": str(exc)}, 400)

    def do_POST(self) -> None:
        try:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            required = ("owner", "signature", "nonce", "validUntil", "sessionSignerAddress")
            if not all(request.get(name) for name in required):
                raise ValueError("incomplete signed authorization")
            body = {"walletAddress": WALLET, "sessionSignerAddress": request["sessionSignerAddress"], "scopes": ["CLOB"], "validUntil": request["validUntil"], "nonce": request["nonce"], "deadline": request["typedData"]["message"]["deadline"], "signature": request["signature"]}
            self._send(_submit(body))
        except Exception as exc:
            self._send({"error": str(exc)}, 400)

    def log_message(self, *_args) -> None:
        pass


if __name__ == "__main__":
    print(f"Open http://{HOST}:{PORT} to authorize the configured Session Key.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
