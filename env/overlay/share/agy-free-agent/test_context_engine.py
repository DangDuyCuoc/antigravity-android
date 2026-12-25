#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bộ kiểm thử tự động (Self-test) cho Context Engine & Autonomous Memory V2.
Chạy bằng 100% Python Standard Library (unittest).
"""

import os
import sys
import json
import shutil
import tempfile
import unittest

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import context_engine as ce


def _make_turn_pair(u_text, m_text):
    return [
        {"role": "user", "parts": [{"text": u_text}]},
        {"role": "model", "parts": [{"text": m_text}]},
    ]


class TestContextEngineV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ctx_v2_test_")
        # Tạo lessons.md & playbooks/ mẫu để test Tầng 3
        with open(os.path.join(self.tmp, "lessons.md"), "w", encoding="utf-8") as f:
            f.write("# Lessons\n- MÔI TRƯỜNG: Chạy trong Antigravity Android, cài gói bằng pkg install không -y.\n- KÉT SẮT: Dùng lệnh vault-show để xem két sắt đã che token.\n")
        os.makedirs(os.path.join(self.tmp, "playbooks"), exist_ok=True)
        with open(os.path.join(self.tmp, "playbooks", "coding_debug.md"), "w", encoding="utf-8") as f:
            f.write("# Coding\n- Luôn chạy python3 -m py_compile sau khi sửa file Python.\n")
        self.engine = ce.ContextEngine(
            self.tmp,
            thresholds={
                "monitoring": 50.0,
                "preparing": 65.0,
                "compressing": 75.0,
                "warning": 85.0,
                "max_working_messages": 10,
                "keep_recent_messages": 4,
            },
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build_long_session(self):
        gem_hist = []
        ui_msgs = []
        pairs = [
            ("Mục tiêu chính là nâng cấp dự án Free AI trên Antigravity với Context Engine V2.",
             "Đã hiểu. Quyết định dùng 100% Python stdlib, tuyệt đối không cài thêm pip."),
            ("Hãy kiểm tra file /data/user/0/com.agy/files/.gemini/config/AIAgent/agent_core.py và web_agent.py.",
             "Đã đọc agent_core.py và web_agent.py. Bắt buộc giữ nguyên 19 tools và SecretVault."),
            ("Lỗi timeout 429 trên model cũ xử lý sao?",
             "Đã sửa lỗi 429 bằng cơ chế cooldown và giữ nguyên fallback Gemini -> OpenRouter -> Groq."),
            ("Còn phần giao diện Web UI chưa làm xong nhé.",
             "Ghi nhận: còn dang dở phần hiển thị nút CTX trên Web UI và cần làm bộ test 15 bài."),
            ("Nhớ viết atomic write dùng os.replace để không mất session.",
             "Đã hoàn thành hàm atomic_write_json trong context_engine.py."),
            ("Tiếp tục kiểm tra tiếng Việt có dấu: Chú Cuội ở Rạch Giá, Kiên Giang.",
             "Đã xác nhận Unicode tiếng Việt hoạt động chuẩn xác."),
            ("Kiểm tra thêm lượt 7 để vượt ngưỡng nén tự động.",
             "Đã xử lý lượt 7 thành công."),
        ]
        for u, m in pairs:
            gem_hist.extend(_make_turn_pair(u, m))
            ui_msgs.append({"role": "user", "text": u})
            ui_msgs.append({"role": "model", "text": m})
        return {
            "id": "chat_test_long",
            "title": "Test dài",
            "messages": ui_msgs,
            "gemini_history": gem_hist,
            "session_summary": "",
        }

    # 1. Nén lịch sử chat dài + không xóa dữ liệu gốc
    def test_01_compress_long_history_preserves_original(self):
        sess = self._build_long_session()
        orig_ui_count = len(sess["messages"])
        res = self.engine.compress_session(sess, model_name="gemini-3.5-flash-lite", provider_id="gemini")
        self.assertTrue(res["compressed"])
        self.assertLess(len(sess["gemini_history"]), orig_ui_count)
        self.assertEqual(len(sess["messages"]), orig_ui_count)  # KHÔNG xóa lịch sử gốc
        self.assertTrue(sess["session_summary"].strip())

    # 2. Bảo toàn quyết định quan trọng
    def test_02_preserve_important_decisions(self):
        sess = self._build_long_session()
        self.engine.compress_session(sess, force=True)
        summ = sess["context_v2"]["current_summary"]
        joined = " ".join(summ["important_decisions"] + summ["technical_constraints"]).lower()
        self.assertIn("stdlib", joined)
        self.assertIn("19 tools", joined)

    # 3. Bảo toàn đường dẫn file
    def test_03_preserve_file_paths(self):
        sess = self._build_long_session()
        self.engine.compress_session(sess, force=True)
        paths = sess["context_v2"]["current_summary"]["important_file_paths"]
        joined = " ".join(paths)
        self.assertIn("agent_core.py", joined)
        self.assertIn("web_agent.py", joined)

    # 4. Bảo toàn tác vụ đang dang dở
    def test_04_preserve_pending_tasks(self):
        sess = self._build_long_session()
        self.engine.compress_session(sess, force=True)
        pending = " ".join(sess["context_v2"]["current_summary"]["pending_tasks"]).lower()
        self.assertIn("web ui", pending)

    # 5. Không nén mất dữ liệu khi summary rỗng
    def test_05_empty_summary_guard(self):
        sess = {
            "id": "chat_empty_guard",
            "messages": [],
            "gemini_history": _make_turn_pair("   ", "   ") + _make_turn_pair("", "") + _make_turn_pair("a", "b"),
            "session_summary": "Ngữ cảnh cũ quan trọng",
        }
        res = self.engine.compress_session(sess, force=True, keep_recent=2)
        self.assertFalse(res["compressed"])
        self.assertEqual(res["reason"], "empty_summary_guard")
        self.assertEqual(len(sess["gemini_history"]), 6)

    # 6. Kiểm tra lỗi JSON & atomic write
    def test_06_json_error_and_atomic_write(self):
        fpath = os.path.join(self.tmp, "session.json")
        ce.atomic_write_json(fpath, {"ok": True, "vn": "Tiếng Việt"})
        # Thử ghi object không serialize được -> phải raise và giữ nguyên file cũ
        with self.assertRaises(TypeError):
            ce.atomic_write_json(fpath, {"bad": object()})
        with open(fpath, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        self.assertEqual(loaded["vn"], "Tiếng Việt")

    # 7. Tương thích ngược session cũ (v1)
    def test_07_legacy_v1_session_compatibility(self):
        old_sess = {
            "id": "chat_v1",
            "title": "Phiên cũ",
            "messages": [{"role": "user", "text": "chào"}],
            "gemini_history": _make_turn_pair("chào", "chào Chú Cuội"),
            "session_summary": "Đang làm dở dự án ChanTamFleet",
        }
        self.engine.ensure_session_v2(old_sess)
        self.assertEqual(old_sess["context_v2"]["schema_version"], 2)
        self.assertIn("ChanTamFleet", old_sess["context_v2"]["current_summary"]["current_state"])
        self.assertTrue(old_sess["context_v2"]["checksum"])

    # 8. Khôi phục bản tóm tắt cũ (rollback) + checksum
    def test_08_rollback_previous_summary(self):
        sess = self._build_long_session()
        self.engine.compress_session(sess, force=True)
        first_cs = sess["context_v2"]["checksum"]
        # Thêm lượt mới và nén lần 2
        sess["gemini_history"].extend(_make_turn_pair(
            "Quyết định mới: thêm endpoint /api/context/status vào web_agent.py",
            "Đã hoàn thành thêm endpoint /api/context/status."
        ))
        sess["gemini_history"].extend(_make_turn_pair("Kiểm tra thêm", "OK"))
        res2 = self.engine.compress_session(sess, force=True, keep_recent=2)
        self.assertTrue(res2["compressed"])
        self.assertNotEqual(sess["context_v2"]["checksum"], first_cs)

        rb = self.engine.rollback_last_summary(sess)
        self.assertTrue(rb["ok"])
        self.assertEqual(sess["context_v2"]["checksum"], first_cs)

    # 9. Nhiều lần nén liên tiếp giữ tính liên tục
    def test_09_multiple_consecutive_compressions_continuity(self):
        sess = self._build_long_session()
        r1 = self.engine.compress_session(sess, force=True, keep_recent=4)
        self.assertTrue(r1["compressed"])
        for i in range(3):
            sess["gemini_history"].extend(_make_turn_pair(
                f"Quyết định vòng {i}: giữ file /tmp/vong_{i}.py và kiểm tra lỗi.",
                f"Đã xong vòng {i}, còn dang dở kiểm thử vòng {i+1}."
            ))
            sess["gemini_history"].extend(_make_turn_pair("Tiếp tục", "OK"))
            r = self.engine.compress_session(sess, force=True, keep_recent=4)
            self.assertTrue(r["compressed"])
        summ = sess["context_v2"]["current_summary"]
        self.assertIn("agent_core.py", " ".join(summ["important_file_paths"]))
        self.assertIn("vong_0.py", " ".join(summ["important_file_paths"]))
        self.assertIn("vong_1.py", " ".join(summ["important_file_paths"]))
        self.assertIn("vong_2.py", json.dumps(sess["gemini_history"], ensure_ascii=False))
        self.assertGreaterEqual(sess["context_v2"]["stats"]["compressions_count"], 4)

    # 10. Không rò rỉ secrets
    def test_10_no_secret_leakage(self):
        fake_gem = "AIzaSyFAKE1234567890ABCDEFGHIJKLMN"
        fake_gh = "ghp_FAKE1234567890abcdefghijklmno12345"
        fake_or = "sk-or-v1-FAKE1234567890abcdefghijklmno12345"
        sess = {
            "id": "chat_sec",
            "title": "Bảo mật",
            "messages": [],
            "gemini_history": (
                _make_turn_pair(f"Quyết định dùng key {fake_gem} và token {fake_gh}", f"Lưu ý không lộ {fake_or} password=SuperSecret123")
                + _make_turn_pair("Tiếp", "OK")
                + _make_turn_pair("Tiếp 2", "OK")
            ),
            "session_summary": "",
        }
        self.engine.compress_session(sess, force=True, keep_recent=2)
        blob = json.dumps(sess["context_v2"], ensure_ascii=False) + sess["session_summary"]
        for secret in (fake_gem, fake_gh, fake_or, "SuperSecret123"):
            self.assertNotIn(secret, blob)
        # Kiểm tra cả Episodic DB không chứa secret
        ep_hits = self.engine.episodic_db.search("Quyết định dùng key")
        for h in ep_hits:
            for secret in (fake_gem, fake_gh, fake_or, "SuperSecret123"):
                self.assertNotIn(secret, h["content"])

    # 11. Unicode và tiếng Việt
    def test_11_unicode_vietnamese_handling(self):
        vn = "Chú Cuội đang nâng cấp bộ nhớ ngữ cảnh tiếng Việt có dấu đầy đủ: ă â đ ê ô ơ ư."
        toks = ce.estimate_tokens(vn)
        self.assertGreater(toks, 15)
        self.assertLess(toks, len(vn))  # không nhầm số ký tự với số token
        self.engine.episodic_db.add_episode("s_vn", "decision", vn, "/sdcard/Tài Liệu/ghi_chú.md", "Free AI")
        hits = self.engine.episodic_db.search("nâng cấp bộ nhớ tiếng Việt")
        self.assertTrue(any("Chú Cuội" in h["content"] for h in hits))

    # 12. Xử lý hội thoại lớn & pre-flight guard (>85%)
    def test_12_large_conversation_preflight_guard(self):
        # Model Groq nhỏ (budget 20,000, usable ~15,904)
        big_chunk = "Quyết định kỹ thuật quan trọng cho file /data/app/main.py. " * 220
        msgs = []
        for i in range(10):
            msgs.extend(_make_turn_pair(f"Lượt {i}: {big_chunk}", f"Đã xong lượt {i}: {big_chunk}"))
        new_msgs, usage = self.engine.prepare_payload_for_model(msgs, model_name="openai/gpt-oss-20b", provider_id="groq")
        self.assertTrue(usage.get("preflight_compacted"))
        self.assertLess(len(new_msgs), len(msgs))

    # 13. Memory 3 tầng & thứ tự Retrieval Working -> Episodic -> Long-term
    def test_13_three_tier_memory_retrieval_order(self):
        sess = self._build_long_session()
        self.engine.record_turn(
            sess,
            "Quyết định triển khai Context Engine V2 trên Antigravity",
            "Đã hoàn thành bước đầu của Context Engine V2.",
            steps=[{"tool": "edit_file", "status": "done", "args": {"path": "context_engine.py"}}],
        )
        ret = self.engine.retrieve_relevant_memory("Context Engine Antigravity py_compile vault-show", session=sess)
        tiers = [it["tier"] for it in ret["items"]]
        self.assertTrue(len(tiers) >= 2)
        # Thứ tự ưu tiên không được đảo ngược
        rank = {"working": 0, "episodic": 1, "long_term": 2}
        ranks = [rank[t] for t in tiers]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(ret["method"], "keyword_phrase_metadata")

    # 14. Giới hạn context động theo từng model
    def test_14_model_dynamic_context_limits(self):
        g_raw, g_eff = ce.get_model_context_limit("gemini-3.5-flash-lite", "gemini")
        q_raw, q_eff = ce.get_model_context_limit("openai/gpt-oss-20b", "groq")
        o_raw, o_eff = ce.get_model_context_limit("nvidia/nemotron-3.5-super-vl:free", "openrouter")
        self.assertGreater(g_raw, o_raw)
        self.assertGreater(o_raw, q_raw)
        self.assertGreater(g_eff, q_eff)

    # 15. Kiểm tra 19 tools của agent_core vẫn nguyên vẹn
    def test_15_agent_core_19_tools_intact(self):
        import agent_core as core
        fnames = [f["name"] for f in core.TOOLS_DECLARATION[0]["function_declarations"]]
        self.assertEqual(len(fnames), 19)
        expected = {
            "run_command", "manage_task", "save_lesson", "grep_search", "read_file",
            "edit_file", "write_file", "fetch_url", "list_dir", "tts_speak",
            "car_manage", "inspect_project", "manage_plan", "git_checkpoint",
            "find_files", "web_search", "scan_lan", "ha_control", "server_manage",
        }
        self.assertEqual(set(fnames), expected)
        self.assertTrue(hasattr(core, "context_engine"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
