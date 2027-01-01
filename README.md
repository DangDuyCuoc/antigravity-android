<!-- AI-HANDOFF-SYNC:START -->
## 📌 Trạng Thái Phiên Bản & Bàn Giao AI (AI Handoff)

- **Phiên bản hiện tại:** `v3.9.0` (Cập nhật: `2027-01-01`)
- **Package Name:** `com.agy` (Android ARM64 / `aarch64`)
- **CI/CD Build APK:** [`.github/workflows/build-and-release.yml`](./.github/workflows/build-and-release.yml)
- **Tài liệu chi tiết:** Xem đầy đủ lịch sử từng phiên bản tại **[`CHANGELOG.md`](./CHANGELOG.md)**, tùy biến cá nhân tại [`CUOI_EDITION.md`](./CUOI_EDITION.md) và ghi chú phát hành tại [`RELEASE_NOTES.md`](./RELEASE_NOTES.md).
- **Tóm tắt bản mới nhất (`v3.9.0`):** Tích hợp micro nhận dạng giọng nói offline **TinyASR** native (nút mic phóng to, khoảng cách thoáng) cho giao tiếp giọng nói 2 chiều rảnh tay cùng hệ thống TTS 3 engine (Gemini 2.5 Flash TTS, Edge-TTS Hoài My/Nam Minh, Android Offline TTS có Pause/Resume chính xác).
- **Quy tắc bắt buộc khi cập nhật bản mới:** Mọi commit nâng phiên bản để build APK **bắt buộc** phải cập nhật `CHANGELOG.md` và block này trong `README.md` để AI ở mọi môi trường (Android / Windows) tiếp quản ngay.
<!-- AI-HANDOFF-SYNC:END -->

> **📌 DangDuyCuoc Custom Fork (`v3.8.6`):** Bản tùy biến tích hợp **Model API Ngoài (BYOK)** chạy chung danh sách với model Google gốc (proxy tự chạy ngầm, giao diện Việt hóa chuẩn native), Auto-Recovery, Native Gateway Notification (`Finished runs` / `Needs you`), Chia sẻ Ảnh/File/Văn bản (`ACTION_SEND`, `SEND_MULTIPLE`, `PROCESS_TEXT`), và Quick Settings Tile.  
> 👉 **AI & Developer xem tài liệu kỹ thuật chi tiết tại: [`CUOI_EDITION.md`](./CUOI_EDITION.md)**

---

<div align="center">

  <p>
    <b>English</b> &nbsp;&bull;&nbsp; <a href="README.ru.md">Русский</a>
  </p>

  <br/>

  <img src="docs/assets/logo.png" alt="Antigravity" width="88" height="88" style="border-radius: 20px;" />

  # Antigravity for Android

> [!WARNING]
> **Проект временно приостановлен на несколько месяцев из-за занятости разработчика.**  
> *(Project is temporarily on hold for several months due to developer workload).*

**Autonomous AI development environment running natively on Android & ARM64.**

  [![Android](https://img.shields.io/badge/Android-7.0%2B-3DDC84?style=flat-square&logo=android&logoColor=white)](https://android.com)
  [![Arch](https://img.shields.io/badge/ARM64-v8.0--A%2B-blue?style=flat-square)](https://arm.com)
  [![Release](https://img.shields.io/badge/Version-2.4.1-blueviolet?style=flat-square)](https://github.com/werdio325-png/antigravity-android/releases)
  [![License](https://img.shields.io/badge/License-Apache_2.0-orange?style=flat-square)](LICENSE)

  <br/>

  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero_dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero_light.png">
    <img alt="Antigravity Interface" src="docs/assets/hero_dark.png" width="100%" style="border-radius: 12px; border: 1px solid rgba(128,128,128,0.2);" />
  </picture>

</div>

---

### Overview

**Antigravity for Android** brings autonomous agentic coding directly to mobile hardware.

No PRoot, chroot, or virtualization overhead. Antigravity runs **bare-metal inside native Android userspace (Bionic)**, unleashing the full read/write speed of UFS storage and physical CPU cores. Driven by Gemini models, the agent inspects repositories, authors code across multiple files, compiles binaries, and runs tests completely on-device.

---

### Highlights in v2.4

* **Modular Core:** Clean separation into 6 standalone subsystems (`modules/*`) with independent test suites.
* **Native Splash:** Canvas-based dot animation saving ~40 MB RAM with instant startup.
* **Desktop Mode:** Instant toggle in Appearance settings for tablets, external keyboards, and Samsung DeX.
* **Universal ARMv8.0-A Support:** Built-in transparent atomic & SIMD emulation (`liblse_compat.so`) for older CPUs.
* **Background Micro-Daemon:** Ultra-lightweight `agy-daemon` (<10 MB RAM) with cron scheduler, file watcher, and AI task queue.

---

### Key Features

* **Autonomous Agent:** Plans tasks, edits code across project trees, executes shell tools, and fixes build errors.
* **Elevated Control (Shizuku):** Direct ADB-level operations (`uid=2000`) without root for package installs and system diagnostics.
* **Built-in `pkg` Manager:** Fast package manager installing development runtimes (`git`, `python`, `node`, `clang`) from Termux repos.
* **Adaptive Viewports:** Seamless touch-first mobile UI with optional desktop layout.
* **In-Place Upgrades:** Consistent keystore guarantees updating APKs without losing sessions or workspace data.

---

### Quick Start

1. **Download APK** from [Releases](https://github.com/werdio325-png/antigravity-android/releases):
   * `antigravity.apk` — standard release (original Google account checks).
   * `antigravity-region-bypass.apk` — release with account eligibility check bypass.
2. **Grant Storage Permission** (`All Files Access`). *(Optional: enable Shizuku for ADB access)*.
3. **Install Runtimes** via terminal or agent:
   ```bash
   pkg update && pkg install git python nodejs
   ```

---

### Building & Testing

```bash
# Build standard release APK (dist/antigravity.apk):
bash build.sh

# Build release APK with region bypass (dist/antigravity-region-bypass.apk):
bash build.sh --region-bypass

# Run all test suites:
bash test_all_modules.sh
```

---

### Repository Structure

```text
antigravity/
├── config/             # App constants, environment paths, and AI rules
├── modules/            # Decoupled core modules (v2.4+)
│   ├── core/           # Binary unpacking, glibc loader, shims, SHA-256 manifest
│   ├── patches/        # Binary patch engine (syscall emulation, resolv, SIGILL)
│   ├── io/             # High-performance I/O Bus: event broker, FIFO pipes, sockets
│   ├── env/            # Path resolver, diagnostics, Flight Recorder logs, CLI
│   ├── builder/        # Gradle-free APK builder (javac, D8, aapt, zipalign, apksigner)
│   └── runner/         # Standalone runtime preparation, port probe, E2E tests
├── app/                # Android host app (native splash, WebView, system bridges)
├── web/                # Local web frontend, desktop mode toggle, themes
├── env/                # Bionic userspace, Termux overlay, pkg manager, liblse_compat
├── docs/assets/        # Screenshots, banners, and diagrams
├── build.sh            # Root APK build script
└── test_all_modules.sh # Test suite for all 6 modules
```

> [!TIP]
> Each module in `modules/`, `app/`, `web/`, and `env/` includes its own dedicated `README.md` with in-depth technical documentation.

---

<div align="center">
  <sub>Licensed under the <a href="LICENSE">Apache 2.0 License</a></sub>
</div>
