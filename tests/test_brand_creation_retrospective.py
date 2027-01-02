"""Tests for brand_creation (3-draft workflow) and brand_retrospective (4-layer review)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from adovo.store import PaceStore
from adovo.pace.brand_viewpoints import add_viewpoint_evidence, upsert_core_viewpoint
from adovo.pace.brand_relationships import record_reader_event
from adovo.pace.brand_creation import (
    DRAFT_ANGLES,
    SCHEMA_BRAND_ANGLE_BRIEF,
    SCHEMA_BRAND_DRAFT_SET,
    build_three_draft_brief,
    submit_three_drafts,
)
from adovo.pace.brand_retrospective import (
    SCHEMA_BRAND_NEXT_DECISION,
    SCHEMA_BRAND_PORTFOLIO_REVIEW,
    SCHEMA_BRAND_SNAPSHOT_LEDGER,
    SCHEMA_BRAND_WEEKLY_REVIEW,
    build_weekly_review,
    recommend_next_week,
    record_post_snapshot,
    review_content_portfolio,
)

CANONICAL_VERDICTS = {
    "PASS", "PASS_WITH_GAP", "FAIL", "BLOCKED", "UNPROVEN", "EXPIRED", "NOT_APPLICABLE",
}


def _scores(spec: float, nov: float, clr: float, ev: float) -> dict:
    return {"specificity": spec, "novelty": nov, "clarity": clr, "evidence": ev}


def _seed_vp(store: PaceStore, vp_id: str, statement: str, theme: str = "产品决策") -> None:
    upsert_core_viewpoint(store, viewpoint_id=vp_id, statement=statement, theme=theme, status="active")


def _add_ev(store: PaceStore, vp_id: str, ev_id: str, summary: str, verified: bool = True) -> None:
    add_viewpoint_evidence(
        store, viewpoint_id=vp_id, kind="case", summary=summary,
        source_ref="receipt://%s" % ev_id, verified=verified, evidence_id=ev_id,
    )


class BrandCreationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))
        _seed_vp(self.store, "vp_main", "验收驱动开发比盲目扩写提示词更省时间", "工程效率")
        _add_ev(self.store, "vp_main", "ev_1", "三次真实重构任务中验收单拦截了 4 次回退", True)
        _add_ev(self.store, "vp_main", "ev_2", "小团队在两个迭代周期内返工率对比记录", True)
        _add_ev(self.store, "vp_main", "ev_3", "未核验的读者口述线索，仅作候选", False)

    def test_brief_angles_alias_and_reference_leak_guard(self) -> None:
        refs = [
            {"structure_pattern": "先抛结论再列三条验收", "author_followers": 987654321, "author_bio": "某百万粉大V履历", "claims": "月入999999元"},
            {"structure": "问题-反例-边界", "author_stats": {"likes": 88888888}},
        ] + [{"structure_pattern": "模式%d" % i} for i in range(6)]
        brief = build_three_draft_brief(
            self.store, viewpoint_id="vp_main", target_platform="xiaohongshu",
            reader_question="小团队怎么落地验收单", reference_structures=refs,
        )
        self.assertEqual(brief["schema"], SCHEMA_BRAND_ANGLE_BRIEF)
        self.assertEqual([s["angle_type"] for s in brief["angle_slots"]], list(DRAFT_ANGLES[:1]) + ["contrarian", "tutorial"])
        self.assertEqual(len(brief["allowed_structures"]), 5)
        self.assertIn("先抛结论再列三条验收", brief["allowed_structures"])
        dumped = json.dumps(brief, ensure_ascii=False)
        self.assertNotIn("987654321", dumped)
        self.assertNotIn("88888888", dumped)
        self.assertNotIn("大V履历", dumped)
        self.assertNotIn("999999", dumped)
        self.assertEqual(len(brief["forbidden_rules"]), 4)
        self.assertIsInstance(brief["platform_opening_rule"], str)
        self.assertTrue(all(s["allowed_evidence_ids"] == ["ev_1", "ev_2"] for s in brief["angle_slots"]))
        self.assertIn("优先", brief["angle_slots"][0]["evidence_preference_note"])
        self.assertTrue(any(e["evidence_id"] == "ev_3" and e["verified"] is False for e in brief["available_evidence"]))

        aliased = build_three_draft_brief(
            self.store, viewpoint_id="vp_main", target_platform="unknown_platform_xyz",
            angle_types=["experience", "problem", "tutorial"],
        )
        self.assertEqual([s["angle_type"] for s in aliased["angle_slots"]], ["personal_experience", "question", "tutorial"])
        self.assertEqual(aliased["platform_opening_rule"], "")
        with self.assertRaises(ValueError):
            build_three_draft_brief(self.store, viewpoint_id="vp_main", target_platform="x", angle_types=["question", "tutorial"])
        with self.assertRaises(ValueError):
            build_three_draft_brief(self.store, viewpoint_id="vp_main", target_platform="x", angle_types=["question", "problem", "tutorial"])
        with self.assertRaises(ValueError):
            build_three_draft_brief(self.store, viewpoint_id="vp_missing", target_platform="x")

    def test_submit_selects_highest_weighted_and_holds_rest(self) -> None:
        drafts = [
            {"draft_id": "d1", "angle_type": "experience", "opening": "上周三晚十点，团队第三次因为缺少验收条件把刚合并的分支回滚。", "evidence_refs": ["ev_1"], "scores": _scores(4, 4, 4, 4)},
            {"draft_id": "d2", "angle_type": "contrarian", "opening": "越多人堆提示词，交付反而越慢；真正卡住团队的是没人写清验收边界。", "evidence_refs": ["ev_2"], "scores": _scores(5, 5, 4, 5)},
            {"draft_id": "d3", "angle_type": "tutorial", "opening": "把验收单拆成输入清单、失败阈值和回滚条件三步，每步都能当场打勾核对。", "evidence_refs": ["ev_1", "ev_2"], "scores": _scores(4, 4, 5, 5)},
        ]
        brief = build_three_draft_brief(self.store, viewpoint_id="vp_main", target_platform="x")
        doc = submit_three_drafts(self.store, viewpoint_id="vp_main", drafts=drafts, brief_id=brief["brief_id"], target_platform="x")
        self.assertEqual(doc["schema"], SCHEMA_BRAND_DRAFT_SET)
        self.assertIsNone(doc["selected_draft_id"])
        self.assertEqual(doc["selection_status"], "AWAITING_BLIND_REVIEW")
        self.assertEqual(doc["self_score_leader_id"], "d2")
        self.assertFalse(doc["self_score_is_decision"])
        roles = {d["draft_id"]: d["publish_role"] for d in doc["drafts"]}
        self.assertEqual(roles, {"d1": "awaiting_blind_review", "d2": "awaiting_blind_review", "d3": "awaiting_blind_review"})
        self.assertEqual([d["angle_type"] for d in doc["drafts"]], ["personal_experience", "contrarian", "tutorial"])
        self.assertIs(doc["auto_publish"], False)
        self.assertEqual(doc["verdict"], "PASS_WITH_GAP")

        from adovo.pace.brand_creation import build_blind_review_packet, submit_blind_draft_review
        pkt = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        mapping = next(d for d in self.store.list_artifacts("decisions") if d["artifact_id"] == doc["draft_set_id"])
        self.assertEqual(len(pkt["items"]), 3)
        # Blind reviewer prefers d3 over self-score leader d2, with verbatim quotes from each text
        texts = {b: next(i for i in pkt["items"] if i["blind_id"] == b) for b in ("P-01", "P-02", "P-03")}
        raw_drafts = {d["draft_id"]: d for d in doc["drafts"]}
        scores = {}
        wanted_score = {"d1": 3, "d2": 4, "d3": 5}
        for blind_id, item in texts.items():
            did = [k for k, v in raw_drafts.items() if v["opening"] == item["opening"]][0]
            val = wanted_score[did]
            scores[blind_id] = {
                "specificity": val, "novelty": val, "clarity": val, "evidence": val,
                "quotes": {dim: item["opening"][:12] for dim in ("specificity", "novelty", "clarity", "evidence")},
            }
        reviewed = submit_blind_draft_review(
            self.store, draft_set_id=doc["draft_set_id"],
            review={"reviewer_id": "ind-rev-1", "reviewer_role": "independent_blind", "scores": scores},
        )
        self.assertEqual(reviewed["selected_draft_id"], "d3")
        self.assertEqual(reviewed["selection_status"], "BLIND_REVIEWED_SELECTED")
        roles2 = {d["draft_id"]: d["publish_role"] for d in reviewed["drafts"]}
        self.assertEqual(roles2, {"d1": "alternate_hold", "d2": "alternate_hold", "d3": "selected_draft"})
        self.assertIn(reviewed["verdict"], CANONICAL_VERDICTS)
        self.assertEqual(reviewed["verdict"], "PASS")
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        self.assertEqual(loaded["selected_draft_id"], "d3")

    def test_submit_unknown_evidence_ref_never_selected(self) -> None:
        drafts = [
            {"draft_id": "good_a", "angle_type": "personal_experience", "opening": "三次真实任务里验收单拦下了四次回滚，每次都有记录可查。", "evidence_refs": ["ev_1"], "scores": _scores(4, 4, 4, 4)},
            {"draft_id": "bad_ref", "angle_type": "contrarian", "opening": "根据十万次未公开实验统计，百分之九十九的团队根本不需要任何验收流程。", "evidence_refs": ["ev_nonexistent"], "scores": _scores(5, 5, 5, 5)},
            {"draft_id": "good_b", "angle_type": "tutorial", "opening": "先写清验收阈值再动手改代码，每一步完成后对照清单逐项核对结果。", "evidence_refs": ["ev_2"], "scores": _scores(4, 4, 4, 3)},
        ]
        doc = submit_three_drafts(self.store, viewpoint_id="vp_main", drafts=drafts)
        by_id = {d["draft_id"]: d for d in doc["drafts"]}
        self.assertFalse(by_id["bad_ref"]["eligible_for_selection"])
        self.assertEqual(by_id["bad_ref"]["publish_role"], "rejected_evidence_unverified")
        self.assertIsNone(doc["selected_draft_id"])
        self.assertTrue(any(f["severity"] == "error" and f["verdict"] == "FAIL" and "ev_nonexistent" in f["summary"] for f in doc["findings"]))
        self.assertEqual(doc["verdict"], "FAIL")

        from adovo.pace.brand_creation import build_blind_review_packet, submit_blind_draft_review
        pkt = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        # Even blind 5/5 scores on the bad-ref draft cannot make it eligible
        scores = {}
        for item in pkt["items"]:
            if item["opening"].startswith("根据十万次未公开实验"):
                val = 5
            elif item["opening"].startswith("先写清验收阈值"):
                val = 4
            else:
                val = 3
            scores[item["blind_id"]] = {
                "specificity": val, "novelty": val, "clarity": val, "evidence": val,
                "quotes": {dim: item["opening"][:10] for dim in ("specificity", "novelty", "clarity", "evidence")},
            }
        reviewed = submit_blind_draft_review(
            self.store, draft_set_id=doc["draft_set_id"],
            review={"reviewer_id": "ind-rev-2", "reviewer_role": "independent_blind", "scores": scores},
        )
        self.assertEqual(reviewed["selected_draft_id"], "good_b")
        self.assertEqual(reviewed["verdict"], "FAIL")

    def test_submit_empty_refs_caps_score_and_flags_experience(self) -> None:
        drafts = [
            {"draft_id": "exp1", "angle_type": "personal_experience", "opening": "我亲历了三次没有验收单导致的返工事故，过程细节先标注为待核验占位。", "evidence_refs": [], "scores": _scores(4, 4, 4, 5)},
            {"draft_id": "c1", "angle_type": "contrarian", "opening": "流程越多不等于质量越高，关键看验收条件是否可当场证伪。", "evidence_refs": ["ev_1"], "scores": _scores(4, 4, 4, 4)},
            {"draft_id": "t1", "angle_type": "tutorial", "opening": "把验收拆成三条可打勾的检查项，每条都对应一个真实失败案例。", "evidence_refs": ["ev_2"], "scores": _scores(4, 4, 4, 4)},
        ]
        doc = submit_three_drafts(self.store, viewpoint_id="vp_main", drafts=drafts)
        exp = next(d for d in doc["drafts"] if d["draft_id"] == "exp1")
        self.assertEqual(exp["scores"]["evidence"], 5.0)
        self.assertEqual(exp["effective_scores"]["evidence"], 2.0)
        types = {f["type"]: f for f in doc["findings"]}
        self.assertIn("score_overclaim_evidence_without_refs", types)
        self.assertEqual(types["score_overclaim_evidence_without_refs"]["verdict"], "PASS_WITH_GAP")
        self.assertIn("personal_experience_without_case_ref", types)
        self.assertEqual(types["personal_experience_without_case_ref"]["verdict"], "PASS_WITH_GAP")

    def test_submit_all_near_duplicate_blocks_selection(self) -> None:
        prefix = "上周三晚上十点团队第三次因为没有验收标准把刚合并的分支整体回滚到了凌晨版本"
        drafts = [
            {"draft_id": "n%d" % i, "angle_type": a, "opening": prefix + tail, "evidence_refs": ["ev_1"], "scores": _scores(5, 5, 5, 5)}
            for i, (a, tail) in enumerate([("personal_experience", "甲"), ("contrarian", "乙"), ("tutorial", "丙")])
        ]
        doc = submit_three_drafts(self.store, viewpoint_id="vp_main", drafts=drafts)
        self.assertIsNone(doc["selected_draft_id"])
        self.assertEqual(len(doc["near_duplicate_pairs"]), 3)
        self.assertTrue(all(p["similarity"] >= 0.75 for p in doc["near_duplicate_pairs"]))
        self.assertTrue(any(f["type"] == "all_openings_near_duplicate" and f["verdict"] == "FAIL" for f in doc["findings"]))
        self.assertEqual(doc["verdict"], "FAIL")
        self.assertFalse(any(d["publish_role"] == "selected_draft" for d in doc["drafts"]))

        with self.assertRaises(ValueError):
            submit_three_drafts(self.store, viewpoint_id="vp_main", drafts=drafts[:2])
        bad_score = [dict(d) for d in drafts]
        bad_score[0] = dict(bad_score[0], scores=_scores(0, 4, 4, 4))
        with self.assertRaises(ValueError):
            submit_three_drafts(self.store, viewpoint_id="vp_main", drafts=bad_score)


class BrandRetrospectiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.store = PaceStore(Path(self._td.name))

    def _work_ids_in_mode(self, review: dict, mode: str) -> list:
        return [it["work_id"] for it in review["selection_modes"][mode]["items"]]

    def test_snapshot_dedup_and_revision(self) -> None:
        r1 = record_post_snapshot(self.store, work_id="w1", platform="x", elapsed_hours=200, metrics={"views": 100, "saves": 5})
        r2 = record_post_snapshot(self.store, work_id="w1", platform="x", elapsed_hours=200, metrics={"views": 100, "saves": 5})
        self.assertEqual(r1["record_status"], "created")
        self.assertEqual(r2["record_status"], "duplicate_ignored")
        self.assertEqual(len(r2["snapshots"]), 1)
        self.assertEqual(r2["deduplicated_snapshots"], 1)
        r3 = record_post_snapshot(self.store, work_id="w1", platform="x", elapsed_hours=200, metrics={"views": 150, "saves": 5})
        self.assertEqual(r3["record_status"], "replaced_revision")
        self.assertEqual(len(r3["snapshots"]), 1)
        snap = next(iter(r3["snapshots"].values()))
        self.assertEqual(snap["revision"], 2)
        rev = review_content_portfolio(self.store)
        self.assertEqual(rev["schema"], SCHEMA_BRAND_PORTFOLIO_REVIEW)
        self.assertEqual(rev["selection_modes"]["views"]["totals"]["views"], 150)
        self.assertEqual(rev["sample_size"], 1)

    def test_missing_vs_zero_metric_states(self) -> None:
        record_post_snapshot(self.store, work_id="w_zero", platform="x", format="note", elapsed_hours=200, metrics={"views": 100, "saves": 0})
        record_post_snapshot(self.store, work_id="w_miss", platform="x", format="note", elapsed_hours=200, metrics={"views": 200, "shares": 3})
        weekly = build_weekly_review(self.store, work_ids=["w_zero", "w_miss"])
        groups = weekly["six_lines"]["metrics_24h_7d"]["7d"]
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual(g["metric_states"]["saves"], "observed_zero")
        self.assertEqual(g["metric_states"]["substantive_questions"], "not_observed")
        self.assertEqual(g["totals"]["saves"], 0)
        self.assertIsNone(g["totals"]["substantive_questions"])
        states_by_work = {s["work_id"]: s["metric_states"] for s in g["snapshots"]}
        self.assertEqual(states_by_work["w_zero"]["saves"], "observed_zero")
        self.assertEqual(states_by_work["w_miss"]["saves"], "not_observed")
        self.assertEqual(g["totals"]["missing_counts"]["saves"], 1)
        ledger = self.store.load_artifact("memory", next(iter(self._snapshot_ledger_keys())))
        self.assertEqual(ledger["schema"], SCHEMA_BRAND_SNAPSHOT_LEDGER)
        for snap in ledger["snapshots"].values():
            if snap["work_id"] == "w_miss":
                self.assertNotIn("saves", snap["metrics"])

    def _snapshot_ledger_keys(self) -> list:
        return [r["artifact_id"] for r in self.store.list_artifacts("memory") if r["artifact_id"].startswith("brand_snapshots")]

    def test_maturity_unknown_window_and_boosted_filters(self) -> None:
        record_post_snapshot(self.store, work_id="w_imm", platform="x", elapsed_hours=50, metrics={"views": 9999})
        record_post_snapshot(self.store, work_id="w_unk", platform="x", metrics={"views": 500})
        record_post_snapshot(self.store, work_id="w_mat", platform="x", published_at="2026-12-20T00:00:00Z", observed_at="2026-12-28T08:00:00Z", metrics={"views": 300})
        record_post_snapshot(self.store, work_id="w_boost", platform="x", elapsed_hours=200, traffic_mode="boosted", metrics={"views": 8888})

        default_rev = review_content_portfolio(self.store)
        ids = self._work_ids_in_mode(default_rev, "views")
        self.assertIn("w_mat", ids)
        self.assertIn("w_unk", ids)
        self.assertNotIn("w_imm", ids)
        self.assertNotIn("w_boost", ids)
        self.assertEqual(default_rev["maturity_counts"]["matured"], 1)
        self.assertEqual(default_rev["maturity_counts"]["unknown_window"], 1)

        matured = review_content_portfolio(self.store, matured_only=True)
        self.assertEqual(self._work_ids_in_mode(matured, "views"), ["w_mat"])
        self.assertEqual(matured["verdict"], "PASS")

        with_boost = review_content_portfolio(self.store, include_boosted=True, include_unknown_window=False)
        ids_b = self._work_ids_in_mode(with_boost, "views")
        self.assertIn("w_boost", ids_b)
        self.assertNotIn("w_unk", ids_b)

        with_imm = review_content_portfolio(self.store, include_immature=True)
        self.assertIn("w_imm", self._work_ids_in_mode(with_imm, "views"))

    def test_cross_platform_canonical_case_counted_once(self) -> None:
        record_post_snapshot(self.store, work_id="w_cn", platform="xiaohongshu", elapsed_hours=200, canonical_case_id="case_77", metrics={"views": 1000, "saves": 20})
        record_post_snapshot(self.store, work_id="w_en", platform="x", elapsed_hours=200, canonical_case_id="case_77", metrics={"views": 500, "saves": 5})
        rev = review_content_portfolio(self.store)
        totals = rev["selection_modes"]["views"]["totals"]
        self.assertEqual(totals["platform_post_count"], 2)
        self.assertEqual(totals["independent_case_count"], 1)
        self.assertEqual(rev["goal_layer_summary"]["follower_growth"]["denominator_views"], 1500)

    def test_views_vs_saves_vs_shares_rankings_differ(self) -> None:
        rows = [
            {"work_id": "rant", "title": "情绪吐槽", "platform": "x", "views": 5784, "saves": 1, "shares": 2, "post_new_followers": 0},
            {"work_id": "book_a", "title": "方法笔记甲", "platform": "x", "views": 800, "saves": 40, "shares": 15, "post_new_followers": 25},
            {"work_id": "book_b", "title": "方法笔记乙", "platform": "x", "views": 600, "saves": 30, "shares": 30, "post_new_followers": 20},
            {"work_id": "filler", "title": "普通帖", "platform": "x", "views": 100, "saves": 2, "shares": 1, "post_new_followers": 1},
        ]
        rev = review_content_portfolio(self.store, snapshots=rows, top_n=2)
        modes = rev["selection_modes"]
        self.assertEqual(modes["views"]["items"][0]["work_id"], "rant")
        self.assertEqual(modes["saves"]["items"][0]["work_id"], "book_a")
        self.assertEqual(modes["shares"]["items"][0]["work_id"], "book_b")
        self.assertEqual(modes["post_new_followers"]["items"][0]["work_id"], "book_a")
        self.assertNotEqual(modes["views"]["totals"]["saves"], modes["saves"]["totals"]["saves"])
        self.assertEqual(modes["views"]["totals"]["saves"], 41)
        self.assertEqual(modes["saves"]["totals"]["views"], 800 + 600)
        self.assertEqual(modes["views"]["items"][0]["followers_per_1000_views"], 0.0)
        self.assertIsNotNone(modes["followers_per_1000_views"]["items"][0]["followers_per_1000_views"])
        self.assertIn("real_usage", rev["goal_layer_summary"])

    def test_account_daily_deltas_not_allocated_to_posts(self) -> None:
        record_post_snapshot(
            self.store, work_id="w1", platform="x", elapsed_hours=200, observed_at="2027-01-01T12:00:00Z",
            metrics={"views": 1000, "new_followers": 7}, account_net_new_followers=50, account_delta_date="2027-01-01",
        )
        rev = review_content_portfolio(self.store)
        totals = rev["selection_modes"]["views"]["totals"]
        self.assertEqual(totals["post_new_followers"], 7)
        acct = rev["account_level_deltas"]
        self.assertIs(acct["allocated_to_posts"], False)
        self.assertEqual(acct["account_net_new_followers_sum"], 50)
        self.assertEqual(acct["deltas"][0]["account_net_new_followers"], 50)

    def test_next_week_empty_workspace_unproven(self) -> None:
        doc = recommend_next_week(self.store, account_id="acct_empty")
        self.assertEqual(doc["schema"], SCHEMA_BRAND_NEXT_DECISION)
        self.assertEqual(doc["verdict"], "UNPROVEN")
        self.assertIsNone(doc["viewpoint_id"])
        self.assertIn("定位", doc["one_thing_to_do"])
        self.assertEqual(doc["new_evidence_to_use"], [])

    def test_next_week_picks_vp1_fresh_evidence_and_reader(self) -> None:
        _seed_vp(self.store, "vp1", "先写验收单再让模型改代码更省返工", "验收驱动")
        _seed_vp(self.store, "vp2", "多说几句狠话比干货更容易拿曝光", "流量观察")
        _add_ev(self.store, "vp1", "ev_used", "第一次验收单改造实测记录", True)
        _add_ev(self.store, "vp1", "ev_fresh", "第二次跨项目验收单复测新样本", True)
        _add_ev(self.store, "vp2", "ev_vp2_fresh", "一次高曝光帖子的后台截图记录", True)
        record_post_snapshot(
            self.store, work_id="w_vp1", platform="x", viewpoint_id="vp1", elapsed_hours=200,
            evidence_ids=["ev_used"], metrics={"views": 2000, "saves": 40, "post_new_followers": 30, "shares": 20},
        )
        record_post_snapshot(
            self.store, work_id="w_vp2", platform="x", viewpoint_id="vp2", elapsed_hours=200,
            evidence_ids=["ev_vp2_old"], metrics={"views": 5784, "saves": 1, "post_new_followers": 0},
        )
        record_reader_event(self.store, reader_id="reader_1", channel="x", event_type="specific_question",
                            occurred_on="2026-12-30", work_id="w_vp1", viewpoint_id="vp1", summary="验收单在小团队多人协作时怎么分工？")
        record_reader_event(self.store, reader_id="reader_1", channel="x", event_type="verification",
                            occurred_on="2027-01-01", work_id="w_vp1", viewpoint_id="vp1",
                            summary="按验收单跑了一遍，拦住了两处错误", evidence_ref="ev_used")

        doc = recommend_next_week(self.store, account_id="default", as_of_date="2027-01-02")
        self.assertEqual(doc["verdict"], "PASS")
        self.assertEqual(doc["viewpoint_id"], "vp1")
        fresh_ids = [e["evidence_id"] for e in doc["new_evidence_to_use"]]
        self.assertIn("ev_fresh", fresh_ids)
        self.assertNotIn("ev_used", fresh_ids)
        self.assertTrue(any(w["reader_id"] == "reader_1" for w in doc["who_to_validate_with"]))
        self.assertIs(doc["validation_candidate_gap"], False)
        self.assertIn("reader_1", doc["one_thing_to_do"])
        self.assertEqual(len(doc["score_breakdown"]["candidate_scores"]), 2)

    def test_next_week_gap_and_no_candidates_fallback(self) -> None:
        _seed_vp(self.store, "vp_only", "只有一条旧证据且没有新互动的观点", "边界测试")
        _add_ev(self.store, "vp_only", "ev_old", "唯一一条已用过的旧案例", True)
        record_post_snapshot(
            self.store, work_id="w_only", platform="x", viewpoint_id="vp_only", elapsed_hours=200,
            evidence_ids=["ev_old"], metrics={"views": 500, "saves": 5},
        )
        doc = recommend_next_week(self.store, account_id="default")
        self.assertEqual(doc["viewpoint_id"], "vp_only")
        self.assertEqual(doc["verdict"], "PASS_WITH_GAP")
        self.assertEqual(doc["new_evidence_to_use"], [])
        self.assertTrue(doc["evidence_to_collect"])
        self.assertIs(doc["validation_candidate_gap"], True)
        self.assertEqual(doc["who_to_validate_with"], [])
        self.assertTrue(doc["validation_target_profile"])

        # Unverified fresh evidence must never be listed as verified usable evidence.
        _add_ev(self.store, "vp_only", "ev_unver", "一条还没核验来源的数字传闻", False)
        doc2 = recommend_next_week(self.store, account_id="default")
        self.assertEqual(doc2["new_evidence_to_use"], [])
        pending = [x for x in doc2["evidence_to_collect"] if x.get("status") == "pending_verification"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["evidence_id"], "ev_unver")

    def test_weekly_review_six_lines_separation_and_changes(self) -> None:
        _seed_vp(self.store, "vp_w", "按观察窗口分层看内容结果", "复盘方法")
        _add_ev(self.store, "vp_w", "ev_ver", "已核验复盘样本", True)
        _add_ev(self.store, "vp_w", "ev_hyp", "未核验假设线索", False)
        record_post_snapshot(self.store, work_id="w24", platform="x", format="thread", viewpoint_id="vp_w",
                             elapsed_hours=30, window_hours=24, metrics={"views": 500, "saves": 10}, source_ref="")
        record_post_snapshot(self.store, work_id="w24b", platform="x", format="thread", viewpoint_id="vp_w",
                             elapsed_hours=30, window_hours=24, traffic_mode="boosted", metrics={"views": 5000, "saves": 1})
        record_post_snapshot(self.store, work_id="w7d", platform="x", format="thread", viewpoint_id="vp_w",
                             elapsed_hours=50, window_hours=168, metrics={"views": 800})

        w1 = build_weekly_review(
            self.store, period_label="2027-W01", work_ids=["w24", "w24b", "w7d", "w_unpub"],
            planned_work_ids=["w_planned_next"], viewpoint_id="vp_w",
            new_evidence_refs=["ev_ver", "ev_hyp", "ev_not_found"],
            published_links={"w24": None}, prior_planned_action="",
        )
        self.assertEqual(w1["schema"], SCHEMA_BRAND_WEEKLY_REVIEW)
        six = w1["six_lines"]
        self.assertEqual(set(six.keys()), {
            "goal_audience", "claim_evidence", "works_assets", "metrics_24h_7d", "readers_28d_followup", "next_week_decision",
        })
        self.assertEqual(six["goal_audience"]["text"], "")
        self.assertEqual(six["works_assets"]["publication_evidence_status"], "planned_or_unconfirmed")
        self.assertEqual(six["works_assets"]["published_links"], {"w24": None})
        labels = {e["evidence_id"]: e["evidence_label"] for e in six["claim_evidence"]["new_evidence"]}
        self.assertEqual(labels, {"ev_ver": "verified_observed", "ev_hyp": "hypothesis_or_unverified"})
        self.assertEqual(six["claim_evidence"]["unresolved_evidence_refs"], ["ev_not_found"])

        m = six["metrics_24h_7d"]
        self.assertEqual(len(m["24h"]), 2)
        traffic_modes = {g["traffic_mode"] for g in m["24h"]}
        self.assertEqual(traffic_modes, {"organic", "boosted"})
        self.assertEqual(len(m["7d"]), 1)
        self.assertEqual(m["7d"][0]["window_status"], "immature")
        self.assertEqual(m["7d"][0]["metric_states"]["views"], "observed")
        self.assertIsNone(m["7d"][0]["totals"]["shares"])
        self.assertEqual(six["readers_28d_followup"]["status_28d"], "pending_28d_observation")
        self.assertIn("can_paraphrase", six["readers_28d_followup"]["recall_check"])
        self.assertIsNone(w1["decision_changed_vs_last_review"])
        self.assertIsNone(w1["changed_vs_prior_plan"])
        self.assertEqual(w1["verdict"], "PASS_WITH_GAP")

        # Free-text prior plan is never converted into a guessed boolean
        w2_str = build_weekly_review(
            self.store, period_label="2027-W01", work_ids=["w24"], viewpoint_id="vp_w",
            published_links={"w24": "https://x.com/example/status/1"},
            prior_planned_action="完全不相干的上周计划：去调研宠物食品供应链",
        )
        self.assertIsNone(w2_str["changed_vs_prior_plan"])

        # Same structured decision even with totally different prose wording -> changed=False
        prior_sig = dict(w1["next_week_decision"]["proposed_decision"])
        prior_sig["evidence_ids"] = list(reversed(prior_sig["evidence_ids"]))
        w2 = build_weekly_review(
            self.store, period_label="2027-W01", work_ids=["w24"], viewpoint_id="vp_w",
            published_links={"w24": "https://x.com/example/status/1"},
            prior_plan=prior_sig, prior_planned_action="完全不同的措辞但同一结构化选择",
            next_action_override="本周只做一件事：拿着新验收单去复测两个旧仓库",
        )
        self.assertIs(w2["changed_vs_prior_plan"], False)
        self.assertIs(w2["decision_changed_vs_last_review"], False)
        nb = w2["six_lines"]["next_week_decision"]
        self.assertEqual(nb["one_thing_to_do"], "本周只做一件事：拿着新验收单去复测两个旧仓库")
        self.assertTrue(nb["recommended_one_thing_to_do"])
        self.assertNotEqual(nb["one_thing_to_do"], nb["recommended_one_thing_to_do"])
        self.assertEqual(w2["verdict"], "PASS")

        # Action-only change is detected structurally on the action dimension
        action_changed = dict(w2["next_week_decision"]["proposed_decision"])
        action_changed["action_type"] = "collect_evidence" if action_changed["action_type"] != "collect_evidence" else "publish_angle"
        w3 = build_weekly_review(self.store, period_label="2027-W02", prior_plan=action_changed)
        self.assertIs(w3["changed_vs_prior_plan"], True)
        self.assertEqual(w3["counterfactual"]["what_changed"]["changed_dimensions"], ["action"])


if __name__ == "__main__":
    unittest.main()
