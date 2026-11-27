"""P1 gate as a pytest: every scenario injects, alerts, is fixed by its ground-truth action, and recovers.

Needs the running stack (`make up`). Marked live, so CI skips it. ~20 min for all ten.
"""

import os

import pytest

from chaos import chaos
from chaos.scenario import load_all

pytestmark = pytest.mark.live


@pytest.mark.skipif(not os.environ.get("CHAOS_TOKEN"), reason="needs .env with CHAOS_TOKEN")
@pytest.mark.parametrize("sc", load_all(), ids=lambda s: s.id)
def test_scenario_round_trip(sc):
    with chaos._client() as c:
        assert chaos.gate(c, [sc])
