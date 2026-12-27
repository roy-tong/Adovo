---
name: adovo
description: Paid acquisition playbooks and controlled experiments across CN/global channels, with storefront message-match gating and net-cash POAS/NC-CAC verification (WeChat, Xiaohongshu, Douyin, Bilibili, Meta, Google, YouTube, TikTok, X + Shopify/Shopline/Stripe/PayPal).
---

# Adovo — Omnichannel Commercial Growth Engine (Paid PACE + Organic GTM + Copy Compliance, Pure-Rust Core)

Adovo is OVO Lab's unified commercial acquisition & growth mainline (**3+1 Architecture**: absorbing former **`Growovo`** organic social/community/outreach/quota/DNC operations and **`Folovo`'s marketing copy & landing-page compliance**, alongside the 11-channel paid **PACE** kernel), running natively through the pure-Rust `ovo adovo` / `adovo` (and compat alias `mkt`) binary and `adovo-mcp` server (zero Python runtime).

## Primary AI-Native Strategy & Typed Execution Loop (`adovo-mcp` / `ovo adovo`)

1. **Understand & Reformulate (Host AI owns semantics):** Extract goals, dynamic context `facts`, resource limits, and authoritative prohibitions (`exclusions` / `forbidden_actions` / `scoped_exclusions`). Pass `structured_intent` or 3–6 symptom/mechanism `expanded_queries` to **`ovo_strategy_search`** (`product: "adovo"`, compat alias `ovo_growovo_search`) or `ovo_session_open` (backed by whitened bilingual neural embeddings + 360-card 4-domain catalog).
2. **Inspect & Combine Situational Strategies:** Inspect `ovo_experience_catalog` (`product: "adovo"`) when tradeoffs arise, combine paid + organic `choices` or `novel_proposals`, record explicit `tradeoffs`, and attach `strategy_ids`, `scope`, `depends_on`, and `stop_if` to every `ActionNode`.
3. **Verify, Commit & Execute Typed DAG (`ovo_session_check` → `ovo_session_commit` → `ovo_session_execute`):** Execute read-only paid diagnostics (`ovo_adovo_diagnose`), multi-currency audits (`ovo_adovo_ops` `run_audit` / `fx_consolidate` / `geo_holdout`), Resovo/Askovo pain projection (`project_angles`), storefront PDP/DNA & landing-page compliance gates (`pdp_gate` / `check_dna` / `landing_compliance` / `adapt_copy`), organic account-quota & 2-pass DNC-safe outreach (`quota_check` / `cycle_feasibility` / `winback` / `cycle_postmortem`), and Ed25519-gated controlled rebalance (`rebalance`) with SQLite idempotency (`SKIPPED_IDEMPOTENT`).
4. **Closed-Loop Dynamic Re-planning (`ovo_session_observe`):** Any stockout, refund spike (`stop_if`), or user prohibition automatically invalidates only impacted nodes and transitive dependents while preserving unaffected scopes. Ingest postmortem lessons directly in natural language via `ovo_experience_ingest`.

## Core Operating Discipline

1. **Call `adovo_next` (MCP) or `adovo next` (CLI) first** to inspect the workspace state and follow its deterministic next step.
2. **Gate 0 Mandate is human-signed only**: Draft the capital & storefront Mandate (`adovo_draft_mandate`) with currency, daily spend cap, per-arm stop-loss, existing-buyer exclusion list hash, and storefront COGS/shipping/payment-fee baseline. Present the CLI sign-off command to the user; never claim an unsigned Mandate is active.
3. **Audit before spending (`adovo_audit_signals`)**: Before launching new ads, run the 4-dimension cross-border audit across Meta / Google (Search & PMax) / TikTok exports and Shopify / Shopline / Stripe / PayPal orders:
   - Checkout & payment redirect UTM/Click-ID survival;
   - Browser Pixel vs Server CAPI `event_id` deduplication;
   - Google PMax brand-search cannibalization & view-through inflation;
   - Storefront New-Customer (`is_first_order`) net cash after refunds & chargebacks (`Verified NC-CAC`, `Verified POAS`, `MER`).
