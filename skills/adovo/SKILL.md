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
