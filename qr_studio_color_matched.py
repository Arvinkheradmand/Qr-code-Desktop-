"""
Clay QR Studio
==============
A claymorphism-styled QR code generator built with PyQt6.

Highlights
----------
* Responsive layout that works from a Windows 11 quarter-snap (~768x432)
  up to full screen: two columns when there is room, one scrolling column
  when there isn't.
* Unlimited text: long text is automatically split into a numbered series
  of QR codes (with a pager and multi-page PDF / batch export).
* Image -> QR and Video -> QR: the file is shared through a link
  (private local-network server, or optional online upload) and the link is
  encoded in the QR code. A QR code physically cannot hold a photo/video.
* Rendering runs in a background thread with debounce, so typing never lags.
* Correct SVG export (keeps colors / shape), PDF without temp files,
  proper escaping for WiFi / vCard / mailto payloads, contrast warnings.

Requirements:  pip install PyQt6 "qrcode[pil]" pillow reportlab
"""

from __future__ import annotations

import http.client
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit

from PyQt6.QtCore import (
    Qt, QSize, QRectF, QPointF, QTimer, QObject, QRunnable, QThread, QByteArray,
    QThreadPool, pyqtSignal, QSettings,
)
from PyQt6.QtGui import (
    QColor, QPainter, QLinearGradient, QRadialGradient, QPixmap, QImage,
    QFont, QPen, QPainterPath, QPalette, QKeySequence, QShortcut, QIcon,
    QGuiApplication, QFontDatabase,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QComboBox, QFileDialog, QFrame,
    QSizePolicy, QScrollArea, QGridLayout, QColorDialog, QMessageBox,
    QProgressBar, QProgressDialog, QInputDialog, QStackedWidget, QTabWidget,
    QDialog, QListWidget, QListWidgetItem, QAbstractItemView,
)

import qrcode
from qrcode.constants import (
    ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q, ERROR_CORRECT_H,
)
from qrcode.exceptions import DataOverflowError
from qrcode.image.styledpil import StyledPilImage
from qrcode.image.styles.moduledrawers.pil import (
    SquareModuleDrawer, GappedSquareModuleDrawer, CircleModuleDrawer,
    RoundedModuleDrawer, VerticalBarsDrawer, HorizontalBarsDrawer,
    StyledPilQRModuleDrawer,
)
from qrcode.image.styles.colormasks import SolidFillColorMask
from PIL import Image, ImageDraw
from safe_files import MAX_FILE_BYTES, max_svg_bytes, validate_svg_bytes


# ============================================================
# Constants
# ============================================================
APP_NAME = "Clay QR Studio"
APP_VERSION = "1.3.0"
QUIET_ZONE = 4                 # QR spec recommends 4 modules
PREVIEW_PX = 640               # lower-cost preview; exports keep independent resolution
EXPORT_PX = 1600               # size of PNG/JPG exports
CHUNK_BYTES = 2400             # payload per QR when text is split
MAX_TEXT_BYTES = 500_000
MAX_QR_PAGES = 500
QWIDGETSIZE_MAX = 16777215
UPLOAD_LIMIT = 200 * 1024 * 1024

FONT_CSS = "'Vazirmatn', 'Noto Sans Arabic', 'Segoe UI', 'Inter', sans-serif"
FONT_FAMILIES = ["Vazirmatn", "Noto Sans Arabic", "Segoe UI", "Inter",
                 "Roboto", "Helvetica Neue", "Arial"]

# Max bytes for a version-40 QR in byte mode
EC_CAPACITY = {
    ERROR_CORRECT_L: 2953, ERROR_CORRECT_M: 2331,
    ERROR_CORRECT_Q: 1663, ERROR_CORRECT_H: 1273,
}


class C:
    """Claymorphism palette."""
    TEXT = "#3a3663"
    TEXT2 = "#7d79a8"
    ACCENT = "#7c6cf0"
    PANEL_TOP = "#faf9ff"
    PANEL_BOT = "#e8eafc"
    INSET = "#e5e7fa"

PERSIAN_UI = {
    "History": "تاریخچه",
    "Scan QR": "اسکن QR",
    "Choose / replace SVG…": "انتخاب یا جایگزینی SVG",
    "Content type": "نوع محتوا",
    "Module shape": "شکل ماژول",
    "Error correction": "تصحیح خطا",
    "Center logo": "لوگوی مرکزی",
    "Logo size": "اندازه لوگو",
    "Export resolution": "وضوح خروجی",
    "PNG compression": "فشرده‌سازی PNG",
    "JPG quality": "کیفیت JPG",
    "Modules": "ماژول‌ها",
    "Background": "پس‌زمینه",
    "Export": "خروجی گرفتن",
    "Ready": "آماده",
    "Waiting for input…": "در انتظار ورود محتوا…",
    "No file selected": "فایلی انتخاب نشده است",
    "Sharing method": "روش اشتراک‌گذاری",
    "Create link & QR": "ساخت پیوند و QR",
    "Choose image…": "انتخاب تصویر…",
    "Choose video…": "انتخاب ویدئو…",
    "Image file": "فایل تصویر",
    "Video file": "فایل ویدئو",
    "Beautiful, fully customizable QR codes — text, links, images and video":
        "ساخت QR قابل‌سفارشی‌سازی برای متن، پیوند، تصویر و ویدئو",
    "Modern QR Code Generator": "سازنده مدرن کد QR",
    "Scan QR": "اسکن QR",
    "Save PNG": "ذخیره PNG",
    "Save JPG": "ذخیره JPG",
    "Save SVG": "ذخیره SVG",
    "Save PDF": "ذخیره PDF",
    "Copy": "کپی",
    "Choose a center logo": "انتخاب لوگوی مرکزی",
    "Choose or replace a center logo": "انتخاب یا جایگزینی لوگوی مرکزی",
    "Custom logo rejected": "لوگوی سفارشی پذیرفته نشد",
    "Text (unlimited)": "متن (نامحدود)",
    "URL": "نشانی اینترنتی",
    "Email": "ایمیل",
    "Phone": "تلفن",
    "SMS": "پیامک",
    "WiFi": "وای‌فای",
    "vCard (Contact)": "مخاطب (vCard)",
    "Location (Geo)": "موقعیت مکانی",
    "Image  →  QR": "تصویر ← QR",
    "Video  →  QR": "ویدئو ← QR",
    "Square": "مربع",
    "Gapped Square": "مربع فاصله‌دار",
    "Circle": "دایره",
    "Rounded": "گوشه‌گرد",
    "Vertical Bars": "میله عمودی",
    "Horizontal Bars": "میله افقی",
    "Diamond": "لوزی",
    "Soft Dot": "نقطه نرم",
    "Vertical Pill": "کپسول عمودی",
    "Cut Corner": "گوشه برش‌خورده",
    "Low (7%)": "کم (۷٪)",
    "Medium (15%)": "متوسط (۱۵٪)",
    "Quartile (25%)": "چهارک (۲۵٪)",
    "High (30%)": "زیاد (۳۰٪)",
    "None": "بدون لوگو",
    "Custom SVG": "SVG سفارشی",
    "Small · 14%": "کوچک · ۱۴٪",
    "Standard · 18%": "استاندارد · ۱۸٪",
    "Large · 22%": "بزرگ · ۲۲٪",
    "Fast · 0": "سریع · ۰",
    "Balanced · 6": "متعادل · ۶",
    "Small file · 9": "حجم کمتر · ۹",
    "Low · 30": "پایین · ۳۰",
    "Medium · 60": "متوسط · ۶۰",
    "High · 85": "بالا · ۸۵",
    "Very high · 95": "خیلی بالا · ۹۵",
    "Maximum · 100": "حداکثر · ۱۰۰",
    "Local network  (private, same Wi-Fi)": "شبکه محلی (خصوصی، وای‌فای مشترک)",
    "Online upload  (public link)": "بارگذاری آنلاین (پیوند عمومی)",
    "Live preview": "پیش‌نمایش زنده",
    "Color presets": "ترکیب‌رنگ‌های آماده",
    "module color": "رنگ ماژول",
    "background color": "رنگ پس‌زمینه",
    "QR Scanner": "اسکنر کد QR",
    "← Back to generator": "← بازگشت به سازنده",
    "Copy result": "کپی نتیجه",
    "Use in QR generator": "استفاده در سازنده QR",
    "Device": "دستگاه",
    "Start camera": "شروع دوربین",
    "Stop camera": "توقف دوربین",
    "Camera preview": "پیش‌نمایش دوربین",
    "Camera stopped": "دوربین متوقف است",
    "Live camera": "دوربین زنده",
    "Images and documents": "تصاویر و اسناد",
    "Open image / PDF / Office file": "بازکردن تصویر / PDF / سند",
    "Page": "صفحه",
    "Scan selected area / whole page": "اسکن ناحیه انتخابی / کل صفحه",
    "PNG, JPG, BMP, GIF, WebP, TIFF, SVG, PDF and Office": "PNG، JPG، BMP، GIF، WebP، TIFF، SVG، PDF و اسناد آفیس",
    "Scanned QR content appears here": "محتوای اسکن‌شده QR اینجا نمایش داده می‌شود",
    "Loading document in background…": "در حال بارگذاری سند در پس‌زمینه…",
    "Scanning image in background…": "در حال اسکن تصویر در پس‌زمینه…",
    "Classic Black": "مشکی کلاسیک",
    "Ocean Blue": "آبی اقیانوسی",
    "Purple Dream": "رویای بنفش",
    "Rose": "رز",
    "Forest Green": "سبز جنگلی",
    "Midnight": "نیمه‌شب",
    "Sunset": "غروب",
    "Cyber Pink": "صورتی سایبری",
    "Golden": "طلایی",
    "Crimson": "زرشکی",
    "Text": "متن",
    "Type or paste anything. No character limit (English, فارسی, 中文, emoji…)": "هر متنی را وارد یا جای‌گذاری کنید؛ بدون محدودیت نویسه",
    "example.com  or  https://example.com": "example.com یا https://example.com",
    "name@example.com": "name@example.com",
    "My WiFi": "وای‌فای من",
    "Message text": "متن پیام",
    "e.g. 40.4093": "برای نمونه: 40.4093",
    "e.g. 49.8671": "برای نمونه: 49.8671",
    "Choose or replace a center logo": "انتخاب یا جایگزینی لوگوی مرکزی",
    "SVG files (*.svg)": "فایل‌های SVG (*.svg)",
    "Invalid content": "محتوای نامعتبر",
    "Too much data for a single QR code": "حجم داده برای یک کد QR بیش از حد مجاز است",
    "No QR code to export": "کدی برای خروجی گرفتن وجود ندارد",
    "Save QR code": "ذخیرهٔ کد QR",
    "Export complete": "خروجی با موفقیت آماده شد",
    "Select output folder": "انتخاب پوشهٔ خروجی",
    "Supported files": "فایل‌های پشتیبانی‌شده",
    "URL": "نشانی اینترنتی",
    "Subject": "موضوع",
    "Message": "پیام",
    "Optional": "اختیاری",
    "Phone number": "شماره تلفن",
    "Network name (SSID)": "نام شبکه (SSID)",
    "Password": "گذرواژه",
    "Security": "امنیت",
    "Full name": "نام کامل",
    "Organization": "سازمان",
    "Website": "وب‌سایت",
    "Latitude": "عرض جغرافیایی",
    "Longitude": "طول جغرافیایی",
    "Language": "زبان",
    "History": "تاریخچه",
    "No generated QR codes have been saved yet.": "هنوز هیچ کد QR ساخته‌شده‌ای ذخیره نشده است.",
    "Recent QR history": "تاریخچهٔ اخیر QR",
    "Choose an item:": "یک مورد را انتخاب کنید:",
    "Scanned content loaded into the QR editor": "محتوای اسکن‌شده در ویرایشگر QR قرار گرفت",
    "Custom logo rejected": "لوگوی سفارشی پذیرفته نشد",
    "Choose a center logo": "انتخاب لوگوی مرکزی",
    "Choose or replace a center logo": "انتخاب یا جایگزینی لوگوی مرکزی",
    "Export failed": "خروجی گرفتن ناموفق بود",
    "No file selected": "فایلی انتخاب نشده است",
    "Could not open file": "بازکردن فایل ممکن نشد",
    "Scan failed": "اسکن ناموفق بود",
    "No file": "فایلی وجود ندارد",
    "Open a file first.": "ابتدا یک فایل باز کنید.",
    "QR Scanner": "اسکنر کد QR",
    "← Back to generator": "← بازگشت به سازنده",
    "Copy result": "کپی نتیجه",
    "Use in QR generator": "استفاده در سازنده QR",
    "Scanned QR content appears here": "محتوای کد QR اسکن‌شده اینجا نمایش داده می‌شود",
    "Device": "دوربین",
    "Start camera": "شروع دوربین",
    "Stop camera": "توقف دوربین",
    "Camera preview": "پیش‌نمایش دوربین",
    "Camera stopped": "دوربین متوقف است",
    "Live camera": "دوربین زنده",
    "Images and documents": "تصاویر و اسناد",
    "Open image / PDF / Office file": "بازکردن تصویر / PDF / سند آفیس",
    "Page": "صفحه",
    "Scan selected area / whole page": "اسکن ناحیه انتخاب‌شده / کل صفحه",
    "PNG, JPG, BMP, GIF, WebP, TIFF, SVG, PDF and Office": "PNG، JPG، BMP، GIF، WebP، TIFF، SVG، PDF و اسناد آفیس",
    "Loading document in background…": "در حال بارگذاری سند در پس‌زمینه…",
    "Scanning image in background…": "در حال اسکن تصویر در پس‌زمینه…",
    "Refresh cameras": "بازخوانی دوربین‌ها",
    "Searching cameras…": "در حال جست‌وجوی دوربین‌ها…",
    "No cameras found": "دوربینی پیدا نشد",
    "Starting camera…": "در حال راه‌اندازی دوربین…",
    "Could not load document": "بارگذاری سند ممکن نشد",
    "Could not render selected page": "نمایش صفحهٔ انتخاب‌شده ممکن نشد",
    "No QR found. Try a tighter crop or another page.": "کدی پیدا نشد؛ محدودهٔ دقیق‌تری انتخاب کنید یا صفحهٔ دیگری را امتحان کنید.",
    "QR detected": "کد QR شناسایی شد",
    "Center logo": "لوگوی مرکزی",
    "Logo size": "اندازهٔ لوگو",
    "Export resolution": "وضوح خروجی",
    "PNG compression": "فشرده‌سازی PNG",
    "JPG quality": "کیفیت JPG",
    "Modules": "ماژول‌ها",
    "Background": "پس‌زمینه",
    "Export": "خروجی",
    "Ready": "آماده",
    "Waiting for input…": "در انتظار ورود محتوا…",
    "No file selected": "فایلی انتخاب نشده است",
    "Sharing method": "روش اشتراک‌گذاری",
    "Create link & QR": "ساخت پیوند و QR",
    "Image file": "فایل تصویر",
    "Video file": "فایل ویدئو",
    "Beautiful, fully customizable QR codes — text, links, images and video": "ساخت کد QR با قابلیت شخصی‌سازی کامل برای متن، پیوند، تصویر و ویدئو",
    "Modern QR Code Generator": "سازندهٔ مدرن کد QR",
    "Choose image…": "انتخاب تصویر…",
    "Choose video…": "انتخاب ویدئو…",
    "module color": "رنگ ماژول",
    "background color": "رنگ پس‌زمینه",
    "Language": "زبان",
    "Email address": "نشانی ایمیل",
    "Phone number": "شمارهٔ تلفن",
    "Password": "گذرواژه",
    "Network name (SSID)": "نام شبکه (SSID)",
    "Security": "نوع امنیت",
    "Full name": "نام و نام خانوادگی",
    "Organization": "سازمان",
    "Website": "وب‌سایت",
    "Latitude": "عرض جغرافیایی",
    "Longitude": "طول جغرافیایی",
    "Subject": "موضوع",
    "Message": "پیام",
    "Optional": "اختیاری",
    "Text": "متن",
    "URL": "نشانی اینترنتی",
    "History": "تاریخچه",
    "No generated QR codes have been saved yet.": "هنوز کد QR ساخته‌شده‌ای ذخیره نشده است.",
    "Recent QR history": "تاریخچهٔ اخیر کدهای QR",
    "Choose an item:": "یک مورد را انتخاب کنید:",
    "Scanned content loaded into the QR editor": "محتوای اسکن‌شده در ویرایشگر QR بارگذاری شد",
    "Export failed": "خروجی گرفتن ناموفق بود",
    "Could not open file": "بازکردن فایل ممکن نشد",
    "Invalid content": "محتوای نامعتبر",
    "Export complete": "خروجی با موفقیت آماده شد",
    "Select output folder": "انتخاب پوشهٔ خروجی",
    "Supported files": "فایل‌های پشتیبانی‌شده",
    "Local network  (private, same Wi-Fi)": "شبکهٔ محلی (خصوصی، وای‌فای مشترک)",
    "Online upload  (public link)": "بارگذاری اینترنتی (پیوند عمومی)",
    "Your PC serves the file directly. The phone must be on the same Wi-Fi and this app must stay open. If Windows asks about the firewall, allow Private networks.": "رایانهٔ شما فایل را مستقیماً ارائه می‌کند. تلفن باید به همان وای‌فای متصل باشد و برنامه باز بماند. اگر ویندوز دربارهٔ دیوارهٔ آتش پرسید، دسترسی شبکهٔ خصوصی را مجاز کنید.",
    "Uploads the file to catbox.moe (third-party service, up to 200 MB). Anyone with the link can open it. Works from anywhere.": "فایل در سرویس catbox.moe بارگذاری می‌شود (سرویس شخص ثالث، حداکثر ۲۰۰ مگابایت). هرکس پیوند را داشته باشد می‌تواند آن را باز کند.",
    "Choose image": "انتخاب تصویر",
    "Choose video": "انتخاب ویدئو",
    "Cancel": "انصراف",
    "OK": "تأیید",
    "Custom logo rejected": "لوگوی سفارشی پذیرفته نشد",
    "Save QR code": "ذخیرهٔ کد QR",
    "History": "تاریخچه",
    "Recent QR history": "تاریخچهٔ کدهای QR",
    "Choose an item:": "یک مورد را انتخاب کنید:",
    "No generated QR codes have been saved yet.": "هنوز هیچ کد QR ساخته‌شده‌ای ذخیره نشده است.",
    "Saved QR codes": "کدهای QR ذخیره‌شده",
    "Select an item to load it into the editor.": "یک مورد را برای بارگذاری در ویرایشگر انتخاب کنید.",
    "Load selected": "بارگذاری مورد انتخاب‌شده",
    "Delete selected": "حذف مورد انتخاب‌شده",
    "Delete all": "حذف همه",
    "Close": "بستن",
    "No history items selected.": "هیچ موردی انتخاب نشده است.",
    "Delete selected history items?": "موارد انتخاب‌شده از تاریخچه حذف شوند؟",
    "Delete all history items? This cannot be undone.": "همهٔ موارد تاریخچه حذف شوند؟ این کار برگشت‌پذیر نیست.",
    "This uploads the file to catbox.moe. Anyone who has the link will be able to open it.\\n\\nContinue?": "این فایل در catbox.moe بارگذاری می‌شود و هر کسی که پیوند را داشته باشد می‌تواند آن را باز کند.\\n\\nادامه می‌دهید؟",
    "Confirm deletion": "تأیید حذف",
    "History cleared.": "تاریخچه پاک شد.",
    "History item deleted.": "مورد از تاریخچه حذف شد.",
    "Nothing to copy": "چیزی برای کپی وجود ندارد",
    "Enter some content first.": "ابتدا مقداری محتوا وارد کنید.",
    "Nothing to export": "چیزی برای خروجی گرفتن وجود ندارد.",
    "Export failed": "خروجی گرفتن ناموفق بود",
    "Sharing failed": "اشتراک‌گذاری ناموفق بود",
    "Upload failed": "بارگذاری ناموفق بود",
    "Upload file?": "بارگذاری فایل؟",
    "This uploads the file to catbox.moe. Anyone who has the link will be able to open it.\\n\\nContinue?": "این کار فایل را در catbox.moe بارگذاری می‌کند. هرکسی که پیوند را داشته باشد می‌تواند آن را باز کند.\\n\\nادامه می‌دهید؟",
    "File too large": "حجم فایل بیش از حد مجاز است",
    "Save QR code": "ذخیرهٔ کد QR",
    "SVG files (*.svg)": "فایل‌های SVG (*.svg)",
    "All files (*)": "همهٔ فایل‌ها (*)",
    "Nothing to copy": "چیزی برای کپی وجود ندارد",
    "Enter some content first.": "ابتدا مقداری محتوا وارد کنید.",
    "Nothing to export": "چیزی برای خروجی گرفتن وجود ندارد",
    "Export failed": "خروجی گرفتن ناموفق بود",
    "An unexpected error occurred.": "خطای پیش‌بینی‌نشده‌ای رخ داد.",
    "OK": "تأیید",
    "Yes": "بله",
    "No": "خیر",
    "Cancel": "انصراف",
    "Export as": "خروجی با قالب",
    "Export as PNG": "خروجی با قالب PNG",
    "Export as JPG": "خروجی با قالب JPG",
    "Export as SVG": "خروجی با قالب SVG",
    "Export as PDF": "خروجی با قالب PDF",
    "Building PDF…": "در حال ساخت PDF…",
    "Exporting files…": "در حال خروجی گرفتن از فایل‌ها…",
    "Export canceled": "عملیات خروجی لغو شد",
    "Choose a folder for files": "انتخاب پوشه برای فایل‌ها",
    "Sharing failed": "اشتراک‌گذاری ناموفق بود",
    "No network": "شبکه پیدا نشد",
    "No local network address was found, so other devices won't be able to open this link.": "نشانی شبکهٔ محلی پیدا نشد؛ بنابراین دستگاه‌های دیگر نمی‌توانند این پیوند را باز کنند.",
    "File too large": "حجم فایل بیش از حد مجاز است",
    "The online host accepts files up to 200 MB.": "سرویس میزبان فایل‌هایی تا حداکثر ۲۰۰ مگابایت می‌پذیرد.",
    "Upload file?": "بارگذاری فایل؟",
    "Upload failed": "بارگذاری ناموفق بود",
    "Look in": "مکان",
    "File name": "نام فایل",
    "File type": "نوع فایل",
    "Open": "بازکردن",
    "Save": "ذخیره",
    "Choose a folder": "انتخاب پوشه",
    "Choose image": "انتخاب تصویر",
    "Choose video": "انتخاب ویدئو",
    "Your QR code will appear here": "کد QR شما اینجا نمایش داده می‌شود",
    "QR image copied to clipboard": "تصویر QR در کلیپ‌بورد کپی شد",
    "Exported to": "خروجی ذخیره شد در",
    "PDF export canceled; partial file saved to": "خروجی PDF لغو شد؛ فایل ناقص ذخیره شد در",
    "Exported files": "فایل‌ها خروجی گرفته شدند",
    "characters": "نویسه",
    "modules": "ماژول",
    "Version": "نسخه",
    "high error correction": "تصحیح خطای بالا",
    "low contrast — may not scan": "کنتراست پایین است؛ ممکن است اسکن نشود",
    "inverted colors — some scanners can't read these": "رنگ‌ها معکوس هستند؛ بعضی اسکنرها ممکن است آن را نخوانند",
    "Scanned content loaded into the QR editor": "محتوای اسکن‌شده در ویرایشگر QR بارگذاری شد",
    "Delete selected history items?": "موارد انتخاب‌شده از تاریخچه حذف شوند؟",
    "Delete all history items? This cannot be undone.": "همهٔ موارد تاریخچه حذف شوند؟ این کار برگشت‌پذیر نیست.",
}



