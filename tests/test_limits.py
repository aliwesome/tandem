import time

import pytest

from tandem.limits import Limits, Meter


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("TANDEM_HOME", str(tmp_path))


def test_changes_are_saved():
    Limits().change({"up_mbps": 12.5, "phone_cores": 3})
    again = Limits()
    assert (again["up_mbps"], again["phone_cores"]) == (12.5, 3)


@pytest.mark.parametrize("bad", [{"up_mbps": -1}, {"nope": 1}, {"link": "x"}, {"wifi": "a b"}])
def test_bad_values_change_nothing(bad):
    limits = Limits()
    with pytest.raises(ValueError):
        limits.change({"phone_cores": 2, **bad})
    assert limits["phone_cores"] != 2


def test_meter_holds_the_rate():
    meter, started = Meter(lambda: 1_000_000), time.monotonic()
    for _ in range(10):
        meter.passed(50_000)
    assert 0.4 < time.monotonic() - started < 1.0
    assert meter.total == 500_000
