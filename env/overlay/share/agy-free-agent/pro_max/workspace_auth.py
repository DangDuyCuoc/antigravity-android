#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Workspace Authorization & Project Isolation for Free AI Pro Max+.
- Project Discovery (read-only metadata, không bao giờ tự chọn dự án).
- Workspace Authorization: tách riêng 6 quyền DISCOVER, READ, BUILD, WRITE, DELETE, GIT.
  Không suy diễn quyền ghi/xóa/build/git từ quyền đọc.
- Project Isolation: quản lý FreeAI_Lab, chặn truy cập chéo dự án, path traversal (`..`),
  symlink escape và shell command vượt khỏi workspace được cấp quyền.
- Bảo vệ toàn bộ dự án thật trong `/storage/emulated/0/Documents`: cấm mọi thao tác sửa/xóa/build/git
  khi chưa có WorkspaceGrant tường minh khớp đúng `project_root` và quyền tương ứng.
- 100% Python Standard Library.
"""

import os
import re
import json
import shlex
import time
import threading

DOCUMENTS_ROOT = "/storage/emulated/0/Documents"
ALL_PERMISSIONS = ("DISCOVER", "READ", "BUILD", "WRITE", "DELETE", "GIT")
MUTATING_PERMISSIONS = frozenset(("BUILD", "WRITE", "DELETE", "GIT"))

TOOL_REQUIRED_PERM = {
    "read_file": "READ",
    "grep_search": "READ",
    "find_files": "READ",
    "list_dir": "READ",
    "inspect_project": "READ",
    "edit_file": "WRITE",
    "write_file": "WRITE",
    "git_checkpoint": "GIT",
}

# Các tiền tố binary/toolchain/cache build được phép xuất hiện trong shell command mà không coi là vượt workspace
# (Tuyệt đối KHÔNG bao gồm /storage/emulated/0/Documents, FreeAI_Lab hay .gemini/config/AIAgent)
_SAFE_EXEC_PREFIXES = (
    "/dev/null",
    "/system/bin/",
    "/data/user/0/com.agy/files/usr/",
    "/data/user/0/com.agy/files/gradle_home",
    "/data/user/0/com.agy/files/.gradle",
    "/data/user/0/com.agy/files/.android",
    "/data/user/0/com.agy/files/.cargo",
    "/data/user/0/com.agy/files/.rustup",
    "/data/user/0/com.agy/files/.npm",
    "/data/user/0/com.agy/files/.cache",
    "/data/user/0/com.agy/files/.local",
    "/data/user/0/com.agy/files/tmp",
    "/storage/emulated/0/Download",
    "/sdcard/Download",
    "/usr/bin/",
    "/bin/",
    "/tmp/",
)

_STACK_MARKERS = (
    ("package.json", "node/js"),
    ("build.gradle", "android/gradle"),
    ("build.gradle.kts", "android/gradle"),
    ("pyproject.toml", "python"),
    ("requirements.txt", "python"),
    ("Cargo.toml", "rust"),
    ("go.mod", "go"),
    ("Makefile", "make"),
    (".git", "git"),
)

_DELETE_CMD_RX = re.compile(r"(?:^|[;&|]\s*)(?:rm|rmdir|unlink|shred)\b|\bfind\b[^\n;|&]*\s-delete\b")
_GIT_MUTATE_RX = re.compile(
    r"\bgit\s+(?:add|commit|push|pull|merge|rebase|reset|checkout|switch|clean|cherry-pick|revert|tag|stash|branch\s+-[dDmM])\b"
)
_BUILD_CMD_RX = re.compile(
    r"(?:\bgradlew\b|\bgradle\b|\bnpm\s+run\s+build\b|\byarn\s+build\b|\bpnpm\s+build\b|\bmake\b|\bcmake\b|\bcargo\s+build\b|\bjavac\b|\baapt2?\b|build[^\s]*\.sh\b)"
)
_WRITE_CMD_RX = re.compile(
    r"(?:^|[;&|]\s*)(?:mv|cp|touch|mkdir|chmod|chown|patch|tee)\b|\bsed\s+[^\n;|&]*-i\b|>{1,2}\s*[^\s&]|open\([^)]*['\"][wax+]"
)
_CD_TARGET_RX = re.compile(r"(?:^|[;&|]\s*)cd\s+([^\s;&|]+)")
_ABS_PATH_RX = re.compile(r"(/(?:storage|sdcard|data|etc|proc|tmp|var|home|root|mnt)[A-Za-z0-9_.\-/~]*)")
_REL_TRAVERSAL_RX = re.compile(r"(?:^|[\s'\"=:(])(\.\.(?:/[^\s'\";&|)]*)?)")


def normalize_android_path(path):
    """Chuẩn hóa alias /sdcard -> /storage/emulated/0 và expanduser."""
    if not path:
        return ""
    p = os.path.expanduser(str(path).strip())
    if p == "/sdcard":
        p = "/storage/emulated/0"
    elif p.startswith("/sdcard/"):
        p = "/storage/emulated/0/" + p[len("/sdcard/"):]
    return p


def resolve_real_path(path, base_dir=None):
    """
    Resolve đường dẫn thật (`realpath`) chống `..` và symlink escape,
    kể cả khi file/thư mục đích chưa tồn tại (resolve cha gần nhất còn tồn tại rồi nối phần đuôi).
    """
    p = normalize_android_path(path)
    if not p:
        return ""
    if not os.path.isabs(p):
        p = os.path.join(base_dir or os.getcwd(), p)
    p = os.path.normpath(p)
    if os.path.exists(p) or os.path.islink(p):
        return os.path.realpath(p)
    # Tìm tổ tiên gần nhất đã tồn tại để giải quyết symlink ở tầng cha
    tail_parts = []
    cur = p
    while True:
        parent, name = os.path.split(cur)
        if not name or parent == cur:
            break
        tail_parts.append(name)
        cur = parent
        if os.path.exists(cur) or os.path.islink(cur):
            real_base = os.path.realpath(cur)
            return os.path.normpath(os.path.join(real_base, *reversed(tail_parts)))
    return os.path.realpath(p)


def is_within_root(target_path, root_path, base_dir=None):
    """Trả True nếu `target_path` (sau khi resolve mọi `..` và symlink) nằm gọn trong `root_path`."""
    if not target_path or not root_path:
        return False
    real_root = resolve_real_path(root_path)
    real_target = resolve_real_path(target_path, base_dir=base_dir)
    try:
        return os.path.commonpath([real_target, real_root]) == real_root
    except ValueError:
        return False


def classify_shell_permissions(command):
    """Suy ra tập quyền yêu cầu từ câu lệnh shell (tách riêng READ, WRITE, DELETE, BUILD, GIT)."""
    cmd = str(command or "").strip()
    if not cmd:
        return {"READ"}
    perms = set()
    if _DELETE_CMD_RX.search(cmd):
        perms.add("DELETE")
    if _GIT_MUTATE_RX.search(cmd):
        perms.add("GIT")
    if _BUILD_CMD_RX.search(cmd):
        perms.add("BUILD")
    if _WRITE_CMD_RX.search(cmd):
        perms.add("WRITE")
    if not perms:
        perms.add("READ")
    return perms


def extract_shell_paths(command, cwd_root=None):
    """
    Trích xuất các đường dẫn (tuyệt đối, `cd ...`, và tương đối chứa `..` hoặc tên file)
    từ câu lệnh shell để kiểm tra vượt biên workspace.
    """
    cmd = str(command or "")
    paths = []

    for m in _CD_TARGET_RX.finditer(cmd):
        raw = m.group(1).strip("'\"")
        if raw and raw != "-":
            paths.append(raw)

    for m in _ABS_PATH_RX.finditer(cmd):
        raw = m.group(1).rstrip("'\";&|),")
        if raw and not any(raw == p or raw.startswith(p) for p in _SAFE_EXEC_PREFIXES):
            paths.append(raw)

    for m in _REL_TRAVERSAL_RX.finditer(cmd):
        raw = m.group(1).strip("'\"")
        if raw:
            paths.append(raw)

    # Bắt thêm token symlink/đường dẫn tương đối khi shlex parse được
    try:
        tokens = shlex.split(cmd)
    except Exception:
        tokens = cmd.split()

    for tok in tokens:
        if not tok or tok.startswith("-"):
            continue
        check_tok = tok.split("=", 1)[1] if ("=" in tok and not tok.startswith(("/", "."))) else tok
        if not check_tok:
            continue
        if check_tok.startswith("~") or check_tok.startswith("$HOME"):
            paths.append(check_tok.replace("$HOME", os.path.expanduser("~")))
        elif cwd_root and ("/" in check_tok or os.path.islink(os.path.join(cwd_root, check_tok))):
            if not check_tok.startswith(("http://", "https://")) and not any(check_tok == p or check_tok.startswith(p) for p in _SAFE_EXEC_PREFIXES):
                paths.append(check_tok)

    # Khử trùng lặp giữ thứ tự
    seen = set()
    out = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


_GRANT_ROOT_KV_RX = re.compile(r"(?i)project[_\s\-]*root\s*[:=]\s*['\"`]?(/[^\s'\"`,;]+)['\"`]?")
_GRANT_PERMS_KV_RX = re.compile(r"(?i)(?:permissions?|quyền(?:\s+cho\s+phép)?)\s*[:=]\s*([^\n;]+)")
_PERM_TOKEN_RX = re.compile(r"\b(DISCOVER|READ|BUILD|WRITE|DELETE|GIT)\b", re.IGNORECASE)
_GRANT_INTENT_RX = re.compile(r"(?i)(project[_\s\-]*root|cấp\s+quyền|cho\s+phép|ủy\s+quyền|authorize|grant\s+workspace)")


def parse_grant_instruction(text):
    """
    Phân tích chỉ thị cấp quyền workspace tường minh từ người dùng trong chat.
    Ví dụ:
      project_root = /data/user/0/com.agy/files/.gemini/config/AIAgent/FreeAI_Lab
      permissions = READ, WRITE, BUILD
    Trả dict {"project_root": str, "permissions": list[str], "only_grant": bool} hoặc None.
    Tuyệt đối KHÔNG tự suy diễn hay tự thêm quyền ngoài danh sách người dùng ghi rõ.
    """
    raw = str(text or "").strip()
    if not raw or not _GRANT_INTENT_RX.search(raw):
        return None

    m_root = _GRANT_ROOT_KV_RX.search(raw)
    root_path = m_root.group(1).strip().rstrip(".,;)") if m_root else ""
    if not root_path:
        # Fallback: tìm đường dẫn tuyệt đối là thư mục nếu người dùng viết tự nhiên kèm từ khóa cấp quyền
        for cand in _ABS_PATH_RX.findall(raw):
            c = cand.strip().rstrip(".,;)'\"`")
            if c and os.path.isdir(normalize_android_path(c)):
                root_path = c
                break
    if not root_path:
        return None

    m_perms = _GRANT_PERMS_KV_RX.search(raw)
    perm_source = m_perms.group(1) if m_perms else raw
    found_perms = []
    for p in _PERM_TOKEN_RX.findall(perm_source):
        up = p.upper()
        if up in ALL_PERMISSIONS and up not in found_perms:
            found_perms.append(up)
    if not found_perms:
        return None

    # Kiểm tra xem tin nhắn chỉ là lệnh cấp quyền hay có kèm thêm yêu cầu công việc
    cleaned = _GRANT_ROOT_KV_RX.sub("", raw)
    cleaned = _GRANT_PERMS_KV_RX.sub("", cleaned)
    cleaned = re.sub(r"(?i)\b(cấp\s+quyền|cho\s+phép|ủy\s+quyền|authorize|grant|workspace|chỉ|vào|cho|các|quyền|sau|nhé|đi|ạ)\b", "", cleaned)
    cleaned = re.sub(r"[\s,.:;\-=`'\"\[\]()/]+", "", cleaned)
    only_grant = len(cleaned) < 12

    return {
        "project_root": root_path,
        "permissions": found_perms,
        "only_grant": only_grant,
    }


class WorkspaceGrant:
    """Giấy phép truy cập workspace gắn chặt 1 project_root và tập quyền tường minh."""

    def __init__(self, scope_id, project_root, permissions, granted_by="user", created_at=None):
        self.scope_id = str(scope_id)
        self.project_root = resolve_real_path(project_root)
        valid_perms = frozenset(p.upper() for p in (permissions or ()) if str(p).upper() in ALL_PERMISSIONS)
        self.permissions = valid_perms
        self.granted_by = str(granted_by or "user")
        self.created_at = float(created_at) if created_at is not None else time.time()

    def to_dict(self):
        return {
            "scope_id": self.scope_id,
            "project_root": self.project_root,
            "permissions": sorted(self.permissions),
            "granted_by": self.granted_by,
            "created_at": self.created_at,
        }


class WorkspaceAuthorizer:
    """
    Bộ kiểm soát ủy quyền Workspace & cô lập dự án ở tầng thực thi tool.
    """

    def __init__(self, audit=None, lab_root=None, documents_root=DOCUMENTS_ROOT, grants_path=None):
        self.audit = audit
        self.documents_root = resolve_real_path(documents_root)
        self.lab_root = resolve_real_path(
            lab_root or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "FreeAI_Lab")
        )
        self.grants_path = grants_path
        self._lock = threading.RLock()
        self._grants = {}  # scope_id -> WorkspaceGrant
        self._pending_requests = {}  # scope_id -> pending workspace approval dict
        self._strict_scopes = set()  # scope_id bắt buộc phải có project_root mới được chạy tool
        self._ensure_lab_workspace()
        self._load_grants()

    def _load_grants(self):
        if not self.grants_path or not os.path.isfile(self.grants_path):
            return
        try:
            with open(self.grants_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return
            with self._lock:
                for sid, item in data.items():
                    if not isinstance(item, dict):
                        continue
                    pr = item.get("project_root", "")
                    perms = item.get("permissions", [])
                    if pr and os.path.isdir(resolve_real_path(pr)) and perms:
                        self._grants[str(sid)] = WorkspaceGrant(
                            sid, pr, perms, granted_by=item.get("granted_by", "user"), created_at=item.get("created_at")
                        )
        except Exception:
            pass

    def _save_grants(self):
        if not self.grants_path:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.grants_path)), exist_ok=True)
            with self._lock:
                payload = {sid: g.to_dict() for sid, g in self._grants.items()}
            tmp = self.grants_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.grants_path)
        except Exception:
            pass

    def _ensure_lab_workspace(self):
        try:
            os.makedirs(self.lab_root, exist_ok=True)
            readme = os.path.join(self.lab_root, "README.md")
            if not os.path.exists(readme):
                with open(readme, "w", encoding="utf-8") as f:
                    f.write(
                        "# FreeAI_Lab\n\n"
                        "Workspace thử nghiệm cô lập dành riêng cho Autonomous Coding Challenge và kiểm thử.\n"
                        "Tuyệt đối không dùng dự án thật trong `/storage/emulated/0/Documents` làm test fixture.\n"
                    )
        except Exception:
            pass

    def _audit(self, event_type, details=None, status="ok", actor="workspace_auth"):
        if self.audit is not None:
            try:
                self.audit.log(event_type, actor=actor, details=details or {}, status=status)
            except Exception:
                pass

    # ----- 1. PROJECT DISCOVERY (READ-ONLY METADATA, NEVER AUTO-SELECT) -----
    def discover_projects(self, root=None):
        """
        Quét metadata cấp 1 của các dự án trong Documents (chỉ quyền DISCOVER).
        Không đọc nội dung source code, không tự chọn dự án để sửa.
        """
        scan_root = resolve_real_path(root or self.documents_root)
        projects = []
        if not os.path.isdir(scan_root):
            return {"root": scan_root, "permission": "DISCOVER", "auto_selected": False, "projects": []}

        try:
            entries = sorted(os.listdir(scan_root))
        except Exception as e:
            return {"root": scan_root, "permission": "DISCOVER", "auto_selected": False, "projects": [], "error": str(e)}

        for name in entries:
            if name.startswith("."):
                continue
            full = os.path.join(scan_root, name)
            if not os.path.isdir(full) or os.path.islink(full):
                continue
            markers = []
            try:
                sub_items = set(os.listdir(full))
            except Exception:
                sub_items = set()
            for fname, stack in _STACK_MARKERS:
                if fname in sub_items and stack not in markers:
                    markers.append(stack)
            if not markers and any(s.endswith(".py") for s in sub_items):
                markers.append("python")
            try:
                mtime = os.path.getmtime(full)
            except Exception:
                mtime = 0
            projects.append({
                "name": name,
                "path": full,
                "stacks": markers,
                "mtime": mtime,
            })

        self._audit("workspace_discover", details={"root": scan_root, "count": len(projects)})
        return {
            "root": scan_root,
            "permission": "DISCOVER",
            "auto_selected": False,
            "projects": projects,
        }

    # ----- 2. WORKSPACE GRANT MANAGEMENT (NO AUTO-SWITCH / NO SCOPE EXPANSION) -----
    def infer_documents_project_root(self, path):
        """
        Từ đường dẫn nằm trong `/storage/emulated/0/Documents/<TenDuAn>/...`,
        trích chính xác thư mục dự án cấp 1 `/storage/emulated/0/Documents/<TenDuAn>`.
        Tuyệt đối không trả thư mục gốc `/storage/emulated/0/Documents`.
        """
        real_p = resolve_real_path(path)
        if not real_p or not is_within_root(real_p, self.documents_root):
            return ""
        rel = os.path.relpath(real_p, self.documents_root)
        if not rel or rel in (".", "..") or rel.startswith(".."):
            return ""
        top = rel.split(os.sep)[0].strip()
        if not top or top.startswith("."):
            return ""
        return os.path.join(self.documents_root, top)

    def record_pending_request(self, scope_id, project_root, permissions, tool_name="", target="", reason=""):
        sid = str(scope_id or "default")
        perms = sorted({str(p).upper() for p in (permissions or ()) if str(p).upper() in ALL_PERMISSIONS})
        if "READ" not in perms:
            perms = sorted(set(perms) | {"READ"})
        req = {
            "scope_id": sid,
            "project_root": resolve_real_path(project_root),
            "permissions": perms,
            "tool": str(tool_name or ""),
            "target": str(target or "")[:240],
            "reason": str(reason or ""),
            "created_at": time.time(),
        }
        with self._lock:
            self._pending_requests[sid] = req
        self._audit("workspace_approval_requested", details=req, status="pending")
        return req

    def get_pending_request(self, scope_id):
        with self._lock:
            return self._pending_requests.get(str(scope_id or "default"))

    def clear_pending_request(self, scope_id):
        with self._lock:
            return self._pending_requests.pop(str(scope_id or "default"), None)

    def grant_workspace(self, scope_id, project_root, permissions, granted_by="user", explicit_switch=False, create_if_missing=False):
        """Cấp quyền tường minh cho `scope_id` vào đúng `project_root`."""
        sid = str(scope_id or "default")
        real_root = resolve_real_path(project_root)
        if create_if_missing and real_root and not os.path.exists(real_root):
            try:
                os.makedirs(real_root, exist_ok=True)
                real_root = resolve_real_path(real_root)
            except Exception as e:
                return None, f"Không thể tạo thư mục dự án `{project_root}`: {e}"
        if not real_root or not os.path.isdir(real_root):
            self._audit(
                "workspace_auth_denied",
                details={"scope_id": sid, "project_root": project_root, "reason": "project_root không tồn tại"},
                status="blocked",
            )
            return None, f"project_root không tồn tại hoặc không phải thư mục: {project_root}"

        req_perms = frozenset(str(p).upper() for p in (permissions or ()) if str(p).upper() in ALL_PERMISSIONS)
        if not req_perms:
            return None, "Danh sách quyền không hợp lệ."

        with self._lock:
            existing = self._grants.get(sid)
            if existing is not None:
                if existing.project_root != real_root and not explicit_switch:
                    msg = f"Từ chối tự chuyển workspace từ `{existing.project_root}` sang `{real_root}` khi chưa thu hồi/xác nhận."
                    self._audit(
                        "workspace_auth_denied",
                        details={"scope_id": sid, "from": existing.project_root, "to": real_root, "reason": "auto_switch_blocked"},
                        status="blocked",
                    )
                    return None, msg
                if existing.project_root == real_root and not req_perms.issubset(existing.permissions) and not explicit_switch:
                    msg = f"Từ chối tự mở rộng quyền từ {sorted(existing.permissions)} lên {sorted(req_perms)} khi chưa xác nhận."
                    self._audit(
                        "workspace_auth_denied",
                        details={"scope_id": sid, "project_root": real_root, "from_perms": sorted(existing.permissions), "to_perms": sorted(req_perms)},
                        status="blocked",
                    )
                    return None, msg

            grant = WorkspaceGrant(sid, real_root, req_perms, granted_by=granted_by)
            self._grants[sid] = grant
            self._save_grants()
            self._audit("workspace_granted", details=grant.to_dict())
            return grant, None

    def revoke_workspace(self, scope_id):
        sid = str(scope_id or "default")
        with self._lock:
            removed = self._grants.pop(sid, None)
            self._strict_scopes.discard(sid)
        if removed:
            self._save_grants()
            self._audit("workspace_revoked", details={"scope_id": sid, "project_root": removed.project_root})
        return removed is not None

    def get_grant(self, scope_id):
        with self._lock:
            return self._grants.get(str(scope_id or "default"))

    def set_strict_scope(self, scope_id, strict=True):
        """Đánh dấu scope bắt buộc phải có project_root mới được chạy tool filesystem."""
        sid = str(scope_id or "default")
        with self._lock:
            if strict:
                self._strict_scopes.add(sid)
            else:
                self._strict_scopes.discard(sid)

    def is_in_protected_documents(self, path, base_dir=None):
        """Kiểm tra path (sau resolve symlink & `..`) có chạm vào `/storage/emulated/0/Documents` không."""
        return is_within_root(path, self.documents_root, base_dir=base_dir)

    def is_in_lab(self, path, base_dir=None):
        """Kiểm tra path có nằm trong workspace thử nghiệm `FreeAI_Lab` không."""
        return is_within_root(path, self.lab_root, base_dir=base_dir)

    def validate_task_workspace(self, payload, kind="general"):
        """
        Kiểm tra task coding/workspace có `project_root` hợp lệ chưa.
        Nếu thiếu hoặc không hợp lệ -> trả `NEEDS_AUTHORIZATION` và ghi Audit Log.
        """
        payload = payload or {}
        needs_ws = bool(payload.get("require_project_root")) or str(kind or "") in ("coding", "workspace_edit", "build")
        if not needs_ws:
            return {"authorized": True, "status": "OK"}

        pr = str(payload.get("project_root") or "").strip()
        if not pr:
            self._audit(
                "workspace_auth_denied",
                details={"kind": kind, "reason": "missing_project_root"},
                status="blocked",
            )
            return {
                "authorized": False,
                "status": "NEEDS_AUTHORIZATION",
                "reason": "Task lập trình/thao tác dự án chưa có `project_root` được người dùng chỉ định.",
            }

        real_pr = resolve_real_path(pr)
        if not os.path.isdir(real_pr):
            self._audit(
                "workspace_auth_denied",
                details={"kind": kind, "project_root": pr, "reason": "invalid_project_root"},
                status="blocked",
            )
            return {
                "authorized": False,
                "status": "NEEDS_AUTHORIZATION",
                "reason": f"`project_root` không tồn tại hoặc không hợp lệ: {pr}",
            }

        return {"authorized": True, "status": "OK", "project_root": real_pr}

    # ----- 3. TOOL-LAYER ENFORCEMENT -----
    def _deny(self, scope_id, tool_name, reason, required_perms=None, target="", pending_request=None):
        self._audit(
            "workspace_auth_denied",
            details={
                "scope_id": str(scope_id),
                "tool": str(tool_name),
                "required_perms": sorted(required_perms or []),
                "target": str(target)[:300],
                "reason": str(reason),
            },
            status="blocked",
        )
        res = {
            "allowed": False,
            "status": "NEEDS_AUTHORIZATION",
            "error": f"🔒 [NEEDS_AUTHORIZATION] {reason}",
        }
        if pending_request:
            res["pending_request"] = pending_request
        return res

    def enforce_tool(self, tool_name, args, scope_id="default"):
        """
        Kiểm tra ủy quyền và cô lập workspace ngay tại tầng thực thi tool.
        Áp dụng cho: run_command, edit_file, write_file, read_file, find_files,
        list_dir, grep_search, inspect_project, git_checkpoint.
        """
        tname = str(tool_name or "")
        args = args or {}
        sid = str(scope_id or "default")

        if tname not in TOOL_REQUIRED_PERM and tname != "run_command":
            return {"allowed": True}

        grant = self.get_grant(sid)
        with self._lock:
            is_strict = sid in self._strict_scopes

        # --- Nhánh A: Tool filesystem trực tiếp ---
        if tname in TOOL_REQUIRED_PERM:
            req_perm = TOOL_REQUIRED_PERM[tname]
            raw_path = str(args.get("path") or "").strip()
            if not raw_path and tname in ("list_dir", "grep_search", "find_files", "inspect_project"):
                raw_path = grant.project_root if grant else "."

            if grant is None:
                if is_strict:
                    return self._deny(
                        sid, tname,
                        f"Phiên `{sid}` chưa được cấp quyền workspace (`project_root`) cho `{tname}`.",
                        required_perms=[req_perm], target=raw_path,
                    )
                # Bảo vệ tuyệt đối các dự án thật trong /storage/emulated/0/Documents
                if raw_path and self.is_in_protected_documents(raw_path) and req_perm in MUTATING_PERMISSIONS:
                    doc_proj = self.infer_documents_project_root(raw_path)
                    pend = None
                    if doc_proj:
                        pend = self.record_pending_request(
                            sid, doc_proj, [req_perm], tool_name=tname, target=raw_path,
                            reason=f"Thao tác `{req_perm}` lên dự án trong Documents (`{doc_proj}`)",
                        )
                    return self._deny(
                        sid, tname,
                        f"Từ chối thao tác `{req_perm}` lên dự án trong Documents (`{raw_path}`) khi chưa được Chú Cuội đồng ý. Dừng lại hỏi Chú Cuội, tuyệt đối không tự lách sang thư mục khác.",
                        required_perms=[req_perm], target=raw_path, pending_request=pend,
                    )
                return {"allowed": True}

            # Có grant -> cưỡng chế chặt cả quyền lẫn biên workspace (chống traversal & symlink escape)
            if req_perm not in grant.permissions:
                pend = self.record_pending_request(
                    sid, grant.project_root, list(grant.permissions) + [req_perm], tool_name=tname, target=raw_path,
                    reason=f"Cần thêm quyền `{req_perm}` trong `{grant.project_root}`",
                )
                return self._deny(
                    sid, tname,
                    f"Thiếu quyền `{req_perm}` cho `{tname}` trong workspace `{grant.project_root}` (quyền hiện có: {sorted(grant.permissions)}).",
                    required_perms=[req_perm], target=raw_path, pending_request=pend,
                )

            if not raw_path:
                return self._deny(
                    sid, tname,
                    f"Thiếu đường dẫn `path` cho `{tname}` trong workspace `{grant.project_root}`.",
                    required_perms=[req_perm], target=raw_path,
                )

            if not is_within_root(raw_path, grant.project_root, base_dir=grant.project_root):
                real_target = resolve_real_path(raw_path, base_dir=grant.project_root)
                pend = None
                if self.is_in_protected_documents(raw_path):
                    doc_proj = self.infer_documents_project_root(raw_path)
                    if doc_proj:
                        pend = self.record_pending_request(
                            sid, doc_proj, [req_perm], tool_name=tname, target=raw_path,
                            reason=f"Chuyển sang thao tác `{req_perm}` trên dự án Documents (`{doc_proj}`)",
                        )
                return self._deny(
                    sid, tname,
                    f"Chặn truy cập vượt ngoài workspace được cấp quyền (`{raw_path}` -> `{real_target}` nằm ngoài `{grant.project_root}`).",
                    required_perms=[req_perm], target=raw_path, pending_request=pend,
                )
            return {"allowed": True}

        # --- Nhánh B: run_command ---
        cmd = str(args.get("command") or "").strip()
        if not cmd:
            return {"allowed": True}

        req_perms = classify_shell_permissions(cmd)
        extracted_paths = extract_shell_paths(cmd, cwd_root=grant.project_root if grant else None)

        if grant is None:
            if is_strict:
                return self._deny(
                    sid, tname,
                    f"Phiên `{sid}` chưa có workspace được cấp quyền để chạy `run_command`.",
                    required_perms=req_perms, target=cmd[:160],
                )
            # Nếu chưa có grant mà lệnh có hành vi ghi/xóa/build/git chạm vào Documents -> CHẶN & tạo pending request hỏi Chú Cuội
            if req_perms & MUTATING_PERMISSIONS:
                for p in extracted_paths:
                    if self.is_in_protected_documents(p):
                        doc_proj = self.infer_documents_project_root(p)
                        pend = None
                        if doc_proj:
                            pend = self.record_pending_request(
                                sid, doc_proj, list(req_perms), tool_name=tname, target=cmd[:180],
                                reason=f"Chạy lệnh `{sorted(req_perms)}` vào dự án Documents (`{doc_proj}`)",
                            )
                        return self._deny(
                            sid, tname,
                            f"Từ chối chạy lệnh `{sorted(req_perms)}` tác động tới dự án trong Documents (`{p}`) khi chưa được Chú Cuội đồng ý. Dừng lại hỏi Chú Cuội, không tự lách sang thư mục khác.",
                            required_perms=req_perms, target=cmd[:160], pending_request=pend,
                        )
            return {"allowed": True}

        # Có grant -> kiểm tra đủ từng quyền (READ không suy ra WRITE/DELETE/BUILD/GIT)
        missing = req_perms - grant.permissions
        if missing:
            pend = self.record_pending_request(
                sid, grant.project_root, list(grant.permissions | req_perms), tool_name=tname, target=cmd[:180],
                reason=f"Lệnh cần thêm quyền {sorted(missing)} trong `{grant.project_root}`",
            )
            return self._deny(
                sid, tname,
                f"Lệnh yêu cầu quyền {sorted(missing)} chưa được cấp cho workspace `{grant.project_root}` (quyền hiện có: {sorted(grant.permissions)}).",
                required_perms=req_perms, target=cmd[:160], pending_request=pend,
            )

        # Kiểm tra mọi đường dẫn / cd / traversal / symlink trong command phải nằm trong project_root
        for p in extracted_paths:
            if not is_within_root(p, grant.project_root, base_dir=grant.project_root):
                real_p = resolve_real_path(p, base_dir=grant.project_root)
                pend = None
                if self.is_in_protected_documents(p):
                    doc_proj = self.infer_documents_project_root(p)
                    if doc_proj:
                        pend = self.record_pending_request(
                            sid, doc_proj, list(req_perms), tool_name=tname, target=cmd[:180],
                            reason=f"Chạy lệnh `{sorted(req_perms)}` vào dự án Documents (`{doc_proj}`)",
                        )
                return self._deny(
                    sid, tname,
                    f"Chặn lệnh shell truy cập ngoài workspace `{grant.project_root}` (`{p}` -> `{real_p}`).",
                    required_perms=req_perms, target=cmd[:160], pending_request=pend,
                )

        return {"allowed": True}
