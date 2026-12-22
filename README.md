# Adovo

**Test what converts. Scale what pays back.**

Open-source AI paid acquisition, independent storefront conversion verification, and controlled ad experimentation for cross-border brands.

*Scope: Meta / Google / TikTok tracking & waste audit, live storefront URL/stockout probe, orthogonal pain-driven creative experiments, controlled `PAUSED`-first staging & circuit breaker, cross-channel POAS rebalancing, multi-market FX consolidation, Geo-Holdout incrementality, RBAC approvals, `ovo.proof/1` financial proof bundles, and local interactive browser console (`adovo serve`). Engineering release `v1.0.0` (L1 verified; external live client L3 validation pending).*

[OVO Lab unified website](https://roy-tong.github.io/ovo/en.html) · [简体中文](README.zh-CN.md) · [Architecture & Family Spec](../01-族级文档/研发交付/OVO-Adovo-跨境付费增长与独立站转化核验方案-v1-20261221.md)

**Follow the build:** [X @elliwoodtong](https://x.com/elliwoodtong) · [Join the OVO Lab Discord](https://discord.gg/UqrM8MCXb)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

## 30-Second Local Tryout (CLI + Browser Console)

```bash
pip install -e .
adovo demo           # Run full v1.0 cross-border storefront demo offline
adovo serve          # Open http://127.0.0.1:8787 to experience the interactive console & live URL probe
```

`adovo demo` runs an offline cross-border independent storefront fixture (Meta ASC + Google PMax/Search + TikTok Ads against Shopify + Stripe/PayPal net settlements) through all seven **PACE** (*Paid Acquisition & Conversion Engine*) guards:

1. **Signal & Waste Audit (`adovo audit`)**: Catches PayPal checkout redirect UTM drops, missing Pixel/CAPI `event_id` double-counting, and Google PMax brand-search & repeat-buyer cannibalization.
2. **Askovo Angle Projection (`adovo project-angles`)**: Projects verified customer pain nodes read-only from Askovo's seven-node reasoning chain with SHA-256 provenance.
3. **Orthogonal Experiment Plan IR (`adovo plan`)**: Enforces 4-axis creative diversity (`Persona × Pain × Proof × Format`) so Meta Andromeda does not collapse cosmetic rewrites.
4. **Storefront Message-Match & Stockout Gate (`adovo check-match`)**: Blocks ad launch when the advertised Shopify SKU variant is `OutOfStock`, when prices conflict, or when claims lack evidence.
5. **Idempotent Ad Mutation Gateway (`adovo stage` / `adovo guard`)**: Stages approved experiments strictly as `PAUSED`, verifies independent readback, locks learning-phase budget jumps (>20%), and triggers automated stop-loss / stockout circuit breakers.
6. **Three-Tier Net-Profit Attribution (`adovo reconcile`)**: Separates platform-claimed ROAS from storefront behavior and net settled cash (after refunds, chargebacks, COGS, shipping, and gateway fees) to report true **New-Customer CAC (`NC-CAC`)**, **`POAS`**, and **`MER`**.
7. **OVO Family Interop (`adovo export-family`)**: Emits `ovo.execution-usage/1` (`financialized: false`) and `adovo.media-spend/1` for **Verovo** full-cost `CPAO`, plus `adovo.diagnostic-feedback/1` back to **Askovo**, **Folovo**, and **Growovo**.

## Run Tests

```bash
python3 -m unittest discover -s tests -v
```
