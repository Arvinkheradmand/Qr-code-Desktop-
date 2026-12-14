import importlib.util
from pathlib import Path
SPEC=importlib.util.spec_from_file_location("qr_studio_color_matched",Path(__file__).parents[1]/"qr_studio_color_matched.py")
app=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(app)

def test_qr_render_is_square():
    image,info=app.render_qr("https://example.com/qr",app.ERROR_CORRECT_M,"Square","#000000","#ffffff",600)
    assert image.width==image.height and image.width>=400
    assert info["version"]>=1 and info["modules"]>0

def test_svg_export_is_vector_and_keeps_colors():
    svg=app.build_svg("Clay QR Studio",app.ERROR_CORRECT_H,"Rounded","#111111","#ffffff")
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert "<path" in svg and 'fill="#ffffff"' in svg

def test_long_unicode_text_splits_without_corrupting_utf8():
    original="فارسی و English 🙂 "*1000
    chunks,_,note=app.plan_text(original,app.ERROR_CORRECT_M)
    assert len(chunks)>1 and "split into" in note
    assert "".join(part.split("\n",1)[1] for part in chunks)==original

def test_contrast_ratio_is_symmetric():
    assert app.contrast_ratio("#000000","#ffffff")==app.contrast_ratio("#ffffff","#000000")
    assert app.contrast_ratio("#000000","#ffffff")>20


def test_all_ten_module_styles_render():
    for style in app.MODULE_STYLES:
        image, _ = app.render_qr("style-regression", app.ERROR_CORRECT_H,
                                 style, "#000000", "#ffffff", 600)
        assert image.width == image.height
        assert image.width >= 400


def test_text_size_limit_is_enforced_before_chunking():
    import pytest
    with pytest.raises(ValueError, match="safety limit"):
        app.plan_text("x" * (app.MAX_TEXT_BYTES + 1), app.ERROR_CORRECT_M)


def test_custom_svg_validation_rejects_active_or_external_content():
    import pytest
    valid = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>'
    assert app.validate_custom_svg(valid) == valid
    with pytest.raises(ValueError, match="SVG"):
        app.validate_custom_svg('<svg viewBox="0 0 10 10"><script>alert(1)</script></svg>')
    with pytest.raises(ValueError, match="SVG"):
        app.validate_custom_svg('<svg viewBox="0 0 10 10"><image href="https://example.com/x.png"/></svg>')
