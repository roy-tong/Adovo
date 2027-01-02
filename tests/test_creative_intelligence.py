"""Unit tests for 4-layer Creative Intelligence (multimodal review, DNA anti-collapse, funnel diagnosis & account calibration)."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adovo.adapters.wechat_mp import score_wechat_article
from adovo.cli import main as cli_main
from adovo.mcp import ALL_MCP_TOOLS, TASK_TOOL_NAMES, handle_jsonrpc_message
from adovo.pace.creative_baseline import diagnose_creative_window
from adovo.pace.creative_intelligence import (
    build_review_rubric,
    check_creative_dna_diversity,
    diagnose_creative_funnel,
    get_creative_dna_leaderboard,
    record_creative_dna_outcome,
    run_creative_hard_preflight,
    validate_and_store_creative_review,
)
from adovo.pace.intake_gate import submit_pilot_step
from adovo.store import PaceStore
from adovo.web_console import AdovoConsoleApp


def _sample_wechat_dims(throttle_score: int = 4) -> dict:
    return {
        "cold_traffic_entry": {"score": 4, "evidence_quote": "标题前18字：AI时代做投流为什么越调越贵？", "finding": "主语与痛点清晰", "fix": ""},
        "opening_retention": {"score": 5, "evidence_quote": "第一段直接给出实测消耗对比数据", "finding": "冷读者5秒看懂相关性", "fix": ""},
        "social_currency": {"score": 4, "evidence_quote": "附带3条可直接转发团队的自查红线", "finding": "具备管理层转发价值", "fix": ""},
        "cta_naturalness": {"score": 4, "evidence_quote": "文末引导回复「清单」领取", "finding": "与正文痛点自然衔接", "fix": ""},
        "contextual_throttle_risk": {"score": throttle_score, "evidence_quote": "全文仅陈述公开机制与自测数据", "finding": "语境克制", "fix": ""},
    }


def _sample_dna(hook: str = "contrarian_data", pain: str = "ad_waste") -> dict:
    return {
        "audience_hook": hook,
        "pain_angle": pain,
        "narrative_type": "deep_review",
        "visual_format": "wechat_article_cover",
        "cta_pattern": "resource_keyword_reply",
    }


class CreativeIntelligenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.store = PaceStore(self.ws)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_layer1_hard_preflight_separates_from_fake_keyword_scoring(self) -> None:
        # Clean prose WITHOUT naive words ("你/为什么/很多/坑/清单") must NOT be penalized for missing keywords
        res = score_wechat_article({
            "title": "字节与大疆组织机制复盘：从决策闭环看效率差异",
            "content": "本文基于公开年报与产品演进时间线，拆解两家科技公司在硬件研发、组织协同、项目评审与复盘反馈上的结构差异，并整理出可供中小团队参考的三项制度设计要点。从研发立项、资源分配、跨部门接口到阶段性复盘，完整对照两种管理范式在不同成长阶段带来的真实成本变化与执行效率边界。",
            "cover_desc": "深蓝背景简洁双栏对比封面",
        })
        self.assertEqual("PASS", res["hard_preflight_verdict"])
        self.assertEqual("PENDING_HOST_MULTIMODAL_REVIEW", res["semantic_review_status"])
        self.assertEqual("hard_preflight_only_unscored", res["score_basis"])
        self.assertNotIn("WX-HOOK-WEAK", [f["id"] for f in res["findings"]])

        # Hard preflight blocks broken link / missing rights / low-res cover
        hp = run_creative_hard_preflight(
            title="高清产品演示",
            body="完整测试脚本文案内容超过八十个字以便通过基础长度核验并聚焦其他工程门禁测试。" * 2,
            cover_inspected=True,
            cover_width=200,
            cover_height=100,
            rights_verified=False,
        )
        self.assertEqual("BLOCKED", hp["verdict"])
        ids = {c["id"] for c in hp["checks"]}
        self.assertIn("HP-COVER-LOWRES", ids)
        self.assertIn("HP-RIGHTS-MISSING", ids)

    def test_layer2_multimodal_review_evidence_quotes_and_dna_anti_collapse(self) -> None:
        rubric = build_review_rubric("wechat_official")
        self.assertEqual(5, len(rubric["rubric"]["dimensions"]))
        self.assertIn("孤立数字", rubric["platform_playbook"]["visual_spec"]["text_density_rule"])
        self.assertTrue(any("眉标" in ap for ap in rubric["platform_playbook"]["anti_patterns"]))
        self.assertTrue(any("内部品牌" in ap for ap in rubric["platform_playbook"]["anti_patterns"]))

        # Rejects review without evidence quote
        bad_dims = _sample_wechat_dims()
        bad_dims["opening_retention"]["evidence_quote"] = ""
        with self.assertRaises(ValueError):
            validate_and_store_creative_review(
                self.store,
                title="AI时代做投流为什么越调越贵？",
                body="完整正文" * 40,
                dimension_scores=bad_dims,
                creative_dna=_sample_dna(),
                cover_inspected=True,
            )

        # Valid review with contextual throttle risk
        rev = validate_and_store_creative_review(
            self.store,
            title="AI时代做投流为什么越调越贵？",
            body="完整正文" * 40,
            dimension_scores=_sample_wechat_dims(throttle_score=4),
            creative_dna=_sample_dna(),
            contextual_risks=[{"severity": "warning", "excerpt": "某大厂算法黑盒", "summary": "含敏感大厂主语可能引发加热卡量", "safe_replacement": "改为「主流信息流推荐算法」"}],
            cover_inspected=True,
        )
        self.assertEqual("REVIEWED", rev["semantic_review_status"])
        self.assertGreaterEqual(rev["calibrated_score"], 80)
        self.assertTrue(any(f["id"].startswith("CTX-RISK-") for f in rev["findings"]))

        # Conceptual DNA anti-collapse catches paraphrased clones sharing 5/5 or 4/5 axes
        div_bad = check_creative_dna_diversity([
            {"creative_id": "c1", "creative_dna": _sample_dna("contrarian_data", "ad_waste")},
            {"creative_id": "c2", "creative_dna": _sample_dna("contrarian_data", "ad_waste")},
        ])
        self.assertEqual("FAIL", div_bad["verdict"])
        self.assertEqual(1, div_bad["collision_count"])

        # Diverse concepts pass
        div_ok = check_creative_dna_diversity([
            {"creative_id": "c1", "creative_dna": _sample_dna("contrarian_data", "ad_waste")},
            {"creative_id": "c2", "creative_dna": {"audience_hook": "founder_story", "pain_angle": "team_hiring", "narrative_type": "story_arc", "visual_format": "talking_head_9x16", "cta_pattern": "wecom_qr"}},
        ])
        self.assertEqual("PASS", div_ok["verdict"])

    def test_layer3_funnel_diagnosis_and_hook_hold_baseline(self) -> None:
        # Short-video: Low Hook + High Hold -> REBUILD_FIRST_3S
        d_vid = diagnose_creative_funnel(
            self.store,
            platform="douyin",
            creative_id="v1",
            impressions=10000,
            views_3s=1500,   # 15% hook (<20%)
            thruplays=600,   # 40% hold (>=30%)
            clicks=120,
        )
        self.assertEqual("REBUILD_FIRST_3S", d_vid["recommended_action"])

        # Short-video: Early Hook Fatigue leading indicator
        d_fat = diagnose_creative_funnel(
            self.store,
            platform="meta",
            creative_id="v2",
            impressions=10000,
            views_3s=2100,   # 21% vs 32% baseline (-34%)
            thruplays=700,
            baseline_hook_rate=0.32,
        )
        self.assertEqual("EARLY_HOOK_FATIGUE", d_fat["bottleneck"])

        # WeChat: low delivery alone is recorded as unexplained, never as a confirmed topic throttle.
        dna_thr = _sample_dna("bigtech_critique", "org_efficiency")
        d_thr = diagnose_creative_funnel(
            self.store,
            platform="wechat_official",
            creative_id="wx_byte",
            creative_dna=dna_thr,
            spend_ratio=0.03,
            elapsed_hours=20.5,
            record_to_memory=True,
        )
        self.assertEqual("CHECK_UNDER_DELIVERY", d_thr["recommended_action"])
        self.assertEqual("UNPROVEN", d_thr["verdict"])

        # Xiaohongshu: Low save-to-like ratio
        d_xhs = diagnose_creative_funnel(
            self.store,
            platform="xiaohongshu",
            creative_id="xhs1",
            impressions=5000,
            clicks=250,
            likes=200,
            saves=40,  # 0.20 < 0.40
        )
        self.assertEqual("ADD_ACTIONABLE_UTILITY", d_xhs["recommended_action"])

        # creative_baseline.py Hook/Hold upgrade check
        cb = diagnose_creative_window(
            baseline_rows=[{"impressions": 10000, "reach": 8000, "views_3s": 3200, "thruplays": 1200, "clicks": 200}],
            candidate_rows=[{"impressions": 10000, "reach": 8000, "views_3s": 2000, "thruplays": 700, "clicks": 180}],
        )
        self.assertIn("early_hook_fatigue", [f["type"] for f in cb["findings"]])

    def test_layer4_account_calibration_step2_cli_mcp_and_console(self) -> None:
        # Record 2 wins for contrarian_data and 1 throttle for bigtech_critique
        for idx in (1, 2):
            record_creative_dna_outcome(
                self.store,
                creative_id="win_%d" % idx,
                creative_dna=_sample_dna("contrarian_data", "ad_waste"),
                outcome="win",
                verified_unit_cost_minor=6,
                spillover_multiplier=1.8,
            )
        record_creative_dna_outcome(
            self.store,
            creative_id="thr_1",
            creative_dna=_sample_dna("bigtech_critique", "org_efficiency"),
            outcome="throttled",
            throttle_note="20.5h 仅消耗 3%",
        )

        # Next review of bigtech_critique gets automatic throttle warning & negative calibration delta
        rev_thr = validate_and_store_creative_review(
            self.store,
            title="某大厂组织效率深度拆解复盘",
            body="完整深度正文内容用于验证历史卡量校准机制是否生效。" * 6,
            dimension_scores=_sample_wechat_dims(),
            creative_dna=_sample_dna("bigtech_critique", "org_efficiency"),
            cover_inspected=True,
        )
        self.assertTrue(rev_thr["calibration"]["calibrated"])
        self.assertLess(rev_thr["calibration"]["calibration_delta"], 0)
        self.assertTrue(any("卡量" in w["summary"] for w in rev_thr["calibration"]["historical_warnings"]))

        # Step 2 intake_gate seamlessly ingests attached multimodal review + runs DNA diversity check
        submit_pilot_step(self.store, step=1, payload={
            "goal": "G1_READ",
            "audience_mode": "explore",
            "total_budget_minor": 10000,
            "daily_cap_minor": 5000,
            "auto_suggest_unit_cost": True,
            "currency": "CNY",
        })
        s2 = submit_pilot_step(self.store, step=2, payload={
            "account_name": "测试深审号",
            "positioning": "聚焦AI原生商业实测复盘",
            "recent_articles": [{"reads": 1000, "shares": 60, "follows": 25}] * 5,
            "candidates": [
                {
                    "title": "AI投流实测复盘：先堵住这3个漏水口",
                    "content": "完整深度实测复盘正文，展示真实后台数据与对比步骤。" * 6,
                    "creative_review": {
                        "dimension_scores": _sample_wechat_dims(),
                        "creative_dna": _sample_dna("contrarian_data", "ad_waste"),
                        "cover_inspected": True,
                    },
                }
            ],
        })
        self.assertTrue(s2["check"]["passed"])
        cand0 = s2["pilot"]["steps"]["2"]["submission"]["scored_candidates"][0]
        self.assertEqual("REVIEWED", cand0["semantic_review_status"])
        self.assertEqual("multimodal_rubric_calibrated", cand0["score_basis"])

        # CLI & MCP & Web Console roundtrips (MCP stays strictly 10 task / 12 full)
        self.assertEqual(10, len(TASK_TOOL_NAMES))
        self.assertEqual(12, len(ALL_MCP_TOOLS))
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--workspace", str(self.ws), "creative", "leaderboard"])
        self.assertEqual(0, rc)
        lb = json.loads(buf.getvalue())
        self.assertGreater(lb["total_tags_tracked"], 0)

        mcp_resp = handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "adovo_next", "arguments": {"workspace": str(self.ws), "pilot_op": "creative_leaderboard"}}},
            profile="task",
        )
        assert mcp_resp is not None
        self.assertFalse(mcp_resp["result"]["isError"])

        app = AdovoConsoleApp(workspace=self.ws, preload_demo=False)
        rub = app.handle_api("/api/creative/rubric", {"platform": "short_video"})
        self.assertEqual("short_video", rub["rubric"]["platform"])
        self.assertIn("platform_playbook", rub)

    def test_cn_and_global_creative_playbooks_and_native_briefs(self) -> None:
        from adovo.pace.creative_playbooks import (
            get_creative_playbook,
            list_creative_playbooks,
            suggest_platform_rewrites,
        )
        from adovo.pace.decision_engine import build_creative_brief

        all_pb = list_creative_playbooks()
        self.assertEqual(11, all_pb["count"])
        self.assertEqual(5, list_creative_playbooks("CN")["count"])
        self.assertEqual(6, list_creative_playbooks("GLOBAL")["count"])
        self.assertTrue(len(all_pb["market_contrast"]["dimensions"]) >= 4)

        # CN vs GLOBAL distinct platform playbooks & alias resolution
        xhs = get_creative_playbook("xhs")
        self.assertEqual("xiaohongshu", xhs["platform"])
        self.assertEqual("CN", xhs["region"])
        self.assertIn("3:4", xhs["visual_spec"]["primary_ratio"])

        yt = get_creative_playbook("yt")
        self.assertEqual("youtube", yt["platform"])
        self.assertEqual("GLOBAL", yt["region"])
        self.assertIn("3元素", yt["good_image_patterns"][0]["name"])

        meta_rw = suggest_platform_rewrites("meta", topic="ad waste")
        self.assertEqual("GLOBAL", meta_rw["region"])
        self.assertTrue(any("Ugly Ad" in p["name"] for p in meta_rw["recommended_visual_patterns"]))

        # build_creative_brief now pulls platform-native visual & copy patterns
        brief = build_creative_brief(
            self.store,
            arm_id="arm_meta_1",
            article_title="Shopify checkout UTM loss",
            target_audience="DTC founders",
            reason="CTR drop",
            goal_label="Sales",
            platform="meta",
        )
        self.assertEqual("meta", brief["platform"])
        self.assertEqual("GLOBAL", brief["region"])
        self.assertTrue(len(brief["recommended_visual_patterns"]) >= 1)

        # Rubric automatically embeds the exact market playbook
        rub_ig = build_review_rubric("instagram")
        self.assertEqual("instagram", rub_ig["platform_playbook"]["platform"])
        self.assertEqual("GLOBAL", rub_ig["platform_playbook"]["region"])

        # CLI & MCP playbook access (MCP stays 10/12)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--workspace", str(self.ws), "creative", "playbook", "--region", "GLOBAL"])
        self.assertEqual(0, rc)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(6, parsed["count"])

        mcp_pb = handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "adovo_next", "arguments": {"workspace": str(self.ws), "pilot_op": "creative_playbook", "payload": {"platform": "wechat_official"}}}},
            profile="task",
        )
        assert mcp_pb is not None
        self.assertFalse(mcp_pb["result"]["isError"])

    def test_editorial_craft_gate_copy_svg_and_cover_standards(self) -> None:
        from adovo.pace.creative_playbooks import get_creative_playbook
        from adovo.pace.editorial_craft_gate import scan_editorial_craft_preflight

        # 1. Playbook & rubric encode 37/63 cover, 0.5s illustration, minimalist chart & clean copy rules
        wx_pb = get_creative_playbook("wechat_official")
        self.assertIn("37%", wx_pb["visual_spec"]["cover_composition_ratio"])
        self.assertIn("0.5 秒", wx_pb["visual_spec"]["illustration_readability_rule"])
        self.assertIn("<=80 字", wx_pb["visual_spec"]["inline_chart_rule"])
        self.assertIn("公众号名：《篇名》", wx_pb["good_copy_patterns"]["attribution_and_cleanliness_rule"])
        img_ids = {p["id"] for p in wx_pb["good_image_patterns"]}
        self.assertIn("wx_img_37_63_editorial", img_ids)
        self.assertIn("wx_img_minimal_chart", img_ids)

        rub = build_review_rubric("wechat_official")
        self.assertEqual(5, len(rub["rubric"]["dimensions"]))
        self.assertEqual(100, sum(d["weight"] for d in rub["rubric"]["dimensions"]))
        joined_rules = "\n".join(rub["strict_rules"])
        self.assertIn("37/63", joined_rules)
        self.assertIn("<=80", joined_rules)
        self.assertIn("公众号名：《篇名》", joined_rules)

        # 2. Bad reader copy triggers all 7 deterministic copy-craft warnings
        bad_body = (
            "团队落地 AI 一直卡在最后一公里，这本来就是两本账[1]。"
            "算力如今便宜得像自来水，犯不着在流程上反复折腾。"
            "（仅用于说明机制，不代表具体行业实测数据）\n\n"
            "✦ 金句高亮 · 真正的分水岭\n"
            "图注：工程师在工位核对交付（定制水彩插画）\n\n"
            "最后留个问题：你们团队现在卡在哪一步？\n\n"
            "本文启发来源：公众号「某号」：《某文》（本文开篇关于组织重构的视角均受其启发与引用）。\n\n"
            "参考来源与数据说明\n1. 某行业白皮书 2026"
        )
        bad_hits = {h["id"] for h in scan_editorial_craft_preflight(title="普通团队的 AI 落地复盘", body=bad_body)}
        for expected_id in (
            "HP-CITE-INLINE",
            "HP-TRAILING-REF",
            "HP-VERBOSE-CREDIT",
            "HP-DISCLAIMER-PAREN",
            "HP-LEDGER-CLICHE",
            "HP-MECHANICAL-CTA",
            "HP-JARRING-CALLOUT",
        ):
            self.assertIn(expected_id, bad_hits)

        # 3. Clean upgraded article + concise WeChat credit + literal financial wording passes with 0 hits
        clean_body = (
            "过去三个月我们核对了十二份真实的财务账单和项目复盘记录，发现真正拖慢进度的不是模型能力，而是交接边界含糊。\n"
            "当我们把需求拆成可当场验收的三张清单后，返工次数下降了一大半，团队也终于敢把重复流程交给工具去跑。\n\n"
            "本文写作参考与启发来源：\n"
            "- 公众号「某深度观察」：《真实业务拆解样本》"
        )
        clean_html = (
            "<p>真正拖慢进度的不是模型能力，而是<strong>交接边界含糊</strong>。</p>"
            '<svg viewBox="0 0 760 220">'
            '<text x="30" y="40">返工对比</text>'
            '<text x="30" y="90">旧流程 4.2次</text>'
            '<text x="30" y="140">新流程 1.1次</text>'
            "</svg>"
        )
        good_cover_svg = (
            '<svg viewBox="0 0 900 383" width="900" height="383">'
            '<defs><clipPath id="c"><rect x="312" y="0" width="588" height="383"/></clipPath></defs>'
            '<image x="312" y="0" width="588" height="383" clip-path="url(#c)"/>'
            '<text x="44" y="160" font-size="50">边界不清</text>'
            '<text x="44" y="226" font-size="50">再快也返工</text>'
            "</svg>"
        )
        clean_pf = run_creative_hard_preflight(
            title="三个月复盘后才看懂：拖慢团队的不是工具，而是交接边界",
            body=clean_body,
            platform="wechat_official",
            cover_inspected=True,
            cover_width=900,
            cover_height=383,
            html_body=clean_html,
            cover_svg=good_cover_svg,
        )
        self.assertEqual("PASS", clean_pf["verdict"], clean_pf["checks"])
        self.assertEqual([], clean_pf["checks"])

        # 4. Dense PPT-like inline SVG & crushed left-whitespace cover SVG are caught deterministically
        ppt_svg_html = (
            '<svg viewBox="0 0 760 420">'
            + "".join('<text x="20" y="%d">这是一段密密麻麻像PPT总结表一样的说明文字条目%d</text>' % (20 + i * 20, i) for i in range(12))
            + '<text x="20" y="390">注：以上数字仅用于说明机制，非实测数据</text>'
            + "</svg>"
        )
        crushed_cover_svg = (
            '<svg viewBox="0 0 900 383" width="900" height="383">'
            '<defs><clipPath id="c"><rect x="418" y="0" width="482" height="383"/></clipPath></defs>'
            '<image x="418" y="0" width="482" height="383" clip-path="url(#c)"/>'
            '<text x="40" y="60" font-size="14">专栏眉标 · 第12期</text>'
            '<text x="40" y="170" font-size="44">标题第一行</text>'
            '<text x="40" y="225" font-size="44">标题第二行</text>'
            "</svg>"
        )
        scored = score_wechat_article({
            "title": "三个月复盘后才看懂：拖慢团队的不是工具，而是交接边界",
            "content": clean_body,
            "cover_desc": "暖纸底配图",
            "html_body": ppt_svg_html,
            "cover_svg": crushed_cover_svg,
        })
        finding_ids = {f["id"] for f in scored["findings"]}
        self.assertIn("HP-SVG-PPT-DENSE", finding_ids)
        self.assertIn("HP-COVER-PROPORTION", finding_ids)
        self.assertIn("HP-COVER-CLUTTER", finding_ids)
        self.assertEqual("PASS_WITH_GAP", scored["hard_preflight_verdict"])


if __name__ == "__main__":
    unittest.main()
