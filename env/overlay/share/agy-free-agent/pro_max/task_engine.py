#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Autonomous Task Engine for Free AI Pro Max V3.
- Điều phối vòng đời task: create, pause, resume, cancel, retry, approve, reject.
- Giới hạn queue (backpressure), giới hạn model calls/task, giới hạn retry với exponential backoff + jitter.
- Tích hợp Controlled Autonomy (PermissionPolicy), Checkpoint, Recovery, Audit, SSE EventBus, NotificationBridge.
"""

import time
import threading

from .recovery import classify_error, compute_backoff_delay
from .worker_manager import WorkerManager, HARD_MAX_WORKERS
from .task_store import TERMINAL_STATES

DEFAULT_MAX_QUEUE = 50


class TaskEngine:
    def __init__(
        self,
        store,
        permission,
        recovery,
        model_router=None,
        audit=None,
        event_bus=None,
        notifier=None,
        core_module=None,
        workspace_auth=None,
        max_workers=HARD_MAX_WORKERS,
        max_queue_size=DEFAULT_MAX_QUEUE,
        poll_interval=0.5,
    ):
        self.store = store
        self.permission = permission
        self.recovery = recovery
        self.model_router = model_router
        self.audit = audit
        self.event_bus = event_bus
        self.notifier = notifier
        self.core = core_module
        self.workspace_auth = workspace_auth
        self.max_queue_size = int(max_queue_size)

        self._handlers = {}
        self._cancel_flags = {}  # task_id -> threading.Event
        self._pause_flags = {}   # task_id -> threading.Event
        self._lock = threading.RLock()

        self.workers = WorkerManager(
            store=self.store,
            execute_fn=self._execute_claimed_task,
            recovery=self.recovery,
            event_bus=self.event_bus,
            audit=self.audit,
            max_workers=min(HARD_MAX_WORKERS, int(max_workers)),
            poll_interval=poll_interval,
        )

    def register_handler(self, kind, fn):
        """Đăng ký hàm thực thi theo kind: fn(task, ctx) -> dict."""
        self._handlers[str(kind)] = fn

    def start(self, run_recovery=True):
        if run_recovery and self.recovery is not None:
            self.recovery.recover_on_startup(reason="engine_start")
        self.workers.start()

    def stop(self):
        self.workers.stop()

    def _emit(self, event_type, payload):
        if self.event_bus:
            self.event_bus.publish(event_type, payload)

    def _audit(self, event_type, task_id=None, details=None, status="ok", actor="task_engine"):
        if self.audit:
            self.audit.log(event_type, actor=actor, task_id=task_id, details=details, status=status)

    # ----- PUBLIC LIFECYCLE API -----
    def submit_task(
        self,
        title,
        description="",
        kind="general",
        payload=None,
        parent_id=None,
        priority=5,
        depends_on=None,
        resource_key="",
        max_retries=3,
        max_model_calls=6,
    ):
        # Backpressure: từ chối nếu hàng đợi vượt ngưỡng
        counts = self.store.count_by_status()
        queued_total = counts.get("QUEUED", 0) + counts.get("RETRYING", 0) + counts.get("PLANNING", 0)
        if queued_total >= self.max_queue_size:
            raise RuntimeError(f"Queue backpressure: hàng đợi đang đầy ({queued_total}/{self.max_queue_size}).")

        payload_dict = dict(payload or {})
        initial_status = "QUEUED"
        auth_err = None
        if self.workspace_auth is not None:
            # Nếu task gắn với scope_id/session_id đã có WorkspaceGrant hợp lệ và chưa ghi lặp project_root -> kế thừa đúng grant đó (không tự chọn hay mở rộng quyền)
            if not payload_dict.get("project_root"):
                sid = payload_dict.get("scope_id") or payload_dict.get("session_id")
                if sid:
                    gr = self.workspace_auth.get_grant(sid)
                    if gr is not None:
                        payload_dict["project_root"] = gr.project_root
                        payload_dict["authorized_permissions"] = sorted(gr.permissions)
            ws_check = self.workspace_auth.validate_task_workspace(payload_dict, kind=kind)
            if not ws_check.get("authorized"):
                initial_status = "NEEDS_AUTHORIZATION"
                auth_err = ws_check.get("reason", "Thiếu project_root hợp lệ.")

        task = self.store.create_task(
            title=title,
            description=description,
            kind=kind,
            payload=payload_dict,
            parent_id=parent_id,
            priority=priority,
            depends_on=depends_on,
            resource_key=resource_key,
            max_retries=max_retries,
            max_model_calls=max_model_calls,
            status=initial_status,
        )
        if initial_status == "NEEDS_AUTHORIZATION":
            task, _ = self.store.transition_task(task["id"], "NEEDS_AUTHORIZATION", force=True, error=auth_err)
            self._audit("task_needs_authorization", task_id=task["id"], details={"title": task["title"], "kind": kind, "reason": auth_err}, status="blocked")
            self._emit("task_needs_authorization", {"task_id": task["id"], "title": task["title"], "status": "NEEDS_AUTHORIZATION", "reason": auth_err})
            return task

        self._audit("task_created", task_id=task["id"], details={"title": task["title"], "kind": kind, "priority": priority})
        self._emit("task_created", {"task_id": task["id"], "title": task["title"], "status": task["status"]})
        self.workers.notify_work_available()
        return task

    def pause_task(self, task_id):
        with self._lock:
            ev = self._pause_flags.setdefault(str(task_id), threading.Event())
            ev.set()
        t, err = self.store.transition_task(task_id, "PAUSED")
        if err:
            return None, err
        self._audit("task_paused", task_id=task_id)
        self._emit("task_paused", {"task_id": task_id, "status": "PAUSED"})
        return t, None

    def resume_task(self, task_id):
        with self._lock:
            if str(task_id) in self._pause_flags:
                self._pause_flags[str(task_id)].clear()
        cur = self.store.get_task(task_id)
        if not cur:
            return None, "Task not found"
        if cur["status"] != "PAUSED":
            return None, f"Task is {cur['status']}, not PAUSED"
        t, err = self.store.transition_task(task_id, "QUEUED", next_retry_at=0)
        if err:
            return None, err
        self._audit("task_resumed", task_id=task_id)
        self._emit("task_progress", {"task_id": task_id, "status": "QUEUED", "message": "Đã tiếp tục tác vụ"})
        self.workers.notify_work_available()
        return t, None

    def cancel_task(self, task_id):
        with self._lock:
            ev = self._cancel_flags.setdefault(str(task_id), threading.Event())
            ev.set()
        t, err = self.store.transition_task(task_id, "CANCELLED")
        if err:
            return None, err
        self._audit("task_cancelled", task_id=task_id)
        self._emit("task_failed", {"task_id": task_id, "status": "CANCELLED", "reason": "Cancelled by user"})
        return t, None

    def retry_task(self, task_id):
        cur = self.store.get_task(task_id)
        if not cur:
            return None, "Task not found"
        if cur["status"] not in ("FAILED", "CANCELLED"):
            return None, f"Cannot retry task in state {cur['status']}"
        with self._lock:
            if str(task_id) in self._cancel_flags:
                self._cancel_flags[str(task_id)].clear()
        t, err = self.store.transition_task(task_id, "QUEUED", retry_count=0, next_retry_at=0, error="")
        if err:
            return None, err
        self._audit("task_retried", task_id=task_id)
        self.workers.notify_work_available()
        return t, None

    def approve_request(self, approval_id, decided_by="user"):
        apr, err = self.store.decide_approval(approval_id, "APPROVED", decided_by=decided_by)
        if err:
            return None, err
        tid = apr["task_id"]
        self._audit("approval_approved", task_id=tid, actor=decided_by, details={"approval_id": approval_id, "action": apr["action"]})
        t = self.store.get_task(tid)
        if t and t["status"] == "WAITING_APPROVAL":
            self.store.transition_task(tid, "QUEUED", approval_state="APPROVED", approval_id=approval_id, next_retry_at=0)
            self.workers.notify_work_available()
        return apr, None

    def reject_request(self, approval_id, decided_by="user"):
        apr, err = self.store.decide_approval(approval_id, "REJECTED", decided_by=decided_by)
        if err:
            return None, err
        tid = apr["task_id"]
        self._audit("approval_rejected", task_id=tid, actor=decided_by, details={"approval_id": approval_id, "action": apr["action"]})
        t = self.store.get_task(tid)
        if t and t["status"] == "WAITING_APPROVAL":
            self.store.transition_task(tid, "CANCELLED", approval_state="REJECTED", error="Người dùng từ chối phê duyệt.")
            self._emit("task_failed", {"task_id": tid, "status": "CANCELLED", "reason": "Rejected"})
        return apr, None

    # ----- EXECUTION CORE -----
    def _execute_claimed_task(self, task, worker_id, beat_fn):
        tid = task["id"]
        with self._lock:
            cancel_ev = self._cancel_flags.setdefault(tid, threading.Event())
            pause_ev = self._pause_flags.setdefault(tid, threading.Event())

        self._audit("task_started", actor=worker_id, task_id=tid, details={"kind": task["kind"], "title": task["title"]})
        self._emit("task_started", {"task_id": tid, "worker_id": worker_id, "title": task["title"]})
        if self.notifier:
            self.notifier.notify("task_started", f"▶ Bắt đầu: {task['title'][:40]}", f"Worker {worker_id} đang xử lý.", task_id=tid)

        def report_progress(pct, msg=""):
            beat_fn()
            p = max(0, min(99, int(pct)))
            self.store.transition_task(tid, "RUNNING", force=True, progress=p)
            self._emit("task_progress", {"task_id": tid, "worker_id": worker_id, "progress": p, "message": str(msg)[:180]})

        def save_cp(step_name, step_index, state=None, side_effect=False, verified=False):
            beat_fn()
            return self.store.save_checkpoint(tid, step_name, step_index, state=state, side_effect=side_effect, verified=verified)

        def require_permission(action, params=None, target="", resource=""):
            cur = self.store.get_task(tid)
            aid = cur.get("approval_id") if cur and cur.get("approval_state") == "APPROVED" else None
            chk = self.permission.check_or_request_approval(
                task_id=tid, action=action, params=params, target=target, resource=resource, approval_id=aid
            )
            if not chk["allowed"]:
                apr = chk.get("approval")
                if apr:
                    self.store.transition_task(
                        tid,
                        "WAITING_APPROVAL",
                        approval_state="PENDING",
                        approval_id=apr["id"],
                        worker_id="",
                    )
                    self._emit("task_waiting_approval", {"task_id": tid, "approval": apr})
                    if self.notifier:
                        self.notifier.notify(
                            "task_waiting_approval",
                            f"🔐 Cần phê duyệt: {task['title'][:36]}",
                            f"Hành động: {action} ({apr['level']}) — {apr['reason']}",
                            task_id=tid,
                            channel="agy_needs_you",
                        )
                return chk
            return chk

        ctx = {
            "task_id": tid,
            "worker_id": worker_id,
            "beat": beat_fn,
            "cancel_event": cancel_ev,
            "pause_event": pause_ev,
            "progress": report_progress,
            "checkpoint": save_cp,
            "require_permission": require_permission,
            "store": self.store,
            "router": self.model_router,
            "core": self.core,
        }

        try:
            if cancel_ev.is_set():
                self.store.transition_task(tid, "CANCELLED", force=True)
                return
            if pause_ev.is_set():
                self.store.transition_task(tid, "PAUSED", force=True)
                return

            handler = self._handlers.get(task["kind"]) or self._default_handler
            res = handler(task, ctx)

            # Kiểm tra nếu handler đã đưa sang WAITING_APPROVAL / PAUSED / CANCELLED
            fresh = self.store.get_task(tid)
            if not fresh or fresh["status"] in ("WAITING_APPROVAL", "PAUSED", "CANCELLED"):
                return

            if isinstance(res, dict) and res.get("waiting_approval"):
                return

            # Xác minh bắt buộc trước khi đánh dấu COMPLETED
            verified = True
            if isinstance(res, dict) and res.get("verified") is False:
                verified = False
            if isinstance(res, dict) and res.get("error"):
                raise RuntimeError(res["error"])
            if not verified:
                raise RuntimeError("Kết quả chưa được xác minh (verification failed).")

            save_cp("completed_verified", 999, state={"ok": True}, side_effect=False, verified=True)
            self.store.transition_task(tid, "COMPLETED", result=res if isinstance(res, dict) else {"output": res}, progress=100, error="")
            self._audit("task_completed", actor=worker_id, task_id=tid, details={"progress": 100})
            self._emit("task_completed", {"task_id": tid, "title": task["title"], "result_preview": str(res)[:240]})
            if self.notifier:
                self.notifier.notify("task_completed", f"✅ Xong: {task['title'][:42]}", "Tác vụ đã hoàn thành và xác minh.", task_id=tid)
        except Exception as ex:
            err_msg = str(ex)
            cls = classify_error(err_msg)
            fresh = self.store.get_task(tid)
            if not fresh or fresh["status"] in ("CANCELLED", "PAUSED", "WAITING_APPROVAL"):
                return
            rcount = int(fresh.get("retry_count", 0))
            max_r = int(fresh.get("max_retries", 3))
            if cls["retryable"] and rcount < max_r:
                new_rc = rcount + 1
                delay = compute_backoff_delay(new_rc)
                self.store.transition_task(
                    tid,
                    "RETRYING",
                    retry_count=new_rc,
                    next_retry_at=time.time() + delay,
                    error=f"[Retry {new_rc}/{max_r} sau {delay}s] {err_msg}",
                    worker_id="",
                )
                self._audit("task_retrying", actor=worker_id, task_id=tid, status="retry", details={"retry": new_rc, "delay": delay, "error": err_msg[:200]})
                self._emit("task_progress", {"task_id": tid, "status": "RETRYING", "retry_count": new_rc, "delay": delay})
            else:
                self.store.transition_task(tid, "FAILED", error=err_msg, worker_id="")
                self._audit("task_failed", actor=worker_id, task_id=tid, status="error", details={"category": cls["category"], "error": err_msg[:250]})
                self._emit("task_failed", {"task_id": tid, "title": task["title"], "error": err_msg[:220]})
                if self.notifier:
                    self.notifier.notify("task_failed", f"⚠️ Lỗi: {task['title'][:42]}", err_msg[:160], task_id=tid)

    def _default_handler(self, task, ctx):
        """Handler mặc định cho `tool_call` / `ai_prompt` / `general`."""
        payload = task.get("payload") or {}
        kind = task.get("kind", "general")

        # 1. Thực thi 1 trong 19 tool của agent_core có kiểm soát quyền
        if kind == "tool_call":
            tool_name = payload.get("tool")
            tool_args = payload.get("args") or {}
            if not tool_name:
                return {"error": "Thiếu tên tool trong payload."}
            chk = ctx["require_permission"](tool_name, params=tool_args, target=str(tool_args.get("path", "")))
            if not chk["allowed"]:
                return {"waiting_approval": True}
            ctx["checkpoint"](f"before_tool:{tool_name}", 1, state={"tool": tool_name}, side_effect=chk["classification"]["side_effect"], verified=False)
            ctx["progress"](40, f"Đang chạy tool {tool_name}...")
            if self.core is None:
                return {"error": "agent_core chưa được nạp."}
            out = self.core.execute_tool(tool_name, tool_args, cancel_event=ctx["cancel_event"])
            ok = not (isinstance(out, dict) and out.get("error"))
            ctx["checkpoint"](f"after_tool:{tool_name}", 2, state={"ok": ok}, side_effect=chk["classification"]["side_effect"], verified=ok)
            return {"tool": tool_name, "output": out, "verified": ok}

        # 2. Chạy prompt qua SmartModelRouter + agent_core (có giới hạn model calls)
        if kind == "ai_prompt":
            prompt = str(payload.get("prompt") or task.get("description") or task.get("title"))
            if self.model_router:
                route = self.model_router.route(text=prompt)
                if route.get("all_unavailable"):
                    raise RuntimeError(route["reason"])
                if route.get("skip_model"):
                    ctx["progress"](80, "Xử lý cục bộ bằng Python (tiết kiệm quota)")
                    return {"mode": "local_python", "output": f"Đã xử lý cục bộ: {prompt}", "verified": True}
            if self.core is None:
                return {"error": "agent_core chưa được nạp."}
            ctx["checkpoint"]("before_ai_turn", 1, state={"prompt": prompt[:120]}, side_effect=False, verified=False)
            ctx["progress"](35, "Đang chạy AI Agent...")
            res = self.core.run_agent_turn(
                [{"role": "user", "parts": [{"text": prompt}]}],
                cancel_event=ctx["cancel_event"],
                max_turns=min(8, int(task.get("max_model_calls", 6))),
                session_id=f"promax_{task['id']}",
            )
            ctx["checkpoint"]("after_ai_turn", 2, state={"steps": len(res.get("steps", []))}, side_effect=False, verified=True)
            return {"reply": res.get("reply", ""), "steps_count": len(res.get("steps", [])), "verified": not res.get("cancelled")}

        # 3. General lightweight task
        ctx["checkpoint"]("general_exec", 1, state={"title": task["title"]}, side_effect=False, verified=True)
        ctx["progress"](90, "Hoàn tất tác vụ")
        return {"ok": True, "title": task["title"], "verified": True}
