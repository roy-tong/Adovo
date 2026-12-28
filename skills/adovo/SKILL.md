---
name: adovo
description: Paid acquisition playbooks and controlled experiments across CN/global channels, with storefront message-match gating and net-cash POAS/NC-CAC verification (WeChat, Xiaohongshu, Douyin, Bilibili, Meta, Google, YouTube, TikTok, X + Shopify/Shopline/Stripe/PayPal).
---

# Adovo — Omnichannel Commercial Growth Engine (Paid PACE + Organic GTM + Copy Compliance, Pure-Rust Core)

Adovo is OVO Lab's unified commercial acquisition & growth mainline (**3+1 Architecture**: absorbing former **`Growovo`** organic social/community/outreach/quota/DNC operations and **`Folovo`'s marketing copy & landing-page compliance**, alongside the 11-channel paid **PACE** kernel), running natively through the pure-Rust `ovo adovo` / `adovo` (and compat alias `mkt`) binary and `adovo-mcp` server (zero Python runtime).

## Primary AI-Native Strategy & Typed Execution Loop (`adovo-mcp` / `ovo adovo`)

1. **Understand & Reformulate (Host AI owns semantics):** Extract goals, dynamic context `facts`, resource limits, and authoritative prohibitions (`exclusions` / `forbidden_actions` / `scoped_exclusions`). Pass `structured_intent` or 3–6 symptom/mechanism `expanded_queries` to **`ovo_strategy_search`** (`product: "adovo"`, compat alias `ovo_growovo_search`) or `ovo_session_open` (backed by whitened bilingual neural embeddings + 360-card 4-domain catalog).
2. **Inspect & Combine Situational Strategies:** Inspect `ovo_experience_catalog` (`product: "adovo"`) when tradeoffs arise, combine paid + organic `choices` or `novel_proposals`, record explicit `tradeoffs`, and attach `strategy_ids`, `scope`, `depends_on`, and `stop_if` to every `ActionNode`.
3. **Bind Real Tools & Execute Typed DAG (`ovo_session_check` → `ovo_session_commit` → `ovo_session_execute`):** Query `ovo_experience_manage(op="list_executable_tools")` (or `ovo_session_execute(list_tools=true)`) to bind every executable `ActionNode` to an exact registered `tool` ID (`adovo.run_audit`, `adovo.pdp_gate`, `adovo.geo_holdout`, `adovo.check_dna`, `adovo.adapt_copy`, `adovo.winback`, `adovo.funnel`, `adovo.check_content`, `adovo.rebalance`, `adovo.export_proof`) plus `expected_outputs` for disk deliverables. Never leave free-text action names unmapped—classify non-Rust steps explicitly as `execution_kind: "host_step"` or `"human_step"` (which return `PENDING_*` and block downstream nodes until verified). Execution enforces live pre-execution retraction/policy checks, atomic cross-process idempotency (input-bound, independent of unrelated patches), and Ed25519 write authorization.
4. **Closed-Loop Dynamic Re-planning (`ovo_session_observe`):** Any stockout, refund spike (`stop_if`), or user prohibition automatically invalidates only impacted nodes and transitive dependents while preserving unaffected scopes. Ingest postmortem lessons directly in natural language via `ovo_experience_manage(op="ingest")` (or compat `ovo_experience_ingest`).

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
8. **Three-tier net-profit reconciliation & family handoff (`adovo_reconcile` -> `adovo_export_family`)**: Keep `platform_*`, `observed_*`, and `verified_*` separate. Deduplicate stable order identities, apply only settled fund events, and block scale until reconciliation, maturation, buyer identity and minimum samples pass. Export versioned order lines to **Verovo** for buyer replay, send feedback to **Resovo**, and use `apply-impact` or `ops --op apply_impact` to withdraw stale scale advice after evidence changes.

For channel selection, call `adovo_plan_experiment` with `op=channel_catalog`, `channel_playbook`, or `portfolio_strategy`; the default `experiment_plan` operation still compiles the signed experiment. The catalog covers `wechat_official`, `xiaohongshu`, `douyin`, `wechat_channels`, `bilibili`, `meta`, `instagram`, `google`, `youtube`, `tiktok`, and `x`. Match `objective` to awareness, consideration, engagement, leads, or sales before choosing a campaign. Use `offline_only` channels through the authorized official platform workflow and Adovo's offline execution pack; do not imply a live API connection. Each channel has 10 source-linked atomic strategies. Select relevant `strategy_id` values from the playbook and put them in `arm.strategy_ids`; PACE validates channel/objective fit and preserves strategy/source snapshots in the plan and offline pack. Treat `operator_workflow` strategies as execution hypotheses, and use `deterministic_check` / `verified_metric_input` labels to distinguish current product automation.