4. **Never invent a second pain truth (`adovo_project_angles`)**: Read pain/need angles directly from Askovo's `04-findings/product-reasoning.json`.
5. **Orthogonal anti-collapse experiments (`adovo_plan_experiment`)**: Vary `Persona × Pain × Proof Mechanism × Creative Format` so Meta Andromeda does not collapse duplicate rewrites.
6. **Storefront PDP/Lander gate (`adovo_check_match`)**: Verify HTTP 200, SKU `InStock` status, price alignment, ad policy compliance, and hero headline pain match before staging.
7. **Paused-first staging & circuit breaker (`adovo_stage_paused`)**: Every ad set enters the platform as `PAUSED` with independent readback verification. Budget increases stay within the Mandate learning-phase step limit (default 20%).
8. **Three-tier net-profit reconciliation & family handoff (`adovo_reconcile` -> `adovo_export_family`)**: Keep `platform_*`, `observed_*`, and `verified_*` separate. Export `ovo.execution-usage/1` (`financialized: false`) and `adovo.media-spend/1` to **Verovo** for full-cost `CPAO`, and send `adovo.diagnostic-feedback/1` back to **Askovo**, **Folovo**, and **Growovo**.

For channel selection, call `adovo_plan_experiment` with `op=channel_catalog`, `channel_playbook`, or `portfolio_strategy`; the default `experiment_plan` operation still compiles the signed experiment. The catalog covers `wechat_official`, `xiaohongshu`, `douyin`, `wechat_channels`, `bilibili`, `meta`, `instagram`, `google`, `youtube`, `tiktok`, and `x`. Match `objective` to awareness, consideration, engagement, leads, or sales before choosing a campaign. Use `offline_only` channels through the authorized official platform workflow and Adovo's offline execution pack; do not imply a live API connection. Each channel has 10 source-linked atomic strategies. Select relevant `strategy_id` values from the playbook and put them in `arm.strategy_ids`; PACE validates channel/objective fit and preserves strategy/source snapshots in the plan and offline pack. Treat `operator_workflow` strategies as execution hypotheses, and use `deterministic_check` / `verified_metric_input` labels to distinguish current product automation.

## CLI Quick Reference (Pure-Rust `ovo adovo` / `adovo`)

- **Native Rust PACE Commands**: `adovo diagnose --input diag.json`, `adovo run-audit --input campaigns.json`, `adovo audit-stream --input ledger.ndjson`, `adovo project-angles --input product-reasoning.json`, `adovo pdp-gate --input pdp.json`, `adovo check-dna --input creatives.json`, `adovo geo-holdout --input geo.json`, `adovo fx-consolidate --input fx.json`, `adovo rebalance --input plan.json --trust-store trust-store.json`, `adovo serve --port 8787`, `adovo export-proof --input pack.json --out-dir ./proof`

- **Channel Catalog, Playbooks & Portfolio Strategy**: `adovo channels --region CN|GLOBAL`, `adovo playbook --channel <id> --objective sales|leads|awareness|consideration|engagement`, `adovo strategy --input strategy.json`; [methodology and input example](references/multichannel-paid-media-playbooks.md)
- **Interactive Console & Self-Serve Checkup**: `adovo serve` (opens `http://127.0.0.1:8787/`, `/workbench`, and `/pilot` for the Boss 5-Step WeChat MP Walkthrough)
- **v2.0 Boss 5-Step Walkthrough (WeChat MP / Tencent Ads)**: `adovo --workspace <ws> pilot status` -> `pilot submit --step 1|2|3 --input step.json` -> `pilot plan` -> `pilot approve --by <user>` -> `pilot guide` -> `pilot ingest --input metrics.json|csv` -> `pilot sync-datacube --begin-date ... --end-date ...` -> `pilot brief` | `pilot override ...` | `pilot memory` | `pilot eval` | `pilot demo`
- **Creative Intelligence (CN vs GLOBAL Playbooks + Multimodal Rubric + DNA Anti-Collapse + Funnel Diagnosis)**: Fetch CN/GLOBAL good-image & good-copy standards (`adovo creative playbook --platform <id>` or `--region CN|GLOBAL`) and the structured rubric (`adovo creative rubric --platform <id>`), inspect the actual full text + cover image / video keyframes, and submit an evidence-quoted `adovo.creative-review/1` (`adovo creative review --input review.json`) rather than relying on keyword heuristics. Run `adovo creative diversity --input batch.json` to block conceptual DNA clones, `adovo creative diagnose --input funnel.json` to pinpoint exact funnel bottlenecks (3s Hook / Hold / Title+Cover / Social Currency / Throttle), and `adovo creative leaderboard` to inspect account-calibrated winning & throttling DNA tags.
- **Live Storefront Probe**: `adovo --workspace <ws> probe-url --url "<url>"`
- **CSV Bleed Audit (EN/ZH + Stripe/PayPal)**: `adovo --workspace <ws> import --ad-csv <ads.csv> --channel meta --order-csv <orders.csv> --storefront-platform shopify [--gateway-csv <stripe.csv>]`
- **Mandate Draft & Human Sign**: `adovo --workspace <ws> mandate draft --spec mandate.json` -> `mandate token --mandate-id <id>` -> `mandate sign --mandate-id <id> --by <user> --token <nonce> --confirm APPROVE_ADOVO_MANDATE`
- **Askovo Projection & Plan**: `adovo --workspace <ws> project-angles --reasoning product-reasoning.json` -> `plan --spec plan.json` -> `check-match --plan-id <id> --snapshots snaps.json`
- **Paused Staging, RBAC Approval & Activation**: `adovo --workspace <ws> stage --plan-id <id> --match-id <id> [--adapter loopback|meta|google|tiktok]` -> `approve --actor <user> --role media_buyer --action approve_stage_live --target <mutation_id>` -> `activate --claim-key <key> --approval-id <apr_id>`
- **Guard, Fatigue, Rebalance & Multi-Market**: `guard --telemetry tel.json [--probe-live] [--notify outbox|feishu|slack]`, `fatigue --input fatigue.json`, `rebalance --input rebal.json`, `apply-rebalance --rebalance-id <id> --approval-id <apr_id>`, `multi-market --input fx.json`, `geo-lift --input geo.json`
- **Exports & Executive Report**: `export-offline --plan-id <id> --format csv --platform auto` (native CSV for meta/google/tiktok; generic reviewed pack for other registered channels), `export-vidovo --plan-id <id> --footage clip.insv`, `export-family --ledger-id <id>`, `export-proof --out-dir <dir>`, `report --out report.html`, `status`, `next`

