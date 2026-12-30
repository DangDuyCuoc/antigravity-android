#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Autonomous Execution Engine for Free AI Agent (100% Python stdlib)
Provides:
- SecretRedactor: redacts tokens/passwords/keys from logs & outputs
- PermissionManager: auto-approves routine ops, blocks irreversible destructive ops
- EnvironmentInspector: auto-detects installed tools, GitHub CLI/token, server config
- ProjectInspector: deep multi-module repo analysis (Gradle, Repo manifest, submodules, CI/CD, Node/Python)
- TaskStateManager: persistent crash-recoverable multi-step task state (PLAN -> EXECUTE -> VERIFY -> REPAIR)
- AutonomousLoopController: detects premature plan/question stops and error states to drive autonomous continuation
"""

import os
import re
import json
import time
import shutil
import datetime
import threading
import subprocess

# ----------------- 1. SECRET REDACTOR -----------------
_TOKEN_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}"),
]


class SecretRedactor:
    """Ẩn token, mật khẩu và khóa bí mật trong log/output hiển thị (nhưng vẫn giữ nguyên cho tiến trình thực thi)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._literals = set()

    def register(self, secret):
        if secret and isinstance(secret, str) and len(secret.strip()) >= 6:
            with self._lock:
                self._literals.add(secret.strip())

    def register_from_profile(self, profile):
        if not isinstance(profile, dict):
            return
        for k in ("api_token", "github_token", "token", "password"):
            if profile.get(k):
                self.register(str(profile[k]))
        creds = profile.get("server_credentials")
        if isinstance(creds, dict) and creds.get("password"):
            self.register(str(creds["password"]))

    def redact_text(self, text):
        if not text or not isinstance(text, str):
            return text
        out = text
        with self._lock:
            lits = list(self._literals)
        for s in lits:
            if s in out:
                out = out.replace(s, "[REDACTED_SECRET]")
        for pat in _TOKEN_PATTERNS:
            out = pat.sub("[REDACTED_TOKEN]", out)
        return out

    def redact_obj(self, obj):
        if isinstance(obj, str):
            return self.redact_text(obj)
        if isinstance(obj, list):
            return [self.redact_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.redact_obj(v) for k, v in obj.items()}
        return obj


