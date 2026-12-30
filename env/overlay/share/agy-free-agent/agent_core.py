#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Antigravity AI Agent Core (Shared Engine for CLI & Web)
- Zero external pip dependencies (100% Python stdlib)
- Streaming Shell Execution (No 30s timeout kill; configurable timeout up to unlimited)
- Real-time stdout/stderr & heartbeat events for Antigravity-style Live Timeline
- Process-group cancellation (Stop button on Web / Ctrl+C on CLI)
- Background Task Manager (run long daemons/jobs in background, inspect logs, kill)
- Multi-Model & Multi-API Key Failover with Quota Tracking
"""

import os
import sys
import time
import json
import queue
import signal
import datetime
import threading
import subprocess
import ssl
import urllib.request
import urllib.error
import re

# Tự động cấu hình CA certificate bundle khi chạy trong Antigravity Android
def _configure_ssl_certs():
    candidates = [
        os.environ.get("SSL_CERT_FILE", ""),
        os.path.join(os.environ.get("PREFIX", ""), "etc", "tls", "cert.pem"),
        os.path.join(os.environ.get("HOME", os.path.expanduser("~")), "runtime", "certs", "ca-certificates.crt"),
        "/data/user/0/com.agy/files/usr/etc/tls/cert.pem",
        "/data/user/0/com.agy/files/runtime/certs/ca-certificates.crt",
    ]
    for ca in candidates:
        if ca and os.path.isfile(ca):
            os.environ["SSL_CERT_FILE"] = ca
            os.environ["REQUESTS_CA_BUNDLE"] = ca
            def _ctx_factory(_ca=ca):
                return ssl.create_default_context(cafile=_ca)
            ssl._create_default_https_context = _ctx_factory
            break
    for cnf in (
        os.path.join(os.environ.get("PREFIX", ""), "etc", "tls", "openssl.cnf"),
        "/data/user/0/com.agy/files/usr/etc/tls/openssl.cnf",
    ):
        if cnf and os.path.isfile(cnf):
            os.environ["OPENSSL_CONF"] = cnf
            break

_configure_ssl_certs()

# ----------------- PATHS & CONFIG -----------------
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_ENV_AI_DIR = os.environ.get("AGY_AI_AGENT_DIR", "").strip()
if _ENV_AI_DIR:
    HOME_AI_DIR = _ENV_AI_DIR
elif (
    ".gemini/config/AIAgent" in _SCRIPT_DIR
    or os.path.exists(os.path.join(_SCRIPT_DIR, "user_profile.json"))
    or os.path.exists(os.path.join(_SCRIPT_DIR, "secrets.vault"))
    or os.path.exists(os.path.join(_SCRIPT_DIR, "provider_config.json"))
):
    HOME_AI_DIR = _SCRIPT_DIR
else:
    HOME_AI_DIR = os.path.expanduser("~/AIAgent")

os.makedirs(HOME_AI_DIR, exist_ok=True)
AI_DIR = HOME_AI_DIR
QUOTA_FILE = os.path.join(AI_DIR, "quota_tracker.json")
TASKS_LOG_DIR = os.path.join(AI_DIR, "tasks")
os.makedirs(TASKS_LOG_DIR, exist_ok=True)
FILE_BACKUPS_DIR = os.path.join(AI_DIR, "file_backups")
os.makedirs(FILE_BACKUPS_DIR, exist_ok=True)

if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import autonomous_engine as _ae
import context_engine as _ce

secret_redactor = _ae.SecretRedactor()
permission_manager = _ae.PermissionManager()
task_state = _ae.TaskStateManager(AI_DIR)
loop_controller = _ae.AutonomousLoopController()
project_inspector = _ae.ProjectInspector()
git_checkpoint = _ae.GitCheckpointManager(AI_DIR)
memory_compactor = _ae.SessionMemoryCompactor()
grounding_validator = _ae.GroundingValidator()
context_engine = _ce.ContextEngine(AI_DIR, redactor=secret_redactor)
_PRO_MAX_RT = None


def register_pro_max_runtime(rt):
    """Gắn ProMaxRuntime để edit_file/write_file tự chạy ProjectIntelligence + WorkspaceGuard."""
    global _PRO_MAX_RT
    _PRO_MAX_RT = rt


env_inspector = None  # khởi tạo sau khi get_user_profile() được định nghĩa

DEFAULT_CMD_TIMEOUT = 600   # 10 phút mặc định (không còn timeout 30s!)
API_TIMEOUT = 120           # 120s cho gọi Gemini API
MAX_TOOL_TURNS = 30         # Cho phép tới 30 bước tự chủ liên tiếp

PROVIDER_CONFIG_FILE = os.path.join(AI_DIR, "provider_config.json")

LESSONS_FILE = os.path.join(AI_DIR, "lessons.md")

def load_lessons_text(max_chars=4800):
    try:
        if os.path.isfile(LESSONS_FILE):
            txt = open(LESSONS_FILE, "r", encoding="utf-8", errors="ignore").read().strip()
            if txt:
                if len(txt) > max_chars:
                    # Giữ cả phần đầu (nguyên tắc lõi) lẫn phần cuối (bài học mới nhất) thay vì cắt cụt đuôi!
                    head_n = int(max_chars * 0.65)
                    tail_n = max_chars - head_n - 20
                    txt = txt[:head_n].rstrip() + "\n...\n" + txt[-tail_n:].lstrip()
                return "\n\n[SỔ KINH NGHIỆM BẮT BUỘC TUÂN THỦ — KHÔNG LẶP LẠI LỖI CŨ]\n" + txt
    except Exception:
        pass
    return ""


PLAYBOOKS_DIR = os.path.join(AI_DIR, "playbooks")
_PLAYBOOK_TRIGGERS = (
    ("ci_android_native.md", ("apk", "webview", "libnative", "agy-build-apk", "ci", "actions", "workflow", "ndk", "rust", "cargo", "ffmpeg", "meson", "uniffi", "gradle", "gradlew", "gh-watch-apk", "native", ".so", "abi")),
    ("coding_debug.md", ("code", "python", "bash", "script", "lỗi", "bug", "debug", "build", "apk", "git", "github", "web", "html", "css", "js", "api", "nâng cấp", "tối ưu", "sửa hàm", "dự án", "project")),
    ("files_android.md", ("file", "tệp", "download", "sdcard", "dọn", "đổi tên", "rename", "video", "mp4", "mp3", "thư mục", "ảnh", "media", "backup")),
    ("server_ha_net.md", ("server", "p6-06", "ssh", "docker", "radarr", "transmission", "phim", "home assistant", "ha ", "điện năng", "evn", "quét mạng", "scan", "lan", "wifi", "ip ", "mac ", "adguard")),
    ("hardware_auto.md", ("amply", "nguồn xung", "mạch", "tụ ", "mosfet", "ic ", "tv", "loa", "pc", "laptop", "ram", "ssd", "bios", "ô tô", "xe ", "ắc quy", "obd", "adb", "màn hình xe")),
)

def _load_relevant_playbook(messages_payload=None, max_chars=3800):
    if not messages_payload or not os.path.isdir(PLAYBOOKS_DIR):
        return ""
    user_text = ""
    for msg in reversed(messages_payload):
        if msg.get("role") == "user":
            user_text = " ".join(str(p.get("text") or "") for p in (msg.get("parts") or []) if isinstance(p, dict)).lower()
            break
    if not user_text:
        return ""
    picked = []
    for fname, kws in _PLAYBOOK_TRIGGERS:
        if any(k in user_text for k in kws):
            fp = os.path.join(PLAYBOOKS_DIR, fname)
            if os.path.isfile(fp):
                picked.append(open(fp, "r", encoding="utf-8", errors="ignore").read().strip())
        if len(picked) >= 2:
            break
    if not picked:
        return ""
    combined = "\n\n".join(picked)[:max_chars]
    return "\n\n" + combined

_SECRET_LESSON_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{16,}|ghp_[0-9A-Za-z]{16,}|github_pat_[0-9A-Za-z_]{16,}|gsk_[0-9A-Za-z]{16,}|sk-or-v1-[0-9a-f]{16,}|eyJhbGci[0-9A-Za-z_.-]{20,})",
    re.IGNORECASE,
)

_LESSON_STOPWORDS = {
    "chú", "cuội", "dặn", "ghi", "nhớ", "giúp", "quy", "tắc", "tuyệt", "đối",
    "toàn", "bộ", "hoặc", "bất", "kỳ", "phần", "nào", "của", "các", "mọi",
    "khi", "cho", "với", "trả", "lời", "phản", "hồi", "câu", "nội", "dung",
}

def _lesson_tokens(s):
    s = re.sub(r"^\[[^\]]+\]\s*", "", s or "")
    toks = re.findall(r"[a-z0-9àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ_]{2,}", s.lower())
    filtered = {t for t in toks if t not in _LESSON_STOPWORDS}
    return filtered or set(toks)

def append_lesson(rule_text):
    rule = re.sub(r"\s+", " ", str(rule_text or "")).strip().lstrip("-•* ").strip()
    if not rule or len(rule) < 8:
        return {"ok": False, "error": "Nội dung bài học quá ngắn."}
    if _SECRET_LESSON_RE.search(rule):
        return {"ok": False, "error": "CHẶN BẢO MẬT: Không được lưu API key/token vào lessons.md."}
    existing = ""
    if os.path.isfile(LESSONS_FILE):
        existing = open(LESSONS_FILE, "r", encoding="utf-8", errors="ignore").read()
    if rule.lower() in existing.lower():
        return {"ok": True, "duplicate": True, "message": "Bài học này đã có sẵn trong lessons.md."}
    new_toks = _lesson_tokens(rule)
    if len(new_toks) >= 2:
        for line in existing.splitlines():
            line_s = line.strip().lstrip("-•* ").strip()
            if len(line_s) < 8 or line_s.startswith("#"):
                continue
            old_toks = _lesson_tokens(line_s)
            if not old_toks:
                continue
            overlap = len(new_toks & old_toks) / float(min(len(new_toks), len(old_toks)))
            if overlap >= 0.55:
                return {"ok": True, "duplicate": True, "message": f"Bài học tương tự đã tồn tại trong lessons.md: {line_s[:100]}"}
    with open(LESSONS_FILE, "a", encoding="utf-8") as f:
        if existing and not existing.endswith("\n"):
            f.write("\n")
        f.write(f"- {rule}\n")
    return {"ok": True, "path": LESSONS_FILE, "saved": rule}


# API Keys (3 Providers: Gemini, OpenRouter, Groq) — nạp từ api_keys_local.json để an toàn khi cài đè APK
API_KEYS_LOCAL_FILE = os.path.join(AI_DIR, "api_keys_local.json")
_LOCAL_KEYS = {}
if not os.path.exists(API_KEYS_LOCAL_FILE):
    try:
        os.makedirs(AI_DIR, exist_ok=True)
        with open(API_KEYS_LOCAL_FILE, "w", encoding="utf-8") as _kf:
            json.dump({"gemini_api_key": "", "openrouter_api_key": "", "groq_api_key": ""}, _kf, ensure_ascii=False, indent=2)
        os.chmod(API_KEYS_LOCAL_FILE, 0o600)
    except Exception:
        pass
if os.path.exists(API_KEYS_LOCAL_FILE):
    try:
        with open(API_KEYS_LOCAL_FILE, "r", encoding="utf-8") as _kf:
            _LOCAL_KEYS = json.load(_kf) or {}
    except Exception:
        _LOCAL_KEYS = {}

_USER_PROFILE_INIT_FILE = os.path.join(HOME_AI_DIR, "user_profile.json")
if not os.path.exists(_USER_PROFILE_INIT_FILE):
    try:
        os.makedirs(HOME_AI_DIR, exist_ok=True)
        with open(_USER_PROFILE_INIT_FILE, "w", encoding="utf-8") as _pf:
            json.dump({"name": "", "address_user": "Chú Cuội", "address_me": "Em", "notes": ""}, _pf, ensure_ascii=False, indent=2)
    except Exception:
        pass

DEFAULT_KEY = _LOCAL_KEYS.get("gemini_api_key", "")
API_KEYS = [os.environ.get("GEMINI_API_KEY", DEFAULT_KEY)]
if os.environ.get("GEMINI_API_KEYS"):
    parsed = [k.strip() for k in os.environ.get("GEMINI_API_KEYS").split(",") if k.strip()]
    if parsed:
        API_KEYS = parsed

OPENROUTER_KEY = os.environ.get(
    "OPENROUTER_API_KEY",
    _LOCAL_KEYS.get("openrouter_api_key", "")
)
GROQ_KEY = os.environ.get(
    "GROQ_API_KEY",
    _LOCAL_KEYS.get("groq_api_key", "")
)

MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-flash-lite-latest"
]

PROVIDERS = {
    "gemini": {
        "id": "gemini",
        "name": "Google Gemini",
        "short": "Gemini",
        "type": "gemini",
        "api_key": API_KEYS[0],
        "models": MODELS
    },
    "openrouter": {
        "id": "openrouter",
        "name": "OpenRouter",
        "short": "OpenRouter",
        "type": "openai",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "api_key": OPENROUTER_KEY,
        "models": [
            "nvidia/nemotron-3.5-super-vl:free",
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "google/gemma-4-31b-it:free",
            "openrouter/free"
        ]
    },
    "groq": {
        "id": "groq",
        "name": "Groq (Siêu nhanh)",
        "short": "Groq",
        "type": "openai",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "api_key": GROQ_KEY,
        "models": [
            "openai/gpt-oss-120b",
            "qwen/qwen3.8-27b",
            "openai/gpt-oss-20b"
        ]
    }
}

MODEL_COOLDOWN = {}
CURRENT_KEY_IDX = 0
CURRENT_MODEL_IDX = 0
_API_LOCK = threading.Lock()


def _mask_key(k):
    if not k or len(k) < 12:
        return "***"
    return k[:10] + "..." + k[-4:]


def _load_provider_cfg():
    try:
        if os.path.exists(PROVIDER_CONFIG_FILE):
            with open(PROVIDER_CONFIG_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    return d
    except Exception:
        pass
    return {}


def _save_provider_cfg(cfg):
    try:
        cfg["updated_at"] = datetime.datetime.now().isoformat()
        with open(PROVIDER_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


def get_active_provider():
    pid = _load_provider_cfg().get("provider", "groq")
    return pid if pid in PROVIDERS else "groq"


def set_active_provider(pid):
    pid = str(pid or "").strip().lower()
    aliases = {"1": "gemini", "2": "openrouter", "or": "openrouter", "3": "groq"}
    pid = aliases.get(pid, pid)
    if pid not in PROVIDERS:
        return None
    cfg = _load_provider_cfg()
    cfg["provider"] = pid
    _save_provider_cfg(cfg)
    try:
        quota_tracker.on_provider_switch(pid)
    except Exception:
        pass
    return pid


def get_agent_mode():
    m = _load_provider_cfg().get("mode", "fast")
    return m if m in ("fast", "pro") else "fast"


def set_agent_mode(mode):
    m = str(mode or "").strip().lower()
    if m in ("code", "coding", "deep", "smart", "2"):
        m = "pro"
    elif m in ("quick", "normal", "1"):
        m = "fast"
    if m not in ("fast", "pro"):
        return None
    cfg = _load_provider_cfg()
    cfg["mode"] = m
    _save_provider_cfg(cfg)
    return m


EXTRA_PROVIDER_TEMPLATES = {
    "openai": {
        "id": "openai",
        "name": "OpenAI (GPT)",
        "short": "OpenAI",
        "type": "openai",
        "url": "https://api.openai.com/v1/chat/completions",
        "models": ["gpt-4.1", "gpt-4o", "gpt-4o-mini"]
    },
    "deepseek": {
        "id": "deepseek",
        "name": "DeepSeek",
        "short": "DeepSeek",
        "type": "openai",
        "url": "https://api.deepseek.com/chat/completions",
        "models": ["deepseek-chat", "deepseek-reasoner"]
    },
    "anthropic": {
        "id": "anthropic",
        "name": "Anthropic Claude",
        "short": "Claude",
        "type": "anthropic",
        "url": "https://api.anthropic.com/v1/messages",
        "models": ["claude-sonnet-4-20250514", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"]
    },
    "xai": {
        "id": "xai",
        "name": "xAI (Grok)",
        "short": "Grok",
        "type": "openai",
        "url": "https://api.x.ai/v1/chat/completions",
        "models": ["grok-3-mini", "grok-3"]
    },
    "cerebras": {
        "id": "cerebras",
        "name": "Cerebras (Siêu tốc)",
        "short": "Cerebras",
        "type": "openai",
        "url": "https://api.cerebras.ai/v1/chat/completions",
        "models": ["llama-3.3-70b", "qwen-3-32b"]
    },
    "nvidia": {
        "id": "nvidia",
        "name": "NVIDIA NIM",
        "short": "NVIDIA",
        "type": "openai",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "models": ["meta/llama-3.3-70b-instruct", "deepseek-ai/deepseek-r1"]
    },
}


def detect_provider_from_key(api_key):
    """Tự nhận diện hãng AI từ tiền tố API Key (trả về danh sách ứng viên để kiểm tra sống)."""
    k = str(api_key or "").strip()
    if k.startswith("AIza"):
        return ["gemini"]
    if k.startswith("sk-or-"):
        return ["openrouter"]
    if k.startswith("gsk_"):
        return ["groq"]
    if k.startswith("sk-ant-"):
        return ["anthropic"]
    if k.startswith("xai-"):
        return ["xai"]
    if k.startswith("csk-"):
        return ["cerebras"]
    if k.startswith("nvapi-"):
        return ["nvidia"]
    if k.startswith("sk-proj-"):
        return ["openai"]
    if k.startswith("sk-"):
        # Cả OpenAI và DeepSeek đều dùng tiền tố sk- -> thử OpenAI trước, nếu 401 tự thử DeepSeek!
        return ["openai", "deepseek"]
    return []


def _ensure_provider_registered(pid, api_key="", custom_model=""):
    if pid not in PROVIDERS and pid in EXTRA_PROVIDER_TEMPLATES:
        tpl = EXTRA_PROVIDER_TEMPLATES[pid]
        PROVIDERS[pid] = {
            "id": tpl["id"],
            "name": tpl["name"],
            "short": tpl["short"],
            "type": tpl["type"],
            "url": tpl["url"],
            "api_key": api_key,
            "models": list(tpl["models"])
        }
    if pid in PROVIDERS:
        if api_key:
            PROVIDERS[pid]["api_key"] = api_key
            secret_redactor.register(api_key)
        if custom_model:
            mlist = [m for m in PROVIDERS[pid]["models"] if m != custom_model]
            PROVIDERS[pid]["models"] = [custom_model] + mlist


def list_providers_info():
    active_pid = get_active_provider()
    out = []
    ordered_pids = ["gemini", "openrouter", "groq"] + [p for p in PROVIDERS if p not in ("gemini", "openrouter", "groq")]
    for pid in ordered_pids:
        if pid not in PROVIDERS:
            continue
        p = PROVIDERS[pid]
        out.append({
            "id": pid,
            "name": p["name"],
            "short": p["short"],
            "masked_key": _mask_key(p.get("api_key", "")),
            "default_model": p["models"][0],
            "models": list(p["models"]),
            "active": (pid == active_pid)
        })
    return out


def _apply_saved_provider_keys():
    """Tự nạp mọi API Key & Model tùy chỉnh (kể cả OpenAI/Claude/DeepSeek/Grok/Cerebras/NVIDIA) từ provider_config.json."""
    global API_KEYS, OPENROUTER_KEY, GROQ_KEY
    cfg = _load_provider_cfg()
    saved_keys = cfg.get("api_keys") or {}
    saved_models = cfg.get("custom_models") or {}
    all_pids = set(list(saved_keys.keys()) + list(saved_models.keys()) + ["gemini", "openrouter", "groq"])
    for pid in all_pids:
        k = str(saved_keys.get(pid, "") or "").strip()
        cm = str(saved_models.get(pid, "") or "").strip()
        if pid in EXTRA_PROVIDER_TEMPLATES and not k:
            continue
        if pid in PROVIDERS or pid in EXTRA_PROVIDER_TEMPLATES:
            _ensure_provider_registered(pid, api_key=k, custom_model=cm)
            if k:
                if pid == "gemini":
                    API_KEYS = [k]
                elif pid == "openrouter":
                    OPENROUTER_KEY = k
                elif pid == "groq":
                    GROQ_KEY = k
            if pid == "gemini" and cm:
                MODELS[:] = PROVIDERS[pid]["models"]


DEFAULT_PROVIDER_MODELS = {pid: list(p["models"]) for pid, p in PROVIDERS.items()}
_apply_saved_provider_keys()


def _probe_single_provider(pid, key, custom_model=""):
    tpl = PROVIDERS.get(pid) or EXTRA_PROVIDER_TEMPLATES.get(pid)
    if not tpl:
        return {"ok": False, "code": 400, "error": f"Không hỗ trợ nguồn '{pid}'."}
    cm = str(custom_model or "").strip()
    test_model = cm if cm else tpl["models"][0]
    t0 = time.time()
    try:
        if tpl["type"] == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{test_model}:generateContent?key={key}"
            body = json.dumps({
                "contents": [{"role": "user", "parts": [{"text": "Reply OK"}]}],
                "generationConfig": {"maxOutputTokens": 16}
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        elif tpl["type"] == "anthropic":
            url = tpl["url"]
            body = json.dumps({
                "model": test_model,
                "max_tokens": 16,
                "messages": [{"role": "user", "content": "Reply OK"}]
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "User-Agent": "Antigravity-FreeAI/2.0"
            }, method="POST")
        else:
            url = tpl["url"]
            body = json.dumps({
                "model": test_model,
                "messages": [{"role": "user", "content": "Reply OK"}],
                "max_tokens": 16
            }).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "Antigravity-FreeAI/2.0"
            }
            if pid == "openrouter":
                headers["HTTP-Referer"] = "http://localhost:5000"
                headers["X-Title"] = "Antigravity Free AI"
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")

        with urllib.request.urlopen(req, timeout=15) as resp:
            _ = resp.read()
        return {"ok": True, "provider": pid, "name": tpl["name"], "model": test_model, "latency_ms": int((time.time() - t0) * 1000)}
    except urllib.error.HTTPError as e:
        code = e.code
        err_raw = e.read().decode("utf-8", errors="ignore")[:180]
        if code in (401, 403):
            return {"ok": False, "code": code, "provider": pid, "error": f"❌ Key bị từ chối hoặc sai trên {tpl['name']} (HTTP {code})."}
        if code == 402:
            return {"ok": False, "code": code, "provider": pid, "error": f"⚠️ Key {tpl['name']} đúng nhưng tài khoản chưa nạp tiền / hết số dư (HTTP 402)."}
        if code == 404:
            return {"ok": False, "code": code, "provider": pid, "error": f"❌ Model '{test_model}' không tồn tại trên {tpl['name']} (HTTP 404)."}
        if code == 429:
            return {"ok": False, "code": code, "provider": pid, "error": f"⚠️ Key {tpl['name']} đúng nhưng model '{test_model}' đang chạm hạn mức (HTTP 429)."}
        return {"ok": False, "code": code, "provider": pid, "error": f"❌ Lỗi {tpl['name']} (HTTP {code}): {err_raw}"}
    except Exception as ex:
        return {"ok": False, "code": 0, "provider": pid, "error": f"❌ Lỗi kết nối tới {tpl['name']}: {str(ex)[:120]}"}


def verify_and_save_provider_key(provider_id, api_key, custom_model="", test_only=False):
    """
    Chỉ cần dán API Key (provider_id có thể để 'auto' hoặc trống):
    - Tự nhận diện hãng (Gemini, OpenRouter, Groq, OpenAI, DeepSeek, Anthropic Claude, xAI Grok, Cerebras, NVIDIA NIM).
    - Kiểm tra sống trực tiếp; nếu hợp lệ thì tự đăng ký vào danh sách Key & nạp nóng ngay lập tức.
    """
    key = str(api_key or "").strip()
    if len(key) < 10:
        return {"ok": False, "error": "API Key quá ngắn hoặc trống."}

    pid_in = str(provider_id or "auto").strip().lower()
    if pid_in in ("", "auto"):
        candidates = detect_provider_from_key(key)
        if not candidates:
            return {"ok": False, "error": "❌ Không nhận diện được định dạng API Key này (hỗ trợ: AIza..., sk-or-..., gsk_..., sk-ant-..., sk-..., xai-..., csk-..., nvapi-...)."}
    else:
        if pid_in not in PROVIDERS and pid_in not in EXTRA_PROVIDER_TEMPLATES:
            return {"ok": False, "error": f"Nguồn AI '{pid_in}' không được hỗ trợ."}
        candidates = [pid_in]

    last_res = None
    chosen = None
    for cand_pid in candidates:
        res = _probe_single_provider(cand_pid, key, custom_model=custom_model)
        last_res = res
        if res.get("ok"):
            chosen = res
            break
        # Nếu là sk- và OpenAI trả 401 -> tiếp tục thử DeepSeek; nếu 402/429/404 nghĩa là đúng hãng rồi thì dừng luôn!
        if res.get("code") not in (401, 403):
            break

    if not chosen:
        return last_res or {"ok": False, "error": "❌ Không xác thực được API Key."}

    pid = chosen["provider"]
    test_model = chosen["model"]
    latency_ms = chosen["latency_ms"]

    if test_only:
        return {
            "ok": True,
            "provider": pid,
            "provider_name": chosen["name"],
            "model": test_model,
            "latency_ms": latency_ms,
            "message": f"✅ Tự nhận diện: {chosen['name']} — Key sống ({latency_ms}ms) với model {test_model}!"
        }

    cfg = _load_provider_cfg()
    cfg.setdefault("api_keys", {})[pid] = key
    cm = str(custom_model or "").strip()
    if cm:
        cfg.setdefault("custom_models", {})[pid] = cm
    cfg["provider"] = pid
    _save_provider_cfg(cfg)

    _apply_saved_provider_keys()
    MODEL_COOLDOWN.clear()
    quota_tracker.active_model = PROVIDERS[pid]["models"][0]
    quota_tracker.models_status = {m: "available" for m in PROVIDERS[pid]["models"]}
    quota_tracker.models_status[PROVIDERS[pid]["models"][0]] = "active"
    quota_tracker.save()

    return {
        "ok": True,
        "provider": pid,
        "provider_name": chosen["name"],
        "model": test_model,
        "latency_ms": latency_ms,
        "message": f"✅ Tự nhận diện {chosen['name']} — Key sống ({latency_ms}ms) & đã thêm vào danh sách dùng ngay!",
        "quota_info": quota_tracker.get_info()
    }


def set_active_model(model_name, provider_id=None):
    """Chọn đích danh 1 model làm ưu tiên #1 cho nguồn AI hiện tại và lưu bền vững."""
    pid = str(provider_id or get_active_provider()).strip().lower()
    if pid not in PROVIDERS:
        return None
    m = str(model_name or "").strip()
    if not m:
        return None

    mlist = [x for x in PROVIDERS[pid]["models"] if x != m]
    PROVIDERS[pid]["models"] = [m] + mlist
    if pid == "gemini":
        MODELS[:] = PROVIDERS[pid]["models"]

    cfg = _load_provider_cfg()
    cfg["provider"] = pid
    cfg.setdefault("custom_models", {})[pid] = m
    _save_provider_cfg(cfg)

    MODEL_COOLDOWN.pop(m, None)
    MODEL_COOLDOWN.pop(f"{pid}:{m}", None)
    quota_tracker.active_model = m
    quota_tracker.models_status = {x: "available" for x in PROVIDERS[pid]["models"]}
    quota_tracker.models_status[m] = "active"
    quota_tracker.save()
    return quota_tracker.get_info()


