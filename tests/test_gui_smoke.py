from PyQt6.QtWidgets import QApplication
from qr_studio_color_matched import QRStudio, SectionLabel

def test_main_window_starts_and_closes():
    app=QApplication.instance() or QApplication([])
    window=QRStudio(); window.show(); app.processEvents()
    assert window.windowTitle().startswith("Clay QR Studio")
    assert window.scanner_btn.text() in ("اسکن QR", "Scan QR")
    assert window.history_btn.text() in ("تاریخچه", "History")
    assert window.layoutDirection().name in ("RightToLeft", "LeftToRight")
    assert window.language_combo.currentText() == "فارسی"
    window.close(); app.processEvents()


def test_scanner_and_heavy_document_modules_are_lazy_on_startup():
    import os
    import subprocess
    import sys
    root = __import__("pathlib").Path(__file__).parents[1]
    code = (
        "import sys, qr_studio_color_matched; "
        "assert 'scanner' not in sys.modules; "
        "assert 'cv2' not in sys.modules; "
        "assert 'reportlab' not in sys.modules"
    )
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([sys.executable, "-c", code], cwd=root, env=env, check=True)

def test_scanner_opens_inside_main_window_without_a_dialog():
    from PyQt6.QtWidgets import QWidget
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._open_scanner()
    assert isinstance(window.scanner_panel, QWidget)
    assert window._stack.currentWidget() is window.scanner_panel
    window._show_generator()
    assert window._stack.currentWidget() is window.page
    window.close()
    app.processEvents()


def test_language_switch_never_opens_custom_logo_file_picker(monkeypatch):
    from PyQt6.QtWidgets import QFileDialog
    app=QApplication.instance() or QApplication([])
    calls=[]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (calls.append(True) or "", ""))
    window=QRStudio()
    window.logo_combo.blockSignals(True)
    window.logo_combo.setCurrentIndex(window.logo_combo.findText("SVG سفارشی"))
    window.logo_combo.blockSignals(False)
    window._apply_language("en")
    window._apply_language("fa")
    assert calls == []
    window.close()
    app.processEvents()


def test_scanner_translates_controls_and_camera_selector():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._open_scanner()
    panel=window.scanner_panel
    panel.set_language("fa")
    assert panel.camera_btn.text() == "شروع دوربین"
    assert panel.camera_refresh_btn.text() == "بازخوانی دوربین‌ها"
    assert panel.tabs.tabText(0) == "دوربین زنده"
    assert panel._tr("Camera 2") == "دوربین 2"
    panel.set_language("en")
    assert panel.camera_btn.text() == "Start camera"
    window.close()
    app.processEvents()


def test_vazirmatn_font_family_is_bundled():
    from pathlib import Path
    root = Path(__file__).parents[1] / "assets" / "fonts"
    for filename in ("Vazirmatn-Regular.ttf", "Vazirmatn-SemiBold.ttf", "Vazirmatn-Bold.ttf", "OFL-Vazirmatn.txt"):
        asset = root / filename
        assert asset.is_file()
        assert asset.stat().st_size > 100_000 if filename.endswith(".ttf") else asset.stat().st_size > 1000


def test_header_brand_logo_is_rendered():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    assert window.app_logo.pixmap() is not None
    assert not window.app_logo.pixmap().isNull()
    window.close()
    app.processEvents()


def test_section_labels_are_translated_without_english_uppercase():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._apply_language("fa")
    labels={w.canonical_text:w.text() for w in window.findChildren(SectionLabel)}
    assert labels.get("Center logo") == "لوگوی مرکزی"
    assert labels.get("Color presets") == "ترکیب‌رنگ‌های آماده"
    assert all(not value.isupper() or value in ("فشرده‌سازی PNG", "کیفیت JPG") for value in labels.values())
    window._apply_language("en")
    labels={w.canonical_text:w.text() for w in window.findChildren(SectionLabel)}
    assert labels["Center logo"] == "CENTER LOGO"
    window.close()
    app.processEvents()


def test_language_selector_has_visible_selected_text_and_styled_popup():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    combo=window.language_combo
    assert combo.minimumWidth() >= 88
    assert combo.objectName() == "languageSelector"
    assert combo.itemText(combo.currentIndex()) in ("فارسی", "English")
    assert combo.view().autoFillBackground()
    assert "#edfaff" in combo.view().styleSheet()
    window.close()
    app.processEvents()


def test_history_dialog_has_clay_style_and_fully_translated_controls(monkeypatch):
    from PyQt6.QtWidgets import QDialog, QPushButton, QListWidget
    captured = {}
    def fake_exec(dialog):
        captured["dialog"] = dialog
        return 0
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._history=["https://example.com/one","mailto:test@example.com"]
    window._apply_language("fa")
    window._show_history()
    dialog=captured["dialog"]
    assert dialog.windowTitle() == "کدهای QR ذخیره‌شده"
    assert dialog.layoutDirection().name == "RightToLeft"
    assert dialog.findChild(QListWidget, "historyList").count() == 2
    labels={b.objectName():b.text() for b in dialog.findChildren(QPushButton)}
    assert labels["historyLoadButton"] == "بارگذاری مورد انتخاب‌شده"
    assert labels["historyDeleteButton"] == "حذف مورد انتخاب‌شده"
    assert labels["historyClearButton"] == "حذف همه"
    assert labels["historyCloseButton"] == "بستن"
    assert "QDialog#historyDialog" in dialog.styleSheet()
    window.close()
    dialog.close()
    app.processEvents()


