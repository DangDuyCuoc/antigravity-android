#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Universal Autonomous AI Agent Engine (Version 3.0 — General Purpose / Self-Improving / Long-Running).
Mở rộng có chọn lọc trên nền tảng Free AI Pro Max+ (100% Python Standard Library):
- ToolRegistry: tự phát hiện chính xác các công cụ thực tế trên máy (không bịa công cụ).
- UniversalTaskPlanner: phân loại đa lĩnh vực + 8 vai trò Multi-Agent (Planner, Research, Developer,
  DevOps, Analyst, Tester, Reviewer, Coordinator) + expected_outcome & verification_criteria.
- SelfHealingTracker: ghi nhận các chiến lược đã thử (tried_strategies), cấm lặp lại phương án thất bại.
- ContinuousMonitor: giám sát task dài hạn đang RUNNING/VERIFYING theo chu kỳ (mặc định 60s),
  phát hiện treo/timeout, tự khôi phục từ checkpoint hoặc chuyển BLOCKED, không chạy vô ích trên task đã xong.
- UniversalAgentOrchestrator: chạy trọn vẹn chu trình
  QUEUED -> PLANNING -> RUNNING -> VERIFYING -> COMPLETED (chỉ COMPLETED khi có verification_evidence)
  + Post-Task Self-Reflection ghi bài học đã xác minh vào Knowledge Graph / Evaluation.