def localized_file_dialog(parent, language, title, directory="", file_filter="",
                          mode="open"):
    tr = lambda value: PERSIAN_UI.get(value, value) if language == "fa" else value
    dialog = QFileDialog(parent, tr(title), directory, file_filter)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dialog.setLabelText(QFileDialog.DialogLabel.LookIn, tr("Look in"))
    dialog.setLabelText(QFileDialog.DialogLabel.FileName, tr("File name"))
    dialog.setLabelText(QFileDialog.DialogLabel.FileType, tr("File type"))
    dialog.setLabelText(QFileDialog.DialogLabel.Accept,
                        tr("Save") if mode == "save" else tr("Open"))
    dialog.setLabelText(QFileDialog.DialogLabel.Reject, tr("Cancel"))
    if mode == "save":
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
    elif mode == "directory":
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
    else:
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selectedFiles():
        return dialog.selectedFiles()[0], dialog.selectedNameFilter()
    return "", ""

def show_ui_message(parent, language, icon, title, message, question=False):
    tr = lambda value: PERSIAN_UI.get(value, value) if language == "fa" else value
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(tr(title))
    box.setText(tr(message))
    if question:
        yes = box.addButton(tr("Yes"), QMessageBox.ButtonRole.YesRole)
        box.addButton(tr("No"), QMessageBox.ButtonRole.NoRole)
        box.exec()
        return box.clickedButton() is yes
    box.addButton(tr("OK"), QMessageBox.ButtonRole.AcceptRole)
    box.exec()
    return True


COLOR_PRESETS = [
    ("Classic Black", "#000000", "#ffffff"),
    ("Ocean Blue",    "#0ea5e9", "#ffffff"),
    ("Purple Dream",  "#7c3aed", "#ffffff"),
    ("Rose",          "#f43f5e", "#fff1f2"),
    ("Forest Green",  "#059669", "#ffffff"),
    ("Midnight",      "#1e293b", "#f1f5f9"),
    ("Sunset",        "#ea580c", "#fffbeb"),
    ("Cyber Pink",    "#ec4899", "#0f172a"),
    ("Golden",        "#eab308", "#1c1917"),
    ("Crimson",       "#dc2626", "#fef2f2"),
]

QR_TYPES = {
    "Text (unlimited)": "text",
    "URL": "url",
    "Email": "email",
    "Phone": "phone",
    "SMS": "sms",
    "WiFi": "wifi",
    "vCard (Contact)": "vcard",
    "Location (Geo)": "geo",
    "Image  →  QR": "image",
    "Video  →  QR": "video",
}

class CustomModuleDrawer(StyledPilQRModuleDrawer):
    def initialize(self, img):
        super().initialize(img)
        self._draw = ImageDraw.Draw(self.img._img)


class DiamondModuleDrawer(CustomModuleDrawer):
    def drawrect(self, box, is_active):
        if is_active:
            (x0, y0), (x1, y1) = box
            self._draw.polygon(
                [(x0 + (x1-x0)/2, y0), (x1, y0 + (y1-y0)/2),
                 (x0 + (x1-x0)/2, y1), (x0, y0 + (y1-y0)/2)],
                fill=self.img.paint_color)

class SoftDotModuleDrawer(CustomModuleDrawer):
    def drawrect(self, box, is_active):
        if is_active:
            (x0, y0), (x1, y1) = box
            inset = (x1-x0) * 0.12
            self._draw.ellipse(
                (x0+inset, y0+inset, x1-inset, y1-inset),
                fill=self.img.paint_color)

class VerticalPillModuleDrawer(CustomModuleDrawer):
    def drawrect(self, box, is_active):
        if is_active:
            (x0, y0), (x1, y1) = box
            width = x1-x0
            self._draw.rounded_rectangle(
                (x0+width*0.2, y0, x1-width*0.2, y1),
                radius=int(width*0.3), fill=self.img.paint_color)

class CutCornerModuleDrawer(CustomModuleDrawer):
    def drawrect(self, box, is_active):
        if is_active:
            (x0, y0), (x1, y1) = box
            cut = (x1-x0)*0.16
            ImageDraw.Draw(self.img._img).polygon(
                [(x0+cut,y0),(x1-cut,y0),(x1,y0+cut),(x1,y1-cut),
                 (x1-cut,y1),(x0+cut,y1),(x0,y1-cut),(x0,y0+cut)],
                fill=self.img.paint_color)

MODULE_STYLES = {
    "Square": SquareModuleDrawer,
    "Gapped Square": GappedSquareModuleDrawer,
    "Circle": CircleModuleDrawer,
    "Rounded": RoundedModuleDrawer,
    "Vertical Bars": VerticalBarsDrawer,
    "Horizontal Bars": HorizontalBarsDrawer,
    "Diamond": DiamondModuleDrawer,
    "Soft Dot": SoftDotModuleDrawer,
    "Vertical Pill": VerticalPillModuleDrawer,
    "Cut Corner": CutCornerModuleDrawer,
}

ERROR_LEVELS = {
    "Low (7%)": ERROR_CORRECT_L,
    "Medium (15%)": ERROR_CORRECT_M,
    "Quartile (25%)": ERROR_CORRECT_Q,
    "High (30%)": ERROR_CORRECT_H,
}
EC_NAMES = {v: k for k, v in ERROR_LEVELS.items()}

# (key, label, placeholder-or-options, kind)
FIELD_SPECS = {
    "text": [("text", "Text",
              "Type or paste anything. No character limit "
              "(English, فارسی, 中文, emoji…)", "multi")],
    "url": [("url", "URL", "example.com  or  https://example.com", "line")],
    "email": [
        ("email", "Email", "name@example.com", "line"),
        ("subject", "Subject", "Optional", "line"),
        ("body", "Message", "Optional", "multi_s"),
    ],
    "phone": [("phone", "Phone number", "+1 555 123 4567", "line")],
    "sms": [
        ("phone", "Phone number", "+1 555 123 4567", "line"),
        ("body", "Message", "Message text", "multi_s"),
    ],
    "wifi": [
        ("ssid", "Network name (SSID)", "My WiFi", "line"),
        ("password", "Password", "Password", "line"),
        ("encryption", "Security",
         ["WPA / WPA2 / WPA3", "WEP", "No password"], "combo"),
    ],
    "vcard": [
        ("name", "Full name", "Full name", "line"),
        ("phone", "Phone", "Phone number", "line"),
        ("email", "Email", "Email address", "line"),
        ("org", "Organization", "Optional", "line"),
        ("site", "Website", "Optional", "line"),
    ],
    "geo": [
        ("lat", "Latitude", "e.g. 40.4093", "line"),
        ("lon", "Longitude", "e.g. 49.8671", "line"),
    ],
}


