#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
FREE AI PRO MAX V3 — Runtime Package Initializer.
Tích hợp sạch sẽ: TaskStore, PermissionPolicy (CONTROLLED), RecoveryManager,
SmartModelRouter, TaskEngine (<=2 workers), TaskScheduler, AIBrain,
SelfRepairEngine, ResearchEngine, AuditLogger, EventBus (SSE), NotificationBridge, HealthMonitor.
"""

import os
import threading

from .audit import AuditLogger, EventBus
from .notifications import NotificationBridge
from .task_store import TaskStore
from .permission import PermissionPolicy, AUTONOMY_MODE
from .recovery import RecoveryManager
from .model_router import SmartModelRouter
from .task_engine import TaskEngine
from .task_scheduler import TaskScheduler
from .brain import AIBrain
from .self_repair import SelfRepairEngine
from .research import ResearchEngine
from .health_monitor import HealthMonitor
from .chat_orchestrator import ChatOrchestrator
from .project_intel import ProjectIntelligence
from .workspace_guard import WorkspaceGuard
from .knowledge_eval import KnowledgeAndEvalStore
from .dual_brain import DualBrainOrchestrator

VERSION = "3.5.0-plus"


class ProMaxRuntime:
    def __init__(self, base_dir, core_module=None, auto_start=False, enable_notifications=True, max_workers=2):
        self.base_dir = base_dir
        self.core = core_module
        self.pro_dir = os.path.join(base_dir, "pro_max")
        os.makedirs(self.pro_dir, exist_ok=True)

        ext_redactor = getattr(core_module, "secret_redactor", None) if core_module is not None else None
        ctx_engine = getattr(core_module, "context_engine", None) if core_module is not None else None

        self.audit = AuditLogger(os.path.join(self.pro_dir, "audit.log"), external_redactor=ext_redactor)
        self.event_bus = EventBus(external_redactor=ext_redactor)
        self.notifier = NotificationBridge(external_redactor=ext_redactor, enabled=enable_notifications)
        self.store = TaskStore(os.path.join(self.pro_dir, "tasks.db"), external_redactor=ext_redactor)
        self.permission = PermissionPolicy(self.store, audit=self.audit)
        self.recovery = RecoveryManager(self.store, audit=self.audit, event_bus=self.event_bus, notifier=self.notifier)
        self.router = SmartModelRouter(core_module=core_module, quota_saver=True)
        self.engine = TaskEngine(
            store=self.store,
            permission=self.permission,
            recovery=self.recovery,
            model_router=self.router,
            audit=self.audit,
            event_bus=self.event_bus,
            notifier=self.notifier,
            core_module=core_module,
            max_workers=max_workers,
        )
        self.scheduler = TaskScheduler(self.store, self.engine, check_interval=5.0, audit=self.audit)
        self.brain = AIBrain(
            task_engine=self.engine,
            store=self.store,
            model_router=self.router,
            permission=self.permission,
            context_engine=ctx_engine,
            audit=self.audit,
        )
        self.self_repair = SelfRepairEngine(base_dir, self.permission, audit=self.audit, external_redactor=ext_redactor)
        self.research = ResearchEngine(core_module=core_module, store=self.store)
        self.health = HealthMonitor(self)
        self.project_intel = ProjectIntelligence(os.path.join(self.pro_dir, "project_index.json"))
        self.workspace = WorkspaceGuard(os.path.join(self.pro_dir, "staging"))
        self.kg_eval = KnowledgeAndEvalStore(os.path.join(self.pro_dir, "tasks.db"), external_redactor=ext_redactor)
        self.dual_brain = DualBrainOrchestrator(self, max_replans=2)
        self.chat_orchestrator = ChatOrchestrator(self)

        # Đăng ký handlers cho research & health_check
        self.engine.register_handler("research", self._handle_research_task)
        self.engine.register_handler("health_check", self._handle_health_task)

        self._started = False
        self._lock = threading.Lock()
        if auto_start:
            self.start()

    def _handle_research_task(self, task, ctx):
        payload = task.get("payload") or {}
        q = payload.get("query") or task.get("title")
        urls = payload.get("urls") or []
        ctx["progress"](30, f"Đang nghiên cứu: {str(q)[:60]}")
        rep = self.research.research_topic(q, urls=urls, project_name=payload.get("project", ""))
        return rep

    def _handle_health_task(self, task, ctx):
        ctx["progress"](50, "Đang kiểm tra sức khỏe hệ thống...")
        rep = self.health.check(force=True)
        rep["verified"] = True
        return rep

    def start(self):
        with self._lock:
            if self._started:
                return
            self._started = True
        self.engine.start(run_recovery=True)
        self.scheduler.start()
        self.audit.log("pro_max_started", details={"version": VERSION, "autonomy": AUTONOMY_MODE})

    def stop(self):
        with self._lock:
            if not self._started:
                return
            self._started = False
        self.scheduler.stop()
        self.engine.stop()
        self.audit.log("pro_max_stopped")

    def get_status(self, active_session=None):
        counts = self.store.count_by_status()
        wstat = self.engine.workers.get_status()
        pending_apprs = self.store.list_approvals(status="PENDING", limit=20)
        rstat = self.router.get_status()
        ctx_pct = None
        active_provider = None
        active_model = None
        if self.core is not None:
            try:
                active_provider = self.core.get_active_provider()
                q_info = self.core.quota_tracker.get_info() if hasattr(self.core, "quota_tracker") else {}
                active_model = q_info.get("active_model") or (self.core.PROVIDERS.get(active_provider, {}).get("models") or [""])[0]
                if active_session is not None and hasattr(self.core, "context_engine"):
                    ctx_pct = self.core.context_engine.get_ui_status(active_session, model_name=active_model, provider_id=active_provider).get("usage_percent")
            except Exception:
                pass
        # Lỗi gần nhất
        failed_list = self.store.list_tasks(status="FAILED", limit=1)
        last_err = failed_list[0].get("error", "") if failed_list else ""
        return {
            "version": VERSION,
            "name": "FREE AI PRO MAX+",
            "running": self._started,
            "autonomy_mode": self.permission.mode,
            "active_provider": active_provider,
            "active_model": active_model,
            "context_usage_percent": ctx_pct,
            "ram_available_mb": wstat.get("ram_available_mb"),
            "workers": wstat,
            "task_counts": counts,
            "active_tasks": counts.get("RUNNING", 0) + counts.get("PLANNING", 0),
            "queued_tasks": counts.get("QUEUED", 0) + counts.get("RETRYING", 0),
            "failed_tasks": counts.get("FAILED", 0),
            "waiting_approvals": len(pending_apprs),
            "last_recovery": self.recovery.last_recovery_info,
            "last_error": last_err,
            "router": rstat,
            "knowledge_graph": self.kg_eval.kg_stats(),
            "evaluation": self.kg_eval.get_eval_metrics(limit=50),
        }
