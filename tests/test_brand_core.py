"""Unit tests for personal-brand positioning, viewpoints, and relationship ledgers."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from adovo.pace.brand_positioning import (
    SCHEMA_BRAND_AUTHOR_CONFIRMATION,
    SCHEMA_BRAND_POSITIONING,
    confirm_brand_positioning,
    enroll_author_key_in_registry,
    generate_author_keypair,
    get_brand_positioning,
    positioning_content_hash,
    positioning_confirmation_payload,
    propose_brand_positioning,
    sign_positioning_confirmation,
    verify_positioning_confirmation,
)
from adovo.pace.brand_relationships import (
    SCHEMA_BRAND_READER_IMPORT,
    SCHEMA_BRAND_RELATIONSHIP_LEDGER,
    SCHEMA_BRAND_RELATIONSHIP_SUMMARY,
    import_reader_feedback_rows,
    list_reader_profiles,
    list_relationship_candidates,
    record_reader_event,
    summarize_relationships,
)
from adovo.pace.brand_viewpoints import (
    SCHEMA_BRAND_CONTINUITY_CHECK,
    SCHEMA_BRAND_VIEWPOINT_LEDGER,
    add_viewpoint_evidence,
    check_viewpoint_continuity,
    list_core_viewpoints,
    load_viewpoint_ledger,
    upsert_core_viewpoint,
)
from adovo.store import PaceStore


def _decisions():
    return [
        {"decision_id": "dec_01", "judgment": "先把一个真实问题做透，再扩品类"},
        {"decision_id": "dec_02", "summary": "宁可少接客户也不写没验证过的承诺"},
    ]


def _themes():
    return [
        {
            "name": "证据优先",
            "viewpoint_statements": ["判断要有证据，不靠爆款话术"],
            "source_decision_ids": ["dec_01"],
        },
        {
            "theme_name": "承诺边界",
            "claims": ["没跑通的流程不写成承诺"],
        },
    ]


class BrandPositioningTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        base = Path(self._td.name)
        self.store = PaceStore(base / "store")
        self.keys_path = str(base / "authority" / "author_keys.json")
        self.keypair = generate_author_keypair()
        enroll_author_key_in_registry(
            "roy_tong", self.keypair["public_key_hex"], author_keys_path=self.keys_path
        )

    def tearDown(self):
        self._td.cleanup()

    def _propose(self, **kwargs):
        params = dict(
            account_id="acct-a",
            core_line="帮独立开发者用可核验证据卖软件",
            audience="独立开发者",
            themes=_themes(),
            decisions=_decisions(),
            products=["audit-skill"],
            alignment_ref="doc://mindset-steel/1",
        )
        params.update(kwargs)
        return propose_brand_positioning(self.store, **params)

    def _sign(self, doc, **kwargs):
        params = dict(author_id="roy_tong", private_seed_hex=self.keypair["private_seed_hex"])
        params.update(kwargs)
        return sign_positioning_confirmation(doc, **params)

    def _read_events(self):
        if not self.store.events_file.is_file():
            return []
        return [
            json.loads(line)
            for line in self.store.events_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_rejects_invalid_inputs_and_popular_post_inference(self):
        with self.assertRaises(ValueError):
            propose_brand_positioning(self.store, themes=_themes(), decisions=[])
        with self.assertRaises(ValueError):
            propose_brand_positioning(self.store, themes=[], decisions=_decisions())
        with self.assertRaises(ValueError):
            propose_brand_positioning(
                self.store,
                themes=_themes(),
                decisions=_decisions(),
                inferred_from_popular_posts=True,
            )
        bad_themes = [{"name": "bad", "viewpoint_statements": ["x"], "source_decision_ids": ["nope"]}]
        with self.assertRaises(ValueError):
            propose_brand_positioning(self.store, themes=bad_themes, decisions=_decisions())
        with self.assertRaises(ValueError):
            propose_brand_positioning(
                self.store,
                themes=_themes(),
                decisions=[{"decision_id": "", "judgment": "j"}],
            )

    def test_propose_and_confirm_lifecycle_with_real_ed25519(self):
        self.assertIsNone(get_brand_positioning(self.store, account_id="acct-a"))
        doc = self._propose()
        self.assertEqual(doc["schema"], SCHEMA_BRAND_POSITIONING)
        self.assertEqual(doc["status"], "PROPOSED_UNCONFIRMED")
        self.assertTrue(doc["author_confirmation_required"])
        self.assertIsNone(doc["confirmed_at"])
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["alignment_ref"], "doc://mindset-steel/1")
        self.assertEqual(doc["themes"][0]["theme_id"], "theme_01")
        self.assertEqual(doc["themes"][1]["source_decision_ids"], ["dec_01", "dec_02"])
        self.assertEqual(doc["decision_evidence"][1]["judgment"], "宁可少接客户也不写没验证过的承诺")
        self.assertEqual(doc["decision_evidence"][1]["summary"], "宁可少接客户也不写没验证过的承诺")

        active = get_brand_positioning(self.store, account_id="acct-a")
        self.assertEqual(active["positioning_id"], doc["positioning_id"])

        receipt = self._sign(doc)
        self.assertEqual(receipt["schema"], SCHEMA_BRAND_AUTHOR_CONFIRMATION)
        confirmed = confirm_brand_positioning(
            self.store,
            account_id="acct-a",
            confirmed_by="roy_tong",
            confirmation_receipt=receipt,
            author_keys_path=self.keys_path,
        )
        self.assertEqual(confirmed["status"], "CONFIRMED")
        self.assertFalse(confirmed["author_confirmation_required"])
        self.assertEqual(confirmed["version"], 2)
        self.assertEqual(confirmed["confirmed_by"], "roy_tong")
        self.assertEqual(confirmed["author_key_fingerprint"], self.keypair["public_key_hex"][:16])
        self.assertEqual(confirmed["positioning_id"], doc["positioning_id"])
        self.assertIsNotNone(confirmed["confirmed_at"])
        self.assertEqual(confirmed["confirmation_receipt"]["signature_hex"], receipt["signature_hex"])

        reloaded = get_brand_positioning(self.store, account_id="acct-a")
        self.assertEqual(reloaded["status"], "CONFIRMED")
        self.assertEqual(reloaded["confirmed_by"], "roy_tong")
        stored_decision = self.store.load_artifact("decisions", doc["positioning_id"])
        self.assertEqual(stored_decision["status"], "CONFIRMED")

        events = self._read_events()
        confirm_events = [e for e in events if e["event_type"] == "brand.positioning_confirmed"]
        self.assertEqual(len(confirm_events), 1)
        self.assertEqual(confirm_events[0]["payload"]["author_id"], "roy_tong")
        self.assertEqual(confirm_events[0]["payload"]["key_fingerprint"], self.keypair["public_key_hex"][:16])
        all_text = json.dumps(confirmed, ensure_ascii=False) + json.dumps(events, ensure_ascii=False)
        self.assertNotIn(self.keypair["private_seed_hex"], all_text)

    def test_confirm_with_pre_signed_edits_and_empty_confirmed_by(self):
        doc = self._propose()
        candidate = dict(doc, core_line="用可复算证据帮开发者做付费获客", version=2)
        receipt = self._sign(candidate)
        confirmed = confirm_brand_positioning(
            self.store,
            account_id="acct-a",
            confirmed_by="",
            edits={"core_line": "用可复算证据帮开发者做付费获客"},
            confirmation_receipt=receipt,
            author_keys_path=self.keys_path,
        )
        self.assertEqual(confirmed["status"], "CONFIRMED")
        self.assertEqual(confirmed["confirmed_by"], "roy_tong")
        self.assertEqual(confirmed["core_line"], "用可复算证据帮开发者做付费获客")
        self.assertEqual(confirmed["positioning_id"], doc["positioning_id"])

        with self.assertRaises(ValueError):
            confirm_brand_positioning(
                self.store,
                account_id="acct-missing",
                confirmation_receipt=receipt,
                author_keys_path=self.keys_path,
            )
        with self.assertRaises(ValueError):
            confirm_brand_positioning(
                self.store,
                account_id="acct-a",
                confirmation_receipt=receipt,
                author_keys_path=self.keys_path,
                edits={"themes": [{"name": "bad", "claims": ["x"], "source_decision_ids": ["ghost"]}]},
            )

    def test_negative_confirmations_leave_positioning_unchanged(self):
        with mock.patch.dict(os.environ, {"ADOVO_BRAND_AUTHOR_KEYS": ""}):
            self._run_negative_confirmation_cases()

    def _assert_confirm_denied(self, **kwargs):
        params = dict(
            store=self.store, account_id="acct-a", confirmed_by="roy_tong", author_keys_path=self.keys_path
        )
        params.update(kwargs)
        with self.assertRaises(PermissionError):
            confirm_brand_positioning(**params)

    def _run_negative_confirmation_cases(self):
        doc = self._propose()
        receipt = self._sign(doc)

        self._assert_confirm_denied(confirmed_by="roy_tong", confirmation_receipt=None)
        self._assert_confirm_denied(confirmed_by="", confirmation_receipt=None)
        self._assert_confirm_denied(confirmed_by="other_person", confirmation_receipt=receipt)

        attacker = generate_author_keypair()
        forged = self._sign(doc, private_seed_hex=attacker["private_seed_hex"])
        self._assert_confirm_denied(confirmation_receipt=forged)

        other_kp = generate_author_keypair()
        enroll_author_key_in_registry("mallory", other_kp["public_key_hex"], author_keys_path=self.keys_path)
        mallory_receipt = self._sign(doc, author_id="mallory", private_seed_hex=other_kp["private_seed_hex"])
        self._assert_confirm_denied(confirmation_receipt=mallory_receipt)
        self._assert_confirm_denied(confirmation_receipt=dict(mallory_receipt, author_id="roy_tong"))

        unenrolled_kp = generate_author_keypair()
        unenrolled = self._sign(doc, author_id="nobody", private_seed_hex=unenrolled_kp["private_seed_hex"])
        self._assert_confirm_denied(confirmed_by="nobody", confirmation_receipt=unenrolled)
        self._assert_confirm_denied(confirmation_receipt=receipt, author_keys_path="")
        self._assert_confirm_denied(
            confirmation_receipt=receipt, author_keys_path=str(Path(self._td.name) / "nope.json")
        )

        for edits in (
            {"core_line": "改成另一句话"},
            {"themes": [{"name": "新主题", "claims": ["新主张"]}]},
            {"audience": "完全不同的受众"},
            {"products": ["另一个产品"]},
        ):
            self._assert_confirm_denied(confirmation_receipt=receipt, edits=edits)

        for exp in ("2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00"):
            self._assert_confirm_denied(confirmation_receipt=self._sign(doc, expires_at=exp))

        bad_schema = dict(receipt, schema="adovo.brand-positioning/1")
        with self.assertRaises(PermissionError):
            verify_positioning_confirmation(doc, bad_schema, author_keys_path=self.keys_path)
        with self.assertRaises(PermissionError):
            verify_positioning_confirmation(doc, None, author_keys_path=self.keys_path)
        bad_sig = dict(receipt, signature_hex="zz" * 64)
        with self.assertRaises(PermissionError):
            verify_positioning_confirmation(doc, bad_sig, author_keys_path=self.keys_path)

        active = get_brand_positioning(self.store, account_id="acct-a")
        self.assertEqual(active["status"], "PROPOSED_UNCONFIRMED")
        self.assertIsNone(active["confirmed_by"])

        verified = verify_positioning_confirmation(doc, receipt, author_keys_path=self.keys_path)
        self.assertTrue(verified["verified"])
        self.assertEqual(verified["author_id"], "roy_tong")
        future = self._sign(doc, expires_at="2999-01-01T00:00:00Z")
        self.assertTrue(verify_positioning_confirmation(doc, future, author_keys_path=self.keys_path)["verified"])

    def test_content_hash_and_registry_rules_and_env_fallback(self):
        doc = self._propose()
        base_hash = positioning_content_hash(doc)
        for non_content in ("version", "updated_at", "status"):
            changed = dict(doc, **{non_content: 999 if non_content == "version" else "changed"})
            self.assertEqual(positioning_content_hash(changed), base_hash)
        self.assertEqual(
            positioning_content_hash(dict(doc, decision_evidence=list(reversed(doc["decision_evidence"])))),
            base_hash,
        )
        changed_themes = [dict(t) for t in doc["themes"]]
        changed_themes[0]["viewpoint_statements"] = ["另一条观点"]
        self.assertNotEqual(positioning_content_hash(dict(doc, themes=changed_themes)), base_hash)
        self.assertNotEqual(positioning_content_hash(dict(doc, audience="其他人群")), base_hash)
        payload = positioning_confirmation_payload(doc)
        self.assertEqual(payload["decision_ids"], ["dec_01", "dec_02"])
        self.assertEqual(payload["positioning_id"], doc["positioning_id"])

        with self.assertRaises(PermissionError):
            enroll_author_key_in_registry("roy_tong", generate_author_keypair()["public_key_hex"], author_keys_path=self.keys_path)
        entry = enroll_author_key_in_registry("roy_tong", self.keypair["public_key_hex"], author_keys_path=self.keys_path)
        self.assertEqual(entry["status"], "active")
        other_pub = generate_author_keypair()["public_key_hex"]
        enroll_author_key_in_registry("alice", other_pub, author_keys_path=self.keys_path)
        registry = json.loads(Path(self.keys_path).read_text(encoding="utf-8"))
        self.assertEqual(set(registry["authors"]), {"roy_tong", "alice"})
        with self.assertRaises(ValueError):
            enroll_author_key_in_registry("bad", "abcd", author_keys_path=self.keys_path)
        with self.assertRaises(ValueError):
            enroll_author_key_in_registry("", self.keypair["public_key_hex"], author_keys_path=self.keys_path)
        with self.assertRaises(ValueError):
            sign_positioning_confirmation(doc, author_id="roy_tong", private_seed_hex="bad")

        receipt = self._sign(doc)
        with mock.patch.dict(os.environ, {"ADOVO_BRAND_AUTHOR_KEYS": self.keys_path}):
            confirmed = confirm_brand_positioning(self.store, account_id="acct-a", confirmed_by="roy_tong", confirmation_receipt=receipt)
            self.assertEqual(confirmed["status"], "CONFIRMED")
            self.assertEqual(confirmed["confirmed_by"], "roy_tong")

    def test_revoked_or_inactive_author_rejected(self):
        doc = self._propose()
        receipt = self._sign(doc)
        registry = json.loads(Path(self.keys_path).read_text(encoding="utf-8"))
        registry["authors"]["roy_tong"]["status"] = "revoked"
        Path(self.keys_path).write_text(json.dumps(registry), encoding="utf-8")
        with self.assertRaises(PermissionError):
            verify_positioning_confirmation(doc, receipt, author_keys_path=self.keys_path)


class BrandViewpointsTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.store = PaceStore(Path(self._td.name))

    def tearDown(self):
        self._td.cleanup()

    def test_cap_archive_and_statement_dedup(self):
        ledger = load_viewpoint_ledger(self.store)
        self.assertEqual(ledger["schema"], SCHEMA_BRAND_VIEWPOINT_LEDGER)
        self.assertEqual(ledger["viewpoints"], {})

        for i in range(10):
            ledger = upsert_core_viewpoint(self.store, statement="核心观点 %02d" % i, theme="t")
        self.assertEqual(len(list_core_viewpoints(self.store)), 10)

        with self.assertRaises(ValueError):
            upsert_core_viewpoint(self.store, statement="第 11 条核心观点")

        ledger = upsert_core_viewpoint(self.store, statement="  核心观点   00 ")
        self.assertEqual(len(list_core_viewpoints(self.store)), 10)

        first_vp = list_core_viewpoints(self.store)[0]
        upsert_core_viewpoint(
            self.store,
            statement=first_vp["statement"],
            viewpoint_id=first_vp["viewpoint_id"],
            status="archived",
        )
        self.assertEqual(len(list_core_viewpoints(self.store)), 9)
        self.assertEqual(len(list_core_viewpoints(self.store, include_archived=True)), 10)

        ledger = upsert_core_viewpoint(self.store, statement="第 11 条核心观点")
        self.assertEqual(len(list_core_viewpoints(self.store)), 10)
        self.assertEqual(ledger["schema"], SCHEMA_BRAND_VIEWPOINT_LEDGER)

        with self.assertRaises(ValueError):
            upsert_core_viewpoint(self.store, statement="   ")
        with self.assertRaises(ValueError):
            upsert_core_viewpoint(self.store, statement="ok", status="bogus")

    def test_evidence_dedup_and_verified_flag(self):
        ledger = upsert_core_viewpoint(self.store, statement="交付要看证据")
        vp_id = next(iter(ledger["viewpoints"]))
        ledger = add_viewpoint_evidence(
            self.store, viewpoint_id=vp_id, kind="example", summary="客户 A 复跑三次通过", canonical_case_id="case-1"
        )
        ev = ledger["viewpoints"][vp_id]["evidence"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["kind"], "case")
        self.assertFalse(ev[0]["verified"])

        ledger = add_viewpoint_evidence(
            self.store, viewpoint_id=vp_id, kind="case", summary="  客户 A 复跑三次通过 ", verified=True, channel="x"
        )
        ev = ledger["viewpoints"][vp_id]["evidence"]
        self.assertEqual(len(ev), 1)
        self.assertTrue(ev[0]["verified"])
        self.assertEqual(ev[0]["channel"], "x")
        ev_id = ev[0]["evidence_id"]

        ledger = add_viewpoint_evidence(
            self.store, viewpoint_id=vp_id, kind="example", summary="同一案例另一段摘要", canonical_case_id="case-1"
        )
        self.assertEqual(len(ledger["viewpoints"][vp_id]["evidence"]), 1)

        ledger = add_viewpoint_evidence(
            self.store, viewpoint_id=vp_id, kind="boundary", summary="边界：不适合无数据团队", evidence_id=ev_id
        )
        self.assertEqual(len(ledger["viewpoints"][vp_id]["evidence"]), 1)

        with self.assertRaises(ValueError):
            add_viewpoint_evidence(self.store, viewpoint_id="missing", kind="case", summary="x")
        with self.assertRaises(ValueError):
            add_viewpoint_evidence(self.store, viewpoint_id=vp_id, kind="unknown", summary="x")
        with self.assertRaises(ValueError):
            add_viewpoint_evidence(self.store, viewpoint_id=vp_id, kind="case", summary="  ")

    def test_continuity_check_branches(self):
        ledger = upsert_core_viewpoint(self.store, statement="独立开发者要靠可核验证据获客")
        vp_id = next(iter(ledger["viewpoints"]))
        ledger = add_viewpoint_evidence(
            self.store, viewpoint_id=vp_id, kind="case", summary="已收录案例", canonical_case_id="cc-100"
        )
        known_evd_id = ledger["viewpoints"][vp_id]["evidence"][0]["evidence_id"]

        res_new = check_viewpoint_continuity(
            self.store, viewpoint_id=vp_id, candidate_summary="新增 5 个独立开发者访谈证据"
        )
        self.assertEqual(res_new["schema"], SCHEMA_BRAND_CONTINUITY_CHECK)
        self.assertEqual(res_new["continuation_type"], "NEW_EVIDENCE_CONTINUATION")
        self.assertEqual(res_new["verdict"], "PASS")
        self.assertTrue(res_new["is_new_independent_case"])
        self.assertTrue(res_new["new_reason_to_read"])

        res_cross = check_viewpoint_continuity(
            self.store,
            viewpoint_id=vp_id,
            draft_text="换个平台重写的文案",
            canonical_case_id="cc-100",
            channel="xiaohongshu",
            candidate_evidence_ids=[known_evd_id],
        )
        self.assertEqual(res_cross["continuation_type"], "CROSS_PLATFORM_ADAPTATION")
        self.assertFalse(res_cross["is_new_independent_case"])
        self.assertEqual(res_cross["verdict"], "PASS_WITH_GAP")

        res_rewrite = check_viewpoint_continuity(
            self.store, viewpoint_id=vp_id, draft_text="只改了措辞的另一版文案"
        )
        self.assertEqual(res_rewrite["continuation_type"], "REWRITE_ONLY")
        self.assertFalse(res_rewrite["is_new_independent_case"])
        self.assertEqual(res_rewrite["verdict"], "PASS_WITH_GAP")

        res_drift = check_viewpoint_continuity(
            self.store,
            viewpoint_id=vp_id,
            claim_statement="完全不相关的新主张：投流预算越高越好",
        )
        self.assertFalse(res_drift["recognizable_claim"])
        self.assertEqual(res_drift["continuation_type"], "REWRITE_ONLY")

        with self.assertRaises(ValueError):
            check_viewpoint_continuity(self.store, viewpoint_id="missing")


class BrandRelationshipsTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.store = PaceStore(Path(self._td.name))

    def tearDown(self):
        self._td.cleanup()

    def test_low_signal_ignored_and_duplicates_deduped(self):
        ledger = record_reader_event(self.store, reader_id="u1", channel="x", event_type="like", occurred_on="2026-12-01")
        self.assertEqual(ledger["schema"], SCHEMA_BRAND_RELATIONSHIP_LEDGER)
        self.assertEqual(ledger["readers"], {})
        self.assertEqual(ledger["events"], [])

        ledger = record_reader_event(
            self.store, reader_id="u1", channel="x", event_type="self_reply", occurred_on="2026-12-01", event_id="self-1"
        )
        ledger = record_reader_event(
            self.store, reader_id="u1", channel="x", event_type="self_reply", occurred_on="2026-12-01", event_id="self-1"
        )
        self.assertEqual(ledger["ignored_low_signal_events"], 2)
        self.assertEqual(ledger["deduplicated_events"], 1)

        ledger = record_reader_event(
            self.store, reader_id="u1", channel="x", event_type="specific_question",
            occurred_on="2026-12-02", work_id="w1", summary="第二步怎么算？", event_id="evt-1",
        )
        ledger = record_reader_event(
            self.store, reader_id="u1", channel="x", event_type="specific_question",
            occurred_on="2026-12-02", work_id="w1", summary="第二步怎么算？", event_id="evt-1",
        )
        ledger = record_reader_event(
            self.store, reader_id="u1", channel="x", event_type="specific_question",
            occurred_on="2026-12-03", work_id="w2", summary=" 第三步怎么验？ ",
        )
        ledger = record_reader_event(
            self.store, reader_id="u1", channel="x", event_type="specific_question",
            occurred_on="2026-12-03", work_id="w2", summary="第三步怎么验？",
        )
        self.assertEqual(len(ledger["events"]), 2)
        self.assertEqual(ledger["deduplicated_events"], 3)
        summary = summarize_relationships(self.store)
        self.assertEqual(summary["deduplicated_events"], 3)
        self.assertEqual(summary["ignored_low_signal_events"], 2)

    def test_repeat_reader_rules_and_verification_records(self):
        for date_str, work, summary in (
            ("2026-12-01", "w1", "第一篇的具体问题"),
            ("2026-12-03", "w2", "第二篇的具体问题"),
        ):
            record_reader_event(
                self.store, reader_id="reader-a", channel="wechat", event_type="specific_question",
                occurred_on=date_str, work_id=work, summary=summary, viewpoint_id="vp-1",
            )
        summary = summarize_relationships(self.store)
        self.assertEqual(summary["schema"], SCHEMA_BRAND_RELATIONSHIP_SUMMARY)
        self.assertEqual(summary["unique_readers"], 1)
        self.assertEqual(summary["repeat_readers"], 1)
        self.assertEqual(summary["specific_question_readers"], 1)
        prof = list_reader_profiles(self.store)[0]
        self.assertTrue(prof["is_repeat_reader"])
        self.assertEqual(prof["first_specific_question"], "第一篇的具体问题")
        self.assertEqual(prof["open_question"], "第二篇的具体问题")

        record_reader_event(
            self.store, reader_id="reader-b", channel="wechat", event_type="paraphrase",
            occurred_on="2026-12-03", work_id="w1", summary="我把文章总结成了自己的话",
        )
        profiles = {p["reader_id"]: p for p in list_reader_profiles(self.store)}
        self.assertFalse(profiles["reader-b"]["is_repeat_reader"])

        record_reader_event(
            self.store, reader_id="reader-c", channel="x", event_type="verification",
            occurred_on="2026-12-04", work_id="w3", summary="按表格重跑通过", evidence_ref="receipt://r/1",
        )
        profiles = {p["reader_id"]: p for p in list_reader_profiles(self.store)}
        self.assertTrue(profiles["reader-c"]["is_repeat_reader"])
        self.assertEqual(len(profiles["reader-c"]["verification_records"]), 1)
        self.assertEqual(profiles["reader-c"]["verification_records"][0]["evidence_ref"], "receipt://r/1")

        filtered = list_reader_profiles(self.store, viewpoint_id="vp-1", work_ids=["w3"])
        self.assertEqual(len(filtered), 2)

        summary = summarize_relationships(self.store)
        self.assertEqual(summary["unique_readers"], 3)
        self.assertEqual(summary["verification_count"], 1)
        self.assertEqual(summary["recall_check"]["can_paraphrase"], 1)
        self.assertEqual(summary["recall_check"]["has_usage_record"], 1)
        self.assertEqual(summary["recall_check"]["verified_usage_readers"], 1)
        self.assertEqual(summary["recall_check"]["second_use_readers"], 0)
        self.assertEqual(summary["recall_check"]["valid_respondent_count"], 3)

    def test_cross_platform_identity_requires_explicit_confirmation(self):
        record_reader_event(
            self.store, reader_id="id-wechat", channel="wechat", event_type="specific_question",
            occurred_on="2026-12-01", work_id="w1", summary="问题甲",
            cross_platform_confirmed=False, canonical_person_key="same-human",
        )
        record_reader_event(
            self.store, reader_id="id-x", channel="x", event_type="counterexample",
            occurred_on="2026-12-02", work_id="w2", summary="反例乙",
            cross_platform_confirmed=False, canonical_person_key="same-human",
        )
        self.assertEqual(summarize_relationships(self.store)["unique_readers"], 2)

        record_reader_event(
            self.store, reader_id="id-x", channel="x", event_type="verification",
            occurred_on="2026-12-05", work_id="w1", summary="回来核验", evidence_ref="ref-9",
            cross_platform_confirmed=True, canonical_person_key="person-confirmed-1",
        )
        record_reader_event(
            self.store, reader_id="id-wechat", channel="wechat", event_type="specific_question",
            occurred_on="2026-12-06", work_id="w2", summary="确认同一人的另一个问题",
            cross_platform_confirmed=True, canonical_person_key="person-confirmed-1",
        )
        merged = [p for p in list_reader_profiles(self.store) if p["person_key"] == "person-confirmed-1"]
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(merged[0]["linked_identities"]), 2)
        self.assertEqual(set(merged[0]["channels"]), {"wechat", "x"})

    def test_relationship_candidates_shape_and_asks(self):
        record_reader_event(
            self.store, reader_id="anon-1", channel="x", event_type="specific_question",
            occurred_on="2026-12-01", work_id="w1", summary="第三步样本量不够怎么办", viewpoint_id="vp-9",
        )
        record_reader_event(
            self.store, reader_id="anon-2", channel="x", event_type="verification",
            occurred_on="2026-12-02", work_id="w2", summary="跑了一遍", evidence_ref="ref-2", viewpoint_id="vp-9",
        )
        record_reader_event(
            self.store, reader_id="anon-3", channel="x", event_type="counterexample",
            occurred_on="2026-12-03", work_id="w3", summary="某行业不成立",
        )
        candidates = list_relationship_candidates(self.store, viewpoint_id="vp-9", limit=2)
        self.assertIsInstance(candidates, list)
        self.assertEqual(len(candidates), 2)
        self.assertTrue(candidates[0]["matched_viewpoint"])
        expected_keys = {
            "reader_id", "channel", "is_repeat_reader", "open_question",
            "last_feedback_summary", "signal_types", "interaction_dates",
            "why_candidate", "suggested_ask", "matched_viewpoint",
        }
        for item in candidates:
            self.assertEqual(set(item), expected_keys)
            self.assertTrue(item["reader_id"].startswith("anon-"))
            self.assertTrue(item["suggested_ask"])
            self.assertTrue(item["why_candidate"])
        by_id = {c["reader_id"]: c for c in list_relationship_candidates(self.store, limit=5)}
        self.assertIn("第三步样本量不够怎么办", by_id["anon-1"]["suggested_ask"])
        self.assertIn("再跑一遍", by_id["anon-2"]["suggested_ask"])

        self.assertIsInstance(list_reader_profiles(self.store, work_ids=["nope"]), list)
        self.assertEqual(list_relationship_candidates(self.store, limit=0), [])

    def test_asset_ref_cross_work_usage_and_verified_counts(self):
        record_reader_event(
            self.store, reader_id="u-cross", channel="wechat", event_type="specific_question",
            occurred_on="2026-12-20", work_id="wA", asset_ref="checklist-v1", summary="清单第一步怎么用",
        )
        ledger = record_reader_event(
            self.store, reader_id="u-cross", channel="wechat", event_type="verification",
            occurred_on="2026-12-23", work_id="wB", asset_ref="checklist-v1",
            evidence_ref="repo://repro/1", summary="按清单在B项目复跑通过",
        )
        self.assertTrue(all("asset_ref" in e and "dedup_key" in e for e in ledger["events"]))
        links = ledger["cross_work_usage_links"]
        self.assertEqual(len(links), 1)
        link = links[0]
        self.assertEqual(link["source_work_id"], "wA")
        self.assertEqual(link["usage_work_id"], "wB")
        self.assertEqual(link["source_date"], "2026-12-20")
        self.assertEqual(link["usage_date"], "2026-12-23")
        self.assertEqual(link["days_between"], 3)
        self.assertEqual(link["asset_ref"], "checklist-v1")
        self.assertEqual(link["outcome_type"], "verification")

        prof = list_reader_profiles(self.store)[0]
        self.assertEqual(prof["verified_usage_count"], 1)
        self.assertEqual(prof["cross_work_usage_count"], 1)

        summary = summarize_relationships(self.store)
        self.assertEqual(summary["cross_work_usage_count"], 1)
        self.assertEqual(len(summary["cross_work_usage_links"]), 1)
        self.assertEqual(summary["verified_usage_event_count"], 1)

        record_reader_event(
            self.store, reader_id="u-cross", channel="wechat", event_type="second_use",
            occurred_on="2026-12-24", work_id="wC", summary="又用了但没留凭证",
        )
        prof = list_reader_profiles(self.store)[0]
        self.assertEqual(prof["second_use_count"], 1)
        self.assertEqual(prof["verified_usage_count"], 1)

        record_reader_event(
            self.store, reader_id="u-self", channel="x", event_type="verification",
            occurred_on="2026-12-25", work_id="wA", asset_ref="other-asset",
            evidence_ref="ref-only", summary="无更早跨作品触点",
        )
        profs = {p["reader_id"]: p for p in list_reader_profiles(self.store)}
        self.assertEqual(profs["u-self"]["verified_usage_count"], 1)
        self.assertEqual(profs["u-self"]["cross_work_usage_count"], 0)

    def test_import_reader_feedback_rows_anonymizes_and_dedups(self):
        secret_nick_1 = "秘密昵称读者甲"
        secret_nick_2 = "秘密昵称读者乙"
        rows = [
            {
                "comment_id": "c-1", "nickname": secret_nick_1,
                "created_at": "2026-12-20T09:30:00+08:00", "text": "第二步样本量怎么算？",
                "work_id": "wA",
            },
            {
                "comment_id": "c-2", "author_name": secret_nick_2,
                "created_at": "2026-12-21 10:00:00", "content": "第三步卡住了",
                "work_id": "wB",
            },
        ]
        dry = import_reader_feedback_rows(
            self.store, rows=rows, source_ref="file-a.csv", default_channel="wechat",
            mapping={"event_type": "const:specific_question"}, dry_run=True,
        )
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["schema"], SCHEMA_BRAND_READER_IMPORT)
        self.assertEqual(dry["input_rows"], 2)
        self.assertEqual(dry["would_import"], 2)
        self.assertEqual(dry["imported_events"], 0)
        self.assertEqual(dry["ledger_events_count"], 0)
        self.assertEqual(summarize_relationships(self.store)["unique_readers"], 0)

        rep = import_reader_feedback_rows(
            self.store, rows=rows, source_ref="file-a.csv", default_channel="wechat",
            mapping={"event_type": "const:specific_question"},
        )
        self.assertFalse(rep["dry_run"])
        self.assertEqual(rep["imported_events"], 2)
        self.assertEqual(rep["attempted_valid_rows"], 2)
        self.assertEqual(rep["skipped_invalid"], 0)
        self.assertEqual(rep["ledger_events_count"], 2)

        ledger_path = next((Path(self.store.root) / "memory").glob("brand_relationships_*.json"))
        saved_text = ledger_path.read_text(encoding="utf-8")
        self.assertNotIn(secret_nick_1, saved_text)
        self.assertNotIn(secret_nick_2, saved_text)
        profiles = list_reader_profiles(self.store)
        self.assertEqual(len(profiles), 2)
        self.assertTrue(all(p["reader_id"].startswith("anon_") for p in profiles))

        again = import_reader_feedback_rows(
            self.store, rows=rows, source_ref="file-a.csv", default_channel="wechat",
            mapping={"event_type": "const:specific_question"},
        )
        self.assertEqual(again["imported_events"], 0)
        self.assertEqual(again["duplicates_skipped"], 2)
        self.assertEqual(again["ledger_events_count"], 2)
        self.assertEqual(len(list_reader_profiles(self.store)), 2)

        dry_after = import_reader_feedback_rows(
            self.store, rows=rows, source_ref="file-a.csv", default_channel="wechat",
            mapping={"event_type": "const:specific_question"}, dry_run=True,
        )
        self.assertEqual(dry_after["would_import"], 0)
        self.assertEqual(dry_after["duplicates_skipped"], 2)
        self.assertEqual(dry_after["imported_events"], 0)

        events = [
            json.loads(line) for line in self.store.events_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and json.loads(line)["event_type"] == "brand.reader_feedback_imported"
        ]
        self.assertEqual(len(events), 1)

    def test_import_reader_feedback_rows_invalid_reasons_and_types(self):
        rows = [
            {"comment_id": "ok-1", "reader_id": "explicit-1", "channel": "x", "created_at": "2026-12-20", "event_type": "like"},
            {"comment_id": "bad-date", "reader_id": "explicit-2", "channel": "x", "date": "2026-13-45", "event_type": "like"},
            {"comment_id": "no-rid", "channel": "x", "created_at": "2026-12-20", "event_type": "like"},
            {"comment_id": "bad-type", "nickname": "某昵称", "channel": "x", "created_at": "2026-12-20", "type": "mystery_type"},
            {"comment_id": "no-ch", "nickname": "某昵称", "created_at": "2026-12-20", "event_type": "like"},
        ]
        rep = import_reader_feedback_rows(self.store, rows=rows, source_ref="mixed.csv")
        self.assertEqual(rep["input_rows"], 5)
        self.assertEqual(rep["attempted_valid_rows"], 1)
        self.assertEqual(rep["imported_events"], 0)
        self.assertEqual(rep["low_signal_newly_counted"], 1)
        self.assertEqual(rep["skipped_invalid"], 4)
        self.assertEqual(rep["ledger_events_count"], 0)
        reasons = {(r["row_index"], r["reason"]) for r in rep["skipped_reasons"]}
        self.assertEqual(reasons, {
            (1, "invalid_date"), (2, "missing_reader_id"), (3, "unknown_event_type"), (4, "missing_channel"),
        })
        self.assertIn("const:", str(rep["mapping_used"]) + "const:")

        like_rep2 = import_reader_feedback_rows(
            self.store,
            rows=[{"comment_id": "ok-1", "reader_id": "explicit-1", "channel": "x", "created_at": "2026-12-20", "event_type": "like"}],
            source_ref="mixed.csv",
        )
        self.assertEqual(like_rep2["duplicates_skipped"], 1)
        self.assertEqual(like_rep2["imported_events"], 0)
        self.assertEqual(like_rep2["low_signal_newly_counted"], 0)

        many_bad = [{"comment_id": "x%d" % i, "created_at": "2026-12-20"} for i in range(65)]
        cap_rep = import_reader_feedback_rows(
            self.store, rows=many_bad, source_ref="cap.csv", default_channel="x"
        )
        self.assertEqual(cap_rep["skipped_invalid"], 65)
        self.assertEqual(len(cap_rep["skipped_reasons"]), 50)


if __name__ == "__main__":
    unittest.main()
