from research.fetch_btc_positioning_window import _pages
from research.replay_btc_positioning_window import prior_position_row


class _Response:
    def raise_for_status(self):
        return None

    def json(self):
        return [
            {"timestamp": 0}, {"timestamp": 900_000},
            {"timestamp": 1_800_000}, {"timestamp": 2_700_000},
        ]


class _Session:
    def get(self, *_args, **_kwargs):
        return _Response()


def test_pages_exclude_out_of_window_rows(monkeypatch):
    monkeypatch.setattr("research.fetch_btc_positioning_window.time.sleep", lambda _s: None)
    rows = _pages(_Session(), "https://example.test", {}, 900_000, 2_700_000)
    assert [row["timestamp"] for row in rows] == [900_000, 1_800_000]


def test_position_at_decision_has_one_bar_publication_lag():
    rows = [{"timestamp": x} for x in (900_000, 1_800_000, 2_700_000)]
    assert prior_position_row(rows, 2_700_000)["timestamp"] == 1_800_000
    assert prior_position_row(rows, 900_000) is None
    assert prior_position_row(rows, 5_400_000) is None
