# AGENTS.md — Adovo

Instructions for coding agents working inside this repository. If you arrived as a paid-growth execution agent (a user asked you to audit ad waste, test creative angles, or reconcile independent storefront revenue), read [`skills/adovo/SKILL.md`](skills/adovo/SKILL.md) instead of editing code.

## What this repository is

Adovo is OVO Lab's seventh product: **AI-native paid acquisition and independent storefront conversion verification** for cross-border brands and software teams. Its deterministic engine is **PACE** (*Paid Acquisition & Conversion Engine*).

Adovo ships three surfaces over one behavior:

- CLI: `adovo` (canonical behavior source of truth, including zero-network `adovo demo`)
- MCP: `adovo-mcp` (stdio JSON-RPC 2.0, zero external dependencies; default `ADOVO_MCP_PROFILE=task` exposes 10 high-level task tools, full profile exposes 12 tools)
- Skill: `skills/adovo/SKILL.md`

Do not fork behavior between the three surfaces.

## Architectural Redlines (OVO Family Alignment)

1. **Python 3.9–3.12 standard library only** for core code (`from __future__ import annotations`, no `match` statements, cross-platform file locks).
2. **Zero private workstation paths** in source code, docs, or tests.
3. **Zero cross-product direct imports** (never `import askovo`, `growovo`, `verovo`, `folovo`, `vidovo`, or `resovo`). Cross-product exchange uses JSON schemas registered in `ovo-lab/contracts/family-schemas.json` (`adovo.*` plus family `ovo.task-state/1`, `ovo.task-result/1`, `ovo.execution-usage/1`, `ovo.problem-resolution/1`, `ovo.capability-usage/1`).
4. **File & MCP size limits**: Every Python module stays strictly under 800 lines (`NEW_FILE_LIMIT = 800`); MCP task profile exposes 10 tools (`<= 12` ceiling).
5. **Canonical verdicts only**: Aggregate verdicts use `PASS / PASS_WITH_GAP / FAIL / BLOCKED / UNPROVEN / EXPIRED / NOT_APPLICABLE`; check-level verdicts use `PASS / FAIL / UNCHECKED / INDETERMINATE / EXPIRED`. Never invent `PASS_WITH_WARNING(S)`.
6. **Integer minor currency units**: Every monetary field (`*_minor`) must be an integer in minor units (e.g., cents) paired with an explicit `currency` code. Cross-currency addition and floating-point money accumulation are forbidden.
7. **Human-only Mandate signing**: `adovo mandate sign` requires a short-lived confirmation token issued via CLI and a named human signer. `adovo-mcp` refuses to sign or raise Mandate budget caps (`PermissionError`).
8. **Askovo spine stays canonical**: `AngleProjection` reads Askovo `product-reasoning.json` read-only and hashes its content; never create a second pain/market truth. When upstream hypotheses change or invalidate, `adovo sync` marks dependent unlaunched plans `STALE_UPSTREAM`.
9. **Paused-first staging & storefront stockout protection**: `AdMutationGateway` creates remote campaigns/ad sets strictly as `PAUSED`, performs independent readback verification, enforces a learning-phase budget step ceiling (default 20%), and pauses active ad sets immediately on SKU `OutOfStock` / HTTP 5xx / stop-loss breach.
10. **Three-tier separated attribution**: Keep `platform_*` (claimed by Meta/Google/TikTok), `observed_*` (storefront sessions/ATC/checkout/survey), and `verified_*` (net settled cash after refunds & chargebacks, new-customer `NC-CAC`, `NC-ROAS`, `POAS`, `MER`) strictly separate. Export `ovo.execution-usage/1` (`financialized: false`) and `adovo.media-spend/1` for Verovo `CPAO`.

## Verification Commands

```bash
python3 -m unittest discover -s tests -v
python3 -m adovo.cli --version
python3 -m adovo.cli demo --json
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python3 -m adovo.mcp
```
