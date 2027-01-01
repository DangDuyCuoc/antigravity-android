# Changelog — Antigravity for Android (`com.agy`)

Mọi thay đổi quan trọng của dự án **Antigravity Standalone for Android (Cuội Edition)** được ghi nhận tại đây theo thứ tự mới nhất ở trên cùng để bất kỳ AI hoặc lập trình viên nào (trên Android hay Windows) đọc vào đều nắm rõ bối cảnh và tiếp tục phát triển ngay.

## AI Handoff Notes (Thông tin tiếp quản nhanh)
- **Package:** `com.agy` | **Kiến trúc:** ARM64 (`aarch64`, baseline `-march=armv8-a`)
- **Workflow Build APK:** `.github/workflows/build-and-release.yml`
- **Các module trọng tâm:** `app/` (Android shell, `AndroidBridge`, TTS/ASR native), `web/` (UI preload, Custom Models, Markdown tables), `modules/`, `env/`, `CUOI_EDITION.md`.
- **Ràng buộc thiết kế (Chú Cuội):** Nút quick-action tròn độc lập dùng SVG sắc nét; hộp thoại xác nhận nhỏ gọn (`max-width ~290px`, `padding-top ~26vh`); không thêm nút Fullscreen dư thừa; bảng Markdown vuốt ngang mượt như Excel trên điện thoại.

---

## [v3.9.0] - 2027-01-01
### Added
- Tích hợp **TinyASR offline native mic** cho giao tiếp giọng nói 2 chiều ngay trong giao diện chat (không cần mạng cho nhận dạng giọng nói).
- Phóng to nút micro và căn khoảng cách thoáng hơn để dễ bấm khi sử dụng trên điện thoại / trên xe.

## [v3.8.14] - 2027-01-01
### Fixed
- **Android Offline TTS:** Chuyển sang `synthesizeToFile` + `MediaPlayer` giúp Pause/Resume chính xác từng giây và chuyển đoạn mượt mà không khựng.

## [v3.8.13] - 2027-01-01
### Improved
- Tối ưu **fast-first chunk + parallel prefetch** cho Gemini TTS và Edge-TTS (Hoài My / Nam Minh), giảm độ trễ phát câu đầu tiên.
- Sửa lỗi đọc offline Android TTS bị ngắt giữa chừng.

## [v3.8.12] - 2027-01-01
### Added
- Tích hợp **Gemini 2.5 Flash expressive TTS** (giọng `Aoede` / `Puck`).
### Fixed
- Sửa lỗi Pause/Resume bị block luồng UI khi đang phát TTS.

## [v3.8.11] - 2027-01-01
### Added
- Hỗ trợ nút **Pause/Resume** cho TTS, icon loa sóng âm động (animated soundwave) và bố cục góc trên bên phải theo phong cách Gemini.

## [v3.8.10] - 2026-12-31
### Fixed
- Truyền đầy đủ biến môi trường TLS/UTF-8 và cơ chế retry cho Edge-TTS Hoài My / Nam Minh.
- Bổ sung quản lý `TTS_SERVICE` ổn định hơn.

## [v3.8.9] - 2026-12-31
### Added
- Tích hợp giọng đọc tiếng Việt **Edge-TTS (Hoài My / Nam Minh)** và lệnh đọc rảnh tay `agy-say`.

## [v3.8.8] - 2026-12-31
### Added
- Tích hợp **native Android Vietnamese TTS** (nút loa + Auto-TTS) và chế độ đọc nhanh trực tiếp.

## [v3.8.7] - 2026-12-31
### Added / Changed
- Gắn thẻ màu cho từng model, custom dropdown chọn model, hỗ trợ bảng Markdown vuốt ngang chuẩn mobile.
- Gỡ bỏ hoàn toàn tab Free AI cũ (đã lưu trữ sang repo `FreeAI-Archive`).

## [v3.8.6] - 2026-12-31
### Fixed / Docs
- Rút gọn nhãn preset GitHub Models hiển thị gọn trên 1 dòng.
- Đồng bộ `README.md` và `CUOI_EDITION.md`.

## [v3.8.5] - 2026-12-31
### Added
- Hoàn thiện **GitHub Models preset**, tự động lưu nháp form cấu hình và cơ chế fallback kiểm tra sinh nội dung thông minh.

## [v3.8.0 – v3.8.4] - 2026-12-31
### Added
- Nâng cấp `antigravity-add-model` v2.3.0 (Google Account Pool + Quota, Fallback chains, fix Groq).
- Giao diện quản lý **Custom Models** tiếng Việt đồng bộ thiết kế Antigravity ngay trong `Settings -> Models` và nút `+ Thêm Model API` nhanh trong model picker.

## [v3.7.0 – v3.7.1] - 2026-12-31
### Added
- Tích hợp unified `CLOUD_CODE_URL` loopback proxy và Model Manager UI nhúng sẵn.
- Dùng `runtime/bin/node` wrapper kèm `LD_LIBRARY_PATH` để proxy tự khởi động ổn định.

## [v3.6.2 – v3.6.6] - 2026-12-26 → 2026-12-31
### Added
- OpenAI-compatible Model Gateway bật/tắt 1 chạm, preset model 2026, tự nhập key nội bộ.
- Bộ build/cài APK nội bộ, sửa bảng trên màn hình điện thoại, hoàn thiện giao diện Obsidian UI.
