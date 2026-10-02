import pytest

from engine import tradfi_paper


def test_tradfi_runner_requires_all_hardcoded_paper_locks(monkeypatch):
    monkeypatch.setattr(tradfi_paper.auto_oil, "_PAPER_LOCKED", False)

    with pytest.raises(RuntimeError, match="AutoOil paper lock"):
        tradfi_paper._assert_paper_locks()


def test_tradfi_runner_accepts_current_paper_configuration():
    tradfi_paper._assert_paper_locks()