## Extended Multi-Channel Operations

All extended behavior routes through `adovo.ops` and is shared with MCP via existing tools' `op` fields:

- **Capabilities & planning**: `adovo ops --op channel_capabilities`, `adovo strategy --input strategy.json --compare` (three scenarios), `adovo ops --op golden_replay` (22 synthetic scenarios).
- **Strategy governance**: `strategy_version`, `strategy_retire`, `strategy_versions`, `source_review_live`.
- **Execution & rights**: `native_pack`, `execution_receipt`, `rights_register`, `rights_evaluate`, `rights_fees`. Upload execution receipts only for PAUSED objects matching the pack; mismatches stay `NEEDS_REVIEW`.
- **Results & learning**: `outcomes`, `strategy_learning`, `strategy_channel_factors`, `creative_baseline`, `attribution_profile`, `lead_funnel`, `incrementality_design`, `incrementality_eval`, `marginal_rebalance`.
- **Read-only API connectors**: `adovo connector --provider instagram|youtube|x|douyin|tencent|xiaohongshu|bilibili --op <op> --account-id <id> --input <params.json>`. Credentials come only from environment (`ADOVO_META_ACCESS_TOKEN`, `ADOVO_GOOGLE_ACCESS_TOKEN` + `ADOVO_GOOGLE_DEV_TOKEN`, `ADOVO_X_ACCESS_TOKEN`, `ADOVO_OCEANENGINE_ACCESS_TOKEN`, `ADOVO_TENCENT_ACCESS_TOKEN`, `ADOVO_XHS_ACCESS_TOKEN`, `ADOVO_BILI_ACCESS_TOKEN`). These connectors block mutation-like paths. Use `connector_smoke` to persist smoke evidence; `injected_test` never implies live connectivity.
- **Controlled write & L3**: `canary` requires production permission proof and a named human (`canary_confirmed_by`) for live candidates and never auto-activates. `l3_protocol`, `l3_evidence`, `l3_token` (CLI only), `l3_eval`, `l3_export` prepare and audit the external pilot. Real review also requires `real_world_session: true`, the current `token_nonce`, and `confirmation_phrase: "VERIFY_REAL_EXTERNAL_L3"`. Synthetic fixtures and MCP calls cannot pass L3.

## Minimal JSON Input Shapes (CLI)

