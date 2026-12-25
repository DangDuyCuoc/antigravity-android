#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Worker Manager for Free AI Pro Max V3.
- Cứng tối đa 2 workers (MAX_WORKERS = 2), không bao giờ tạo vượt quá.
- Heartbeat, timeout, khóa tài nguyên chống 2 worker sửa cùng 1 file/tài nguyên.
- Tự giảm mức đồng thời xuống 1 khi RAM khả dụng Android thấp (<600 MB).
- Backpressure khi hàng đợi đầy; tiết kiệm CPU/pin bằng Event.wait().
"""

import os
import time
import threading

HARD_MAX_WORKERS = 2
LOW_RAM_THRESHOLD_MB = 600


def read_mem_available_mb():
    """Đọc MemAvailable từ /proc/meminfo trên Android/Linux. Trả None nếu không đọc được."""
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    kb = int(line.split()[1])
                    return round(kb / 1024.0, 1)
    except Exception:
        return None
    return None


class WorkerManager:
    def __init__(
        self,
        store,
        execute_fn,
        recovery=None,
        event_bus=None,
        audit=None,
        max_workers=HARD_MAX_WORKERS,
        poll_interval=0.5,
        heartbeat_timeout_sec=90.0,
        low_ram_mb=LOW_RAM_THRESHOLD_MB,
    ):
        self.store = store
        self.execute_fn = execute_fn
        self.recovery = recovery
        self.event_bus = event_bus
        self.audit = audit
        # Ép trần cứng <= 2 workers theo thiết kế cố định
        self.max_workers = max(1, min(HARD_MAX_WORKERS, int(max_workers)))
        self.poll_interval = max(0.05, float(poll_interval))
        self.heartbeat_timeout_sec = max(5.0, float(heartbeat_timeout_sec))
        self.low_ram_mb = float(low_ram_mb)

        self._stop_event = threading.Event()
        self._wakeup = threading.Event()
        self._lock = threading.RLock()
        self._threads = {}
        self._workers = {}  # worker_id -> info dict
        self._busy_resources = set()
        self._running = False

    def effective_concurrency(self):
        """Tự hạ về 1 worker khi RAM khả dụng thấp."""
        avail = read_mem_available_mb()
        if avail is not None and avail < self.low_ram_mb:
            return 1
        return self.max_workers

    def notify_work_available(self):
        self._wakeup.set()

    def start(self):
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._running = True
            for i in range(1, self.max_workers + 1):
                wid = f"worker-{i}"
                self._workers[wid] = {
                    "id": wid,
                    "slot": i,
                    "state": "idle",
                    "current_task_id": None,
                    "resource_key": "",
                    "heartbeat_ts": time.time(),
                    "tasks_processed": 0,
                    "last_error": "",
                }
                t = threading.Thread(target=self._worker_loop, args=(wid, i), name=f"promax-{wid}", daemon=True)
                self._threads[wid] = t
                t.start()
        if self.event_bus:
            self.event_bus.publish("worker_status", self.get_status())

    def stop(self, timeout=3.0):
        with self._lock:
            self._running = False
            self._stop_event.set()
            self._wakeup.set()
            threads = list(self._threads.values())
        for t in threads:
            try:
                t.join(timeout=timeout)
            except Exception:
                pass
        with self._lock:
            for w in self._workers.values():
                w["state"] = "stopped"
                w["current_task_id"] = None
            self._busy_resources.clear()

    def _active_worker_count_locked(self):
        return sum(1 for w in self._workers.values() if w["state"] == "busy")

    def _worker_loop(self, worker_id, slot_index):
        while not self._stop_event.is_set():
            with self._lock:
                self._workers[worker_id]["heartbeat_ts"] = time.time()

            # Giảm tải RAM thấp: nếu effective_concurrency == 1 thì worker-2 nghỉ chờ
            if slot_index > self.effective_concurrency():
                with self._lock:
                    self._workers[worker_id]["state"] = "throttled_low_ram"
                self._wakeup.wait(timeout=max(1.0, self.poll_interval * 4))
                self._wakeup.clear()
                continue

            with self._lock:
                if self._active_worker_count_locked() >= self.effective_concurrency():
                    can_claim = False
                else:
                    can_claim = True
                busy_res_snapshot = set(self._busy_resources)

            task = None
            if can_claim:
                task = self.store.claim_next_runnable_task(worker_id, busy_resources=busy_res_snapshot)

            if not task:
                with self._lock:
                    self._workers[worker_id]["state"] = "idle"
                    self._workers[worker_id]["current_task_id"] = None
                    self._workers[worker_id]["resource_key"] = ""
                self._wakeup.wait(timeout=self.poll_interval)
                self._wakeup.clear()
                continue

            rkey = task.get("resource_key") or ""
            with self._lock:
                self._workers[worker_id]["state"] = "busy"
                self._workers[worker_id]["current_task_id"] = task["id"]
                self._workers[worker_id]["resource_key"] = rkey
                self._workers[worker_id]["heartbeat_ts"] = time.time()
                if rkey:
                    self._busy_resources.add(rkey)

            if self.event_bus:
                self.event_bus.publish("worker_status", self.get_status())

            try:
                self.execute_fn(task, worker_id, lambda: self.beat(worker_id))
                with self._lock:
                    self._workers[worker_id]["tasks_processed"] += 1
                    self._workers[worker_id]["last_error"] = ""
            except Exception as ex:
                with self._lock:
                    self._workers[worker_id]["last_error"] = str(ex)[:200]
                if self.audit:
                    self.audit.log("worker_exception", actor=worker_id, task_id=task["id"], status="error", details={"error": str(ex)[:200]})
            finally:
                with self._lock:
                    if rkey:
                        self._busy_resources.discard(rkey)
                    self._workers[worker_id]["state"] = "idle"
                    self._workers[worker_id]["current_task_id"] = None
                    self._workers[worker_id]["resource_key"] = ""
                    self._workers[worker_id]["heartbeat_ts"] = time.time()
                if self.event_bus:
                    self.event_bus.publish("worker_status", self.get_status())

    def beat(self, worker_id):
        with self._lock:
            if worker_id in self._workers:
                self._workers[worker_id]["heartbeat_ts"] = time.time()

    def check_heartbeats(self):
        """Phát hiện worker bị treo/mất heartbeat quá ngưỡng và khôi phục task."""
        now = time.time()
        dead = []
        with self._lock:
            for wid, w in self._workers.items():
                if w["state"] == "busy" and (now - float(w["heartbeat_ts"])) > self.heartbeat_timeout_sec:
                    dead.append(wid)
        recovered = []
        if dead and self.recovery is not None:
            for wid in dead:
                recovered.extend(self.recovery.recover_dead_worker_tasks(wid))
        return {"dead_workers": dead, "recovered_tasks": recovered}

    def get_status(self):
        avail_mb = read_mem_available_mb()
        with self._lock:
            workers_list = [dict(v) for v in self._workers.values()]
            return {
                "running": self._running,
                "max_workers": self.max_workers,
                "effective_concurrency": self.effective_concurrency(),
                "ram_available_mb": avail_mb,
                "busy_resources": sorted(self._busy_resources),
                "workers": workers_list,
            }
