"""End-to-end CLI, ops and MCP surface tests for brand ops and P0 command fixes."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.cli import main as cli_main
from adovo.mcp import ALL_MCP_TOOLS, TASK_TOOL_NAMES, handle_jsonrpc_message
from adovo.ops import ALL_OPS, execute_operation
from adovo.pace.channel_catalog import SUPPORTED_CHANNELS
from adovo.store import PaceStore


class BrandAndP0SurfacesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = str(Path(self._tmp.name) / "ws")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cli(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--workspace", self.ws] + list(argv))
        raw = buf.getvalue().strip()
        data = json.loads(raw) if raw.startswith("{") else {"raw": raw}
        return rc, data

    def test_creative_draft_non_empty_for_all_11_channels(self) -> None:
        self.assertEqual(11, len(SUPPORTED_CHANNELS))
        for channel in SUPPORTED_CHANNELS:
            rc, doc = self._cli(["creative", "draft", "--channel", channel, "--pain", "退款未到账"])
            self.assertEqual(0, rc, channel)
            self.assertTrue(doc["recommended_hooks"], channel)
            self.assertTrue(doc["visual_rules"], channel)
            self.assertTrue(doc["banned_patterns"], channel)
            self.assertEqual(doc["channel"], doc["source"]["platform"])
            self.assertTrue(doc["source"]["reviewed_at"])
            self.assertIn("placeholder_notice", doc)
            self.assertEqual("draft_only", doc["delivery_mode"])

    def test_creative_draft_unknown_channel_clean_error(self) -> None:
        rc, doc = self._cli(["creative", "draft", "--channel", "not_a_channel"])
        self.assertEqual(2, rc)
        self.assertEqual("error", doc["status"])

    def test_organic_queue_post_receipt_and_bad_ids(self) -> None:
        rc, empty = self._cli(["organic", "queue"])
        self.assertEqual(0, rc)
        self.assertEqual("EMPTY_QUEUE", empty["status"])

        rc, err = self._cli(["organic", "queue", "--ledger-id", "lgr_missing", "--projection-id", "ang_missing"])
        self.assertEqual(2, rc)
        self.assertEqual("error", err["status"])
        self.assertNotIn("TypeError", err["error"])

        rc, draft = self._cli([
            "organic", "post", "--channel", "xiaohongshu",
            "--text", "测试草稿：先看画幅有没有被拉宽", "--viewpoint-id", "vpw_1",
        ])
        self.assertEqual(0, rc)
        self.assertTrue(draft["draft_id"].startswith("ogd_"))

        rc, q1 = self._cli(["organic", "queue"])
        self.assertEqual(0, rc)
        self.assertEqual("READY", q1["status"])
        self.assertEqual(1, len(q1["pending_organic_drafts"]))
        self.assertEqual(0, len(q1["outbound_paid_winners_for_growovo"]))

        bad_rc, _ = self._cli(["organic", "receipt", "--draft-id", draft["draft_id"]])
        self.assertEqual(2, bad_rc)

        rc, ok_rcpt = self._cli([
            "organic", "receipt", "--draft-id", draft["draft_id"],
            "--receipt-ref", "https://example.com/note/123",
        ])
        self.assertEqual(0, rc)
        self.assertTrue(ok_rcpt["publish_receipt"])

        rc, q2 = self._cli(["organic", "queue"])
        self.assertEqual(0, rc)
        self.assertEqual(0, len(q2["pending_organic_drafts"]))
        self.assertEqual(1, len(q2["published_organic_actions"]))
        self.assertEqual("https://example.com/note/123", q2["published_organic_actions"][0]["receipt_id"])

    def test_x_text_rubric_cli_and_mcp(self) -> None:
        rc, rubric = self._cli(["creative", "rubric", "--platform", "x"])
        self.assertEqual(0, rc)
        self.assertEqual("x_text", rubric["rubric"]["platform"])

        rc, unknown = self._cli(["creative", "rubric", "--platform", "x", "--content-format", "hologram"])
        self.assertEqual(1, rc)
        self.assertEqual("UNPROVEN", unknown["verdict"])

        mcp_resp = handle_jsonrpc_message({
            "jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {
                "name": "adovo_next",
                "arguments": {
                    "workspace": self.ws,
                    "pilot_op": "creative_rubric",
                    "payload": {"platform": "x", "content_format": "thread"},
                },
            },
        }, profile="task")
        payload = json.loads(mcp_resp["result"]["content"][0]["text"])
        self.assertEqual("x_text", payload["rubric"]["platform"])

        mcp_diag = handle_jsonrpc_message({
            "jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {
                "name": "adovo_next",
                "arguments": {
                    "workspace": self.ws,
                    "pilot_op": "creative_diagnose",
                    "payload": {
                        "platform": "x", "creative_id": "text-id",
                        "impressions": 2000, "clicks": 130, "shares": 35, "baseline_hook_rate": 0.4,
                    },
                },
            },
        }, profile="task")
        diag = json.loads(mcp_diag["result"]["content"][0]["text"])
        self.assertEqual("x_text", diag["platform"])
        self.assertNotEqual("ROTATE_FIRST_3S_HOOK", diag["recommended_action"])

    def test_brand_ops_mcp_and_grouped_cli_parity_without_tool_growth(self) -> None:
        self.assertEqual(10, len(TASK_TOOL_NAMES))
        self.assertEqual(12, len(ALL_MCP_TOOLS))
        self.assertEqual(10, len([t for t in ALL_MCP_TOOLS if t["name"] in TASK_TOOL_NAMES]))

        store = PaceStore(self.ws)
        vp = execute_operation(store, "brand_viewpoint_upsert", {
            "account_id": "acct", "statement": "生成越快，验收越贵", "theme": "AI 与组织效率",
        })
        vp_id = next(iter(vp["viewpoints"]))
        self.assertIn("brand_weekly_review_build", ALL_OPS)

        mcp_resp = handle_jsonrpc_message({
            "jsonrpc": "2.0", "id": 9, "method": "tools/call",
            "params": {
                "name": "adovo_reconcile",
                "arguments": {
                    "workspace": self.ws,
                    "op": "brand_viewpoint_evidence_add",
                    "payload": {
                        "account_id": "acct", "viewpoint_id": vp_id,
                        "kind": "case", "summary": "103 份稿子人工复核发现两处错",
                        "source_ref": "W1-timesheet", "verified": True,
                    },
                },
            },
        }, profile="task")
        self.assertFalse(mcp_resp["result"]["isError"], mcp_resp)
        vp_doc = json.loads(mcp_resp["result"]["content"][0]["text"])
        self.assertEqual(1, len(vp_doc["viewpoints"][vp_id]["evidence"]))

        self.assertEqual(0, self._cli(["organic", "viewpoint-continuity", "--input", self._write_json({
            "account_id": "acct", "viewpoint_id": vp_id,
            "candidate_summary": "新增一笔退款四列核验反例样本",
        })])[0])

        rc, brief = self._cli(["organic", "three-draft-brief", "--input", self._write_json({
            "account_id": "acct", "viewpoint_id": vp_id, "target_platform": "x",
            "angle_types": ["personal_experience", "contrarian", "question"],
        })])
        self.assertEqual(0, rc)
        self.assertEqual(3, len(brief["angle_slots"]))

        rc, nxt = self._cli(["organic", "next-week", "--input", self._write_json({
            "account_id": "acct", "as_of_date": "2027-01-02",
        })])
        self.assertIn(rc, (0, 1))
        self.assertEqual(vp_id, nxt["viewpoint_id"])
        self.assertTrue(nxt["new_evidence_to_use"])

    def test_already_published_evidence_excluded_and_schedule_tiebreak(self) -> None:
        from adovo.pace.brand_viewpoints import add_viewpoint_evidence, upsert_core_viewpoint
        from adovo.pace.brand_retrospective import recommend_next_week

        store = PaceStore(self.ws)
        for vp_id, stmt in (
            ("vp_old_plan", "软件转硬件要先拆可撤回决定与开模锁定日期"),
            ("vp_target", "全景剪辑上线前必须故意混入普通手机竖屏测试素材"),
        ):
            upsert_core_viewpoint(store, statement=stmt, theme="软件与智能硬件", viewpoint_id=vp_id)
            add_viewpoint_evidence(store, viewpoint_id=vp_id, kind="case", summary=stmt + " 实测案例",
                                  verified=True, already_published=True)
        add_viewpoint_evidence(store, viewpoint_id="vp_target", kind="tool", summary="三类素材混测判别清单",
                              verified=True, evidence_id="ev_fresh_mix")
        add_viewpoint_evidence(store, viewpoint_id="vp_old_plan", kind="tool", summary="另一份未用清单",
                              verified=True, evidence_id="ev_fresh_other")
        # Equal scores: recommendation must NOT be steered by hidden prior plan (no circularity)
        decision = recommend_next_week(
            store, prior_planned_action="下周按已排期讲全景剪辑混入手机竖屏素材（vp_target 方向）",
        )
        alt = recommend_next_week(
            store, prior_planned_action="完全不同的原计划：优先讲软件转硬件开模锁定（vp_old_plan 方向）",
        )
        blind = recommend_next_week(store)
        self.assertEqual("vp_old_plan", blind["viewpoint_id"])  # fixed deterministic tie-break only
        self.assertEqual(decision["viewpoint_id"], blind["viewpoint_id"])
        self.assertEqual(alt["viewpoint_id"], blind["viewpoint_id"])
        self.assertEqual(blind["tie_status"], "tied")
        self.assertIsNone(decision["changed_vs_prior_plan"])
        self.assertIn(decision["new_evidence_to_use"][0]["evidence_id"], ("ev_fresh_mix", "ev_fresh_other"))
        self.assertNotIn("已发布", str(decision["new_evidence_to_use"]))

        only_old = upsert_core_viewpoint(store, statement="已经被讲过的旧观点", viewpoint_id="vp_all_used")
        self.assertIsNotNone(only_old)
        add_viewpoint_evidence(store, viewpoint_id="vp_all_used", kind="case", summary="已发旧案例",
                              verified=True, already_published=True)
        # Verify all-used viewpoint alone never surfaces already-published evidence as fresh:
        for vp_id in ("vp_old_plan", "vp_target"):
            upsert_core_viewpoint(store, viewpoint_id=vp_id, statement="旧观点暂存归档", status="archived")
        decision2 = recommend_next_week(store)
        self.assertEqual("vp_all_used", decision2["viewpoint_id"])
        self.assertEqual([], decision2["new_evidence_to_use"])
        self.assertTrue(decision2["evidence_to_collect"])


    def test_cli_ed25519_positioning_sign_and_confirm_end_to_end(self) -> None:
        from adovo.pace.brand_positioning import (
            enroll_author_key_in_registry,
            generate_author_keypair,
            sign_positioning_confirmation,
        )
        rc, _ = self._cli(["organic", "positioning-propose", "--input", self._write_json({
            "account_id": "roy_acct", "core_line": "验收比生成值钱",
            "decisions": [{"decision_id": "d1", "judgment": "三次交付都在验收阶段发现口径漂移"}],
            "themes": [{"name": "AI 验收", "viewpoint_statements": ["验收比生成值钱"], "source_decision_ids": ["d1"]}],
        })])
        self.assertEqual(0, rc)
        rc, get_doc = self._cli(["organic", "positioning-get", "--input", self._write_json({"account_id": "roy_acct"})])
        self.assertIn(rc, (0, 1))
        self.assertEqual("PROPOSED_UNCONFIRMED", get_doc["positioning"]["status"])

        # Bare name confirmation via ops must now be rejected (PermissionError -> non-zero exit, still unconfirmed)
        buf = io.StringIO()
        with redirect_stdout(buf):
            bare_rc = cli_main(["--workspace", self.ws, "ops", "--op", "brand_positioning_confirm",
                               "--input", self._write_json({"account_id": "roy_acct", "confirmed_by": "roy_acct"})])
        self.assertNotEqual(0, bare_rc)

        kp = generate_author_keypair()
        tmp_root = Path(self.ws).parent
        keys_path = tmp_root / "authority" / "author_keys.json"
        enroll_author_key_in_registry("roy_tong", kp["public_key_hex"], author_keys_path=str(keys_path))

        seed_file = tmp_root / "authority" / "author_seed.hex"
        seed_file.write_text(kp["private_seed_hex"], encoding="utf-8")
        # Seed inside workspace refused
        ws_seed = Path(self.ws) / "bad_seed.hex"
        ws_seed.write_text(kp["private_seed_hex"], encoding="utf-8")
        rc_bad, _ = self._cli(["organic", "positioning-sign", "--seed-file", str(ws_seed), "--author-id", "roy_tong",
                              "--account-id", "roy_acct"])
        self.assertEqual(2, rc_bad)

        out_receipt = tmp_root / "receipt.json"
        rc_s, rc_doc = self._cli([
            "organic", "positioning-sign", "--seed-file", str(seed_file), "--author-id", "roy_tong",
            "--account-id", "roy_acct", "--out", str(out_receipt),
        ])
        self.assertEqual(0, rc_s)
        self.assertTrue(out_receipt.is_file())
        self.assertNotIn(kp["private_seed_hex"], out_receipt.read_text(encoding="utf-8"))

        receipt_for_confirm = json.loads(out_receipt.read_text(encoding="utf-8"))
        # Edits after signing must be refused via CLI confirm
        bad_confirm = {
            "account_id": "roy_acct", "confirmed_by": "roy_tong",
            "confirmation_receipt": receipt_for_confirm,
            "author_keys_path": str(keys_path), "edits": {"core_line": "临时篡改的主张"},
        }
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc_t = cli_main(["--workspace", self.ws, "ops", "--op", "brand_positioning_confirm", "--input", self._write_json(bad_confirm)])
        self.assertNotEqual(0, rc_t)

        ok_confirm = dict(bad_confirm)
        ok_confirm.pop("edits")
        buf3 = io.StringIO()
        with redirect_stdout(buf3):
            rc_ok = cli_main(["--workspace", self.ws, "ops", "--op", "brand_positioning_confirm", "--input", self._write_json(ok_confirm)])
        self.assertEqual(0, rc_ok, buf3.getvalue())
        confirmed = json.loads(buf3.getvalue())
        self.assertEqual("CONFIRMED", confirmed["status"])
        self.assertEqual("roy_tong", confirmed["confirmed_by"])

    def _write_json(self, obj) -> str:
        p = Path(self._tmp.name) / ("in_%s.json" % len(list(Path(self._tmp.name).glob("in_*.json"))))
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return str(p)


if __name__ == "__main__":
    unittest.main()