- **`mandate.json`**: `{"brand_name": "...", "storefront_platform": "shopify|shopline|shoplazza|woocommerce|custom", "storefront_domain": "shop.example.com", "currency": "USD", "channels": [{"channel": "meta", "account_id": "act_1"}], "daily_account_cap_minor": 50000, "arm_stop_loss_minor": 15000, "target_nc_cac_minor": 6500, "exclude_existing_customers_sha256": "<sha256-hex>"}` (include `exclude_existing_customers_sha256` before `stage`).
- **`plan.json`**: `{"projection_id": "ang_...", "channel": "meta", "campaign_name": "...", "arms": [{"arm_id": "arm_1", "pain_node_id": "PR01_pain", "proof_mechanism": "defect_comparison", "creative_format": "video_9x16", "hook_headline": "...", "first_3s_script": "...", "primary_copy": "...", "offer_price_minor": 19900, "sku_id": "SKU-1", "landing_url": "https://shop.example.com/products/p", "daily_budget_minor": 10000}]}`
  - Allowed `proof_mechanism`: `defect_comparison`, `unboxing_ugc_demo`, `founder_walkthrough`, `cost_audit_calculator`, `advertorial_review`, `social_proof_case`.
  - `creative_format` is channel-specific; inspect `adovo channels` or the playbook. Examples include `note_image_text`, `note_video`, `wechat_article`, `live_stream`, `shopping_feed`, `video_9x16`, `static_1x1`, `carousel_1x1`, `video_16x9`, and `search_rsa`.
- **`snaps.json`** (`check-match`): `{"<arm_id>": {"http_status": 200, "final_url": "<arm.tagged_url>", "html": "<html>...JSON-LD Product with InStock & matching price...</html>"}}`.
- **`tel.json`** (`guard`): `{"<arm_id>": {"spend_minor": 15000, "verified_orders": 0, "sku_in_stock": false, "landing_http_status": 200}}`.
- **`--gateway-csv`** (Stripe/PayPal): CSV with `Order ID` (or `Invoice Number`/`Reference`), `Type` (`charge`/`refund`/`dispute`) or `Status` (`refunded`/`disputed`), `Amount` (or `Amount Refunded`), `Fee`.
- **`reconcile.json`**: `{"plan_id": "exp_...", "currency": "USD", "storefront_platform": "shopify", "as_of_date": "2026-12-22T00:00:00Z", "platform_rows": [{"channel": "meta", "arm_id": "...", "spend_minor": 10000, "impressions": 5000, "clicks": 100, "click_conversions": 2, "view_conversions": 1, "claimed_revenue_minor": 59700}], "observed_sessions": [{"utm_content": "<arm.utm_content>", "sessions": 95, "add_to_cart": 10, "initiated_checkout": 4}], "storefront_orders": [{"order_id": "O1", "utm_content": "<arm.utm_content>", "utm_source": "meta", "financial_status": "paid", "customer": {"orders_count": 1}, "gross_paid_minor": 19900, "ordered_at": "2026-12-01T10:00:00Z"}]}`.


## AI-Native Strategy & Execution Loop (v4 Rust Core)

When handling open-ended paid-growth or independent-store requests via `ovo` CLI or MCP (`adovo-mcp` / `ovo mcp`), execute this autonomous closed loop without asking the user for strategy IDs or query keywords:

1. **Understand & Reformulate (Host AI owns semantics):** Extract goals, known facts, hard limits (`resource_capacities`), and authoritative prohibitions (`exclusions` / `forbidden_actions`, including double-negation or scope nuances). Generate 3–6 bilingual symptom/mechanism `expanded_queries`. Do not rely on surface keyword negation.
2. **Open Session & Retrieve (`ovo_session_open` / `ovo_strategy_search`):** Pass `query`, `expanded_queries`, `facts`, `resource_capacities`, and `exclusions`. When candidates are sparse or ambiguous, call `ovo_experience_catalog` (with `product: "adovo"` or across all 4 domains) to inspect the full active catalog and counterexamples.
3. **Compare, Combine, or Invent:** Select zero, one, or multiple catalog `choices`, or propose out-of-catalog ideas in `novel_proposals`. Record explicit `tradeoffs` (with rationale) whenever strategies have tension, and attach `strategy_ids` + `depends_on` to every action node.
4. **Verify & Commit via Rust (`ovo_session_check` → `ovo_session_commit`):** Let the Rust kernel validate fact freshness, exclusions, capacity overlaps, PDP/DNA/Geo-Holdout gates, and Ed25519 trust-store authorization before any external side effect.
5. **Observe & Re-plan (`ovo_session_observe`):** Whenever new facts, budget/stock changes, or user prohibitions arrive, call `ovo_session_observe` (`add_forbidden_actions` / `add_excluded_strategies` / updated `resource_capacities`). Re-plan only the returned `invalidated_nodes` while preserving unaffected committed actions.
