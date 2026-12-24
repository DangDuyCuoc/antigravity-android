# Antigravity Android — DangDuyCuoc Edition (`v2.4.3`)

> **Hướng dẫn nhanh cho AI & Developer:** Đọc kỹ file này trước khi chỉnh sửa, nâng cấp hoặc merge code từ upstream (`werdio325-png/antigravity-android`).

---

## 1. Tổng quan bản Fork
- **Repo cá nhân:** `DangDuyCuoc/antigravity-android` (fork từ `werdio325-png/antigravity-android`, base `v2.4.1`).
- **Phiên bản hiện tại:** `v2.4.3` (`versionCode=19`, `package="com.agy"`, port `45157`, Gateway port `45160`).
- **Mục tiêu:** Giữ toàn bộ sức mạnh Linux ARM64 cục bộ (`pkg`, Python, Node, Git, Shizuku `rish`, `agy-daemon`, truy cập `/sdcard` & mạng LAN) của `com.agy`, đồng thời tích hợp toàn bộ bản fix ổn định và các tính năng tiện ích từ app **Google Antigravity Mobile chính chủ**.

---

## 2. Danh sách các tối ưu & tính năng đã tích hợp

### A. Hệ thống thông báo chuẩn app chính chủ (0 độ trễ, không cần Shizuku)
1. **Native Gateway Notification (`app/src/main/java/com/agy/gateway/handlers/NotificationHandler.java`):**
   - Tách thêm 2 kênh ưu tiên cao giống app chính chủ:
     - `agy_finished` (**Finished runs**, `IMPORTANCE_HIGH`)
     - `agy_needs_you` (**Needs you**, `IMPORTANCE_HIGH`)
   - Hỗ trợ `Notification.BigTextStyle` (kéo xuống đọc toàn bộ nội dung dài).
   - Gắn `PendingIntent` (`setContentIntent` với `FLAG_IMMUTABLE` tương thích API 28: `0x04000000`) → bấm thông báo mở thẳng app lên foreground.
   - Dùng ID cố định theo `tag.hashCode()` (nếu payload không truyền `id`) → gửi cùng `--tag` tự ghi đè gọn gàng, `cancel` theo `tag` xóa chính xác 100%.
2. **CLI `agy-notify` & `notify-done` (`env/overlay/bin/agy-notify`, `env/overlay/bin/notify-done`):**
   - Gửi trực tiếp qua Native Gateway `http://127.0.0.1:45160/gateway` trước (tức thì, không cần Shizuku).
   - Tự ghi trạng thái vào `$HOME/web/task_status.json` để đồng bộ với `auto_recovery.js`.
   - Hỗ trợ `--channel` (tự suy diễn `agy_finished` / `agy_needs_you` theo `--tag`).
   - Fallback sang `rish` có `timeout 1.5s` chống treo khi Shizuku chưa chạy.
3. **Lifecycle Hooks trên máy người dùng (`~/.gemini/config/hooks.json`):**
   - `Stop` Hook (`on_stop_notify.py`): chỉ bắn thông báo **SAU KHI** AI viết xong 100% câu trả lời → bấm vào đọc ngay, 0 giây trễ.
   - `PreToolUse` Hook (`ask_question` → `on_need_input.py`, `run_command` → `on_safety_gate.py` chặn lệnh phá hoại).

### B. Chia sẻ đa phương tiện & Bôi đen hỏi ngay
- **`app/src/main/java/com/agy/ui/launcher/ShareReceiverActivity.java`** + **`PendingShareStore.java`** + **`MainActivity.java`** + **`AndroidManifest.xml`**:
  - Hỗ trợ `ACTION_SEND` & `ACTION_SEND_MULTIPLE` với `mimeType="*/*"` (chia sẻ văn bản, link, 1 hoặc nhiều ảnh/PDF/file từ Zalo, Thư viện ảnh, File Manager).
  - Tự copy file chia sẻ vào `/sdcard/Download/Antigravity_Shared/<timestamp>_<filename>` (giới hạn an toàn 100 MB/file) rồi truyền đường dẫn vào `PendingShareStore`.
  - Hỗ trợ `ACTION_PROCESS_TEXT` (`text/plain`): bôi đen chữ ở bất kỳ app nào → chọn **Ask Antigravity**.
- **`web/src/patches/shared_intent/index.js`**:
  - Nhận chuỗi qua `window.__AG_RECEIVE_SHARED_TEXT__(text)` từ `MainActivity` và tự điền vào khung nhập chat (tương thích cả `textarea` lẫn `contenteditable`).

