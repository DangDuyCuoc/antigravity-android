#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Antigravity AI Agent (CLI Edition - Live Timeline & Streaming)
Features:
- Shared engine (agent_core.py) with streaming shell execution (NO 30s timeout kill!)
- Real-time Antigravity-style vertical Timeline in Terminal
- Live stdout/stderr streaming + elapsed timer + Ctrl+C to cancel only current task
- Background Task Manager (tasks / kill <id>)
- Multi-Model & Multi-API Key Failover with Quota Tracker
"""

import os
import sys
import json
import signal
import threading

# Ensure local directory is importable
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import agent_core as core

# ANSI Terminal Colors
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"
GREEN = "\033[92m"
CYAN = "\033[96m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
RED = "\033[91m"
MAGENTA = "\033[95m"
GRAY = "\033[90m"


class CLITimelineRenderer:
    """Hiển thị Timeline thời gian thực giống Antigravity ngay trên Terminal."""

    def __init__(self):
        self._has_status_line = False
        self._at_line_start = True
        self._last_step_id = None
        self._lock = threading.Lock()

    def _clear_status_line(self):
        if self._has_status_line:
            sys.stdout.write("\r\033[K")
            sys.stdout.flush()
            self._has_status_line = False
            self._at_line_start = True

    def _write_status_line(self, text):
        if not self._at_line_start:
            sys.stdout.write("\n")
            self._at_line_start = True
        sys.stdout.write(f"\r\033[K{text}")
        sys.stdout.flush()
        self._has_status_line = True

    def handle_event(self, ev):
        with self._lock:
            etype = ev.get("type")

            if etype == "thinking":
                turn = ev.get("turn", 1)
                msg = ev.get("message", "Đang suy nghĩ...")
                self._write_status_line(f"{CYAN}├─ 🧠 [Vòng {turn}] {msg} {DIM}(Ctrl+C để dừng){RESET}")

            elif etype == "model_switch":
                self._clear_status_line()
                msg = ev.get("message", "")
                print(f"{YELLOW}├─ 🔄 {msg}{RESET}", flush=True)

            elif etype == "assistant_note":
                self._clear_status_line()
                txt = ev.get("text", "").strip()
                if txt:
                    first_line = txt.splitlines()[0][:120]
                    print(f"{BLUE}├─ 💭 {first_line}{RESET}", flush=True)

            elif etype == "tool_start":
                self._clear_status_line()
                idx = ev.get("step_index", 1)
                tool = ev.get("tool", "")
                label = ev.get("label", tool)
                self._last_step_id = ev.get("step_id")
                print(f"{YELLOW}├─ ⚙️  Bước #{idx}: {BOLD}{label}{RESET}", flush=True)
                self._at_line_start = True

            elif etype == "tool_output":
                self._clear_status_line()
                stream = ev.get("stream", "stdout")
                text = ev.get("text", "")
                color = RED if stream == "stderr" else GRAY
                for line in text.splitlines(True):
                    if self._at_line_start:
                        sys.stdout.write(f"{DIM}│  {RESET}{color}")
                    sys.stdout.write(line)
                    if line.endswith("\n"):
                        sys.stdout.write(RESET)
                        self._at_line_start = True
                    else:
                        self._at_line_start = False
                sys.stdout.flush()

            elif etype == "tool_heartbeat":
                elapsed = ev.get("elapsed", 0)
                self._write_status_line(
                    f"{DIM}│  ⏳ Đang chạy... {elapsed:.0f}s  [Nhấn Ctrl+C để dừng lệnh]{RESET}"
                )

            elif etype == "tool_end":
                self._clear_status_line()
                if not self._at_line_start:
                    sys.stdout.write(f"{RESET}\n")
                    self._at_line_start = True
                status = ev.get("status", "done")
                elapsed = ev.get("elapsed", 0)
                rc = ev.get("exit_code")
                rc_str = f" • exit={rc}" if rc is not None else ""
                if status == "done":
                    print(f"{GREEN}│  └─ ✅ Xong ({elapsed}s{rc_str}){RESET}", flush=True)
                elif status == "cancelled":
                    print(f"{YELLOW}│  └─ ⏹️  Đã dừng theo yêu cầu ({elapsed}s){RESET}", flush=True)
                elif status == "timeout":
                    print(f"{RED}│  └─ ⏱️  Đạt giới hạn timeout ({elapsed}s){RESET}", flush=True)
                else:
                    print(f"{RED}│  └─ ❌ Lỗi ({elapsed}s{rc_str}){RESET}", flush=True)

            elif etype == "error":
                self._clear_status_line()
                print(f"{RED}├─ ❌ {ev.get('message', 'Lỗi không xác định')}{RESET}", flush=True)

    def finish(self, elapsed, cancelled=False, steps_count=0):
        with self._lock:
            self._clear_status_line()
            if not self._at_line_start:
                sys.stdout.write(f"{RESET}\n")
                self._at_line_start = True
            if cancelled:
                print(f"{YELLOW}└─ ⏹️  Đã dừng tác vụ ({steps_count} bước • {elapsed}s){RESET}", flush=True)
            else:
                print(f"{GREEN}└─ ✨ Hoàn thành ({steps_count} bước • {elapsed}s){RESET}", flush=True)


def print_banner(info):
    w = 46
    bar = "=" * w
    subbar = "-" * w
    model = info.get("active_model", core.MODELS[0])
    prov = info.get("active_provider_name", "Google Gemini")
    pct = info.get("remaining_percent", 100)
    mode = info.get("agent_mode", "fast")
    mode_label = "🧠 Code Pro (an toàn)" if mode == "pro" else "⚡ Nhanh (fast)"
    print(f"{BOLD}{GREEN}{bar}{RESET}")
    print(f"{BOLD}{GREEN}   ⚡ AI AGENT CLI (LIVE TIMELINE EDITION)   {RESET}")
    print(f"{BOLD}{GREEN}{bar}{RESET}")
    print(f"{CYAN}• Nguồn AI: {prov}{RESET}")
    print(f"{CYAN}• Chế độ  : {mode_label}{RESET}")
    print(f"{CYAN}• Model   : {model}{RESET}")
    print(f"{CYAN}• Hạn mức : {pct}% khả dụng{RESET}")
    print(f"{CYAN}• Web UI  : http://localhost:5000{RESET}")
    print(f"{CYAN}• Timeout : Linh hoạt (mặc định 600s / nền){RESET}")
    print(f"{BOLD}{YELLOW}{subbar}{RESET}")
    print(f"{BOLD}{YELLOW}📋 CÁC LỆNH CHAT (tại AI>):{RESET}")
    print(f"{YELLOW}  - key [1|2|3]: Xem / chọn Key (Gemini/OR/Groq){RESET}")
    print(f"{YELLOW}  - mode [fast|pro]: Đổi chế độ Nhanh / Code Pro{RESET}")
    print(f"{YELLOW}  - new        : Tạo phiên chat mới{RESET}")
    print(f"{YELLOW}  - quota      : Xem hạn mức & Model failover{RESET}")
    print(f"{YELLOW}  - tasks      : Xem các tác vụ chạy nền{RESET}")
    print(f"{YELLOW}  - kill <id>  : Dừng một tác vụ chạy nền{RESET}")
    print(f"{YELLOW}  - Ctrl+C     : Dừng lệnh đang chạy (giữ chat){RESET}")
    print(f"{YELLOW}  - help / exit: Hướng dẫn / Thoát CLI{RESET}")
    print(f"{BOLD}{BLUE}{subbar}{RESET}")
    print(f"{BOLD}{BLUE}🛠️  CÁC LỆNH TỪ SHELL (dấu $):{RESET}")
    print(f"{BLUE}  - ai         : Chat CLI trực tiếp{RESET}")
    print(f"{BLUE}  - ai web     : Mở chat Web trên Chrome{RESET}")
    print(f"{BLUE}  - ai restart : Khởi động lại Web server{RESET}")
    print(f"{BLUE}  - ai restore : Khôi phục từ file backup{RESET}")
    print(f"{BOLD}{GREEN}{bar}{RESET}")


def main():
    info = core.quota_tracker.get_info()
    print_banner(info)

    history_file = os.path.join(core.AI_DIR, "cli_history.json")
    conversation_history = []
    if os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                conversation_history = json.load(f)
                if conversation_history:
                    turns = len(conversation_history) // 2
                    print(f"{CYAN}  🔄 Đã tải lại {turns} lượt hội thoại trước đó.{RESET}\n")
        except Exception:
            conversation_history = []

    while True:
        try:
            user_input = input(f"{BOLD}{GREEN}AI> {RESET}").strip()
        except EOFError:
            break
        except KeyboardInterrupt:
            print("\nTạm biệt Chú Cuội!")
            break

        if not user_input:
            continue
        low = user_input.lower()
        if low in ("exit", "quit"):
            print("Tạm biệt Chú Cuội!")
            break
        if low in ("new", "clear", "reset"):
            conversation_history = []
            if os.path.exists(history_file):
                try:
                    os.remove(history_file)
                except Exception:
                    pass
            print(f"{GREEN}✨ Đã làm mới cuộc trò chuyện!{RESET}")
            continue
        if low in ("help", "?"):
            print_banner(core.quota_tracker.get_info())
            continue
        if low in ("key", "keys", "provider") or low.startswith(("key ", "provider ")):
            parts = user_input.split(None, 1)
            if len(parts) == 2:
                chosen = core.set_active_provider(parts[1].strip())
                if chosen:
                    q = core.quota_tracker.get_info()
                    print(f"{GREEN}✅ Đã chuyển sang Key: {BOLD}{q['active_provider_name']}{RESET} (Model: {q['active_model']})")
                else:
                    print(f"{RED}❌ Không hợp lệ. Chọn: key 1 (gemini) | key 2 (openrouter) | key 3 (groq){RESET}")
            else:
                print(f"\n{CYAN}🔑 DANH SÁCH 3 API KEY:{RESET}")
                for idx, p in enumerate(core.list_providers_info(), 1):
                    mark = f"{GREEN}🟢 ĐANG DÙNG{RESET}" if p["active"] else f"{GRAY}⚪{RESET}"
                    print(f"  {idx}. {BOLD}{p['name']}{RESET} ({p['id']}) [{p['masked_key']}] — {mark}")
                    print(f"     Model mặc định: {p['default_model']}")
                print(f"{YELLOW}  💡 Gõ 'key 1' (Gemini), 'key 2' (OpenRouter) hoặc 'key 3' (Groq) để đổi.{RESET}\n")
            continue
        if low == "mode" or low.startswith("mode "):
            parts = user_input.split(None, 1)
            if len(parts) == 2:
                chosen = core.set_agent_mode(parts[1].strip())
                if chosen:
                    lbl = "🧠 Code Pro (sửa code an toàn, temperature=0.1)" if chosen == "pro" else "⚡ Nhanh (chat & chạy lệnh)"
                    print(f"{GREEN}✅ Đã chuyển chế độ sang: {BOLD}{lbl}{RESET}")
                else:
                    print(f"{RED}❌ Không hợp lệ. Chọn: mode fast | mode pro{RESET}")
            else:
                cur = core.get_agent_mode()
                lbl = "🧠 Code Pro (pro)" if cur == "pro" else "⚡ Nhanh (fast)"
                print(f"{CYAN}🎛️  Chế độ hiện tại: {BOLD}{lbl}{RESET}")
                print(f"{YELLOW}  💡 Gõ 'mode fast' (nhanh) hoặc 'mode pro' (sửa code an toàn) để đổi.{RESET}\n")
            continue
        if low in ("quota", "status"):
            q = core.quota_tracker.get_info()
            print(f"\n{CYAN}📊 THỐNG KÊ HẠN MỨC:{RESET}")
            print(f"  • Nguồn AI: {q.get('active_provider_name', 'Google Gemini')}")
            print(f"  • Model hiện tại: {q['active_model']}")
            print(f"  • Lượt đã dùng hôm nay: {q['used_today']}/{q['limit_today']} ({q['remaining_percent']}% khả dụng)")
            print(f"  • Token ước tính: {q['tokens_used']}")
            print(f"  • Trạng thái các Model failover:")
            for m, st in q.get("models_status", {}).items():
                icon = "🟢" if st == "active" else ("⚪" if st == "available" else "🔴")
                print(f"    - {icon} {m}: {st}")
            continue
        if low == "tasks":
            tasks = core.bg_tasks.list_tasks()
            if not tasks:
                print(f"{GRAY}  (Không có tác vụ nền nào){RESET}")
            else:
                print(f"\n{CYAN}🧵 DANH SÁCH TÁC VỤ NỀN:{RESET}")
                for t in tasks:
                    icon = "🟢" if t["status"] == "running" else ("✅" if t["status"] == "completed" else "🔴")
                    print(f"  {icon} {t['task_id']} [{t['status']}] ({t['elapsed']}s) — {t['label']}")
            continue
        if low.startswith("kill "):
            tid = user_input.split(None, 1)[1].strip()
            res = core.bg_tasks.kill_task(tid)
            print(f"{YELLOW}  {res.get('message') or res.get('error')}{RESET}")
            continue
        if low in ("plan", "plans"):
            plans = core.task_state.list_tasks()[:10]
            if not plans:
                print(f"{GRAY}  (Chưa có nhiệm vụ dài hạn nào được lưu){RESET}")
            else:
                print(f"\n{CYAN}📋 NHIỆM VỤ DÀI HẠN (TASK STATE):{RESET}")
                for pl in plans:
                    done_c = sum(1 for s in pl.get("steps", []) if s.get("status") == "done")
                    tot_c = len(pl.get("steps", []))
                    icon = "✅" if pl.get("status") == "completed" else "🔄"
                    print(f"  {icon} {pl['task_id']} [{pl.get('status')}] ({done_c}/{tot_c} bước) — {pl.get('goal', '')[:60]}")
                print(f"{YELLOW}  💡 Gõ 'resume <task_id>' hoặc 'resume' để tiếp tục nhiệm vụ chưa xong.{RESET}\n")
            continue
        if low == "resume" or low.startswith("resume "):
            parts = user_input.split(None, 1)
            tid = parts[1].strip() if len(parts) == 2 else ""
            if not tid:
                act = core.task_state.get_active_task("cli") or next((p for p in core.task_state.list_tasks() if p.get("status") != "completed"), None)
                tid = act["task_id"] if act else ""
            resume_prompt = core.task_state.get_resume_prompt(tid) if tid else None
            if not resume_prompt:
                print(f"{YELLOW}  ⚠️ Không tìm thấy nhiệm vụ chưa hoàn thành để khôi phục.{RESET}")
                continue
            print(f"{GREEN}🔄 Đang khôi phục nhiệm vụ {tid}...{RESET}")
            user_input = resume_prompt

        turn_messages = list(conversation_history)
        turn_messages.append({"role": "user", "parts": [{"text": user_input}]})

        print(f"\n{CYAN}┌─ 🚀 Bắt đầu xử lý yêu cầu...{RESET}", flush=True)
        renderer = CLITimelineRenderer()
        cancel_event = threading.Event()

        # Bắt Ctrl+C chỉ để dừng lệnh/lượt hiện tại, không thoát CLI
        old_sigint = signal.getsignal(signal.SIGINT)

        def _on_sigint(signum, frame):
            if not cancel_event.is_set():
                cancel_event.set()
                sys.stdout.write(f"\n{YELLOW}⚠️  Đang dừng tác vụ hiện tại...{RESET}\n")
                sys.stdout.flush()

        signal.signal(signal.SIGINT, _on_sigint)
        try:
            result = core.run_agent_turn(
                turn_messages,
                emit=renderer.handle_event,
                cancel_event=cancel_event
            )
        finally:
            signal.signal(signal.SIGINT, old_sigint)

        renderer.finish(
            elapsed=result.get("elapsed", 0),
            cancelled=result.get("cancelled", False),
            steps_count=len(result.get("steps", []))
        )

        final_reply = result.get("reply", "").strip()
        if final_reply:
            print(f"\n{BOLD}{GREEN}🤖 AI trả lời:{RESET}\n{final_reply}\n")
        if not result.get("cancelled"):
            threading.Thread(
                target=core.send_android_notification,
                args=("⚡ AI Agent CLI đã xong", final_reply or "Đã hoàn thành công việc!", ""),
                daemon=True
            ).start()

        conversation_history.append({"role": "user", "parts": [{"text": user_input}]})
        conversation_history.append({"role": "model", "parts": [{"text": final_reply}]})
        if len(conversation_history) > 16:
            conversation_history = conversation_history[-14:]

        try:
            with open(history_file, "w", encoding="utf-8") as f:
                json.dump(conversation_history, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


if __name__ == "__main__":
    main()