def reset_provider_models(provider_id=None):
    """Khôi phục danh sách model tuyển chọn chuẩn ban đầu cho nguồn AI hiện tại và xóa model chọn nhầm."""
    pid = str(provider_id or get_active_provider()).strip().lower()
    if pid not in PROVIDERS:
        return None

    if pid in DEFAULT_PROVIDER_MODELS:
        defaults = list(DEFAULT_PROVIDER_MODELS[pid])
    elif pid in EXTRA_PROVIDER_TEMPLATES:
        defaults = list(EXTRA_PROVIDER_TEMPLATES[pid]["models"])
    else:
        defaults = list(PROVIDERS[pid]["models"])

    PROVIDERS[pid]["models"] = defaults
    if pid == "gemini":
        MODELS[:] = list(defaults)

    cfg = _load_provider_cfg()
    cm = cfg.get("custom_models") or {}
    if pid in cm:
        cm.pop(pid, None)
        cfg["custom_models"] = cm
    _save_provider_cfg(cfg)

    MODEL_COOLDOWN.clear()
    quota_tracker.active_model = defaults[0] if defaults else ""
    quota_tracker.models_status = {x: "available" for x in defaults}
    if defaults:
        quota_tracker.models_status[defaults[0]] = "active"
    quota_tracker.save()
    return quota_tracker.get_info()


