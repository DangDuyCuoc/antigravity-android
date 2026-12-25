#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Checkpoint, Error Classification, Backoff & Crash Recovery for Free AI Pro Max V3.
- Phân loại lỗi: auth/permission (không retry) vs network/provider/transient (retry có backoff + jitter).
- Startup recovery: phát hiện task RUNNING bị ngắt đột ngột do kill/restart -> đưa sang RECOVERING ->
  đọc checkpoint cuối -> nếu bước có side_effect chưa verified thì KHÔNG tự chạy lại mù quáng (chuyển PAUSED/WAITING_APPROVAL).
"""

import re
import time
import random

# Các lỗi tuyệt đối KHÔNG retry
NON_RETRYABLE_PATTERNS = re.compile(
    r"(?i)(401|403|unauthorized|forbidden|invalid.?api.?key|permission denied|approval|invalid transition|not found|syntaxerror|valueerror)"
)

TRANSIENT_PATTERNS = re.compile(
    r"(?i)(429|500|502|503|504|timeout|timed out|connection|network|temporarily unavailable|rate limit|reset by peer|broken pipe|sqlite.*locked)"
)


def classify_error(err_text):
    s = str(err_text or "")
    if NON_RETRYABLE_PATTERNS.search(s):
        return {"category": "auth_or_permission", "retryable": False}
    if TRANSIENT_PATTERNS.search(s):
        return {"category": "transient_network_or_provider", "retryable": True}
    return {"category": "runtime_error", "retryable": True}


def compute_backoff_delay(retry_count, base_sec=2.0, cap_sec=120.0, jitter_ratio=0.25):
    """Exponential backoff + jitter nhẹ."""
    exp = min(cap_sec, float(base_sec) * (2 ** max(0, int(retry_count) - 1)))
    jitter = exp * random.uniform(-jitter_ratio, jitter_ratio)
    return round(max(0.5, exp + jitter), 2)


class RecoveryManager:
    def __init__(self, store, audit=None, event_bus=None, notifier=None):
        self.store = store
        self.audit = audit
        self.event_bus = event_bus
        self.notifier = notifier
        self.last_recovery_info = {"ts": 0, "recovered_count": 0, "paused_for_verify": 0, "details": []}

    def recover_on_startup(self, reason="server_restart"):
        """
        Gọi khi Pro Max khởi động (sau restart server / process bị kill / Android mở lại app).
        Tìm tất cả task đang kẹt ở RUNNING hoặc RECOVERING không còn worker sống.
        """
        stuck = self.store.list_tasks(status="RUNNING", limit=100) + self.store.list_tasks(status="RECOVERING", limit=100)
        recovered = []
        paused_verify = []

        for t in stuck:
            tid = t["id"]
            self.store.transition_task(tid, "RECOVERING", force=True, worker_id="")
            cps = self.store.get_checkpoints(tid)
            last_cp = cps[-1] if cps else None

            if last_cp and last_cp.get("side_effect") and not last_cp.get("verified"):
                # Bước cuối có tác dụng phụ chưa được xác minh -> KHÔNG tự chạy lại mù quáng!
                note = f"Phục hồi sau {reason}: bước '{last_cp['step_name']}' có tác dụng phụ chưa xác minh, tạm dừng để tránh chạy lặp 2 lần."
                self.store.transition_task(tid, "PAUSED", force=True, error=note)
                paused_verify.append({"task_id": tid, "step": last_cp["step_name"], "action": "paused_for_verify"})
                if self.audit:
                    self.audit.log("task_recovery_paused", task_id=tid, details={"reason": reason, "checkpoint": last_cp["step_name"]})
                if self.event_bus:
                    self.event_bus.publish("task_paused", {"task_id": tid, "reason": note})
            else:
                # Bước an toàn -> đưa về QUEUED để worker tiếp tục từ checkpoint
                self.store.transition_task(tid, "QUEUED", force=True, worker_id="", next_retry_at=0)
                recovered.append({"task_id": tid, "from_step": last_cp["step_index"] if last_cp else 0, "action": "requeued"})
                if self.audit:
                    self.audit.log("task_recovered", task_id=tid, details={"reason": reason, "from_step": last_cp["step_index"] if last_cp else 0})
                if self.event_bus:
                    self.event_bus.publish("task_recovered", {"task_id": tid, "reason": reason})

        self.last_recovery_info = {
            "ts": time.time(),
            "reason": reason,
            "recovered_count": len(recovered),
            "paused_for_verify": len(paused_verify),
            "details": recovered + paused_verify,
        }
        if (recovered or paused_verify) and self.notifier:
            self.notifier.notify(
                "task_recovered",
                "🔄 Pro Max khôi phục tác vụ",
                f"Đã phục hồi {len(recovered)} tác vụ, tạm dừng xác minh {len(paused_verify)} tác vụ.",
            )
        return self.last_recovery_info

    def recover_dead_worker_tasks(self, dead_worker_id):
        """Khôi phục task bị bỏ dở nếu một worker mất heartbeat."""
        running = self.store.list_tasks(status="RUNNING", limit=50)
        affected = []
        for t in running:
            if t.get("worker_id") == str(dead_worker_id):
                tid = t["id"]
                self.store.transition_task(tid, "RECOVERING", force=True, worker_id="")
                cps = self.store.get_checkpoints(tid)
                last_cp = cps[-1] if cps else None
                if last_cp and last_cp.get("side_effect") and not last_cp.get("verified"):
                    self.store.transition_task(tid, "PAUSED", force=True, error=f"Worker {dead_worker_id} mất heartbeat ở bước có tác dụng phụ.")
                else:
                    self.store.transition_task(tid, "QUEUED", force=True, worker_id="", next_retry_at=0)
                affected.append(tid)
                if self.event_bus:
                    self.event_bus.publish("task_recovered", {"task_id": tid, "dead_worker": dead_worker_id})
        return affected