# ============================================================
# Small helpers
# ============================================================
def hex_to_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def luminance(h: str) -> float:
    def f(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(h)
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def app_font(pt=10.0, weight=QFont.Weight.Normal) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSizeF(pt)
    f.setWeight(weight)
    return f


def validate_custom_svg(svg: str) -> str:
    """Validate an SVG logo using adaptive memory and structural complexity budgets."""
    if not isinstance(svg, str):
        raise ValueError("The SVG must be text encoded as UTF-8.")
    try:
        data = svg.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("The SVG contains invalid Unicode text.") from exc
    source = validate_svg_bytes(data, require_viewbox=True)
    renderer = QSvgRenderer(QByteArray(data))
    if not renderer.isValid():
        raise ValueError("The selected SVG is invalid or unsupported.")
    return source

# ============================================================
# QR rendering (runs in a worker thread)
# ============================================================



# Original SVG artwork supplied for the center-logo options.
CENTER_LOGO_SVGS = {
    'Eitaa': '<svg height="2500" viewBox="5.312 -.192 501.099 512.323" width="2500" xmlns="http://www.w3.org/2000/svg"><path d="m127.317 510.763a141.312 141.312 0 0 1 -49.749-17.707c-34.56-19.819-60.352-55.317-68.629-94.421-3.221-15.296-3.627-34.624-3.2-153.749.405-128.193.106-121.579 6.208-142.699 3.029-10.517 11.456-28.587 17.557-37.696 22.507-33.494 55.616-54.998 96.64-62.784 8.192-1.557 20.053-1.707 129.195-1.707 133.355 0 128.96-.192 150.741 6.699a145.216 145.216 0 0 1 92.032 89.259c7.04 19.989 7.381 23.189 7.872 75.84l.427 47.573-8.341 5.717c-11.904 8.128-27.52 22.613-49.408 45.867-25.216 26.795-50.688 51.627-63.616 62.016-27.925 22.421-53.504 35.221-79.488 39.765-13.525 2.347-35.883 1.429-49.109-2.027-11.797-3.072-11.029-3.584-15.488 9.899a135.573 135.573 0 0 0 -6.784 32.981l-.661 8.683-3.115-.64c-25.92-5.141-51.605-27.413-61.525-53.333a76.437 76.437 0 0 1 -5.547-26.005l-.341-7.253-6.592-6.059c-13.739-12.587-22.677-27.989-25.493-43.968-4.523-25.451 7.253-54.229 32.811-80.128 26.965-27.371 66.709-48.853 105.664-57.173 14.037-2.987 38.784-3.776 51.264-1.6 24.277 4.224 44.096 16.491 56.427 34.965 3.883 5.781 4.16 6.613 3.776 11.84a17.323 17.323 0 0 1 -3.904 10.517c-9.92 13.888-39.424 28.757-71.168 35.84-56 12.48-91.605-3.029-86.037-37.525.555-3.477.853-6.485.661-6.677-.683-.683-6.251 2.219-12.267 6.4-10.219 7.125-19.264 20.992-22.4 34.283-.768 3.328-1.067 8.661-.725 13.867.427 7.061 1.131 9.685 4.096 15.701 1.963 3.968 5.867 9.6 8.704 12.565l5.12 5.355-2.048 2.603a103.36 103.36 0 0 0 -14.443 25.963 77.547 77.547 0 0 0 -2.24 38.72c2.197 9.835 8.981 23.36 15.765 31.317 5.163 6.08 17.003 16.299 18.901 16.299.512 0 .939-1.024.939-2.261.021-4.907 3.925-20.757 6.955-28.309 9.024-22.571 28.821-41.813 60.16-58.453 5.227-2.773 20.309-10.027 33.536-16.149 29.013-13.44 44.864-21.653 53.568-27.84 25.088-17.771 40.597-44.053 45.653-77.333 1.835-12.16 1.835-34.859 0-47.083-7.851-52.011-46.827-87.381-102.784-93.227-62.4-6.549-141.824 41.664-190.763 115.776-23.808 36.053-39.893 76.053-46.656 116.117-2.624 15.531-3.605 44.373-1.984 58.667 4.117 36.352 17.536 65.664 40.597 88.661a139.328 139.328 0 0 0 39.893 28.011c50.517 24.107 106.453 24.64 155.627 1.515 21.248-10.005 42.112-25.515 64.491-48 21.76-21.867 36.48-40.107 76.629-95.104 22.187-30.357 39.765-50.517 48.469-55.573l3.2-1.835-.405 65.941c-.384 63.851-.469 66.283-2.624 75.968-12.8 57.131-54.187 98.901-110.827 111.829l-9.984 2.283-123.2.213c-100.992.171-124.8-.043-132.053-1.195z" fill="#e37600"/></svg>',
    'Instagram': '<svg xmlns="http://www.w3.org/2000/svg" width="2500" height="2500" viewBox="0 0 2499.899999999999 2500"><defs><radialGradient id="a" cx="332.14" cy="2511.81" r="3263.54" gradientUnits="userSpaceOnUse"><stop offset=".09" stop-color="#fa8f21"/><stop offset=".78" stop-color="#d82d7e"/></radialGradient><radialGradient id="b" cx="1516.14" cy="2623.81" r="2572.12" gradientUnits="userSpaceOnUse"><stop offset=".64" stop-color="#8c3aaa" stop-opacity="0"/><stop offset="1" stop-color="#8c3aaa"/></radialGradient></defs><path d="M833.4 1250c0-230.11 186.49-416.7 416.6-416.7s416.7 186.59 416.7 416.7-186.59 416.7-416.7 416.7-416.6-186.59-416.6-416.7m-225.26 0c0 354.5 287.36 641.86 641.86 641.86s641.86-287.36 641.86-641.86S1604.5 608.14 1250 608.14 608.14 895.5 608.14 1250m1159.13-667.31a150 150 0 1 0 150.06-149.94h-.06a150.07 150.07 0 0 0-150 149.94M745 2267.47c-121.87-5.55-188.11-25.85-232.13-43-58.36-22.72-100-49.78-143.78-93.5s-70.88-85.32-93.5-143.68c-17.16-44-37.46-110.26-43-232.13-6.06-131.76-7.27-171.34-7.27-505.15s1.31-373.28 7.27-505.15c5.55-121.87 26-188 43-232.13 22.72-58.36 49.78-100 93.5-143.78s85.32-70.88 143.78-93.5c44-17.16 110.26-37.46 232.13-43 131.76-6.06 171.34-7.27 505-7.27s373.28 1.31 505.15 7.27c121.87 5.55 188 26 232.13 43 58.36 22.62 100 49.78 143.78 93.5s70.78 85.42 93.5 143.78c17.16 44 37.46 110.26 43 232.13 6.06 131.87 7.27 171.34 7.27 505.15s-1.21 373.28-7.27 505.15c-5.55 121.87-25.95 188.11-43 232.13-22.72 58.36-49.78 100-93.5 143.68s-85.42 70.78-143.78 93.5c-44 17.16-110.26 37.46-232.13 43-131.76 6.06-171.34 7.27-505.15 7.27s-373.28-1.21-505-7.27M734.65 7.57c-133.07 6.06-224 27.16-303.41 58.06C349 97.54 279.38 140.35 209.81 209.81S97.54 349 65.63 431.24c-30.9 79.46-52 170.34-58.06 303.41C1.41 867.93 0 910.54 0 1250s1.41 382.07 7.57 515.35c6.06 133.08 27.16 223.95 58.06 303.41 31.91 82.19 74.62 152 144.18 221.43S349 2402.37 431.24 2434.37c79.56 30.9 170.34 52 303.41 58.06C868 2498.49 910.54 2500 1250 2500s382.07-1.41 515.35-7.57c133.08-6.06 223.95-27.16 303.41-58.06 82.19-32 151.86-74.72 221.43-144.18s112.18-139.24 144.18-221.43c30.9-79.46 52.1-170.34 58.06-303.41 6.06-133.38 7.47-175.89 7.47-515.35s-1.41-382.07-7.47-515.35c-6.06-133.08-27.16-224-58.06-303.41-32-82.19-74.72-151.86-144.18-221.43S2150.95 97.54 2068.86 65.63c-79.56-30.9-170.44-52.1-303.41-58.06C1632.17 1.51 1589.56 0 1250.1 0S868 1.41 734.65 7.57" fill="url(#a)"/><path d="M833.4 1250c0-230.11 186.49-416.7 416.6-416.7s416.7 186.59 416.7 416.7-186.59 416.7-416.7 416.7-416.6-186.59-416.6-416.7m-225.26 0c0 354.5 287.36 641.86 641.86 641.86s641.86-287.36 641.86-641.86S1604.5 608.14 1250 608.14 608.14 895.5 608.14 1250m1159.13-667.31a150 150 0 1 0 150.06-149.94h-.06a150.07 150.07 0 0 0-150 149.94M745 2267.47c-121.87-5.55-188.11-25.85-232.13-43-58.36-22.72-100-49.78-143.78-93.5s-70.88-85.32-93.5-143.68c-17.16-44-37.46-110.26-43-232.13-6.06-131.76-7.27-171.34-7.27-505.15s1.31-373.28 7.27-505.15c5.55-121.87 26-188 43-232.13 22.72-58.36 49.78-100 93.5-143.78s85.32-70.88 143.78-93.5c44-17.16 110.26-37.46 232.13-43 131.76-6.06 171.34-7.27 505-7.27s373.28 1.31 505.15 7.27c121.87 5.55 188 26 232.13 43 58.36 22.62 100 49.78 143.78 93.5s70.78 85.42 93.5 143.78c17.16 44 37.46 110.26 43 232.13 6.06 131.87 7.27 171.34 7.27 505.15s-1.21 373.28-7.27 505.15c-5.55 121.87-25.95 188.11-43 232.13-22.72 58.36-49.78 100-93.5 143.68s-85.42 70.78-143.78 93.5c-44 17.16-110.26 37.46-232.13 43-131.76 6.06-171.34 7.27-505.15 7.27s-373.28-1.21-505-7.27M734.65 7.57c-133.07 6.06-224 27.16-303.41 58.06C349 97.54 279.38 140.35 209.81 209.81S97.54 349 65.63 431.24c-30.9 79.46-52 170.34-58.06 303.41C1.41 867.93 0 910.54 0 1250s1.41 382.07 7.57 515.35c6.06 133.08 27.16 223.95 58.06 303.41 31.91 82.19 74.62 152 144.18 221.43S349 2402.37 431.24 2434.37c79.56 30.9 170.34 52 303.41 58.06C868 2498.49 910.54 2500 1250 2500s382.07-1.41 515.35-7.57c133.08-6.06 223.95-27.16 303.41-58.06 82.19-32 151.86-74.72 221.43-144.18s112.18-139.24 144.18-221.43c30.9-79.46 52.1-170.34 58.06-303.41 6.06-133.38 7.47-175.89 7.47-515.35s-1.41-382.07-7.47-515.35c-6.06-133.08-27.16-224-58.06-303.41-32-82.19-74.72-151.86-144.18-221.43S2150.95 97.54 2068.86 65.63c-79.56-30.9-170.44-52.1-303.41-58.06C1632.17 1.51 1589.56 0 1250.1 0S868 1.41 734.65 7.57" fill="url(#b)"/></svg>',
    'WhatsApp': '<svg viewBox="-0.003 -293.41895027729095 1172.923 1474.5159502772908" xmlns="http://www.w3.org/2000/svg" fill-rule="evenodd" clip-rule="evenodd" stroke-linejoin="round" stroke-miterlimit="2" width="1659" height="2500"><path d="M308.678 1021.49l19.153 9.576a499.739 499.739 0 0 0 258.244 70.227c279.729-.638 509.563-231.016 509.563-510.744 0-135.187-53.692-265.012-149.169-360.713-95.35-96.69-225.62-151.18-361.383-151.18-278.451 0-507.552 229.133-507.552 507.552 0 2.203 0 4.373.032 6.576a523.81 523.81 0 0 0 76.612 268.14l12.768 19.153-51.074 188.337 192.806-46.925z" fill="#00E676" fill-rule="nonzero"/><path d="M1003.29 172.378C894.597 61.482 745.49-.732 590.225 0h-.99C269.479.001 6.35 263.131 6.35 582.888c0 1.5.032 2.969.032 4.47a616.759 616.759 0 0 0 76.612 290.485L-.003 1181.097l309.32-79.804a569.202 569.202 0 0 0 278.993 70.228c320.939-1.756 584.036-266.385 583.844-587.356.766-154.213-60.044-302.52-168.864-411.787m-413.065 900.186a473.935 473.935 0 0 1-245.476-67.035l-19.153-9.577-184.187 47.883 47.882-181.953-12.768-19.153a484.242 484.242 0 0 1-72.558-254.957c0-265.65 218.599-484.25 484.25-484.25 265.65 0 484.248 218.6 484.248 484.25 0 167.269-86.666 323.11-228.781 411.372a464.838 464.838 0 0 1-251.86 73.42m280.59-354.329l-35.114-15.96s-51.075-22.346-82.996-38.306c-3.192 0-6.384-3.192-9.577-3.192a46.308 46.308 0 0 0-22.345 6.384c-6.799 3.99-3.192 3.192-47.882 54.266-3.032 5.97-9.257 9.705-15.96 9.577h-3.193a24.328 24.328 0 0 1-12.768-6.384l-15.961-6.385a309.91 309.91 0 0 1-92.573-60.65c-6.384-6.385-15.96-12.77-22.345-19.154a357.13 357.13 0 0 1-60.65-76.611l-3.193-6.384a46.475 46.475 0 0 1-6.384-12.769 23.915 23.915 0 0 1 3.192-15.96c2.905-4.789 12.769-15.962 22.345-25.538 9.577-9.576 9.577-15.96 15.961-22.345a39.33 39.33 0 0 0 6.384-31.922 1246.398 1246.398 0 0 0-51.074-121.301 37.099 37.099 0 0 0-22.345-15.961H380.82c-6.384 0-12.768 3.192-19.153 3.192l-3.192 3.192c-6.384 3.192-12.768 9.577-19.153 12.769-6.384 3.192-9.576 12.769-15.96 19.153a162.752 162.752 0 0 0-35.114 98.956 189.029 189.029 0 0 0 15.96 73.42l3.193 9.576a532.111 532.111 0 0 0 118.11 162.8l12.768 12.769a193.037 193.037 0 0 1 25.537 25.537c66.141 57.554 144.7 99.052 229.516 121.302 9.576 3.192 22.345 3.192 31.921 6.384h31.922a118.126 118.126 0 0 0 47.882-12.769c7.82-3.543 15.29-7.82 22.345-12.768l6.384-6.385c6.385-6.384 12.769-9.576 19.153-15.96a84.393 84.393 0 0 0 15.961-19.153c6.129-14.301 10.438-29.304 12.769-44.69V724.62a40.107 40.107 0 0 0-9.577-6.385" fill="#fff" fill-rule="nonzero"/></svg>',
    'Telegram': '<svg fill="none" height="2500" width="2500" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 500"><path d="M250 500c138.071 0 250-111.929 250-250S388.071 0 250 0 0 111.929 0 250s111.929 250 250 250z" fill="#34aadf"/><path d="M104.047 247.832s125-51.3 168.352-69.364c16.619-7.225 72.977-30.347 72.977-30.347s26.012-10.115 23.844 14.451c-.723 10.116-6.503 45.52-12.283 83.815-8.671 54.191-18.064 113.439-18.064 113.439s-1.445 16.619-13.728 19.509-32.515-10.115-36.127-13.006c-2.891-2.167-54.191-34.682-72.977-50.578-5.058-4.335-10.838-13.005.722-23.121 26.012-23.844 57.081-53.468 75.867-72.254 8.671-8.671 17.341-28.902-18.786-4.336-51.3 35.405-101.878 68.642-101.878 68.642s-11.561 7.225-33.237.722c-21.677-6.502-46.966-15.173-46.966-15.173s-17.34-10.838 12.284-22.399z" fill="#fff"/></svg>',
}

def recolor_center_logo_svg(logo, color):
    """Keep the supplied SVG paths intact while matching their main color to the QR."""
    source = CENTER_LOGO_SVGS.get(logo)
    if not source:
        return ""

    def recolor_attr(match):
        value = match.group(2).strip().lower()
        if value in ("#fff", "#ffffff", "white", "none", "transparent"):
            return match.group(0)
        return f'{match.group(1)}"{color}"'

    source = re.sub(r'(\bfill\s*=\s*)"([^"]+)"', recolor_attr, source, flags=re.I)
    source = re.sub(
        r'(stop-color\s*=\s*)"#[0-9a-fA-F]{3,8}"',
        lambda m: f'{m.group(1)}"{color}"', source,
        flags=re.I,
    )
    source = re.sub(
        r'(\bstroke\s*=\s*)"(?!none|white|#fff(?:fff)?")[^"]+"',
        lambda m: f'{m.group(1)}"{color}"', source,
        flags=re.I,
    )
    return source


def apply_center_logo(img, logo, scale=0.18, fg="#000000"):
    """Place the original SVG mark on a softly rounded, QR-colored center tile."""
    if not logo or logo == "None" or logo not in CENTER_LOGO_SVGS:
        return img

    side = max(48, int(min(img.size) * max(0.12, min(float(scale), 0.24))))
    pad = max(8, int(side * 0.17))
    tile_side = side + pad * 2
    radius = max(12, int(tile_side * 0.25))

    layer = Image.new("RGBA", (tile_side, tile_side), (255, 255, 255, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle(
        (0, 0, tile_side - 1, tile_side - 1),
        radius=radius,
        fill=(255, 255, 255, 255),
        outline=(*hex_to_rgb(fg), 58),
        width=max(1, side // 100),
    )

    svg_source = recolor_center_logo_svg(logo, fg)
    renderer = QSvgRenderer(QByteArray(svg_source.encode("utf-8")))
    svg_image = QImage(side, side, QImage.Format.Format_ARGB32)
    svg_image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(svg_image)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()

    rgba = svg_image.convertToFormat(QImage.Format.Format_RGBA8888)
    bits = rgba.bits()
    bits.setsize(rgba.sizeInBytes())
    logo_image = Image.frombytes("RGBA", (side, side), bytes(bits), "raw", "RGBA")
    layer.alpha_composite(logo_image, (pad, pad))

    base = img.convert("RGBA")
    base.alpha_composite(layer, ((base.width - tile_side) // 2,
                                 (base.height - tile_side) // 2))
    return base.convert("RGB")


def render_qr(payload, ec_level, style, fg, bg, target_px=PREVIEW_PX, logo=None, logo_scale=0.18):
    """Return (PIL RGB image, info dict)."""
    qr = qrcode.QRCode(version=None, error_correction=ec_level,
                       box_size=10, border=QUIET_ZONE)
    qr.add_data(payload)
    qr.make(fit=True)
    n = qr.modules_count + 2 * QUIET_ZONE
    box = max(4, round(target_px / n))

    if style == "Square":
        # Fast path: pure PIL, no per-module drawing.
        matrix = qr.get_matrix()
        mask = Image.frombytes(
            "L", (n, n),
            bytes(255 if c else 0 for row in matrix for c in row))
        mask = mask.resize((n * box, n * box), Image.Resampling.NEAREST)
        img = Image.new("RGB", mask.size, hex_to_rgb(bg))
        img.paste(hex_to_rgb(fg), mask=mask)
    else:
        qr.box_size = box
        styled = qr.make_image(
            image_factory=StyledPilImage,
            module_drawer=MODULE_STYLES[style](),
            color_mask=SolidFillColorMask(
                back_color=hex_to_rgb(bg), front_color=hex_to_rgb(fg)),
        )
        img = styled.get_image() if hasattr(styled, "get_image") else styled
        img = img.convert("RGB")

    if logo and logo != "None":
        img = apply_center_logo(img, logo, logo_scale, fg)
    return img, {"version": qr.version, "modules": qr.modules_count}


def pil_to_qimage(img) -> QImage:
    img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, img.width * 4,
                  QImage.Format.Format_RGBA8888)
    return qimg.copy()   # detach from the python buffer (avoids dangling data)



def svg_center_logo(logo, n, scale, fg="#000000"):
    if not logo or logo == "None" or logo not in CENTER_LOGO_SVGS:
        return ""

    source = recolor_center_logo_svg(logo, fg)
    view_box_match = re.search(r'\bviewBox="([^"]+)"', source)
    body_match = re.search(r'<svg\b[^>]*>(.*)</svg>\s*$', source.strip(), flags=re.S)
    if not view_box_match or not body_match:
        return ""

    view_box = view_box_match.group(1)
    body = body_match.group(1)
    size = n * max(0.12, min(float(scale), 0.24))
    x = (n - size) / 2
    y = (n - size) / 2
    pad = size * 0.17
    tile = (
        f'<rect x="{x-pad:g}" y="{y-pad:g}" '
        f'width="{size+2*pad:g}" height="{size+2*pad:g}" '
        f'rx="{(size+2*pad)*.25:g}" fill="#ffffff" '
        f'stroke="{fg}" stroke-opacity=".23" stroke-width="{n*.001:g}"/>'
    )
    return (
        tile
        + f'<svg x="{x:g}" y="{y:g}" width="{size:g}" height="{size:g}" '
          f'viewBox="{view_box}" preserveAspectRatio="xMidYMid meet">'
        + body + '</svg>'
    )


def build_svg(payload, ec_level, style, fg, bg, logo=None, logo_scale=0.18) -> str:
    """Vector export that honours colors and (approximately) module shape."""
    qr = qrcode.QRCode(error_correction=ec_level, border=QUIET_ZONE)
    qr.add_data(payload)
    qr.make(fit=True)
    m = qr.get_matrix()
    n = len(m)
    g = lambda v: f"{v:g}"
    d = []

    if style in ("Square",):
        for y, row in enumerate(m):
            x = 0
            while x < n:
                if row[x]:
                    s = x
                    while x < n and row[x]:
                        x += 1
                    d.append(f"M{s} {y}h{x - s}v1h-{x - s}z")
                else:
                    x += 1
    elif style == "Vertical Bars":
        for x in range(n):
            y = 0
            while y < n:
                if m[y][x]:
                    s = y
                    while y < n and m[y][x]:
                        y += 1
                    d.append(f"M{x + .1:g} {s}h.8v{y - s}h-.8z")
                else:
                    y += 1
    elif style == "Horizontal Bars":
        for y, row in enumerate(m):
            x = 0
            while x < n:
                if row[x]:
                    s = x
                    while x < n and row[x]:
                        x += 1
                    d.append(f"M{s} {y + .1:g}h{x - s}v.8h-{x - s}z")
                else:
                    x += 1
    else:
        for y, row in enumerate(m):
            for x, on in enumerate(row):
                if not on:
                    continue
                if style == "Circle":
                    d.append(f"M{x} {y + .5:g}a.5 .5 0 1 0 1 0a.5 .5 0 1 0 -1 0z")
                elif style == "Gapped Square":
                    d.append(f"M{x + .05:g} {y + .05:g}h.9v.9h-.9z")
                elif style == "Diamond":
                    d.append(f"M{x + .5:g} {y}l.5 .5l-.5 .5l-.5 -.5z")
                elif style == "Soft Dot":
                    d.append(f"M{x + .5:g} {y + .1:g}a.4 .4 0 1 0 0 .8a.4 .4 0 1 0 0 -.8z")
                elif style == "Vertical Pill":
                    d.append(f"M{x + .2:g} {y}h.6a.3 .3 0 0 1 .3 .3v.4a.3 .3 0 0 1 -.3 .3h-.6a.3 .3 0 0 1 -.3 -.3v-.4a.3 .3 0 0 1 .3 -.3z")
                elif style == "Cut Corner":
                    d.append(f"M{x + .16:g} {y}h.68l.16 .16v.68l-.16 .16h-.68l-.16 -.16v-.68z")
                else:  # Rounded
                    r = .3
                    a = 1 - 2 * r
                    d.append(
                        f"M{g(x + r)} {y}h{g(a)}a{r} {r} 0 0 1 {r} {r}"
                        f"v{g(a)}a{r} {r} 0 0 1 -{r} {r}h-{g(a)}"
                        f"a{r} {r} 0 0 1 -{r} -{r}v-{g(a)}a{r} {r} 0 0 1 {r} -{r}z")

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
        f'width="{n * 10}" height="{n * 10}">'
        f'<rect width="{n}" height="{n}" fill="{bg}"/>'
        f'<path fill="{fg}" d="{"".join(d)}"/>'
        f'{svg_center_logo(logo, n, logo_scale, fg)}</svg>'
    )


def plan_text(text: str, ec_level):
    """
    Decide how to encode a (possibly huge) text.
    Returns (payload_list, ec_level_used, note).
    """
    raw = text.encode("utf-8")
    total = len(raw)
    if total > MAX_TEXT_BYTES:
        raise ValueError(f"Text exceeds the {MAX_TEXT_BYTES:,}-byte safety limit")
    if total <= EC_CAPACITY[ec_level]:
        return [text], ec_level, ""
    if total <= EC_CAPACITY[ERROR_CORRECT_L]:
        return [text], ERROR_CORRECT_L, "error correction lowered to fit the text"

    chunks, pos = [], 0
    while pos < total:
        cut = min(pos + CHUNK_BYTES, total)
        if cut < total:
            while cut > pos and (raw[cut] & 0xC0) == 0x80:   # don't split a UTF-8 char
                cut -= 1
        chunks.append(raw[pos:cut].decode("utf-8", "ignore"))
        pos = cut
    n = len(chunks)
    if n > MAX_QR_PAGES:
        raise ValueError(f"Text would require more than {MAX_QR_PAGES} QR pages")
    payloads = [f"[{i + 1}/{n}]\n{c}" for i, c in enumerate(chunks)]
    return payloads, ERROR_CORRECT_L, f"split into {n} QR codes"


def plan_text_with_logo(text: str):
    raw = text.encode("utf-8")
    if len(raw) > MAX_TEXT_BYTES:
        raise ValueError(f"Text exceeds the {MAX_TEXT_BYTES:,}-byte safety limit")
    if len(raw) <= EC_CAPACITY[ERROR_CORRECT_H]:
        return [text], ERROR_CORRECT_H, ""
    chunk_size = 1000
    chunks, pos = [], 0
    while pos < len(raw):
        cut = min(pos + chunk_size, len(raw))
        if cut < len(raw):
            while cut > pos and (raw[cut] & 0xC0) == 0x80:
                cut -= 1
        chunks.append(raw[pos:cut].decode("utf-8", "ignore"))
        pos = cut
    total = len(chunks)
    if total > MAX_QR_PAGES:
        raise ValueError(f"Text would require more than {MAX_QR_PAGES} QR pages")
    payloads = [f"[{i + 1}/{total}]\n{part}" for i, part in enumerate(chunks)]
    return payloads, ERROR_CORRECT_H, f"split into {total} QR codes to keep logo error correction high"


class RenderSignals(QObject):
    done = pyqtSignal(int, QImage, dict)
    failed = pyqtSignal(int, str)


class RenderTask(QRunnable):
    def __init__(self, job_id, signals, payload, ec, style, fg, bg, logo=None, logo_scale=0.18):
        super().__init__()
        self.job_id, self.signals = job_id, signals
        self.args = (payload, ec, style, fg, bg, PREVIEW_PX, logo, logo_scale)

    def run(self):
        try:
            img, info = render_qr(*self.args)
            self.signals.done.emit(self.job_id, pil_to_qimage(img), info)
        except DataOverflowError:
            self.signals.failed.emit(
                self.job_id, "Too much data for a single QR code")
        except Exception as e:                       # noqa: BLE001
            self.signals.failed.emit(self.job_id, str(e))


# ============================================================
# File sharing (image / video -> link)
# ============================================================
def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))      # no packet is actually sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class _ShareHandler(BaseHTTPRequestHandler):
    """Tiny file server with HTTP Range support (needed for video seeking)."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):        # silence console spam
        pass

    def do_HEAD(self):
        self._serve(False)

    def do_GET(self):
        self._serve(True)

    def _serve(self, send_body):
        key = unquote(urlsplit(self.path).path).lstrip("/")
        path = self.server.shares.get(key)
        if not path or not os.path.isfile(path):
            self.send_error(404)
            return
        size = os.path.getsize(path)
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            try:
                a, _, b = rng[6:].split(",")[0].strip().partition("-")
                if a == "":
                    start = max(size - int(b), 0)
                else:
                    start = int(a)
                    end = int(b) if b else size - 1
                end = min(end, size - 1)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            except ValueError:
                start, end, status = 0, size - 1, 200
        length = end - start + 1 if size else 0
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Disposition",
                "inline; filename*=UTF-8''" + quote(os.path.basename(path)))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if send_body and length:
                with open(path, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError,
                ConnectionAbortedError, OSError):
            self.close_connection = True


class LocalShareServer:
    def __init__(self):
        self._srv = None
        self._shares = {}

    def _ensure(self):
        if self._srv:
            return
        srv = ThreadingHTTPServer(("0.0.0.0", 0), _ShareHandler)
        srv.daemon_threads = True
        srv.shares = self._shares
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self._srv = srv

    def share(self, path: str) -> str:
        self._ensure()
        key = f"{secrets.token_urlsafe(9)}/{os.path.basename(path)}"
        self._shares[key] = path
        return f"http://{lan_ip()}:{self._srv.server_address[1]}/{quote(key)}"

    def stop(self):
        if self._srv:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception:                        # noqa: BLE001
                pass
            self._srv = None


def upload_to_catbox(path, progress_cb):
    """Anonymous upload to catbox.moe (third-party, public link)."""
    ext = os.path.splitext(path)[1].lower()
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    b = uuid.uuid4().hex
    head = (
        f'--{b}\r\nContent-Disposition: form-data; name="reqtype"\r\n\r\n'
        f'fileupload\r\n--{b}\r\n'
        f'Content-Disposition: form-data; name="fileToUpload"; '
        f'filename="file{ext}"\r\nContent-Type: {ctype}\r\n\r\n'
    ).encode()
    tail = f"\r\n--{b}--\r\n".encode()
    size = os.path.getsize(path)

    conn = http.client.HTTPSConnection("catbox.moe", timeout=90)
    try:
        conn.putrequest("POST", "/user/api.php")
        conn.putheader("Content-Type", f"multipart/form-data; boundary={b}")
        conn.putheader("Content-Length", str(len(head) + size + len(tail)))
        conn.putheader("User-Agent", "ClayQRStudio/1.0")
        conn.endheaders()
        conn.send(head)
        sent = 0
        with open(path, "rb") as f:
            while True:
                chunk = f.read(262144)
                if not chunk:
                    break
                conn.send(chunk)
                sent += len(chunk)
                progress_cb(int(sent * 100 / max(size, 1)))
        conn.send(tail)
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", "ignore").strip()
        if resp.status == 200 and body.startswith("http"):
            return body
        raise RuntimeError(body or f"HTTP {resp.status}")
    finally:
        conn.close()


class UploadWorker(QThread):
    progress = pyqtSignal(int)
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path

    def run(self):
        try:
            self.done.emit(upload_to_catbox(self.path, self.progress.emit))
        except Exception as e:                       # noqa: BLE001
            self.failed.emit(str(e))


# ============================================================
# Claymorphism drawing helpers
# ============================================================
def soft_shadow(p, rect, radius, color, layers=10, spread=10.0, alpha=8):
    """Cheap blurred shadow: stacked translucent rounded rects."""
    p.setPen(Qt.PenStyle.NoPen)
    c = QColor(color)
    c.setAlpha(alpha)
    p.setBrush(c)
    for i in range(layers, 0, -1):
        g = spread * i / layers
        p.drawRoundedRect(rect.adjusted(-g, -g, g, g), radius + g, radius + g)


def inner_edges(p, path, hi=200, lo=55):
    """Puffy clay look: light inner edge top-left, soft dark edge bottom-right."""
    p.save()
    p.setClipPath(path)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for wd, a in ((12, .22), (7, .4), (3.5, .85)):
        pen = QPen(QColor(90, 78, 170, int(lo * a)))
        pen.setWidthF(wd)
        p.setPen(pen)
        d = wd / 2 + .5
        p.drawPath(path.translated(-d, -d))
    for wd, a in ((12, .22), (7, .4), (3.5, .85)):
        pen = QPen(QColor(255, 255, 255, int(hi * a)))
        pen.setWidthF(wd)
        p.setPen(pen)
        d = wd / 2 + .5
        p.drawPath(path.translated(d, d))
    p.restore()


class ClayBackground(QWidget):
    """Pastel gradient with soft color blobs (cached per size)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cache = None
        self._key = None

    def _rebuild(self):
        dpr = self.devicePixelRatioF()
        w, h = max(1, self.width()), max(1, self.height())
        pm = QPixmap(int(w * dpr), int(h * dpr))
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0.0, QColor("#dfe6ff"))
        g.setColorAt(0.55, QColor("#efe4ff"))
        g.setColorAt(1.0, QColor("#ffe6ee"))
        p.fillRect(0, 0, w, h, g)
        big = max(w, h)
        for cx, cy, rad, col in (
            (.08, .10, .60, (176, 160, 255, 120)),
            (.95, .08, .45, (255, 170, 205, 110)),
            (.10, .95, .50, (150, 230, 218, 105)),
            (.92, .92, .50, (255, 214, 160, 95)),
        ):
            rg = QRadialGradient(w * cx, h * cy, big * rad)
            rg.setColorAt(0, QColor(*col))
            rg.setColorAt(1, QColor(col[0], col[1], col[2], 0))
            p.fillRect(0, 0, w, h, rg)
        p.end()
        self._cache = pm

    def paintEvent(self, _):
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != self._key:
            self._rebuild()
            self._key = key
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache)