### C. Quick Settings Tile (Mở nhanh từ thanh trạng thái)
- **`app/src/main/java/com/agy/ui/launcher/NewRunTileService.java`** (API 24+ `TileService`):
  - Thêm ô **Antigravity** trong bảng Cài đặt nhanh Android để mở app 1 chạm.

### D. Chống kẹt trạng thái `Working` khi chạy nền (`AutoRecovery`)
- **`web/src/patches/auto_recovery/index.js`** (đăng ký trong `web/src.manifest` & `web/index.html`):
  - Theo dõi `MutationObserver` + `task_status.json` + sự kiện `visibilitychange` / `agy:host-resume`.
  - Tự động reload WebView nếu phát hiện stream bị Android đóng băng sau khi chạy nền (>12s) hoặc backend đã báo xong mà UI vẫn kẹt `Working` (tuyệt đối bỏ qua nếu người dùng đang gõ chữ).

### E. Tích hợp Dual-Engine AI Free & Tiếp sức khi hết Quota (`v2.4.4` -> `v2.4.5` cập nhật lõi `autonomous_engine.py` & `web_agent.py` mới nhất)
- **`app/src/main/java/com/agy/ui/webview/FreeAgentHost.java`** & **`MainActivity.java`**:
  - Tích hợp WebView thứ 2 (lazy-init) chạy `AIAgent` nội bộ trên `http://127.0.0.1:5050` bằng `python3` của Antigravity (không cần Termux).
  - Nút nổi kéo thả được (**`⚡ Free`** ↔ **`✦ AGY`**) chuyển đổi tức thì giữa Google Core và Free AI Agent mà giữ nguyên 100% trạng thái cả hai bên; nhấn giữ để tải lại Free AI Agent.
- **`env/overlay/share/agy-free-agent/`** (Built-in Free AI Agent — bản sạch không chứa API key cá nhân):
  - Tự động bung sang `~/.gemini/config/AIAgent/` nếu chưa có (ưu tiên giữ nguyên bản tùy biến & `secrets.vault` trên máy người dùng).
  - Bổ sung **`agy_handoff.py`** và nút **`⚡ Tiếp sức`** đọc trực tiếp `transcript.jsonl` + artifacts mới nhất của Antigravity để AI Free (Groq, OpenRouter, Gemini Free, Cerebras, Nvidia NIM...) làm tiếp đúng chỗ đang dang dở khi Gemini hết quota.

### F. Đồng bộ toàn diện Dual-Engine & Fix Terminal gốc (`v2.4.6`)
- **`CoreEnvironment.java`**: Ưu tiên `runtime/bin/bash` bridge làm `$SHELL` cho `language_server` PTY, sửa dứt điểm lỗi `Connection lost. Reconnecting...` của Terminal gốc.
- **`FreeAgentHost.java`**: Đồng bộ trọn bộ biến môi trường Antigravity (`OPENSSL_CONF`, `SSL_CERT_FILE`, `CURL_CA_BUNDLE`, `GIT_CONFIG_NOSYSTEM`, `runtime/bin` trong `PATH`) và rút gọn màn hình chờ 1 dòng `(Port 5050)`.
- **`env/overlay/share/agy-free-agent/`**: Giao diện tối Antigravity chuẩn, bảng Markdown có màu, Lightbox bấm xem ảnh phóng to, bảng Tổng quan phiên + Terminal `>_` kiểu Termux (nút `Copy`, timeout 300s), thông báo native `agy-notify` trên SSE stream.

### G. Điều hướng thông báo thông minh & Quét mạng OS thật (`v2.4.7`)
- **`NotificationHandler.java` + `MainActivity.java` + `FreeAgentHost.java`**: Bấm vào thông báo của **Free AI** tự động chuyển sang Free AI và mở đúng đoạn chat (`session_id`) vừa xong; bấm thông báo của **Antigravity** tự động chuyển về màn hình Antigravity gốc.
- **`autonomous_engine.py`**: Nâng cấp `scan_lan` với cổng `62078/TCP` (Apple iOS), `7000` (AirPlay), `8008/8009` (Android/Google Cast), `5357` (Windows WSD), truy vấn mDNS UDP `5353` thật và hiển thị tên model thật của máy hiện tại.

