# Cẩm nang Thực chiến: Build APK Tự Chủ (Trên Máy & GitHub Actions CI)

## 0. Cây Quyết Định Tự Chủ Khi Build APK (Tự suy luận & chọn đúng nhánh!)
Khi Chú Cuội giao tạo/build APK cho bất kỳ dự án nào, **TỰ PHÂN LOẠI theo cấu trúc dự án rồi thực thi luôn (KHÔNG dừng hỏi lại)**:
- **Nhánh A — Web (HTML/CSS/JS) hoặc Android Java thuần** (không dùng Kotlin/Compose/thư viện Maven/NDK):
  - Chạy thẳng trên điện thoại bằng **`agy-build-apk`** (5–10 giây, offline, có sẵn `aapt2`, `javac`, `d8`, `apksigner`, `keytool`, `$HOME/.gemini/config/AIAgent/android.jar`):
    - Web: `agy-build-apk web "<thu_muc_web>" "<file_out.apk>" --app-name "<Tên App>" --icon "<icon.png>"`
    - Java Android: `agy-build-apk android "<thu_muc_du_an>" "<file_out.apk>"`
  - **QUY TẮC ICON APP (BẮT BUỘC):** TUYỆT ĐỐI KHÔNG để icon robot Android mặc định! Trước khi build APK, phải tự tạo `icon.png` sắc nét phù hợp chủ đề app (hoặc tìm/tải icon PNG hợp lệ, rõ nét từ internet) rồi truyền `--icon "<icon.png>"` (hoặc đặt vào `res/mipmap-xxxhdpi/ic_launcher.png` + khai báo `android:icon="@mipmap/ic_launcher"`). Nếu không truyền `--icon`, `agy-build-apk` cũng tự sinh icon theo chủ đề tên app thay vì để robot mặc định.
  - **CÀI ĐẶT APK TỰ ĐỘNG:** Luôn gọi **`agy-install-apk "<duong_dan.apk>"`** (tự stream Shizuku `pm install -r -S`, nếu bị chặn cài ngầm sẽ tự tra MediaStore mở hộp thoại cài bằng `content://media/external/file/<id>`).
    - **CẤM** chạy `rish -c "pm install /storage/..."` (lỗi SELinux), **CẤM** copy vào `/data/local/tmp/`, và **CẤM** dùng `am start -d file:///...` (Android 7+ chặn `file://`, chạy xong không hiện hộp thoại!).
    - **Tự chẩn đoán `INSTALL_FAILED_USER_RESTRICTED` trên Xiaomi/HyperOS:** KHÔNG đoán mò! Tự kiểm tra `getprop persist.security.adbinstall` và `dumpsys package com.miui.guardprovider | grep installed=`. Nếu `adbinstall=1` nhưng `com.miui.guardprovider` bị gỡ (`installed=false`, logcat báo `Unknown authority guard`), báo rõ nguyên nhân và hỏi Chú Cuội có muốn khôi phục (`pm install-existing com.miui.guardprovider`) không — không tự cài gói hệ thống khi chưa hỏi. Nếu `rish` timeout (`exit 124`), báo rõ Shizuku đang ngắt cần mở lại.
- **Nhánh B — Dự án Gradle nặng** (có `build.gradle`/`build.gradle.kts`, Kotlin, Compose, thư viện Maven, NDK/Rust):
  - **KHÔNG cố chạy `./gradlew` trên điện thoại** (thư viện `libnative-platform.so` của Gradle là glibc Linux desktop, luôn lỗi trên Android Bionic).
  - **Quy trình tự chủ qua GitHub Actions:**
    1. Kiểm tra `git remote -v` (dùng `$GITHUB_TOKEN` có sẵn trong shell; nếu chưa có repo GitHub, hỏi Chú Cuội tên repo hoặc tạo repo private bằng `gh repo create` khi được phép).
    2. Nếu chưa có `.github/workflows/build.yml`, **tự tạo theo mẫu chuẩn bên dưới**, commit & push lên GitHub.
    3. Chạy đồng bộ (`timeout=0`): `gh-watch-apk <owner/repo> latest /storage/emulated/0/Download/<TenDuAn>` để theo dõi live, tự tải & giải nén `.apk`.
    4. Nếu CI FAILED: đọc log tìm lỗi gốc ĐẦU TIÊN → tự sửa code/workflow → push chạy lại đến khi xanh (tối đa 3 vòng).

### Mẫu chuẩn `.github/workflows/build.yml` cho dự án Android Gradle mới
```yaml
name: Build Android Debug APK
on:
  push:
    branches: [ main, master ]
  workflow_dispatch:
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: '17'
      - uses: gradle/actions/setup-gradle@v4
      - name: Build Debug APK
        run: |
          chmod +x gradlew
          ./gradlew assembleDebug --no-daemon --stacktrace
      - uses: actions/upload-artifact@v4
        with:
          name: app-debug-apk
          path: app/build/outputs/apk/debug/*.apk
```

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
