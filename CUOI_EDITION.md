# Antigravity Android — DangDuyCuoc Edition (`v3.9.0`)

> **Hướng dẫn nhanh cho AI & Developer:** Đọc kỹ file này trước khi chỉnh sửa, nâng cấp hoặc merge code từ upstream (`werdio325-png/antigravity-android`).

---

## 1. Tổng quan bản Fork
- **Repo cá nhân:** `DangDuyCuoc/antigravity-android` (fork từ `werdio325-png/antigravity-android`).
- **Phiên bản hiện tại:** `v3.9.0` (`versionCode=58`, `package="com.agy"`, port `45157`, Gateway port `45160`, Custom Provider Proxy port `50999`).
- **Mục tiêu:** Giữ toàn bộ sức mạnh Linux ARM64 cục bộ (`pkg`, Python, Node, Git, Shizuku `rish`, `agy-daemon`, truy cập `/sdcard` & mạng LAN) của `com.agy`, đồng thời tích hợp **Model API Ngoài (BYOK)** chạy chung danh sách với model Google gốc và trợ lý giọng nói **2 chiều (TinyASR Offline Mic + Gemini/Hoài My/Android TTS)**.

---

## 2. Danh sách các tối ưu & tính năng đã tích hợp

### A. Tích hợp Model API Ngoài — BYOK & Trợ lý Giọng nói 2 chiều (`v3.8.0` → `v3.9.0`)
- **Proxy lõi (`app/src/main/java/com/agy/core/CustomProviderProxy.java` + `config/custom-providers.zip`):**
  - Đóng gói lõi `vahapogut/antigravity-add-model` v2.3.0 vào `config/custom-providers.zip` (được `modules/builder/05_stage_assets.py` đóng gói vào assets và tự giải nén bằng marker `vahapogut-2.3.0-agy1`).
  - Tự động khởi chạy ngầm trên `127.0.0.1:50999` ngay khi mở app (dùng `runtime/bin/node` kèm `LD_LIBRARY_PATH`), không hiện popup hay toast thừa.
  - Hợp nhất danh sách model Google gốc và model API ngoài (GitHub Models, Gemini API, Groq, OpenRouter, Mistral, Cerebras, OpenAI-compatible...) trong cùng khung chọn model; hỗ trợ chuỗi dự phòng (fallback chain) tự động.
  - Các bản vá tích hợp trong dist: thêm `maxInputTokens`, lược bỏ trường `reasoning_content` khi gọi Groq/OpenAI, và điều hướng `browserLauncher` qua `am broadcast com.agy.ACTION_OPEN_URL`.
  - Hỗ trợ `invokeRpcSync()` để gọi RPC nội bộ trực tiếp từ Java.
- **Nhập giọng nói Offline TinyASR (`AsrManager.java` + `libtinyasr_jni.so`, `v3.9.0`):**
  - Nhúng trực tiếp thư viện Rust JNI `libtinyasr_jni.so` (1,9 MB, `arm64-v8a`) vào APK qua `06_package.sh` + tự tải model Tiếng Việt `vi.tzf` & Silero VAD (~32 MB) lần đầu bấm Mic.
  - Đấu thẳng vào nút **Mic (`🎤`) zin** cạnh nút Gửi `→` trên khung chat (phóng to `34×34px` bằng nút Gửi, đẩy cách `12px` tránh bấm nhầm, hiệu ứng đỏ ruby nhịp thở khi đang nghe).
  - Thu âm 16kHz real-time, đổ chữ trực tiếp vào ô nhập liệu Antigravity offline 100%, tự dừng TTS trước khi mở Mic.
- **Đọc giọng nói Multi-Engine TTS (`TtsManager.java` + `GatewayDispatcher.java` + `agy-say`, `v3.8.8` → `v3.8.14`):**
  - Hỗ trợ 5 giọng chọn 1 chạm trong **Settings → Models → Đọc giọng nói (TTS)**: **Gemini Nữ (Aoede)**, **Gemini Nam (Puck)** (24kHz chính hãng Google), **Hoài My (Edge)**, **Nam Minh (Edge)**, và **Android (Offline)** (xuất WAV phát qua `MediaPlayer` cho Pause/Resume chuẩn từng mili-giây).
  - **Tạm dừng & Nghe tiếp chuẩn từng mili-giây:** Nút Loa `18px` dưới bài hiện **icon loa tĩnh** khi dừng và **3 vạch sóng âm nhảy động** khi đang đọc; kèm **nút tròn nổi Play/Pause góc trên phải kiểu Gemini** (chạm để Tạm dừng/Nghe tiếp đúng chỗ đang dở, nhấn giữ 0.5s để tắt hẳn).
  - Hỗ trợ công tắc **Tự đọc khi AI trả lời xong (Auto-TTS)**, chọn tốc độ (`0.9x` / `1.05x` / `1.25x` / `1.5x`), nút **Đọc thử**, và lệnh CLI **`agy-say`** (qua Gateway `127.0.0.1:45160`).
