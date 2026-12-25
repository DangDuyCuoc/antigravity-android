#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Health Monitor for Free AI Pro Max V3.
Kiểm tra: HTTP, SSE, Task Engine, SQLite DB, Workers, Providers, Context Engine, Memory V2, Notification, RAM, Disk.
Chạy theo yêu cầu (on-demand) hoặc cache ngắn (10s) để không hao pin Android.
"""

import os
import time
import shutil
import threading

from .worker_manager import read_mem_available_mb


def _read_mem_total_mb():
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        return None
    return None


class HealthMonitor:
    def __init__(self, runtime, cache_ttl_sec=10.0):
        self.runtime = runtime
        self.cache_ttl_sec = float(cache_ttl_sec)
        self._lock = threading.Lock()
        self._last_ts = 0.0
        self._last_report = None

    def check(self, force=False):
        now = time.time()
        with self._lock:
            if not force and self._last_report and (now - self._last_ts) < self.cache_ttl_sec:
                return dict(self._last_report)

        rt = self.runtime
        checks = {}

        # 1. Task DB
        try:
            sv = rt.store.get_schema_version()
            counts = rt.store.count_by_status()
            checks["database"] = {"ok": sv >= 1, "schema_version": sv, "task_counts": counts}
        except Exception as ex:
            checks["database"] = {"ok": False, "error": str(ex)[:150]}

        # 2. Workers & Heartbeat
        ws = rt.engine.workers.get_status()
        hb = rt.engine.workers.check_heartbeats()
        checks["workers"] = {
            "ok": ws["running"],
            "max_workers": ws["max_workers"],
            "effective_concurrency": ws["effective_concurrency"],
            "dead_recovered": len(hb.get("recovered_tasks", [])),
        }

        # 3. SSE EventBus
        checks["sse"] = {"ok": True, "subscribers": rt.event_bus.subscriber_count()}

        # 4. Providers / Router
        rs = rt.router.get_status()
        any_prov = any(v.get("available") for v in rs.get("providers", {}).values())
        checks["providers"] = {"ok": any_prov, "fallback_order": rs["fallback_order"]}

        # 5. Context Engine & Memory V2
        if rt.core is not None and hasattr(rt.core, "context_engine"):
            try:
                ep = rt.core.context_engine.episodic_db.count()
                checks["context_memory_v2"] = {"ok": True, "episodic_count": ep}
            except Exception as ex:
                checks["context_memory_v2"] = {"ok": False, "error": str(ex)[:120]}
        else:
            checks["context_memory_v2"] = {"ok": False, "error": "not_loaded"}

        # 6. Notification Bridge
        checks["notifications"] = {"ok": rt.notifier.is_available(), "bridge": "agy-notify"}

        # 7. RAM
        avail_mb = read_mem_available_mb()
        total_mb = _read_mem_total_mb()
        checks["ram"] = {
            "ok": (avail_mb is None) or (avail_mb >= 300),
            "available_mb": avail_mb,
            "total_mb": total_mb,
        }

        # 8. Disk
        try:
            du = shutil.disk_usage(rt.base_dir)
            free_mb = round(du.free / (1024 * 1024), 1)
            checks["disk"] = {"ok": free_mb >= 200, "free_mb": free_mb}
        except Exception:
            checks["disk"] = {"ok": True, "free_mb": None}

        overall_ok = all(v.get("ok", False) for k, v in checks.items() if k in ("database", "workers", "providers"))
        report = {
            "ok": overall_ok,
            "ts": now,
            "autonomy_mode": rt.permission.mode,
            "checks": checks,
            "last_recovery": rt.recovery.last_recovery_info,
        }
        with self._lock:
            self._last_ts = now
            self._last_report = report
        if rt.event_bus:
            rt.event_bus.publish("system_health", {"ok": overall_ok, "ram_available_mb": avail_mb})
        return report
