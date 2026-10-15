"""Offline defaults for the recovered project's local test suite.

These values are deliberately inert.  They keep collection independent from
the workstation's `.env` and make accidental HTTP or process execution fail
inside tests instead of reaching a real service.
"""

from __future__ import annotations

import os
import socket
import subprocess
import urllib.request

import pytest
import dotenv


_TEST_ENV = {
    "POLYMARKET_PRIVATE_KEY": "0x" + "11" * 32,
    "POLY_FUNDER_ADDRESS": "",
    "POLYMARKET_WALLET_ADDRESS": "",
    "POLYMARKET_PILOT_DEPOSIT_WALLET_ADDRESS": "",
    "RELAYER_API_KEY": "",
    "RELAYER_API_KEY_ADDRESS": "",
    "POLY_BUILDER_API_KEY": "",
    "POLY_BUILDER_API_SECRET": "",
    "POLY_BUILDER_API_PASSPHRASE": "",
    "JEV_API_KEY": "",
    "POLY_SIGNATURE_TYPE": "0",
    "POLYGON_RPC_URL": "http://offline.invalid",
    "TELEGRAM_BOT_TOKEN": "offline-token",
    "TELEGRAM_CHAT_ID": "0",
    "BANKROLL_USDC": "50",
    "KELLY_FRACTION": "0.25",
    "MAX_DAILY_LOSS_USDC": "10",
    "DRY_RUN": "true",
    "HAUNTER_BUDGET_USDC": "5",
}

os.environ.update(_TEST_ENV)
# Prevent `core.config` from loading local credentials while pytest collects.
dotenv.load_dotenv = lambda *_args, **_kwargs: False


@pytest.fixture(autouse=True)
def _offline_local_guard(monkeypatch):
    original_connect = socket.socket.connect
    original_create_connection = socket.create_connection

    def _is_loopback(address):
        host = address[0] if isinstance(address, tuple) else ""
        return host in {"127.0.0.1", "::1", "localhost"}

    def guarded_connect(sock, address):
        if _is_loopback(address):
            return original_connect(sock, address)
        raise AssertionError("network is disabled in local tests")

    def guarded_create_connection(address, *args, **kwargs):
        if _is_loopback(address):
            return original_create_connection(address, *args, **kwargs)
        raise AssertionError("network is disabled in local tests")

    def blocked_network(*_args, **_kwargs):
        raise AssertionError("network is disabled in local tests")

    def blocked_process(*_args, **_kwargs):
        raise AssertionError("subprocesses are disabled in local tests")

    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(urllib.request, "urlopen", blocked_network)
    monkeypatch.setattr(subprocess, "Popen", blocked_process)
    monkeypatch.setattr(subprocess, "run", blocked_process)
    monkeypatch.setattr(subprocess, "call", blocked_process)
    monkeypatch.setattr(subprocess, "check_call", blocked_process)
    monkeypatch.setattr(subprocess, "check_output", blocked_process)
