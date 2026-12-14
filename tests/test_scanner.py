import importlib.util
from pathlib import Path
from PIL import Image
SPEC=importlib.util.spec_from_file_location("qr_studio_color_matched",Path(__file__).parents[1]/"qr_studio_color_matched.py")
app=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(app)
from scanner import decode_qr_image

def test_scanner_decodes_generated_qr():
    expected="https://example.com/clay-qr-studio?source=test"
    image,_=app.render_qr(expected,app.ERROR_CORRECT_H,"Square","#000000","#ffffff",1000)
    assert expected in decode_qr_image(image)

def test_scanner_returns_empty_for_blank_image():
    assert decode_qr_image(Image.new("RGB",(320,320),"white"))==[]


def test_fast_live_decoder_detects_normal_qr():
    expected = "https://example.com/live-fast-path"
    image, _ = app.render_qr(expected, app.ERROR_CORRECT_M, "Square",
                             "#000000", "#ffffff", 800)
    assert expected in decode_qr_image(image, thorough=False)


def test_thorough_decoder_recovers_inverted_rotated_qr():
    expected = "https://example.com/inverted-rotated"
    image, _ = app.render_qr(expected, app.ERROR_CORRECT_H, "Square",
                             "#000000", "#ffffff", 900)
    image = Image.eval(image, lambda channel: 255 - channel).rotate(90)
    assert expected in decode_qr_image(image, thorough=True)
