#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Chat-First Autonomous Orchestrator for Free AI Pro Max V3.
Biến cửa sổ chat thành giao diện điều khiển chính và duy nhất:
- Tự xử lý phê duyệt (duyệt / từ chối) ngay trong chat khi có Approval PENDING.
- Tự thiết lập & xem lịch kiểm tra định kỳ bằng tiếng Việt tự nhiên (lưu SQLite TaskScheduler).
- Tự phân tách yêu cầu kiểm tra tổng hợp (máy + server + LAN + Home Assistant) hoặc yêu cầu chạy nền
  thành các subtask chạy song song trên tối đa 2 Workers trong TaskEngine, stream tiến độ ngay trong chat.
- Mọi câu chat/lập trình/hỏi đáp khác trả None để đi qua agent_core.run_agent_turn (19 tools + Context V2) như bình thường.
"""

import re
import time
import json

from .audit import redact_text

_APPROVE_RX = re.compile(r"(?i)^(duyệt|đồng ý|ok duyệt|cho phép|approve)(\s+apr_[a-z0-9_]+)?$")
_REJECT_RX = re.compile(r"(?i)^(từ chối|không duyệt|hủy duyệt|reject)(\s+apr_[a-z0-9_]+)?$")

_SCHEDULE_LIST_RX = re.compile(r"(?i)(xem|liệt kê|danh sách).*(lịch định kỳ|lịch kiểm tra|schedules?)")
_SCHEDULE_CREATE_RX = re.compile(
    r"(?i)(?:đặt lịch|lên lịch|tự động|nhắc|theo dõi|kiểm tra)?.*?(?:mỗi|cứ|hằng|hàng)\s+(\d+)?\s*(giây|phút|giờ|tiếng|ngày)\s+(?:một lần\s+)?(.+)"
)
_SCHEDULE_CREATE_ALT_RX = re.compile(
    r"(?i)(?:đặt lịch|lên lịch|kiểm tra định kỳ)\s+(.+?)\s+(?:mỗi|cứ)\s+(\d+)\s*(giây|phút|giờ|tiếng|ngày)"
)

_BG_EXPLICIT_RX = re.compile(r"(?i)^(chạy nền|giao việc nền|tạo tác vụ nền)\s*[:\-]?\s*(.+)")


def _unit_to_seconds(num, unit):
    n = max(1, int(num or 1))
    u = str(unit or "").lower()
    if u == "giây":
        return max(30, n)  # tối thiểu 30s để không hao pin Android
    if u == "phút":
        return n * 60
    if u in ("giờ", "tiếng"):
        return n * 3600
    if u == "ngày":
        return n * 86400
    return n * 60


def _infer_task_spec_from_text(text):
    """Phân loại tự động mục tiêu thành spec cho TaskEngine (chỉ đọc an toàn mặc định)."""
    tl = str(text or "").lower()
    if any(k in tl for k in ("sức khỏe máy", "kiểm tra máy", "ram", "ổ đĩa", "health")):
        return {"kind": "health_check", "payload": {}}
    if any(k in tl for k in ("server", "p6-06", "docker", "radarr", "transmission")):
        return {"kind": "tool_call", "payload": {"tool": "server_manage", "args": {"action": "status"}}}
    if any(k in tl for k in ("home assistant", "điện năng", "nhà thông minh", "ha ")):
        return {"kind": "tool_call", "payload": {"tool": "ha_control", "args": {"action": "summary"}}}
    if any(k in tl for k in ("mạng lan", "quét lan", "wifi", "thiết bị mạng")):
        return {"kind": "tool_call", "payload": {"tool": "scan_lan", "args": {}}}
    if any(k in tl for k in ("tra cứu", "tìm hiểu", "nghiên cứu", "research")):
        return {"kind": "research", "payload": {"query": text}}
    return {"kind": "ai_prompt", "payload": {"prompt": text}}


class ChatOrchestrator:
    def __init__(self, runtime):
        self.rt = runtime

    def try_handle(self, user_text, emit=None, cancel_event=None):
        """
        Thử điều phối trực tiếp qua Pro Max Brain/TaskEngine/Scheduler.
        Trả dict giống kết quả `run_agent_turn` nếu đã xử lý, hoặc trả `None` để chạy luồng chat chuẩn.
        """
        text = str(user_text or "").strip()
        if not text:
            return None

        # 1. Phê duyệt nhanh ngay trong chat (nếu đang có Approval PENDING)
        apr_res = self._try_handle_approval(text)
        if apr_res is not None:
            return apr_res

        # 2. Xem hoặc đặt lịch kiểm tra định kỳ bằng ngôn ngữ tự nhiên
        sch_res = self._try_handle_schedule(text)
        if sch_res is not None:
            return sch_res

        # 3. Giao việc chạy nền tường minh ("chạy nền ...")
        m_bg = _BG_EXPLICIT_RX.match(text)
        if m_bg:
            return self._handle_background_dispatch(m_bg.group(2).strip(), emit=emit)

        # 4. Yêu cầu kiểm tra tổng hợp nhiều hạng mục cùng lúc -> tự chia subtask chạy song song 2 Workers
        multi_res = self._try_handle_multi_diagnostic(text, emit=emit, cancel_event=cancel_event)
        if multi_res is not None:
            return multi_res

        return None

    def _wrap_result(self, reply, steps=None, elapsed=0.0):
        qinfo = self.rt.core.quota_tracker.get_info() if (self.rt.core and hasattr(self.rt.core, "quota_tracker")) else {}
        return {
            "reply": reply,
            "steps": steps or [],
            "elapsed": round(float(elapsed), 2),
            "cancelled": False,
            "quota_info": qinfo,
        }

    # ----- 1. Approval trong chat -----
    def _try_handle_approval(self, text):
        m_ok = _APPROVE_RX.match(text)
        m_no = _REJECT_RX.match(text)
        if not m_ok and not m_no:
            return None
        pending = self.rt.store.list_approvals(status="PENDING", limit=10)
        if not pending:
            return None  # Không có gì chờ duyệt -> để chat bình thường xử lý

        t0 = time.time()
        explicit_id = (m_ok.group(2) if m_ok else m_no.group(2))
        aid = explicit_id.strip() if explicit_id else pending[0]["id"]
        if m_ok:
            apr, err = self.rt.engine.approve_request(aid, decided_by="chat_user")
            if err:
                return self._wrap_result(f"⚠️ Không thể duyệt `{aid}`: {err}", elapsed=time.time() - t0)
            return self._wrap_result(
                f"✅ Đã **phê duyệt** thao tác `{apr['action']}` (mã `{aid}`). Tác vụ đang được tiếp tục chạy nền trên Worker ạ.",
                elapsed=time.time() - t0,
            )
        else:
            apr, err = self.rt.engine.reject_request(aid, decided_by="chat_user")
            if err:
                return self._wrap_result(f"⚠️ Không thể từ chối `{aid}`: {err}", elapsed=time.time() - t0)
            return self._wrap_result(
                f"❌ Đã **từ chối** thao tác `{apr['action']}` (mã `{aid}`) và hủy tác vụ liên quan an toàn.",
                elapsed=time.time() - t0,
            )

    # ----- 2. Đặt lịch & xem lịch định kỳ bằng chat -----
    def _try_handle_schedule(self, text):
        t0 = time.time()
        if _SCHEDULE_LIST_RX.search(text):
            scheds = self.rt.store.list_schedules(enabled_only=False)
            if not scheds:
                return self._wrap_result("Chưa có lịch kiểm tra định kỳ nào. Chú Cuội có thể nhắn ví dụ: *\"Mỗi 30 phút kiểm tra server P6-06\"* để em tự đặt lịch ạ.", elapsed=time.time() - t0)
            lines = ["**Danh sách lịch kiểm tra định kỳ hiện có:**"]
            for s in scheds[:15]:
                iv = int(s.get("interval_sec") or 0)
                iv_str = f"mỗi {iv // 60} phút" if iv >= 60 else f"mỗi {iv} giây"
                st = "Đang bật" if s.get("enabled") else "Đã tắt"
                lines.append(f"- `{s['id']}` — **{s['name']}** ({iv_str}, {st})")
            return self._wrap_result("\n".join(lines), elapsed=time.time() - t0)

        m1 = _SCHEDULE_CREATE_RX.match(text)
        m2 = _SCHEDULE_CREATE_ALT_RX.match(text) if not m1 else None
        if not m1 and not m2:
            return None

        if m1:
            num, unit, goal = m1.group(1), m1.group(2), m1.group(3).strip(" .?!")
        else:
            goal, num, unit = m2.group(1).strip(" .?!"), m2.group(2), m2.group(3)

        if len(goal) < 4:
            return None
        interval_sec = _unit_to_seconds(num, unit)
        spec = _infer_task_spec_from_text(goal)
        sch = self.rt.scheduler.add_schedule(
            name=goal[:100],
            kind="recurring",
            task_template={
                "title": f"[Định kỳ] {goal[:80]}",
                "description": goal,
                "kind": spec["kind"],
                "payload": spec["payload"],
            },
            run_at=time.time() + interval_sec,
            interval_sec=interval_sec,
        )
        human_iv = f"{num or 1} {unit}"
        reply = (
            f"✅ Em đã tự thiết lập **lịch kiểm tra định kỳ** cho Chú Cuội:\n"
            f"- **Nội dung:** {goal}\n"
            f"- **Chu kỳ:** mỗi {human_iv} ({interval_sec} giây)\n"
            f"- **Loại xử lý:** `{spec['kind']}` (chạy nền trên Worker, tự báo thanh trạng thái khi có kết quả)\n"
            f"- **Mã lịch:** `{sch['id']}`\n\n"
            f"Chú Cuội không cần thao tác gì thêm; muốn xem lại chỉ cần nhắn *\"xem lịch định kỳ\"* ạ."
        )
        return self._wrap_result(reply, elapsed=time.time() - t0)

    # ----- 3. Giao việc chạy nền trực tiếp từ chat -----
    def _handle_background_dispatch(self, goal, emit=None):
        t0 = time.time()
        spec = _infer_task_spec_from_text(goal)
        t = self.rt.engine.submit_task(
            title=goal[:120],
            description=goal,
            kind=spec["kind"],
            payload=spec["payload"],
            priority=6,
        )
        reply = (
            f"⚡ Em đã đưa việc này vào **hàng đợi chạy nền** (2 Worker tự xử lý, đóng app vẫn chạy):\n"
            f"- **Tác vụ:** {t['title']}\n"
            f"- **Mã:** `{t['id']}` • **Loại:** `{spec['kind']}`\n"
            f"- Khi hoàn tất em sẽ tự gửi thông báo trên thanh trạng thái cho Chú Cuội ạ."
        )
        return self._wrap_result(reply, elapsed=time.time() - t0)

    # ----- 4. Tự động phân tách & chạy song song 2 Worker cho yêu cầu kiểm tra tổng hợp -----
    def _try_handle_multi_diagnostic(self, text, emit=None, cancel_event=None):
        tl = text.lower()
        # Chỉ kích hoạt khi người dùng hỏi kiểm tra / rà soát / tổng hợp từ 2 hạng mục hạ tầng trở lên
        if not any(v in tl for v in ("kiểm tra", "rà soát", "tình trạng", "sức khỏe", "tổng hợp", "quét")):
            return None
        # Không cướp các yêu cầu sửa code/file
        if any(v in tl for v in ("sửa file", "sửa code", "viết code", "tạo file", "xóa file", "commit", "push", "build")):
            return None

        sub_specs = []
        if any(k in tl for k in ("máy", "ram", "hệ thống", "điện thoại", "health")):
            sub_specs.append(("Kiểm tra sức khỏe máy", "health_check", {}))
        if any(k in tl for k in ("server", "p6-06", "docker")):
            sub_specs.append(("Kiểm tra Server P6-06", "tool_call", {"tool": "server_manage", "args": {"action": "status"}}))
        if any(k in tl for k in ("home assistant", "nhà thông minh", "điện năng")):
            sub_specs.append(("Kiểm tra Home Assistant", "tool_call", {"tool": "ha_control", "args": {"action": "summary"}}))
        if any(k in tl for k in ("mạng lan", "quét lan", "wifi")):
            sub_specs.append(("Quét mạng LAN", "tool_call", {"tool": "scan_lan", "args": {}}))

        # Chỉ dùng điều phối đa Worker khi có >= 2 mục độc lập
        if len(sub_specs) < 2:
            return None

        t0 = time.time()
        steps_out = []
        created_ids = []
        for idx, (title, kind, payload) in enumerate(sub_specs, 1):
            t = self.rt.engine.submit_task(title=title, description=text[:200], kind=kind, payload=payload, priority=7)
            created_ids.append((idx, t["id"], title, kind))
            if emit:
                emit({
                    "type": "tool_start",
                    "step_id": t["id"],
                    "step_index": idx,
                    "turn": 1,
                    "tool": f"pro_max:{kind}",
                    "label": f"[Worker] {title}",
                    "args": payload,
                })

        # Chờ tối đa 45s để 2 Worker chạy song song và báo kết quả ngay trong khung chat
        deadline = time.time() + 45.0
        done_ids = set()
        results_map = {}
        while len(done_ids) < len(created_ids) and time.time() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                break
            for idx, tid, title, kind in created_ids:
                if tid in done_ids:
                    continue
                cur = self.rt.store.get_task(tid)
                if cur and cur["status"] in ("COMPLETED", "FAILED", "CANCELLED", "WAITING_APPROVAL"):
                    done_ids.add(tid)
                    results_map[tid] = cur
                    st_ui = "done" if cur["status"] == "COMPLETED" else "error"
                    steps_out.append({
                        "step_id": tid,
                        "tool": f"pro_max:{kind}",
                        "label": f"[Worker] {title}",
                        "args": {},
                        "result": cur.get("result") or {"error": cur.get("error", "")},
                        "status": st_ui,
                        "elapsed": round(time.time() - t0, 1),
                    })
                    if emit:
                        emit({
                            "type": "tool_end",
                            "step_id": tid,
                            "step_index": idx,
                            "tool": f"pro_max:{kind}",
                            "label": f"[Worker] {title}",
                            "status": st_ui,
                            "elapsed": round(time.time() - t0, 1),
                            "result": cur.get("result") or {"error": cur.get("error", "")},
                        })
            if len(done_ids) < len(created_ids):
                time.sleep(0.2)

        # Tổng hợp báo cáo trung thực từ kết quả thật
        lines = [f"⚡ **AI Brain đã tự chia {len(created_ids)} tác vụ chạy song song trên 2 Worker** ({round(time.time() - t0, 1)}s):"]
        for _, tid, title, _ in created_ids:
            cur = results_map.get(tid) or self.rt.store.get_task(tid)
            st = cur["status"] if cur else "UNKNOWN"
            if st == "COMPLETED":
                res = cur.get("result") or {}
                preview = self._summarize_task_result(title, res)
                lines.append(f"- ✅ **{title}:** {preview}")
            elif st == "FAILED":
                lines.append(f"- ❌ **{title} (FAILED):** {redact_text(cur.get('error', 'Lỗi không rõ'))[:160]}")
            elif st == "WAITING_APPROVAL":
                lines.append(f"- 🔐 **{title}:** Đang chờ Chú Cuội duyệt (nhắn *\"duyệt\"* hoặc *\"từ chối\"* ngay tại đây).")
            else:
                lines.append(f"- ⏳ **{title}:** Đang chạy nền (`{st}` — mã `{tid}`), xong sẽ báo thông báo.")

        return self._wrap_result("\n".join(lines), steps=steps_out, elapsed=time.time() - t0)

    def _summarize_task_result(self, title, res):
        if not isinstance(res, dict):
            return redact_text(str(res))[:180]
        if "checks" in res:
            ch = res["checks"]
            ram = (ch.get("ram") or {}).get("available_mb")
            disk = (ch.get("disk") or {}).get("free_mb")
            ok_str = "Khỏe" if res.get("ok") else "Có cảnh báo"
            return f"{ok_str} • RAM trống {ram} MB • Ổ đĩa trống {disk} MB"
        out = res.get("output")
        if isinstance(out, dict):
            if out.get("error"):
                return f"Lỗi: {redact_text(out['error'])[:150]}"
            txt = json.dumps(out, ensure_ascii=False)
            return redact_text(txt)[:220] + ("..." if len(txt) > 220 else "")
        return redact_text(json.dumps(res, ensure_ascii=False))[:200]
