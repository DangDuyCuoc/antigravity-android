# Cẩm nang Thực chiến: Android NDK, Native Build, Rust/UniFFI & GitHub Actions CI

## 1. Android NDK + Meson + FFmpeg + CMake Cross-Compile
- **Cấm nhét cờ vào chuỗi `CC`/`CXX`:** Chuỗi kiểu `CC=".../clang --target=... --sysroot=..."` có khoảng trắng sẽ làm Meson chết ngay với lỗi `Unknown compiler(s) / [Errno 2] No such file or directory`.
- **Cách chuẩn:** Luôn dùng wrapper binary có sẵn trong NDK `$TOOLCHAIN/bin/`:
  - `CC="$TOOLCHAIN/bin/${TRIPLE}${API}-clang"`
  - `CXX="$TOOLCHAIN/bin/${TRIPLE}${API}-clang++"`
  - `arm64-v8a`: `aarch64-linux-android29-clang` | `armeabi-v7a`: `armv7a-linux-androideabi29-clang`.
- **Android 15+ (16KB page size):** Giữ `-Wl,-z,max-page-size=16384` trong `LDFLAGS` và `--extra-ldflags` của FFmpeg.
- **Thiếu gói phụ thuộc trên Ubuntu CI:** Cài đủ `build-essential ninja-build nasm pkg-config cmake libclang-dev python3-jinja2` (cần cho `libplacebo`/Meson).

## 2. Rust + Cargo-NDK + UniFFI
- **Lỗi `rust-lld: error: unable to find library -l<lib>` ở bước `uniffiBindings`:**
  - UniFFI biên dịch crate trên **host Linux (`x86_64-unknown-linux-gnu`)** để sinh code Kotlin/Swift bindings, KHÔNG dùng thư viện tĩnh đã build cho Android.
  - **Cách sửa:** Đọc `build.rs` xem nhánh non-android link thư viện gì, rồi cài gói `-dev` tương ứng trên Ubuntu runner (ví dụ `libarchive-dev`, `liblzma-dev`, `libssl-dev`).

## 3. GitHub Actions API, Log & Artifact
- **Lỗi `HTTP 401` khi tải log hoặc artifact:** GitHub API redirect `302` sang Azure Blob Storage; nếu giữ nguyên header `Authorization: Bearer` khi follow redirect sẽ bị Azure từ chối `401`. Phải bắt `302 Location` rồi tải URL mới **không kèm `Authorization`** (ưu tiên dùng sẵn `pro_max/ci_healer.py` hoặc `gh-watch-apk`).
- **Tìm nguyên nhân gốc:** Không dừng ở dòng `Process completed with exit code 1`. Luôn tìm **lỗi đầu tiên** (`meson.build:...: ERROR:`, `error[E...]`, `unable to find library`, `undefined reference`, `fatal error:`).
- **Token GitHub:** Dùng biến môi trường `$GITHUB_TOKEN` / `$GH_TOKEN` đã nạp sẵn; không mở `secrets.vault`.

## 4. Môi trường Antigravity Android (`com.agy`)
- **`Permission denied (exit 126)` trong `/storage/emulated/0`:** Bộ nhớ chung mount cờ `noexec` → luôn chạy qua `bash ./gradlew`, `bash ./script.sh`, `python3 script.py`.
- **Git `dubious ownership`:** Đặt `GIT_CONFIG_NOSYSTEM=1` và `git config --global --add safe.directory "<path>"`.
- **Subprocess trên Android:** Không có `/bin/sh` → luôn truyền `executable=shutil.which("sh") or "/system/bin/sh"`.
- **Xác minh APK độc lập:** Trước khi báo xong phải tải APK thật và kiểm tra: ZIP/CRC, `aapt2 dump badging` (package, versionCode, versionName), chữ ký v1/v2/v3, và danh sách `lib/<abi>/*.so` thực tế trong APK.
