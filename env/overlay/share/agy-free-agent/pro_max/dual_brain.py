#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Dual-Brain Orchestration + Specialized Subagent Profiles + Verification Loop for Free AI Pro Max+.
- Tách rõ 3 vai trò:
  1. Planner: phân tích, lập kế hoạch, chọn subagent role & phạm vi tài nguyên.
  2. Executor: chạy trên 2 Worker sẵn có trong TaskEngine (không tăng thêm worker).
  3. Reviewer: kiểm tra kết quả độc lập (py_compile / test / kiểm chứng bằng chứng thật),
     phân biệt rõ `verified_items` vs `unverified_items`.
- Hỗ trợ tự điều chỉnh kế hoạch (replan) khi Reviewer báo fail, có giới hạn cứng `max_replans=2`.
- 6 Specialized Subagents (cấu hình vai trò & quyền, không sinh tiến trình mới):
  coder, debugger, researcher, tester, security_auditor, system_admin.
100% Python Standard Library.
"""

import os
import sys
import time
import subprocess

SUBAGENT_PROFILES = {
    "coder": {
        "name": "Coder",
        "max_level": "WRITE",
        "allowed_tools": ("read_file", "grep_search", "find_files", "list_dir", "inspect_project", "edit_file", "write_file", "git_checkpoint"),
        "reasoning_effort": "high",
        "description": "Phân tích impact, đọc/sửa code chính xác trong workspace cách ly.",
    },
    "debugger": {
        "name": "Debugger",
        "max_level": "EXECUTE",
        "allowed_tools": ("read_file", "grep_search", "find_files", "run_command", "edit_file"),
        "reasoning_effort": "high",
        "description": "Đọc traceback/log, khoanh vùng nguyên nhân gốc, vá lỗi và xác minh.",
    },
    "researcher": {
        "name": "Researcher",
        "max_level": "READ",
        "allowed_tools": ("web_search", "fetch_url", "read_file", "grep_search"),
        "reasoning_effort": "medium",
        "description": "Nghiên cứu nhiều nguồn, đối chiếu và lưu nguồn tham khảo.",
    },
    "tester": {
        "name": "Tester",
        "max_level": "READ",
        "allowed_tools": ("read_file", "grep_search", "run_command"),
        "reasoning_effort": "medium",
        "description": "Chạy py_compile, unittest, integration & regression test độc lập.",
    },
    "security_auditor": {
        "name": "Security Auditor",
        "max_level": "READ",
        "allowed_tools": ("read_file", "grep_search", "find_files", "scan_lan"),
        "reasoning_effort": "high",
        "description": "Rà soát lỗ hổng, rò rỉ API key/token, kiểm tra quyền và bảo mật.",
    },
    "system_admin": {
        "name": "System Admin",
        "max_level": "ADMIN",
        "allowed_tools": ("server_manage", "ha_control", "scan_lan", "car_manage", "run_command"),
        "reasoning_effort": "medium",
        "description": "Quản trị máy chủ P6-06, Docker, Home Assistant, mạng LAN (có kiểm duyệt).",
    },
}


def select_subagent_role(text):
    tl = str(text or "").lower()
    if any(k in tl for k in ("bảo mật", "lộ key", "secret", "token", "audit", "quyền")):
        return "security_auditor"
    if any(k in tl for k in ("debug", "lỗi", "traceback", "crash", "fix", "sửa lỗi")):
        return "debugger"
    if any(k in tl for k in ("test", "kiểm thử", "unittest", "regression", "benchmark")):
        return "tester"
    if any(k in tl for k in ("nghiên cứu", "tra cứu", "so sánh", "tìm hiểu", "research")):
        return "researcher"
    if any(k in tl for k in ("server", "docker", "home assistant", "lan", "ssh", "ô tô", "adb")):
        return "system_admin"
    return "coder"


class DualBrainOrchestrator:
    def __init__(self, runtime, max_replans=2):
        self.rt = runtime
        self.max_replans = max(0, min(3, int(max_replans)))

    def plan(self, objective, role=None, target_files=None):
        """PLANNER: phân tích mục tiêu, chọn subagent role, phân tích impact nếu có file, tạo kế hoạch."""
        chosen_role = role if role in SUBAGENT_PROFILES else select_subagent_role(objective)
        profile = SUBAGENT_PROFILES[chosen_role]
        route = self.rt.router.route(
            text=objective,
            role="planner",
            reasoning_effort=profile["reasoning_effort"],
        )

        impacts = []
        if target_files and hasattr(self.rt, "project_intel"):
            for tf in target_files:
                impacts.append(self.rt.project_intel.analyze_impact(self.rt.base_dir, tf))

        return {
            "objective": objective,
            "subagent_role": chosen_role,
            "profile": profile,
            "planner_route": route,
            "impacts": impacts,
            "created_at": time.time(),
        }

    def review(self, execution_result, check_files=None, test_cmd=None):
        """
        REVIEWER (độc lập): không tin vào việc ghi file/chạy lệnh đơn thuần.
        Bắt buộc kiểm tra bằng chứng thật (py_compile, test_cmd, kết quả không có error).
        """
        evidence = []
        verified_items = []
        unverified_items = []
        passed = True

        if not isinstance(execution_result, dict) or execution_result.get("error"):
            passed = False
            evidence.append({"check": "execution_output", "ok": False, "detail": str((execution_result or {}).get("error", "Empty result"))[:200]})
        else:
            verified_items.append("execution_completed_without_error")
            evidence.append({"check": "execution_output", "ok": True})

        for fp in (check_files or []):
            if os.path.isfile(fp) and fp.endswith(".py"):
                r = subprocess.run([sys.executable, "-m", "py_compile", fp], capture_output=True, text=True, timeout=15)
                ok = (r.returncode == 0)
                evidence.append({"check": f"py_compile:{os.path.basename(fp)}", "ok": ok, "stderr": r.stderr[:250]})
                if ok:
                    verified_items.append(f"py_compile:{os.path.basename(fp)}")
                else:
                    passed = False
            else:
                unverified_items.append(f"file_check_skipped:{fp}")

        if test_cmd and isinstance(test_cmd, list):
            r = subprocess.run(test_cmd, capture_output=True, text=True, timeout=45)
            ok = (r.returncode == 0)
            evidence.append({"check": "test_suite", "ok": ok, "rc": r.returncode, "tail": (r.stdout or r.stderr)[-250:]})
            if ok:
                verified_items.append("test_suite_passed")
            else:
                passed = False
        elif not check_files:
            unverified_items.append("no_automated_test_cmd_provided")

        return {
            "approved": passed,
            "evidence": evidence,
            "verified_items": verified_items,
            "unverified_items": unverified_items,
        }

    def run_verified_cycle(self, objective, execute_step_fn, role=None, check_files=None, test_cmd=None, target_files=None):
        """
        Vòng lặp đầy đủ: PLAN -> EXECUTE -> REVIEW -> (REPLAN nếu fail, tối đa max_replans).
        Tự ghi nhận kết quả đánh giá vào Evaluation Store.
        """
        t0 = time.time()
        plan_obj = self.plan(objective, role=role, target_files=target_files)
        attempts = []
        final_review = None
        last_res = None

        for attempt in range(1, self.max_replans + 2):
            last_res = execute_step_fn(plan_obj, attempt, final_review)
            final_review = self.review(last_res, check_files=check_files, test_cmd=test_cmd)
            attempts.append({"attempt": attempt, "approved": final_review["approved"], "evidence": final_review["evidence"]})
            if final_review["approved"]:
                break

        elapsed = round(time.time() - t0, 2)
        if hasattr(self.rt, "kg_eval"):
            self.rt.kg_eval.record_evaluation(
                task_id=f"dual_{int(t0)}",
                role=plan_obj["subagent_role"],
                success=bool(final_review and final_review["approved"]),
                verified=bool(final_review and final_review["approved"] and final_review["verified_items"]),
                tool_failures=sum(1 for a in attempts if not a["approved"]),
                duration_sec=elapsed,
                notes=objective[:160],
            )

        return {
            "ok": bool(final_review and final_review["approved"]),
            "role": plan_obj["subagent_role"],
            "attempts": len(attempts),
            "elapsed_sec": elapsed,
            "plan": plan_obj,
            "result": last_res,
            "review": final_review,
        }