## CLI Quick Reference (Pure-Rust `ovo adovo` / `adovo`)

- **Unified 9-Group Grammar (`adovo <group> <action>`, `--help-all` for flat aliases)**:
  - `adovo audit <readiness|url|bleed|match|signals>` · `adovo creative <angles|sync|draft|check|lander-brief|video-brief>`
  - `adovo paid <sandbox|channels|playbook|strategy|plan|stage|activate|guard|rebalance|offline-pack>` · `adovo organic <outreach|post|reply|queue|quota|crm>`
  - `adovo mandate <draft|token|sign|verify|approve|inbox>` · `adovo ledger <reconcile|geo-lift|fx|profit-signals|margin-guard|export-verovo|export-proof>`
  - Guided & Console: `adovo pilot ...` | `adovo serve` (`:8787`) | `adovo status` | `adovo demo`
- **Native Rust PACE Commands**: `adovo diagnose --input diag.json`, `adovo run-audit --input campaigns.json`, `adovo audit-stream --input ledger.ndjson`, `adovo project-angles --input product-reasoning.json`, `adovo pdp-gate --input pdp.json`, `adovo check-dna --input creatives.json`, `adovo geo-holdout --input geo.json`, `adovo fx-consolidate --input fx.json`, `adovo rebalance --input plan.json --trust-store trust-store.json`, `adovo serve --port 8787`, `adovo export-proof --input pack.json --out-dir ./proof`

- **Channel Catalog, Playbooks & Portfolio Strategy**: `adovo channels --region CN|GLOBAL`, `adovo playbook --channel <id> --objective sales|leads|awareness|consideration|engagement`, `adovo strategy --input strategy.json`; [methodology and input example](references/multichannel-paid-media-playbooks.md)
- **Interactive Console & Zero-Login Audit / Pacing Sandbox / Agent Inbox**: `adovo serve` (opens strict-CSP `http://127.0.0.1:8787/`, `/audit` & `/checkup` zero-login 8-check readiness audit + outreach composer, `/campaigns/new` & `/workbench` single-screen Hamilton pacing & execution workbench, `/inbox` & `/inbox/preview` Before/After/Delta/Why review cards, and `/pilot` Boss 5-Step Walkthrough)
- **Zero-Login Readiness Audit, Pacing, Inbox & Profit Bidding CLI**:
  - `adovo checkup --preset shopify-dtc-bleed|oss-devtool-launch|wechat-mp-g3-leads|b2b-saas-stripe|apexrange-clean [--outreach cold_email_zh|cold_email_en|x_dm_en|wechat_dm_zh] [--deep-review]` or `adovo checkup --url "<landing-url>"`
  - `adovo pacing --budget-minor 150000 --currency USD --days 14 --shape flat|ramp|bell --primary-channel meta [--secondary-channel google --secondary-share-pct 20 --target-cac-minor 5000]`
  - `adovo inbox [--preview-out prelaunch-preview.html]`
  - `adovo export-profit-signals --orders orders.json [--loss-policy clamp_zero|exclude] [--csv-out google-profit.csv]`
