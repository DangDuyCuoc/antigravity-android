#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Persistent Task Scheduler for Free AI Pro Max V3.
- Lưu lịch trong SQLite (`schedules`).
- Hỗ trợ: one_time, scheduled, recurring, conditional, dependency.
- Tiết kiệm pin: 1 thread nhẹ ngủ bằng Event.wait(interval), không tạo task trùng.
"""

import time
import threading


class TaskScheduler:
    def __init__(self, store, task_engine, check_interval=5.0, audit=None, condition_eval=None):
        self.store = store
        self.task_engine = task_engine
        self.check_interval = max(0.2, float(check_interval))
        self.audit = audit
        self.condition_eval = condition_eval
        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.RLock()

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="promax-scheduler", daemon=True)
            self._thread.start()

    def stop(self, timeout=2.0):
        self._stop_event.set()
        t = self._thread
        if t and t.is_alive():
            try:
                t.join(timeout=timeout)
            except Exception:
                pass

    def _loop(self):
        while not self._stop_event.is_set():
            try:
                self.tick_once()
            except Exception:
                pass
            self._stop_event.wait(timeout=self.check_interval)

    def _is_condition_met(self, cond):
        if not cond:
            return True
        if callable(self.condition_eval):
            return bool(self.condition_eval(cond))
        return True

    def tick_once(self):
        """Kiểm tra 1 vòng các lịch đến hạn và sinh task (chống tạo trùng)."""
        now = time.time()
        triggered = []
        schedules = self.store.list_schedules(enabled_only=True)
        for sch in schedules:
            # Kiểm tra dependency task nếu có
            dep_tid = sch.get("depends_on_task_id") or ""
            if dep_tid:
                dep_task = self.store.get_task(dep_tid)
                if not dep_task or dep_task["status"] != "COMPLETED":
                    continue

            # Kiểm tra đến giờ chưa
            if float(sch.get("next_run_at") or 0) > now:
                continue

            # Chống tạo task trùng nếu task sinh lần trước vẫn đang chạy/chờ
            last_tid = sch.get("last_task_id") or ""
            if last_tid:
                lt = self.store.get_task(last_tid)
                if lt and lt["status"] in ("QUEUED", "PLANNING", "RUNNING", "RETRYING", "WAITING_APPROVAL"):
                    continue

            # Kiểm tra điều kiện (conditional)
            if not self._is_condition_met(sch.get("condition")):
                continue

            tpl = sch.get("task_template") or {}
            t = self.task_engine.submit_task(
                title=tpl.get("title") or sch["name"],
                description=tpl.get("description", ""),
                kind=tpl.get("kind", "general"),
                payload=tpl.get("payload", {}),
                priority=int(tpl.get("priority", 5)),
                resource_key=tpl.get("resource_key", ""),
                max_retries=int(tpl.get("max_retries", 2)),
            )
            if not t:
                continue

            kind = sch.get("kind", "one_time")
            interval = float(sch.get("interval_sec") or 0)
            misfired = (now - float(sch.get("next_run_at") or now)) > max(interval, 60.0) if interval > 0 else False
            if kind == "recurring" and interval > 0:
                # Misfire coalescing: nếu Android ngủ/dừng lâu quá nhiều chu kỳ, chỉ chạy gom 1 lần và đặt mốc mới từ hiện tại
                self.store.mark_schedule_triggered(sch["id"], t["id"], disable=False, next_run_at=now + interval)
            else:
                self.store.mark_schedule_triggered(sch["id"], t["id"], disable=True)

            if self.audit:
                self.audit.log("schedule_triggered", task_id=t["id"], details={"schedule_id": sch["id"], "kind": kind, "misfire_coalesced": misfired})
            triggered.append({"schedule_id": sch["id"], "task_id": t["id"], "misfire_coalesced": misfired})
        return triggered

    def add_schedule(self, name, kind, task_template, run_at=0, interval_sec=0, condition=None, depends_on_task_id=""):
        return self.store.create_schedule(
            name=name,
            kind=kind,
            task_template=task_template,
            run_at=run_at,
            interval_sec=interval_sec,
            condition=condition,
            depends_on_task_id=depends_on_task_id,
        )