- **Cầu nối Native–Web (`AndroidBridge.java` + `MainActivity.java`):**
  - Bổ sung `AndroidBridge.addonRpcAsync` (có xác thực `blobBridgeToken`), nhóm hàm `ttsSpeak`/`ttsStop`/`ttsSetRate`/`ttsGetRate`, và `MainActivity.evalMainJs`.
- **Giao diện quản lý Tiếng Việt chuẩn Native (`web/custom_models_preload.js` + `web/index.html` + `web/patch_main.py`):**
  - Mục **Model API Ngoài** gắn trực tiếp trong **Settings → Models** (căn lề đồng bộ thẻ gốc, loại trừ ngăn `< Usage` ở màn hình chat).
  - Giao diện 100% tiếng Việt, đồng bộ màu/font/cỡ chữ với Antigravity gốc: công tắc bật/tắt, nút tròn icon SVG Sửa (vàng) / Xóa (đỏ), hộp xác nhận gọn (`290px`, đặt ở `26vh`).
  - **Tô màu chú thích `[...]` (`v3.8.7`):** Tự động tô màu chữ nổi bật theo vai trò (`[Code...]`, `[Chat...]`, `[Đa năng...]`, `[Chuyên sâu...]`, `[Suy luận...]`, `[Dự phòng...]`, `[Hỏi đáp...]`) cả trong menu chọn Model lẫn `Settings → Models`, hỗ trợ Dark & Light Mode, an toàn 100% với React DOM.
  - **Custom Dropdown gọn đẹp (`v3.8.7`):** Thay toàn bộ `<select>` native trong modal Thêm/Sửa Model API bằng menu xổ xuống tự thiết kế (`12.5px`), khắc phục hoàn toàn hộp thoại chữ khổng lồ của Android WebView.
  - **Quét Model trực tiếp HTTPS + Timeout 18s (`v3.8.8`):** Quét danh sách model (<1s) trực tiếp qua `/models`, fallback sang RPC proxy có timeout bảo vệ không bao giờ treo nút `...`.
  - **Bảng Markdown kéo ngang như Excel (`v3.8.7`):** Tự co giãn cột theo nội dung (`width: max-content`), không bẻ chữ tiêu đề/mã, vuốt ngang mượt trên màn hình điện thoại.
  - Form thêm/sửa rút gọn gồm: Nhà cung cấp (có sẵn preset **GitHub (GPT-4.1 / 4o)**, Gemini, Groq, OpenRouter, OpenAI, Mistral...), Base URL, API Key, Model ID + nút Quét, Tên hiển thị, Model dự phòng.
  - Tự lưu nháp form bằng `sessionStorage` (`agy_cm_add_draft_v1`) chống mất dữ liệu khi chuyển app copy API Key.
  - Nút **Kiểm tra** tự động fallback sang `storage:test-model-generation` khi nhà cung cấp không hỗ trợ endpoint `/models` (ví dụ GitHub Models).
  - Nút nhanh **"+ Thêm Model API"** trong khung chọn model (`web/patch_main.py`) mở trực tiếp `window.__agyOpenQuickAddModel()`.
- **Dọn sạch code thừa Free AI & tối ưu khởi động (`v3.8.7`):**
  - Xóa hoàn toàn các lớp/script cũ của Free AI tab (`FreeAgentHost.java`, `ModelGateway.java`, `ModelGatewayDialog.java`, `env/overlay/bin/ai`, `env/overlay/bin/free-ai-restore`, `env/overlay/share/agy-free-agent`).
  - Sửa `CoreInstaller.isWebExtracted()` kiểm tra cả `generated/main.js` để tránh giải nén lại `assets/web` không cần thiết mỗi lần mở app.
- **Lưu trữ cấu hình trên máy:** `~/.gemini/antigravity/custom_models.json` (API key mã hóa bằng `.model-credentials-key`), trạng thái proxy tại `~/.gemini/antigravity/.ide-proxy/state.json`.

### B. Hệ thống thông báo chuẩn app chính chủ (0 độ trễ, không cần Shizuku)
1. **Native Gateway Notification (`app/src/main/java/com/agy/gateway/handlers/NotificationHandler.java`):**
   - Tách thêm 2 kênh ưu tiên cao: `agy_finished` (**Finished runs**, `IMPORTANCE_HIGH`) và `agy_needs_you` (**Needs you**, `IMPORTANCE_HIGH`).
   - Hỗ trợ `Notification.BigTextStyle`, gắn `PendingIntent` (`FLAG_IMMUTABLE` tương thích API 28: `0x04000000`) bấm thông báo mở thẳng app.
   - Nhận diện thẻ `agy_chat:<conversation_id>` / `agy_need:<conversation_id>` để nhảy thẳng vào đúng đoạn chat `/c/<conversation_id>` trong Antigravity WebView.
