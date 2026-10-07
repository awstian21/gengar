from types import SimpleNamespace

from core.live_redeemer import LiveRedeemer


class _Handle:
    def __init__(self, tx_hash):
        self.tx_hash = tx_hash

    def wait(self):
        return SimpleNamespace(transaction_hash=self.tx_hash)


class _Paginator:
    def __init__(self, items):
        self.items = items

    def iter_items(self):
        return iter(self.items)


class _RedeemClient:
    def __init__(self):
        self._ctx = SimpleNamespace(
            environment_config=SimpleNamespace(
                conditional_tokens="ctf", collateral_adapter="adapter"
            )
        )
        self.redeemed = []
        self.approved = []

    def get_trading_approvals_state(self):
        return SimpleNamespace(missing={"erc1155": ()})

    def list_positions(self, **_kwargs):
        return _Paginator([
            SimpleNamespace(condition_id="winner", current_value=2.25),
            SimpleNamespace(condition_id="loser", current_value=0),
        ])

    def redeem_positions(self, **kwargs):
        self.redeemed.append(kwargs)
        return _Handle("0xredeemed")


def test_live_redeemer_redeems_only_positive_resolved_positions():
    client = _RedeemClient()
    redeemed = LiveRedeemer(client, "wallet").redeem_available_once()

    assert redeemed == ["0xredeemed"]
    assert client.redeemed == [{
        "condition_id": "winner",
        "metadata": "Redeem resolved AutoBTC winner",
    }]
