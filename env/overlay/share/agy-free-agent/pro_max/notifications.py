#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Notification Bridge for Pro Max V3.
Tận dụng trực tiếp `agy-notify` (không tạo cơ chế thông báo trùng), có chống spam (throttle/dedup).
"""

import os
import shutil
import time
import subprocess
import threading

from .audit import redact_text


class NotificationBridge:
    def __init__(self, min_interval_sec=8.0, external_redactor=None, enabled=True):
        self.min_interval = float(min_interval_sec)
        self.external_redactor = external_redactor
        self.enabled = enabled
        self._lock = threading.Lock()
        self._last_sent = {}  # (task_id, event_type) -> ts

    def _find_bin(self):
        p = shutil.which("agy-notify")
        if p:
            return p
        prefix = os.environ.get("PREFIX", "")
        if prefix:
            cand = os.path.join(prefix, "bin", "agy-notify")
            if os.path.isfile(cand):
                return cand
        cand2 = "/data/user/0/com.agy/files/usr/bin/agy-notify"
        return cand2 if os.path.isfile(cand2) else None

    def is_available(self):
        return self._find_bin() is not None

    def notify(self, event_type, title, message, task_id=None, channel=None):
        if not self.enabled:
            return False
        now = time.time()
        key = (str(task_id or "global"), str(event_type))
        with self._lock:
            last = self._last_sent.get(key, 0.0)
            # Luôn cho qua các sự kiện kết thúc/chờ duyệt; throttle tiến độ lặp
            if event_type in ("task_progress", "task_started") and (now - last) < self.min_interval:
                return False
            self._last_sent[key] = now

        bin_path = self._find_bin()
        if not bin_path:
            return False

        clean_title = redact_text(title, self.external_redactor)[:64]
        clean_msg = redact_text(message, self.external_redactor)[:180]
        if not channel:
            channel = "agy_needs_you" if event_type == "task_waiting_approval" else "agy_finished"
        tag = f"free_ai:task_{task_id}" if task_id else "free_ai:promax"

        try:
            res = subprocess.run(
                [bin_path, "post", "-t", clean_title, "-m", clean_msg, "--channel", channel, "--tag", tag],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return res.returncode == 0
        except Exception:
            return False
