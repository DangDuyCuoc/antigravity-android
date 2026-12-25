#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Self-Repair Engine for Free AI Pro Max V3.
Quy trình: DETECT -> COLLECT -> ANALYZE -> PROPOSE -> CHECKPOINT -> APPROVAL -> PATCH -> TEST -> VERIFY.
- Đọc source/log và chạy py_compile/test an toàn có thể tự động.
- Sửa file lõi bắt buộc phải qua PermissionPolicy (CONTROLLED approval).
- Nếu test sau patch thất bại -> tự động rollback về bản gốc.
- Tuyệt đối KHÔNG tự sửa permission policy để mở rộng quyền.
"""

import os
import sys
import subprocess

from .audit import redact_text


class SelfRepairEngine:
    def __init__(self, base_dir, permission, audit=None, external_redactor=None):
        self.base_dir = base_dir
        self.permission = permission
        self.audit = audit
        self.redactor = external_redactor

    def collect_recent_errors(self, max_lines=60):
        """DETECT & COLLECT: đọc error.log / web_agent.log an toàn (READ)."""
        found = {}
        for name in ("error.log", "web_agent.log"):
            p = os.path.join(self.base_dir, name)
            if os.path.isfile(p):
                try:
                    with open(p, "r", encoding="utf-8", errors="ignore") as f:
                        lines = f.readlines()[-max_lines:]
                    txt = redact_text("".join(lines), self.redactor).strip()
                    if txt:
                        found[name] = txt
                except OSError:
                    pass
        return found

    def verify_python_file(self, file_path):
        """TEST an toàn: chạy py_compile không gây tác dụng phụ."""
        if not os.path.isfile(file_path):
            return {"ok": False, "error": f"File not found: {file_path}"}
        res = subprocess.run([sys.executable, "-m", "py_compile", file_path], capture_output=True, text=True, timeout=15)
        return {
            "ok": res.returncode == 0,
            "returncode": res.returncode,
            "stderr": redact_text(res.stderr, self.redactor)[:500],
        }

    def apply_patch_with_rollback(self, task_id, file_path, old_text, new_text, approval_id=None, test_cmd=None):
        """
        CHECKPOINT -> APPROVAL -> PATCH -> TEST -> VERIFY (tự rollback nếu fail).
        Cấm tự sửa permission.py.
        """
        norm = os.path.abspath(file_path)
        if os.path.basename(norm) == "permission.py":
            return {"ok": False, "error": "CẤM tự sửa permission.py để mở rộng quyền."}

        chk = self.permission.check_or_request_approval(
            task_id=task_id,
            action="self_repair_patch",
            params={"file": norm, "old_len": len(old_text), "new_len": len(new_text)},
            target=norm,
            resource=norm,
            approval_id=approval_id,
        )
        if not chk["allowed"]:
            return {"ok": False, "waiting_approval": True, "approval": chk.get("approval"), "error": chk.get("error")}

        if not os.path.isfile(norm):
            return {"ok": False, "error": f"Không tìm thấy tệp: {norm}"}

        with open(norm, "r", encoding="utf-8") as _rf:
            original = _rf.read()
        if old_text not in original:
            return {"ok": False, "error": "Không tìm thấy đoạn mã cần vá (old_text mismatch)."}

        patched = original.replace(old_text, new_text, 1)
        try:
            with open(norm, "w", encoding="utf-8") as f:
                f.write(patched)

            # TEST 1: py_compile nếu là file .py
            if norm.endswith(".py"):
                vc = self.verify_python_file(norm)
                if not vc["ok"]:
                    raise RuntimeError(f"py_compile failed: {vc['stderr']}")

            # TEST 2: lệnh test bổ sung nếu có (chỉ cho phép lệnh test an toàn)
            if test_cmd and isinstance(test_cmd, list):
                tr = subprocess.run(test_cmd, capture_output=True, text=True, timeout=30)
                if tr.returncode != 0:
                    raise RuntimeError(f"Test failed: {tr.stderr[:300]}")

            if self.audit:
                self.audit.log("self_repair_verified", task_id=task_id, details={"file": norm})
            return {"ok": True, "verified": True, "file": norm}
        except Exception as ex:
            # Tự động ROLLBACK về bản gốc
            with open(norm, "w", encoding="utf-8") as f:
                f.write(original)
            if self.audit:
                self.audit.log("self_repair_rolled_back", task_id=task_id, status="rollback", details={"file": norm, "reason": str(ex)[:250]})
            return {"ok": False, "rolled_back": True, "error": str(ex)}