class ClayPanel(QFrame):
    PAD = 14   # room reserved around the body for the shadows

    def __init__(self, parent=None, radius=30):
        super().__init__(parent)
        self._radius = radius
        self._cache = None
        self._key = None
        self.setFrameShape(QFrame.Shape.NoFrame)

    def content_margin(self, extra=14):
        return self.PAD + extra

    def _rebuild(self):
        dpr = self.devicePixelRatioF()
        w, h = self.width(), self.height()
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.PAD, self.PAD, w - 2 * self.PAD, h - 2 * self.PAD)
        if body.width() > 10 and body.height() > 10:
            r = self._radius
            soft_shadow(p, body.translated(4, 6), r, QColor(112, 100, 190),
                        14, 8, 5)
            soft_shadow(p, body.translated(-3, -3), r, QColor(255, 255, 255),
                        8, 6, 24)
            path = QPainterPath()
            path.addRoundedRect(body, r, r)
            g = QLinearGradient(body.topLeft(), body.bottomRight())
            g.setColorAt(0, QColor(C.PANEL_TOP))
            g.setColorAt(1, QColor(C.PANEL_BOT))
            p.fillPath(path, g)
            inner_edges(p, path)
        p.end()
        self._cache = pm

    def paintEvent(self, _):
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != self._key:
            self._rebuild()
            self._key = key
        QPainter(self).drawPixmap(0, 0, self._cache)


# ============================================================
# Widgets
# ============================================================
BUTTON_VARIANTS = {
    "neutral": ("#ffffff", "#e3e6fb", C.TEXT),
    "primary": ("#a394ff", "#6f5ff0", "#ffffff"),
    "pink":    ("#ffb0cf", "#ff7aa8", "#ffffff"),
    "mint":    ("#88e6d6", "#3cc4ae", "#ffffff"),
}


