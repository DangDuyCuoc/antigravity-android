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
from .workspace_auth import WorkspaceAuthorizer
from .universal_engine import UniversalAgentOrchestrator
from .ci_healer import CISelfHealer

VERSION = "3.6.1"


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
        self.workspace_auth = WorkspaceAuthorizer(
            audit=self.audit,
            lab_root=os.path.join(base_dir, "FreeAI_Lab"),
            grants_path=os.path.join(self.pro_dir, "workspace_grants.json"),
        )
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
            workspace_auth=self.workspace_auth,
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
        self.universal = UniversalAgentOrchestrator(self, monitor_interval_sec=60.0)
        self.ci_healer = CISelfHealer(self)
        self.chat_orchestrator = ChatOrchestrator(self)

        # Gắn runtime vào agent_core để edit_file/write_file tự dùng ProjectIntel + WorkspaceGuard
        if core_module is not None and hasattr(core_module, "register_pro_max_runtime"):
            try:
                core_module.register_pro_max_runtime(self)
            except Exception:
                pass

        # Đăng ký handlers cho research, health_check & universal
        self.engine.register_handler("research", self._handle_research_task)
        self.engine.register_handler("health_check", self._handle_health_task)
        self.engine.register_handler("universal", self.universal.execute_worker_task)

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
        self.universal.start()
        self.audit.log("pro_max_started", details={"version": VERSION, "autonomy": AUTONOMY_MODE})

    def stop(self):
        with self._lock:
            if not self._started:
                return
            self._started = False
        self.universal.stop()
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
            "active_tasks": counts.get("RUNNING", 0) + counts.get("PLANNING", 0) + counts.get("VERIFYING", 0),
            "queued_tasks": counts.get("QUEUED", 0) + counts.get("RETRYING", 0),
            "blocked_tasks": counts.get("BLOCKED", 0),
            "failed_tasks": counts.get("FAILED", 0),
            "waiting_approvals": len(pending_apprs),
            "last_recovery": self.recovery.last_recovery_info,
            "last_error": last_err,
            "router": rstat,
            "knowledge_graph": self.kg_eval.kg_stats(),
            "evaluation": self.kg_eval.get_eval_metrics(limit=50),
            "universal": self.universal.get_status(),
        }

    def record_verified_outcome(self, session_id, user_text, result, role="general", verified_override=None):
        """
        Tự động cập nhật Knowledge Graph (node/edge có căn cứ) và Evaluation sau mỗi lượt chạy có thao tác thật.
        KHÔNG ghi dữ liệu suy đoán chưa xác minh thành sự thật.
        """
        if not isinstance(result, dict):
            return {"updated_nodes": 0, "evaluated": False}

        steps = result.get("steps") or []
        if not steps and verified_override is None:
            return {"updated_nodes": 0, "evaluated": False}

        updated_nodes = 0
        tool_failures = 0
        touched_files = []

        for st in steps:
            tname = st.get("tool", "")
            status = st.get("status", "")
            targs = st.get("args") or {}
            tres = st.get("result") if isinstance(st.get("result"), dict) else {}

            if status == "error":
                tool_failures += 1
                err_txt = str(tres.get("error") or "")[:160]
                if err_txt:
                    inc_id = f"incident:{tname}:{abs(hash(err_txt)) % 100000}"
                    self.kg_eval.upsert_node(inc_id, "incident", f"Lỗi {tname}: {err_txt[:80]}", {"tool": tname}, source=f"session:{session_id}", verified=True)
                    updated_nodes += 1
                continue

            if status != "done":
                continue

            if tname in ("edit_file", "write_file") and tres.get("success"):
                fpath = str(tres.get("path") or targs.get("path") or "")
                if fpath:
                    touched_files.append(fpath)
                    proj_dir = os.path.basename(os.path.dirname(os.path.abspath(fpath))) or "project"
                    proj_id = f"project:{proj_dir}"
                    file_id = f"file:{os.path.abspath(fpath)}"
                    self.kg_eval.upsert_node(proj_id, "project", proj_dir, {"dir": os.path.dirname(os.path.abspath(fpath))}, source=f"tool:{tname}", verified=True)
                    self.kg_eval.upsert_node(file_id, "file", os.path.basename(fpath), {"path": os.path.abspath(fpath), "syntax": "OK"}, source=f"tool:{tname}", verified=True)
                    self.kg_eval.link(proj_id, "contains", file_id, source=f"tool:{tname}", verified=True)
                    updated_nodes += 2
                    imp = tres.get("impact_analysis") or {}
                    for api_ep in (imp.get("affected_apis") or [])[:5]:
                        api_id = f"api:{api_ep}"
                        self.kg_eval.upsert_node(api_id, "api", api_ep, {}, source="project_intel", verified=True)
                        self.kg_eval.link(file_id, "affects_api", api_id, source="project_intel", verified=True)
                        updated_nodes += 1

            elif tname == "server_manage":
                self.kg_eval.upsert_node("server:p606", "server", "P6-06 Server", {}, source="tool:server_manage", verified=True)
                updated_nodes += 1
            elif tname == "ha_control":
                self.kg_eval.upsert_node("service:home_assistant", "service", "Home Assistant", {}, source="tool:ha_control", verified=True)
                self.kg_eval.link("server:p606", "hosts", "service:home_assistant", source="tool:ha_control", verified=True)
                updated_nodes += 1

        is_cancelled = bool(result.get("cancelled"))
        is_verified = bool(verified_override) if verified_override is not None else (not is_cancelled and tool_failures == 0 and len(steps) > 0)
        is_success = is_verified and not str(result.get("reply", "")).startswith("⚠️")

        self.kg_eval.record_evaluation(
            task_id=f"chat_{session_id}_{int(os.getpid())}",
            role=role,
            success=is_success,
            verified=is_verified,
            tool_failures=tool_failures,
            duration_sec=float(result.get("elapsed") or 0.0),
            notes=str(user_text or "")[:160],
        )
        return {"updated_nodes": updated_nodes, "evaluated": True, "verified": is_verified, "touched_files": touched_files}
