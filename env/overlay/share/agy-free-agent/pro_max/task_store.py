#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Persistent SQLite Task Store for Free AI Pro Max V3 (`pro_max/tasks.db`).
Độc lập hoàn toàn với `memory_v2.db`.
- WAL mode, busy_timeout=5000, transaction an toàn, schema_version + migration.
- Tuyệt đối không lưu secrets (mọi payload text được redact trước khi ghi).
"""

import os
import json
import time
import uuid
import hashlib
import sqlite3
import threading

from .audit import redact_text, redact_obj

DB_SCHEMA_VERSION = 1

TASK_STATES = (
    "QUEUED",
    "PLANNING",
    "RUNNING",
    "VERIFYING",
    "PAUSED",
    "BLOCKED",
    "WAITING_APPROVAL",
    "NEEDS_AUTHORIZATION",
    "RETRYING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
    "RECOVERING",
)

TERMINAL_STATES = ("COMPLETED", "FAILED", "CANCELLED")
ACTIVE_STATES = ("QUEUED", "PLANNING", "RUNNING", "VERIFYING", "RETRYING", "RECOVERING", "WAITING_APPROVAL", "NEEDS_AUTHORIZATION", "BLOCKED")

# Bảng chuyển trạng thái hợp lệ (State Machine)
VALID_TRANSITIONS = {
    "QUEUED": {"PLANNING", "RUNNING", "PAUSED", "BLOCKED", "WAITING_APPROVAL", "NEEDS_AUTHORIZATION", "CANCELLED", "FAILED"},
    "PLANNING": {"QUEUED", "RUNNING", "PAUSED", "BLOCKED", "WAITING_APPROVAL", "NEEDS_AUTHORIZATION", "CANCELLED", "FAILED"},
    "RUNNING": {"VERIFYING", "PAUSED", "BLOCKED", "WAITING_APPROVAL", "NEEDS_AUTHORIZATION", "RETRYING", "COMPLETED", "FAILED", "CANCELLED", "RECOVERING"},
    "VERIFYING": {"COMPLETED", "RETRYING", "RUNNING", "BLOCKED", "FAILED", "CANCELLED"},
    "PAUSED": {"QUEUED", "RUNNING", "CANCELLED"},
    "BLOCKED": {"QUEUED", "RUNNING", "PAUSED", "WAITING_APPROVAL", "CANCELLED", "FAILED"},
    "WAITING_APPROVAL": {"QUEUED", "RUNNING", "PAUSED", "BLOCKED", "CANCELLED", "FAILED"},
    "NEEDS_AUTHORIZATION": {"QUEUED", "RUNNING", "PAUSED", "BLOCKED", "CANCELLED", "FAILED"},
    "RETRYING": {"QUEUED", "RUNNING", "PAUSED", "BLOCKED", "FAILED", "CANCELLED", "RECOVERING"},
    "RECOVERING": {"QUEUED", "RUNNING", "PAUSED", "BLOCKED", "WAITING_APPROVAL", "NEEDS_AUTHORIZATION", "FAILED", "CANCELLED"},
    "FAILED": {"QUEUED", "RETRYING", "CANCELLED"},
    "CANCELLED": {"QUEUED"},
    "COMPLETED": set(),
}

MAX_RESULT_CHARS = 12000


def _clip_json(obj, max_chars=MAX_RESULT_CHARS, redactor=None):
    safe = redact_obj(obj, redactor)
    s = json.dumps(safe, ensure_ascii=False)
    if len(s) > max_chars:
        s = json.dumps({"truncated": True, "preview": s[: max_chars - 64]}, ensure_ascii=False)
    return s


class TaskStore:
    def __init__(self, db_path, external_redactor=None):
        self.db_path = db_path
        self.redactor = external_redactor
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._init_and_migrate()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_and_migrate(self):
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                row = conn.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
                cur_ver = int(row["value"]) if row else 0

                if cur_ver < 1:
                    self._migrate_v1(conn)
                    conn.execute(
                        "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('version', ?)",
                        (str(DB_SCHEMA_VERSION),),
                    )
                conn.commit()
            finally:
                conn.close()
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    def _migrate_v1(self, conn):
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                parent_id TEXT,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                kind TEXT DEFAULT 'general',
                payload_json TEXT DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'QUEUED',
                priority INTEGER NOT NULL DEFAULT 5,
                depends_on_json TEXT DEFAULT '[]',
                resource_key TEXT DEFAULT '',
                worker_id TEXT DEFAULT '',
                retry_count INTEGER NOT NULL DEFAULT 0,
                max_retries INTEGER NOT NULL DEFAULT 3,
                next_retry_at REAL DEFAULT 0,
                progress INTEGER NOT NULL DEFAULT 0,
                checkpoint_json TEXT DEFAULT '{}',
                result_json TEXT DEFAULT '{}',
                error TEXT DEFAULT '',
                approval_state TEXT DEFAULT 'NONE',
                approval_id TEXT DEFAULT '',
                model_calls INTEGER NOT NULL DEFAULT 0,
                max_model_calls INTEGER NOT NULL DEFAULT 6,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                started_at REAL DEFAULT 0,
                completed_at REAL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_tasks_status_prio ON tasks(status, priority DESC, created_at ASC);
            CREATE INDEX IF NOT EXISTS idx_tasks_parent ON tasks(parent_id);
            CREATE INDEX IF NOT EXISTS idx_tasks_worker ON tasks(worker_id);

            CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                step_name TEXT NOT NULL,
                step_index INTEGER NOT NULL DEFAULT 0,
                state_json TEXT DEFAULT '{}',
                side_effect INTEGER NOT NULL DEFAULT 0,
                verified INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_cp_task ON checkpoints(task_id, step_index DESC);

            CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                action TEXT NOT NULL,
                params_hash TEXT NOT NULL,
                params_preview TEXT DEFAULT '',
                target TEXT DEFAULT '',
                resource TEXT DEFAULT '',
                level TEXT NOT NULL DEFAULT 'WRITE',
                reason TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING',
                expires_at REAL NOT NULL,
                decided_at REAL DEFAULT 0,
                decided_by TEXT DEFAULT '',
                used INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_appr_status ON approvals(status, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_appr_task ON approvals(task_id);

            CREATE TABLE IF NOT EXISTS schedules (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'one_time',
                task_template_json TEXT NOT NULL,
                run_at REAL DEFAULT 0,
                interval_sec REAL DEFAULT 0,
                condition_json TEXT DEFAULT '{}',
                depends_on_task_id TEXT DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_run_at REAL DEFAULT 0,
                next_run_at REAL DEFAULT 0,
                last_task_id TEXT DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sched_due ON schedules(enabled, next_run_at);

            CREATE TABLE IF NOT EXISTS project_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_name TEXT NOT NULL,
                category TEXT NOT NULL,
                content TEXT NOT NULL,
                file_paths TEXT DEFAULT '',
                device TEXT DEFAULT '',
                source TEXT DEFAULT '',
                verified INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                content_hash TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_pm_dedup ON project_memory(project_name, category, content_hash);
            CREATE INDEX IF NOT EXISTS idx_pm_proj ON project_memory(project_name, created_at DESC);
            """
        )

    def get_schema_version(self):
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
                return int(row["value"]) if row else 0
            finally:
                conn.close()

    def _row_to_task(self, row):
        if not row:
            return None
        d = dict(row)
        for jf, key in (
            ("payload_json", "payload"),
            ("depends_on_json", "depends_on"),
            ("checkpoint_json", "checkpoint"),
            ("result_json", "result"),
        ):
            try:
                d[key] = json.loads(d.pop(jf) or ("[]" if key == "depends_on" else "{}"))
            except Exception:
                d[key] = [] if key == "depends_on" else {}
        return d

    # ----- TASKS CRUD -----
    def create_task(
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
        status="QUEUED",
        task_id=None,
    ):
        if status not in TASK_STATES:
            raise ValueError(f"Invalid task status: {status}")
        tid = task_id or f"tsk_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        now = time.time()
        safe_title = redact_text(title, self.redactor)[:180]
        safe_desc = redact_text(description, self.redactor)[:2000]
        safe_payload = _clip_json(payload or {}, redactor=self.redactor)
        deps = [str(x) for x in (depends_on or []) if x]
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO tasks (
                        id, parent_id, title, description, kind, payload_json,
                        status, priority, depends_on_json, resource_key,
                        max_retries, max_model_calls, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid, parent_id, safe_title, safe_desc, str(kind), safe_payload,
                        status, int(priority), json.dumps(deps), str(resource_key or "")[:180],
                        int(max_retries), int(max_model_calls), now, now,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
                return self._row_to_task(row)
            finally:
                conn.close()

    def get_task(self, task_id):
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM tasks WHERE id=?", (str(task_id),)).fetchone()
                return self._row_to_task(row)
            finally:
                conn.close()

    def list_tasks(self, status=None, parent_id=None, limit=100):
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM tasks WHERE 1=1"
                params = []
                if status:
                    sql += " AND status=?"
                    params.append(status)
                if parent_id:
                    sql += " AND parent_id=?"
                    params.append(parent_id)
                sql += " ORDER BY created_at DESC LIMIT ?"
                params.append(int(limit))
                rows = conn.execute(sql, params).fetchall()
                return [self._row_to_task(r) for r in rows]
            finally:
                conn.close()

    def count_by_status(self):
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT status, COUNT(*) as c FROM tasks GROUP BY status").fetchall()
                return {r["status"]: int(r["c"]) for r in rows}
            finally:
                conn.close()

    def transition_task(self, task_id, new_status, force=False, **updates):
        if new_status not in TASK_STATES:
            raise ValueError(f"Invalid status: {new_status}")
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM tasks WHERE id=?", (str(task_id),)).fetchone()
                if not row:
                    return None, "Task not found"
                cur = row["status"]
                if not force and cur != new_status and new_status not in VALID_TRANSITIONS.get(cur, set()):
                    return None, f"Invalid transition {cur} -> {new_status}"

                fields = {"status": new_status, "updated_at": time.time()}
                if new_status == "RUNNING" and not row["started_at"]:
                    fields["started_at"] = time.time()
                if new_status in TERMINAL_STATES:
                    fields["completed_at"] = time.time()
                    if new_status == "COMPLETED":
                        fields.setdefault("progress", 100)
                    fields["worker_id"] = ""

                for k, v in updates.items():
                    if k == "result":
                        fields["result_json"] = _clip_json(v, redactor=self.redactor)
                    elif k == "checkpoint":
                        fields["checkpoint_json"] = _clip_json(v, redactor=self.redactor)
                    elif k == "error":
                        fields["error"] = redact_text(v, self.redactor)[:1200]
                    elif k in ("worker_id", "retry_count", "next_retry_at", "progress",
                               "approval_state", "approval_id", "model_calls", "priority", "resource_key"):
                        fields[k] = v

                sets = ", ".join(f"{k}=?" for k in fields)
                vals = list(fields.values()) + [str(task_id)]
                conn.execute(f"UPDATE tasks SET {sets} WHERE id=?", vals)
                conn.commit()
                updated = conn.execute("SELECT * FROM tasks WHERE id=?", (str(task_id),)).fetchone()
                return self._row_to_task(updated), None
            finally:
                conn.close()

    def claim_next_runnable_task(self, worker_id, busy_resources=None):
        """
        Chọn và khóa nguyên tử (trong 1 SQLite transaction) 1 task QUEUED/RETRYING đủ điều kiện chạy:
        - Đến hạn next_retry_at.
        - Tất cả depends_on đã COMPLETED.
        - Không xung đột resource_key với task đang chạy trên worker khác.
        Đảm bảo không bao giờ chạy trùng task.
        """
        busy = set(r for r in (busy_resources or []) if r)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                # Lấy các resource đang bị giữ bởi task RUNNING
                run_rows = conn.execute("SELECT resource_key FROM tasks WHERE status='RUNNING' AND resource_key != ''").fetchall()
                for rr in run_rows:
                    busy.add(rr["resource_key"])

                cands = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE status IN ('QUEUED', 'RETRYING')
                      AND (next_retry_at IS NULL OR next_retry_at <= ?)
                    ORDER BY priority DESC, created_at ASC
                    LIMIT 30
                    """,
                    (now,),
                ).fetchall()

                for row in cands:
                    t = self._row_to_task(row)
                    rkey = t.get("resource_key") or ""
                    if rkey and rkey in busy:
                        continue
                    # Kiểm tra dependencies
                    deps = t.get("depends_on") or []
                    deps_ok = True
                    for dep_id in deps:
                        drow = conn.execute("SELECT status FROM tasks WHERE id=?", (dep_id,)).fetchone()
                        if not drow or drow["status"] != "COMPLETED":
                            deps_ok = False
                            break
                    if not deps_ok:
                        continue

                    conn.execute(
                        "UPDATE tasks SET status='RUNNING', worker_id=?, updated_at=?, started_at=CASE WHEN started_at=0 THEN ? ELSE started_at END WHERE id=? AND status IN ('QUEUED', 'RETRYING')",
                        (str(worker_id), now, now, t["id"]),
                    )
                    conn.commit()
                    claimed = conn.execute("SELECT * FROM tasks WHERE id=?", (t["id"],)).fetchone()
                    return self._row_to_task(claimed)

                conn.commit()
                return None
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                return None
            finally:
                conn.close()

    # ----- CHECKPOINTS -----
    def save_checkpoint(self, task_id, step_name, step_index, state=None, side_effect=False, verified=False):
        now = time.time()
        safe_state = _clip_json(state or {}, redactor=self.redactor)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO checkpoints(task_id, step_name, step_index, state_json, side_effect, verified, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (str(task_id), redact_text(step_name, self.redactor)[:120], int(step_index),
                     safe_state, 1 if side_effect else 0, 1 if verified else 0, now),
                )
                cp_summary = {"step_name": step_name, "step_index": int(step_index), "side_effect": bool(side_effect), "verified": bool(verified), "ts": now}
                conn.execute(
                    "UPDATE tasks SET checkpoint_json=?, updated_at=? WHERE id=?",
                    (json.dumps(cp_summary, ensure_ascii=False), now, str(task_id)),
                )
                conn.commit()
                return cp_summary
            finally:
                conn.close()

    def get_checkpoints(self, task_id):
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM checkpoints WHERE task_id=? ORDER BY step_index ASC, id ASC",
                    (str(task_id),),
                ).fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    try:
                        d["state"] = json.loads(d.pop("state_json") or "{}")
                    except Exception:
                        d["state"] = {}
                    d["side_effect"] = bool(d["side_effect"])
                    d["verified"] = bool(d["verified"])
                    out.append(d)
                return out
            finally:
                conn.close()

    # ----- APPROVALS -----
    def create_approval(self, task_id, action, params_hash, params_preview, target, resource, level, reason, ttl_sec=600):
        aid = f"apr_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        now = time.time()
        exp = now + max(0.01, float(ttl_sec))
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO approvals (
                        id, task_id, action, params_hash, params_preview, target, resource,
                        level, reason, status, expires_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                    """,
                    (
                        aid, str(task_id), str(action)[:120], str(params_hash),
                        redact_text(params_preview, self.redactor)[:400],
                        redact_text(target, self.redactor)[:200],
                        redact_text(resource, self.redactor)[:200],
                        str(level), redact_text(reason, self.redactor)[:300],
                        exp, now,
                    ),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone())
            finally:
                conn.close()

    def get_approval(self, approval_id):
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM approvals WHERE id=?", (str(approval_id),)).fetchone()
                if not row:
                    return None
                d = dict(row)
                if d["status"] == "PENDING" and time.time() > float(d["expires_at"] or 0):
                    conn.execute("UPDATE approvals SET status='EXPIRED' WHERE id=? AND status='PENDING'", (d["id"],))
                    conn.commit()
                    d["status"] = "EXPIRED"
                return d
            finally:
                conn.close()

    def list_approvals(self, status=None, limit=50):
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                # Tự đánh dấu EXPIRED cho các approval quá hạn
                conn.execute("UPDATE approvals SET status='EXPIRED' WHERE status='PENDING' AND expires_at < ?", (now,))
                conn.commit()
                sql = "SELECT * FROM approvals"
                params = []
                if status:
                    sql += " WHERE status=?"
                    params.append(status)
                sql += " ORDER BY created_at DESC LIMIT ?"
                params.append(int(limit))
                return [dict(r) for r in conn.execute(sql, params).fetchall()]
            finally:
                conn.close()

    def decide_approval(self, approval_id, decision, decided_by="user"):
        if decision not in ("APPROVED", "REJECTED"):
            return None, "Invalid decision"
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM approvals WHERE id=?", (str(approval_id),)).fetchone()
                if not row:
                    return None, "Approval not found"
                if row["status"] != "PENDING":
                    return None, f"Approval already {row['status']}"
                if now > float(row["expires_at"] or 0):
                    conn.execute("UPDATE approvals SET status='EXPIRED' WHERE id=?", (str(approval_id),))
                    conn.commit()
                    return None, "Approval expired"
                conn.execute(
                    "UPDATE approvals SET status=?, decided_at=?, decided_by=? WHERE id=?",
                    (decision, now, str(decided_by), str(approval_id)),
                )
                conn.commit()
                return dict(conn.execute("SELECT * FROM approvals WHERE id=?", (str(approval_id),)).fetchone()), None
            finally:
                conn.close()

    def consume_approval(self, approval_id, action, params_hash):
        """Xác minh approval khớp chính xác (action, params_hash), chưa hết hạn, chưa dùng -> đánh dấu đã dùng (1 lần)."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT * FROM approvals WHERE id=?", (str(approval_id),)).fetchone()
                if not row:
                    conn.commit()
                    return False, "Approval not found"
                if row["status"] != "APPROVED":
                    conn.commit()
                    return False, f"Approval status is {row['status']}"
                if row["used"]:
                    conn.commit()
                    return False, "Approval already consumed (no reuse allowed)"
                if now > float(row["expires_at"] or 0):
                    conn.execute("UPDATE approvals SET status='EXPIRED' WHERE id=?", (str(approval_id),))
                    conn.commit()
                    return False, "Approval expired"
                if row["action"] != str(action) or row["params_hash"] != str(params_hash):
                    conn.commit()
                    return False, "Approval scope mismatch"
                conn.execute("UPDATE approvals SET used=1 WHERE id=?", (str(approval_id),))
                conn.commit()
                return True, None
            except Exception as ex:
                try:
                    conn.rollback()
                except Exception:
                    pass
                return False, str(ex)
            finally:
                conn.close()

    # ----- SCHEDULES -----
    def create_schedule(self, name, kind, task_template, run_at=0, interval_sec=0, condition=None, depends_on_task_id=""):
        sid = f"sch_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        now = time.time()
        next_run = float(run_at) if run_at else (now + float(interval_sec) if interval_sec else now)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO schedules (
                        id, name, kind, task_template_json, run_at, interval_sec,
                        condition_json, depends_on_task_id, enabled, next_run_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        sid, redact_text(name, self.redactor)[:120], str(kind),
                        _clip_json(task_template or {}, redactor=self.redactor),
                        float(run_at or 0), float(interval_sec or 0),
                        _clip_json(condition or {}, redactor=self.redactor),
                        str(depends_on_task_id or ""), next_run, now,
                    ),
                )
                conn.commit()
                return self._row_to_schedule(conn.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone())
            finally:
                conn.close()

    def _row_to_schedule(self, row):
        if not row:
            return None
        d = dict(row)
        d["task_template"] = json.loads(d.pop("task_template_json") or "{}")
        d["condition"] = json.loads(d.pop("condition_json") or "{}")
        d["enabled"] = bool(d["enabled"])
        return d

    def list_schedules(self, enabled_only=False):
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM schedules" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY next_run_at ASC"
                return [self._row_to_schedule(r) for r in conn.execute(sql).fetchall()]
            finally:
                conn.close()

    def mark_schedule_triggered(self, schedule_id, task_id, disable=False, next_run_at=0):
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                if disable:
                    conn.execute("UPDATE schedules SET enabled=0, last_run_at=?, last_task_id=? WHERE id=?", (now, str(task_id), str(schedule_id)))
                else:
                    conn.execute("UPDATE schedules SET last_run_at=?, next_run_at=?, last_task_id=? WHERE id=?", (now, float(next_run_at), str(task_id), str(schedule_id)))
                conn.commit()
            finally:
                conn.close()

    # ----- PROJECT MEMORY (Memory Intelligence V3) -----
    def add_project_memory(self, project_name, category, content, file_paths="", device="", source="", verified=False):
        safe_c = redact_text(content, self.redactor).strip()[:600]
        if len(safe_c) < 6:
            return False
        chash = hashlib.sha256(safe_c.lower().encode("utf-8")).hexdigest()[:16]
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO project_memory
                    (project_name, category, content, file_paths, device, source, verified, created_at, content_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        redact_text(project_name, self.redactor)[:120],
                        str(category)[:40],
                        safe_c,
                        redact_text(file_paths, self.redactor)[:400],
                        redact_text(device, self.redactor)[:120],
                        redact_text(source, self.redactor)[:120],
                        1 if verified else 0,
                        time.time(),
                        chash,
                    ),
                )
                conn.commit()
                return True
            finally:
                conn.close()

    def search_project_memory(self, query="", project_name=None, limit=8):
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM project_memory WHERE 1=1"
                params = []
                if project_name:
                    sql += " AND LOWER(project_name) LIKE ?"
                    params.append(f"%{str(project_name).lower()}%")
                sql += " ORDER BY verified DESC, created_at DESC LIMIT 200"
                rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            finally:
                conn.close()
        if not query:
            return rows[:limit]
        q_words = [w for w in str(query).lower().split() if len(w) >= 2]
        scored = []
        for r in rows:
            hay = f"{r['project_name']} {r['category']} {r['content']} {r['file_paths']} {r['device']}".lower()
            sc = sum(2.0 if w in hay else 0.0 for w in set(q_words)) + (0.5 if r.get("verified") else 0.0)
            if sc > 0.5:
                scored.append((sc, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in scored[:limit]]