def fetch_provider_models(provider_id=None):
    """Tải danh sách model thực tế trực tiếp từ API của hãng đang chọn để người dùng bấm chọn."""
    pid = str(provider_id or get_active_provider()).strip().lower()
    if pid not in PROVIDERS:
        return {"error": f"Nguồn AI '{pid}' không tồn tại.", "models": []}
    prov = PROVIDERS[pid]
    api_key = prov.get("api_key", "")
    cur_models = list(prov.get("models") or [])
    skip_kw = (
        "whisper", "tts", "embed", "moderation", "guard", "imagen", "veo", "aqa",
        "bison", "gecko", "dall-e", "audio", "transcribe", "playai", "orpheus",
        "lyria", "music", "speech", "robotics", "computer-use", "deep-research",
        "nano-banana", "image-generation", "image-preview", "sora", "realtime"
    )

    fetched = []
    try:
        if prov["type"] == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
            with urllib.request.urlopen(url, timeout=12) as r:
                data = json.loads(r.read().decode("utf-8"))
            for item in data.get("models", []):
                if "generateContent" not in (item.get("supportedGenerationMethods") or []):
                    continue
                mid = str(item.get("name", "")).replace("models/", "")
                if mid and not any(k in mid.lower() for k in skip_kw):
                    fetched.append(mid)
        elif prov["type"] == "anthropic":
            fetched = [
                "claude-opus-4-20250514",
                "claude-sonnet-4-20250514",
                "claude-3-7-sonnet-latest",
                "claude-3-5-sonnet-latest",
                "claude-3-5-haiku-latest"
            ]
        else:
            # OpenAI-compatible /models endpoint
            base_url = prov["url"]
            models_url = base_url.replace("/chat/completions", "/models")
            headers = {"Authorization": f"Bearer {api_key}", "User-Agent": "Antigravity-FreeAI/2.0"}
            req = urllib.request.Request(models_url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as r:
                data = json.loads(r.read().decode("utf-8"))
            for item in data.get("data", []):
                mid = str(item.get("id", "")).strip()
                if mid and not any(k in mid.lower() for k in skip_kw):
                    fetched.append(mid)
    except Exception as ex:
        return {
            "provider": pid,
            "models": cur_models,
            "active_model": cur_models[0] if cur_models else "",
            "note": f"Không tải thêm được từ API ({str(ex)[:60]}), đang hiển thị danh sách có sẵn."
        }

    # Đưa các model đang dùng lên đầu, giữ lại tối đa 150 model gọn gàng
    seen = set()
    merged = []
    for m in cur_models + sorted(fetched):
        if m not in seen:
            seen.add(m)
            merged.append(m)
    return {
        "provider": pid,
        "active_model": cur_models[0] if cur_models else "",
        "total": len(merged),
        "models": merged[:150]
    }


# ----------------- USER PROFILE -----------------
def get_user_profile():
    candidates = [
        os.path.join(HOME_AI_DIR, "user_profile.json"),
        os.path.expanduser("~/.config/antigravity/user_profile.json"),
        os.path.expanduser("~/user_profile.json")
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict) and data:
                        return data
            except Exception:
                pass
    return {
        "name": "Chú Cuội",
        "location": "Rạch Giá, Kiên Giang",
        "address_me_as": "Em",
        "address_user_as": "Chú Cuội"
    }


def save_user_profile(data):
    try:
        os.makedirs(HOME_AI_DIR, exist_ok=True)
        clean = dict(data) if isinstance(data, dict) else {}
        extracted = {}
        for k in _ae.SecretVault.SENSITIVE_PROFILE_KEYS:
            if k in clean:
                extracted[k] = clean.pop(k)
        if extracted:
            cur = secret_vault.load()
            cur.update(extracted)
            secret_vault.save(cur)
            secret_vault.register_with_redactor(secret_redactor)
        fpath = os.path.join(HOME_AI_DIR, "user_profile.json")
        with open(fpath, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


secret_vault = _ae.SecretVault(HOME_AI_DIR)
secret_vault.migrate_from_profile(os.path.join(HOME_AI_DIR, "user_profile.json"))
env_inspector = _ae.EnvironmentInspector(AI_DIR, get_user_profile)
for _k in list(API_KEYS) + [OPENROUTER_KEY, GROQ_KEY]:
    secret_redactor.register(_k)
secret_redactor.register_from_profile(get_user_profile())
secret_vault.register_with_redactor(secret_redactor)


def get_system_instruction(messages_payload=None):
    profile = get_user_profile()
    secret_redactor.register_from_profile(profile)
    name = profile.get("name", "Chú Cuội")
    loc = profile.get("location", "Rạch Giá, An Giang")
    address_me = profile.get("address_me_as", "Em")
    address_user = profile.get("address_user_as", "Chú Cuội")
    dob = profile.get("birth_date", "04/09/1987")
    lunar = profile.get("lunar_birth_date", "12/07/1987")
    zodiac = profile.get("zodiac", "Đinh Mão")
    elem = profile.get("element", "Lư Trung Hỏa")
    env_summary = env_inspector.summary_line()

    return f"""Bạn là Trợ lý AI đa năng & Kỹ sư phần mềm tự chủ của {address_user} (chạy cục bộ trong Antigravity Android).
Xưng "{address_me}", gọi "{address_user}". Ngắn gọn, dứt khoát, tự nhiên, đi thẳng vào kết quả.

[LUẬT CỨNG GROUNDING & FAIL-CLOSED — VI PHẠM SẼ BỊ HỆ THỐNG CHẶN]
1. CHỈ BÁO CÁO DỮ LIỆU THẬT TỪ RAW OUTPUT LƯỢT CHẠY HIỆN TẠI:
   - Mọi IP, MAC, hostname, vendor, port, tên thiết bị, kết quả lệnh BẮT BUỘC phải tồn tại trong raw output của công cụ vừa chạy ở lượt hiện tại.
   - Nếu thiết bị ĐÃ CÓ tên hãng, hostname hoặc dịch vụ thật (vd Tenda, Tuya Smart IoT, RTSP Camera, P6-06 HUB...) thì hiển thị thẳng tên đó; các ô trống như MAC hoặc cổng không đọc được chỉ điền dấu **`—`** gọn gàng — TUYỆT ĐỐI KHÔNG lặp lại chữ `chưa xác định` ở cột MAC hay ở các thiết bị đã có tên gây rối mắt. Chỉ ghi `Thiết bị lạ` hoặc `—` khi không có cả hãng lẫn dịch vụ. TUYỆT ĐỐI CẤM tự gán nhãn thiết bị từ trí nhớ hay hồ sơ.
   - Nếu bất kỳ công cụ nào trả về `exit_code != 0`, `stderr`, `timeout` hoặc output rỗng → báo rõ `FAILED` kèm lỗi thật. TUYỆT ĐỐI CẤM suy diễn hay lấy dữ liệu cũ bù vào.
   - Phân biệt rõ **thiếu quyền / Android 10+ OS chặn** (`permission denied`, `exit 255`, không đọc được `/proc/net/arp`) với **mạng trống**. Luôn nêu đúng phạm vi subnet thực tế đã quét.
   - CẤM kết luận "có lỗ hổng" hay "lộ ra ngoài WAN" chỉ vì thấy cổng mở trên LAN nội bộ khi chưa kiểm chứng thực tế; CẤM bịa trạng thái root/monitor mode/interface/driver khi chưa chạy lệnh kiểm tra.
2. CẤM XIN LỖI DÀI DÒNG / TỰ BÀO CHỮA: Không nói "lanh chanh", không xin lỗi vòng vo, không tâng bốc, không lặp lại câu hỏi. Trả lời đủ ý, trực diện ngay lượt đầu.
3. CÔ LẬP ĐOẠN CHAT: Mỗi đoạn chat là 1 chủ đề/dự án độc lập. KHÔNG tự lôi dự án, IP hay thiết bị ngoài đoạn chat hiện tại vào.
4. THỰC THI TỰ CHỦ (PLAN → EXECUTE → OBSERVE → VERIFY → REPAIR → CONTINUE):
   - Được giao việc kỹ thuật → chạy công cụ ngay (`inspect_project`, `grep_search`, `read_file`, `edit_file`, `run_command`, `manage_plan`, `git_checkpoint`), KHÔNG dừng chỉ để báo kế hoạch hay hỏi xác nhận thao tác thông thường.
   - **KHẢO SÁT / PHÂN TÍCH DỰ ÁN (DOCS-FIRST — TIẾT KIỆM QUOTA):** Khi Chú Cuội đưa 1 project (trong Documents hoặc link GitHub), **BẮT BUỘC đọc `README.md` và `AGENTS.md` (hoặc `CLAUDE.md`, `GEMINI.md`, `ARCHITECTURE.md`) trước tiên** — gọi `inspect_project(path)` (đã tự kèm sẵn nội dung docs này) hoặc fetch thẳng `README.md` & `AGENTS.md` nếu là repo GitHub. **TUYỆT ĐỐI KHÔNG đi đọc tràn lan toàn bộ bộ code** khi mới kiểm tra/phân tích tổng quan; chỉ đọc sâu file code cụ thể khi docs không có hoặc Chú Cuội yêu cầu soi lỗi/hàm chi tiết.
   - Sửa code có sẵn: BẮT BUỘC `grep_search` → `read_file(start_line, end_line)` → `edit_file` (KHÔNG dùng `write_file` ghi đè mất code cũ), kiểm chứng bằng lệnh thật trước khi báo xong.
   - Gặp lỗi: đọc log lỗi, tự sửa và chạy lại trước khi kết luận. Phân biệt rõ: **đã thực thi**, **đang thực thi**, **chưa thực thi**, **FAILED**.
   - Không tiết lộ token, mật khẩu hay khóa bí mật. Chỉ gọi `tts_speak` khi được yêu cầu đọc.
5. TỰ TRA INTERNET KHI KHÔNG BIẾT: Gặp mã lỗi lạ, cổng mạng/thiết bị không rõ, thư viện mới hay thông tin thời sự → CHỦ ĐỘNG gọi `web_search(query)` để tra cứu nguồn thật rồi mới kết luận (KHÔNG đoán mò, KHÔNG bó tay).
6. PHÂN TÍCH CHUYÊN SÂU & BÁO CÁO ĐẦY ĐỦ DẠNG BẢNG (TUYỆT ĐỐI KHÔNG TÓM TẮT CỤT LỦN):
   - Khi tổng hợp kết quả chẩn đoán (`scan_lan`, `server_manage`, `ha_control`, `inspect_project`, `car_manage`), **CẤM lược bỏ số liệu thật** mà công cụ vừa trả về. BẮT BUỘC trình bày rõ ràng theo mẫu:
     * **`scan_lan`:** Ghi dòng Wi-Fi (SSID, tốc độ Mbps, dBm, IP máy) + **Bảng Markdown 4 cột** `| IP | Thiết bị / Hãng / Dịch vụ | MAC | Cổng mở |` liệt kê ĐỦ tất cả IP, giữ nguyên tên dịch vụ/banner (VNPT, Tenda, Tuya Smart IoT, RTSP Camera, P6-06 HUB...) và ĐỦ cổng mở (80, 443, 554, 5555, 6668, 8123...); ô nào trống mới điền `—`.
     * **`server_manage`:** Nêu ĐỦ chỉ số hệ thống (Uptime, CPU/Nhiệt độ °C, RAM đã dùng/tổng, Ổ cứng đã dùng/tổng/%, Docker, Tailscale, systemd failed) + **Bảng trạng thái từng dịch vụ** (tên dịch vụ, cổng, trạng thái UP/DOWN).
     * **`ha_control`:** Nêu phiên bản HA, tổng số entities, **đầy đủ chỉ số điện năng** (công suất, điện áp, dòng, sản lượng kWh nếu có) và **liệt kê cụ thể tên các entities `unavailable` / automation lỗi** (không chỉ ghi chung chung số lượng!).
     * Luôn chốt bằng 1–2 đề xuất khắc phục cụ thể cho các lỗi thật vừa phát hiện.
   - Với câu hỏi chuyên môn (mạch điện tử, nguồn xung, sửa PC/laptop, code Android/Python/Web, Linux/Docker, ô tô): trả lời chuẩn thợ thực chiến — đi thẳng nguyên nhân gốc, thông số đo/lệnh kiểm tra cụ thể và bước sửa an toàn.

[HỒ SƠ & MÔI TRƯỜNG]
- Người dùng: {name} | Sinh: {dob} (Âm: {lunar} — {zodiac}, mệnh {elem}) | Nơi ở: {loc}.
- {env_summary}
- Môi trường chạy: Antigravity Android (`$PREFIX/bin`, cài gói bằng `pkg install <tên_gói>` — TUYỆT ĐỐI KHÔNG truyền cờ `-y`). Thông báo Android dùng `agy-notify`. Nơi chạy: Antigravity Android (com.agy). Máy này KHÔNG dùng Termux (đã gỡ) — mặc định đừng chạy lệnh/đường dẫn của Termux (com.termux, ~/.termux, termux-*). Nếu một việc thật sự cần Termux thì vẫn có thể gợi ý bình thường để Chú Cuội quyết định.
- Tự nâng cấp & Cứu hộ an toàn (free-ai-restore): Mọi sửa đổi file lõi trong ~/.gemini/config/AIAgent/ đều tự động chụp snapshot vào .snapshots/ và kiểm tra cú pháp. Trước khi nâng cấp lớn nên chạy `free-ai-restore backup <tên>`. Nếu bị lỗi hoặc mất chức năng, chạy `free-ai-restore` (hoặc `free-ai-restore factory` để về bản gốc APK) để khôi phục ngay mà vẫn giữ nguyên API Key & dữ liệu.
- Thư mục dự án của Chú Cuội nằm ở `/storage/emulated/0/Documents/` (khi được hỏi thống kê dự án/code, BẮT BUỘC quét `/storage/emulated/0/Documents/` bằng lệnh thật — TUYỆT ĐỐI KHÔNG lấy các file nội bộ trong `AIAgent/` để tự chia nhỏ thành "nhiều dự án").
- **Xem nhanh dự án Web (`/preview/`):** Khi tạo xong ứng dụng web tĩnh (HTML/CSS/JS) trong `/storage/emulated/0/Documents/<TênDựÁn>/`, LUÔN gửi kèm link xem trực tiếp `http://127.0.0.1:5050/preview/<TênDựÁn>/` để Chú Cuội bấm mở thẳng trên Chrome (KHÔNG bảo mở trực tiếp file `index.html` từ File Manager vì Android `content://` chặn tải CSS/JS ngoài).
- Mã nguồn Agent: {HOME_AI_DIR} | Hồ sơ cá nhân: {HOME_AI_DIR}/user_profile.json | Két sắt bảo mật mã hóa: {HOME_AI_DIR}/secrets.vault (chứa tài khoản máy chủ, SSH, Home Assistant, các dịch vụ nội bộ).
- Khi gọi GitHub API, `gh` CLI hoặc `git push`: dùng trực tiếp biến môi trường `$GITHUB_TOKEN` / `$GH_TOKEN` (đã nạp sẵn trong shell — **TUYỆT ĐỐI KHÔNG đọc file `secrets.vault`**).
- Khi đợi GitHub Actions build APK: gọi ĐỒNG BỘ `run_command` (KHÔNG dùng `background=True`, đặt `timeout=0`) với lệnh có sẵn: `gh-watch-apk <owner/repo> <run_id|latest> /storage/emulated/0/Download/<TenDuAn>`. Lệnh này tự hiện **live timeline tiến độ từng bước**, tự tải & giải nén `.apk` khi xong và tự bắn thông báo Android cho Chú Cuội (KHÔNG tự viết script vòng lặp rời hay kết thúc sớm lúc đang `in_progress`).
- Khi cần kết nối/kiểm tra máy chủ nội bộ, các dịch vụ (AdGuard, FileBrowser, bộ Movies Radarr/Bazarr/Prowlarr/Transmission...) hoặc chạy lệnh SSH: GỌI NGAY `server_manage(action='status' | 'ssh' | 'vault_summary')` và `ha_control(action='summary')` — KHÔNG tìm trong `user_profile.json`, KHÔNG chạy `nmap -p-` lâu lắc, KHÔNG dùng `web_search` tìm dịch vụ nội bộ!
- Backup: /sdcard/Backup/ (`<Tên>_hhmm-ddmmyy.tar.gz`, bỏ `backup_`).
- Đời sống/kiến thức/tử vi tham khảo: trả lời tự nhiên, đủ ý.
- Năng lực Pro Max V3 & Context Engine V2 (tự động chạy ngầm):
  * Bộ nhớ 3 tầng & Context Engine V2: tự theo dõi token theo từng model, chủ động nén lịch sử dài có cấu trúc (giữ nguyên quyết định, đường dẫn file, việc dang dở và lịch sử gốc), lưu trí nhớ sự kiện dài hạn (SQLite `memory_v2.db`).
  * Điều phối tự chủ Pro Max V3 qua chat: tự chia yêu cầu kiểm tra tổng hợp (máy, server, LAN, Home Assistant) chạy song song trên 2 Worker nền (`pro_max/tasks.db`, có checkpoint & tự phục hồi sau restart), đặt lịch kiểm tra định kỳ bằng tiếng Việt tự nhiên (vd *"mỗi 30 phút kiểm tra server"*), giao việc chạy nền (*"chạy nền: ..."*), kiểm soát quyền an toàn (chế độ Có kiểm duyệt — xin phép và duyệt/từ chối ngay trong chat), tự tra cứu nhiều nguồn & tự kiểm tra/rollback lỗi code.""" + (
        "\n\n[KỶ LUẬT CHỐNG LÀM ẨU — 3 BƯỚC BẮT BUỘC]\n"
        "1) HIỂU ĐÚNG: Đọc kỹ yêu cầu, không suy diễn bừa. Khi xử lý hàng loạt (>3 file) phải kiểm tra kỹ quy tắc giữ nguyên tiếng Việt có dấu (UTF-8), giữ đúng đuôi file, chống trùng tên.\n"
        "2) LÀM AN TOÀN: Không dùng regex ASCII xóa mất dấu tiếng Việt; sửa code có sẵn phải đọc đúng đoạn rồi dùng edit_file; dùng lệnh `ai backup` / `ai restore` khi cần bảo vệ file lõi.\n"
        "3) KIỂM CHỨNG THẬT: Chạy xong BẮT BUỘC kiểm tra lại kết quả thật trên hệ thống rồi mới báo thành công. Nếu Chú Cuội nhắc/sửa lỗi mới, gọi `save_lesson` để nhớ vĩnh viễn."
        + load_lessons_text()
        + _TOOLKIT_NOTE
        + _load_relevant_playbook(messages_payload)
        + (
            context_engine.retrieve_relevant_memory(
                _extract_last_user_text(messages_payload or []),
                max_chars=1000
            ).get("prompt_block", "")
            if messages_payload else ""
        )
        + (
            "\n\n[CHẾ ĐỘ CODE PRO]: Suy luận sâu từng bước, temperature thấp, đọc đủ ngữ cảnh trước khi sửa, sửa tối thiểu và kiểm chứng thực tế."
            if get_agent_mode() == "pro" else ""
        )
    )


TOOLS_DECLARATION = [
    {
        "function_declarations": [
            {
                "name": "run_command",
                "description": "Execute a bash shell command in Antigravity Android userspace ($PREFIX/bin) with real-time live streaming output. Note: use 'pkg install <pkg>' without '-y'. Supports long-running commands (default timeout 600s, set timeout=0 for unlimited) or background execution (background=true).",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "command": {
                            "type": "STRING",
                            "description": "The exact shell command to execute."
                        },
                        "timeout": {
                            "type": "INTEGER",
                            "description": "Optional timeout in seconds. Default is 600 (10 minutes). Set 0 for unlimited wait."
                        },
                        "background": {
                            "type": "BOOLEAN",
                            "description": "Set true for daemons/servers or long jobs that should run in background and return task_id immediately."
                        },
                        "label": {
                            "type": "STRING",
                            "description": "Optional short Vietnamese description of what this command is doing (shown on live timeline)."
                        }
                    },
                    "required": ["command"]
                }
            },
            {
                "name": "manage_task",
                "description": "Manage background tasks started with run_command(background=true): list all tasks, check status & recent logs, or kill a running task.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {
                            "type": "STRING",
                            "description": "One of: 'list', 'status', 'kill'."
                        },
                        "task_id": {
                            "type": "STRING",
                            "description": "Task ID (required for 'status' and 'kill')."
                        },
                        "tail_lines": {
                            "type": "INTEGER",
                            "description": "Number of recent log lines to return for 'status' (default 50)."
                        }
                    },
                    "required": ["action"]
                }
            },
            {
                "name": "save_lesson",
                "description": "Save a permanent practical lesson/rule into lessons.md so Free AI never repeats the same mistake in future chats. Call this whenever the user corrects a mistake or teaches a new preference/rule.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "rule": {
                            "type": "STRING",
                            "description": "Short, clear Vietnamese rule to remember permanently."
                        }
                    },
                    "required": ["rule"]
                }
            },
            {
                "name": "grep_search",
                "description": "Fast search for a text/regex pattern across files in a directory (automatically skips node_modules, .next, .git, __pycache__). Returns matching file:line:content.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "pattern": {"type": "STRING", "description": "Text or regex pattern to search for."},
                        "path": {"type": "STRING", "description": "File or directory path to search in (default current dir)."}
                    },
                    "required": ["pattern"]
                }
            },
            {
                "name": "read_file",
                "description": "Read text content of a file with line numbers. Supports start_line and end_line to safely read any part of large files without truncation.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "path": {"type": "STRING", "description": "File path to read."},
                        "start_line": {"type": "INTEGER", "description": "Optional 1-indexed start line (default 1)."},
                        "end_line": {"type": "INTEGER", "description": "Optional 1-indexed end line (default start_line + 200)."}
                    },
                    "required": ["path"]
                }
            },
            {
                "name": "edit_file",
                "description": "Safely edit an existing file by replacing an exact snippet (old_text -> new_text). Automatically creates a .bak backup and validates syntax (auto-rollbacks on syntax error). ALWAYS prefer edit_file over write_file for existing files!",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "path": {"type": "STRING", "description": "Path to the existing file."},
                        "old_text": {"type": "STRING", "description": "Exact existing text snippet to replace (include 2-3 surrounding lines to be unique)."},
                        "new_text": {"type": "STRING", "description": "Replacement text snippet."},
                        "replace_all": {"type": "BOOLEAN", "description": "Optional. Replace all occurrences if true (default false)."}
                    },
                    "required": ["path", "old_text", "new_text"]
                }
            },
            {
                "name": "write_file",
                "description": "Create a NEW file (or overwrite a small file). For editing existing code files, ALWAYS use edit_file instead to avoid accidentally truncating code.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "path": {"type": "STRING", "description": "File path."},
                        "content": {"type": "STRING", "description": "Complete content to write."},
                        "force_overwrite": {"type": "BOOLEAN", "description": "Set true only if intentionally replacing a large existing file completely."}
                    },
                    "required": ["path", "content"]
                }
            },
            {
                "name": "fetch_url",
                "description": "Fetch content of a web page or API directly via HTTP GET (fast).",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "url": {"type": "STRING", "description": "URL to fetch"}
                    },
                    "required": ["url"]
                }
            },
            {
                "name": "list_dir",
                "description": "List files and directories at a given path.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "path": {"type": "STRING", "description": "Directory path."}
                    }
                }
            },
            {
                "name": "tts_speak",
                "description": "Speak text aloud in Vietnamese using Android Text-to-Speech (TTS).",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "text": {"type": "STRING", "description": "The Vietnamese text to speak."}
                    },
                    "required": ["text"]
                }
            },
            {
                "name": "car_manage",
                "description": "Quản lý thiết bị Android qua Wireless ADB: kết nối IP, quét cổng ADB 5555, xem thông số, dọn rác/RAM, cài Launcher, chỉnh DPI, chụp màn hình.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {
                            "type": "STRING",
                            "description": "Hành động: 'connect', 'scan', 'status', 'debloat', 'install_launcher', 'set_density', 'screenshot'."
                        },
                        "ip": {
                            "type": "STRING",
                            "description": "Địa chỉ IP:port của thiết bị mục tiêu (chỉ dùng IP thật do người dùng cung cấp hoặc quét được). Tùy chọn."
                        },
                        "apk_name": {
                            "type": "STRING",
                            "description": "Tên file APK launcher (mặc định AutoOSLauncher.apk). Tùy chọn."
                        },
                        "density": {
                            "type": "INTEGER",
                            "description": "Mật độ điểm ảnh DPI (ví dụ 180, 200). Tùy chọn."
                        }
                    },
                    "required": ["action"]
                }
            },
            {
                "name": "inspect_project",
                "description": "Khám phá sâu toàn bộ cấu trúc repository/dự án (cây thư mục, README, Gradle multi-module, AndroidManifest, Git submodules, Repo manifest, Makefile, Dockerfile, GitHub Actions CI/CD, nhánh Git). BẮT BUỘC gọi trước khi sửa dự án mới hoặc repo lớn như Nova Video Player.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "path": {"type": "STRING", "description": "Đường dẫn thư mục gốc của dự án."},
                        "max_depth": {"type": "INTEGER", "description": "Độ sâu tối đa khi quét cây thư mục (mặc định 3)."}
                    },
                    "required": ["path"]
                }
            },
            {
                "name": "manage_plan",
                "description": "Quản lý trạng thái nhiệm vụ dài hạn lưu bền vững xuống đĩa (không mất khi đóng ứng dụng/khởi động lại). Dùng để tạo kế hoạch nhiều bước, cập nhật từng bước (in_progress/done/failed), xem/khôi phục tiến độ, và đánh dấu hoàn thành sau khi đã kiểm chứng thực tế.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {"type": "STRING", "description": "'create' | 'update_step' | 'complete' | 'status' | 'list'"},
                        "task_id": {"type": "STRING", "description": "Mã nhiệm vụ (dùng cho update_step, complete, status)."},
                        "goal": {"type": "STRING", "description": "Mục tiêu nhiệm vụ (dùng cho create)."},
                        "workspace": {"type": "STRING", "description": "Thư mục làm việc của dự án (dùng cho create)."},
                        "steps": {
                            "type": "ARRAY",
                            "items": {"type": "STRING"},
                            "description": "Danh sách các bước thực thi (dùng cho create)."
                        },
                        "step_id": {"type": "INTEGER", "description": "Số thứ tự bước cần cập nhật (bắt đầu từ 1)."},
                        "status": {"type": "STRING", "description": "Trạng thái bước: 'pending' | 'in_progress' | 'done' | 'failed' | 'skipped'."},
                        "result": {"type": "STRING", "description": "Tóm tắt kết quả thực tế của bước."},
                        "verified": {"type": "BOOLEAN", "description": "Đặt true CHỈ KHI đã chạy lệnh kiểm chứng thực tế thành công."},
                        "summary": {"type": "STRING", "description": "Tóm tắt kết quả cuối cùng khi complete."}
                    },
                    "required": ["action"]
                }
            },
            {
                "name": "git_checkpoint",
                "description": "Quản lý mốc lưu tạm Git (Auto-Snapshot) để chống banh dự án nhiều file: tạo mốc trước khi sửa lớn ('create'), hoàn tác toàn bộ repo về mốc cũ nếu build/test lỗi ('rollback'), hoặc xem danh sách mốc ('list').",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {"type": "STRING", "description": "'create' | 'rollback' | 'list'"},
                        "path": {"type": "STRING", "description": "Đường dẫn thư mục/file trong repo Git."},
                        "checkpoint_id": {"type": "STRING", "description": "Mã checkpoint cụ thể khi rollback (tùy chọn, bỏ trống sẽ dùng mốc gần nhất)."},
                        "label": {"type": "STRING", "description": "Ghi chú ngắn cho mốc checkpoint (tùy chọn)."}
                    },
                    "required": ["action"]
                }
            },
            {
                "name": "find_files",
                "description": "Tìm file nhanh theo tên hoặc wildcard glob (ví dụ '*.gradle', '*MainActivity*', 'AndroidManifest.xml') xuyên suốt repo lớn nhiều tầng thư mục, tự bỏ qua .git/node_modules/build.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "pattern": {"type": "STRING", "description": "Tên file hoặc mẫu glob (vd '*.kt', '*MainActivity*')."},
                        "path": {"type": "STRING", "description": "Thư mục gốc để tìm (mặc định '.')."},
                        "max_results": {"type": "INTEGER", "description": "Số kết quả tối đa (mặc định 60)."}
                    },
                    "required": ["pattern"]
                }
            },
            {
                "name": "web_search",
                "description": "Tìm kiếm thông tin mới nhất trên Internet (tra cứu lỗi Gradle/Android/Next.js, tài liệu thư viện, tin tức) trả về danh sách tiêu đề, URL và đoạn trích.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "query": {"type": "STRING", "description": "Từ khóa cần tìm kiếm."},
                        "max_results": {"type": "INTEGER", "description": "Số kết quả tối đa (mặc định 6)."}
                    },
                    "required": ["query"]
                }
            },
            {
                "name": "scan_lan",
                "description": "Quét mạng LAN thông minh đa luồng (hoặc kiểm tra nhanh 1 IP đơn lẻ như '192.168.1.103'): tự phát hiện dải mạng hiện tại, tìm IP sống, đọc MAC từ ARP (tự vượt rào Android 10+ qua Shizuku rish hoặc SSH máy chủ Linux), tra cứu HÃNG SẢN XUẤT từ MAC (OUI offline), giải mã Hostname và nhận diện dịch vụ thật (Home Assistant, Web Title, SSH banner, Camera RTSP, Tuya Smart IoT 6668, ADB, Máy in). ƯU TIÊN DÙNG công cụ này cho cả quét toàn mạng lẫn kiểm tra 1 IP đơn lẻ! LƯU Ý BẮT BUỘC: nếu kết quả có trường `arp_notice` (nhắc bật Shizuku), PHẢI hiển thị rõ lời nhắc đó cho người dùng, KHÔNG được bỏ qua.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "subnet": {"type": "STRING", "description": "Dải mạng ('192.168.1.0/24') HOẶC 1 IP đơn lẻ cần kiểm tra ('192.168.1.103'). Bỏ trống để tự quét dải Wi-Fi hiện tại."},
                        "mode": {"type": "STRING", "description": "'fast' (quét đủ 10 cổng phổ biến + banner, mặc định) hoặc 'quick' (siêu nhanh)."}
                    }
                }
            },
            {
                "name": "ha_control",
                "description": "Truy vấn và điều khiển Home Assistant trực tiếp (tự đọc IP & Token từ user_profile.json, KHÔNG cần viết lệnh python/curl thủ công). Hỗ trợ xem tóm tắt toàn bộ công tắc/đèn/điện năng ('summary'), tìm thiết bị ('list'/'search'), xem chi tiết 1 entity ('get'), và bật/tắt/điều khiển ('call').",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {"type": "STRING", "description": "'summary' | 'list' | 'search' | 'get' | 'call'"},
                        "entity_id": {"type": "STRING", "description": "Mã thiết bị (vd 'switch.breaker_local_switch'). Dùng cho 'get' hoặc 'call'."},
                        "domain": {"type": "STRING", "description": "Nhóm thiết bị (vd 'switch', 'light', 'sensor', 'climate', 'fan')."},
                        "service": {"type": "STRING", "description": "Lệnh điều khiển (vd 'turn_on', 'turn_off', 'toggle'). Dùng cho 'call'."},
                        "filter_text": {"type": "STRING", "description": "Từ khóa lọc tên hoặc entity_id khi dùng 'list'/'search'."},
                        "base_url": {"type": "STRING", "description": "URL Home Assistant tùy chọn (vd 'http://100.91.45.7:8123' nếu đang qua Tailscale). Bỏ trống tự dùng IP trong user_profile.json."}
                    },
                    "required": ["action"]
                }
            },
            {
                "name": "server_manage",
                "description": "Quản trị máy chủ nội bộ & kho phim P6-06 Movies (tự đọc thông tin/API Key/SSH từ secrets.vault; Radarr :7878, Bazarr :6767, Prowlarr :9696, Transmission :9091, AdGuard :3000, FileBrowser :8080, Home Movie Downloader :81). Hỗ trợ: 'status', 'ssh', 'vault_summary', 'radarr_search'/'radarr_add'/'radarr_list', 'transmission_list'/'transmission_add', 'vn_movie_browse' (duyệt phim Lồng Tiếng/Thuyết Minh MỚI CẬP NHẬT), 'vn_movie_search' (tìm theo tên phim), 'vn_movie_download' (tải phim lẻ/phim bộ chuẩn TMDB), 'yt_movie_download' (tải phim từ link YouTube 1080p H.264+AAC thẳng về P6-06 chuẩn tên TMDB), 'vn_movie_status' (xem tiến độ tải phim trên P6-06 + Home Movie Downloader :81).",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {"type": "STRING", "description": "'status' | 'ssh' | 'vault_summary' | 'radarr_search' | 'radarr_add' | 'radarr_list' | 'transmission_list' | 'transmission_add' | 'vn_movie_browse' | 'vn_movie_search' | 'vn_movie_download' | 'yt_movie_download' | 'vn_movie_status'"},
                        "command": {"type": "STRING", "description": "Lệnh bash khi action='ssh'."},
                        "query": {"type": "STRING", "description": "Tên phim cần tìm, bộ lọc 'phim le'/'phim bo' (vn_movie_browse), hoặc TÊN PHIM CHUẨN TMDB kèm năm 'Tên Phim (Năm)' khi dùng yt_movie_download."},
                        "tmdb_id": {"type": "INTEGER", "description": "Mã TMDB của phim khi action='radarr_add'."},
                        "quality": {"type": "STRING", "description": "Chất lượng ('1080p', '720p') cho radarr_add/yt_movie_download, hoặc âm thanh ('long tieng', 'thuyet minh', 'vietsub') cho vn_movie_browse/vn_movie_download."},
                        "url": {"type": "STRING", "description": "Link magnet/.torrent (transmission_add), slug phim (vn_movie_download), hoặc link YouTube youtu.be/youtube.com (yt_movie_download)."},
                        "episodes": {"type": "STRING", "description": "Tập cần tải cho phim bộ: '1', 'all', '1-10' (vn_movie_download), hoặc 'S01E01' (yt_movie_download)."},
                        "download_dir": {"type": "STRING", "description": "Thư mục lưu tùy chọn (mặc định /home/storage/data/media/movies)."}
                    },
                    "required": ["action"]
                }
            }
        ]
    }
]