class ClayButton(QPushButton):
    def __init__(self, text="", variant="neutral", height=58, parent=None):
        super().__init__(text, parent)
        self.variant = variant
        self.setFixedHeight(height)
        self.setMinimumWidth(56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFont(app_font(10, QFont.Weight.DemiBold))

    def _body(self):
        b = QRectF(self.rect()).adjusted(8, 6, -10, -12)
        if self.isDown():
            b.translate(1.5, 2.5)
        return b

    def _paint_content(self, p, body, fg_color):
        p.setPen(QColor(fg_color))
        p.setFont(self.font())
        p.drawText(body, Qt.AlignmentFlag.AlignCenter, self.text())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c1, c2, fg = BUTTON_VARIANTS[self.variant]
        if not self.isEnabled():
            p.setOpacity(.5)
        body = self._body()
        r = min(22.0, body.height() / 2)
        down = self.isDown()

        if down:
            soft_shadow(p, body.translated(1, 2), r, QColor(112, 100, 190), 4, 4, 8)
        else:
            soft_shadow(p, body.translated(4, 6), r, QColor(112, 100, 190), 9, 8, 8)
            soft_shadow(p, body.translated(-2, -3), r, QColor(255, 255, 255), 5, 5, 34)

        path = QPainterPath()
        path.addRoundedRect(body, r, r)
        a, b = QColor(c1), QColor(c2)
        if self.underMouse() and self.isEnabled():
            a, b = a.lighter(106), b.lighter(104)
        g = QLinearGradient(body.topLeft(), body.bottomRight())
        g.setColorAt(0, a)
        g.setColorAt(1, b)
        p.fillPath(path, g)
        inner_edges(p, path, hi=190, lo=70 if self.variant != "neutral" else 45)
        self._paint_content(p, body, fg)


class SwatchButton(ClayButton):
    color_changed = pyqtSignal(str)

    def __init__(self, color="#000000", title="Color", parent=None):
        super().__init__("", "neutral", 54, parent)
        self._color = color
        self._title = title
        self.clicked.connect(self._pick)

    def _paint_content(self, p, body, fg):
        d = body.height() - 12
        circle = QRectF(body.x() + 10, body.center().y() - d / 2, d, d)
        p.setPen(QPen(QColor(120, 108, 200, 90), 1.5))
        p.setBrush(QColor(self._color))
        p.drawEllipse(circle)
        p.setPen(QColor(C.TEXT))
        p.setFont(app_font(9.5, QFont.Weight.DemiBold))
        text = QRectF(circle.right() + 8, body.y(),
                      body.right() - circle.right() - 12, body.height())
        p.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self._color.upper())

    def _pick(self):
        col = QColorDialog.getColor(QColor(self._color), self, f"Choose {self._title}")
        if col.isValid():
            self._color = col.name()
            self.update()
            self.color_changed.emit(self._color)

    def color(self):
        return self._color

    def set_color(self, c):
        self._color = c
        self.update()


class PresetButton(QPushButton):
    def __init__(self, name, fg, bg, parent=None):
        super().__init__(parent)
        self.fg, self.bg = fg, bg
        self.selected = False
        self.setToolTip(f"{name}\nModules {fg}   Background {bg}")
        self.setFixedSize(50, 52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_selected(self, v):
        if v != self.selected:
            self.selected = v
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(6, 5, -8, -10)
        if self.isDown():
            body.translate(1, 2)
        soft_shadow(p, body.translated(3, 4), 14, QColor(112, 100, 190), 6, 6, 9)
        path = QPainterPath()
        path.addRoundedRect(body, 14, 14)
        p.fillPath(path, QColor(self.bg))
        inner_edges(p, path, hi=120, lo=40)
        dot = QRectF(0, 0, body.width() * .42, body.height() * .42)
        dot.moveCenter(body.center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.fg))
        p.drawRoundedRect(dot, 4, 4)
        if self.selected or self.underMouse():
            pen = QPen(QColor(C.ACCENT), 2.6 if self.selected else 1.6)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(body.adjusted(-2, -2, 2, 2), 16, 16)


class SectionLabel(QLabel):
    def __init__(self, text="", parent=None):
        self.canonical_text = text
        super().__init__(text.upper(), parent)
        self.setProperty("_clay_section_label", True)
        f = app_font(8.5, QFont.Weight.Bold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        self.setFont(f)
        self.setStyleSheet(f"color: {C.TEXT2}; background: transparent;")


class ClayCombo(QComboBox):
    _canonical_role = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(46)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        try:   # rounded, shadow-free popup (no square corners on Windows)
            win = self.view().window()
            win.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            win.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
            win.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        except Exception:                            # noqa: BLE001
            pass

    def currentText(self):
        canonical = super().currentData(self._canonical_role)
        return str(canonical) if canonical is not None else super().currentText()

    def findText(self, text, flags=Qt.MatchFlag.MatchExactly):
        for index in range(self.count()):
            canonical = self.itemData(index, self._canonical_role)
            if canonical is not None and str(canonical) == str(text):
                return index
        return super().findText(text, flags)

    def setCurrentText(self, text):
        for index in range(self.count()):
            canonical = self.itemData(index, self._canonical_role)
            if (canonical is not None and str(canonical) == str(text)) or self.itemText(index) == text:
                self.setCurrentIndex(index)
                return
        super().setCurrentText(text)

    def wheelEvent(self, e):            # don't hijack scrolling of the panel
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y = self.width() - 24, self.height() / 2
        pen = QPen(QColor(C.ACCENT), 2.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(x - 5, y - 2.5), QPointF(x, y + 2.5),
                        QPointF(x + 5, y - 2.5)])


def make_line_edit(placeholder="", read_only=False):
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setMaxLength(2147483647)            # QLineEdit defaults to 32767 chars
    e.setMinimumHeight(46)
    e.setReadOnly(read_only)
    return e


def make_text_edit(placeholder="", min_h=120, max_h=260):
    e = QPlainTextEdit()                  # unlimited length
    e.setPlaceholderText(placeholder)
    e.setMinimumHeight(min_h)
    e.setMaximumHeight(max_h)
    e.setTabChangesFocus(True)
    return e


