"""P1 gate as a pytest: every scenario injects, alerts, is fixed by its ground-truth action, and recovers.

Needs the running stack (`make up`). Marked live, so CI skips it. ~20 min for all ten.
"""

import os

import pytest

from chaos import chaos
from chaos.scenario import load_all

pytestmark = pytest.mark.live


@pytest.mark.skipif(os.environ.get("PAGER_LIVE") != "1", reason="live stack test; set PAGER_LIVE=1")
@pytest.mark.parametrize("sc", load_all(), ids=lambda s: s.id)
def test_scenario_round_trip(sc):
    with chaos._client() as c:
        assert chaos.gate(c, [sc], final_reset=False)
