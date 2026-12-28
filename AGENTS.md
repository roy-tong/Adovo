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
3. **Zero cross-product direct imports** (never `import askovo`, `growovo`, `verovo`, `folovo`, `vidovo`, or `resovo`). Cross-product exchange uses JSON schemas registered in `ovo-lab/contracts/family-schemas.json` (`adovo.*` plus family `ovo.task-state/1`, `ovo.task-result/1`, `ovo.execution-usage/1`, `ovo.capability-usage/1`, `ovo.proof/1`). Guard-pause notifications after an executed `PAUSED_REMOTE_ADSET` use product-local `adovo.guard-pause/1`, never the proposal-only `ovo.problem-resolution/1`.
4. **File & MCP size limits**: Every Python module stays strictly under 800 lines (`NEW_FILE_LIMIT = 800`); MCP task profile exposes 10 tools (`<= 12` ceiling).
5. **Canonical verdicts only**: Aggregate verdicts use `PASS / PASS_WITH_GAP / FAIL / BLOCKED / UNPROVEN / EXPIRED / NOT_APPLICABLE`; check-level verdicts use `PASS / FAIL / UNCHECKED / INDETERMINATE / EXPIRED`. Never invent `PASS_WITH_WARNING(S)`.
6. **Integer minor currency units**: Every monetary field (`*_minor`) must be an integer in minor units (e.g., cents) paired with an explicit `currency` code. Cross-currency addition and floating-point money accumulation are forbidden.
7. **Independent-authority Mandate approval**: CLI, MCP, Web and SDK can only draft Mandates and submit `PENDING` approval requests (`adovo mandate token`/`request` returns no nonce and never signs). An independent approval authority (`adovo approval-authority`, kept outside agent-writable workspaces) confirms with a separate approver credential token and signs an Ed25519 `adovo.mandate-approval-receipt/1` bound to signer, role, task, content hash, scope, budget and expiry. `adovo mandate attach` / `sign --receipt-file` consumes it atomically via the authority registry and requires its public key enrolled in the external trust store (`ADOVO_TRUST_STORE`, default `/etc/adovo/trusted-authorities.json`). Production trust stores must be owned by a different OS principal and not caller- or parent-writable; production verification talks only to an enrolled `broker_url` and rejects local authority-home registries. The broker signs verification responses and never exposes network approval; approval remains with the authority owner. `require_active_signed_mandate` re-checks signature, content hash, registry status/revocation, expiry, task/plan/channel scope and daily budget balance on every write and rebalance; legacy local signatures without receipts are suspended. `synthetic_test` realm receipts are rejected by production verifiers and live API adapters (allowed only on loopback/simulation paths with full registry checks). Never add skip-check test flags or self-sign via TTY.
8. **Askovo spine stays canonical**: `AngleProjection` reads Askovo `product-reasoning.json` read-only and hashes its content; never create a second pain/market truth. When upstream hypotheses change or invalidate, `adovo sync` marks dependent unlaunched plans `STALE_UPSTREAM`.
9. **Paused-first staging & storefront stockout protection**: `AdMutationGateway` creates remote campaigns/ad sets strictly as `PAUSED`, performs independent readback verification, enforces a learning-phase budget step ceiling (default 20%), and pauses active ad sets immediately on SKU `OutOfStock` / HTTP 5xx / stop-loss breach.
10. **Three-tier separated attribution**: Keep `platform_*`, `observed_*` and `verified_*` strictly separate. `pace/order_accounting.py` is the only order identity, refund/dispute eligibility, maturation and contribution kernel used by both ledgers and profit-signal exports. Identity is `merchant_id + storefront_platform + order_id` end to end; only successful refunds and lost disputes deduct cash, exact event replays count once, and equal-version conflicting events, unmatched references and currency conflicts stay open. Total contribution, known-new-customer contribution and pending first-purchase contribution stay separate. Ledgers carry replayable order lines, account/period/precision metadata and monotonic revision links; later observation days inherit the parent period, and scope mismatches are refused. Scale requires reconciliation, maturation, buyer identity coverage and the configured minimum matured sample. Withdraw only on an explicit business trigger; initial PASS, identical replay and stale revisions do not mutate or withdraw. Buyer rejection and supersession persist `adovo.period-decision/1`; feedback export reads that decision and can never revive withdrawn scale advice. Every transition write is replayable, and retries complete missing receipts/events without duplicating ledgers or withdrawals. Platform bidding exports use `currency_minor_unit` / `minor_to_major` / `format_major` and store-scoped order identities. Export `ovo.execution-usage/1` (`financialized: false`) and versioned `adovo.media-spend/1` for Verovo `CPAO`.
11. **Channel catalog and execution tiers**: `pace/channel_catalog.py` owns CN/global playbooks and must match `SUPPORTED_CHANNELS`; `LIVE_API_CHANNELS` separately gates real API writes. `channel_strategy.py` serves CLI and MCP without forking behavior. Channels without a live adapter use `offline_only` execution packs. Keep `reviewed_at` and official sources current, and label budget/outcome defaults as Adovo planning inputs rather than platform guarantees. `channel_sources.py` plus `cn_strategies.py` / `global_strategies.py` hold 10 source-linked atomic strategies per channel; preserve dates, evidence types, source scopes and PACE integration levels. Experiment arms may bind only known, objective-compatible `strategy_ids`, with source snapshots locked into the plan and offline pack.
12. **Extended workflow routing and external gates**: `adovo.ops` routes extended operations for `adovo ops` and MCP `op` values without adding task-profile tools. Outcome events, execution receipts, creative rights, strategy versions, learning, attribution profiles, incrementality and marginal rebalancing stay separate layers. Live read connectors live in `adapters/*_read.py` with mutation-like paths blocked in `read_base.py`. Real smoke uses `connector_smoke_evidence`; controlled live canary requires production permission proof plus a named human; synthetic fixtures and injected tests must never produce `L3_ACCEPTED`.

## Verification Commands

```bash
python3 -m unittest discover -s tests -v
python3 -m adovo.cli --version
python3 -m adovo.cli demo --json
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python3 -m adovo.mcp
```

`tests/test_family_contract_interop.py` always checks local envelope shapes. Set `OVO_LAB_HOME` to a local `ovo-lab` checkout (or run inside Family CI) to additionally validate real demo exports with `ovo_acceptance` model, execution-usage, capability descriptor and Proof Bundle validators. Proof Bundles intentionally keep P4 external buyer acceptance `UNCHECKED` (`proof` verdict `BLOCKED`, contract validation `PASS`) until real client L3 sign-off exists.
