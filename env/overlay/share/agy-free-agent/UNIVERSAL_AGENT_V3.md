# FREE AI UNIVERSAL AUTONOMOUS AGENT (v3.5.0) — Kiến trúc & Hướng dẫn vận hành

## 1. Kiến trúc tổng thể (100% Python Standard Library)
Thư mục gốc: `/data/user/0/com.agy/files/.gemini/config/AIAgent/`

- **Core & Web:**
  - `agent_core.py`: 19 tools, vòng lặp `run_agent_turn`, fallback `Gemini → OpenRouter → Groq`, tự bơm `$GITHUB_TOKEN`/`$GH_TOKEN`, Docs-First `inspect_project`, dừng ngay khi `NEEDS_AUTHORIZATION`.
  - `web_agent.py`: HTTP Server (`http://127.0.0.1:5050`), Web UI tối giản, SSE streaming, Sessions atomic write.
  - `context_engine.py`: Context Engine V2 + SQLite WAL `memory_v2.db` (Working / Episodic / Long-term Memory, nén ngữ cảnh tự động bảo toàn quyết định & đường dẫn).
- **Pro Max+ / Universal Agent (`pro_max/`):**
  - `task_store.py`: SQLite WAL `pro_max/tasks.db`, State Machine đầy đủ (`QUEUED → PLANNING → RUNNING → VERIFYING → COMPLETED` + `BLOCKED`, `WAITING_APPROVAL`, `NEEDS_AUTHORIZATION`, `PAUSED`, `RETRYING`, `RECOVERING`, `FAILED`, `CANCELLED`).
  - `task_engine.py` + `worker_manager.py`: tối đa **2 Workers**, dependency scheduling, backpressure, retry backoff + jitter.
  - `universal_engine.py`: `ToolRegistry` (`discover`, `invoke_cli`), `UniversalTaskPlanner` (8 vai trò Multi-Agent đa lĩnh vực), `SelfHealingTracker` (cấm lặp chiến lược đã thất bại), `ContinuousMonitor` (chu kỳ 60s phát hiện task treo/timeout, tự khôi phục từ checkpoint hoặc chuyển `BLOCKED`), `UniversalAgentOrchestrator` (`VERIFYING → COMPLETED` bắt buộc có bằng chứng + Self-Reflection).
  - `ci_healer.py`: theo dõi GitHub Actions không tốn LLM quota, trích xuất lỗi gốc đầu tiên & phân loại lỗi, tải và xác minh độc lập file APK (ZIP/CRC, Manifest, DEX, chữ ký v1/v2, ABI, `lib/<abi>/*.so`).
  - `workspace_auth.py` + `workspace_guard.py` + `permission.py`: Controlled Autonomy, bảo vệ dự án thật trong `/storage/emulated/0/Documents` (đọc tự do, sửa/xóa/build/git dừng hỏi xin phép 1 chữ `đồng ý`), lưu grant bền vững `workspace_grants.json`, workspace thử nghiệm riêng `FreeAI_Lab/`.
  - `dual_brain.py`, `project_intel.py`, `knowledge_eval.py`, `recovery.py`, `task_scheduler.py`, `notifications.py` (lọc thông báo giá trị cao qua `agy-notify`), `audit.py`, `health_monitor.py`, `model_router.py`, `chat_orchestrator.py`.

## 2. Lệnh vận hành nhanh (CLI `ai` & `gh-watch-apk`)
```bash
ai status                 # Xem trạng thái Free AI (port 5050, snapshot)
ai restart                # Khởi động lại server (tự chạy startup recovery)
ai backup <ten>           # Tạo snapshot 9 file lõi vào .snapshots/
ai restore <SNAPSHOT_ID>  # Khôi phục snapshot nếu lỗi
ai pro status             # Xem trạng thái Workers, Tasks, Monitor, Tools
gh-watch-apk <owner/repo> <run_id|latest> <out_dir>  # Theo dõi CI live & tải giải nén APK
```

## 3. Bảo mật & Giới hạn nền tảng Android
- **Secrets:** `secrets.vault`, `.vault.key`, `api_keys_local.json` không bao giờ ghi vào log, prompt hay SQLite.
- **Android Doze / OOM / Reboot:** Android có thể dừng tiến trình nền khi thiếu RAM hoặc reboot; toàn bộ task, checkpoint và grant được bảo toàn trong SQLite WAL & JSON và tự động khôi phục (`recover_on_startup`) khi mở lại app.
