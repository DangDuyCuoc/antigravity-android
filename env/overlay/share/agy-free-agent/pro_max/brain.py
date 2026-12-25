#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
AI Brain (Central Orchestrator) & Memory Intelligence V3 for Free AI Pro Max V3.
Chu trình: PLAN -> VALIDATE -> EXECUTE -> VERIFY -> REFLECT -> COMPLETE.
- Truy xuất đủ 5 tầng trí nhớ (Working, Episodic, Long-term qua ContextEngine V2 + Project Memory & Task History qua TaskStore).
- Phân loại độ khó, chọn model qua SmartModelRouter, chia task & dependency, kiểm soát rủi ro qua PermissionPolicy.
"""

import time


class AIBrain:
    def __init__(self, task_engine, store, model_router, permission, context_engine=None, audit=None):
        self.engine = task_engine
        self.store = store
        self.router = model_router
        self.permission = permission
        self.context_engine = context_engine
        self.audit = audit

    # ----- Memory Intelligence V3 (Unified Retrieval) -----
    def retrieve_memory_v3(self, query, session=None, project_name=None, limit=8):
        """
        Hợp nhất truy xuất từ:
        - Working / Episodic / Long-term (Context Engine V2 — keyword/phrase/metadata)
        - Project Memory (TaskStore.project_memory)
        - Task History (TaskStore.tasks)
        Không tuyên bố vector search; giữ rõ nguồn & trạng thái verified.
        """
        items = []

        # 1. Context Engine V2 (Working -> Episodic -> Long-term)
        if self.context_engine is not None:
            try:
                v2 = self.context_engine.retrieve_relevant_memory(query, session=session, max_chars=1200)
                for it in v2.get("items", []):
                    items.append({
                        "layer": it.get("tier", "v2"),
                        "content": it.get("content", ""),
                        "source": it.get("source") or it.get("kind") or "context_v2",
                        "verified": True,
                        "score": it.get("score", 1.0),
                    })
            except Exception:
                pass

        # 2. Project Memory
        for pm in self.store.search_project_memory(query=query, project_name=project_name, limit=4):
            items.append({
                "layer": "project_memory",
                "project": pm.get("project_name", ""),
                "content": pm.get("content", ""),
                "file_paths": pm.get("file_paths", ""),
                "source": pm.get("source", "project_memory"),
                "verified": bool(pm.get("verified")),
                "ts": pm.get("created_at", 0),
            })

        # 3. Task History gần đây có liên quan
        q_words = [w for w in str(query or "").lower().split() if len(w) >= 3]
        if q_words:
            recent_tasks = self.store.list_tasks(limit=30)
            for t in recent_tasks:
                hay = f"{t.get('title', '')} {t.get('description', '')}".lower()
                if any(w in hay for w in q_words):
                    items.append({
                        "layer": "task_history",
                        "task_id": t["id"],
                        "status": t["status"],
                        "content": f"[{t['status']}] {t['title']}",
                        "source": "tasks.db",
                        "verified": t["status"] == "COMPLETED",
                        "ts": t.get("updated_at", 0),
                    })
                    if len(items) >= limit + 4:
                        break

        return {
            "method": "keyword_phrase_path_recency",
            "items": items[:limit],
        }

    # ----- PLAN -> VALIDATE -> SUBMIT -----
    def plan_and_dispatch(self, objective, steps=None, project_name="", session=None, priority=5, critical=False):
        """
        Chu trình PLAN -> VALIDATE -> EXECUTE (qua TaskEngine):
        - Phân tích yêu cầu + truy xuất Memory V3.
        - Chọn model phù hợp qua SmartModelRouter.
        - Chia thành các subtask có dependency tuần tự hoặc song song độc lập.
        - Phân loại rủi ro từng bước theo Controlled Autonomy.
        """
        mem = self.retrieve_memory_v3(objective, session=session, project_name=project_name)
        route = self.router.route(text=objective, critical=critical)

        plan_steps = steps if isinstance(steps, list) and steps else [
            {"title": str(objective)[:140], "kind": "ai_prompt", "payload": {"prompt": objective}, "action": "analyze"}
        ]

        # VALIDATE từng bước
        validated_steps = []
        for idx, st in enumerate(plan_steps):
            act = st.get("action") or st.get("kind") or "analyze"
            risk = self.permission.classify_action(act, params=st.get("payload"), target=st.get("target", ""))
            validated_steps.append({
                "index": idx + 1,
                "title": st.get("title") or f"Bước {idx + 1}",
                "kind": st.get("kind", "general"),
                "payload": st.get("payload") or {},
                "resource_key": st.get("resource_key", ""),
                "parallel": bool(st.get("parallel", False)),
                "risk": risk,
            })

        # Tạo parent task hoặc chuỗi subtasks
        created = []
        prev_tid = None
        for vst in validated_steps:
            deps = [] if vst["parallel"] else ([prev_tid] if prev_tid else [])
            t = self.engine.submit_task(
                title=vst["title"],
                description=f"[Brain Plan] {objective[:200]}",
                kind=vst["kind"],
                payload=vst["payload"],
                priority=priority,
                depends_on=deps,
                resource_key=vst["resource_key"],
            )
            created.append({"task_id": t["id"], "title": t["title"], "depends_on": deps, "risk_level": vst["risk"]["level"]})
            if not vst["parallel"]:
                prev_tid = t["id"]

        if project_name:
            self.store.add_project_memory(
                project_name=project_name,
                category="plan",
                content=f"Mục tiêu: {objective[:240]} ({len(created)} bước)",
                source="brain",
                verified=False,
            )

        if self.audit:
            self.audit.log("brain_plan_dispatched", actor="brain", details={
                "objective": str(objective)[:160],
                "model_route": {"provider": route.get("provider"), "model": route.get("model"), "category": route.get("category")},
                "tasks_created": [c["task_id"] for c in created],
            })

        return {
            "phase": "DISPATCHED",
            "objective": objective,
            "route": route,
            "memory_hits": len(mem["items"]),
            "tasks": created,
        }

    def reflect_on_task(self, task_id, project_name=""):
        """REFLECT sau khi task xong/lỗi: chỉ ghi nhớ bài học/dự án đã xác minh (không tự sửa permission/prompt)."""
        t = self.store.get_task(task_id)
        if not t:
            return {"ok": False, "error": "Task not found"}
        verified = (t["status"] == "COMPLETED")
        summary = f"Task '{t['title']}' -> {t['status']}"
        if t.get("error"):
            summary += f" | Lỗi: {t['error'][:160]}"
        if project_name:
            self.store.add_project_memory(
                project_name=project_name,
                category="result" if verified else "error",
                content=summary,
                source=f"task:{task_id}",
                verified=verified,
            )
        return {"ok": True, "task_id": task_id, "status": t["status"], "verified": verified, "summary": summary}