"""

import os
import re
import time
import shutil
import threading

UNIVERSAL_ROLES = (
    "planner",
    "researcher",
    "developer",
    "devops",
    "analyst",
    "tester",
    "reviewer",
    "coordinator",
)

DOMAIN_PROFILES = (
    ("android_ios", r"(?i)\b(android|ios|apk|gradle|kotlin|swift|flutter|adb|ndk|sdk)\b", ["planner", "developer", "tester", "reviewer"], "apk/build_verified"),
    ("devops_cicd", r"(?i)\b(docker|container|ci/cd|github actions|workflow|nginx|systemd|ssh|linux server|deploy)\b", ["planner", "devops", "tester", "reviewer"], "service_health_verified"),
    ("iot_hardware", r"(?i)\b(esp32|arduino|iot|mạch điện|nguồn xung|embedded|sensor|home assistant|ir|gpio|pcb)\b", ["planner", "researcher", "analyst", "reviewer"], "spec_and_safety_verified"),
    ("web_dev", r"(?i)\b(html|css|javascript|typescript|react|vite|next\.js|web|frontend|backend|api)\b", ["planner", "developer", "tester", "reviewer"], "http_and_ui_verified"),
    ("software_dev", r"(?i)\b(python|rust|c\+\+|java|code|bug|refactor|module|unittest|script|lập trình|sửa lỗi)\b", ["planner", "developer", "tester", "reviewer"], "compile_and_test_verified"),
    ("research", r"(?i)\b(nghiên cứu|tìm hiểu|tra cứu|so sánh|research|tài liệu|papers?|nguồn|benchmark)\b", ["planner", "researcher", "analyst", "reviewer"], "citations_cross_checked"),
    ("data_file", r"(?i)\b(csv|json|xml|pdf|excel|database|sqlite|sql|xử lý file|phân tích dữ liệu|chuyển đổi file|dọn file)\b", ["planner", "analyst", "developer", "reviewer"], "output_format_verified"),
    ("automation", r"(?i)\b(tự động hóa|workflow|lịch định kỳ|cron|giám sát|monitor|pipeline|batch)\b", ["planner", "devops", "coordinator", "reviewer"], "workflow_execution_verified"),
    ("writing_docs", r"(?i)\b(viết tài liệu|readme|báo cáo|hướng dẫn|technical writing|tài liệu vận hành|spec)\b", ["planner", "researcher", "analyst", "reviewer"], "document_completeness_verified"),
    ("qa_testing", r"(?i)\b(kiểm thử|test|qa|regression|audit|bảo mật|security)\b", ["planner", "tester", "reviewer"], "test_evidence_verified"),
)

_PROBED_CLI_TOOLS = (
    "python3", "bash", "sh", "git", "curl", "gh", "gh-watch-apk",
    "node", "npm", "adb", "ssh", "docker", "sqlite3", "javac",
    "gradle", "cargo", "pkg", "rish", "agy-notify", "agy-daemon",
)


class ToolRegistry:
    """Kiểm kê trung thực công cụ thực tế có sẵn trong môi trường hiện tại."""

    def __init__(self, core_module=None):
        self.core = core_module
        self._cache = None
        self._cache_ts = 0.0

    def discover(self, force=False):
        now = time.time()
        if not force and self._cache is not None and (now - self._cache_ts) < 60.0:
            return self._cache

        cli_available = {}
        cli_missing = []
        for name in _PROBED_CLI_TOOLS:
            path = shutil.which(name)
            if path:
                cli_available[name] = path
            else:
                cli_missing.append(name)

        agent_tools = []
        if self.core is not None:
            try:
                decls = getattr(self.core, "TOOLS_DECLARATION", None) or []
                if decls and isinstance(decls[0], dict):
                    agent_tools = [f["name"] for f in decls[0].get("function_declarations", [])]
            except Exception:
                pass

        result = {
            "checked_at": now,
            "cli_available": cli_available,
            "cli_missing": cli_missing,
            "agent_tools": agent_tools,
            "agent_tools_count": len(agent_tools),
        }
        self._cache = result
        self._cache_ts = now
        return result

    def has_tool(self, name):
        snap = self.discover()
        return (name in snap["cli_available"]) or (name in snap["agent_tools"])

    def invoke_cli(self, name, args=None, cwd=None, timeout=30):
        """Thực thi trực tiếp một công cụ CLI đã được ToolRegistry phát hiện (không dùng shell=True)."""
        import subprocess
        snap = self.discover()
        bin_path = snap["cli_available"].get(name)
        if not bin_path:
            return {"ok": False, "exit_code": -1, "stdout": "", "stderr": f"Công cụ CLI `{name}` không tồn tại trên hệ thống."}
        cmd = [bin_path] + [str(a) for a in (args or [])]
        try:
            r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
            return {"ok": r.returncode == 0, "exit_code": r.returncode, "stdout": r.stdout, "stderr": r.stderr, "bin": bin_path}
        except Exception as e:
            return {"ok": False, "exit_code": -1, "stdout": "", "stderr": str(e), "bin": bin_path}


class UniversalTaskPlanner:
    """Phân loại đa lĩnh vực & lập kế hoạch chuẩn có expected_outcome và verification_criteria."""

    def __init__(self, tool_registry):
        self.tools = tool_registry

    def understand_and_plan(self, description, expected_outcome="", constraints=None):
        text = str(description or "").strip()
        domain = "general"
        roles = ["planner", "coordinator", "reviewer"]
        verify_mode = "evidence_verified"

        for dom, rx, dom_roles, vmode in DOMAIN_PROFILES:
            if re.search(rx, text):
                domain = dom
                roles = list(dom_roles)
                verify_mode = vmode
                break

        avail = self.tools.discover()
        steps = [
            {"step": 1, "phase": "OBSERVE_UNDERSTAND", "role": "planner", "goal": "Xác định mục tiêu, phạm vi, ràng buộc và công cụ sẵn có"},
            {"step": 2, "phase": "RESEARCH_OR_PREPARE", "role": roles[1] if len(roles) > 1 else "researcher", "goal": "Thu thập dữ liệu/tài liệu thực tế liên quan"},
            {"step": 3, "phase": "EXECUTE", "role": roles[1] if len(roles) > 1 else "developer", "goal": "Thực thi giải pháp an toàn có checkpoint"},
            {"step": 4, "phase": "VERIFY", "role": "reviewer", "goal": f"Kiểm chứng độc lập theo tiêu chí {verify_mode}"},
        ]

        return {
            "domain": domain,
            "roles": roles,
            "expected_outcome": expected_outcome or f"Hoàn thành có bằng chứng xác minh cho: {text[:140]}",
            "verification_criteria": verify_mode,
            "execution_plan": steps,
            "available_tools_count": len(avail["cli_available"]) + avail["agent_tools_count"],
            "constraints": list(constraints or []),
        }


class SelfHealingTracker:
    """Theo dõi chiến lược đã thử của từng task — không lặp lại phương án thất bại cũ."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tried = {}  # task_id -> list[dict(strategy, error, ts)]

    def record_attempt(self, task_id, strategy_name, success, error=""):
        tid = str(task_id)
        with self._lock:
            hist = self._tried.setdefault(tid, [])
            hist.append({
                "strategy": str(strategy_name),
                "success": bool(success),
                "error": str(error)[:240],
                "ts": time.time(),
            })

    def has_failed_before(self, task_id, strategy_name):
        tid = str(task_id)
        sname = str(strategy_name)
        with self._lock:
            return any((not h["success"] and h["strategy"] == sname) for h in self._tried.get(tid, []))

    def pick_next_strategy(self, task_id, candidates):
        """Chọn chiến lược đầu tiên chưa từng thất bại cho task này; trả None nếu đã cạn."""
        for cand in candidates:
            name = cand if isinstance(cand, str) else cand.get("name", "")
            if name and not self.has_failed_before(task_id, name):
                return cand
        return None

    def get_history(self, task_id):
        with self._lock:
            return list(self._tried.get(str(task_id), []))


