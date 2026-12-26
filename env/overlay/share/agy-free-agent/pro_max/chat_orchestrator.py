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
from .workspace_auth import parse_grant_instruction

_APPROVE_RX = re.compile(r"(?i)^(duyệt|đồng ý|ok duyệt|cho phép|approve)(\s+apr_[a-z0-9_]+)?$")
_REJECT_RX = re.compile(r"(?i)^(từ chối|không duyệt|hủy duyệt|reject)(\s+apr_[a-z0-9_]+)?$")
_REVOKE_WS_RX = re.compile(r"(?i)^(thu hồi quyền workspace|hủy quyền workspace|revoke workspace)\b")

_SCHEDULE_LIST_RX = re.compile(r"(?i)(xem|liệt kê|danh sách).*(lịch định kỳ|lịch kiểm tra|schedules?)")
_SCHEDULE_CLEAR_RX = re.compile(r"(?i)(xóa|xoá|tắt|hủy|huỷ|dừng).*(lịch định kỳ|lịch kiểm tra|tất cả lịch|schedules?)")
_SCHEDULE_CREATE_RX = re.compile(
    r"(?i)(?:đặt lịch|lên lịch|tạo lịch|hẹn lịch|kiểm tra định kỳ|nhắc định kỳ).*?(?:mỗi|cứ|hằng|hàng)\s+(\d+)?\s*(giây|phút|giờ|tiếng|ngày)\s+(?:một lần\s+)?(.+)"
)
_SCHEDULE_CREATE_ALT_RX = re.compile(
    r"(?i)(?:đặt lịch|lên lịch|tạo lịch|kiểm tra định kỳ)\s+(.+?)\s+(?:mỗi|cứ)\s+(\d+)\s*(giây|phút|giờ|tiếng|ngày)"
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


_COMPLEX_CODE_VERB_RX = re.compile(
    r"(?i)(sửa lỗi|fix\s+bug|debug|refactor|nâng cấp|triển khai|tối ưu code|viết test|chạy test|sửa file|sửa code|kiểm tra lỗi code)"
)
_CODE_TARGET_RX = re.compile(
    r"(?i)(/[A-Za-z0-9_.\-/]+|[A-Za-z0-9_\-]+\.(?:py|js|ts|java|sh|html|css|json)|dự án|project|module|unittest|traceback|bug)"
)
_FILE_PATH_EXTRACT_RX = re.compile(r"(/[A-Za-z0-9_.\-/]+\.(?:py|js|ts|java|sh|json))")


_WS_APPROVE_RX = re.compile(r"(?i)^(đồng ý|ok|okê|duyệt|cho phép|được|ừ|uh|yes|approve|làm đi|tiếp tục đi)[!. ]*$")
_WS_REJECT_RX = re.compile(r"(?i)^(từ chối|không|ko|hủy|huỷ|thôi|no|reject|dừng)[!. ]*$")


class ChatOrchestrator:
    def __init__(self, runtime):
        self.rt = runtime

    def is_complex_coding_task(self, text):
        """Phân loại độ phức tạp: chỉ kích hoạt Dual-Brain cho yêu cầu sửa/debug/refactor code trên mục tiêu có sẵn; việc tạo app/project mới hoặc việc đơn giản đi thẳng qua agent_core."""
        t = str(text or "").strip()
        if len(t) < 16:
            return False
        if self.rt.router.can_handle_without_model(t):
            return False
        tl = t.lower()
        # Yêu cầu tạo ứng dụng/project mới tinh -> đi thẳng vào agent_core để LLM tự thực thi (vẫn được bảo vệ bởi WorkspaceAuthorizer ở tầng tool)
        if any(k in tl for k in ("project:", "xây dựng một ứng dụng", "tạo ứng dụng", "tạo project mới", "tạo một trang web")):
            return False
        return bool(_COMPLEX_CODE_VERB_RX.search(t) and _CODE_TARGET_RX.search(t))

    def _try_handle_workspace_grant(self, text, session_id="default", turn_messages=None, emit=None, cancel_event=None):
        """
        Nhận diện chỉ thị cấp/thu hồi/phê duyệt quyền workspace tường minh từ người dùng trong chat.
        Trả (handled_response_or_None, grant_just_created_bool).
        - Nếu đang có pending request cho dự án Documents và người dùng nhắn "đồng ý" -> cấp quyền đúng dự án đó (tạo thư mục nếu dự án mới) và tự làm tiếp ngay.
        - Nếu chỉ là lệnh cấp quyền -> tạo grant và trả phản hồi xác nhận ngay.
        - Nếu vừa cấp quyền vừa giao việc -> tạo grant rồi trả (None, True) để tiếp tục xử lý việc trong cùng lượt.
        """
        ws_auth = getattr(self.rt, "workspace_auth", None)
        if ws_auth is None:
            return None, False

        t0 = time.time()
        pending = ws_auth.get_pending_request(session_id)
        if pending is not None:
            if _WS_APPROVE_RX.match(text):
                ws_auth.clear_pending_request(session_id)
                grant, err = ws_auth.grant_workspace(
                    session_id,
                    pending["project_root"],
                    pending["permissions"],
                    granted_by="user_approval",
                    explicit_switch=True,
                    create_if_missing=True,
                )
                if err:
                    out = self._wrap_result(f"⚠️ Không thể cấp quyền cho `{pending['project_root']}`: {err}", steps=[], elapsed=time.time() - t0)
                    return out, False
                perms_str = ", ".join(sorted(grant.permissions))
                if self.rt.core is not None and turn_messages:
                    resume_msgs = list(turn_messages)
                    resume_msgs.append({
                        "role": "user",
                        "parts": [{
                            "text": (
                                f"[HỆ THỐNG] Chú Cuội đã ĐỒNG Ý cấp quyền `{perms_str}` cho đúng dự án `{grant.project_root}`. "
                                f"Hãy thực hiện tiếp thao tác vừa chờ (`{pending.get('tool', '')}` → `{pending.get('target', '')}`) "
                                "ngay trong thư mục dự án này, tuyệt đối không ghi ra ngoài."
                            )
                        }],
                    })
                    res = self.rt.core.run_agent_turn(
                        resume_msgs,
                        emit=emit,
                        cancel_event=cancel_event,
                        session_id=session_id,
                    )
                    res["workspace_granted"] = True
                    res["grant"] = grant.to_dict()
                    return res, True
                out = self._wrap_result(
                    f"✅ Đã mở quyền `{perms_str}` cho dự án `{grant.project_root}`. Chú Cuội có thể giao việc tiếp ngay ạ!",
                    steps=[],
                    elapsed=time.time() - t0,
                )
                out.update({"workspace_granted": True, "grant": grant.to_dict()})
                return out, True

            if _WS_REJECT_RX.match(text):
                ws_auth.clear_pending_request(session_id)
                out = self._wrap_result(
                    f"🛑 Đã hủy yêu cầu truy cập `{pending['project_root']}`. Em không đụng vào thư mục này ạ.",
                    steps=[],
                    elapsed=time.time() - t0,
                )
                out["workspace_rejected"] = True
                return out, False

        if _REVOKE_WS_RX.match(text):
            ws_auth.clear_pending_request(session_id)
            revoked = ws_auth.revoke_workspace(session_id)
            msg = "✅ Đã thu hồi quyền workspace của phiên chat này." if revoked else "ℹ️ Phiên chat này hiện chưa có quyền workspace nào."
            out = self._wrap_result(msg, steps=[], elapsed=time.time() - t0)
            out["workspace_revoked"] = revoked
            return out, False

        parsed = parse_grant_instruction(text)
        if not parsed:
            return None, False

        grant, err = ws_auth.grant_workspace(
            session_id,
            parsed["project_root"],
            parsed["permissions"],
            granted_by="user",
            explicit_switch=False,
        )
        if err:
            out = self._wrap_result(
                f"🔒 **[NEEDS_AUTHORIZATION] Không thể cấp quyền workspace**\n\n{err}\n\n"
                "Nếu Chú Cuội muốn đổi sang workspace khác hoặc thay đổi tập quyền, vui lòng nhắn `thu hồi quyền workspace` trước rồi cấp lại nhé.",
                steps=[],
                elapsed=time.time() - t0,
            )
            out.update({"needs_authorization": True, "auth_status": "NEEDS_AUTHORIZATION"})
            return out, False

        if parsed["only_grant"]:
            perms_str = ", ".join(sorted(grant.permissions))
            reply = (
                f"✅ **Đã cấp quyền Workspace cho phiên này**\n\n"
                f"- **project_root:** `{grant.project_root}`\n"
                f"- **permissions:** `{perms_str}`\n"
                f"- **Phạm vi bảo vệ:** Các quyền không có trong danh sách trên (như `DELETE`/`GIT` nếu không cấp) và mọi truy cập ra ngoài `{grant.project_root}` vẫn bị chặn tuyệt đối.\n\n"
                "Chú Cuội có thể giao việc ngay, các lượt chat và tác vụ tiếp theo sẽ tự dùng quyền này ạ."
            )
            out = self._wrap_result(reply, steps=[], elapsed=time.time() - t0)
            out.update({"workspace_granted": True, "grant": grant.to_dict()})
            return out, True

        return None, True

    def try_handle(self, user_text, emit=None, cancel_event=None, turn_messages=None, session_id="default"):
        """
        Thử điều phối trực tiếp qua Pro Max Brain/TaskEngine/Scheduler/DualBrain.
        Trả dict giống kết quả `run_agent_turn` nếu đã xử lý, hoặc trả `None` để chạy luồng chat chuẩn.
        """
        text = str(user_text or "").strip()
        if not text:
            return None

        # 0. Xử lý cấp/thu hồi/phê duyệt quyền Workspace tường minh từ người dùng
        ws_res, _ = self._try_handle_workspace_grant(
            text,
            session_id=session_id,
            turn_messages=turn_messages,
            emit=emit,
            cancel_event=cancel_event,
        )
        if ws_res is not None:
            return ws_res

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

        # 5. Yêu cầu lập trình phức tạp -> Dual-Brain (Planner -> Executor -> Reviewer + Replan hữu hạn)
        if self.rt.core is not None and turn_messages is not None and self.is_complex_coding_task(text):
            return self._handle_dual_brain_coding(
                text,
                turn_messages=turn_messages,
                session_id=session_id,
                emit=emit,
                cancel_event=cancel_event,
            )

        return None

    def _handle_dual_brain_coding(self, text, turn_messages, session_id="default", emit=None, cancel_event=None):
        """
        Chạy chu trình Dual-Brain thực tế cho yêu cầu lập trình phức tạp:
        - Planner: chọn subagent role + chạy ProjectIntelligence analyze_impact nếu có file.
        - Executor: chạy core.run_agent_turn (edit_file/write_file tự đi qua WorkspaceGuard).
        - Reviewer: kiểm tra độc lập py_compile + test_*.py liên quan; nếu fail -> replan tối đa 1 lần.
        - Tuyệt đối không báo PASS nếu Reviewer thất bại.
        """
        import os, sys, glob
        t0 = time.time()
        mentioned_files = [p for p in _FILE_PATH_EXTRACT_RX.findall(text) if os.path.isfile(p)]
        all_steps = []
        touched_py = []
        last_exec_res = None
        trace = {"planner_called": False, "executor_called": False, "reviewer_called": False, "project_intel_called": False}

        # Kiểm tra Workspace Authorization: nếu người dùng chưa chỉ định dự án/file cụ thể và phiên chưa có grant -> HỎI LẠI, tuyệt đối không tự chọn dự án trong Documents
        ws_auth = getattr(self.rt, "workspace_auth", None)
        active_grant = ws_auth.get_grant(session_id) if ws_auth is not None else None
        if ws_auth is not None and not mentioned_files and active_grant is None:
            disc = ws_auth.discover_projects()
            proj_names = [p["name"] for p in (disc.get("projects") or [])]
            ws_auth._audit(
                "workspace_auth_denied",
                details={"scope_id": session_id, "reason": "unspecified_project_in_chat", "discovered_count": len(proj_names)},
                status="blocked",
            )
            listing = "\n".join(f"- `{n}`" for n in proj_names[:20]) if proj_names else "- (Chưa phát hiện dự án nào trong Documents)"
            reply_msg = (
                "🔒 **[NEEDS_AUTHORIZATION] Chưa xác định dự án làm việc**\n\n"
                "Em tuyệt đối không tự chọn dự án trong `/storage/emulated/0/Documents` để tránh đụng nhầm code thật của Chú Cuội.\n\n"
                f"**Các dự án đang có trong Documents (chỉ đọc metadata `DISCOVER`):**\n{listing}\n\n"
                f"**Workspace thử nghiệm riêng:** `{ws_auth.lab_root}`\n\n"
                "Chú Cuội vui lòng chỉ định rõ **đường dẫn dự án (`project_root`)** và **quyền cho phép** (`READ`, `WRITE`, `BUILD`, `GIT`...) trước khi em thực thi nhé."
            )
            out = self._wrap_result(reply_msg, steps=[], elapsed=time.time() - t0)
            out.update({
                "needs_authorization": True,
                "auth_status": "NEEDS_AUTHORIZATION",
                "pro_max_handled": True,
                "dual_brain_trace": trace,
            })
            return out

        # Chuẩn bị impact từ ProjectIntelligence trước khi giao cho Executor
        impact_notes = []
        for fp in mentioned_files[:3]:
            if fp.endswith(".py"):
                imp = self.rt.project_intel.analyze_impact(os.path.dirname(os.path.abspath(fp)), os.path.basename(fp))
                trace["project_intel_called"] = True
                if imp.get("found"):
                    impact_notes.append(f"{os.path.basename(fp)} -> phụ thuộc: {imp.get('direct_dependents', [])}, API: {imp.get('affected_apis', [])}")

        def _exec_step(plan_obj, attempt, prev_review):
            nonlocal last_exec_res
            trace["planner_called"] = True
            trace["executor_called"] = True
            msgs = list(turn_messages)
            extra = f"[Dual-Brain Planner | Role={plan_obj['subagent_role']} | Lần={attempt}]"
            if active_grant is not None:
                extra += f"\n[Authorized Workspace: project_root={active_grant.project_root} | permissions={sorted(active_grant.permissions)}]"
            if impact_notes:
                extra += "\nPhạm vi ảnh hưởng (Project Intelligence): " + "; ".join(impact_notes)
            if prev_review and not prev_review.get("approved"):
                extra += f"\n[Reviewer báo CHƯA ĐẠT ở lần trước]: {json.dumps(prev_review.get('evidence', []), ensure_ascii=False)[:400]}\nHãy sửa đúng lỗi trên rồi kiểm chứng lại."
            msgs.append({"role": "user", "parts": [{"text": extra}]})

            res = self.rt.core.run_agent_turn(
                msgs,
                emit=emit,
                cancel_event=cancel_event,
                max_turns=10,
                session_id=session_id,
                max_auto_continues=2,
            )
            last_exec_res = res
            for st in (res.get("steps") or []):
                all_steps.append(st)
                if st.get("tool") in ("edit_file", "write_file") and st.get("status") == "done":
                    p = (st.get("result") or {}).get("path") or (st.get("args") or {}).get("path")
                    if p and str(p).endswith(".py") and p not in touched_py:
                        touched_py.append(p)
            return res

        # Chạy vòng Dual-Brain với tối đa 1 lần replan (tiết kiệm quota)
        prev_max = self.rt.dual_brain.max_replans
        self.rt.dual_brain.max_replans = 1
        try:
            plan_obj = self.rt.dual_brain.plan(text, target_files=mentioned_files if mentioned_files else None)
            trace["planner_called"] = True
            final_review = None
            attempts_used = 0
            for attempt in range(1, self.rt.dual_brain.max_replans + 2):
                attempts_used = attempt
                exec_res = _exec_step(plan_obj, attempt, final_review)
                if exec_res.get("cancelled"):
                    break
                check_files = list(dict.fromkeys(touched_py + [f for f in mentioned_files if f.endswith(".py")]))
                # Tìm file test_*.py cùng thư mục với file vừa sửa (nếu có) để Reviewer chạy kiểm thử độc lập
                test_cmd = None
                for cf in check_files:
                    tdir = os.path.dirname(os.path.abspath(cf))
                    cands = sorted(glob.glob(os.path.join(tdir, "test_*.py")))
                    if cands:
                        test_cmd = [sys.executable, cands[0]]
                        break
                final_review = self.rt.dual_brain.review(exec_res, check_files=check_files, test_cmd=test_cmd)
                trace["reviewer_called"] = True
                if final_review.get("approved"):
                    break
        finally:
            self.rt.dual_brain.max_replans = prev_max

        elapsed = round(time.time() - t0, 2)
        reply = (last_exec_res or {}).get("reply", "").strip()
        approved = bool(final_review and final_review.get("approved"))

        # Không bao giờ báo PASS khi Reviewer thất bại!
        if not approved and final_review is not None:
            reply = (
                f"⚠️ **Dual-Brain Reviewer xác minh CHƯA ĐẠT** (sau {attempts_used} lượt, vai trò `{plan_obj['subagent_role']}`):\n"
                f"- Bằng chứng lỗi: `{json.dumps(final_review.get('evidence', []), ensure_ascii=False)[:350]}`\n\n"
                + reply
            )

        out = self._wrap_result(reply, steps=all_steps, elapsed=elapsed)
        out["cancelled"] = bool((last_exec_res or {}).get("cancelled"))
        out["dual_brain"] = {
            "role": plan_obj["subagent_role"],
            "attempts": attempts_used,
            "approved": approved,
            "review": final_review,
            "trace": trace,
        }
        self.rt.record_verified_outcome(session_id, text, out, role=plan_obj["subagent_role"], verified_override=approved)
        return out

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
        if len(text) > 220 or text.count("\n") > 2:
            return None
        t0 = time.time()
        if _SCHEDULE_CLEAR_RX.search(text):
            try:
                import sqlite3
                conn = sqlite3.connect(self.rt.store.db_path, timeout=5.0)
                cur = conn.execute("DELETE FROM schedules")
                cnt = cur.rowcount
                conn.commit()
                conn.close()
            except Exception:
                cnt = 0
            return self._wrap_result(f"✅ Đã tắt và xóa toàn bộ **{cnt}** lịch kiểm tra định kỳ rồi ạ.", elapsed=time.time() - t0)

        if _SCHEDULE_LIST_RX.search(text):
            scheds = self.rt.store.list_schedules(enabled_only=False)
            if not scheds:
                return self._wrap_result("Chưa có lịch kiểm tra định kỳ nào. Chú Cuội có thể nhắn ví dụ: *\"Đặt lịch mỗi 30 phút kiểm tra server P6-06\"* để em tự đặt lịch ạ.", elapsed=time.time() - t0)
            lines = ["**Danh sách lịch kiểm tra định kỳ hiện có:**"]
            for s in scheds[:15]:
                iv = int(s.get("interval_sec") or 0)
                iv_str = f"mỗi {iv // 60} phút" if iv >= 60 else f"mỗi {iv} giây"
                st = "Đang bật" if s.get("enabled") else "Đã tắt"
                lines.append(f"- `{s['id']}` — **{s['name']}** ({iv_str}, {st})")
            return self._wrap_result("\n".join(lines), elapsed=time.time() - t0)

        # Không bao giờ bắt nhầm câu đợi build một lần thành lịch lặp vĩnh viễn
        if any(k in text.lower() for k in ("đến khi nào", "khi nào build xong", "build xong thì")):
            return None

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
        # Chỉ kích hoạt cho câu lệnh ngắn hỏi kiểm tra hạ tầng trực tiếp; prompt dài / spec dự án luôn đi thẳng cho LLM
        if len(text) > 220 or text.count("\n") > 2:
            return None
        tl = text.lower()
        # Chỉ kích hoạt khi người dùng hỏi kiểm tra / rà soát / tổng hợp từ 2 hạng mục hạ tầng trở lên
        if not any(v in tl for v in ("kiểm tra", "rà soát", "tình trạng", "sức khỏe", "tổng hợp", "quét")):
            return None
        # Không cướp các yêu cầu xây dựng ứng dụng / sửa code / thiết kế giao diện
        if any(v in tl for v in (
            "sửa file", "sửa code", "viết code", "tạo file", "xóa file", "commit", "push", "build",
            "xây dựng", "tạo project", "tạo dự án", "ứng dụng", "giao diện", "html", "css",
            "javascript", "dashboard", "project:", "thiết kế",
        )):
            return None

        # Loại bỏ các cụm phủ định ("không cần docker", "không dùng server"...) trước khi đếm hạng mục
        tl_clean = re.sub(r"(?i)không\s+(?:cần|dùng|sử dụng|cài|chạy)\s+[^\n.;,]+", "", tl)

        sub_specs = []
        if any(k in tl_clean for k in ("máy", "ram", "hệ thống", "điện thoại", "health")):
            sub_specs.append(("Kiểm tra sức khỏe máy", "health_check", {}))
        if any(k in tl_clean for k in ("server", "p6-06", "docker")):
            sub_specs.append(("Kiểm tra Server P6-06", "tool_call", {"tool": "server_manage", "args": {"action": "status"}}))
        if any(k in tl_clean for k in ("home assistant", "nhà thông minh", "điện năng")):
            sub_specs.append(("Kiểm tra Home Assistant", "tool_call", {"tool": "ha_control", "args": {"action": "summary"}}))
        if any(k in tl_clean for k in ("mạng lan", "quét lan", "wifi")):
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
