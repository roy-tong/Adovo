# Adovo

**Test what converts. Scale what pays back.**

Open-source full-channel commercial growth engine inside **[OVO Lab](https://roy-tong.github.io/ovo/en.html)** (*Deliver Outcomes, Not Software Seats*) — unifying **11-channel paid acquisition**, **authorized organic social & B2B outreach** (consolidated from [Growovo](https://github.com/roy-tong/Growovo)), **creative & storefront landing-page compliance** (consolidated from [Folovo](https://github.com/roy-tong/Folovo) marketing workflows), and **independent 3-tier net-profit attribution**.

> **OVO Lab Product Consolidation (2026-12):** Adovo is now OVO Lab's unified commercial growth product line. Organic social operations, community engagement, B2B/creator outreach (with post-send readback & relationship memory), and SEO/GEO checks from **Growovo**, together with marketing ad scripts and storefront landing-page briefs from **Folovo**, are consolidated under **Adovo**. Upstream buyer-pain graphs come read-only from **[Resovo](https://github.com/roy-tong/Resovo)**; full-cost CPAO and financial proof bundles reconcile downstream via **[Verovo](https://github.com/roy-tong/Verovo)**.

*Scope: CN + global channel playbooks (110 source-linked strategies) for WeChat Official Accounts, Xiaohongshu, Douyin, WeChat Channels, Bilibili, Meta, Instagram, Google, YouTube, TikTok and X; authorized organic social, community & B2B outreach with post-send readback; 80-point AI Media Buyer Boss 5-Step Walkthrough (`adovo pilot` / `/pilot`), 2-minute operator cards for no-API channels, account memory & override ledger, automated 10-case QA exam (`100/100`, 0 veto violations), tracking & waste audit, live storefront URL/stockout probe, 4-layer creative intelligence (`adovo creative` rubric/review, 5-axis DNA anti-collapse, funnel diagnosis, DNA leaderboard, CN/global viral playbooks), WeChat T+1 datacube sync (`adovo pilot sync-datacube`), orthogonal pain-driven creative experiments, controlled `PAUSED`-first staging & circuit breaker, cross-channel POAS rebalancing, multi-market FX consolidation, Geo-Holdout incrementality, RBAC approvals, `ovo.proof/1` financial proof bundles, and local interactive browser console (`adovo serve` with `/`, `/workbench`, and `/pilot`). Engineering release `v2.2.0` (preview; L1/L2 verified; external live client L3 validation pending; not a delegated service).*

[OVO Lab unified website](https://roy-tong.github.io/ovo/en.html) · [Adovo product page](https://roy-tong.github.io/ovo/adovo/en.html) · [简体中文](README.zh-CN.md) · [Channel playbooks](skills/adovo/references/multichannel-paid-media-playbooks.md)

**Follow the build:** [X @elliwoodtong](https://x.com/elliwoodtong) · [Join the OVO Lab Discord](https://discord.gg/UqrM8MCXb)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

## Optional Rust PACE IR kernels

`adovo.pace` keeps Python as the default. Platform wheels include `adovo-kernel` when Cargo is available at build time. Set `ADOVO_KERNEL_BACKEND=rust` (or `shadow` for Python/Rust parity checking) to run `review_rebalance_ir`, `review_fx_consolidation_ir`, `stage_preflight_ir` and `review_ed25519_ir` through the Rust implementation. `ADOVO_KERNEL_BINARY` can point to an external binary. Missing binaries fall back to Python unless `allow_fallback=False`. All operations are pure JSON reviews and never create campaigns, sign production mandates or activate a staging plan; external L3 customer acceptance remains a separate gate.

## 30-Second Local Tryout (CLI + Browser Console)

```bash
pip install -e .
adovo demo           # Run full v1.0 cross-border storefront demo offline
adovo pilot demo     # Run zero-network v2.0 Boss 5-Step WeChat MP walkthrough & 10-case QA exam
adovo serve          # Open http://127.0.0.1:8787 (/ console, /workbench multichannel, /pilot 5-step)
```

`adovo demo` runs an offline cross-border independent storefront fixture (Meta ASC + Google PMax/Search + TikTok Ads against Shopify + Stripe/PayPal net settlements) through all seven **PACE** (*Paid Acquisition & Conversion Engine*) guards:

1. **Signal & Waste Audit (`adovo audit`)**: Catches PayPal checkout redirect UTM drops, missing Pixel/CAPI `event_id` double-counting, and Google PMax brand-search & repeat-buyer cannibalization.
2. **Resovo Angle Projection (`adovo project-angles`)**: Projects verified customer pain nodes read-only from Resovo's seven-node market reasoning chain (formerly Askovo) with SHA-256 provenance.
3. **Orthogonal Experiment Plan IR (`adovo plan`)**: Enforces 4-axis creative diversity (`Persona × Pain × Proof × Format`) so Meta Andromeda does not collapse cosmetic rewrites.
4. **Storefront Message-Match & Stockout Gate (`adovo check-match`)**: Blocks ad launch when the advertised Shopify SKU variant is `OutOfStock`, when prices conflict, or when claims lack evidence.
5. **Idempotent Ad Mutation Gateway (`adovo stage` / `adovo guard`)**: Stages approved experiments strictly as `PAUSED`, verifies independent readback, locks learning-phase budget jumps (>20%), and triggers automated stop-loss / stockout circuit breakers.
6. **Three-Tier Net-Profit Attribution (`adovo reconcile`)**: Deduplicates merchant/platform/order identities, applies only successful refunds and lost disputes, isolates unmatched or cross-currency events, and shares one maturation and contribution kernel across ledgers and bidding exports. Every ledger exposes replayable order lines; scale advice waits for reconciliation, maturation, buyer identity coverage and a minimum matured sample.
7. **OVO Family Interop (`adovo export-family` / `adovo apply-impact`)**: Emits `ovo.execution-usage/1` (`financialized: false`) and versioned `adovo.media-spend/1` for **Verovo** buyer recalculation, plus `adovo.diagnostic-feedback/1` for **Resovo**. Late refunds supersede old ledgers and withdraw stale scale advice without executing external budget actions.

## CN + Global Channel Playbooks

Choose the business outcome first, then generate a channel-specific campaign, native creative, measurement and scaling plan:

```bash
adovo channels --region CN
adovo channels --region GLOBAL
adovo playbook --channel xiaohongshu --objective leads
adovo playbook --channel youtube --objective awareness
adovo strategy --input strategy.json
```

The catalog ships **110 atomic strategies—10 per channel—with dated practitioner, community and official sources**. The portfolio strategy ranks compatible channels, caps budget fragmentation using your target acquisition cost, and allocates the exact daily budget in integer minor currency units. Every playbook covers account structure, creative, signal tracking, optimization and stop/scale rules. Experiment arms bind `strategy_ids` and retain source snapshots through offline execution and reconciliation. Meta / Google / TikTok retain their existing live API connectors; all channels support playbook-guided offline execution packs and three-tier outcome reconciliation.

See the [operator guide with platform sources](skills/adovo/references/multichannel-paid-media-playbooks.md) for the methodology and a `strategy.json` example. Roadmap, tickets, and execution status: `docs/multichannel-product-roadmap-20261224.md`, `docs/multichannel-development-tickets-20261224.md`, and `docs/multichannel-development-execution-20261224.md`. Extended operations share `adovo/ops.py` via `adovo ops --op ...` and MCP `op` values.

## Run Tests

```bash
python3 -m unittest discover -s tests -v
```

## Runtime security & reproducible packaging (2026-12-31)

- **MCP read/write plane separation**: keep default `ADOVO_MCP_PLANE` unset (`all`, task=10 / full=12 tools), or run two separate MCP processes: `ADOVO_MCP_PLANE=ingest` for agents that ingest upstream/external-derived content (read-only tools, data-only enum/count/hash outputs, no staging or rebalance application) and `ADOVO_MCP_PLANE=mutation` in the credentialed executor process (only `adovo_status`, `adovo_stage_paused`, plus `adovo_guard_tick` in `full` profile; no upstream text readers, free text hashed out of outputs). Mandate signing still requires the external independent approval authority (`approval-authority`).
- **Ledger vs cache storage**: `pace.sqlite3` holds `mutation_claims`, ledger/decision index rows and the append-only `ledger_events` SQLite table (UPDATE/DELETE blocked by triggers, WAL, `BEGIN IMMEDIATE` claim reservations), mirrored with `events.jsonl`. `pace_cache.sqlite3` holds `order_snapshots` and relationship-memory (`memory`) index rows and can be deleted and rebuilt without losing claims or chain history.
- **Money stop-loss transport & currency math**: financial circuit-breaker pauses refuse browser-bridge/DOM adapters and use official Marketing API clients; major currency and `costMicros` strings convert to integer minor units via exact Decimal `ROUND_HALF_UP` (`adovo/money_parse.py`).
- **Platform wheels**: `_platform-wheels.yml` (shared by GitHub Release preview and PR-only `wheel-check.yml`) builds `manylinux_2_28` x86_64 & aarch64 and `musllinux_1_2` x86_64 & aarch64 wheels in official pypa containers from unpacked sdist (eliminating bare `linux_x86_64` tags and missing ARM64 wheels) plus macOS x86_64/arm64 and `win_amd64`, verifying wheel tag, ELF/Mach-O/PE binary arch and binary execution. `setup.py` + `MANIFEST.in` remain intentional PEP 517 build hooks so sdist carries `kernel-rs` sources (with `kernel-rs/target` pruned).