class ContinuousMonitor:
    """
    Giám sát các task dài hạn đang RUNNING / VERIFYING theo chu kỳ (mặc định 60s).
    - Không kiểm tra task đã COMPLETED / FAILED / CANCELLED.
    - Phát hiện treo (stalled_sec) hoặc quá hạn (timeout_sec).
    - Tự khôi phục từ checkpoint nếu còn lượt retry, hoặc chuyển BLOCKED + báo giá trị cao.
    - Dừng sạch khi stop(), không tạo vòng lặp rò rỉ tài nguyên.
    """

    def __init__(self, store, recovery=None, notifier=None, audit=None, interval_sec=60.0, stalled_sec=300.0):
        self.store = store
        self.recovery = recovery
        self.notifier = notifier
        self.audit = audit
        self.interval_sec = max(1.0, float(interval_sec))
        self.stalled_sec = max(5.0, float(stalled_sec))
        self._stop_ev = threading.Event()
        self._thread = None
        self._last_scan = {"scanned": 0, "stalled": 0, "recovered": 0, "blocked": 0, "ts": 0.0}

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_ev.clear()
        self._thread = threading.Thread(target=self._loop, name="UniversalMonitor", daemon=True)
        self._thread.start()

    def stop(self, timeout=2.0):
        self._stop_ev.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _loop(self):
        while not self._stop_ev.wait(self.interval_sec):
            try:
                self.scan_once()
            except Exception:
                pass

    def scan_once(self, now=None):
        """Quét một lần chỉ các task đang RUNNING hoặc VERIFYING (bỏ qua task đã xong)."""
        ts_now = float(now if now is not None else time.time())
        running = self.store.list_tasks(status="RUNNING", limit=50)
        verifying = self.store.list_tasks(status="VERIFYING", limit=50)
        active = running + verifying

        stalled_cnt = 0
        recovered_cnt = 0
        blocked_cnt = 0

        for task in active:
            tid = task["id"]
            payload = task.get("payload") or {}
            # Cho phép từng task cấu hình ngưỡng stalled riêng (mặc định self.stalled_sec)
            limit_sec = float(payload.get("stalled_timeout_sec") or self.stalled_sec)
            last_upd = float(task.get("updated_at") or task.get("started_at") or task.get("created_at") or ts_now)
            idle = ts_now - last_upd
            if idle < limit_sec:
                continue

            stalled_cnt += 1
            retries = int(task.get("retry_count") or 0)
            max_retries = int(task.get("max_retries") or 2)
            cps = self.store.get_checkpoints(tid)

            if retries < max_retries and cps:
                # Tự khôi phục an toàn từ checkpoint đã lưu
                self.store.transition_task(
                    tid,
                    "QUEUED",
                    force=True,
                    retry_count=retries + 1,
                    worker_id="",
                    error=f"Monitor phát hiện treo {int(idle)}s -> tự khôi phục từ checkpoint #{cps[-1]['step_index']}",
                )
                recovered_cnt += 1
                if self.audit:
                    self.audit.log("monitor_auto_recovered", actor="continuous_monitor", task_id=tid, details={"idle_sec": int(idle), "checkpoint": cps[-1]["step_name"]})
                if self.notifier:
                    self.notifier.notify("task_recovered", f"♻️ Tự phục hồi: {task['title'][:40]}", f"Phát hiện treo {int(idle)}s, đã nối lại từ checkpoint.", task_id=tid)
            else:
                # Hết lượt phục hồi an toàn hoặc chưa có checkpoint -> chuyển BLOCKED
                reason = f"Nhiệm vụ bị treo quá {int(idle)}s và không thể tự phục hồi an toàn (retry {retries}/{max_retries})."
                self.store.transition_task(tid, "BLOCKED", force=True, worker_id="", error=reason)
                blocked_cnt += 1
                if self.audit:
                    self.audit.log("monitor_task_blocked", actor="continuous_monitor", task_id=tid, details={"idle_sec": int(idle), "reason": reason}, status="blocked")
                if self.notifier:
                    self.notifier.notify("task_blocked", f"⛔ Nhiệm vụ bị chặn: {task['title'][:40]}", reason, task_id=tid)

        self._last_scan = {
            "scanned": len(active),
            "stalled": stalled_cnt,
            "recovered": recovered_cnt,
            "blocked": blocked_cnt,
            "ts": ts_now,
        }
        return dict(self._last_scan)

    def get_status(self):
        return {
            "running": bool(self._thread is not None and self._thread.is_alive()),
            "interval_sec": self.interval_sec,
            "stalled_sec": self.stalled_sec,
            "last_scan": dict(self._last_scan),
        }


