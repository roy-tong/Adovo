"""Tests for blind review selection of three brand drafts (self-scores never decide)."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest

from adovo.store import PaceStore
from adovo.pace.brand_creation import (
    build_blind_review_packet,
    build_three_draft_brief,
    submit_blind_draft_review,
    submit_three_drafts,
)
from adovo.pace.brand_viewpoints import add_viewpoint_evidence, upsert_core_viewpoint


def _scores(spec, nov, clr, ev):
    return {"specificity": spec, "novelty": nov, "clarity": clr, "evidence": ev}


class BrandBlindReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PaceStore(self.tmp.name)
        upsert_core_viewpoint(
            self.store, viewpoint_id="vp1", statement="独立开发者定价复盘", theme="定价", status="active",
        )
        add_viewpoint_evidence(
            self.store, viewpoint_id="vp1", kind="case", summary="涨价 20% 后转化率持平",
            source_ref="case://pricing-1", verified=True, evidence_id="ev1",
        )
        add_viewpoint_evidence(
            self.store, viewpoint_id="vp1", kind="dataset", summary="300 位用户访谈样本",
            source_ref="case://interviews-300", verified=True, evidence_id="ev2",
        )
        self.vp_id = "vp1"

    def tearDown(self):
        self.tmp.cleanup()

    def _drafts(self):
        return [
            {
                "draft_id": "draft_A",
                "angle_type": "personal_experience",
                "opening": "去年三月我把定价提高两成，付款页一个按钮都没改。",
                "body": "复盘后台三百个订单后发现转化率几乎持平，关键是先核对真实付费意愿。",
                "evidence_refs": ["ev1"],
                "scores": _scores(3, 3, 3, 3),
            },
            {
                "draft_id": "draft_B",
                "angle_type": "contrarian",
                "opening": "低价从来都不是独立软件最强的获客杠杆。",
                "body": "对比三十个同类工具的价格带，你会发现中间价位反而留存更稳，别盲目打价格战。",
                "evidence_refs": ["ev2"],
                "scores": _scores(4.5, 4.5, 4.5, 4.5),
            },
            {
                "draft_id": "draft_C",
                "angle_type": "tutorial",
                "opening": "怎样用三步验证一次涨价假设是否成立？",
                "body": "第一步记录基准转化，第二步只改价格变量观察两周，第三步对比退款率再决定。",
                "evidence_refs": ["ev1", "ev2"],
                "scores": _scores(3.5, 3.5, 3.5, 3.5),
            },
        ]

    def _submit(self, drafts=None):
        return submit_three_drafts(
            self.store, viewpoint_id=self.vp_id, drafts=drafts or self._drafts(),
        )

    def _review_for_pick(self, packet, preferred_draft_ids, draft_set_doc, reviewer_id="rev1", **kw):
        blind_to_draft = {
            item["blind_id"]: draft_set_doc["blind_mapping"][item["blind_id"]]
            for item in packet["items"]
        }
        score_by_draft = {}
        for rank, did in enumerate(preferred_draft_ids):
            score_by_draft[did] = 5.0 if rank == 0 else (3.0 if rank == 1 else 2.0)
        scores = {}
        by_id = {d["draft_id"]: d for d in draft_set_doc["drafts"]}
        for item in packet["items"]:
            bid = item["blind_id"]
            draft = by_id[blind_to_draft[bid]]
            val = score_by_draft[draft["draft_id"]]
            quote = draft["opening"][:12]
            scores[bid] = {
                "specificity": val, "novelty": val, "clarity": val, "evidence": val,
                "quotes": {dim: quote for dim in ("specificity", "novelty", "clarity", "evidence")},
            }
        payload = {
            "reviewer_id": reviewer_id,
            "reviewer_role": "independent_blind",
            "packet_id": packet["packet_id"],
            "scores": scores,
        }
        payload.update(kw)
        return payload

    def test_initial_submit_ignores_self_score_for_selection(self):
        doc = self._submit()
        self.assertIsNone(doc["selected_draft_id"])
        self.assertEqual(doc["selection_status"], "AWAITING_BLIND_REVIEW")
        self.assertEqual(doc["self_score_leader_id"], "draft_B")
        self.assertIs(doc["self_score_is_decision"], False)
        self.assertEqual(doc["verdict"], "PASS_WITH_GAP")
        roles = {d["draft_id"]: d["publish_role"] for d in doc["drafts"]}
        self.assertEqual(roles["draft_B"], "awaiting_blind_review")
        b = next(d for d in doc["drafts"] if d["draft_id"] == "draft_B")
        self.assertEqual(b["self_reported_scores"]["evidence"], 4.5)
        self.assertAlmostEqual(b["self_score_100"], 90.0)
        self.assertTrue(doc["drafts"][0]["self_adjusted_scores"])

    def test_brief_still_builds_cleanly(self):
        brief = build_three_draft_brief(
            self.store, viewpoint_id=self.vp_id, target_platform="x",
        )
        self.assertEqual(len(brief["angle_slots"]), 3)

    def test_packet_hides_angle_and_self_scores_and_deterministic(self):
        doc = self._submit()
        p1 = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"], blind_seed="s1")
        p2 = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"], blind_seed="s1")
        self.assertEqual(p1["packet_id"], p2["packet_id"])
        self.assertEqual(p1["packet_type"], "blind_draft_review_packet")
        raw = json.dumps(p1, ensure_ascii=False)
        self.assertNotIn("angle_type", raw)
        self.assertNotIn("draft_id\"", raw)
        self.assertNotIn("self_reported_scores", raw)
        self.assertNotIn("personal_experience", raw)
        self.assertNotIn("contrarian", raw)
        self.assertNotIn("tutorial", raw)
        for item in p1["items"]:
            self.assertEqual(set(item.keys()), {"blind_id", "opening", "body"})
        self.assertEqual({it["opening"] for it in p1["items"]}, {d["opening"] for d in self._drafts()})
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        self.assertEqual(loaded["blind_mapping"].keys(), {"P-01", "P-02", "P-03"})

    def test_review_validation_rejects_bad_inputs_without_persisting(self):
        doc = self._submit()
        packet = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        base = self._review_for_pick(packet, ["draft_A", "draft_B", "draft_C"], loaded)
        before = copy.deepcopy(self.store.load_artifact("decisions", doc["draft_set_id"]))

        bad_quote = copy.deepcopy(base)
        first_bid = next(iter(bad_quote["scores"]))
        bad_quote["scores"][first_bid]["quotes"]["evidence"] = "这句话根本不在草稿原文里面"
        with self.assertRaises(ValueError):
            submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=bad_quote)

        bad_score = copy.deepcopy(base)
        bad_score["scores"][first_bid]["novelty"] = 6
        with self.assertRaises(ValueError):
            submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=bad_score)

        bool_score = copy.deepcopy(base)
        bool_score["scores"][first_bid]["novelty"] = True
        with self.assertRaises(ValueError):
            submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=bool_score)

        missing = copy.deepcopy(base)
        missing["scores"].pop(first_bid)
        with self.assertRaises(ValueError):
            submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=missing)

        extra = copy.deepcopy(base)
        extra["scores"]["P-99"] = extra["scores"][first_bid]
        with self.assertRaises(ValueError):
            submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=extra)

        with self.assertRaises(ValueError):
            submit_blind_draft_review(
                self.store, draft_set_id=doc["draft_set_id"], review=dict(base, packet_id="bp_wrong"),
            )
        after = self.store.load_artifact("decisions", doc["draft_set_id"])
        self.assertEqual(after, before)

        fresh_doc = self._submit()
        with self.assertRaises(ValueError):
            submit_blind_draft_review(
                self.store, draft_set_id=fresh_doc["draft_set_id"], review=base,
            )

    def test_blind_review_overrides_higher_self_score(self):
        doc = self._submit()
        packet = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        review = self._review_for_pick(packet, ["draft_A", "draft_B", "draft_C"], loaded)
        result = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=review)
        self.assertEqual(result["selected_draft_id"], "draft_A")
        self.assertEqual(result["selection_status"], "BLIND_REVIEWED_SELECTED")
        self.assertEqual(result["selection_basis"], "independent_blind_mean_scores")
        self.assertEqual(result["verdict"], "PASS")
        self.assertIs(result["auto_publish"], False)
        roles = {d["draft_id"]: d["publish_role"] for d in result["drafts"]}
        self.assertEqual(roles["draft_A"], "selected_draft")
        self.assertEqual(roles["draft_B"], "alternate_hold")
        self.assertEqual(result["record_status"], "created")
        self.assertNotIn("record_status", self.store.load_artifact("decisions", doc["draft_set_id"]))

    def test_self_review_never_selects(self):
        doc = self._submit()
        packet = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        review = self._review_for_pick(packet, ["draft_B", "draft_C", "draft_A"], loaded, reviewer_role="host_self")
        result = submit_blind_draft_review(
            self.store, draft_set_id=doc["draft_set_id"], review=review, min_independent_reviewers=1,
        )
        self.assertIsNone(result["selected_draft_id"])
        self.assertEqual(result["selection_status"], "AWAITING_BLIND_REVIEW")
        self.assertEqual(result["blind_aggregate"]["drafts"], {})
        self.assertEqual(result["blind_aggregate"]["self_review_count"], 1)
        self.assertEqual(result["blind_aggregate"]["independent_reviewer_count"], 0)

    def test_min_two_reviewers_disagreement_and_agreement_mean(self):
        doc = self._submit()
        packet = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        r1 = self._review_for_pick(packet, ["draft_A", "draft_B", "draft_C"], loaded, reviewer_id="r1")
        out1 = submit_blind_draft_review(
            self.store, draft_set_id=doc["draft_set_id"], review=r1, min_independent_reviewers=2,
        )
        self.assertIsNone(out1["selected_draft_id"])
        self.assertEqual(out1["selection_status"], "AWAITING_MORE_INDEPENDENT_REVIEWERS")
        self.assertEqual(out1["verdict"], "PASS_WITH_GAP")

        r2 = self._review_for_pick(packet, ["draft_B", "draft_C", "draft_A"], loaded, reviewer_id="r2")
        out2 = submit_blind_draft_review(
            self.store, draft_set_id=doc["draft_set_id"], review=r2, min_independent_reviewers=2,
        )
        self.assertEqual(out2["selection_status"], "BLIND_REVIEWED_SELECTED")
        self.assertEqual(out2["blind_aggregate"]["independent_reviewer_count"], 2)
        self.assertIs(out2["inter_reviewer_agreement"]["top_pick_unanimous"], False)
        self.assertEqual(out2["verdict"], "PASS_WITH_GAP")
        self.assertIsNotNone(out2["selected_draft_id"])
        self.assertTrue(out2["selected_draft_id"] in ("draft_A", "draft_B", "draft_C"))

    def test_replay_revision_and_reviewer_dedup(self):
        doc = self._submit()
        packet = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        r1 = self._review_for_pick(packet, ["draft_A", "draft_B", "draft_C"], loaded, review_id="rkey-1")
        first = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=r1)
        replay = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=r1)
        self.assertEqual(replay["record_status"], "duplicate_ignored")
        self.assertEqual(len(replay["blind_reviews"]), 1)
        self.assertEqual(first["blind_aggregate"]["independent_reviewer_count"], 1)

        changed = copy.deepcopy(r1)
        bid = next(iter(changed["scores"]))
        changed["scores"][bid]["novelty"] = 4.0
        replaced = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=changed)
        self.assertEqual(replaced["record_status"], "replaced_revision")
        self.assertEqual(len(replaced["blind_reviews"]), 1)
        self.assertEqual(replaced["blind_reviews"][0]["revision"], 2)
        self.assertEqual(replaced["blind_aggregate"]["independent_reviewer_count"], 1)

        r2_same_person = self._review_for_pick(
            packet, ["draft_C", "draft_B", "draft_A"], loaded, review_id="rkey-2", round=2,
        )
        out2 = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=r2_same_person)
        self.assertEqual(out2["blind_aggregate"]["independent_reviewer_count"], 1)
        self.assertEqual(out2["selection_status"], "BLIND_REVIEWED_SELECTED")
        self.assertEqual(out2["selected_draft_id"], "draft_A")

        other = self._review_for_pick(
            packet, ["draft_C", "draft_B", "draft_A"], loaded, reviewer_id="rev2", review_id="rev2-key-2",
        )
        out3 = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=other)
        self.assertEqual(out3["blind_aggregate"]["independent_reviewer_count"], 2)

    def test_unknown_evidence_refs_cannot_win_even_with_max_blind_scores(self):
        drafts = self._drafts()
        drafts[1]["evidence_refs"] = ["nonexistent_ref_99"]
        doc = self._submit(drafts)
        b = next(d for d in doc["drafts"] if d["draft_id"] == "draft_B")
        self.assertIs(b["eligible_for_selection"], False)
        self.assertEqual(b["evidence_integrity_status"], "FAIL_UNKNOWN_REFS")
        self.assertEqual(b["publish_role"], "rejected_evidence_unverified")
        self.assertEqual(doc["verdict"], "FAIL")

        packet = build_blind_review_packet(self.store, draft_set_id=doc["draft_set_id"])
        loaded = self.store.load_artifact("decisions", doc["draft_set_id"])
        review = self._review_for_pick(packet, ["draft_B", "draft_A", "draft_C"], loaded)
        for bid in review["scores"]:
            did = loaded["blind_mapping"][bid]
            for dim in ("specificity", "novelty", "clarity", "evidence"):
                review["scores"][bid][dim] = 5 if did == "draft_B" else (4 if did == "draft_A" else 2)
        result = submit_blind_draft_review(self.store, draft_set_id=doc["draft_set_id"], review=review)
        self.assertEqual(result["selected_draft_id"], "draft_A")
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("rejected_evidence_unverified", [d["publish_role"] for d in result["drafts"]])

    def test_all_unknown_refs_blocked_integrity(self):
        drafts = self._drafts()
        for d in drafts:
            d["evidence_refs"] = ["missing_" + d["draft_id"]]
        doc = self._submit(drafts)
        self.assertIsNone(doc["selected_draft_id"])
        self.assertEqual(doc["selection_status"], "BLOCKED_INTEGRITY")
        self.assertEqual(doc["verdict"], "FAIL")
        self.assertIsNone(doc["self_score_leader_id"])

    def test_near_duplicate_openings_rules(self):
        drafts = self._drafts()
        drafts[0]["opening"] = "去年三月我把定价提高两成之后复盘了三百个订单数据"
        drafts[1]["opening"] = "去年三月我把定价提高两成之后复盘了三百个订单详情"
        drafts[2]["opening"] = "怎样用三步验证一次涨价假设是否成立"
        doc = self._submit(drafts)
        self.assertIs(doc["all_openings_blocked"], False)
        self.assertEqual(doc["selection_status"], "AWAITING_BLIND_REVIEW")
        self.assertEqual(len(doc["near_duplicate_pairs"]), 1)
        flags = {d["draft_id"]: d["near_duplicate_flagged"] for d in doc["drafts"]}
        self.assertEqual(flags, {"draft_A": True, "draft_B": True, "draft_C": False})
        types = [f["type"] for f in doc["findings"]]
        self.assertIn("near_duplicate_opening", types)
        self.assertNotIn("all_openings_near_duplicate", types)

        same = "同一个完全一模一样的开头句子用来测试三稿全部重复"
        clique_drafts = self._drafts()
        for d in clique_drafts:
            d["opening"] = same
        clique_doc = self._submit(clique_drafts)
        self.assertIs(clique_doc["all_openings_blocked"], True)
        self.assertEqual(clique_doc["selection_status"], "BLOCKED_INTEGRITY")
        self.assertIsNone(clique_doc["selected_draft_id"])
        self.assertEqual(clique_doc["verdict"], "FAIL")
        self.assertEqual(len(clique_doc["near_duplicate_pairs"]), 3)

    def test_unknown_top_level_keys_preserved_and_packet_reset_rules(self):
        doc = self._submit()
        dsid = doc["draft_set_id"]
        loaded = self.store.load_artifact("decisions", dsid)
        loaded["draft_work_links"] = {"d": {"work_id": "w"}}
        self.store.save_artifact("decisions", dsid, loaded)

        packet = build_blind_review_packet(self.store, draft_set_id=dsid, blind_seed="seed-a")
        after_packet = self.store.load_artifact("decisions", dsid)
        self.assertEqual(after_packet["draft_work_links"], {"d": {"work_id": "w"}})

        review = self._review_for_pick(packet, ["draft_A", "draft_B", "draft_C"], after_packet)
        result = submit_blind_draft_review(self.store, draft_set_id=dsid, review=review)
        self.assertEqual(result["draft_work_links"], {"d": {"work_id": "w"}})
        self.assertEqual(result["selection_status"], "BLIND_REVIEWED_SELECTED")

        build_blind_review_packet(self.store, draft_set_id=dsid, blind_seed="seed-a")
        same_rebuilt = self.store.load_artifact("decisions", dsid)
        self.assertEqual(same_rebuilt["selection_status"], "BLIND_REVIEWED_SELECTED")
        self.assertEqual(len(same_rebuilt["blind_reviews"]), 1)

        build_blind_review_packet(self.store, draft_set_id=dsid, blind_seed="seed-b")
        changed_rebuilt = self.store.load_artifact("decisions", dsid)
        self.assertEqual(changed_rebuilt["blind_reviews"], [])
        self.assertIsNone(changed_rebuilt["blind_aggregate"])
        self.assertIsNone(changed_rebuilt["selected_draft_id"])
        self.assertEqual(changed_rebuilt["selection_status"], "AWAITING_BLIND_REVIEW")
        self.assertEqual(changed_rebuilt["draft_work_links"], {"d": {"work_id": "w"}})


if __name__ == "__main__":
    unittest.main()