2. **CLI `agy-notify` & `notify-done` (`env/overlay/bin/agy-notify`, `env/overlay/bin/notify-done`):**
   - Gửi trực tiếp qua Native Gateway `http://127.0.0.1:45160/gateway` (tức thì, không cần Shizuku), fallback sang `rish` có `timeout 1.5s`.
   - Đồng bộ trạng thái vào `$HOME/web/task_status.json` cho `auto_recovery.js`.
3. **Lifecycle Hooks trên máy người dùng (`~/.gemini/config/hooks.json`):**
   - `Stop` Hook (`on_stop_notify.py`): tự bắn thông báo ngay khi AI trả lời xong 100% (0 giây trễ).
   - `PreToolUse` Hook (`ask_question` → `on_need_input.py`, `run_command` → `on_safety_gate.py`).

### C. Chia sẻ đa phương tiện & Bôi đen hỏi ngay
- **`ShareReceiverActivity.java`** + **`PendingShareStore.java`** + **`MainActivity.java`** + **`AndroidManifest.xml`**:
  - Hỗ trợ `ACTION_SEND` & `ACTION_SEND_MULTIPLE` (`mimeType="*/*"`), tự copy file chia sẻ vào `/sdcard/Download/Antigravity_Shared/<timestamp>_<filename>` (giới hạn 100 MB/file).
  - Hỗ trợ `ACTION_PROCESS_TEXT` (`text/plain`): bôi đen chữ ở app bất kỳ → **Ask Antigravity**.
- **`web/src/patches/shared_intent/index.js`**: Nhận dữ liệu qua `window.__AG_RECEIVE_SHARED_TEXT__(text)` và điền thẳng vào ô chat.

### D. Quick Settings Tile, AutoRecovery & Terminal PTY
- **`NewRunTileService.java`**: Ô **Antigravity** trong bảng Cài đặt nhanh Android (mở app 1 chạm).
- **`web/src/patches/auto_recovery/index.js`**: Tự phục hồi WebView nếu stream bị Android đóng băng khi chạy nền (>12s) hoặc kẹt trạng thái `Working` (bỏ qua nếu đang gõ chữ).
- **`CoreEnvironment.java`**: Ưu tiên `runtime/bin/bash` bridge cho `language_server` PTY, sửa dứt điểm lỗi `Connection lost. Reconnecting...` của Terminal gốc.

---

## 3. Lưu ý QUAN TRỌNG cho AI khi sửa code & build bản mới

1. **Nguồn phiên bản duy nhất (`Single Source of Truth`):**
   - `config/app.env` (`APP_VERSION_NAME`, `APP_VERSION_CODE`) được `modules/builder/01_gen_config.py` đọc khi build. Luôn bump đồng bộ `config/app.env` (và `AndroidManifest.xml` nếu cần).
2. **Ràng buộc biên dịch Java (Android API 28 thuần):**
   - Dự án build bằng `aapt` + `javac` + `r8` với `tools/android.jar` **API 28** (`targetSdkVersion=28` bắt buộc để tránh giới hạn W^X trên Android 10+).
   - **KHÔNG** import AndroidX hay gọi trực tiếp hằng số/API mới hơn API 28 (dùng hằng số nguyên kèm check `Build.VERSION.SDK_INT`).
3. **Cách thêm/sửa Web Patches:**
   - `web/build.sh` xóa và build lại `web/generated`. Đặt patch JS trong `web/src/patches/...`, khai báo trong `web/src.manifest` và nhúng trong `web/index.html` (riêng `web/custom_models_preload.js` được nạp trực tiếp từ `web/index.html`).
4. **Build CI & Giữ chữ ký cài đè (Keystore):**
   - Workflow `.github/workflows/build-and-release.yml` build 1 bản chuẩn duy nhất `antigravity.apk` (kích hoạt bằng push hoặc `workflow_dispatch` với input `tag_name`).
   - Keystore `tools/debug.keystore` được giữ cố định (`secrets.AGY_KEYSTORE_B64` / cache `agy-persistent-keystore-cuoi-v1`) để bản build mới luôn **cài đè trực tiếp không mất dữ liệu**.
   - Khi chỉ sửa tài liệu (`*.md`), thêm `[skip ci]` vào commit message để tránh build APK không cần thiết.
5. **Quy ước APK & Backup:**
   - APK tải về lưu tại `/sdcard/Backup/Antigravity v<Version>.apk` (tối đa 2 bản gần nhất, tự xóa bản cũ nhất).