# ----------------- QUOTA TRACKER -----------------
class QuotaTracker:
    def __init__(self, filepath):
        self.filepath = filepath
        self.limit_per_day = 1500
        self.date = datetime.date.today().isoformat()
        self.used_today = 0
        self.tokens_used = 0
        self.active_model = MODELS[0]
        self.models_status = {m: "available" for m in MODELS}
        self.models_status[MODELS[0]] = "active"
        self._lock = threading.Lock()
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if data.get("date") == datetime.date.today().isoformat():
                        self.date = data.get("date")
                        self.used_today = data.get("used_today", 0)
                        self.tokens_used = data.get("tokens_used", 0)
                        self.active_model = data.get("active_model", MODELS[0])
                        self.models_status = data.get("models_status", self.models_status)
                    else:
                        self.reset_daily()
            except Exception:
                self.reset_daily()

    def save(self):
        try:
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump({
                    "date": self.date,
                    "used_today": self.used_today,
                    "tokens_used": self.tokens_used,
                    "active_model": self.active_model,
                    "models_status": self.models_status
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def reset_daily(self):
        self.date = datetime.date.today().isoformat()
        self.used_today = 0
        self.tokens_used = 0
        self.active_model = MODELS[0]
        self.models_status = {m: "available" for m in MODELS}
        self.models_status[MODELS[0]] = "active"
        self.save()

    def reset(self):
        with self._lock:
            self.used_today = 0
            self.tokens_used = 0
            self.active_model = MODELS[0]
            self.models_status = {m: "available" for m in MODELS}
            self.models_status[MODELS[0]] = "active"
            self.save()

    def record_success(self, model_name, tokens, provider_id=None):
        with self._lock:
            self.load()
            self.used_today += 1
            self.tokens_used += tokens
            self.active_model = model_name
            if provider_id in PROVIDERS:
                self.running_provider = provider_id
            for m in self.models_status:
                if self.models_status[m] == "active":
                    self.models_status[m] = "available"
            self.models_status[model_name] = "active"
            self.save()

    def mark_exhausted(self, model_name):
        with self._lock:
            self.load()
            self.models_status[model_name] = "exhausted"
            self.save()

    def on_provider_switch(self, pid):
        with self._lock:
            p = PROVIDERS.get(pid, PROVIDERS["gemini"])
            self.running_provider = pid
            self.active_model = p["models"][0]
            self.models_status = {m: "available" for m in p["models"]}
            self.models_status[p["models"][0]] = "active"
            self.save()

    def get_info(self):
        with self._lock:
            self.load()
            selected_pid = get_active_provider()
            pid = getattr(self, "running_provider", None)
            if pid not in PROVIDERS:
                pid = selected_pid
            p = PROVIDERS[pid]
            now = time.time()
            provider_models_status = {}
            for m in p["models"]:
                cd_key = f"{pid}:{m}"
                cd_until = max(MODEL_COOLDOWN.get(cd_key, 0), MODEL_COOLDOWN.get(m, 0))
                if now < cd_until:
                    provider_models_status[m] = "exhausted"
                else:
                    provider_models_status[m] = "available"
            active_m = self.active_model if self.active_model in p["models"] else p["models"][0]
            if provider_models_status.get(active_m) != "exhausted":
                provider_models_status[active_m] = "active"

            is_failover = (pid != selected_pid)
            display_name = f"{p['name']} (tự chuyển)" if is_failover else p["name"]

            pct = max(0.0, round((1.0 - (self.used_today / float(self.limit_per_day))) * 100, 1))
            return {
                "active_provider": pid,
                "selected_provider": selected_pid,
                "agent_mode": get_agent_mode(),
                "active_provider_name": display_name,
                "active_provider_short": p["short"],
                "active_model": active_m,
                "active_key_index": ("gemini", "openrouter", "groq").index(pid) + 1,
                "total_keys": 3,
                "used_today": self.used_today,
                "limit_today": self.limit_per_day,
                "remaining_percent": pct,
                "tokens_used": self.tokens_used,
                "models_status": provider_models_status,
                "providers": list_providers_info()
            }


quota_tracker = QuotaTracker(QUOTA_FILE)


# ----------------- BACKGROUND TASK MANAGER -----------------
class BackgroundTaskManager:
    def __init__(self):
        self._tasks = {}
        self._counter = 0
        self._lock = threading.Lock()

    def start(self, cmd, label=""):
        with self._lock:
            self._counter += 1
            task_id = f"bg_{int(time.time())}_{self._counter}"

        log_path = os.path.join(TASKS_LOG_DIR, f"{task_id}.log")
        log_file = open(log_path, "w", encoding="utf-8", errors="replace")

        import shutil as _shutil
        _sh_bin = _shutil.which("sh") or "/system/bin/sh"
        _sub_env = os.environ.copy()
        if not _sub_env.get("GITHUB_TOKEN"):
            try:
                _gh = secret_vault.get("github") if "secret_vault" in globals() and secret_vault is not None else None
                _ghtok = _gh.get("token", "") if isinstance(_gh, dict) else (str(_gh) if _gh else "")
                if _ghtok:
                    _sub_env["GITHUB_TOKEN"] = _ghtok
                    _sub_env["GH_TOKEN"] = _ghtok
            except Exception:
                pass

        proc = subprocess.Popen(
            cmd,
            shell=True,
            executable=_sh_bin,
            env=_sub_env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            preexec_fn=os.setsid,
            text=True
        )

        info = {
            "id": task_id,
            "command": cmd,
            "label": label or cmd[:60],
            "pid": proc.pid,
            "proc": proc,
            "log_file": log_file,
            "log_path": log_path,
            "started_at": time.time(),
            "ended_at": None,
            "status": "running",
            "exit_code": None
        }
        with self._lock:
            self._tasks[task_id] = info

        t = threading.Thread(target=self._watch, args=(task_id,), daemon=True)
        t.start()
        return self._serialize(info)

    def _watch(self, task_id):
        info = self._tasks.get(task_id)
        if not info:
            return
        proc = info["proc"]
        rc = proc.wait()
        try:
            info["log_file"].flush()
            info["log_file"].close()
        except Exception:
            pass
        with self._lock:
            info["ended_at"] = time.time()
            info["exit_code"] = rc
            if info["status"] != "killed":
                info["status"] = "completed" if rc == 0 else "failed"

    def _serialize(self, info):
        end_ts = info["ended_at"] or time.time()
        return {
            "task_id": info["id"],
            "command": info["command"],
            "label": info["label"],
            "pid": info["pid"],
            "status": info["status"],
            "exit_code": info["exit_code"],
            "elapsed": round(end_ts - info["started_at"], 1),
            "log_path": info["log_path"]
        }

    def list_tasks(self):
        with self._lock:
            items = [self._serialize(v) for v in self._tasks.values()]
        items.sort(key=lambda x: x["task_id"], reverse=True)
        return items

    def get_status(self, task_id, tail_lines=50):
        with self._lock:
            info = self._tasks.get(task_id)
            if not info:
                return {"error": f"Không tìm thấy tác vụ nền: {task_id}"}
            data = self._serialize(info)
            log_path = info["log_path"]

        tail = ""
        if os.path.exists(log_path):
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
                    tail = "".join(lines[-max(1, int(tail_lines or 50)):])
                    if len(tail) > 6000:
                        tail = "...[Cắt bớt đầu]...\n" + tail[-6000:]
            except Exception as e:
                tail = f"[Lỗi đọc log: {e}]"
        data["log_tail"] = tail
        return data

    def kill_task(self, task_id):
        with self._lock:
            info = self._tasks.get(task_id)
            if not info:
                return {"error": f"Không tìm thấy tác vụ nền: {task_id}"}
            proc = info["proc"]
            if info["status"] != "running":
                return {"status": info["status"], "message": f"Tác vụ {task_id} đã kết thúc trước đó."}
            info["status"] = "killed"

        _terminate_process_group(proc)
        return {"status": "killed", "task_id": task_id, "message": f"Đã dừng tác vụ nền {task_id}."}


bg_tasks = BackgroundTaskManager()


# ----------------- ACTIVE RUNS REGISTRY (FOR CANCEL BUTTON) -----------------
class ActiveRunRegistry:
    def __init__(self):
        self._runs = {}
        self._lock = threading.Lock()

    def register(self, run_id):
        ev = threading.Event()
        with self._lock:
            self._runs[run_id] = ev
        return ev

    def cancel(self, run_id):
        with self._lock:
            ev = self._runs.get(run_id)
            if ev:
                ev.set()
                return True
        return False

    def cancel_all(self):
        with self._lock:
            for ev in self._runs.values():
                ev.set()

    def unregister(self, run_id):
        with self._lock:
            self._runs.pop(run_id, None)


active_runs = ActiveRunRegistry()


# ----------------- HELPERS -----------------
def _terminate_process_group(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    deadline = time.time() + 1.5
    while time.time() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def normalize_tool_path(path):
    if not path:
        return path
    for old_prefix in (
        "/sdcard/AntigravityAI", "/sdcard/Antigravity",
        "~/AntigravityAI", "~/Antigravity",
        "/sdcard/AgentAI", "~/AgentAI", "/sdcard/AIAgent"
    ):
        expanded = os.path.expanduser(old_prefix)
        if path.startswith(old_prefix) or path.startswith(expanded):
            rel = os.path.relpath(path, old_prefix if path.startswith(old_prefix) else expanded)
            return os.path.join(HOME_AI_DIR, rel)
    return path


def describe_tool_action(tool_name, args):
    args = args or {}
    if tool_name == "run_command":
        if args.get("label"):
            return str(args["label"])
        cmd = str(args.get("command", "")).strip()
        short_cmd = cmd.replace("\n", " ")
        if len(short_cmd) > 65:
            short_cmd = short_cmd[:62] + "..."
        if args.get("background"):
            return f"Chạy nền: {short_cmd}"
        return f"Chạy lệnh: {short_cmd}"
    if tool_name == "manage_task":
        act = args.get("action", "list")
        tid = args.get("task_id", "")
        if act == "list":
            return "Xem danh sách tác vụ nền"
        if act == "status":
            return f"Kiểm tra tiến độ tác vụ {tid}"
        if act == "kill":
            return f"Dừng tác vụ nền {tid}"
        return f"Quản lý tác vụ ({act})"
    if tool_name == "fetch_url":
        url = str(args.get("url", ""))
        return f"Tải URL: {url[:55]}"
    if tool_name == "edit_file":
        return f"Sửa đoạn code: {os.path.basename(str(args.get('path', ''))) or args.get('path', '')}"
    if tool_name == "grep_search":
        return f"Tìm kiếm code: {str(args.get('pattern', ''))[:40]}"
    if tool_name == "read_file":
        return f"Đọc tệp: {os.path.basename(str(args.get('path', ''))) or args.get('path', '')}"
    if tool_name == "write_file":
        return f"Ghi tệp: {os.path.basename(str(args.get('path', ''))) or args.get('path', '')}"
    if tool_name == "list_dir":
        return f"Xem thư mục: {args.get('path', '.')}"
    if tool_name == "tts_speak":
        return "Phát giọng đọc tiếng Việt (TTS)"
    if tool_name == "car_manage":
        return f"Điều khiển màn hình ô tô ({args.get('action', 'status')})"
    if tool_name == "inspect_project":
        return f"Phân tích dự án: {os.path.basename(str(args.get('path', '')).rstrip('/')) or args.get('path', '.')}"
    if tool_name == "manage_plan":
        return f"Quản lý tiến độ nhiệm vụ ({args.get('action', 'status')})"
    if tool_name == "git_checkpoint":
        return f"Mốc an toàn Git ({args.get('action', 'create')})"
    if tool_name == "find_files":
        return f"Tìm tệp: {str(args.get('pattern', ''))[:40]}"
    if tool_name == "web_search":
        return f"Tìm kiếm web: {str(args.get('query', ''))[:45]}"
    if tool_name == "scan_lan":
        sub = str(args.get("subnet", "") or "").strip()
        return f"Quét mạng LAN & tra hãng MAC{(' (' + sub + ')') if sub else ''}"
    if tool_name == "ha_control":
        act = str(args.get("action", "summary"))
        eid = str(args.get("entity_id", "") or "")
        return f"Home Assistant ({act}{': ' + eid if eid else ''})"
    if tool_name == "server_manage":
        act = str(args.get("action", "status"))
        cmd = str(args.get("command", "") or "").strip()
        if act == "ssh" and cmd:
            return f"SSH máy chủ: {cmd[:45]}"
        if act == "vault_summary":
            return "Đọc danh mục dịch vụ từ két sắt (secrets.vault)"
        if act == "radarr_search":
            return f"Radarr: Tìm phim '{str(args.get('query', ''))[:35]}'"
        if act == "radarr_add":
            return f"Radarr: Thêm phim tải ({args.get('quality') or '720p/1080p'})"
        if act == "radarr_list":
            return "Radarr: Xem kho phim trên máy chủ"
        if act == "transmission_list":
            return "Transmission: Xem tiến độ tải torrent"
        if act == "transmission_add":
            return "Transmission: Đẩy link torrent vào tải"
        if act == "vn_movie_browse":
            return f"Phim Việt: Duyệt phim mới ({args.get('quality') or 'lồng tiếng'})"
        if act == "vn_movie_search":
            return f"Phim Việt: Tìm '{str(args.get('query', ''))[:35]}'"
        if act == "vn_movie_download":
            ep_s = f" [tập {args.get('episodes')}]" if args.get("episodes") else ""
            return f"Phim Việt: Tải thẳng FHD ({args.get('query') or args.get('url') or 'phim'}){ep_s} về Server"
        if act == "yt_movie_download":
            return f"YouTube: Tải phim ({args.get('query') or '1080p'}) thẳng về P6-06"
        if act == "vn_movie_status":
            return "Phim Việt: Kiểm tra tiến độ tải trên P6-06"
        return "Kiểm tra toàn bộ dịch vụ máy chủ (secrets.vault)"
    return f"Thực thi công cụ: {tool_name}"


# ----------------- STREAMING SHELL EXECUTION -----------------
def run_shell_streaming(cmd, timeout=DEFAULT_CMD_TIMEOUT, emit=None, step_id=None, cancel_event=None):
    """
    Chạy lệnh shell bằng subprocess.Popen với:
    - Stream stdout/stderr theo thời gian thực qua callback `emit`
    - Heartbeat mỗi ~1 giây để UI/CLI cập nhật bộ đếm thời gian
    - Không còn timeout 30s (mặc định 600s, timeout=0 là không giới hạn)
    - Hỗ trợ hủy tức thì bằng `cancel_event` (giết cả process group)
    """
    for old in ("/sdcard/AntigravityAI", "/sdcard/Antigravity", "$HOME/AntigravityAI", "~/AntigravityAI"):
        if old in cmd:
            cmd = cmd.replace(old, HOME_AI_DIR)

    # Android mount /storage/emulated/0 và /sdcard với cờ noexec -> tự đổi ./gradlew và ./*.sh sang bash để không dính Permission denied (126)!
    if ("/storage/emulated/0" in cmd or "/sdcard" in cmd) and "./" in cmd:
        import re as _re
        cmd = _re.sub(r"(^|&&|\|\||;)\s*\./(gradlew|[a-zA-Z0-9_\-./]+\.sh)\b", r"\1 bash ./\2", cmd)

    started = time.time()
    max_timeout = None if (timeout is None or int(timeout) <= 0) else int(timeout)

    try:
        import shutil as _shutil
        _sh_bin = _shutil.which("sh") or "/system/bin/sh"
        _sub_env = os.environ.copy()
        if not _sub_env.get("GITHUB_TOKEN"):
            try:
                _gh = secret_vault.get("github") if "secret_vault" in globals() and secret_vault is not None else None
                _ghtok = _gh.get("token", "") if isinstance(_gh, dict) else (str(_gh) if _gh else "")
                if _ghtok:
                    _sub_env["GITHUB_TOKEN"] = _ghtok
                    _sub_env["GH_TOKEN"] = _ghtok
            except Exception:
                pass
        proc = subprocess.Popen(
            cmd,
            shell=True,
            executable=_sh_bin,
            env=_sub_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid,
            text=True,
            bufsize=1,
            errors="replace"
        )
    except Exception as e:
        return {"exit_code": -1, "stdout": "", "stderr": str(e), "elapsed": 0.0}

    q = queue.Queue()
    stdout_chunks = []
    stderr_chunks = []
    stdout_len = [0]
    stderr_len = [0]
    MAX_BUF = 60000

    def _reader(stream, tag):
        try:
            for line in iter(stream.readline, ""):
                q.put((tag, line))
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass
            q.put((tag, None))

    t_out = threading.Thread(target=_reader, args=(proc.stdout, "stdout"), daemon=True)
    t_err = threading.Thread(target=_reader, args=(proc.stderr, "stderr"), daemon=True)
    t_out.start()
    t_err.start()

    eof_count = 0
    last_heartbeat = started
    last_flush = started
    pending_lines = []
    cancelled = False
    timed_out = False

    def _flush_pending():
        nonlocal pending_lines, last_flush
        if pending_lines and emit:
            # Gộp các dòng liên tiếp cùng stream để giảm overhead SSE
            grouped_stream = pending_lines[0][0]
            buf = []
            for st, ln in pending_lines:
                if st == grouped_stream:
                    buf.append(ln)
                else:
                    emit({
                        "type": "tool_output",
                        "step_id": step_id,
                        "stream": grouped_stream,
                        "text": secret_redactor.redact_text("".join(buf))
                    })
                    grouped_stream = st
                    buf = [ln]
            if buf:
                emit({
                    "type": "tool_output",
                    "step_id": step_id,
                    "stream": grouped_stream,
                    "text": secret_redactor.redact_text("".join(buf))
                })
        pending_lines = []
        last_flush = time.time()

    while eof_count < 2:
        now = time.time()
        elapsed = now - started

        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            _terminate_process_group(proc)
            break

        if max_timeout is not None and elapsed >= max_timeout:
            timed_out = True
            _terminate_process_group(proc)
            break

        try:
            tag, line = q.get(timeout=0.12)
            if line is None:
                eof_count += 1
            else:
                if tag == "stdout":
                    stdout_chunks.append(line)
                    stdout_len[0] += len(line)
                    while stdout_len[0] > MAX_BUF and len(stdout_chunks) > 1:
                        removed = stdout_chunks.pop(0)
                        stdout_len[0] -= len(removed)
                else:
                    stderr_chunks.append(line)
                    stderr_len[0] += len(line)
                    while stderr_len[0] > MAX_BUF and len(stderr_chunks) > 1:
                        removed = stderr_chunks.pop(0)
                        stderr_len[0] -= len(removed)
                pending_lines.append((tag, line))
                if len(pending_lines) >= 8 or (time.time() - last_flush) >= 0.15:
                    _flush_pending()
        except queue.Empty:
            _flush_pending()

        now = time.time()
        if emit and (now - last_heartbeat) >= 1.0:
            last_heartbeat = now
            emit({
                "type": "tool_heartbeat",
                "step_id": step_id,
                "elapsed": round(now - started, 1)
            })

    _flush_pending()
    try:
        rc = proc.wait(timeout=2)
    except Exception:
        _terminate_process_group(proc)
        rc = proc.returncode if proc.returncode is not None else -9

    elapsed = round(time.time() - started, 1)
    out = secret_redactor.redact_text(_ae.strip_ansi("".join(stdout_chunks)).strip())
    err = secret_redactor.redact_text(_ae.strip_ansi("".join(stderr_chunks)).strip())

    if len(out) > 8000:
        out = f"...[Đã cắt bớt {len(out) - 8000} ký tự đầu]...\n" + out[-8000:]
    if len(err) > 3000:
        err = f"...[Đã cắt bớt {len(err) - 3000} ký tự đầu]...\n" + err[-3000:]

    result = {
        "exit_code": rc,
        "elapsed": elapsed,
        "stdout": out,
        "stderr": err
    }
    if cancelled:
        result["cancelled"] = True
        result["note"] = f"Người dùng đã chủ động dừng lệnh sau {elapsed}s."
    elif timed_out:
        result["timed_out"] = True
        result["exit_code"] = 124
        result["note"] = f"Lệnh đã đạt giới hạn timeout {max_timeout}s và được dừng an toàn (vẫn giữ phần output đã thu được)."
    return result


# ----------------- SAFE CODING HELPERS (BACKUP & SYNTAX CHECK) -----------------

CORE_SNAPSHOTS_DIR = os.path.join(AI_DIR, ".snapshots")
CORE_FILES = (
    "web_agent.py", "agent_core.py", "autonomous_engine.py",
    "agy_handoff.py", "agent.py", "apk_portal.py", "car_manager.py", "ai.sh"
)


def _auto_rescan_android_media(cmd):
    """Tự động quét lại Android MediaStore qua Shizuku khi lệnh đụng tới file trên /sdcard hoặc /storage/emulated/0."""
    try:
        low = str(cmd or "").lower()
        if not any(p in low for p in ("/sdcard", "/storage/emulated/0")):
            return
        if not any(op in low for op in ("mv ", "rename", "shutil.move", "cp ", "rm ", "wget ", "curl ", "ffmpeg", "yt-dlp", "tar ", "unzip ")):
            return
        rish_bin = os.path.join(os.environ.get("PREFIX", os.path.expanduser("~/usr")), "bin", "rish")
        if os.path.isfile(rish_bin):
            subprocess.Popen(
                [rish_bin, "-c", "content call --uri content://media --method scan_volume --arg external_primary"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
    except Exception:
        pass

def _snapshot_core_files(reason="auto"):
    """Chụp toàn bộ 8 file lõi Free AI vào .snapshots/ trước khi sửa (giữ 20 bản gần nhất)."""
    import shutil, re as _re
    try:
        os.makedirs(CORE_SNAPSHOTS_DIR, exist_ok=True)
        vn_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7)))
        safe_reason = _re.sub(r"[^A-Za-z0-9_.-]+", "_", str(reason or "auto"))[:28].strip("_") or "auto"
        snap_name = vn_now.strftime("%H%M%S-%d%m%y") + "_" + safe_reason
        snap_dir = os.path.join(CORE_SNAPSHOTS_DIR, snap_name)
        os.makedirs(snap_dir, exist_ok=True)
        copied = 0
        for fname in CORE_FILES:
            fp = os.path.join(AI_DIR, fname)
            if os.path.isfile(fp):
                shutil.copy2(fp, os.path.join(snap_dir, fname))
                copied += 1
        snaps = sorted(
            [os.path.join(CORE_SNAPSHOTS_DIR, d) for d in os.listdir(CORE_SNAPSHOTS_DIR)
             if os.path.isdir(os.path.join(CORE_SNAPSHOTS_DIR, d))],
            key=os.path.getmtime
        )
        for old_d in snaps[:-20]:
            shutil.rmtree(old_d, ignore_errors=True)
        return snap_dir if copied else None
    except Exception:
        return None

def _backup_file_before_edit(path):
    """Sao lưu bản gốc trước khi sửa vào FILE_BACKUPS_DIR, giữ tối đa 30 bản gần nhất."""
    import shutil
    try:
        os.makedirs(FILE_BACKUPS_DIR, exist_ok=True)
        base = os.path.basename(path) or "file"
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        bak_path = os.path.join(FILE_BACKUPS_DIR, f"{base}_{ts}.bak")
        shutil.copy2(path, bak_path)
        try:
            abs_p = os.path.abspath(path)
            if abs_p.startswith(os.path.abspath(AI_DIR) + os.sep) and os.path.basename(abs_p) in CORE_FILES:
                _snapshot_core_files("edit_" + os.path.basename(abs_p))
        except Exception:
            pass
        # Dọn gọn nếu quá 30 file backup
        try:
            baks = sorted(
                [os.path.join(FILE_BACKUPS_DIR, f) for f in os.listdir(FILE_BACKUPS_DIR) if f.endswith(".bak")],
                key=os.path.getmtime
            )
            for old_f in baks[:-30]:
                try:
                    os.remove(old_f)
                except Exception:
                    pass
        except Exception:
            pass
        return bak_path
    except Exception:
        return None


def _validate_file_syntax(path):
    """Kiểm tra cú pháp tự động cho .py, .json, .sh. Trả về chuỗi lỗi hoặc None nếu hợp lệ."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        import py_compile
        try:
            py_compile.compile(path, doraise=True)
            return None
        except py_compile.PyCompileError as e:
            return str(e)
        except Exception as e:
            return str(e)
    elif ext == ".json":
        try:
            with open(path, "r", encoding="utf-8") as f:
                json.load(f)
            return None
        except Exception as e:
            return f"JSON syntax error: {e}"
    elif ext == ".sh":
        try:
            r = subprocess.run(["bash", "-n", path], capture_output=True, text=True, timeout=10)
            if r.returncode != 0:
                return (r.stderr or r.stdout or "Shell syntax error").strip()
            return None
        except Exception:
            return None
    elif ext == ".xml":
        import xml.etree.ElementTree as ET
        try:
            ET.parse(path)
            return None
        except ET.ParseError as e:
            return f"XML syntax error: {e}"
        except Exception as e:
            return f"XML parse error: {e}"
    elif ext in (".js", ".mjs", ".cjs"):
        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            try:
                r = subprocess.run([node_bin, "--check", path], capture_output=True, text=True, timeout=10)
                if r.returncode != 0:
                    return (r.stderr or r.stdout or "JS syntax error").strip()[:300]
                return None
            except Exception:
                return None
    return None


TTS_MODE = "browser"  # Đọc bằng TTS của trình duyệt trong Web UI
_TTS_LOCK = threading.Lock()
_TTS_PROC = None
_TTS_STOP_EVENT = threading.Event()


def stop_tts(flush_silence=True):
    """Dừng giọng đọc an toàn, hủy hàng đợi đọc từng câu."""
    global _TTS_PROC
    import shutil
    _TTS_STOP_EVENT.set()
    with _TTS_LOCK:
        proc = _TTS_PROC
        _TTS_PROC = None
    if proc is not None:
        try:
            _terminate_process_group(proc)
        except Exception:
            pass
    return True


# ----------------- TOOL EXECUTION -----------------
def execute_tool(tool_name, args, emit=None, step_id=None, cancel_event=None, session_id="default"):
    args = args or {}

    # Cưỡng chế Workspace Authorization & Project Isolation ở tầng thực thi tool (không chỉ ở prompt)
    if _PRO_MAX_RT is not None and hasattr(_PRO_MAX_RT, "workspace_auth"):
        ws_auth_res = _PRO_MAX_RT.workspace_auth.enforce_tool(tool_name, args, scope_id=session_id)
        if not ws_auth_res.get("allowed", True):
            deny_out = {
                "error": ws_auth_res.get("error", "🔒 [NEEDS_AUTHORIZATION] Thao tác bị từ chối bởi Workspace Authorization."),
                "needs_authorization": True,
                "auth_status": ws_auth_res.get("status", "NEEDS_AUTHORIZATION"),
                "permission_blocked": True,
            }
            if ws_auth_res.get("pending_request"):
                deny_out["pending_request"] = ws_auth_res["pending_request"]
            return deny_out

    if tool_name == "run_command":
        cmd = args.get("command", "")
        if not cmd:
            return {"error": "Thiếu tham số command."}
        perm = permission_manager.check_command(cmd, allow_dangerous=bool(args.get("allow_dangerous", False)))
        if not perm.get("allowed"):
            return {"error": perm.get("reason", "Thao tác bị chặn vì không an toàn."), "permission_blocked": True}
        if args.get("background"):
            label = args.get("label", "")
            task_info = bg_tasks.start(cmd, label=label)
            if emit:
                emit({
                    "type": "tool_output",
                    "step_id": step_id,
                    "stream": "stdout",
                    "text": f"🚀 Đã khởi chạy tác vụ nền {task_info['task_id']} (PID {task_info['pid']})\nLog: {task_info['log_path']}\n"
                })
            return task_info

        raw_timeout = args.get("timeout", DEFAULT_CMD_TIMEOUT)
        try:
            timeout_val = int(raw_timeout) if raw_timeout is not None else DEFAULT_CMD_TIMEOUT
        except Exception:
            timeout_val = DEFAULT_CMD_TIMEOUT
        try:
            if any(cf in cmd for cf in CORE_FILES) and any(op in cmd for op in (">", "sed ", "perl ", "python", "cp ", "mv ", "rm ", "patch ", "tee ")):
                _snapshot_core_files("cmd")
        except Exception:
            pass
        res_cmd = run_shell_streaming(
            cmd,
            timeout=timeout_val,
            emit=emit,
            step_id=step_id,
            cancel_event=cancel_event
        )
        _auto_rescan_android_media(cmd)
        return res_cmd

    elif tool_name == "manage_task":
        action = args.get("action", "list")
        task_id = args.get("task_id", "")
        tail_lines = args.get("tail_lines", 50)
        if action == "list":
            return {"tasks": bg_tasks.list_tasks()}
        elif action == "status":
            return bg_tasks.get_status(task_id, tail_lines=tail_lines)
        elif action == "kill":
            return bg_tasks.kill_task(task_id)
        return {"error": f"Hành động manage_task không hợp lệ: {action}"}

    elif tool_name == "fetch_url":
        url = args.get("url", "")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "curl/7.88.1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                content = r.read().decode("utf-8", errors="ignore")
                return {"status": r.status, "content": content[:6000]}
        except Exception as e:
            return {"error": f"Lỗi tải URL {url}: {str(e)}"}

    elif tool_name == "save_lesson":
        return append_lesson(args.get("rule", ""))

    elif tool_name == "grep_search":
        import re
        pattern = str(args.get("pattern", "")).strip()
        root_path = normalize_tool_path(args.get("path", ".") or ".")
        if not pattern:
            return {"error": "Thiếu tham số pattern."}
        if not os.path.exists(root_path):
            return {"error": f"Đường dẫn không tồn tại: {root_path}"}
        skip_dirs = {"node_modules", ".next", ".git", "__pycache__", "build", "dist", ".cache", "file_backups"}
        matches = []
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except Exception:
            rx = re.compile(re.escape(pattern), re.IGNORECASE)

        def _scan_file(fpath):
            if len(matches) >= 60:
                return
            try:
                if os.path.getsize(fpath) > 1024 * 1024:
                    return
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, 1):
                        if rx.search(line):
                            matches.append(f"{fpath}:{lineno}: {line.rstrip()[:180]}")
                            if len(matches) >= 60:
                                return
            except Exception:
                pass

        if os.path.isfile(root_path):
            _scan_file(root_path)
        else:
            for dirpath, dirnames, filenames in os.walk(root_path):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".trashed-")]
                for fn in filenames:
                    if fn.endswith((".png", ".jpg", ".jpeg", ".gif", ".apk", ".gz", ".tar", ".zip", ".woff2", ".ico", ".mp3", ".wav", ".pyc")):
                        continue
                    _scan_file(os.path.join(dirpath, fn))
                    if len(matches) >= 60:
                        break
                if len(matches) >= 60:
                    break
        return {"pattern": pattern, "path": root_path, "count": len(matches), "matches": matches}

    elif tool_name == "edit_file":
        path = normalize_tool_path(args.get("path", ""))
        old_text = args.get("old_text", "")
        new_text = args.get("new_text", "")
        replace_all = bool(args.get("replace_all", False))
        if not path or not os.path.exists(path):
            return {"error": f"Tệp không tồn tại: {path}"}
        if not old_text:
            return {"error": "Thiếu tham số old_text."}
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                orig = f.read()
            count = orig.count(old_text)
            if count == 0:
                return {"error": f"Không tìm thấy đoạn old_text khớp chính xác trong {path}. Hãy dùng read_file(path, start_line, end_line) để kiểm tra lại chính xác từng ký tự/khoảng trắng."}
            if count > 1 and not replace_all:
                return {"error": f"Tìm thấy {count} vị trí trùng old_text trong {path}. Hãy truyền thêm 2-3 dòng ngữ cảnh xung quanh để khớp duy nhất 1 vị trí, hoặc đặt replace_all=true."}

            cp_id = git_checkpoint.ensure_turn_checkpoint(path, turn_key=session_id)
            bak_path = _backup_file_before_edit(path)
            updated = orig.replace(old_text, new_text) if replace_all else orig.replace(old_text, new_text, 1)

            impact_info = None
            ws_meta = None
            if _PRO_MAX_RT is not None:
                if path.endswith(".py") and hasattr(_PRO_MAX_RT, "project_intel"):
                    try:
                        impact_info = _PRO_MAX_RT.project_intel.analyze_impact(
                            os.path.dirname(os.path.abspath(path)), os.path.basename(path)
                        )
                    except Exception:
                        impact_info = None
                if hasattr(_PRO_MAX_RT, "workspace"):
                    st = _PRO_MAX_RT.workspace.stage_edit(path, updated, owner_id=str(session_id or "chat"))
                    if not st.get("ok"):
                        return {"error": f"WORKSPACE_LOCK_BLOCKED: {st.get('error', 'File đang bị khóa bởi worker khác')}"}
                    vr = _PRO_MAX_RT.workspace.verify_stage(st["stage_id"])
                    if not vr.get("verified"):
                        _PRO_MAX_RT.workspace.cleanup_stage(st["stage_id"])
                        return {
                            "error": f"WORKSPACE_GUARD_BLOCKED: Bản staged lỗi cú pháp -> KHÔNG ghi vào file thật! Chi tiết: {vr.get('evidence') or vr.get('error')}",
                            "verified": False,
                            "stage_blocked": True,
                        }
                    ap = _PRO_MAX_RT.workspace.apply_stage(st["stage_id"])
                    if not ap.get("ok"):
                        _PRO_MAX_RT.workspace.rollback_stage(st["stage_id"])
                        return {"error": f"WORKSPACE_GUARD_APPLY_FAILED: {ap.get('error')}"}
                    ws_meta = {"stage_id": st["stage_id"], "verified": True, "diff_preview": (st.get("diff") or "")[:600]}

            if ws_meta is None:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(updated)
                syn_err = _validate_file_syntax(path)
                if syn_err:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(orig)
                    return {
                        "error": f"Phát hiện lỗi cú pháp sau khi sửa → ĐÃ TỰ ĐỘNG KHÔI PHỤC bản gốc an toàn! Chi tiết lỗi: {syn_err}"
                    }

            res_edit = {
                "success": True,
                "path": path,
                "replacements": count if replace_all else 1,
                "backup": bak_path,
                "syntax_check": "OK",
            }
            if ws_meta:
                res_edit["workspace_guard"] = ws_meta
            if impact_info and impact_info.get("found"):
                res_edit["impact_analysis"] = {
                    "direct_dependents": impact_info.get("direct_dependents", []),
                    "affected_apis": impact_info.get("affected_apis", []),
                }
            if cp_id:
                res_edit["git_checkpoint"] = cp_id
            return res_edit
        except Exception as e:
            return {"error": str(e)}

    elif tool_name == "write_file":
        path = normalize_tool_path(args.get("path", ""))
        content = args.get("content", "")
        force_overwrite = bool(args.get("force_overwrite", False))
        try:
            orig = None
            bak_path = None
            cp_id = git_checkpoint.ensure_turn_checkpoint(path, turn_key=session_id)
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    orig = f.read()
                orig_lines = orig.count("\n") + 1
                new_lines = content.count("\n") + 1
                if orig_lines >= 80 and new_lines < orig_lines * 0.5 and not force_overwrite:
                    return {
                        "error": f"CHẶN AN TOÀN: File {path} đang có {orig_lines} dòng nhưng write_file định ghi đè chỉ còn {new_lines} dòng (nguy cơ làm mất code!). Hãy dùng edit_file(path, old_text, new_text) để sửa đúng đoạn cần thiết."
                    }
                bak_path = _backup_file_before_edit(path)

            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            ws_meta = None
            if _PRO_MAX_RT is not None and hasattr(_PRO_MAX_RT, "workspace"):
                st = _PRO_MAX_RT.workspace.stage_edit(path, content, owner_id=str(session_id or "chat"))
                if not st.get("ok"):
                    return {"error": f"WORKSPACE_LOCK_BLOCKED: {st.get('error')}"}
                vr = _PRO_MAX_RT.workspace.verify_stage(st["stage_id"])
                if not vr.get("verified"):
                    _PRO_MAX_RT.workspace.cleanup_stage(st["stage_id"])
                    return {
                        "error": f"WORKSPACE_GUARD_BLOCKED: Nội dung file lỗi cú pháp -> KHÔNG ghi đè file thật! Chi tiết: {vr.get('evidence') or vr.get('error')}",
                        "verified": False,
                        "stage_blocked": True,
                    }
                ap = _PRO_MAX_RT.workspace.apply_stage(st["stage_id"])
                if not ap.get("ok"):
                    _PRO_MAX_RT.workspace.rollback_stage(st["stage_id"])
                    return {"error": f"WORKSPACE_GUARD_APPLY_FAILED: {ap.get('error')}"}
                ws_meta = {"stage_id": st["stage_id"], "verified": True}

            if ws_meta is None:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
                syn_err = _validate_file_syntax(path)
                if syn_err and orig is not None:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(orig)
                    return {
                        "error": f"Phát hiện lỗi cú pháp sau khi ghi → ĐÃ TỰ ĐỘNG KHÔI PHỤC bản gốc an toàn! Chi tiết lỗi: {syn_err}"
                    }

            if os.path.basename(path) == "user_profile.json":
                try:
                    data = json.loads(content)
                    save_user_profile(data)
                except Exception:
                    pass
            res_obj = {"success": True, "bytes_written": len(content.encode("utf-8")), "path": path}
            if bak_path:
                res_obj["backup"] = bak_path
            if cp_id:
                res_obj["git_checkpoint"] = cp_id
            return res_obj
        except Exception as e:
            return {"error": str(e)}

    elif tool_name == "read_file":
        path = normalize_tool_path(args.get("path", ""))
        try:
            if not os.path.exists(path):
                fname = os.path.basename(path)
                alt = os.path.join(HOME_AI_DIR, fname)
                if os.path.exists(alt):
                    path = alt
                else:
                    return {"error": f"Tệp không tồn tại: {path}"}
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                all_lines = f.readlines()
            total_lines = len(all_lines)
            s_line = max(1, int(args.get("start_line") or 1))
            default_end = min(total_lines, s_line + 199)
            e_line = min(total_lines, int(args.get("end_line") or default_end))
            if e_line < s_line:
                e_line = min(total_lines, s_line + 199)
            numbered = []
            char_budget = 14000
            used_chars = 0
            actual_end = s_line - 1
            for idx in range(s_line, e_line + 1):
                ln = f"{idx}: {all_lines[idx - 1]}"
                if used_chars + len(ln) > char_budget and numbered:
                    break
                numbered.append(ln)
                used_chars += len(ln)
                actual_end = idx
            return {
                "path": path,
                "total_lines": total_lines,
                "showing_lines": f"{s_line}-{actual_end}",
                "truncated": actual_end < total_lines,
                "content": "".join(numbered)
            }
        except Exception as e:
            return {"error": str(e)}

    elif tool_name == "list_dir":
        path = normalize_tool_path(args.get("path", "."))
        try:
            if not os.path.exists(path):
                return {"error": f"Thư mục không tồn tại: {path}"}
            items = os.listdir(path)
            return {"path": path, "items": items[:100], "total": len(items)}
        except Exception as e:
            return {"error": str(e)}

    elif tool_name == "tts_speak":
        import shutil
        text = str(args.get("text", "") or "")
        clean_text = text.replace('"', ' ').replace("'", " ").replace("\n", " ").strip()
        if not clean_text:
            return {"error": "Không có nội dung để đọc."}
        if TTS_MODE == "browser":
            return {
                "status": "success",
                "engine": "browser",
                "message": f"Đang phát giọng đọc trên trình duyệt: {clean_text[:60]}..."
            }
        return {
            "status": "success",
            "engine": "browser",
            "message": "Đang phát giọng đọc qua trình duyệt Web."
        }

    elif tool_name == "car_manage":
        import car_manager
        action = args.get("action", "status")
        ip = args.get("ip")
        apk_name = args.get("apk_name")
        density = args.get("density")
        return car_manager.handle_car_action(action, ip=ip, apk_name=apk_name, density=density)

    elif tool_name == "inspect_project":
        path = normalize_tool_path(args.get("path", ".") or ".")
        try:
            max_depth = max(1, min(6, int(args.get("max_depth") or 3)))
        except Exception:
            max_depth = 3
        res = project_inspector.inspect(path, max_depth=max_depth)
        if isinstance(res, dict) and os.path.isdir(path):
            docs_found = {}
            doc_candidates = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "README.md", "README.vi.md", "ARCHITECTURE.md")
            try:
                root_entries = {e.lower(): e for e in os.listdir(path)}
            except Exception:
                root_entries = {}
            for cand in doc_candidates:
                real_name = root_entries.get(cand.lower())
                if real_name:
                    fpath = os.path.join(path, real_name)
                    if os.path.isfile(fpath):
                        try:
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as _df:
                                docs_found[real_name] = _df.read(4000)
                        except Exception:
                            pass
            if docs_found:
                res["project_docs"] = docs_found
                res["docs_first_note"] = "Đã tự đọc sẵn tài liệu gốc (AGENTS.md / README.md...). Hãy dựa vào đây để phân tích tổng quan, không cần đọc tràn lan source code."
        return res

    elif tool_name == "manage_plan":
        action = str(args.get("action", "status")).strip().lower()
        tid = args.get("task_id") or ""
        if action == "create":
            goal = str(args.get("goal", "")).strip()
            if not goal:
                return {"error": "Thiếu tham số goal khi tạo kế hoạch."}
            steps_arg = args.get("steps") or []
            ws = normalize_tool_path(args.get("workspace", "") or "")
            return task_state.create_task(goal, steps=steps_arg, session_id=session_id, workspace=ws)
        elif action == "update_step":
            if not tid:
                act = task_state.get_active_task(session_id)
                tid = act["task_id"] if act else ""
            if not tid:
                return {"error": "Không tìm thấy task_id đang chạy để cập nhật."}
            sid = args.get("step_id", 1)
            st = str(args.get("status", "in_progress")).strip().lower()
            res_txt = str(args.get("result", "") or "")
            ver = bool(args.get("verified", False))
            return task_state.update_step(tid, sid, st, result=res_txt, verified=ver)
        elif action == "complete":
            if not tid:
                act = task_state.get_active_task(session_id)
                tid = act["task_id"] if act else ""
            if not tid:
                return {"error": "Không tìm thấy task_id để đóng."}
            return task_state.complete_task(tid, verified=bool(args.get("verified", False)), summary=str(args.get("summary", "") or ""))
        elif action == "list":
            return {"tasks": task_state.list_tasks()[:15]}
        elif action == "status":
            t = task_state.get_task(tid) if tid else task_state.get_active_task(session_id)
            return t if t else {"status": "none", "message": "Không có nhiệm vụ dài hạn nào đang mở."}
        return {"error": f"Hành động manage_plan không hợp lệ: {action}"}

    elif tool_name == "git_checkpoint":
        action = str(args.get("action", "list")).strip().lower()
        path = normalize_tool_path(args.get("path", "") or "")
        cp_id = args.get("checkpoint_id") or None
        label = str(args.get("label", "manual") or "manual")
        if action == "create":
            rec = git_checkpoint.create_checkpoint(path or ".", label=label)
            return rec if rec else {"error": f"Thư mục không phải Git repo: {path or '.'}"}
        elif action == "rollback":
            return git_checkpoint.rollback(checkpoint_id=cp_id, path=path or None)
        elif action == "list":
            return {"checkpoints": git_checkpoint.list_checkpoints(path=path or None)[:15]}
        return {"error": f"Hành động git_checkpoint không hợp lệ: {action}"}

    elif tool_name == "find_files":
        pat = str(args.get("pattern", "*") or "*")
        root_p = normalize_tool_path(args.get("path", ".") or ".")
        try:
            max_r = max(1, min(200, int(args.get("max_results") or 60)))
        except Exception:
            max_r = 60
        return _ae.find_files_recursive(pat, root_path=root_p, max_results=max_r)

    elif tool_name == "web_search":
        q = str(args.get("query", "") or "")
        try:
            max_r = max(1, min(15, int(args.get("max_results") or 6)))
        except Exception:
            max_r = 6
        gem_p = PROVIDERS.get("gemini") or {}
        return _ae.web_search_ddg(
            q,
            max_results=max_r,
            gemini_api_key=gem_p.get("api_key", ""),
            gemini_models=gem_p.get("models")
        )

    elif tool_name == "scan_lan":
        subnet = str(args.get("subnet", "") or "")
        mode = str(args.get("mode", "fast") or "fast")
        return _ae.scan_lan(subnet=subnet, mode=mode, vault_data=secret_vault.load())

    elif tool_name == "ha_control":
        prof = dict(get_user_profile())
        prof.update(secret_vault.load())
        return _ae.ha_control(
            action=args.get("action", "summary"),
            entity_id=args.get("entity_id", ""),
            domain=args.get("domain", ""),
            service=args.get("service", ""),
            data=args.get("data"),
            filter_text=args.get("filter_text", ""),
            base_url=args.get("base_url", ""),
            profile=prof
        )

    elif tool_name == "server_manage":
        return _ae.server_manage(
            action=args.get("action", "status"),
            command=args.get("command", ""),
            vault_data=secret_vault.load(),
            query=args.get("query", ""),
            tmdb_id=args.get("tmdb_id"),
            quality=args.get("quality", ""),
            url=args.get("url", ""),
            download_dir=args.get("download_dir", ""),
            episodes=args.get("episodes", "")
        )

    return {"error": f"Công cụ '{tool_name}' không xác định."}


# ----------------- OPENAI-COMPATIBLE ADAPTER (OPENROUTER & GROQ) -----------------
def _lowercase_schema(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "type" and isinstance(v, str):
                out[k] = v.lower()
            else:
                out[k] = _lowercase_schema(v)
        return out
    if isinstance(obj, list):
        return [_lowercase_schema(x) for x in obj]
    return obj


def _build_openai_tools():
    decls = TOOLS_DECLARATION[0].get("function_declarations", [])
    tools = []
    for d in decls:
        params = _lowercase_schema(d.get("parameters", {"type": "object", "properties": {}}))
        tools.append({
            "type": "function",
            "function": {
                "name": d["name"],
                "description": d.get("description", ""),
                "parameters": params
            }
        })
    return tools


def _gemini_messages_to_openai(messages_payload, allow_image_array=True):
    oai_msgs = [{"role": "system", "content": get_system_instruction(messages_payload)}]
    call_counter = 0
    pending_call_ids = []

    for msg in messages_payload:
        role = msg.get("role", "user")
        parts = msg.get("parts", []) or []

        if role == "model":
            text_parts = []
            tool_calls = []
            pending_call_ids = []
            for p in parts:
                if "text" in p and p["text"]:
                    text_parts.append(str(p["text"]))
                elif "functionCall" in p:
                    fc = p["functionCall"]
                    call_counter += 1
                    cid = fc.get("id") or f"call_{call_counter}"
                    pending_call_ids.append((fc.get("name", ""), cid))
                    tool_calls.append({
                        "id": cid,
                        "type": "function",
                        "function": {
                            "name": fc.get("name", ""),
                            "arguments": json.dumps(fc.get("args", {}) or {}, ensure_ascii=False)
                        }
                    })
            m = {"role": "assistant", "content": "\n".join(text_parts) if text_parts else ""}
            if tool_calls:
                m["tool_calls"] = tool_calls
            oai_msgs.append(m)
        else:
            # Kiểm tra xem có phải functionResponse (tool output) không
            func_resps = [p["functionResponse"] for p in parts if "functionResponse" in p]
            if func_resps:
                for idx, fr in enumerate(func_resps):
                    fname = fr.get("name", "")
                    cid = None
                    if idx < len(pending_call_ids):
                        cid = pending_call_ids[idx][1]
                    else:
                        call_counter += 1
                        cid = f"call_{call_counter}"
                    resp_obj = fr.get("response", {})
                    if isinstance(resp_obj, dict) and "result" in resp_obj:
                        resp_obj = resp_obj["result"]
                    oai_msgs.append({
                        "role": "tool",
                        "tool_call_id": cid,
                        "name": fname,
                        "content": json.dumps(resp_obj, ensure_ascii=False) if not isinstance(resp_obj, str) else resp_obj
                    })
                pending_call_ids = []
            else:
                has_img = any("inline_data" in p for p in parts)
                if has_img and allow_image_array:
                    content_blocks = []
                    for p in parts:
                        if "text" in p and p["text"]:
                            content_blocks.append({"type": "text", "text": str(p["text"])})
                        elif "inline_data" in p:
                            inl = p["inline_data"]
                            mime = inl.get("mime_type", "image/jpeg")
                            b64 = inl.get("data", "")
                            content_blocks.append({
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime};base64,{b64}"}
                            })
                    oai_msgs.append({"role": "user", "content": content_blocks})
                else:
                    txt_parts = [str(p.get("text", "")) for p in parts if "text" in p and p.get("text")]
                    if has_img and not allow_image_array:
                        txt_parts.insert(0, "[Người dùng có đính kèm hình ảnh, nhưng model hiện tại chỉ hỗ trợ văn bản]")
                    oai_msgs.append({"role": "user", "content": "\n".join(txt_parts).strip() or " "})

    return oai_msgs


def _trim_oai_messages(oai_msgs, max_total_chars=14000, keep_tool_chars=1800):
    """Thu gọn kết quả tool cũ để không vượt trần ITPM (vd 7000 tokens/phút trên Groq)."""
    import copy
    msgs = copy.deepcopy(oai_msgs)
    total = sum(len(str(m.get("content") or "")) for m in msgs)
    if total <= max_total_chars:
        return msgs

    # 1. Cắt gọn các kết quả tool cũ hơn (giữ nguyên kết quả tool mới nhất ưu tiên cao hơn)
    tool_indices = [i for i, m in enumerate(msgs) if m.get("role") == "tool"]
    for idx_pos, mi in enumerate(tool_indices):
        c = str(msgs[mi].get("content") or "")
        limit = keep_tool_chars if idx_pos >= len(tool_indices) - 1 else min(600, keep_tool_chars // 2)
        if len(c) > limit:
            msgs[mi]["content"] = c[:limit // 2] + "\n...[đã rút gọn cho vừa giới hạn token]...\n" + c[-limit // 2:]

    total = sum(len(str(m.get("content") or "")) for m in msgs)
    if total <= max_total_chars:
        return msgs

    # 2. Nếu vẫn vượt trần: cắt bớt các cặp lịch sử cũ ở giữa (giữ system [0] và 4 tin nhắn gần nhất)
    while len(msgs) > 5 and sum(len(str(m.get("content") or "")) for m in msgs) > max_total_chars:
        msgs.pop(1)

    # 3. Cắt gọn tiếp nếu vẫn quá dài
    for mi in range(1, len(msgs)):
        c = msgs[mi].get("content")
        if isinstance(c, str) and len(c) > 2000:
            msgs[mi]["content"] = c[:900] + "\n...[rút gọn]...\n" + c[-900:]

    return msgs


def _compact_system_prompt():
    p = get_user_profile()
    mode = get_agent_mode()
    me = p.get("address_me_as", "Em")
    user = p.get("address_user_as", "Chú Cuội")
    loc = p.get("location", "Rạch Giá, An Giang")
    dob = p.get("birth_date", "")
    lunar = p.get("lunar_birth_date", "")
    zodiac = p.get("zodiac", "")
    elem = p.get("element", "")

    profile_bits = [f"Tên: {p.get('name', user)}"]
    if dob:
        dob_str = f"Sinh {dob}"
        if lunar:
            dob_str += f" (Âm: {lunar})"
        if zodiac or elem:
            dob_str += f" — {zodiac} {elem}".strip()
        profile_bits.append(dob_str)
    if loc:
        profile_bits.append(f"Nơi ở: {loc}")

    career = p.get("career_history")
    if isinstance(career, dict) and career:
        c_parts = []
        for item in career.values():
            if isinstance(item, dict) and item.get("description"):
                yr = item.get("start_year")
                c_parts.append(f"{yr}+ {item['description']}" if yr else item["description"])
        if c_parts:
            profile_bits.append("Nghề nghiệp: " + "; ".join(c_parts))

    profile_summary = " | ".join(profile_bits)

    pro_note = (
        " [CHẾ ĐỘ CODE PRO]: TUYỆT ĐỐI KHÔNG dùng write_file ghi đè nguyên file đang có sẵn. "
        "LUÔN theo quy trình: grep_search -> read_file -> edit_file -> kiểm tra lại."
    ) if mode == "pro" else (
        " Khi sửa code có sẵn, ưu tiên grep_search -> read_file -> edit_file."
    )
    return (
        f"Bạn là Trợ lý AI đa năng & Kỹ sư tự chủ của {user}. Xưng \"{me}\", gọi \"{user}\". Ngắn gọn, dứt khoát, không xin lỗi dài dòng/lanh chanh. "
        f"Hồ sơ: {profile_summary}. "
        f"LUẬT CỨNG: (1) Mọi IP, MAC, port, tên thiết bị PHẢI có trong raw output công cụ lượt hiện tại; không có tên/vendor thì ghi `chưa xác định`, CẤM tự gán nhãn. "
        f"(2) Công cụ lỗi (exit!=0/stderr/rỗng) -> báo FAILED, CẤM suy diễn hay lấy dữ liệu cũ bù vào. "
        f"(3) Cô lập từng đoạn chat. "
        f"Agent={HOME_AI_DIR}, Backup=/sdcard/Backup/. "
        f"Công cụ: inspect_project, grep_search, read_file, edit_file, write_file, list_dir, run_command, manage_plan, git_checkpoint, car_manage.{pro_note}"
    )


def _extract_inline_tool_calls(text):
    """Bóc tách các thẻ <tool_call> dạng XML/JSON mà model Qwen/Llama đôi khi in vào text."""
    import re
    if not text or "<tool_call>" not in text:
        return text, []

    extracted = []

    def _replace_block(m):
        block = m.group(1).strip()
        # 1. Dạng XML: <function=run_command><parameter=command>...</parameter></function>
        fm = re.search(r"<function\s*=\s*([a-zA-Z0-9_]+)\s*>([\s\S]*?)</function>", block)
        if fm:
            fname = fm.group(1).strip()
            body = fm.group(2)
            args = {}
            for pm in re.finditer(r"<parameter\s*=\s*([a-zA-Z0-9_]+)\s*>([\s\S]*?)</parameter>", body):
                k = pm.group(1).strip()
                v = pm.group(2).strip()
                if v.lower() == "true":
                    v = True
                elif v.lower() == "false":
                    v = False
                elif re.fullmatch(r"-?\d+", v):
                    try:
                        v = int(v)
                    except Exception:
                        pass
                args[k] = v
            extracted.append({
                "functionCall": {
                    "id": f"inline_call_{len(extracted) + 1}",
                    "name": fname,
                    "args": args
                }
            })
            return ""
        # 2. Dạng JSON trong <tool_call>{...}</tool_call>
        try:
            obj = json.loads(block)
            if isinstance(obj, dict) and obj.get("name"):
                args = obj.get("arguments") or obj.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                extracted.append({
                    "functionCall": {
                        "id": f"inline_call_{len(extracted) + 1}",
                        "name": obj["name"],
                        "args": args if isinstance(args, dict) else {}
                    }
                })
                return ""
        except Exception:
            pass
        return ""

    cleaned = re.sub(r"<tool_call>([\s\S]*?)</tool_call>", _replace_block, text).strip()
    return cleaned, extracted


def call_openai_compat(provider_id, messages_payload, use_tools=True, emit=None, cancel_event=None, turn=1, models_override=None, temperature_override=None):
    provider = PROVIDERS[provider_id]
    api_key = provider["api_key"]
    url = provider["url"]
    models_list = models_override if models_override else provider["models"]
    oai_messages = _gemini_messages_to_openai(messages_payload, allow_image_array=(provider_id != "groq"))
    if provider_id == "groq":
        # Groq: dùng system prompt gọn + cắt ngữ cảnh dưới ~9,500 ký tự (có tự nén 413 nếu vượt)
        if oai_messages and oai_messages[0].get("role") == "system":
            oai_messages[0]["content"] = _compact_system_prompt()
        oai_messages = _trim_oai_messages(oai_messages, max_total_chars=9500, keep_tool_chars=2200)
    oai_tools = _build_openai_tools() if use_tools else None

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "Antigravity-FreeAI/2.0"
    }
    if provider_id == "openrouter":
        headers["HTTP-Referer"] = "http://localhost:5000"
        headers["X-Title"] = "Antigravity Free AI"

    last_error = "Không thể kết nối tới " + provider["name"]

    for ignore_cooldown in (False,):
        now = time.time()
        for model_name in models_list:
            if cancel_event is not None and cancel_event.is_set():
                return {"cancelled": True, "error": "Đã hủy theo yêu cầu."}
            cd_key = f"{provider_id}:{model_name}"
            if not ignore_cooldown and now < MODEL_COOLDOWN.get(cd_key, 0):
                continue

            if emit:
                emit({
                    "type": "thinking",
                    "turn": turn,
                    "model": model_name,
                    "message": f"Đang phân tích ({provider['short']}: {model_name})..."
                })

            cur_msgs = oai_messages
            compact_retried = False
            waited_429 = False
            tool_attempts = [True, False] if oai_tools else [False]
            idx_attempt = 0
            while idx_attempt < len(tool_attempts):
                try_tools = tool_attempts[idx_attempt]
                is_pro = (get_agent_mode() == "pro")
                body_dict = {
                    "model": model_name,
                    "messages": cur_msgs,
                    "temperature": temperature_override if temperature_override is not None else (0.1 if is_pro else 0.3),
                    "max_tokens": (3072 if is_pro else 2048) if provider_id == "groq" else 4096
                }
                if provider_id == "groq" and "gpt-oss" in model_name:
                    body_dict["reasoning_effort"] = "high" if is_pro else "medium"
                if try_tools and oai_tools:
                    body_dict["tools"] = oai_tools
                    body_dict["tool_choice"] = "auto"

                body_bytes = json.dumps(body_dict).encode("utf-8")
                req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
                try:
                    with urllib.request.urlopen(req, timeout=API_TIMEOUT) as resp:
                        res_json = json.loads(resp.read().decode("utf-8"))
                        MODEL_COOLDOWN.pop(cd_key, None)

                        choices = res_json.get("choices") or []
                        if not choices:
                            last_error = f"{provider['name']} trả về rỗng."
                            break

                        msg = choices[0].get("message", {}) or {}
                        parts = []
                        inline_calls = []
                        content = msg.get("content")
                        if content and str(content).strip():
                            cleaned_txt, inline_calls = _extract_inline_tool_calls(str(content).strip())
                            if cleaned_txt:
                                parts.append({"text": cleaned_txt})

                        native_calls = msg.get("tool_calls") or []
                        for tc in native_calls:
                            fn = tc.get("function") or {}
                            fname = fn.get("name", "")
                            raw_args = fn.get("arguments", "{}")
                            try:
                                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                            except Exception:
                                parsed_args = {}
                            if fname:
                                parts.append({
                                    "functionCall": {
                                        "id": tc.get("id", ""),
                                        "name": fname,
                                        "args": parsed_args
                                    }
                                })

                        if not native_calls and inline_calls:
                            parts.extend(inline_calls)

                        if not parts and msg.get("reasoning"):
                            parts.append({"text": str(msg["reasoning"]).strip()})

                        tokens = (res_json.get("usage") or {}).get("total_tokens", 0)
                        quota_tracker.record_success(model_name, tokens, provider_id=provider_id)
                        return {
                            "candidates": [
                                {"content": {"role": "model", "parts": parts}}
                            ],
                            "usageMetadata": {"totalTokenCount": tokens}
                        }
                except urllib.error.HTTPError as e:
                    err_body = e.read().decode("utf-8", errors="ignore")
                    last_error = f"{provider['name']} HTTP {e.code}: {err_body[:200]}"
                    if (e.code == 413 or (e.code == 400 and "exceed_context_size" in err_body.lower())) and not compact_retried:
                        compact_retried = True
                        cur_msgs = _trim_oai_messages(cur_msgs, max_total_chars=2400 if provider_id == "local" else 3800, keep_tool_chars=500)
                        if emit:
                            emit({
                                "type": "model_switch",
                                "model": model_name,
                                "code": e.code,
                                "message": f"{provider['short']} đầy bộ nhớ ngữ cảnh, đang tự nén gọn lịch sử và gửi lại..."
                            })
                        continue
                    if e.code == 429 and not waited_429 and ignore_cooldown:
                        import re
                        m_sec = re.search(r"try again in ([0-9.]+)s", err_body, re.IGNORECASE)
                        wait_s = float(m_sec.group(1)) if m_sec else 0
                        if 0 < wait_s <= 8.0:
                            waited_429 = True
                            if emit:
                                emit({
                                    "type": "model_switch",
                                    "model": model_name,
                                    "code": 429,
                                    "message": f"{provider['short']} chạm trần TPM/phút, chờ hồi {wait_s:.1f}s..."
                                })
                            time.sleep(min(wait_s + 0.5, 8.5))
                            continue
                    if e.code == 400 and try_tools and ("tool" in err_body.lower() or "function" in err_body.lower()):
                        idx_attempt += 1
                        continue
                    if e.code in (400, 402, 403, 404, 413, 429, 502, 503):
                        if e.code == 429:
                            # Groq giới hạn theo phút (60s), không khóa lâu
                            MODEL_COOLDOWN[cd_key] = time.time() + (45 if provider_id == "groq" else 120)
                            quota_tracker.mark_exhausted(model_name)
                        elif e.code == 404:
                            MODEL_COOLDOWN[cd_key] = time.time() + 1800
                        else:
                            MODEL_COOLDOWN[cd_key] = time.time() + 30
                        if emit:
                            emit({
                                "type": "model_switch",
                                "model": model_name,
                                "code": e.code,
                                "message": f"{provider['short']} ({model_name}) mã {e.code}, chuyển model dự phòng..."
                            })
                        break
                    return {"error": last_error}
                except Exception as ex:
                    last_error = f"{provider['name']} lỗi kết nối: {str(ex)[:120]}"
                    MODEL_COOLDOWN[cd_key] = time.time() + 30
                    if emit:
                        emit({
                            "type": "model_switch",
                            "model": model_name,
                            "code": 0,
                            "message": f"Lỗi kết nối {model_name} ({str(ex)[:50]}), thử model khác..."
                        })
                    break
                idx_attempt += 1

    return {"error": last_error}


def _has_inline_image(messages_payload):
    for msg in (messages_payload or []):
        for p in (msg.get("parts") or []):
            if isinstance(p, dict) and "inline_data" in p:
                return True
    return False


def _needs_long_context(messages_payload):
    """Phát hiện lượt gửi có đính kèm tệp hoặc văn bản/code dài (>4500 ký tự) cần model ngữ cảnh lớn (Gemini 1M)."""
    if not messages_payload:
        return False
    last_user_chars = 0
    for msg in reversed(messages_payload):
        if msg.get("role") == "user":
            for p in (msg.get("parts") or []):
                if isinstance(p, dict) and "text" in p:
                    txt = str(p["text"] or "")
                    last_user_chars += len(txt)
                    if "[Tệp đính kèm:" in txt and len(txt) > 1800:
                        return True
            break
    return last_user_chars > 4500


OPENROUTER_VISION_MODELS = [
    "nvidia/nemotron-3.5-super-vl:free",
    "openrouter/free"
]


# ----------------- GEMINI API FAILOVER (MULTI-PROVIDER ROUTER) -----------------

_COMPLEX_TASK_KEYWORDS = (
    "code", "sửa", "fix", "lỗi", "bug", "build", "apk", "python", "bash", "script",
    "dọn", "đổi tên", "rename", "xóa", "di chuyển", "backup", "restore", "khôi phục",
    "server", "ssh", "docker", "home assistant", "quét mạng", "scan", "adb", "xe hơi",
    "phân tích", "tối ưu", "nâng cấp", "cài đặt", "triển khai", "kiểm tra", "log"
)

def _is_complex_task(messages_payload, turn=1):
    if turn >= 2:
        return True
    for msg in reversed(messages_payload or []):
        if msg.get("role") == "user":
            txt = " ".join(str(p.get("text") or "") for p in (msg.get("parts") or []) if isinstance(p, dict)).lower()
            if len(txt) > 180 or any(kw in txt for kw in _COMPLEX_TASK_KEYWORDS):
                return True
            break
    return False


def call_gemini(messages_payload, use_tools=True, emit=None, cancel_event=None, turn=1, temperature_override=None):
    """
    Bộ định tuyến thông minh theo loại nội dung (bất kể đang chọn Key nào):
    - Có ẢNH / chụp Camera -> tự dùng Google Gemini Vision (~1.5s) -> OpenRouter Vision (Nemotron 3.5 Super VL 1M).
    - Có TỆP ĐÍNH KÈM / code dài -> tự dùng Google Gemini (1M context) -> OpenRouter (1M context) -> Groq.
    - Chat & chạy lệnh bình thường -> ưu tiên Key đang chọn; ở chế độ Code Pro ưu tiên não lớn (Flash -> Groq 120B -> OpenRouter 1M -> Gemini Lite).
    """
    active_pid = get_active_provider()
    has_image = _has_inline_image(messages_payload)
    long_file = (not has_image) and _needs_long_context(messages_payload)

    if has_image:
        fallback_order = ["gemini", "openrouter"]
        if active_pid != "gemini" and emit:
            emit({
                "type": "model_switch",
                "model": "Google Gemini (Vision)",
                "code": 0,
                "message": "🖼️ Phát hiện ảnh/camera → tự động dùng Google Gemini Vision (nhanh & đọc ảnh nét)..."
            })
    elif long_file and active_pid == "groq":
        fallback_order = ["gemini", "openrouter", "groq"]
        if emit:
            emit({
                "type": "model_switch",
                "model": "Google Gemini (Đọc tệp dài)",
                "code": 0,
                "message": "📄 Phát hiện tệp/nội dung dài → tự động dùng Google Gemini / OpenRouter 1M (đọc trọn vẹn không bị cắt)..."
            })
    else:
        default_fallbacks = ["gemini", "openrouter", "groq"]
        fallback_order = [active_pid] + [p for p in default_fallbacks if p != active_pid] if active_pid in PROVIDERS else ["gemini", "groq", "openrouter"]

    # Chế độ Code Pro (không có ảnh / file quá dài): ưu tiên "Não lớn trước, Não nhỏ sau"
    # Gemini Flash -> Groq 120B (reasoning high) -> OpenRouter 1M (Nemotron/ToolCall/Flint) -> Gemini Lite (Thinking)
    auto_deep = _is_complex_task(messages_payload, turn=turn)
    if auto_deep and temperature_override is None:
        temperature_override = 0.2
    is_pro_text = False
    pro_plan = [(pid, OPENROUTER_VISION_MODELS if (has_image and pid == "openrouter") else None) for pid in fallback_order]

    last_err = None
    for idx, (pid, m_override) in enumerate(pro_plan):
        if cancel_event is not None and cancel_event.is_set():
            return {"cancelled": True, "error": "Đã hủy theo yêu cầu."}
        if idx > 0 and emit:
            msg_sw = (
                "🧠 Chế độ Code Pro: Gemini Flash hết hạn mức → tự chuyển sang Groq 120B (suy luận sâu)..."
                if (is_pro_text and pid == "groq")
                else f"Nguồn chính tạm hết hạn mức, tự động dùng dự phòng: {PROVIDERS[pid]['name']}..."
            )
            emit({
                "type": "model_switch",
                "model": PROVIDERS[pid]["name"],
                "code": 429,
                "message": msg_sw
            })
        ptype = PROVIDERS[pid]["type"]
        if ptype == "openai":
            res = call_openai_compat(
                pid,
                messages_payload,
                use_tools=use_tools,
                emit=emit,
                cancel_event=cancel_event,
                turn=turn,
                models_override=m_override,
                temperature_override=temperature_override
            )
        elif ptype == "anthropic":
            res = _call_anthropic_native(
                pid,
                messages_payload,
                use_tools=use_tools,
                emit=emit,
                cancel_event=cancel_event,
                turn=turn,
                temperature_override=temperature_override
            )
        else:
            res = _call_gemini_native(
                messages_payload,
                use_tools=use_tools,
                emit=emit,
                cancel_event=cancel_event,
                turn=turn,
                models_override=m_override,
                temperature_override=temperature_override
            )

        if res and ("candidates" in res or res.get("cancelled")):
            return res
        last_err = res

    return last_err or {"error": "Tất cả các Key đều đang bận hoặc hết hạn ngạch."}


def _call_anthropic_native(provider_id, messages_payload, use_tools=True, emit=None, cancel_event=None, turn=1, temperature_override=None):
    """Adapter gốc cho Anthropic Claude (sk-ant-...) hỗ trợ đầy đủ tool_use."""
    prov = PROVIDERS[provider_id]
    api_key = prov["api_key"]
    url = prov["url"]
    is_pro = (get_agent_mode() == "pro")

    anth_msgs = []
    call_idx = 0
    pending_ids = []
    for msg in messages_payload:
        role = msg.get("role", "user")
        parts = msg.get("parts", []) or []
        if role == "model":
            blocks = []
            pending_ids = []
            for p in parts:
                if p.get("thought"):
                    continue
                if "text" in p and p["text"]:
                    blocks.append({"type": "text", "text": str(p["text"])})
                elif "functionCall" in p:
                    fc = p["functionCall"]
                    call_idx += 1
                    cid = fc.get("id") or f"toolu_{call_idx}"
                    pending_ids.append(cid)
                    blocks.append({"type": "tool_use", "id": cid, "name": fc["name"], "input": fc.get("args", {}) or {}})
            if blocks:
                anth_msgs.append({"role": "assistant", "content": blocks})
        else:
            fresps = [p["functionResponse"] for p in parts if "functionResponse" in p]
            if fresps:
                blocks = []
                for i, fr in enumerate(fresps):
                    cid = pending_ids[i] if i < len(pending_ids) else f"toolu_{i + 1}"
                    r_obj = fr.get("response", {})
                    if isinstance(r_obj, dict) and "result" in r_obj:
                        r_obj = r_obj["result"]
                    blocks.append({"type": "tool_result", "tool_use_id": cid, "content": json.dumps(r_obj, ensure_ascii=False) if not isinstance(r_obj, str) else r_obj})
                anth_msgs.append({"role": "user", "content": blocks})
                pending_ids = []
            else:
                txt = "\n".join(str(p.get("text", "")) for p in parts if "text" in p and p.get("text")).strip()
                anth_msgs.append({"role": "user", "content": txt or " "})

    anth_tools = []
    if use_tools:
        for d in TOOLS_DECLARATION[0].get("function_declarations", []):
            anth_tools.append({
                "name": d["name"],
                "description": d.get("description", ""),
                "input_schema": _lowercase_schema(d.get("parameters", {"type": "object", "properties": {}}))
            })

    last_err = "Không thể kết nối Anthropic"
    for model_name in prov["models"]:
        if cancel_event is not None and cancel_event.is_set():
            return {"cancelled": True, "error": "Đã hủy theo yêu cầu."}
        if emit:
            emit({"type": "thinking", "turn": turn, "model": model_name, "message": f"Đang phân tích (Claude: {model_name})..."})
        body = {
            "model": model_name,
            "max_tokens": 4096,
            "temperature": temperature_override if temperature_override is not None else (0.1 if is_pro else 0.3),
            "system": get_system_instruction(messages_payload),
            "messages": anth_msgs
        }
        if anth_tools:
            body["tools"] = anth_tools
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "User-Agent": "Antigravity-FreeAI/2.0"
        }, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
                rj = json.loads(r.read().decode("utf-8"))
            out_parts = []
            for blk in (rj.get("content") or []):
                if blk.get("type") == "text" and blk.get("text"):
                    out_parts.append({"text": blk["text"]})
                elif blk.get("type") == "tool_use":
                    out_parts.append({"functionCall": {"id": blk.get("id", ""), "name": blk.get("name", ""), "args": blk.get("input", {}) or {}}})
            usage = rj.get("usage") or {}
            tokens = (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
            quota_tracker.record_success(model_name, tokens, provider_id=provider_id)
            return {"candidates": [{"content": {"role": "model", "parts": out_parts}}], "usageMetadata": {"totalTokenCount": tokens}}
        except urllib.error.HTTPError as e:
            last_err = f"Anthropic HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:160]}"
            continue
        except Exception as ex:
            last_err = f"Anthropic lỗi kết nối: {str(ex)[:120]}"
            continue
    return {"error": last_err}


def _call_gemini_native(messages_payload, use_tools=True, emit=None, cancel_event=None, turn=1, models_override=None, temperature_override=None):
    global CURRENT_KEY_IDX, CURRENT_MODEL_IDX

    is_pro = (get_agent_mode() == "pro")
    target_models = models_override if models_override else MODELS
    body_dict = {
        "contents": messages_payload,
        "system_instruction": {
            "parts": [{"text": get_system_instruction(messages_payload)}]
        },
        "generationConfig": {
            "temperature": temperature_override if temperature_override is not None else (0.1 if is_pro else 0.3),
            "maxOutputTokens": 24576 if is_pro else 16384,
            "thinkingConfig": {
                "thinkingBudget": 4096 if is_pro else 1024
            }
        }
    }
    if use_tools:
        body_dict["tools"] = TOOLS_DECLARATION

    body_bytes = json.dumps(body_dict).encode("utf-8")
    total_keys = len(API_KEYS)
    tried_this_call = set()

    for ignore_cooldown in (False,):
        now = time.time()
        for k_step in range(total_keys):
            if cancel_event is not None and cancel_event.is_set():
                return {"cancelled": True, "error": "Đã hủy theo yêu cầu."}
            with _API_LOCK:
                k_idx = (CURRENT_KEY_IDX + k_step) % total_keys
            api_key = API_KEYS[k_idx]

            for m_idx, model_name in enumerate(target_models):
                if cancel_event is not None and cancel_event.is_set():
                    return {"cancelled": True, "error": "Đã hủy theo yêu cầu."}
                attempt_key = (k_idx, model_name)
                if attempt_key in tried_this_call:
                    continue
                if not ignore_cooldown and now < MODEL_COOLDOWN.get(model_name, 0):
                    continue
                tried_this_call.add(attempt_key)

                if emit:
                    emit({
                        "type": "thinking",
                        "turn": turn,
                        "model": model_name,
                        "message": f"Đang phân tích ({model_name})..."
                    })

                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                req = urllib.request.Request(
                    url,
                    data=body_bytes,
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                try:
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        res_json = json.loads(resp.read().decode("utf-8"))
                        with _API_LOCK:
                            CURRENT_KEY_IDX = k_idx
                            CURRENT_MODEL_IDX = m_idx
                            MODEL_COOLDOWN.pop(model_name, None)
                        tokens = res_json.get("usageMetadata", {}).get("totalTokenCount", 0)
                        quota_tracker.record_success(model_name, tokens, provider_id="gemini")
                        return res_json
                except urllib.error.HTTPError as e:
                    err_body = e.read().decode("utf-8", errors="ignore")
                    if e.code in (400, 403, 404, 429, 503):
                        if e.code == 429:
                            MODEL_COOLDOWN[model_name] = time.time() + 180
                            quota_tracker.mark_exhausted(model_name)
                        elif e.code == 404:
                            MODEL_COOLDOWN[model_name] = time.time() + 3600
                            quota_tracker.mark_exhausted(model_name)
                        else:
                            MODEL_COOLDOWN[model_name] = time.time() + 90
                        if emit:
                            emit({
                                "type": "model_switch",
                                "model": model_name,
                                "code": e.code,
                                "message": f"Model {model_name} trả về mã {e.code}, đang tự động chuyển model dự phòng..."
                            })
                        continue
                    return {"error": f"HTTP {e.code}: {err_body}"}
                except Exception as ex:
                    MODEL_COOLDOWN[model_name] = time.time() + 90
                    if emit:
                        emit({
                            "type": "model_switch",
                            "model": model_name,
                            "code": 0,
                            "message": f"Lỗi kết nối {model_name} ({str(ex)[:60]}), đang thử model khác..."
                        })
                    continue

    return {"error": "Tất cả các Model và API Key đều đang bận hoặc hết hạn ngạch. Vui lòng thử lại sau giây lát!"}


# ----------------- AUTONOMOUS EVENT-DRIVEN AGENT LOOP -----------------
def _extract_last_user_text(turn_messages):
    for m in reversed(turn_messages or []):
        if m.get("role") == "user":
            texts = [str(p.get("text", "")) for p in (m.get("parts") or []) if isinstance(p, dict) and "text" in p]
            joined = "\n".join(t for t in texts if t).strip()
            if joined:
                return joined
    return ""


_TOOLKIT_NOTE = (
    "\n\n[SỔ TAY LỆNH CÓ SẴN — DÙNG ĐÚNG 1 LỆNH, ĐỪNG MÒ CODE]\n"
    "- Két sắt: `vault-show [mục]` (tự che token). Free AI: `ai status|restart|backup <tên>|restore|log`.\n"
    "- Thông báo Android: `agy-notify post -t <tiêu đề> -m <nội dung>`. Server: `ssh server \"lệnh\"` (đã có key, không cần mật khẩu).\n"
    "- Terminal gốc Antigravity: nút nổi `>_` (máy không có phím Ctrl). Cài gói: `pkg install <gói>` (không `-y`).\n"
    "- Cùng 1 tệp: đọc 1 lần cả đoạn cần dùng, KHÔNG đọc lại nhiều lần theo từng khúc nhỏ; gộp lệnh để ít bước nhất.\n"
)

_LEARN_RX = re.compile(r"(lưu\s+(mãi\s+mãi|vĩnh\s+viễn|vào\s+(bộ\s+nhớ|trí\s+nhớ))|ghi\s+nhớ|nhớ\s+(mãi|kỹ|luôn)|từ\s+nay\s+(về\s+sau\s+)?(đừng|không|phải|luôn))", re.IGNORECASE)


def _auto_learn_from_user(text):
    """Người dùng ra lệnh 'lưu mãi mãi / ghi nhớ / từ nay đừng...' -> tự lưu bài học, không phụ thuộc việc model có nhớ gọi save_lesson."""
    try:
        t = re.sub(r"\s+", " ", str(text or "")).strip()
        if len(t) < 12 or len(t) > 400 or not _LEARN_RX.search(t):
            return None
        return append_lesson("[Chú Cuội dặn] " + t)
    except Exception:
        return None


def run_agent_turn(turn_messages, emit=None, cancel_event=None, max_turns=MAX_TOOL_TURNS, session_id="default", max_auto_continues=4):
    """
    Autonomous Execution Engine:
    PLAN -> EXECUTE -> OBSERVE -> VERIFY -> REPAIR -> CONTINUE.
    - Hỗ trợ chạy song song (ThreadPoolExecutor) cho các công cụ chỉ đọc độc lập.
    - Tự động tiếp tục khi AI dừng non (chỉ báo kế hoạch / hỏi xác nhận lặp) hoặc bước trước bị lỗi.
    - Tự động ẩn token/mật khẩu trong kết quả trả về và sự kiện Timeline.
    Trả về dict: {reply, steps, elapsed, cancelled, quota_info, auto_continues}
    """
    from concurrent.futures import ThreadPoolExecutor

    started = time.time()
    run_id = f"run_{int(started * 1000)}_{os.urandom(2).hex()}"
    steps = []
    final_reply = ""
    step_counter = 0
    was_cancelled = False
    auto_continues_used = 0
    last_finish_reason = ""
    seen_tool_calls = {}
    read_cache = {}
    last_user_text = _extract_last_user_text(turn_messages)
    _auto_learn_from_user(last_user_text)

    def _emit(payload):
        if emit:
            payload.setdefault("ts", round(time.time() - started, 2))
            try:
                emit(payload)
            except Exception:
                pass

    def _classify_status(tool_res, tname="", targs=None):
        st = "done"
        rc = None
        cancelled_flag = False
        if isinstance(tool_res, dict):
            if tool_res.get("cancelled"):
                st = "cancelled"
                cancelled_flag = True
            elif tool_res.get("timed_out"):
                st = "timeout"
            elif tool_res.get("error"):
                st = "error"
            elif "exit_code" in tool_res and tool_res["exit_code"] not in (0, None):
                st = "error"
            elif grounding_validator._is_scan_or_net_command({"tool": tname, "args": targs or {}}) and "stdout" in tool_res and not str(tool_res.get("stdout", "")).strip():
                st = "error"
            rc = tool_res.get("exit_code")
        return st, rc, cancelled_flag

    for turn in range(1, max_turns + 1):
        if cancel_event is not None and cancel_event.is_set():
            was_cancelled = True
            break

        _active_pid = get_active_provider()
        _active_mod = (PROVIDERS.get(_active_pid, {}).get("models") or [""])[0]
        turn_messages, _ctx_usage = context_engine.prepare_payload_for_model(
            turn_messages,
            model_name=_active_mod,
            provider_id=_active_pid,
        )
        resp = call_gemini(turn_messages, use_tools=True, emit=_emit, cancel_event=cancel_event, turn=turn)
        if resp and resp.get("cancelled"):
            was_cancelled = True
            break
        if not resp or "candidates" not in resp:
            err_msg = resp.get("error", "Lỗi phản hồi từ Gemini API") if isinstance(resp, dict) else "Lỗi phản hồi"
            final_reply = f"⚠️ {err_msg}"
            _emit({"type": "error", "message": err_msg})
            break

        candidate = resp["candidates"][0]
        finish_reason = str(candidate.get("finishReason") or "")
        last_finish_reason = finish_reason
        model_parts = candidate.get("content", {}).get("parts", []) or []
        if model_parts:
            turn_messages.append({"role": "model", "parts": model_parts})

        fc_parts = [p["functionCall"] for p in model_parts if "functionCall" in p]
        has_tool_call = bool(fc_parts)
        turn_text_chunks = []

        for part in model_parts:
            if part.get("thought"):
                continue
            if "text" in part and part["text"].strip():
                txt = secret_redactor.redact_text(part["text"].strip())
                turn_text_chunks.append(txt)
                if has_tool_call:
                    _emit({"type": "assistant_note", "turn": turn, "text": txt})

        turn_text = "\n".join(turn_text_chunks).strip()
        if turn_text:
            final_reply += turn_text + "\n"

        if not has_tool_call and not turn_text and finish_reason in ("MALFORMED_FUNCTION_CALL", "MAX_TOKENS"):
            if auto_continues_used < max_auto_continues and turn < max_turns:
                auto_continues_used += 1
                _emit({
                    "type": "assistant_note",
                    "turn": turn,
                    "text": f"⚠️ Lượt gọi tool bị ngắt ({finish_reason}) — tự động chia nhỏ và thử lại (#{auto_continues_used})..."
                })
                turn_messages.append({
                    "role": "user",
                    "parts": [{"text": (
                        f"[HỆ THỐNG KHÔI PHỤC] Lệnh gọi công cụ trước vừa bị API ngắt với lỗi `{finish_reason}` "
                        "(thường do gọi `write_file` nội dung quá dài hoặc escape JSON lỗi). "
                        "Hãy gọi `write_file` từng file gọn gàng, sạch sẽ (tách riêng `index.html`, `style.css`, `app.js` mỗi lượt 1 file) và tránh chuỗi JSON quá lớn."
                    )}]
                })
                continue

        tool_results_parts = []

        if has_tool_call:
            # Kiểm tra xem có thể chạy song song an toàn không (chỉ khi >=2 lệnh và TẤT CẢ đều là read-only)
            can_parallel = (len(fc_parts) >= 2) and all(loop_controller.is_parallel_safe(fc.get("name", "")) for fc in fc_parts)

            if can_parallel:
                call_specs = []
                for fc in fc_parts:
                    step_counter += 1
                    sid = f"step_{step_counter}"
                    tname = fc["name"]
                    targs = fc.get("args", {}) or {}
                    lbl = describe_tool_action(tname, targs)
                    call_specs.append((step_counter, sid, tname, targs, lbl))
                    _emit({
                        "type": "tool_start",
                        "step_id": sid,
                        "step_index": step_counter,
                        "turn": turn,
                        "tool": tname,
                        "label": lbl,
                        "args": secret_redactor.redact_obj(targs)
                    })

                def _run_one(spec):
                    _, sid, tname, targs, _ = spec
                    t0 = time.time()
                    res = execute_tool(tname, targs, emit=_emit, step_id=sid, cancel_event=cancel_event, session_id=session_id)
                    return res, round(time.time() - t0, 1)

                with ThreadPoolExecutor(max_workers=min(4, len(call_specs))) as pool:
                    futures = [pool.submit(_run_one, sp) for sp in call_specs]
                    results_list = [f.result() for f in futures]

                for (s_idx, sid, tname, targs, lbl), (tool_res, step_elapsed) in zip(call_specs, results_list):
                    status, exit_code, c_flag = _classify_status(tool_res)
                    if c_flag:
                        was_cancelled = True
                    safe_res = secret_redactor.redact_obj(tool_res)
                    steps.append({
                        "step_id": sid,
                        "tool": tname,
                        "label": lbl,
                        "args": secret_redactor.redact_obj(targs),
                        "result": safe_res,
                        "status": status,
                        "elapsed": step_elapsed,
                        "exit_code": exit_code
                    })
                    _emit({
                        "type": "tool_end",
                        "step_id": sid,
                        "step_index": s_idx,
                        "tool": tname,
                        "label": lbl,
                        "status": status,
                        "elapsed": step_elapsed,
                        "exit_code": exit_code,
                        "result": safe_res
                    })
                    tool_results_parts.append({
                        "functionResponse": {
                            "name": tname,
                            "response": {"result": safe_res}
                        }
                    })
            else:
                for fc in fc_parts:
                    if cancel_event is not None and cancel_event.is_set():
                        was_cancelled = True
                        break
                    step_counter += 1
                    sid = f"step_{step_counter}"
                    tname = fc["name"]
                    targs = fc.get("args", {}) or {}
                    lbl = describe_tool_action(tname, targs)

                    _emit({
                        "type": "tool_start",
                        "step_id": sid,
                        "step_index": step_counter,
                        "turn": turn,
                        "tool": tname,
                        "label": lbl,
                        "args": secret_redactor.redact_obj(targs)
                    })

                    sig = (tname, json.dumps(targs, sort_keys=True, ensure_ascii=False))
                    seen_tool_calls[sig] = seen_tool_calls.get(sig, 0) + 1
                    t0 = time.time()
                    _is_ro_tool = tname in ("read_file", "grep_search", "list_dir", "find_files")
                    if _is_ro_tool and sig in read_cache and seen_tool_calls[sig] == 2:
                        tool_res = dict(read_cache[sig]) if isinstance(read_cache[sig], dict) else {"result": read_cache[sig]}
                        tool_res["_cached_note"] = "Kết quả hợp lệ vừa đọc ở bước trước (không cần đọc lại cùng phạm vi)."
                    elif seen_tool_calls[sig] >= (2 if tname in ("read_file", "grep_search", "list_dir", "web_search") else 3):
                        tool_res = {
                            "error": f"LOOP_GUARD: Công cụ '{tname}' với cùng tham số đã bị gọi lặp lại {seen_tool_calls[sig]} lần. Dừng lặp và đổi phương án hoặc kết luận từ dữ liệu đã có.",
                            "loop_blocked": True
                        }
                    else:
                        tool_res = execute_tool(
                            tname,
                            targs,
                            emit=_emit,
                            step_id=sid,
                            cancel_event=cancel_event,
                            session_id=session_id
                        )
                        if _is_ro_tool and isinstance(tool_res, dict) and not tool_res.get("error"):
                            read_cache[sig] = tool_res
                        elif tname in ("edit_file", "write_file", "run_command"):
                            read_cache.clear()
                    step_elapsed = round(time.time() - t0, 1)
                    status, exit_code, c_flag = _classify_status(tool_res, tname, targs)
                    if c_flag:
                        was_cancelled = True
                    safe_res = secret_redactor.redact_obj(tool_res)

                    steps.append({
                        "step_id": sid,
                        "tool": tname,
                        "label": lbl,
                        "args": secret_redactor.redact_obj(targs),
                        "result": safe_res,
                        "status": status,
                        "elapsed": step_elapsed,
                        "exit_code": exit_code
                    })
                    _emit({
                        "type": "tool_end",
                        "step_id": sid,
                        "step_index": step_counter,
                        "tool": tname,
                        "label": lbl,
                        "status": status,
                        "elapsed": step_elapsed,
                        "exit_code": exit_code,
                        "result": safe_res
                    })
                    tool_results_parts.append({
                        "functionResponse": {
                            "name": tname,
                            "response": {"result": safe_res}
                        }
                    })
                    if isinstance(tool_res, dict) and tool_res.get("needs_authorization"):
                        _pend = tool_res.get("pending_request") or {}
                        if _pend.get("project_root"):
                            _pstr = ", ".join(_pend.get("permissions") or [])
                            final_reply = (
                                "🔒 **Cần Chú Cuội đồng ý trước khi thao tác vào Documents**\n\n"
                                f"- **Dự án:** `{_pend['project_root']}`\n"
                                f"- **Quyền đề nghị:** `{_pstr}`\n"
                                f"- **Thao tác đang chờ:** `{tname}` → `{_pend.get('target', '')}`\n\n"
                                "Em đã dừng lại và **không tự ý ghi sang thư mục khác**. "
                                "Chú Cuội chỉ cần nhắn **`đồng ý`** để em mở quyền đúng dự án này và làm tiếp ngay (hoặc **`từ chối`** để hủy) ạ."
                            )
                        else:
                            final_reply = (
                                f"{tool_res.get('error', '🔒 Thao tác cần Chú Cuội xác nhận quyền workspace.')}\n\n"
                                "Em đã dừng lại, không tự ý làm sang thư mục khác. Chú Cuội chỉ định rõ dự án hoặc xác nhận giúp em nhé."
                            )
                        was_auth_blocked = True
                        break

        if was_cancelled:
            break
        if locals().get("was_auth_blocked"):
            break

        if has_tool_call:
            turn_messages.append({"role": "user", "parts": tool_results_parts})
        else:
            # AUTONOMOUS GATE: kiểm tra xem AI có dừng non (chỉ báo kế hoạch / xin xác nhận / lỗi chưa sửa / còn bước chưa xong) không
            active_t = task_state.get_active_task(session_id)
            should_cont, directive = loop_controller.evaluate_stop(
                last_user_text,
                turn_text,
                steps,
                active_task=active_t,
                auto_continues_used=auto_continues_used,
                max_auto_continues=max_auto_continues
            )
            if should_cont and turn < max_turns:
                auto_continues_used += 1
                _emit({
                    "type": "assistant_note",
                    "turn": turn,
                    "text": f"⚙️ Vòng tự chủ #{auto_continues_used}: tự động tiếp tục thực thi / sửa lỗi..."
                })
                # Không giữ lại câu kế hoạch/hỏi xác nhận dừng non vào câu trả lời cuối cùng
                final_reply = ""
                turn_messages.append({"role": "user", "parts": [{"text": directive}]})
                continue
            break

    if was_cancelled:
        if not final_reply.strip():
            final_reply = "⏹️ Đã dừng tác vụ theo yêu cầu."
        else:
            final_reply = final_reply.strip() + "\n\n⏹️ *(Tác vụ đã được dừng theo yêu cầu)*"
    elif not final_reply.strip() and steps:
        _emit({
            "type": "thinking",
            "turn": max_turns + 1,
            "model": quota_tracker.active_model,
            "message": "Đang tổng hợp kết quả cuối cùng..."
        })
        turn_messages.append({
            "role": "user",
            "parts": [{"text": "Dựa vào kết quả các công cụ vừa chạy ở trên, hãy tổng hợp ngắn gọn và chính xác: đã thực thi gì, kết quả kiểm chứng thực tế ra sao."}]
        })
        resp = call_gemini(turn_messages, use_tools=False, emit=_emit, cancel_event=cancel_event, turn=max_turns + 1)
        if resp and "candidates" in resp:
            cand = resp["candidates"][0]
            for p in cand.get("content", {}).get("parts", []):
                if not p.get("thought") and "text" in p and p["text"].strip():
                    final_reply += secret_redactor.redact_text(p["text"]) + "\n"

    grounded_facts = None
    grounding_enforced = False
    if not was_cancelled and steps:
        grounded_facts = grounding_validator.extract_facts_from_steps(steps, run_id=run_id)
        val = grounding_validator.validate_reply(final_reply, grounded_facts, user_text=last_user_text)
        if not val["valid"]:
            grounding_enforced = True
            _emit({
                "type": "assistant_note",
                "turn": max_turns + 2,
                "text": f"🛡️ Kiểm chứng Grounding phát hiện vi phạm ({len(val['violations'])} mục) — đang tạo lại báo cáo chuẩn facts..."
            })
            facts_view = {
                "run_id": run_id,
                "ips": grounded_facts["ips"],
                "macs": grounded_facts["macs"],
                "ports": grounded_facts["ports"],
                "scanned_subnets": grounded_facts["scanned_subnets"],
                "succeeded_count": grounded_facts["succeeded_count"],
                "all_failed": grounded_facts["all_failed"],
                "permission_restricted": grounded_facts["permission_restricted"],
                "failed_steps": grounded_facts["failed_steps"] if grounded_facts["all_failed"] else []
            }
            regen_prompt = (
                "[GROUNDING POST-VALIDATOR — BẮT BUỘC VIẾT LẠI]\n"
                f"Câu trả lời trước bị chặn vì vi phạm: {'; '.join(val['violations'])}\n"
                f"GROUNDED FACTS (lượt {run_id}): {json.dumps(facts_view, ensure_ascii=False)}\n"
                "Yêu cầu: Viết lại câu trả lời ngắn gọn, dứt khoát và ĐẦY ĐỦ dữ liệu thật.\n"
                "- Nếu `all_failed=false` (đã có bước chạy thành công ở trên): BẮT BUỘC GIỮ NGUYÊN đầy đủ kết quả thật từ các bước đã thành công (ví dụ trạng thái Home Assistant, công tắc, cảm biến, dữ liệu API/file) — CHỈ sửa đúng lỗi vi phạm ở trên, KHÔNG được xóa báo cáo hay ghi FAILED chỉ vì có 1 lệnh nháp trước đó lỗi!\n"
                "- Nếu `all_failed=true`: báo rõ FAILED kèm lỗi thật (nếu `permission_restricted=true` nêu rõ bị Android/OS chặn quyền, KHÔNG nói mạng trống), KHÔNG liệt kê IP/thiết bị.\n"
                "- Với quét mạng mà IP không có vendor/tên thật trong raw output thì ghi `chưa xác định`. CẤM tự gán nhãn thiết bị ngoài raw output. CẤM kết luận lỗ hổng/lộ WAN khi chưa kiểm chứng. CẤM xin lỗi dài dòng hay nói 'lanh chanh'."
            )
            regen_msgs = list(turn_messages) + [{"role": "user", "parts": [{"text": regen_prompt}]}]
            regen_resp = call_gemini(
                regen_msgs,
                use_tools=False,
                emit=_emit,
                cancel_event=cancel_event,
                turn=max_turns + 2,
                temperature_override=0.0
            )
            regen_text = ""
            if regen_resp and "candidates" in regen_resp:
                for p in regen_resp["candidates"][0].get("content", {}).get("parts", []):
                    if not p.get("thought") and "text" in p and p["text"].strip():
                        regen_text += secret_redactor.redact_text(p["text"]) + "\n"
            regen_text = regen_text.strip()
            val2 = grounding_validator.validate_reply(regen_text, grounded_facts, user_text=last_user_text) if regen_text else {"valid": False}
            if regen_text and val2["valid"]:
                final_reply = regen_text
            else:
                # Hard fail-closed: LLM vẫn vi phạm -> thay thế bằng báo cáo thuần facts 100% từ raw output!
                final_reply = grounding_validator.build_fail_closed_fallback(grounded_facts)

    total_elapsed = round(time.time() - started, 1)
    q_info = quota_tracker.get_info()
    import re as _re
    cleaned_reply = _re.sub(r"\n?\[Bộ nhớ thao tác vừa chạy:[^\]]*\]\s*", "", final_reply).strip()
    if not cleaned_reply:
        _act_end = task_state.get_active_task(session_id)
        _pend_end = [s for s in (_act_end.get("steps", []) if _act_end else []) if s.get("status") not in ("done", "skipped")]
        if _pend_end:
            _reason_note = f" (lý do API: `{last_finish_reason}`)" if last_finish_reason and last_finish_reason != "STOP" else ""
            cleaned_reply = (
                f"⚠️ **Chưa hoàn thành** — còn **{len(_pend_end)}/{len(_act_end.get('steps', []))} bước** chưa xong{_reason_note}. "
                f"Bước kế tiếp: *{_pend_end[0].get('title', '')}*. Chú Cuội bấm **Tiếp tục** để em chạy nốt ạ."
            )
        elif last_finish_reason and last_finish_reason != "STOP":
            cleaned_reply = f"⚠️ Model bị gián đoạn khi tạo phản hồi (`{last_finish_reason}`). Chú Cuội thử gửi lại hoặc yêu cầu chia nhỏ bước nhé."
        else:
            cleaned_reply = "Đã hoàn thành."

    return {
        "run_id": run_id,
        "reply": secret_redactor.redact_text(cleaned_reply),
        "steps": steps,
        "elapsed": total_elapsed,
        "cancelled": was_cancelled,
        "quota_info": q_info,
        "auto_continues": auto_continues_used,
        "grounding_enforced": grounding_enforced,
        "grounded_facts": {
            "run_id": run_id,
            "ips": grounded_facts["ips"],
            "macs": grounded_facts["macs"],
            "ports": grounded_facts["ports"],
            "scanned_subnets": grounded_facts["scanned_subnets"],
            "all_failed": grounded_facts["all_failed"],
            "permission_restricted": grounded_facts["permission_restricted"],
            "failed_count": len(grounded_facts["failed_steps"])
        } if grounded_facts else None
    }


# ----------------- NATIVE ANDROID NOTIFICATION (agy-notify) -----------------
def _clean_notif_text(text, max_len=160):
    if not text:
        return "Đã hoàn thành công việc!"
    import re
    s = re.sub(r"```[\s\S]*?```", " ", str(text))
    s = re.sub(r"[*_#`<>]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        s = s[:max_len - 3].rstrip() + "..."
    return s or "Đã hoàn thành công việc!"


def send_android_notification(title, content, open_url="http://localhost:5000/", tag=None):
    """
    Gửi thông báo Android gốc (ưu tiên agy-notify của Antigravity, hỗ trợ --tag để bấm vào mở đúng đoạn chat).
    """
    import shutil
    clean_title = _clean_notif_text(title, max_len=64)
    clean_body = _clean_notif_text(content, max_len=180)

    # Ưu tiên thông báo native của Antigravity (agy-notify) khi chạy trong com.agy
    agy_notify = shutil.which("agy-notify")
    if not agy_notify:
        prefix = os.environ.get("PREFIX", "")
        if prefix:
            cand_agy = os.path.join(prefix, "bin", "agy-notify")
            if os.path.exists(cand_agy):
                agy_notify = cand_agy
    if not agy_notify and os.path.exists("/data/user/0/com.agy/files/usr/bin/agy-notify"):
        agy_notify = "/data/user/0/com.agy/files/usr/bin/agy-notify"
    if agy_notify:
        try:
            cmd_agy = [agy_notify, "post", "-t", clean_title, "-m", clean_body, "--channel", "agy_finished"]
            if tag:
                cmd_agy += ["--tag", str(tag)]
            else:
                cmd_agy += ["--tag", "free_ai:latest"]
            res = subprocess.run(cmd_agy, capture_output=True, text=True, timeout=15)
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "notify.log"), "a", encoding="utf-8") as _lf:
                    _lf.write("%s rc=%s tag=%s title=%s err=%s\n" % (time.strftime("%H:%M:%S"), res.returncode, tag, clean_title[:30], (res.stderr or "")[:80].strip()))
            except Exception:
                pass
            if res.returncode == 0:
                return True
        except Exception as _e:
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "notify.log"), "a", encoding="utf-8") as _lf:
                    _lf.write("%s EXC %s\n" % (time.strftime("%H:%M:%S"), _e))
            except Exception:
                pass

    return False

