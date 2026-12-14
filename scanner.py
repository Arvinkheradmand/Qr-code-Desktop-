"""Low-overhead QR scanner panel with threaded camera capture and document import."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import queue
from pathlib import Path
import warnings
import sys

import cv2
import numpy as np
from PIL import Image
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal, QRectF, QPointF, QByteArray
from PyQt6.QtGui import QImage, QPixmap, QPainter, QPen, QColor
from PyQt6.QtSvg import QSvgRenderer
from safe_files import MAX_FILE_BYTES, max_svg_bytes, validate_svg_bytes
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QFileDialog, QTextEdit, QTabWidget, QMessageBox, QStackedWidget,
)

cv2.setUseOptimized(True)
cv2.setNumThreads(1)

MAX_PDF_PAGES = 100
MAX_PREVIEW_DIMENSION = 5000
MAX_PREVIEW_PIXELS = 25_000_000
OFFICE_EXTENSIONS = {
    ".doc", ".docx", ".odt", ".rtf", ".ppt", ".pptx", ".odp",
    ".xls", ".xlsx", ".ods",
}
RASTER_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff",
}


def _as_bgr(image):
    if isinstance(image, Image.Image):
        frame = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    else:
        frame = np.asarray(image)
        if frame.ndim == 2:
            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        elif frame.ndim == 3 and frame.shape[2] == 4:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    return frame


def decode_qr_image(image, thorough=True) -> list[str]:
    """Decode still images; the live path deliberately uses one fast detector pass."""
    frame = _as_bgr(image)
    if frame.size == 0:
        return []
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    detector = cv2.QRCodeDetector()
    found, seen = [], set()

    variants = [gray]
    if thorough:
        variants.extend([
            cv2.bitwise_not(gray),
            cv2.threshold(
                gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
            )[1],
        ])
    for variant in variants:
        for turns in (range(4) if thorough else range(1)):
            sample = np.rot90(variant, turns).copy() if turns else variant
            try:
                multi = detector.detectAndDecodeMulti(sample)
                if multi and multi[0]:
                    for value in multi[1]:
                        if value and value not in seen:
                            seen.add(value)
                            found.append(value)
            except (cv2.error, TypeError, ValueError):
                pass
            if found:
                return found
            try:
                value, _, _ = detector.detectAndDecode(sample)
                if value and value not in seen:
                    found.append(value)
                    return found
            except (cv2.error, TypeError, ValueError):
                pass
    return found


class LiveDecodeWorker(QThread):
    """Consumes only the newest queued frame so decode latency never builds up."""
    decoded = pyqtSignal(str)

    def __init__(self, frames, parent=None):
        super().__init__(parent)
        self.frames = frames
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()
        self.requestInterruption()

    def run(self):
        detector = cv2.QRCodeDetector()
        last_value = ""
        while not self._stop_event.is_set():
            try:
                frame = self.frames.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                value, _, _ = detector.detectAndDecode(frame)
                if value and value != last_value:
                    last_value = value
                    self.decoded.emit(value)
            except cv2.error:
                continue


class CameraWorker(QThread):
    """Captures and paints camera frames without running QR detection in this thread."""
    frame_ready = pyqtSignal(QImage)
    failed = pyqtSignal(str)
    stopped = pyqtSignal()

    def __init__(self, camera_index: int, decode_queue, parent=None):
        super().__init__(parent)
        self.camera_index = camera_index
        self.decode_queue = decode_queue
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()
        self.requestInterruption()

    def run(self):
        if sys.platform.startswith("win"):
            backend = cv2.CAP_DSHOW
        elif sys.platform == "darwin":
            backend = cv2.CAP_AVFOUNDATION
        else:
            backend = cv2.CAP_V4L2
        cap = cv2.VideoCapture(self.camera_index, backend)
        if not cap.isOpened() and backend != cv2.CAP_ANY:
            cap.release()
            cap = cv2.VideoCapture(self.camera_index, cv2.CAP_ANY)
        try:
            if not cap.isOpened():
                self.failed.emit("Could not open the selected camera.")
                return
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
            cap.set(cv2.CAP_PROP_FPS, 30)
            frame_number = 0
            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    self.msleep(20)
                    continue
                frame_number += 1
                height, width = frame.shape[:2]

                preview = frame
                longest = max(width, height)
                if longest > 960:
                    scale = 960.0 / longest
                    preview = cv2.resize(
                        frame, (max(1, int(width * scale)), max(1, int(height * scale))),
                        interpolation=cv2.INTER_AREA,
                    )
                rgb = cv2.cvtColor(preview, cv2.COLOR_BGR2RGB)
                h, w = rgb.shape[:2]
                qimage = QImage(
                    rgb.data, w, h, int(rgb.strides[0]), QImage.Format.Format_RGB888
                ).copy()
                if frame_number % 2 == 0:
                    self.frame_ready.emit(qimage)

                # QR decoding is decoupled and receives at most one newest frame.
                if frame_number % 8 == 0:
                    scan = frame
                    scan_h, scan_w = scan.shape[:2]
                    if max(scan_w, scan_h) > 800:
                        scale = 800.0 / max(scan_w, scan_h)
                        scan = cv2.resize(
                            scan, (max(1, int(scan_w * scale)), max(1, int(scan_h * scale))),
                            interpolation=cv2.INTER_AREA,
                        )
                    try:
                        self.decode_queue.put_nowait(scan.copy())
                    except queue.Full:
                        try:
                            self.decode_queue.get_nowait()
                        except queue.Empty:
                            pass
                        try:
                            self.decode_queue.put_nowait(scan.copy())
                        except queue.Full:
                            pass
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            cap.release()
            self.stopped.emit()


class DocumentLoadWorker(QThread):
    loaded = pyqtSignal(QImage, str, int, str, str)
    failed = pyqtSignal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path
        self.temp_dir_path = ""

    @staticmethod
    def _render_pdf_page(pdf_path, page_index):
        import fitz
        with fitz.open(pdf_path) as document:
            if page_index < 0 or page_index >= document.page_count:
                raise IndexError("Document page index is out of range.")
            page = document.load_page(page_index)
            rect = page.rect
            scale = min(3.0, MAX_PREVIEW_DIMENSION / max(rect.width, rect.height), (MAX_PREVIEW_PIXELS / max(1.0, rect.width * rect.height)) ** 0.5)
            pix = page.get_pixmap(
                matrix=fitz.Matrix(scale, scale), alpha=False,
                colorspace=fitz.csRGB,
            )
            return QImage(
                pix.samples, pix.width, pix.height, pix.stride,
                QImage.Format.Format_RGB888,
            ).copy()

    def run(self):
        temp_dir_path = ""
        try:
            path = Path(self.path)
            if not path.is_file():
                raise ValueError("The selected file does not exist.")
            file_size = path.stat().st_size
            if file_size > MAX_FILE_BYTES:
                raise ValueError("Files share a 200 MB safety ceiling.")
            ext = path.suffix.lower()
            if ext in RASTER_EXTENSIONS:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    with Image.open(path) as source:
                        source.seek(0)
                        # Resize before conversion so a huge source does not create
                        # a second full-resolution RGBA copy in memory.
                        source.thumbnail(
                            (MAX_PREVIEW_DIMENSION, MAX_PREVIEW_DIMENSION),
                            Image.Resampling.LANCZOS,
                        )
                        rgba = source.convert("RGBA")
                        raw = rgba.tobytes("raw", "RGBA")
                        image = QImage(
                            raw, rgba.width, rgba.height, rgba.width * 4,
                            QImage.Format.Format_RGBA8888,
                        ).copy()
                self.loaded.emit(image, path.name, 1, "", "")
                return
            if ext == ".svg":
                if file_size > max_svg_bytes():
                    raise ValueError(
                        f"This device can currently process an SVG of up to "
                        f"{max_svg_bytes() // (1024 * 1024)} MB based on available memory."
                    )
                with open(path, "rb") as source_file:
                    svg_data = source_file.read(max_svg_bytes() + 1)
                svg_text = validate_svg_bytes(svg_data)
                renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
                if not renderer.isValid():
                    raise ValueError("Invalid or unsupported SVG.")
                size = renderer.defaultSize()
                viewbox = renderer.viewBoxF()
                width = max(1, size.width() or int(viewbox.width()) or 512)
                height = max(1, size.height() or int(viewbox.height()) or 512)
                pixel_scale = (MAX_PREVIEW_PIXELS / (width * height)) ** 0.5
                scale = min(
                    1.0,
                    MAX_PREVIEW_DIMENSION / max(width, height),
                    pixel_scale,
                )
                render_width = max(1, int(width * scale))
                render_height = max(1, int(height * scale))
                image = QImage(
                    render_width, render_height, QImage.Format.Format_ARGB32
                )
                if image.isNull():
                    raise MemoryError("Not enough memory to render this SVG preview.")
                image.fill(Qt.GlobalColor.white)
                painter = QPainter(image)
                try:
                    renderer.render(painter)
                finally:
                    painter.end()
                self.loaded.emit(image, path.name, 1, "", "")
                return

            pdf_path = str(path)
            if ext in OFFICE_EXTENSIONS:
                office = shutil.which("libreoffice") or shutil.which("soffice")
                if not office:
                    raise RuntimeError("Office scanning requires LibreOffice on PATH.")
                temp_dir_path = tempfile.mkdtemp(prefix="clayqr-")
                self.temp_dir_path = temp_dir_path
                result = subprocess.run(
                    [office, "--headless", "--convert-to", "pdf",
                     "--outdir", temp_dir_path, str(path)],
                    capture_output=True, text=True, timeout=120,
                )
                candidate = Path(temp_dir_path) / (path.stem + ".pdf")
                if result.returncode or not candidate.exists():
                    raise RuntimeError(
                        (result.stderr or result.stdout or "Office conversion failed")[-2000:]
                    )
                pdf_path = str(candidate)
            elif ext != ".pdf":
                raise ValueError("Unsupported file format.")

            import fitz
            with fitz.open(pdf_path) as document:
                page_count = document.page_count
            if page_count > MAX_PDF_PAGES:
                raise ValueError("Documents are limited to 100 pages.")
            first_page = self._render_pdf_page(pdf_path, 0)
            self.loaded.emit(
                first_page, path.name, page_count, pdf_path, temp_dir_path
            )
            temp_dir_path = ""
        except Exception as exc:
            if temp_dir_path:
                shutil.rmtree(temp_dir_path, ignore_errors=True)
            self.failed.emit(str(exc))


class DocumentPageWorker(QThread):
    loaded = pyqtSignal(QImage, int)
    failed = pyqtSignal(str)

    def __init__(self, pdf_path, page_index, parent=None):
        super().__init__(parent)
        self.pdf_path = pdf_path
        self.page_index = page_index

    def run(self):
        try:
            image = DocumentLoadWorker._render_pdf_page(
                self.pdf_path, self.page_index
            )
            self.loaded.emit(image, self.page_index)
        except Exception as exc:
            self.failed.emit(str(exc))


class ImageScanWorker(QThread):
    finished_scan = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, image, parent=None):
        super().__init__(parent)
        self.image = image

    def run(self):
        try:
            self.finished_scan.emit(decode_qr_image(self.image, thorough=True))
        except Exception as exc:
            self.failed.emit(str(exc))


class CropPreview(QWidget):
    """Manual drag-to-crop selector. Coordinates map to source pixels."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QImage()
        self.start = self.end = None
        self.target = QRectF()
        self.setMinimumSize(300, 220)

    def set_image(self, image):
        self.image = image
        self.start = self.end = None
        self.update()

    def fit_rect(self):
        if self.image.isNull():
            return QRectF()
        scale = min(self.width() / self.image.width(), self.height() / self.image.height())
        w, h = self.image.width() * scale, self.image.height() * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#f4f2ff"))
        self.target = self.fit_rect()
        if self.image.isNull():
            painter.setPen(QColor("#777399"))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter,
                "Open an image or document",
            )
            return
        painter.drawImage(self.target, self.image)
        if self.start is not None and self.end is not None:
            painter.setPen(QPen(QColor("#7c6cf0"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(124, 108, 240, 45))
            painter.drawRect(QRectF(self.start, self.end).normalized())

    def clamp(self, point):
        rect = self.target
        return QPointF(
            max(rect.left(), min(rect.right(), point.x())),
            max(rect.top(), min(rect.bottom(), point.y())),
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.image.isNull():
            self.start = self.end = self.clamp(event.position())
            self.update()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.end = self.clamp(event.position())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start is not None:
            self.end = self.clamp(event.position())
            self.update()

    def crop_pil(self):
        if self.image.isNull():
            return None
        if self.start is None or self.end is None:
            rect = QRectF(0, 0, self.image.width(), self.image.height())
        else:
            display_rect = QRectF(self.start, self.end).normalized().intersected(self.target)
            if display_rect.width() < 8 or display_rect.height() < 8:
                rect = QRectF(0, 0, self.image.width(), self.image.height())
            else:
                sx = self.image.width() / self.target.width()
                sy = self.image.height() / self.target.height()
                rect = QRectF(
                    (display_rect.left() - self.target.left()) * sx,
                    (display_rect.top() - self.target.top()) * sy,
                    display_rect.width() * sx,
                    display_rect.height() * sy,
                )
        rect = rect.intersected(QRectF(0, 0, self.image.width(), self.image.height()))
        source = self.image.copy(
            int(rect.left()), int(rect.top()),
            max(1, int(rect.width())), max(1, int(rect.height())),
        ).convertToFormat(QImage.Format.Format_RGBA8888)
        ptr = source.bits()
        ptr.setsize(source.sizeInBytes())
        array = np.frombuffer(ptr, np.uint8).reshape(
            source.height(), source.width(), 4
        )
        return Image.fromarray(array[:, :, :3][:, :, ::-1].copy(), "RGB")


class CameraProbeWorker(QThread):
    """Enumerates available camera indices without blocking the GUI thread."""
    devices_found = pyqtSignal(list)

    def run(self):
        backend = cv2.CAP_DSHOW if sys.platform.startswith("win") else cv2.CAP_ANY
        devices = []
        for index in range(6):
            capture = cv2.VideoCapture(index, backend)
            try:
                if capture.isOpened():
                    devices.append((f"Camera {index + 1}", index))
            finally:
                capture.release()
        self.devices_found.emit(devices)


SCANNER_TRANSLATIONS = {
    "QR Scanner": "اسکنر کد QR", "← Back to generator": "← بازگشت به سازنده",
    "Copy result": "کپی نتیجه", "Use in QR generator": "استفاده در سازنده QR",
    "Scanned QR content appears here": "محتوای کد QR اسکن‌شده اینجا نمایش داده می‌شود",
    "Device": "دوربین", "Start camera": "شروع دوربین", "Stop camera": "توقف دوربین",
    "Camera preview": "پیش‌نمایش دوربین", "Camera stopped": "دوربین متوقف است",
    "Live camera": "دوربین زنده", "Images and documents": "تصاویر و اسناد",
    "Open image / PDF / Office file": "بازکردن تصویر / PDF / سند آفیس",
    "Page": "صفحه", "Scan selected area / whole page": "اسکن ناحیهٔ انتخاب‌شده / کل صفحه",
    "PNG, JPG, BMP, GIF, WebP, TIFF, SVG, PDF and Office": "PNG، JPG، BMP، GIF، WebP، TIFF، SVG، PDF و اسناد آفیس",
    "Refresh cameras": "بازخوانی دوربین‌ها", "Searching cameras…": "در حال جست‌وجوی دوربین‌ها…",
    "No cameras found": "دوربینی پیدا نشد", "Starting camera…": "در حال راه‌اندازی دوربین…",
    "QR detected": "کد QR شناسایی شد", "Loading document in background…": "در حال بارگذاری سند در پس‌زمینه…",
    "Scanning image in background…": "در حال اسکن تصویر در پس‌زمینه…",
    "Could not load document": "بارگذاری سند ممکن نشد",
    "Could not render selected page": "نمایش صفحهٔ انتخاب‌شده ممکن نشد",
    "No QR found. Try a tighter crop or another page.": "کدی پیدا نشد؛ محدودهٔ دقیق‌تری انتخاب کنید یا صفحهٔ دیگری را امتحان کنید.",
    "Scan failed": "اسکن ناموفق بود", "No file": "فایلی وجود ندارد",
    "Open a file first.": "ابتدا یک فایل باز کنید.",
    "Could not open the selected camera.": "بازکردن دوربین انتخاب‌شده ممکن نشد.",
    "Open file": "بازکردن فایل",
    "Could not open file": "بازکردن فایل ممکن نشد",
    "Page render failed": "نمایش صفحه ناموفق بود",
    "Found QR codes": "کد QR پیدا شد",
    "Found QR code": "کد QR پیدا شد",
    "Choose image": "انتخاب تصویر",
    "Choose video": "انتخاب ویدئو",
    "Images": "تصاویر",
    "Videos": "ویدئوها",
    "All files": "همهٔ فایل‌ها",
    "Document page index is out of range.": "شمارهٔ صفحهٔ سند خارج از محدوده است.",
    "The selected file does not exist.": "فایل انتخاب‌شده وجود ندارد.",
    "Files share a 200 MB safety ceiling.": "حداکثر حجم مجاز فایل ۲۰۰ مگابایت است.",
    "Choose image": "انتخاب تصویر",
    "Choose video": "انتخاب ویدئو",
    "Images": "تصاویر",
    "Videos": "ویدئوها",
    "All files": "همهٔ فایل‌ها",
    "Document page index is out of range.": "شمارهٔ صفحهٔ سند خارج از محدوده است.",
    "The selected file does not exist.": "فایل انتخاب‌شده وجود ندارد.",
    "Files share a 200 MB safety ceiling.": "حداکثر حجم مجاز فایل ۲۰۰ مگابایت است.",
}


class ScannerPanel(QWidget):
    decoded = pyqtSignal(str)
    back_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker = None
        self.decode_worker = None
        self.decode_queue = None
        self.loader = None
        self.page_loader = None
        self.scan_worker = None
        self.camera_probe = None
        self._language = "en"
        self.pages = []
        self.document_path = ""
        self.temp_dir_path = ""
        self.page_count = 0
        self.current_page = QImage()
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 8, 14, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("QR Scanner")
        title.setStyleSheet("font-size:20px;font-weight:700;color:#3a3663")
        back = QPushButton("← Back to generator")
        back.clicked.connect(self.back_requested.emit)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(back)
        root.addLayout(header)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_camera()
        self._build_files()

        footer = QHBoxLayout()
        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setMaximumHeight(92)
        self.result.setPlaceholderText("Scanned QR content appears here")
        footer.addWidget(self.result, 1)
        actions = QVBoxLayout()
        copy = QPushButton("Copy result")
        use = QPushButton("Use in QR generator")
        copy.clicked.connect(self.copy_result)
        use.clicked.connect(self.use_result)
        actions.addWidget(copy)
        actions.addWidget(use)
        actions.addStretch(1)
        footer.addLayout(actions)
        root.addLayout(footer)
        self.set_language("en")
        self.refresh_cameras()

    def _tr(self, value):
        if self._language != "fa":
            return value
        if value.startswith("Camera ") and value[7:].isdigit():
            return f"دوربین {value[7:]}"
        return SCANNER_TRANSLATIONS.get(value, value)

    def set_language(self, language):
        self._language = "fa" if language == "fa" else "en"
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft if self._language == "fa" else Qt.LayoutDirection.LeftToRight)
        for widget in self.findChildren(QLabel) + self.findChildren(QPushButton):
            original = widget.property("_clay_original_text")
            if original is None:
                original = widget.text()
                widget.setProperty("_clay_original_text", original)
            widget.setText(self._tr(original))
        for widget in self.findChildren(QTextEdit):
            original = widget.property("_clay_original_placeholder")
            if original is None:
                original = widget.placeholderText()
                widget.setProperty("_clay_original_placeholder", original)
            widget.setPlaceholderText(self._tr(original))
        for combo in self.findChildren(QComboBox):
            combo.blockSignals(True)
            try:
                for index in range(combo.count()):
                    role = Qt.ItemDataRole.UserRole + 31
                    original = combo.itemData(index, role)
                    if original is None:
                        original = combo.itemText(index)
                        combo.setItemData(index, original, role)
                    combo.setItemText(index, self._tr(original))
            finally:
                combo.blockSignals(False)
        for tabs in self.findChildren(QTabWidget):
            for index in range(tabs.count()):
                key = f"_clay_tab_{index}"
                original = tabs.property(key)
                if original is None:
                    original = tabs.tabText(index)
                    tabs.setProperty(key, original)
                tabs.setTabText(index, self._tr(original))

    def refresh_cameras(self):
        if self.camera_probe is not None and self.camera_probe.isRunning():
            return
        self.camera_refresh_btn.setEnabled(False)
        self.camera_status.setText(self._tr("Searching cameras…"))
        self.camera_probe = CameraProbeWorker(self)
        self.camera_probe.devices_found.connect(self._cameras_found)
        self.camera_probe.finished.connect(self._camera_probe_finished)
        self.camera_probe.start()

    def _cameras_found(self, devices):
        previous = self.camera_combo.currentData()
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        for label, index in devices:
            self.camera_combo.addItem(label, index)
        if not devices:
            self.camera_combo.addItem("No cameras found", -1)
        if previous is not None:
            restored = self.camera_combo.findData(previous)
            if restored >= 0:
                self.camera_combo.setCurrentIndex(restored)
        self.camera_combo.blockSignals(False)
        self.set_language(self._language)
        self.camera_status.setText(self._tr("Camera stopped") if devices else self._tr("No cameras found"))

    def _camera_probe_finished(self):
        self.camera_refresh_btn.setEnabled(True)
        if self.camera_probe is not None:
            self.camera_probe.deleteLater()
            self.camera_probe = None

    def _build_camera(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.camera_combo = QComboBox()
        self.camera_combo.addItem(self._tr("Searching cameras…"), -1)
        self.camera_refresh_btn = QPushButton("Refresh cameras")
        self.camera_refresh_btn.clicked.connect(self.refresh_cameras)
        self.camera_btn = QPushButton("Start camera")
        self.camera_btn.clicked.connect(self.toggle_camera)
        row.addWidget(QLabel("Device"))
        row.addWidget(self.camera_combo, 1)
        row.addWidget(self.camera_refresh_btn)
        row.addWidget(self.camera_btn)
        layout.addLayout(row)
        self.camera_view = QLabel("Camera preview")
        self.camera_view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_view.setMinimumSize(260, 180)
        self.camera_view.setStyleSheet(
            "background:#e8e7f5;border-radius:16px;color:#777399"
        )
        layout.addWidget(self.camera_view, 1)
        self.camera_status = QLabel("Camera stopped")
        layout.addWidget(self.camera_status)
        self.tabs.addTab(page, "Live camera")

    def _build_files(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open image / PDF / Office file")
        self.open_btn.clicked.connect(self.open_file)
        self.page_combo = QComboBox()
        self.page_combo.currentIndexChanged.connect(self.select_page)
        scan = QPushButton("Scan selected area / whole page")
        scan.clicked.connect(self.scan_file)
        row.addWidget(self.open_btn)
        row.addWidget(QLabel("Page"))
        row.addWidget(self.page_combo)
        row.addWidget(scan)
        layout.addLayout(row)
        self.crop = CropPreview()
        layout.addWidget(self.crop, 1)
        self.file_status = QLabel(
            "PNG, JPG, BMP, GIF, WebP, TIFF, SVG, PDF and Office"
        )
        layout.addWidget(self.file_status)
        self.tabs.addTab(page, "Images and documents")
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _on_tab_changed(self, index):
        if index != 0 and self.worker is not None:
            self.stop_camera()

    def toggle_camera(self):
        if self.worker is not None:
            self.stop_camera()
            return
        camera_index = self.camera_combo.currentData()
        if camera_index is None or int(camera_index) < 0:
            self.refresh_cameras()
            return
        self.camera_combo.setEnabled(False)
        self.camera_refresh_btn.setEnabled(False)
        self.decode_queue = queue.Queue(maxsize=1)
        self.decode_worker = LiveDecodeWorker(self.decode_queue, self)
        self.decode_worker.decoded.connect(self._camera_decoded)
        self.decode_worker.start()

        self.worker = CameraWorker(
            int(camera_index), self.decode_queue, self
        )
        self.worker.frame_ready.connect(self._show_frame)
        self.worker.failed.connect(self._camera_failed)
        self.worker.stopped.connect(self._camera_stopped)
        self.camera_btn.setText(self._tr("Stop camera"))
        self.camera_status.setText(self._tr("Starting camera…"))
        self.worker.start()

    def _show_frame(self, image):
        self.camera_view.setPixmap(
            QPixmap.fromImage(image).scaled(
                self.camera_view.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        )

    def _camera_decoded(self, value):
        self.result.setPlainText(value)
        self.camera_status.setText(self._tr("QR detected"))

    def _camera_failed(self, message):
        self.camera_status.setText(self._tr(message))
        self.stop_camera()

    def _camera_stopped(self):
        self.camera_btn.setText(self._tr("Start camera"))
        self.camera_combo.setEnabled(True)
        self.camera_refresh_btn.setEnabled(True)
        if self.camera_status.text() == self._tr("Starting camera…"):
            self.camera_status.setText(self._tr("Camera stopped"))

    def stop_camera(self):
        worker = self.worker
        if worker is not None:
            worker.stop()
            worker.wait()
            worker.deleteLater()
            self.worker = None
        decoder = self.decode_worker
        if decoder is not None:
            decoder.stop()
            decoder.wait()
            decoder.deleteLater()
            self.decode_worker = None
        self.decode_queue = None
        self.camera_btn.setText(self._tr("Start camera"))
        self.camera_combo.setEnabled(True)
        self.camera_refresh_btn.setEnabled(True)
        if self.camera_status.text() != self._tr("QR detected"):
            self.camera_status.setText(self._tr("Camera stopped"))

    def open_file(self):
        file_filter = (
            "فایل‌های پشتیبانی‌شده (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.svg *.pdf *.doc *.docx *.odt *.rtf *.ppt *.pptx *.odp *.xls *.xlsx *.ods)"
            if self._language == "fa" else
            "Supported files (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.svg *.pdf *.doc *.docx *.odt *.rtf *.ppt *.pptx *.odp *.xls *.xlsx *.ods)"
        )
        from qr_studio_color_matched import localized_file_dialog
        path, _ = localized_file_dialog(self, self._language, "Open file", "", file_filter, mode="open")
        if not path:
            return
        if self.loader is not None and self.loader.isRunning():
            return
        self.open_btn.setEnabled(False)
        self.file_status.setText(self._tr("Loading document in background…"))
        self.loader = DocumentLoadWorker(path, self)
        self.loader.loaded.connect(self._document_loaded)
        self.loader.failed.connect(self._document_failed)
        self.loader.finished.connect(self._document_worker_finished)
        self.loader.start()

    def _document_loaded(self, image, filename, page_count, document_path, temp_dir_path):
        if self.temp_dir_path:
            shutil.rmtree(self.temp_dir_path, ignore_errors=True)
        self.temp_dir_path = temp_dir_path
        if self.loader is not None:
            self.loader.temp_dir_path = ""
        self.document_path = document_path
        self.page_count = page_count
        self.current_page = image
        self.page_combo.blockSignals(True)
        self.page_combo.clear()
        for index in range(page_count):
            self.page_combo.addItem(f"{index + 1} / {page_count}")
        self.page_combo.blockSignals(False)
        self.crop.set_image(image)
        self.file_status.setText(
            f"{filename} بارگذاری شد · {page_count} صفحه. برای برش، محدودهٔ موردنظر را بکشید یا کل صفحه را اسکن کنید."
            if self._language == "fa" else
            f"Loaded {filename} · {page_count} page(s). Drag to crop or scan the full page."
        )

    def _document_failed(self, message):
        self.file_status.setText(self._tr("Could not load document"))
        from qr_studio_color_matched import show_ui_message
        show_ui_message(self, self._language, QMessageBox.Icon.Critical, "Could not open file", "An unexpected error occurred.")

    def _document_worker_finished(self):
        self.open_btn.setEnabled(True)
        if self.loader is not None:
            self.loader.deleteLater()
            self.loader = None

    def select_page(self, index):
        if index < 0 or index >= self.page_count:
            return
        if not self.document_path:
            if index == 0 and not self.current_page.isNull():
                self.crop.set_image(self.current_page)
            return
        if self.page_loader is not None and self.page_loader.isRunning():
            return
        self.page_combo.setEnabled(False)
        self.open_btn.setEnabled(False)
        self.file_status.setText(
            f"در حال آماده‌سازی صفحهٔ {index + 1} در پس‌زمینه…"
            if self._language == "fa" else f"Rendering page {index + 1} in background…"
        )
        self.page_loader = DocumentPageWorker(self.document_path, index, self)
        self.page_loader.loaded.connect(self._page_loaded)
        self.page_loader.failed.connect(self._page_failed)
        self.page_loader.finished.connect(self._page_worker_finished)
        self.page_loader.start()

    def _page_loaded(self, image, index):
        self.current_page = image
        self.crop.set_image(image)
        self.file_status.setText(
            f"صفحهٔ {index + 1} از {self.page_count} آماده است."
            if self._language == "fa" else f"Page {index + 1} / {self.page_count} ready."
        )

    def _page_failed(self, message):
        self.file_status.setText(self._tr("Could not render selected page"))
        from qr_studio_color_matched import show_ui_message
        show_ui_message(self, self._language, QMessageBox.Icon.Warning, "Page render failed", "An unexpected error occurred.")

    def _page_worker_finished(self):
        self.page_combo.setEnabled(True)
        self.open_btn.setEnabled(True)
        if self.page_loader is not None:
            self.page_loader.deleteLater()
            self.page_loader = None

    def scan_file(self):
        if self.scan_worker is not None and self.scan_worker.isRunning():
            return
        image = self.crop.crop_pil()
        if image is None:
            QMessageBox.information(self, self._tr("No file"), self._tr("Open a file first."))
            return
        self.file_status.setText(self._tr("Scanning image in background…"))
        self.scan_worker = ImageScanWorker(image, self)
        self.scan_worker.finished_scan.connect(self._scan_finished)
        self.scan_worker.failed.connect(self._scan_failed)
        self.scan_worker.finished.connect(self._scan_worker_finished)
        self.scan_worker.start()

    def _scan_finished(self, values):
        if values:
            self.result.setPlainText("\n\n".join(values))
            self.file_status.setText(
                f"{len(values)} کد QR پیدا شد."
                if self._language == "fa" else f"Found {len(values)} QR code(s)."
            )
        else:
            self.file_status.setText(self._tr("No QR found. Try a tighter crop or another page."))

    def _scan_failed(self, message):
        self.file_status.setText(self._tr("Scan failed"))
        from qr_studio_color_matched import show_ui_message
        show_ui_message(self, self._language, QMessageBox.Icon.Warning, "Scan failed", "An unexpected error occurred.")

    def _scan_worker_finished(self):
        if self.scan_worker is not None:
            self.scan_worker.deleteLater()
            self.scan_worker = None

    def copy_result(self):
        from PyQt6.QtWidgets import QApplication
        value = self.result.toPlainText()
        if value:
            QApplication.clipboard().setText(value)

    def use_result(self):
        value = self.result.toPlainText()
        if value:
            self.decoded.emit(value)
            self.back_requested.emit()

    def shutdown(self):
        self.stop_camera()
        if self.camera_probe is not None and self.camera_probe.isRunning():
            self.camera_probe.requestInterruption()
            self.camera_probe.wait()
        for worker in (self.loader, self.page_loader, self.scan_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.wait()
        if self.loader is not None and self.loader.temp_dir_path:
            shutil.rmtree(self.loader.temp_dir_path, ignore_errors=True)
            self.loader.temp_dir_path = ""
        if self.temp_dir_path:
            shutil.rmtree(self.temp_dir_path, ignore_errors=True)
            self.temp_dir_path = ""
        self.document_path = ""
        self.page_count = 0
        self.current_page = QImage()
        self.page_combo.clear()
        self.crop.set_image(QImage())
        self.file_status.setText(self._tr("PNG, JPG, BMP, GIF, WebP, TIFF, SVG, PDF and Office"))

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)
