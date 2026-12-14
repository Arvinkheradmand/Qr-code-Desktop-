<div align="center">

<img src="assets/clay-qr-studio.svg" alt="Clay QR Studio logo" width="132" />

# Clay QR Studio

### Create. Customize. Scan. Share.

A polished, lightweight, cross-platform QR workspace built with **Python, PyQt6 and OpenCV**. Generate beautiful QR codes, fine-tune every detail, scan from a camera or document, and export in the formats you actually use.

[![Builds](https://img.shields.io/badge/builds-Windows%20%7C%20Linux%20%7C%20macOS-7668e8?style=for-the-badge)](https://github.com/Arvinkheradmand/Qr-code-Desktop-/actions)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776ab?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Qt](https://img.shields.io/badge/UI-PyQt6-41a675?style=for-the-badge)](https://www.riverbankcomputing.com/software/pyqt/)
[![License](https://img.shields.io/badge/license-MIT-20a779?style=for-the-badge)](LICENSE)

[Features](#-features) · [Install](#-installation) · [Usage](#-quick-start) · [Build](#-build-from-source) · [Security](#-file-safety--privacy) · [Support](#-known-requirements)

</div>

---

## ✨ Features

### QR creation
- Create QR codes for plain text, websites, email, phone, SMS, Wi-Fi, contacts (vCard), and geographic coordinates.
- Live preview with debounced background rendering, so editing does not block the interface.
- **10 module styles**, 10 color presets, custom foreground/background colors, and four error-correction levels.
- Optional center marks for Eitaa, Instagram, Telegram, WhatsApp, or your own validated SVG.
- Long Unicode text is split into numbered QR pages without breaking UTF-8 characters.
- Built-in history for the 50 most recent generated payloads.

### Scan and decode
- Camera scanner embedded in the main window, not a separate pop-up.
- Live camera preview and QR decoding run independently. A one-frame queue prevents stale frames from piling up when the CPU is busy.
- Scan images, SVG, PDF, and common Office documents.
- Select a document page, then drag over the exact region to crop before scanning.
- Retry paths for inverted colors, thresholded images, and rotated QR codes.
- Copy decoded text or send it straight to the generator.

### Export and sharing
- Export PNG, JPG, SVG, and multi-page PDF.
- PNG/JPG export resolution from 256 to 8192 pixels; adjustable JPEG quality and PNG compression.
- Batch export and clipboard copy.
- Share image/video files using a temporary local-network link, or optionally upload through Catbox after confirmation. The QR contains a link, not the media file itself.

### Interface
- Claymorphism-inspired interface with responsive layouts and rounded scanner controls.
- Persian and English interface modes, including right-to-left Persian layout.
- Bundled Vazirmatn typography for Persian UI; the scanner can discover connected cameras and switch between them.
- Camera preview and QR decoding use a lower-resolution, latest-frame pipeline to reduce processing lag.
- Full-screen mode with F11.
- Keyboard-friendly controls and saved preferences.

---

## 🖥️ Installation

### Download a ready-to-run build

Open the [latest GitHub Actions build](https://github.com/Arvinkheradmand/Qr-code-Desktop-/actions) and choose the artifact for your operating system:

| Platform | Available packages |
|---|---|
| Windows x64 | Setup installer, portable ZIP |
| Linux x86_64 | DEB, RPM, AppImage, TAR.GZ |
| Linux ARM64 | DEB, RPM, TAR.GZ |
| macOS Intel | DMG, ZIP |
| macOS Apple Silicon | DMG, ZIP |

Build artifacts are attached to successful workflow runs. Unsigned builds may trigger Windows SmartScreen or macOS Gatekeeper warnings.

### Run from source

Requirements: Python 3.11 or newer. The official Vazirmatn font family is bundled in `assets/fonts`; run `python scripts/fetch_vazirmatn.py` only if you need to restore missing font files.

**Windows (PowerShell)**

    py -3.11 -m venv .venv
    .venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    python scripts/fetch_vazirmatn.py
    python qr_studio_color_matched.py

**Linux / macOS**

    python3.11 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python qr_studio_color_matched.py

Office document import additionally requires LibreOffice (<code>libreoffice</code> or <code>soffice</code>) on <code>PATH</code>. Camera support depends on the operating system, camera driver, and device permissions.

---

## 🚀 Quick start

1. Launch Clay QR Studio.
2. Select a content type and enter your data.
3. Customize the module shape, colors, error correction, and optional center logo.
4. Preview the QR code, then export or copy it.
5. To decode a code, open **Scan QR**, choose Camera or Images and documents, select a page or file, and crop the region if needed.

---

## 🛡️ File safety, resource limits and privacy

Files are untrusted input. Clay QR Studio validates them before processing and moves document conversion, rendering, and decoding away from the UI thread.

- General file import ceiling: **200 MB per file**.
- SVG parsing has a **memory-aware budget** that adapts to currently available RAM (up to 64 MB). The old fixed 2 MB logo restriction is removed.
- SVGs are checked for malformed XML, scripts, event handlers, external resources, extreme dimensions, excessive nesting, and pathological vector complexity.
- PDF and Office documents are limited to 100 pages per import. Only the selected page is rendered at a time; the preview is downsampled to a bounded size to keep memory use predictable.
- Raster previews are resized before conversion to avoid creating an unnecessary full-size RGBA copy.
- Worker threads keep slow file operations and camera decoding off the main interface. Camera decoding uses a one-frame queue instead of an ever-growing backlog.
- Office conversion has a timeout and uses a temporary directory that is cleaned up after use.
- The application does not need an account or a cloud service for local QR generation and scanning.

**Sharing note:** Local-network sharing uses HTTP and is intended for trusted networks. Optional Catbox uploads are public; the application asks for confirmation before uploading.

No desktop application can promise to accept every malformed file or never crash on every operating system and hardware configuration. The resource guards are designed to reject unsafe inputs early and keep normal use responsive.

---

## 🧪 Tests

Install development dependencies and run:

    python -m pip install -r requirements-dev.txt
    python -m compileall -q qr_studio_color_matched.py scanner.py safe_files.py tests scripts
    QT_QPA_PLATFORM=offscreen python -m pytest -q

The CI workflow runs the test suite and packaged startup checks before uploading platform builds.

---

## 🧰 Build from source

GitHub Actions builds Windows x64, Linux x86_64, Linux ARM64, macOS Intel, and Apple Silicon packages.

To build locally:

    python -m pip install -r requirements-dev.txt
    python scripts/generate_icons.py
    pyinstaller --noconfirm --clean --windowed --onedir --name ClayQRStudio \
      --add-data "assets:assets" --hidden-import PyQt6.QtSvg \
      --hidden-import scanner --hidden-import safe_files \
      --hidden-import fitz --collect-binaries cv2 qr_studio_color_matched.py

On Windows, use PyInstaller's Windows <code>--add-data "assets;assets"</code> separator and the provided Inno Setup script for the installer.

---

## 📁 Project structure

    .
    ├── assets/                 # App icon, logos, fonts and licenses
    ├── packaging/              # Windows installer and Linux desktop entry
    ├── scripts/                # Icon generation
    ├── tests/                  # Core, scanner, safety and GUI tests
    ├── qr_studio_color_matched.py
    ├── scanner.py
    ├── safe_files.py           # Shared input validation and resource budgets
    ├── requirements.txt
    ├── requirements-dev.txt
    └── .github/workflows/      # Cross-platform build pipeline

---

## 🧩 Known requirements

- Camera scan requires a working camera and OS permission.
- Office import requires LibreOffice installed separately.
- Very low-contrast, severely damaged, or distorted QR codes may not decode.
- Build artifacts are unsigned; code signing and notarization are not configured.

## 📄 License

MIT. See [LICENSE](LICENSE). Third-party fonts and bundled logo artwork remain subject to their respective licenses in <code>assets/</code>.