def test_history_dialog_uses_english_controls_when_english_is_selected(monkeypatch):
    from PyQt6.QtWidgets import QDialog, QPushButton
    captured = {}
    def fake_exec(dialog):
        captured["dialog"] = dialog
        return 0
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._history=["sample payload"]
    window._apply_language("en")
    window._show_history()
    labels={b.objectName():b.text() for b in captured["dialog"].findChildren(QPushButton)}
    assert captured["dialog"].windowTitle() == "Saved QR codes"
    assert labels["historyLoadButton"] == "Load selected"
    assert labels["historyDeleteButton"] == "Delete selected"
    assert labels["historyClearButton"] == "Delete all"
    window.close()
    captured["dialog"].close()
    app.processEvents()


def test_history_manager_deletes_selected_and_all_items(monkeypatch):
    from PyQt6.QtWidgets import QDialog, QMessageBox, QPushButton, QListWidget
    captured = {}
    def dialog_exec(dialog):
        captured["dialog"] = dialog
        return 0
    def message_exec(box):
        target = "حذف مورد انتخاب‌شده" if box.text() == "موارد انتخاب‌شده از تاریخچه حذف شوند؟" else "حذف همه"
        for button in box.buttons():
            if button.text() == target:
                button.click()
                break
        return 0
    monkeypatch.setattr(QDialog, "exec", dialog_exec)
    monkeypatch.setattr(QMessageBox, "exec", message_exec)
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._history=["payload-one","payload-two","payload-three"]
    window._apply_language("fa")
    window._show_history()
    dialog=captured["dialog"]
    listing=dialog.findChild(QListWidget,"historyList")
    listing.item(0).setSelected(True)
    dialog.findChild(QPushButton,"historyDeleteButton").click()
    assert window._history == ["payload-two","payload-three"]
    assert window.settings.value("history", [], type=list) == ["payload-two","payload-three"]
    dialog.findChild(QPushButton,"historyClearButton").click()
    assert window._history == []
    assert window.settings.value("history", ["unexpected"], type=list) == []
    window.close()
    dialog.close()
    app.processEvents()


def test_layout_switches_to_stacked_for_half_screen_and_restores_wide_mode():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window.resize(780, 820)
    window._apply_layout()
    assert window._mode == "stacked"
    assert window.subtitle.isHidden()
    assert window.language_combo.maximumWidth() <= 110
    assert window.history_btn.maximumWidth() <= 70
    assert window.scanner_btn.maximumWidth() <= 80
    assert window.controls_scroll.minimumWidth() == 0
    assert window.preview_panel.minimumWidth() == 0

    window.resize(1280, 820)
    window._apply_layout()
    assert window._mode == "wide"
    assert window.subtitle.isHidden() is False
    assert window.language_combo.maximumWidth() == 132
    window.close()
    app.processEvents()


def test_very_narrow_window_keeps_language_selection_visible_and_header_compact():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window.resize(430, 760)
    window._apply_layout()
    assert window._mode == "stacked"
    assert not window.language_combo.isHidden()
    assert window.language_combo.maximumWidth() == 88
    assert window.language_label.isHidden()
    assert window.title_box.isHidden()
    window.close()
    app.processEvents()


def test_all_static_section_and_action_labels_have_persian_translations():
    from qr_studio_color_matched import SectionLabel, ClayButton, PERSIAN_UI
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window._apply_language("fa")
    missing_sections=[
        w.canonical_text for w in window.findChildren(SectionLabel)
        if not PERSIAN_UI.get(w.canonical_text)
    ]
    assert not missing_sections, f"Untranslated section labels: {missing_sections}"
    missing_buttons=[]
    for button in window.findChildren(ClayButton):
        original=button.property("_clay_original_text") or button.text()
        if not original or original in ("◀","▶","PNG","JPG","SVG","PDF"):
            continue
        if not PERSIAN_UI.get(original):
            missing_buttons.append(original)
    assert not missing_buttons, f"Untranslated action labels: {missing_buttons}"
    assert window.language_label.text() == "زبان: فارسی"
    assert window.title.text() == "Clay QR Studio"
    assert "سازنده" in window.windowTitle()
    window.close()
    app.processEvents()


def test_preset_grid_reflows_for_narrow_and_wide_windows():
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window.resize(430, 760)
    window._apply_layout()
    assert window._mode == "stacked"
    window.resize(1280, 820)
    window._apply_layout()
    assert window._mode == "wide"
    window.close()
    app.processEvents()


def test_history_dialog_fits_narrow_windows(monkeypatch):
    from PyQt6.QtWidgets import QDialog
    captured = {}
    def fake_exec(dialog):
        captured["dialog"] = dialog
        return 0
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    app=QApplication.instance() or QApplication([])
    window=QRStudio()
    window.resize(360, 640)
    window._apply_language("fa")
    window._show_history()
    dialog=captured["dialog"]
    assert 320 <= dialog.width() <= 560
    assert dialog.minimumWidth() <= 320
    assert dialog.layoutDirection().name == "RightToLeft"
    window.close()
    dialog.close()
    app.processEvents()


def test_upload_confirmation_has_persian_translation():
    from qr_studio_color_matched import PERSIAN_UI
    key = "This uploads the file to catbox.moe. Anyone who has the link will be able to open it.\\n\\nContinue?"
    assert PERSIAN_UI.get(key)
    assert "بارگذاری" in PERSIAN_UI[key]
