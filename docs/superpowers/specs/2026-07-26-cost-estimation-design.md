# Cost estimation for Omnigent Usage Dashboard

**Date:** 2026-07-26  
**Status:** Approved  
**Parent:** `2026-07-26-omnigent-usage-dashboard-design.md`

## Goal

Show a usable cost figure when Omnigent does not store `total_cost_usd` (common for Cursor / `cursor-native-ui` sessions), using an editable per-agent price table.

## Behavior

- Prefer Omnigent **actual** cost when present.
- Otherwise **estimate** from token counts × agent rates in `pricing.yaml`.
- Grafana Cost panels use `display_cost_usd`; session table includes `cost_source` (`actual` | `estimated` | `none`).

## Estimate

```
(input_tokens / 1e6) * input_per_million_usd
+ (output_tokens / 1e6) * output_per_million_usd
+ (cache_read_input_tokens / 1e6) * cache_read_per_million_usd
```

Lookup `agents[agent_name]`, else `agents.default`.

## Notes

- Rates are **estimates**, not invoices.
- Omnigent currently records agent as e.g. `cursor-native-ui` and model key `default` — real Cursor model slugs are not available in `chat.db` for these sessions.