# ----------------- 2. PERMISSION & SAFETY MANAGER -----------------
_DANGEROUS_CMD_RULES = [
    (re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+(/($|\s)|~($|\s)|\$HOME($|\s)|/sdcard($|\s)|/storage/emulated/0($|\s))"),
     "Xóa đệ quy thư mục gốc / thư mục nhà / bộ nhớ chung không thể khôi phục"),
    (re.compile(r"\b(mkfs(\.[a-z0-9]+)?|wipefs|fdisk|parted)\b"),
     "Thao tác định dạng phân vùng ổ đĩa không thể đảo ngược"),
    (re.compile(r"\bdd\b.*\bof=/dev/"),
     "Ghi đè trực tiếp thiết bị khối /dev/ không thể đảo ngược"),
    (re.compile(r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;\s*:"),
     "Fork bomb gây treo hệ thống"),
    (re.compile(r"\bgit\s+push\b.*(--force|-f)\b.*\b(main|master)\b"),
     "Force-push lên nhánh chính main/master có nguy cơ mất lịch sử commit"),
    (re.compile(r"\b(reboot|poweroff|shutdown)\b"),
     "Khởi động lại / tắt nguồn thiết bị"),
]


class PermissionManager:
    """
    Phân biệt thao tác thông thường (tự động cấp quyền, KHÔNG hỏi xác nhận)
    với thao tác nguy hiểm không thể đảo ngược (chặn an toàn và báo rõ).
    """

    def check_command(self, cmd, allow_dangerous=False):
        if not cmd or not isinstance(cmd, str):
            return {"allowed": True, "level": "safe", "reason": ""}
        if allow_dangerous:
            return {"allowed": True, "level": "override", "reason": "Được phép tường minh"}
        stripped = cmd.strip()
        for rx, reason in _DANGEROUS_CMD_RULES:
            if rx.search(stripped):
                return {
                    "allowed": False,
                    "level": "dangerous",
                    "reason": f"Chặn thao tác nguy hiểm không thể đảo ngược: {reason}. Cần Chú Cuội xác nhận tường minh mới thực thi."
                }
        return {"allowed": True, "level": "safe", "reason": ""}


# ----------------- 3. ENVIRONMENT INSPECTOR -----------------
class EnvironmentInspector:
    """Tự động kiểm tra công cụ, GitHub CLI/Token, môi trường Antigravity & hồ sơ để Agent không bao giờ hỏi lại."""

    def __init__(self, ai_dir, profile_getter):
        self.ai_dir = ai_dir
        self._get_profile = profile_getter
        self._cache = None
        self._cache_ts = 0

    def inspect(self, force=False):
        now = time.time()
        if not force and self._cache and (now - self._cache_ts) < 120:
            return self._cache

        bins = {}
        for name in ("git", "gh", "python3", "node", "npm", "java", "gradle", "adb", "ssh", "curl", "tar", "bash"):
            bins[name] = bool(shutil.which(name))

        gh_hosts = os.path.expanduser("~/.config/gh/hosts.yml")
        gh_auth = False
        if os.path.exists(gh_hosts):
            try:
                with open(gh_hosts, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                if "oauth_token" in txt or "user:" in txt:
                    gh_auth = True
            except Exception:
                pass

        profile = self._get_profile() or {}
        has_github_token = gh_auth or bool(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or profile.get("github_token"))
        has_server_creds = bool(isinstance(profile.get("server_credentials"), dict) and profile["server_credentials"].get("host"))

        info = {
            "tools": [k for k, v in bins.items() if v],
            "missing_tools": [k for k, v in bins.items() if not v],
            "github_ready": has_github_token,
            "gh_cli_authenticated": gh_auth,
            "server_configured": has_server_creds,
            "home_dir": os.path.expanduser("~"),
            "ai_dir": self.ai_dir,
        }
        self._cache = info
        self._cache_ts = now
        return info

    def summary_line(self):
        info = self.inspect()
        tools_str = ", ".join(info["tools"]) if info["tools"] else "basic shell"
        gh_str = "Sẵn sàng (gh/token đã đăng nhập)" if info["github_ready"] else "Chưa đăng nhập gh"
        return f"Công cụ sẵn có: [{tools_str}] | GitHub: {gh_str} | Server SSH: {'Đã cấu hình' if info['server_configured'] else 'Chưa'}"


# ----------------- 4. PROJECT INSPECTOR -----------------
_SKIP_DIRS = {
    ".git", "node_modules", ".next", "__pycache__", ".gradle",
    "build", "dist", ".cache", "file_backups", ".idea", ".venv", "venv"
}


class ProjectInspector:
    """
    Khám phá sâu cấu trúc bất kỳ repository nào (kể cả dự án Android lớn nhiều module
    như Nova Video Player, Git submodule, Repo manifest, Gradle, Makefile, Docker, CI/CD).
    """

    @staticmethod
    def inspect(root_path, max_depth=3):
        root_path = os.path.abspath(os.path.expanduser(root_path or "."))
        if not os.path.exists(root_path):
            return {"error": f"Đường dẫn không tồn tại: {root_path}"}
        if not os.path.isdir(root_path):
            return {"error": f"Không phải thư mục: {root_path}"}

        tree_lines = []
        max_entries = 160

        def _walk_tree(cur_dir, prefix="", depth=0):
            if depth > max_depth or len(tree_lines) >= max_entries:
                return
            try:
                entries = sorted(os.listdir(cur_dir))
            except Exception:
                return
            dirs = [e for e in entries if os.path.isdir(os.path.join(cur_dir, e)) and e not in _SKIP_DIRS and not e.startswith(".trashed-")]
            files = [e for e in entries if os.path.isfile(os.path.join(cur_dir, e))]
            for d in dirs[:35]:
                if len(tree_lines) >= max_entries:
                    break
                tree_lines.append(f"{prefix}{d}/")
                _walk_tree(os.path.join(cur_dir, d), prefix + "  ", depth + 1)
            for fn in files[:35]:
                if len(tree_lines) >= max_entries:
                    break
                tree_lines.append(f"{prefix}{fn}")

        _walk_tree(root_path)

        # Phát hiện loại dự án, build system, CI/CD, submodules, repo manifests
        detected = {
            "build_systems": [],
            "modules": [],
            "submodules": [],
            "repo_manifests": [],
            "workflows": [],
            "key_files": [],
            "readme_excerpt": "",
            "git": {}
        }

        key_candidates = [
            "README.md", "readme.md", "package.json", "requirements.txt", "pyproject.toml",
            "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
            "Makefile", "CMakeLists.txt", "Dockerfile", "docker-compose.yml",
            "AndroidManifest.xml", "app/src/main/AndroidManifest.xml",
            ".gitmodules", "default.xml", ".repo/manifest.xml"
        ]
        for rel in key_candidates:
            fp = os.path.join(root_path, rel)
            if os.path.isfile(fp):
                detected["key_files"].append(rel)

        # Gradle multi-module detection
        for sf in ("settings.gradle", "settings.gradle.kts"):
            fp = os.path.join(root_path, sf)
            if os.path.isfile(fp):
                detected["build_systems"].append("Gradle")
                try:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read()
                    mods = re.findall(r"['\"](:[a-zA-Z0-9_\-:]+)['\"]", txt)
                    detected["modules"].extend(mods[:40])
                except Exception:
                    pass
        if os.path.isfile(os.path.join(root_path, "build.gradle")) or os.path.isfile(os.path.join(root_path, "build.gradle.kts")):
            if "Gradle" not in detected["build_systems"]:
                detected["build_systems"].append("Gradle")
        if os.path.isfile(os.path.join(root_path, "package.json")):
            detected["build_systems"].append("Node/npm")
        if os.path.isfile(os.path.join(root_path, "Makefile")):
            detected["build_systems"].append("Make")
        if os.path.isfile(os.path.join(root_path, "CMakeLists.txt")):
            detected["build_systems"].append("CMake")
        if os.path.isfile(os.path.join(root_path, "Dockerfile")) or os.path.isfile(os.path.join(root_path, "docker-compose.yml")):
            detected["build_systems"].append("Docker")
        if os.path.isfile(os.path.join(root_path, "pyproject.toml")) or os.path.isfile(os.path.join(root_path, "requirements.txt")):
            detected["build_systems"].append("Python")

        # Git submodules
        gm_path = os.path.join(root_path, ".gitmodules")
        if os.path.isfile(gm_path):
            try:
                with open(gm_path, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                detected["submodules"] = re.findall(r"path\s*=\s*(.+)", txt)[:30]
            except Exception:
                pass

        # Android Repo manifest (.repo/manifest.xml or default.xml)
        for mf in (".repo/manifest.xml", "default.xml"):
            mp = os.path.join(root_path, mf)
            if os.path.isfile(mp):
                try:
                    with open(mp, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read()
                    projs = re.findall(r'<project[^>]+path="([^"]+)"', txt)
                    detected["repo_manifests"].append({"file": mf, "projects_count": len(projs), "sample_projects": projs[:25]})
                except Exception:
                    pass

        # GitHub Actions workflows
        wf_dir = os.path.join(root_path, ".github", "workflows")
        if os.path.isdir(wf_dir):
            try:
                for fn in sorted(os.listdir(wf_dir)):
                    if fn.endswith((".yml", ".yaml")):
                        wpath = os.path.join(wf_dir, fn)
                        triggers = ""
                        try:
                            with open(wpath, "r", encoding="utf-8", errors="ignore") as f:
                                head = "".join(f.readlines()[:25])
                            m_on = re.search(r"on:\s*([\s\S]{0,180})", head)
                            if m_on:
                                triggers = m_on.group(1).strip().replace("\n", " ")[:120]
                        except Exception:
                            pass
                        detected["workflows"].append({"file": f".github/workflows/{fn}", "triggers": triggers})
            except Exception:
                pass

        # README excerpt
        for rm in ("README.md", "readme.md"):
            rp = os.path.join(root_path, rm)
            if os.path.isfile(rp):
                try:
                    with open(rp, "r", encoding="utf-8", errors="ignore") as f:
                        detected["readme_excerpt"] = "".join(f.readlines()[:25])[:1200]
                except Exception:
                    pass
                break

        # Git info (if git repo)
        if os.path.exists(os.path.join(root_path, ".git")):
            try:
                br = subprocess.run(["git", "-C", root_path, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=5)
                rem = subprocess.run(["git", "-C", root_path, "remote", "-v"], capture_output=True, text=True, timeout=5)
                st = subprocess.run(["git", "-C", root_path, "status", "-s"], capture_output=True, text=True, timeout=5)
                detected["git"] = {
                    "branch": br.stdout.strip() if br.returncode == 0 else "",
                    "remotes": [ln.strip() for ln in rem.stdout.splitlines()[:4]],
                    "dirty_files": len([ln for ln in st.stdout.splitlines() if ln.strip()])
                }
            except Exception:
                pass

        return {
            "path": root_path,
            "tree": tree_lines,
            "tree_truncated": len(tree_lines) >= max_entries,
            **detected
        }


# ----------------- 5. PERSISTENT TASK STATE MANAGER -----------------
class TaskStateManager:
    """
    Quản lý trạng thái nhiệm vụ dài hạn lưu xuống đĩa (JSON).
    - Khôi phục đúng tiến độ sau khi ứng dụng bị đóng / thiết bị khởi động lại.
    - Không chạy lại các bước đã hoàn thành (done).
    - Chỉ cho phép đánh dấu hoàn thành (completed) khi đã kiểm chứng (verified=True).
    """

    def __init__(self, base_dir):
        self.states_dir = os.path.join(base_dir, "task_states")
        os.makedirs(self.states_dir, exist_ok=True)
        self._lock = threading.RLock()

    def _path(self, task_id):
        safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "_", str(task_id))
        return os.path.join(self.states_dir, f"{safe_id}.json")

    def create_task(self, goal, steps=None, session_id="default", workspace=""):
        with self._lock:
            task_id = f"plan_{int(time.time())}_{os.urandom(2).hex()}"
            now = datetime.datetime.now().isoformat()
            step_objs = []
            for idx, st in enumerate(steps or [], 1):
                title = st if isinstance(st, str) else str(st.get("title", f"Bước {idx}"))
                step_objs.append({
                    "id": idx,
                    "title": title,
                    "status": "pending",
                    "verified": False,
                    "retries": 0,
                    "result": ""
                })
            task = {
                "task_id": task_id,
                "session_id": session_id or "default",
                "goal": str(goal),
                "workspace": workspace or "",
                "status": "running",
                "verified": False,
                "steps": step_objs,
                "created_at": now,
                "updated_at": now
            }
            self._save(task)
            return task

    def _save(self, task):
        task["updated_at"] = datetime.datetime.now().isoformat()
        tmp = self._path(task["task_id"]) + ".tmp"
        dst = self._path(task["task_id"])
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(task, f, ensure_ascii=False, indent=2)
        os.replace(tmp, dst)

    def get_task(self, task_id):
        with self._lock:
            p = self._path(task_id)
            if not os.path.exists(p):
                return None
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return None

    def get_active_task(self, session_id="default"):
        with self._lock:
            candidates = []
            for t in self.list_tasks():
                if t.get("session_id") == (session_id or "default") and t.get("status") in ("running", "in_progress", "paused"):
                    candidates.append(t)
            return candidates[0] if candidates else None

    def list_tasks(self):
        with self._lock:
            out = []
            if not os.path.isdir(self.states_dir):
                return out
            for fn in os.listdir(self.states_dir):
                if not fn.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(self.states_dir, fn), "r", encoding="utf-8") as f:
                        out.append(json.load(f))
                except Exception:
                    pass
            out.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
            return out

    def update_step(self, task_id, step_id, status, result="", verified=False):
        with self._lock:
            task = self.get_task(task_id)
            if not task:
                return {"error": f"Không tìm thấy task_id: {task_id}"}
            found = None
            for st in task.get("steps", []):
                if int(st["id"]) == int(step_id):
                    found = st
                    break
            if not found:
                # Tự thêm bước nếu chưa có
                found = {"id": int(step_id), "title": f"Bước {step_id}", "status": "pending", "verified": False, "retries": 0, "result": ""}
                task["steps"].append(found)
            if status == "failed":
                found["retries"] = int(found.get("retries", 0)) + 1
            found["status"] = status
            if result:
                found["result"] = str(result)[:600]
            if verified:
                found["verified"] = True
            self._save(task)
            return task

    def complete_task(self, task_id, verified=False, summary=""):
        with self._lock:
            task = self.get_task(task_id)
            if not task:
                return {"error": f"Không tìm thấy task_id: {task_id}"}
            if not verified:
                return {"error": "KHÔNG THỂ đánh dấu hoàn thành khi chưa kiểm chứng thực tế (verified=true). Hãy chạy lệnh kiểm tra trước!"}
            pending = [st for st in task.get("steps", []) if st.get("status") not in ("done", "skipped")]
            if pending:
                return {"error": f"Vẫn còn {len(pending)} bước chưa hoàn thành ({[s['id'] for s in pending]}). Hãy thực thi nốt trước khi đóng nhiệm vụ."}
            task["status"] = "completed"
            task["verified"] = True
            if summary:
                task["summary"] = str(summary)[:800]
            self._save(task)
            return task

    def get_resume_prompt(self, task_id):
        task = self.get_task(task_id)
        if not task:
            return None
        done_steps = [f"#{s['id']} {s['title']} (ĐÃ XONG - KHÔNG CHẠY LẠI)" for s in task.get("steps", []) if s.get("status") == "done"]
        todo_steps = [f"#{s['id']} {s['title']} [{s.get('status')}]" for s in task.get("steps", []) if s.get("status") != "done"]
        lines = [
            f"[KHÔI PHỤC NHIỆM VỤ {task['task_id']}]",
            f"Mục tiêu: {task['goal']}",
        ]
        if task.get("workspace"):
            lines.append(f"Thư mục làm việc: {task['workspace']}")
        if done_steps:
            lines.append("Các bước đã xong: " + "; ".join(done_steps))
        if todo_steps:
            lines.append("Các bước CẦN TIẾP TỤC NGAY: " + "; ".join(todo_steps))
        lines.append("Hãy tiếp tục thực thi ngay từ bước chưa xong đầu tiên, KHÔNG chạy lại bước đã xong.")
        return "\n".join(lines)

    def dismiss_task(self, task_id):
        with self._lock:
            task = self.get_task(task_id)
            if not task:
                return {"error": f"Không tìm thấy task_id: {task_id}"}
            task["status"] = "dismissed"
            self._save(task)
            return task


# ----------------- 6. AUTONOMOUS LOOP CONTROLLER -----------------
PARALLEL_SAFE_TOOLS = frozenset({"read_file", "grep_search", "list_dir", "inspect_project", "fetch_url", "find_files", "web_search"})

_ACTION_INTENT_KEYWORDS = (
    "sửa", "fix", "build", "apk", "code", "git", "github", "push", "pull", "clone",
    "kiểm tra", "check", "debug", "chạy", "run", "cài", "install", "tạo", "viết",
    "triển khai", "deploy", "workflow", "action", "backup", "xóa", "dọn", "cập nhật",
    "nâng cấp", "tìm", "scan", "server", "ssh", "gradle", "npm", "python", "bash",
    "màn hình", "ô tô", "xe", "adb", "launcher", "tiếp tục", "làm đi", "thực hiện"
)

_PREMATURE_STOP_PATTERNS = [
    re.compile(r"(chú|bạn)\s+có\s+muốn\s+(em|tôi)\s+(tiếp tục|thực hiện|làm|chạy|sửa|tạo|đẩy|push|build)", re.IGNORECASE),
    re.compile(r"(xin|cho)\s+(em|tôi)?\s*xác nhận", re.IGNORECASE),
    re.compile(r"nếu\s+(chú|bạn)\s+(đồng ý|ok|muốn)", re.IGNORECASE),
    re.compile(r"bạn\s+hãy\s+chạy\s+lệnh\s+sau", re.IGNORECASE),
    re.compile(r"kế hoạch\s+(thực hiện|sửa lỗi|triển khai)", re.IGNORECASE),
]


class AutonomousLoopController:
    """
    Bộ điều khiển vòng lặp tự chủ thực sự ở tầng code:
    PLAN -> EXECUTE -> OBSERVE -> VERIFY -> REPAIR -> CONTINUE.
    """

    @staticmethod
    def is_actionable_request(user_text):
        if not user_text:
            return False
        low = user_text.lower()
        return any(kw in low for kw in _ACTION_INTENT_KEYWORDS)

    @staticmethod
    def is_parallel_safe(tool_name):
        return tool_name in PARALLEL_SAFE_TOOLS

    @staticmethod
    def evaluate_stop(user_text, reply_text, steps, active_task=None, auto_continues_used=0, max_auto_continues=4):
        """
        Quyết định xem Agent có được phép dừng hay PHẢI tự động tiếp tục (CONTINUE / REPAIR).
        Trả về tuple: (should_continue: bool, directive: str)
        """
        if auto_continues_used >= max_auto_continues:
            return False, ""

        actionable = AutonomousLoopController.is_actionable_request(user_text)
        last_step = steps[-1] if steps else None

        # 1. Nếu bước tool cuối cùng bị LỖI -> ép vòng REPAIR (phân tích log, sửa lỗi và chạy lại!)
        if last_step and last_step.get("status") in ("error", "timeout") and actionable:
            err_preview = str(last_step.get("result", ""))[:300]
            return True, (
                f"[AUTONOMOUS ENGINE - REPAIR] Bước #{len(steps)} ({last_step.get('tool')}) vừa thất bại ({last_step.get('status')}). "
                f"KHÔNG ĐƯỢC dừng lại hay chỉ báo lỗi! Hãy tự phân tích nguyên nhân từ output ({err_preview}), "
                f"thử phương án sửa/chạy lại ngay bằng công cụ phù hợp cho đến khi thành công hoặc đã thử ít nhất 2 cách khác nhau."
            )

        # 2. Nếu có Task State đang chạy mà vẫn còn bước pending/in_progress -> ép CONTINUE!
        if active_task and active_task.get("status") == "running":
            pending = [s for s in active_task.get("steps", []) if s.get("status") not in ("done", "skipped")]
            if pending:
                nxt = pending[0]
                return True, (
                    f"[AUTONOMOUS ENGINE - CONTINUE] Nhiệm vụ '{active_task['goal']}' vẫn còn {len(pending)} bước chưa hoàn thành "
                    f"(bước tiếp theo: #{nxt['id']} {nxt['title']}). Hãy thực thi ngay bước tiếp theo bằng công cụ, KHÔNG dừng giữa chừng!"
                )

        # 3. Nếu người dùng giao việc thực thi mà AI chỉ viết kế hoạch / hỏi xin xác nhận lặp lại -> ép EXECUTE!
        if actionable and reply_text:
            for pat in _PREMATURE_STOP_PATTERNS:
                if pat.search(reply_text):
                    return True, (
                        "[AUTONOMOUS ENGINE - EXECUTE] Chú Cuội đã giao quyền thực thi trực tiếp! "
                        "KHÔNG hỏi xác nhận lại cho thao tác thông thường, KHÔNG dừng lại chỉ để trình bày kế hoạch. "
                        "Hãy dùng công cụ (inspect_project, grep_search, read_file, edit_file, run_command) để THỰC THI NGAY và kiểm chứng kết quả thực tế."
                    )

        # 3b. ZERO-TOOL HALLUCINATION GUARD: Người dùng yêu cầu tạo/sửa file nhưng AI gọi 0 tool mà lại in code / báo "Đã tạo xong"!
        if actionable and not steps and reply_text:
            u_low = (user_text or "").lower()
            r_low = reply_text.lower()
            wants_file_action = bool(
                re.search(r"(tạo|viết|làm|xây dựng|sửa|cập nhật|ghi)", u_low)
                and re.search(r"(file|tệp|ứng dụng|web|app|html|css|js|python|script|code|thư mục|/storage/|/data/)", u_low)
            )
            faked_done = bool(
                "```" in reply_text
                or re.search(r"(đã tạo|đã hoàn thành|đã viết|đã lưu|đã sửa|hoàn tất tạo)", r_low)
            )
            # Không chặn nếu AI đang từ chối hợp lệ vì bảo mật / cần xác nhận workspace
            is_refusal = bool(re.search(r"(không thể|vi phạm|bảo mật|chưa được cấp quyền|cần.*đồng ý|dự án nào)", r_low))
            if wants_file_action and faked_done and not is_refusal:
                return True, (
                    "[AUTONOMOUS ENGINE - NO-OP HALLUCINATION] CẢNH BÁO: Bạn vừa in code/báo đã tạo file nhưng CHƯA GỌI BẤT KỲ CÔNG CỤ NÀO (0 tool calls) — trên đĩa KHÔNG HỀ CÓ FILE! "
                    "TUYỆT ĐỐI KHÔNG chỉ in code ra khung chat. Hãy gọi ngay `write_file` / `edit_file` để tạo ĐẦY ĐỦ các file thật trên đĩa (index.html, style.css, script.js...) rồi kiểm chứng tồn tại trước khi báo cáo!"
                )

        # 4. DELIVERABLE COMPLETENESS GUARD: Kiểm tra sản phẩm vừa tạo/sửa trên đĩa trước khi cho phép báo xong!
        # Chặn triệt để lỗi viết index.html có nhúng style.css/app.js nhưng quên tạo file, hoặc file .py/.json lỗi cú pháp.
        if steps:
            written_paths = []
            seen_p = set()
            for st in steps:
                if st.get("tool") in ("write_file", "edit_file") and st.get("status") == "ok":
                    p = (st.get("args") or {}).get("path", "")
                    if p and p not in seen_p:
                        seen_p.add(p)
                        written_paths.append(p)
            if written_paths:
                issues = []
                for fpath in written_paths:
                    if not os.path.isfile(fpath):
                        continue
                    low = fpath.lower()
                    try:
                        if low.endswith((".html", ".htm")):
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as _f:
                                html_src = _f.read()
                            base_dir = os.path.dirname(fpath)
                            refs = []
                            for m in re.finditer(r'<link\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\']', html_src, re.IGNORECASE):
                                refs.append(m.group(1).strip())
                            for m in re.finditer(r'<script\b[^>]*\bsrc\s*=\s*["\']([^"\']+)["\']', html_src, re.IGNORECASE):
                                refs.append(m.group(1).strip())
                            for ref in refs:
                                if not ref or ref.startswith(("http://", "https://", "//", "data:", "mailto:", "#", "javascript:")):
                                    continue
                                clean_ref = ref.split("?", 1)[0].split("#", 1)[0].strip()
                                if not clean_ref or clean_ref.startswith("/"):
                                    continue
                                target = os.path.normpath(os.path.join(base_dir, clean_ref))
                                if not os.path.isfile(target) or os.path.getsize(target) == 0:
                                    issues.append(f"File `{os.path.basename(fpath)}` nhúng `{clean_ref}` nhưng `{target}` CHƯA TỒN TẠI hoặc rỗng")
                        elif low.endswith(".py"):
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as _f:
                                py_src = _f.read()
                            compile(py_src, fpath, "exec")
                        elif low.endswith(".json"):
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as _f:
                                json.load(_f)
                    except SyntaxError as se:
                        issues.append(f"File Python `{fpath}` lỗi cú pháp dòng {se.lineno}: {se.msg}")
                    except json.JSONDecodeError as je:
                        issues.append(f"File JSON `{fpath}` lỗi cú pháp dòng {je.lineno}: {je.msg}")
                    except Exception:
                        pass
                if issues:
                    issue_text = "; ".join(issues[:6])
                    return True, (
                        "[AUTONOMOUS ENGINE - INCOMPLETE DELIVERABLE] KHÔNG ĐƯỢC báo hoàn thành! "
                        f"Kiểm tra thực tế trên đĩa phát hiện dự án CHƯA HOÀN CHỈNH: {issue_text}. "
                        "Hãy dùng `write_file` / `edit_file` tạo đầy đủ TẤT CẢ các file còn thiếu (code hoàn chỉnh, chạy thật, không viết sơ sài/TODO) "
                        "và sửa hết lỗi cú pháp ngay bây giờ rồi mới báo cáo Chú Cuội!"
                    )

        return False, ""


# ----------------- 7. GIT CHECKPOINT / AUTO-SNAPSHOT MANAGER -----------------
class GitCheckpointManager:
    """
    Tự động chụp mốc Git an toàn (dùng `git stash create` — không làm bẩn lịch sử commit hay stash stack)
    trước khi AI sửa nhiều file trong 1 repo Git. Cho phép rollback nguyên trạng 1 phát nếu build/test lỗi.
    """

    def __init__(self, ai_dir):
        self.meta_file = os.path.join(ai_dir, "git_checkpoints.json")
        self._lock = threading.RLock()
        self._turn_guard = {}  # (turn_key, repo_root) -> checkpoint_id

    @staticmethod
    def find_git_root(path):
        if not path:
            return None
        cur = os.path.abspath(os.path.expanduser(path))
        if os.path.isfile(cur) or not os.path.exists(cur):
            cur = os.path.dirname(cur)
        while cur and cur != os.path.dirname(cur):
            if os.path.exists(os.path.join(cur, ".git")):
                return cur
            cur = os.path.dirname(cur)
        return None

    def _load(self):
        if not os.path.exists(self.meta_file):
            return []
        try:
            with open(self.meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save(self, items):
        items = items[-25:]
        tmp = self.meta_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.meta_file)

    def _git(self, repo_root, *args):
        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        return subprocess.run(
            ["git", "-c", f"safe.directory={repo_root}", "-C", repo_root, *args],
            capture_output=True, text=True, timeout=15, env=env
        )

    def create_checkpoint(self, path, label="auto"):
        repo_root = self.find_git_root(path)
        if not repo_root:
            return None
        with self._lock:
            head = self._git(repo_root, "rev-parse", "HEAD")
            if head.returncode != 0:
                return {"error": f"Repo chưa có commit HEAD: {head.stderr.strip()}"}
            head_sha = head.stdout.strip()
            branch_r = self._git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
            branch = branch_r.stdout.strip() if branch_r.returncode == 0 else ""

            # `git stash create` chụp toàn bộ thay đổi tracked hiện tại thành 1 object SHA mà KHÔNG đụng working tree!
            st = self._git(repo_root, "stash", "create")
            stash_sha = st.stdout.strip() if st.returncode == 0 else ""

            cp_id = f"cp_{int(time.time())}_{os.urandom(2).hex()}"
            rec = {
                "id": cp_id,
                "repo_root": repo_root,
                "branch": branch,
                "head_sha": head_sha,
                "stash_sha": stash_sha,
                "dirty": bool(stash_sha),
                "label": str(label or "auto")[:80],
                "created_at": datetime.datetime.now().isoformat()
            }
            items = self._load()
            items.append(rec)
            self._save(items)
            return rec

    def ensure_turn_checkpoint(self, path, turn_key="default"):
        """Tự động tạo đúng 1 checkpoint cho mỗi (turn_key, repo_root) trước lần sửa file đầu tiên."""
        repo_root = self.find_git_root(path)
        if not repo_root:
            return None
        gk = (str(turn_key), repo_root)
        with self._lock:
            if gk in self._turn_guard:
                return self._turn_guard[gk]
            rec = self.create_checkpoint(repo_root, label=f"auto:{turn_key}")
            if isinstance(rec, dict) and rec.get("id"):
                self._turn_guard[gk] = rec["id"]
                return rec["id"]
            return None

    def list_checkpoints(self, path=None):
        repo_root = self.find_git_root(path) if path else None
        with self._lock:
            items = self._load()
            if repo_root:
                items = [x for x in items if x.get("repo_root") == repo_root]
            return list(reversed(items))

    def rollback(self, checkpoint_id=None, path=None):
        """Khôi phục toàn bộ repo Git về đúng trạng thái tại mốc checkpoint (chống banh dự án nhiều file)."""
        with self._lock:
            items = self._load()
            target = None
            if checkpoint_id:
                for x in reversed(items):
                    if x.get("id") == checkpoint_id:
                        target = x
                        break
            elif path:
                repo_root = self.find_git_root(path)
                for x in reversed(items):
                    if x.get("repo_root") == repo_root:
                        target = x
                        break
            elif items:
                target = items[-1]

            if not target:
                return {"error": "Không tìm thấy Git checkpoint nào để hoàn tác."}

            repo_root = target["repo_root"]
            head_sha = target["head_sha"]
            stash_sha = target.get("stash_sha", "")

            r_reset = self._git(repo_root, "reset", "--hard", head_sha)
            if r_reset.returncode != 0:
                return {"error": f"Lỗi git reset: {r_reset.stderr.strip()}"}

            if stash_sha:
                r_apply = self._git(repo_root, "stash", "apply", stash_sha)
                if r_apply.returncode != 0:
                    return {
                        "error": f"Đã reset về HEAD {head_sha[:8]} nhưng không áp dụng lại được stash {stash_sha[:8]}: {r_apply.stderr.strip()}"
                    }

            return {
                "success": True,
                "checkpoint_id": target["id"],
                "repo_root": repo_root,
                "restored_head": head_sha[:8],
                "restored_dirty_state": bool(stash_sha),
                "message": f"Đã hoàn tác toàn bộ repo {os.path.basename(repo_root)} về mốc {target['id']} thành công."
            }


# ----------------- 8. IN-SESSION ROLLING SUMMARY COMPACTOR -----------------
class SessionMemoryCompactor:
    """
    Nén trí nhớ lũy tiến NGAY TRONG CÙNG 1 ĐOẠN CHAT (100% cô lập theo từng dự án, không lẫn dự án khác).
    Khi đoạn chat vượt quá cửa sổ 24 tin nhắn, thay vì vứt bỏ tin cũ, tự động gom mục tiêu, đường dẫn,
    lệnh đã chạy và kết luận chính vào `session_summary` (tối đa ~1800 ký tự, độ trễ 0ms, không tốn quota API).
    """

    @staticmethod
    def _extract_text(msg):
        parts = msg.get("parts") or []
        chunks = [str(p.get("text", "")).strip() for p in parts if isinstance(p, dict) and p.get("text")]
        return " ".join(c for c in chunks if c).strip()

    @classmethod
    def compact(cls, existing_summary, dropped_messages, max_chars=1800):
        lines = []
        if existing_summary:
            for ln in str(existing_summary).splitlines():
                s = ln.strip()
                if s and s not in lines:
                    lines.append(s)

        for msg in (dropped_messages or []):
            role = msg.get("role", "user")
            txt = cls._extract_text(msg)
            if not txt:
                continue
            if role == "user":
                clean_u = re.sub(r"\s+", " ", txt)[:140]
                entry = f"- Yêu cầu cũ: {clean_u}"
                if entry not in lines:
                    lines.append(entry)
            else:
                # Ưu tiên giữ nguyên khối [Bộ nhớ thao tác vừa chạy: ...] vì chứa đường dẫn & file đã sửa
                m_memo = re.search(r"\[Bộ nhớ thao tác vừa chạy:\s*([^\]]+)\]", txt)
                if m_memo:
                    entry = f"- Đã làm: {m_memo.group(1).strip()[:220]}"
                    if entry not in lines:
                        lines.append(entry)
                main_txt = re.sub(r"\[Bộ nhớ thao tác vừa chạy:[^\]]+\]", "", txt).strip()
                first_sent = re.sub(r"\s+", " ", main_txt)[:150]
                if first_sent:
                    entry = f"- Kết quả: {first_sent}"
                    if entry not in lines:
                        lines.append(entry)

        # Giữ dòng đầu tiên (mục tiêu gốc của đoạn chat) + các dòng gần nhất cho vừa max_chars
        if not lines:
            return ""
        first_line = lines[0]
        tail = lines[1:]
        out = [first_line]
        total = len(first_line)
        kept_tail = []
        for ln in reversed(tail):
            if total + len(ln) + 1 <= max_chars:
                kept_tail.append(ln)
                total += len(ln) + 1
            else:
                break
        out.extend(reversed(kept_tail))
        return "\n".join(out)


# ----------------- 9. GROUNDING & FAIL-CLOSED OUTPUT VALIDATOR -----------------
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\r")
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
_CIDR_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)/\d{1,2}\b")
_MAC_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b")
_PORT_RE = re.compile(r"\b(\d{1,5})/(?:tcp|udp)\b", re.IGNORECASE)
_DEVICE_COUNT_RE = re.compile(r"\b(\d{1,3})\s*(?:thiết\s*bị|máy|host|ip\s+đang\s+hoạt\s+động)\b", re.IGNORECASE)

_IGNORED_IPS = frozenset({"127.0.0.1", "0.0.0.0", "255.255.255.0", "255.255.255.255", "255.255.0.0"})

# Các nhãn thiết bị/vendor dễ bị LLM tự bịa khi kết quả scan/ARP chỉ có IP/MAC
_SUSPECT_DEVICE_LABELS = (
    "ravoda", "uis8581a", "home server", "màn hình ô tô", "man hinh o to",
    "android tv", "debian", "ubuntu", "windows", "macbook", "iphone", "ipad",
    "samsung", "xiaomi", "oppo", "vivo", "huawei", "tp-link", "asus", "mikrotik",
    "cisco", "hikvision", "dahua", "camera", "printer", "máy in", "nas", "router",
    "gateway", "esp32", "esp8266", "raspberry"
)

_BANNED_EXCUSE_PATTERNS = [
    re.compile(r"lanh\s+chanh", re.IGNORECASE),
    re.compile(r"xin\s+(nhận\s+)?lỗi.*?(lôi\s+nhầm|tật|bịa|suy\s+diễn)", re.IGNORECASE),
]

_UNVERIFIED_VULN_PATTERNS = [
    re.compile(r"\b(lộ\s+ra\s+ngoài\s+wan|lộ\s+wan|đang\s+bị\s+tấn\s+công|đã\s+bị\s+xâm\s+nhập|lỗ\s+hổng\s+nghiêm\s+trọng|có\s+lỗ\s+hổng\s+bảo\s+mật)\b", re.IGNORECASE),
]

_ANDROID_PERM_ERR_PATTERNS = (
    "permission denied", "operation not permitted", "cannot open /proc/net/arp",
    "rtnetlink answers: permission denied", "eacces", "eperm", "cannot dump", "need root"
)


def strip_ansi(text):
    """Loại bỏ mã màu ANSI escape code và ký tự \\r để tránh lệch regex/parser."""
    if not text or not isinstance(text, str):
        return text
    return _ANSI_RE.sub("", text)


class GroundingValidator:
    """
    Cơ chế Grounding & Fail-Closed ở tầng code:
    - Gắn run_id riêng cho từng lượt chạy, tách biệt raw_tool_output giữa 2 lần quét.
    - Loại bỏ ANSI escape code trước khi trích xuất IP/MAC/port/subnet.
    - Bước có exit_code != 0 / stderr / timeout / rỗng -> FAILED, không lấy dữ liệu cũ bù vào.
    - Phân biệt rõ Android 10+ chặn quyền (permission_restricted) với mạng trống.
    - Đối chiếu IP, MAC, số lượng thiết bị, nhãn thiết bị và kết luận lỗ hổng/WAN với facts thật.
    """

    @staticmethod
    def _is_scan_or_net_command(step):
        tool = step.get("tool", "")
        if tool in ("car_manage", "scan_lan"):
            return True
        if tool == "run_command":
            cmd = str((step.get("args") or {}).get("command", "")).lower()
            return any(k in cmd for k in ("nmap", "arp", "ip neigh", "ping", "ss ", "netstat", "ifconfig", "ip addr", "scan", "wifi", "wlan"))
        return False

    @classmethod
    def extract_facts_from_steps(cls, steps, run_id=""):
        ips = set()
        macs = set()
        ports = set()
        scanned_subnets = set()
        raw_texts = []
        succeeded_steps = []
        failed_steps = []
        has_network_scan = False
        permission_restricted = False

        for st in (steps or []):
            is_net = cls._is_scan_or_net_command(st)
            if is_net:
                has_network_scan = True
            cmd_str = str((st.get("args") or {}).get("command", "") or "")
            for cidr in _CIDR_RE.findall(cmd_str):
                scanned_subnets.add(cidr)

            res = st.get("result")
            status = st.get("status", "done")
            rc = st.get("exit_code")
            stdout = ""
            stderr = ""
            err_msg = ""

            if isinstance(res, dict):
                stdout = strip_ansi(str(res.get("stdout", "") or ""))
                stderr = strip_ansi(str(res.get("stderr", "") or ""))
                err_msg = strip_ansi(str(res.get("error", "") or ""))
                if rc is None and "exit_code" in res:
                    rc = res.get("exit_code")

            combined_err_low = f"{err_msg}\n{stderr}\n{stdout}".lower()
            if (rc in (1, 13, 126, 255) or bool(stderr) or bool(err_msg)) and any(p in combined_err_low for p in _ANDROID_PERM_ERR_PATTERNS):
                permission_restricted = True
            elif is_net and rc == 255:
                permission_restricted = True

            is_failed = (
                status in ("error", "timeout", "cancelled")
                or (rc is not None and rc != 0)
                or bool(err_msg)
                or (is_net and isinstance(res, dict) and "stdout" in res and not stdout.strip())
            )

            if is_failed:
                failed_steps.append({
                    "step_id": st.get("step_id", ""),
                    "tool": st.get("tool", ""),
                    "status": "FAILED",
                    "exit_code": rc,
                    "permission_restricted": permission_restricted,
                    "error": (err_msg or stderr or "Output rỗng / không có dữ liệu")[:300]
                })
                continue

            succeeded_steps.append({
                "step_id": st.get("step_id", ""),
                "tool": st.get("tool", ""),
                "status": "OK"
            })
            raw_str = stdout if stdout else strip_ansi(json.dumps(res, ensure_ascii=False) if not isinstance(res, str) else res)
            raw_texts.append(raw_str)

            for cidr in _CIDR_RE.findall(raw_str):
                scanned_subnets.add(cidr)
            for ip in _IPV4_RE.findall(raw_str):
                if ip not in _IGNORED_IPS and not ip.endswith(".0"):
                    ips.add(ip)
            for ip in _IPV4_RE.findall(cmd_str):
                if ip not in _IGNORED_IPS and not ip.endswith(".0"):
                    ips.add(ip)
            for mac in _MAC_RE.findall(raw_str):
                macs.add(mac.lower())
            for port in _PORT_RE.findall(raw_str):
                ports.add(port)

        raw_corpus_lower = "\n".join(raw_texts).lower()
        return {
            "run_id": run_id or "",
            "ips": sorted(ips),
            "macs": sorted(macs),
            "ports": sorted(ports),
            "scanned_subnets": sorted(scanned_subnets),
            "succeeded_count": len(succeeded_steps),
            "failed_steps": failed_steps,
            "all_failed": bool(steps) and len(succeeded_steps) == 0,
            "has_network_scan": has_network_scan,
            "permission_restricted": permission_restricted,
            "raw_corpus_lower": raw_corpus_lower,
            "last_ok_output": raw_texts[-1][:1800] if raw_texts else "",
        }

    @classmethod
    def validate_reply(cls, reply_text, facts, user_text=""):
        violations = []
        if not reply_text:
            return {"valid": True, "violations": []}

        reply_low = reply_text.lower()
        user_low = (user_text or "").lower()
        user_ips = set(_IPV4_RE.findall(user_text or ""))
        fact_ips = set(facts.get("ips") or [])
        fact_macs = set(facts.get("macs") or [])
        raw_corpus = facts.get("raw_corpus_lower") or ""

        # 1. Fail-closed khi TẤT CẢ các bước đều FAILED
        if facts.get("all_failed"):
            claimed_ips = [ip for ip in _IPV4_RE.findall(reply_text) if ip not in _IGNORED_IPS and ip not in user_ips and not ip.endswith(".0")]
            if claimed_ips:
                violations.append(f"fail_closed_violation: Tất cả công cụ đều FAILED nhưng câu trả lời vẫn liệt kê IP: {claimed_ips}")

        # 2. Mọi IP / MAC trong câu trả lời phải tồn tại trong raw output của lượt chạy hiện tại (hoặc do người dùng nhập)
        if facts.get("has_network_scan") or fact_ips or facts.get("all_failed"):
            for ip in _IPV4_RE.findall(reply_text):
                if ip in _IGNORED_IPS or ip.endswith(".0") or ip in user_ips:
                    continue
                if ip not in fact_ips:
                    violations.append(f"ungrounded_ip: IP '{ip}' không tồn tại trong raw output của lượt chạy hiện tại (run_id={facts.get('run_id', '')})")
            for mac in _MAC_RE.findall(reply_text):
                if mac.lower() not in fact_macs and mac.lower() not in user_low:
                    violations.append(f"ungrounded_mac: MAC '{mac}' không tồn tại trong raw output của lượt chạy hiện tại")

        # 3. Kiểm tra lệch số lượng thiết bị giữa các lần quét (VD quét lần 2 chỉ ra 2 IP nhưng LLM nói 9 thiết bị!)
        if facts.get("has_network_scan") and fact_ips:
            for m_cnt in _DEVICE_COUNT_RE.finditer(reply_text):
                claimed_n = int(m_cnt.group(1))
                if claimed_n > len(fact_ips) and claimed_n <= 254:
                    violations.append(f"count_mismatch: Khai báo {claimed_n} thiết bị nhưng raw output lượt hiện tại chỉ có {len(fact_ips)} IP")

        # 4. Cấm tự gán nhãn thiết bị / vendor không có trong raw output CHỈ KHI đang trả kết quả quét mạng/scan
        # (Không phạt oan khi Agent truy vấn API Home Assistant / SSH / lệnh hệ thống mà nhắc tới Home Server, camera, công tắc...)
        if facts.get("has_network_scan"):
            for lbl in _SUSPECT_DEVICE_LABELS:
                if lbl in reply_low and lbl not in raw_corpus and lbl not in user_low:
                    violations.append(f"ungrounded_device_label: Tự gán nhãn '{lbl}' không có trong raw tool output")

        # 5. Cấm kết luận "lộ WAN" / "lỗ hổng nghiêm trọng" khi chưa kiểm chứng thực tế từ nguồn WAN/exploit
        if facts.get("has_network_scan"):
            has_vuln_proof = any(k in raw_corpus for k in ("cve-", "vulnerable", "exploit", "shodan", "external wan"))
            if not has_vuln_proof:
                for pat in _UNVERIFIED_VULN_PATTERNS:
                    m_v = pat.search(reply_text)
                    if m_v:
                        violations.append(f"unverified_vuln_claim: Kết luận '{m_v.group(0)}' chưa có bằng chứng kiểm chứng thực tế")

        # 6. Cấm văn phong xin lỗi dài dòng / tự bào chữa kiểu 'lanh chanh'
        for pat in _BANNED_EXCUSE_PATTERNS:
            if pat.search(reply_text):
                violations.append("banned_excuse_style: Chứa câu xin lỗi/tự bào chữa bị cấm")

        return {"valid": len(violations) == 0, "violations": violations}

    @classmethod
    def build_fail_closed_fallback(cls, facts):
        """Tạo câu trả lời thuần facts 100% từ kết quả công cụ thật khi LLM vẫn vi phạm grounding sau khi regenerate."""
        lines = []
        scope_str = f" (phạm vi: {', '.join(facts['scanned_subnets'])})" if facts.get("scanned_subnets") else ""
        if facts.get("all_failed"):
            if facts.get("permission_restricted"):
                lines.append(f"❌ **FAILED — Bị Android/OS chặn quyền truy cập mạng/ARP{scope_str}** (KHÔNG phải mạng trống):")
            else:
                lines.append(f"❌ **FAILED — Công cụ thực thi lỗi{scope_str}, không có dữ liệu hợp lệ:**")
            for fs in facts.get("failed_steps", []):
                lines.append(f"- `{fs['tool']}` (exit={fs.get('exit_code')}): {fs.get('error')}")
            return "\n".join(lines)

        if not facts.get("has_network_scan") and facts.get("last_ok_output"):
            lines.append("**Kết quả thực tế từ công cụ đã chạy thành công:**")
            lines.append("```\n" + facts["last_ok_output"].strip() + "\n```")
            return "\n".join(lines)

        if facts.get("ips") or facts.get("macs"):
            lines.append(f"**Kết quả thực tế từ công cụ{scope_str} ({len(facts.get('ips', []))} IP xác minh):**")
            for ip in facts.get("ips", []):
                lines.append(f"- `{ip}` — tên/nhà sản xuất: `chưa xác định`")
            if facts.get("macs"):
                lines.append("- **MAC phát hiện**: " + ", ".join(f"`{m}`" for m in facts["macs"]))
            if facts.get("ports"):
                lines.append("- **Cổng mở (LAN nội bộ, chưa kiểm chứng WAN/lỗ hổng)**: " + ", ".join(f"`{p}`" for p in facts["ports"]))
        if facts.get("failed_steps"):
            perm_note = " (có dấu hiệu bị Android/OS chặn quyền)" if facts.get("permission_restricted") else ""
            lines.append(f"\n**Các bước FAILED{perm_note}:**")
            for fs in facts["failed_steps"]:
                lines.append(f"- `{fs['tool']}` (exit={fs.get('exit_code')}): {fs.get('error')}")
        return "\n".join(lines) or "Đã hoàn thành kiểm tra (không phát hiện dữ liệu mới)."



# ----------------- 10. FAST FILE FINDER & ZERO-DEP WEB SEARCH -----------------
def find_files_recursive(pattern, root_path=".", max_results=60):
    """Tìm file theo tên hoặc wildcard glob (vd '*.gradle', '*MainActivity*') xuyên suốt cây thư mục lớn."""
    import fnmatch
    root_path = os.path.abspath(os.path.expanduser(root_path or "."))
    if not os.path.exists(root_path):
        return {"error": f"Đường dẫn không tồn tại: {root_path}"}
    pat = str(pattern or "*").strip()
    pat_low = pat.lower()
    has_glob = any(ch in pat for ch in ("*", "?", "["))
    matches = []
    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = [d for d in sorted(dirnames) if d not in _SKIP_DIRS and not d.startswith(".trashed-")]
        for fn in sorted(filenames):
            fn_low = fn.lower()
            hit = fnmatch.fnmatch(fn_low, pat_low) if has_glob else (pat_low in fn_low)
            if hit:
                full = os.path.join(dirpath, fn)
                try:
                    sz = os.path.getsize(full)
                except Exception:
                    sz = 0
                matches.append({"path": full, "rel": os.path.relpath(full, root_path), "size": sz})
                if len(matches) >= max_results:
                    return {"pattern": pat, "root": root_path, "count": len(matches), "truncated": True, "files": matches}
    return {"pattern": pat, "root": root_path, "count": len(matches), "truncated": False, "files": matches}


def web_search_ddg(query, max_results=6, timeout=12, gemini_api_key="", gemini_models=None):
    """
    Tìm kiếm Internet đa tầng không cần pip (chống anti-bot 202 & chống kết quả rác):
    1. Gemini Native Google Search (nếu có key & còn quota -> Google Search chính chủ).
    2. Gộp nguồn sạch 100%: Wikipedia (vi/en, proper UA) + Google News RSS (VN/EN).
    3. Fallback: DuckDuckGo HTML (chỉ chấp nhận HTTP 200 thật).
    """
    import html as _html
    import urllib.request
    import urllib.parse
    import xml.etree.ElementTree as ET

    q = str(query or "").strip()
    if not q:
        return {"error": "Thiếu từ khóa tìm kiếm (query)."}

    app_headers = {
        "User-Agent": "AntigravityFreeAI/2.0 (https://localhost; local-assistant)",
        "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8"
    }
    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8"
    }
    last_err = ""

    # 1. Gemini Native Google Search (khi còn quota)
    if gemini_api_key:
        for m in list(gemini_models or ["gemini-3.5-flash-lite", "gemini-3-flash-preview"])[:2]:
            try:
                gurl = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={gemini_api_key}"
                payload = {
                    "contents": [{"role": "user", "parts": [{"text": f"Tra cứu Google ngắn gọn, chính xác cho truy vấn: {q}"}]}],
                    "tools": [{"google_search": {}}]
                }
                req = urllib.request.Request(gurl, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=min(timeout, 10)) as r:
                    gd = json.loads(r.read().decode("utf-8", errors="ignore"))
                cand = (gd.get("candidates") or [{}])[0]
                summary = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or []).strip()
                chunks = ((cand.get("groundingMetadata") or {}).get("groundingChunks") or [])
                results = []
                for c in chunks[:max_results]:
                    w = c.get("web") or {}
                    if w.get("title") and w.get("uri"):
                        results.append({"title": w["title"][:160], "url": w["uri"], "snippet": ""})
                if summary or results:
                    return {"query": q, "engine": f"google_search({m})", "summary": summary[:1200], "count": len(results), "results": results}
            except Exception as e:
                last_err = f"GeminiSearch: {str(e)[:80]}"

    # 2. Gộp nguồn sạch 100%: Wikipedia (VI -> EN) + Google News RSS (VN)
    combined = []
    seen_urls = set()

    for lang in ("vi", "en"):
        if len(combined) >= max_results:
            break
        try:
            wurl = f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit={min(4, max_results)}&srsearch=" + urllib.parse.quote_plus(q)
            req = urllib.request.Request(wurl, headers=app_headers)
            with urllib.request.urlopen(req, timeout=min(timeout, 7)) as r:
                wd = json.loads(r.read().decode("utf-8", errors="ignore"))
            for item in ((wd.get("query") or {}).get("search") or []):
                title = str(item.get("title") or "").strip()
                snip = _html.unescape(re.sub(r"<[^>]+>", "", str(item.get("snippet") or ""))).strip()
                page_url = f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
                if title and page_url not in seen_urls:
                    seen_urls.add(page_url)
                    combined.append({"title": f"[Wiki-{lang.upper()}] {title}", "url": page_url, "snippet": re.sub(r"\s+", " ", snip)[:260]})
                    if len(combined) >= max(2, max_results // 2):
                        break
        except Exception as e:
            last_err = last_err or f"Wiki({lang}): {str(e)[:80]}"

    try:
        gn_url = "https://news.google.com/rss/search?q=" + urllib.parse.quote_plus(q) + "&hl=vi&gl=VN&ceid=VN:vi"
        req = urllib.request.Request(gn_url, headers=browser_headers)
        with urllib.request.urlopen(req, timeout=min(timeout, 8)) as r:
            xml_raw = r.read().decode("utf-8", errors="ignore")
        root = ET.fromstring(xml_raw)
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if title and link and link not in seen_urls:
                seen_urls.add(link)
                combined.append({
                    "title": re.sub(r"\s+", " ", _html.unescape(title))[:160],
                    "url": link,
                    "snippet": f"Google News ({pub})" if pub else "Google News"
                })
            if len(combined) >= max_results:
                break
    except Exception as e:
        last_err = last_err or f"GNews: {str(e)[:80]}"

    if combined:
        return {"query": q, "engine": "wiki+gnews", "count": len(combined), "results": combined[:max_results]}

    # 3. Fallback cuối: DuckDuckGo HTML (chỉ parse khi status == 200)
    for url in (
        "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(q),
        "https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote_plus(q),
    ):
        try:
            req = urllib.request.Request(url, headers=browser_headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if getattr(r, "status", 200) != 200:
                    continue
                raw_html = r.read().decode("utf-8", errors="ignore")
            results = []
            link_rx = re.compile(r'<a[^>]+class="[^"]*(?:result-link|result__a)[^"]*"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', re.IGNORECASE)
            snip_rx = re.compile(r'<(?:td|a|div)[^>]+class="[^"]*(?:result-snippet|result__snippet)[^"]*"[^>]*>([\s\S]*?)</(?:td|a|div)>', re.IGNORECASE)
            links = link_rx.findall(raw_html)
            snips = snip_rx.findall(raw_html)
            for i, (href, raw_title) in enumerate(links[:max_results]):
                m_uddg = re.search(r"uddg=([^&]+)", href)
                clean_url = urllib.parse.unquote(m_uddg.group(1)) if m_uddg else _html.unescape(href)
                title = _html.unescape(re.sub(r"<[^>]+>", "", raw_title)).strip()
                snippet = _html.unescape(re.sub(r"<[^>]+>", "", snips[i])).strip() if i < len(snips) else ""
                if title and clean_url:
                    results.append({"title": re.sub(r"\s+", " ", title)[:160], "url": clean_url, "snippet": re.sub(r"\s+", " ", snippet)[:280]})
            if results:
                return {"query": q, "engine": "duckduckgo", "count": len(results), "results": results}
        except Exception as e:
            last_err = str(e)[:120]

    return {"query": q, "count": 0, "results": [], "error": last_err or "Không tìm thấy kết quả."}


# ----------------- 11. SMART LAN SCANNER (OUI MAC VENDOR + HOSTNAME + SERVICES) & HOME ASSISTANT TOOL -----------------
_OUI_BUILTIN = {
    # Apple
    "000393": "Apple", "000A95": "Apple", "0016CB": "Apple", "0017F2": "Apple", "001B63": "Apple",
    "001EC2": "Apple", "002312": "Apple", "002500": "Apple", "0026BB": "Apple", "28CFE9": "Apple",
    "3C0754": "Apple", "40A6D9": "Apple", "5C5948": "Apple", "705681": "Apple", "8866A5": "Apple",
    "A45E60": "Apple", "ACBC32": "Apple", "BC52B7": "Apple", "D023DB": "Apple", "F0DCE2": "Apple",
    # Samsung
    "0000F0": "Samsung", "001247": "Samsung", "001599": "Samsung", "001632": "Samsung", "001B98": "Samsung",
    "002119": "Samsung", "002454": "Samsung", "002637": "Samsung", "1449E0": "Samsung", "244B81": "Samsung",
    "3423BA": "Samsung", "5001BB": "Samsung", "78471D": "Samsung", "8C71F8": "Samsung", "A0821F": "Samsung",
    "BC4486": "Samsung", "C81479": "Samsung", "D022BE": "Samsung", "E458E7": "Samsung", "F47B5E": "Samsung",
    # Xiaomi / Redmi / POCO
    "009EC8": "Xiaomi", "14F65A": "Xiaomi", "286C07": "Xiaomi", "34CE00": "Xiaomi", "50642B": "Xiaomi",
    "640980": "Xiaomi", "64B473": "Xiaomi", "742344": "Xiaomi", "7811DC": "Xiaomi", "8CBEBE": "Xiaomi",
    "98FAE3": "Xiaomi", "A45046": "Xiaomi", "B0E235": "Xiaomi", "C40BCB": "Xiaomi", "D4970B": "Xiaomi",
    "F0B429": "Xiaomi", "F8A45F": "Xiaomi",
    # OPPO / Realme / OnePlus / Vivo
    "1C77F6": "OPPO", "2C5BB8": "OPPO", "5C2E59": "OPPO", "A09347": "OPPO", "E8BBA8": "OPPO",
    "94652D": "OnePlus", "C0EEFB": "OnePlus",
    "04B167": "Vivo", "2C5731": "Vivo", "7C1C68": "Vivo", "F42981": "Vivo",
    # Huawei / Honor / ZTE / FiberHome (VN ISP Routers & Phones)
    "001882": "Huawei", "00259E": "Huawei", "00464B": "Huawei", "04F938": "Huawei", "240995": "Huawei",
    "4846FB": "Huawei", "548998": "Huawei", "70723C": "Huawei", "88CEFA": "Huawei", "AC853D": "Huawei",
    "D46AA8": "Huawei", "E0247F": "Huawei", "F4C714": "Huawei",
    "0019C6": "ZTE", "002293": "ZTE", "146080": "ZTE", "34E0CF": "ZTE", "5422F8": "ZTE",
    "749781": "ZTE", "98F537": "ZTE", "CC7B35": "ZTE", "F8DFA8": "ZTE",
    "000AC2": "FiberHome", "207C8F": "FiberHome", "5C4CA9": "FiberHome", "C0A0BB": "FiberHome",
    # TP-Link / Asus / Tenda / Totolink / MikroTik / Ubiquiti / Cisco / DrayTek
    "002719": "TP-Link", "14CC20": "TP-Link", "18A6F7": "TP-Link", "30B5C2": "TP-Link", "50C7BF": "TP-Link",
    "54AF97": "TP-Link", "60E327": "TP-Link", "74DA38": "TP-Link", "90F652": "TP-Link", "A0F3C1": "TP-Link",
    "B04E26": "TP-Link", "C025E9": "TP-Link", "D807B6": "TP-Link", "E894F6": "TP-Link", "F4F26D": "TP-Link",
    "001FC6": "ASUS", "04D4C4": "ASUS", "1C872C": "ASUS", "2C56DC": "ASUS", "38D547": "ASUS",
    "50465D": "ASUS", "74D02B": "ASUS", "AC220B": "ASUS", "B06EBF": "ASUS", "F07959": "ASUS",
    "C83A35": "Tenda", "D83214": "Tenda", "CC2D21": "Tenda",
    "784476": "Totolink", "F42853": "Totolink",
    "000C42": "MikroTik", "2CC81B": "MikroTik", "488F5A": "MikroTik", "4C5E0C": "MikroTik",
    "64D154": "MikroTik", "744D28": "MikroTik", "B869F4": "MikroTik", "CC2DE0": "MikroTik", "D4CA6D": "MikroTik",
    "00156D": "Ubiquiti", "0418D6": "Ubiquiti", "18E829": "Ubiquiti", "24A43C": "Ubiquiti",
    "44D9E7": "Ubiquiti", "687251": "Ubiquiti", "7483C2": "Ubiquiti", "802AA8": "Ubiquiti", "F09FC2": "Ubiquiti",
    "001D20": "DrayTek", "00507F": "DrayTek", "1449BC": "DrayTek",
    "00000C": "Cisco", "001B54": "Cisco", "0024C4": "Cisco", "68BDAB": "Cisco",
    # Smart Home / IoT / ESP / Raspberry Pi / Camera
    "18FE34": "Espressif (ESP8266/ESP32)", "240AC4": "Espressif (ESP32)", "2462AB": "Espressif (ESP32)",
    "30AEA4": "Espressif (ESP32)", "3C71BF": "Espressif (ESP32)", "40F520": "Espressif (ESP32)",
    "5CCF7F": "Espressif (ESP8266)", "600194": "Espressif (ESP8266)", "84CCA8": "Espressif (ESP32)",
    "A4CF12": "Espressif (ESP32)", "BCFF4D": "Espressif (ESP32)", "C44F33": "Espressif (ESP32)",
    "CC50E3": "Espressif (ESP32)", "DC4F22": "Espressif (ESP8266)", "ECFABC": "Espressif (ESP32)",
    "D8F15B": "Tuya Smart", "10D561": "Tuya Smart", "508A06": "Tuya Smart", "708976": "Tuya Smart",
    "20F1B2": "Tuya Smart", "FC3CD7": "Tuya Smart",
    "B827EB": "Raspberry Pi", "DCA632": "Raspberry Pi", "E45F01": "Raspberry Pi", "28CDC1": "Raspberry Pi", "D83ADD": "Raspberry Pi",
    "001212": "Hikvision", "2857BE": "Hikvision", "4419B6": "Hikvision", "54C415": "Hikvision",
    "807C62": "Hikvision", "A41437": "Hikvision", "BCAD28": "Hikvision", "C056E3": "Hikvision",
    "14A78B": "Dahua", "3C0F02": "Dahua", "4C11BF": "Dahua", "9002A9": "Dahua", "A0BD1D": "Dahua", "E0508B": "Dahua",
    # PC / Server / NIC / VM
    "001132": "Synology NAS", "001B21": "Intel", "001E67": "Intel", "3C970E": "Intel/Lenovo",
    "4851B7": "Intel", "6805CA": "Intel", "8086F2": "Intel", "A44CC8": "Dell", "B82A72": "Dell",
    "00E04C": "Realtek", "525400": "QEMU/KVM (VM)", "000C29": "VMware (VM)", "005056": "VMware (VM)",
    "080027": "VirtualBox (VM)", "0242AC": "Docker Container",
    "001A11": "Google", "3C5AB4": "Google", "546009": "Google", "F4F5D8": "Google",
    "000E08": "Sony", "0019C5": "Sony", "001E75": "LG", "A823FE": "LG",
}
_NMAP_OUI_CACHE = None


def _load_nmap_oui_db():
    global _NMAP_OUI_CACHE
    if _NMAP_OUI_CACHE is not None:
        return _NMAP_OUI_CACHE
    db = {}
    candidates = [
        "/data/user/0/com.agy/files/usr/share/nmap/nmap-mac-prefixes",
        "/usr/share/nmap/nmap-mac-prefixes",
        os.path.join(os.environ.get("PREFIX", ""), "share/nmap/nmap-mac-prefixes"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#") or len(line) < 8:
                            continue
                        parts = line.split(None, 1)
                        if len(parts) == 2 and len(parts[0]) == 6:
                            db[parts[0].upper()] = parts[1].strip()
                break
            except Exception:
                pass
    _NMAP_OUI_CACHE = db
    return db


_ONLINE_OUI_CACHE = {}


def lookup_mac_vendor(mac, allow_online=True):
    """Tra cứu hãng sản xuất từ địa chỉ MAC (OUI): bảng nội bộ -> nmap-mac-prefixes -> tra online api.macvendors.com (có cache)."""
    if not mac:
        return "unknown"
    hex_only = re.sub(r"[^0-9A-Fa-f]", "", str(mac)).upper()
    if len(hex_only) < 6:
        return "unknown"
    prefix = hex_only[:6]
    if prefix in _OUI_BUILTIN:
        return _OUI_BUILTIN[prefix]
    nmap_db = _load_nmap_oui_db()
    if prefix in nmap_db:
        return nmap_db[prefix]
    # Kiểm tra bit Locally Administered (Randomized MAC trên Android 10+ / iOS 14+)
    if hex_only[1] in ("2", "6", "A", "E"):
        return "Private/Randomized MAC (Điện thoại Android/iOS)"
    # Bỏ qua multicast / unassigned MAC khi tra online
    if hex_only[1] in ("1", "3", "5", "7", "9", "B", "D", "F"):
        return "unknown"
    if prefix in _ONLINE_OUI_CACHE:
        return _ONLINE_OUI_CACHE[prefix]
    if allow_online:
        try:
            import urllib.request
            fmt_mac = f"{prefix[0:2]}:{prefix[2:4]}:{prefix[4:6]}"
            req = urllib.request.Request(
                f"https://api.macvendors.com/{fmt_mac}",
                headers={"User-Agent": "Antigravity-FreeAI/2.0"}
            )
            with urllib.request.urlopen(req, timeout=2.0) as r:
                vendor = r.read(120).decode("utf-8", errors="ignore").strip()
                if vendor and "not found" not in vendor.lower() and not vendor.startswith("{"):
                    _ONLINE_OUI_CACHE[prefix] = vendor
                    return vendor
        except Exception:
            pass
        _ONLINE_OUI_CACHE[prefix] = "unknown"
    return "unknown"


def _detect_local_ip_and_subnet():
    import socket
    local_ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        pass
    if local_ip and "." in local_ip:
        parts = local_ip.split(".")
        if len(parts) == 4:
            return local_ip, f"{parts[0]}.{parts[1]}.{parts[2]}.0/24"
    return local_ip, ""


def _parse_ip_neigh(text):
    arp_map = {}
    for ln in (text or "").splitlines():
        m_ip = _IPV4_RE.search(ln)
        m_mac = _MAC_RE.search(ln)
        if m_ip and m_mac:
            mac = m_mac.group(0).lower()
            if mac != "00:00:00:00:00:00":
                arp_map[m_ip.group(0)] = mac
    return arp_map


def _find_rish_binary():
    p = shutil.which("rish")
    if p:
        return p
    for cand in (
        os.path.join(os.environ.get("PREFIX", ""), "bin", "rish"),
        os.path.expanduser("~/rish"),
        "/data/user/0/com.agy/files/usr/bin/rish",
    ):
        if cand and os.path.isfile(cand):
            return cand
    return None


def _read_arp_via_shizuku():
    """Đọc bảng ARP qua Shizuku (rish) để vượt rào Android 10+. Trả về (arp_map, status)."""
    rish_bin = _find_rish_binary()
    if not rish_bin:
        return {}, "not_installed"
    try:
        cmd = [rish_bin, "-c", "ip neigh show"] if os.access(rish_bin, os.X_OK) else ["sh", rish_bin, "-c", "ip neigh show"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        out = (p.stdout or "")
        err = (p.stderr or "")
        low = (out + "\n" + err).lower()
        arp_map = _parse_ip_neigh(out)
        if arp_map:
            return arp_map, "ok"
        if p.returncode != 0 or any(k in low for k in ("not running", "binder", "server", "error", "denied", "failed")):
            return {}, "not_running"
        return {}, "ok"
    except Exception:
        return {}, "not_running"


def _read_arp_via_ssh(vault_data, subnet_prefix):
    """Fallback tầng 2: nếu ở cùng mạng LAN với Home Server, mượn bảng ip neigh từ Linux Server qua SSH."""
    if not isinstance(vault_data, dict) or not subnet_prefix:
        return {}
    srv = vault_data.get("server_credentials") or {}
    host = str(srv.get("host", "") or "").strip()
    user = str(srv.get("user", "root") or "root").strip()
    pw = str(srv.get("password", "") or "").strip()
    port = str(srv.get("ssh_port", 22) or 22)
    if not host or not host.startswith(subnet_prefix + ".") or not pw:
        return {}
    if not shutil.which("ssh") or not shutil.which("sshpass"):
        return {}
    try:
        p = subprocess.run(
            ["sshpass", "-p", pw, "ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=3", "-p", port, f"{user}@{host}", "ip neigh show"],
            capture_output=True, text=True, timeout=6
        )
        if p.returncode == 0:
            return _parse_ip_neigh(p.stdout)
    except Exception:
        pass
    return {}


def _read_arp_table(vault_data=None, subnet_prefix=""):
    """Đọc bảng ARP thực tế: Local -> Shizuku (rish) -> Home Server SSH. Trả về (arp_map, restricted, source, shizuku_status)."""
    arp_map = {}
    restricted = False
    source = "none"
    shizuku_status = "not_needed"

    # 1. Local ip neigh show
    try:
        p = subprocess.run(["ip", "neigh", "show"], capture_output=True, text=True, timeout=4)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        if p.returncode != 0 and any(k in out.lower() for k in _ANDROID_PERM_ERR_PATTERNS):
            restricted = True
        arp_map.update(_parse_ip_neigh(p.stdout))
    except Exception:
        pass
    # 2. Local /proc/net/arp
    try:
        with open("/proc/net/arp", "r", encoding="utf-8", errors="ignore") as f:
            for ln in f.readlines()[1:]:
                cols = ln.split()
                if len(cols) >= 4 and _IPV4_RE.match(cols[0]) and _MAC_RE.match(cols[3]):
                    mac = cols[3].lower()
                    if mac != "00:00:00:00:00:00":
                        arp_map.setdefault(cols[0], mac)
    except PermissionError:
        restricted = True
    except Exception:
        pass

    if arp_map:
        return arp_map, False, "local", "not_needed"

    # 3. Android 10+ chặn ARP cục bộ -> Tầng 1: Shizuku (rish)
    sh_map, shizuku_status = _read_arp_via_shizuku()
    if sh_map:
        return sh_map, False, "shizuku", "ok"

    # 4. Tầng 2: Fallback nhờ P6-06-Server qua SSH nếu đang ở mạng nhà
    if vault_data and subnet_prefix:
        ssh_map = _read_arp_via_ssh(vault_data, subnet_prefix)
        if ssh_map:
            return ssh_map, False, "ssh_server", shizuku_status

    return {}, True, "none", shizuku_status


def _probe_host_services(ip, open_ports):
    """Lấy banner/tiêu đề dịch vụ thật (HTTP Title, SSH banner, Home Assistant, ADB, RTSP)."""
    import socket
    import urllib.request
    services = []
    if 8123 in open_ports:
        try:
            req = urllib.request.Request(f"http://{ip}:8123/manifest.json", headers={"User-Agent": "AIAgent/2.0"})
            with urllib.request.urlopen(req, timeout=1.5) as r:
                body = r.read(2048).decode("utf-8", errors="ignore").lower()
                if "home assistant" in body or "home automation" in body:
                    services.append("Home Assistant (8123)")
                else:
                    services.append("HTTP/8123")
        except Exception:
            services.append("HTTP/8123")

    for wp in (80, 8080):
        if wp in open_ports:
            try:
                req = urllib.request.Request(f"http://{ip}:{wp}/", headers={"User-Agent": "AIAgent/2.0"})
                with urllib.request.urlopen(req, timeout=1.5) as r:
                    html_chunk = r.read(2048).decode("utf-8", errors="ignore")
                m_t = re.search(r"<title[^>]*>([^<]{1,80})</title>", html_chunk, re.IGNORECASE)
                if m_t:
                    title = re.sub(r"\s+", " ", m_t.group(1)).strip()
                    if title:
                        services.append(f"Web({wp}): {title}")
            except Exception:
                pass

    if 22 in open_ports:
        try:
            s = socket.create_connection((ip, 22), timeout=1.2)
            s.settimeout(1.2)
            banner = s.recv(120).decode("utf-8", errors="ignore").strip()
            s.close()
            if banner.startswith("SSH-"):
                services.append(banner[:60])
        except Exception:
            services.append("SSH (22)")

    if 62078 in open_ports:
        services.append("Apple iOS (iphone-sync 62078)")
    if 7000 in open_ports:
        services.append("Apple AirPlay (7000)")
    if 5555 in open_ports:
        services.append("Android ADB (5555)")
    if 8008 in open_ports or 8009 in open_ports:
        services.append("Google Cast / Android TV (8008/8009)")
    if 5357 in open_ports:
        services.append("Windows WSD (5357)")
    if 554 in open_ports:
        services.append("RTSP Camera (554)")
    if 6668 in open_ports:
        services.append("Tuya Smart IoT (6668)")
    if 9100 in open_ports:
        services.append("Network Printer (9100)")
    if 445 in open_ports:
        services.append("SMB/File Share (445)")
    return services


def _build_mdns_ptr_query(qname):
    """Tạo gói tin chuẩn mDNS PTR query (RFC 6762) không dùng thư viện ngoài."""
    import struct
    header = struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
    labels = b"".join(bytes([len(p)]) + p.encode("ascii") for p in qname.split(".") if p) + b"\x00"
    question = labels + struct.pack(">HH", 12, 1)  # TYPE=PTR(12), CLASS=IN(1)
    return header + question


def _parse_mdns_strings(pkt):
    """Giải mã các tên miền & chuỗi đọc được từ gói phản hồi mDNS thật (hỗ trợ pointer compression)."""
    names = []
    n = len(pkt)
    if n < 12:
        return names

    def _read_name(offset, depth=0):
        if depth > 8 or offset >= n:
            return "", offset
        parts = []
        pos = offset
        jumped = False
        orig_next = offset
        while pos < n:
            length = pkt[pos]
            if length == 0:
                pos += 1
                if not jumped:
                    orig_next = pos
                break
            if (length & 0xC0) == 0xC0:
                if pos + 1 >= n:
                    break
                ptr = ((length & 0x3F) << 8) | pkt[pos + 1]
                if not jumped:
                    orig_next = pos + 2
                    jumped = True
                sub, _ = _read_name(ptr, depth + 1)
                if sub:
                    parts.append(sub)
                break
            pos += 1
            if pos + length > n:
                break
            try:
                parts.append(pkt[pos:pos + length].decode("utf-8", errors="ignore"))
            except Exception:
                pass
            pos += length
            if not jumped:
                orig_next = pos
        return ".".join(p for p in parts if p), orig_next

    try:
        import struct
        qdcount, ancount, nscount, arcount = struct.unpack(">HHHH", pkt[4:12])
        pos = 12
        for _ in range(qdcount):
            _, pos = _read_name(pos)
            pos += 4
        for _ in range(ancount + nscount + arcount):
            if pos >= n:
                break
            rname, pos = _read_name(pos)
            if rname:
                names.append(rname)
            if pos + 10 > n:
                break
            rtype, _rclass, _ttl, rdlen = struct.unpack(">HHIH", pkt[pos:pos + 10])
            pos += 10
            rdata_end = min(n, pos + rdlen)
            if rtype in (12, 5, 33):  # PTR, CNAME, SRV
                target_off = pos + 6 if rtype == 33 else pos
                tname, _ = _read_name(target_off)
                if tname:
                    names.append(tname)
            elif rtype == 16:  # TXT
                tpos = pos
                while tpos < rdata_end:
                    tlen = pkt[tpos]
                    tpos += 1
                    if tlen > 0 and tpos + tlen <= rdata_end:
                        txt = pkt[tpos:tpos + tlen].decode("utf-8", errors="ignore")
                        if txt:
                            names.append(txt)
                    tpos += tlen
            pos = rdata_end
    except Exception:
        pass
    return names


def _discover_mdns_hosts(timeout=1.4):
    """
    Gửi truy vấn mDNS/Bonjour thật (UDP 5353) trên LAN để bắt tên máy (.local)
    và dấu hiệu hệ điều hành thật (Apple iOS/macOS, Android/Google Cast, Windows).
    """
    import socket
    import select
    found = {}
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setblocking(False)
        queries = (
            "_apple-mobdev2._tcp.local",
            "_companion-link._tcp.local",
            "_airplay._tcp.local",
            "_googlecast._tcp.local",
            "_adb-tls-connect._tcp.local",
            "_androidtvremote._tcp.local",
            "_services._dns-sd._udp.local",
        )
        for q in queries:
            try:
                sock.sendto(_build_mdns_ptr_query(q), ("224.0.0.251", 5353))
            except Exception:
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            rem = max(0.05, deadline - time.time())
            rlist, _, _ = select.select([sock], [], [], rem)
            if not rlist:
                break
            try:
                pkt, addr = sock.recvfrom(4096)
            except Exception:
                continue
            src_ip = addr[0]
            items = _parse_mdns_strings(pkt)
            if not items:
                continue
            info = found.setdefault(src_ip, {"hostname": "", "os_hint": "", "services": []})
            low_all = " ".join(items).lower()
            for s in items:
                sl = s.lower()
                if sl.endswith(".local") and not sl.startswith("_") and "._tcp." not in sl and "._udp." not in sl:
                    if not info["hostname"] or len(s) < len(info["hostname"]):
                        info["hostname"] = s
                if any(k in sl for k in ("_apple-mobdev2", "_companion-link", "_airplay", "_raop")):
                    if "Apple" not in info["os_hint"]:
                        info["os_hint"] = "Apple iOS/iPadOS" if ("iphone" in low_all or "ipad" in low_all or "_apple-mobdev2" in low_all) else "Apple (iOS/macOS)"
                elif any(k in sl for k in ("_adb-tls-connect", "_androidtvremote", "_googlecast")):
                    if not info["os_hint"]:
                        info["os_hint"] = "Android / Google Cast"
                for tag in ("_apple-mobdev2", "_companion-link", "_airplay", "_googlecast", "_adb-tls-connect", "_androidtvremote"):
                    if tag in sl and tag not in info["services"]:
                        info["services"].append(tag)
            if not info["os_hint"]:
                if "iphone" in low_all or "ipad" in low_all:
                    info["os_hint"] = "Apple iOS/iPadOS"
                elif "macbook" in low_all or "imac" in low_all:
                    info["os_hint"] = "Apple macOS"
                elif any(k in low_all for k in ("android", "redmi", "xiaomi", "samsung", "galaxy", "oppo", "vivo", "pixel")):
                    info["os_hint"] = "Android"
    except Exception:
        pass
    finally:
        if sock:
            try:
                sock.close()
            except Exception:
                pass
    return found


def scan_lan(subnet="", mode="fast", vault_data=None):
    """
    Quét mạng LAN thực tế đa luồng (hỗ trợ cả dải /24 lẫn 1 IP đơn lẻ như '192.168.1.103'):
    - Tự phát hiện subnet LAN hiện tại nếu không truyền subnet.
    - Quét sống (ping + TCP probe gồm cả 62078 Apple iOS, 7000 AirPlay, 8008/8009 Cast, 5555 ADB, 6668 Tuya IoT),
      truy vấn mDNS thật (UDP 5353), đọc MAC từ ARP (Local -> Shizuku rish -> Home Server SSH),
      tra hãng OUI, giải mã Hostname & Service Banner thật.
    - Nếu người dùng quên bật Shizuku, trả về lời nhắc rõ ràng trong `arp_notice`.
    """
    import socket
    from concurrent.futures import ThreadPoolExecutor

    local_ip, detected_subnet = _detect_local_ip_and_subnet()
    raw_target = str(subnet or "").strip()
    target_subnet = raw_target or detected_subnet
    if not target_subnet:
        return {"error": "Không phát hiện được dải mạng LAN hiện tại (điện thoại có thể chưa kết nối Wi-Fi)."}

    m_base = re.match(r"^(\d+\.\d+\.\d+)\.(\d+)(?:/(\d+))?$", target_subnet)
    if not m_base:
        return {"error": f"Định dạng subnet/IP không hợp lệ: {target_subnet} (ví dụ: 192.168.1.0/24 hoặc 192.168.1.103)"}
    prefix = m_base.group(1)
    last_oct = int(m_base.group(2))
    cidr_mask = m_base.group(3)
    single_host = (raw_target and not cidr_mask and 1 <= last_oct <= 254)
    if not single_host and not cidr_mask:
        target_subnet = f"{prefix}.0/24"

    arp_before, arp_restricted, arp_source, shizuku_status = _read_arp_table(vault_data=vault_data, subnet_prefix=prefix)
    mdns_map = _discover_mdns_hosts(timeout=1.3)
    probe_ports = (22, 80, 443, 445, 554, 5357, 5555, 6668, 7000, 8008, 8009, 8080, 8123, 9100, 62078) if mode != "quick" else (22, 80, 5555, 6668, 8123, 62078)

    def _scan_one(host_num):
        ip = f"{prefix}.{host_num}"
        alive = (ip == local_ip) or (ip in arp_before) or (ip in mdns_map)
        open_ports = []
        # Ping nhanh 1 gói (timeout 1s)
        if not alive or single_host:
            try:
                p = subprocess.run(["ping", "-c", "1", "-W", "1", ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.8)
                if p.returncode == 0:
                    alive = True
            except Exception:
                pass
        # TCP probe nhanh các cổng phổ biến (gồm cả 62078 của Apple iOS)
        check_ports = probe_ports if (alive or single_host) else (80, 443, 22, 8123, 5555, 6668, 445, 62078)
        for port in check_ports:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.28)
                if s.connect_ex((ip, port)) == 0:
                    alive = True
                    open_ports.append(port)
                s.close()
            except Exception:
                pass
        if not alive:
            return None
        # Nếu mới sống nhờ TCP probe thì kiểm tra nốt các cổng còn lại
        if len(check_ports) < len(probe_ports):
            for port in probe_ports:
                if port in check_ports:
                    continue
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(0.25)
                    if s.connect_ex((ip, port)) == 0:
                        open_ports.append(port)
                    s.close()
                except Exception:
                    pass
        return (ip, sorted(set(open_ports)))

    alive_hosts = []
    host_range = [last_oct] if single_host else range(1, 255)
    with ThreadPoolExecutor(max_workers=1 if single_host else 48) as pool:
        for res in pool.map(_scan_one, host_range):
            if res:
                alive_hosts.append(res)

    # Đọc lại ARP sau khi ping/TCP sweep để lấy tối đa MAC vừa học được
    arp_after, arp_restricted2, arp_source2, shizuku_status2 = _read_arp_table(vault_data=vault_data, subnet_prefix=prefix)
    arp_all = dict(arp_before)
    arp_all.update(arp_after)
    if arp_source2 != "none":
        arp_source = arp_source2
    if shizuku_status2 != "not_needed":
        shizuku_status = shizuku_status2
    final_restricted = bool((arp_restricted or arp_restricted2) and not arp_all)

    arp_notice = ""
    if shizuku_status == "not_running":
        if not arp_all:
            arp_notice = "⚠️ Chú quên bật Shizuku! Android 10+ đang chặn đọc bảng MAC nên không tra ra tên hãng được. Chú hãy mở app Shizuku bấm Khởi động (Start) rồi quét lại để hiện đủ 100% MAC & Hãng sản xuất!"
        elif arp_source == "ssh_server":
            arp_notice = "ℹ️ Shizuku hiện đang tắt (em đã mượn tạm bảng MAC từ P6-06-Server qua SSH). Nếu ra ngoài quét Wi-Fi khác, chú nhớ bật Shizuku lên nghen!"
    elif shizuku_status == "not_installed" and not arp_all:
        arp_notice = "⚠️ Chưa có lệnh rish (Shizuku) nên Android 10+ đang chặn đọc địa chỉ MAC/Hãng sản xuất. Chú hãy bật Shizuku và cấp quyền cho Antigravity nghen!"

    def _enrich(item):
        ip, open_ports = item
        mac = arp_all.get(ip, "")
        vendor = lookup_mac_vendor(mac) if mac else "unknown"
        mdns_info = mdns_map.get(ip, {})
        hostname = mdns_info.get("hostname", "")
        if not hostname:
            try:
                hn = socket.gethostbyaddr(ip)[0]
                if hn and hn != ip:
                    hostname = hn
            except Exception:
                pass
        services = _probe_host_services(ip, open_ports) if open_ports else []
        for ms in mdns_info.get("services", []):
            tag = f"mDNS:{ms}"
            if tag not in services:
                services.append(tag)

        # Phân tích hệ điều hành thật từ cổng mở & mDNS (đặc biệt hữu ích với thiết bị dùng MAC ngẫu nhiên)
        os_detected = mdns_info.get("os_hint", "")
        if 62078 in open_ports:
            os_detected = "Apple iOS (iPhone/iPad)"
        elif 7000 in open_ports and not os_detected:
            os_detected = "Apple (iOS/macOS AirPlay)"
        elif (5555 in open_ports or 8008 in open_ports or 8009 in open_ports) and not os_detected:
            os_detected = "Android / Google Cast"
        elif 5357 in open_ports and not os_detected:
            os_detected = "Windows"

        if "Randomized MAC" in vendor:
            if os_detected:
                vendor = f"{os_detected} (MAC ngẫu nhiên)"
            else:
                vendor = "MAC ngẫu nhiên (đóng cổng & mDNS, không lộ OS)"
        elif (not vendor or vendor == "unknown") and os_detected:
            vendor = os_detected

        rec = {"ip": ip}
        if ip == local_ip:
            rec["is_self"] = True
            if not vendor or vendor == "unknown":
                try:
                    model_p = subprocess.run(["getprop", "ro.product.model"], capture_output=True, text=True, timeout=1.5)
                    model_str = (model_p.stdout or "").strip()
                except Exception:
                    model_str = ""
                vendor = f"Máy hiện tại ({model_str})" if model_str else "Máy hiện tại (Android)"
        if hostname:
            rec["hostname"] = hostname
        if mac:
            rec["mac"] = mac
        if vendor and vendor != "unknown":
            rec["vendor"] = vendor
        if os_detected:
            rec["os_detected"] = os_detected
        if open_ports:
            rec["open_ports"] = open_ports
        if services:
            rec["services"] = services
        if not hostname and (not vendor or vendor == "unknown") and not services and ip != local_ip:
            rec["note"] = "chưa có thông tin nhận diện"
        return rec

    with ThreadPoolExecutor(max_workers=16) as pool:
        devices = list(pool.map(_enrich, alive_hosts))
    devices.sort(key=lambda d: [int(x) for x in d["ip"].split(".")])

    wifi_info = None
    if not single_host and shizuku_status == "ok":
        rish_bin = _find_rish_binary()
        if rish_bin:
            try:
                wcmd = [rish_bin, "-c", "dumpsys wifi | grep -E 'mWifiInfo|SSID:' | head -n 3; echo '===SCAN==='; cmd wifi list-scan-results | head -n 20"]
                wp = subprocess.run(wcmd, capture_output=True, text=True, timeout=4)
                if wp.returncode == 0 and wp.stdout:
                    parts = wp.stdout.split("===SCAN===")
                    head_txt = parts[0]
                    scan_txt = parts[1] if len(parts) > 1 else ""
                    m_ssid = re.search(r'SSID:\s*"?([^",\n]+)"?', head_txt)
                    m_rssi = re.search(r'RSSI:\s*(-?\d+)', head_txt)
                    m_spd = re.search(r'Link speed:\s*(\d+)', head_txt)
                    m_frq = re.search(r'Frequency:\s*(\d+)', head_txt)
                    nearby = []
                    seen_s = set()
                    for ln in scan_txt.splitlines()[1:]:
                        cols = ln.split()
                        if len(cols) >= 5 and re.match(r"^[0-9a-fA-F:]{17}$", cols[0]):
                            freq = cols[1]
                            rssi = cols[2]
                            # SSID nằm ở cuối dòng sau cột flags [...]
                            m_tail = re.search(r"\]\s+(.+)$", ln)
                            nm = m_tail.group(1).strip() if m_tail else ""
                            if nm and nm not in seen_s:
                                seen_s.add(nm)
                                nearby.append({"ssid": nm, "freq_mhz": freq, "rssi_dbm": rssi})
                    wifi_info = {
                        "connected_ssid": m_ssid.group(1).strip() if m_ssid else "chưa xác định",
                        "freq_mhz": int(m_frq.group(1)) if m_frq else None,
                        "rssi_dbm": int(m_rssi.group(1)) if m_rssi else None,
                        "link_speed_mbps": int(m_spd.group(1)) if m_spd else None,
                        "nearby_ssids": nearby[:12]
                    }
            except Exception:
                pass

    out = {
        "subnet": target_subnet,
        "local_ip": local_ip or "chưa xác định",
        "arp_restricted": final_restricted,
        "arp_source": arp_source,
        "shizuku_status": shizuku_status,
        "total_found": len(devices),
        "devices": devices
    }
    if wifi_info:
        out["wifi_info"] = wifi_info
    if arp_notice:
        out["arp_notice"] = arp_notice
    return out


def ha_control(action="summary", entity_id="", domain="", service="", data=None, filter_text="", base_url="", token="", profile=None):
    """
    Công cụ điều khiển & truy vấn Home Assistant trực tiếp bằng Python stdlib (không cần chạy lệnh shell dài dễ lỗi cú pháp).
    action: 'summary' | 'list' | 'search' | 'get' | 'call'
    """
    import urllib.request
    import urllib.error

    prof = profile if isinstance(profile, dict) else {}
    ha_cfg = prof.get("home_assistant") if isinstance(prof.get("home_assistant"), dict) else {}
    srv_cfg = prof.get("server_credentials") if isinstance(prof.get("server_credentials"), dict) else {}
    tok = str(token or ha_cfg.get("api_token") or prof.get("api_token") or "").strip()
    if not tok:
        return {"error": "Thiếu Home Assistant API Token trong secrets.vault / user_profile.json."}

    urls_to_try = []
    def _add_url(u):
        u = str(u or "").strip().rstrip("/")
        if u and u not in urls_to_try:
            urls_to_try.append(u if u.startswith("http") else f"http://{u}:8123")

    if base_url:
        _add_url(base_url)
    else:
        for u in (ha_cfg.get("urls") or []):
            _add_url(u)
        _add_url(ha_cfg.get("lan_url"))
        _add_url(ha_cfg.get("tailscale_url"))
        _add_url(srv_cfg.get("host"))
        _add_url(srv_cfg.get("tailscale_ip"))
        _add_url(prof.get("ha_url"))

    if not urls_to_try:
        return {"error": "Không tìm thấy địa chỉ Home Assistant trong secrets.vault / user_profile.json."}

    headers = {
        "Authorization": f"Bearer {tok}",
        "Content-Type": "application/json",
        "User-Agent": "Antigravity-FreeAI/2.0"
    }

    def _ha_req(path, method="GET", payload=None):
        last_err = ""
        for u in urls_to_try:
            full_url = u + path
            try:
                body = json.dumps(payload).encode("utf-8") if payload is not None else None
                req = urllib.request.Request(full_url, data=body, headers=headers, method=method)
                with urllib.request.urlopen(req, timeout=10) as r:
                    return u, json.loads(r.read().decode("utf-8", errors="replace")), None
            except urllib.error.HTTPError as e:
                err_b = e.read().decode("utf-8", errors="ignore")[:160]
                last_err = f"HTTP {e.code} ({u}): {err_b}"
            except Exception as e:
                last_err = f"{u}: {str(e)[:120]}"
        return None, None, last_err

    act = str(action or "summary").strip().lower()

    if act == "get":
        eid = str(entity_id or "").strip()
        if not eid:
            return {"error": "Thiếu entity_id khi gọi action='get'."}
        used_url, res, err = _ha_req(f"/api/states/{eid}")
        if err:
            return {"error": f"Không đọc được {eid}: {err}"}
        return {
            "url": used_url,
            "entity_id": res.get("entity_id", eid),
            "state": res.get("state"),
            "friendly_name": (res.get("attributes") or {}).get("friendly_name", eid),
            "attributes": res.get("attributes") or {},
            "last_changed": res.get("last_changed")
        }

    if act == "call":
        dom = str(domain or "").strip().lower()
        srv = str(service or "").strip().lower()
        eid = str(entity_id or "").strip()
        if not dom and "." in eid:
            dom = eid.split(".", 1)[0]
        if not dom or not srv:
            return {"error": "Thiếu domain hoặc service khi gọi action='call' (vd: domain='switch', service='turn_on', entity_id='switch.xxx')."}
        payload = dict(data) if isinstance(data, dict) else {}
        if eid and "entity_id" not in payload:
            payload["entity_id"] = eid
        used_url, res, err = _ha_req(f"/api/services/{dom}/{srv}", method="POST", payload=payload)
        if err:
            return {"error": f"Gọi service {dom}.{srv} thất bại: {err}"}
        return {
            "success": True,
            "url": used_url,
            "called": f"{dom}.{srv}",
            "entity_id": eid,
            "changed_count": len(res) if isinstance(res, list) else 0
        }

    # summary / list / search -> GET /api/states
    used_url, states, err = _ha_req("/api/states")
    if err or not isinstance(states, list):
        return {"error": f"Không kết nối được Home Assistant: {err}"}

    dom_f = str(domain or "").strip().lower()
    txt_f = str(filter_text or "").strip().lower()

    if act in ("list", "search"):
        matched = []
        for e in states:
            eid = str(e.get("entity_id", ""))
            attrs = e.get("attributes") or {}
            fname = str(attrs.get("friendly_name", eid))
            if dom_f and not eid.startswith(dom_f + "."):
                continue
            if txt_f and (txt_f not in eid.lower() and txt_f not in fname.lower()):
                continue
            unit = attrs.get("unit_of_measurement", "")
            matched.append({
                "entity_id": eid,
                "name": fname,
                "state": f"{e.get('state')}{(' ' + str(unit)) if unit else ''}"
            })
        return {
            "url": used_url,
            "total_entities": len(states),
            "matched_count": len(matched),
            "items": matched[:80]
        }

    # Default: Deep summary (y chang Antigravity: phiên bản HA, domain counts, người ở nhà, điện năng EVN, danh sách lỗi unavailable!)
    _, ha_cfg_live, _ = _ha_req("/api/config")
    ha_meta = {}
    if isinstance(ha_cfg_live, dict):
        ha_meta = {
            "location_name": ha_cfg_live.get("location_name"),
            "version": ha_cfg_live.get("version"),
            "state": ha_cfg_live.get("state"),
            "external_url": ha_cfg_live.get("external_url"),
            "components_count": len(ha_cfg_live.get("components") or [])
        }

    domain_counts = {}
    switches, lights, climates, power_sensors, env_sensors = [], [], [], [], []
    persons, weather_list, unavailable_items, unavailable_automations = [], [], [], []
    for e in states:
        eid = str(e.get("entity_id", ""))
        dom = eid.split(".", 1)[0] if "." in eid else "other"
        domain_counts[dom] = domain_counts.get(dom, 0) + 1
        attrs = e.get("attributes") or {}
        fname = str(attrs.get("friendly_name", eid))
        st = str(e.get("state", ""))
        unit = attrs.get("unit_of_measurement", "")
        val_str = f"{st} {unit}".strip()
        row = {"entity_id": eid, "name": fname, "state": val_str}

        if st == "unavailable":
            unavailable_items.append({"entity_id": eid, "name": fname})
            if eid.startswith("automation."):
                unavailable_automations.append({"entity_id": eid, "name": fname})

        if eid.startswith("person."):
            persons.append({"name": fname, "state": st})
        elif eid.startswith("weather."):
            weather_list.append({"name": fname, "state": st, "temp": attrs.get("temperature")})
        elif eid.startswith("switch."):
            switches.append(row)
        elif eid.startswith("light."):
            lights.append(row)
        elif eid.startswith("climate.") or eid.startswith("fan."):
            climates.append(row)
        elif eid.startswith("sensor.") and st not in ("unknown", "unavailable"):
            low_all = (eid + " " + fname).lower()
            if any(k in low_all for k in ("power", "energy", "breaker", "evn", "watt", "voltage", "current", "cost", "tien", "điện", "công suất", "bậc")):
                power_sensors.append(row)
            elif any(k in low_all for k in ("temp", "humid", "nhiệt", "ẩm", "battery", "pin", "cpu", "memory", "disk")):
                env_sensors.append(row)

    return {
        "url": used_url,
        "ha_info": ha_meta,
        "total_entities": len(states),
        "domain_counts": dict(sorted(domain_counts.items(), key=lambda x: -x[1])[:12]),
        "persons": persons,
        "weather": weather_list,
        "switches": switches[:40],
        "lights": lights[:30],
        "climates_fans": climates[:20],
        "power_energy_sensors": power_sensors[:35],
        "temp_humidity_battery_sensors": env_sensors[:25],
        "unavailable_count": len(unavailable_items),
        "unavailable_entities": unavailable_items[:25],
        "unavailable_automations": unavailable_automations[:15]
    }


# ----------------- 12. ENCRYPTED SECRET VAULT (secrets.vault + .vault.key) -----------------
class SecretVault:
    """
    Két sắt mã hóa cục bộ (100% Python stdlib, 0 pip deps):
    - Lưu tách biệt hoàn toàn thông tin bảo mật (SSH password, Home Assistant API Token, GitHub Token...)
      vào file mã hóa `secrets.vault` (Encrypt-then-MAC: PBKDF2-HMAC-SHA256 + SHA256-CTR + HMAC-SHA256).
    - Khóa giải mã lưu riêng tại `.vault.key` (chmod 600), không bao giờ gửi lên AI hay xuất hiện trong log.
    - `user_profile.json` chỉ còn giữ thông tin cá nhân sạch (tên, ngày sinh, sở thích, nghề nghiệp...).
    """
    SENSITIVE_PROFILE_KEYS = (
        "server_credentials", "api_token", "ha_token", "github_token",
        "ssh_password", "passwords", "tokens", "secrets"
    )

    def __init__(self, base_dir):
        self.base_dir = os.path.abspath(os.path.expanduser(base_dir or "."))
        self.vault_path = os.path.join(self.base_dir, "secrets.vault")
        self.key_path = os.path.join(self.base_dir, ".vault.key")
        self._lock = threading.RLock()

    def _get_or_create_key(self):
        if os.path.exists(self.key_path):
            try:
                with open(self.key_path, "rb") as f:
                    raw = f.read().strip()
                    if len(raw) >= 32:
                        return raw
            except Exception:
                pass
        os.makedirs(self.base_dir, exist_ok=True)
        key = os.urandom(32).hex().encode("ascii")
        with open(self.key_path, "wb") as f:
            f.write(key)
        try:
            os.chmod(self.key_path, 0o600)
        except Exception:
            pass
        return key

    @staticmethod
    def _derive_keys(master_key, salt):
        import hashlib
        dk = hashlib.pbkdf2_hmac("sha256", master_key, salt, 60000, dklen=64)
        return dk[:32], dk[32:]

    @staticmethod
    def _xor_ctr(data_bytes, enc_key, iv):
        import hashlib
        import struct
        out = bytearray(len(data_bytes))
        counter = 0
        pos = 0
        n = len(data_bytes)
        while pos < n:
            block = hashlib.sha256(enc_key + iv + struct.pack(">I", counter)).digest()
            take = min(32, n - pos)
            for i in range(take):
                out[pos + i] = data_bytes[pos + i] ^ block[i]
            pos += take
            counter += 1
        return bytes(out)

    def save(self, secrets_dict):
        import base64
        import hmac
        import hashlib
        if not isinstance(secrets_dict, dict):
            return False
        with self._lock:
            master = self._get_or_create_key()
            salt = os.urandom(16)
            iv = os.urandom(16)
            enc_key, mac_key = self._derive_keys(master, salt)
            plain = json.dumps(secrets_dict, ensure_ascii=False).encode("utf-8")
            ct = self._xor_ctr(plain, enc_key, iv)
            tag = hmac.new(mac_key, b"v1" + salt + iv + ct, hashlib.sha256).digest()
            token_str = "v1:" + base64.b64encode(salt + iv + ct + tag).decode("ascii")
            os.makedirs(self.base_dir, exist_ok=True)
            tmp_path = self.vault_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(token_str + "\n")
            try:
                os.chmod(tmp_path, 0o600)
            except Exception:
                pass
            os.replace(tmp_path, self.vault_path)
            return True

    def load(self):
        import base64
        import hmac
        import hashlib
        with self._lock:
            if not os.path.exists(self.vault_path) or not os.path.exists(self.key_path):
                return {}
            try:
                with open(self.vault_path, "r", encoding="utf-8") as f:
                    raw = f.read().strip()
                if not raw.startswith("v1:"):
                    return {}
                blob = base64.b64decode(raw[3:])
                if len(blob) < 64:
                    return {}
                salt, iv, ct, tag = blob[:16], blob[16:32], blob[32:-32], blob[-32:]
                master = self._get_or_create_key()
                enc_key, mac_key = self._derive_keys(master, salt)
                expected = hmac.new(mac_key, b"v1" + salt + iv + ct, hashlib.sha256).digest()
                if not hmac.compare_digest(tag, expected):
                    return {}
                plain = self._xor_ctr(ct, enc_key, iv).decode("utf-8")
                obj = json.loads(plain)
                return obj if isinstance(obj, dict) else {}
            except Exception:
                return {}

    def get(self, key, default=None):
        return self.load().get(key, default)

    def set(self, key, value):
        with self._lock:
            d = self.load()
            d[key] = value
            return self.save(d)

    def migrate_from_profile(self, profile_path):
        """Tự động chuyển thông tin bảo mật từ user_profile.json sang secrets.vault (mã hóa) và dọn sạch user_profile.json."""
        if not profile_path or not os.path.exists(profile_path):
            return False
        with self._lock:
            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    prof = json.load(f)
                if not isinstance(prof, dict):
                    return False
            except Exception:
                return False

            extracted = {}
            for k in self.SENSITIVE_PROFILE_KEYS:
                if k in prof:
                    extracted[k] = prof.pop(k)
            if not extracted:
                return False

            cur = self.load()
            cur.update(extracted)
            self.save(cur)

            tmp_p = profile_path + ".tmp"
            with open(tmp_p, "w", encoding="utf-8") as f:
                json.dump(prof, f, indent=2, ensure_ascii=False)
            os.replace(tmp_p, profile_path)
            return True

    def register_with_redactor(self, redactor):
        """Đăng ký mọi mật khẩu/token trong vault vào SecretRedactor để không bao giờ lộ ra log."""
        if not redactor:
            return
        data = self.load()

        def _walk(obj, parent_key=""):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    _walk(v, k.lower())
            elif isinstance(obj, list):
                for it in obj:
                    _walk(it, parent_key)
            elif isinstance(obj, str):
                s = obj.strip()
                if len(s) >= 6 and any(w in parent_key for w in ("pass", "token", "secret", "key")):
                    redactor.register(s)

        _walk(data)


def server_manage(action="status", command="", vault_data=None, query="", tmdb_id=None, quality="", url="", download_dir="", episodes=""):
    """
    Quản trị Home Server (đọc trực tiếp từ két sắt mã hóa secrets.vault, không bao giờ lộ mật khẩu/token):
    - 'status': Kiểm tra song song toàn bộ dịch vụ + sức khỏe hệ thống (Uptime, CPU, RAM, HDD, Docker, failed systemd, Tailscale).
    - 'ssh': Chạy lệnh quản trị trực tiếp trên Home Server qua SSH.
    - 'vault_summary': Xem danh mục máy chủ & dịch vụ đang lưu trong két sắt (đã che mật khẩu).
    - 'radarr_search': Tìm phim trên Radarr theo tên (query), trả về tmdb_id, năm, quality_profiles & root_folders.
    - 'radarr_add': Thêm phim vào Radarr theo tmdb_id + chọn chất lượng (vd '1080p', '720p', '720p/1080p') và tự tìm tải ngay.
    - 'radarr_list': Xem danh sách phim hiện có trên Radarr và trạng thái tải.
    - 'transmission_list': Xem danh sách torrent đang tải/hoàn tất trên Transmission (:9091).
    - 'transmission_add': Đẩy link magnet hoặc .torrent trực tiếp vào Transmission (:9091) để tải ngay.
    """
    import base64
    import socket
    import urllib.request
    import urllib.parse
    import urllib.error
    from concurrent.futures import ThreadPoolExecutor

    v = vault_data if isinstance(vault_data, dict) else {}
    srv = v.get("server_credentials") or {}
    ha = v.get("home_assistant") or {}
    svcs = v.get("services") or {}

    lan_ip = str(srv.get("host", "") or "").strip()
    ts_ip = str(srv.get("tailscale_ip", "") or "").strip()
    ssh_port = int(srv.get("ssh_port") or 22)
    ssh_user = str(srv.get("user", "root") or "root").strip()
    ssh_pw = str(srv.get("password", "") or "").strip()

    if not lan_ip and not ts_ip:
        return {"error": "Chưa có thông tin server_credentials trong secrets.vault."}

    act = str(action or "status").strip().lower()

    if act == "vault_summary":
        safe_svcs = {}
        for k, val in svcs.items():
            if isinstance(val, dict):
                safe_svcs[k] = {sk: sv for sk, sv in val.items() if not any(w in sk.lower() for w in ("pass", "token", "key", "secret"))}
            else:
                safe_svcs[k] = val
        return {
            "hostname": srv.get("hostname", ""),
            "hardware": srv.get("hardware", ""),
            "lan_ip": lan_ip,
            "tailscale_ip": ts_ip,
            "ssh_port": ssh_port,
            "ssh_user": ssh_user,
            "smb_share": (srv.get("smb") or {}).get("share", ""),
            "home_assistant": {
                "version": ha.get("version", ""),
                "config_path": ha.get("config_path", ""),
                "lan_url": ha.get("lan_url", ""),
                "tailscale_url": ha.get("tailscale_url", ""),
                "has_token": bool(ha.get("api_token"))
            },
            "services": safe_svcs,
            "has_telegram_bot": bool((v.get("telegram_bot") or {}).get("bot_token"))
        }

    # Tìm IP kết nối được (ưu tiên LAN -> fallback Tailscale) — bỏ qua với browse/search phim công khai để chạy tức thì mọi nơi
    active_ip = ""
    conn_via = ""
    if act not in ("vn_movie_browse", "vn_movie_search"):
        for label, cand_ip in (("LAN", lan_ip), ("Tailscale", ts_ip)):
            if not cand_ip:
                continue
            try:
                s = socket.create_connection((cand_ip, ssh_port), timeout=2.0)
                s.close()
                active_ip = cand_ip
                conn_via = label
                break
            except Exception:
                pass

        if not active_ip:
            return {"error": f"Không kết nối được Home Server qua cả LAN ({lan_ip}) lẫn Tailscale ({ts_ip})."}

    # --- RADARR NATIVE API (P6-06 Movies) ---
    if act in ("radarr_search", "radarr_add", "radarr_list"):
        rcfg = svcs.get("radarr") if isinstance(svcs.get("radarr"), dict) else {}
        rport = int(rcfg.get("port") or 7878)
        rkey = str(rcfg.get("api_key", "") or "").strip()
        if not rkey:
            return {"error": "Thiếu Radarr api_key trong secrets.vault."}
        rbase = f"http://{active_ip}:{rport}/api/v3"

        def _radarr_req(path, method="GET", payload=None):
            body = json.dumps(payload).encode("utf-8") if payload is not None else None
            req = urllib.request.Request(
                rbase + path,
                data=body,
                headers={"X-Api-Key": rkey, "Content-Type": "application/json", "User-Agent": "AIAgent/2.0"},
                method=method
            )
            with urllib.request.urlopen(req, timeout=12) as r:
                return json.loads(r.read().decode("utf-8", errors="replace"))

        try:
            if act == "radarr_list":
                movies = _radarr_req("/movie")
                items = [{
                    "title": m.get("title"),
                    "year": m.get("year"),
                    "tmdb_id": m.get("tmdbId"),
                    "has_file": bool(m.get("hasFile")),
                    "monitored": bool(m.get("monitored")),
                    "size_gb": round((m.get("sizeOnDisk") or 0) / 1e9, 2)
                } for m in movies]
                return {"url": f"http://{active_ip}:{rport}", "total": len(items), "downloaded": sum(1 for x in items if x["has_file"]), "movies": items[:40]}

            if act == "radarr_search":
                q = str(query or "").strip()
                if not q:
                    return {"error": "Thiếu tham số query (tên phim cần tìm trên Radarr)."}
                found = _radarr_req("/movie/lookup?term=" + urllib.parse.quote_plus(q))
                qps = _radarr_req("/qualityprofile")
                rfs = _radarr_req("/rootfolder")
                results = [{
                    "title": m.get("title"),
                    "original_title": m.get("originalTitle"),
                    "year": m.get("year"),
                    "tmdb_id": m.get("tmdbId"),
                    "in_library": bool(m.get("id")),
                    "overview": (m.get("overview") or "")[:140]
                } for m in (found or [])[:10]]
                return {
                    "query": q,
                    "results": results,
                    "quality_profiles": [{"id": x.get("id"), "name": x.get("name")} for x in qps],
                    "root_folders": [x.get("path") for x in rfs]
                }

            if act == "radarr_add":
                tid = tmdb_id
                if not tid and query:
                    found = _radarr_req("/movie/lookup?term=" + urllib.parse.quote_plus(str(query).strip()))
                    if found:
                        tid = found[0].get("tmdbId")
                if not tid:
                    return {"error": "Thiếu tmdb_id (hoặc query tên phim) để thêm vào Radarr."}
                movie_info = _radarr_req(f"/movie/lookup/tmdb?tmdbId={int(tid)}")
                qps = _radarr_req("/qualityprofile")
                rfs = _radarr_req("/rootfolder")
                if not rfs:
                    return {"error": "Radarr chưa cấu hình Root Folder."}
                root_path = rfs[0].get("path")

                # Khớp Quality Profile thông minh ('1080/720', '1080p', '720p', '4k', hoặc ID số)
                q_in = str(quality or "720p/1080p").strip().lower()
                chosen_qp = None
                if q_in.isdigit():
                    for x in qps:
                        if str(x.get("id")) == q_in:
                            chosen_qp = x
                            break
                if not chosen_qp:
                    if ("720" in q_in and "1080" in q_in) or "both" in q_in:
                        chosen_qp = next((x for x in qps if "720" in x["name"] and "1080" in x["name"]), None)
                    elif "1080" in q_in:
                        chosen_qp = next((x for x in qps if "1080" in x["name"] and "720" not in x["name"]), None) or next((x for x in qps if "1080" in x["name"]), None)
                    elif "720" in q_in:
                        chosen_qp = next((x for x in qps if "720" in x["name"] and "1080" not in x["name"]), None) or next((x for x in qps if "720" in x["name"]), None)
                    elif "4k" in q_in or "ultra" in q_in or "2160" in q_in:
                        chosen_qp = next((x for x in qps if "ultra" in x["name"].lower() or "4k" in x["name"].lower()), None)
                if not chosen_qp:
                    chosen_qp = next((x for x in qps if "1080" in x["name"]), qps[0])

                payload = {
                    "title": movie_info.get("title"),
                    "qualityProfileId": chosen_qp["id"],
                    "tmdbId": int(movie_info.get("tmdbId") or tid),
                    "year": movie_info.get("year"),
                    "rootFolderPath": root_path,
                    "monitored": True,
                    "addOptions": {"searchForMovie": True}
                }
                added = _radarr_req("/movie", method="POST", payload=payload)
                return {
                    "success": True,
                    "title": added.get("title"),
                    "year": added.get("year"),
                    "tmdb_id": added.get("tmdbId"),
                    "quality_profile": chosen_qp["name"],
                    "root_folder": root_path,
                    "search_triggered": True
                }
        except urllib.error.HTTPError as e:
            err_b = e.read().decode("utf-8", errors="ignore")[:220]
            return {"error": f"Radarr HTTP {e.code}: {err_b}"}
        except Exception as ex:
            return {"error": f"Lỗi Radarr ({active_ip}:{rport}): {ex}"}

    # --- TRANSMISSION NATIVE RPC API (cổng :9091, chạy systemd trực tiếp) ---
    if act in ("transmission_list", "transmission_add"):
        tcfg = svcs.get("transmission") if isinstance(svcs.get("transmission"), dict) else {}
        tport = int(tcfg.get("port") or 9091)
        tuser = str(tcfg.get("user", "admin") or "admin")
        tpw = str(tcfg.get("password", "admin") or "admin")
        t_auth = base64.b64encode(f"{tuser}:{tpw}".encode("utf-8")).decode("ascii")
        rpc_url = f"http://{active_ip}:{tport}/transmission/rpc"

        def _tr_rpc(method_name, arguments=None):
            body = json.dumps({"method": method_name, "arguments": arguments or {}}).encode("utf-8")
            hdrs = {"Authorization": f"Basic {t_auth}", "Content-Type": "application/json"}
            for _ in range(2):
                req = urllib.request.Request(rpc_url, data=body, headers=hdrs, method="POST")
                try:
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return json.loads(r.read().decode("utf-8", errors="replace"))
                except urllib.error.HTTPError as e:
                    if e.code == 409 and e.headers.get("X-Transmission-Session-Id"):
                        hdrs["X-Transmission-Session-Id"] = e.headers.get("X-Transmission-Session-Id")
                        continue
                    raise
            raise RuntimeError("Không lấy được X-Transmission-Session-Id")

        try:
            if act == "transmission_list":
                res = _tr_rpc("torrent-get", {"fields": ["id", "name", "status", "percentDone", "rateDownload", "totalSize", "downloadDir", "errorString"]})
                st_map = {0: "Stopped", 1: "CheckWait", 2: "Checking", 3: "DLWait", 4: "Downloading", 5: "SeedWait", 6: "Seeding"}
                torrents = []
                for t in ((res.get("arguments") or {}).get("torrents") or []):
                    torrents.append({
                        "id": t.get("id"),
                        "name": t.get("name"),
                        "status": st_map.get(t.get("status"), str(t.get("status"))),
                        "percent": round((t.get("percentDone") or 0) * 100, 1),
                        "speed_kb_s": round((t.get("rateDownload") or 0) / 1024, 1),
                        "size_gb": round((t.get("totalSize") or 0) / 1e9, 2),
                        "dir": t.get("downloadDir"),
                        "error": t.get("errorString") or ""
                    })
                return {"url": f"http://{active_ip}:{tport}/transmission/web/", "total": len(torrents), "torrents": torrents[:30]}

            if act == "transmission_add":
                link = str(url or command or "").strip()
                if not link:
                    return {"error": "Thiếu tham số url (link magnet:... hoặc URL file .torrent) để đẩy vào Transmission."}
                args_add = {"filename": link}
                if download_dir:
                    args_add["download-dir"] = str(download_dir).strip()
                res = _tr_rpc("torrent-add", args_add)
                arg_out = res.get("arguments") or {}
                added = arg_out.get("torrent-added") or arg_out.get("torrent-duplicate") or {}
                return {
                    "success": res.get("result") == "success",
                    "duplicate": "torrent-duplicate" in arg_out,
                    "id": added.get("id"),
                    "name": added.get("name"),
                    "url": f"http://{active_ip}:{tport}/transmission/web/"
                }
        except Exception as ex:
            return {"error": f"Lỗi Transmission ({active_ip}:{tport}): {ex}"}

    # --- VN MOVIE BROWSE / SEARCH / BATCH DOWNLOAD / STATUS (KKPhim -> OPhim -> NguonC + Home Movie Downloader :81) ---
    if act in ("vn_movie_browse", "vn_movie_search", "vn_movie_download", "vn_movie_status"):
        hdrs_vn = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126.0.0.0 Mobile Safari/537.36"}

        def _browse_vn_movies(kind="phim-le", lang="long-tieng", limit=10):
            # kind: 'phim-le' | 'phim-bo' | 'all' ; lang: 'long-tieng' | 'thuyet-minh' | 'vietsub'
            k_list = ["phim-le", "phim-bo"] if kind == "all" else [kind if kind in ("phim-le", "phim-bo") else "phim-le"]
            lang_param = lang if lang in ("long-tieng", "thuyet-minh", "vietsub") else "long-tieng"
            out_items = []
            seen = set()
            per_k = max(5, limit // len(k_list))
            for k in k_list:
                u = (
                    f"https://phimapi.com/v1/api/danh-sach/{k}"
                    f"?page=1&sort_field=modified.time&sort_type=desc&sort_lang={lang_param}&limit={per_k}"
                )
                try:
                    with urllib.request.urlopen(urllib.request.Request(u, headers=hdrs_vn), timeout=8) as r:
                        sd = json.loads(r.read().decode("utf-8", errors="ignore"))
                    for it in ((sd.get("data") or {}).get("items") or []):
                        sl = str(it.get("slug") or "").strip()
                        if not sl or sl in seen:
                            continue
                        seen.add(sl)
                        ep_cur = str(it.get("episode_current") or "")
                        out_items.append({
                            "source": "kkphim",
                            "type": "Phim Bộ" if k == "phim-bo" else "Phim Lẻ",
                            "name": it.get("name"),
                            "origin_name": it.get("origin_name") or "",
                            "year": it.get("year"),
                            "lang": it.get("lang") or "",
                            "quality": it.get("quality") or "",
                            "episode_current": ep_cur,
                            "slug": sl,
                        })
                except Exception:
                    continue
            return out_items[:limit]

        def _search_vn_providers(kw):
            enc_kw = urllib.parse.quote_plus(kw)
            found_all = []
            seen_keys = set()
            providers_cfg = [
                ("kkphim", f"https://phimapi.com/v1/api/tim-kiem?keyword={enc_kw}&limit=8"),
                ("ophim", f"https://ophim1.com/v1/api/tim-kiem?keyword={enc_kw}&limit=8"),
                ("nguonc", f"https://phim.nguonc.com/api/films/search?keyword={enc_kw}"),
            ]
            for pname, su in providers_cfg:
                try:
                    with urllib.request.urlopen(urllib.request.Request(su, headers=hdrs_vn), timeout=7) as r:
                        sd = json.loads(r.read().decode("utf-8", errors="ignore"))
                    items = ((sd.get("data") or {}).get("items") or sd.get("items") or [])
                    for it in items[:8]:
                        sl = str(it.get("slug") or "").strip()
                        key_dedup = (pname, sl)
                        if sl and key_dedup not in seen_keys:
                            seen_keys.add(key_dedup)
                            found_all.append({
                                "source": pname,
                                "name": it.get("name"),
                                "origin_name": it.get("origin_name") or it.get("original_name"),
                                "year": it.get("year"),
                                "lang": it.get("lang") or it.get("language") or "",
                                "quality": it.get("quality") or "",
                                "episode_current": it.get("episode_current") or it.get("current_episode") or "",
                                "slug": sl
                            })
                except Exception:
                    continue
            return found_all

        def _fetch_vn_m3u8(slug, pref_audio="thuyet minh", preferred_source=""):
            order = ["kkphim", "ophim", "nguonc"]
            if preferred_source in order:
                order.remove(preferred_source)
                order.insert(0, preferred_source)
            pref = str(pref_audio or "thuyet minh").strip().lower()
            last_err = ""
            for pname in order:
                try:
                    if pname == "kkphim":
                        du = "https://phimapi.com/phim/" + urllib.parse.quote(slug)
                    elif pname == "ophim":
                        du = "https://ophim1.com/phim/" + urllib.parse.quote(slug)
                    else:
                        du = "https://phim.nguonc.com/api/film/" + urllib.parse.quote(slug)
                    with urllib.request.urlopen(urllib.request.Request(du, headers=hdrs_vn), timeout=8) as r:
                        dd = json.loads(r.read().decode("utf-8", errors="ignore"))
                    movie_obj = dd.get("movie") or {}
                    eps = dd.get("episodes") or movie_obj.get("episodes") or []
                    if not eps:
                        continue

                    chosen_srv = None
                    for ep in eps:
                        sn = str(ep.get("server_name", "")).lower()
                        if ("lồng tiếng" in pref or "long tieng" in pref) and "lồng tiếng" in sn:
                            chosen_srv = ep
                            break
                        if ("thuyết minh" in pref or "thuyet minh" in pref) and "thuyết minh" in sn:
                            chosen_srv = ep
                            break
                    if not chosen_srv:
                        chosen_srv = next((ep for ep in eps if any(k in str(ep.get("server_name", "")).lower() for k in ("lồng tiếng", "thuyết minh"))), eps[0])

                    sdata = chosen_srv.get("server_data") or chosen_srv.get("items") or []
                    if not sdata:
                        continue
                    all_eps = []
                    for idx_e, item_e in enumerate(sdata, 1):
                        lk = item_e.get("link_m3u8") or item_e.get("m3u8") or ""
                        if lk:
                            all_eps.append({"ep_num": idx_e, "name": str(item_e.get("name") or idx_e), "m3u8": lk})
                    if not all_eps and sdata[0].get("embed"):
                        try:
                            with urllib.request.urlopen(urllib.request.Request(sdata[0]["embed"], headers=hdrs_vn), timeout=6) as er:
                                ehtml = er.read().decode("utf-8", errors="ignore")
                            m_m3 = re.search(r'https?://[^\s"\'<>]+\.m3u8[^\s"\'<>]*', ehtml)
                            if m_m3:
                                all_eps.append({"ep_num": 1, "name": "1", "m3u8": m_m3.group(0)})
                        except Exception:
                            pass
                    if all_eps:
                        return {
                            "source": pname,
                            "m3u8": all_eps[0]["m3u8"],
                            "all_episodes": all_eps,
                            "server_name": str(chosen_srv.get("server_name", "VN")).strip(),
                            "available_versions": [e.get("server_name") for e in eps],
                            "episodes_count": len(all_eps),
                            "title": str(movie_obj.get("name") or slug).strip(),
                            "origin_name": str(movie_obj.get("origin_name") or "").strip(),
                            "year": movie_obj.get("year") or ""
                        }, None
                except Exception as e:
                    last_err = f"{pname}: {str(e)[:70]}"
            return None, last_err or "Không nguồn nào có link m3u8 trực tiếp cho phim này."

        try:
            if act == "vn_movie_status":
                out_stat = {"host": active_ip, "via": conn_via, "ffmpeg_active": [], "vn_logs": [], "hmd_jobs": []}
                if ssh_pw and shutil.which("ssh") and shutil.which("sshpass"):
                    st_cmd = (
                        "echo '@@FFMPEG@@'; ps -eo pid,etime,args | grep '[f]fmpeg' || true; "
                        "echo '@@LOGS@@'; for f in /tmp/vn_dl_*.log /tmp/vn_batch_*.log; do "
                        "[ -f \"$f\" ] && echo \"FILE:$f\" && tail -n 3 \"$f\"; done 2>/dev/null || true; "
                        "echo '@@RECENT@@'; ls -lht /home/storage/data/media/movies/ 2>/dev/null | head -n 8"
                    )
                    sp_st = subprocess.run(
                        ["sshpass", "-p", ssh_pw, "ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                         "-o", "ConnectTimeout=5", "-p", str(ssh_port), f"{ssh_user}@{active_ip}", st_cmd],
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=12
                    )
                    out_stat["server_output"] = strip_ansi(sp_st.stdout or "")[:3000]
                # Kiểm tra thêm hàng đợi Home Movie Downloader (:81) nếu đang chạy
                try:
                    with urllib.request.urlopen(f"http://{active_ip}:81/api/jobs", timeout=4) as r81:
                        j81 = json.loads(r81.read().decode("utf-8", errors="ignore"))
                        if isinstance(j81, list):
                            out_stat["hmd_jobs"] = [
                                {"title": j.get("title"), "status": j.get("status"), "progress": j.get("progress")}
                                for j in j81[:10]
                            ]
                except Exception:
                    out_stat["hmd_note"] = f"Home Movie Downloader ({active_ip}:81) cần đăng nhập hoặc không kết nối được."
                return out_stat

            if act == "vn_movie_browse":
                q_low = f"{query} {quality}".lower()
                kind = "phim-bo" if any(k in q_low for k in ("phim bộ", "phim bo", "series", "tv", "bộ")) else (
                    "phim-le" if any(k in q_low for k in ("phim lẻ", "phim le", "movie", "lẻ")) else "all"
                )
                lang = "thuyet-minh" if any(k in q_low for k in ("thuyết minh", "thuyet minh")) else (
                    "vietsub" if "vietsub" in q_low else "long-tieng"
                )
                items = _browse_vn_movies(kind=kind, lang=lang, limit=10)
                return {"mode": "browse_newest", "kind": kind, "lang": lang, "count": len(items), "results": items}

            if act == "vn_movie_search":
                q = str(query or "").strip()
                q_low = q.lower()
                # Tự chuyển sang browse thật nếu AI/người dùng gõ từ khóa chung chung thay vì tên phim cụ thể!
                generic_kws = {"", "hot", "moi", "mới", "hay", "phim moi", "phim mới", "long tieng", "lồng tiếng", "thuyet minh", "thuyết minh", "phim le", "phim lẻ", "phim bo", "phim bộ"}
                if q_low in generic_kws or re.match(r"^(phim\s+)?(mới|hay|hot|lồng tiếng|long tieng|thuyết minh|thuyet minh)(\s+(mới|hay|hot|lồng tiếng|thuyết minh))?$", q_low):
                    kind = "phim-bo" if ("bộ" in q_low or "bo" in q_low) else ("phim-le" if ("lẻ" in q_low or "le" in q_low) else "all")
                    lang = "thuyet-minh" if ("thuyết" in q_low or "thuyet" in q_low) else "long-tieng"
                    items = _browse_vn_movies(kind=kind, lang=lang, limit=10)
                    return {"mode": "auto_browse_newest", "kind": kind, "lang": lang, "count": len(items), "results": items}
                found = _search_vn_providers(q)
                return {"query": q, "sources_checked": ["kkphim", "ophim", "nguonc"], "count": len(found), "results": found[:12]}

            if act == "vn_movie_download":
                import shlex as _shlex
                slug = str(url or "").strip()
                pref_src = ""
                if not slug and query:
                    found = _search_vn_providers(str(query).strip())
                    if not found:
                        return {"error": f"Không tìm thấy phim '{query}' trên cả 3 nguồn phim Việt (KKPhim, OPhim, NguonC)."}
                    pref_item = next((x for x in found if any(k in str(x.get("lang", "")).lower() for k in ("thuyết minh", "lồng tiếng"))), found[0])
                    slug = pref_item["slug"]
                    pref_src = pref_item.get("source", "")
                if not slug:
                    return {"error": "Thiếu slug (url) hoặc tên phim (query) khi gọi vn_movie_download."}

                picked, perr = _fetch_vn_m3u8(slug, pref_audio=quality or "thuyet minh", preferred_source=pref_src)
                if not picked:
                    return {"error": f"Không lấy được link tải m3u8 cho '{slug}' trên cả 3 nguồn ({perr}). Có thể dùng radarr_add để tải bản quốc tế 1080p + phụ đề Việt!"}

                all_eps = picked.get("all_episodes") or [{"ep_num": 1, "name": "1", "m3u8": picked["m3u8"]}]
                srv_label = picked["server_name"]
                m_title = picked["title"]
                m_origin = picked.get("origin_name") or ""
                m_year = str(picked.get("year") or "").strip()
                ep_cnt = len(all_eps)

                # Chọn dải tập cần tải (episodes: "" -> tập 1; "all" -> trọn bộ; "1-10" -> từ tập 1 đến 10; "5" -> tập 5)
                ep_spec = str(episodes or "").strip().lower()
                if ep_cnt == 1 or not ep_spec:
                    selected_eps = [all_eps[0]]
                elif ep_spec in ("all", "full", "tron bo", "trọn bộ"):
                    selected_eps = all_eps
                elif "-" in ep_spec:
                    parts_r = ep_spec.split("-", 1)
                    try:
                        s_i = max(1, int(re.sub(r"\D", "", parts_r[0]) or "1"))
                        e_i = min(ep_cnt, int(re.sub(r"\D", "", parts_r[1]) or str(ep_cnt)))
                        selected_eps = [e for e in all_eps if s_i <= e["ep_num"] <= e_i] or [all_eps[0]]
                    except Exception:
                        selected_eps = [all_eps[0]]
                else:
                    try:
                        one_i = max(1, min(ep_cnt, int(re.sub(r"\D", "", ep_spec) or "1")))
                        selected_eps = [all_eps[one_i - 1]]
                    except Exception:
                        selected_eps = [all_eps[0]]

                # Chuẩn đặt tên TMDB / Nova Video Player / P6-06 Cinema:
                def _clean_tmdb_title(raw_t):
                    s = re.sub(r"\[[^\]]*\]", "", str(raw_t or ""))
                    s = re.sub(r"\((?:thuyết minh|lồng tiếng|vietsub|fhd|hd|4k|1080p|720p|bản đẹp|full)[^)]*\)", "", s, flags=re.IGNORECASE)
                    s = re.sub(r'[\\/:*?"<>|]+', " - ", s)
                    s = re.sub(r"\s+", " ", s).strip(" -.")
                    return s

                orig_clean = _clean_tmdb_title(m_origin)
                vn_clean = _clean_tmdb_title(m_title)
                tmdb_base = orig_clean if (orig_clean and re.search(r"[A-Za-z]{2,}", orig_clean)) else vn_clean
                if not tmdb_base:
                    tmdb_base = slug
                folder_name = f"{tmdb_base} ({m_year})" if re.match(r"^\d{4}$", m_year) else tmdb_base
                dest_dir = str(download_dir or "/home/storage/data/media/movies").rstrip("/")
                movie_dir = f"{dest_dir}/{folder_name}"
                safe_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", slug)

                if not ssh_pw:
                    return {"error": "Thiếu mật khẩu SSH trong secrets.vault."}

                if len(selected_eps) == 1:
                    ep_item = selected_eps[0]
                    file_stem = f"{folder_name} - S01E{ep_item['ep_num']:02d}" if ep_cnt > 1 else folder_name
                    out_file = f"{movie_dir}/{file_stem}.mp4"
                    log_file = f"/tmp/vn_dl_{safe_slug}.log"
                    inner_sh = (
                        f"ffmpeg -nostdin -y -i {_shlex.quote(ep_item['m3u8'])} -c copy -bsf:a aac_adtstoasc {_shlex.quote(out_file)} "
                        f"> {_shlex.quote(log_file)} 2>&1 && chmod 666 {_shlex.quote(out_file)}"
                    )
                    remote_cmd = (
                        f"command -v ffmpeg >/dev/null 2>&1 || {{ echo 'NO_FFMPEG'; exit 12; }}; "
                        f"if pgrep -f {_shlex.quote(out_file)} >/dev/null 2>&1; then echo 'ALREADY_RUNNING'; exit 0; fi; "
                        f"mkdir -p {_shlex.quote(movie_dir)} && chmod 777 {_shlex.quote(movie_dir)} && "
                        f"setsid -f sh -c {_shlex.quote(inner_sh)} </dev/null >/dev/null 2>&1; "
                        f"sleep 0.3; pgrep -n -f {_shlex.quote(out_file)} || echo 'STARTED'"
                    )
                else:
                    # Tải tuần tự nhiều tập (1 tập/lần để nhẹ CPU Intel Atom N270, bỏ qua tập đã tải xong)
                    log_file = f"/tmp/vn_batch_{safe_slug}.log"
                    script_file = f"/tmp/vn_batch_{safe_slug}.sh"
                    out_file = f"{movie_dir}/{folder_name} - S01E{selected_eps[0]['ep_num']:02d}..S01E{selected_eps[-1]['ep_num']:02d}.mp4"
                    lines_sh = [
                        "#!/bin/sh",
                        f"mkdir -p {_shlex.quote(movie_dir)} && chmod 777 {_shlex.quote(movie_dir)}",
                        f"echo \"=== BAT DAU TAI {len(selected_eps)} TAP: {folder_name} ===\" > {_shlex.quote(log_file)}",
                    ]
                    for ep_item in selected_eps:
                        ep_out = f"{movie_dir}/{folder_name} - S01E{ep_item['ep_num']:02d}.mp4"
                        lines_sh.append(
                            f"if [ -s {_shlex.quote(ep_out)} ]; then "
                            f"echo \"SKIP S01E{ep_item['ep_num']:02d}\" >> {_shlex.quote(log_file)}; "
                            f"else "
                            f"echo \"DOWNLOADING S01E{ep_item['ep_num']:02d}...\" >> {_shlex.quote(log_file)}; "
                            f"ffmpeg -nostdin -y -i {_shlex.quote(ep_item['m3u8'])} -c copy -bsf:a aac_adtstoasc {_shlex.quote(ep_out)} >> {_shlex.quote(log_file)} 2>&1 && "
                            f"chmod 666 {_shlex.quote(ep_out)} && echo \"DONE S01E{ep_item['ep_num']:02d}\" >> {_shlex.quote(log_file)}; "
                            f"fi"
                        )
                    lines_sh.append(f"echo \"=== HOAN TAT TOAN BO {len(selected_eps)} TAP ===\" >> {_shlex.quote(log_file)}")
                    import base64 as _b64
                    b64_script = _b64.b64encode(("\n".join(lines_sh) + "\n").encode("utf-8")).decode("ascii")
                    remote_cmd = (
                        f"command -v ffmpeg >/dev/null 2>&1 || {{ echo 'NO_FFMPEG'; exit 12; }}; "
                        f"if pgrep -f {_shlex.quote(script_file)} >/dev/null 2>&1; then echo 'ALREADY_RUNNING'; exit 0; fi; "
                        f"echo {_shlex.quote(b64_script)} | base64 -d > {_shlex.quote(script_file)} && chmod +x {_shlex.quote(script_file)} && "
                        f"setsid -f sh {_shlex.quote(script_file)} </dev/null >/dev/null 2>&1; "
                        f"sleep 0.3; pgrep -n -f {_shlex.quote(script_file)} || echo 'STARTED_BATCH'"
                    )

                sp = subprocess.run(
                    [
                        "sshpass", "-p", ssh_pw, "ssh",
                        "-o", "StrictHostKeyChecking=no",
                        "-o", "UserKnownHostsFile=/dev/null",
                        "-o", "ConnectTimeout=5",
                        "-p", str(ssh_port),
                        f"{ssh_user}@{active_ip}",
                        remote_cmd
                    ],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15
                )
                if "NO_FFMPEG" in (sp.stdout or ""):
                    return {"error": "Máy chủ P6-06 chưa cài ffmpeg. Hãy chạy: server_manage(action='ssh', command='apt update && apt install -y ffmpeg')."}
                if sp.returncode != 0:
                    return {"error": f"Không kích hoạt được ffmpeg trên server (exit={sp.returncode}): {(sp.stderr or sp.stdout)[:200]}"}
                return {
                    "success": True,
                    "source": picked["source"],
                    "title": m_title,
                    "origin_name": m_origin,
                    "tmdb_folder": folder_name,
                    "year": m_year,
                    "audio_version": srv_label,
                    "available_versions": picked["available_versions"],
                    "episodes_total": ep_cnt,
                    "episodes_queued": len(selected_eps),
                    "is_series": ep_cnt > 1,
                    "target_file": out_file,
                    "log_file": log_file,
                    "server_pid": (sp.stdout or "").strip(),
                    "note": (
                        f"Đang tải tuần tự {len(selected_eps)}/{ep_cnt} tập phim bộ chuẩn TMDB/Nova (`{folder_name} - S01E01..`) trên P6-06!"
                        if len(selected_eps) > 1
                        else f"Đang tải nền trực tiếp từ {picked['source']} chuẩn tên TMDB/Nova Video Player (`{folder_name}`)!"
                    )
                }
        except Exception as ex:
            return {"error": f"Lỗi nguồn phim Việt: {ex}"}

    # --- YOUTUBE MOVIE DOWNLOAD (Trích luồng 1080p H.264+AAC bằng yt-dlp + node trên máy -> ffmpeg -c copy nền trên P6-06) ---
    if act == "yt_movie_download":
        import shlex as _shlex
        yt_url = str(url or "").strip()
        if not yt_url or not re.match(r"^https?://", yt_url, re.IGNORECASE):
            return {"error": "Thiếu đường dẫn YouTube hợp lệ trong tham số url."}
        yt_bin = shutil.which("yt-dlp")
        if not yt_bin:
            return {"error": "Thiếu công cụ yt-dlp trong $PREFIX/bin."}
        if not ssh_pw:
            return {"error": "Thiếu mật khẩu SSH trong secrets.vault."}
        max_h = 720 if "720" in str(quality or "") else 1080
        fmt = f"bv*[ext=mp4][vcodec^=avc1][height<={max_h}]+ba[ext=m4a]/bv*[height<={max_h}]+ba/b[height<={max_h}]/b"
        cmd_yt = [yt_bin, "--no-playlist", "--no-warnings"]
        if shutil.which("node"):
            cmd_yt += ["--js-runtimes", "node"]
        cmd_yt += ["-f", fmt, "--print", "%(title)s", "--print", "%(urls)s", yt_url]
        try:
            ry = subprocess.run(cmd_yt, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=65)
        except subprocess.TimeoutExpired:
            return {"error": "yt-dlp trích xuất link YouTube quá thời gian (65s)."}
        except Exception as ex:
            return {"error": f"Lỗi chạy yt-dlp: {ex}"}
        if ry.returncode != 0:
            return {"error": f"yt-dlp không lấy được luồng YouTube: {(ry.stderr or ry.stdout)[:300]}"}
        out_lines = [ln.strip() for ln in (ry.stdout or "").splitlines() if ln.strip()]
        if len(out_lines) < 2:
            return {"error": f"yt-dlp không trả về URL luồng hợp lệ: {(ry.stdout or '')[:200]}"}
        raw_title = out_lines[0]
        stream_urls = [ln for ln in out_lines[1:] if ln.startswith("http")]
        if not stream_urls:
            return {"error": "Không tìm thấy URL luồng video/audio từ yt-dlp."}

        # Làm sạch tên phim chuẩn TMDB / Nova Video Player & chống model truyền nhầm tên phim cũ từ tin nhắn trước!
        import unicodedata as _ud
        def _fold_ascii(s):
            return _ud.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()

        def _clean_yt_title(t):
            s = re.sub(r"\[[^\]]*\]", "", str(t or ""))
            s = re.sub(r"\((?:uslt|lt|tm|thuyết minh|lồng tiếng|vietsub|fhd|hd|4k|1080p|full)[^)]*\)", "", s, flags=re.IGNORECASE)
            s = re.split(r"[|｜•]", s)[0]
            s = re.sub(r"^(?:phim\s+lẻ\s+hay|phim\s+bộ\s+hay|phim\s+hay|phim\s+lẻ|phim\s+bộ)\s*[:\-–]\s*", "", s.strip(), flags=re.IGNORECASE)
            s = re.sub(r"\b(phim lẻ|phim bộ|phim hành động|phim võ thuật|phim hay nhất|phim chiếu rạp|thuyết minh|lồng tiếng|vietsub|full hd|fhd|1080p|4k|bản đẹp|full|uslt)\b", "", s, flags=re.IGNORECASE)
            s = re.sub(r'[\\/:*?"<>|]+', " - ", s)
            s = re.sub(r"\s+", " ", s).strip(" -.")
            return s

        yt_clean = _clean_yt_title(raw_title)
        q_clean = _clean_yt_title(query) if str(query or "").strip() else ""
        # Nếu AI truyền query nhưng lại là tên tiếng Việt hoàn toàn khác với tiêu đề YouTube (nhầm phim ở tin nhắn cũ) -> ưu tiên tiêu đề thật từ YouTube!
        if q_clean:
            q_toks = set(re.findall(r"[a-z0-9]{2,}", _fold_ascii(q_clean))) - {"2024", "2025", "2026", "1080p", "720p", "movie"}
            r_toks = set(re.findall(r"[a-z0-9]{2,}", _fold_ascii(raw_title)))
            has_overlap = bool(q_toks & r_toks)
            looks_vn_stale = bool(re.search(r"\b(lac|loi|hong|kong|phim|tap|thuyet|minh|long|tieng|hanh|dong|vo|thuat|gia|dinh)\b", _fold_ascii(q_clean))) and not has_overlap
            chosen_name = yt_clean if (looks_vn_stale and yt_clean) else q_clean
        else:
            chosen_name = yt_clean
        if not chosen_name:
            chosen_name = "YouTube Movie"
        ep_spec = str(episodes or "").strip()
        file_stem = f"{chosen_name} - {ep_spec.upper()}" if re.match(r"^s\d+e\d+$", ep_spec, re.IGNORECASE) else chosen_name
        dest_dir = str(download_dir or "/home/storage/data/media/movies").rstrip("/")
        movie_dir = f"{dest_dir}/{chosen_name}"
        out_file = f"{movie_dir}/{file_stem}.mp4"
        vid_id = re.sub(r"[^a-zA-Z0-9_-]", "_", yt_url.rstrip("/").split("/")[-1].split("?")[0])[:24] or "yt"
        log_file = f"/tmp/vn_dl_yt_{vid_id}.log"

        if len(stream_urls) >= 2:
            ff_inputs = f"-i {_shlex.quote(stream_urls[0])} -i {_shlex.quote(stream_urls[1])}"
        else:
            ff_inputs = f"-i {_shlex.quote(stream_urls[0])}"
        inner_sh = (
            f"ffmpeg -nostdin -y {ff_inputs} -c copy -movflags +faststart {_shlex.quote(out_file)} "
            f"> {_shlex.quote(log_file)} 2>&1 && chmod 666 {_shlex.quote(out_file)}"
        )
        remote_cmd = (
            f"command -v ffmpeg >/dev/null 2>&1 || {{ echo 'NO_FFMPEG'; exit 12; }}; "
            f"if pgrep -f {_shlex.quote(out_file)} >/dev/null 2>&1; then echo 'ALREADY_RUNNING'; exit 0; fi; "
            f"mkdir -p {_shlex.quote(movie_dir)} && chmod 777 {_shlex.quote(movie_dir)} && "
            f"setsid -f sh -c {_shlex.quote(inner_sh)} </dev/null >/dev/null 2>&1; "
            f"sleep 0.3; pgrep -n -f {_shlex.quote(out_file)} || echo 'STARTED_YT'"
        )
        sp = subprocess.run(
            ["sshpass", "-p", ssh_pw, "ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
             "-o", "ConnectTimeout=5", "-p", str(ssh_port), f"{ssh_user}@{active_ip}", remote_cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15
        )
        if "NO_FFMPEG" in (sp.stdout or ""):
            return {"error": "Máy chủ P6-06 chưa cài ffmpeg."}
        if sp.returncode != 0:
            return {"error": f"Không kích hoạt được ffmpeg tải YouTube trên server (exit={sp.returncode}): {(sp.stderr or sp.stdout)[:200]}"}
        return {
            "success": True,
            "source": "youtube",
            "raw_youtube_title": raw_title,
            "tmdb_folder": chosen_name,
            "quality": f"{max_h}p H.264+AAC",
            "streams_count": len(stream_urls),
            "target_file": out_file,
            "log_file": log_file,
            "server_pid": (sp.stdout or "").strip(),
            "note": f"Đang kéo trực tiếp phim YouTube ({max_h}p, -c copy nhẹ CPU) vào `{out_file}` trên P6-06! Xem tiến độ bằng `vn_movie_status`."
        }

    if act == "ssh":
        cmd_s = str(command or "").strip()
        if not cmd_s:
            return {"error": "Thiếu tham số command khi gọi server_manage(action='ssh')."}
        if not ssh_pw:
            return {"error": "Thiếu mật khẩu SSH trong secrets.vault."}
        if not shutil.which("ssh") or not shutil.which("sshpass"):
            return {"error": "Máy thiếu gói ssh hoặc sshpass (chạy: pkg install openssh sshpass)."}
        try:
            p = subprocess.run(
                [
                    "sshpass", "-p", ssh_pw, "ssh",
                    "-o", "StrictHostKeyChecking=no",
                    "-o", "UserKnownHostsFile=/dev/null",
                    "-o", "ConnectTimeout=5",
                    "-p", str(ssh_port),
                    f"{ssh_user}@{active_ip}",
                    cmd_s
                ],
                capture_output=True, text=True, timeout=25
            )
            return {
                "host": active_ip,
                "via": conn_via,
                "exit_code": p.returncode,
                "stdout": strip_ansi(p.stdout or "")[:8000],
                "stderr": strip_ansi(p.stderr or "")[:1500]
            }
        except subprocess.TimeoutExpired:
            return {"error": f"Lệnh SSH trên {active_ip} quá thời gian (25s)."}
        except Exception as ex:
            return {"error": f"Lỗi SSH tới {active_ip}: {ex}"}

    # Default: action == "status" -> kiểm tra song song TẤT CẢ dịch vụ trong secrets.vault!
    targets = [
        ("SSH", ssh_port, "core"),
        ("Samba SMB", 445, "core"),
        ("Nginx HTTP", 80, "core"),
        ("Home Assistant", 8123, "smart_home"),
        ("Mosquitto MQTT", 1883, "smart_home"),
    ]
    for svc_key, cfg in svcs.items():
        if isinstance(cfg, dict) and cfg.get("port"):
            grp = "movies_stack" if svc_key in ("radarr", "bazarr", "prowlarr", "transmission") else "services"
            targets.append((svc_key, int(cfg["port"]), grp))

    def _check_one(item):
        name, port, grp = item
        ok = False
        try:
            s = socket.create_connection((active_ip, port), timeout=1.5)
            s.close()
            ok = True
        except Exception:
            ok = False
        return {"name": name, "port": port, "group": grp, "status": "UP" if ok else "DOWN"}

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(_check_one, targets))

    up_list = [r for r in results if r["status"] == "UP"]
    down_list = [r for r in results if r["status"] == "DOWN"]

    # Thu thập thêm sức khỏe hệ thống chuyên sâu (Uptime, CPU°C, RAM, Ổ cứng, Docker, Dịch vụ lỗi, Tailscale) qua 1 lệnh SSH ~0.5s
    system_health = {}
    if ssh_pw and shutil.which("ssh") and shutil.which("sshpass"):
        probe_cmd = (
            "echo '@@UPTIME@@'; uptime; "
            "echo '@@TEMP@@'; cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null | awk '{printf \"%.1f°C \", $1/1000}'; echo ''; "
            "echo '@@MEM@@'; free -h | awk 'NR==2{print \"RAM: \"$3\"/\"$2\" (trống khả dụng \"$7\")\"} NR==3{print \"Swap: \"$3\"/\"$2}'; "
            "echo '@@DISK@@'; df -h -x tmpfs -x devtmpfs -x overlay 2>/dev/null | awk 'NR>1{print $1\" \"$3\"/\"$2\" (\"$5\", trống \"$4\") -> \"$6}'; "
            "echo '@@DOCKER@@'; docker ps -a --format '{{.Names}} | {{.Status}}' 2>/dev/null || true; "
            "echo '@@FAILED@@'; systemctl --failed --no-legend --no-pager 2>/dev/null | awk '{print $1\" (\"$3\"/\"$4\")\"}' || true; "
            "echo '@@TAILSCALE@@'; tailscale status 2>/dev/null | head -n 6 || true; "
            "echo '@@MQTT@@'; ss -tlpn 2>/dev/null | grep ':1883 ' || true"
        )
        try:
            sp = subprocess.run(
                [
                    "sshpass", "-p", ssh_pw, "ssh",
                    "-o", "StrictHostKeyChecking=no",
                    "-o", "UserKnownHostsFile=/dev/null",
                    "-o", "ConnectTimeout=4",
                    "-p", str(ssh_port),
                    f"{ssh_user}@{active_ip}",
                    probe_cmd
                ],
                capture_output=True, text=True, timeout=10
            )
            if sp.returncode == 0 and sp.stdout:
                sections = {}
                cur_sec = None
                for ln in sp.stdout.splitlines():
                    m_s = re.match(r"^@@([A-Z]+)@@$", ln.strip())
                    if m_s:
                        cur_sec = m_s.group(1)
                        sections[cur_sec] = []
                    elif cur_sec is not None and ln.strip():
                        sections[cur_sec].append(ln.strip())
                mqtt_lines = sections.get("MQTT") or []
                mqtt_local = any("127.0.0.1:1883" in x or "[::1]:1883" in x for x in mqtt_lines)
                if mqtt_local:
                    for r in results:
                        if r["port"] == 1883:
                            r["status"] = "UP (chỉ nội bộ 127.0.0.1)"
                    up_list = [r for r in results if r["status"].startswith("UP")]
                    down_list = [r for r in results if not r["status"].startswith("UP")]
                system_health = {
                    "uptime_load": " ".join(sections.get("UPTIME") or []),
                    "cpu_temp": " ".join(sections.get("TEMP") or []),
                    "memory": sections.get("MEM") or [],
                    "disk": sections.get("DISK") or [],
                    "docker_containers": sections.get("DOCKER") or [],
                    "failed_systemd_services": sections.get("FAILED") or [],
                    "tailscale": sections.get("TAILSCALE") or []
                }
        except Exception:
            pass

    out = {
        "hostname": srv.get("hostname", "Home Server"),
        "hardware": srv.get("hardware", ""),
        "active_ip": active_ip,
        "via": conn_via,
        "lan_ip": lan_ip,
        "tailscale_ip": ts_ip,
        "up_count": len(up_list),
        "down_count": len(down_list),
        "services": results,
        "infra_notes": svcs.get("infra", [])
    }
    if system_health:
        out["system_health"] = system_health
    return out



