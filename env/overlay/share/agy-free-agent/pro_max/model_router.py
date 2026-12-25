#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Smart Model Router for Free AI Pro Max V3.
- Đọc trực tiếp provider & model thực tế từ agent_core.PROVIDERS (Gemini -> OpenRouter -> Groq).
- Phân loại 7 loại tác vụ: simple, coding, reasoning, research, long_context, tool_heavy, critical.
- Cooldown + Circuit Breaker per provider.
- Tiết kiệm quota: phát hiện việc Python đơn giản không cần gọi model; không bịa số liệu quota (UNKNOWN).
"""

import re
import time
import threading

TASK_CATEGORIES = ("simple", "coding", "reasoning", "research", "long_context", "tool_heavy", "critical")

_LOCAL_PYTHON_PATTERNS = re.compile(
    r"(?i)^(mấy giờ|hôm nay ngày mấy|tính\s+[0-9+\-*/().\s]+|đếm số|ping\s+health|kiểm tra ram|kiểm tra ổ đĩa)$"
)


class CircuitBreaker:
    """Circuit breaker + cooldown per provider để không spam API khi provider đang lỗi."""

    def __init__(self, failure_threshold=3, cooldown_sec=60.0):
        self.failure_threshold = int(failure_threshold)
        self.cooldown_sec = float(cooldown_sec)
        self._lock = threading.RLock()
        self._state = {}  # key -> {failures, open_until, last_error}

    def record_success(self, key):
        with self._lock:
            self._state[str(key)] = {"failures": 0, "open_until": 0.0, "last_error": ""}

    def record_failure(self, key, error="", cooldown_override=None):
        now = time.time()
        with self._lock:
            st = self._state.get(str(key), {"failures": 0, "open_until": 0.0, "last_error": ""})
            st["failures"] = int(st.get("failures", 0)) + 1
            st["last_error"] = str(error or "")[:200]
            if cooldown_override is not None:
                st["open_until"] = now + float(cooldown_override)
            elif st["failures"] >= self.failure_threshold:
                st["open_until"] = now + self.cooldown_sec
            self._state[str(key)] = st
            return dict(st)

    def is_available(self, key):
        now = time.time()
        with self._lock:
            st = self._state.get(str(key))
            if not st:
                return True
            return now >= float(st.get("open_until", 0.0))

    def snapshot(self):
        now = time.time()
        with self._lock:
            out = {}
            for k, st in self._state.items():
                rem = max(0.0, round(float(st.get("open_until", 0.0)) - now, 1))
                out[k] = {
                    "failures": st.get("failures", 0),
                    "open": rem > 0,
                    "cooldown_remaining_sec": rem,
                    "last_error": st.get("last_error", ""),
                }
            return out


class SmartModelRouter:
    def __init__(self, core_module=None, quota_saver=True):
        self.core = core_module
        self.quota_saver = bool(quota_saver)
        self.breaker = CircuitBreaker(failure_threshold=3, cooldown_sec=60.0)
        self.fallback_order = ("gemini", "openrouter", "groq")

    def _get_providers(self):
        if self.core is not None and hasattr(self.core, "PROVIDERS"):
            return self.core.PROVIDERS
        return {
            "gemini": {"type": "gemini", "models": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]},
            "openrouter": {"type": "openai", "models": ["nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-31b-it:free"]},
            "groq": {"type": "openai", "models": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]},
        }

    def can_handle_without_model(self, prompt_text):
        """Phát hiện thao tác thuần Python/hệ thống đơn giản không cần tốn quota model."""
        t = str(prompt_text or "").strip()
        if not t:
            return False
        return bool(_LOCAL_PYTHON_PATTERNS.match(t))

    def classify_task(self, text, context_tokens=0, has_tools=False, critical=False):
        if critical:
            return "critical"
        if int(context_tokens or 0) > 20_000:
            return "long_context"
        tl = str(text or "").lower()
        if any(k in tl for k in ("debug", "refactor", "sửa code", "lập trình", "python", "java", "sqlite", "patch", "test", "bug")):
            return "coding"
        if any(k in tl for k in ("tìm hiểu", "nghiên cứu", "so sánh", "tra cứu", "research", "nguồn", "tổng hợp")):
            return "research"
        if any(k in tl for k in ("kiến trúc", "thiết kế", "phân tích sâu", "tối ưu", "chứng minh", "kế hoạch")):
            return "reasoning"
        if has_tools or any(k in tl for k in ("quét lan", "server", "docker", "home assistant", "ssh", "file", "thư mục")):
            return "tool_heavy"
        return "simple"

    def validate_image_payload(self, image_bytes_len, max_bytes=4 * 1024 * 1024):
        """Kiểm tra giới hạn dung lượng ảnh (mặc định tối đa 4 MB) trước khi gửi model Vision."""
        sz = int(image_bytes_len or 0)
        if sz <= 0:
            return {"ok": True, "size_bytes": 0}
        if sz > max_bytes:
            return {"ok": False, "size_bytes": sz, "max_bytes": max_bytes, "error": f"Ảnh quá lớn ({round(sz / 1048576, 2)} MB > {round(max_bytes / 1048576, 1)} MB). Cần nén nhẹ trước khi gửi."}
        return {"ok": True, "size_bytes": sz, "max_bytes": max_bytes}

    def route(
        self,
        text="",
        category=None,
        context_tokens=0,
        has_tools=False,
        critical=False,
        preferred_provider=None,
        role="executor",
        reasoning_effort="medium",
        has_image=False,
        image_bytes_len=0,
    ):
        """
        Adaptive Model Router (Planner / Executor / Reviewer + Multimodal Vision):
        - Tách cấu hình Planner (suy luận sâu, temperature thấp) vs Executor (nhanh, tiết kiệm quota).
        - Hỗ trợ 4 mức suy luận: low, medium, high, max (map sang temperature phù hợp khả năng từng model).
        - Multimodal Vision: CHỈ chọn model hỗ trợ ảnh (Gemini Vision -> OpenRouter Nemotron VL);
          tuyệt đối không gửi ảnh tới Groq/text-only model và kiểm tra dung lượng ảnh <= 4 MB.
        """
        cat = category if category in TASK_CATEGORIES else self.classify_task(text, context_tokens, has_tools, critical)
        role_norm = str(role or "executor").lower()
        effort = str(reasoning_effort or "medium").lower()
        if effort not in ("low", "medium", "high", "max"):
            effort = "medium"
        temp_map = {"low": 0.4, "medium": 0.25, "high": 0.15, "max": 0.1}
        target_temp = temp_map[effort] if role_norm != "planner" else min(0.2, temp_map[effort])
        providers = self._get_providers()

        # Kiểm tra giới hạn ảnh nếu là yêu cầu Multimodal Vision
        if has_image and image_bytes_len:
            vchk = self.validate_image_payload(image_bytes_len)
            if not vchk["ok"]:
                return {
                    "provider": None,
                    "model": None,
                    "role": role_norm,
                    "reasoning_effort": effort,
                    "supports_vision": False,
                    "skip_model": False,
                    "all_unavailable": False,
                    "image_rejected": True,
                    "error": vchk["error"],
                    "quota_remaining": "UNKNOWN",
                }

        if (not has_image) and role_norm == "executor" and self.can_handle_without_model(text) and self.quota_saver and not critical:
            return {
                "provider": "local_python",
                "model": "none",
                "role": role_norm,
                "reasoning_effort": "low",
                "category": "simple",
                "supports_vision": False,
                "skip_model": True,
                "reason": "Tác vụ đơn giản xử lý bằng Python cục bộ để tiết kiệm quota.",
                "quota_remaining": "LOCAL",
            }

        # Xây dựng thứ tự ưu tiên giữ chuẩn Gemini -> OpenRouter -> Groq
        if has_image:
            # CHỈ các provider có model Vision
            order = ["gemini", "openrouter"]
        else:
            order = list(self.fallback_order)
            if preferred_provider in providers and preferred_provider in order:
                order.remove(preferred_provider)
                order.insert(0, preferred_provider)
            elif cat == "long_context":
                order = ["gemini", "openrouter", "groq"]

        selected = None
        for pid in order:
            if pid not in providers:
                continue
            if not self.breaker.is_available(pid):
                continue
            models = providers[pid].get("models") or []
            if not models:
                continue

            chosen_model = None
            if has_image:
                if pid == "gemini":
                    chosen_model = models[0]
                elif pid == "openrouter":
                    # Chỉ chọn model có hậu tố VL / vision thực sự hỗ trợ ảnh
                    for m in models:
                        if "vl" in m.lower() or "vision" in m.lower() or "omni" in m.lower():
                            chosen_model = m
                            break
                    if not chosen_model:
                        continue
            else:
                chosen_model = models[0]
                if pid == "groq" and role_norm == "executor" and effort == "low" and len(models) > 1:
                    for m in models:
                        if "20b" in m.lower():
                            chosen_model = m
                            break
            if chosen_model:
                selected = (pid, chosen_model)
                break

        if not selected:
            return {
                "provider": None,
                "model": None,
                "role": role_norm,
                "reasoning_effort": effort,
                "category": cat,
                "supports_vision": bool(has_image),
                "skip_model": False,
                "all_unavailable": True,
                "reason": "Không có provider khả dụng (đang cooldown hoặc không hỗ trợ ảnh).",
                "quota_remaining": "UNKNOWN",
            }

        pid, mod = selected
        quota_rem = "UNKNOWN"
        if self.core is not None and hasattr(self.core, "quota_tracker") and pid == "gemini":
            try:
                qi = self.core.quota_tracker.get_info()
                if isinstance(qi, dict) and "remaining_percent" in qi:
                    quota_rem = f"{qi['remaining_percent']}% (local tracker)"
            except Exception:
                quota_rem = "UNKNOWN"

        supports_vis = (pid == "gemini") or (pid == "openrouter" and any(k in mod.lower() for k in ("vl", "vision", "omni")))
        return {
            "provider": pid,
            "model": mod,
            "role": role_norm,
            "reasoning_effort": effort,
            "temperature": target_temp,
            "category": cat,
            "supports_vision": supports_vis,
            "skip_model": False,
            "all_unavailable": False,
            "fallback_chain": [p for p in order if p in providers],
            "quota_remaining": quota_rem,
        }

    def record_provider_success(self, provider_id):
        self.breaker.record_success(provider_id)

    def record_provider_failure(self, provider_id, error="", cooldown_sec=None):
        return self.breaker.record_failure(provider_id, error=error, cooldown_override=cooldown_sec)

    def get_status(self):
        providers = self._get_providers()
        return {
            "quota_saver": self.quota_saver,
            "fallback_order": list(self.fallback_order),
            "providers": {k: {"models": v.get("models", []), "available": self.breaker.is_available(k)} for k, v in providers.items()},
            "circuit_breakers": self.breaker.snapshot(),
        }
