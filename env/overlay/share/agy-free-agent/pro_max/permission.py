#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Controlled Autonomy & Permission Engine for Free AI Pro Max V3.
- Chế độ cố định: CONTROLLED (không cho phép agent tự nâng cấp quyền).
- 5 mức quyền: READ, ANALYZE, WRITE, EXECUTE, ADMIN.
- Approval gắn chặt chính xác với (action, params_hash, target, resource, expires_at), dùng 1 lần.
- Timeout / mất kết nối = KHÔNG ĐỒNG Ý.
"""

import re
import json
import hashlib

AUTONOMY_MODE = "CONTROLLED"

PERMISSION_LEVELS = ("READ", "ANALYZE", "WRITE", "EXECUTE", "ADMIN")

# Các file lõi / bảo mật bắt buộc xin phép trước khi ghi hoặc sửa
PROTECTED_PATH_PATTERNS = (
    "agent_core.py",
    "web_agent.py",
    "autonomous_engine.py",
    "context_engine.py",
    "secrets.vault",
    ".vault.key",
    "api_keys_local.json",
    "user_profile.json",
    "provider_config.json",
    "permission.py",
    "pro_max/",
)

# Lệnh shell nguy hiểm / quản trị / xóa dữ liệu / mạng / server bắt buộc xin phép
DANGEROUS_SHELL_RX = re.compile(
    r"(?i)(\brm\s+-rf?\b|\bmv\b|\bchmod\b|\bchown\b|\bkill\b|\bpkill\b|\breboot\b|\bshutdown\b|"
    r"\bsystemctl\s+(restart|stop|disable)\b|\bdocker\s+(rm|rmi|stop|restart|system\s+prune)\b|"
    r"\bufw\b|\biptables\b|\bgit\s+push\b|\bgit\s+reset\s+--hard\b|\bpm\s+uninstall\b|"
    r"\bpkg\s+(remove|uninstall)\b|\bdd\s+if=|\bmkfs\b|>\s*/|truncate\b)"
)

# Các hành động IoT / hạ tầng nguy hiểm bắt buộc xin phép
DANGEROUS_IOT_ACTIONS = {
    "restart", "reboot", "stop", "delete", "remove", "prune", "uninstall",
    "firewall", "open_port", "change_config", "modify_config", "exec_write",
}

READ_ONLY_ACTIONS = {
    "read_file", "grep_search", "find_files", "list_dir", "inspect_project",
    "web_search", "fetch_url", "scan_lan", "health_check", "analyze", "plan",
    "status", "logs", "audit", "summary", "vault_summary", "python_eval_safe",
}


def compute_params_hash(action, params, target="", resource=""):
    canonical = json.dumps(
        {
            "action": str(action),
            "params": params if params is not None else {},
            "target": str(target or ""),
            "resource": str(resource or ""),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


class PermissionPolicy:
    """Đánh giá rủi ro & quyết định cho phép tự động hay bắt buộc chờ approval (CONTROLLED)."""

    def __init__(self, store, audit=None):
        self.mode = AUTONOMY_MODE  # Cố định CONTROLLED
        self.store = store
        self.audit = audit

    def classify_action(self, action, params=None, target="", resource=""):
        act = str(action or "").strip().lower()
        params = params if isinstance(params, dict) else {}
        tgt = str(target or params.get("path") or params.get("target") or "")
        res = str(resource or tgt or act)

        # 1. Hành động đọc / phân tích an toàn -> READ / ANALYZE (tự động)
        if act in READ_ONLY_ACTIONS:
            return {"level": "READ", "requires_approval": False, "side_effect": False, "reason": "Thao tác chỉ đọc/phân tích an toàn."}

        # 2. Chỉnh sửa / ghi / xóa file
        if act in ("write_file", "edit_file", "delete_file", "patch_file", "self_repair_patch"):
            tgt_l = tgt.lower()
            if act == "delete_file":
                return {"level": "ADMIN", "requires_approval": True, "side_effect": True, "reason": "Xóa tệp/dữ liệu cần xác nhận."}
            if any(p in tgt_l for p in PROTECTED_PATH_PATTERNS):
                return {"level": "ADMIN", "requires_approval": True, "side_effect": True, "reason": f"Sửa tệp lõi/bảo mật ({tgt}) cần xác nhận."}
            return {"level": "WRITE", "requires_approval": True, "side_effect": True, "reason": f"Ghi tệp ({tgt}) ở chế độ CONTROLLED cần xác nhận."}

        # 3. Shell / Execute
        if act in ("run_command", "shell", "execute"):
            cmd = str(params.get("command") or params.get("cmd") or "")
            if DANGEROUS_SHELL_RX.search(cmd):
                return {"level": "ADMIN", "requires_approval": True, "side_effect": True, "reason": "Lệnh shell có tác dụng phụ/nguy hiểm cần xác nhận."}
            # Lệnh đọc đơn thuần (ls, df, uptime, ps, cat, head, tail, py_compile, unittest)
            safe_prefixes = ("ls ", "df ", "uptime", "free", "pwd", "date", "whoami", "python3 -m py_compile", "python3 -m unittest", "python3 test_")
            if any(cmd.strip().startswith(sp) for sp in safe_prefixes) and "|" not in cmd and ";" not in cmd and "&&" not in cmd and ">" not in cmd:
                return {"level": "READ", "requires_approval": False, "side_effect": False, "reason": "Lệnh kiểm tra chỉ đọc an toàn."}
            return {"level": "EXECUTE", "requires_approval": True, "side_effect": True, "reason": "Thực thi lệnh shell trong chế độ CONTROLLED cần xác nhận."}

        # 4. Server / Home Assistant / Car / Docker
        if act in ("server_manage", "ha_control", "car_manage", "iot_action"):
            sub = str(params.get("action") or "").lower()
            if sub in ("status", "summary", "audit", "logs", "vault_summary", "list", "info"):
                return {"level": "READ", "requires_approval": False, "side_effect": False, "reason": "Kiểm tra trạng thái hạ tầng/IoT chỉ đọc."}
            if sub in DANGEROUS_IOT_ACTIONS or sub in ("ssh", "service", "call_service", "install", "uninstall"):
                return {"level": "ADMIN", "requires_approval": True, "side_effect": True, "reason": f"Thao tác quản trị/thay đổi trạng thái ({act}:{sub}) cần xác nhận."}
            return {"level": "EXECUTE", "requires_approval": True, "side_effect": True, "reason": f"Thao tác {act}:{sub} cần xác nhận."}

        # 5. Thay đổi cấu hình / provider / migration
        if act in ("update_config", "change_provider", "db_migration", "policy_change"):
            return {"level": "ADMIN", "requires_approval": True, "side_effect": True, "reason": "Thay đổi cấu hình hệ thống/bảo mật bắt buộc xác nhận."}

        # Mặc định an toàn (fail-closed): yêu cầu xác nhận
        return {"level": "EXECUTE", "requires_approval": True, "side_effect": True, "reason": f"Hành động '{act}' chưa thuộc nhóm chỉ đọc an toàn."}

    def check_or_request_approval(self, task_id, action, params=None, target="", resource="", approval_id=None, ttl_sec=600):
        """
        Kiểm tra quyền thực thi:
        - Nếu READ/ANALYZE -> allowed=True.
        - Nếu cần approval:
          - Nếu có approval_id hợp lệ khớp chính xác (action, params_hash) chưa hết hạn chưa dùng -> consume & allowed=True.
          - Ngược lại tạo approval PENDING gắn chặt scope và trả allowed=False.
        """
        cls = self.classify_action(action, params=params, target=target, resource=resource)
        if not cls["requires_approval"]:
            return {"allowed": True, "classification": cls}

        phash = compute_params_hash(action, params, target, resource)
        if approval_id:
            ok, err = self.store.consume_approval(approval_id, action, phash)
            if ok:
                if self.audit:
                    self.audit.log("approval_consumed", task_id=task_id, details={"approval_id": approval_id, "action": action, "level": cls["level"]})
                return {"allowed": True, "classification": cls, "approval_id": approval_id}
            # Không cho tái sử dụng hoặc sai scope
            if self.audit:
                self.audit.log("approval_denied", task_id=task_id, status="denied", details={"approval_id": approval_id, "action": action, "reason": err})
            return {"allowed": False, "classification": cls, "error": err}

        preview = json.dumps(params or {}, ensure_ascii=False)[:350]
        apr = self.store.create_approval(
            task_id=task_id,
            action=action,
            params_hash=phash,
            params_preview=preview,
            target=str(target or ""),
            resource=str(resource or target or action),
            level=cls["level"],
            reason=cls["reason"],
            ttl_sec=ttl_sec,
        )
        if self.audit:
            self.audit.log("approval_requested", task_id=task_id, details={"approval_id": apr["id"], "action": action, "level": cls["level"], "reason": cls["reason"]})
        return {"allowed": False, "classification": cls, "approval": apr}
