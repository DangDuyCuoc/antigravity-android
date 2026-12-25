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

# Các tiền tố binary/hệ thống được phép xuất hiện trong shell command mà không coi là vượt workspace
_SAFE_EXEC_PREFIXES = (
    "/dev/null",
    "/system/bin/",
    "/data/user/0/com.agy/files/usr/bin/",
    "/usr/bin/",
    "/bin/",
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
        if tok.startswith("~") or tok.startswith("$HOME"):
            paths.append(tok.replace("$HOME", os.path.expanduser("~")))
        elif cwd_root and ("/" in tok or os.path.islink(os.path.join(cwd_root, tok))):
            if not tok.startswith(("http://", "https://")) and not any(tok == p or tok.startswith(p) for p in _SAFE_EXEC_PREFIXES):
                paths.append(tok)

    # Khử trùng lặp giữ thứ tự
    seen = set()
    out = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


class WorkspaceGrant:
    """Giấy phép truy cập workspace gắn chặt 1 project_root và tập quyền tường minh."""

    def __init__(self, scope_id, project_root, permissions, granted_by="user"):
        self.scope_id = str(scope_id)
        self.project_root = resolve_real_path(project_root)
        valid_perms = frozenset(p.upper() for p in (permissions or ()) if str(p).upper() in ALL_PERMISSIONS)
        self.permissions = valid_perms
        self.granted_by = str(granted_by or "user")
        self.created_at = time.time()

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

    def __init__(self, audit=None, lab_root=None, documents_root=DOCUMENTS_ROOT):
        self.audit = audit
        self.documents_root = resolve_real_path(documents_root)
        self.lab_root = resolve_real_path(
            lab_root or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "FreeAI_Lab")
        )
        self._lock = threading.RLock()
        self._grants = {}  # scope_id -> WorkspaceGrant
        self._strict_scopes = set()  # scope_id bắt buộc phải có project_root mới được chạy tool
        self._ensure_lab_workspace()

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
    def grant_workspace(self, scope_id, project_root, permissions, granted_by="user", explicit_switch=False):
        """Cấp quyền tường minh cho `scope_id` vào đúng `project_root`."""
        sid = str(scope_id or "default")
        real_root = resolve_real_path(project_root)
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
            self._audit("workspace_granted", details=grant.to_dict())
            return grant, None

    def revoke_workspace(self, scope_id):
        sid = str(scope_id or "default")
        with self._lock:
            removed = self._grants.pop(sid, None)
            self._strict_scopes.discard(sid)
        if removed:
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
    def _deny(self, scope_id, tool_name, reason, required_perms=None, target=""):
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
        return {
            "allowed": False,
            "status": "NEEDS_AUTHORIZATION",
            "error": f"🔒 [NEEDS_AUTHORIZATION] {reason}",
        }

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
                    return self._deny(
                        sid, tname,
                        f"Từ chối thao tác `{req_perm}` lên dự án trong Documents (`{raw_path}`) khi chưa được Chú Cuội cấp quyền workspace.",
                        required_perms=[req_perm], target=raw_path,
                    )
                return {"allowed": True}

            # Có grant -> cưỡng chế chặt cả quyền lẫn biên workspace (chống traversal & symlink escape)
            if req_perm not in grant.permissions:
                return self._deny(
                    sid, tname,
                    f"Thiếu quyền `{req_perm}` cho `{tname}` trong workspace `{grant.project_root}` (quyền hiện có: {sorted(grant.permissions)}).",
                    required_perms=[req_perm], target=raw_path,
                )

            if not raw_path:
                return self._deny(
                    sid, tname,
                    f"Thiếu đường dẫn `path` cho `{tname}` trong workspace `{grant.project_root}`.",
                    required_perms=[req_perm], target=raw_path,
                )

            if not is_within_root(raw_path, grant.project_root, base_dir=grant.project_root):
                real_target = resolve_real_path(raw_path, base_dir=grant.project_root)
                return self._deny(
                    sid, tname,
                    f"Chặn truy cập vượt ngoài workspace được cấp quyền (`{raw_path}` -> `{real_target}` nằm ngoài `{grant.project_root}`).",
                    required_perms=[req_perm], target=raw_path,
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
            # Nếu chưa có grant mà lệnh có hành vi ghi/xóa/build/git chạm vào Documents -> CHẶN
            if req_perms & MUTATING_PERMISSIONS:
                for p in extracted_paths:
                    if self.is_in_protected_documents(p):
                        return self._deny(
                            sid, tname,
                            f"Từ chối chạy lệnh `{sorted(req_perms)}` tác động tới dự án trong Documents (`{p}`) khi chưa được cấp quyền workspace.",
                            required_perms=req_perms, target=cmd[:160],
                        )
            return {"allowed": True}

        # Có grant -> kiểm tra đủ từng quyền (READ không suy ra WRITE/DELETE/BUILD/GIT)
        missing = req_perms - grant.permissions
        if missing:
            return self._deny(
                sid, tname,
                f"Lệnh yêu cầu quyền {sorted(missing)} chưa được cấp cho workspace `{grant.project_root}` (quyền hiện có: {sorted(grant.permissions)}).",
                required_perms=req_perms, target=cmd[:160],
            )

        # Kiểm tra mọi đường dẫn / cd / traversal / symlink trong command phải nằm trong project_root
        for p in extracted_paths:
            if not is_within_root(p, grant.project_root, base_dir=grant.project_root):
                real_p = resolve_real_path(p, base_dir=grant.project_root)
                return self._deny(
                    sid, tname,
                    f"Chặn lệnh shell truy cập ngoài workspace `{grant.project_root}` (`{p}` -> `{real_p}`).",
                    required_perms=req_perms, target=cmd[:160],
                )

        return {"allowed": True}
