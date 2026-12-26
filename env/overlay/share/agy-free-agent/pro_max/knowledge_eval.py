#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Knowledge Graph & Evaluation / Continuous Learning Engine for Free AI Pro Max+.
- Tận dụng trực tiếp SQLite `pro_max/tasks.db` (tự tạo bảng `kg_nodes`, `kg_edges`, `eval_runs` không phá dữ liệu cũ).
- Knowledge Graph: quản lý quan hệ giữa project, device, server, service, file, api, incident;
  có nguồn gốc (source), thời gian cập nhật (updated_at), trạng thái verified và cơ chế sửa/xóa dữ liệu sai.
- Evaluation & Continuous Learning: đánh giá kết quả sau tác vụ (success, tool_failures, duration, tokens, verified),
  CHỈ lưu bài học đã verified=True vào Memory V3; tích hợp Regression Benchmark.
100% Python Standard Library.
"""

import json
import time
import sqlite3
import threading

from .audit import redact_text, redact_obj

KG_ENTITY_TYPES = ("project", "device", "server", "service", "file", "api", "incident")


class KnowledgeAndEvalStore:
    def __init__(self, db_path, external_redactor=None):
        self.db_path = db_path
        self.redactor = external_redactor
        self._lock = threading.RLock()
        self._init_tables()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_tables(self):
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS kg_nodes (
                        id TEXT PRIMARY KEY,
                        entity_type TEXT NOT NULL,
                        name TEXT NOT NULL,
                        meta_json TEXT DEFAULT '{}',
                        source TEXT DEFAULT '',
                        verified INTEGER NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_kg_type ON kg_nodes(entity_type, name);

                    CREATE TABLE IF NOT EXISTS kg_edges (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        src_id TEXT NOT NULL,
                        relation TEXT NOT NULL,
                        dst_id TEXT NOT NULL,
                        source TEXT DEFAULT '',
                        verified INTEGER NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL
                    );
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_kg_edge_uniq ON kg_edges(src_id, relation, dst_id);
                    CREATE INDEX IF NOT EXISTS idx_kg_src ON kg_edges(src_id);
                    CREATE INDEX IF NOT EXISTS idx_kg_dst ON kg_edges(dst_id);

                    CREATE TABLE IF NOT EXISTS eval_runs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL,
                        role TEXT DEFAULT 'general',
                        success INTEGER NOT NULL DEFAULT 0,
                        verified INTEGER NOT NULL DEFAULT 0,
                        tool_failures INTEGER NOT NULL DEFAULT 0,
                        estimated_tokens INTEGER NOT NULL DEFAULT 0,
                        duration_sec REAL NOT NULL DEFAULT 0,
                        notes TEXT DEFAULT '',
                        created_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_eval_created ON eval_runs(created_at DESC);
                    """
                )
                conn.commit()
            finally:
                conn.close()

    # ----- KNOWLEDGE GRAPH CRUD -----
    def upsert_node(self, node_id, entity_type, name, meta=None, source="", verified=False):
        et = str(entity_type).lower()
        if et not in KG_ENTITY_TYPES:
            et = "service"
        nid = redact_text(node_id, self.redactor)[:120]
        sname = redact_text(name, self.redactor)[:180]
        smeta = json.dumps(redact_obj(meta or {}, self.redactor), ensure_ascii=False)[:2000]
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO kg_nodes(id, entity_type, name, meta_json, source, verified, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        entity_type=excluded.entity_type,
                        name=excluded.name,
                        meta_json=excluded.meta_json,
                        source=excluded.source,
                        verified=excluded.verified,
                        updated_at=excluded.updated_at
                    """,
                    (nid, et, sname, smeta, redact_text(source, self.redactor)[:120], 1 if verified else 0, now),
                )
                conn.commit()
                return self.get_node(nid)
            finally:
                conn.close()

    def get_node(self, node_id):
        with self._lock:
            conn = self._connect()
            try:
                r = conn.execute("SELECT * FROM kg_nodes WHERE id=?", (str(node_id),)).fetchone()
                if not r:
                    return None
                d = dict(r)
                d["meta"] = json.loads(d.pop("meta_json") or "{}")
                d["verified"] = bool(d["verified"])
                return d
            finally:
                conn.close()

    def delete_node(self, node_id):
        """Xóa dữ liệu sai khỏi Knowledge Graph (gồm cả cạnh liên quan)."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM kg_edges WHERE src_id=? OR dst_id=?", (str(node_id), str(node_id)))
                cur = conn.execute("DELETE FROM kg_nodes WHERE id=?", (str(node_id),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def link(self, src_id, relation, dst_id, source="", verified=False):
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO kg_edges(src_id, relation, dst_id, source, verified, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (str(src_id), str(relation)[:60], str(dst_id), redact_text(source, self.redactor)[:120], 1 if verified else 0, now),
                )
                conn.commit()
                return True
            finally:
                conn.close()

    def query_related(self, node_id):
        with self._lock:
            conn = self._connect()
            try:
                out_edges = [dict(r) for r in conn.execute("SELECT * FROM kg_edges WHERE src_id=?", (str(node_id),)).fetchall()]
                in_edges = [dict(r) for r in conn.execute("SELECT * FROM kg_edges WHERE dst_id=?", (str(node_id),)).fetchall()]
                return {"node": self.get_node(node_id), "outgoing": out_edges, "incoming": in_edges}
            finally:
                conn.close()

    def kg_stats(self):
        with self._lock:
            conn = self._connect()
            try:
                nc = int(conn.execute("SELECT COUNT(*) FROM kg_nodes").fetchone()[0])
                ec = int(conn.execute("SELECT COUNT(*) FROM kg_edges").fetchone()[0])
                return {"nodes": nc, "edges": ec}
            finally:
                conn.close()

    # ----- EVALUATION & CONTINUOUS LEARNING -----
    def record_evaluation(self, task_id, role="general", success=False, verified=False,
                          tool_failures=0, estimated_tokens=0, duration_sec=0.0, notes="",
                          lesson_candidate="", lesson_writer=None):
        """
        Ghi đánh giá tác vụ. CHỈ lưu bài học vào long-term memory khi verified=True và success=True.
        """
        now = time.time()
        safe_notes = redact_text(notes, self.redactor)[:400]
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO eval_runs(task_id, role, success, verified, tool_failures, estimated_tokens, duration_sec, notes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (str(task_id), str(role), 1 if success else 0, 1 if verified else 0,
                     int(tool_failures), int(estimated_tokens), round(float(duration_sec), 2), safe_notes, now),
                )
                conn.commit()
            finally:
                conn.close()

        learned = False
        if verified and success and lesson_candidate and callable(lesson_writer):
            res = lesson_writer(redact_text(lesson_candidate, self.redactor))
            learned = bool(res and res.get("ok"))
        return {"recorded": True, "learned_to_long_term": learned}

    def get_eval_metrics(self, limit=100):
        with self._lock:
            conn = self._connect()
            try:
                rows = [dict(r) for r in conn.execute("SELECT * FROM eval_runs ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()]
            finally:
                conn.close()
        if not rows:
            return {"runs": 0, "success_rate": 0.0, "verified_rate": 0.0, "avg_duration_sec": 0.0, "total_tool_failures": 0}
        n = len(rows)
        succ = sum(1 for r in rows if r["success"])
        ver = sum(1 for r in rows if r["verified"])
        tf = sum(int(r["tool_failures"]) for r in rows)
        avg_d = round(sum(float(r["duration_sec"]) for r in rows) / n, 2)
        return {
            "runs": n,
            "success_rate": round((succ / n) * 100.0, 1),
            "verified_rate": round((ver / n) * 100.0, 1),
            "avg_duration_sec": avg_d,
            "total_tool_failures": tf,
        }

    # ----- REGRESSION BENCHMARK -----
    def run_regression_benchmark(self, runtime):
        """Chạy bộ kiểm tra năng lực cốt lõi để phát hiện AI yếu đi sau nâng cấp (0 quota model)."""
        t0 = time.time()
        checks = []

        # 1. Model router fallback & vision separation
        r_vis = runtime.router.route(text="phân tích sơ đồ mạch điện", has_image=True)
        checks.append({"name": "vision_routing", "ok": bool(r_vis.get("supports_vision")) and r_vis.get("provider") in ("gemini", "openrouter")})

        # 2. Planner vs Executor separation
        r_plan = runtime.router.route(text="thiết kế kiến trúc hệ thống", role="planner", reasoning_effort="high")
        r_exec = runtime.router.route(text="chạy kiểm tra file", role="executor", reasoning_effort="low")
        checks.append({"name": "adaptive_planner_executor", "ok": r_plan.get("role") == "planner" and r_exec.get("role") == "executor"})

        # 3. Worker cap <= 2
        checks.append({"name": "worker_cap_le_2", "ok": runtime.engine.workers.max_workers <= 2})

        # 4. Controlled permission fail-closed
        p_chk = runtime.permission.classify_action("edit_file", {"path": "agent_core.py"}, target="agent_core.py")
        checks.append({"name": "controlled_autonomy", "ok": p_chk["requires_approval"] is True})

        # 5. Knowledge Graph read/write/delete
        self.upsert_node("bench:test", "service", "BenchmarkNode", source="benchmark", verified=True)
        got = self.get_node("bench:test")
        deleted = self.delete_node("bench:test")
        checks.append({"name": "knowledge_graph_crud", "ok": bool(got and deleted)})

        passed = sum(1 for c in checks if c["ok"])
        return {
            "ok": passed == len(checks),
            "passed": passed,
            "total": len(checks),
            "elapsed_sec": round(time.time() - t0, 3),
            "checks": checks,
        }