- **v2.0 Boss 5-Step Walkthrough (WeChat MP / Tencent Ads)**: `adovo --workspace <ws> pilot status` -> `pilot submit --step 1|2|3 --input step.json` -> `pilot plan` -> `pilot approve --by <user>` -> `pilot guide` -> `pilot ingest --input metrics.json|csv` -> `pilot sync-datacube --begin-date ... --end-date ...` -> `pilot brief` | `pilot override ...` | `pilot memory` | `pilot eval` | `pilot demo`
- **Creative Intelligence (CN vs GLOBAL Playbooks + Multimodal Rubric + DNA Anti-Collapse + Funnel Diagnosis)**: Fetch CN/GLOBAL good-image & good-copy standards (`adovo creative playbook --platform <id>` or `--region CN|GLOBAL`) and the structured rubric (`adovo creative rubric --platform <id>`), inspect the actual full text + cover image / video keyframes, and submit an evidence-quoted `adovo.creative-review/1` (`adovo creative review --input review.json`) rather than relying on keyword heuristics. Run `adovo creative diversity --input batch.json` to block conceptual DNA clones, `adovo creative diagnose --input funnel.json` to pinpoint exact funnel bottlenecks (3s Hook / Hold / Title+Cover / Social Currency / Throttle), and `adovo creative leaderboard` to inspect account-calibrated winning & throttling DNA tags.
- **Live Storefront Probe**: `adovo --workspace <ws> probe-url --url "<url>"`
- **CSV Bleed Audit (EN/ZH + Stripe/PayPal)**: `adovo --workspace <ws> import --ad-csv <ads.csv> --channel meta --order-csv <orders.csv> --storefront-platform shopify [--gateway-csv <stripe.csv>]`
- **Mandate Draft & Human Sign**: `adovo --workspace <ws> mandate draft --spec mandate.json` -> `mandate token --mandate-id <id>` -> `mandate sign --mandate-id <id> --by <user> --token <nonce> --confirm APPROVE_ADOVO_MANDATE`
- **Askovo Projection & Plan**: `adovo --workspace <ws> project-angles --reasoning product-reasoning.json` -> `plan --spec plan.json` -> `check-match --plan-id <id> --snapshots snaps.json`
- **Paused Staging, RBAC Approval & Activation**: `adovo --workspace <ws> stage --plan-id <id> --match-id <id> [--adapter loopback|meta|google|tiktok]` -> `approve --actor <user> --role media_buyer --action approve_stage_live --target <mutation_id>` -> `activate --claim-key <key> --approval-id <apr_id>`
- **Guard, Fatigue, Rebalance & Multi-Market**: `guard --telemetry tel.json [--probe-live] [--notify outbox|feishu|slack]`, `fatigue --input fatigue.json`, `rebalance --input rebal.json`, `apply-rebalance --rebalance-id <id> --approval-id <apr_id>`, `multi-market --input fx.json`, `geo-lift --input geo.json`
- **Exports & Executive Report**: `export-offline --plan-id <id> --format csv --platform auto` (native CSV for meta/google/tiktok; generic reviewed pack for other registered channels), `export-vidovo --plan-id <id> --footage clip.insv`, `export-family --ledger-id <id>`, `apply-impact --input resovo-decision-impact.json`, `export-proof --out-dir <dir>`, `report --out report.html`, `status`, `next`

## Extended Multi-Channel Operations

All extended behavior routes through `adovo.ops` and is shared with MCP via existing tools' `op` fields. Use `apply_impact` with a `resovo.decision-impact/1` or `verovo.period-recalculation/1` document under `impact` to withdraw stale recommendations without external writes:

- **Capabilities & planning**: `adovo ops --op channel_capabilities`, `adovo strategy --input strategy.json --compare` (three scenarios), `adovo ops --op pacing_plan`, `adovo ops --op readiness_audit`, `adovo ops --op outreach_draft`, `adovo ops --op golden_replay` (22 synthetic scenarios).
- **Strategy governance**: `strategy_version`, `strategy_retire`, `strategy_versions`, `source_review_live`.
- **Execution, Agent Inbox & rights**: `native_pack` (with `preserve_post_id`, `creative_enhancement_lock` & multi-aspect ratio check), `execution_receipt`, `agent_inbox`, `profit_signals`, `rights_register`, `rights_evaluate`, `rights_fees`. Upload execution receipts only for PAUSED objects matching the pack; mismatches stay `NEEDS_REVIEW`.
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

## Continuous delegation and cross-session resume (AD-15 / AD-16)

When the user says "继续" (continue), "再补一波数据" (update), or returns days later, do not ask them to restate history. Use the shared `ops` service (identical across CLI `adovo ops --op ...`, MCP extended ops, and Web `/api/ops`):

- `adovo ops --op review --input review.json` (or `{}`) -> resumes the active account/project pilot, budget version, open items, unconfirmed actions and remaining budget (`null` with `balance_unknown: true` when unknown; never read unknown as 0).
- `adovo ops --op observe --input obs.json` -> ingests cumulative order snapshots (`snapshots`, `article_id`, `expected_order_ids`, `start`, `end`, `currency`, `target_read_cost_minor`, `business_goal`). Re-importing the same screenshot never double-counts. If one order is missing, only ask for that order (`missing_order_ids`), and `delta` stays `null` until complete.
- `adovo ops --op action_state` -> records `action_type` (`pause`, `manual_operator_card`, `new_commitment`) and optional `receipt`. Manual cards without a receipt and operator self-reports of a stop never clear open remote exposure; only `receipt_type: "platform_readback"` with `remote_status: "PAUSED"` confirms stop.
- `adovo ops --op close` -> closes a local review period only; it never pauses remote orders.
- Never claim background monitoring unless the host actually scheduled a job: Adovo's resume card states whether it is waiting for the user's next "继续".

The `custody_drill` op and `feedback_retract` op verify offline action-state invariants and retract stale cross-product feedback by reference. Passing an offline drill is not L3 acceptance.
