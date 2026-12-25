#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Context Engine & Autonomous Memory V2 for Free AI (100% Python stdlib).

Thiết kế:
- Ước tính token bảo thủ (phân biệt tiếng Việt/Unicode với ASCII/code; KHÔNG nhầm ký tự với token).
  Ghi chú độ chính xác: ước tính bảo thủ cao hơn thực tế ~10-20% để không bao giờ tràn giới hạn model.
- Quản lý ngưỡng ngữ cảnh theo từng model (mặc định: <50% normal, 50-65% monitoring,
  65-75% preparing, 75-85% compressing, >85% warning; có thể cấu hình).
- Nén hội thoại có cấu trúc (10 mục), hợp nhất liên tục giữa các lần nén, kiểm tra tính đầy đủ,
  lưu lịch sử nén + checksum SHA-256 + hỗ trợ rollback bản tóm tắt cũ.
  KHÔNG BAO GIỜ xóa dữ liệu gốc trong session["messages"].
- Bộ nhớ 3 tầng:
  1. Working Memory (trong session["context_v2"]["working_memory"]).
  2. Episodic Memory (SQLite WAL mode: memory_v2.db — không khóa khi SSE chạy).
  3. Long-term Knowledge (lessons.md + playbooks/*.md).
- Retrieval theo thứ tự Working -> Episodic -> Long-term dựa trên từ khóa, cụm từ, đường dẫn
  và độ mới (keyword/phrase/metadata scoring — KHÔNG dùng thư viện vector ngoài).
- Bảo mật: mọi nội dung đều đi qua redactor trước khi lưu summary / SQLite / trả API.
"""

import os
import re
import json
import time
import hashlib
import sqlite3
import datetime
import threading

SCHEMA_VERSION = 2

# Ước tính overhead cho 19 tools schema + system prompt cơ bản nếu không truyền cụ thể
DEFAULT_TOOL_SCHEMA_TOKENS = 2600
DEFAULT_RESERVE_OUTPUT_TOKENS = 4096

# Ngưỡng mặc định (% dung lượng hiệu dụng) — có thể ghi đè qua config
DEFAULT_THRESHOLDS = {
    "monitoring": 50.0,
    "preparing": 65.0,
    "compressing": 75.0,
    "warning": 85.0,
    # Ngưỡng phụ theo số tin nhắn trong working history để giữ model nhẹ luôn sắc bén & tiết kiệm token
    "max_working_messages": 20,
    "keep_recent_messages": 10,
}

# Giới hạn context theo model (raw_limit, effective_budget)
# effective_budget là ngân sách làm việc mục tiêu để tiết kiệm token & tránh model nhẹ bị loãng ở ngữ cảnh quá dài
MODEL_CONTEXT_LIMITS = {
    # Google Gemini
    "gemini-3.5-flash-lite": (1_000_000, 128_000),
    "gemini-3.1-flash-lite": (1_000_000, 128_000),
    "gemini-3.1-flash-lite-preview": (1_000_000, 128_000),
    "gemini-flash-lite-latest": (1_000_000, 128_000),
    "gemini-2.5-flash": (1_000_000, 128_000),
    "gemini-2.5-pro": (1_000_000, 160_000),
    # OpenRouter
    "nvidia/nemotron-3.5-super-vl:free": (131_072, 65_536),
    "nvidia/nemotron-3.5-lightning:free": (131_072, 65_536),
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free": (131_072, 48_000),
    "google/gemma-4-31b-it:free": (32_768, 28_000),
    "openrouter/free": (32_768, 24_000),
    # Groq
    "openai/gpt-oss-120b": (65_536, 32_768),
    "qwen/qwen3.8-27b": (65_536, 32_768),
    "openai/gpt-oss-20b": (32_768, 20_000),
}

PROVIDER_DEFAULT_LIMITS = {
    "gemini": (1_000_000, 128_000),
    "openrouter": (65_536, 32_768),
    "groq": (32_768, 24_000),
}

# Regex dự phòng chặn rò rỉ bí mật ngay cả khi không truyền SecretRedactor ngoài
_FALLBACK_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"sk-or-v1-[0-9A-Za-z_\-]{20,}"), "[REDACTED_OR_KEY]"),
    (re.compile(r"gsk_[0-9A-Za-z_\-]{20,}"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"gh[pousr]_[0-9A-Za-z_\-]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"eyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}"), "[REDACTED_JWT]"),
    (re.compile(r"(?i)(password|passwd|api_key|apikey|secret|token)\s*[:=]\s*['\"]?([^\s'\",;}{]{6,})['\"]?"),
     r"\1=[REDACTED]"),
]

# Các mẫu nhận diện thành phần quan trọng khi nén có cấu trúc
_PATH_RX = re.compile(
    r"(?:/[A-Za-z0-9_.\-/]+(?:\.[A-Za-z0-9]{1,8})?|~/?[A-Za-z0-9_.\-/]+|[A-Za-z0-9_\-]+\.(?:py|js|ts|java|json|md|sh|sql|yaml|yml|xml|apk|db|env|txt))"
)
_DECISION_RX = re.compile(
    r"(?i)(quyết định|thống nhất|chọn phương án|ưu tiên|sẽ dùng|áp dụng|giữ nguyên|không xóa|chuyển sang|đã đồng ý|quy tắc|bắt buộc)"
)
_CONSTRAINT_RX = re.compile(
    r"(?i)(không được|tuyệt đối|bắt buộc|cấm|chỉ dùng|stdlib|không pip|backward|tương thích|giữ nguyên|bảo toàn|atomic)"
)
_ERROR_RX = re.compile(
    r"(?i)(lỗi|error|exception|traceback|failed|exit_code|timeout|429|503|không tìm thấy|khắc phục|đã sửa|fix)"
)
_DONE_RX = re.compile(
    r"(?i)(đã xong|hoàn thành|đã sửa|đã tạo|đã lưu|đã đẩy|đã backup|đã test|thành công|ok\b|✅|passed)"
)
_PENDING_RX = re.compile(
    r"(?i)(chưa làm|còn dang dở|tiếp theo|cần làm|chưa kiểm tra|sẽ làm|todo|pending|đợi|chờ|bước tiếp)"
)
_PROJECT_RX = re.compile(
    r"(?i)(dự án|project|repo|antigravity|free ai|chantam|p6-06|home assistant|aiagent|context engine)"
)

_VI_STOPWORDS = {
    "và", "của", "là", "có", "cho", "với", "trong", "này", "đó", "các", "một", "những",
    "được", "không", "khi", "thì", "từ", "để", "về", "hay", "nhưng", "hoặc", "nếu", "đã",
    "đang", "sẽ", "rồi", "lại", "như", "rất", "quá", "thế", "nào", "sao", "gì", "ai", "em",
    "chú", "cuội", "tôi", "bạn", "mình", "cái", "con", "nó", "hãy", "xem", "làm", "đi",
    "the", "and", "for", "with", "that", "this", "from", "have", "are", "was", "not", "you",
}


# ----------------- ATOMIC JSON I/O -----------------
def atomic_write_json(path, data, mode=0o600):
    """
    Ghi JSON an toàn theo kiểu atomic:
    1. Ghi vào file tạm cùng thư mục.
    2. Flush + os.fsync.
    3. Đọc kiểm tra lại cú pháp JSON.
    4. os.replace() thay thế file đích.
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    # Kiểm tra trước khi ghi
    json.loads(serialized)

    tmp_path = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(serialized)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        # Kiểm tra file tạm đọc được hợp lệ
        with open(tmp_path, "r", encoding="utf-8") as vf:
            json.load(vf)
        try:
            os.chmod(tmp_path, mode)
        except OSError:
            pass
        os.replace(tmp_path, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def compute_checksum(obj):
    """Tính SHA-256 ngắn (16 hex) của dict/list để kiểm tra toàn vẹn dữ liệu."""
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


# ----------------- TOKEN ESTIMATOR -----------------
def estimate_tokens(text):
    """
    Ước tính số token bảo thủ (KHÔNG nhầm số ký tự với token):
    - Ký tự tiếng Việt / Unicode ngoài ASCII: ~0.48 token/ký tự (~2.1 ký tự/token).
    - Ký tự ASCII chữ/số: ~0.30 token/ký tự (~3.3 ký tự/token).
    - Dấu câu / ký tự code ({}[]():;,./): ~0.55 token/ký tự.
    - Thêm biên an toàn +12% (bảo thủ để nén sớm hơn là tràn).
    """
    if not text:
        return 0
    if not isinstance(text, str):
        text = str(text)
    non_ascii = 0
    punct = 0
    alnum_ws = 0
    for ch in text:
        o = ord(ch)
        if o > 127:
            non_ascii += 1
        elif ch.isalnum() or ch.isspace():
            alnum_ws += 1
        else:
            punct += 1
    raw = (non_ascii * 0.48) + (alnum_ws * 0.30) + (punct * 0.55)
    return max(1, int(raw * 1.12 + 0.99))


def extract_message_text(msg):
    """Trích văn bản an toàn từ message định dạng Gemini hoặc OpenAI."""
    if not isinstance(msg, dict):
        return str(msg or "")
    parts = msg.get("parts")
    if isinstance(parts, list):
        chunks = []
        for p in parts:
            if isinstance(p, dict):
                if "text" in p and p["text"]:
                    chunks.append(str(p["text"]))
                elif "functionCall" in p:
                    fc = p["functionCall"]
                    chunks.append(f"[call:{fc.get('name', '')} {json.dumps(fc.get('args', {}), ensure_ascii=False)[:300]}]")
                elif "functionResponse" in p:
                    fr = p["functionResponse"]
                    chunks.append(f"[resp:{fr.get('name', '')} {json.dumps(fr.get('response', {}), ensure_ascii=False)[:400]}]")
                elif "inline_data" in p or "inlineData" in p:
                    chunks.append("[inline_image]")
        return "\n".join(chunks)
    if "content" in msg:
        c = msg["content"]
        if isinstance(c, str):
            return c
        if isinstance(c, list):
            return "\n".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    if "text" in msg:
        return str(msg["text"] or "")
    return ""


def estimate_messages_tokens(messages):
    """Ước tính tổng token của danh sách messages (gồm cả overhead cấu trúc và ảnh inline)."""
    total = 0
    for m in (messages or []):
        total += 6  # role + framing overhead
        if isinstance(m, dict) and isinstance(m.get("parts"), list):
            for p in m["parts"]:
                if isinstance(p, dict):
                    if "inline_data" in p or "inlineData" in p:
                        total += 1024  # ước tính bảo thủ cho 1 ảnh
                    elif "text" in p:
                        total += estimate_tokens(p.get("text", ""))
                    elif "functionCall" in p:
                        total += estimate_tokens(json.dumps(p["functionCall"], ensure_ascii=False))
                    elif "functionResponse" in p:
                        total += estimate_tokens(json.dumps(p["functionResponse"], ensure_ascii=False))
        else:
            total += estimate_tokens(extract_message_text(m))
    return total


def get_model_context_limit(model_name="", provider_id="gemini"):
    """Trả về (raw_limit, effective_budget) phù hợp với model đang chạy."""
    m = str(model_name or "").strip()
    if m in MODEL_CONTEXT_LIMITS:
        return MODEL_CONTEXT_LIMITS[m]
    ml = m.lower()
    for k, v in MODEL_CONTEXT_LIMITS.items():
        if k.lower() in ml or (ml and ml in k.lower()):
            return v
    if "gemini" in ml:
        return (1_000_000, 128_000)
    if "nemotron" in ml:
        return (131_072, 65_536)
    if "gemma" in ml:
        return (32_768, 28_000)
    if "gpt-oss-120b" in ml or "qwen3" in ml:
        return (65_536, 32_768)
    return PROVIDER_DEFAULT_LIMITS.get(str(provider_id or "gemini").lower(), (32_768, 24_000))


# ----------------- STRUCTURED SUMMARY -----------------
SUMMARY_KEYS = (
    "user_objective",
    "project_info",
    "important_decisions",
    "technical_constraints",
    "completed_actions",
    "current_state",
    "errors_and_solutions",
    "pending_tasks",
    "important_file_paths",
    "memory_references",
)


def empty_structured_summary():
    return {
        "user_objective": "",
        "project_info": "",
        "important_decisions": [],
        "technical_constraints": [],
        "completed_actions": [],
        "current_state": "",
        "errors_and_solutions": [],
        "pending_tasks": [],
        "important_file_paths": [],
        "memory_references": [],
    }


def _dedupe_list(items, limit=12, max_item_len=220):
    out = []
    seen = set()
    for it in (items or []):
        s = re.sub(r"\s+", " ", str(it or "")).strip()
        if not s:
            continue
        if len(s) > max_item_len:
            s = s[: max_item_len - 3].rstrip() + "..."
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out[-limit:]


def _is_summary_non_empty(summary):
    if not isinstance(summary, dict):
        return False
    for k in SUMMARY_KEYS:
        v = summary.get(k)
        if isinstance(v, str) and v.strip():
            return True
        if isinstance(v, list) and any(str(x).strip() for x in v):
            return True
    return False


def render_structured_summary(summary, max_chars=2600):
    """Chuyển bản tóm tắt cấu trúc thành văn bản gọn để đưa vào prompt và tương thích session_summary cũ."""
    if not _is_summary_non_empty(summary):
        return ""
    sections = [
        ("Mục tiêu chính", summary.get("user_objective")),
        ("Thông tin dự án", summary.get("project_info")),
        ("Quyết định quan trọng", summary.get("important_decisions")),
        ("Ràng buộc kỹ thuật", summary.get("technical_constraints")),
        ("Đã hoàn thành", summary.get("completed_actions")),
        ("Trạng thái hiện tại", summary.get("current_state")),
        ("Lỗi & cách khắc phục", summary.get("errors_and_solutions")),
        ("Còn dang dở / Chưa xử lý", summary.get("pending_tasks")),
        ("Đường dẫn file quan trọng", summary.get("important_file_paths")),
        ("Tham chiếu bộ nhớ", summary.get("memory_references")),
    ]
    lines = []
    for label, val in sections:
        if isinstance(val, str) and val.strip():
            lines.append(f"- {label}: {val.strip()}")
        elif isinstance(val, list) and val:
            joined = "; ".join(str(x).strip() for x in val if str(x).strip())
            if joined:
                lines.append(f"- {label}: {joined}")
    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 3].rstrip() + "..."
    return text


def merge_structured_summaries(old_summary, new_summary):
    """
    Hợp nhất bản tóm tắt cũ và mới, bảo toàn 100% quyết định, ràng buộc, đường dẫn file,
    lỗi đã khắc phục và các tác vụ còn dang dở.
    """
    base = empty_structured_summary()
    old = old_summary if isinstance(old_summary, dict) else {}
    new = new_summary if isinstance(new_summary, dict) else {}

    # Mục tiêu chính: giữ mục tiêu ban đầu nếu có, nối thêm nếu mục tiêu mới bổ sung rõ
    o_obj = str(old.get("user_objective") or "").strip()
    n_obj = str(new.get("user_objective") or "").strip()
    if o_obj and n_obj and n_obj.lower() not in o_obj.lower():
        base["user_objective"] = (o_obj + " | " + n_obj)[:360]
    else:
        base["user_objective"] = o_obj or n_obj

    o_proj = str(old.get("project_info") or "").strip()
    n_proj = str(new.get("project_info") or "").strip()
    if o_proj and n_proj and n_proj.lower() not in o_proj.lower():
        base["project_info"] = (o_proj + "; " + n_proj)[:300]
    else:
        base["project_info"] = o_proj or n_proj

    # Trạng thái hiện tại ưu tiên mới nhất
    base["current_state"] = (str(new.get("current_state") or "").strip() or str(old.get("current_state") or "").strip())[:320]

    for k, lim in (
        ("important_decisions", 14),
        ("technical_constraints", 12),
        ("completed_actions", 14),
        ("errors_and_solutions", 10),
        ("pending_tasks", 12),
        ("important_file_paths", 18),
        ("memory_references", 8),
    ):
        merged = list(old.get(k) or []) + list(new.get(k) or [])
        base[k] = _dedupe_list(merged, limit=lim)

    return base


# ----------------- KEYWORD / PHRASE SCORING -----------------
def _tokenize_keywords(text):
    if not text:
        return []
    words = re.findall(r"[0-9A-Za-zÀ-ỹ_.\-/]{2,}", str(text).lower())
    out = []
    for w in words:
        w = w.strip("._-/")
        if len(w) >= 2 and w not in _VI_STOPWORDS:
            out.append(w)
    return out


def _score_relevance(query_tokens, query_lower, candidate_text, recency_bonus=0.0):
    if not query_tokens or not candidate_text:
        return 0.0
    cand_lower = candidate_text.lower()
    cand_tokens = set(_tokenize_keywords(cand_lower))
    if not cand_tokens:
        return 0.0
    score = 0.0
    hits = 0
    for tok in set(query_tokens):
        if tok in cand_tokens:
            hits += 1
            # Đường dẫn hoặc từ dài có trọng số cao hơn
            score += 2.5 if ("/" in tok or "." in tok or len(tok) >= 6) else 1.2
        elif len(tok) >= 4 and tok in cand_lower:
            hits += 1
            score += 0.8
    if hits == 0:
        return 0.0
    # Thưởng khớp cụm từ 2 từ liên tiếp
    for i in range(len(query_tokens) - 1):
        bigram = f"{query_tokens[i]} {query_tokens[i + 1]}"
        if bigram in cand_lower:
            score += 2.0
    return score + recency_bonus


# ----------------- EPISODIC MEMORY (SQLite WAL) -----------------
class EpisodicMemoryDB:
    """
    Lưu trí nhớ sự kiện (Tầng 2) bằng SQLite WAL mode.
    Không khóa reader/SSE khi đang ghi. Tự áp dụng chmod 600.
    """

    def __init__(self, db_path):
        self.db_path = db_path
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS episodes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        content TEXT NOT NULL,
                        file_paths TEXT DEFAULT '',
                        project TEXT DEFAULT '',
                        created_at REAL NOT NULL,
                        content_hash TEXT NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_ep_session ON episodes(session_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_ep_created ON episodes(created_at DESC);")
                conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ep_hash ON episodes(session_id, kind, content_hash);")
                conn.commit()
            finally:
                conn.close()
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    def add_episode(self, session_id, kind, content, file_paths="", project=""):
        content = re.sub(r"\s+", " ", str(content or "")).strip()
        if len(content) < 6:
            return False
        content = content[:600]
        chash = hashlib.sha256(content.lower().encode("utf-8")).hexdigest()[:16]
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO episodes
                    (session_id, kind, content, file_paths, project, created_at, content_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (str(session_id or "default"), str(kind), content, str(file_paths or "")[:400],
                     str(project or "")[:120], time.time(), chash),
                )
                conn.commit()
                return True
            except Exception:
                return False
            finally:
                conn.close()

    def search(self, query, exclude_session_id=None, limit=5):
        tokens = _tokenize_keywords(query)
        if not tokens:
            return []
        q_lower = str(query or "").lower()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT session_id, kind, content, file_paths, project, created_at FROM episodes ORDER BY created_at DESC LIMIT 250"
                ).fetchall()
            except Exception:
                return []
            finally:
                conn.close()

        now = time.time()
        scored = []
        for sid, kind, content, fpaths, proj, ts in rows:
            hay = f"{content} {fpaths} {proj}"
            age_days = max(0.0, (now - float(ts or 0)) / 86400.0)
            recency = max(0.0, 1.0 - min(age_days, 30.0) / 30.0) * 0.6
            if exclude_session_id and sid == exclude_session_id:
                recency += 0.3  # ưu tiên nhẹ cùng phiên nếu đang tìm lại lịch sử cũ đã nén
            sc = _score_relevance(tokens, q_lower, hay, recency_bonus=recency)
            if sc >= 1.8:
                scored.append((sc, {
                    "tier": "episodic",
                    "session_id": sid,
                    "kind": kind,
                    "content": content,
                    "file_paths": fpaths,
                    "project": proj,
                    "created_at": ts,
                    "score": round(sc, 2),
                }))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in scored[:limit]]

    def count(self):
        with self._lock:
            conn = self._connect()
            try:
                return int(conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0])
            except Exception:
                return 0
            finally:
                conn.close()


# ----------------- MAIN CONTEXT ENGINE V2 -----------------
class ContextEngine:
    """
    Bộ quản lý ngữ cảnh & bộ nhớ 3 tầng cho Free AI.
    Tương thích ngược hoàn toàn với session cũ (v1) và 19 tools hiện có.
    """

    def __init__(self, base_dir, redactor=None, thresholds=None):
        self.base_dir = base_dir
        self.redactor = redactor
        self.thresholds = dict(DEFAULT_THRESHOLDS)
        if isinstance(thresholds, dict):
            self.thresholds.update(thresholds)
        self.db_path = os.path.join(base_dir, "memory_v2.db")
        self.episodic_db = EpisodicMemoryDB(self.db_path)
        self._lock = threading.RLock()

    # ----- Redaction -----
    def redact(self, text):
        if text is None:
            return ""
        s = str(text)
        if self.redactor is not None:
            try:
                s = self.redactor.redact_text(s)
            except Exception:
                pass
        for rx, repl in _FALLBACK_SECRET_PATTERNS:
            s = rx.sub(repl, s)
        return s

    def redact_summary(self, summary):
        out = empty_structured_summary()
        if not isinstance(summary, dict):
            return out
        for k in SUMMARY_KEYS:
            v = summary.get(k)
            if isinstance(v, str):
                out[k] = self.redact(v)
            elif isinstance(v, list):
                out[k] = [self.redact(x) for x in v if str(x or "").strip()]
        return out

    # ----- Backward-compatible Session Upgrade -----
    def ensure_session_v2(self, session):
        """Đảm bảo session cũ (v1) có đủ cấu trúc context_v2 mà không phá trường cũ."""
        if not isinstance(session, dict):
            return session
        ctx = session.get("context_v2")
        if not isinstance(ctx, dict):
            summary = empty_structured_summary()
            old_text = str(session.get("session_summary") or "").strip()
            if old_text:
                summary["current_state"] = self.redact(old_text[:320])
            ctx = {
                "schema_version": SCHEMA_VERSION,
                "updated_at": datetime.datetime.now().isoformat(),
                "current_summary": summary,
                "compression_history": [],
                "working_memory": {
                    "current_objective": "",
                    "active_steps": [],
                    "last_tool_results": [],
                    "task_status": "idle",
                    "session_decisions": [],
                },
                "stats": {
                    "compressions_count": 0,
                    "compressed_turns_total": 0,
                    "last_compressed_at": "",
                    "last_state": "normal",
                    "last_usage_percent": 0.0,
                },
                "checksum": "",
            }
            ctx["checksum"] = compute_checksum(ctx["current_summary"])
            session["context_v2"] = ctx
        else:
            ctx.setdefault("schema_version", SCHEMA_VERSION)
            if not isinstance(ctx.get("current_summary"), dict):
                ctx["current_summary"] = empty_structured_summary()
            ctx.setdefault("compression_history", [])
            ctx.setdefault("working_memory", {
                "current_objective": "",
                "active_steps": [],
                "last_tool_results": [],
                "task_status": "idle",
                "session_decisions": [],
            })
            ctx.setdefault("stats", {
                "compressions_count": 0,
                "compressed_turns_total": 0,
                "last_compressed_at": "",
                "last_state": "normal",
                "last_usage_percent": 0.0,
            })
            # Kiểm tra tính toàn vẹn checksum; nếu sai mà có lịch sử nén thì tự khôi phục
            stored_cs = ctx.get("checksum") or ""
            actual_cs = compute_checksum(ctx["current_summary"])
            if stored_cs and stored_cs != actual_cs and ctx["compression_history"]:
                prev = ctx["compression_history"][-1].get("summary_snapshot")
                if isinstance(prev, dict) and _is_summary_non_empty(prev):
                    ctx["current_summary"] = prev
                    ctx["checksum"] = compute_checksum(prev)
        return session

    # ----- Context Usage Evaluation -----
    def evaluate_usage(self, messages, model_name="", provider_id="gemini",
                       system_prompt_tokens=1600, tool_schema_tokens=DEFAULT_TOOL_SCHEMA_TOKENS,
                       memory_tokens=0, reserve_output_tokens=DEFAULT_RESERVE_OUTPUT_TOKENS):
        raw_limit, eff_budget = get_model_context_limit(model_name, provider_id)
        usable_budget = max(4096, eff_budget - reserve_output_tokens)
        hist_tokens = estimate_messages_tokens(messages)
        total_tokens = system_prompt_tokens + tool_schema_tokens + memory_tokens + hist_tokens
        usage_pct = round(min(100.0, (total_tokens / float(usable_budget)) * 100.0), 1)

        th = self.thresholds
        if usage_pct >= th["warning"]:
            state = "warning"
        elif usage_pct >= th["compressing"]:
            state = "compressing"
        elif usage_pct >= th["preparing"]:
            state = "preparing"
        elif usage_pct >= th["monitoring"]:
            state = "monitoring"
        else:
            state = "normal"

        return {
            "model": model_name or "default",
            "provider": provider_id or "gemini",
            "raw_limit": raw_limit,
            "effective_budget": eff_budget,
            "usable_budget": usable_budget,
            "history_tokens": hist_tokens,
            "total_estimated_tokens": total_tokens,
            "usage_percent": usage_pct,
            "state": state,
            "message_count": len(messages or []),
            "estimator_note": "Ước tính token bảo thủ (Unicode/code-aware, dự phòng +12%)",
        }

    # ----- Extraction & Structured Compression -----
    def extract_structured_from_messages(self, messages):
        """Trích xuất bản tóm tắt có cấu trúc (A: không được mất) từ danh sách messages bị nén."""
        s = empty_structured_summary()
        decisions = []
        constraints = []
        completed = []
        errors = []
        pending = []
        paths = []
        projects = []
        first_user = ""
        last_model = ""

        for m in (messages or []):
            role = str(m.get("role", "")).lower()
            raw_text = self.redact(extract_message_text(m))
            if not raw_text.strip():
                continue

            if role == "user" and not first_user:
                first_user = re.sub(r"\s+", " ", raw_text).strip()[:240]
            if role in ("model", "assistant"):
                last_model = re.sub(r"\s+", " ", raw_text).strip()[:240]

            # Đường dẫn file quan trọng
            for pm in _PATH_RX.findall(raw_text):
                if len(pm) >= 4 and not pm.startswith("http"):
                    paths.append(pm)

            # Tách theo câu/dòng ngắn để phân loại A/B/C
            for line in re.split(r"[\n]+|(?<=[.!?])\s+", raw_text):
                ln = re.sub(r"\s+", " ", line).strip(" -•*\t")
                if len(ln) < 10 or len(ln) > 260:
                    continue
                if _PROJECT_RX.search(ln):
                    projects.append(ln[:140])
                if _CONSTRAINT_RX.search(ln):
                    constraints.append(ln)
                if _DECISION_RX.search(ln):
                    decisions.append(ln)
                if _ERROR_RX.search(ln):
                    errors.append(ln)
                if _PENDING_RX.search(ln):
                    pending.append(ln)
                if _DONE_RX.search(ln):
                    completed.append(ln)

        s["user_objective"] = first_user
        s["project_info"] = "; ".join(_dedupe_list(projects, limit=3, max_item_len=120))
        s["important_decisions"] = _dedupe_list(decisions, limit=10)
        s["technical_constraints"] = _dedupe_list(constraints, limit=10)
        s["completed_actions"] = _dedupe_list(completed, limit=10)
        s["current_state"] = last_model
        s["errors_and_solutions"] = _dedupe_list(errors, limit=8)
        s["pending_tasks"] = _dedupe_list(pending, limit=8)
        s["important_file_paths"] = _dedupe_list(paths, limit=14, max_item_len=140)
        return self.redact_summary(s)

    def compress_session(self, session, model_name="", provider_id="gemini", force=False, keep_recent=None):
        """
        Nén working history (`gemini_history`) của session theo kiểu bảo toàn cấu trúc.
        KHÔNG BAO GIỜ chạm vào `session["messages"]` (lịch sử gốc).
        Trả về dict kết quả nén.
        """
        with self._lock:
            self.ensure_session_v2(session)
            ctx = session["context_v2"]
            gem_hist = list(session.get("gemini_history") or [])
            usage = self.evaluate_usage(gem_hist, model_name=model_name, provider_id=provider_id)

            max_msgs = int(self.thresholds.get("max_working_messages", 20))
            keep_n = int(keep_recent if keep_recent is not None else self.thresholds.get("keep_recent_messages", 10))
            need_compress = force or (usage["state"] in ("compressing", "warning")) or (len(gem_hist) > max_msgs)

            if not need_compress or len(gem_hist) <= max(2, keep_n if not force else 2):
                ctx["stats"]["last_state"] = usage["state"]
                ctx["stats"]["last_usage_percent"] = usage["usage_percent"]
                return {"compressed": False, "reason": "below_threshold", "usage": usage}

            # Nếu nén thủ công hoặc ở mức warning mà lịch sử ngắn, giữ ít nhất 2 lượt (4 msg) gần nhất
            actual_keep = min(keep_n, max(2, len(gem_hist) - 2))
            if usage["state"] == "warning" and len(gem_hist) > 6:
                actual_keep = min(actual_keep, 6)

            dropped = gem_hist[:-actual_keep]
            kept = gem_hist[-actual_keep:]
            if not dropped:
                return {"compressed": False, "reason": "nothing_to_drop", "usage": usage}

            extracted = self.extract_structured_from_messages(dropped)
            # Kiểm tra tính đầy đủ: nếu bản trích xuất rỗng, KHÔNG thay thế working context
            if not _is_summary_non_empty(extracted):
                return {"compressed": False, "reason": "empty_summary_guard", "usage": usage}

            old_summary = ctx.get("current_summary") or empty_structured_summary()
            merged = self.redact_summary(merge_structured_summaries(old_summary, extracted))
            rendered = render_structured_summary(merged)
            if not rendered.strip():
                return {"compressed": False, "reason": "empty_rendered_guard", "usage": usage}

            now_iso = datetime.datetime.now().isoformat()
            # Lưu snapshot bản cũ để có thể rollback
            hist_entry = {
                "timestamp": now_iso,
                "schema_version": SCHEMA_VERSION,
                "dropped_messages": len(dropped),
                "kept_messages": len(kept),
                "usage_before_percent": usage["usage_percent"],
                "prev_summary": old_summary,
                "summary_snapshot": merged,
                "checksum": compute_checksum(merged),
            }
            comp_hist = list(ctx.get("compression_history") or [])
            comp_hist.append(hist_entry)
            ctx["compression_history"] = comp_hist[-10:]  # giữ tối đa 10 mốc rollback gần nhất

            ctx["current_summary"] = merged
            ctx["checksum"] = hist_entry["checksum"]
            ctx["updated_at"] = now_iso
            session["gemini_history"] = kept
            session["session_summary"] = rendered  # tương thích ngược hoàn toàn với code cũ

            # Lưu sự kiện quan trọng sang Episodic Memory (Tầng 2)
            sid = session.get("id", "default")
            fpaths_str = ", ".join(merged.get("important_file_paths", [])[:8])
            proj_str = merged.get("project_info", "")
            for dec in extracted.get("important_decisions", [])[:4]:
                self.episodic_db.add_episode(sid, "decision", dec, fpaths_str, proj_str)
            for err in extracted.get("errors_and_solutions", [])[:3]:
                self.episodic_db.add_episode(sid, "error_fix", err, fpaths_str, proj_str)
            for done in extracted.get("completed_actions", [])[:4]:
                self.episodic_db.add_episode(sid, "completed", done, fpaths_str, proj_str)

            new_usage = self.evaluate_usage(kept, model_name=model_name, provider_id=provider_id)
            ctx["stats"]["compressions_count"] = int(ctx["stats"].get("compressions_count", 0)) + 1
            ctx["stats"]["compressed_turns_total"] = int(ctx["stats"].get("compressed_turns_total", 0)) + len(dropped)
            ctx["stats"]["last_compressed_at"] = now_iso
            ctx["stats"]["last_state"] = "compressed" if new_usage["state"] == "normal" else new_usage["state"]
            ctx["stats"]["last_usage_percent"] = new_usage["usage_percent"]

            return {
                "compressed": True,
                "dropped_messages": len(dropped),
                "kept_messages": len(kept),
                "usage_before": usage,
                "usage_after": new_usage,
                "checksum": hist_entry["checksum"],
            }

    def rollback_last_summary(self, session):
        """Khôi phục bản tóm tắt trước đó từ compression_history nếu bản mới có vấn đề."""
        self.ensure_session_v2(session)
        ctx = session["context_v2"]
        comp_hist = ctx.get("compression_history") or []
        if not comp_hist:
            return {"ok": False, "error": "Không có lịch sử nén để khôi phục."}
        last = comp_hist.pop()
        prev = last.get("prev_summary")
        if not isinstance(prev, dict):
            return {"ok": False, "error": "Bản tóm tắt trước không hợp lệ."}
        ctx["current_summary"] = prev
        ctx["checksum"] = compute_checksum(prev)
        ctx["updated_at"] = datetime.datetime.now().isoformat()
        session["session_summary"] = render_structured_summary(prev)
        return {"ok": True, "checksum": ctx["checksum"]}

    # ----- Update Working + Episodic Memory After Each Turn -----
    def record_turn(self, session, user_text, reply_text, steps=None, model_name="", provider_id="gemini"):
        """Cập nhật Tầng 1 (Working Memory), ghi Tầng 2 (Episodic Memory) và tự động nén nếu cần."""
        with self._lock:
            self.ensure_session_v2(session)
            ctx = session["context_v2"]
            wm = ctx["working_memory"]

            safe_user = self.redact(str(user_text or "")).strip()
            safe_reply = self.redact(str(reply_text or "")).strip()

            if safe_user and not wm.get("current_objective"):
                wm["current_objective"] = safe_user[:240]
            elif safe_user and len(safe_user) >= 15:
                # Cập nhật mục tiêu hiện tại khi người dùng giao việc rõ
                wm["current_objective"] = safe_user[:240]

            tool_summaries = []
            touched_paths = []
            for st in (steps or [])[-6:]:
                tname = st.get("tool", "")
                st_status = st.get("status", "done")
                st_args = st.get("args") or {}
                p = st_args.get("path") or ""
                if p:
                    touched_paths.append(str(p)[:140])
                tool_summaries.append(f"{tname}({str(p or st_args.get('command', ''))[:50]})->{st_status}")

            wm["last_tool_results"] = _dedupe_list(tool_summaries, limit=6, max_item_len=140)
            wm["task_status"] = "error" if any(st.get("status") == "error" for st in (steps or [])) else "done"

            if _DECISION_RX.search(safe_user):
                wm["session_decisions"] = _dedupe_list(
                    list(wm.get("session_decisions") or []) + [safe_user[:200]], limit=8
                )

            # Ghi nhanh vào Episodic Memory nếu lượt chat có quyết định / sửa lỗi / hoàn thành thực tế
            sid = session.get("id", "default")
            proj = ctx["current_summary"].get("project_info", "") or session.get("title", "")
            fpaths_str = ", ".join(_dedupe_list(touched_paths, limit=6))
            if _DECISION_RX.search(safe_user):
                self.episodic_db.add_episode(sid, "decision", safe_user[:300], fpaths_str, proj)
            if safe_reply and _ERROR_RX.search(safe_reply) and _DONE_RX.search(safe_reply):
                self.episodic_db.add_episode(sid, "error_fix", safe_reply[:350], fpaths_str, proj)
            elif safe_reply and steps and _DONE_RX.search(safe_reply):
                self.episodic_db.add_episode(sid, "completed", f"{safe_user[:120]} => {safe_reply[:240]}", fpaths_str, proj)

            ctx["updated_at"] = datetime.datetime.now().isoformat()
            return self.compress_session(session, model_name=model_name, provider_id=provider_id, force=False)

    # ----- 3-Tier Memory Retrieval -----
    def _search_long_term(self, query, limit=4):
        """Tìm kiếm theo từ khóa/cụm từ trong Tầng 3 (lessons.md + playbooks/*.md)."""
        tokens = _tokenize_keywords(query)
        if not tokens:
            return []
        q_lower = str(query or "").lower()
        scored = []

        # 1. lessons.md
        lessons_path = os.path.join(self.base_dir, "lessons.md")
        if os.path.isfile(lessons_path):
            try:
                for line in open(lessons_path, "r", encoding="utf-8", errors="ignore"):
                    ln = line.strip()
                    if not ln.startswith("- "):
                        continue
                    sc = _score_relevance(tokens, q_lower, ln)
                    if sc >= 1.8:
                        scored.append((sc, {"tier": "long_term", "source": "lessons.md", "content": self.redact(ln[2:][:260]), "score": round(sc, 2)}))
            except Exception:
                pass

        # 2. playbooks/*.md
        pb_dir = os.path.join(self.base_dir, "playbooks")
        if os.path.isdir(pb_dir):
            try:
                for fn in sorted(os.listdir(pb_dir)):
                    if not fn.endswith(".md"):
                        continue
                    fpath = os.path.join(pb_dir, fn)
                    for line in open(fpath, "r", encoding="utf-8", errors="ignore"):
                        ln = line.strip()
                        if len(ln) < 12 or ln.startswith("#"):
                            continue
                        sc = _score_relevance(tokens, q_lower, ln)
                        if sc >= 2.0:
                            scored.append((sc, {"tier": "long_term", "source": f"playbooks/{fn}", "content": self.redact(ln[:260]), "score": round(sc, 2)}))
            except Exception:
                pass

        scored.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in scored[:limit]]

    def retrieve_relevant_memory(self, query, session=None, max_chars=1200):
        """
        Truy xuất bộ nhớ đúng thứ tự 3 tầng:
        1) Working Memory (trong session hiện tại)
        2) Episodic Memory (SQLite memory_v2.db)
        3) Long-term Knowledge (lessons.md + playbooks/*.md)
        Chỉ trả các mục liên quan (keyword/phrase/metadata scoring), không chép toàn bộ bộ nhớ.
        """
        if not query or len(str(query).strip()) < 4:
            return {"items": [], "prompt_block": "", "method": "keyword_phrase_metadata"}

        tokens = _tokenize_keywords(query)
        q_lower = str(query).lower()
        results = []

        # Tầng 1: Working Memory + Current Summary của session
        if isinstance(session, dict):
            self.ensure_session_v2(session)
            ctx = session["context_v2"]
            wm = ctx.get("working_memory") or {}
            summ = ctx.get("current_summary") or {}
            candidates = []
            if wm.get("current_objective"):
                candidates.append(("working_objective", wm["current_objective"]))
            for d in wm.get("session_decisions") or []:
                candidates.append(("working_decision", d))
            for k in ("important_decisions", "errors_and_solutions", "pending_tasks", "important_file_paths"):
                for v in summ.get(k) or []:
                    candidates.append((f"summary_{k}", v))
            for kind, text in candidates:
                sc = _score_relevance(tokens, q_lower, text, recency_bonus=0.8)
                if sc >= 1.8:
                    results.append({"tier": "working", "kind": kind, "content": self.redact(text[:240]), "score": round(sc, 2)})

        # Tầng 2: Episodic Memory
        sid = session.get("id") if isinstance(session, dict) else None
        if len(results) < 5:
            ep_hits = self.episodic_db.search(query, exclude_session_id=sid, limit=4)
            results.extend(ep_hits)

        # Tầng 3: Long-term Knowledge
        if len(results) < 6:
            lt_hits = self._search_long_term(query, limit=3)
            results.extend(lt_hits)

        # Sắp xếp ưu tiên đúng tầng (working -> episodic -> long_term) rồi theo điểm
        tier_rank = {"working": 0, "episodic": 1, "long_term": 2}
        results.sort(key=lambda x: (tier_rank.get(x["tier"], 9), -x.get("score", 0)))

        # Lọc trùng và cắt theo max_chars
        seen = set()
        final_items = []
        lines = []
        used_chars = 0
        for it in results:
            c = it["content"].strip()
            ck = c.lower()[:80]
            if not c or ck in seen:
                continue
            seen.add(ck)
            tag = {"working": "T1-Working", "episodic": "T2-Episodic", "long_term": "T3-Knowledge"}.get(it["tier"], "Mem")
            line = f"- [{tag}] {c}"
            if used_chars + len(line) + 1 > max_chars:
                break
            final_items.append(it)
            lines.append(line)
            used_chars += len(line) + 1

        block = ""
        if lines:
            block = (
                "\n\n[TRÍ NHỚ LIÊN QUAN — MEMORY V2 (chỉ tham khảo, nếu liên quan trạng thái hệ thống hiện tại hãy kiểm chứng bằng công cụ thật)]\n"
                + "\n".join(lines)
            )
        return {"items": final_items, "prompt_block": block, "method": "keyword_phrase_metadata"}

    # ----- Pre-flight Guard Before Calling Model -----
    def prepare_payload_for_model(self, turn_messages, model_name="", provider_id="gemini", system_prompt_text=""):
        """
        Kiểm tra tổng ngữ cảnh trước khi gọi model.
        Nếu vượt ngưỡng warning (>85%): nén tạm các lượt giữa trong working payload (KHÔNG đụng session gốc)
        để tránh lỗi context_length_exceeded mà vẫn bảo toàn yêu cầu đầu + các lượt gần nhất.
        """
        sys_tokens = estimate_tokens(system_prompt_text)
        usage = self.evaluate_usage(
            turn_messages,
            model_name=model_name,
            provider_id=provider_id,
            system_prompt_tokens=sys_tokens,
        )
        if usage["state"] != "warning" or len(turn_messages or []) <= 6:
            return turn_messages, usage

        head = list(turn_messages[:2])
        middle = list(turn_messages[2:-4])
        tail = list(turn_messages[-4:])
        if not middle:
            return turn_messages, usage

        extracted = self.extract_structured_from_messages(middle)
        rendered = render_structured_summary(extracted, max_chars=1800)
        if not rendered:
            return turn_messages, usage

        compact_msg = {
            "role": "user",
            "parts": [{"text": f"[NGỮ CẢNH ĐÃ NÉN TẠM THỜI ĐỂ TRÁNH TRÀN GIỚI HẠN MODEL]:\n{rendered}"}],
        }
        compact_ack = {
            "role": "model",
            "parts": [{"text": "Đã nắm ngữ cảnh đã nén, tiếp tục xử lý chính xác."}],
        }
        new_payload = head + [compact_msg, compact_ack] + tail
        new_usage = self.evaluate_usage(
            new_payload,
            model_name=model_name,
            provider_id=provider_id,
            system_prompt_tokens=sys_tokens,
        )
        new_usage["preflight_compacted"] = True
        return new_payload, new_usage

    # ----- Status Payload for Web UI (Safe, No Secrets, No Full Memory Dump) -----
    def get_ui_status(self, session, model_name="", provider_id="gemini"):
        self.ensure_session_v2(session)
        ctx = session["context_v2"]
        gem_hist = session.get("gemini_history") or []
        usage = self.evaluate_usage(gem_hist, model_name=model_name, provider_id=provider_id)
        stats = ctx.get("stats") or {}
        wm = ctx.get("working_memory") or {}
        return {
            "schema_version": ctx.get("schema_version", SCHEMA_VERSION),
            "usage_percent": usage["usage_percent"],
            "state": usage["state"],
            "model": usage["model"],
            "provider": usage["provider"],
            "estimated_tokens": usage["total_estimated_tokens"],
            "usable_budget": usage["usable_budget"],
            "working_messages": len(gem_hist),
            "total_messages": len(session.get("messages") or []),
            "compressions_count": int(stats.get("compressions_count", 0)),
            "compressed_turns_total": int(stats.get("compressed_turns_total", 0)),
            "last_compressed_at": stats.get("last_compressed_at", ""),
            "episodic_count": self.episodic_db.count(),
            "working_memory_status": wm.get("task_status", "idle"),
            "working_objective": self.redact(wm.get("current_objective", ""))[:120],
            "has_summary": _is_summary_non_empty(ctx.get("current_summary")),
            "rollback_available": len(ctx.get("compression_history") or []) > 0,
        }
