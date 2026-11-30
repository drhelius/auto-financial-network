import json
from pathlib import Path

from afn_shared.models import AGENT_NAMES, DayBundle, DaySummary
from afn_shared.tools import OBSERVE_VIEWS, TOOLS, tools_for

FIXTURES = Path(__file__).resolve().parents[1] / "src" / "web" / "console" / "fixtures"


def test_fixtures_match_contracts():
    bundle = DayBundle.model_validate_json((FIXTURES / "bundle.sample.json").read_text())
    assert len(bundle.frames) == 64
    days = [DaySummary.model_validate(d) for d in json.loads((FIXTURES / "days.sample.json").read_text())]
    assert days[-1].date == bundle.day.date


def test_every_agent_has_tools_and_views():
    for agent in AGENT_NAMES:
        assert tools_for(agent), agent
        assert agent in OBSERVE_VIEWS
    for spec in TOOLS.values():
        spec.args.model_json_schema()
