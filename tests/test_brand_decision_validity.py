"""Tests for non-circular recommendation, structured counterfactuals and brand validation module."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from adovo.pace.brand_decision_rules import compare_decision_signatures
from adovo.pace.brand_relationships import list_reader_profiles
from adovo.pace.brand_retrospective import (
    _compute_recommendation_core,
    _load_snapshot_ledger,
    build_weekly_review,
    recommend_next_week,
    record_post_snapshot,
    review_content_portfolio,
)
from adovo.pace.brand_validation import (
    SCHEMA_BRAND_BLIND_INVARIANCE_CHECK,
    SCHEMA_BRAND_CONSOLE_IMPORT,
    SCHEMA_BRAND_SELECTION_OUTCOME_CHECK,
    evaluate_selection_against_outcomes,
    import_publish_console_reviews,
    link_draft_to_work,
    verify_blind_recommendation_invariance,
)
from adovo.pace.brand_viewpoints import add_viewpoint_evidence, upsert_core_viewpoint
from adovo.store import PaceStore

CANONICAL_VERDICTS = {
    "PASS", "PASS_WITH_GAP", "FAIL", "BLOCKED", "UNPROVEN", "EXPIRED", "NOT_APPLICABLE",
}


def _seed_vp(store: PaceStore, vp_id: str, statement: str, account_id: str = "default", theme: str = "方法") -> None:
    upsert_core_viewpoint(
        store, account_id=account_id, viewpoint_id=vp_id, statement=statement, theme=theme, status="active",
    )


def _add_ev(store: PaceStore, vp_id: str, ev_id: str, summary: str, account_id: str = "default", verified: bool = True) -> None:
    add_viewpoint_evidence(
        store, account_id=account_id, viewpoint_id=vp_id, kind="case", summary=summary,
        source_ref="receipt://" + ev_id, verified=verified, evidence_id=ev_id,
    )


class NonCircularRecommendationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))

    def test_blind_invariance_and_tie_disclosure_without_writes(self) -> None:
        for vp_id in ("vp_a", "vp_b", "vp_c"):
            _seed_vp(self.store, vp_id, "观点陈述 " + vp_id, account_id="a")
            _add_ev(self.store, vp_id, "ev_" + vp_id, "已核验样本 " + vp_id, account_id="a")

        before_decisions = len(self.store.list_artifacts("decisions"))
        before_memory = len(self.store.list_artifacts("memory"))
        check = verify_blind_recommendation_invariance(
            self.store, account_id="a",
            extra_hidden_plans=[{"viewpoint_id": "vp_c", "action_type": "publish_angle"}, "必须选 vp_c", None],
        )
        self.assertEqual(check["schema"], SCHEMA_BRAND_BLIND_INVARIANCE_CHECK)
        self.assertEqual(check["verdict"], "PASS")
        self.assertIs(check["invariant"], True)
        self.assertGreaterEqual(check["scenarios_run"], 6)
        self.assertEqual(check["mismatches"], [])
        self.assertEqual(len(self.store.list_artifacts("decisions")), before_decisions)
        self.assertEqual(len(self.store.list_artifacts("memory")), before_memory)
        self.assertEqual(self.store.list_artifacts("decisions"), [])

        r0 = recommend_next_week(self.store, account_id="a")
        other_vp = "vp_b" if r0["viewpoint_id"] != "vp_b" else "vp_c"
        r1 = recommend_next_week(
            self.store, account_id="a",
            prior_planned_action="完全相反的原计划：一定讲另一个观点 XYZ 和 " + other_vp,
            prior_plan={"viewpoint_id": other_vp, "action_type": "publish_angle", "evidence_ids": []},
        )
        self.assertEqual(r0["viewpoint_id"], r1["viewpoint_id"])
        self.assertEqual([e["evidence_id"] for e in r0["new_evidence_to_use"]], [e["evidence_id"] for e in r1["new_evidence_to_use"]])
        self.assertEqual(r0["proposed_decision"], r1["proposed_decision"])
        self.assertEqual(r0["score_breakdown"]["candidate_scores"], r1["score_breakdown"]["candidate_scores"])
        self.assertEqual(r0["tie_status"], "tied")
        self.assertEqual(r0["tied_viewpoint_ids"], ["vp_a", "vp_b", "vp_c"])
        self.assertIn("破平不代表", r0["tie_disclosure"])
        self.assertEqual(r0["verdict"], "PASS_WITH_GAP")
        self.assertEqual(r0["score_breakdown"]["rule"], "reader_pull + organic trust_traction + fresh_evidence + continuity_penalty（信任分仅计 organic 满窗且缺失不当 0）；不读取原计划；总分降序、平分按 viewpoint_id 字典序并显式标 tie_status")
        self.assertIn(r0["verdict"], CANONICAL_VERDICTS)

    def test_unique_top_can_pass_and_empty_core_unproven(self) -> None:
        _seed_vp(self.store, "vp_1", "唯一高分观点", account_id="u")
        _seed_vp(self.store, "vp_2", "低分观点", account_id="u")
        for i in range(3):
            _add_ev(self.store, "vp_1", "ev_u%d" % i, "已核验证据%d" % i, account_id="u")
        record_post_snapshot(self.store, account_id="u", work_id="w_u", platform="x", viewpoint_id="vp_1",
                             elapsed_hours=200, metrics={"views": 800, "saves": 20, "post_new_followers": 5})
        core = _compute_recommendation_core(self.store, account_id="u")
        self.assertEqual(core["tie_status"], "unique_top")
        self.assertEqual(core["tied_viewpoint_ids"], ["vp_1"])
        self.assertEqual(core["tie_disclosure"], "")
        self.assertEqual(core["verdict"], "PASS")

        empty = recommend_next_week(self.store, account_id="empty_x", prior_plan={"viewpoint_id": "vp_1"})
        self.assertEqual(empty["verdict"], "UNPROVEN")
        self.assertIsNone(empty["viewpoint_id"])
        self.assertIsNone(empty["proposed_decision"])
        self.assertIsNone(empty["changed_vs_prior_plan"])
        self.assertEqual(empty["counterfactual"]["what_changed"]["comparison_status"], "MISSING_AFTER_DECISION_SIGNATURE")
        self.assertIn("观点", empty["one_thing_to_do"])


class StructuredCounterfactualTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))
        _seed_vp(self.store, "vp_main", "主观点：验收单减少返工", account_id="c")
        _add_ev(self.store, "vp_main", "ev_c1", "证据一号", account_id="c")
        _add_ev(self.store, "vp_main", "ev_c2", "证据二号", account_id="c")
        _seed_vp(self.store, "vp_alt", "备选观点", account_id="c")
        _add_ev(self.store, "vp_alt", "ev_a1", "备选证据一号", account_id="c")

    def test_compare_signatures_dimensions_and_prior_plan(self) -> None:
        rec = recommend_next_week(self.store, account_id="c")
        pd = rec["proposed_decision"]
        self.assertIsNotNone(pd)
        same = dict(pd, evidence_ids=list(reversed(pd["evidence_ids"])))
        cmp_same = compare_decision_signatures(same, pd)
        self.assertIs(cmp_same["changed"], False)
        self.assertEqual(cmp_same["changed_dimensions"], [])

        r_same = recommend_next_week(self.store, account_id="c", prior_plan=same)
        self.assertIs(r_same["changed_vs_prior_plan"], False)
        self.assertEqual(r_same["decision_change_dimensions"], [])
        self.assertEqual(r_same["counterfactual"]["what_changed"]["comparison_status"], "COMPARED_STRUCTURED")
        self.assertEqual(r_same["counterfactual"]["without_adovo"]["evidence_ids"], pd["evidence_ids"])
        self.assertEqual(r_same["counterfactual"]["with_adovo"], pd)
        self.assertEqual(r_same["counterfactual"]["did_it_help"]["verdict"], "UNPROVEN")
        self.assertNotIn("schema", r_same["counterfactual"]["did_it_help"])

        cmp_ev = compare_decision_signatures(dict(pd, evidence_ids=["ev_only_new"]), pd)
        self.assertIs(cmp_ev["changed"], True)
        self.assertEqual(cmp_ev["changed_dimensions"], ["evidence"])
        other_action = "collect_evidence" if pd["action_type"] != "collect_evidence" else "publish_angle"
        cmp_act = compare_decision_signatures(dict(pd, action_type=other_action), pd)
        self.assertEqual(cmp_act["changed_dimensions"], ["action"])
        cmp_topic = compare_decision_signatures(dict(pd, viewpoint_id="vp_totally_other"), pd)
        self.assertEqual(cmp_topic["changed_dimensions"], ["topic"])

        r_str = recommend_next_week(self.store, account_id="c", prior_planned_action="一段中文文字描述")
        self.assertIsNone(r_str["changed_vs_prior_plan"])
        self.assertEqual(r_str["counterfactual"]["what_changed"]["comparison_status"], "UNSTRUCTURED_PRIOR_PLAN")
        r_none = recommend_next_week(self.store, account_id="c")
        self.assertIsNone(r_none["changed_vs_prior_plan"])
        self.assertEqual(r_none["counterfactual"]["what_changed"]["comparison_status"], "PRIOR_PLAN_NOT_PROVIDED")
        self.assertEqual(r_none["prior_planned_action"], "")

    def test_weekly_review_uses_structured_signatures_not_prose(self) -> None:
        w1 = build_weekly_review(self.store, account_id="c", period_label="W1")
        self.assertIsNone(w1["decision_changed_vs_last_review"])
        self.assertIsNone(w1["changed_vs_prior_plan"])
        last_sig = w1["next_week_decision"]["proposed_decision"]
        self.assertIsNotNone(last_sig)

        w2 = build_weekly_review(
            self.store, account_id="c", period_label="W1",
            prior_planned_action="散文措辞完全改写但结构化选择未变", prior_plan=dict(last_sig),
        )
        self.assertIs(w2["decision_changed_vs_last_review"], False)
        self.assertEqual(w2["decision_changed_dimensions_vs_last_review"], [])
        self.assertEqual(w2["counterfactual"], w2["next_week_decision"]["counterfactual"])
        self.assertIs(w2["changed_vs_prior_plan"], False)

        for i in range(2, 5):
            _add_ev(self.store, "vp_alt", "ev_a%d" % i, "追加备选证据%d" % i, account_id="c")
        w3 = build_weekly_review(self.store, account_id="c", period_label="W1", prior_plan=last_sig)
        self.assertIs(w3["decision_changed_vs_last_review"], True)
        self.assertIn("topic", w3["decision_changed_dimensions_vs_last_review"])


class WindowAndTrafficTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))

    def test_window_complete_rules_and_revision_identity(self) -> None:
        with self.assertRaises(ValueError):
            record_post_snapshot(self.store, work_id="w_bad", platform="x", elapsed_hours=10, window_hours=168, window_complete=True)
        with self.assertRaises(ValueError):
            record_post_snapshot(self.store, work_id="w_nonote", platform="x", elapsed_hours=None, window_hours=168,
                                 window_complete=True, source_note="")

        r = record_post_snapshot(self.store, work_id="w_labeled", platform="x", elapsed_hours=None, window_hours=168,
                                 window_complete=True, source_note="后台回执确认已满7天窗口", viewpoint_link_basis="explicit_map",
                                 metrics={"views": 50})
        snap = next(s for s in r["snapshots"].values() if s["work_id"] == "w_labeled")
        self.assertEqual(snap["maturity"], "matured")
        self.assertIs(snap["window_complete"], True)
        self.assertEqual(snap["viewpoint_link_basis"], "explicit_map")
        self.assertIn("后台回执", snap["source_note"])

        r1 = record_post_snapshot(self.store, work_id="w_id", platform="x", elapsed_hours=200, viewpoint_id="vp1",
                                  evidence_ids=["e1"], metrics={"views": 100})
        self.assertEqual(r1["record_status"], "created")
        r2 = record_post_snapshot(self.store, work_id="w_id", platform="x", elapsed_hours=200, viewpoint_id="vp1",
                                  evidence_ids=["e1"], metrics={"views": 100})
        self.assertEqual(r2["record_status"], "duplicate_ignored")
        r3 = record_post_snapshot(self.store, work_id="w_id", platform="x", elapsed_hours=200, viewpoint_id="vp2",
                                  evidence_ids=["e1"], metrics={"views": 100})
        self.assertEqual(r3["record_status"], "replaced_revision")
        r4 = record_post_snapshot(self.store, work_id="w_id", platform="x", elapsed_hours=200, viewpoint_id="vp2",
                                  evidence_ids=["e2"], metrics={"views": 100})
        self.assertEqual(r4["record_status"], "replaced_revision")

    def test_all_reported_excluded_from_default_organic_portfolio(self) -> None:
        record_post_snapshot(self.store, work_id="w_org", platform="x", elapsed_hours=200, traffic_mode="organic", metrics={"views": 100})
        record_post_snapshot(self.store, work_id="w_boost", platform="x", elapsed_hours=200, traffic_mode="boosted", metrics={"views": 9999})
        record_post_snapshot(self.store, work_id="w_all", platform="wechat_official", elapsed_hours=None, window_complete=True,
                             source_note="平台全量7d标签确认", traffic_mode="all_reported", metrics={"views": 8888})
        default_rev = review_content_portfolio(self.store)
        ids = [it["work_id"] for it in default_rev["selection_modes"]["views"]["items"]]
        self.assertEqual(ids, ["w_org"])
        self.assertIn("all_reported", default_rev["observation_note"])
        self.assertIn("all_reported", default_rev["traffic_mode_note"])

        with_all = review_content_portfolio(self.store, include_all_reported=True, include_unknown_window=False)
        ids_all = {it["work_id"] for it in with_all["selection_modes"]["views"]["items"]}
        self.assertEqual(ids_all, {"w_org", "w_all"})

        only_all = review_content_portfolio(self.store, traffic_mode="all_reported")
        self.assertEqual([it["work_id"] for it in only_all["selection_modes"]["views"]["items"]], ["w_all"])


class ConsoleImportTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))
        self.payload = {
            "exported_at": "2027-01-02T00:00:00Z",
            "published": {"w1": True},
            "reviews": {
                "w1": {
                    "status": "published", "date": "2026-12-20", "url": "", "published_title": "验收单实测",
                    "edition_note": "首版", "7d": {"read": "6100", "share": "377", "gain": "21", "comments": "21"},
                },
                "w_ver": {
                    "status": "verify", "date": "2026-12-28", "url": "",
                    "24h": {"read": "10", "share": "", "fav": None, "paid_note": "12.7h 付费加热观察"},
                },
            },
        }

    def test_import_mapping_status_replay_and_overrides(self) -> None:
        dry = import_publish_console_reviews(self.store, account_id="imp_dry", payload=self.payload, source_ref="backup.json", dry_run=True)
        self.assertEqual(dry["schema"], SCHEMA_BRAND_CONSOLE_IMPORT)
        self.assertIs(dry["dry_run"], True)
        self.assertEqual(dry["would_record_snapshots"], 2)
        self.assertEqual(dry["snapshots_created"], 0)
        self.assertEqual(_load_snapshot_ledger(self.store, "imp_dry")["snapshots"], {})

        direct_dry = import_publish_console_reviews(
            self.store, account_id="imp_dry", payload=self.payload["reviews"], source_ref="receipts", dry_run=True,
        )
        self.assertEqual(direct_dry["works_seen"], 2)
        self.assertEqual(direct_dry["would_record_snapshots"], 2)

        res = import_publish_console_reviews(
            self.store, account_id="imp", payload=self.payload, source_ref="backup.json",
            work_to_viewpoint={"w1": "vp_known"}, window_complete_overrides={"w1": {"7d": True}},
        )
        self.assertEqual(res["traffic_mode"], "all_reported")
        self.assertEqual(res["snapshots_created"], 2)
        self.assertEqual(res["snapshots_replaced"], 0)
        self.assertEqual(res["snapshots_duplicate_ignored"], 0)
        self.assertEqual(res["publication_urls_recorded"], 0)
        self.assertEqual(res["unverified_publication_work_ids"], ["w_ver"])
        self.assertEqual(res["reader_events_created"], 0)
        self.assertEqual(res["would_record_snapshots"], 0)
        self.assertEqual(set(res["imported_work_ids"]), {"w1", "w_ver"})
        self.assertEqual(res["publish_statuses"]["w_ver"], "verify")

        snaps = list(_load_snapshot_ledger(self.store, "imp")["snapshots"].values())
        self.assertEqual(len(snaps), 2)
        w1_snap = next(s for s in snaps if s["work_id"] == "w1" and s["window_hours"] == 168.0)
        self.assertEqual(w1_snap["metrics"]["views"], 6100)
        self.assertIsInstance(w1_snap["metrics"]["views"], int)
        self.assertEqual(w1_snap["metrics"]["shares"], 377)
        self.assertEqual(w1_snap["metrics"]["post_new_followers"], 21)
        self.assertEqual(w1_snap["maturity"], "matured")
        self.assertEqual(w1_snap["traffic_mode"], "all_reported")
        self.assertEqual(w1_snap["viewpoint_id"], "vp_known")
        self.assertIs(w1_snap["window_complete"], True)
        self.assertLessEqual(len(w1_snap["source_note"]), 600)

        wv_snap = next(s for s in snaps if s["work_id"] == "w_ver")
        self.assertEqual(wv_snap["maturity"], "unknown_window")
        self.assertIsNone(wv_snap["window_complete"])
        self.assertNotIn("shares", wv_snap["metrics"])
        self.assertNotIn("saves", wv_snap["metrics"])
        self.assertIn("12.7h", wv_snap["source_note"])
        self.assertIsNone(wv_snap["viewpoint_id"])
        self.assertIsNone(wv_snap["elapsed_hours"])
        self.assertEqual(list_reader_profiles(self.store, account_id="imp"), [])

        replay = import_publish_console_reviews(
            self.store, account_id="imp", payload=self.payload, source_ref="backup.json",
            work_to_viewpoint={"w1": "vp_known"}, window_complete_overrides={"w1": {"7d": True}},
        )
        self.assertEqual(replay["snapshots_created"], 0)
        self.assertGreaterEqual(replay["snapshots_duplicate_ignored"], 2)
        self.assertEqual(replay["snapshots_replaced"], 0)


class DraftOutcomeValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))
        self.store.save_artifact("decisions", "bds_test", {
            "draft_set_id": "bds_test", "selected_draft_id": "d1", "selection_status": "BLIND_REVIEWED_SELECTED",
            "custom_note": "preserve-existing-key",
            "drafts": [
                {"draft_id": "d1", "angle_type": "personal_experience", "blind_score_100": 86.0},
                {"draft_id": "d2", "angle_type": "contrarian", "blind_score_100": 79.0},
            ],
        })

    def test_link_and_selection_outcome_lifecycle(self) -> None:
        with self.assertRaises(ValueError):
            link_draft_to_work(self.store, draft_set_id="missing_set", draft_id="d1", work_id="w1")
        with self.assertRaises(ValueError):
            link_draft_to_work(self.store, draft_set_id="bds_test", draft_id="nope", work_id="w1")
        with self.assertRaises(ValueError):
            link_draft_to_work(self.store, draft_set_id="bds_test", draft_id="d1", work_id="  ")
        with self.assertRaises(ValueError):
            evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test", primary_metric="likes")
        with self.assertRaises(ValueError):
            evaluate_selection_against_outcomes(self.store, draft_set_id="missing_set")

        r0 = evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test")
        self.assertEqual(r0["schema"], SCHEMA_BRAND_SELECTION_OUTCOME_CHECK)
        self.assertEqual(r0["verdict"], "UNPROVEN")
        self.assertIsNone(r0["selected_beat_all_alternates"])
        self.assertIs(r0["blind_review_completed"], True)
        self.assertIs(r0["blind_top_vs_selected_agree"], True)
        self.assertIsNone(r0["blind_vs_outcome_top_agree"])
        self.assertEqual(r0["causality"], "not_claimed")
        self.assertIn("反事实", r0["counterfactual_note"])

        link_draft_to_work(self.store, draft_set_id="bds_test", draft_id="d1", work_id="w1",
                           published_url="https://example.com/w1", platform="wechat_official")
        link_draft_to_work(self.store, draft_set_id="bds_test", draft_id="d1", work_id="w1",
                           published_url="https://example.com/w1", platform="wechat_official", format="article")
        ds1 = self.store.load_artifact("decisions", "bds_test")
        self.assertEqual(len(ds1["draft_work_links"]), 1)
        self.assertEqual(ds1["custom_note"], "preserve-existing-key")
        self.assertEqual(ds1["selection_status"], "BLIND_REVIEWED_SELECTED")
        self.assertIs(ds1["draft_work_links"]["d1"]["publication_verified"], True)

        link_draft_to_work(self.store, draft_set_id="bds_test", draft_id="d2", work_id="w2")
        r1 = evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test")
        self.assertEqual(r1["verdict"], "UNPROVEN")
        self.assertIsNone(r1["selected_beat_all_alternates"])
        self.assertIsNone(r1["rows"][1]["primary_value"])
        self.assertEqual(r1["rows"][1]["blind_rank"], 2)

        record_post_snapshot(self.store, work_id="w1", platform="wechat_official", elapsed_hours=200,
                             metrics={"views": 1000, "saves": 50, "post_new_followers": 30})
        record_post_snapshot(self.store, work_id="w2", platform="wechat_official", elapsed_hours=200,
                             metrics={"views": 1000, "saves": 10, "post_new_followers": 10})
        record_post_snapshot(self.store, work_id="w2", platform="wechat_official", elapsed_hours=200,
                             traffic_mode="all_reported", metrics={"views": 1000, "post_new_followers": 999})

        r2 = evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test")
        self.assertEqual(r2["verdict"], "PASS")
        self.assertIs(r2["selected_beat_all_alternates"], True)
        self.assertIs(r2["tied_with_alternate"], False)
        by_d = {row["draft_id"]: row for row in r2["rows"]}
        self.assertEqual(by_d["d1"]["outcome_rank"], 1)
        self.assertEqual(by_d["d2"]["outcome_rank"], 2)
        self.assertIs(r2["blind_vs_outcome_top_agree"], True)
        loaded = self.store.load_artifact("decisions", r2["outcome_check_id"])
        self.assertEqual(loaded["verdict"], "PASS")

        record_post_snapshot(self.store, work_id="w2", platform="wechat_official", elapsed_hours=200,
                             metrics={"views": 1000, "saves": 10, "post_new_followers": 60})
        r3 = evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test")
        self.assertEqual(r3["verdict"], "FAIL")
        self.assertIs(r3["selected_beat_all_alternates"], False)
        self.assertIs(r3["blind_vs_outcome_top_agree"], False)

        record_post_snapshot(self.store, work_id="w2", platform="wechat_official", elapsed_hours=200,
                             metrics={"views": 1000, "saves": 10, "post_new_followers": 30})
        r4 = evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test")
        self.assertIs(r4["tied_with_alternate"], True)
        self.assertIn(r4["verdict"], CANONICAL_VERDICTS)

        rate_res = evaluate_selection_against_outcomes(self.store, draft_set_id="bds_test", primary_metric="saves")
        self.assertIn("views", rate_res["ranking_basis"])
        for row in rate_res["rows"]:
            if row["draft_id"] == "d1":
                self.assertAlmostEqual(row["primary_value"], 50.0)


if __name__ == "__main__":
    unittest.main()
