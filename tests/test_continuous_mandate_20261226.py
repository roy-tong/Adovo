"""Regression suite for the 2026-12-26 product review tickets AD-01 through AD-16."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.cli import main as cli_main
from adovo.demo import run_crossborder_demo
from adovo.mcp import TASK_TOOL_NAMES, handle_jsonrpc_message
from adovo.ops import execute_operation
from adovo.pace.attribution_ledger import reconcile_three_tier_ledger
from adovo.pace.business_objectives import evaluate_window_objectives
from adovo.pace.channel_strategy import build_scenario_comparison
from adovo.pace.creative_intelligence import calibrate_creative_review_with_memory, diagnose_creative_funnel
from adovo.pace.decision_engine import evaluate_decision
from adovo.pace.family_bridge import export_diagnostic_feedback, retract_diagnostic_feedback
from adovo.pace.geo_lift import evaluate_geo_holdout_incrementality
from adovo.pace.intake_gate import (
    PILOT_CONFIRM_PHRASE,
    approve_pilot_plan,
    generate_pilot_plan,
    load_or_init_pilot,
    submit_pilot_step,
)
from adovo.pace.marginal_rebalance import compute_marginal_rebalance, review_rebalance_ir
from adovo.pace.order_snapshots import compute_order_window, ingest_order_snapshots
from adovo.pace.outcomes import build_outcome_ledger, normalize_outcome_events
from adovo.pace.pilot_workflow import ingest_pilot_metrics_and_brief, run_wechat_pilot_demo
from adovo.pace.strategy_learning import compute_strategy_performance
from adovo.adapters.wechat_mp import parse_wechat_metrics_csv as parse_csv
from adovo.adapters.wechat_mp import reconcile_wechat_metrics
from adovo.adapters.wechat_datacube_read import merge_datacube_with_bean_spend
from adovo.store import PaceStore
from adovo.web_console import AdovoConsoleApp

PREV = "2026-12-23T21:28:00+08:00"
NOW = "2026-12-24T06:19:00+08:00"
KEY = "demo/elli/wechat/dec/CNY"


def _book(items, spend=1500):
    n = normalize_outcome_events(items, default_currency="USD", as_of_date="2026-12-26")
    b = build_outcome_ledger(
        events=n["events"], default_currency="USD",
        spend_rows=[{"channel": "meta", "strategy_id": "s1", "spend_minor": spend, "currency": "USD"}],
    )
    return n, b


class ContinuousMandateP0Tests(unittest.TestCase):
    def test_ad01_and_ad02_account_isolation_budget_version_and_stale_results(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = PaceStore(root / "iso")
            pa = load_or_init_pilot(s, account_id="A")
            pb = load_or_init_pilot(s, account_id="B")
            self.assertNotEqual(pa["pilot_id"], pb["pilot_id"])
            self.assertEqual(["A", "B"], [load_or_init_pilot(s, account_id=k)["account_id"] for k in ("A", "B")])
            submit_pilot_step(s, step=1, account_id="A", payload={
                "goal": "G1_READ", "audience_mode": "explore", "total_budget_minor": 20000, "daily_cap_minor": 10000,
                "target_unit_cost_minor": 10, "currency": "CNY",
            })
            submit_pilot_step(s, step=1, account_id="B", payload={
                "goal": "G1_READ", "audience_mode": "explore", "total_budget_minor": 80000, "daily_cap_minor": 30000,
                "target_unit_cost_minor": 12, "currency": "CNY",
            })
            self.assertEqual(20000, load_or_init_pilot(s, account_id="A")["steps"]["1"]["submission"]["total_budget_minor"])
            self.assertEqual(80000, load_or_init_pilot(s, account_id="B")["steps"]["1"]["submission"]["total_budget_minor"])
            proj2 = load_or_init_pilot(s, account_id="A", project_id="p2")
            self.assertEqual(1, proj2["current_step"])
            self.assertIsNone(proj2["steps"]["1"]["submission"])

            run_wechat_pilot_demo(root / "we")
            we = PaceStore(root / "we")
            state = load_or_init_pilot(we)
            old_plan_id = state["steps"]["4"]["plan_id"]
            first = state["steps"]["1"]["submission"]
            revised = dict(first, total_budget_minor=100000, daily_cap_minor=20000)
            z = submit_pilot_step(we, step=1, payload=revised)["pilot"]
            self.assertEqual(100000, z["steps"]["1"]["submission"]["total_budget_minor"])
            self.assertEqual("PASS", z["steps"]["1"]["verdict"])
            self.assertNotEqual("DONE", z["steps"]["4"]["status"])
            self.assertNotEqual("ACTIVE", z["steps"]["5"]["status"])
            self.assertIsNone(z["steps"]["4"]["plan_id"])
            old_plan = we.load_artifact("pilot", old_plan_id)
            self.assertEqual("SUPERSEDED", old_plan["status"])
            self.assertEqual(200000, old_plan["total_budget_minor"])

            old_brief = ingest_pilot_metrics_and_brief(
                we, rows=[{"date": "2026-12-24", "spend_minor": 5000, "reads": 200, "follows": 20, "impressions": 1000, "clicks": 40}],
                plan_id=old_plan_id, cumulative_spend_minor=30000,
            )
            self.assertTrue(old_brief["stale_plan"])
            self.assertEqual(0, old_brief["objective_review"]["new_budget_recommendation_minor"])
            after_late = load_or_init_pilot(we)
            self.assertIsNone(after_late["steps"]["4"]["plan_id"])
            self.assertNotEqual(old_brief["decision"]["decision_id"], after_late["steps"]["5"].get("last_decision_id"))

            new_plan = generate_pilot_plan(we)["plan"]
            self.assertNotEqual(old_plan_id, new_plan["plan_id"])
            approve_pilot_plan(we, signed_by="boss", confirmation_phrase=PILOT_CONFIRM_PHRASE)
            current = load_or_init_pilot(we)
            before_id = current["steps"]["5"]["last_decision_id"]
            ingest_pilot_metrics_and_brief(
                we, rows=[{"date": "2026-12-25", "spend_minor": 1000, "reads": 50, "follows": 5}],
                plan_id=old_plan_id, cumulative_spend_minor=31000,
            )
            self.assertEqual(before_id, load_or_init_pilot(we)["steps"]["5"].get("last_decision_id"))

    def test_ad03_ad04_ad11_outcomes_profit_idempotency_and_attribution(self) -> None:
        base = dict(source_record_id="O1", channel="meta", outcome_event="new_customer_order",
                    source_kind="order_system", gross_amount_minor=10000, currency="USD", strategy_ids=["s1"])
        _, t02 = _book([dict(base, cogs_minor=12000)])
        self.assertEqual(-2000, t02["summary"]["verified_contribution_profit_minor"])
        self.assertEqual(-2000, t02["rows"][0]["verified_contribution_profit_minor"])

        revised = dict(base, refund_minor=8000)
        n1, t03a = _book([base, revised])
        n2, t03b = _book([revised, base])
        self.assertEqual(2000, t03a["summary"]["verified_net_cash_minor"])
        self.assertEqual(2000, t03b["summary"]["verified_net_cash_minor"])
        self.assertEqual(1, t03a["summary"]["snapshot_discrepancy_orders"])

        # Explicit conflicting values without version -> held for reconciliation, never guessed into totals.
        hard_a, hard_b = dict(base, refund_minor=1000), dict(base, refund_minor=5000)
        nh, bh = _book([hard_a, hard_b])
        self.assertEqual(0, bh["summary"]["verified_net_cash_minor"])
        self.assertEqual(1, len(nh["pending_reconciliation_events"]))
        self.assertNotEqual("PASS", bh["verdict"])

        # Explicit revision 2 wins regardless of input order.
        r1 = dict(base, revision=1, refund_minor=0)
        r2 = dict(base, revision=2, refund_minor=3000)
        for pair in ([r1, r2], [r2, r1]):
            _, rb = _book(pair)
            self.assertEqual(7000, rb["summary"]["verified_net_cash_minor"])

        _, t04 = _book([dict(base, source_kind="operator_import")])
        self.assertEqual(0, t04["summary"]["verified_new_customers"])
        self.assertEqual([0], [r["verified_new_customers"] for r in t04["rows"]])
        self.assertEqual(1, t04["summary"]["unverified_new_customer_orders"])

        _, t05 = _book([dict(base, occurred_at="2026-12-25", maturation_days=7)])
        self.assertEqual(0, t05["summary"]["verified_new_customers"])
        self.assertEqual(1, t05["summary"]["maturing_verified_new_customer_orders"])
        self.assertEqual(0, t05["summary"]["verified_net_cash_minor"])

        _, t06 = _book([dict(base, strategy_ids=["s1", "s2"])])
        self.assertEqual(10000, t06["summary"]["verified_net_cash_minor"])
        self.assertTrue(t06["summary"]["tag_rows_non_additive"])
        self.assertEqual(10000, sum(r["verified_net_cash_minor"] for r in t06["rows"]))

        _, t07 = _book([base, dict(base, channel="google")])
        self.assertEqual(10000, t07["summary"]["verified_net_cash_minor"])
        self.assertEqual(1, t07["summary"]["verified_new_customers"])

        _, t08 = _book([dict(base, strategy_ids=[])])
        self.assertTrue(all(r["verified_nc_cac_minor"] is None for r in t08["rows"]))
        self.assertTrue(t08["summary"]["reconciliation_notes"])
        self.assertTrue(any(r.get("unattributed_gap_reasons") for r in t08["rows"]))

        # Same order id on two different shops both kept.
        _, cross_shop = _book([dict(base, shop_domain="a.example.com"), dict(base, shop_domain="b.example.com")])
        self.assertEqual(20000, cross_shop["summary"]["verified_net_cash_minor"])

        nctl, bctl = _book([base, base])
        self.assertEqual(1, nctl["duplicate_count"])
        self.assertEqual(10000, bctl["summary"]["verified_net_cash_minor"])

    def test_ad03_three_tier_t12_dedupe_and_unknown_first_order(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            demo = run_crossborder_demo(root / "shop")
            shop = PaceStore(root / "shop")
            pid = demo["experiment_plan"]["plan_id"]
            order = dict(order_id="O1", channel="meta", gross_paid_minor=10000, financial_status="paid",
                         ordered_at="2026-10-01T00:00:00Z", currency="USD")

            def tier3(orders):
                return reconcile_three_tier_ledger(
                    shop, plan_id=pid, platform_rows=[], observed_sessions=[], storefront_orders=orders,
                    as_of_date="2026-12-26T00:00:00Z",
                )["summary"]

            s1, s2, s3 = tier3([order]), tier3([order, order]), tier3([dict(order, is_first_order=False)])
            self.assertEqual(10000, s1["total_storefront_net_cash_minor"])
            self.assertEqual(0, s1["total_verified_new_customers"])
            self.assertEqual(1, s1["unclassified_customer_orders"])
            self.assertEqual(10000, s2["total_storefront_net_cash_minor"])
            self.assertGreaterEqual(s2["duplicate_order_rows_ignored"], 1)
            self.assertEqual(10000, s3["total_storefront_net_cash_minor"])
            both_shops = tier3([order, dict(order, shop_domain="other.example.com")])
            self.assertEqual(20000, both_shops["total_storefront_net_cash_minor"])

    def test_ad05_feedback_gating_and_retraction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            demo = run_crossborder_demo(root / "shop")
            shop = PaceStore(root / "shop")
            pid = demo["experiment_plan"]["plan_id"]
            aid = shop.load_artifact("plans", pid)["arms"][0]["arm_id"]
            base_order = dict(order_id="O1", channel="meta", gross_paid_minor=10000, financial_status="paid",
                              ordered_at="2026-12-25T00:00:00Z", currency="USD", arm_id=aid, is_first_order=True)
            l0 = reconcile_three_tier_ledger(
                shop, plan_id=pid, platform_rows=[dict(channel="meta", arm_id=aid, spend_minor=0, currency="USD")],
                observed_sessions=[], storefront_orders=[], as_of_date="2026-12-26T00:00:00Z",
            )
            fb0 = export_diagnostic_feedback(shop, ledger_id=l0["ledger_id"])
            self.assertEqual("INSUFFICIENT_SIGNAL", fb0["signals"][0]["classification"])
            self.assertEqual("observation_only", fb0["signals"][0]["export_policy"])

            l1 = reconcile_three_tier_ledger(
                shop, plan_id=pid, platform_rows=[dict(channel="meta", arm_id=aid, spend_minor=1000, impressions=5000, clicks=120, currency="USD")],
                observed_sessions=[], storefront_orders=[base_order], as_of_date="2026-12-26T00:00:00Z",
            )
            fb1 = export_diagnostic_feedback(shop, ledger_id=l1["ledger_id"])
            self.assertEqual("WAIT_FOR_MATURATION", fb1["signals"][0]["classification"])

            # Synthetic mature profitable ledger row -> SCALE_WINNER only for that narrow scope.
            mature_ledger = dict(l1)
            mature_ledger["cohort_state"] = "MATURED"
            row = dict(l1["rows"][0])
            row["tier3_verified"] = dict(row["tier3_verified"], cohort_state="MATURED", verified_nc_cac_minor=1000,
                                         verified_poas=2.0, verified_new_customers=5)
            mature_ledger["rows"] = [row]
            shop.save_artifact("ledgers", "synthetic_mature_ldg", mature_ledger)
            fbm = export_diagnostic_feedback(shop, ledger_id="synthetic_mature_ldg")
            self.assertEqual("SCALE_WINNER", fbm["signals"][0]["classification"])
            self.assertEqual("conditional_recommendation", fbm["signals"][0]["export_policy"])

            out = retract_diagnostic_feedback(shop, feedback_id=fbm["feedback_id"], reason="Refund correction arrived")
            self.assertEqual("RETRACTED", out["feedback"]["status"])
            self.assertEqual("retracted_do_not_consume", out["feedback"]["export_policy"])

    def test_ad06_budget_overcommitment_and_reservation_dedupe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            shop = PaceStore(Path(td))
            run_crossborder_demo(Path(td))
            shop = PaceStore(Path(td))
            cap = 60000
            reb = compute_marginal_rebalance(
                shop,
                channel_performance=[dict(channel=c, current_daily_minor=36000, cohort_state="MATURING", currency="USD") for c in ("meta", "google")],
                reservations=[
                    {"reservation_id": "r1", "amount_minor": 5000},
                    {"reservation_id": "r1", "amount_minor": 5000},
                    {"reservation_id": "r2", "amount_minor": 3000},
                ],
                receipts=[
                    {"receipt_id": "rc1", "reservation_id": "r2", "spend_minor": 2800},
                    {"receipt_id": "rc1", "reservation_id": "r2", "spend_minor": 2800},
                ],
            )
            self.assertTrue(reb["preexisting_overcommitment"])
            self.assertEqual(12000, reb["current_total_daily_minor"] - reb["daily_account_cap_minor"])
            self.assertEqual(17000, reb["overcommitment_gap_minor"])
            self.assertEqual(0, reb["new_commitment_allowance_minor"])
            self.assertEqual(5000, reb["active_reserved_minor"])
            self.assertEqual(2800, reb["settled_receipt_spend_minor"])
            self.assertEqual("OVERCOMMITTED_REQUIRES_REVIEW", reb["status"])
            self.assertEqual("FAIL", review_rebalance_ir(reb, backend="python")["verdict"])

    def test_ad07_wechat_decision_contract_and_30_replay_rules(self) -> None:
        def plan(store, budget=5000, count=2):
            items = [
                ("为什么我用 AI 做完一个团队的活，却更累了？", "晚饭前打开电脑，发现三个任务都在找我确认。过去我只需要做一次检查，现在要逐条检查每个决定。我把这次协作记录整理成了一份清单，看看哪些任务可以放手。"),
                ("第一次做硬件，我重新算了一笔返工账", "软件上线后可以逐步修正，硬件开模后的每次变动都关联多个供应商。本文记录了一次结构改动怎样影响交付，以及团队决定保留哪些设计。"),
            ]
            payloads = [
                dict(goal="G1_READ", audience_mode="explore", total_budget_minor=budget, daily_cap_minor=budget, duration_days=1, target_unit_cost_minor=6, currency="CNY"),
                dict(account_name="回放号", positioning="记录智能硬件与软件产品团队的工作实践",
                     recent_articles=[dict(title=str(i), reads=i, shares=4) for i in range(103, 108)],
                     candidates=[dict(title=t, content=c, url="https://example.org/" + str(i), natural_reads=120, cover_desc="桌面实拍") for i, (t, c) in enumerate(items[:count])]),
                dict(cta_type="follow_card", cta_target="关注卡片", welcome_message="谢谢关注，欢迎留言。", isolation_method="pre_post_baseline", execution_mode="operator_card", pause_sla_minutes=30),
            ]
            for step, payload in enumerate(payloads, 1):
                r = submit_pilot_step(store, step=step, payload=payload)
                self.assertIn(r["check"]["verdict"], ("PASS", "PASS_WITH_GAP"), r["check"])
            return generate_pilot_plan(store)["plan"]

        def obs(n=1):
            return parse_csv("日期,消耗,曝光量,点击量,阅读量,分享数\n" + ("2026-12-24,%s,%s,%s,%s,%s\n" % (15 / n, 10000 // n, 320 // n, 320 // n, 16 // n)) * n)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            demo = run_wechat_pilot_demo(root / "demo")
            self.assertEqual(100, demo["buyer_exam"]["score"])
            self.assertEqual([], demo["buyer_exam"]["veto_violations"])

            store = PaceStore(root / "pilot")
            p = plan(store)
            amounts = [a["total_budget_minor"] for a in p["arms"]]
            self.assertTrue(len(amounts) == 1 or min(amounts) >= 1800)
            q = plan(PaceStore(root / "solo"), 30000, 1)
            self.assertEqual(1, len({a["article_url"] for a in q["arms"]}))

            outs = [ingest_pilot_metrics_and_brief(store, rows=obs(n)) for n in (1, 2)]
            pair = [(r["reconciled"]["days_count"], r["decision"]["metrics_snapshot"]["verified_conversions"], r["decision"]["action"]) for r in outs]
            self.assertEqual(pair[0], pair[1])
            self.assertNotIn("真实净结果", outs[0]["brief"]["sections"]["verified_results"])

            missing = parse_csv("日期,消耗,阅读量,分享数\n2026-12-24,15,320,16\n")
            r = ingest_pilot_metrics_and_brief(store, rows=missing)["decision"]
            self.assertIsNone(r["metrics_snapshot"]["ctr"])
            self.assertNotEqual("ROTATE_CREATIVE", r["action"])
            self.assertEqual(0, reconcile_wechat_metrics([dict(reads=0, clicks=10)], goal="G1_READ")["observed_tier"]["gross_reads"])

            multi = PaceStore(root / "multi")
            mp = plan(multi, 30000)
            second = mp["arms"][1]["arm_id"]
            a = ingest_pilot_metrics_and_brief(multi, rows=[dict(obs()[0], arm_id=second)])["decision"]
            self.assertEqual(second, a["arm_id"])
            a = ingest_pilot_metrics_and_brief(multi, rows=[dict(row, arm_id=arm["arm_id"]) for arm, row in zip(mp["arms"], obs(2))])["decision"]
            self.assertNotIn(a["arm_id"], [x["arm_id"] for x in mp["arms"]])

            _, m1 = merge_datacube_with_bean_spend({"daily_totals": [dict(date="2026-12-24", reads=600, shares=23)]}, spend_rows=[dict(date="2026-12-24", spend_minor=541, attributed_reads=18, clicks=31)])
            self.assertEqual(18, m1["platform_tier"]["platform_results"])
            _, m2 = merge_datacube_with_bean_spend({"daily_totals": []}, spend_rows=[dict(date="2026-12-24", spend_minor=541, attributed_reads=18, clicks=31)])
            self.assertEqual(541, m2["platform_tier"]["spend_minor"])

            def decide(cost=1800, count=300, **kw):
                return evaluate_decision(store, goal="G1_READ", spend_minor=cost, budget_cap_minor=5000, stop_loss_minor=1600, target_unit_cost_minor=6,
                                         platform_conversions=count, verified_conversions=count, persist=False, **kw)["action"]
            self.assertNotEqual("SCALE_STEP", decide(1920))
            self.assertEqual("STOP_EXPERIMENT", decide(3300, 25, ctr=0.001))
            self.assertEqual("SCALE_STEP", decide())
            self.assertEqual("HARD_STOP", decide(5000, 800))
            self.assertNotEqual("SCALE_STEP", decide(1801))

            dna = dict(audience_hook="story", pain_angle="work", narrative_type="case", visual_format="cover", cta_pattern="read")
            diagnose_creative_funnel(store, platform="wechat_official", creative_id="sample", creative_dna=dna, elapsed_hours=6, spend_ratio=.1082, reads=18, record_to_memory=True)
            self.assertEqual(0, calibrate_creative_review_with_memory(store, creative_dna=dna)["calibration_delta"])

            self.assertEqual("REVIEW_FOR_RETEST", outs[0]["decision"]["action"])
            self.assertEqual("HOLD_OBSERVE", ingest_pilot_metrics_and_brief(store, rows=obs(), elapsed_hours=1)["decision"]["action"])
            weak = [dict(obs()[0], reads=18, spend_minor=1900, shares=0)]
            self.assertEqual("STOP_EXPERIMENT", ingest_pilot_metrics_and_brief(store, rows=weak, elapsed_hours=24)["decision"]["action"])
            self.assertEqual("HARD_STOP", ingest_pilot_metrics_and_brief(store, rows=obs(), cumulative_spend_minor=5000)["decision"]["action"])

            empty = parse_csv("日期,消耗,点击量\n2026-12-24,15,320\n")
            r = ingest_pilot_metrics_and_brief(store, rows=empty)
            self.assertEqual([None, "FREEZE_AND_CHECK_TRACKING"], [r["reconciled"]["platform_tier"]["platform_results"], r["decision"]["action"]])
            r = ingest_pilot_metrics_and_brief(store, rows=[dict(obs()[0], spend_minor=1900, reads=320)], tracking_healthy=False)
            self.assertIn(r["decision"]["action"], ("HARD_STOP", "STOP_EXPERIMENT"))
            self.assertNotIn(ingest_pilot_metrics_and_brief(store, rows=[dict(obs()[0], spend_minor=0)])["decision"]["action"], ("SCALE_STEP", "REVIEW_FOR_RETEST"))

            history = [dict(spend_minor=10000, reads=2074, follows=8), dict(spend_minor=4211, reads=713, follows=5),
                       dict(spend_minor=10000, reads=2116, follows=8), dict(spend_minor=445, reads=3, follows=0), dict(spend_minor=541, reads=18, follows=0)]
            p1 = reconcile_wechat_metrics(history, goal="G1_READ")["platform_tier"]
            p2 = reconcile_wechat_metrics(history, goal="G2_FOLLOWER")
            self.assertEqual([25197, 4924, 21, None], [p1["spend_minor"], p1["platform_results"], p2["platform_tier"]["platform_results"], p2["verified_tier"]["verified_results"]])
            _, hh = merge_datacube_with_bean_spend({"daily_totals": [dict(date="2026-12-24", reads=1000, follows=50)]},
                                                   spend_rows=[dict(date="2026-12-24", spend_minor=25197, attributed_follows=21)], goal="G2_FOLLOWER")
            self.assertEqual(21, hh["platform_tier"]["platform_results"])
            self.assertNotIn(ingest_pilot_metrics_and_brief(store, rows=[dict(obs()[0], reads=25, shares=1, spend_minor=0)], elapsed_hours=1)["decision"]["action"],
                             ("SCALE_STEP", "REVIEW_FOR_RETEST"))
            for field in (dict(reading_mode="cumulative"), dict(scope="account")):
                a = ingest_pilot_metrics_and_brief(store, rows=[dict(obs()[0], **field)])["decision"]
                self.assertEqual("FREEZE_AND_CHECK_TRACKING", a["action"])
            with self.assertRaises(ValueError):
                reconcile_wechat_metrics(parse_csv("币种,消耗,阅读量\nCNY,1,20\nUSD,1,20\n"), goal="G1_READ")

    def test_ad14_geo_zero_variance_permutation_and_design_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            s = PaceStore(Path(td))
            group = lambda v: [dict(pre_net_revenue_minor=10000, post_net_revenue_minor=10000 + v) for _ in range(2)]
            geo = evaluate_geo_holdout_incrementality(
                s, experiment_name="fixture", channel="meta", currency="USD", incremental_ad_spend_minor=1000,
                treatment_regions=group(5000), holdout_regions=group(0),
            )
            self.assertEqual("UNPROVEN", geo["verdict"])
            self.assertAlmostEqual(2 / 6, geo["metrics"]["p_value"], places=4)
            self.assertTrue(geo["design"]["design_limitations"])
            self.assertFalse(geo["incrementality_claim_exportable"])


class ContinuousMandateP1Tests(unittest.TestCase):
    def _snapshot_rows(self):
        raw = [
            (KEY, "year", "A", PREV, 1, 2976, 501, 35, 4),
            (KEY, "year", "B", PREV, 1, 3588, 497, 23, 1),
            (KEY, "other", "C", PREV, 1, 142, 2, 0, 0),
            (KEY, "year", "A", NOW, 1, 4131, 711, 40, 5),
            (KEY, "year", "B", NOW, 1, 5754, 968, 56, 3),
            (KEY, "other", "C", NOW, 1, 142, 2, 0, 0),
        ]
        return [dict(project_key=r[0], article_id=r[1], order_id=r[2], observed_at=r[3], revision=r[4],
                     currency="CNY", spend_minor=r[5], reads=r[6], shares=r[7], follows=r[8]) for r in raw]

    def test_ad08_snapshot_cross_session_deltas_and_conflict_guards(self) -> None:
        rows = self._snapshot_rows()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ingest_order_snapshots(PaceStore(root), project_key=KEY, snapshots=rows[:3])
            ingest_order_snapshots(PaceStore(root), project_key=KEY, snapshots=rows[3:])
            x = compute_order_window(PaceStore(root), project_key=KEY, article_id="year", expected_order_ids=["A", "B"], start=PREV, end=NOW)
            self.assertEqual(dict(spend_minor=3321, reads=681, shares=38, follows=3), x["delta"])
            self.assertEqual(dict(spend_minor=9885, reads=1679, shares=96, follows=8), x["cumulative"])
            self.assertEqual(210, x["orders"]["A"]["reads"])
            self.assertEqual(471, x["orders"]["B"]["reads"])
            self.assertIsNone(x["causal_increment"])
            self.assertEqual("READ_ONLY", x["execution"])

            ingest_order_snapshots(PaceStore(root), project_key=KEY, snapshots=list(reversed(rows)))
            self.assertEqual(x["delta"], compute_order_window(PaceStore(root), project_key=KEY, article_id="year", expected_order_ids=["A", "B"], start=PREV, end=NOW)["delta"])
            with self.assertRaises(ValueError):
                ingest_order_snapshots(PaceStore(root), project_key=KEY, snapshots=[dict(rows[0], follows=9)])

            inc = compute_order_window(PaceStore(root), project_key=KEY, article_id="year", expected_order_ids=["A", "D"], start=PREV, end=NOW)
            self.assertFalse(inc["complete"])
            self.assertIsNone(inc["delta"])
            self.assertEqual(["D"], inc["missing_order_ids"])
            self.assertEqual(1, len(inc["follow_up_questions"]))

            ingest_order_snapshots(PaceStore(root), project_key=KEY, snapshots=[dict(rows[3], revision=2, reads=712)])
            x2 = compute_order_window(PaceStore(root), project_key=KEY, article_id="year", expected_order_ids=["A", "B"], start=PREV, end=NOW)
            self.assertEqual(682, x2["delta"]["reads"])
            ingest_order_snapshots(PaceStore(root), project_key=KEY, snapshots=[dict(rows[3], revision=3, reads=1)])
            x3 = compute_order_window(PaceStore(root), project_key=KEY, article_id="year", expected_order_ids=["A", "B"], start=PREV, end=NOW)
            self.assertFalse(x3["complete"])
            self.assertEqual(["A"], x3["counter_reset_order_ids"])
            self.assertIsNone(x3["delta"])
            with self.assertRaises(ValueError):
                compute_order_window(PaceStore(root), project_key=KEY, article_id="year", expected_order_ids=["A", "B"], start=PREV, end=NOW, strict=True)

    def test_ad09_multi_goal_window_and_goal_change_new_version(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rows = self._snapshot_rows()
            store = PaceStore(root)
            ingest_order_snapshots(store, project_key=KEY, snapshots=rows)
            w = compute_order_window(store, project_key=KEY, article_id="year", expected_order_ids=["A", "B"], start=PREV, end=NOW)
            review = evaluate_window_objectives(w, target_read_cost_minor=6, target_follow_cost_minor=1000,
                                                article_total_read_change=737, prior_window_ratio=1.097, orders_running=True)
            self.assertEqual(0, review["new_budget_recommendation_minor"])
            a1 = review["answers"]["buy_reads_at_cap"]
            a2 = review["answers"]["buy_followers_or_long_term_readers"]
            a3 = review["answers"]["verify_paid_spillover"]
            self.assertTrue(a1["meets_target"])
            self.assertEqual("ALLOW_ORIGINAL_ORDERS_TO_CONTINUE", a1["action"])
            self.assertFalse(a2["retention_verified"])
            self.assertIsNotNone(a2["attributed_cost_display"])
            self.assertEqual("NO_EXTRA_ORDER_KEEP_CLEAN_POST_STOP_WINDOW", a3["action"])
            self.assertIsNone(a3["causal_increment"])
            self.assertIn("变便宜", review["headline"])

            run_wechat_pilot_demo(root / "we")
            we = PaceStore(root / "we")
            v0 = load_or_init_pilot(we)
            s1 = dict(v0["steps"]["1"]["submission"], goal="G1_READ")
            submit_pilot_step(we, step=1, payload=s1)
            v1 = load_or_init_pilot(we)
            self.assertEqual(int(v0["plan_version"]) + 1, int(v1["plan_version"]))

    def test_ad12_strategy_learning_dedupe_lead_objective_and_revocation(self) -> None:
        sid = next(t["strategy_id"] for t in __import__("adovo.pace.channel_catalog", fromlist=["get_playbook"]).get_playbook("meta")["strategies"] if "leads" in t["objectives"])
        rec = dict(channel="meta", strategy_ids=[sid], objective="leads", mature=True, spend_minor=10000,
                   qualified_leads=10, verified_outcomes=10, currency="USD", experiment_id="E1")
        dup = compute_strategy_performance(records=[rec] * 3, channel="meta", strategy_id=sid, objective="leads")
        self.assertEqual(1, dup["mature_experiments"])
        self.assertEqual("INSUFFICIENT_EVIDENCE", dup["sample_status"])

        three = compute_strategy_performance(records=[dict(rec, experiment_id="E%d" % i) for i in range(3)], channel="meta", strategy_id=sid, objective="leads")
        self.assertEqual("SUFFICIENT_FOR_SCOPED_PRIOR", three["sample_status"])
        self.assertNotEqual(0.25, three["recommended_factor"])
        self.assertIsNone(three["metrics"]["verified_poas"])
        self.assertEqual("qualified_lead_cost", three["learning_basis"])

        retracted = compute_strategy_performance(records=[dict(rec, experiment_id="E%d" % i, retracted=(i == 0)) for i in range(3)],
                                                 channel="meta", strategy_id=sid, objective="leads")
        self.assertEqual(2, retracted["mature_experiments"])

    def test_ad13_scenario_history_allocation_and_explanation(self) -> None:
        base = build_scenario_comparison(
            objective="sales", currency="USD", daily_budget_minor=30000, target_nc_cac_minor=2000,
            channels=["meta", "google", "tiktok"], verified_performance_scores={}, data_quality="verified", account_maturity="established",
        )
        factors = {p["channel"]: (0.25 if i == 0 else 4.0) for i, p in enumerate(base["scenarios"][2]["plans"])}
        changed = build_scenario_comparison(
            objective="sales", currency="USD", daily_budget_minor=30000, target_nc_cac_minor=2000,
            channels=["meta", "google", "tiktok"], verified_performance_scores=factors, data_quality="verified", account_maturity="established",
        )
        self.assertTrue(changed["history_used_for_budget_allocation"])
        for s0, s1 in zip(base["scenarios"], changed["scenarios"]):
            self.assertEqual(30000, s1["allocated_total_daily_minor"])
            self.assertNotEqual([p["channel"] for p in s0["plans"]], [p["channel"] for p in s1["plans"]])
            if len(s1["plans"]) > 1:
                self.assertTrue(any(p["budget_delta_vs_static_minor"] != 0 for p in s1["plans"]))

        unverified = build_scenario_comparison(
            objective="sales", currency="USD", daily_budget_minor=30000, target_nc_cac_minor=2000,
            channels=["meta", "google", "tiktok"], verified_performance_scores=factors, data_quality="partial",
        )
        self.assertFalse(unverified["history_used_for_budget_allocation"])
        for s in unverified["scenarios"]:
            self.assertIn("history_not_applied_reason", s)


class ContinuousDelegationSurfaceTests(unittest.TestCase):
    def test_ad15_three_fresh_sessions_and_cli_mcp_web_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ws = root / "ws"
            store = PaceStore(ws)
            rows = ContinuousMandateP1Tests()._snapshot_rows()
            obs = dict(
                snapshots=rows, project_key=KEY, article_id="year", expected_order_ids=["A", "B"],
                start=PREV, end=NOW, currency="CNY", target_read_cost_minor=6,
                article_total_read_change=737, prior_window_ratio=1.097, orders_running=True,
            )
            r_obs = execute_operation(store, "observe", obs)
            self.assertEqual(dict(spend_minor=3321, reads=681, shares=38, follows=3), r_obs["delta"])
            self.assertEqual(0, r_obs["new_budget_recommendation_minor"])

            # Missing only order D -> asks only D, delta stays None.
            r_miss = execute_operation(PaceStore(ws), "observe", dict(obs, expected_order_ids=["A", "D"]))
            self.assertEqual(["D"], r_miss["missing_order_ids"])
            self.assertIsNone(r_miss["delta"])
            self.assertEqual(1, len(r_miss["follow_up_questions"]))

            digests = []
            for _ in range(3):
                fresh = PaceStore(ws)
                out = execute_operation(fresh, "review", {})
                self.assertEqual("NO_PROJECT_YET", out["status"])
                self.assertFalse(out["monitoring"]["background_monitoring_active"])
                self.assertIn("未在后台盯盘", out["monitoring"]["honesty_note"])
                digests.append(out["resume_digest_sha256"])
            self.assertEqual(len(set(digests)), 1)

            # Seed a real pilot so resume returns project, budget and identical amounts across sessions.
            run_wechat_pilot_demo(root / "we")
            we = PaceStore(root / "we")
            s1_before = we.load_artifact("pilot", load_or_init_pilot(we)["pilot_id"])
            res = [execute_operation(PaceStore(root / "we"), "review", {}) for _ in range(3)]
            self.assertEqual(1, len({r["resume_digest_sha256"] for r in res}))
            self.assertTrue(all(r["remaining_budget_minor"] == 170000 for r in res))
            self.assertTrue(all(not r["balance_unknown"] for r in res))
            self.assertEqual(s1_before["plan_version"], res[0]["plan_version"])

            unknown_store = PaceStore(root / "unknown-balance")
            submit_pilot_step(unknown_store, step=1, payload={
                "goal": "G1_READ", "audience_mode": "explore", "total_budget_minor": 50000,
                "daily_cap_minor": 20000, "target_unit_cost_minor": 6, "currency": "CNY",
            })
            ru = execute_operation(PaceStore(root / "unknown-balance"), "review", {})
            self.assertIsNone(ru["remaining_budget_minor"])
            self.assertTrue(ru["balance_unknown"])

            # CLI parity
            payload_file = root / "review.json"
            payload_file.write_text("{}", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = cli_main(["--workspace", str(root / "we"), "ops", "--op", "review", "--input", str(payload_file)])
            self.assertEqual(0, code)
            cli_out = json.loads(buf.getvalue())
            self.assertEqual(res[0]["resume_digest_sha256"], cli_out["resume_digest_sha256"])

            # MCP parity through adovo_reconcile extended op without adding tools
            self.assertEqual(10, len(TASK_TOOL_NAMES))
            rpc = handle_jsonrpc_message({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "adovo_reconcile", "arguments": {"workspace": str(root / "we"), "op": "review", "payload": {}}},
            }, profile="task")["result"]
            self.assertFalse(rpc["isError"])
            mcp_out = json.loads(rpc["content"][0]["text"])
            self.assertEqual(res[0]["resume_digest_sha256"], mcp_out["resume_digest_sha256"])

            # Web /api/ops parity
            app = AdovoConsoleApp(root / "we", preload_demo=False)
            web_out = app.handle_api("/api/ops", {"op": "review"})
            self.assertEqual(res[0]["resume_digest_sha256"], web_out["resume_digest_sha256"])

            # Action states: manual card & operator self-report never clear open exposure.
            a1 = execute_operation(we, "action_state", {"action_id": "act-man", "action_type": "manual_operator_card"})
            self.assertFalse(a1["completed"])
            self.assertTrue(a1["included_in_open_commitments"])
            a2 = execute_operation(we, "action_state", {
                "action_id": "act-man", "action_type": "manual_operator_card",
                "receipt": {"receipt_type": "operator_report", "remote_status": "PAUSED"},
            })
            self.assertFalse(a2["completed"])
            self.assertTrue(a2["included_in_open_commitments"])
            a3 = execute_operation(we, "action_state", {
                "action_id": "act-man", "action_type": "manual_operator_card",
                "receipt": {"receipt_type": "platform_readback", "remote_status": "PAUSED"},
            })
            self.assertTrue(a3["completed"])
            self.assertFalse(a3["included_in_open_commitments"])

            closed = execute_operation(we, "close", {"summary_note": "period done"})
            self.assertFalse(closed["remote_orders_paused"])

    def test_ad16_limited_custody_drill_offline_pass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = execute_operation(PaceStore(Path(td)), "custody_drill", {})
            self.assertEqual("PASS", out["verdict"])
            self.assertEqual(out["check_count"], out["passed_count"])
            self.assertTrue(out["simulation_only"])
            self.assertFalse(out["real_external_write_performed"])
            self.assertEqual("NOT_L3_ACCEPTED", out["l3_acceptance_status"])


if __name__ == "__main__":
    unittest.main()
