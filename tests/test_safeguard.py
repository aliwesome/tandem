import pytest

from tandem.limits import DEFAULTS, clean
from tandem.safeguard import plan

GB = 1 << 30
CASES = [
    (11, 18 * GB, 4 * GB, {"slots": 6, "avail": 5.9 * GB}, "cable", 33e6, 2.0),
    (14, 48 * GB, 20 * GB, {"slots": 6, "avail": 5 * GB}, "wifi", 18e6, 22.0),
    (8, 8 * GB, 0.6 * GB, None, None, None, None),
    (1, 4 * GB, 2 * GB, {"slots": 6, "avail": None}, "wifi", 2e5, 300.0),
]


@pytest.mark.parametrize("case", CASES)
def test_sets_every_limit_within_its_range(case):
    values, notes = plan(*case)
    assert set(DEFAULTS) - set(values) == {"wifi", "phone_on", "safeguard"}
    assert all(clean(k, v) == v for k, v in values.items())
    assert {k for keys, _ in notes for k in keys} == set(values)


def test_wifi_is_capped_and_cable_is_not():
    cable, wifi = plan(*CASES[0])[0], plan(*CASES[1])[0]
    assert cable["up_mbps"] == cable["down_mbps"] == 0
    assert 0 < wifi["up_mbps"] < 18e6 / (1 << 20)


def test_stops_when_hot():
    assert plan(*CASES[0])[0]["cores_serious"] == 0
