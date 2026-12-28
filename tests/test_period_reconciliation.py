from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adovo.adapters.live_connectors import normalize_stripe_settlements
from adovo.adapters.storefront_reconcile import normalize_storefront_orders
from adovo.pace import attribution_ledger as ledger_mod
from adovo.pace import family_bridge as bridge
from adovo.pace import profit_signals as signals_mod
from adovo.ops import execute_operation
from adovo.store import PaceStore


class PeriodReconciliationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PaceStore(Path(self.tmp.name) / "workspace")
        self.plan = {"channel": "meta", "arms": [{"arm_id": "arm", "pain_node_id": "pain"}]}
        self.store.save_artifact("plans", "demo", self.plan)
        self.mandate = {
            "mandate_id": "synthetic",
            "currency": "USD",
            "storefront": {"default_cogs_bps": 4000, "default_shipping_minor": 500, "payment_fee_bps": 300},
            "targets": {"maturation_window_days": 7, "target_nc_cac_minor": 3500, "min_poas_x100": 150},
        }
        self.base = {
            "order_id": "O1",
            "utm_source": "meta",
            "utm_content": "adovo__c__pain__arm",
            "currency": "USD",
            "gross_paid_minor": 10000,
            "cogs_minor": 4000,
            "shipping_cost_minor": 500,
            "gateway_fee_minor": 300,
            "is_first_order": True,
            "financial_status": "paid",
            "ordered_at": "2026-12-01T00:00:00Z",
        }
        self.refund = {"id": "re_1", "status": "succeeded", "metadata": {"order_id": "O1"}, "amount": 2000, "currency": "usd", "charge": "ch_1"}
        patches = [
            patch.object(ledger_mod, "load_mandate_for_planning", return_value=self.mandate),
            patch.object(signals_mod, "load_mandate_for_planning", return_value=self.mandate),
            patch.object(bridge, "load_mandate_for_planning", return_value=self.mandate),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def run_case(self, raw, payload=None, supersedes=None, period_id=None, as_of_date="2026-12-28T00:00:00Z"):
        orders = normalize_storefront_orders(raw, gateway_settlements=normalize_stripe_settlements(payload or {}))
        args = {
            "store": self.store,
            "storefront_orders": orders,
            "as_of_date": as_of_date,
        }
        ledger = ledger_mod.reconcile_three_tier_ledger(
            **args,
            plan_id="demo",
            platform_rows=[{"arm_id": "arm", "spend_minor": 3000, "impressions": 1000, "clicks": 20}],
            observed_sessions=[],
            supersedes_ledger_id=supersedes,
            period_id=period_id,
        )
        export = signals_mod.export_profit_bidding_signals(**args)
        feedback = bridge.export_diagnostic_feedback(self.store, ledger_id=ledger["ledger_id"])
        return ledger, export, feedback

    def test_twelve_original_scenarios(self):
        cases = [
            ("base", [self.base], {}, 5200, "MATURED", "OBSERVE_MORE", 1),
            ("duplicate", [self.base, self.base], {}, 5200, "MATURED", "OBSERVE_MORE", 1),
            ("unknown_buyer", [{k: v for k, v in self.base.items() if k != "is_first_order"}], {}, 5200, "MATURED", "NEW_CUSTOMER_EVIDENCE_REQUIRED", 0),
            ("unknown_payment", [{k: v for k, v in self.base.items() if k != "financial_status"}], {}, 5200, "UNRECONCILED", "RECONCILIATION_REQUIRED", 0),
            ("missing_time", [dict(self.base, ordered_at="")], {}, 5200, "MATURING", "WAIT_FOR_MATURATION", 0),
            ("immature", [dict(self.base, ordered_at="2026-12-27T00:00:00Z")], {}, 5200, "MATURING", "WAIT_FOR_MATURATION", 0),
            ("partial", [self.base], {"refunds": [self.refund]}, 3200, "MATURED", "OBSERVE_MORE", 1),
            ("refund_replay", [self.base], {"refunds": [self.refund, self.refund]}, 3200, "MATURED", "OBSERVE_MORE", 1),
            ("failed_refund", [self.base], {"refunds": [dict(self.refund, status="failed")]}, 5200, "MATURED", "OBSERVE_MORE", 1),
            ("dispute_won", [self.base], {"disputes": [dict(self.refund, id="dp_1", status="won")]}, 5200, "MATURED", "OBSERVE_MORE", 1),
            ("orphan", [self.base], {"refunds": [dict(self.refund, metadata={})]}, 5200, "UNRECONCILED", "RECONCILIATION_REQUIRED", 0),
            ("full_refund", [self.base], {"refunds": [dict(self.refund, amount=10000)]}, -4800, "MATURED", "UNIT_ECONOMICS_REVIEW", 0),
            ("different_currency", [self.base], {"refunds": [dict(self.refund, currency="eur")]}, 5200, "UNRECONCILED", "RECONCILIATION_REQUIRED", 0),
        ]
        for name, raw, payload, profit, cohort, decision, exported in cases:
            with self.subTest(name=name):
                ledger, export, feedback = self.run_case(raw, payload)
                self.assertEqual(profit, ledger["summary"]["total_verified_gross_profit_minor"])
                self.assertEqual(cohort, ledger["cohort_state"])
                self.assertEqual(decision, feedback["signals"][0]["classification"])
                self.assertEqual(exported, export["exported_orders"])
                self.assertFalse(feedback["signals"][0]["scale_eligible"])
                if name == "duplicate":
                    self.assertEqual(1, len(ledger["order_lines"]))
                if name == "orphan":
                    self.assertIn("unmatched_settlement", {item["code"] for item in ledger["reconciliation_issues"]})

    def test_multi_store_identity_and_conflicting_refund_versions(self):
        store_a = dict(self.base, merchant_id="A")
        store_b = dict(self.base, merchant_id="B")
        refund = dict(self.refund, metadata={"order_id": "O1", "merchant_id": "A"})
        ledger, _, _ = self.run_case([store_a, store_b], {"refunds": [refund]})
        self.assertEqual(8400, ledger["summary"]["total_verified_gross_profit_minor"])
        self.assertEqual([2000, 0], [line["refunded_minor"] for line in ledger["order_lines"]])

        conflicting = [self.refund, dict(self.refund, amount=4000)]
        ledger, export, _ = self.run_case([self.base], {"refunds": conflicting})
        self.assertEqual(5200, ledger["summary"]["total_verified_gross_profit_minor"])
        self.assertEqual("UNRECONCILED", ledger["cohort_state"])
        self.assertIn("settlement_event_conflict", {item["code"] for item in ledger["reconciliation_issues"]})
        self.assertEqual(0, export["exported_orders"])

    def test_first_pass_recalculation_does_not_withdraw(self):
        original, _, feedback = self.run_case([self.base, dict(self.base, order_id="O2")])
        impact = {"schema": "verovo.period-recalculation/1", "recommendation_withdrawal_required": False, "previous_ledger_id": original["ledger_id"]}
        result = bridge.apply_decision_impact(self.store, impact)
        self.assertEqual(0, result["withdrawn_feedback"])
        self.assertEqual("ACTIVE", self.store.load_artifact("exports", feedback["feedback_id"])["status"])

    def test_two_distinct_refunds_add_but_pending_transition_counts_once(self):
        second = dict(self.refund, id="re_2", amount=1000)
        ledger, _, _ = self.run_case([self.base], {"refunds": [self.refund, second]})
        self.assertEqual(2200, ledger["summary"]["total_verified_gross_profit_minor"])

        pending = dict(self.refund, status="pending")
        ledger, export, _ = self.run_case([self.base], {"refunds": [pending, self.refund]})
        self.assertEqual(3200, ledger["summary"]["total_verified_gross_profit_minor"])
        self.assertEqual(3200, export["total_exported_profit_minor"])

    def test_refund_and_dispute_share_balance_transaction_without_double_count(self):
        dispute = dict(self.refund, id="dp_1", status="lost", balance_transaction="bt_1")
        refund = dict(self.refund, balance_transaction="bt_1")
        ledger, _, _ = self.run_case([self.base], {"refunds": [refund], "disputes": [dispute]})
        self.assertEqual(2000, ledger["order_lines"][0]["refunded_minor"])
        self.assertEqual(0, ledger["order_lines"][0]["chargeback_minor"])
        self.assertEqual(3200, ledger["summary"]["total_verified_gross_profit_minor"])

    def test_late_refund_supersedes_ledger_and_withdraws_old_scale(self):
        other = dict(self.base, order_id="O2")
        original, _, feedback = self.run_case([self.base, other])
        self.assertEqual("SCALE_WINNER", feedback["signals"][0]["classification"])
        revised, _, _ = self.run_case([self.base, other], {"refunds": [self.refund]}, supersedes=original["ledger_id"])
        self.assertEqual(2, revised["revision"])
        self.assertEqual(original["ledger_id"], revised["supersedes_ledger_id"])
        self.assertEqual("SUPERSEDED", self.store.load_artifact("ledgers", original["ledger_id"])["status"])
        replay = bridge.export_diagnostic_feedback(self.store, ledger_id=original["ledger_id"])
        self.assertEqual(feedback["feedback_id"], replay["feedback_id"])
        old = self.store.load_artifact("exports", feedback["feedback_id"])
        self.assertEqual("SUPERSEDED", old["status"])
        self.assertEqual("SCALE_WITHDRAWN", old["signals"][0]["classification"])
        self.assertFalse(old["signals"][0]["scale_eligible"])

    def test_ops_apply_impact_shares_cli_behavior(self):
        original, _, feedback = self.run_case([self.base, dict(self.base, order_id="O2")])
        impact = {"schema": "verovo.period-recalculation/1", "recalculation_id": "prc_test", "recommendation_withdrawal_required": True, "previous_ledger_id": original["ledger_id"], "source": {"previous_ref": original["ledger_id"]}}
        result = execute_operation(self.store, "apply_impact", {"impact": impact})
        self.assertEqual(1, result["withdrawn_feedback"])
        old = self.store.load_artifact("exports", feedback["feedback_id"])
        self.assertEqual("SUPERSEDED", old["status"])

    def test_missing_fund_event_id_is_open_not_silently_applied(self):
        anonymous = {k: v for k, v in self.refund.items() if k != "id"}
        ledger, export, feedback = self.run_case([self.base], {"refunds": [anonymous]})
        self.assertEqual(5200, ledger["summary"]["total_verified_gross_profit_minor"])
        self.assertEqual("UNRECONCILED", ledger["cohort_state"])
        self.assertIn("missing_settlement_event_id", {item["code"] for item in ledger["reconciliation_issues"]})
        self.assertEqual(0, export["exported_orders"])

    def test_changed_order_identity_without_revision_is_refused(self):
        changed = dict(self.base, gross_paid_minor=11000)
        with self.assertRaisesRegex(ValueError, "order identity conflict"):
            normalize_storefront_orders([self.base, changed])

    def test_late_refund_keeps_period_scope_across_observation_days(self):
        original, _, _ = self.run_case([self.base], period_id="weekly", as_of_date="2026-12-27T00:00:00Z")
        revised, _, _ = self.run_case([self.base], {"refunds": [self.refund]}, supersedes=original["ledger_id"], as_of_date="2026-12-28T00:00:00Z")
        self.assertEqual("weekly", revised["period_id"])
        self.assertEqual(2, revised["revision"])
        self.assertEqual(original["ledger_id"], revised["supersedes_ledger_id"])
        self.assertEqual(3200, revised["summary"]["total_verified_gross_profit_minor"])
        with self.assertRaisesRegex(ValueError, "period scope mismatch"):
            self.run_case([self.base], supersedes=original["ledger_id"], period_id="monthly")

    def test_buyer_rejection_persists_and_reexport_cannot_revive_scale(self):
        original, _, feedback = self.run_case([self.base, dict(self.base, order_id="O2")])
        impact = {
            "schema": "verovo.period-recalculation/1",
            "recalculation_id": "prc_reject",
            "recommendation_withdrawal_required": True,
            "current_ledger_id": original["ledger_id"],
            "source": {"source_ref": original["ledger_id"], "current_digest": "a" * 64},
        }
        result = bridge.apply_decision_impact(self.store, impact)
        self.assertEqual(1, result["withdrawn_feedback"])
        replay = bridge.export_diagnostic_feedback(self.store, ledger_id=original["ledger_id"])
        self.assertEqual("SUPERSEDED", replay["status"])
        self.assertFalse(replay["signals"][0]["scale_eligible"])
        decisions = [self.store.load_artifact("decisions", row["artifact_id"]) for row in self.store.list_artifacts("decisions")]
        self.assertEqual(1, len(decisions))
        self.assertEqual(original["ledger_id"], decisions[0]["ledger_id"])
        self.assertEqual(original["revision"], decisions[0]["ledger_revision"])
        self.assertEqual("prc_reject", decisions[0]["change_id"])

    def test_interrupted_transition_replays_without_duplicate_ledger(self):
        original, _, feedback = self.run_case([self.base, dict(self.base, order_id="O2")])
        with patch.object(bridge, "supersede_ledger_recommendations", side_effect=OSError("simulated interruption")):
            with self.assertRaises(OSError):
                self.run_case([self.base, dict(self.base, order_id="O2")], {"refunds": [self.refund]}, supersedes=original["ledger_id"])
        self.store = PaceStore(self.store.root)
        self.assertFalse(self.store.verify_event_chain()["valid"])
        revised, _, _ = self.run_case([self.base, dict(self.base, order_id="O2")], {"refunds": [self.refund]}, supersedes=original["ledger_id"])
        self.assertEqual(2, revised["revision"])
        self.assertEqual(2, len([row for row in self.store.list_artifacts("ledgers")]))
        old = self.store.load_artifact("exports", feedback["feedback_id"])
        self.assertEqual("SUPERSEDED", old["status"])
        self.assertFalse(old["signals"][0]["scale_eligible"])
        self.assertTrue(self.store.verify_event_chain()["valid"])

    def test_every_transition_write_failure_recovers_exactly_once(self):
        import json

        modes = ("previous_status", "workspace_state", "ledger_event", "decision", "decision_event", "feedback", "withdrawal", "withdrawal_event")
        for mode in modes:
            with self.subTest(mode=mode):
                root = Path(self.tmp.name) / ("recovery-" + mode)
                self.store = PaceStore(root)
                self.store.save_artifact("plans", "demo", self.plan)
                original, _, feedback = self.run_case([self.base, dict(self.base, order_id="O2")])
                original_save = self.store.save_artifact
                original_event = self.store.append_event
                original_update = self.store.update_state

                def fail_save(subdir, artifact_id, payload):
                    if mode == "previous_status" and subdir == "ledgers" and artifact_id == original["ledger_id"] and payload.get("status") == "SUPERSEDED":
                        raise OSError(mode)
                    if mode == "decision" and subdir == "decisions":
                        raise OSError(mode)
                    if mode == "feedback" and subdir == "exports" and artifact_id == feedback["feedback_id"] and payload.get("status") == "SUPERSEDED":
                        raise OSError(mode)
                    if mode == "withdrawal" and subdir == "exports" and str(artifact_id).startswith("wdw_"):
                        raise OSError(mode)
                    return original_save(subdir, artifact_id, payload)

                def fail_event(event_type, payload, **kwargs):
                    if mode == "ledger_event" and event_type == "attribution.reconciled" and payload.get("supersedes_ledger_id") == original["ledger_id"]:
                        raise OSError(mode)
                    if mode == "decision_event" and event_type == "family.period_decision_recorded":
                        raise OSError(mode)
                    if mode == "withdrawal_event" and event_type == "family.recommendation_withdrawn":
                        raise OSError(mode)
                    return original_event(event_type, payload, **kwargs)

                def fail_update(**updates):
                    if mode == "workspace_state" and updates.get("latest_ledger_id") != original["ledger_id"]:
                        raise OSError(mode)
                    return original_update(**updates)

                with patch.object(self.store, "save_artifact", side_effect=fail_save), patch.object(self.store, "append_event", side_effect=fail_event), patch.object(self.store, "update_state", side_effect=fail_update):
                    with self.assertRaises(OSError):
                        self.run_case([self.base, dict(self.base, order_id="O2")], {"refunds": [self.refund]}, supersedes=original["ledger_id"])
                self.store = PaceStore(root)
                revised, _, _ = self.run_case([self.base, dict(self.base, order_id="O2")], {"refunds": [self.refund]}, supersedes=original["ledger_id"])
                self.assertEqual(2, revised["revision"])
                self.assertEqual(2, len(self.store.list_artifacts("ledgers")))
                old = self.store.load_artifact("exports", feedback["feedback_id"])
                self.assertEqual("SUPERSEDED", old["status"])
                self.assertFalse(old["signals"][0]["scale_eligible"])
                withdrawals = [self.store.load_artifact("exports", row["artifact_id"]) for row in self.store.list_artifacts("exports") if str(row["artifact_id"]).startswith("wdw_")]
                self.assertEqual(1, len(withdrawals))
                events = [json.loads(line) for line in self.store.events_file.read_text(encoding="utf-8").splitlines() if line.strip()]
                self.assertEqual(1, sum(event["event_type"] == "family.recommendation_withdrawn" for event in events))
                self.assertTrue(self.store.verify_event_chain()["valid"])

    def test_all_supported_currencies_use_exact_platform_precision_and_store_identity(self):
        from adovo.schemas import SUPPORTED_CURRENCIES

        for currency in SUPPORTED_CURRENCIES:
            with self.subTest(currency=currency), patch.object(signals_mod, "load_mandate_for_planning", return_value=dict(self.mandate, currency=currency)):
                raw = [dict(self.base, merchant_id="A", currency=currency), dict(self.base, merchant_id="B", currency=currency)]
                orders = normalize_storefront_orders(raw)
                result = signals_mod.export_profit_bidding_signals(self.store, storefront_orders=orders, as_of_date="2026-12-28T00:00:00Z")
                expected = 5200 if currency == "JPY" else 52.0
                self.assertEqual([expected, expected], [event["custom_data"]["value"] for event in result["meta_capi_events"]])
                self.assertEqual(["A/shopify/O1", "B/shopify/O1"], [row["Order ID"] for row in result["google_offline_rows"]])
                self.assertEqual(["5200" if currency == "JPY" else "52.00"] * 2, [row["Conversion Value"] for row in result["google_offline_rows"]])


if __name__ == "__main__":
    unittest.main()
