from pathlib import Path

from sync.extract import SessionRow
from sync.pricing import (
    AgentRates,
    PricingTable,
    apply_display_costs,
    estimate_cost_usd,
    load_pricing,
    resolve_display_cost,
)


def test_estimate_cost_usd():
    rates = AgentRates(
        input_per_million_usd=3.0,
        output_per_million_usd=15.0,
        cache_read_per_million_usd=0.3,
    )
    # 1M in + 1M out + 1M cache
    assert estimate_cost_usd(
        rates, input_tokens=1_000_000, output_tokens=1_000_000, cache_read_input_tokens=1_000_000
    ) == 18.3


def test_load_pricing_and_agent_lookup(tmp_path: Path):
    path = tmp_path / "pricing.yaml"
    path.write_text(
        """
agents:
  cursor-native-ui:
    input_per_million_usd: 3
    output_per_million_usd: 15
    cache_read_per_million_usd: 0.3
  default:
    input_per_million_usd: 1
    output_per_million_usd: 2
    cache_read_per_million_usd: 0
"""
    )
    table = load_pricing(path)
    assert table.rates_for("cursor-native-ui").input_per_million_usd == 3
    assert table.rates_for("unknown-agent").input_per_million_usd == 1


def _row(**kwargs) -> SessionRow:
    from datetime import datetime, timezone

    base = dict(
        session_id="x",
        title="t",
        agent_name="cursor-native-ui",
        status="idle",
        created_at=datetime(2026, 7, 26, tzinfo=timezone.utc),
        updated_at=datetime(2026, 7, 26, tzinfo=timezone.utc),
        workspace=None,
        parent_session_id=None,
        input_tokens=1_000_000,
        output_tokens=0,
        cache_read_input_tokens=0,
        total_tokens=1_000_000,
        total_cost_usd=None,
    )
    base.update(kwargs)
    return SessionRow(**base)


def test_resolve_prefers_actual():
    pricing = PricingTable(
        agents={
            "default": AgentRates(3, 15, 0.3),
        }
    )
    row = _row(total_cost_usd=9.99)
    display, source = resolve_display_cost(row, pricing)
    assert display == 9.99
    assert source == "actual"


def test_resolve_estimates_when_missing():
    pricing = PricingTable(
        agents={
            "cursor-native-ui": AgentRates(3, 15, 0.3),
        }
    )
    row = _row(total_cost_usd=None, input_tokens=1_000_000)
    display, source = resolve_display_cost(row, pricing)
    assert display == 3.0
    assert source == "estimated"


def test_apply_display_costs_mutates_rows():
    pricing = PricingTable(agents={"default": AgentRates(2, 0, 0)})
    rows = [_row(agent_name="other", input_tokens=500_000, total_cost_usd=None)]
    apply_display_costs(rows, pricing)
    assert rows[0].cost_source == "estimated"
    assert rows[0].display_cost_usd == 1.0
