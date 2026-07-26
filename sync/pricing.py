from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from sync.extract import SessionRow


@dataclass(frozen=True)
class AgentRates:
    input_per_million_usd: float
    output_per_million_usd: float
    cache_read_per_million_usd: float


@dataclass(frozen=True)
class PricingTable:
    agents: dict[str, AgentRates]

    def rates_for(self, agent_name: str | None) -> AgentRates | None:
        if agent_name and agent_name in self.agents:
            return self.agents[agent_name]
        return self.agents.get("default")


def load_pricing(path: str | Path) -> PricingTable:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    agents_raw = raw.get("agents") or {}
    agents: dict[str, AgentRates] = {}
    for name, vals in agents_raw.items():
        if not isinstance(vals, dict):
            continue
        agents[str(name)] = AgentRates(
            input_per_million_usd=float(vals.get("input_per_million_usd") or 0),
            output_per_million_usd=float(vals.get("output_per_million_usd") or 0),
            cache_read_per_million_usd=float(
                vals.get("cache_read_per_million_usd") or 0
            ),
        )
    return PricingTable(agents=agents)


def estimate_cost_usd(
    rates: AgentRates,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_input_tokens: int,
) -> float:
    return (
        (input_tokens / 1_000_000) * rates.input_per_million_usd
        + (output_tokens / 1_000_000) * rates.output_per_million_usd
        + (cache_read_input_tokens / 1_000_000) * rates.cache_read_per_million_usd
    )


def resolve_display_cost(
    row: SessionRow, pricing: PricingTable
) -> tuple[float | None, str]:
    """Return (display_cost_usd, cost_source).

    Prefer Omnigent actual cost; otherwise estimate from pricing table.
    """
    if row.total_cost_usd is not None:
        return float(row.total_cost_usd), "actual"
    rates = pricing.rates_for(row.agent_name)
    if rates is None:
        return None, "none"
    return (
        estimate_cost_usd(
            rates,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cache_read_input_tokens=row.cache_read_input_tokens,
        ),
        "estimated",
    )


def apply_display_costs(rows: list[SessionRow], pricing: PricingTable) -> None:
    for row in rows:
        display, source = resolve_display_cost(row, pricing)
        row.display_cost_usd = display
        row.cost_source = source