class QRCanvas(QWidget):
    """Draws the QR on a puffy clay plate, always square and centered."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pix = None
        self.setMinimumSize(150, 150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_pixmap(self, pm):
        self._pix = pm
        self.update()

    def clear(self):
        self._pix = None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(12, 10, -14, -16)
        side = max(40.0, min(area.width(), area.height()))
        plate = QRectF(0, 0, side, side)
        plate.moveCenter(area.center())
        r = side * .09
        soft_shadow(p, plate.translated(4, 7), r, QColor(112, 100, 190), 12, 10, 6)
        soft_shadow(p, plate.translated(-3, -3), r, QColor(255, 255, 255), 6, 6, 30)
        path = QPainterPath()
        path.addRoundedRect(plate, r, r)
        g = QLinearGradient(plate.topLeft(), plate.bottomRight())
        g.setColorAt(0, QColor("#ffffff"))
        g.setColorAt(1, QColor("#eceefc"))
        p.fillPath(path, g)
        inner_edges(p, path, hi=160, lo=40)

        if self._pix is None:
            p.setPen(QColor(C.TEXT2))
            p.setFont(app_font(10))
            p.drawText(plate.adjusted(16, 0, -16, 0),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       ("کد QR شما اینجا نمایش داده می‌شود" if getattr(self.window(), "_language", "en") == "fa" else "Your QR code will appear here"))
            return

        inset = side * .07
        target = plate.adjusted(inset, inset, -inset, -inset)
        clip = QPainterPath()
        clip.addRoundedRect(target, r * .45, r * .45)
        p.setClipPath(clip)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,
                        target.width() < self._pix.width())
        p.drawPixmap(target, self._pix, QRectF(self._pix.rect()))


# ============================================================
# Image / video picker
# ============================================================
class MediaPicker(QWidget):
    link_changed = pyqtSignal(str)

    def __init__(self, kind, server, parent=None):
        super().__init__(parent)
        self.kind, self.server = kind, server
        self.path, self.link = "", ""
        self._language = self._app_language()
        self._worker = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        lay.addWidget(SectionLabel(f"{kind} file"))
        self.pick_btn = ClayButton(f"Choose {kind}…", "neutral", 56)
        self.pick_btn.clicked.connect(self._choose)
        lay.addWidget(self.pick_btn)

        self.thumb = QLabel()
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setFixedHeight(96)
        self.thumb.hide()
        lay.addWidget(self.thumb)

        self.info = QLabel("No file selected")
        self.info.setWordWrap(True)
        self.info.setStyleSheet(f"color:{C.TEXT2}; font-size:12px;")
        lay.addWidget(self.info)

        lay.addWidget(SectionLabel("Sharing method"))
        self.mode = ClayCombo()
        self.mode.addItems(["Local network  (private, same Wi-Fi)",
                            "Online upload  (public link)"])
        self.mode.currentIndexChanged.connect(self._mode_changed)
        lay.addWidget(self.mode)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color:{C.TEXT2}; font-size:11px;")
        lay.addWidget(self.hint)

        self.create_btn = ClayButton("Create link & QR", "primary", 58)
        self.create_btn.setEnabled(False)
        self.create_btn.clicked.connect(self._create)
        lay.addWidget(self.create_btn)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFixedHeight(16)
        self.progress.hide()
        lay.addWidget(self.progress)

        self.link_edit = make_line_edit("", read_only=True)
        self.link_edit.hide()
        lay.addWidget(self.link_edit)
        self._mode_changed()

    def _app_language(self):
        parent = self.parentWidget()
        while parent is not None:
            if hasattr(parent, "_language"):
                return parent._language
            parent = parent.parentWidget()
        return "en"

    def _mode_changed(self):
        if self.mode.currentIndex() == 0:
            self.hint.setText(
                "Your PC serves the file directly. The phone must be on the same "
                "Wi-Fi and this app must stay open. If Windows asks about the "
                "firewall, allow Private networks.")
        else:
            self.hint.setText(
                "Uploads the file to catbox.moe (third-party service, up to "
                "200 MB). Anyone with the link can open it. Works from anywhere.")

    def _choose(self):
        if self.kind == "image":
            flt = (("تصاویر" if self._app_language() == "fa" else "Images") +
                   " (*.png *.jpg *.jpeg *.gif *.webp *.bmp *.tif *.tiff *.svg *.heic);;" +
                   ("همهٔ فایل‌ها" if self._app_language() == "fa" else "All files") + " (*)")
            title = "انتخاب تصویر" if self._app_language() == "fa" else "Choose image"
        else:
            flt = (("ویدئوها" if self._app_language() == "fa" else "Videos") +
                   " (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv);;" +
                   ("همهٔ فایل‌ها" if self._app_language() == "fa" else "All files") + " (*)")
            title = "انتخاب ویدئو" if self._app_language() == "fa" else "Choose video"
        path, _ = localized_file_dialog(self, self._app_language(), title, "", flt, mode="open")
        if not path:
            return
        self.path = path
        self.info.setText(f"{os.path.basename(path)}  •  {human_size(os.path.getsize(path))}")
        self.create_btn.setEnabled(True)
        self.thumb.hide()
        if self.kind == "image":
            pm = QPixmap(path)
            if not pm.isNull():
                self.thumb.setPixmap(pm.scaled(
                    QSize(260, 90), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
                self.thumb.show()
        self._set_link("")
        if self.mode.currentIndex() == 0:    # local mode is instant: do it now
            self._create()

    def _set_link(self, link):
        self.link = link
        self.link_edit.setText(link)
        self.link_edit.setVisible(bool(link))
        self.link_changed.emit(link)

    def _create(self):
        if not self.path:
            return
        if self.mode.currentIndex() == 0:
            try:
                link = self.server.share(self.path)
            except OSError as e:
                show_ui_message(self, self._app_language(), QMessageBox.Icon.Critical, "Sharing failed", "An unexpected error occurred.")
                return
            if link.startswith("http://127."):
                show_ui_message(self, self._app_language(), QMessageBox.Icon.Warning, "No network", "No local network address was found, so other devices won't be able to open this link.")
            self._set_link(link)
            return

        size = os.path.getsize(self.path)
        if size > UPLOAD_LIMIT:
            show_ui_message(self, self._app_language(), QMessageBox.Icon.Warning, "File too large", "The online host accepts files up to 200 MB.")
            return
        if not show_ui_message(self, self._app_language(), QMessageBox.Icon.Question, "Upload file?", "This uploads the file to catbox.moe. Anyone who has the link will be able to open it.\n\nContinue?", question=True):
            return
        self.create_btn.setEnabled(False)
        self.progress.setValue(0)
        self.progress.show()
        self._worker = UploadWorker(self.path)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.done.connect(self._upload_done)
        self._worker.failed.connect(self._upload_failed)
        self._worker.start()

    def _upload_done(self, url):
        self.progress.hide()
        self.create_btn.setEnabled(True)
        self._set_link(url)

    def _upload_failed(self, msg):
        self.progress.hide()
        self.create_btn.setEnabled(True)
        show_ui_message(self, self._app_language(), QMessageBox.Icon.Critical, "Upload failed", "An unexpected error occurred.")


# ============================================================
# Main window
# ============================================================
def build_qss() -> str:
    inset = f"""
        background-color: {C.INSET};
        border: 2px solid {C.INSET};
        border-top-color: rgba(120, 108, 200, 80);
        border-left-color: rgba(120, 108, 200, 80);
        border-bottom-color: rgba(255, 255, 255, 240);
        border-right-color: rgba(255, 255, 255, 240);
        border-radius: 16px;
        color: {C.TEXT};
        font-family: {FONT_CSS};
        selection-background-color: #cfc8ff;
        selection-color: {C.TEXT};
    """
    focus = """
        border-top-color: rgba(124, 108, 240, 210);
        border-left-color: rgba(124, 108, 240, 210);
    """
    return f"""
    QLineEdit, QPlainTextEdit, QTextEdit {{ {inset} padding: 8px 14px; font-size: 13px; }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ {focus} }}
    QComboBox {{ {inset} padding: 7px 40px 7px 14px; font-size: 13px; min-height: 22px; }}
    QPushButton {{
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #ffffff, stop:1 #eeedfb);
        color: {C.TEXT}; border: 1px solid #d9d5f4; border-radius: 14px;
        padding: 8px 14px; min-height: 20px;
    }}
    QPushButton:hover {{ background: #e9e5ff; border-color: #bdb4f4; }}
    QPushButton:pressed {{ background: #ded9fa; }}
    QPushButton:disabled {{ color: #aaa6c5; background: #efeff7; }}
    QTabWidget::pane {{ border: 1px solid #dedbf3; border-radius: 18px; background: rgba(255,255,255,150); top: -1px; }}
    QTabBar::tab {{ background: #e9e7f6; color: {C.TEXT2}; border: 1px solid #ddd9f1; border-bottom: none; border-top-left-radius: 12px; border-top-right-radius: 12px; padding: 9px 16px; margin-right: 4px; }}
    QTabBar::tab:selected {{ background: #ffffff; color: {C.TEXT}; border-color: #c9c2f0; font-weight: 600; }}
    QTabBar::tab:hover {{ background: #f6f4ff; }}
    QComboBox:focus, QComboBox:on {{ {focus} }}
    QComboBox#languageSelector {{
        min-width: 132px; max-width: 132px; min-height: 40px;
        padding: 6px 36px 6px 14px;
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #e8faff, stop:1 #d7eff8);
        color: #343052; border: 1px solid #c6e2eb; border-radius: 20px;
        font-weight: 700;
    }}
    QComboBox#languageSelector QAbstractItemView {{
        background-color: #edfaff; color: #343052;
        border: 1px solid #c6e2eb; border-radius: 14px;
        padding: 7px; outline: 0;
        selection-background-color: #cceef2; selection-color: #252344;
    }}
    QComboBox#languageSelector QAbstractItemView::item {{
        min-height: 30px; padding: 7px 12px; border-radius: 9px;
    }}
    QComboBox::drop-down {{ border: none; width: 34px; }}
    QComboBox::down-arrow {{ image: none; width: 0px; height: 0px; }}
    QComboBox QAbstractItemView {{
        background-color: #f6f5ff; color: {C.TEXT};
        border: 2px solid #ffffff; border-radius: 16px;
        padding: 6px; outline: 0;
        selection-background-color: #dcd6ff; selection-color: {C.TEXT};
    }}
    QComboBox QAbstractItemView::item {{
        padding: 8px 12px; border-radius: 10px; min-height: 26px;
    }}
    QComboBox QAbstractItemView::item:selected {{ background-color: #dcd6ff; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 8px 2px; }}
    QScrollBar::handle:vertical {{
        background: rgba(124, 108, 240, 110); border-radius: 4px;
        min-height: 34px; margin: 0 1px;
    }}
    QScrollBar::handle:vertical:hover {{ background: rgba(124, 108, 240, 175); }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
    QScrollBar:horizontal {{ height: 0; }}
    QToolTip {{
        background-color: #ffffff; color: {C.TEXT};
        border: 2px solid #d8d3ff; border-radius: 10px; padding: 6px 8px;
    }}
    QProgressBar {{
        background: {C.INSET}; border: none; border-radius: 8px;
        text-align: center; color: {C.TEXT}; font-size: 10px;
    }}
    QProgressBar::chunk {{ background: {C.ACCENT}; border-radius: 8px; }}
    QMessageBox, QProgressDialog, QDialog {{ background: #f1efff; }}
    QMessageBox QLabel, QProgressDialog QLabel {{ color: {C.TEXT}; }}
    QMessageBox QPushButton, QProgressDialog QPushButton {{
        background: #ffffff; color: {C.TEXT}; border: 1px solid #d6d2f5;
        border-radius: 12px; padding: 7px 18px; min-width: 72px;
    }}
    QMessageBox QPushButton:hover, QProgressDialog QPushButton:hover {{
        background: #f0edff;
    }}
    """


class QRStudio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — Modern QR Code Generator")
        app_icon_path = os.path.join(os.path.dirname(__file__), "assets", "clay-qr-studio.svg")
        if os.path.isfile(app_icon_path):
            self.setWindowIcon(QIcon(app_icon_path))
        self.setMinimumSize(340, 300)
        self.resize(1180, 760)

        self.fg, self.bg = "#000000", "#ffffff"
        self.chunks: list[str] = []
        self.chunk_index = 0
        self.ec_used = ERROR_CORRECT_M
        self.plan_note = ""
        self.current_pixmap = None
        self.media_link = ""
        self.getters = {}
        self._mode = None            # "wide" | "stacked"
        self._job_id = 0
        self._last_info = {}
        self.settings = QSettings("ClayQRStudio", "Clay QR Studio")
        self._language = str(self.settings.value("language", "fa"))
        self.scanner_panel = None
        self._was_maximized = False
        saved_history = self.settings.value("history", [], type=list)
        self._history = [
            item for item in saved_history
            if isinstance(item, str) and len(item) <= 20000
        ][:50]
        self.custom_logo_svg = ""
        self.text_editor = None

        self.share_server = LocalShareServer()
        self.render_signals = RenderSignals()
        self.render_signals.done.connect(self._on_render_done)
        self.render_signals.failed.connect(self._on_render_failed)

        self._debounce = QTimer(self, singleShot=True, interval=220)
        self._debounce.timeout.connect(self._generate_qr)

        self.bgw = ClayBackground()
        self.setCentralWidget(self.bgw)
        self._build_ui()
        self._restore_settings()
        self._build_fields("text")
        self._apply_language(self._language)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=lambda: self._export("PNG"))
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, activated=self._leave_fullscreen)
        self._apply_layout()
        self._generate_qr()

    # ------------------------------------------------------ UI
    def _build_ui(self):
        self._root = QVBoxLayout(self.bgw)
        self._root.setSpacing(0)

        # Header
        self.header = QWidget()
        hl = QHBoxLayout(self.header)
        self.header_layout = hl
        hl.setContentsMargins(14, 4, 14, 0)
        hl.setSpacing(10)
        self.app_logo = QLabel()
        logo_label = self.app_logo
        logo_label.setFixedSize(42, 42)
        logo_pixmap = QPixmap(42, 42)
        logo_pixmap.fill(Qt.GlobalColor.transparent)
        logo_painter = QPainter(logo_pixmap)
        logo_renderer = QSvgRenderer(os.path.join(os.path.dirname(__file__), "assets", "clay-qr-studio.svg"))
        if logo_renderer.isValid():
            logo_renderer.render(logo_painter)
        logo_painter.end()
        logo_label.setPixmap(logo_pixmap)
        logo_label.setScaledContents(True)
        hl.addWidget(logo_label)
        title_box = QWidget()
        self.title_box = title_box
        title_layout = QVBoxLayout(title_box)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(0)
        self.title = QLabel(APP_NAME)
        self.title.setFont(app_font(20, QFont.Weight.Bold))
        self.title.setStyleSheet(f"color:{C.TEXT}; background:transparent;")
        self.subtitle = QLabel("Beautiful, fully customizable QR codes — text, links, images and video")
        self.subtitle.setFont(app_font(9.5))
        self.subtitle.setStyleSheet(f"color:{C.TEXT2}; background:transparent;")
        title_layout.addWidget(self.title)
        title_layout.addWidget(self.subtitle)
        hl.addWidget(title_box, 1)
        self.history_btn = ClayButton("History", "neutral", 44)
        self.history_btn.setMaximumWidth(105)
        self.history_btn.clicked.connect(self._show_history)
        hl.addWidget(self.history_btn)
        self.scanner_btn = ClayButton("Scan QR", "mint", 44)
        self.scanner_btn.setMaximumWidth(115)
        self.scanner_btn.clicked.connect(self._open_scanner)
        hl.addWidget(self.scanner_btn)
        self.language_combo = ClayCombo()
        self.language_combo.addItems(["فارسی", "English"])
        self.language_combo.setCurrentIndex(0 if self._language == "fa" else 1)
        self.language_combo.setObjectName("languageSelector")
        self.language_combo.setMinimumWidth(132)
        self.language_combo.setMaximumWidth(132)
        self.language_combo.setToolTip("زبان رابط برنامه" if self._language == "fa" else "Application language")
        language_view = self.language_combo.view()
        language_view.setStyleSheet(
            "QListView { background: #edfaff; color: #343052; "
            "border: 1px solid #c6e2eb; border-radius: 14px; padding: 7px; outline: 0; }"
            "QListView::item { min-height: 30px; padding: 7px 12px; border-radius: 9px; }"
            "QListView::item:selected { background: #cceef2; color: #252344; }"
        )
        language_view.setAutoFillBackground(True)
        language_palette = language_view.palette()
        language_palette.setColor(QPalette.ColorRole.Base, QColor("#edfaff"))
        language_palette.setColor(QPalette.ColorRole.Text, QColor("#343052"))
        language_palette.setColor(QPalette.ColorRole.Highlight, QColor("#cceef2"))
        language_palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#252344"))
        language_view.setPalette(language_palette)
        language_view.viewport().setAutoFillBackground(True)
        self.language_combo.currentIndexChanged.connect(
            lambda index: self._apply_language("fa" if index == 0 else "en")
        )
        self.language_combo.setMinimumHeight(40)
        self.language_label = QLabel("زبان: فارسی" if self._language == "fa" else "Language: English")
        self.language_label.setStyleSheet(f"color:{C.TEXT2}; background:transparent; font-weight:600;")
        hl.addWidget(self.language_label)
        hl.addWidget(self.language_combo)
        self._root.addWidget(self.header)

        # Page (outer scroll, only active in stacked mode)
        self.page = QScrollArea()
        self.page.setWidgetResizable(True)
        self.page.setFrameShape(QFrame.Shape.NoFrame)
        self.page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.page.viewport().setAutoFillBackground(False)
        self.content = QWidget()
        self.content.setAutoFillBackground(False)
        self.grid = QGridLayout(self.content)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(0)
        self.page.setWidget(self.content)
        self._stack = QStackedWidget()
        self._stack.addWidget(self.page)
        self._root.addWidget(self._stack, 1)

        # ---- controls
        self.controls_scroll = QScrollArea()
        self.controls_scroll.setWidgetResizable(True)
        self.controls_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.controls_scroll.viewport().setAutoFillBackground(False)

        self.controls = ClayPanel()
        m = self.controls.content_margin()
        cl = QVBoxLayout(self.controls)
        cl.setContentsMargins(m, m, m, m)
        cl.setSpacing(10)
        self.controls_layout = cl

        cl.addWidget(SectionLabel("Content type"))
        self.type_combo = ClayCombo()
        self.type_combo.addItems(QR_TYPES.keys())
        self.type_combo.currentTextChanged.connect(
            lambda _text: self._on_type_changed(self.type_combo.currentText())
        )
        cl.addWidget(self.type_combo)

        self.fields_box = QWidget()
        self.fields_layout = QVBoxLayout(self.fields_box)
        self.fields_layout.setContentsMargins(0, 0, 0, 0)
        self.fields_layout.setSpacing(8)
        cl.addWidget(self.fields_box)

        cl.addWidget(self._divider())
        cl.addWidget(SectionLabel("Module shape"))
        self.module_combo = ClayCombo()
        self.module_combo.addItems(MODULE_STYLES.keys())
        self.module_combo.setCurrentIndex(3)
        self.module_combo.currentIndexChanged.connect(self._schedule)
        cl.addWidget(self.module_combo)

        cl.addWidget(SectionLabel("Error correction"))
        self.error_combo = ClayCombo()
        self.error_combo.addItems(ERROR_LEVELS.keys())
        self.error_combo.setCurrentIndex(1)
        self.error_combo.currentIndexChanged.connect(self._schedule)
        cl.addWidget(self.error_combo)

        cl.addWidget(SectionLabel("Center logo"))
        self.logo_combo = ClayCombo()
        self.logo_combo.addItems(["None", "Eitaa", "Instagram", "WhatsApp", "Telegram", "Custom SVG"])
        self.logo_combo.currentTextChanged.connect(
            lambda _text: self._on_logo_changed(self.logo_combo.currentText())
        )
        cl.addWidget(self.logo_combo)

        cl.addWidget(SectionLabel("Logo size"))
        self.logo_size_combo = ClayCombo()
        self.logo_size_combo.addItems(["Small · 14%", "Standard · 18%", "Large · 22%"])
        self.logo_size_combo.setCurrentIndex(1)
        self.logo_size_combo.currentIndexChanged.connect(self._schedule)
        cl.addWidget(self.logo_size_combo)

        cl.addWidget(self._divider())
        cl.addWidget(SectionLabel("Export resolution"))
        self.resolution_combo = ClayCombo()
        self.resolution_combo.addItems([
            "256 × 256", "512 × 512", "900 × 900", "1600 × 1600",
            "2400 × 2400", "3200 × 3200", "4096 × 4096",
            "6000 × 6000", "8192 × 8192"
        ])
        self.resolution_combo.setCurrentIndex(3)
        cl.addWidget(self.resolution_combo)

        cl.addWidget(SectionLabel("PNG compression"))
        self.png_compression_combo = ClayCombo()
        self.png_compression_combo.addItems([
            "Fast · 0", "Balanced · 6", "Small file · 9"
        ])
        self.png_compression_combo.setCurrentIndex(1)
        cl.addWidget(self.png_compression_combo)

        cl.addWidget(SectionLabel("JPG quality"))
        self.jpg_quality_combo = ClayCombo()
        self.jpg_quality_combo.addItems([
            "Low · 30", "Medium · 60", "High · 85", "Very high · 95", "Maximum · 100"
        ])
        self.jpg_quality_combo.setCurrentIndex(3)
        cl.addWidget(self.jpg_quality_combo)

        cl.addWidget(self._divider())
        colors = QGridLayout()
        colors.setHorizontalSpacing(4)
        colors.setVerticalSpacing(6)
        colors.addWidget(SectionLabel("Modules"), 0, 0)
        colors.addWidget(SectionLabel("Background"), 0, 1)
        self.fg_btn = SwatchButton(self.fg, "module color")
        self.bg_btn = SwatchButton(self.bg, "background color")
        self.fg_btn.color_changed.connect(lambda c: self._set_colors(fg=c))
        self.bg_btn.color_changed.connect(lambda c: self._set_colors(bg=c))
        colors.addWidget(self.fg_btn, 1, 0)
        colors.addWidget(self.bg_btn, 1, 1)
        cl.addLayout(colors)

        cl.addWidget(SectionLabel("Color presets"))
        pg = QGridLayout()
        pg.setSpacing(4)
        self.preset_grid = pg
        self.preset_buttons = []
        for i, (name, fg, bg) in enumerate(COLOR_PRESETS):
            b = PresetButton(name, fg, bg)
            b.clicked.connect(lambda _=False, f=fg, g=bg: self._set_colors(f, g))
            self.preset_buttons.append(b)
        self._arrange_presets(5)
        cl.addLayout(pg)
        cl.addStretch(1)
        self.controls_scroll.setWidget(self.controls)

        # ---- preview
        self.preview_panel = ClayPanel()
        pl = QVBoxLayout(self.preview_panel)
        pl.setContentsMargins(m, m - 4, m, m - 2)
        pl.setSpacing(4)
        self.preview_layout = pl
        self.preview_title = SectionLabel("Live preview")
        pl.addWidget(self.preview_title)
        self.canvas = QRCanvas()
        pl.addWidget(self.canvas, 1)

        self.pager = QWidget()
        pgl = QHBoxLayout(self.pager)
        pgl.setContentsMargins(0, 0, 0, 0)
        pgl.setSpacing(0)
        self.prev_btn = ClayButton("◀", "neutral", 50)
        self.next_btn = ClayButton("▶", "neutral", 50)
        self.prev_btn.setMaximumWidth(84)
        self.next_btn.setMaximumWidth(84)
        self.prev_btn.clicked.connect(lambda: self._go(-1))
        self.next_btn.clicked.connect(lambda: self._go(1))
        self.page_label = QLabel("1 / 1")
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_label.setFont(app_font(10, QFont.Weight.DemiBold))
        self.page_label.setStyleSheet(f"color:{C.TEXT}; background:transparent;")
        pgl.addWidget(self.prev_btn)
        pgl.addWidget(self.page_label, 1)
        pgl.addWidget(self.next_btn)
        self.pager.hide()
        pl.addWidget(self.pager)

        self.export_grid = QGridLayout()
        self.export_grid.setSpacing(0)
        self.export_buttons = []
        for label, variant in (("PNG", "neutral"), ("JPG", "neutral"),
                               ("SVG", "neutral"), ("PDF", "neutral"),
                               ("Copy", "pink")):
            b = ClayButton(label, variant, 54)
            if label == "Copy":
                b.clicked.connect(self._copy)
            else:
                b.clicked.connect(lambda _=False, f=label: self._export(f))
            self.export_buttons.append(b)
        pl.addLayout(self.export_grid)
        self._export_cols = 0

        # ---- status pill
        self.status = QLabel("Ready")
        self.status.setWordWrap(True)
        self.status.setFont(app_font(9))
        self.status.setStyleSheet(
            f"color:{C.TEXT2}; background: rgba(255,255,255,150);"
            "border-radius: 13px; padding: 5px 14px;")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._root.addWidget(self.status)

    def _apply_language(self, language):
        self._language = "fa" if language == "fa" else "en"
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if self._language == "fa"
            else Qt.LayoutDirection.LeftToRight
        )
        # Updating translated combo item labels emits currentTextChanged in Qt.
        # Block signals so switching language can never open the Custom SVG picker.
        combos = self.findChildren(ClayCombo)
        for combo in combos:
            combo.blockSignals(True)
        try:
            for combo in combos:
                for index in range(combo.count()):
                    original = combo.itemData(index, ClayCombo._canonical_role)
                    if original is None:
                        original = combo.itemText(index)
                        combo.setItemData(index, original, ClayCombo._canonical_role)
                    translated = PERSIAN_UI.get(original, original) if self._language == "fa" else original
                    combo.setItemText(index, translated)
        finally:
            for combo in combos:
                combo.blockSignals(False)
        for widget in self.findChildren(QLabel) + self.findChildren(QPushButton):
            if isinstance(widget, SectionLabel):
                original = widget.canonical_text
                widget.setText(PERSIAN_UI.get(original, original) if self._language == "fa" else original.upper())
                continue
            original = widget.property("_clay_original_text")
            if original is None:
                original = widget.text()
                widget.setProperty("_clay_original_text", original)
            widget.setText(PERSIAN_UI.get(original, original) if self._language == "fa" else original)
        for widget in self.findChildren(QLineEdit) + self.findChildren(QPlainTextEdit):
            original = widget.property("_clay_original_placeholder")
            if original is None:
                original = widget.placeholderText()
                widget.setProperty("_clay_original_placeholder", original)
            widget.setPlaceholderText(PERSIAN_UI.get(original, original) if self._language == "fa" else original)
        for tabs in self.findChildren(QTabWidget):
            for index in range(tabs.count()):
                key = f"_clay_tab_{index}"
                original = tabs.property(key)
                if original is None:
                    original = tabs.tabText(index)
                    tabs.setProperty(key, original)
                tabs.setTabText(index, PERSIAN_UI.get(original, original) if self._language == "fa" else original)
        self.language_label.setText("زبان: فارسی" if self._language == "fa" else "Language: English")
        self.setWindowTitle("Clay QR Studio — سازنده مدرن کد QR" if self._language == "fa" else "Clay QR Studio — Modern QR Code Generator")
        if self.scanner_panel is not None:
            self.scanner_panel.set_language(self._language)
        if self.chunks:
            self._update_pager()
        self.settings.setValue("language", self._language)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self._leave_fullscreen()
            return
        self._was_maximized = self.isMaximized()
        self.showFullScreen()

    def _leave_fullscreen(self):
        if self.isFullScreen():
            if self._was_maximized:
                self.showMaximized()
            else:
                self.showNormal()

    def _divider(self):
        line = QFrame()
        line.setFixedHeight(2)
        line.setStyleSheet("background: rgba(120,108,200,40); border:none; border-radius:1px;")
        return line

    # ------------------------------------------------------ responsive layout
    def _arrange_export(self, cols):
        if cols == self._export_cols:
            return
        self._export_cols = cols
        for b in self.export_buttons:
            self.export_grid.removeWidget(b)
        for c in range(6):
            self.export_grid.setColumnStretch(c, 1 if c < cols else 0)
        for i, b in enumerate(self.export_buttons):
            self.export_grid.addWidget(b, i // cols, i % cols)

    def _arrange_presets(self, cols):
        if not hasattr(self, "preset_grid") or cols < 1:
            return
        for button in self.preset_buttons:
            self.preset_grid.removeWidget(button)
        for column in range(6):
            self.preset_grid.setColumnStretch(column, 1 if column < cols else 0)
        for index, button in enumerate(self.preset_buttons):
            self.preset_grid.addWidget(button, index // cols, index % cols)

    def _apply_layout(self):
        w, h = self.width(), self.height()
        # A half-screen Windows window is commonly 700–850 px wide.
        # Keep the editor stacked until each column can retain comfortable width.
        # Keep both columns readable instead of squeezing the editor and preview.
        two_col = w >= 1040
        compact = w < 900
        very_compact = w < 560
        short = h < 560
        margin = 2 if (compact or short) else 10

        self.header_layout.setContentsMargins(7 if compact else 14, 3, 7 if compact else 14, 0)
        self.header_layout.setSpacing(5 if compact else 10)
        self.app_logo.setFixedSize(32 if very_compact else (36 if compact else 42),
                                   32 if very_compact else (36 if compact else 42))
        self.title.setFont(app_font(14 if very_compact else (16 if compact else 20), QFont.Weight.Bold))
        self.title_box.setVisible(not very_compact)
        self.history_btn.setMaximumWidth(66 if compact else 105)
        self.scanner_btn.setMaximumWidth(76 if compact else 115)
        self.history_btn.setMinimumWidth(54 if compact else 0)
        self.scanner_btn.setMinimumWidth(60 if compact else 0)
        self.language_combo.setMinimumWidth(88 if very_compact else (104 if compact else 132))
        self.language_combo.setMaximumWidth(88 if very_compact else (104 if compact else 132))
        self.language_label.setVisible(not very_compact)
        self.language_label.setText(
            ("زبان: فارسی" if self._language == "fa" else "Language: English")
            if not compact else ("زبان: فارسی" if self._language == "fa" else "Language: EN")
        )

        self._root.setContentsMargins(margin, margin, margin, margin + 2)
        self.header.setVisible(h >= 540)
        self.subtitle.setVisible(w >= 900 and h >= 660)
        self.preview_title.setVisible(h >= 640)
        self.status.setVisible(h >= 380)

        mode = "wide" if two_col else "stacked"
        if mode != self._mode:
            self._mode = mode
            self.grid.removeWidget(self.controls_scroll)
            self.grid.removeWidget(self.preview_panel)
            for i in range(3):
                self.grid.setColumnStretch(i, 0)
                self.grid.setRowStretch(i, 0)
            if two_col:
                self.grid.addWidget(self.controls_scroll, 0, 0)
                self.grid.addWidget(self.preview_panel, 0, 1)
                self.grid.setColumnStretch(0, 10)
                self.grid.setColumnStretch(1, 11)
                self.grid.setRowStretch(0, 1)
                self.controls_scroll.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.controls_scroll.setMinimumHeight(0)
                self.controls_scroll.setMaximumHeight(QWIDGETSIZE_MAX)
                self.controls_scroll.setMinimumWidth(0)
                self.preview_panel.setMinimumWidth(0)
                self.canvas.setMinimumHeight(140)
                self.page.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self.content.setMinimumHeight(0)
            else:
                self.grid.addWidget(self.preview_panel, 0, 0)
                self.grid.addWidget(self.controls_scroll, 1, 0)
                self.grid.setRowStretch(0, 1)
                self.controls_scroll.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self.page.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # export buttons: one row if the preview column is wide enough
        pv_w = (w - 2 * margin) * (11 / 21 if two_col else 1)
        self._arrange_export(5 if pv_w >= 470 else (3 if pv_w >= 330 else 2))
        preset_cols = 5 if w >= 1040 else (3 if w >= 560 else 2)
        self._arrange_presets(preset_cols)
        pad = self.preview_panel.PAD + (10 if short else 14)
        self.preview_layout.setContentsMargins(pad, pad - 4, pad, pad - 2)

        if not two_col:
            avail_w = max(260, w - 2 * margin)
            side = max(180, min(int(avail_w * 0.62), 420))
            self.controls_scroll.setMinimumWidth(0)
            self.preview_panel.setMinimumWidth(0)
            self.canvas.setMinimumWidth(0)
            self.canvas.setMinimumHeight(int(side))
            lay = self.controls.layout()
            cw = max(avail_w, 200)
            ctrl_h = max(int(lay.totalHeightForWidth(cw)), lay.minimumSize().height())
            self.controls_scroll.setFixedHeight(ctrl_h + 4)
            pv_h = max(self.preview_layout.minimumSize().height(), side + 150)
            self.content.setMinimumHeight(pv_h + ctrl_h + 8)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_layout()

    def _relayout_soon(self):
        QTimer.singleShot(0, self._apply_layout)
        QTimer.singleShot(60, self._apply_layout)

    # ------------------------------------------------------ dynamic fields
    def _clear_fields(self):
        while self.fields_layout.count():
            item = self.fields_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.getters = {}
        self.media_link = ""
        self.text_editor = None

    def _build_fields(self, kind):
        self._clear_fields()
        if kind in ("image", "video"):
            mp = MediaPicker(kind, self.share_server)
            mp.link_changed.connect(self._on_media_link)
            self.fields_layout.addWidget(mp)
            self._apply_language(self._language)
            return
        for key, label, spec, widget_kind in FIELD_SPECS[kind]:
            self.fields_layout.addWidget(SectionLabel(label))
            if widget_kind == "combo":
                w = ClayCombo()
                w.addItems(spec)
                w.currentIndexChanged.connect(self._schedule)
                self.getters[key] = w.currentIndex
            elif widget_kind in ("multi", "multi_s"):
                w = make_text_edit(spec, 130 if widget_kind == "multi" else 84,
                                   300 if widget_kind == "multi" else 160)
                w.textChanged.connect(self._schedule)
                self.getters[key] = w.toPlainText
                if key == "text":
                    self.text_editor = w
            else:
                w = make_line_edit(spec)
                w.textChanged.connect(self._schedule)
                self.getters[key] = w.text
            self.fields_layout.addWidget(w)
        self._apply_language(self._language)

    def _on_type_changed(self, name):
        self._build_fields(QR_TYPES[name])
        self.chunk_index = 0
        self._generate_qr()
        self._relayout_soon()

    def _on_media_link(self, link):
        self.media_link = link
        self.chunk_index = 0
        self._generate_qr()

    def _set_colors(self, fg=None, bg=None):
        if fg:
            self.fg = fg
            self.fg_btn.set_color(fg)
        if bg:
            self.bg = bg
            self.bg_btn.set_color(bg)
        for b in self.preset_buttons:
            b.set_selected(b.fg == self.fg and b.bg == self.bg)
        self._schedule()

    def _schedule(self, *_):
        self._debounce.start()

    # ------------------------------------------------------ payloads
    def _val(self, k):
        g = self.getters.get(k)
        return g() if g else ""

    def _get_payload(self) -> str:
        t = QR_TYPES[self.type_combo.currentText()]
        v = lambda k: str(self._val(k)).strip()

        if t == "text":
            raw = self._val("text")
            return raw if raw.strip() else ""
        if t == "url":
            u = v("url")
            if u and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", u):
                u = "https://" + u
            return u
        if t == "email":
            e = v("email")
            if not e:
                return ""
            params = []
            if v("subject"):
                params.append("subject=" + quote(v("subject"), safe=""))
            if v("body"):
                params.append("body=" + quote(v("body"), safe=""))
            return f"mailto:{e}" + ("?" + "&".join(params) if params else "")
        if t == "phone":
            p = re.sub(r"[^\d+*#]", "", v("phone"))
            return f"tel:{p}" if p else ""
        if t == "sms":
            p = re.sub(r"[^\d+*#]", "", v("phone"))
            return f"SMSTO:{p}:{v('body')}" if p else ""
        if t == "wifi":
            ssid = v("ssid")
            if not ssid:
                return ""
            esc = lambda s: re.sub(r'([\\;,:"])', r"\\\1", s)
            idx = self._val("encryption")
            enc = ("WPA", "WEP", "nopass")[idx if isinstance(idx, int) else 0]
            pw = "" if enc == "nopass" else f"P:{esc(str(self._val('password')))};"
            return f"WIFI:T:{enc};S:{esc(ssid)};{pw};"
        if t == "vcard":
            name = v("name")
            if not name:
                return ""
            esc = lambda s: (s.replace("\\", "\\\\").replace(",", "\\,")
                             .replace(";", "\\;").replace("\n", "\\n"))
            lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(name)}"]
            if v("org"):
                lines.append(f"ORG:{esc(v('org'))}")
            if v("phone"):
                lines.append(f"TEL:{v('phone')}")
            if v("email"):
                lines.append(f"EMAIL:{v('email')}")
            if v("site"):
                lines.append(f"URL:{v('site')}")
            lines.append("END:VCARD")
            return "\r\n".join(lines)
        if t == "geo":
            try:
                lat, lon = float(v("lat")), float(v("lon"))
            except ValueError:
                return ""
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return ""
            return f"geo:{lat:g},{lon:g}"
        if t in ("image", "video"):
            return self.media_link
        return ""

    # ------------------------------------------------------ generation
    def _reset_preview(self, msg):
        self.canvas.clear()
        self.current_pixmap = None
        self.chunks = []
        self.pager.hide()
        self.status.setText(msg)

    def _generate_qr(self):
        self._debounce.stop()
        payload = self._get_payload()
        if not payload:
            self._job_id += 1               # drop any in-flight render
            self._reset_preview("در انتظار ورود محتوا…" if self._language == "fa" else "Waiting for input…")
            return
        ec = ERROR_LEVELS[self.error_combo.currentText()]
        if self._selected_logo() != "None":
            ec = ERROR_CORRECT_H
        try:
            if QR_TYPES[self.type_combo.currentText()] == "text":
                if self._selected_logo() != "None":
                    chunks, ec, note = plan_text_with_logo(payload)
                else:
                    chunks, ec, note = plan_text(payload, ec)
            else:
                chunks, note = [payload], ""
        except (ValueError, UnicodeError) as exc:
            self._job_id += 1
            self._reset_preview("محتوای واردشده معتبر نیست." if self._language == "fa" else "The entered content is invalid.")
            return
        self.chunks, self.ec_used, self.plan_note = chunks, ec, note
        self.chunk_index = max(0, min(self.chunk_index, len(chunks) - 1))
        self._update_pager()
        self._render_current(len(payload))

    def _selected_logo(self):
        return self.logo_combo.currentText()

    def _selected_logo_scale(self):
        return (0.14, 0.18, 0.22)[self.logo_size_combo.currentIndex()]

    def _render_current(self, chars=None):
        if not self.chunks:
            return
        self._job_id += 1
        self._chars = chars if chars is not None else getattr(self, "_chars", 0)
        task = RenderTask(self._job_id, self.render_signals,
                          self.chunks[self.chunk_index], self.ec_used,
                          self.module_combo.currentText(), self.fg, self.bg,
                          self._selected_logo(), self._selected_logo_scale())
        QThreadPool.globalInstance().start(task)

    def _on_render_done(self, job_id, qimg, info):
        if job_id != self._job_id:
            return                              # stale result
        self.current_pixmap = QPixmap.fromImage(qimg)
        self.canvas.set_pixmap(self.current_pixmap)
        self._last_info = info
        self._remember_payload(self.chunks[self.chunk_index])
        parts = [((f"✓ نسخهٔ {info['version']} · {info['modules']}×{info['modules']} ماژول") if self._language == "fa" else f"✓ Version {info['version']} · {info['modules']}×{info['modules']} modules")]
        if self._chars:
            parts.append((f"{self._chars:,} نویسه" if self._language == "fa" else f"{self._chars:,} characters"))
        if self.plan_note:
            parts.append(self.plan_note)
        if self._selected_logo() != "None":
            parts.append((f"لوگوی {self._selected_logo()} · تصحیح خطای بالا" if self._language == "fa" else f"{self._selected_logo()} logo · high error correction"))
        ratio = contrast_ratio(self.fg, self.bg)
        if ratio < 3:
            parts.append("⚠ کنتراست پایین است؛ ممکن است اسکن نشود" if self._language == "fa" else "⚠ low contrast — may not scan")
        elif luminance(self.fg) > luminance(self.bg):
            parts.append("⚠ رنگ‌ها معکوس هستند؛ بعضی اسکنرها ممکن است آن را نخوانند" if self._language == "fa" else "⚠ inverted colors — some scanners can't read these")
        self.status.setText("   ·   ".join(parts))

    def _on_render_failed(self, job_id, msg):
        if job_id != self._job_id:
            return
        self.canvas.clear()
        self.current_pixmap = None
        self.status.setText("⚠ ساخت کد QR ناموفق بود." if self._language == "fa" else f"⚠ {msg}")

    # ------------------------------------------------------ pager
    def _update_pager(self):
        n = len(self.chunks)
        self.pager.setVisible(n > 1)
        self.page_label.setText((f"QR {self.chunk_index + 1} از {n}" if self._language == "fa" else f"QR {self.chunk_index + 1} of {n}"))
        self.prev_btn.setEnabled(self.chunk_index > 0)
        self.next_btn.setEnabled(self.chunk_index < n - 1)
        self._relayout_soon()

    def _go(self, delta):
        n = len(self.chunks)
        self.chunk_index = max(0, min(n - 1, self.chunk_index + delta))
        self._update_pager()
        self._render_current()

    # ------------------------------------------------------ export
    def _copy(self):
        if self.current_pixmap is None:
            show_ui_message(self, self._language, QMessageBox.Icon.Information, "Nothing to copy", "Enter some content first.")
            return
        QApplication.clipboard().setPixmap(self.current_pixmap)
        self.status.setText("✓ تصویر QR در کلیپ‌بورد کپی شد" if self._language == "fa" else "✓ QR image copied to clipboard")

    def _save_one(self, fmt, payload, path):
        style = self.module_combo.currentText()
        if fmt in ("PNG", "JPG"):
            resolution = int(self.resolution_combo.currentText().split()[0])
            logo = self._selected_logo()
            logo_scale = self._selected_logo_scale()
            img, _ = render_qr(payload, self.ec_used, style, self.fg, self.bg,
                               resolution, logo, logo_scale)
            if fmt == "JPG":
                quality = (30, 60, 85, 95, 100)[self.jpg_quality_combo.currentIndex()]
                img.save(path, quality=quality, subsampling=0, optimize=True)
            else:
                compression = (0, 6, 9)[self.png_compression_combo.currentIndex()]
                img.save(path, format="PNG", compress_level=compression,
                         optimize=(compression == 9))
        elif fmt == "SVG":
            with open(path, "w", encoding="utf-8") as f:
                f.write(build_svg(payload, self.ec_used, style, self.fg, self.bg,
                                self._selected_logo(), self._selected_logo_scale()))

    def _save_pdf(self, path, progress=None):
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas as pdf_canvas

        style = self.module_combo.currentText()
        c = pdf_canvas.Canvas(path, pagesize=A4)
        pw, ph = A4
        n = len(self.chunks)
        completed = True
        for i, payload in enumerate(self.chunks):
            if progress is not None:
                if progress.wasCanceled():
                    completed = False
                    break
                progress.setValue(i)
                QApplication.processEvents()
                if progress.wasCanceled():
                    completed = False
                    break
            img, _ = render_qr(payload, self.ec_used, style, self.fg, self.bg, 2400,
                               self._selected_logo(), self._selected_logo_scale())
            size = min(pw, ph) * 0.72
            c.drawImage(ImageReader(img), (pw - size) / 2, (ph - size) / 2,
                        width=size, height=size)
            c.setFont("Helvetica", 10)
            label = f"Generated by {APP_NAME}" + (f"  —  {i + 1} / {n}" if n > 1 else "")
            c.drawCentredString(pw / 2, 40, label)
            c.showPage()
        c.save()
        return completed

    def _export(self, fmt):
        if not self.chunks:
            show_ui_message(self, self._language, QMessageBox.Icon.Information, "Nothing to export", "Enter some content first.")
            return
        n = len(self.chunks)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        ext = fmt.lower()
        try:
            if fmt == "PDF" or n == 1:
                path, _ = localized_file_dialog(
                    self, self._language, f"Export as {fmt}", f"qrcode_{stamp}.{ext}",
                    f"{fmt} Files (*.{ext})", mode="save")
                if not path:
                    return
                if fmt == "PDF" and n > 1:
                    dlg = QProgressDialog("ساخت PDF…" if self._language == "fa" else "Building PDF…", "انصراف" if self._language == "fa" else "Cancel", 0, n, self)
                    dlg.setWindowModality(Qt.WindowModality.WindowModal)
                    dlg.setMinimumDuration(0)
                    completed = self._save_pdf(path, dlg)
                    if completed:
                        dlg.setValue(n)
                        self.status.setText((f"✓ خروجی ذخیره شد در {os.path.basename(path)}" if self._language == "fa" else f"✓ Exported to {os.path.basename(path)}"))
                    else:
                        self.status.setText((f"خروجی PDF لغو شد؛ فایل ناقص ذخیره شد در {os.path.basename(path)}" if self._language == "fa" else f"PDF export canceled; partial file saved to {os.path.basename(path)}"))
                else:
                    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                    try:
                        if fmt == "PDF":
                            self._save_pdf(path)
                        else:
                            self._save_one(fmt, self.chunks[0], path)
                    finally:
                        QApplication.restoreOverrideCursor()
                    self.status.setText(f"✓ Exported to {os.path.basename(path)}")
            else:
                folder, _ = localized_file_dialog(
                    self, self._language, "Choose a folder", mode="directory")
                if not folder:
                    return
                dlg = QProgressDialog((f"در حال خروجی گرفتن از {n} کد…" if self._language == "fa" else f"Exporting {n} codes…"), "انصراف" if self._language == "fa" else "Cancel", 0, n, self)
                dlg.setWindowModality(Qt.WindowModality.WindowModal)
                dlg.setMinimumDuration(0)
                width = len(str(n))
                done = 0
                for i, payload in enumerate(self.chunks):
                    if dlg.wasCanceled():
                        break
                    dlg.setValue(i)
                    QApplication.processEvents()
                    self._save_one(fmt, payload,
                                   os.path.join(folder, f"qrcode_{stamp}_{i + 1:0{width}d}.{ext}"))
                    done += 1
                dlg.setValue(n)
                self.status.setText((f"✓ {done} فایل در {folder} ذخیره شد" if self._language == "fa" else f"✓ Exported {done} files to {folder}"))
        except Exception as e:                       # noqa: BLE001
            QApplication.restoreOverrideCursor()
            show_ui_message(self, self._language, QMessageBox.Icon.Critical, "Export failed", "An unexpected error occurred.")

    def _restore_settings(self):
        saved_svg = self.settings.value("custom_logo_svg", "")
        if saved_svg:
            try:
                self.custom_logo_svg = validate_custom_svg(str(saved_svg))
                CENTER_LOGO_SVGS["Custom SVG"] = self.custom_logo_svg
            except (TypeError, ValueError):
                self.settings.remove("custom_logo_svg")
                self.settings.setValue("center_logo", "None")

        def restore_combo(widget, key):
            value = self.settings.value(key, None)
            if value is not None:
                index = widget.findText(str(value))
                if index >= 0:
                    widget.setCurrentIndex(index)

        widgets = (
            (self.module_combo, "module_style"), (self.error_combo, "error_level"),
            (self.logo_combo, "center_logo"), (self.logo_size_combo, "logo_size"),
            (self.resolution_combo, "resolution"), (self.png_compression_combo, "png_compression"),
            (self.jpg_quality_combo, "jpg_quality")
        )
        for widget, _ in widgets:
            widget.blockSignals(True)
        try:
            for widget, key in widgets:
                restore_combo(widget, key)
        finally:
            for widget, _ in widgets:
                widget.blockSignals(False)
        fg = str(self.settings.value("foreground", self.fg))
        bg = str(self.settings.value("background", self.bg))
        if re.fullmatch(r"#[0-9a-fA-F]{6}", fg):
            self.fg = fg.lower()
            self.fg_btn.set_color(self.fg)
        if re.fullmatch(r"#[0-9a-fA-F]{6}", bg):
            self.bg = bg.lower()
            self.bg_btn.set_color(self.bg)
        for button in self.preset_buttons:
            button.set_selected(button.fg == self.fg and button.bg == self.bg)
        geometry = self.settings.value("window_geometry")
        if geometry:
            self.restoreGeometry(geometry)

    def _save_settings(self):
        for key, widget in (
            ("module_style", self.module_combo), ("error_level", self.error_combo),
            ("center_logo", self.logo_combo), ("logo_size", self.logo_size_combo),
            ("resolution", self.resolution_combo), ("png_compression", self.png_compression_combo),
            ("jpg_quality", self.jpg_quality_combo)
        ):
            self.settings.setValue(key, widget.currentText())
        self.settings.setValue("foreground", self.fg)
        self.settings.setValue("background", self.bg)
        self.settings.setValue("history", self._history[:50])
        self.settings.setValue("custom_logo_svg", self.custom_logo_svg)
        self.settings.setValue("language", self._language)
        self.settings.setValue("window_geometry", self.saveGeometry())
        self.settings.sync()

    def _remember_payload(self, payload):
        if not payload or len(payload) > 20000:
            return
        self._history = [payload] + [item for item in self._history if item != payload]
        self._history = self._history[:50]
        self.settings.setValue("history", self._history)

    def _show_history(self):
        tr = lambda value: PERSIAN_UI.get(value, value) if self._language == "fa" else value
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Saved QR codes"))
        dialog_width = max(320, min(560, self.width() - 36))
        dialog_height = max(320, min(520, self.height() - 48))
        dialog.setMinimumSize(min(320, dialog_width), min(320, dialog_height))
        dialog.resize(dialog_width, dialog_height)
        dialog.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if self._language == "fa"
            else Qt.LayoutDirection.LeftToRight
        )
        dialog.setObjectName("historyDialog")
        root = QVBoxLayout(dialog)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(14)

        heading = QLabel(tr("Saved QR codes"))
        heading.setObjectName("historyHeading")
        heading.setFont(app_font(15, QFont.Weight.Bold))
        description = QLabel(tr("Select an item to load it into the editor."))
        description.setWordWrap(True)
        listing = QListWidget()
        listing.setObjectName("historyList")
        listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        listing.setAlternatingRowColors(False)
        listing.setSpacing(5)
        for payload in self._history:
            preview = payload.replace("\\n", " ").replace("\\r", " ").strip()
            item = QListWidgetItem(preview[:120] + ("…" if len(preview) > 120 else ""))
            item.setData(Qt.ItemDataRole.UserRole, payload)
            item.setToolTip(payload)
            listing.addItem(item)
        if listing.count():
            listing.setCurrentRow(0)

        buttons = QGridLayout()
        buttons.setHorizontalSpacing(8)
        buttons.setVerticalSpacing(8)
        load_btn = QPushButton(tr("Load selected"))
        delete_btn = QPushButton(tr("Delete selected"))
        clear_btn = QPushButton(tr("Delete all"))
        close_btn = QPushButton(tr("Close"))
        load_btn.setObjectName("historyLoadButton")
        delete_btn.setObjectName("historyDeleteButton")
        clear_btn.setObjectName("historyClearButton")
        close_btn.setObjectName("historyCloseButton")
        buttons.addWidget(load_btn, 0, 0)
        buttons.addWidget(delete_btn, 0, 1)
        buttons.addWidget(clear_btn, 1, 0)
        buttons.addWidget(close_btn, 1, 1)
        buttons.setColumnStretch(0, 1)
        buttons.setColumnStretch(1, 1)
        root.addWidget(heading)
        root.addWidget(description)
        root.addWidget(listing, 1)
        root.addLayout(buttons)
        dialog.setStyleSheet("""
            QDialog#historyDialog { background: #e9f4fb; color: #343052; }
            QLabel { color: #343052; }
            QListWidget#historyList {
                background: rgba(255,255,255,190); color: #343052;
                border: 1px solid #d5d9ef; border-radius: 18px;
                padding: 10px; outline: 0;
            }
            QListWidget#historyList::item {
                background: #f5f7ff; border: 1px solid #e0e3f3;
                border-radius: 11px; padding: 10px; min-height: 28px;
            }
            QListWidget#historyList::item:selected {
                background: #d7eff7; border-color: #9dcfe0; color: #252344;
            }
            QPushButton {
                min-width: 0;
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #ffffff, stop:1 #e5e9fb);
                color: #343052; border: 1px solid #d2d7ee;
                border-radius: 13px; padding: 9px 13px; min-height: 22px;
            }
            QPushButton:hover { background: #dceef8; border-color: #a9ccdf; }
            QPushButton#historyDeleteButton { background: #fff0f1; border-color: #f0cbd0; }
            QPushButton#historyClearButton { background: #fce8ed; border-color: #e9bfc8; }
        """)

        def refresh():
            listing.clear()
            for payload in self._history:
                preview = payload.replace("\\n", " ").replace("\\r", " ").strip()
                item = QListWidgetItem(preview[:120] + ("…" if len(preview) > 120 else ""))
                item.setData(Qt.ItemDataRole.UserRole, payload)
                item.setToolTip(payload)
                listing.addItem(item)
            if listing.count():
                listing.setCurrentRow(0)

        def load_selected():
            selected = listing.selectedItems()
            if not selected:
                return
            payload = selected[0].data(Qt.ItemDataRole.UserRole)
            self.type_combo.setCurrentText("Text (unlimited)")
            if self.text_editor is not None:
                self.text_editor.setPlainText(payload)
            dialog.accept()

        def delete_selected():
            selected = listing.selectedItems()
            if not selected:
                return
            confirm = QMessageBox(dialog)
            confirm.setIcon(QMessageBox.Icon.Warning)
            confirm.setWindowTitle(tr("Confirm deletion"))
            confirm.setText(tr("Delete selected history items?"))
            yes = confirm.addButton(tr("Delete selected"), QMessageBox.ButtonRole.AcceptRole)
            confirm.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
            confirm.exec()
            if confirm.clickedButton() is not yes:
                return
            removed = {item.data(Qt.ItemDataRole.UserRole) for item in selected}
            self._history = [value for value in self._history if value not in removed]
            self.settings.setValue("history", self._history)
            self.settings.sync()
            refresh()

        def delete_all():
            if not self._history:
                return
            confirm = QMessageBox(dialog)
            confirm.setIcon(QMessageBox.Icon.Warning)
            confirm.setWindowTitle(tr("Confirm deletion"))
            confirm.setText(tr("Delete all history items? This cannot be undone."))
            yes = confirm.addButton(tr("Delete all"), QMessageBox.ButtonRole.DestructiveRole)
            confirm.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
            confirm.exec()
            if confirm.clickedButton() is not yes:
                return
            self._history.clear()
            self.settings.setValue("history", [])
            self.settings.sync()
            refresh()

        load_btn.clicked.connect(load_selected)
        delete_btn.clicked.connect(delete_selected)
        clear_btn.clicked.connect(delete_all)
        close_btn.clicked.connect(dialog.reject)
        listing.itemDoubleClicked.connect(lambda _item: load_selected())
        dialog.exec()

    def _on_logo_changed(self, name):
        if name == "Custom SVG":
            self._choose_custom_svg()
        else:
            self._schedule()

    def _choose_custom_svg(self):
        path, _ = localized_file_dialog(
            self, self._language, "Choose or replace a center logo", "",
            ("فایل‌های SVG (*.svg)" if self._language == "fa" else "SVG files (*.svg)"),
            mode="open")
        if not path:
            if not self.custom_logo_svg:
                self.logo_combo.blockSignals(True)
                self.logo_combo.setCurrentText("None")
                self.logo_combo.blockSignals(False)
            self._schedule()
            return
        try:
            file_size = os.path.getsize(path)
            if file_size > MAX_FILE_BYTES:
                raise ValueError("This file exceeds the shared 200 MB import limit.")
            if file_size > max_svg_bytes():
                raise ValueError(
                    f"This device can currently process an SVG of up to "
                    f"{max_svg_bytes() // (1024 * 1024)} MB based on available memory."
                )
            with open(path, "rb") as file:
                data = file.read(max_svg_bytes() + 1)
            svg = data.decode("utf-8-sig", errors="strict")
            sanitized = validate_custom_svg(svg)
            self.custom_logo_svg = sanitized
            CENTER_LOGO_SVGS["Custom SVG"] = sanitized
            self.settings.setValue("custom_logo_svg", sanitized)
            self.settings.setValue("center_logo", "Custom SVG")
            self.settings.sync()
            self.logo_combo.blockSignals(True)
            self.logo_combo.setCurrentText("Custom SVG")
            self.logo_combo.blockSignals(False)
            self._schedule()
        except Exception as exc:
            show_ui_message(self, self._language, QMessageBox.Icon.Warning, "Custom logo rejected", "An unexpected error occurred.")
            if not self.custom_logo_svg:
                self.logo_combo.blockSignals(True)
                self.logo_combo.setCurrentText("None")
                self.logo_combo.blockSignals(False)
            self._schedule()

    def _open_scanner(self):
        if self.scanner_panel is None:
            from scanner import ScannerPanel
            self.scanner_panel = ScannerPanel(self)
            self.scanner_panel.decoded.connect(self._accept_scanned_text)
            self.scanner_panel.back_requested.connect(self._show_generator)
            self._stack.addWidget(self.scanner_panel)
            self._apply_language(self._language)
        self._stack.setCurrentWidget(self.scanner_panel)

    def _show_generator(self):
        if self.scanner_panel is not None:
            self.scanner_panel.shutdown()
        self._stack.setCurrentWidget(self.page)

    def _accept_scanned_text(self, value):
        self.type_combo.setCurrentText("Text (unlimited)")
        if self.text_editor is not None:
            self.text_editor.setPlainText(value)
        self.status.setText("محتوای اسکن‌شده در ویرایشگر QR بارگذاری شد" if self._language == "fa" else "Scanned content loaded into the QR editor")

    def closeEvent(self, e):
        self._save_settings()
        if self.scanner_panel is not None:
            self.scanner_panel.shutdown()
        self.share_server.stop()
        super().closeEvent(e)


# ============================================================
# Entry point
# ============================================================
def light_palette() -> QPalette:
    p = QPalette()
    for role, col in (
        (QPalette.ColorRole.Window, "#f1efff"),
        (QPalette.ColorRole.WindowText, C.TEXT),
        (QPalette.ColorRole.Base, "#ffffff"),
        (QPalette.ColorRole.AlternateBase, "#f1efff"),
        (QPalette.ColorRole.Text, C.TEXT),
        (QPalette.ColorRole.Button, "#ffffff"),
        (QPalette.ColorRole.ButtonText, C.TEXT),
        (QPalette.ColorRole.ToolTipBase, "#ffffff"),
        (QPalette.ColorRole.ToolTipText, C.TEXT),
        (QPalette.ColorRole.PlaceholderText, "#a29fc6"),
        (QPalette.ColorRole.Highlight, "#cfc8ff"),
        (QPalette.ColorRole.HighlightedText, C.TEXT),
    ):
        p.setColor(role, QColor(col))
    return p


def main():
    smoke_test = "--smoke-test" in sys.argv
    bundle_test = "--bundle-test" in sys.argv
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    font_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")
    vazirmatn_files = ("Vazirmatn-Regular.ttf", "Vazirmatn-SemiBold.ttf", "Vazirmatn-Bold.ttf")
    loaded_vazirmatn = False
    for filename in vazirmatn_files:
        font_path = os.path.join(font_dir, filename)
        if os.path.isfile(font_path):
            loaded_vazirmatn = QFontDatabase.addApplicationFont(font_path) >= 0 or loaded_vazirmatn
    if not loaded_vazirmatn:
        fallback_path = os.path.join(font_dir, "NotoSansArabic.ttf")
        if os.path.isfile(fallback_path):
            QFontDatabase.addApplicationFont(fallback_path)
    app.setPalette(light_palette())
    app.setFont(app_font(10))
    app.setStyleSheet(build_qss())
    QThreadPool.globalInstance().setMaxThreadCount(2)
    win = QRStudio()
    if smoke_test or bundle_test:
        if win.text_editor is None:
            raise SystemExit("Text editor was not initialized")
        win.text_editor.setPlainText("Clay QR Studio startup verification")
        win._generate_qr()
        if not QThreadPool.globalInstance().waitForDone(15_000):
            raise SystemExit("Initial QR render timed out")
        app.processEvents()
        if win.current_pixmap is None:
            app.processEvents()
        if win.current_pixmap is None:
            raise SystemExit("Initial QR render failed")
        if bundle_test:
            import tempfile
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.utils import ImageReader
            from reportlab.pdfgen import canvas as pdf_canvas
            from scanner import decode_qr_image
            import fitz

            payload = "Clay QR Studio packaged feature verification"
            sample, _ = render_qr(
                payload, ERROR_CORRECT_M, "Square", "#000000", "#ffffff", 600)
            if payload not in decode_qr_image(sample):
                raise SystemExit("Packaged QR scanner failed to decode a generated code")
            with tempfile.TemporaryDirectory(prefix="clay-qr-smoke-") as temp_dir:
                pdf_path = os.path.join(temp_dir, "smoke-test.pdf")
                pdf = pdf_canvas.Canvas(pdf_path, pagesize=A4)
                pdf.drawImage(ImageReader(sample), 80, 120, width=300, height=300)
                pdf.save()
                with fitz.open(pdf_path) as document:
                    if document.page_count != 1:
                        raise SystemExit("Packaged PDF reader failed")
        win.close()
        return
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()