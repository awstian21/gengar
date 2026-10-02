import asyncio

from core.demo_guard import DemoKillSwitch, install_clob_demo_guard


class FakeClient:
    def post_order(self, *_args, **_kwargs):
        raise AssertionError("real submission called")

    def post_orders(self, *_args, **_kwargs):
        raise AssertionError("real batch submission called")


def test_demo_guard_blocks_single_and_batch_submissions():
    install_clob_demo_guard(FakeClient)
    client = FakeClient()

    single = client.post_order(object())
    batch = client.post_orders([object(), object()])

    assert single["success"] is True
    assert single["dry_run"] is True
    assert len(batch) == 2
    assert all(item["dry_run"] for item in batch)


def test_demo_kill_switch_never_blocks_simulated_execution():
    switch = DemoKillSwitch()
    assert asyncio.run(switch.check(1.0, 0.1)) is False
    assert switch.state.triggered is False
