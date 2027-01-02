"""P0 regression tests: X text creative rubric/funnel, DNA dedup, follower baseline, organic queue separation."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from adovo.pace.creative_baseline import diagnose_creative_window
from adovo.pace.creative_intelligence import (
    PLATFORM_RUBRICS,
    build_review_rubric,
    diagnose_creative_funnel,
    normalize_rubric_platform,
    record_creative_dna_outcome,
    run_creative_hard_preflight,
    validate_and_store_creative_review,
)
from adovo.pace.creative_playbooks import ALL_CREATIVE_PLAYBOOKS, get_creative_playbook
from adovo.pace.matrix_sync import sync_growovo_organic_loop
from adovo.schemas import SCHEMA_CREATIVE_DNA_LEDGER, SCHEMA_DIAGNOSTIC_FEEDBACK, SCHEMA_ORGANIC_SEED
from adovo.store import PaceStore


def _dna(hook: str = "contrarian_data") -> dict:
    return {
        "audience_hook": hook, "pain_angle": "ad_waste", "narrative_type": "case_review",
        "visual_format": "text_only", "cta_pattern": "reply_discussion",
    }


def _x_dims(score: int = 4) -> dict:
    ids = [d["id"] for d in PLATFORM_RUBRICS["x_text"]["dimensions"]]
    return {i: {"score": score, "evidence_quote": "首句给出实测复盘数据与具体结论", "finding": "", "fix": ""} for i in ids}


class CreativeRubricAndFunnelP0Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PaceStore(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_all_11_playbooks_and_rubric_mappings(self) -> None:
        self.assertEqual(11, len(ALL_CREATIVE_PLAYBOOKS))
        for ch in ALL_CREATIVE_PLAYBOOKS:
            pb = get_creative_playbook(ch)
            self.assertEqual(ch, pb["platform"])
            rub = build_review_rubric(ch)
            self.assertIsNotNone(rub["rubric"], ch)
            self.assertIsNotNone(rub["platform_playbook"], ch)
            if ch == "wechat_official":
                self.assertEqual("wechat_official", rub["rubric"]["platform"])
            elif ch == "xiaohongshu":
                self.assertEqual("xiaohongshu", rub["rubric"]["platform"])
            elif ch == "x":
                self.assertEqual("x_text", rub["rubric"]["platform"])
            else:
                self.assertEqual("short_video", rub["rubric"]["platform"], ch)
        self.assertEqual("wechat_official", build_review_rubric("wechat")["rubric"]["platform"])
        self.assertEqual("xiaohongshu", build_review_rubric("xhs")["rubric"]["platform"])
        self.assertEqual("short_video", build_review_rubric("x", content_format="reels")["rubric"]["platform"])

    def test_normalize_rubric_platform_formats(self) -> None:
        for fmt in ("video", "short_video", "reels", "clip", "short", "tiktok_video", "REELS"):
            self.assertEqual("short_video", normalize_rubric_platform("x", fmt))
        for fmt in ("text", "text_post", "thread", "thread_post", "reply", "post", "long_text", "THREAD"):
            self.assertEqual("x_text", normalize_rubric_platform("douyin", fmt))
        self.assertEqual("unknown", normalize_rubric_platform("x", "hologram"))
        self.assertEqual("x_text", normalize_rubric_platform("x"))
        self.assertEqual("x_text", normalize_rubric_platform("twitter"))
        self.assertEqual("wechat_official", normalize_rubric_platform("wechat_mp"))
        self.assertEqual("xiaohongshu", normalize_rubric_platform("xhs"))
        self.assertEqual("short_video", normalize_rubric_platform("meta"))
        self.assertEqual("short_video", normalize_rubric_platform("douyin"))

    def test_x_text_rubric_shape_and_unknown_format(self) -> None:
        for rub in (build_review_rubric("x"), build_review_rubric("x", content_format="thread")):
            self.assertEqual("x_text", rub["rubric"]["platform"])
            self.assertEqual("x_text", rub["resolved_rubric"])
            self.assertEqual(["full_post_text"], rub["rubric"]["media_inputs_expected"])
            self.assertNotIn("keyframes_0_3s", str(rub["rubric"]["media_inputs_expected"]))
            weights = 0
            for dim in rub["rubric"]["dimensions"]:
                weights += dim["weight"]
                for bad in ("3s", "3 秒", "3秒", "前三秒", "关键帧", "视频"):
                    self.assertNotIn(bad, dim["label"])
            self.assertEqual(100, weights)
            self.assertEqual("x", rub["platform_playbook"]["platform"])
            for focus in rub["rubric"]["throttle_check_focus"]:
                self.assertNotIn("3秒", focus)
                self.assertNotIn("3s", focus)
        self.assertTrue(any("外链" in f for f in PLATFORM_RUBRICS["x_text"]["throttle_check_focus"]))
        self.assertTrue(any("收益" in f for f in PLATFORM_RUBRICS["x_text"]["throttle_check_focus"]))
        self.assertTrue(any("主语" in f for f in PLATFORM_RUBRICS["x_text"]["throttle_check_focus"]))
        unknown = build_review_rubric("x", content_format="hologram")
        self.assertEqual("UNPROVEN", unknown["verdict"])
        self.assertEqual("UNVERIFIED_CONTENT_FORMAT", unknown["semantic_review_status"])
        self.assertIsNone(unknown["rubric"])
        self.assertIsNone(unknown["platform_playbook"])
        self.assertIn("unrecognized content_format", unknown["error"])

    def test_x_text_funnel_reproduction_and_other_branches(self) -> None:
        d = diagnose_creative_funnel(self.store, platform="x", creative_id="text-id", impressions=2000, clicks=130, shares=35, baseline_hook_rate=0.4)
        self.assertEqual("x_text", d["platform"])
        self.assertEqual("x", d["input_platform"])
        self.assertEqual("PASS", d["verdict"])
        self.assertEqual("win", d["outcome_classification"])
        self.assertEqual("WINNER_CANDIDATE", d["bottleneck"])
        self.assertNotEqual("EARLY_HOOK_FATIGUE", d["bottleneck"])
        for bad in ("前三秒", "前 3 秒", "前3秒", "重剪", "3s", "Hook"):
            self.assertNotIn(bad, d["reason"])
            self.assertNotIn(bad, d["recommended_action"])
        self.assertIsNone(d["metrics"]["hook_rate_3s"])
        self.assertIsNone(d["metrics"]["hold_rate"])
        self.assertAlmostEqual(0.0175, d["metrics"]["share_rate"], places=4)

        # Reply-rate winner branch without share threshold
        d_reply = diagnose_creative_funnel(self.store, platform="x", creative_id="t2", content_format="thread", impressions=1000, shares=5, replies=16)
        self.assertEqual("PASS", d_reply["verdict"])
        self.assertIn("reply_rate", d_reply["metrics"])

        # Weak share & reply branch
        d_weak = diagnose_creative_funnel(self.store, platform="x", creative_id="t3", impressions=2000, shares=2, replies=1)
        self.assertEqual("OPENING_OR_CLAIM_WEAK", d_weak["bottleneck"])
        self.assertEqual("PASS_WITH_GAP", d_weak["verdict"])
        self.assertEqual("loss", d_weak["outcome_classification"])

        # Mid branch
        d_mid = diagnose_creative_funnel(self.store, platform="x", creative_id="t4", impressions=2000, shares=10, replies=2)
        self.assertEqual("NEEDS_STRONGER_SHARE_OR_REPLY_REASON", d_mid["bottleneck"])
        self.assertEqual("neutral", d_mid["outcome_classification"])

        # Insufficient observation branch skips DNA memory
        d_low = diagnose_creative_funnel(self.store, platform="x", creative_id="t5", impressions=100, shares=10, replies=10,
                                         creative_dna=_dna(), record_to_memory=True)
        self.assertEqual("INSUFFICIENT_OBSERVATION", d_low["bottleneck"])
        self.assertEqual("UNPROVEN", d_low["verdict"])
        with self.assertRaises(FileNotFoundError):
            self.store.load_artifact("memory", "dna_ledger_default")

    def test_x_text_review_without_cover_and_unknown_format_rejected(self) -> None:
        body = "实测复盘结论\n首句给出完整实测结论，第二句展开具体方法与边界条件。" * 4
        rev = validate_and_store_creative_review(
            self.store, platform="x", content_format="text_post", title="", body=body,
            dimension_scores=_x_dims(4), creative_dna=_dna(), cover_inspected=False,
        )
        self.assertEqual("x_text", rev["platform"])
        self.assertEqual("text_post", rev["content_format"])
        self.assertNotIn("HP-COVER-UNSEEN", [f["id"] for f in rev["findings"]])
        self.assertNotIn("HP-TITLE-EMPTY", [f["id"] for f in rev["findings"]])
        self.assertEqual("PASS", rev["verdict"])

        hp = run_creative_hard_preflight(title="有效标题", body=body, platform="x", cover_inspected=False, cover_width=10, cover_height=10)
        self.assertNotIn("HP-COVER-LOWRES", [c["id"] for c in hp["checks"]])
        self.assertEqual("x_text", hp["platform"])
        with self.assertRaises(ValueError):
            validate_and_store_creative_review(
                self.store, platform="x", content_format="hologram", title="标题文字内容", body=body,
                dimension_scores=_x_dims(4), creative_dna=_dna(),
            )

    def test_unknown_format_and_missing_video_metrics_never_record_memory(self) -> None:
        unk = diagnose_creative_funnel(
            self.store, platform="x", content_format="hologram", creative_id="u1", impressions=5000,
            clicks=200, shares=100, views_3s=10, creative_dna=_dna(), record_to_memory=True,
        )
        self.assertEqual("UNPROVEN", unk["verdict"])
        self.assertEqual("neutral", unk["outcome_classification"])
        self.assertEqual("UNVERIFIED_CONTENT_FORMAT", unk["bottleneck"])
        with self.assertRaises(FileNotFoundError):
            self.store.load_artifact("memory", "dna_ledger_default")

        miss = diagnose_creative_funnel(
            self.store, platform="douyin", creative_id="v_missing", impressions=10000,
            views_3s=None, thruplays=None, creative_dna=_dna(), record_to_memory=True,
        )
        self.assertEqual("UNPROVEN", miss["verdict"])
        self.assertEqual("MISSING_VIDEO_METRICS", miss["bottleneck"])
        self.assertNotEqual("FAIL", miss["verdict"])
        with self.assertRaises(FileNotFoundError):
            self.store.load_artifact("memory", "dna_ledger_default")

        # Low delivery still takes precedence for missing metrics
        low = diagnose_creative_funnel(self.store, platform="douyin", creative_id="v_low", impressions=1000, spend_ratio=0.03, elapsed_hours=10)
        self.assertEqual("LOW_DELIVERY_UNEXPLAINED", low["bottleneck"])

        # Explicit 0 is a supplied measurement, not missing video metrics
        zero = diagnose_creative_funnel(self.store, platform="douyin", creative_id="v_zero", impressions=10000, views_3s=0, thruplays=0)
        self.assertNotEqual("MISSING_VIDEO_METRICS", zero["bottleneck"])

        ok = diagnose_creative_funnel(self.store, platform="douyin", creative_id="v_ok", impressions=10000, views_3s=1500, thruplays=600, clicks=120)
        self.assertEqual("REBUILD_FIRST_3S", ok["recommended_action"])

    def test_dna_outcome_idempotency_revision_and_windows(self) -> None:
        args = dict(creative_id="c1", creative_dna=_dna(), outcome="loss", verified_unit_cost_minor=50)
        r1 = record_creative_dna_outcome(self.store, **args)
        r2 = record_creative_dna_outcome(self.store, **args)
        self.assertEqual("created", r1["record_status"])
        self.assertEqual("duplicate_ignored", r2["record_status"])
        slot = r2["tag_stats"]["pain_angle:ad_waste"]
        self.assertEqual(1, slot["runs"])
        self.assertEqual(1, slot["losses"])
        self.assertEqual(1, len(r2["outcome_records"]))
        persisted = self.store.load_artifact("memory", "dna_ledger_default")
        self.assertNotIn("record_status", persisted)

        r3 = record_creative_dna_outcome(self.store, creative_id="c1", creative_dna=_dna(), outcome="win", verified_unit_cost_minor=50)
        self.assertEqual("replaced_revision", r3["record_status"])
        slot3 = r3["tag_stats"]["pain_angle:ad_waste"]
        self.assertEqual(1, slot3["runs"])
        self.assertEqual(1, slot3["wins"])
        self.assertEqual(0, slot3["losses"])

        # Revision replacing a throttled record removes its throttle signal
        record_creative_dna_outcome(self.store, creative_id="c2", creative_dna=_dna("bold_claim"), outcome="throttled", throttle_note="卡量")
        self.assertTrue(self.store.load_artifact("memory", "dna_ledger_default")["throttle_signals"])
        r4 = record_creative_dna_outcome(self.store, creative_id="c2", creative_dna=_dna("bold_claim"), outcome="win", throttle_note="")
        self.assertEqual(0, r4["tag_stats"]["audience_hook:bold_claim"]["throttle_count"])
        self.assertFalse([t for t in r4["throttle_signals"] if t["creative_id"] == "c2"])

        # Different observation_window counts separately
        base_runs = self.store.load_artifact("memory", "dna_ledger_default")["tag_stats"]["pain_angle:ad_waste"]["runs"]
        w1 = record_creative_dna_outcome(self.store, creative_id="c3", creative_dna=_dna(), outcome="win", source="funnel_diagnosis", observation_window="24h")
        w2 = record_creative_dna_outcome(self.store, creative_id="c3", creative_dna=_dna(), outcome="win", source="funnel_diagnosis", observation_window="72h")
        self.assertEqual(1, w1["tag_stats"]["pain_angle:ad_waste"]["runs"] - base_runs)
        self.assertEqual(2, w2["tag_stats"]["pain_angle:ad_waste"]["runs"] - base_runs)

        # Funnel memory path passes observation_window and deduplicates replays
        for _ in range(2):
            diagnose_creative_funnel(self.store, platform="x", creative_id="fx1", impressions=2000, shares=40, clicks=100,
                                     creative_dna=_dna("x_hook"), record_to_memory=True, observation_window="24h")
        led = self.store.load_artifact("memory", "dna_ledger_default")
        x_hook_runs = sum(1 for r in led["outcome_records"].values() if r["creative_id"] == "fx1")
        self.assertEqual(1, x_hook_runs)

    def test_dna_legacy_tag_stats_preserved_on_migration(self) -> None:
        legacy_slot = {
            "axis": "pain_angle", "value": "legacy_pain", "runs": 3, "wins": 2, "losses": 1, "throttle_count": 0,
            "unit_costs_minor": [100], "spillovers": [], "hook_rates": [], "hold_rates": [],
            "win_rate": 0.667, "avg_unit_cost_minor": 100, "avg_spillover": None, "avg_hook_rate": None,
        }
        self.store.save_artifact("memory", "dna_ledger_default", {
            "schema": SCHEMA_CREATIVE_DNA_LEDGER, "ledger_id": "dna_ledger_default", "account_id": "default",
            "tag_stats": {"pain_angle:legacy_pain": legacy_slot}, "throttle_signals": [], "updated_at": "2027-01-01T00:00:00Z",
        })
        res = record_creative_dna_outcome(self.store, creative_id="new_c", creative_dna=_dna(), outcome="win")
        self.assertEqual(3, res["tag_stats"]["pain_angle:legacy_pain"]["runs"])
        self.assertEqual(1, res["tag_stats"]["pain_angle:ad_waste"]["runs"])


class BaselineFollowerP0Test(unittest.TestCase):
    def test_follower_decline_missing_immature_stock_and_rates(self) -> None:
        base = [{"impressions": 10000, "reach": 5000, "clicks": 300, "followers": 10}]
        cand = [{"impressions": 10000, "reach": 5000, "clicks": 300, "followers": 0}]
        res = diagnose_creative_window(baseline_rows=base, candidate_rows=cand)
        self.assertEqual("PASS_WITH_GAP", res["verdict"])
        self.assertIn("follower_growth_decline", [f["type"] for f in res["findings"]])
        self.assertEqual("observed_zero", res["follower_metrics"]["candidate_state"])
        self.assertEqual("observed", res["follower_metrics"]["baseline_state"])
        self.assertEqual(-10.0, res["follower_metrics"]["absolute_delta"])
        self.assertEqual(-1.0, res["follower_metrics"]["relative_change"])
        self.assertEqual(1.0, res["follower_metrics"]["baseline_per_1000_impressions"])
        self.assertEqual(0.0, res["follower_metrics"]["candidate_per_1000_impressions"])
        self.assertIn("new_followers", res["relative_changes"])
        self.assertEqual(-1.0, res["relative_changes"]["new_followers"])

        missing = diagnose_creative_window(baseline_rows=[{"impressions": 10000, "clicks": 300}], candidate_rows=[{"impressions": 10000, "clicks": 300}])
        self.assertEqual("missing", missing["follower_metrics"]["baseline_state"])
        self.assertEqual("missing", missing["follower_metrics"]["candidate_state"])
        self.assertIsNone(missing["relative_changes"]["new_followers"])
        self.assertNotIn("follower_growth_decline", [f["type"] for f in missing["findings"]])

        incomplete = diagnose_creative_window(baseline_rows=base, candidate_rows=cand, observation_complete=False)
        self.assertNotIn("follower_growth_decline", [f["type"] for f in incomplete["findings"]])
        self.assertEqual("PASS", incomplete["verdict"])

        row_immature = diagnose_creative_window(
            baseline_rows=[dict(base[0], window_matured=False)], candidate_rows=[dict(cand[0], observation_complete=False)],
        )
        self.assertNotIn("follower_growth_decline", [f["type"] for f in row_immature["findings"]])

        stock = diagnose_creative_window(
            baseline_rows=[{"impressions": 10000, "follower_stock": 100}], candidate_rows=[{"impressions": 10000, "follower_stock": 110}],
        )
        self.assertEqual(110, stock["follower_stock_end"])
        self.assertEqual(110, stock["candidate"]["follower_stock_end"])
        self.assertIsNone(stock["follower_metrics"]["candidate_total"])

        # new_followers key preferred over followers stock-like field
        pref = diagnose_creative_window(
            baseline_rows=[{"impressions": 5000, "followers": 999, "new_followers": 20}],
            candidate_rows=[{"impressions": 10000, "followers": 999, "new_followers": 40}],
        )
        self.assertEqual(40.0, pref["follower_metrics"]["candidate_total"])
        self.assertEqual(4.0, pref["follower_metrics"]["candidate_per_1000_impressions"])

        small = diagnose_creative_window(baseline_rows=base, candidate_rows=[{"impressions": 10, "followers": 0}])
        self.assertEqual("UNPROVEN", small["verdict"])
        self.assertIn("follower_metrics", small)

        # Text format skips video hook findings even when view metrics supplied
        txt = diagnose_creative_window(
            baseline_rows=[{"impressions": 10000, "reach": 5000, "views_3s": 3000, "thruplays": 900}],
            candidate_rows=[{"impressions": 10000, "reach": 5000, "views_3s": 1000, "thruplays": 300}],
            content_format="text_post",
        )
        self.assertNotIn("early_hook_fatigue", [f["type"] for f in txt["findings"]])


class OrganicLoopSyncP0Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PaceStore(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _save_feedback(self, fid: str = "fdb_1", lid: str = "ldg_1", status: str = "ACTIVE", **extra) -> dict:
        doc = {
            "schema": SCHEMA_DIAGNOSTIC_FEEDBACK, "feedback_id": fid, "ledger_id": lid, "status": status,
            "signals": [
                {"pain_node_id": "pain_1", "classification": "SCALE_WINNER", "verified_poas": 2.4, "decision_status": "ACTIVE", "scale_eligible": True},
                {"pain_node_id": "pain_2", "classification": "UNIT_ECONOMICS_REVIEW"},
            ],
            "created_at": "2027-01-02T00:00:00Z",
            **extra,
        }
        self.store.save_artifact("exports", fid, doc)
        return doc

    def test_empty_and_bad_ids_and_queue_separation(self) -> None:
        empty = sync_growovo_organic_loop(self.store)
        self.assertEqual("EMPTY_QUEUE", empty["status"])
        self.assertEqual([], empty["outbound_paid_winners_for_growovo"])
        self.assertEqual([], empty["pending_organic_drafts"])
        self.assertEqual([], empty["published_organic_actions"])

        for kwargs, msg in (({"feedback_id": "missing_f"}, "feedback artifact not found"),
                            ({"ledger_id": "missing_l"}, "ledger not found"),
                            ({"projection_id": "missing_p"}, "projection not found")):
            with self.assertRaises(ValueError) as ctx:
                sync_growovo_organic_loop(self.store, **kwargs)
            self.assertIn(msg, str(ctx.exception))

        self.store.save_artifact("exports", "not_fb", {"schema": SCHEMA_ORGANIC_SEED, "items": []})
        with self.assertRaises(ValueError):
            sync_growovo_organic_loop(self.store, feedback_id="not_fb")

        self.store.save_artifact("ledgers", "ldg_1", {"ledger_id": "ldg_1"})
        self._save_feedback("fdb_1", "ldg_1")
        with self.assertRaises(ValueError) as ctx2:
            sync_growovo_organic_loop(self.store, feedback_id="fdb_1", ledger_id="ldg_other")
        self.assertIn("does not belong to ledger_id", str(ctx2.exception))

        # Valid active feedback + ledger/projection simultaneous resolution
        out = sync_growovo_organic_loop(self.store, feedback_id="fdb_1", inbound_organic_seeds=[
            {"channel": "reddit", "pain_summary": "p", "verbatim_quote": "v", "qualified_replies": 0},
            {"channel": "x", "pain_summary": "p2", "verbatim_quote": "v2", "qualified_replies": 4},
        ])
        self.assertEqual("READY", out["status"])
        self.assertEqual(1, len(out["inbound_organic_seeds"]))
        self.assertEqual(1, len(out["outbound_paid_winners_for_growovo"]))
        w = out["outbound_paid_winners_for_growovo"][0]
        self.assertEqual("verified_paid_angle", w["origin"])
        self.assertEqual("fdb_1", w["feedback_id"])
        self.assertEqual("ldg_1", w["ledger_id"])
        self.assertEqual("pain_1", w["pain_node_id"])
        self.assertIn("verified_poas", w)
        self.assertIn("growovo_syndication_targets", w)

        # Stored ogd_ drafts + queued_drafts separated from paid winners and deduplicated
        self.store.save_artifact("exports", "ogd_stored1", {
            "draft_id": "d_stored", "channel": "x", "text": "草稿一", "action_id": "act_1",
        })
        synced = sync_growovo_organic_loop(
            self.store, ledger_id="ldg_1", projection_id=None,
            queued_drafts=[
                {"draft_id": "d_stored", "channel": "x", "text": "重复草稿"},
                {"draft_id": "d_queued", "channel": "reddit", "text": "待发布草稿"},
                {"action_id": "act_pub", "channel": "x", "text": "已发", "publish_receipt": {"receipt_id": "rcpt_99"}},
            ],
        )
        pending_ids = [d.get("draft_id") for d in synced["pending_organic_drafts"]]
        self.assertEqual(2, len(synced["pending_organic_drafts"]))
        self.assertIn("d_stored", pending_ids)
        self.assertIn("d_queued", pending_ids)
        for d in synced["pending_organic_drafts"]:
            self.assertEqual("unpublished_draft", d["origin"])
            self.assertEqual("QUEUED_REQUIRES_READBACK", d["status"])
            self.assertFalse(d["publish_verified"])
        self.assertEqual(1, len(synced["published_organic_actions"]))
        self.assertTrue(synced["published_organic_actions"][0]["publish_verified"])
        self.assertEqual("rcpt_99", synced["published_organic_actions"][0]["receipt_id"])
        self.assertEqual(1, len(synced["outbound_paid_winners_for_growovo"]))
        self.assertTrue(all(w["origin"] == "verified_paid_angle" for w in synced["outbound_paid_winners_for_growovo"]))
        self.assertIn("receipt", synced["note"])

        # Pure draft queue (no paid winners or inbound seeds) is still READY
        only_draft = sync_growovo_organic_loop(self.store, queued_drafts=[{"draft_id": "d_only"}])
        self.assertEqual("READY", only_draft["status"])

    def test_ledger_and_projection_resolution_and_withdrawal_semantics(self) -> None:
        self.store.save_artifact("ledgers", "ldg_1", {"ledger_id": "ldg_1"})
        self._save_feedback("fdb_sup", "ldg_1", status="SUPERSEDED")
        self._save_feedback("fdb_act", "ldg_1", status="ACTIVE", projection_id="prj_1")
        by_ledger = sync_growovo_organic_loop(self.store, ledger_id="ldg_1")
        self.assertEqual("fdb_act", by_ledger["feedback_id"])
        self.assertEqual(1, len(by_ledger["outbound_paid_winners_for_growovo"]))

        # Ledger exists but has no ACTIVE feedback -> empty winners, no crash
        self.store.save_artifact("ledgers", "ldg_empty", {"ledger_id": "ldg_empty"})
        none_fb = sync_growovo_organic_loop(self.store, ledger_id="ldg_empty")
        self.assertIsNone(none_fb["feedback_id"])
        self.assertEqual([], none_fb["outbound_paid_winners_for_growovo"])

        # Projection resolution via feedback projection_id and via workspace latest_feedback_id
        self.store.save_artifact("projections", "prj_1", {"projection_id": "prj_1", "ledger_id": "ldg_1"})
        by_proj = sync_growovo_organic_loop(self.store, projection_id="prj_1")
        self.assertEqual("fdb_act", by_proj["feedback_id"])
        self.assertEqual(1, len(by_proj["outbound_paid_winners_for_growovo"]))

        self.store.save_artifact("projections", "prj_2", {"projection_id": "prj_2"})
        self._save_feedback("fdb_ws", "ldg_ws")
        self.store.update_state(latest_projection_id="prj_2", latest_feedback_id="fdb_ws")
        by_ws = sync_growovo_organic_loop(self.store, projection_id="prj_2")
        self.assertEqual("fdb_ws", by_ws["feedback_id"])
        self.assertEqual("ldg_ws", by_ws["ledger_id"])

        self.store.save_artifact("projections", "prj_no_fb", {"projection_id": "prj_no_fb"})
        no_fb = sync_growovo_organic_loop(self.store, projection_id="prj_no_fb")
        self.assertEqual([], no_fb["outbound_paid_winners_for_growovo"])

        # family_bridge.supersede_ledger_recommendations sets status=SUPERSEDED and decision_status=WITHDRAWN
        withdrawn_doc = self._save_feedback("fdb_sup2", "ldg_2", status="SUPERSEDED", superseded_by_change_id="chg_1")
        withdrawn_doc["signals"][0].update({"classification": "SCALE_WITHDRAWN", "previous_classification": "SCALE_WINNER", "decision_status": "WITHDRAWN", "scale_eligible": False})
        self.store.save_artifact("exports", "fdb_sup2", withdrawn_doc)
        res_sup = sync_growovo_organic_loop(self.store, feedback_id="fdb_sup2")
        self.assertEqual([], res_sup["outbound_paid_winners_for_growovo"])
        self.assertIn("non-ACTIVE", res_sup["note"])

        # Feedback status ACTIVE but explicitly withdrawn flag -> still zero winners
        self._save_feedback("fdb_wflag", "ldg_3", withdrawn=True)
        self.assertEqual([], sync_growovo_organic_loop(self.store, feedback_id="fdb_wflag")["outbound_paid_winners_for_growovo"])
        # Status WITHDRAWN / RETRACTED also blocked
        for st in ("WITHDRAWN", "RETRACTED", "REVOKED"):
            fid = "fdb_%s" % st.lower()
            self._save_feedback(fid, "ldg_x", status=st)
            self.assertEqual([], sync_growovo_organic_loop(self.store, feedback_id=fid)["outbound_paid_winners_for_growovo"])


if __name__ == "__main__":
    unittest.main()