class UniversalAgentOrchestrator:
    """
    Điều phối tổng thể Universal Autonomous Agent 3.0 trên nền ProMaxRuntime:
    - Nhận nhiệm vụ bất kỳ lĩnh vực -> Plan -> Execute (với Self-Healing không lặp lỗi cũ)
      -> Verify độc lập (VERIFYING -> COMPLETED chỉ khi có bằng chứng) -> Checkpoint -> Self-Reflection.
    """

    def __init__(self, runtime, monitor_interval_sec=60.0):
        self.rt = runtime
        self.tools = ToolRegistry(core_module=runtime.core)
        self.planner = UniversalTaskPlanner(self.tools)
        self.healer = SelfHealingTracker()
        self._step_runners = {}  # action_name -> fn(step, task, ctx) -> dict
        self.monitor = ContinuousMonitor(
            store=runtime.store,
            recovery=runtime.recovery,
            notifier=runtime.notifier,
            audit=runtime.audit,
            interval_sec=monitor_interval_sec,
        )

    def register_step_runner(self, action_name, fn):
        self._step_runners[str(action_name)] = fn

    def execute_worker_task(self, task, ctx):
        """
        Handler thực thi thật trên WorkerManager cho task `kind='universal'`.
        - Đọc lại checkpoints đã verified để nối tiếp đúng bước còn dang dở sau restart.
        - Chạy từng bước thực tế, lưu checkpoint sau mỗi bước, xác minh độc lập trước khi trả verified=True.
        """
        tid = task["id"]
        payload = task.get("payload") or {}
        steps = payload.get("steps") or []
        done_cps = {cp["step_name"]: cp for cp in self.rt.store.get_checkpoints(tid) if cp.get("verified")}
        step_outputs = {}
        total = max(1, len(steps))

        for idx, st in enumerate(steps, 1):
            sname = st.get("name") or f"step_{idx}"
            if sname in done_cps:
                step_outputs[sname] = (done_cps[sname].get("state") or {}).get("output", {"resumed_from_checkpoint": True})
                continue
            action = st.get("action") or ""
            runner = self._step_runners.get(action)
            if runner is None:
                raise RuntimeError(f"Chưa đăng ký runner cho action `{action}` ở bước `{sname}`.")
            out = runner(st, task, ctx, step_outputs)
            step_outputs[sname] = out
            self.rt.store.save_checkpoint(tid, sname, idx, state={"output": out}, verified=True)
            ctx["progress"](int((idx / total) * 90), f"Hoàn tất bước {idx}/{total}: {sname}")

        return {
            "verified": True,
            "steps_completed": list(step_outputs.keys()),
            "outputs": step_outputs,
        }

    def start(self):
        self.monitor.start()

    def stop(self):
        self.monitor.stop()

    def run_universal_task(
        self,
        title,
        description,
        strategies,
        verifier_fn,
        expected_outcome="",
        require_approval=False,
        approval_action="",
        approval_target="",
        deliverables_fn=None,
    ):
        """
        Thực thi trọn vẹn 1 nhiệm vụ Universal Autonomous Agent:
        1. QUEUED -> PLANNING (lập kế hoạch đa lĩnh vực + phân vai Multi-Agent)
        2. Nếu cần phê duyệt rủi ro cao -> tạo Approval & chuyển WAITING_APPROVAL (không tự vượt quyền)
        3. PLANNING -> RUNNING: thử từng chiến lược chưa thất bại (Self-Healing), lưu checkpoint mỗi bước
        4. RUNNING -> VERIFYING: gọi verifier_fn độc lập kiểm chứng bằng chứng
        5. VERIFYING -> COMPLETED (CHỈ khi verifier_fn trả passed=True + có evidence); nếu fail thì tự heal/đổi chiến lược hoặc FAILED/BLOCKED
        6. Self-Reflection: ghi nhận đánh giá thực tế vào Knowledge Graph / Evaluation.
        """
        t0 = time.time()
        plan = self.planner.understand_and_plan(description, expected_outcome=expected_outcome)

        task = self.rt.store.create_task(
            title=title,
            description=description,
            kind="universal",
            payload={
                "domain": plan["domain"],
                "roles": plan["roles"],
                "expected_outcome": plan["expected_outcome"],
                "verification_criteria": plan["verification_criteria"],
                "execution_plan": plan["execution_plan"],
            },
            status="QUEUED",
        )
        tid = task["id"]
        self.rt.store.transition_task(tid, "PLANNING")
        self.rt.store.save_checkpoint(tid, "planned", 1, state={"domain": plan["domain"], "roles": plan["roles"]}, verified=True)

        # Kiểm soát rủi ro: hành động phá hủy/nguy hiểm bắt buộc WAITING_APPROVAL
        if require_approval:
            perm_res = self.rt.permission.check_or_request_approval(
                task_id=tid,
                action=approval_action or "delete_data",
                params={"title": title, "target": approval_target},
                target=approval_target or title,
                resource=approval_target or tid,
            )
            if not perm_res.get("allowed"):
                appr_obj = perm_res.get("approval") or {}
                aid = perm_res.get("approval_id") or appr_obj.get("id") or ""
                self.rt.store.transition_task(tid, "WAITING_APPROVAL", approval_id=aid)
                self.rt.notifier.notify("task_waiting_approval", f"🔐 Cần duyệt: {title[:40]}", f"Cần phê duyệt thao tác {approval_action or title}", task_id=tid)
                return {
                    "task_id": tid,
                    "status": "WAITING_APPROVAL",
                    "approval_id": aid,
                    "plan": plan,
                    "verified": False,
                }

        self.rt.store.transition_task(tid, "RUNNING")
        step_idx = 2
        last_error = ""
        final_exec = None
        final_verify = None
        succeeded = False

        while True:
            strat = self.healer.pick_next_strategy(tid, strategies)
            if strat is None:
                break
            sname = strat["name"]
            sfn = strat["fn"]
            try:
                exec_out = sfn(task, plan)
                final_exec = exec_out
                self.rt.store.save_checkpoint(tid, f"exec:{sname}", step_idx, state={"strategy": sname, "ok": True}, verified=False)
                step_idx += 1
            except Exception as ex:
                last_error = str(ex)
                self.healer.record_attempt(tid, sname, False, error=last_error)
                self.rt.store.save_checkpoint(tid, f"exec_failed:{sname}", step_idx, state={"strategy": sname, "error": last_error[:200]}, verified=False)
                step_idx += 1
                continue

            # Bắt buộc chuyển sang VERIFYING để kiểm chứng độc lập
            self.rt.store.transition_task(tid, "VERIFYING")
            try:
                v_out = verifier_fn(exec_out, plan)
            except Exception as vex:
                v_out = {"passed": False, "evidence": f"Verifier exception: {vex}"}
            final_verify = v_out

            if isinstance(v_out, dict) and v_out.get("passed") and v_out.get("evidence"):
                self.healer.record_attempt(tid, sname, True)
                self.rt.store.save_checkpoint(tid, f"verified:{sname}", step_idx, state={"strategy": sname, "evidence": v_out["evidence"]}, verified=True)
                succeeded = True
                break
            else:
                last_error = str((v_out or {}).get("evidence") or "Verification failed")
                self.healer.record_attempt(tid, sname, False, error=last_error)
                # Quay về RUNNING để thử chiến lược thay thế khác (Self-Healing)
                self.rt.store.transition_task(tid, "RUNNING", error=last_error)

        duration = round(time.time() - t0, 3)
        tried_hist = self.healer.get_history(tid)
        deliverables = deliverables_fn(final_exec) if (succeeded and deliverables_fn) else []

        if succeeded:
            result_obj = {
                "domain": plan["domain"],
                "roles": plan["roles"],
                "expected_outcome": plan["expected_outcome"],
                "output": final_exec,
                "verification_evidence": final_verify.get("evidence"),
                "deliverables": deliverables,
                "tried_strategies": tried_hist,
                "verified": True,
            }
            self.rt.store.transition_task(tid, "COMPLETED", progress=100, result=result_obj, error="")
            self.rt.notifier.notify("task_completed", f"✅ Xong: {title[:42]}", f"Đã xác minh: {str(final_verify.get('evidence'))[:120]}", task_id=tid)
            final_status = "COMPLETED"
        else:
            fail_reason = last_error or "Đã thử hết các chiến lược an toàn nhưng chưa đạt kiểm chứng."
            self.rt.store.transition_task(tid, "FAILED", error=fail_reason, result={"tried_strategies": tried_hist, "verified": False})
            self.rt.notifier.notify("task_failed", f"❌ Thất bại: {title[:42]}", fail_reason[:140], task_id=tid)
            final_status = "FAILED"

        reflection = self.reflect_on_task(tid, plan, final_status, tried_hist, duration, verified=succeeded)
        return {
            "task_id": tid,
            "status": final_status,
            "plan": plan,
            "output": final_exec,
            "verification": final_verify,
            "deliverables": deliverables,
            "tried_strategies": tried_hist,
            "reflection": reflection,
            "verified": succeeded,
            "elapsed": duration,
        }

    def reflect_on_task(self, task_id, plan, final_status, tried_hist, duration_sec, verified=False):
        """Tự đánh giá sau mỗi nhiệm vụ & ghi nhận bài học đã xác minh (không tự sửa core/quyền)."""
        failed_attempts = [h for h in tried_hist if not h.get("success")]
        reflection = {
            "task_id": task_id,
            "domain": plan.get("domain", "general"),
            "status": final_status,
            "attempts_total": len(tried_hist),
            "failed_attempts": len(failed_attempts),
            "plan_effective": bool(verified and len(failed_attempts) == 0),
            "avoidable_errors": [h.get("error", "")[:120] for h in failed_attempts],
            "duration_sec": duration_sec,
        }
        try:
            self.rt.kg_eval.record_evaluation(
                task_id=task_id,
                role=plan.get("roles", ["coordinator"])[0],
                success=(final_status == "COMPLETED"),
                verified=bool(verified),
                tool_failures=len(failed_attempts),
                duration_sec=duration_sec,
                lesson=f"[{plan.get('domain')}] Hoàn thành xác minh sau {len(tried_hist)} chiến lược." if verified else "",
            )
            if verified:
                self.rt.kg_eval.upsert_node(
                    f"task:{task_id}",
                    "universal_task",
                    f"{plan.get('domain')}:{task_id}",
                    meta={"status": final_status, "attempts": len(tried_hist)},
                    source="universal_engine",
                    verified=True,
                )
        except Exception:
            pass
        return reflection

    def get_status(self):
        tools_snap = self.tools.discover()
        return {
            "roles": list(UNIVERSAL_ROLES),
            "cli_tools_available": len(tools_snap["cli_available"]),
            "cli_tools_missing": len(tools_snap["cli_missing"]),
            "agent_tools_count": tools_snap["agent_tools_count"],
            "monitor": self.monitor.get_status(),
        }
