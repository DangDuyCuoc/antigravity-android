#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Audit Log (with secret redaction & file rotation) + SSE Event Bus for Pro Max V3.
100% Python stdlib.
"""

import os
import re
import json
import time
import queue
import datetime
import threading

_FALLBACK_REDACT = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"sk-or-v1-[0-9A-Za-z_\-]{20,}"), "[REDACTED_OR_KEY]"),
    (re.compile(r"gsk_[0-9A-Za-z_\-]{20,}"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"gh[pousr]_[0-9A-Za-z_\-]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"eyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}"), "[REDACTED_JWT]"),
    (re.compile(r"(?i)(password|passwd|api_key|apikey|secret|token)\s*[:=]\s*['\"]?([^\s'\",;}{]{6,})['\"]?"),
     r"\1=[REDACTED]"),
]


def redact_text(text, external_redactor=None):
    if text is None:
        return ""
    s = str(text)
    if external_redactor is not None:
        try:
            s = external_redactor.redact_text(s)
        except Exception:
            pass
    for rx, repl in _FALLBACK_REDACT:
        s = rx.sub(repl, s)
    return s


def redact_obj(obj, external_redactor=None):
    if isinstance(obj, str):
        return redact_text(obj, external_redactor)
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(w in kl for w in ("password", "passwd", "secret", "api_key", "apikey", "token")):
                out[k] = "[REDACTED]"
            else:
                out[k] = redact_obj(v, external_redactor)
        return out
    if isinstance(obj, list):
        return [redact_obj(x, external_redactor) for x in obj]
    return obj


class AuditLogger:
    """Ghi nhật ký kiểm toán JSONL có redact bí mật & xoay vòng file khi vượt giới hạn."""

    def __init__(self, log_path, max_bytes=1_048_576, backups=3, external_redactor=None):
        self.log_path = log_path
        self.max_bytes = max(32_768, int(max_bytes))
        self.backups = max(1, int(backups))
        self.external_redactor = external_redactor
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)

    def _rotate_if_needed(self):
        try:
            if not os.path.isfile(self.log_path):
                return
            if os.path.getsize(self.log_path) < self.max_bytes:
                return
            for i in range(self.backups - 1, 0, -1):
                src = f"{self.log_path}.{i}"
                dst = f"{self.log_path}.{i + 1}"
                if os.path.exists(src):
                    os.replace(src, dst)
            os.replace(self.log_path, f"{self.log_path}.1")
        except OSError:
            pass

    def log(self, event_type, actor="system", task_id=None, details=None, status="ok"):
        entry = {
            "ts": datetime.datetime.now().isoformat(),
            "event": str(event_type),
            "actor": str(actor),
            "task_id": task_id,
            "status": str(status),
            "details": redact_obj(details or {}, self.external_redactor),
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            self._rotate_if_needed()
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                try:
                    os.chmod(self.log_path, 0o600)
                except OSError:
                    pass
            except OSError:
                pass
        return entry

    def tail(self, limit=50):
        with self._lock:
            if not os.path.isfile(self.log_path):
                return []
            try:
                with open(self.log_path, "r", encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()[-max(1, int(limit)):]
                out = []
                for ln in lines:
                    try:
                        out.append(json.loads(ln))
                    except Exception:
                        continue
                return out
            except OSError:
                return []


class EventBus:
    """Pub/Sub nhẹ cho SSE live updates của Pro Max, tự dọn client ngắt kết nối."""

    def __init__(self, max_subscribers=16, queue_size=64, external_redactor=None):
        self._lock = threading.RLock()
        self._subs = {}  # sub_id -> queue.Queue
        self._max_subs = max_subscribers
        self._qsize = queue_size
        self._seq = 0
        self.external_redactor = external_redactor

    def subscribe(self):
        with self._lock:
            if len(self._subs) >= self._max_subs:
                # Loại subscriber cũ nhất để tránh rò rỉ tài nguyên
                oldest = next(iter(self._subs))
                self._subs.pop(oldest, None)
            self._seq += 1
            sid = self._seq
            q = queue.Queue(maxsize=self._qsize)
            self._subs[sid] = q
            return sid, q

    def unsubscribe(self, sub_id):
        with self._lock:
            self._subs.pop(sub_id, None)

    def subscriber_count(self):
        with self._lock:
            return len(self._subs)

    def publish(self, event_type, payload=None):
        msg = {
            "type": str(event_type),
            "ts": round(time.time(), 3),
            "data": redact_obj(payload or {}, self.external_redactor),
        }
        dead = []
        with self._lock:
            for sid, q in list(self._subs.items()):
                try:
                    if q.full():
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            pass
                    q.put_nowait(msg)
                except Exception:
                    dead.append(sid)
            for sid in dead:
                self._subs.pop(sid, None)
        return msg