### H. Cứu hộ 3 tầng (Snapshot + `free-ai-restore` + Auto Self-Heal) & Build 1 bản chuẩn (`v2.4.8`)
- **`.github/workflows/build-and-release.yml`**: Chỉ build **1 bản chuẩn `antigravity.apk`** duy nhất (giảm nửa thời gian build và dung lượng tải).
- **`FreeAgentHost.java`**: Tự phát hiện cài đè APK (`PackageInfo.lastUpdateTime`) để ghi đè khôi phục 8 file lõi sạch (giữ nguyên 100% API Key ở `api_keys_local.json`, `secrets.vault`, `user_profile.json`, lịch sử chat); tự cứu hộ (Auto Self-Heal) nếu Free AI bị lỗi cú pháp không mở được Port `5050`.
- **`env/overlay/bin/free-ai-restore` + `agent_core.py`**: Tự động chụp snapshot 8 file lõi vào `.snapshots/` trước khi Free AI sửa code; cung cấp lệnh `free-ai-restore` (`last` / `list` / `backup` / `factory` / `status`) chạy được từ cả Terminal gốc Antigravity lẫn Free AI.

### I. Nhảy đúng đoạn chat Antigravity chính chủ khi bấm thông báo (`v2.4.9`)
- **`NotificationHandler.java` + `MainActivity.java`**: Nhận diện thẻ `agy_chat:<conversation_id>` / `agy_need:<conversation_id>` từ hook `Stop`/`PreToolUse`, tách riêng `Intent` URI từng đoạn chat và tự động điều hướng TanStack Router của Antigravity WebView thẳng vào `/c/<conversation_id>`.

### J. Mở full cửa sổ Terminal PTY & Tiếp sức chuẩn tiêu đề (`v2.5.0`)
- **`FreeAgentHost.java` + `web_agent.py`**: Bỏ nút Tổng quan & Terminal nửa vời bên Free AI; thay bằng nút `>_` góc trên phải mở thẳng full màn hình Terminal PTY `agy:~ $` (`/terminal-standalone`).
- **`agy_handoff.py` + `web_agent.py`**: Đọc đúng tiêu đề thật cuộc trò chuyện từ `conversation_summaries.db` & `annotations/*.pbtxt`; bấm Tiếp sức chỉ nạp tóm tắt vào ô nhập và chờ người dùng bấm Enter (không tự động gửi).

---

## 3. Lưu ý QUAN TRỌNG cho AI khi sửa code & build bản mới

1. **Nguồn phiên bản duy nhất (`Single Source of Truth`):**
   - `config/app.env` (`APP_VERSION_NAME`, `APP_VERSION_CODE`) được `modules/builder/01_gen_config.py` đọc khi build. Luôn bump đồng bộ cả `config/app.env` và `app/src/main/AndroidManifest.xml`.
2. **Ràng buộc biên dịch Java (Android API 28 thuần):**
   - Dự án build bằng `aapt` + `javac` + `r8` với `tools/android.jar` **API 28** (`targetSdkVersion=28` bắt buộc để tránh giới hạn W^X trên Android 10+).
   - **KHÔNG** import thư viện AndroidX hay gọi trực tiếp hằng số/API mới hơn API 28 (nếu cần flag mới như `PendingIntent.FLAG_IMMUTABLE`, dùng hằng số nguyên kèm check `Build.VERSION.SDK_INT`).
3. **Cách thêm/sửa Web Patches:**
   - `web/build.sh` sẽ `rm -rf web/generated` và build lại từ đầu. Mọi patch JS **BẮT BUỘC** phải đặt trong `web/src/patches/...`, khai báo trong `web/src.manifest` và nhúng thẻ `<script>` trong `web/index.html`.
4. **Build CI & Giữ chữ ký cài đè (Keystore):**
   - Workflow `.github/workflows/build-and-release.yml` tự build khi push lên `main` / `dev` / tag `v*` hoặc chạy tay `workflow_dispatch`.
   - Keystore `tools/debug.keystore` được giữ cố định (ưu tiên `secrets.AGY_KEYSTORE_B64`, fallback `actions/cache@v4` key `agy-persistent-keystore-cuoi-v1`) để bản build mới luôn **cài đè trực tiếp không mất dữ liệu**.
   - Khi chỉ sửa tài liệu (`*.md`), thêm `[skip ci]` vào commit message để tránh build APK không cần thiết.
5. **Tối ưu tốc độ sửa code từ điện thoại:**
   - Repo nặng ~177 MB (do chứa `modules/core/pristine/language_server.tar.gz`). Khi chỉ sửa vài file nhỏ, có thể dùng GitHub Git Data API để commit trực tiếp mà không cần clone toàn bộ repo.
