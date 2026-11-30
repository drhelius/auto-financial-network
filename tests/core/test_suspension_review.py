"""FRD-4.2: a suspended outlet reopens after the review period; inactive rings are not re-suspended."""

from types import SimpleNamespace

from afn_core import config as C
from afn_core.engine import DaySim


def _sim(day_index: int, carry: dict, suspended: list[str]) -> SimpleNamespace:
    base = SimpleNamespace(name="baseline", suspended=list(suspended))
    afn = SimpleNamespace(name="afn", suspended=list(suspended))
    return SimpleNamespace(closed=False, carry=carry, day_index=day_index, base=base, afn=afn,
                           lanes=lambda: (base, afn))


def test_suspension_lasts_review_days_then_reopens():
    carry: dict = {"rings": [{"ring_id": "R1", "outlets": ["OUT-001"], "active": True}]}
    for k in range(10, 10 + C.SUSPENSION_REVIEW_DAYS - 1):
        DaySim.finish(_sim(k, carry, ["OUT-001"]))
        assert carry["lanes"]["afn"]["suspended"] == ["OUT-001"]
        assert carry["lanes"]["afn"]["since"] == {"OUT-001": 10}
    DaySim.finish(_sim(10 + C.SUSPENSION_REVIEW_DAYS - 1, carry, ["OUT-001"]))
    assert carry["lanes"]["afn"]["suspended"] == [] and carry["lanes"]["baseline"]["suspended"] == []
    assert carry["rings"][0]["active"] is False  # dismantled: the weekly review skips it from now on
