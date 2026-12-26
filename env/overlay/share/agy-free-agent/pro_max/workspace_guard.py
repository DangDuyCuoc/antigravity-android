#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Isolated Workspace & Staging Guard for Free AI Pro Max+.
- Khóa tệp theo Worker (acquire_file_lock) chống 2 Worker ghi đè cùng 1 file.
- Hỗ trợ staging cách ly (bản sao tạm + unified diff + checkpoint + rollback).
- Tích hợp Git branch/worktree nếu thư mục là Git repo hợp lệ.
- TUYỆT ĐỐI KHÔNG tự động apply/merge thay đổi chưa qua kiểm thử (verified=True).
100% Python Standard Library.
"""

import os
import sys
import time
import shutil
import difflib
import subprocess
import threading


class WorkspaceGuard:
    def __init__(self, staging_root):
        self.staging_root = os.path.abspath(staging_root)
        os.makedirs(self.staging_root, exist_ok=True)
        self._lock = threading.RLock()
        self._file_locks = {}  # abs_path -> owner_id
        self._sessions = {}    # stage_id -> metadata

    # ----- File Lock chống 2 Worker ghi đè nhau -----
    def acquire_file_lock(self, file_path, owner_id):
        ap = os.path.abspath(file_path)
        with self._lock:
            cur = self._file_locks.get(ap)
            if cur is not None and cur != str(owner_id):
                return False, f"File đang bị khóa bởi {cur}"
            self._file_locks[ap] = str(owner_id)
            return True, None

    def release_file_lock(self, file_path, owner_id):
        ap = os.path.abspath(file_path)
        with self._lock:
            if self._file_locks.get(ap) == str(owner_id):
                self._file_locks.pop(ap, None)

    def release_all_for_owner(self, owner_id):
        with self._lock:
            for k in [p for p, o in self._file_locks.items() if o == str(owner_id)]:
                self._file_locks.pop(k, None)

    # ----- Isolated Staging + Diff + Verify Gate + Rollback -----
    def stage_edit(self, target_path, new_content, owner_id="worker-1"):
        """Tạo bản staging cách ly, tính unified diff, chưa chạm vào file thật."""
        ap = os.path.abspath(target_path)
        ok, err = self.acquire_file_lock(ap, owner_id)
        if not ok:
            return {"ok": False, "error": err}

        old_content = ""
        if os.path.isfile(ap):
            with open(ap, "r", encoding="utf-8", errors="ignore") as f:
                old_content = f.read()

        stage_id = f"stg_{int(time.time() * 1000)}_{os.urandom(2).hex()}"
        stage_dir = os.path.join(self.staging_root, stage_id)
        os.makedirs(stage_dir, exist_ok=True)
        staged_file = os.path.join(stage_dir, os.path.basename(ap))
        backup_file = os.path.join(stage_dir, os.path.basename(ap) + ".orig")

        with open(backup_file, "w", encoding="utf-8") as bf:
            bf.write(old_content)
        with open(staged_file, "w", encoding="utf-8") as sf:
            sf.write(new_content)

        diff_lines = list(
            difflib.unified_diff(
                old_content.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{os.path.basename(ap)}",
                tofile=f"b/{os.path.basename(ap)}",
                n=2,
            )
        )
        diff_text = "".join(diff_lines)[:4000]

        meta = {
            "stage_id": stage_id,
            "target_path": ap,
            "staged_file": staged_file,
            "backup_file": backup_file,
            "owner_id": str(owner_id),
            "verified": False,
            "verify_report": None,
            "applied": False,
            "diff": diff_text,
            "created_at": time.time(),
        }
        with self._lock:
            self._sessions[stage_id] = meta
        return {"ok": True, "stage_id": stage_id, "diff": diff_text, "staged_file": staged_file}

    def verify_stage(self, stage_id, test_cmd=None):
        """Kiểm thử trên bản staged (py_compile nếu là .py + lệnh test nếu có)."""
        with self._lock:
            meta = self._sessions.get(stage_id)
        if not meta:
            return {"ok": False, "error": "Stage not found"}

        staged_file = meta["staged_file"]
        evidence = []
        try:
            if staged_file.endswith(".py"):
                r = subprocess.run([sys.executable, "-m", "py_compile", staged_file], capture_output=True, text=True, timeout=15)
                evidence.append({"check": "py_compile", "rc": r.returncode, "stderr": r.stderr[:300]})
                if r.returncode != 0:
                    meta["verified"] = False
                    meta["verify_report"] = evidence
                    return {"ok": False, "verified": False, "evidence": evidence}
            if test_cmd and isinstance(test_cmd, list):
                r2 = subprocess.run(test_cmd, capture_output=True, text=True, timeout=30)
                evidence.append({"check": "test_cmd", "rc": r2.returncode, "stderr": r2.stderr[:300]})
                if r2.returncode != 0:
                    meta["verified"] = False
                    meta["verify_report"] = evidence
                    return {"ok": False, "verified": False, "evidence": evidence}
            meta["verified"] = True
            meta["verify_report"] = evidence
            return {"ok": True, "verified": True, "evidence": evidence}
        except Exception as ex:
            meta["verified"] = False
            meta["verify_report"] = [{"check": "exception", "error": str(ex)}]
            return {"ok": False, "verified": False, "error": str(ex)}

    def apply_stage(self, stage_id):
        """Áp dụng bản staged vào file thật — CHẶN TUYỆT ĐỐI nếu chưa verified=True."""
        with self._lock:
            meta = self._sessions.get(stage_id)
        if not meta:
            return {"ok": False, "error": "Stage not found"}
        if not meta.get("verified"):
            return {"ok": False, "error": "BLOCKED: Không được apply/merge thay đổi chưa qua kiểm thử (verified=False)."}
        shutil.copy2(meta["staged_file"], meta["target_path"])
        meta["applied"] = True
        self.release_file_lock(meta["target_path"], meta["owner_id"])
        return {"ok": True, "applied": True, "target_path": meta["target_path"]}

    def rollback_stage(self, stage_id):
        """Khôi phục file thật về bản checkpoint `.orig` và mở khóa."""
        with self._lock:
            meta = self._sessions.get(stage_id)
        if not meta:
            return {"ok": False, "error": "Stage not found"}
        if meta.get("applied") and os.path.isfile(meta["backup_file"]):
            shutil.copy2(meta["backup_file"], meta["target_path"])
            meta["applied"] = False
        self.release_file_lock(meta["target_path"], meta["owner_id"])
        return {"ok": True, "rolled_back": True, "target_path": meta["target_path"]}

    def cleanup_stage(self, stage_id):
        with self._lock:
            meta = self._sessions.pop(stage_id, None)
        if meta:
            self.release_file_lock(meta["target_path"], meta["owner_id"])
            shutil.rmtree(os.path.dirname(meta["staged_file"]), ignore_errors=True)

    # ----- Optional Git Worktree Support -----
    def is_git_repo(self, path):
        try:
            r = subprocess.run(["git", "-C", os.path.abspath(path), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True, timeout=5)
            return r.returncode == 0 and r.stdout.strip() == "true"
        except Exception:
            return False
