---
name: adovo
description: Paid acquisition, storefront message-match gating, controlled ad staging, and net-cash POAS/NC-CAC verification for cross-border independent storefronts (Meta, Google, TikTok + Shopify/Shopline/Stripe/PayPal).
---

# Adovo — Paid Acquisition & Storefront Conversion Verification

Adovo is OVO Lab's paid-growth engine (**PACE**: *Paid Acquisition & Conversion Engine*). Delegate business goals — stopping wasted ad spend, testing evidence-backed pain angles, guarding against storefront stockouts, and reconciling net-cash `NC-CAC` / `POAS` — without exposing internal mechanics to the user.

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

## CLI Quick Reference (`python3 -m adovo.cli` or `adovo`)

- **Interactive Console & Self-Serve Checkup**: `adovo serve` (opens `http://127.0.0.1:8787/` and `/checkup`)
- **Live Storefront Probe**: `adovo --workspace <ws> probe-url --url "<url>"`
- **CSV Bleed Audit (EN/ZH + Stripe/PayPal)**: `adovo --workspace <ws> import --ad-csv <ads.csv> --channel meta --order-csv <orders.csv> --storefront-platform shopify [--gateway-csv <stripe.csv>]`
- **Mandate Draft & Human Sign**: `adovo --workspace <ws> mandate draft --spec mandate.json` -> `mandate token --mandate-id <id>` -> `mandate sign --mandate-id <id> --by <user> --token <nonce> --confirm APPROVE_ADOVO_MANDATE`
- **Askovo Projection & Plan**: `adovo --workspace <ws> project-angles --reasoning product-reasoning.json` -> `plan --spec plan.json` -> `check-match --plan-id <id> --snapshots snaps.json`
- **Paused Staging, RBAC Approval & Activation**: `adovo --workspace <ws> stage --plan-id <id> --match-id <id> [--adapter loopback|meta|google|tiktok]` -> `approve --actor <user> --role media_buyer --action approve_stage_live --target <mutation_id>` -> `activate --claim-key <key> --approval-id <apr_id>`
- **Guard, Fatigue, Rebalance & Multi-Market**: `guard --telemetry tel.json [--probe-live] [--notify outbox|feishu|slack]`, `fatigue --input fatigue.json`, `rebalance --input rebal.json`, `apply-rebalance --rebalance-id <id> --approval-id <apr_id>`, `multi-market --input fx.json`, `geo-lift --input geo.json`
- **Exports & Executive Report**: `export-offline --plan-id <id> --format csv --platform meta|google|tiktok`, `export-vidovo --plan-id <id> --footage clip.insv`, `export-family --ledger-id <id>`, `export-proof --out-dir <dir>`, `report --out report.html`, `status`, `next`

## Minimal JSON Input Shapes (CLI)

- **`mandate.json`**: `{"brand_name": "...", "storefront_platform": "shopify|shopline|shoplazza|woocommerce|custom", "storefront_domain": "shop.example.com", "currency": "USD", "channels": [{"channel": "meta", "account_id": "act_1"}], "daily_account_cap_minor": 50000, "arm_stop_loss_minor": 15000, "target_nc_cac_minor": 6500, "exclude_existing_customers_sha256": "<sha256-hex>"}` (include `exclude_existing_customers_sha256` before `stage`).
- **`plan.json`**: `{"projection_id": "ang_...", "channel": "meta", "campaign_name": "...", "arms": [{"arm_id": "arm_1", "pain_node_id": "PR01_pain", "proof_mechanism": "defect_comparison", "creative_format": "video_9x16", "hook_headline": "...", "first_3s_script": "...", "primary_copy": "...", "offer_price_minor": 19900, "sku_id": "SKU-1", "landing_url": "https://shop.example.com/products/p", "daily_budget_minor": 10000}]}`
  - Allowed `proof_mechanism`: `defect_comparison`, `unboxing_ugc_demo`, `founder_walkthrough`, `cost_audit_calculator`, `advertorial_review`, `social_proof_case`.
  - Allowed `creative_format`: `video_9x16`, `static_1x1`, `carousel_1x1`, `video_16x9`, `search_rsa`.
- **`snaps.json`** (`check-match`): `{"<arm_id>": {"http_status": 200, "final_url": "<arm.tagged_url>", "html": "<html>...JSON-LD Product with InStock & matching price...</html>"}}`.
- **`tel.json`** (`guard`): `{"<arm_id>": {"spend_minor": 15000, "verified_orders": 0, "sku_in_stock": false, "landing_http_status": 200}}`.
- **`--gateway-csv`** (Stripe/PayPal): CSV with `Order ID` (or `Invoice Number`/`Reference`), `Type` (`charge`/`refund`/`dispute`) or `Status` (`refunded`/`disputed`), `Amount` (or `Amount Refunded`), `Fee`.
- **`reconcile.json`**: `{"plan_id": "exp_...", "currency": "USD", "storefront_platform": "shopify", "as_of_date": "2026-12-22T00:00:00Z", "platform_rows": [{"channel": "meta", "arm_id": "...", "spend_minor": 10000, "impressions": 5000, "clicks": 100, "click_conversions": 2, "view_conversions": 1, "claimed_revenue_minor": 59700}], "observed_sessions": [{"utm_content": "<arm.utm_content>", "sessions": 95, "add_to_cart": 10, "initiated_checkout": 4}], "storefront_orders": [{"order_id": "O1", "utm_content": "<arm.utm_content>", "utm_source": "meta", "financial_status": "paid", "customer": {"orders_count": 1}, "gross_paid_minor": 19900, "ordered_at": "2026-12-01T10:00:00Z"}]}`.
